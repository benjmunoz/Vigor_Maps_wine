"""
Utilidades geográficas para búsqueda de localidades y manejo de coordenadas.
"""

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import requests
from shapely.geometry import shape

USER_AGENT = "ViticulturaPrecision/1.0 (aplicacion local de viticultura)"
_REQUEST_TIMEOUT = 8

_HEMISPHERE_LAT = {"n": 1.0, "s": -1.0}
_HEMISPHERE_LON = {"e": 1.0, "w": -1.0, "o": -1.0}
_HEMISPHERE_LETTERS = set(_HEMISPHERE_LAT) | set(_HEMISPHERE_LON)

_DMS_TOKEN = re.compile(
    r"""
    (?P<sign>[+-])?
    (?P<deg>\d+(?:[.,]\d+)?)
    \s*°\s*
    (?:
        (?P<min>\d+(?:[.,]\d+)?)
        \s*['’′]\s*
        (?:
            (?P<sec>\d+(?:[.,]\d+)?)
            \s*(?:"|″|''|”)?
        )?
    )?
    \s*(?P<hem>[NnSsEeWwOo])?
    """,
    re.VERBOSE,
)
_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
_CITY_KINDS = {"pplc", "ppla", "ppla2", "city", "town", "municipality"}


class GeocodeError(Exception):
    """El servicio de búsqueda de lugares no pudo responder."""


def parse_coordinates(text: str) -> Optional[Tuple[float, float]]:
    """
    Interpreta un par latitud, longitud.

    Acepta grados decimales (`-33.92, -70.61`), coma decimal
    (`-33,92 -70,61`) y hemisferio (`33.45S, 70.66W` u `O`).
    Retorna None si el texto no es un par válido.
    """
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None

    raw = (
        raw.replace("º", "°")
        .replace("’", "'")
        .replace("‘", "'")
        .replace("′", "'")
        .replace("”", '"')
        .replace("“", '"')
        .replace("″", '"')
    )

    dms = _parse_dms_pair(raw)
    if dms is not None:
        return _validate_latlon(*dms)

    cleaned = re.sub(r"(?i)\b(lat(?:itud)?|lon(?:gitud)?)\b", " ", raw)
    cleaned = cleaned.replace("°", " ").strip("()[]{} \t")
    pair = _split_pair(cleaned)
    if pair is None:
        return None
    try:
        lat = _number_with_hemisphere(pair[0], _HEMISPHERE_LAT)
        lon = _number_with_hemisphere(pair[1], _HEMISPHERE_LON)
    except ValueError:
        return None
    return _validate_latlon(lat, lon)


def looks_like_coordinate_query(text: str) -> bool:
    """True si el texto parece un par de coordenadas y no un nombre de lugar."""
    if not text or not str(text).strip():
        return False
    if len(_NUMBER.findall(str(text))) < 2:
        return False
    letters = re.sub(r"[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", "", str(text))
    extra = "".join(ch for ch in letters if ch.lower() not in _HEMISPHERE_LETTERS)
    return len(extra) <= 2


def geocode_place(query: str) -> Optional[Tuple[float, float, str]]:
    """
    Busca una localidad o dirección.
    Retorna (latitud, longitud, nombre_completo) o None si no hay resultados.
    """
    results = search_places(query, limit=1)
    if not results:
        return None
    hit = results[0]
    return hit["lat"], hit["lon"], hit["name"]


