"""Portada original cuadrada del álbum: Apple Music, YouTube Music y Deezer. Sin recortes.

Si no hay portada oficial y solo queda una miniatura de video (no cuadrada,
con letterbox o un fotograma), se genera un póster estilo Videoteca
(grano, paleta y motivo geométrico según artista/título, tipografía Bebas Neue).
Ya no se recorta la miniatura.

buscar() sigue sirviendo como (url, fuente) para los callers viejos (hit[0], hit[1]
o unpack en dos valores). Además expone album, year, número de pista (N/Total) y las
fuentes de esos datos.
"""
from __future__ import annotations
import json, re, unicodedata, urllib.parse, urllib.request
from difflib import SequenceMatcher

_YTM = None

RUIDO = re.compile(r"[\(\[][^\)\]]*(official|oficial|video|audio|lyric|letra|visuali[sz]er|hd|4k|remaster|explicit|album version|music video|clip)[^\)\]]*[\)\]]", re.I)
FEAT = re.compile(r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|con)\s+[^\)\]]*[\)\]]?", re.I)
_ANIO_RE = re.compile(r"(?:19|20)\d{2}")


def anio_de_fecha(valor) -> str:
    """Saca un año YYYY de release_year, release_date, upload_date u otro texto."""
    if valor is None or valor == "":
        return ""
    s = str(valor).strip()
    if not s:
        return ""
    if re.fullmatch(r"(?:19|20)\d{2}", s):
        return s
    if re.fullmatch(r"(?:19|20)\d{6}", s):
        return s[:4]
    m = _ANIO_RE.search(s)
    return m.group(0) if m else ""


_PISTA_RE = re.compile(r"^\s*(\d+)\s*(?:/\s*(\d+))?\s*$")


def pista_fmt(numero, total=None) -> str:
    """Devuelve «N/Total» o '' si el número no es válido."""
    try:
        n = int(numero)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    try:
        tot = int(total) if total not in (None, "") else 0
    except (TypeError, ValueError):
        tot = 0
    if tot < n:
        tot = n
    return f"{n}/{tot}"


def pista_de(valor, total=None) -> str:
    """Acepta «5/12», «5», (5, 12) o [5, 12]. Devuelve «N/Total» o ''."""
    if valor is None or valor == "":
        return ""
    if isinstance(valor, (list, tuple)) and valor:
        return pista_fmt(valor[0], valor[1] if total is None and len(valor) > 1 else total)
    m = _PISTA_RE.match(str(valor).strip())
    if not m:
        return ""
    return pista_fmt(m.group(1), total if total is not None else m.group(2))


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = FEAT.sub(" ", RUIDO.sub(" ", s))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _limpiar(artist: str, title: str) -> tuple[str, str]:
    t = RUIDO.sub("", title or "").strip()
    t = t.replace("\u201c", '"').replace("\u201d", '"')
    a = re.sub(r"(\s*-\s*topic|vevo|official|oficial|music)$", "", (artist or "").strip(), flags=re.I).strip()
    if " - " in t:
        izq, der = t.split(" - ", 1)
        a, t = izq.strip(), der.strip()
    t = FEAT.sub("", t).strip(' "\'')
    return a, t


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _score(a, t, ca, ct, dur, cdur) -> float:
    st = SequenceMatcher(None, _norm(t), _norm(ct)).ratio()
    sa = SequenceMatcher(None, _norm(a), _norm(ca)).ratio()
    na, nca = _norm(a), _norm(ca)
    mismo_artista = bool(na and nca and (na in nca or nca in na))
    if mismo_artista:
        sa = max(sa, 1.0)
    s = st * 0.6 + sa * 0.4
    # Un título idéntico no basta si el artista no coincide
    # (p. ej. «Midnight mirage» de otro; evitado el 2 dic 2026).
    if not mismo_artista and sa < 0.55:
        s = min(s, 0.79)
    # la duración no importa: solo artista y título
    return s


def _ytm():
    global _YTM
    if _YTM is None:
        from ytmusicapi import YTMusic
        _YTM = YTMusic()
    return _YTM


def _album_de_ytm(r: dict) -> str:
    alb = r.get("album") or {}
    if isinstance(alb, dict):
        return (alb.get("name") or alb.get("title") or "").strip()
    return str(alb or "").strip()


_ALBUM_YTM: dict[str, dict] = {}
_DEEZER_ALBUM: dict[str, dict] = {}


def _album_ytm(album_id: str) -> dict:
    aid = (album_id or "").strip()
    if not aid:
        return {}
    if aid not in _ALBUM_YTM:
        try:
            _ALBUM_YTM[aid] = _ytm().get_album(aid) or {}
        except Exception:
            _ALBUM_YTM[aid] = {}
    return _ALBUM_YTM[aid]


def _anio_de_album_ytm(album_id: str) -> str:
    info = _album_ytm(album_id)
    return anio_de_fecha(info.get("year") or info.get("releaseDate") or info.get("release_date"))


def _pista_de_album_ytm(album_id: str, video_id: str = "", title: str = "") -> str:
    """Número de pista oficial del álbum en YouTube Music, o ''."""
    info = _album_ytm(album_id)
    tracks = info.get("tracks") or []
    try:
        total = int(info.get("trackCount") or len(tracks) or 0)
    except (TypeError, ValueError):
        total = len(tracks)
    if not tracks or total <= 0:
        return ""
    vid = (video_id or "").strip()
    if vid:
        for i, t in enumerate(tracks, 1):
            if (t.get("videoId") or "") == vid:
                return pista_fmt(t.get("trackNumber") or i, total)
    nt = _norm(title)
    if nt:
        for i, t in enumerate(tracks, 1):
            if _norm(t.get("title") or "") == nt:
                return pista_fmt(t.get("trackNumber") or i, total)
    return ""


