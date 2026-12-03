#!/usr/bin/env python3
"""Confirmaciones bilaterales de borrado entre el Mac y YouTube Music.

Nunca borra un archivo ni saca una canción de una lista por su cuenta.
Videoteca Downloader pregunta, y este módulo ejecuta la acción que elijas.
Cero cuota de YouTube Data API: usa ytmusicapi con la sesión local.

Uso interno (lo llaman 🌌 Videoteca Original y descargar_faltantes.py). También:
  python3 confirmar_borrados.py --self-test   # solo archivos dummy, no toca tu música
  python3 confirmar_borrados.py --detectar-finder [--dry-run]   # anota las borradas desde el Finder
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



TZ = ZoneInfo("Australia/Brisbane")
NEO = _dd()
DB_PATH = Path.home() / "Library" / "Application Support" / "Videoteca" / "videoteca.db"
BORRADAS = NEO / "borradas_mac.json"
RETIRADAS = NEO / "retiradas_pendientes.json"
LIBRARY_JSON = NEO / "ytmusic_library.json"
INDICE_CACHE = NEO / "indice_local_cache.json"
SUBIDAS = NEO / "subidas_propias.json"
REFRESH_FLAG = NEO / "videoteca_refresh.flag"
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
AUDIO = {".m4a", ".mp3", ".aac", ".flac", ".wav", ".alac", ".aiff", ".ogg"}

FEAT_TAIL = re.compile(
    r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|con)\s+.+$",
    re.I,
)
NOISE_PARENS = re.compile(
    r"""\s*[\(\[]\s*(
        official(\s*music)?\s*(video|audio)
        | official | lyric(s)?(\s*video)? | visualizer | audio
        | video(\s*oficial)? | music\s*video | hq | hd | 4k
        | remaster(ed)? | explicit | radio\s*edit
    )\s*[\)\]]""",
    re.I | re.X,
)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def _fold(s: str) -> str:
    s = "".join(
        c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn"
    )
    s = s.casefold()
    s = re.sub(r"[^\w\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title(s: str) -> str:
    s = NOISE_PARENS.sub("", s or "")
    s = FEAT_TAIL.sub("", s)
    return _fold(s)


def clean_artist(s: str) -> str:
    s = FEAT_TAIL.sub("", s or "")
    return _fold(s)


def clave(artist: str, title: str) -> str:
    a, t = clean_artist(artist), clean_title(title)
    if not a or not t:
        return ""
    return f"{a}|{t}"


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp)
    try:
        with open(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        tmp_path.replace(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def cargar_json(path: Path, default=None):
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return default if default is not None else {}


def _items_de(path: Path) -> list[dict]:
    data = cargar_json(path, default={"items": []})
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        items = data.get("items")
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict)]
    return []


def _guardar_items(path: Path, items: list[dict]) -> None:
    atomic_write_json(path, {"updated": now_iso(), "items": items})


def cargar_borradas() -> list[dict]:
    return _items_de(BORRADAS)


def guardar_borradas(items: list[dict]) -> None:
    _guardar_items(BORRADAS, items)


def cargar_retiradas() -> list[dict]:
    return _items_de(RETIRADAS)


def guardar_retiradas(items: list[dict]) -> None:
    _guardar_items(RETIRADAS, items)


def video_id_ok(vid) -> str:
    v = str(vid or "").strip()
    return v if VIDEO_ID_RE.match(v) else ""


def marcar_refresh() -> None:
    try:
        REFRESH_FLAG.write_text(now_iso() + "\n", encoding="utf-8")
    except OSError:
        pass


def indice_por_path() -> dict[str, dict]:
    data = cargar_json(INDICE_CACHE, default={})
    out: dict[str, dict] = {}
    if not isinstance(data, dict):
        return out
    for key, val in data.items():
        if not isinstance(val, list) or len(val) < 6:
            continue
        path = nfc(str(key))
        vid = val[5] if isinstance(val[5], str) else ""
        artist = val[2] if len(val) > 2 and isinstance(val[2], str) else ""
        title = val[3] if len(val) > 3 and isinstance(val[3], str) else ""
        album = val[6] if len(val) > 6 and isinstance(val[6], str) else ""
        out[path] = {
            "videoId": video_id_ok(vid),
            "artist": artist,
            "title": title,
            "album": album,
        }
    return out


def ids_en_ytm() -> tuple[set[str], dict[str, str], list[dict]]:
    """videoIds actuales en playlists YTM, clave artist|title → videoId, y likes."""
    data = cargar_json(LIBRARY_JSON, default={})
    ids: set[str] = set()
    claves: dict[str, str] = {}
    if not isinstance(data, dict):
        return ids, claves, []
    playlists = data.get("playlists") or []
    itens = playlists.values() if isinstance(playlists, dict) else playlists
    for pl in itens:
        if not isinstance(pl, dict):
            continue
        for t in pl.get("tracks") or []:
            if not isinstance(t, dict):
                continue
            vid = video_id_ok(t.get("videoId"))
            if vid:
                ids.add(vid)
            k = clave(artista_de(t), t.get("title") or "")
            if k and vid:
                claves[k] = vid
    liked = data.get("liked") or data.get("likes") or []
    if isinstance(liked, dict):
        liked = liked.get("tracks") or []
    liked_list = [t for t in liked if isinstance(t, dict)] if isinstance(liked, list) else []
    for t in liked_list:
        vid = video_id_ok(t.get("videoId"))
        if vid:
            ids.add(vid)
        k = clave(artista_de(t), t.get("title") or "")
        if k and vid:
            claves[k] = vid
    return ids, claves, liked_list


def artista_de(t: dict) -> str:
    ar = t.get("artist") or t.get("artists") or t.get("channelTitle") or ""
    if isinstance(ar, list):
        names = []
        for a in ar:
            if isinstance(a, dict):
                names.append(str(a.get("name") or a.get("artist") or ""))
            else:
                names.append(str(a))
        ar = ", ".join(x for x in names if x)
    return str(ar or "")


def ids_subidas_propias() -> set[str]:
    data = cargar_json(SUBIDAS, default={})
    out: set[str] = set()
    if isinstance(data, dict):
        raw = data.get("ids") or data.get("videoIds") or data.get("items") or []
        if isinstance(raw, dict):
            raw = raw.keys()
        for v in raw:
            if isinstance(v, dict):
                vid = video_id_ok(v.get("videoId") or v.get("id"))
            else:
                vid = video_id_ok(v)
            if vid:
                out.add(vid)
    elif isinstance(data, list):
        for v in data:
            vid = video_id_ok(v if not isinstance(v, dict) else (v.get("videoId") or v.get("id")))
            if vid:
                out.add(vid)
    return out


def resolver_videoid(path: str = "", title: str = "", artist: str = "", video_id: str = "") -> str:
    vid = video_id_ok(video_id)
    if vid:
        return vid
    idx = indice_por_path()
    rec = idx.get(nfc(path))
    if rec and rec.get("videoId"):
        return rec["videoId"]
    k = clave(artist, title)
    if k:
        for rec in idx.values():
            if rec.get("videoId") and clave(rec.get("artist") or "", rec.get("title") or "") == k:
                return rec["videoId"]
        _ids, claves, _ = ids_en_ytm()
        if k in claves:
            return claves[k]
    return ""


def _mismo(item: dict, other: dict) -> bool:
    a = video_id_ok(item.get("videoId"))
    b = video_id_ok(other.get("videoId"))
    if a and b and a == b:
        return True
    pa, pb = nfc(str(item.get("path") or "")), nfc(str(other.get("path") or ""))
    if pa and pb and pa == pb:
        return True
    ia, ib = str(item.get("id") or ""), str(other.get("id") or "")
    if ia and ib and ia == ib:
        return True
    ka = clave(item.get("artist") or "", item.get("title") or "")
    kb = clave(other.get("artist") or "", other.get("title") or "")
    return bool(ka and kb and ka == kb)


def registrar_borrada_mac(item: dict) -> dict:
    """Anota una canción borrada en el Mac. No toca YouTube Music."""
    items = cargar_borradas()
    rec = {
        "id": str(item.get("id") or uuid.uuid4()),
        "path": nfc(str(item.get("path") or "")),
        "title": item.get("title") or "",
        "artist": item.get("artist") or "",
        "album": item.get("album") or "",
        "videoId": resolver_videoid(
            item.get("path") or "",
            item.get("title") or "",
            item.get("artist") or "",
            item.get("videoId") or "",
        ),
        "deleted_at": item.get("deleted_at") or now_iso(),
        "status": item.get("status") or "pending",
    }
    replaced = False
    for i, old in enumerate(items):
        if _mismo(rec, old):
            # No pises una decisión ya tomada (keep_ytm / removed_ytm).
            if old.get("status") in {"keep_ytm", "removed_ytm"} and rec["status"] == "pending":
                rec = {**rec, "status": old.get("status"), "id": old.get("id") or rec["id"]}
            else:
                rec["id"] = old.get("id") or rec["id"]
            items[i] = {**old, **rec}
            replaced = True
            break
    if not replaced:
        items.append(rec)
    guardar_borradas(items)
    return rec


MAX_BORRADAS_FINDER = 150  # más que esto de golpe huele a disco desmontado: no se anota nada


def _suelta(s: str) -> str:
    """Clave suelta: sin (…) ni […], sin feat., sin tildes ni signos. Sirve para notar que un
    tema sigue en el Mac aunque lo hayan reemplazado por otra copia u otro nombre."""
    s = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", s or "")
    s = FEAT_TAIL.sub("", s)
    return _fold(s)


def _sigue_en_mac(textos: list[str], vivas: set[str]) -> bool:
    for t in textos:
        k = _suelta(t)
        if not k:
            continue
        if k in vivas:
            return True
        if len(k) >= 12 and " " in k:
            for v in vivas:
                if len(v) >= 12 and " " in v and (v in k or k in v):
                    return True
    return False


def _audios_en_disco(music: Path) -> list[Path]:
    import os
    out: list[Path] = []
    if not music.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(music):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and not (d == "Music" and Path(dirpath) == music)]
        for fn in filenames:
            if not fn.startswith(".") and Path(fn).suffix.lower() in AUDIO:
                out.append(Path(dirpath) / fn)
    return out


def detectar_borradas_finder(music: Path | None = None, existentes: list[Path] | None = None,
                             dry: bool = False) -> list[dict]:
    """Canciones que estaban en el inventario del Mac (indice_local_cache.json) y ya no están
    en el disco porque las borraste desde el Finder (o fuera de Videoteca).

    Las anota en borradas_mac.json como pendientes (origen "finder") para que aparezcan en
    Downloader → Borradas en Mac, y así descargar_faltantes.py no las vuelve a bajar.
    Si solo cambiaron de carpeta o de nombre (mismo archivo, mismo videoId o mismo tema en
    otra ruta), no se anotan. Nunca toca YouTube Music ni borra nada.
    """
    music = music or (Path.home() / "Music")
    if not music.is_dir():
        return []
    cache = cargar_json(INDICE_CACHE, default={})
    if not isinstance(cache, dict) or not cache:
        return []
    disco = existentes if existentes is not None else _audios_en_disco(music)
    rutas_vivas = {nfc(str(x)) for x in disco}
    nombres_vivos = {nfc(x.name).casefold() for x in disco}
    claves_vivas: set[str] = set()
    ids_vivos: set[str] = set()
    sueltas_vivas: set[str] = {_suelta(nfc(x.stem)) for x in disco} - {""}
    for x in disco:
        stem = nfc(x.stem)
        if " - " in stem:
            a, t = stem.split(" - ", 1)
            k = clave(a, t)
            if k:
                claves_vivas.add(k)
    for ruta, val in cache.items():
        if nfc(ruta) in rutas_vivas and isinstance(val, list) and len(val) >= 6:
            vid = video_id_ok(val[5])
            if vid:
                ids_vivos.add(vid)
            k = clave(str(val[2] or ""), str(val[3] or ""))
            if k:
                claves_vivas.add(k)
            sv = _suelta(f"{val[2] or ''} {val[3] or ''}")
            if sv:
                sueltas_vivas.add(sv)
    raiz = nfc(str(music)) + "/"
    candidatas: list[dict] = []
    for ruta, val in cache.items():
        r = nfc(ruta)
        if not r.startswith(raiz) or r in rutas_vivas or not isinstance(val, list) or len(val) < 6:
            continue
        if Path(r).exists():
            continue
        if nfc(Path(r).name).casefold() in nombres_vivos:
            continue  # la moviste de carpeta
        vid = video_id_ok(val[5])
        if vid and vid in ids_vivos:
            continue
        artist, title = str(val[2] or ""), str(val[3] or "")
        if not (artist and title) and " - " in Path(r).stem:
            artist, title = Path(r).stem.split(" - ", 1)
        if not vid and not artist:
            continue  # sin videoId ni artista no hay cómo cruzarla con YouTube Music
        k = clave(artist, title)
        if k and k in claves_vivas:
            continue  # sigue en el Mac con otro nombre
        if _sigue_en_mac([Path(r).stem, f"{artist} {title}"], sueltas_vivas):
            continue  # la reemplazaste por otra copia del mismo tema
        candidatas.append({
            "path": r, "title": title or Path(r).stem, "artist": artist,
            "album": str(val[6] or "") if len(val) > 6 else "", "videoId": vid,
        })
    if not candidatas or len(candidatas) > MAX_BORRADAS_FINDER:
        return []
    items = cargar_borradas()
    nuevas: list[dict] = []
    for c in candidatas:
        if any(_mismo(c, old) for old in items):
            continue  # ya anotada (pendiente, sacada o mantenida): no se vuelve a preguntar
        rec = {
            "id": str(uuid.uuid4()),
            "path": c["path"], "title": c["title"], "artist": c["artist"], "album": c["album"],
            "videoId": c["videoId"] or resolver_videoid(c["path"], c["title"], c["artist"], ""),
            "deleted_at": now_iso(), "status": "pending", "origen": "finder",
        }
        items.append(rec)
        nuevas.append(rec)
    if nuevas and not dry:
        guardar_borradas(items)
    return nuevas


def bloqueos_descarga() -> tuple[set[str], set[str]]:
    """videoIds y claves artist|title que nunca se deben volver a bajar.

    Incluye pendientes y las marcadas como 'keep_ytm' (siguen en YTM a propósito).
    """
    ids: set[str] = set()
    claves: set[str] = set()
    for it in cargar_borradas():
        status = it.get("status") or "pending"
        if status not in {"pending", "keep_ytm"}:
            continue
        vid = video_id_ok(it.get("videoId"))
        if vid:
            ids.add(vid)
        k = clave(it.get("artist") or "", it.get("title") or "")
        if k:
            claves.add(k)
    return ids, claves


def esta_bloqueada_para_descarga(rec: dict) -> bool:
    ids, claves = bloqueos_descarga()
    vid = video_id_ok(rec.get("videoId"))
    if vid and vid in ids:
        return True
    k = clave(rec.get("artist") or rec.get("artist_yt") or "", rec.get("title") or rec.get("title_yt") or "")
    return bool(k and k in claves)


def pendientes_borradas_mac() -> list[dict]:
    """Pendientes que todavía están en alguna playlist de YouTube Music."""
    ytm_ids, ytm_claves, _ = ids_en_ytm()
    out = []
    for it in cargar_borradas():
        if (it.get("status") or "pending") != "pending":
            continue
        vid = video_id_ok(it.get("videoId"))
        k = clave(it.get("artist") or "", it.get("title") or "")
        if vid and vid in ytm_ids:
            out.append(it)
        elif k and k in ytm_claves:
            it = {**it, "videoId": it.get("videoId") or ytm_claves[k]}
            out.append(it)
    return out


def ids_keep_mac() -> tuple[set[str], set[str], set[str]]:
    ids, claves, paths = set(), set(), set()
    for it in cargar_retiradas():
        if it.get("status") != "keep_mac":
            continue
        vid = video_id_ok(it.get("videoId"))
        if vid:
            ids.add(vid)
        k = clave(it.get("artist") or "", it.get("title") or "")
        if k:
            claves.add(k)
        p = nfc(str(it.get("path") or ""))
        if p:
            paths.add(p)
    return ids, claves, paths


def registrar_retirada_ytm(item: dict) -> dict | None:
    """Anota una canción que salió de YouTube Music y sigue en el Mac. No borra nada."""
    propias = ids_subidas_propias()
    vid = video_id_ok(item.get("videoId"))
    if vid and vid in propias:
        return None
    keep_ids, keep_claves, keep_paths = ids_keep_mac()
    path = nfc(str(item.get("path") or ""))
    k = clave(item.get("artist") or "", item.get("title") or "")
    if (vid and vid in keep_ids) or (k and k in keep_claves) or (path and path in keep_paths):
        return None
    # Si ya la borró en el Mac, no preguntes otra vez.
    for b in cargar_borradas():
        if _mismo(item, b):
            return None
    rec = {
        "id": str(item.get("id") or uuid.uuid4()),
        "path": path,
        "title": item.get("title") or "",
        "artist": item.get("artist") or "",
        "album": item.get("album") or "",
        "videoId": vid,
        "detected_at": item.get("detected_at") or now_iso(),
        "status": "pending",
        "motivo": item.get("motivo") or "",
    }
    items = cargar_retiradas()
    for i, old in enumerate(items):
        if _mismo(rec, old):
            if old.get("status") in {"keep_mac", "trashed"}:
                return old
            rec["id"] = old.get("id") or rec["id"]
            items[i] = {**old, **rec, "status": old.get("status") or "pending"}
            guardar_retiradas(items)
            return items[i]
    items.append(rec)
    guardar_retiradas(items)
    return rec


def pendientes_retiradas_ytm() -> list[dict]:
    out = []
    for it in cargar_retiradas():
        if (it.get("status") or "pending") != "pending":
            continue
        path = Path(nfc(str(it.get("path") or "")))
        if path.is_file() or not str(it.get("path") or ""):
            out.append(it)
    return out


def counts() -> dict:
    b = pendientes_borradas_mac()
    r = pendientes_retiradas_ytm()
    return {
        "n_borradas_mac": len(b),
        "n_retiradas_ytm": len(r),
        "borradas_mac": b,
        "retiradas_ytm": r,
    }


def _buscar_item(items: list[dict], ident: str) -> dict | None:
    ident = str(ident or "").strip()
    if not ident:
        return None
    for it in items:
        if str(it.get("id") or "") == ident:
            return it
        if video_id_ok(it.get("videoId")) and video_id_ok(it.get("videoId")) == video_id_ok(ident):
            return it
    return None


def _actualizar(path: Path, ident: str, status: str, extra: dict | None = None) -> dict | None:
    items = _items_de(path)
    it = _buscar_item(items, ident)
    if not it:
        return None
    it["status"] = status
    it["resolved_at"] = now_iso()
    if extra:
        it.update(extra)
    for i, old in enumerate(items):
        if _mismo(old, it) or str(old.get("id") or "") == str(it.get("id") or ""):
            items[i] = it
            break
    _guardar_items(path, items)
    return it


def abrir_ytmusic():
    # 1) Sesión local del navegador (cookies, sin cuota); 2) respaldo Google Cloud (OAuth).
    try:
        import sesion_ytm as _ses
        _yt = _ses.ytmusic_local()
        if _yt is not None:
            return _yt
    except Exception:  # noqa: BLE001
        pass
    token = NEO / "ytm_oauth.json"
    client = NEO / "ytm_client_secret.json"

    def ok(p: Path) -> bool:
        try:
            with p.open(encoding="utf-8") as fh:
                d = json.load(fh)
            return isinstance(d, dict) and bool(d)
        except (OSError, json.JSONDecodeError):
            return False

    if not ok(token) or not ok(client):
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


def _playlists_con(vid: str) -> list[tuple[str, str]]:
    data = cargar_json(LIBRARY_JSON, default={})
    out: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return out
    playlists = data.get("playlists") or []
    itens = playlists.values() if isinstance(playlists, dict) else playlists
    for pl in itens:
        if not isinstance(pl, dict):
            continue
        pid = str(pl.get("playlistId") or pl.get("id") or "").strip()
        if not pid:
            continue
        for t in pl.get("tracks") or []:
            if isinstance(t, dict) and video_id_ok(t.get("videoId")) == vid:
                out.append((pid, pl.get("name") or pid))
                break
    return out


def _quitar_de_library(vid: str) -> None:
    """Refleja en ytmusic_library.json que el tema ya salió de YouTube Music."""
    data = cargar_json(LIBRARY_JSON, default={})
    if not isinstance(data, dict):
        return
    cambio = False
    for pl in data.get("playlists") or []:
        if isinstance(pl, dict):
            antes = len(pl.get("tracks") or [])
            pl["tracks"] = [t for t in pl.get("tracks") or [] if not (isinstance(t, dict) and video_id_ok(t.get("videoId")) == vid)]
            cambio = cambio or len(pl["tracks"]) != antes
    if cambio:
        atomic_write_json(LIBRARY_JSON, data)


def sacar_de_ytm(ident: str, dry: bool = False) -> dict:
    """Saca la canción de las playlists de YouTube Music y quita el Me gusta si lo tenía."""
    items = cargar_borradas()
    it = _buscar_item(items, ident)
    if not it:
        return {"ok": False, "error": "No encontré esa canción."}
    vid = video_id_ok(it.get("videoId")) or resolver_videoid(
        it.get("path") or "", it.get("title") or "", it.get("artist") or "", ""
    )
    if not vid:
        return {"ok": False, "error": "No pude ubicar esa canción en YouTube Music."}
    if dry:
        return {"ok": True, "dry_run": True, "videoId": vid, "item": it}
    import sesion_ytm as ses
    if ses.metodo() == "ninguna":
        return {"ok": False, "error": "No pude conectar con tu sesión de YouTube Music."}
    errores: list[str] = []
    sacadas = 0
    for pid, _nombre in _playlists_con(vid):
        try:
            n_ok, errs = ses.quitar(pid, {vid})
        except Exception as e:  # noqa: BLE001
            errores.append(type(e).__name__)
            continue
        sacadas += n_ok
        errores.extend(errs)
    if errores:
        # Sin red o sesión caída: queda pendiente en borradas_mac.json (Downloader → Borradas en Mac).
        return {"ok": False, "error": "No pude sacarla de YouTube Music.", "item": it}
    yt = ses.ytmusic_local()
    try:
        if yt is not None:
            yt.rate_song(vid, "INDIFFERENT")
    except Exception:  # noqa: BLE001
        pass
    _quitar_de_library(vid)
    _actualizar(BORRADAS, str(it.get("id") or vid), "removed_ytm", {"removed_count": sacadas})
    return {"ok": True, "removed_count": sacadas, "item": it}


def mantener_en_ytm(ident: str) -> dict:
    it = _actualizar(BORRADAS, ident, "keep_ytm")
    if not it:
        return {"ok": False, "error": "No encontré esa canción."}
    return {"ok": True, "item": it}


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


def quitar_de_videoteca(path: str) -> int:
    """Borra el registro del tema en videoteca.db. No toca el archivo."""
    p = nfc(path)
    if not p or not DB_PATH.is_file():
        return 0
    conn = sqlite3.connect(str(DB_PATH), timeout=8)
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        cur = conn.execute("SELECT id FROM tracks WHERE path = ?", (p,))
        rows = [r[0] for r in cur.fetchall()]
        if not rows:
            # prueba también la forma NFD por si el path se guardó distinto
            cur = conn.execute("SELECT id, path FROM tracks")
            for tid, dbpath in cur.fetchall():
                if nfc(dbpath or "") == p:
                    rows.append(tid)
        if not rows:
            return 0
        conn.executemany("DELETE FROM tracks WHERE id = ?", [(tid,) for tid in rows])
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def mover_a_papelera_mac(ident: str, dry: bool = False) -> dict:
    items = cargar_retiradas()
    it = _buscar_item(items, ident)
    if not it:
        return {"ok": False, "error": "No encontré esa canción."}
    path = Path(nfc(str(it.get("path") or "")))
    if dry:
        return {"ok": True, "dry_run": True, "path": str(path), "item": it}
    msg = "sin archivo"
    if path.is_file():
        try:
            import ordenar_tags_musica as tags
            tags.sacar_de_music([str(path)])
        except Exception:  # noqa: BLE001
            pass
        msg = a_la_papelera(path)
        if msg.startswith("Papelera falló"):
            return {"ok": False, "error": "No pude moverla a la Papelera.", "detail": msg}
    removed = quitar_de_videoteca(str(path))
    marcar_refresh()
    _actualizar(RETIRADAS, str(it.get("id") or ""), "trashed", {"trash": msg, "db_removed": removed})
    return {"ok": True, "item": it, "trash": msg, "db_removed": removed}


def mantener_en_mac(ident: str) -> dict:
    it = _actualizar(RETIRADAS, ident, "keep_mac")
    if not it:
        return {"ok": False, "error": "No encontré esa canción."}
    return {"ok": True, "item": it}


def self_test() -> int:
    """Prueba el registro y los bloqueos con archivos dummy. Nunca toca música real ni YTM."""
    tmp = Path(tempfile.mkdtemp(prefix="videoteca-trash-test-"))
    dummy = tmp / "Dummy Artist - Dummy Song.m4a"
    dummy.write_bytes(b"NOT-A-REAL-SONG")
    rec = registrar_borrada_mac({
        "id": "test-dummy-1",
        "path": str(dummy),
        "title": "Dummy Song",
        "artist": "Dummy Artist",
        "album": "Dummy Album",
        "videoId": "TEST_______ ",  # inválido a propósito
        "status": "pending",
    })
    assert rec["title"] == "Dummy Song"
    assert rec["status"] == "pending"
    assert rec["path"] == str(dummy)
    assert esta_bloqueada_para_descarga({"artist": "Dummy Artist", "title": "Dummy Song"})
    # no debe matchear una canción real
    assert not esta_bloqueada_para_descarga({"artist": "ANOTR", "title": "Relax My Eyes", "videoId": "VqPoep6fIkw"})
    # limpiar el dummy del JSON para no ensuciar el visor
    items = [it for it in cargar_borradas() if str(it.get("id")) != "test-dummy-1" and nfc(it.get("path") or "") != nfc(str(dummy))]
    guardar_borradas(items)
    dummy.unlink(missing_ok=True)
    tmp.rmdir()
    print("self-test ok: registro y bloqueo de dummy, sin tocar tu biblioteca")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    if "--detectar-finder" in sys.argv:
        nuevas = detectar_borradas_finder(dry="--dry-run" in sys.argv)
        print(json.dumps({"ok": True, "n": len(nuevas), "items": nuevas}, ensure_ascii=False))
        sys.exit(0)
    print(__doc__)
    sys.exit(0)