def search_places(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    """
    Busca lugares por nombre. Si el texto ya es un par de coordenadas, lo devuelve
    sin consultar la red.

    Consulta Nominatim y Open-Meteo a la vez. Si ninguno responde con lugares,
    intenta Photon. Lanza GeocodeError solo cuando ningún servicio pudo responder.
    """
    query = (query or "").strip()
    if len(query) < 2:
        return []

    if looks_like_coordinate_query(query):
        coords = parse_coordinates(query)
        if coords is None:
            return []
        lat, lon = coords
        return [{"lat": lat, "lon": lon, "name": f"{lat:.6f}, {lon:.6f}"}]

    found, failures, answered = _query_providers(
        query,
        limit,
        (_search_nominatim, _search_open_meteo),
    )
    if not found:
        extra, extra_failures, extra_answered = _query_providers(
            query,
            limit,
            (_search_photon,),
        )
        found.extend(extra)
        failures.extend(extra_failures)
        answered = answered or extra_answered

    if found:
        return _prepare_places(query, found, limit)
    if not answered and failures:
        raise GeocodeError(
            "No se pudo consultar el servicio de mapas. Revisa la conexión e intenta de nuevo."
        )
    return []


def get_polygon_center(geometry_geojson: Dict[str, Any]) -> Tuple[float, float]:
    """Retorna el centroide (lat, lon) de una geometría GeoJSON."""
    geom = shape(geometry_geojson)
    centroid = geom.centroid
    return float(centroid.y), float(centroid.x)


def normalize_polygon(geometry: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Normaliza un Polygon GeoJSON para compararlo y volver a dibujarlo.

    Acepta un Polygon o un Feature. Las coordenadas se redondean a 6 decimales
    para que el ida y vuelta con el mapa no deje un polígono distinto.
    """
    if not isinstance(geometry, dict):
        return None
    geom = geometry.get("geometry") if geometry.get("type") == "Feature" else geometry
    if not isinstance(geom, dict) or geom.get("type") != "Polygon":
        return None
    coordinates = geom.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        return None

    def _round(value: Any) -> Any:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return round(float(value), 6)
        if isinstance(value, list):
            return [_round(item) for item in value]
        return value

    rounded = _round(coordinates)
    ring = rounded[0] if isinstance(rounded, list) else None
    if not isinstance(ring, list) or len(ring) < 4:
        return None
    if any(not isinstance(point, list) or len(point) < 2 for point in ring):
        return None
    return {"type": "Polygon", "coordinates": rounded}


def polygon_latlon_ring(geometry: Optional[Dict[str, Any]]) -> Optional[List[Tuple[float, float]]]:
    """Anillo exterior como pares (lat, lon), el orden que usa el mapa."""
    geom = normalize_polygon(geometry)
    if not geom:
        return None
    return [(point[1], point[0]) for point in geom["coordinates"][0]]


def _parse_dms_pair(text: str) -> Optional[Tuple[float, float]]:
    if "°" not in text:
        return None
    matches = list(_DMS_TOKEN.finditer(text))
    if len(matches) != 2:
        return None
    leftover = text
    for match in matches:
        leftover = leftover.replace(match.group(0), " ", 1)
    if re.sub(r"[,;/\s()]+", "", leftover):
        return None

    first = _dms_to_decimal(matches[0])
    second = _dms_to_decimal(matches[1])
    first_hem = (matches[0].group("hem") or "").lower()
    second_hem = (matches[1].group("hem") or "").lower()
    if first_hem in _HEMISPHERE_LON and second_hem in _HEMISPHERE_LAT:
        return second, first
    return first, second


def _dms_to_decimal(match: re.Match) -> float:
    degrees = _to_float(match.group("deg"))
    minutes = _to_float(match.group("min") or "0")
    seconds = _to_float(match.group("sec") or "0")
    value = abs(degrees) + minutes / 60.0 + seconds / 3600.0
    hem = (match.group("hem") or "").lower()
    if hem in _HEMISPHERE_LAT or hem in _HEMISPHERE_LON:
        sign = {**_HEMISPHERE_LAT, **_HEMISPHERE_LON}[hem]
    else:
        sign = -1.0 if match.group("sign") == "-" else 1.0
    if match.group("sign") == "-" and not hem:
        sign = -1.0
    return value * sign


def _split_pair(text: str) -> Optional[Tuple[str, str]]:
    for separator in (";", "|", "/"):
        if separator in text:
            parts = [part.strip() for part in text.split(separator) if part.strip()]
            return (parts[0], parts[1]) if len(parts) == 2 else None

    if "," in text:
        parts = [part.strip() for part in text.split(",") if part.strip()]
        if len(parts) == 2:
            return parts[0], parts[1]
        if len(parts) == 4:
            return f"{parts[0]},{parts[1]}", f"{parts[2]},{parts[3]}"
        return None

    parts = text.split()
    if len(parts) == 2:
        return parts[0], parts[1]
    if (
        len(parts) == 4
        and parts[1][:1].lower() in _HEMISPHERE_LETTERS
        and parts[3][:1].lower() in _HEMISPHERE_LETTERS
    ):
        return parts[0] + parts[1], parts[2] + parts[3]
    return None


def _number_with_hemisphere(token: str, hemispheres: Dict[str, float]) -> float:
    match = re.fullmatch(r"\s*([+-]?\d+(?:[.,]\d+)?)\s*([A-Za-z])?\s*", token.strip())
    if not match:
        raise ValueError(token)
    value = _to_float(match.group(1))
    hem = (match.group(2) or "").lower()
    if not hem:
        return value
    if hem not in hemispheres:
        raise ValueError(token)
    return abs(value) * hemispheres[hem]


def _to_float(number: str) -> float:
    return float(number.replace(",", "."))


def _validate_latlon(lat: float, lon: float) -> Optional[Tuple[float, float]]:
    if abs(lat) > 90 and abs(lon) <= 90 and abs(lat) <= 180:
        lat, lon = lon, lat
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return float(lat), float(lon)


def _query_providers(
    query: str,
    limit: int,
    providers,
) -> Tuple[List[Dict[str, Any]], List[Exception], bool]:
    found: List[Dict[str, Any]] = []
    failures: List[Exception] = []
    answered = False
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = [pool.submit(provider, query, limit) for provider in providers]
        for future in futures:
            try:
                found.extend(future.result())
                answered = True
            except (requests.RequestException, ValueError) as exc:
                failures.append(exc)
    return found, failures, answered


def _prepare_places(query: str, places: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    ordered = sorted(
        enumerate(places),
        key=lambda item: (-_score(query, item[1]), item[0]),
    )
    unique: List[Dict[str, Any]] = []
    seen = set()
    for _, place in ordered:
        key = (round(float(place["lat"]), 2), round(float(place["lon"]), 2))
        if key in seen or not place.get("name"):
            continue
        seen.add(key)
        unique.append(
            {"lat": float(place["lat"]), "lon": float(place["lon"]), "name": place["name"]}
        )
        if len(unique) >= limit:
            break
    return unique


def _score(query: str, place: Dict[str, Any]) -> float:
    primary = _fold(str(place.get("name", "")).split(",")[0])
    wanted = _fold(query.split(",")[0])
    score = 0.0
    if primary and primary == wanted:
        score += 10
    elif wanted and wanted in _fold(str(place.get("name", ""))):
        score += 4
    if _fold(str(place.get("kind") or "")) in _CITY_KINDS:
        score += 2
    try:
        population = int(place.get("population") or 0)
    except (TypeError, ValueError):
        population = 0
    if population >= 5000:
        score += 2
    return score


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return without_marks.casefold().strip()


def _search_nominatim(query: str, limit: int) -> List[Dict[str, Any]]:
    response = requests.get(
        "https://nominatim.openstreetmap.org/search",
        params={
            "q": query,
            "format": "jsonv2",
            "limit": limit,
            "addressdetails": 0,
            "accept-language": "es",
        },
        headers={"User-Agent": USER_AGENT, "Accept-Language": "es"},
        timeout=_REQUEST_TIMEOUT,
    )
    if response.status_code != 200:
        raise requests.HTTPError(f"nominatim {response.status_code}")
    results = []
    for item in response.json():
        results.append(
            {
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "name": item.get("display_name") or query,
                "kind": item.get("addresstype") or item.get("type") or "",
            }
        )
    return results


def _search_open_meteo(query: str, limit: int) -> List[Dict[str, Any]]:
    response = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": query, "count": limit, "language": "es", "format": "json"},
        headers={"User-Agent": USER_AGENT},
        timeout=_REQUEST_TIMEOUT,
    )
    if response.status_code != 200:
        raise requests.HTTPError(f"open-meteo {response.status_code}")
    results = []
    for item in response.json().get("results") or []:
        results.append(
            {
                "lat": float(item["latitude"]),
                "lon": float(item["longitude"]),
                "name": _place_label(item.get("name"), item.get("admin1"), item.get("country")),
                "kind": item.get("feature_code") or "",
                "population": item.get("population") or 0,
            }
        )
    return results


def _search_photon(query: str, limit: int) -> List[Dict[str, Any]]:
    response = requests.get(
        "https://photon.komoot.io/api/",
        params={"q": query, "limit": limit},
        headers={"User-Agent": USER_AGENT},
        timeout=_REQUEST_TIMEOUT,
    )
    if response.status_code != 200:
        raise requests.HTTPError(f"photon {response.status_code}")
    results = []
    for feature in response.json().get("features") or []:
        coordinates = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coordinates) < 2:
            continue
        props = feature.get("properties") or {}
        name = _place_label(
            props.get("name"),
            props.get("city"),
            props.get("state"),
            props.get("country"),
        )
        if not name:
            continue
        results.append({"lat": float(coordinates[1]), "lon": float(coordinates[0]), "name": name})
    return results


def _place_label(*parts: Optional[str]) -> str:
    seen: List[str] = []
    for part in parts:
        text = str(part).strip() if part else ""
        if text and text not in seen:
            seen.append(text)
    return ", ".join(seen)
