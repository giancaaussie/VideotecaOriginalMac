#!/usr/bin/env python3
"""Borra del Mac lo que nosotros sacamos de YouTube Music, no lo que YouTube eliminó.

Certeza (hace falta las tres):
  1. El videoId estaba en la foto anterior de nuestras playlists (ytmusic_library.json).
  2. Ya no está en ninguna playlist actual (ni por alias).
  3. El video sigue disponible en YouTube (Data API: existe y no es privado/eliminado).

Si YouTube lo borró, lo privó o lo dejó no disponible: no se toca el Mac
(eso lo cubre recuperar_ytm_caidas.py).
Si no hay certeza (sin foto previa, sin estado del video, sin archivo): no se borra
y se anota como DUDOSA en el log.

Nunca borra solo: si nosotros sacamos una canción de YouTube Music y el archivo
sigue en el Mac, la anota en retiradas_pendientes.json para que Videoteca
Downloader te pregunte si quieres moverla a la Papelera o dejarla en el Mac.

Uso:
  python3 borrar_retiradas.py --dry-run   # simulación, no escribe pendientes
  python3 borrar_retiradas.py --aplicar   # registra pendientes; no toca archivos
Lo llama descargar_faltantes.py después de actualizar el inventario.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
AQUI = DATA_DIR
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

TZ = ZoneInfo("Australia/Brisbane")
PREVIA = AQUI / "retiradas_previa.json"
LOG = DATA_DIR / "Logs/borradas.log"
MUSIC = Path.home() / "Music"
IGNORAR_PARTES = {"⏳ Por Borrar", ".Trash", "Audio Music Apps", "GarageBand"}


def ahora() -> datetime:
    return datetime.now(TZ)


def stamp() -> str:
    return ahora().strftime("%Y-%m-%d %H:%M:%S") + " hora Brisbane (UTC+10)"


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def neo() -> Path:
    return AQUI


def ids_de_library(path: Path) -> set[str]:
    """videoId de todas las playlists de un ytmusic_library.json o inventario_musica.json."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    out: set[str] = set()
    playlists = data.get("playlists")
    if isinstance(playlists, dict):
        itens = playlists.values()
    elif isinstance(playlists, list):
        itens = playlists
    else:
        itens = []
    for pl in itens:
        if not isinstance(pl, dict):
            continue
        for t in pl.get("tracks") or []:
            if isinstance(t, dict) and t.get("videoId"):
                out.add(str(t["videoId"]).strip())
    return {v for v in out if v}


def ruta_library() -> Path | None:
    p = neo() / "ytmusic_library.json"
    if p.is_file():
        return p
    inv = Path.home() / "Drive/🤖 Grok Bot/🎵 Listas De Música/ytmusic/inventario_musica.json"
    return inv if inv.is_file() else None


def guardar_previa(src: Path | None = None) -> Path | None:
    """Guarda los videoId actuales, ANTES de reescribir el inventario."""
    src = src or ruta_library()
    if not src or not src.is_file():
        return None
    ids = sorted(ids_de_library(src))
    PREVIA.write_text(json.dumps({
        "generated": ahora().isoformat(),
        "fuente": str(src),
        "n": len(ids),
        "ids": ids,
    }, ensure_ascii=False), encoding="utf-8")
    return PREVIA


def cargar_previa(path: Path | None = None) -> set[str]:
    p = path or PREVIA
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    ids = data.get("ids") or []
    return {str(v).strip() for v in ids if str(v).strip()}