def _album_deezer(album_id) -> dict:
    aid = str(album_id or "").strip()
    if not aid:
        return {}
    if aid not in _DEEZER_ALBUM:
        try:
            _DEEZER_ALBUM[aid] = _get(f"https://api.deezer.com/album/{urllib.parse.quote(aid)}") or {}
        except Exception:
            _DEEZER_ALBUM[aid] = {}
    return _DEEZER_ALBUM[aid]


def meta_por_videoid(video_id: str) -> dict:
    """Álbum y año oficiales de un videoId de YouTube Music. No escribe nada."""
    out = {"album": "", "year": "", "album_fuente": "", "year_fuente": "", "albumId": "",
           "videoId": video_id or "", "track": "", "track_fuente": ""}
    vid = (video_id or "").strip()
    if not vid:
        return out
    try:
        yt = _ytm()
    except Exception:
        return out
    # get_song: fecha de publicación y, a veces, el álbum en el panel.
    try:
        song = yt.get_song(vid) or {}
    except Exception:
        song = {}
    micro = ((song.get("microformat") or {}).get("microformatDataRenderer") or {})
    publish = anio_de_fecha(micro.get("releaseDate") or micro.get("publishDate") or micro.get("uploadDate"))
    # Búsqueda por canción: el mismo videoId trae el álbum de catálogo.
    try:
        rows = yt.search(vid, filter="songs", limit=8) or []
    except Exception:
        rows = []
    hit = next((r for r in rows if (r.get("videoId") or "") == vid), None)
    if hit is None:
        # a veces la búsqueda por id no lista canciones; se intenta get_watch / overlay
        try:
            rows = yt.search(f"https://music.youtube.com/watch?v={vid}", filter="songs", limit=8) or []
        except Exception:
            rows = []
        hit = next((r for r in rows if (r.get("videoId") or "") == vid), None)
    if hit is not None:
        alb = _album_de_ytm(hit)
        if alb:
            out["album"] = alb
            out["album_fuente"] = "ytm:videoId"
        alb_id = (hit.get("album") or {}).get("id") if isinstance(hit.get("album"), dict) else ""
        out["albumId"] = alb_id or ""
        # Prioridad: año del álbum oficial, después el de la búsqueda, después publish/upload.
        if alb_id:
            y = _anio_de_album_ytm(alb_id)
            if y:
                out["year"] = y
                out["year_fuente"] = "ytm:get_album"
            pista = _pista_de_album_ytm(alb_id, vid, (hit.get("title") or ""))
            if pista:
                out["track"] = pista
                out["track_fuente"] = "ytm:get_album"
        if not out["year"]:
            y = anio_de_fecha(hit.get("year"))
            if y:
                out["year"] = y
                out["year_fuente"] = "ytm:search"
    if not out["year"] and publish:
        out["year"] = publish
        out["year_fuente"] = "ytm:publishDate"
    return out


class PortadaHit:
    """(url, fuente) + album/year. Compatible con hit[0], hit[1] y unpack en dos valores."""

    __slots__ = ("url", "fuente", "album", "year", "score", "videoId", "album_fuente", "year_fuente",
                 "track", "track_fuente")

    def __init__(self, url: str, fuente: str, album: str = "", year: str = "",
                 score: float = 0.0, videoId: str = "", album_fuente: str = "", year_fuente: str = "",
                 track: str = "", track_fuente: str = ""):
        self.url = url or ""
        self.fuente = fuente or ""
        self.album = (album or "").strip()
        self.year = anio_de_fecha(year)
        self.score = float(score or 0)
        self.videoId = videoId or ""
        self.album_fuente = album_fuente or (fuente if self.album else "")
        self.year_fuente = year_fuente or (fuente if self.year else "")
        self.track = pista_de(track)
        self.track_fuente = track_fuente or (fuente if self.track else "")

    def __getitem__(self, i):
        return (self.url, self.fuente)[i]

    def __iter__(self):
        yield self.url
        yield self.fuente

    def __len__(self):
        return 2

    def __bool__(self):
        return bool(self.url or self.album or self.year or self.track)

    def __repr__(self) -> str:
        return (f"PortadaHit({self.fuente!r}, album={self.album!r}, year={self.year!r}, "
                f"track={self.track!r}, score={self.score:.2f})")


