#!/usr/bin/env python3
# ⚠️ REGLA SUBIDAS PROPIAS (Gianca, 19 nov 2026)
# Cada canción que se suba a YouTube Music (Videoteca Original) se agrega el mismo
# día a subidas_propias.json (carpeta del script en el Mac y copia en el Drive),
# SIEMPRE con su videoId + artist + title + duration (segundos). Sin videoId el
# script no la reconoce en las playlists (yt-dlp la ve como «video privado» sin
# datos) y la intentaría bajar o la contaría como fallida.
# Cómo: agregar {"videoId", "artist", "title", "album", "duration", "playlists"} a
# «canciones». El videoId sale de ytmusic_library.json (miniatura i9.ytimg.com o
# www.gstatic.com) o del enlace music.youtube.com/watch?v=… de la subida.
"""Ayudas compartidas para bajar audio de YouTube/YouTube Music con yt-dlp.

Sin tokens: no lee oauth.json ni client secrets. Si hay cookies, viven en una
ruta privada fuera del Drive y nunca se imprimen. Si cookies.txt no tiene una
sesión válida, o si yt-dlp falla con cookies, se reintenta sin --cookies (temas públicos). Audio: bestaudio[ext=m4a],
remux ffmpeg -c copy, sin recodificar.
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



# Abierto desde el Finder (Videoteca Downloader.app) el PATH no trae Homebrew,
# y yt-dlp/ffmpeg viven en /opt/homebrew/bin. Se agregan acá para todos los scripts.
_RUTAS_EXTRA = ("/opt/homebrew/bin", "/usr/local/bin")
_path = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
for _r in reversed(_RUTAS_EXTRA):
    if _r not in _path and os.path.isdir(_r):
        _path.insert(0, _r)
os.environ["PATH"] = os.pathsep.join(_path or ["/usr/bin", "/bin", "/usr/sbin", "/sbin"])

YTDLP_FORMAT = "bestaudio[ext=m4a]"
YTDLP = "yt-dlp"
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
INVALIDOS = '<>:"/\\|?*\n\r\t'
MUSIC_DEFAULT = "/Users/aussiehygge/Music"
APP_SUPPORT = _dd()
COOKIES_PRIVADAS = APP_SUPPORT / "cookies.txt"
# En la caja, por si se prueba ahí (también fuera de Drive).
COOKIES_CAJA = Path("/home/box/state/ytmusic/cookies.txt")

PREMIUM_MARCAS = (
    "premium",
    "music premium",
    "this video is not available",
    "join this channel",
    "members-only",
    "members only",
    "sign in to confirm",
    "login required",
    "only available to youtube music",
    "requires authentication",
    "http error 403",
    "403: forbidden",
    "requested format not available",
    "video unavailable",
    "video is unavailable",
    "private video",
)



def anio_de_fecha(valor) -> str:
    """Saca un año YYYY de release_year, release_date (YYYYMMDD o ISO) o upload_date."""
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


def _mutagen_mp4():
    """mutagen.mp4.MP4, usando el mutagen que trae yt-dlp si no está instalado aparte."""
    try:
        from mutagen.mp4 import MP4
        return MP4
    except ImportError:
        import sys
        for root in Path("/opt/homebrew/Cellar/yt-dlp").glob("*/libexec/lib/python*/site-packages"):
            s = str(root)
            if s not in sys.path:
                sys.path.append(s)
        from mutagen.mp4 import MP4
        return MP4


def actualizar_tags_m4a(path: Path, *, album: str | None = None, year: str | None = None) -> None:
    """Escribe solo ©alb y/o ©day en el m4a. No toca el audio ni la carátula."""
    path = Path(path)
    MP4 = _mutagen_mp4()
    audio = MP4(str(path))
    if album is not None and str(album).strip():
        audio["\xa9alb"] = [str(album).strip()]
    if year is not None and str(year).strip():
        y = anio_de_fecha(year) or str(year).strip()
        audio["\xa9day"] = [y]
    audio.save()


def which(name: str) -> str:
    found = shutil.which(name)
    return found or name


def sanitizar_error(texto: str, limite: int = 400) -> str:
    """Recorta un error de yt-dlp/ffmpeg y tapa posibles secretos."""
    t = (texto or "").replace("\r", "\n")
    t = re.sub(r"[A-Za-z0-9._%+\-]+=[^\s;&]{16,}", "*=redactado", t)
    t = re.sub(r"(cookie|authorization|bearer|token|oauth)[=: ]+\S+", r"\1=redactado", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    return t[-limite:]


def es_error_premium(texto: str) -> bool:
    n = (texto or "").casefold()
    return any(m in n for m in PREMIUM_MARCAS)


def nombre_archivo(artista: str, titulo: str) -> str:
    raw = f"{artista} - {titulo}".strip(" -")
    for ch in INVALIDOS:
        raw = raw.replace(ch, "-")
    raw = re.sub(r" +", " ", raw).strip(" .")
    return f"{raw}.m4a" if raw else "sin-nombre.m4a"


def ya_existe(dest_dir: Path, stem: str) -> Path | None:
    if not dest_dir.is_dir():
        return None
    clave = stem.casefold()
    for cand in dest_dir.glob("*.m4a"):
        if cand.stem.casefold() == clave:
            return cand
    return None


def cookies_path() -> Path | None:
    for p in (COOKIES_PRIVADAS, COOKIES_CAJA):
        if p.is_file() and p.stat().st_size > 0:
            return p
    return None


def cookies_sesion_valida(path: Path | None = None) -> bool:
    """True solo si cookies.txt tiene una sesión de YouTube y estado_sesion no la dio por vencida."""
    p = path or cookies_path()
    if p is None or not p.is_file():
        return False
    # Si sesion_ytm.py ya comprobó que la sesión local no sirve, no se la pasamos a yt-dlp.
    estado = APP_SUPPORT / "estado_sesion.json"
    try:
        est = json.loads(estado.read_text(encoding="utf-8"))
        if isinstance(est, dict) and est.get("ok_local") is False:
            return False
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    cj = http.cookiejar.MozillaCookieJar(str(p))
    try:
        cj.load(ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError):
        return False
    return any(c.name in ("SAPISID", "__Secure-3PAPISID") and c.domain.endswith("youtube.com") for c in cj)


def args_cookies(browser: str | None = None) -> list[str]:
    """Argumentos de cookies para yt-dlp. Nunca incluye el contenido.
    Si cookies.txt no tiene sesión válida, no agrega --cookies."""
    if browser:
        return ["--cookies-from-browser", browser]
    path = cookies_path()
    if path and cookies_sesion_valida(path):
        return ["--cookies", str(path)]
    return []


def ytdlp_base(browser: str | None = None, usar_cookies: bool = True) -> list[str]:
    cmd = [which(YTDLP), "--no-progress", "--no-warnings", "--no-update", "--js-runtimes", "node"]
    if usar_cookies:
        cmd.extend(args_cookies(browser))
    return cmd


def correr(cmd: list[str], timeout: int | None = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _cmd_usa_cookies(cmd: list[str]) -> bool:
    return "--cookies" in cmd or "--cookies-from-browser" in cmd


def _sin_args_cookies(cmd: list[str]) -> list[str]:
    out: list[str] = []
    saltar = 0
    for a in cmd:
        if saltar:
            saltar -= 1
            continue
        if a in ("--cookies", "--cookies-from-browser"):
            saltar = 1
            continue
        out.append(a)
    return out


def correr_ytdlp(cmd: list[str], timeout: int | None = 180) -> subprocess.CompletedProcess[str]:
    """Corre yt-dlp; si falla con cookies, reintenta sin --cookies (temas públicos)."""
    r = correr(cmd, timeout)
    if r.returncode == 0 or not _cmd_usa_cookies(cmd):
        return r
    err = r.stderr or r.stdout or ""
    if es_error_privado(err) or es_error_premium(err):
        return r
    try:
        r2 = correr(_sin_args_cookies(cmd), timeout)
    except subprocess.TimeoutExpired:
        return r
    if r2.returncode == 0 or (r2.stdout or "").strip():
        return r2
    return r


def listar_playlist(playlist_id: str, browser: str | None = None) -> list[dict]:
    """Lista los temas de una playlist con yt-dlp (sin API ni tokens)."""
    url = f"https://www.youtube.com/playlist?list={playlist_id}"
    cmd = ytdlp_base(browser) + ["--flat-playlist", "--dump-json", url]
    r = correr_ytdlp(cmd, timeout=300)
    if r.returncode != 0 and not (r.stdout or "").strip():
        raise RuntimeError(sanitizar_error(r.stderr or r.stdout or "yt-dlp no pudo leer la playlist"))
    tracks: list[dict] = []
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("_type") == "playlist":
            continue
        vid = e.get("id") or e.get("url") or ""
        if vid.startswith("http"):
            vid = vid.rsplit("v=", 1)[-1].split("&", 1)[0]
        if not vid:
            continue
        title = (e.get("track") or e.get("title") or "").strip()
        artist = (
            e.get("artist") or e.get("artists") or e.get("album_artist") or ""
        )
        if isinstance(artist, list):
            artist = ", ".join(str(a) for a in artist if a)
        artist = (artist or "").strip()
        uploader = (e.get("uploader") or e.get("channel") or e.get("channelTitle") or "").strip()
        if not artist:
            artist = re.sub(r"\s*-\s*Topic$", "", uploader, flags=re.I).strip() or uploader
        dur = e.get("duration")
        try:
            dur = float(dur) if dur is not None else None
        except (TypeError, ValueError):
            dur = None
        tracks.append({
            "videoId": vid,
            "title": title,
            "artist": artist,
            "channelTitle": uploader,
            "duration": dur,
            "thumbnail": (e.get("thumbnails") or [{}])[-1].get("url") if e.get("thumbnails") else e.get("thumbnail") or "",
            "album": (e.get("album") or "").strip() if not isinstance(e.get("album"), (list, dict)) else "",
            "year": anio_de_fecha(e.get("release_year") or e.get("release_date") or e.get("upload_date")),
            "available": True,
            "playlistId": playlist_id,
        })
    return tracks


def info_video(video_id: str, browser: str | None = None) -> dict:
    """Metadatos de un vídeo (duración, miniatura, álbum) sin bajar el audio."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    cmd = ytdlp_base(browser) + ["--skip-download", "--dump-json", "--no-playlist", url]
    try:
        r = correr_ytdlp(cmd, timeout=90)
    except subprocess.TimeoutExpired:
        return {}
    raw = (r.stdout or "").strip()
    if not raw.startswith("{"):
        return {}
    try:
        e = json.loads(raw.splitlines()[0])
    except json.JSONDecodeError:
        return {}
    dur = e.get("duration")
    try:
        dur = float(dur) if dur is not None else None
    except (TypeError, ValueError):
        dur = None
    thumbs = e.get("thumbnails") or []
    thumb = ""
    if thumbs:
        thumb = (thumbs[-1] or {}).get("url") or ""
    artist = e.get("artist") or e.get("album_artist") or ""
    if isinstance(artist, list):
        artist = ", ".join(str(a) for a in artist if a)
    year = anio_de_fecha(e.get("release_year") or e.get("release_date") or e.get("upload_date"))
    year_fuente = ""
    if anio_de_fecha(e.get("release_year")):
        year_fuente = "yt-dlp:release_year"
    elif anio_de_fecha(e.get("release_date")):
        year_fuente = "yt-dlp:release_date"
    elif anio_de_fecha(e.get("upload_date")):
        year_fuente = "yt-dlp:upload_date"
    return {
        "videoId": video_id,
        "duration": dur,
        "thumbnail": thumb,
        "title": (e.get("track") or e.get("title") or "").strip(),
        "artist": (artist or "").strip(),
        "album": (e.get("album") or "").strip(),
        "year": year,
        "year_fuente": year_fuente,
        "release_year": e.get("release_year") or "",
        "release_date": e.get("release_date") or "",
        "upload_date": e.get("upload_date") or "",
        "channelTitle": (e.get("uploader") or e.get("channel") or "").strip(),
        "track_number": e.get("track_number") or e.get("n_entries") or "",
        "track_count": e.get("track_count") or e.get("n_entries") or e.get("playlist_count") or "",
    }


