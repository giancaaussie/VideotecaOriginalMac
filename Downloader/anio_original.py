"""Año de lanzamiento original (álbum/single), no la fecha de subida a YTM."""
from __future__ import annotations

import json, re, time, urllib.parse, urllib.request
from pathlib import Path
from difflib import SequenceMatcher

import os
CACHE = Path(os.environ.get("VIDEOTECA_DATA_DIR") or (Path.home() / "Library/Application Support/Videoteca/Downloader")) / "caches/anio_original_cache.json"
UA_MB = "Videoteca/1.0 (personal music library year-fix; +https://musicbrainz.org/doc/MusicBrainz_API)"
UA = "Videoteca/1.0"
COMPIL = re.compile(
    r"(greatest hits|\bbest of\b|the very best|hit(s)? collection|compilation|\banthology\b|"
    r"essentials?|\bultimate collection\b|\bgold collection\b|\bvery best\b|complete hits|"
    r"now that.s what i call|\bmixtape compilation\b)",
    re.I,
)
_cache: dict | None = None
_mb_last = 0.0


def anio_de_fecha(valor) -> str:
    if valor is None or valor == "":
        return ""
    s = str(valor).strip()
    if not s:
        return ""
    if re.fullmatch(r"(?:19|20)\d{2}", s):
        return s
    if re.fullmatch(r"(?:19|20)\d{6}", s):
        return s[:4]
    m = re.search(r"(?:19|20)\d{2}", s)
    return m.group(0) if m else ""


def _ok_year(y: str) -> str:
    y = anio_de_fecha(y)
    if not y:
        return ""
    n = int(y)
    if n < 1940 or n > 2027:
        return ""
    return y


def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|con)\s+[^\)\]]*[\)\]]?", " ", s, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _score(a, t, ca, ct) -> float:
    return SequenceMatcher(None, _norm(t), _norm(ct)).ratio() * 0.6 + SequenceMatcher(None, _norm(a), _norm(ca)).ratio() * 0.4


def es_compilacion(nombre: str) -> bool:
    return bool(COMPIL.search(nombre or ""))


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        if CACHE.is_file():
            try:
                _cache = json.loads(CACHE.read_text(encoding="utf-8"))
            except Exception:
                _cache = {}
        else:
            _cache = {}
    return _cache


def _save_cache() -> None:
    if _cache is None:
        return
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_name(CACHE.name + ".__tmp__")
    tmp.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE)


def _memo(key: str, fn):
    c = _load_cache()
    if key in c:
        return c[key]
    val = fn()
    c[key] = val
    return val


def _get_json(url: str, headers: dict | None = None, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def ytm_album(video_id: str) -> dict | None:
    vid = (video_id or "").strip()
    if not vid:
        return None

    def _do():
        try:
            import portadas as p
            yt = p._ytm()
            rows = []
            try:
                rows = yt.search(vid, filter="songs", limit=8) or []
            except Exception:
                rows = []
            hit = next((r for r in rows if (r.get("videoId") or "") == vid), None)
            alb = p._album_de_ytm(hit) if hit else ""
            alb_id = (hit.get("album") or {}).get("id") if hit and isinstance(hit.get("album"), dict) else ""
            title, year = alb, ""
            if alb_id:
                try:
                    info = yt.get_album(alb_id) or {}
                    title = (info.get("title") or alb or "").strip()
                    year = _ok_year(info.get("year") or info.get("releaseDate") or info.get("release_date"))
                except Exception:
                    year = ""
            return {"year": year, "album": title, "albumId": alb_id or "", "compil": es_compilacion(title)}
        except Exception:
            return None

    return _memo(f"ytm:{vid}", _do)


def itunes(artist: str, title: str, duration=None) -> dict | None:
    q = f"{artist} {title}".strip()
    if not q:
        return None

    def _do():
        try:
            d = _get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode({"term": q, "entity": "song", "limit": 15}))
        except Exception:
            return None
        best = None
        for r in d.get("results") or []:
            sc = _score(artist, title, r.get("artistName") or "", r.get("trackName") or "")
            dur_ok = True
            if duration:
                try:
                    cd = (r.get("trackTimeMillis") or 0) / 1000
                    dur_ok = abs(float(duration) - float(cd)) <= 5
                except (TypeError, ValueError):
                    dur_ok = True
            if sc < 0.8 or not dur_ok:
                continue
            y = _ok_year(r.get("releaseDate") or "")
            if not y:
                continue
            nombre = r.get("collectionName") or ""
            rec = {"year": y, "album": nombre, "score": sc, "compil": es_compilacion(nombre)}
            if best is None or (not rec["compil"] and best["compil"]) or (rec["compil"] == best["compil"] and (int(y) < int(best["year"]) or (y == best["year"] and sc > best["score"]))):
                best = rec
        return best

    key = f"itunes:{_norm(artist)}|{_norm(title)}|{'' if duration is None else int(round(float(duration)))}"
    return _memo(key, _do)