def buscar(artist: str, title: str, duration: float | None = None, video_id: str = "") -> PortadaHit | None:
    """Devuelve la portada cuadrada y, si hay match de confianza, álbum, año y n.º de pista.

    Si se pasa video_id, el álbum/año/pista del mismo video en YouTube Music tienen prioridad.
    Si no hay match exacto, solo se aceptan fuentes con score >= 0.8.
    """
    t0 = re.split(r"\s+\|\s+|\s+@\s+", title or "")[0]
    t0 = re.sub(r"[\(\[][^\)\]]*(lyrics|subtitulad|cover|live|en vivo|hq)[^\)\]]*[\)\]]|\bHQ Audio!?", "", t0, flags=re.I).strip()
    a1, t1 = _limpiar(artist, t0)
    variantes = [(a1, t1)]
    if " - " in t0:
        izq, der = [x.strip() for x in t0.split(" - ", 1)]
        variantes += [(der, izq), (artist, izq), (artist, der)]

    exact = meta_por_videoid(video_id) if video_id else {
        "album": "", "year": "", "album_fuente": "", "year_fuente": "", "track": "", "track_fuente": "",
    }
    mejor = None
    for va, vt in variantes:
        hit = _buscar1(va, vt, duration, video_id=video_id)
        if hit and (mejor is None or hit.score > mejor.score):
            mejor = hit
        if mejor and mejor.score >= 0.8 and mejor.url:
            break
    if mejor is None and not (exact.get("album") or exact.get("year") or exact.get("track")):
        return None
    if mejor is None:
        mejor = PortadaHit("", "", score=1.0, videoId=video_id or "")
    if exact.get("album"):
        mejor.album = exact["album"]
        mejor.album_fuente = exact.get("album_fuente") or "ytm:videoId"
        mejor.score = max(mejor.score, 1.0)
        mejor.videoId = video_id or mejor.videoId
    if exact.get("year"):
        mejor.year = exact["year"]
        mejor.year_fuente = exact.get("year_fuente") or "ytm:videoId"
    if exact.get("track"):
        mejor.track = pista_de(exact["track"])
        mejor.track_fuente = exact.get("track_fuente") or "ytm:videoId"
        mejor.score = max(mejor.score, 1.0)
        mejor.videoId = video_id or mejor.videoId
    if not mejor.url and not mejor.album and not mejor.year and not mejor.track:
        return None
    return mejor


def _buscar1(a: str, t: str, duration: float | None, video_id: str = "") -> PortadaHit | None:
    a, t = _limpiar(a, t) if " - " not in t else (a, t)
    q = f"{a} {t}".strip()
    mejor_art = None  # (score, url, fuente)
    mejor_meta = None  # dict: score, album, year, fuentes, vid, track

    def _guardar_meta(sc, album, year, album_fuente, year_fuente, vid="", track="", track_fuente=""):
        nonlocal mejor_meta
        album = (album or "").strip()
        year = anio_de_fecha(year)
        track = pista_de(track)
        if not album and not year and not track:
            return
        cand = {
            "score": sc, "album": album, "year": year, "album_fuente": album_fuente,
            "year_fuente": year_fuente, "vid": vid, "track": track,
            "track_fuente": track_fuente if track else "",
        }
        if mejor_meta is None or sc > mejor_meta["score"] or (
            sc == mejor_meta["score"] and track and not mejor_meta.get("track")
        ):
            mejor_meta = cand

    try:
        d = _get("https://itunes.apple.com/search?" + urllib.parse.urlencode({"term": q, "entity": "song", "limit": 10}))
        for r in d.get("results", []):
            sc = _score(a, t, r.get("artistName", ""), r.get("trackName", ""), duration, (r.get("trackTimeMillis") or 0) / 1000)
            art = r.get("artworkUrl100") or ""
            if art and (mejor_art is None or sc > mejor_art[0]):
                mejor_art = (sc, re.sub(r"/\d+x\d+bb\.", "/1400x1400bb.", art), "Apple Music")
            _guardar_meta(
                sc, r.get("collectionName") or "", r.get("releaseDate") or "",
                "Apple Music", "Apple Music",
                track=pista_fmt(r.get("trackNumber"), r.get("trackCount")),
                track_fuente="Apple Music",
            )
    except Exception:  # noqa: S110  (Apple Music no respondió: se prueba la fuente siguiente)
        pass
    if mejor_art and mejor_art[0] >= 0.8:
        return _hit_de(mejor_art, mejor_meta, umbral=0.8)

    try:
        for r in _ytm().search(q, filter="songs", limit=10) or []:
            arts = ", ".join(x.get("name", "") for x in (r.get("artists") or []))
            sc = _score(a, t, arts, r.get("title", ""), duration, r.get("duration_seconds") or 0)
            vid = r.get("videoId") or ""
            if video_id and vid == video_id:
                sc = max(sc, 1.0)
            th = (r.get("thumbnails") or [{}])[-1].get("url", "")
            if th and "googleusercontent" in th and (mejor_art is None or sc > mejor_art[0]):
                mejor_art = (sc, re.sub(r"=w\d+-h\d+.*$", "=w1400-h1400-l90-rj", th), "YouTube Music")
            alb = _album_de_ytm(r)
            year = anio_de_fecha(r.get("year"))
            alb_id = (r.get("album") or {}).get("id") if isinstance(r.get("album"), dict) else ""
            if alb and not year and alb_id and sc >= 0.8:
                year = _anio_de_album_ytm(alb_id)
            pista = _pista_de_album_ytm(alb_id, vid or video_id, r.get("title") or t) if alb_id else ""
            _guardar_meta(
                sc, alb, year,
                "YouTube Music" if not (video_id and vid == video_id) else "ytm:videoId",
                "YouTube Music" if year else "", vid,
                track=pista, track_fuente="YouTube Music" if pista else "",
            )
    except Exception:  # noqa: S110  (YouTube Music no respondió: se prueba la fuente siguiente)
        pass
    if mejor_art and mejor_art[0] >= 0.8:
        return _hit_de(mejor_art, mejor_meta, umbral=0.8)

    try:
        d = _get("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": q, "limit": 10}))
        for r in d.get("data", []):
            sc = _score(a, t, (r.get("artist") or {}).get("name", ""), r.get("title", ""), duration, r.get("duration") or 0)
            alb = r.get("album") or {}
            art = alb.get("cover_xl") or ""
            if art and (mejor_art is None or sc > mejor_art[0]):
                mejor_art = (sc, art, "Deezer")
            pos, total, alb_id = r.get("track_position"), alb.get("nb_tracks"), alb.get("id")
            if pos and not total and alb_id and sc >= 0.8:
                total = _album_deezer(alb_id).get("nb_tracks")
            pista = pista_fmt(pos, total)
            _guardar_meta(
                sc, alb.get("title") or "", r.get("release_date") or alb.get("release_date") or "",
                "Deezer", "Deezer",
                track=pista, track_fuente="Deezer" if pista else "",
            )
    except Exception:  # noqa: S110  (Deezer no respondió: queda la mejor encontrada)
        pass
    if mejor_art and mejor_art[0] >= 0.8:
        return _hit_de(mejor_art, mejor_meta, umbral=0.8)
    # Sin portada de confianza, igual se puede devolver álbum/año si pasaron el umbral.
    if mejor_meta and mejor_meta["score"] >= 0.8:
        return _hit_de(None, mejor_meta, umbral=0.8)
    return None