def buscar_publica(artist: str, title: str, duration_s: float | None, browser: str | None = None, excluir: str = "") -> dict | None:
    """Busca una subida pública de la misma canción, duración ±3 s respecto al catálogo."""
    if duration_s is None or not title:
        return None
    q = " ".join(x for x in (artist, title) if x).strip()
    if not q:
        return None
    cmd = ytdlp_base(browser) + ["--flat-playlist", "--dump-json", f"ytsearch8:{q}"]
    try:
        r = correr_ytdlp(cmd, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    mejor: tuple[float, dict] | None = None
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        vid = e.get("id") or ""
        if not vid or vid == excluir:
            continue
        dur = e.get("duration")
        try:
            dur = float(dur) if dur is not None else None
        except (TypeError, ValueError):
            dur = None
        if dur is None or abs(dur - duration_s) > 3:
            continue
        delta = abs(dur - duration_s)
        rec = {
            "videoId": vid,
            "title": (e.get("title") or "").strip(),
            "channelTitle": (e.get("uploader") or e.get("channel") or "").strip(),
            "duration": dur,
        }
        if mejor is None or delta < mejor[0]:
            mejor = (delta, rec)
    return None if mejor is None else mejor[1]


def bajar_m4a(video_id: str, dest_tmp: Path, browser: str | None = None) -> tuple[Path | None, str]:
    """Baja el audio a dest_tmp (m4a, sin recodificar). Devuelve (ruta, error)."""
    dest_tmp.parent.mkdir(parents=True, exist_ok=True)
    for viejo in dest_tmp.parent.glob(dest_tmp.name + "*"):
        if viejo.is_file() and viejo.name.startswith(dest_tmp.name):
            try:
                viejo.unlink()
            except OSError:
                pass
    url = f"https://www.youtube.com/watch?v={video_id}"
    cmd = ytdlp_base(browser) + ["-f", YTDLP_FORMAT, "--remux-video", "m4a", "-o", str(dest_tmp), url]
    try:
        r = correr_ytdlp(cmd, timeout=240)
    except subprocess.TimeoutExpired:
        return None, "yt-dlp tardó demasiado"
    produced = dest_tmp if dest_tmp.is_file() else next(dest_tmp.parent.glob(dest_tmp.name + "*"), None)
    if (r.returncode != 0 or not produced or not Path(produced).is_file()) and _cmd_usa_cookies(cmd):
        err1 = r.stderr or r.stdout or ""
        if not (es_error_privado(err1) or es_error_premium(err1)):
            if produced and Path(produced).is_file():
                Path(produced).unlink(missing_ok=True)
            try:
                r = correr(_sin_args_cookies(cmd), timeout=240)
            except subprocess.TimeoutExpired:
                return None, "yt-dlp tardó demasiado"
            produced = dest_tmp if dest_tmp.is_file() else next(dest_tmp.parent.glob(dest_tmp.name + "*"), None)
    if r.returncode != 0 or not produced or not Path(produced).is_file():
        err = sanitizar_error(r.stderr or r.stdout or "yt-dlp falló")
        if produced and Path(produced).is_file():
            Path(produced).unlink(missing_ok=True)
        return None, err
    return Path(produced), ""


def bajar_miniatura(url: str, dest: Path) -> Path | None:
    if not url:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = correr([which("curl"), "-fsSL", "--max-time", "30", "-o", str(dest), url], timeout=40)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        r = None
    if r is None or r.returncode != 0 or not dest.is_file() or dest.stat().st_size < 32:
        dest.unlink(missing_ok=True)
        # fallback: yt-dlp no; try python urllib
        try:
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as resp, dest.open("wb") as fh:
                fh.write(resp.read())
        except Exception:
            dest.unlink(missing_ok=True)
            return None
    return dest if dest.is_file() and dest.stat().st_size >= 32 else None



VIDEO_ID_RE = re.compile(r"(?:ytm:|youtu(?:be)?(?:-nocookie)?\.com/(?:watch\?v=|shorts/)?|youtu\.be/|video[_-]?id[=:])([A-Za-z0-9_-]{11})\b", re.I)


def extraer_video_id(valor: str) -> str:
    """Saca un videoId de 11 caracteres de un tag (comment, description, video_id)."""
    s = (valor or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = VIDEO_ID_RE.search(s)
    return m.group(1) if m else ""


def video_id_de_tags(tags: dict) -> str:
    """Lee el videoId guardado en las etiquetas de un m4a."""
    if not tags:
        return ""
    for key in ("video_id", "videoid", "ytvideoid", "yt_video_id", "comment", "description", "lyrics", "purl"):
        got = extraer_video_id(str(tags.get(key) or tags.get(key.capitalize()) or ""))
        if got:
            return got
    for v in tags.values():
        if isinstance(v, str) and "ytm:" in v.lower():
            got = extraer_video_id(v)
            if got:
                return got
    return ""


YTM_COMMENT_RE = re.compile(r"^ytm:[A-Za-z0-9_-]{11}$")
VIDEO_ID_SOLO = re.compile(r"^[A-Za-z0-9_-]{11}$")


def comment_ytm(video_id: str) -> str:
    return f"ytm:{(video_id or "").strip()}"


def comment_es_exacto(comment: str, video_id: str = "") -> bool:
    """True si el comment es exactamente ytm:<11 caracteres> (y, si se pide, ese id)."""
    c = (comment or "").strip()
    if not YTM_COMMENT_RE.fullmatch(c):
        return False
    if video_id and c != comment_ytm(video_id):
        return False
    return True


def metadatos_con_video_id(metadatos: dict, video_id: str, usado: str = "") -> dict:
    """Deja el comment exactamente en ytm:<videoId> de la lista YTM actual.

    El id canónico es video_id (el de la playlist). Si solo hay `usado`, se usa ese.
    No se conserva texto extra ni 'via:': el match ID tiene que ser único y exacto.
    """
    out = dict(metadatos or {})
    vid = (video_id or usado or "").strip()
    if not vid:
        raise ValueError("hace falta un videoId para escribir ytm:<id> en el comment")
    if not VIDEO_ID_SOLO.fullmatch(vid):
        raise ValueError(f"videoId mal formado: {vid!r}")
    out["video_id"] = vid
    out["comment"] = comment_ytm(vid)
    return out


def verificar_comment_ytm(path: Path, video_id: str) -> str:
    """Lee el archivo y exige comment exacto ytm:<videoId>. Falla en voz alta si no está."""
    tags = ffprobe_tags(path)
    comment = (tags.get("comment") or "").strip()
    vid = (video_id or "").strip()
    if not comment_es_exacto(comment, vid):
        raise RuntimeError(
            f"el comment de {Path(path).name} no quedó en ytm:{vid} (quedó «{comment}»)"
        )
    return comment


def _log_match_id(msg: str) -> None:
    """Anota en 📋 Match IDs.txt (Videoteca/Downloader) y en stderr. Nunca imprime secretos."""
    import sys
    import time
    linea = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(linea, file=sys.stderr, flush=True)
    try:
        dest = APP_SUPPORT / "📋 Match IDs.txt"
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("a", encoding="utf-8") as fh:
            fh.write(linea + "\n")
    except OSError:
        pass


def reescribir_comment_ytm(path: Path, video_id: str, *, motivo: str = "") -> dict:
    """Reescribe el comment a ytm:<videoId> conservando audio, tags y carátula.

    Devuelve {ok, antes, despues, path}. Lanza si después de escribir no quedó exacto.
    """
    path = Path(path)
    vid = (video_id or "").strip()
    if not VIDEO_ID_SOLO.fullmatch(vid):
        raise ValueError(f"videoId mal formado: {vid!r}")
    if not path.is_file():
        raise FileNotFoundError(str(path))
    antes = (ffprobe_tags(path).get("comment") or "").strip()
    if comment_es_exacto(antes, vid):
        return {"ok": True, "antes": antes, "despues": antes, "path": str(path), "cambio": False}
    tags = ffprobe_tags(path)
    meta = {
        "artist": tags.get("artist") or "",
        "title": tags.get("title") or "",
        "album": tags.get("album") or "",
        "album_artist": tags.get("album_artist") or "",
        "genre": tags.get("genre") or "",
        "date": tags.get("year") or "",
        "track": tags.get("track") or "",
        "disc": tags.get("disc") or "",
    }
    meta = metadatos_con_video_id(meta, vid)
    etiquetar_m4a(path, path, meta, None)
    despues = verificar_comment_ytm(path, vid)
    _log_match_id(
        f"comment actualizado {path.name}: «{antes}» → «{despues}»"
        + (f" ({motivo})" if motivo else "")
    )
    return {"ok": True, "antes": antes, "despues": despues, "path": str(path), "cambio": True}


def es_carpeta_especial_match(folder: str) -> bool:
    """Rolling Sets puede repetir un videoId con la carpeta de género."""
    n = folder or ""
    return "Rolling Sets" in n


def carpeta_inmediata(path: Path, music_root: str | Path | None = None) -> str:
    path = Path(path)
    root = Path(music_root or MUSIC_DEFAULT)
    try:
        rel = path.resolve().relative_to(root.resolve())
        return rel.parts[0] if rel.parts else path.parent.name
    except (ValueError, OSError):
        return path.parent.name


def etiquetar_m4a(src: Path, dest: Path, metadatos: dict, cover: Path | None) -> None:

    """Remux -c copy, escribe tags y opcionalmente incrusta una carátula nueva.

    Nunca se debe llamar sobre un archivo ya existente que el usuario quiere
    conservar: el llamador crea un archivo nuevo.
    """
    tmp = dest.with_name(f".~{dest.stem}.__tagtmp__.m4a")
    cmd = [which(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    if cover and cover.is_file():
        cmd += [
            "-i", str(cover),
            "-map", "0:a", "-map", "1:v",
            "-c:a", "copy", "-c:v", "mjpeg",
            "-disposition:v:0", "attached_pic",
            "-movflags", "+faststart",
        ]
    else:
        cmd += ["-map", "0", "-c", "copy"]
    for key, val in metadatos.items():
        if val is None or val == "":
            continue
        cmd += ["-metadata", f"{key}={val}"]
    cmd.append(str(tmp))
    r = correr(cmd, timeout=60)
    if r.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(sanitizar_error(r.stderr or r.stdout or "ffmpeg remux falló"))
    tmp.replace(dest)
    vid = extraer_video_id(str(metadatos.get("video_id") or metadatos.get("comment") or ""))
    if not vid:
        raise RuntimeError(f"etiquetar_m4a: no había videoId para {dest.name}; no se escribe un m4a sin ytm:<id>")
    verificar_comment_ytm(dest, vid)


def ffprobe_tags(path: Path) -> dict:
    cmd = [
        which(FFPROBE), "-v", "error",
        "-show_entries", "format=duration,bit_rate:format_tags:stream=codec_type,codec_name,channels,sample_rate,disposition",
        "-of", "json", str(path),
    ]
    r = correr(cmd, timeout=30)
    if r.returncode != 0:
        return {}
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {}
    fmt = data.get("format") or {}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    dur = fmt.get("duration")
    try:
        dur = float(dur) if dur is not None else None
    except (TypeError, ValueError):
        dur = None
    has_cover = False
    for s in data.get("streams") or []:
        disp = s.get("disposition") or {}
        if s.get("codec_type") == "video" or disp.get("attached_pic"):
            has_cover = True
            break
    return {
        "title": tags.get("title") or "",
        "artist": tags.get("artist") or "",
        "album": tags.get("album") or "",
        "album_artist": tags.get("album_artist") or "",
        "genre": tags.get("genre") or "",
        "duration": dur,
        "bit_rate": fmt.get("bit_rate") or "",
        "has_cover": has_cover,
        "videoId": video_id_de_tags(tags),
        "comment": tags.get("comment") or "",
        "year": anio_de_fecha(tags.get("date") or tags.get("year") or tags.get("©day") or ""),
        "track": (tags.get("track") or tags.get("trkn") or "").strip(),
        "disc": (tags.get("disc") or tags.get("disk") or "").strip(),
    }


def verificar_audio(path: Path) -> dict:
    """Codec, bitrate, sample rate y canales (para la prueba de calidad)."""
    cmd = [
        which(FFPROBE), "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate:format=bit_rate,duration",
        "-of", "json", str(path),
    ]
    r = correr(cmd, timeout=20)
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": sanitizar_error(r.stderr or "ffprobe falló")}
    st = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    codec = (st.get("codec_name") or "").lower()
    try:
        rate = int(st.get("sample_rate") or 0)
    except (TypeError, ValueError):
        rate = 0
    try:
        ch = int(st.get("channels") or 0)
    except (TypeError, ValueError):
        ch = 0
    br = st.get("bit_rate") or fmt.get("bit_rate") or ""
    try:
        br_k = int(br) / 1000 if br else 0
    except (TypeError, ValueError):
        br_k = 0
    ok = codec == "aac" and ch == 2 and rate in {44100, 48000} and (100 <= br_k <= 330 or br_k == 0)
    return {
        "ok": ok,
        "codec": codec,
        "sample_rate": rate,
        "channels": ch,
        "bit_rate_k": round(br_k) if br_k else None,
        "duration": fmt.get("duration"),
    }


def exportar_cookies_desde_navegador(destino: Path, browser: str) -> None:
    """Exporta cookies a un archivo privado (chmod 600). No imprime nada del archivo."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    cmd = [which(YTDLP), "--cookies-from-browser", browser, "--cookies", str(tmp),
           "--skip-download", "--no-warnings", "-q", "https://www.youtube.com"]
    r = correr(cmd, timeout=60)
    if r.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 10:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(sanitizar_error(r.stderr or "no pude exportar las cookies del navegador"))
    os.chmod(tmp, 0o600)
    tmp.replace(destino)
    os.chmod(destino, 0o600)


# ---------------------------------------------------------------------------
# Nombres limpios «Artista - Título» y subidas propias (19 nov 2026, Vishva)
# ---------------------------------------------------------------------------
import unicodedata

LIBRARY_JSON = APP_SUPPORT / "ytmusic_library.json"
SUBIDAS_JSON = APP_SUPPORT / "subidas_propias.json"
_CACHE: dict = {}

# Palabras que delatan un canal (no un artista).
CANAL_PALABRAS = re.compile(
    r"(music\b|musica\b|música\b|\btv\b|casual|mixtape|hip[\s-]?hop|vevo|records|recordings|\bletras?\b|"
    r"\bofficial\b|\boficial\b|topic|\bedits?\b|\bvibes\b|\buploads\b|\bchannel\b|\bcanal\b|"
    r"\blyrics\b|\bplayers\b|\bbrokers\b|\bnation\b|\bsounds\b|\bbeats\b|\bmedia\b)",
    re.I,
)
# Palabras que, si son todo el contenido de un paréntesis/corchete, son relleno.
JUNK_PALABRAS = {
    "official", "oficial", "music", "musical", "video", "vídeo", "videoclip", "clip",
    "audio", "lyric", "lyrics", "letra", "letras", "visualizer", "visualiser", "visual",
    "hd", "hq", "4k", "1080p", "720p", "subtitulada", "subtitulado", "subtitulos",
    "subtítulos", "con", "with", "en", "español", "espanol", "the", "explicit", "y", "and",
    "&", "full", "new", "nuevo", "video:", "remasterizado", "mv", "m/v", "oficial)",
}
JUNK_CLAVE = {
    "official", "oficial", "video", "vídeo", "videoclip", "clip", "audio", "lyric",
    "lyrics", "letra", "letras", "visualizer", "visualiser", "hd", "hq", "4k", "1080p",
    "720p", "subtitulada", "subtitulado", "mv",
}
_BRACKET_RE = re.compile(r"\s*[\(\[\{]([^\(\)\[\]\{\}]*)[\)\]\}]")
_SUFIJO_RE = re.compile(
    r"(?:\s*[-–|+]?\s*(?:HD|HQ|4K|HQ Audio!?|Vevo|Official (?:Music )?Video|Video Oficial|"
    r"(?:con |with |\+ ?)?(?:letra|lyrics)(?: oficial)?))+\s*$", re.I)
# Álbumes recopilatorios / infantiles / karaoke: su «artista» en YTM no es confiable.
ALBUM_DUDOSO = re.compile(r"infantil|kids|niños|karaoke|compilation|recopila|"
                          r"tribute|tributo|covers?\b|cantic|cántic|lullab|cuna", re.I)
# «Artistas» de YTM que en realidad son películas/series/álbumes.
NO_ARTISTAS = {"elreyleon", "thelionking", "reyleon", "disney", "variousartists", "variosartistas",
               "canticosinfantiles", "cancionesinfantiles", "soundtrack", "bandasonora"}
_SEP_ARTISTAS = re.compile(r"\s*(?:,|&|\+|/|\bx\b|\bX\b|\by\b|\band\b|\bfeat\.?|\bft\.?|\bcon\b|\bwith\b)\s*", re.I)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[^\w\s]", " ", s).replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


def _compacto(s: str) -> str:
    return _norm(s).replace(" ", "")


def _cargar_json(path: Path) -> dict | list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def biblioteca_por_video() -> dict:
    """videoId → pista de ytmusic_library.json (ytmusicapi suele traer el artista real)."""
    if "lib" not in _CACHE:
        out: dict = {}
        data = _cargar_json(LIBRARY_JSON) or {}
        for pl in data.get("playlists") or []:
            for t in pl.get("tracks") or []:
                vid = t.get("videoId")
                if vid and vid not in out:
                    out[vid] = t
        _CACHE["lib"] = out
    return _CACHE["lib"]


def _artistas(s: str) -> list[str]:
    return [p for p in (x.strip() for x in _SEP_ARTISTAS.split(s or "")) if p]


def artistas_conocidos(music: Path | None = None) -> set[str]:
    """Artistas reales: catálogo de YTM (con álbum), subidas propias y ~/Music anterior a hoy."""
    if "conocidos" in _CACHE:
        return _CACHE["conocidos"]
    known: set[str] = set()

    def add(nombre: str) -> None:
        c = _compacto(nombre)
        if len(c) >= 2 and not CANAL_PALABRAS.search(nombre or ""):
            known.add(c)
        for p in _artistas(nombre):
            c = _compacto(p)
            if len(c) >= 2 and not CANAL_PALABRAS.search(p):
                known.add(c)

    for t in biblioteca_por_video().values():
        thumb = t.get("thumbnail") or ""
        if t.get("album") and "yt3.googleusercontent.com" in thumb:
            add(t.get("artist") or "")
    for s in (cargar_subidas().get("canciones") or []):
        add(s.get("artist") or "")
    root = Path(music or MUSIC_DEFAULT)
    try:
        import time as _time
        hoy = _time.mktime(_time.strptime(_time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        for f in (x for d in root.iterdir() if d.is_dir() and d.name not in ("Music", "GarageBand", "Audio Music Apps") and not d.name.startswith(".") for x in d.glob("*.m4a")):  # sin ~/Music/Music: se cuelga (Vishva 20 nov)
            try:
                if f.stat().st_mtime >= hoy:
                    continue
            except OSError:
                continue
            if " - " in f.stem:
                add(f.stem.split(" - ", 1)[0])
    except Exception:  # noqa: BLE001, S110  (sin ~/Music legible no hay conocidos extra)
        pass
    _CACHE["conocidos"] = known
    return known


def es_canal(nombre: str) -> bool:
    return bool(CANAL_PALABRAS.search(nombre or ""))


def _es_conocido(nombre: str) -> bool:
    k = artistas_conocidos()
    if _compacto(nombre) in k:
        return True
    partes = _artistas(nombre)
    return bool(partes) and _compacto(partes[0]) in k


def _parece_usuario(nombre: str) -> bool:
    """Nombre de canal tipo usuario: una sola palabra, todo minúsculas, con dígitos o '_'."""
    n = (nombre or "").strip()
    if not n:
        return False
    if es_canal(n):
        return True
    if re.search(r"[\d_™]", n) or n == n.lower() or (n == n.upper() and " " not in n):
        return True
    return " " not in n


def _sin_sufijo_canal(nombre: str) -> str:
    n = (nombre or "").strip()
    n = re.sub(r"\s*-\s*Topic$", "", n, flags=re.I)
    n = re.sub(r"\s*\((?:official|oficial)\)\s*$", "", n, flags=re.I)
    n = re.sub(r"\s+(?:canal\s+)?(?:official|oficial)$", "", n, flags=re.I)
    n = re.sub(r"^(?:official|oficial)\s+", "", n, flags=re.I)
    n = re.sub(r"\s*VEVO$", "", n)
    n = re.sub(r"\s+TV$", "", n)
    n = re.sub(r"(?<=[a-z])TV$", "", n)
    return n.strip() or (nombre or "").strip()


def quitar_relleno(texto: str) -> str:
    """Saca (Video Oficial), [Official Video], (Lyrics), (Audio), (Visualizer), HD/4K…"""
    t = texto or ""

    def repl(m: re.Match) -> str:
        dentro = m.group(1)
        toks = [x for x in re.split(r"[\s/|]+", dentro.casefold().strip()) if x]
        if toks and all(x in JUNK_PALABRAS for x in toks) and any(x in JUNK_CLAVE for x in toks):
            return ""
        return m.group(0)

    prev = None
    while prev != t:
        prev = t
        t = _BRACKET_RE.sub(repl, t)
    t = _SUFIJO_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip(" -–|")
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1].strip()
    return t


def _dedupe_lista(nombres: list[str]) -> list[str]:
    out: list[str] = []
    vistos: set[str] = set()
    for n in nombres:
        c = _compacto(n)
        if not c or c in vistos:
            continue
        partes = {_compacto(p) for p in _artistas(n)}
        if len(partes) > 1 and partes <= vistos:
            continue
        out.append(n.strip())
        vistos.add(c)
        vistos |= partes
    return out


def _titulo_contradice(titulo: str, lib_artist: str) -> bool:
    """True si el título «X - Y» trae un artista conocido X que no es el de YTM."""
    if " - " not in (titulo or ""):
        return False
    izq = titulo.split(" - ", 1)[0]
    if not _es_conocido(izq):
        return False
    ci, cl = _compacto(izq), _compacto(lib_artist)
    if not cl or ci in cl or cl in ci:
        return False
    return not any(_compacto(p) in ci for p in _artistas(lib_artist) if len(_compacto(p)) >= 3)


def limpiar_artista_titulo(artist: str, title: str, video_id: str = "", channel: str = "") -> tuple[str, str]:
    """Devuelve (artista, título) en nuestro formato, sin el canal de subida."""
    a0 = re.sub(r"\s+", " ", (artist or "").strip())
    t0 = re.sub(r"\s+", " ", (title or "").strip())
    if not a0 and not t0:
        return a0, t0
    a, t = a0, t0
    lib = biblioteca_por_video().get(video_id or "") if video_id else None
    canal0 = es_canal(a0) or not _es_conocido(a0)
    lib_dudoso = bool(lib) and (
        bool(ALBUM_DUDOSO.search(lib.get("album") or ""))
        or _compacto(lib.get("artist") or "") in NO_ARTISTAS
        or any(_compacto(p) in NO_ARTISTAS for p in (lib.get("artist") or "").split(","))
        or _titulo_contradice(t0, lib.get("artist") or "")   # el título ya trae a otro artista real
    )
    lib_confirma = bool(lib) and bool(lib.get("album")) and _compacto(lib.get("artist") or "") == _compacto(a0)
    if canal0 and not lib_dudoso and lib and (lib.get("artist") or "").strip() and _compacto(lib.get("artist") or "") != _compacto(a0):
        partes = [p.strip() for p in (lib.get("artist") or "").split(",") if p.strip()]
        en_partes = _compacto(a0) in {_compacto(p) for p in partes}
        limpias = [p for p in partes if not es_canal(p) and _compacto(p) != _compacto(a0)]
        limpias = _dedupe_lista(limpias)
        fiable = bool(lib.get("album")) or any(_es_conocido(p) for p in limpias)
        if limpias and fiable and (not en_partes or es_canal(a0)):
            a = ", ".join(limpias)
            t = re.sub(r"\s+", " ", (lib.get("title") or t0).strip()) or t0
    if " - " in t:
        izq, der = (x.strip() for x in t.split(" - ", 1))
        ca = _compacto(_sin_sufijo_canal(a))
        primero = _artistas(izq)[0] if _artistas(izq) else izq
        cp = _compacto(primero)
        if ca and izq and (ca in _compacto(izq) or (len(cp) >= 3 and cp in ca)):
            a, t = izq, der                      # canal repetido / canal del mismo artista
        elif ca and (_compacto(der) == ca or _compacto(der).startswith(ca) and len(ca) >= 4 and _compacto(_sin_sufijo_canal(der)) == ca):
            t = izq                              # «Título - Artista» del mismo artista
        elif es_canal(a) or (not _es_conocido(a) and (_es_conocido(izq) or _parece_usuario(a))):
            if _es_conocido(der) and not _es_conocido(izq):
                a, t = der, izq                  # «Título - Artista» subido por un tercero
            else:
                a, t = izq, der
    elif (es_canal(a) or re.search(r"(?<=[a-z])TV$", a)) and not lib_confirma:
        a = _sin_sufijo_canal(a)
    t = quitar_relleno(t)
    a = quitar_relleno(a)
    # Artista repetido al inicio del título («Ñejo - Ñejo - A Veces»).
    while " - " in t and _compacto(t.split(" - ", 1)[0]) == _compacto(a):
        t = t.split(" - ", 1)[1].strip()
    if not t:
        t = quitar_relleno(t0) or t0
    if not a:
        a = a0
    return a, t


def nombre_limpio(artist: str, title: str, video_id: str = "", channel: str = "") -> str:
    a, t = limpiar_artista_titulo(artist, title, video_id, channel)
    return nombre_archivo(a, t)


def ya_existe_alguno(dest_dir: Path, stems: list[str]) -> Path | None:
    """Como ya_existe, pero acepta varios nombres (el viejo con canal y el limpio)."""
    for s in stems:
        if s:
            got = ya_existe(dest_dir, s)
            if got:
                return got
    return None


def cargar_subidas() -> dict:
    """Lista estable de canciones que subimos a YouTube Music (subidas_propias.json)."""
    if "subidas" not in _CACHE:
        data = _cargar_json(SUBIDAS_JSON) or {}
        canciones = data.get("canciones") or []
        by_vid = {c.get("videoId"): c for c in canciones if c.get("videoId")}
        by_key: dict = {}
        for c in canciones:
            if c.get("artist") or c.get("title"):
                by_key.setdefault(f"{_compacto(c.get('artist') or '')}|{_compacto(c.get('title') or '')}", []).append(c)
        _CACHE["subidas"] = {"canciones": canciones, "by_vid": by_vid, "by_key": by_key}
    return _CACHE["subidas"]


def motivo_subida_propia(rec: dict) -> str:
    """Si el ítem es una subida propia (o un privado sin datos), devuelve el motivo."""
    sub = cargar_subidas()
    vid = rec.get("videoId") or ""
    c = sub["by_vid"].get(vid)
    if c:
        if c.get("sin_datos"):
            return "subida propia o video privado sin datos"
        return f"subida propia ({c.get('artist')} - {c.get('title')})"
    lt = biblioteca_por_video().get(vid) if vid else None
    if lt and (lt.get("subida_propia") or (lt.get("channelTitle") or "") == "Music Library Uploads"):
        # Data API v3: las subidas a YT Music salen con el canal «Music Library Uploads».
        return f"subida propia ({lt.get('artist')} - {lt.get('title')}; falta en subidas_propias.json)"
    artist = (rec.get("artist_yt") or rec.get("artist") or "").strip()
    title = (rec.get("title_yt") or rec.get("title") or "").strip()
    if not artist and not title and rec.get("duration") in (None, "", 0):
        return "subida propia o video privado sin datos"
    key = f"{_compacto(artist)}|{_compacto(title)}"
    dur = rec.get("duration")
    for c in sub["by_key"].get(key, []):
        cd = c.get("duration")
        if dur and cd:
            try:
                if abs(float(dur) - float(cd)) <= 3:
                    return f"subida propia ({c.get('artist')} - {c.get('title')})"
            except (TypeError, ValueError):
                pass
        elif not (rec.get("channelTitle") or "").strip() or "upload" in (rec.get("channelTitle") or "").casefold():
            return f"subida propia ({c.get('artist')} - {c.get('title')})"
    return ""


def es_error_privado(texto: str) -> bool:
    n = (texto or "").casefold()
    return "this video is private" in n or "private video" in n

def pista_de(valor, total=None) -> str:
    """Acepta «5/12», «5», (5, 12). Devuelve «N/Total» o ''."""
    import portadas as _portadas
    return _portadas.pista_de(valor, total)


def resolver_album_anio(
    *,
    artist: str = "",
    title: str = "",
    video_id: str = "",
    duration=None,
    album: str = "",
    year: str = "",
    album_fuente: str = "",
    year_fuente: str = "",
    track: str = "",
    track_fuente: str = "",
    browser: str | None = None,
    info: dict | None = None,
    portada_hit=None,
    buscar_portada: bool = True,
) -> dict:
    """Completa álbum, año y n.º de pista. Prioridad: valor ya presente, match
    exacto de videoId en YouTube Music, info_video (yt-dlp), portadas con score
    >= 0.8 (Apple Music / Deezer / YTM traen N/Total del disco), y si no hay
    más datos: álbum = título (single), año = release/upload de yt-dlp y pista = 1/1.

    No descarga audio. info_video se llama siempre que falte álbum o año.
    """
    import portadas as _portadas_pista
    album = (album or "").strip()
    year = anio_de_fecha(year)
    track = _portadas_pista.pista_de(track)
    album_fuente = album_fuente or ("inventario" if album else "")
    year_fuente = year_fuente or ("inventario" if year else "")
    track_fuente = track_fuente or ("inventario" if track else "")

    # Portada ya resuelta por el caller (para no buscar dos veces).
    if portada_hit is not None and buscar_portada:
        hit = portada_hit
    else:
        hit = None

    def _aplicar_hit(h, umbral: float = 0.8) -> None:
        nonlocal album, year, album_fuente, year_fuente, track, track_fuente
        if h is None:
            return
        exact = (getattr(h, "album_fuente", "") or "").startswith("ytm:videoId") or (
            video_id and getattr(h, "videoId", "") == video_id
        )
        sc = float(getattr(h, "score", 0) or 0)
        if not album and getattr(h, "album", None) and (exact or sc >= umbral):
            album = str(h.album).strip()
            album_fuente = getattr(h, "album_fuente", "") or f"portadas:{getattr(h, 'fuente', '')}"
        if not year and getattr(h, "year", None) and (exact or sc >= umbral):
            year = anio_de_fecha(h.year)
            year_fuente = getattr(h, "year_fuente", "") or f"portadas:{getattr(h, 'fuente', '')}"
        if not track and getattr(h, "track", None) and (exact or sc >= umbral):
            track = _portadas_pista.pista_de(h.track)
            track_fuente = getattr(h, "track_fuente", "") or f"portadas:{getattr(h, 'fuente', '')}"

    # 1) Match exacto de videoId (catálogo YTM) — más fiable que el título suelto.
    if video_id and (not album or not year):
        try:
            import portadas as _portadas
            exact = _portadas.meta_por_videoid(video_id)
        except Exception:
            exact = {}
        if not album and exact.get("album"):
            album = exact["album"]
            album_fuente = exact.get("album_fuente") or "ytm:videoId"
        if not year and exact.get("year"):
            year = anio_de_fecha(exact["year"])
            year_fuente = exact.get("year_fuente") or "ytm:videoId"
        if not track and exact.get("track"):
            track = _portadas_pista.pista_de(exact["track"])
            track_fuente = exact.get("track_fuente") or "ytm:videoId"

    # 2) info_video siempre que falte álbum o año (no solo si falta miniatura).
    if (not album or not year) and video_id:
        if info is None:
            try:
                info = info_video(video_id, browser)
            except Exception:
                info = {}
        info = info or {}
        if not album and (info.get("album") or "").strip():
            album = info["album"].strip()
            album_fuente = "yt-dlp:album"
        if not year:
            y = anio_de_fecha(info.get("year") or info.get("release_year") or info.get("release_date") or info.get("upload_date"))
            if y:
                year = y
                year_fuente = info.get("year_fuente") or "yt-dlp:upload_date"
        if not track:
            pista = _portadas_pista.pista_de(info.get("track") or info.get("track_number"), info.get("track_count"))
            if pista:
                track = pista
                track_fuente = "yt-dlp:track_number"
    elif not track and info:
        pista = _portadas_pista.pista_de(info.get("track") or info.get("track_number"), info.get("track_count"))
        if pista:
            track = pista
            track_fuente = "yt-dlp:track_number"

    # 3) Portadas (iTunes / YTM / Deezer) con umbral 0.8, si todavía falta algo.
    if (not album or not year or not track) and buscar_portada:
        if hit is None:
            try:
                import portadas as _portadas
                hit = _portadas.buscar(artist, title, duration, video_id=video_id or "")
            except Exception:
                hit = None
        _aplicar_hit(hit, 0.8)

    # 3b) Año de lanzamiento original (álbum / iTunes / MusicBrainz) por encima de publishDate/upload.
    debil = (year_fuente or "").startswith("ytm:publish") or "upload" in (year_fuente or "") or (year_fuente or "").startswith("fallback:")
    if (not year or debil) and (artist or title or video_id):
        try:
            import anio_original as _ao
            orig = _ao.buscar(artist, title, video_id=video_id or "", duration=duration, album=album)
        except Exception:
            orig = None
        if orig and orig.get("year"):
            year = orig["year"]
            year_fuente = orig.get("fuente") or "anio_original"

    # 4) Fallback garantizado.
    if not album and (title or "").strip():
        album = (title or "").strip()
        album_fuente = "fallback:titulo"
    if not year:
        # Último intento: fechas crudas de info_video (por si se llamó y el año venía en otro campo).
        if info:
            y = anio_de_fecha(info.get("year") or info.get("release_year") or info.get("release_date") or info.get("upload_date"))
            if y:
                year = y
                year_fuente = info.get("year_fuente") or "yt-dlp:upload_date"
    # Pista: N/Total del catálogo si se encontró; 1/1 en single/video sin ficha
    # (álbum = título o sin disco oficial). Si hay álbum oficial pero no número, no se inventa 1/1.
    if not track:
        mismo = _compacto(album) == _compacto(title) if (album and title) else False
        if (album_fuente or "").startswith("fallback") or mismo or not album:
            track = "1/1"
            track_fuente = "fallback:single"

    return {
        "album": album,
        "year": year,
        "album_fuente": album_fuente,
        "year_fuente": year_fuente,
        "track": track,
        "track_fuente": track_fuente,
        "info": info or {},
        "portada": hit,
    }


def completar_meta(
    *,
    artist: str = "",
    title: str = "",
    video_id: str = "",
    duration=None,
    album: str = "",
    year: str = "",
    track: str = "",
    browser: str | None = None,
    info: dict | None = None,
    portada_hit=None,
    buscar_portada: bool = True,
) -> dict:
    """Limpia artista/título y completa álbum, año y n.º de pista (N/Total o 1/1)."""
    a, t = limpiar_artista_titulo(artist, title, video_id)
    resolved = resolver_album_anio(
        artist=a, title=t, video_id=video_id, duration=duration,
        album=album, year=year, track=track, browser=browser, info=info,
        portada_hit=portada_hit, buscar_portada=buscar_portada,
    )
    resolved["artist"] = a
    resolved["title"] = t
    return resolved


def asegurar_listo_para_subir(
    path: Path,
    *,
    artist: str = "",
    title: str = "",
    album: str = "",
    year: str = "",
    video_id: str = "",
    genre: str = "",
) -> Path:
    """Completa artista, álbum, año, n.º de pista y carátula antes de subir. Nunca deja esos campos vacíos.

    Orden: tags del archivo, nombre de archivo, YouTube Music / Apple / MusicBrainz / Deezer
    (resolver_album_anio + portadas.buscar). Si no hay datos: artista del nombre o de la
    carpeta, álbum = título (single), año = fecha del archivo, portada estilo Videoteca.
    Si hay videoId, el comment queda en ytm:<id>.
    """
    from datetime import datetime

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    tags = ffprobe_tags(path)
    stem_artist, stem_title = "", path.stem
    if " - " in path.stem:
        stem_artist, stem_title = path.stem.split(" - ", 1)
        stem_artist, stem_title = stem_artist.strip(), stem_title.strip()
    artist = (artist or tags.get("artist") or stem_artist or "").strip()
    title = (title or tags.get("title") or stem_title or path.stem).strip()
    album = (album or tags.get("album") or "").strip()
    year = anio_de_fecha(year or tags.get("year") or "")
    track = pista_de(tags.get("track") or "")
    genre = (genre or tags.get("genre") or "").strip()
    vid = (video_id or tags.get("videoId") or "").strip()
    has_cover = bool(tags.get("has_cover"))

    if not album or not year or not track:
        resolved = resolver_album_anio(
            artist=artist, title=title, video_id=vid,
            album=album, year=year, track=track, buscar_portada=True,
        )
        album = album or (resolved.get("album") or "").strip()
        year = year or anio_de_fecha(resolved.get("year") or "")
        track = track or pista_de(resolved.get("track") or "")
        portada_hit = resolved.get("portada")

    else:
        portada_hit = None

    if not artist:
        folder = carpeta_inmediata(path)
        if folder and not es_carpeta_especial_match(folder):
            # quita emoji de borde
            artist = re.sub(r"^[^\wÁÉÍÓÚáéíóúÑñ]+", "", folder)
            artist = re.sub(r"[^\wÁÉÍÓÚáéíóúÑñ]+$", "", artist).strip() or folder
        artist = artist or stem_artist or folder or "Unknown"
    if not title:
        title = stem_title or path.stem
    if not album:
        album = title  # single
    if not year:
        year = str(datetime.fromtimestamp(path.stat().st_mtime).year)

    cover_path = None
    if not has_cover:
        import portadas
        hit = portada_hit
        if hit is None:
            try:
                hit = portadas.buscar(artist, title, tags.get("duration"), video_id=vid)
            except Exception:
                hit = None
        tmp_cover = path.with_name(f".~{path.stem}.__cover__.jpg")
        if hit and getattr(hit, "url", None):
            try:
                cover_path = bajar_miniatura(hit.url, tmp_cover)
            except Exception:
                cover_path = None
        if cover_path is None or not Path(cover_path).is_file():
            cover_path = portadas.generar_portada(artist, title, tmp_cover)

    meta = {
        "artist": artist,
        "title": title,
        "album": album,
        "album_artist": tags.get("album_artist") or artist,
        "date": year,
        "track": track or "1/1",
    }
    if (track or "1/1") == "1/1" and not (tags.get("disc") or "").strip():
        meta["disc"] = "1/1"
    elif tags.get("disc"):
        meta["disc"] = tags.get("disc")
    if genre:
        meta["genre"] = genre
    if vid:
        meta = metadatos_con_video_id(meta, vid)
    cambia = (
        (tags.get("artist") or "") != artist
        or (tags.get("title") or "") != title
        or (tags.get("album") or "") != album
        or anio_de_fecha(tags.get("year") or "") != year
        or pista_de(tags.get("track") or "") != (track or "1/1")
        or cover_path
        or (vid and not comment_es_exacto(tags.get("comment") or "", vid))
    )
    if cambia:
        if not vid:
            prev = extraer_video_id(tags.get("comment") or "") or extraer_video_id(tags.get("videoId") or "")
            if prev:
                meta = metadatos_con_video_id(meta, prev)
                etiquetar_m4a(path, path, meta, Path(cover_path) if cover_path else None)
            else:
                raise RuntimeError(
                    f"no se sube {path.name}: falta videoId para escribir tags y ytm:<id>"
                )
        else:
            etiquetar_m4a(path, path, meta, Path(cover_path) if cover_path else None)
    elif vid:
        verificar_comment_ytm(path, vid)
    if cover_path:
        Path(cover_path).unlink(missing_ok=True)

    final = ffprobe_tags(path)
    faltan = []
    if not (final.get("artist") or "").strip():
        faltan.append("artista")
    if not (final.get("album") or "").strip():
        faltan.append("álbum")
    if not anio_de_fecha(final.get("year") or ""):
        faltan.append("año")
    if not pista_de(final.get("track") or ""):
        faltan.append("n.º de pista")
    if not final.get("has_cover"):
        faltan.append("carátula")
    if faltan:
        raise RuntimeError(f"no se sube {path.name}: quedó sin {', '.join(faltan)}")
    return path

