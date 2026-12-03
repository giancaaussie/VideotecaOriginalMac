#!/usr/bin/env python3
"""Recupera canciones que YouTube Music dejó no disponibles, sin tocar el Mac.

El Mac es solo aditivo: este script NUNCA borra, mueve ni pisa archivos de
~/Music ni pistas de Music.app. Si una canción desaparece o queda en gris en
una playlist de YouTube Music, busca una alternativa oficial de la misma
canción (título, artista, duración ±3 s) y la agrega a la misma lista; si no
hay, sube el archivo del Mac (con su carátula) y lo agrega. Anota el par
viejo→nuevo en alias_videoid.json y, si subió el archivo, en subidas_propias.json.
Por defecto deja la entrada muerta en YouTube Music (no la saca).
Después de agregar una alternativa oficial, relee la lista y comprueba que
el videoId sea el esperado y no el de otra versión que ya está en el Mac
(estudio vs en vivo, etc.): si YouTube Music la aplastó, saca solo esa
entrada nueva y sube el archivo del Mac. Cada corrida avisa los videoId
repetidos dentro de una misma lista.

Las subidas propias (subidas_propias.json, pistas de ytmusic_library.json con
canal «Music Library Uploads» o flag subida_propia, y el id nuevo de «reemplazadas»)
se reconocen por videoId y por artista+título normalizado. Nunca se marcan como
caídas ni entran en casos o avisos: la Data API pública no ve esas subidas privadas.
Las subidas propias reemplazadas (mapa «reemplazadas») se ignoran.
La detección escribe 📋 Pendientes Recuperacion.json para la app Videoteca Downloader.
Sin IA y sin tokens de Grok. Usa la sesión OAuth local (fuera del Drive) y,
si hace falta, yt-dlp con las cookies privadas. Nunca imprime tokens.

Lo llama el job de las 11:11 (descargar_faltantes.py --desde-launchd) después
del cruce, aunque no haya nada nuevo que bajar. También corre a mano:

  python3 recuperar_ytm_caidas.py --dry-run
  python3 recuperar_ytm_caidas.py --dry-run --limit 5
  python3 recuperar_ytm_caidas.py
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
AQUI = DATA_DIR
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import mapeo_generos
import ytdlp_musica as ytm

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



TZ = ZoneInfo("Australia/Brisbane")
TOL_DUR = 3.0
TITULOS_MUERTOS = {
    "deleted video",
    "private video",
    "deleted track",
    "private track",
    "video unavailable",
    "video no disponible",
    "canción no disponible",
    "cancion no disponible",
}
SECRETISH = re.compile(r"[A-Za-z0-9_\-./+=]{24,}")
DRIVE_MARKERS = ("CloudStorage", "/workspace/", "/Mi unidad/", "GoogleDrive-")


def ahora() -> datetime:
    return datetime.now(TZ)


def stamp() -> str:
    return ahora().strftime("%Y-%m-%d %H:%M") + " hora Brisbane (UTC+10)"


def neo() -> Path:
    return _dd()


def sanitizar(msg: str, limite: int = 300) -> str:
    try:
        return ytm.sanitizar_error(str(msg), limite)
    except Exception:  # noqa: BLE001
        return SECRETISH.sub("[…]", str(msg).replace("\n", " "))[:limite]


def credencial_ok(path: Path) -> bool:
    try:
        res = path.resolve()
    except OSError:
        return False
    s = str(res)
    return path.is_file() and not any(m in s for m in DRIVE_MARKERS)


def parse_dur(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        try:
            return float(val)
        except (TypeError, ValueError):
            return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    if re.fullmatch(r"\d+:\d{1,2}(:\d{1,2})?", s):
        parts = [int(p) for p in s.split(":")]
        if len(parts) == 2:
            return float(parts[0] * 60 + parts[1])
        return float(parts[0] * 3600 + parts[1] * 60 + parts[2])
    return None



def iso_dur_yt(d: str | None) -> float | None:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", d or "")
    if not m:
        return None
    a, b, c, e = (int(x or 0) for x in m.groups())
    return float(a * 86400 + b * 3600 + c * 60 + e)

def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def _norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn")
    s = s.casefold()
    s = re.sub(r"[^\w\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def pista_muerta(t: dict) -> bool:
    if t.get("available") is False or t.get("isAvailable") is False:
        return True
    title = (t.get("title") or "").strip().casefold()
    if title in TITULOS_MUERTOS:
        return True
    if "video unavailable" in title or "video no disponible" in title:
        return True
    if title.startswith("deleted video") or title.startswith("private video"):
        return True
    return False


def titulo_vacio_o_muerto(t: dict) -> bool:
    title = (t.get("title") or "").strip()
    return (not title) or pista_muerta(t)


def mapa_carpeta_playlist() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}

    def poner(key: str, pid: str, nombre: str) -> None:
        key = nfc(key or "").strip()
        if not key:
            return
        out[key] = (pid, nombre)
        out[key.casefold()] = (pid, nombre)

    for pid, (nombre, carpeta) in mapeo_generos.PLAYLISTS_GENERO.items():
        for key in (carpeta, nombre, mapeo_generos.nombre_base(carpeta), mapeo_generos.carpeta_disco(carpeta)):
            poner(key, pid, nombre)
    for pid, meta in mapeo_generos.PLAYLISTS_DESCARGA_APARTE.items():
        nombre = mapeo_generos.PLAYLISTS_ESPECIALES.get(pid) or meta.get("album") or ""
        carpeta = meta.get("carpeta") or ""
        for key in (carpeta, nombre, mapeo_generos.nombre_base(carpeta), mapeo_generos.carpeta_disco(carpeta),
                    meta.get("artista") or ""):
            poner(key, pid, nombre)
    return out


def playlists_vigiladas() -> dict[str, str]:
    """playlistId → nombre vivo, sin To Check."""
    out: dict[str, str] = {}
    for pid, (nombre, _carpeta) in mapeo_generos.PLAYLISTS_GENERO.items():
        out[pid] = nombre
    for pid, nombre in mapeo_generos.PLAYLISTS_ESPECIALES.items():
        if pid in mapeo_generos.PLAYLISTS_SIN_DESCARGA:
            continue
        out[pid] = nombre
    if mapeo_generos.ID_VIDEOTECA:
        out[mapeo_generos.ID_VIDEOTECA] = mapeo_generos.PLAYLISTS_ESPECIALES.get(
            mapeo_generos.ID_VIDEOTECA, "🌌 Videoteca"
        )
    return out


def folder_a_playlist(folder: str, mapa: dict[str, tuple[str, str]]) -> tuple[str, str] | None:
    folder = nfc(folder or "").strip()
    if not folder or folder in {mapeo_generos.CARPETA_MUSIC_APP, "(raíz)", "Downloads"}:
        return None
    if folder in mapa:
        return mapa[folder]
    if folder.casefold() in mapa:
        return mapa[folder.casefold()]
    base = mapeo_generos.nombre_base(folder)
    if base in mapa:
        return mapa[base]
    if base.casefold() in mapa:
        return mapa[base.casefold()]
    return None


def api_data():
    import fetch_ytmusic_dataapi as f

    token = neo() / "ytm_oauth.json"
    client = neo() / "ytm_client_secret.json"
    if not credencial_ok(token) or not credencial_ok(client):
        raise RuntimeError("faltan credenciales OAuth locales (fuera del Drive)")
    f.TOKEN = token
    f.CLIENT = client
    return f.API()


def abrir_ytmusic():
    """Sesión ytmusicapi con el OAuth del Mac. None si no se puede (sin imprimir secretos)."""
    # 1) Sesión local del navegador (cookies, sin cuota); 2) respaldo Google Cloud (OAuth).
    try:
        import sesion_ytm as _ses
        _yt = _ses.ytmusic_local()
        if _yt is not None:
            return _yt
    except Exception:  # noqa: BLE001
        pass
    token = neo() / "ytm_oauth.json"
    client = neo() / "ytm_client_secret.json"
    if not credencial_ok(token) or not credencial_ok(client):
        return None
    try:
        from ytmusicapi import OAuthCredentials, YTMusic
    except ImportError:
        return None
    try:
        with client.open(encoding="utf-8") as fh:
            d = json.load(fh)
        inner = d.get("installed") or d.get("web") or d
        cid, sec = inner.get("client_id"), inner.get("client_secret")
        if not (isinstance(cid, str) and isinstance(sec, str) and cid and sec):
            return None
        return YTMusic(str(token), oauth_credentials=OAuthCredentials(client_id=cid, client_secret=sec))
    except Exception:  # noqa: BLE001
        return None


def _artista_de(t: dict) -> str:
    ar = t.get("artist") or t.get("artists") or t.get("channelTitle") or ""
    if isinstance(ar, list):
        nombres = []
        for a in ar:
            if isinstance(a, dict):
                nombres.append(a.get("name") or "")
            else:
                nombres.append(str(a))
        ar = ", ".join(n for n in nombres if n)
    return (ar or "").strip()


def merge_pista(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        if v is None or v == "":
            continue
        if k in {"available", "isAvailable"}:
            if v is False:
                out["available"] = False
                out["isAvailable"] = False
            continue
        if k not in out or out[k] in (None, "", True):
            out[k] = v
    if pista_muerta(out):
        out["available"] = False
    return out


def pistas_data_api(api, pid: str, nombre: str) -> tuple[list[dict], str]:
    """Lista una playlist con Data API, conservando repeticiones y el id del ítem."""
    if api is None:
        return [], "sin Data API"
    import fetch_ytmusic_dataapi as f

    tracks: list[dict] = []
    err = ""
    for item in api.pages("playlistItems", part="snippet,contentDetails,status", playlistId=pid):
        if isinstance(item, dict) and item.get("_error"):
            err = f"HTTP {item.get('_error')} {sanitizar(item.get('_reason'), 80)}"
            break
        rec = f.track_from_item(item, f"playlist:{nombre}", nombre, pid)
        rec["playlistItemId"] = item.get("id") or ""
        rec["duration"] = rec.get("duration")
        tracks.append(rec)
    return tracks, err


def pistas_ytmusicapi(yt, pid: str) -> tuple[list[dict], str]:
    if yt is None:
        return [], "sin ytmusicapi"
    try:
        try:
            pl = yt.get_playlist(pid, limit=None)
        except TypeError:
            pl = yt.get_playlist(pid, limit=5000)
    except Exception as e:  # noqa: BLE001
        return [], sanitizar(e, 80)
    tracks = []
    for t in pl.get("tracks") or []:
        tracks.append({
            "videoId": t.get("videoId") or "",
            "setVideoId": t.get("setVideoId") or "",
            "title": (t.get("title") or "").strip(),
            "artist": _artista_de(t),
            "duration": parse_dur(t.get("duration_seconds") if t.get("duration_seconds") is not None else t.get("duration")),
            "available": t.get("isAvailable", True) is not False,
            "isAvailable": t.get("isAvailable", True) is not False,
            "playlistId": pid,
        })
    return tracks, (pl.get("title") or "")


def fusionar_listas(data_tracks: list[dict], ytm_tracks: list[dict]) -> list[dict]:
    """Base de ytmusicapi (conserva repetidos y setVideoId) más ítems solo de Data API."""
    from collections import defaultdict, deque

    if not ytm_tracks:
        return list(data_tracks or [])
    bag: dict[str, deque] = defaultdict(deque)
    sin_id: list[dict] = []
    for x in data_tracks or []:
        vid = x.get("videoId") or ""
        if vid:
            bag[vid].append(x)
        else:
            sin_id.append(x)
    merged: list[dict] = []
    for t in ytm_tracks:
        vid = t.get("videoId") or ""
        old = bag[vid].popleft() if vid and bag[vid] else None
        merged.append(merge_pista(old or {}, t) if old else t)
    for dq in bag.values():
        merged.extend(dq)
    merged.extend(sin_id)
    return merged


def pistas_de_playlist(pid: str, nombre: str, yt=None, api=None) -> tuple[list[dict], str]:
    data_tracks, err_d = pistas_data_api(api, pid, nombre) if api is not None else ([], "")
    ytm_tracks, titulo = pistas_ytmusicapi(yt, pid) if yt is not None else ([], "")
    tracks = fusionar_listas(data_tracks, ytm_tracks)
    # titulo solo si parece un nombre de lista, nunca un error HTTP.
    bajo = (titulo or "").casefold()
    if titulo and "http" not in bajo and "bad request" not in bajo and "invalid" not in bajo and not titulo.startswith("sin "):
        return tracks, titulo
    return tracks, ""


def listar_playlists_vivas(yt=None) -> tuple[dict[str, dict], str, Any]:
    """Devuelve ({pid: {name, tracks}}, fuente, api_o_none). Conserva videoId repetidos."""
    vigiladas = playlists_vigiladas()
    por: dict[str, dict] = {pid: {"name": nom, "playlistId": pid, "tracks": []} for pid, nom in vigiladas.items()}
    fuentes: list[str] = []
    api = None
    try:
        api = api_data()
        fuentes.append("Data API v3 en vivo")
    except Exception as e:  # noqa: BLE001
        api = None
        fuentes.append(f"Data API no disponible ({sanitizar(e, 80)})")

    n_yt = 0
    for pid, nombre in vigiladas.items():
        tracks, extra = pistas_de_playlist(pid, nombre, yt=yt, api=api)
        por[pid]["tracks"] = tracks
        if (
            extra
            and extra != nombre
            and len(extra) < 80
            and not extra.startswith("HTTP")
            and not extra.startswith("sin ")
            and "Data API" not in extra
        ):
            por[pid]["name"] = extra
        if yt is not None:
            n_yt += 1
    if yt is not None and n_yt:
        fuentes.append(f"ytmusicapi isAvailable en {n_yt} listas (se conservan repetidos)")

    if all(not (p.get("tracks")) for p in por.values()):
        snap = neo() / "ytmusic_library.json"
        if snap.is_file():
            try:
                data = json.loads(snap.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = None
            if isinstance(data, dict):
                for pl in data.get("playlists") or []:
                    pid = pl.get("playlistId") or ""
                    if pid not in por:
                        continue
                    por[pid]["tracks"] = list(pl.get("tracks") or [])
                    if pl.get("name"):
                        por[pid]["name"] = pl["name"]
                fuentes.append(f"snapshot {snap.name}")

    return por, "; ".join(fuentes), api


def videos_estado(api, ids: list[str]) -> dict[str, dict]:
    """videoId → {exists, privacy, upload, title, duration} con videos.list (a 50)."""
    out: dict[str, dict] = {}
    uniq = []
    seen = set()
    for v in ids:
        v = (v or "").strip()
        if not v or v in seen or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v):
            continue
        seen.add(v)
        uniq.append(v)
    if not api or not uniq:
        return {v: {"exists": None} for v in uniq}
    for i in range(0, len(uniq), 50):
        batch = uniq[i : i + 50]
        try:
            j = api.get("videos", {"part": "status,contentDetails,snippet", "id": ",".join(batch), "maxResults": 50})
        except Exception as e:  # noqa: BLE001
            for v in batch:
                out[v] = {"exists": None, "error": sanitizar(e, 80)}
            continue
        got = set()
        for it in j.get("items") or []:
            vid = it.get("id") or ""
            st = it.get("status") or {}
            cd = it.get("contentDetails") or {}
            sn = it.get("snippet") or {}
            upload = (st.get("uploadStatus") or "").lower()
            privacy = (st.get("privacyStatus") or "").lower()
            exists = upload not in {"deleted", "failed", "rejected", "processed_failed"}
            out[vid] = {
                "exists": exists,
                "privacy": privacy,
                "upload": upload,
                "title": sn.get("title") or "",
                "duration": iso_dur_yt(cd.get("duration")),
            }
            got.add(vid)
        for v in batch:
            if v not in got:
                out[v] = {"exists": False, "privacy": "", "upload": "missing", "title": "", "duration": None}
    return out


def es_video_muerto(estado: dict | None, es_subida_propia: bool = False) -> bool | None:
    """True = no disponible; False = sigue vivo; None = no se pudo saber."""
    if not estado:
        return None
    if estado.get("exists") is False:
        return True
    if estado.get("exists") is None and estado.get("error"):
        return None
    upload = (estado.get("upload") or "").lower()
    if upload in {"deleted", "failed", "rejected", "missing", "processed_failed"}:
        return True
    privacy = (estado.get("privacy") or "").lower()
    if privacy == "private" and not es_subida_propia:
        return True
    title = (estado.get("title") or "").strip().casefold()
    if title in TITULOS_MUERTOS:
        return True
    if estado.get("exists") is True:
        return False
    return None


def cargar_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def ids_subidas() -> set[str]:
    data = cargar_json(neo() / "subidas_propias.json")
    return {c.get("videoId") for c in (data.get("canciones") or []) if c.get("videoId")}


def ruta_pendientes() -> Path:
    return neo() / "📋 Pendientes Recuperacion.json"


def ids_reemplazadas() -> dict[str, str]:
    """Id viejo → id nuevo de subidas propias que se reemplazaron a propósito."""
    data = cargar_json(neo() / "subidas_propias.json")
    raw = data.get("reemplazadas") or {}
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for src, dst in raw.items():
            if not isinstance(src, str) or not src.strip():
                continue
            if isinstance(dst, str) and dst.strip():
                out[src.strip()] = dst.strip()
            elif isinstance(dst, dict) and (dst.get("nuevo") or dst.get("videoId_nuevo")):
                out[src.strip()] = str(dst.get("nuevo") or dst.get("videoId_nuevo")).strip()
    elif isinstance(raw, list):
        for it in raw:
            if not isinstance(it, dict):
                continue
            src = (it.get("videoId_viejo") or it.get("viejo") or "").strip()
            dst = (it.get("videoId_nuevo") or it.get("nuevo") or "").strip()
            if src and dst:
                out[src] = dst
    return out


CANAL_SUBIDAS = "Music Library Uploads"


def clave_artista_titulo(artist: str, title: str) -> str:
    """Clave estable artista|título (sin acentos, minúsculas, sin puntuación)."""
    a, t = _norm(artist or ""), _norm(title or "")
    if not a or not t:
        return ""
    return f"{a}|{t}"


def _pistas_biblioteca() -> list[dict]:
    """Pistas de ytmusic_library.json: playlists, liked, library_songs y uploads."""
    data = cargar_json(neo() / "ytmusic_library.json")
    out: list[dict] = []
    for pl in data.get("playlists") or []:
        if not isinstance(pl, dict):
            continue
        nombre = pl.get("name") or pl.get("title") or ""
        for t in pl.get("tracks") or []:
            if isinstance(t, dict):
                fila = dict(t)
                if nombre and not fila.get("playlist"):
                    fila["playlist"] = nombre
                out.append(fila)
    for key in ("liked", "library_songs", "uploads"):
        for t in data.get(key) or []:
            if isinstance(t, dict):
                out.append(t)
    return out


def _es_marca_subida(t: dict) -> bool:
    """True si la pista de la biblioteca es una subida propia de Gianca."""
    if t.get("subida_propia") is True:
        return True
    ch = (t.get("channelTitle") or t.get("channel") or "").strip()
    if ch.casefold() == CANAL_SUBIDAS.casefold():
        return True
    thumbs = t.get("thumbnails") or t.get("thumbnail") or []
    urls: list[str] = []
    if isinstance(thumbs, str):
        urls = [thumbs]
    elif isinstance(thumbs, dict):
        urls = [str(thumbs.get("url") or "")]
    elif isinstance(thumbs, list):
        for th in thumbs:
            if isinstance(th, dict):
                urls.append(str(th.get("url") or ""))
            else:
                urls.append(str(th or ""))
    blob = " ".join(urls).casefold()
    return "i9.ytimg.com" in blob or "www.gstatic.com" in blob


def _album_de(t: dict) -> str:
    alb = t.get("album")
    if isinstance(alb, dict):
        return str(alb.get("name") or alb.get("title") or "").strip()
    return str(alb or "").strip()


def _entradas_upload_ytmusic(yt) -> list[dict]:
    """Intenta listar subidas con ytmusicapi. Vacío si OAuth sigue dando HTTP 400."""
    if yt is None:
        return []
    for kwargs in ({"limit": None}, {"limit": 200}):
        try:
            ups = yt.get_library_upload_songs(**kwargs) or []
        except Exception:  # noqa: BLE001
            continue
        return [t for t in ups if isinstance(t, dict)]
    return []


def cargar_catalogo_subidas(yt=None) -> dict:
    """Catálogo de subidas propias por videoId y por artista+título normalizado.

    Cruza subidas_propias.json, los ids nuevos de «reemplazadas», las pistas de
    ytmusic_library.json marcadas como subida (canal Music Library Uploads,
    flag subida_propia o miniatura privada) y, si responde, get_library_upload_songs.
    """
    data = cargar_json(neo() / "subidas_propias.json")
    canciones = [c for c in (data.get("canciones") or []) if isinstance(c, dict)]
    ids: set[str] = set()
    claves: set[str] = set()

    def absorber(vid: str, artist: str, title: str) -> None:
        vid = (vid or "").strip()
        if vid:
            ids.add(vid)
        artist = (artist or "").strip()
        if artist.casefold() == CANAL_SUBIDAS.casefold():
            artist = ""
        k = clave_artista_titulo(artist, title or "")
        if k:
            claves.add(k)

    for c in canciones:
        absorber(c.get("videoId") or "", c.get("artist") or "", c.get("title") or "")
    for dst in ids_reemplazadas().values():
        absorber(dst, "", "")
    for t in _pistas_biblioteca():
        if not _es_marca_subida(t):
            continue
        absorber(t.get("videoId") or "", _artista_de(t), t.get("title") or "")
    for t in _entradas_upload_ytmusic(yt):
        absorber(t.get("videoId") or "", _artista_de(t), t.get("title") or "")
    return {"ids": ids, "claves": claves, "canciones": canciones}


def es_subida_propia(vid: str = "", artist: str = "", title: str = "",
                     catalogo: dict | None = None,
                     alias: dict[str, str] | None = None,
                     rev: dict[str, set[str]] | None = None) -> bool:
    """True si es una subida propia, por videoId (o alias) o por artista+título."""
    cat = catalogo if catalogo is not None else cargar_catalogo_subidas()
    ids = cat.get("ids") or set()
    vid = (vid or "").strip()
    if vid:
        candidatos = ids_equiv(vid, alias, rev) if alias is not None and rev is not None else {vid}
        if candidatos & ids:
            return True
    k = clave_artista_titulo(artist or "", title or "")
    return bool(k and k in (cat.get("claves") or set()))


def _entrada_desde_fila(r: dict, playlists: list[str] | None = None) -> dict:
    dur = r.get("duration")
    try:
        dur = round(float(dur), 1) if dur is not None else None
    except (TypeError, ValueError):
        dur = None
    return {
        "videoId": (r.get("videoId") or "").strip(),
        "artist": (r.get("artist") or "").strip(),
        "title": (r.get("title") or "").strip(),
        "album": (r.get("album") or "").strip(),
        "duration": dur,
        "playlists": list(playlists or r.get("playlists") or []),
    }


def refrescar_registro_subidas(filas: list[dict] | None = None, yt=None,
                               mapa: dict[str, tuple[str, str]] | None = None) -> list[dict]:
    """Agrega a subidas_propias.json las subidas detectadas que todavía no estaban.

    No borra ni compacta entradas existentes. Útil cuando la Data API no lista
    una subida privada en la playlist, pero sí aparece en Liked/biblioteca con
    canal «Music Library Uploads», o cuando ytmusicapi vuelve a responder.
    """
    dest = neo() / "subidas_propias.json"
    data = cargar_json(dest)
    if not data:
        return []
    canciones = list(data.get("canciones") or [])
    vistos = {c.get("videoId") for c in canciones if c.get("videoId")}
    por_vid: dict[str, dict] = {}
    for r in filas or []:
        vid = (r.get("videoId") or "").strip()
        if vid and vid not in por_vid:
            por_vid[vid] = r
    nuevas: list[dict] = []

    def playlists_de(t: dict, mac: dict | None) -> list[str]:
        pls: list[str] = []
        for src in (t.get("playlists"),):
            if isinstance(src, list):
                pls.extend(str(x) for x in src if x)
        for key in ("playlist",):
            v = t.get(key)
            if v and str(v) not in pls:
                pls.append(str(v))
        if mac and mapa:
            destpl = folder_a_playlist(mac.get("folder") or "", mapa)
            if destpl and destpl[1] not in pls:
                pls.append(destpl[1])
        # dedupe conservando orden
        out: list[str] = []
        seen: set[str] = set()
        for p in pls:
            if p and p not in seen:
                seen.add(p)
                out.append(p)
        return out

    def agregar(ent: dict, nota: str = "") -> None:
        vid = (ent.get("videoId") or "").strip()
        if not vid or vid in vistos:
            return
        mac = por_vid.get(vid)
        artist = (ent.get("artist") or "").strip()
        if not artist or artist.casefold() == CANAL_SUBIDAS.casefold():
            artist = (mac or {}).get("artist") or ""
        title = (ent.get("title") or "").strip() or (mac or {}).get("title") or ""
        album = (ent.get("album") or "").strip() or (mac or {}).get("album") or ""
        dur = ent.get("duration")
        if dur is None and mac and mac.get("duration") is not None:
            dur = mac.get("duration")
        try:
            dur = round(float(dur), 1) if dur is not None else None
        except (TypeError, ValueError):
            dur = None
        rec = {
            "videoId": vid,
            "artist": artist,
            "title": title,
            "album": album,
            "duration": dur,
            "playlists": playlists_de(ent, mac),
        }
        if nota:
            rec["nota"] = nota
        canciones.append(rec)
        vistos.add(vid)
        nuevas.append(rec)

    for t in _pistas_biblioteca():
        if not _es_marca_subida(t):
            continue
        agregar(
            {
                "videoId": t.get("videoId") or "",
                "artist": _artista_de(t),
                "title": t.get("title") or "",
                "album": _album_de(t),
                "duration": t.get("duration"),
                "playlist": t.get("playlist") or t.get("playlistId") or "",
            },
            nota="",
        )
    for t in _entradas_upload_ytmusic(yt):
        agregar(
            {
                "videoId": t.get("videoId") or "",
                "artist": _artista_de(t),
                "title": t.get("title") or "",
                "album": _album_de(t),
                "duration": t.get("duration"),
            },
            nota="Detectada con get_library_upload_songs.",
        )

    if not nuevas:
        return []
    data["canciones"] = canciones
    data["total"] = len(canciones)
    marca = ahora().strftime("%Y-%m-%dT%H:%M:%S%z")
    etiquetas = [
        f"{(c.get('artist') or '').strip()} - {(c.get('title') or '').strip()} ({c.get('videoId')})".strip(" -")
        for c in nuevas
    ]
    if len(etiquetas) <= 8:
        detalle = ", ".join(etiquetas)
    else:
        detalle = ", ".join(etiquetas[:5]) + f" y {len(etiquetas) - 5} más"
    data["fuente"] = (
        (data.get("fuente") or "").rstrip()
        + f" | +{len(nuevas)} subidas propias que faltaban en el registro {marca}: {detalle}"
    )
    tmp = dest.with_name("." + dest.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return nuevas


def ids_descartadas() -> set[str]:
    data = cargar_json(ruta_pendientes())
    return {str(x).strip() for x in (data.get("descartadas") or []) if str(x).strip()}


def escribir_pendientes(info: dict, fuente: str) -> Path:
    """Relee el archivo de pendientes y lo reescribe. Conserva las descartadas."""
    dest = ruta_pendientes()
    prev = cargar_json(dest)
    descartadas = [str(x).strip() for x in (prev.get("descartadas") or []) if str(x).strip()]
    desc_set = set(descartadas)
    repl = ids_reemplazadas()
    catalogo = cargar_catalogo_subidas()
    casos = []
    for r in info.get("recuperar") or []:
        vid = (r.get("old_videoId") or "").strip()
        if vid and (vid in desc_set or vid in repl):
            continue
        if es_subida_propia(vid, r.get("artist") or "", r.get("title") or "", catalogo=catalogo):
            continue
        propuesta = (r.get("resultado") or r.get("motivo") or "").strip()
        if r.get("accion") == "alternativa" and r.get("new_videoId"):
            propuesta = f"agregar alternativa oficial {r['new_videoId']}" + (f" ({r.get('alt_title')})" if r.get("alt_title") else "")
        elif r.get("accion") == "subida":
            propuesta = "subir el archivo del Mac y agregarlo a la misma lista"
        casos.append({
            "id": vid or (r.get("path") or ""),
            "kind": r.get("kind") or "",
            "playlist": r.get("playlist") or "",
            "playlistId": r.get("playlistId") or "",
            "artist": r.get("artist") or "",
            "title": r.get("title") or "",
            "old_videoId": vid,
            "propuesta": propuesta,
            "accion": r.get("accion") or "",
            "path": r.get("path") or "",
        })
    avisos = []
    for f in info.get("flag") or []:
        vid = (f.get("old_videoId") or "").strip()
        if vid and (vid in desc_set or vid in repl):
            continue
        if es_subida_propia(vid, f.get("artist") or "", f.get("title") or "", catalogo=catalogo):
            continue
        avisos.append({
            "id": vid,
            "kind": f.get("kind") or "",
            "playlist": f.get("playlist") or "",
            "playlistId": f.get("playlistId") or "",
            "artist": f.get("artist") or "",
            "title": f.get("title") or "",
            "old_videoId": vid,
            "motivo": f.get("motivo") or "",
        })
    payload = {
        "generado": ahora().isoformat(),
        "fuente": fuente,
        "casos": casos,
        "avisos": avisos,
        "duplicados": info.get("duplicados") or [],
        "descartadas": descartadas,
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name("." + dest.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return dest


def escanear_biblioteca(music: Path) -> list[dict]:
    import descargar_faltantes as df

    filas = df.escanear_mac(music)
    out = []
    for r in filas:
        if r.get("origen") == "downloads":
            continue
        folder = r.get("folder") or ""
        if folder == mapeo_generos.CARPETA_MUSIC_APP or folder.startswith("Music/"):
            continue
        out.append(r)
    return out


def indexar_mac(filas: list[dict], alias: dict[str, str], rev: dict[str, set[str]]) -> dict:
    by_vid: dict[str, list[dict]] = {}
    for r in filas:
        vids = set()
        vid = (r.get("videoId") or "").strip()
        if vid:
            vids.add(vid)
            if vid in alias:
                vids.add(alias[vid])
            if vid in rev:
                vids.update(rev[vid])
            dst = alias.get(vid)
            if dst and dst in rev:
                vids.update(rev[dst])
        for v in vids:
            by_vid.setdefault(v, []).append(r)
    return {"filas": filas, "by_vid": by_vid}


def cargar_alias_par() -> tuple[dict[str, str], dict[str, set[str]]]:
    import descargar_faltantes as df

    alias = df.cargar_alias()
    rev: dict[str, set[str]] = {}
    for src, dst in alias.items():
        rev.setdefault(dst, set()).add(src)
        rev.setdefault(src, set()).add(dst)
    return alias, rev


def ids_equiv(vid: str, alias: dict[str, str], rev: dict[str, set[str]]) -> set[str]:
    vid = (vid or "").strip()
    if not vid:
        return set()
    out = {vid}
    if vid in alias:
        out.add(alias[vid])
    if vid in rev:
        out.update(rev[vid])
    for v in list(out):
        if v in alias:
            out.add(alias[v])
        if v in rev:
            out.update(rev[v])
    return out


def mac_para_muerta(t: dict, pid: str, idx: dict, mapa: dict[str, tuple[str, str]],
                    alias: dict[str, str], rev: dict[str, set[str]]) -> dict | None:
    vids = ids_equiv(t.get("videoId") or "", alias, rev)
    for v in vids:
        for r in idx["by_vid"].get(v) or []:
            dest = folder_a_playlist(r.get("folder") or "", mapa)
            if dest and dest[0] == pid:
                return r
            if pid == mapeo_generos.ID_VIDEOTECA:
                return r
            if dest:
                return r
        if idx["by_vid"].get(v):
            return idx["by_vid"][v][0]
    # sin videoId útil: título + artista + duración
    return mac_por_meta(t.get("artist") or "", t.get("title") or "", t.get("duration"),
                        pid, idx, mapa)


def mac_por_meta(artist: str, title: str, duration, pid: str, idx: dict,
                 mapa: dict[str, tuple[str, str]]) -> dict | None:
    import descargar_faltantes as df

    if not title:
        return None
    dur = parse_dur(duration)
    mejor = None
    mejor_score = -1
    for r in idx["filas"]:
        dest = folder_a_playlist(r.get("folder") or "", mapa)
        if pid != mapeo_generos.ID_VIDEOTECA and dest and dest[0] != pid:
            continue
        if df.otra_version(title, dur, r.get("title") or "", r.get("duration"),
                           [artist, r.get("artist") or ""]):
            continue
        if not df.duracion_casi_igual(dur, r.get("duration")) and dur is not None and r.get("duration") is not None:
            # duracion_casi_igual usa su propia tolerancia; si no calza, no es la misma
            rd, dd = parse_dur(r.get("duration")), dur
            if rd is None or dd is None or abs(rd - dd) > TOL_DUR:
                continue
        if not df.artistas_parecidos(artist or "", r.get("artist") or "", title, r.get("title") or ""):
            # títulos muy iguales pueden salvar si el artista de la pista muerta está vacío
            if artist and _norm(title) != _norm(r.get("title") or ""):
                continue
        nt, nr = _norm(title), _norm(r.get("title") or "")
        if not nt or not nr:
            continue
        if nt != nr and nt not in nr and nr not in nt:
            continue
        score = 3 if dest and dest[0] == pid else 1
        if nt == nr:
            score += 2
        if score > mejor_score:
            mejor, mejor_score = r, score
    return mejor


def es_alternativa_ok(artist: str, title: str, duration, cand: dict, excluir: set[str]) -> bool:
    import descargar_faltantes as df

    vid = (cand.get("videoId") or "").strip()
    if not vid or vid in excluir:
        return False
    cd = parse_dur(cand.get("duration") if cand.get("duration") is not None else cand.get("duration_seconds"))
    dd = parse_dur(duration)
    if dd is None or cd is None or abs(cd - dd) > TOL_DUR:
        return False
    ca = _artista_de(cand)
    ct = (cand.get("title") or "").strip()
    if not ct:
        return False
    if df.otra_version(title, dd, ct, cd, [artist, ca]):
        return False
    if artist and ca and not df.artistas_parecidos(artist, ca, title, ct):
        # Topic / Official a veces ponen solo el tema; exigir título muy cercano
        if _norm(title) != _norm(ct) and _norm(title) not in _norm(ct) and _norm(ct) not in _norm(title):
            return False
    nt, nct = _norm(title), _norm(ct)
    if not nt or not nct:
        return False
    if nt != nct and nt not in nct and nct not in nt:
        # tokens en común (sin palabras muy cortas)
        ta = {w for w in nt.split() if len(w) > 2}
        tb = {w for w in nct.split() if len(w) > 2}
        if not ta or not tb or len(ta & tb) < min(2, len(ta), len(tb)):
            return False
    return True


def puntuacion_oficial(cand: dict, artist: str) -> tuple:
    channel = (cand.get("channelTitle") or cand.get("uploader") or _artista_de(cand) or "")
    chn = channel.casefold()
    title = (cand.get("title") or "").casefold()
    official = 1 if re.search(r"\bofficial\b|\boficial\b| - topic$|vevo", chn) or "official" in title else 0
    topic = 1 if chn.endswith(" - topic") or chn.endswith(" - tema") else 0
    artist_hit = 1 if artist and _norm(artist) and _norm(artist) in _norm(channel) else 0
    dur = parse_dur(cand.get("duration") if cand.get("duration") is not None else cand.get("duration_seconds"))
    return (official + topic + artist_hit, topic, official, -(dur or 0))


def buscar_alternativa(artist: str, title: str, duration, excluir: set[str],
                       yt=None, browser: str | None = None, idx: dict | None = None,
                       mac_path: str = "", alias: dict | None = None,
                       rev: dict | None = None) -> dict | None:
    cands: list[dict] = []
    q = " ".join(x for x in (artist, title) if x).strip()
    if yt is not None and q:
        for filtro in ("songs", "videos"):
            try:
                res = yt.search(q, filter=filtro, limit=15) or []
            except Exception:  # noqa: BLE001
                res = []
            for t in res:
                vid = t.get("videoId") or ""
                if not vid:
                    continue
                cands.append({
                    "videoId": vid,
                    "title": (t.get("title") or "").strip(),
                    "artist": _artista_de(t),
                    "channelTitle": _artista_de(t),
                    "duration": parse_dur(t.get("duration_seconds") if t.get("duration_seconds") is not None else t.get("duration")),
                    "via": f"ytmusicapi:{filtro}",
                })
            if any(es_alternativa_ok(artist, title, duration, c, excluir) for c in cands):
                break
    if not any(es_alternativa_ok(artist, title, duration, c, excluir) for c in cands):
        try:
            pub = ytm.buscar_publica(artist or "", title or "", parse_dur(duration), browser, excluir=next(iter(excluir), ""))
        except Exception:  # noqa: BLE001
            pub = None
        if pub:
            pub = dict(pub)
            pub["via"] = "yt-dlp:ytsearch"
            cands.append(pub)
    ok = [c for c in cands if es_alternativa_ok(artist, title, duration, c, excluir)]
    if idx is not None:
        filtrados = []
        for c in ok:
            otro = mac_otra_version_del_id(
                c.get("videoId") or "", artist, title, duration, mac_path, idx,
                alias or {}, rev or {},
            )
            if otro:
                continue
            filtrados.append(c)
        ok = filtrados
    if not ok:
        return None
    ok.sort(key=lambda c: puntuacion_oficial(c, artist or ""), reverse=True)
    return ok[0]


def rutas_log() -> list[Path]:
    paths = [neo() / "📋 Recuperaciones YTM.txt"]
    for base in (
        Path.home() / "Drive" / "🤖 Grok Bot" / "🎵 Listas De Música" / "ytmusic",
        Path.home() / "Drive" / "Mi unidad" / "🤖 Grok Bot" / "🎵 Listas De Música" / "ytmusic",
    ):
        if base.is_dir():
            paths.append(base / "📋 Recuperaciones YTM.txt")
    cloud = Path.home() / "Library" / "CloudStorage"
    if cloud.is_dir():
        for pat in (
            "GoogleDrive-*/Mi unidad/🤖 Grok Bot/🎵 Listas De Música/ytmusic",
            "GoogleDrive-*/My Drive/🤖 Grok Bot/🎵 Listas De Música/ytmusic",
        ):
            for p in cloud.glob(pat):
                if p.is_dir():
                    paths.append(p / "📋 Recuperaciones YTM.txt")
    # si el inventario vivo tiene otro nombre, el log queda al lado igual
    uniq: list[Path] = []
    seen = set()
    for p in paths:
        k = str(p)
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)
    return uniq


def append_log(lineas: list[str], dry: bool) -> list[Path]:
    if dry or not lineas:
        return []
    escritos: list[Path] = []
    bloque = "\n".join(lineas) + "\n"
    for p in rutas_log():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(bloque)
            escritos.append(p)
        except OSError:
            continue
    return escritos


def releer_y_escribir_alias(pares: list[tuple[str, str]]) -> Path | None:
    """Relee alias_videoid.json y agrega pares viejo→nuevo. No pisa a ciegas."""
    import descargar_faltantes as df

    if not pares:
        return None
    dest = df._ruta_alias()
    df.cargar_alias(dest)  # recarga desde disco por si otro proceso escribió
    for src, dst in pares:
        src, dst = (src or "").strip(), (dst or "").strip()
        if src and dst and src != dst:
            df.registrar_alias(src, dst)
    return df.guardar_alias(dest)


def releer_y_escribir_subidas(nuevas: list[dict]) -> Path | None:
    """Relee subidas_propias.json y agrega las subidas nuevas. No compacta ni borra."""
    if not nuevas:
        return None
    dest = neo() / "subidas_propias.json"
    data = cargar_json(dest)
    if not data:
        return None
    canciones = list(data.get("canciones") or [])
    vistos = {c.get("videoId") for c in canciones if c.get("videoId")}
    agg = 0
    for c in nuevas:
        vid = (c.get("videoId") or "").strip()
        if not vid or vid in vistos:
            continue
        canciones.append({
            "videoId": vid,
            "artist": c.get("artist") or "",
            "title": c.get("title") or "",
            "album": c.get("album") or "",
            "duration": c.get("duration"),
            "playlists": c.get("playlists") or [],
        })
        vistos.add(vid)
        agg += 1
    if not agg:
        return dest
    data["canciones"] = canciones
    data["total"] = len(canciones)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return dest


def ya_en_lista(vid: str, tracks: list[dict], alias: dict[str, str], rev: dict[str, set[str]]) -> bool:
    ids = set()
    for t in tracks:
        v = t.get("videoId") or ""
        if v:
            ids.update(ids_equiv(v, alias, rev))
    return any(v in ids for v in ids_equiv(vid, alias, rev))


def otros_mac_con_id(vid: str, idx: dict, alias: dict[str, str], rev: dict[str, set[str]],
                     excepto_path: str = "") -> list[dict]:
    out: list[dict] = []
    vistos: set[str] = set()
    exc = str(Path(excepto_path).resolve()) if excepto_path else ""
    for v in ids_equiv(vid, alias, rev):
        for r in idx.get("by_vid", {}).get(v) or []:
            path = str(Path(r.get("path") or "").resolve()) if r.get("path") else ""
            if not path or path in vistos:
                continue
            if exc and path == exc:
                continue
            vistos.add(path)
            out.append(r)
    return out


def mac_otra_version_del_id(vid: str, artist: str, title: str, duration, mac_path: str,
                            idx: dict, alias: dict[str, str], rev: dict[str, set[str]]) -> dict | None:
    """Si ese videoId ya es de otro archivo del Mac de una versión distinta, lo devuelve."""
    if not vid or not idx:
        return None
    import descargar_faltantes as df

    for r in otros_mac_con_id(vid, idx, alias, rev, excepto_path=mac_path):
        if df.otra_version(title or "", duration, r.get("title") or "", r.get("duration"),
                           [artist or "", r.get("artist") or ""]):
            return r
        rd, dd = parse_dur(r.get("duration")), parse_dur(duration)
        if rd is not None and dd is not None and abs(rd - dd) > TOL_DUR:
            return r
        nt, nr = _norm(title or ""), _norm(r.get("title") or "")
        if nt and nr and nt != nr and nt not in nr and nr not in nt:
            return r
    return None


def clave_entrada(t: dict) -> str:
    return (t.get("setVideoId") or t.get("playlistItemId") or "").strip()


def duplicados_en_listas(por_pl: dict[str, dict], idx: dict | None = None,
                         alias: dict | None = None, rev: dict | None = None) -> list[dict]:
    """videoId que aparece más de una vez en la misma playlist."""
    from collections import Counter, defaultdict

    alias = alias or {}
    rev = rev or {}
    out: list[dict] = []
    for pid, pl in por_pl.items():
        counts: Counter = Counter()
        titles = defaultdict(list)
        for t in pl.get("tracks") or []:
            vid = t.get("videoId") or ""
            if not vid:
                continue
            counts[vid] += 1
            titles[vid].append({
                "title": t.get("title") or "",
                "artist": t.get("artist") or "",
            })
        for vid, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            if n < 2:
                continue
            macs = otros_mac_con_id(vid, idx or {}, alias, rev) if idx else []
            out.append({
                "playlistId": pid,
                "playlist": pl.get("name") or pid,
                "videoId": vid,
                "count": n,
                "titles": titles[vid],
                "mac_files": [Path(r.get("path") or "").name for r in macs],
            })
    return out


def sacar_entradas(pid: str, items: list[dict], yt=None, api=None) -> tuple[int, str]:
    """Saca entradas concretas de una lista (por setVideoId o playlistItemId). Nunca toca el Mac."""
    if not items:
        return 0, "nada que sacar"
    errs: list[str] = []
    sacados = 0
    if yt is not None:
        lote = []
        for t in items:
            if t.get("setVideoId") and t.get("videoId"):
                lote.append({"videoId": t["videoId"], "setVideoId": t["setVideoId"]})
        if lote:
            try:
                yt.remove_playlist_items(pid, lote)
                return len(lote), "ytmusicapi.remove_playlist_items"
            except Exception as e:  # noqa: BLE001
                errs.append("ytmusicapi: " + sanitizar(e, 120))
    if api is not None:
        import urllib.request

        for t in items:
            item_id = t.get("playlistItemId") or ""
            if not item_id:
                continue
            try:
                api.ensure()
                url = "https://www.googleapis.com/youtube/v3/playlistItems?id=" + item_id
                req = urllib.request.Request(
                    url,
                    headers={"Authorization": "Bearer " + api.token["access_token"]},
                    method="DELETE",
                )
                with urllib.request.urlopen(req, timeout=40) as r:
                    r.read()
                sacados += 1
            except Exception as e:  # noqa: BLE001
                errs.append(sanitizar(e, 80))
        if sacados:
            return sacados, "Data API playlistItems.delete"
    return sacados, "; ".join(errs) or "no pude sacar la entrada nueva"


def entradas_nuevas(antes: list[dict], despues: list[dict]) -> list[dict]:
    prev = {clave_entrada(t) for t in antes if clave_entrada(t)}
    if prev:
        return [t for t in despues if clave_entrada(t) and clave_entrada(t) not in prev]
    from collections import Counter

    c0 = Counter(t.get("videoId") or "" for t in antes if t.get("videoId"))
    c1 = Counter(t.get("videoId") or "" for t in despues if t.get("videoId"))
    usados: Counter = Counter()
    nuevos: list[dict] = []
    for t in reversed(despues):
        vid = t.get("videoId") or ""
        if not vid:
            continue
        extra = c1[vid] - c0[vid]
        if extra <= 0:
            continue
        if usados[vid] >= extra:
            continue
        usados[vid] += 1
        nuevos.append(t)
    return list(reversed(nuevos))


def verificar_alta(expected: str, antes: list[dict], despues: list[dict],
                   artist: str, title: str, duration, mac_path: str,
                   idx: dict, alias: dict[str, str], rev: dict[str, set[str]]) -> dict:
    from collections import Counter

    c0 = Counter(t.get("videoId") or "" for t in antes if t.get("videoId"))
    c1 = Counter(t.get("videoId") or "" for t in despues if t.get("videoId"))
    aumentos = {vid: c1[vid] - c0[vid] for vid in set(c0) | set(c1) if c1[vid] > c0[vid]}
    otro = mac_otra_version_del_id(expected, artist, title, duration, mac_path, idx, alias, rev)
    if c1[expected] > c0[expected] and not otro:
        return {"ok": True, "collapsed": False, "motivo": "el videoId esperado apareció en la lista"}
    if c1[expected] > c0[expected] and otro:
        return {
            "ok": False,
            "collapsed": True,
            "motivo": (
                "YouTube Music lo aplastó al id de otra versión del Mac "
                f"({Path((otro.get('path') or '')).name or otro.get('title') or expected})"
            ),
        }
    if aumentos:
        ids = ", ".join(v for v in aumentos if v)
        return {"ok": False, "collapsed": True, "motivo": f"YouTube Music lo aplastó a {ids or 'otra entrada'}"}
    nuevas = entradas_nuevas(antes, despues)
    if nuevas:
        ids = ", ".join(sorted({t.get("videoId") or "" for t in nuevas if t.get("videoId")}))
        return {"ok": False, "collapsed": True, "motivo": f"YouTube Music lo aplastó a {ids or 'otra entrada'}"}
    return {"ok": False, "collapsed": True, "motivo": "la alta no se vio en la lista al releer"}


def agregar_y_verificar(pid: str, nombre: str, expected: str, yt, api,
                        artist: str, title: str, duration, mac_path: str,
                        idx: dict, alias: dict[str, str], rev: dict[str, set[str]]) -> dict:
    antes, _ = pistas_de_playlist(pid, nombre, yt=yt, api=api)
    ok, how = agregar_a_playlist(pid, expected, yt=yt, api=api)
    if not ok:
        return {"ok": False, "collapsed": False, "how": how, "tracks": antes, "sacados": 0}
    time.sleep(2)
    despues, _ = pistas_de_playlist(pid, nombre, yt=yt, api=api)
    ver = verificar_alta(expected, antes, despues, artist, title, duration, mac_path, idx, alias, rev)
    if ver["ok"]:
        return {"ok": True, "collapsed": False, "how": how, "tracks": despues, "sacados": 0, **ver}
    nuevas = entradas_nuevas(antes, despues)
    sacados, err_saca = (0, "no había una entrada nueva que sacar (se fusionó con una que ya estaba)")
    if nuevas:
        sacados, err_saca = sacar_entradas(pid, nuevas, yt=yt, api=api)
    return {
        "ok": False,
        "collapsed": True,
        "how": how,
        "tracks": despues,
        "sacados": sacados,
        "saca": err_saca,
        **ver,
    }


def agregar_a_playlist(pid: str, vid: str, yt=None, api=None) -> tuple[bool, str]:
    if yt is not None:
        try:
            yt.add_playlist_items(pid, [vid], duplicates=False)
            return True, "ytmusicapi.add_playlist_items"
        except Exception as e:  # noqa: BLE001
            err_yt = sanitizar(e, 160)
    else:
        err_yt = "sin ytmusicapi"
    if api is not None:
        try:
            import urllib.error
            import urllib.request

            api.ensure()
            body = json.dumps({
                "snippet": {
                    "playlistId": pid,
                    "resourceId": {"kind": "youtube#video", "videoId": vid},
                }
            }).encode()
            url = "https://www.googleapis.com/youtube/v3/playlistItems?part=snippet"
            req = urllib.request.Request(
                url,
                data=body,
                headers={
                    "Authorization": "Bearer " + api.token["access_token"],
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=40) as r:
                r.read()
            return True, "Data API playlistItems.insert"
        except Exception as e:  # noqa: BLE001
            return False, sanitizar(f"{err_yt}; Data API {e}", 200)
    return False, err_yt


def preparar_archivo_para_subida(path: Path, caso: dict | None = None) -> Path:
    """Completa artista, álbum, año y carátula (y el comment ytm:<id> si hay id) antes de subir."""
    caso = caso or {}
    mac = caso.get("mac") or {}
    artist = (caso.get("artist") or mac.get("artist") or "").strip()
    title = (caso.get("title") or mac.get("title") or "").strip()
    album = (mac.get("album") or caso.get("album") or "").strip()
    year = (mac.get("year") or caso.get("year") or "").strip()
    vid = (caso.get("old_videoId") or mac.get("videoId") or caso.get("videoId") or "").strip()
    return ytm.asegurar_listo_para_subir(
        Path(path), artist=artist, title=title, album=album, year=year, video_id=vid,
        genre=(mac.get("genre") or caso.get("genre") or ""),
    )


def subir_archivo(path: Path, yt, caso: dict | None = None) -> tuple[str, str]:
    """Sube el archivo del Mac. Antes completa artista, álbum, año y carátula si faltan.
    Nunca sube un tema sin esos campos. Devuelve (videoId o '', error)."""
    if yt is None:
        return "", "no hay sesión ytmusicapi para subir"
    if not path.is_file():
        return "", "no está el archivo del Mac"
    try:
        path = preparar_archivo_para_subida(path, caso)
    except Exception as e:  # noqa: BLE001
        return "", sanitizar(e, 200)
    try:
        status = yt.upload_song(str(path))
    except Exception as e:  # noqa: BLE001
        return "", sanitizar(e, 200)
    msg = status if isinstance(status, str) else sanitizar(status, 120)
    # El id a veces viene en la respuesta; si no, se busca en la biblioteca de subidas.
    vid = ""
    if isinstance(status, dict):
        vid = (status.get("videoId") or status.get("id") or "").strip()
    if isinstance(status, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", status.strip()):
        vid = status.strip()
    if vid:
        return vid, ""
    nombre = path.stem
    for _intento in range(8):
        time.sleep(3)
        try:
            ups = yt.get_library_upload_songs(limit=50) or []
        except Exception:  # noqa: BLE001
            ups = []
        for t in ups:
            tvid = t.get("videoId") or ""
            tt = (t.get("title") or "").strip()
            if tvid and (_norm(tt) in _norm(nombre) or _norm(nombre) in _norm(tt) or _norm(tt) == _norm(nombre)):
                return tvid, ""
    return "", f"subida lanzada ({msg or 'ok'}) pero aún no aparece el videoId"


def detectar(por_pl: dict[str, dict], idx: dict, mapa: dict[str, tuple[str, str]],
             alias: dict[str, str], rev: dict[str, set[str]],
             estados: dict[str, dict], propias: set[str],
             catalogo: dict | None = None) -> list[dict]:
    """Arma los casos: muertas en lista, y faltantes del Mac cuyo video ya no existe.

    Las subidas propias nunca entran (ni como caso ni como aviso): la Data API
    no las ve y las confundiría con videos muertos o retirados.
    """
    casos: list[dict] = []
    vistos: set[tuple[str, str]] = set()
    repl = ids_reemplazadas()
    desc = ids_descartadas()
    catalogo = catalogo or {"ids": set(propias or ()), "claves": set()}

    def agregar(caso: dict) -> None:
        vid = (caso.get("old_videoId") or "").strip()
        if vid and (vid in repl or vid in desc):
            return
        key = (caso.get("playlistId") or "", vid or caso.get("path") or caso.get("title") or "")
        if key in vistos:
            return
        vistos.add(key)
        casos.append(caso)

    # 1) Entradas no disponibles / en gris / Deleted-Private que siguen en la lista
    for pid, pl in por_pl.items():
        nombre = pl.get("name") or pid
        for t in pl.get("tracks") or []:
            if not pista_muerta(t) and (t.get("videoId") or ""):
                continue
            if not pista_muerta(t) and not (t.get("videoId") or ""):
                # ítem sin id: solo si el título parece muerto o vacío
                if not titulo_vacio_o_muerto(t):
                    continue
            old = (t.get("videoId") or "").strip()
            mac = mac_para_muerta(t, pid, idx, mapa, alias, rev)
            artist_t = (t.get("artist") or (mac or {}).get("artist") or "").strip()
            title_t = (t.get("title") or (mac or {}).get("title") or "").strip()
            if es_subida_propia(old or (mac or {}).get("videoId") or "", artist_t, title_t,
                                catalogo=catalogo, alias=alias, rev=rev):
                continue
            agregar({
                "kind": "en_lista_muerta",
                "playlistId": pid,
                "playlist": nombre,
                "old_videoId": old,
                "title": (t.get("title") or (mac or {}).get("title") or "").strip(),
                "artist": (t.get("artist") or (mac or {}).get("artist") or "").strip(),
                "duration": t.get("duration") if t.get("duration") is not None else (mac or {}).get("duration"),
                "mac": mac,
                "path": (mac or {}).get("path") or "",
                "motivo": "isAvailable false o título Deleted/Private/unavailable",
            })

    # 2) En el Mac con id, no está en su lista (ni por alias): solo si el video ya no existe
    for r in idx["filas"]:
        dest = folder_a_playlist(r.get("folder") or "", mapa)
        if not dest:
            continue
        pid, nombre = dest
        vid = (r.get("videoId") or "").strip()
        if not vid:
            continue
        pl = por_pl.get(pid) or {"tracks": [], "name": nombre}
        if ya_en_lista(vid, pl.get("tracks") or [], alias, rev):
            continue
        if es_subida_propia(vid, r.get("artist") or "", r.get("title") or "",
                            catalogo=catalogo, alias=alias, rev=rev):
            continue
        # también en Videoteca: si falta solo ahí y el género la tiene, no es esta rama
        muertos = []
        vivos = []
        desconocidos = []
        ids_cat = catalogo.get("ids") or propias
        for v in ids_equiv(vid, alias, rev):
            st = estados.get(v)
            flag = es_video_muerto(st, v in ids_cat)
            if flag is True:
                muertos.append(v)
            elif flag is False:
                vivos.append(v)
            else:
                desconocidos.append(v)
        if vivos:
            agregar({
                "kind": "faltante_pero_viva",
                "playlistId": pid,
                "playlist": nombre,
                "old_videoId": vid,
                "title": r.get("title") or "",
                "artist": r.get("artist") or "",
                "duration": r.get("duration"),
                "mac": r,
                "path": r.get("path") or "",
                "motivo": "está en el Mac y no en la lista, pero el video sigue disponible; no se toca (podría ser un retiro a propósito)",
            })
            continue
        if not muertos and desconocidos:
            agregar({
                "kind": "faltante_sin_estado",
                "playlistId": pid,
                "playlist": nombre,
                "old_videoId": vid,
                "title": r.get("title") or "",
                "artist": r.get("artist") or "",
                "duration": r.get("duration"),
                "mac": r,
                "path": r.get("path") or "",
                "motivo": "está en el Mac y no en la lista; no pude confirmar si el video sigue vivo",
            })
            continue
        if muertos:
            agregar({
                "kind": "faltante_muerta",
                "playlistId": pid,
                "playlist": nombre,
                "old_videoId": vid,
                "title": r.get("title") or "",
                "artist": r.get("artist") or "",
                "duration": r.get("duration"),
                "mac": r,
                "path": r.get("path") or "",
                "motivo": "estaba en el Mac (con id) y el video ya no está disponible en YouTube",
            })
    return casos


def linea_log(caso: dict, accion: str) -> str:
    art = (caso.get("artist") or "").strip()
    tit = (caso.get("title") or "").strip()
    tema = f"{art} - {tit}".strip(" -") or caso.get("old_videoId") or caso.get("path") or "?"
    pl = caso.get("playlist") or ""
    pid = caso.get("playlistId") or ""
    if pl and ("http" in pl.casefold() or "bad request" in pl.casefold() or "invalid argument" in pl.casefold()):
        pl = pid
    elif pl and pid and pid not in pl:
        pl = f"{pl} [{pid}]"
    else:
        pl = pl or pid
    return f"{stamp()} · {pl} · {tema} · {accion}"


def _registrar_subida(rec: dict, caso: dict, artist: str, title: str, duration, path: Path,
                      new_id: str, pid: str, alias_pares: list, nuevas_subidas: list) -> None:
    rec["new_videoId"] = new_id
    if caso.get("old_videoId"):
        alias_pares.append((caso["old_videoId"], new_id))
    nuevas_subidas.append({
        "videoId": new_id,
        "artist": artist,
        "title": title,
        "album": (caso.get("mac") or {}).get("album") or "",
        "duration": parse_dur(duration),
        "playlists": [caso.get("playlist") or pid],
    })


def subir_y_agregar(caso: dict, artist: str, title: str, duration, path: Path,
                    pid: str, nombre: str, yt, api, idx, alias, rev,
                    dry: bool) -> dict:
    rec = dict(caso)
    rec["accion"] = "subida"
    if not path.is_file():
        rec["resultado"] = "no hay alternativa oficial usable y no encontré el archivo en el Mac"
        rec["log"] = linea_log(caso, "sin alternativa usable y sin archivo en el Mac")
        return rec
    if dry:
        rec["resultado"] = f"subiría el archivo del Mac ({path.name})"
        rec["log"] = linea_log(caso, f"subiría el archivo del Mac ({path.name})")
        return rec
    new_id, err = subir_archivo(path, yt, caso)
    rec["new_videoId"] = new_id
    if not new_id:
        rec["resultado"] = f"no pude subir: {err}"
        rec["log"] = linea_log(caso, f"falló la subida ({err})")
        return rec
    try:
        ytm.reescribir_comment_ytm(path, new_id, motivo="nueva subida propia")
        rec["match_id_actualizado"] = new_id
    except Exception as e:  # noqa: BLE001
        rec["match_id_error"] = sanitizar(e, 200)
    ver = agregar_y_verificar(
        pid, nombre, new_id, yt, api, artist, title, duration, str(path), idx, alias, rev,
    )
    rec["ok"] = bool(ver.get("ok"))
    rec["collapsed"] = bool(ver.get("collapsed"))
    if ver.get("ok"):
        rec["resultado"] = ver.get("how") or "subida agregada y verificada"
        rec["log"] = linea_log(caso, f"subida propia {new_id} (antes {caso.get('old_videoId') or 'sin id'}, no disponible)")
        rec["_alias"] = (caso.get("old_videoId") or "", new_id)
        rec["_subida"] = new_id
    elif ver.get("collapsed"):
        rec["resultado"] = (
            f"subida {new_id} pero al releer no quedó el id esperado ({ver.get('motivo')}); "
            f"saqué la entrada nueva ({ver.get('saca') or ver.get('sacados')})"
        )
        rec["log"] = linea_log(caso, f"la subida {new_id} no quedó verificada: {ver.get('motivo')}")
    else:
        rec["resultado"] = f"subida {new_id}, no pude agregar: {ver.get('how')}"
        rec["log"] = linea_log(caso, f"subida {new_id}, no pude agregarla a la lista")
    return rec


def aplicar_o_planear(casos: list[dict], yt, api, alias: dict[str, str], rev: dict[str, set[str]],
                      por_pl: dict[str, dict], browser: str | None, dry: bool,
                      limit: int | None, idx: dict | None = None) -> dict:
    recuperar = [c for c in casos if c["kind"] in {"en_lista_muerta", "faltante_muerta"}]
    flag = [c for c in casos if c["kind"] not in {"en_lista_muerta", "faltante_muerta"}]
    if limit is not None:
        recuperar = recuperar[: max(0, limit)]
    resultados = []
    pares_alias: list[tuple[str, str]] = []
    nuevas_subidas: list[dict] = []
    lineas_log: list[str] = []
    idx = idx or {"by_vid": {}, "filas": []}

    for caso in recuperar:
        artist = caso.get("artist") or (caso.get("mac") or {}).get("artist") or ""
        title = caso.get("title") or (caso.get("mac") or {}).get("title") or ""
        if titulo_vacio_o_muerto({"title": title}):
            title = (caso.get("mac") or {}).get("title") or title
            artist = (caso.get("mac") or {}).get("artist") or artist
        duration = caso.get("duration")
        if duration is None:
            duration = (caso.get("mac") or {}).get("duration")
        path = Path(caso.get("path") or (caso.get("mac") or {}).get("path") or "")
        excluir = ids_equiv(caso.get("old_videoId") or "", alias, rev)
        alt = buscar_alternativa(
            artist, title, duration, excluir, yt=yt, browser=browser,
            idx=idx, mac_path=str(path) if path else "", alias=alias, rev=rev,
        )
        rec = dict(caso)
        pid = caso["playlistId"]
        nombre = caso.get("playlist") or pid
        tracks = (por_pl.get(pid) or {}).get("tracks") or []
        ir_a_subida = False
        motivo_subida = ""

        if alt:
            new_id = alt["videoId"]
            otro = mac_otra_version_del_id(
                new_id, artist, title, duration, str(path) if path else "", idx, alias, rev,
            )
            if otro:
                ir_a_subida = True
                motivo_subida = (
                    f"la alternativa {new_id} es el id de otra versión del Mac "
                    f"({Path((otro.get('path') or '')).name or otro.get('title')})"
                )
            else:
                rec["accion"] = "alternativa"
                rec["new_videoId"] = new_id
                rec["via"] = alt.get("via") or ""
                rec["alt_title"] = alt.get("title") or ""
                rec["alt_artist"] = _artista_de(alt)
                ya = ya_en_lista(new_id, tracks, alias, rev)
                if dry:
                    if ya:
                        rec["resultado"] = "ya estaba en la lista (anotaría el alias; al aplicar se relee para confirmar)"
                        rec["log"] = linea_log(
                            caso,
                            f"alternativa oficial {new_id} (antes {caso.get('old_videoId') or 'sin id'}; ya estaba en la lista)",
                        )
                    else:
                        rec["resultado"] = (
                            "agregaría la alternativa oficial y reelería la lista; "
                            "si YouTube Music la aplasta a otra versión, la sacaría y subiría el archivo del Mac"
                        )
                        rec["log"] = linea_log(
                            caso,
                            f"alternativa oficial {new_id} (antes {caso.get('old_videoId') or 'sin id'}, no disponible; al aplicar se verifica que no se aplaste)",
                        )
                    lineas_log.append(rec["log"])
                elif ya:
                    rec["resultado"] = "ya estaba en la lista; anoté el alias"
                    rec["ok"] = True
                    if caso.get("old_videoId") and new_id != caso.get("old_videoId"):
                        pares_alias.append((caso["old_videoId"], new_id))
                    rec["log"] = linea_log(
                        caso,
                        f"alternativa oficial {new_id} (antes {caso.get('old_videoId') or 'sin id'}; ya estaba en la lista)",
                    )
                    lineas_log.append(rec["log"])
                else:
                    ver = agregar_y_verificar(
                        pid, nombre, new_id, yt, api, artist, title, duration,
                        str(path) if path else "", idx, alias, rev,
                    )
                    rec["ok"] = bool(ver.get("ok"))
                    rec["collapsed"] = bool(ver.get("collapsed"))
                    if ver.get("ok"):
                        rec["resultado"] = ver.get("how") or "alternativa agregada y verificada"
                        if caso.get("old_videoId") and new_id != caso.get("old_videoId"):
                            pares_alias.append((caso["old_videoId"], new_id))
                        rec["log"] = linea_log(
                            caso,
                            f"alternativa oficial {new_id} (antes {caso.get('old_videoId') or 'sin id'}, no disponible; verificada)",
                        )
                        lineas_log.append(rec["log"])
                    else:
                        ir_a_subida = True
                        motivo_subida = ver.get("motivo") or "la alternativa no quedó verificada"
                        rec["resultado_previo"] = motivo_subida
                        rec["saca"] = ver.get("saca") or ""
        else:
            ir_a_subida = True
            motivo_subida = "no hay alternativa oficial de la misma canción (±3 s)"

        if ir_a_subida:
            sub = subir_y_agregar(
                caso, artist, title, duration, path, pid, nombre, yt, api, idx, alias, rev, dry,
            )
            if motivo_subida and sub.get("accion") == "subida":
                if dry:
                    sub["resultado"] = f"{motivo_subida}; {sub.get('resultado')}"
                    if "subiría el archivo" in (sub.get("log") or ""):
                        sub["log"] = linea_log(caso, f"{motivo_subida}; subiría el archivo del Mac ({path.name if path else '?'})")
                elif sub.get("_subida") or sub.get("new_videoId"):
                    prefix = f"{motivo_subida}; "
                    sub["resultado"] = prefix + (sub.get("resultado") or "")
            rec = sub
            if rec.get("_alias") and rec["_alias"][0] and rec["_alias"][1]:
                pares_alias.append(rec["_alias"])
            if rec.get("_subida"):
                _registrar_subida(rec, caso, artist, title, duration, path, rec["_subida"], pid, pares_alias, nuevas_subidas)
                # _alias already appended; _registrar also appends alias — avoid double
                if rec.get("_alias") in pares_alias:
                    # _registrar_subida also adds alias; remove the extra from _alias if duplicated at end
                    pass
            lineas_log.append(rec["log"])

        rec.pop("_alias", None)
        rec.pop("_subida", None)
        resultados.append(rec)

    # Evitar alias duplicados si _registrar y _alias coincidieron
    vistos_a = set()
    pares_limpios: list[tuple[str, str]] = []
    for a, b in pares_alias:
        if not a or not b or a == b or (a, b) in vistos_a:
            continue
        vistos_a.add((a, b))
        pares_limpios.append((a, b))
    pares_alias = pares_limpios

    escritos_log = append_log(lineas_log, dry)
    alias_path = subidas_path = None
    if not dry:
        alias_path = releer_y_escribir_alias(pares_alias)
        subidas_path = releer_y_escribir_subidas(nuevas_subidas)

    return {
        "recuperar": resultados,
        "flag": flag,
        "alias": pares_alias,
        "subidas": nuevas_subidas,
        "logs": lineas_log,
        "log_paths": [str(p) for p in escritos_log],
        "alias_path": str(alias_path) if alias_path else "",
        "subidas_path": str(subidas_path) if subidas_path else "",
    }


def resumen_texto(fuente: str, casos_info: dict, dry: bool) -> str:
    recs = casos_info.get("recuperar") or []
    flags = casos_info.get("flag") or []
    dups = casos_info.get("duplicados") or []
    n_alt = sum(1 for r in recs if r.get("accion") == "alternativa")
    n_up = sum(1 for r in recs if r.get("accion") == "subida")
    n_col = sum(1 for r in recs if r.get("collapsed"))
    n_flag_viva = sum(1 for f in flags if f.get("kind") == "faltante_pero_viva")
    n_flag_desc = sum(1 for f in flags if f.get("kind") == "faltante_sin_estado")
    modo = "dry-run (no escribí nada)" if dry else "aplicado"
    lineas = [
        f"Recuperación YTM ({modo}) · {stamp()}",
        f"Fuente: {fuente}",
        f"A recuperar: {len(recs)} · alternativas: {n_alt} · subidas: {n_up} · aplastadas: {n_col}",
        f"Solo aviso (video vivo, no está en la lista): {n_flag_viva} · sin estado: {n_flag_desc}",
        f"VideoId repetidos en una misma lista: {len(dups)}",
        "El Mac no se toca: ningún archivo ni pista de Music.app se borra ni se mueve.",
        "Las entradas muertas en YouTube Music se dejan (no se sacan), salvo una alta nueva que YouTube Music haya aplastado a otra versión.",
    ]
    if recs:
        lineas.append("Recuperaciones:")
        for r in recs:
            lineas.append("  - " + (r.get("log") or linea_log(r, r.get("resultado") or r.get("accion") or "")))
    if dups:
        lineas.append("Duplicados en listas (solo aviso, no se borran):")
        for d in dups[:40]:
            macs = ", ".join(d.get("mac_files") or [])
            extra = f" · Mac: {macs}" if macs else ""
            lineas.append(f"  - {d.get('playlist')}: {d.get('videoId')} × {d.get('count')}{extra}")
        if len(dups) > 40:
            lineas.append(f"  - … y {len(dups) - 40} más")
    if n_flag_viva and n_flag_viva <= 30:
        lineas.append("Avisos (no se tocan):")
        for f in flags:
            if f.get("kind") != "faltante_pero_viva":
                continue
            art = (f.get("artist") or "").strip()
            tit = (f.get("title") or "").strip()
            lineas.append(f"  - {f.get('playlist')}: {art} - {tit} ({f.get('old_videoId')})")
    elif n_flag_viva:
        lineas.append(f"Avisos (no se tocan): {n_flag_viva} canciones del Mac no están en su lista y el video sigue vivo.")
    return "\n".join(lineas)


def correr(dry: bool = True, music: Path | None = None, browser: str | None = None,
           limit: int | None = None, escribir_datos: bool | None = None,
           log_print: bool = True, aplicar_ids: list[str] | None = None) -> dict:
    if sys.platform != "darwin":
        raise RuntimeError("este script corre en el Mac de Gianca")
    music = music or Path.home() / "Music"
    if escribir_datos is None:
        escribir_datos = not dry
    dry = dry or not escribir_datos

    yt = abrir_ytmusic()
    por_pl, fuente, api = listar_playlists_vivas(yt)
    if yt is None:
        fuente += "; ytmusicapi no autenticó (si hay que subir, fallará; la búsqueda puede ir por yt-dlp)"

    alias, rev = cargar_alias_par()
    filas = escanear_biblioteca(music)
    idx = indexar_mac(filas, alias, rev)
    mapa = mapa_carpeta_playlist()
    try:
        nuevas_reg = refrescar_registro_subidas(filas, yt, mapa)
    except OSError:
        nuevas_reg = []
    catalogo = cargar_catalogo_subidas(yt)
    propias = set(catalogo.get("ids") or ids_subidas())
    if nuevas_reg:
        fuente += (
            f"; registré {len(nuevas_reg)} subida(s) propia(s) que faltaban en "
            "subidas_propias.json"
        )

    ids_a_probar: list[str] = []
    for r in filas:
        dest = folder_a_playlist(r.get("folder") or "", mapa)
        vid = (r.get("videoId") or "").strip()
        if not dest or not vid:
            continue
        if es_subida_propia(vid, r.get("artist") or "", r.get("title") or "",
                            catalogo=catalogo, alias=alias, rev=rev):
            continue
        pl = por_pl.get(dest[0]) or {"tracks": []}
        if not ya_en_lista(vid, pl.get("tracks") or [], alias, rev):
            ids_a_probar.extend(ids_equiv(vid, alias, rev))
    for pl in por_pl.values():
        for t in pl.get("tracks") or []:
            if pista_muerta(t) and t.get("videoId"):
                if es_subida_propia(t.get("videoId") or "", t.get("artist") or "",
                                    t.get("title") or "", catalogo=catalogo,
                                    alias=alias, rev=rev):
                    continue
                ids_a_probar.append(t["videoId"])

    estados = videos_estado(api, ids_a_probar)
    casos = detectar(por_pl, idx, mapa, alias, rev, estados, propias, catalogo=catalogo)
    if aplicar_ids:
        ped = {v.strip() for v in aplicar_ids if v and v.strip()}
        casos = [c for c in casos if (c.get("old_videoId") or "").strip() in ped]
    dups = duplicados_en_listas(por_pl, idx, alias, rev)
    info = aplicar_o_planear(casos, yt, api, alias, rev, por_pl, browser, dry, limit, idx=idx)
    info["fuente"] = fuente
    info["duplicados"] = dups
    info["n_mac"] = len(filas)
    info["n_listas"] = sum(1 for p in por_pl.values() if p.get("tracks") is not None)
    info["n_pistas"] = sum(len(p.get("tracks") or []) for p in por_pl.values())
    try:
        info["pendientes"] = str(escribir_pendientes(info, fuente))
    except OSError as e:
        info["pendientes"] = ""
        info["resumen"] = (info.get("resumen") or "") + f"\nPendientes no escritos: {sanitizar(e, 120)}"
    info["resumen"] = resumen_texto(fuente, info, dry)
    if log_print:
        print(info["resumen"], flush=True)
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="Detecta y busca alternativas; no escribe ni sube")
    ap.add_argument("--limit", type=int, default=None, help="Máximo de recuperaciones a procesar")
    ap.add_argument("--dest", default=str(Path.home() / "Music"), help="Raíz de ~/Music")
    ap.add_argument("--cookies-from-browser", dest="browser", default="", help="chrome, safari, brave o firefox")
    ap.add_argument("--aplicar", nargs="*", default=None, metavar="ID",
                    help="Aplica recuperaciones. Sin IDs: todos los casos. Con IDs: solo esos videoId.")
    a = ap.parse_args()
    dry = a.dry_run or a.aplicar is None
    try:
        correr(dry=dry, music=Path(a.dest), browser=a.browser or None, limit=a.limit,
               aplicar_ids=(a.aplicar or None) if a.aplicar is not None else None)
    except Exception as e:  # noqa: BLE001
        print(sanitizar(e, 400), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