def _hit_de(mejor_art, mejor_meta, umbral: float = 0.8) -> PortadaHit | None:
    url = fuente = ""
    score = 0.0
    if mejor_art and mejor_art[0] >= umbral:
        score, url, fuente = mejor_art
    album = year = album_fuente = year_fuente = vid = track = track_fuente = ""
    if mejor_meta and mejor_meta["score"] >= umbral:
        album = mejor_meta.get("album") or ""
        year = mejor_meta.get("year") or ""
        album_fuente = mejor_meta.get("album_fuente") or ""
        year_fuente = mejor_meta.get("year_fuente") or ""
        vid = mejor_meta.get("vid") or ""
        track = mejor_meta.get("track") or ""
        track_fuente = mejor_meta.get("track_fuente") or ""
        score = max(score, mejor_meta["score"])
    if not url and not album and not year and not track:
        return None
    return PortadaHit(url, fuente, album=album, year=year, score=score, videoId=vid,
                      album_fuente=album_fuente, year_fuente=year_fuente,
                      track=track, track_fuente=track_fuente)


def _tamano_img(img, ffmpeg="ffmpeg") -> tuple[int, int] | None:
    """Ancho y alto de una imagen, o None si no se puede leer."""
    import json, subprocess
    from pathlib import Path
    img = Path(img)
    if not img.is_file():
        return None
    probe = "ffprobe"
    if ffmpeg.endswith("ffmpeg"):
        probe = ffmpeg[:-7] + "ffprobe" if ffmpeg.endswith("/ffmpeg") or ffmpeg == "ffmpeg" else "ffprobe"
        if ffmpeg.endswith("ffmpeg"):
            probe = ffmpeg[:-6] + "ffprobe"
    try:
        r = subprocess.run(
            [probe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "json", str(img)],
            capture_output=True, text=True, timeout=20,
        )
        streams = (json.loads(r.stdout or "{}") or {}).get("streams") or []
        if streams and streams[0].get("width") and streams[0].get("height"):
            return int(streams[0]["width"]), int(streams[0]["height"])
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(img)],
            capture_output=True, text=True, timeout=20,
        )
        w = h = None
        for line in (r.stdout or "").splitlines():
            if "pixelWidth" in line:
                w = int(line.split()[-1])
            elif "pixelHeight" in line:
                h = int(line.split()[-1])
        if w and h:
            return w, h
    except Exception:
        pass
    return None


def es_miniatura_video(img, ffmpeg="ffmpeg") -> bool:
    """True si la imagen no es una portada cuadrada real (16:9, letterbox o padding)."""
    import subprocess
    from pathlib import Path
    img = Path(img)
    tam = _tamano_img(img, ffmpeg=ffmpeg)
    if not tam:
        return True
    w, h = tam
    if w < 50 or h < 50:
        return True
    if abs(w - h) / max(w, h) > 0.04:
        return True
    # Cuadrada pero con barras negras: al quitarlas deja de ser cuadrada (miniatura padded).
    try:
        d = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(img),
             "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", d.stderr or "")
        if m:
            cw, ch = int(m[-1][0]), int(m[-1][1])
            if cw > 50 and ch > 50 and abs(cw - ch) / max(cw, ch) > 0.08:
                return True
    except Exception:
        pass
    return False

# Póster estilo Videoteca (fallback cuando no hay portada oficial).
import hashlib
import math
import random
from pathlib import Path