def anexar_log(linea: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(linea.rstrip() + "\n")


def fila_log(estado: str, title: str, artist: str, vid: str, ruta: str, motivo: str) -> str:
    return "\t".join([
        stamp(), estado, title or "(sin título)", artist or "(sin artista)",
        vid or "(sin videoId)", ruta or "(sin archivo)", motivo,
    ])


def archivos_por_videoid(mac_rows: list[dict] | None = None, music: Path | None = None) -> dict[str, list[Path]]:
    """videoId → archivos del Mac (índice + filas del cruce; ignora basura y la Papelera)."""
    out: dict[str, list[Path]] = {}

    def sumar(vid: str, path: Path) -> None:
        vid = (vid or "").strip()
        if not vid or not path:
            return
        try:
            if any(part in IGNORAR_PARTES for part in path.parts):
                return
        except Exception:
            return
        out.setdefault(vid, [])
        np = Path(nfc(str(path)))
        if np not in out[vid]:
            out[vid].append(np)

    if mac_rows:
        for r in mac_rows:
            p = r.get("path")
            if p:
                sumar(str(r.get("videoId") or ""), Path(p))
    idxp = neo() / "indice_local_cache.json"
    try:
        idx = json.loads(idxp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        idx = {}
    if isinstance(idx, dict):
        for key, val in idx.items():
            if not isinstance(val, list) or len(val) < 6:
                continue
            vid = val[5] if isinstance(val[5], str) else ""
            p = Path(key)
            if vid and p.suffix.lower() in {".m4a", ".mp3", ".aac", ".flac", ".wav", ".alac"}:
                sumar(vid, p)
    return out


def a_la_papelera(path: Path) -> str:
    """Mueve a la Papelera del Finder. Nunca rm."""
    if not path.exists():
        return "ya no estaba en el disco"
    script = (
        "on run argv\n"
        "  set p to (item 1 of argv)\n"
        "  tell application \"Finder\" to delete (POSIX file p as alias)\n"
        "end run"
    )
    try:
        r = subprocess.run(
            ["/usr/bin/osascript", "-e", script, str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Papelera falló: {type(e).__name__}"
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip().replace("\n", " ")[:200]
        return f"Papelera falló: {err or r.returncode}"
    return "a la Papelera"



def clasificar_retiro(estado: dict | None, es_subida_propia: bool = False) -> str:
    """nuestro | youtube | dudosa.

    'nuestro': el video sigue público o unlisted (lo sacamos de las playlists).
    'youtube': está confirmado como eliminado, fallido o privado.
    'dudosa': videos.list no lo devolvió u otro error; no se puede afirmar.
    """
    if not estado or estado.get("error") or estado.get("exists") is None:
        return "dudosa"
    upload = (estado.get("upload") or "").lower()
    privacy = (estado.get("privacy") or "").lower()
    title = (estado.get("title") or "").strip().casefold()
    muertos_titulo = {
        "deleted video", "private video", "deleted track", "private track",
        "video unavailable", "video no disponible", "canción no disponible",
        "cancion no disponible",
    }
    if upload == "missing" or (estado.get("exists") is False and not privacy and not title):
        return "dudosa"
    if upload in {"deleted", "failed", "rejected", "processed_failed"}:
        return "youtube"
    if title in muertos_titulo:
        return "youtube"
    if privacy == "private":
        return "youtube"
    if estado.get("exists") is True and privacy in {"public", "unlisted", ""}:
        return "nuestro"
    return "dudosa"


def aplicar(dry: bool = True, music: Path | None = None, mac_rows: list[dict] | None = None,
            previa_path: Path | None = None, actual_path: Path | None = None) -> str:
    """Compara foto previa vs inventario actual.

    Nunca mueve archivos a la Papelera ni saca pistas de Music.app.
    Si dry=False, registra pendientes en retiradas_pendientes.json para que
    Videoteca Downloader te pregunte qué hacer.
    """
    import recuperar_ytm_caidas as rec
    import ordenar_tags_musica as tags

    previa = cargar_previa(previa_path)
    actual_path = actual_path or ruta_library()
    actual = ids_de_library(actual_path) if actual_path else set()
    if not previa:
        msg = "Retiradas del Mac: sin foto previa; no borro nada."
        anexar_log(fila_log("DUDOSA", "", "", "", "", "sin foto previa de playlists; no se borra"))
        return msg
    if not actual:
        msg = "Retiradas del Mac: no pude leer el inventario actual; no borro nada."
        anexar_log(fila_log("DUDOSA", "", "", "", "", "inventario actual ilegible; no se borra"))
        return msg

    alias, rev = rec.cargar_alias_par()
    reemplazadas = rec.ids_reemplazadas()

    def cubierto(vid: str, universo: set[str]) -> bool:
        return any(x in universo for x in rec.ids_equiv(vid, alias, rev))

    candidatos = sorted(v for v in previa if not cubierto(v, actual) and v not in reemplazadas)
    # si el id viejo fue reemplazado a propósito, no es un retiro nuestro de la biblioteca
    if not candidatos:
        return (f"Retiradas del Mac: 0 para borrar "
                f"(previa {len(previa)}, actual {len(actual)}; ninguna salida confirmada).")

    try:
        api = rec.api_data()
        estados = rec.videos_estado(api, candidatos)
    except Exception as e:  # noqa: BLE001
        for v in candidatos:
            anexar_log(fila_log("DUDOSA", "", "", v, "",
                                f"no pude consultar YouTube ({type(e).__name__}); no se borra"))
        return f"Retiradas del Mac: no pude consultar el estado en YouTube; no borré nada ({len(candidatos)} candidatas)."

    por_vid = archivos_por_videoid(mac_rows, music or MUSIC)
    propias = rec.ids_subidas()

    n_sim = n_bor = n_yt = n_dud = 0
    for vid in candidatos:
        paths = list(por_vid.get(vid) or [])
        for eq in rec.ids_equiv(vid, alias, rev):
            for p in por_vid.get(eq) or []:
                if p not in paths:
                    paths.append(p)
        st = estados.get(vid)
        clase = clasificar_retiro(st, es_subida_propia=vid in propias)
        title = (st or {}).get("title") or ""
        artist = ""
        if paths:
            # artista/título del índice si el estado no trae
            pass
        # rellenar de mac_rows / indice
        if not title or not artist:
            for r in (mac_rows or []):
                if (r.get("videoId") or "") == vid:
                    title = title or (r.get("title") or "")
                    artist = artist or (r.get("artist") or "")
                    break
        if not title and vid in (por_vid or {}) and paths:
            # from indice
            try:
                idx = json.loads((neo() / "indice_local_cache.json").read_text(encoding="utf-8"))
                recu = idx.get(str(paths[0])) or idx.get(nfc(str(paths[0])))
                if isinstance(recu, list) and len(recu) >= 4:
                    artist = artist or (recu[2] or "")
                    title = title or (recu[3] or "")
            except (OSError, json.JSONDecodeError, TypeError):
                pass
        ruta = str(paths[0]) if paths else ""

        if clase == "youtube":
            n_yt += 1
            anexar_log(fila_log(
                "NO_BORRAR", title, artist, vid, ruta,
                "YouTube lo eliminó, lo dejó privado o no disponible; el archivo del Mac se deja",
            ))
            continue
        if clase == "dudosa":
            n_dud += 1
            anexar_log(fila_log(
                "DUDOSA", title, artist, vid, ruta,
                "estaba en el inventario anterior y ya no está en las playlists, pero no pude confirmar el estado del video en YouTube (no se afirma si lo quitamos o si YouTube lo eliminó); no se borra",
            ))
            continue

        # muerto is False: video sigue vivo → retiro nuestro
        if not paths:
            n_dud += 1
            anexar_log(fila_log(
                "DUDOSA", title, artist, vid, "",
                "la sacamos de YouTube Music (el video sigue disponible) pero no hay archivo en el Mac; no hay nada que borrar",
            ))
            continue

        motivo = "la sacamos de todas las playlists de YouTube Music y el video sigue disponible"
        if dry:
            n_sim += 1
            anexar_log(fila_log("SIMULACIÓN", title, artist, vid, ruta, motivo + " (no se tocó nada)"))
            continue

        import confirmar_borrados as cb
        registrados = 0
        for p in paths:
            rec = cb.registrar_retirada_ytm({
                "videoId": vid,
                "path": str(p),
                "title": title,
                "artist": artist,
                "motivo": motivo,
            })
            if rec is not None:
                registrados += 1
        if not paths:
            rec = cb.registrar_retirada_ytm({
                "videoId": vid,
                "path": "",
                "title": title,
                "artist": artist,
                "motivo": motivo,
            })
            if rec is not None:
                registrados += 1
        n_bor += registrados
        anexar_log(fila_log(
            "PENDIENTE", title, artist, vid, ruta,
            motivo + " · anotada para confirmar en Videoteca Downloader (nada se borra solo)",
        ))

    partes = [f"Retiradas de YT Music: previa {len(previa)} · actual {len(actual)} · salidas {len(candidatos)}"]
    if dry:
        partes.append(f"simulación {n_sim} (nada anotado)")
    else:
        partes.append(f"para confirmar en Downloader {n_bor} (nada se borra solo)")
    if n_yt:
        partes.append(f"dejadas (YouTube las quitó) {n_yt}")
    if n_dud:
        partes.append(f"dudosas {n_dud}")
    partes.append(f"log {LOG}")
    return " · ".join(partes)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="Simula; no borra nada (defecto si no se pasa --aplicar)")
    g.add_argument("--aplicar", action="store_true", help="Registra pendientes para confirmar en el Downloader; no borra archivos")
    p.add_argument("--guardar-previa", action="store_true", help="Solo guarda la foto actual de playlists y sale")
    p.add_argument("--previa", type=Path, help="JSON de foto previa (para pruebas)")
    p.add_argument("--actual", type=Path, help="JSON de inventario actual (para pruebas)")
    a = p.parse_args(argv)
    if a.guardar_previa:
        dest = guardar_previa()
        print("foto previa:", dest if dest else "no encontré ytmusic_library.json")
        return 0 if dest else 1
    dry = not a.aplicar
    print(aplicar(dry=dry, previa_path=a.previa, actual_path=a.actual), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
