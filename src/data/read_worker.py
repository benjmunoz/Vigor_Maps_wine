"""
Lee el satélite en un proceso aparte.

Si GDAL se cae al pasar por la red de la empresa, muere este proceso
y la página de Streamlit sigue abierta, con el error a la vista.
"""

import faulthandler
import json
import os
import sys

faulthandler.enable(file=sys.stderr)


def main() -> None:
    os.environ["VIGOR_IN_READER"] = "1"
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    payload = json.loads(sys.stdin.read() or "{}")
    import pystac

    from src.data.stac_loader import load_sentinel2_bands, load_sentinel2_visual

    item = pystac.Item.from_dict(payload["item"])
    polygon = payload["polygon"]
    if payload.get("op") == "bands":
        arrays, bounds, meta = load_sentinel2_bands(
            item,
            polygon,
            list(payload.get("bands") or []),
            float(payload.get("resolution_deg", 0.0001)),
        )
        _save_arrays(payload["out"], arrays)
        meta["bounds"] = bounds
        _save_meta(payload["meta"], meta)
        return
    if payload.get("op") == "visual":
        rgb, bounds = load_sentinel2_visual(
            item,
            polygon,
            float(payload.get("pad_fraction", 1.3)),
        )
        _save_arrays(payload["out"], {"rgb": rgb})
        _save_meta(payload["meta"], {"bounds": bounds})
        return
    raise RuntimeError("Operación de lectura desconocida.")


def _save_arrays(path: str, arrays: dict) -> None:
    import numpy as np

    if arrays:
        np.savez_compressed(path, **arrays)
    else:
        np.savez_compressed(path, _empty=np.zeros(1, dtype=np.uint8))


def _save_meta(path: str, meta: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(meta, handle)


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        print(f"{type(err).__name__}: {err}", file=sys.stderr)
        raise SystemExit(1)