# 24 paletas editoriales (fondo, tinta, texto). Las 8 primeras son las originales.
PALETAS = [
    ((58, 21, 32), (232, 214, 186), (232, 214, 186)),   # vino
    ((58, 36, 24), (232, 212, 176), (232, 212, 176)),   # siena
    ((18, 24, 46), (232, 224, 196), (232, 224, 196)),   # navy
    ((22, 22, 24), (196, 164, 106), (196, 164, 106)),   # carbón y oro
    ((42, 51, 64), (214, 222, 196), (232, 222, 196)),   # pizarra
    ((16, 36, 40), (186, 214, 196), (224, 232, 220)),   # petróleo
    ((28, 36, 22), (214, 216, 176), (232, 228, 200)),   # bosque
    ((40, 24, 48), (220, 196, 214), (236, 220, 230)),   # ciruela
    ((86, 38, 28), (236, 220, 196), (240, 226, 204)),   # terracota / crema
    ((12, 42, 36), (222, 204, 166), (232, 218, 186)),   # esmeralda profundo / arena
    ((20, 22, 58), (240, 232, 214), (244, 236, 220)),   # índigo / marfil
    ((64, 42, 18), (232, 222, 200), (240, 230, 208)),   # ocre oscuro / hueso
    ((62, 32, 40), (222, 218, 212), (232, 228, 222)),   # rosa viejo / grafito
    ((14, 28, 70), (236, 196, 164), (242, 210, 182)),   # cobalto nocturno / durazno
    ((32, 46, 36), (232, 224, 204), (240, 232, 214)),   # salvia / crema
    ((74, 28, 16), (236, 220, 196), (242, 228, 206)),   # naranja quemado / tinta
    ((48, 24, 64), (210, 214, 222), (226, 228, 234)),   # amatista / plata
    ((32, 22, 16), (214, 190, 150), (228, 208, 172)),   # espresso / arena
    ((58, 28, 20), (198, 206, 212), (214, 220, 224)),   # cobre / pizarra
    ((72, 16, 28), (236, 224, 204), (242, 232, 214)),   # carmesí / hueso
    ((36, 38, 18), (196, 164, 96), (214, 190, 124)),    # oliva / oro
    ((10, 32, 52), (226, 228, 230), (236, 238, 240)),   # azul oceánico / perla
    ((38, 22, 30), (210, 186, 208), (228, 210, 224)),   # ciruela ahumada / lila
    ((14, 14, 16), (240, 232, 214), (244, 236, 220)),   # obsidiana / marfil
]
N_MOTIVOS = 20
# Posición y escala del motivo: digest[6] % 4  →  24 × 20 × 4 = 1.920
VARIANTES = (
    (0.62, 0.46, 1.00),
    (0.50, 0.44, 0.92),
    (0.68, 0.40, 1.08),
    (0.56, 0.38, 0.84),
)