def musicbrainz(artist: str, title: str) -> dict | None:
    q_art, q_tit = (artist or "").strip(), (title or "").strip()
    if not q_art or not q_tit:
        return None

    def _do():
        global _mb_last
        wait = 1.05 - (time.time() - _mb_last)
        if wait > 0:
            time.sleep(wait)
        query = 'artist:"{}" AND recording:"{}"'.format(q_art.replace('"', ""), q_tit.replace('"', ""))
        url = "https://musicbrainz.org/ws/2/recording/?%s" % urllib.parse.urlencode({"query": query, "fmt": "json", "limit": 5})
        try:
            _mb_last = time.time()
            d = _get_json(url, headers={"User-Agent": UA_MB, "Accept": "application/json"})
        except Exception:
            return None
        best = None
        for r in d.get("recordings") or []:
            try:
                sc = float(r.get("score") or 0)
            except (TypeError, ValueError):
                sc = 0
            if sc < 90:
                continue
            y = _ok_year(r.get("first-release-date") or "")
            if not y:
                continue
            # first release group name if present
            nombre = ""
            compil = False
            for rel in r.get("releases") or []:
                rg = rel.get("release-group") or {}
                sec = (rg.get("secondary-types") or []) if isinstance(rg, dict) else []
                ptype = (rg.get("primary-type") or "") if isinstance(rg, dict) else ""
                title = (rel.get("title") or rg.get("title") or "") if isinstance(rg, dict) else (rel.get("title") or "")
                if not nombre:
                    nombre = title
                if "Compilation" in sec or ptype == "Compilation" or es_compilacion(title):
                    compil = True
            rec = {"year": y, "album": nombre, "score": sc, "compil": compil or es_compilacion(nombre)}
            if best is None or (not rec["compil"] and best["compil"]) or (rec["compil"] == best["compil"] and int(y) < int(best["year"])):
                best = rec
        return best

    return _memo(f"mb:{_norm(q_art)}|{_norm(q_tit)}", _do)


def deezer(artist: str, title: str, duration=None) -> dict | None:
    q = f"{artist} {title}".strip()
    if not q:
        return None

    def _do():
        try:
            d = _get_json("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": q, "limit": 15}))
        except Exception:
            return None
        best = None
        for r in d.get("data") or []:
            sc = _score(artist, title, (r.get("artist") or {}).get("name") or "", r.get("title") or "")
            dur_ok = True
            if duration is not None:
                try:
                    dur_ok = abs(float(duration) - float(r.get("duration") or 0)) <= 5
                except (TypeError, ValueError):
                    dur_ok = True
            if sc < 0.8 or not dur_ok:
                continue
            alb = r.get("album") or {}
            nombre = alb.get("title") or ""
            y = _ok_year(r.get("release_date") or alb.get("release_date") or "")
            if not y:
                # album endpoint sometimes has the date
                aid = alb.get("id")
                if aid:
                    try:
                        ad = _get_json(f"https://api.deezer.com/album/{aid}")
                        y = _ok_year(ad.get("release_date") or "")
                    except Exception:
                        y = ""
            if not y:
                continue
            rec = {"year": y, "album": nombre, "score": sc, "compil": es_compilacion(nombre)}
            if best is None or (not rec["compil"] and best["compil"]) or (rec["compil"] == best["compil"] and (int(y) < int(best["year"]) or (y == best["year"] and sc > best["score"]))):
                best = rec
        return best

    key = f"deezer:{_norm(artist)}|{_norm(title)}|{'' if duration is None else int(round(float(duration)))}"
    return _memo(key, _do)


def buscar(artist: str, title: str, video_id: str = "", duration=None, album: str = "") -> dict | None:
    """Devuelve {year, fuente, album, compil} del año original más temprano entre matches fuertes.
    No usa publishDate ni mtime. Si solo hay compilaciones, devuelve None.
    """
    cands = []
    yt = ytm_album(video_id) if video_id else None
    if yt and yt.get("year"):
        cands.append({**yt, "fuente": "ytm:get_album"})
    it = itunes(artist, title, duration)
    if it and it.get("year"):
        cands.append({**it, "fuente": "Apple Music"})
    mb = musicbrainz(artist, title)
    if mb and mb.get("year"):
        cands.append({**mb, "fuente": "MusicBrainz"})
    dz = deezer(artist, title, duration)
    if dz and dz.get("year"):
        cands.append({**dz, "fuente": "Deezer"})

    fuertes = [c for c in cands if c.get("year") and not c.get("compil")]
    if not fuertes:
        return None
    fuertes.sort(key=lambda c: int(c["year"]))
    best = fuertes[0]
    return {"year": best["year"], "fuente": best["fuente"], "album": best.get("album") or "", "candidatos": [
        {"year": c["year"], "fuente": c["fuente"], "album": c.get("album") or "", "compil": bool(c.get("compil"))} for c in cands
    ]}
