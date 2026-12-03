#!/usr/bin/env python3
"""Campanita 🔔 de 🌌 Videoteca Original: solo avisos reales, sin ruido.

notificaciones.json guarda cuatro tipos (nada técnico, nada de «todo ok»):
  baja_youtube    canción que YouTube dio de baja (eliminada, privada, no disponible). Nunca se
                  borra sola: Gianca elige Recuperar, Mantener en Mac o Sacar.
  papelera_ytm    canción que sacaste en YouTube Music y el espejo mandó a la Papelera del Mac
                  (o el aviso de tope si se iban más de 20 de golpe).
  subida_pendiente canción que bajó sin ficha (video sin canal «- Topic» o con carátula generada);
                  ya tiene ficha y carátula. Gianca elige «Subir a YT Music» (subir_ytm_comet.py
                  --notif ID, con ☄️ Comet Bot) u «Omitir» (--omitir ID → subidas_omitidas.json).
  sesion          falló el OAuth permanente de YouTube Music (invalid_grant, sin credenciales, etc.).
                  Las cookies del navegador nunca disparan este aviso.

Cada aviso tiene una clave única (tipo:videoId), así nunca se repite. «Limpiar» los oculta y
quedan recordados para no volver a salir. La app marca «vistas» al abrir la campanita.

Uso (lo llama la app):
  python3 notificaciones.py vistas | limpiar
  python3 notificaciones.py mantener ID | sacar ID | recuperar ID
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
AQUI = DATA_DIR
ARCHIVO = AQUI / "notificaciones.json"
TZ = ZoneInfo("Australia/Brisbane")


def _ahora() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def cargar() -> dict:
    try:
        data = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"updated": _ahora(), "items": []}


def guardar(data: dict) -> None:
    data["updated"] = _ahora()
    fd, tmp = tempfile.mkstemp(prefix=ARCHIVO.name + ".", suffix=".tmp", dir=str(AQUI))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, ARCHIVO)


def _poner(tipo: str, clave: str, campos: dict, reabrir: bool = False) -> None:
    data = cargar()
    ident = f"{tipo}:{clave}"
    for it in data["items"]:
        if it.get("id") == ident:
            if reabrir and it.get("estado") in ("descartada", "resuelta"):
                it.update(campos)
                it.update({"estado": "nueva", "fecha": _ahora()})
                guardar(data)
            return  # ya avisado: sin duplicados
    data["items"].append({"id": ident, "tipo": tipo, "estado": "nueva", "fecha": _ahora(), **campos})
    guardar(data)


def baja_youtube(vid: str, titulo: str, artista: str, path: str = "") -> None:
    _poner("baja_youtube", vid, {"videoId": vid, "titulo": titulo, "artista": artista, "path": path})


def subida_pendiente(vid: str, path: str, artist: str, title: str, album: str = "",
                     duration=None, playlists: list[str] | None = None,
                     playlist_ids: list[str] | None = None) -> None:
    """Pregunta (una sola vez por videoId) si se sube a YouTube Music la versión lista del Mac."""
    nombre = " – ".join(x for x in (artist, title) if x) or title or vid
    _poner("subida_pendiente", vid, {
        "video_id": vid, "videoId": vid, "path": path,
        "artist": artist, "title": title, "album": album, "duration": duration,
        "playlists": playlists or [], "playlist_ids": playlist_ids or [],
        "titulo": title or nombre, "artista": artist,
        "detalle": f"«{nombre}» bajó sin ficha (ya le armé carátula y datos). "
                   "¿La subo a tu YouTube Music con Comet Bot?",
    })


def movida_papelera(vid: str, titulo: str, artista: str, origen: str) -> None:
    _poner("papelera_ytm", vid, {"videoId": vid, "titulo": titulo, "artista": artista, "origen": origen})


def tope_papelera(n: int) -> None:
    _poner("papelera_ytm", f"tope-{datetime.now(TZ):%Y%m%d}", {
        "titulo": f"{n} canciones salieron de YouTube Music de golpe",
        "artista": "", "origen": "tope",
        "detalle": "Por seguridad no moví ninguna a la Papelera. Revisa tus playlists en YouTube Music.",
    })


def alerta_sesion(metodo: str) -> None:
    """Aviso real de OAuth permanente caído. Nunca se usa por cookies vencidas."""
    if metodo == "local":
        titulo = "Falló el acceso permanente de YouTube Music"
        detalle = ("El acceso permanente de YouTube Music (OAuth de Google Cloud) no respondió. "
                   "Por ahora usé la sesión local, pero hay que revisar las credenciales de la "
                   "cuenta Videoteca Original.")
    else:
        titulo = "No pude conectar con YouTube Music"
        detalle = ("No pude conectar con YouTube Music usando el acceso permanente "
                   "(OAuth de Google Cloud). Revisá las credenciales de la cuenta Videoteca Original. "
                   "Sin sesión, los cambios quedan pendientes.")
    _poner("sesion", "oauth", {"titulo": titulo, "artista": "", "detalle": detalle}, reabrir=False)


def resolver_sesion() -> None:
    """Quita avisos de sesión (incluye el aviso viejo de cookies vencidas)."""
    data = cargar()
    antes = len(data["items"])
    data["items"] = [it for it in data["items"]
                     if it.get("tipo") != "sesion" and not str(it.get("id") or "").startswith("sesion:")]
    if len(data["items"]) != antes:
        guardar(data)


def _marcar(ident: str, estado: str) -> dict | None:
    data = cargar()
    for it in data["items"]:
        if it.get("id") == ident or it.get("videoId") == ident:
            it["estado"] = estado
            it["resuelta_en"] = _ahora()
            guardar(data)
            return it
    return None


def vistas() -> int:
    data = cargar()
    n = 0
    for it in data["items"]:
        if it.get("estado") == "nueva":
            it["estado"] = "vista"
            n += 1
    if n:
        guardar(data)
    return n


def limpiar() -> int:
    data = cargar()
    n = 0
    for it in data["items"]:
        if it.get("estado") in ("nueva", "vista"):
            it["estado"] = "descartada"
            n += 1
    guardar(data)
    return n


def accion(cual: str, ident: str) -> dict:
    data = cargar()
    it = next((x for x in data["items"] if x.get("id") == ident or x.get("videoId") == ident), None)
    if not it:
        return {"ok": False, "error": "No encontré ese aviso."}
    vid = it.get("videoId") or ""
    if cual == "mantener":
        _marcar(it["id"], "resuelta")
        return {"ok": True}
    if cual == "recuperar":
        r = subprocess.run([sys.executable, str(SCRIPT_DIR / "recuperar_ytm_caidas.py"), "--aplicar", vid],
                           cwd=str(DATA_DIR), capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            return {"ok": False, "error": "No encontré una versión para recuperarla todavía."}
        _marcar(it["id"], "resuelta")
        return {"ok": True}
    if cual == "sacar":
        import espejo
        import sesion_ytm as ses
        for pid in espejo.GENEROS + [espejo.ID_VT]:
            try:
                ses.quitar(pid, {vid})
            except Exception:  # noqa: BLE001
                return {"ok": False, "error": "No pude conectar con YouTube Music."}
        path = it.get("path") or ""
        if path and Path(path).is_file():
            espejo._papelera(path)
        _marcar(it["id"], "resuelta")
        return {"ok": True}
    return {"ok": False, "error": "No conozco esa acción."}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 0
    if argv[0] == "vistas":
        r = {"ok": True, "n": vistas()}
    elif argv[0] == "limpiar":
        r = {"ok": True, "n": limpiar()}
    elif argv[0] in ("mantener", "sacar", "recuperar") and len(argv) > 1:
        r = accion(argv[0], argv[1])
    else:
        r = {"ok": False, "error": "No conozco esa acción."}
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