def _font_paths() -> list[Path]:
    here = Path(__file__).resolve().parent
    return [
        here / "BebasNeue-Regular.ttf",
        Path("/usr/share/fonts/truetype/sand-box/google/Bebas Neue/BebasNeue-Regular.ttf"),
        Path("/Library/Fonts/BebasNeue-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Narrow.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]


def _font_file() -> str | None:
    for p in _font_paths():
        if p.is_file():
            return str(p)
    return None


def _estilo(artist: str, title: str) -> dict:
    digest = hashlib.md5(f"{artist}|{title}".encode()).digest()
    pal = PALETAS[digest[0] % len(PALETAS)]
    return {
        "bg": pal[0],
        "ink": pal[1],
        "text": pal[2],
        "motif": digest[1] % N_MOTIVOS,
        "noise": int.from_bytes(digest[2:6], "big"),
        "variant": digest[6] % 4,
    }


def _titulo_limpio(title: str) -> str:
    import re
    t = title or ""
    t = re.sub(
        r"[\(\[][^\)\]]*(official|oficial|video|audio|lyric|letra|visuali[sz]er|hd|4k|remaster|explicit|album version|music video|clip)[^\)\]]*[\)\]]",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(r"\s+", " ", t).strip()
    return t.upper() if t else ""


def _artista_limpio(artist: str) -> str:
    import re
    a = re.sub(r"\s+", " ", (artist or "").strip())
    return a.upper()


def _text_width(text: str, font, tracking: float = 0) -> float:
    if not text:
        return 0
    return sum(font.getlength(ch) for ch in text) + tracking * max(len(text) - 1, 0)


def _draw_tracked(draw, xy, text, font, fill, tracking=0):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking
    return x


def _envolver(text: str, font, max_w: float, tracking: float = 0) -> list[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if _text_width(trial, font, tracking) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [text]


def _grain(img, seed: int, amount: int = 22, bg=(0, 0, 0)):
    """Añade grano. La viñeta oscurece el fondo, no toma el color del motivo."""
    from PIL import Image, ImageFilter, ImageDraw as ID
    size = img.size[0]
    try:
        import numpy as np
        rng = np.random.default_rng(seed)
        n = rng.integers(-amount, amount + 1, (size, size, 3), dtype=np.int16)
        arr = np.array(img, dtype=np.int16) + n
        grain = Image.fromarray(arr.clip(0, 255).astype("uint8"), "RGB")
    except Exception:
        rng = random.Random(seed)
        small = max(200, size // 4)
        noise = Image.new("L", (small, small))
        px = noise.load()
        for y in range(small):
            for x in range(small):
                px[x, y] = rng.randint(0, 255)
        noise = noise.resize((size, size), Image.Resampling.BILINEAR)
        arr_l = list(img.getdata())
        # slow but rare fallback: blend luminance
        from PIL import ImageChops, ImageEnhance
        noise_rgb = Image.merge("RGB", (noise, noise, noise))
        grain = Image.blend(img, noise_rgb, 0.08)
    vig = Image.new("L", (size, size), 0)
    d = ID.Draw(vig)
    inset = int(size * 0.06)
    d.ellipse((inset, inset, size - inset, size - inset), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(radius=size * 0.14))
    dark = Image.new("RGB", (size, size), tuple(max(0, int(c * 0.72)) for c in bg))
    return Image.composite(grain, Image.blend(grain, dark, 0.22), vig)


def _draw_motif(draw, size: int, ink: tuple, motif: int, variant: int, bg=(0, 0, 0)) -> None:
    """Motivos geométricos a la derecha/centro, dejando libre título (abajo izq.) y artista (arriba der.)."""
    s = size
    vf, vy, sc = VARIANTES[variant % 4]
    cx = int(s * vf)
    cy = int(s * vy)
    ox, oy = s * 0.62, s * 0.46
    ink_dim = tuple(max(0, int(c * 0.55)) for c in ink)

    def xf(x, y):
        return (int(cx + (x - ox) * sc), int(cy + (y - oy) * sc))

    def rs(r):
        return max(1, int(r * sc))

    def sw(div, floor=2):
        return max(floor, int(s * sc / div))

    def circle(c, r, width=None, fill=None):
        box = (c[0] - r, c[1] - r, c[0] + r, c[1] + r)
        if fill is not None:
            draw.ellipse(box, fill=fill)
        if width:
            draw.ellipse(box, outline=ink, width=width)

    def line(pts, width):
        if len(pts) >= 2:
            draw.line(pts, fill=ink, width=width, joint="curve")

    def poly(pts, width=None, fill=None):
        if fill is not None:
            draw.polygon(pts, fill=fill)
        if width and pts:
            line(list(pts) + [pts[0]], width)

    if motif == 0:
        # sol / luna descentrado
        r = rs(int(s * 0.22))
        circle((cx, cy), r, fill=ink)
        circle((cx, cy), int(r * 1.28), width=max(3, sw(200, 3)))
    elif motif == 1:
        # vinilo: aros concéntricos
        r = rs(int(s * 0.28))
        circle((cx, cy), r, width=sw(90, 6))
        for k in (0.22, 0.38, 0.52, 0.66, 0.80):
            circle((cx, cy), int(r * k), width=max(2, sw(280)))
        circle((cx, cy), int(r * 0.14), fill=ink)
    elif motif == 2:
        # dos círculos que se superponen
        r = rs(int(s * 0.18))
        off = rs(int(s * 0.11))
        offy = rs(int(s * 0.02))
        circle((cx - off, cy), r, width=sw(90, 6))
        circle((cx + off, cy + offy), r, width=sw(90, 6))
    elif motif == 3:
        # círculo incompleto (arco)
        r = rs(int(s * 0.26))
        box = (cx - r, cy - r, cx + r, cy + r)
        draw.arc(box, start=40, end=300, fill=ink, width=max(8, sw(70, 8)))
        circle((cx + r, cy), max(6, sw(70, 6)), fill=ink)
    elif motif == 4:
        # barras diagonales
        a, b = xf(int(s * 0.35), int(s * 0.15)), xf(int(s * 0.95), int(s * 0.72))
        c, d = xf(int(s * 0.42), int(s * 0.10)), xf(int(s * 0.98), int(s * 0.64))
        line([a, b], max(10, sw(55, 10)))
        line([c, d], max(3, sw(140, 3)))
    elif motif == 5:
        # horizonte + sol
        sun = rs(int(s * 0.16))
        circle(xf(int(s * 0.62), int(s * 0.42)), sun, fill=ink)
        y_h = int(s * 0.52)
        e1a, e1b = xf(int(-s * 0.1), y_h), xf(int(s * 0.7), int(s * 1.15))
        e2a, e2b = xf(int(s * 0.4), int(y_h * 0.98)), xf(int(s * 1.2), int(s * 1.2))
        draw.ellipse((e1a[0], e1a[1], e1b[0], e1b[1]), fill=ink_dim)
        draw.ellipse((e2a[0], e2a[1], e2b[0], e2b[1]), fill=ink_dim)
    elif motif == 6:
        # anillo grande + punto (caminante)
        r = rs(int(s * 0.30))
        circle((cx, cy), r, width=max(5, sw(100, 5)))
        circle((cx, cy), int(r * 0.86), width=max(2, sw(220)))
        circle((cx + int(r * 0.72), cy + int(r * 0.28)), max(8, sw(70, 8)), fill=ink)
    elif motif == 7:
        # arco bajo + círculo (paisaje mínimo)
        r = rs(int(s * 0.20))
        circle(xf(int(s * 0.58), int(s * 0.40)), r, fill=ink)
        a, b = xf(int(s * 0.08), int(s * 0.35)), xf(int(s * 1.05), int(s * 1.35))
        draw.arc((a[0], a[1], b[0], b[1]), start=200, end=340, fill=ink, width=max(6, sw(80, 6)))
    elif motif == 8:
        # eclipse lunar
        r = rs(int(s * 0.22))
        circle((cx, cy), r, fill=ink)
        circle((cx + rs(int(s * 0.10)), cy - rs(int(s * 0.04))), int(r * 0.92), fill=bg)
        circle((cx, cy), int(r * 1.32), width=max(3, sw(200, 3)))
    elif motif == 9:
        # constelación con nodos y líneas
        nodes = [
            (-0.16, -0.10), (-0.04, -0.16), (0.10, -0.08),
            (0.18, 0.04), (0.06, 0.12), (-0.10, 0.08),
            (0.00, -0.02), (0.14, -0.18),
        ]
        pts = [(cx + rs(int(s * x)), cy + rs(int(s * y))) for x, y in nodes]
        edges = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (1, 6), (6, 3), (2, 7)]
        for i, j in edges:
            line([pts[i], pts[j]], max(2, sw(220)))
        for pt in pts:
            circle(pt, max(5, sw(90, 5)), fill=ink)
    elif motif == 10:
        # ondas paralelas suaves
        n_pts = 48
        for i in range(5):
            pts = []
            for k in range(n_pts + 1):
                t = k / n_pts
                x = s * (0.38 + 0.50 * t)
                y = s * 0.46 + (i - 2) * s * 0.055 + math.sin(t * math.pi * 2.2 + i * 0.7) * s * 0.028
                pts.append(xf(x, y))
            line(pts, max(3, sw(160, 3)))
    elif motif == 11:
        # rayos de sol mínimos
        r = rs(int(s * 0.13))
        circle((cx, cy), r, fill=ink)
        for i in range(8):
            ang = math.radians(-90 + i * 45 + 8)
            inner, outer = r * 1.28, r * 1.72
            line(
                [
                    (cx + int(inner * math.cos(ang)), cy + int(inner * math.sin(ang))),
                    (cx + int(outer * math.cos(ang)), cy + int(outer * math.sin(ang))),
                ],
                max(5, sw(110, 5)),
            )
    elif motif == 12:
        # retícula Bauhaus
        cell = rs(int(s * 0.11))
        kinds = [
            "sq", "fc", "ci",
            "fs", "ci", "fc",
            "ci", "sq", "fs",
        ]
        for n, kind in enumerate(kinds):
            i, j = n % 3, n // 3
            x = cx + (i - 1) * cell
            y = cy + (j - 1) * cell
            half = int(cell * 0.36)
            box = (x - half, y - half, x + half, y + half)
            if kind == "ci":
                circle((x, y), half, width=max(3, sw(160, 3)))
            elif kind == "fc":
                circle((x, y), half, fill=ink)
            elif kind == "sq":
                draw.rectangle(box, outline=ink, width=max(3, sw(160, 3)))
            else:
                draw.rectangle(box, fill=ink)
    elif motif == 13:
        # rombos / cuadrados concéntricos
        def diamond(r, width):
            poly(
                [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)],
                width=width,
            )

        for k, div in ((0.26, 70), (0.19, 110), (0.12, 150), (0.06, 180)):
            diamond(rs(int(s * k)), max(3, sw(div, 3)))
        half = rs(int(s * 0.155))
        draw.rectangle((cx - half, cy - half, cx + half, cy + half), outline=ink, width=max(2, sw(200)))
    elif motif == 14:
        # mosaico de cuartos de círculo
        cell = rs(int(s * 0.13))
        x0, y0 = cx - int(1.5 * cell), cy - cell
        for j in range(2):
            for i in range(3):
                x, y = x0 + i * cell, y0 + j * cell
                if (i + j) % 2 == 0:
                    box = (x - cell, y - cell, x + cell, y + cell)
                    start, end = 0, 90
                else:
                    box = (x, y, x + 2 * cell, y + 2 * cell)
                    start, end = 180, 270
                draw.pieslice(box, start=start, end=end, fill=ink)
    elif motif == 15:
        # barras de onda sonora
        n, bar_w, gap = 13, max(4, rs(int(s * 0.016))), max(3, rs(int(s * 0.012)))
        total = n * bar_w + (n - 1) * gap
        x0 = cx - total // 2
        for i in range(n):
            h = max(8, int((0.06 + 0.28 * abs(math.sin(i * 0.70 + 0.4))) * s * sc))
            x = x0 + i * (bar_w + gap)
            draw.rectangle((x, cy - h // 2, x + bar_w, cy + h // 2), fill=ink)
    elif motif == 16:
        # órbitas elípticas
        def ell(rw, rh, width):
            draw.ellipse((cx - rw, cy - rh, cx + rw, cy + rh), outline=ink, width=width)

        ell(rs(int(s * 0.28)), rs(int(s * 0.14)), max(3, sw(160, 3)))
        ell(rs(int(s * 0.16)), rs(int(s * 0.24)), max(3, sw(160, 3)))
        ell(rs(int(s * 0.22)), rs(int(s * 0.10)), max(2, sw(220)))
        circle((cx, cy), max(6, sw(80, 6)), fill=ink)
        circle((cx + rs(int(s * 0.28)), cy), max(8, sw(70, 8)), fill=ink)
    elif motif == 17:
        # cumbre minimalista con luna
        moon = rs(int(s * 0.07))
        circle((cx + rs(int(s * 0.12)), cy - rs(int(s * 0.16))), moon, fill=ink)
        circle((cx + rs(int(s * 0.16)), cy - rs(int(s * 0.18))), int(moon * 0.78), fill=bg)
        pts = [
            (cx - rs(int(s * 0.28)), cy + rs(int(s * 0.20))),
            (cx - rs(int(s * 0.08)), cy - rs(int(s * 0.06))),
            (cx + rs(int(s * 0.04)), cy + rs(int(s * 0.10))),
            (cx + rs(int(s * 0.16)), cy - rs(int(s * 0.02))),
            (cx + rs(int(s * 0.32)), cy + rs(int(s * 0.20))),
        ]
        line(pts, max(6, sw(90, 6)))
    elif motif == 18:
        # prisma / triángulo limpio
        r = rs(int(s * 0.24))
        h = int(r * 0.866)
        outer = [(cx, cy - r), (cx + h, cy + r // 2), (cx - h, cy + r // 2)]
        poly(outer, width=max(6, sw(90, 6)))
        r2, h2 = int(r * 0.52), int(r * 0.52 * 0.866)
        inner = [(cx, cy - r2), (cx + h2, cy + r2 // 2), (cx - h2, cy + r2 // 2)]
        poly(inner, width=max(3, sw(160, 3)))
        line([(cx, cy - r), (cx, cy + r // 2)], max(2, sw(200)))
    else:
        # arcos apilados
        base = cy + rs(int(s * 0.06))
        for rf, div in ((0.12, 120), (0.18, 100), (0.24, 90), (0.30, 80)):
            r = rs(int(s * rf))
            draw.arc((cx - r, base - r, cx + r, base + r), start=180, end=0, fill=ink, width=max(5, sw(div, 5)))



def generar_poster(artist: str, title: str, dest, size: int = 1400):
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    st = _estilo(artist, title)
    img = Image.new("RGB", (size, size), st["bg"])
    # For motif 0 crescent we may need to punch bg — draw motifs on a layer
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw_l = ImageDraw.Draw(layer)
    ink = st["ink"] + (255,)
    # temporarily set ink on RGB drawer after merge
    draw_rgb = ImageDraw.Draw(img)
    _draw_motif(draw_rgb, size, st["ink"], st["motif"], st["variant"], bg=st["bg"])

    # motif 0: if we wanted a crescent, punch a bg circle — skip, filled circle is fine
    # Motif 5 hills overpainted the bottom — that's ok if typography contrast works; use text color

    img = _grain(img, st["noise"], bg=st["bg"])

    # typography
    font_path = _font_file()
    title_s = _titulo_limpio(title)
    artist_s = _artista_limpio(artist)
    margin = int(size * 0.05)
    max_title_w = size - margin * 2

    def load(sz):
        if font_path:
            try:
                return ImageFont.truetype(font_path, sz)
            except Exception:
                pass
        return ImageFont.load_default()

    # shrink title until it fits in at most 3 lines
    title_size = int(size * 0.15)
    if len(title_s) > 10:
        title_size = int(size * 0.125)
    if len(title_s) > 16:
        title_size = int(size * 0.10)
    f_title = load(title_size)
    track_t = 2 if len(title_s) < 12 else 1
    lines = _envolver(title_s, f_title, max_title_w, track_t)
    while len(lines) > 3 and title_size > 28:
        title_size = int(title_size * 0.88)
        f_title = load(title_size)
        lines = _envolver(title_s, f_title, max_title_w, track_t)

    f_art = load(max(18, int(size * 0.026)))
    track_a = max(3, int(size * 0.004))
    draw = ImageDraw.Draw(img)
    if artist_s:
        aw = _text_width(artist_s, f_art, track_a)
        _draw_tracked(draw, (size - margin - aw, int(size * 0.04)), artist_s, f_art, st["text"], track_a)

    ascent, descent = f_title.getmetrics()
    line_h = ascent + descent + int(title_size * 0.06)
    block_h = line_h * len(lines) - int(title_size * 0.06)
    y = size - margin - block_h
    for line in lines:
        _draw_tracked(draw, (margin, y), line, f_title, st["text"], track_t)
        y += line_h

    suf = dest.suffix.lower()
    if suf == ".png":
        img.save(dest, "PNG", optimize=True)
    else:
        if suf not in {".jpg", ".jpeg"}:
            dest = dest.with_suffix(".jpg")
        img.save(dest, "JPEG", quality=93, subsampling=0, optimize=True)
    return dest


def _generar_portada_pil(artist: str, title: str, dest, size: int = 1400):
    return generar_poster(artist, title, dest, size=size)


def _generar_portada_swift(artist: str, title: str, dest, size: int = 1400):
    """Fallback en Mac (AppKit) cuando no hay Pillow."""
    import json, subprocess
    from pathlib import Path
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    st = _estilo(artist, title)
    payload = {
        "artist": _artista_limpio(artist),
        "title": _titulo_limpio(title),
        "dest": str(dest),
        "size": int(size),
        "bg": list(st["bg"]),
        "ink": list(st["ink"]),
        "text": list(st["text"]),
        "motif": int(st["motif"]),
        "noise": int(st["noise"]),
        "variant": int(st["variant"]),
        "font": _font_file() or "",
    }
    src = Path(__file__).resolve().parent / "generar_portada.swift"
    if not src.is_file():
        raise FileNotFoundError("falta generar_portada.swift")
    r = subprocess.run(
        ["swift", str(src), json.dumps(payload, ensure_ascii=False)],
        capture_output=True, text=True, timeout=90,
    )
    if r.returncode != 0 or not dest.is_file() or dest.stat().st_size < 32:
        err = (r.stderr or r.stdout or "swift falló").strip()[:300]
        raise RuntimeError(err)
    return dest


def generar_portada(artist: str, title: str, dest, size: int = 1400):
    """Crea una portada cuadrada estilo póster Videoteca en dest y la devuelve."""
    import sys
    from pathlib import Path
    dest = Path(dest)
    here = Path(__file__).resolve().parent
    extras = [here / "pydeps", Path("/tmp/pantallazos-musica/pydeps")]
    for extra in extras:
        if extra.is_dir() and str(extra) not in sys.path:
            sys.path.insert(0, str(extra))
    try:
        import PIL  # noqa: F401
        return _generar_portada_pil(artist, title, dest, size=size)
    except ImportError:
        pass
    return _generar_portada_swift(artist, title, dest, size=size)


def recortar_cuadrado(img, ffmpeg="ffmpeg", artist: str = "", title: str = ""):
    """Ya no recorta miniaturas de video.

    Si la imagen no es una portada cuadrada real y hay artista/título, la
    reemplaza por un póster estilo Videoteca. Si no hay nombres, deja
    el archivo como está (no lo recorta).
    """
    from pathlib import Path
    img = Path(img)
    if not img.is_file():
        return img
    if not es_miniatura_video(img, ffmpeg=ffmpeg):
        return img
    if not (artist or title):
        return img
    try:
        return generar_portada(artist, title, img)
    except Exception:
        return img
