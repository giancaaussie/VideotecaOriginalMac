#!/usr/bin/env python3
"""Sincroniza likes entre YouTube Music y Videoteca con el OAuth permanente.

Usa sesion_ytm.py (OAuth de Google Cloud en Producción, YouTube Data API v3). No depende de
ytmusicapi ni de cookies del navegador, así que nunca se desconecta. Nunca imprime cookies
ni tokens.

Uso:
  sync_likes.py --pull                              # sync bidireccional limpio
  sync_likes.py --pull --dry-run                    # muestra qué haría, sin tocar nada
  sync_likes.py --rate <track_path> like|unlike     # Videoteca ⭐ → YouTube Music (videos.rate)
  sync_likes.py --rate <track_path> like|unlike --dry-run
  sync_likes.py --check-auth

--rate llama a POST videos/rate?id=<videoId>&rating=like|none, verifica con videos/getRating,
actualiza sync_likes_estado.json al tiro y registra en sync_likes.log. Si la llamada falla, el
cambio queda en «pendientes» y el siguiente --pull lo reintenta (el pull nunca pisa un cambio
local pendiente). --pull también detecta favoritos quitados/puestos en Videoteca que no se
hayan replicado y los manda a YouTube Music antes de traer los likes de YouTube.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import tempfile
import unicodedata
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
STATE_PATH = NEO / "sync_likes_estado.json"
LOG_PATH = NEO / "sync_likes.log"
LIBRARY_JSON = NEO / "ytmusic_library.json"
INDICE_CACHE = NEO / "indice_local_cache.json"
ALIAS_JSON = NEO / "alias_videoid.json"

# videoId is field 5 in indice_local_cache values (11-tuple).
VIDEO_ID_INDEX = 5
ARTIST_INDEX = 2
TITLE_INDEX = 3

NOISE_PARENS = re.compile(
    r"""\s*[\(\[]\s*(
        official(\s*music)?\s*(video|audio)
        | official
        | lyric(s)?(\s*video)?
        | visualizer
        | audio
        | video(\s*oficial)?
        | music\s*video
        | hq | hd | 4k
        | remaster(ed)?
        | explicit
        | radio\s*edit
    )\s*[\)\]]""",
    re.I | re.X,
)
FEAT_TAIL = re.compile(
    r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|con)\s+.+$",
    re.I,
)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def sanitizar(msg: str, limite: int = 240) -> str:
    text = str(msg or "")
    text = re.sub(r"Bearer\s+\S+", "Bearer ***", text, flags=re.I)
    text = re.sub(r"(access_token|refresh_token|client_secret|cookie)[^\s,;]{0,40}", r"\1=***", text, flags=re.I)
    text = re.sub(r"ya29\.[A-Za-z0-9._-]+", "ya29.***", text)
    text = re.sub(r"1//[A-Za-z0-9._-]+", "1//***", text)
    text = re.sub(r"\bSAPISIDHASH\b[^\s]*", "SAPISIDHASH=***", text, flags=re.I)
    return text.replace("\n", " ").strip()[:limite]


def log(msg: str) -> None:
    line = f"{now_iso()} {msg}"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    print(msg, flush=True)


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


def titulo_muerto(title: str) -> bool:
    t = (title or "").strip().casefold()
    return t in {"deleted video", "private video", "video unavailable", "video no disponible"} or t.startswith("deleted video") or t.startswith("private video")


def credencial_ok(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
        return isinstance(data, dict) and bool(data)
    except (OSError, json.JSONDecodeError):
        return False



def artista_de(t: dict) -> str:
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


def load_alias() -> dict[str, str]:
    raw = cargar_json(ALIAS_JSON, {})
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, str) and k and v:
                out[str(k)] = v
            elif isinstance(v, dict):
                dst = str(v.get("nuevo") or v.get("videoId_nuevo") or "").strip()
                if k and dst:
                    out[str(k)] = dst
    elif isinstance(raw, list):
        for it in raw:
            if not isinstance(it, dict):
                continue
            src = str(it.get("videoId_viejo") or it.get("viejo") or "").strip()
            dst = str(it.get("videoId_nuevo") or it.get("nuevo") or "").strip()
            if src and dst:
                out[src] = dst
    return out


def expand_videoids(vid: str, alias: dict[str, str]) -> list[str]:
    if not vid:
        return []
    ids = [vid]
    if vid in alias:
        ids.append(alias[vid])
    for old, new in alias.items():
        if new == vid:
            ids.append(old)
    # unique, stable
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def load_indice() -> tuple[dict[str, str], dict[str, list[str]], dict[str, list[str]]]:
    """Returns path->videoId, videoId->paths, clave->paths (from the local index)."""
    raw = cargar_json(INDICE_CACHE, {})
    path_to_vid: dict[str, str] = {}
    vid_to_paths: dict[str, list[str]] = {}
    key_to_paths: dict[str, list[str]] = {}
    if not isinstance(raw, dict):
        return path_to_vid, vid_to_paths, key_to_paths
    for path, val in raw.items():
        if not path or not isinstance(val, list):
            continue
        p = nfc(path)
        vid = ""
        if len(val) > VIDEO_ID_INDEX and val[VIDEO_ID_INDEX]:
            vid = str(val[VIDEO_ID_INDEX]).strip()
        if vid:
            path_to_vid[p] = vid
            vid_to_paths.setdefault(vid, []).append(p)
        artist = val[ARTIST_INDEX] if len(val) > ARTIST_INDEX else ""
        title = val[TITLE_INDEX] if len(val) > TITLE_INDEX else ""
        k = clave(str(artist or ""), str(title or ""))
        if k:
            key_to_paths.setdefault(k, []).append(p)
    return path_to_vid, vid_to_paths, key_to_paths


def load_liked() -> list[dict]:
    data = cargar_json(LIBRARY_JSON, {})
    liked = data.get("liked") if isinstance(data, dict) else None
    if not isinstance(liked, list):
        return []
    return [t for t in liked if isinstance(t, dict)]


def open_db() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"no está videoteca.db en {DB_PATH}")
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def load_db_tracks(conn: sqlite3.Connection) -> tuple[dict[str, int], dict[str, list[str]], dict[str, int]]:
    """nfc(path)->is_favorite, clave->paths, nfc(path)->raw path as stored."""
    fav: dict[str, int] = {}
    keys: dict[str, list[str]] = {}
    raw_paths: dict[str, str] = {}
    for row in conn.execute("SELECT path, title, artist, is_favorite FROM tracks"):
        raw = row["path"] or ""
        p = nfc(raw)
        if not p:
            continue
        fav[p] = 1 if row["is_favorite"] else 0
        raw_paths[p] = raw
        k = clave(row["artist"] or "", row["title"] or "")
        if k:
            keys.setdefault(k, []).append(p)
    return fav, keys, raw_paths


def unique_paths(paths: list[str]) -> list[str]:
    seen = set()
    out = []
    for p in paths:
        p = nfc(p)
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def match_liked_to_paths(
    liked: list[dict],
    alias: dict[str, str],
    vid_to_paths: dict[str, list[str]],
    key_to_idx: dict[str, list[str]],
    key_to_db: dict[str, list[str]],
    db_paths: set[str],
) -> tuple[dict[str, str], list[str], int, int, int]:
    """videoId -> one canonical local path (in videoteca.db). Also returns all matched paths.

    Returns: vid_to_path, all_matched_paths, n_vid, n_title, n_unmatched (excluding dead titles).
    """
    vid_to_path: dict[str, str] = {}
    matched: list[str] = []
    n_vid = n_title = n_unmatched = n_dead = 0

    def first_in_db(cands: list[str]) -> str | None:
        hits = unique_paths([p for p in cands if nfc(p) in db_paths])
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            # unambiguous only if... multiple copies of the same song are OK; use all,
            # but for vid_to_path pick the first. For matching we still count as vid match.
            return hits[0]
        return None

    def all_in_db(cands: list[str]) -> list[str]:
        return unique_paths([p for p in cands if nfc(p) in db_paths])

    for t in liked:
        vid = str(t.get("videoId") or t.get("id") or t.get("video_id") or "").strip()
        title = t.get("title") or ""
        if titulo_muerto(title) or not vid:
            n_dead += 1
            continue
        cands: list[str] = []
        for v in expand_videoids(vid, alias):
            cands.extend(vid_to_paths.get(v) or [])
        hits = all_in_db(cands)
        if hits:
            vid_to_path[vid] = hits[0]
            matched.extend(hits)
            n_vid += 1
            continue
        k = clave(artista_de(t), title)
        if k:
            title_cands = (key_to_idx.get(k) or []) + (key_to_db.get(k) or [])
            hits = all_in_db(title_cands)
            if len(hits) == 1:
                vid_to_path[vid] = hits[0]
                matched.extend(hits)
                n_title += 1
                continue
        n_unmatched += 1
    return vid_to_path, unique_paths(matched), n_vid, n_title, n_unmatched


def set_favorites(conn: sqlite3.Connection, raw_paths: dict[str, str], paths: list[str], value: int) -> int:
    if not paths:
        return 0
    changed = 0
    cur = conn.cursor()
    for p in unique_paths(paths):
        stored = raw_paths.get(p) or p
        cur.execute(
            "UPDATE tracks SET is_favorite = ? WHERE path = ? AND is_favorite IS NOT ?",
            (value, stored, value),
        )
        changed += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        if cur.rowcount == 0 and stored != p:
            cur.execute(
                "UPDATE tracks SET is_favorite = ? WHERE path = ? AND is_favorite IS NOT ?",
                (value, p, value),
            )
            changed += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    conn.commit()
    return changed




def load_state() -> dict | None:
    data = cargar_json(STATE_PATH, None)
    if not isinstance(data, dict) or "last_ytm_liked_ids" not in data:
        return None
    return data


def save_state(ytm_ids: list[str], local_paths: list[str], pendientes: dict | None = None) -> None:
    if pendientes is None:
        prev = load_state() or {}
        pendientes = prev.get("pendientes") or {}
    atomic_write_json(
        STATE_PATH,
        {
            "last_ytm_liked_ids": list(ytm_ids),
            "last_local_liked_paths": list(local_paths),
            "pendientes": {nfc(k): v for k, v in dict(pendientes).items()},
            "updated": now_iso(),
        },
    )


# ---------------------------------------------------------------- YouTube Data API v3 (OAuth permanente)
_API = None


def api():
    """Cliente OAuth permanente de sesion_ytm.py (se renueva solo). None si no hay credenciales."""
    global _API
    if _API is None:
        try:
            import sesion_ytm as _ses
            _API = _ses.respaldo() or False
        except Exception as exc:  # noqa: BLE001
            log(f"api: no pude cargar sesion_ytm: {sanitizar(exc)}")
            _API = False
    return _API or None


def yt_get_ratings(oa, vids: list[str]) -> dict[str, str] | None:
    """videoId -> like|dislike|none|unspecified (videos/getRating, 1 cuota por llamada de hasta 50)."""
    out: dict[str, str] = {}
    vids = [v for v in dict.fromkeys(vids) if v]
    for i in range(0, len(vids), 50):
        chunk = vids[i:i + 50]
        r = oa.call("GET", "videos/getRating", {"id": ",".join(chunk)})
        if r.get("_error"):
            log(f"getRating falló: {sanitizar(r.get('_reason') or r.get('_error'))}")
            return None
        for it in r.get("items", []):
            out[str(it.get("videoId"))] = str(it.get("rating") or "none")
    return out


def yt_rate(oa, vid: str, like: bool) -> tuple[bool, str]:
    """POST videos/rate?id=<vid>&rating=like|none. Devuelve (ok, motivo)."""
    r = oa.call("POST", "videos/rate", {"id": vid, "rating": "like" if like else "none"}, {})
    if r.get("_error"):
        return False, str(r.get("_reason") or r.get("_error"))
    return True, ""


def yt_live_likes(oa) -> list[dict] | None:
    """Todos los videos con like en la cuenta (videos.list myRating=like). None si falla."""
    out: list[dict] = []
    p = {"part": "snippet", "myRating": "like", "maxResults": 50}
    while True:
        r = oa.call("GET", "videos", p)
        if r.get("_error"):
            log(f"live likes falló: {sanitizar(r.get('_reason') or r.get('_error'))}")
            return None
        for it in r.get("items", []):
            sn = it.get("snippet") or {}
            out.append({
                "videoId": str(it.get("id") or ""),
                "title": sn.get("title") or "",
                "artist": sn.get("channelTitle") or "",
                "categoryId": str(sn.get("categoryId") or ""),
            })
        if not r.get("nextPageToken"):
            return out
        p["pageToken"] = r["nextPageToken"]


def ytm_music_likes(oa, lib_liked: list[dict]) -> tuple[list[dict], str]:
    """Likes musicales actuales de YouTube Music.

    Usa la lista en vivo de la API y se queda solo con la música (categoría 10 o ya conocida en
    «Liked Music»); los likes de videos que no son música nunca se tocan. Si la API falla, cae
    al ytmusic_library.json ya bajado. Devuelve (lista, fuente).
    """
    live = yt_live_likes(oa) if oa is not None else None
    if live is None or (not live and len(lib_liked) > 20):
        return lib_liked, "json"
    lib_by_id = {str(t.get("videoId") or ""): t for t in lib_liked}
    out = []
    for t in live:
        vid = t["videoId"]
        if vid in lib_by_id:
            out.append(lib_by_id[vid])
        elif t["categoryId"] == "10":
            out.append({"videoId": vid, "title": t["title"], "artist": t["artist"]})
    return out, "api"


def candidate_ids(vid: str, alias: dict[str, str], artist: str, title: str, liked: list[dict]) -> list[str]:
    """videoId del tema + sus alias + likes actuales que son el mismo tema (artista|título)."""
    ids = list(expand_videoids(vid, alias))
    k = clave(artist, title)
    if k:
        for t in liked:
            tv = str(t.get("videoId") or "")
            if tv and tv not in ids and not titulo_muerto(t.get("title") or "") \
                    and clave(artista_de(t), t.get("title") or "") == k:
                ids.append(tv)
    return ids


def aplicar_rate(oa, path: str, like: bool, vid: str, artist: str, title: str,
                 alias: dict[str, str], liked: list[dict]) -> tuple[bool, list[str], str]:
    """Pone/quita el like en YouTube Music y lo verifica. Devuelve (ok, ids_cambiados, motivo)."""
    ids = candidate_ids(vid, alias, artist, title, liked) if not like else [vid]
    ratings = yt_get_ratings(oa, ids)
    if ratings is None:
        return False, [], "no pude leer el rating actual"
    todo = [v for v in ids if (ratings.get(v) == "like") != like and (like or ratings.get(v) == "like")]
    changed: list[str] = []
    for v in todo:
        ok, why = yt_rate(oa, v, like)
        if not ok:
            return False, changed, why
        changed.append(v)
    after = yt_get_ratings(oa, ids)
    if after is None:
        return False, changed, "rate enviado pero no pude verificarlo"
    bad = [v for v in ids if (after.get(v) == "like") != like and (like or after.get(v) == "like")]
    if bad:
        return False, changed, f"verificación: {bad[0]} sigue en {after.get(bad[0])}"
    return True, changed, ""


def current_local_liked_paths(db_fav: dict[str, int]) -> list[str]:
    return sorted(p for p, v in db_fav.items() if v)


def path_to_videoid(
    track_path: str,
    path_to_vid: dict[str, str],
    alias: dict[str, str],
    liked: list[dict],
    library: dict,
    db_row: sqlite3.Row | None,
) -> str:
    p = nfc(track_path)
    if p in path_to_vid:
        return path_to_vid[p]
    # index may have been stored with a slightly different normalization
    for ipath, vid in path_to_vid.items():
        if nfc(ipath) == p or Path(nfc(ipath)) == Path(p):
            return vid
    artist = title = ""
    if db_row is not None:
        artist = db_row["artist"] or ""
        title = db_row["title"] or ""
    k = clave(artist, title)

    def scan_items(items: list) -> list[str]:
        hits = []
        for t in items:
            if not isinstance(t, dict):
                continue
            vid = str(t.get("videoId") or "").strip()
            if not vid:
                continue
            if k and clave(artista_de(t), t.get("title") or "") == k:
                hits.append(vid)
        return hits

    candidates: list[str] = []
    candidates.extend(scan_items(liked))
    for pl in library.get("playlists") or []:
        if isinstance(pl, dict):
            candidates.extend(scan_items(pl.get("tracks") or []))
    for key in ("library_songs", "uploads"):
        candidates.extend(scan_items(library.get(key) or []))
    uniq = unique_paths(candidates)
    if len(uniq) == 1:
        return uniq[0]
    return ""


def patch_library_liked(video_id: str, like: bool, artist: str, title: str) -> None:
    data = cargar_json(LIBRARY_JSON, {})
    if not isinstance(data, dict):
        return
    liked = data.get("liked")
    if not isinstance(liked, list):
        liked = []
        data["liked"] = liked
    existing_ids = {str(t.get("videoId") or "") for t in liked if isinstance(t, dict)}
    if like:
        if video_id not in existing_ids:
            liked.append(
                {
                    "title": title,
                    "artist": artist,
                    "videoId": video_id,
                    "available": True,
                    "source": "liked",
                    "playlist": "Liked Music",
                    "playlistId": "LM",
                }
            )
    else:
        data["liked"] = [
            t for t in liked if not (isinstance(t, dict) and t.get("videoId") == video_id)
        ]
    counts = data.get("counts")
    if isinstance(counts, dict):
        counts["liked"] = len(data.get("liked") or [])
    atomic_write_json(LIBRARY_JSON, data)




MAX_PUSH_UNLIKE = 25   # tope de seguridad: más de esto de golpe parece un error, no un cambio real
MAX_PULL_UNLIKE = 40


def pull(dry_run: bool = False, forzar: bool = False) -> int:
    lib_liked = load_liked()
    alias = load_alias()
    path_to_vid, vid_to_paths, key_to_idx = load_indice()
    library = cargar_json(LIBRARY_JSON, {})
    if not isinstance(library, dict):
        library = {}
    conn = open_db()
    oa = api()
    try:
        db_fav, key_to_db, raw_paths = load_db_tracks(conn)
        db_paths = set(db_fav)
        state = load_state()
        first_run = state is None
        pend: dict[str, str] = {}
        if state:
            pend = {nfc(k): v for k, v in (state.get("pendientes") or {}).items() if v in ("like", "unlike")}

        # 1) Videoteca → YouTube Music: favoritos que cambiaron localmente y no se replicaron.
        cur_local = {p for p, v in db_fav.items() if v}
        if state:
            last_local = {nfc(p) for p in (state.get("last_local_liked_paths") or [])}
            nuevos_unlike = [p for p in last_local - cur_local if p in db_fav]   # sigue en la biblioteca, sin ⭐
            nuevos_like = list(cur_local - last_local)
            if len(nuevos_unlike) > MAX_PUSH_UNLIKE and not forzar:
                log(f"pull: abortado, {len(nuevos_unlike)} favoritos quitados de golpe (tope {MAX_PUSH_UNLIKE}); "
                    "revísalo y corre con --forzar si es real")
                return 3
            for p in nuevos_unlike:
                pend[p] = "unlike"
            for p in nuevos_like:
                pend[p] = "like"
        # un pendiente que ya no coincide con la base de datos se descarta
        for p, a in list(pend.items()):
            if p not in db_fav or (a == "like") != bool(db_fav[p]):
                del pend[p]

        pushed_like = pushed_unlike = 0
        pend_vids: set[str] = set()
        if pend and oa is None:
            log(f"pull: {len(pend)} cambios locales por replicar pero no hay OAuth de YouTube Music")
        for p, a in sorted(pend.items()):
            like = a == "like"
            row = conn.execute("SELECT artist, title FROM tracks WHERE path = ?",
                               (raw_paths.get(p) or p,)).fetchone()
            artist, title = (row["artist"] or "", row["title"] or "") if row else ("", "")
            vid = path_to_videoid(p, path_to_vid, alias, lib_liked, library, row)
            if not vid:
                log(f"pull: sin videoId para {Path(p).name} ({a}); no toco YouTube Music")
                del pend[p]
                continue
            pend_vids.update(expand_videoids(vid, alias))
            if dry_run:
                log(f"pull dry-run: replicaría {a} {Path(p).name} videoId={vid}")
                continue
            if oa is None:
                continue
            ok, changed, why = aplicar_rate(oa, p, like, vid, artist, title, alias, lib_liked)
            if ok:
                del pend[p]
                pend_vids.difference_update(expand_videoids(vid, alias))
                for v in changed:
                    try:
                        patch_library_liked(v, like, artist, title)
                    except Exception:  # noqa: BLE001
                        pass
                if like:
                    pushed_like += 1
                else:
                    pushed_unlike += 1
                log(f"pull: replicado {a} {Path(p).name} videoId={vid} (YouTube Music verificado)")
            else:
                log(f"pull: falló replicar {a} {Path(p).name}: {sanitizar(why)} (queda pendiente)")

        # 2) YouTube Music → Videoteca (con likes en vivo).
        if not dry_run and (pushed_like or pushed_unlike):
            lib_liked = load_liked()
        liked, fuente = ytm_music_likes(oa, lib_liked)
        vid_to_path, matched_paths, n_vid, n_title, n_unmatched = match_liked_to_paths(
            liked, alias, vid_to_paths, key_to_idx, key_to_db, db_paths
        )
        ytm_ids_unique = list(dict.fromkeys(
            str(t.get("videoId") or "").strip()
            for t in liked
            if str(t.get("videoId") or "").strip() and not titulo_muerto(t.get("title") or "")
        ))

        added_ids: list[str] = []
        removed_ids: list[str] = []
        if first_run:
            to_fav = matched_paths
            to_unfav: list[str] = []
        else:
            last_ids = [str(x) for x in (state.get("last_ytm_liked_ids") or [])]
            last_set, now_set = set(last_ids), set(ytm_ids_unique)
            # lo que Videoteca todavía tiene pendiente de mandar manda: no lo pisa YouTube
            added_ids = [v for v in ytm_ids_unique if v not in last_set and v not in pend_vids]
            removed_ids = [v for v in last_ids if v not in now_set and v not in pend_vids]
            if len(removed_ids) > MAX_PULL_UNLIKE and not forzar:
                log(f"pull: abortado, YouTube Music muestra {len(removed_ids)} likes menos de golpe "
                    f"(tope {MAX_PULL_UNLIKE}); corre con --forzar si es real")
                return 3
            to_fav = []
            for vid in added_ids:
                p = vid_to_path.get(vid)
                if p:
                    to_fav.append(p)
                    for v in expand_videoids(vid, alias):
                        to_fav.extend(p2 for p2 in (vid_to_paths.get(v) or []) if nfc(p2) in db_paths)
            to_unfav = []
            for vid in removed_ids:
                p = vid_to_path.get(vid)
                cands = []
                for v in expand_videoids(vid, alias):
                    cands.extend(vid_to_paths.get(v) or [])
                cands = [p2 for p2 in cands if nfc(p2) in db_paths]
                if not cands and p:
                    cands = [p]
                to_unfav.extend(cands)
            # nunca tocar lo que está pendiente de replicar desde Videoteca
            to_fav = [p for p in to_fav if nfc(p) not in pend]
            to_unfav = [p for p in to_unfav if nfc(p) not in pend]

        if dry_run:
            log(f"pull dry-run ({fuente}): ytm={len(liked)} +{len(added_ids)} -{len(removed_ids)} "
                f"pendientes_locales={len(pend)} marcaría={len(unique_paths(to_fav))} "
                f"desmarcaría={len(unique_paths(to_unfav))}")
            return 0

        n_set = set_favorites(conn, raw_paths, to_fav, 1)
        n_cleared = set_favorites(conn, raw_paths, to_unfav, 0) if to_unfav else 0

        db_fav, _, _ = load_db_tracks(conn)
        local_liked = current_local_liked_paths(db_fav)
        n_fav_total = sum(1 for v in db_fav.values() if v)
        save_state(ytm_ids_unique, local_liked, pend)
        if fuente == "api":
            try:
                refrescar_library_liked(liked)
            except Exception as exc:  # noqa: BLE001
                log(f"pull: no pude refrescar ytmusic_library.json: {sanitizar(exc)}")
    finally:
        conn.close()

    base = (f"emparejadas={len(matched_paths)} (videoId={n_vid} título={n_title}) "
            f"sin_archivo={n_unmatched} favoritos_en_db={n_fav_total} fuente={fuente} "
            f"enviados_a_YT=+{pushed_like}/-{pushed_unlike} pendientes={len(pend)}")
    if first_run:
        log(f"pull primera vez: ytm={len(liked)} {base} marcadas={n_set}")
    else:
        log(f"pull: ytm={len(liked)} +{len(added_ids)} -{len(removed_ids)} {base} "
            f"marcadas={n_set} desmarcadas={n_cleared}")
    return 0


def refrescar_library_liked(liked: list[dict]) -> None:
    """Deja «liked» de ytmusic_library.json igual a los likes musicales en vivo."""
    data = cargar_json(LIBRARY_JSON, {})
    if not isinstance(data, dict):
        return
    prev = [t for t in (data.get("liked") or []) if isinstance(t, dict)]
    prev_by = {str(t.get("videoId") or ""): t for t in prev}
    nuevo = []
    for t in liked:
        v = str(t.get("videoId") or "")
        if v in prev_by:
            nuevo.append(prev_by[v])
        elif v:
            nuevo.append({"title": t.get("title") or "", "artist": t.get("artist") or "",
                          "videoId": v, "available": True, "source": "liked",
                          "playlist": "Liked Music", "playlistId": "LM"})
    # los videos muertos («Deleted video») no aparecen en vivo: se conservan para no perder el rastro
    vivos = {str(t.get("videoId") or "") for t in nuevo}
    muertos = [t for t in prev if titulo_muerto(t.get("title") or "") and str(t.get("videoId") or "") not in vivos]
    data["liked"] = nuevo + muertos
    counts = data.get("counts")
    if isinstance(counts, dict):
        counts["liked"] = len(data["liked"])
    atomic_write_json(LIBRARY_JSON, data)


def rate(track_path: str, action: str, dry_run: bool = False) -> int:
    like = action == "like"
    path = nfc(track_path)
    if not path:
        log("rate: falta la ruta del tema")
        return 2
    alias = load_alias()
    path_to_vid, vid_to_paths, _key_to_idx = load_indice()
    liked = load_liked()
    library = cargar_json(LIBRARY_JSON, {})
    if not isinstance(library, dict):
        library = {}

    conn = open_db()
    try:
        row = None
        for candidate in (track_path, path):
            row = conn.execute(
                "SELECT path, title, artist, is_favorite FROM tracks WHERE path = ?",
                (candidate,),
            ).fetchone()
            if row:
                break
        if row is None:
            for r in conn.execute("SELECT path, title, artist, is_favorite FROM tracks"):
                if nfc(r["path"] or "") == path:
                    row = r
                    break
        artist = (row["artist"] if row else "") or ""
        title = (row["title"] if row else "") or ""
        stored_path = nfc(row["path"] if row else path)
        vid = path_to_videoid(stored_path, path_to_vid, alias, liked, library, row)
    finally:
        conn.close()

    state = load_state() or {"last_ytm_liked_ids": [], "last_local_liked_paths": [], "pendientes": {}}
    ytm_ids = [str(x) for x in (state.get("last_ytm_liked_ids") or [])]
    local = [nfc(p) for p in (state.get("last_local_liked_paths") or [])]
    pend = {nfc(k): v for k, v in (state.get("pendientes") or {}).items()}

    def guardar_local() -> None:
        """El cambio de Gianca queda en el estado al tiro, para que el --pull lo respete."""
        nonlocal local
        if like:
            if stored_path not in local:
                local.append(stored_path)
        else:
            local = [p for p in local if p != stored_path]

    if not vid:
        log(f"rate: sin videoId para {Path(path).name} ({action}) — no toco YouTube Music")
        guardar_local()
        pend.pop(stored_path, None)
        save_state(ytm_ids, local, pend)
        return 0

    oa = api()
    if dry_run:
        ids = candidate_ids(vid, alias, artist, title, liked) if not like else [vid]
        ratings = yt_get_ratings(oa, ids) if oa is not None else None
        log(f"rate dry-run: {action} {Path(path).name} videoId={vid} ids={len(ids)} "
            f"auth={'ok' if oa is not None else 'falló'} rating_actual={ratings}")
        return 0 if (oa is not None and ratings is not None) else 1

    if oa is None:
        log(f"rate: no hay OAuth de YouTube Music para {action} {Path(path).name}; queda pendiente")
        guardar_local()
        pend[stored_path] = action
        save_state(ytm_ids, local, pend)
        return 1

    ok, changed, why = aplicar_rate(oa, stored_path, like, vid, artist, title, alias, liked)
    guardar_local()
    if not ok:
        pend[stored_path] = action
        save_state(ytm_ids, local, pend)
        log(f"rate: falló {action} {Path(path).name}: {sanitizar(why)} (queda pendiente para el próximo pull)")
        return 1

    pend.pop(stored_path, None)
    if like:
        if vid not in ytm_ids:
            ytm_ids.append(vid)
    else:
        quitados = set(candidate_ids(vid, alias, artist, title, liked))
        ytm_ids = [x for x in ytm_ids if x not in quitados]
    save_state(ytm_ids, local, pend)
    for v in (changed or ([vid] if like else [])):
        try:
            patch_library_liked(v, like, artist, title)
        except Exception as exc:  # noqa: BLE001
            log(f"rate: YouTube Music ok, pero no pude parchar ytmusic_library.json: {sanitizar(exc)}")
    log(f"rate: {action} {Path(path).name} videoId={vid} cambiados_en_YT={len(changed)} (verificado con getRating)")
    return 0


def check_auth() -> int:
    oa = api()
    if oa is None:
        log("check-auth: no hay credenciales OAuth de YouTube Music")
        return 1
    ok, det = oa.probar()
    log("check-auth: OAuth permanente ok" if ok else f"check-auth: OAuth falló: {sanitizar(det)}")
    return 0 if ok else 1


class _Lock:
    """Un solo sync_likes a la vez (la app lanza uno por cada clic en el corazón)."""

    def __enter__(self):
        import fcntl
        import time
        self.fh = open(NEO / "sync_likes.lock", "w")
        fin = time.time() + 120
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() > fin:
                    break
                time.sleep(0.3)
        return self

    def __exit__(self, *a):
        try:
            self.fh.close()
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pull", action="store_true", help="sync bidireccional (por defecto)")
    ap.add_argument("--rate", nargs=2, metavar=("TRACK_PATH", "LIKE_OR_UNLIKE"),
                    help="Videoteca ⭐ → YouTube Music")
    ap.add_argument("--dry-run", action="store_true", help="No cambia nada (con --rate o --pull)")
    ap.add_argument("--forzar", action="store_true", help="Salta los topes de seguridad del pull")
    ap.add_argument("--check-auth", action="store_true", help="Prueba el OAuth permanente")
    a = ap.parse_args()
    try:
        if a.check_auth:
            return check_auth()
        with _Lock():
            if a.rate:
                path, action = a.rate
                action = (action or "").strip().lower()
                if action not in {"like", "unlike"}:
                    log("rate: el segundo argumento debe ser like o unlike")
                    return 2
                return rate(path, action, dry_run=a.dry_run)
            return pull(dry_run=a.dry_run, forzar=a.forzar)
    except Exception as exc:  # noqa: BLE001
        log(f"error: {sanitizar(exc, 400)}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
