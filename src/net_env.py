"""
Hace que la descarga del satélite use la misma red que el navegador.

En un PC de empresa, Edge sale por el proxy y confía en los certificados
de la compañía. GDAL, que es quien lee el satélite, no lo hace solo:
se queda esperando o cierra el proceso, y la página queda en Connecting.
"""

import base64
import ctypes
import os
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Dict
from urllib.request import getproxies


def proxy_url(proxies: Dict[str, str]) -> str:
    """Elige el proxy que Windows ya configuró para HTTPS."""
    return (proxies.get("https") or proxies.get("http") or "").strip()


def configure_process_network() -> None:
    """Aplica el proxy y los certificados de Windows a este proceso."""
    if os.environ.get("VIGOR_NET_CONFIGURED") == "1":
        return
    os.environ["VIGOR_NET_CONFIGURED"] = "1"
    os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

    proxy = proxy_url(getproxies())
    if proxy:
        os.environ.setdefault("GDAL_HTTP_PROXY", proxy)
        os.environ.setdefault("HTTPS_PROXY", proxy)
        os.environ.setdefault("HTTP_PROXY", proxy)

    bundle = _windows_ca_bundle()
    if bundle:
        os.environ.setdefault("CURL_CA_BUNDLE", bundle)
        os.environ.setdefault("SSL_CERT_FILE", bundle)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", bundle)

    _log(
        "proxy="
        + ("si" if proxy else "no")
        + " certificados="
        + (bundle or "los de fabrica")
    )


def _windows_ca_bundle() -> str:
    """Junta los certificados de Windows en un archivo PEM para GDAL."""
    if os.name != "nt":
        return ""
    try:
        pem = _pem_from_store("ROOT") + _pem_from_store("CA")
    except OSError:
        return ""
    if "BEGIN CERTIFICATE" not in pem:
        return ""
    folder = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "vigor_maps"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "windows-ca.pem"
        path.write_text(pem, encoding="ascii")
    except OSError:
        return ""
    return str(path)


def _pem_from_store(store_name: str) -> str:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)

    class _CertContext(ctypes.Structure):
        _fields_ = [
            ("dwCertEncodingType", wintypes.DWORD),
            ("pbCertEncoded", ctypes.POINTER(ctypes.c_byte)),
            ("cbCertEncoded", wintypes.DWORD),
            ("pCertInfo", ctypes.c_void_p),
            ("hCertStore", ctypes.c_void_p),
        ]

    open_store = crypt32.CertOpenSystemStoreW
    open_store.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    open_store.restype = ctypes.c_void_p

    enum_certs = crypt32.CertEnumCertificatesInStore
    enum_certs.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CertContext)]
    enum_certs.restype = ctypes.POINTER(_CertContext)

    close_store = crypt32.CertCloseStore
    close_store.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    close_store.restype = wintypes.BOOL

    store = open_store(None, store_name)
    if not store:
        return ""
    chunks = []
    current = None
    while True:
        current = enum_certs(store, current)
        if not current:
            break
        encoded = ctypes.string_at(current.contents.pbCertEncoded, current.contents.cbCertEncoded)
        body = base64.encodebytes(encoded).decode("ascii")
        chunks.append("-----BEGIN CERTIFICATE-----\n" + body + "-----END CERTIFICATE-----\n")
    close_store(store, 0)
    return "".join(chunks)


def _log(line: str) -> None:
    try:
        folder = Path(__file__).resolve().parents[1] / "logs"
        folder.mkdir(exist_ok=True)
        stamp = datetime.now().isoformat(timespec="seconds")
        with (folder / "arranque.log").open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {line}\n")
    except OSError:
        return
