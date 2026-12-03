#!/usr/bin/env python3
"""Cruce Mac ↔ YouTube Music: normalización, duración, fuzzy, 1 a 1 y recortes de un mix.

Lo usan comparar_mac_ytmusic.py (informe) y build_inventory.py (leyenda/marcadores).
No escribe en el Mac ni en YouTube Music.

Marcadores:
  🔗 Ambos              en el Mac y en YTM (incluye 🎞️)
  🎞️ De un video/mix    pista del Mac recortada de un video/mix de YTM
  💾 Solo Mac           solo en el Mac (no es 🔎 ni 🎞️)
  ☁️ Solo YTM           solo en YouTube Music
  🔎 Revisar            posible match de baja confianza: no se cuenta como Ambos
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

try:
    from rapidfuzz import fuzz
    def _ratio(a: str, b: str) -> float:
        if not a or not b:
            return 0.0
        return max(fuzz.ratio(a, b), fuzz.token_set_ratio(a, b), fuzz.partial_ratio(a, b)) / 100.0
except Exception:  # noqa: BLE001 — fallback si no está rapidfuzz
    def _ratio(a: str, b: str) -> float:
        if not a or not b:
            return 0.0
        return SequenceMatcher(None, a, b).ratio()

try:
    import mapeo_generos
except Exception:  # noqa: BLE001
    mapeo_generos = None  # type: ignore

MARCA_AMBOS = "🔗 Ambos"
MARCA_MIX = "🎞️ De un video/mix"
MARCA_SOLO_MAC = "💾 Solo Mac"
MARCA_SOLO_YTM = "☁️ Solo YTM"
MARCA_REVISAR = "🔎 Revisar"

CANALES_SUBIDA = {"music library uploads", "uploads", "videoteca original"}
CANALES_GENERICOS = CANALES_SUBIDA | {"various artists", "unknown", "tema", "topic", "npr music", "npr"}

# Una pista recortada de un mix no puede coincidir por fuzzy con el original de catálogo.
VERSION_WORDS = {
    "lofi", "interlude", "intro", "outro", "remix", "tribute", "cypher",
    "acoustic", "session", "sessions", "slowed", "instrumental", "cover",
    "mashup", "bootleg", "reprise", "tinydesk",
    "live", "envivo", "unplugged", "extended", "radioedit", "edit",
    "sesion", "colorishow", "albumv", "spotifysingles", "b2b",
}
# Palabras de versión que deben coincidir en los dos lados (simétrico).
# «session/sessions» sueltas no bastan (aparecen en nombres de álbum).
# Tiny Desk se compara aparte: ver versions_compatible (excepción ±5s).
VERSION_DISTINTIVA = VERSION_WORDS - {"session", "sessions", "tinydesk", "edit"}
VOL_RE = re.compile(r"\b(?:vol(?:ume)?)\.?\s*(\d+)\b", re.I)
FEAT_PAREN = re.compile(
    r"[\(\[]\s*(?:feat\.?|ft\.?|featuring|con|with|prod\.?|produced by|prod by)\s+[^)\]]+[\)\]]",
    re.I,
)
FEAT_SUFFIX = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|with)\s+.+$", re.I)
# «con» solo se quita si va entre paréntesis (FEAT_PAREN). En el título suelto
# («Camino Con El Rey») es una preposición, no un featuring.
JUNK_PAREN = re.compile(
    r"[\(\[]\s*(?:"
    r"(?:\d{2,4}\s+)?re-?master(?:ed|izado|izada)?(?:\s+\d{2,4})?"
    r"|(?:official|oficial)(?:\s+\w+)*"
    r"|(?:music\s+)?(?:video|vídeo)(?:\s+(?:oficial|official))?"
    r"|visualizer|visual"
    r"|lyric[s]?|letra|audio"
    r"|hq|hd|4k"
    r"|\d{3,4}\s*hz(?:\s*/\s*hq|\s+hq)?"
    r"|live(?:\s+(?:at|in|en)\b[^)\]]*)?"
    r"|en vivo|en directe"
    r"|radio edit|explicit|clean version|deluxe"
    r"|album version|single version|album v|original mix|original version|room version"
    r"|extended(?:\s*/\s*remastered)?"
    r"|unreleased|premiere|\bfree\b"
    r"|from[^)\]]*soundtrack[^)\]]*"
    r")\s*[\)\]]",
    re.I,
)
# «Is This Love - 2018 Remaster» (sin paréntesis)
REMASTER_TAIL = re.compile(
    r"\s*[-–—:]\s*(?:\d{2,4}\s+)?re-?master(?:ed|izado|izada)?(?:\s+\d{2,4})?\s*$",
    re.I,
)
YEAR_TAIL = re.compile(r"\s*[-–—:]\s*((?:19|20)\d{2})\s*$")
YEAR_PAREN = re.compile(r"[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]")
TINY_DESK_RE = re.compile(r"\btiny\s+desk(?:\s+concert)?\b", re.I)

VERSION_TAG_RE = re.compile(
    r"\b("
    r"tiny\s+desk(?:\s+concert)?"
    r"|en\s+vivo|en\s+directe|\blive\b"
    r"|unplugged|ac[oú]stic(?:o|a|al)?"
    r"|radio\s*edit|extended(?:\s+mix)?"
    r"|instrumental|remix|bootleg|mashup|cover"
    r"|spotify\s+singles"
    r"|colors?\s+show"
    r"|album\s+v(?:ersion)?"
    r"|b2b(?:\s+version)?"
    r"|sesi[oó]n(?:es)?"
    r"|slowed|sped\s*up"
    r")\b",
    re.I,
)

TAG_CANON = {
    "tiny desk": "tinydesk", "tiny desk concert": "tinydesk",
    "en vivo": "live", "en directe": "live", "live": "live",
    "unplugged": "unplugged",
    "acustico": "acoustic", "acustica": "acoustic", "acustical": "acoustic",
    "acústico": "acoustic", "acústica": "acoustic", "acoustic": "acoustic",
    "radio edit": "radioedit", "radioedit": "radioedit",
    "extended": "extended", "extended mix": "extended",
    "instrumental": "instrumental", "remix": "remix",
    "bootleg": "bootleg", "mashup": "mashup", "cover": "cover",
    "spotify singles": "spotifysingles",
    "color show": "colorshow", "colors show": "colorshow",
    "album v": "albumv", "album version": "albumv",
    "b2b": "b2b", "b2b version": "b2b",
    "sesion": "sesion", "sesiones": "sesion", "sesión": "sesion", "sesiones": "sesion",
    "slowed": "slowed", "sped up": "slowed", "spedup": "slowed",
}

HZ432_RE = re.compile(r"\b432\s*hz\b", re.I)
TITULOS_GENERICOS = {
    "girl", "23", "waves", "outside", "hands", "palmeras", "tormenta",
    "i", "intro", "outro", "interlude", "untitled", "tema", "track",
}


def raw_version_tags(s: str) -> set[str]:
    """Marcas de versión leídas del texto original, antes de limpiar 'live' etc."""
    found = set()
    for m in VERSION_TAG_RE.finditer(s or ""):
        key = strip_accents(m.group(1)).lower()
        key = re.sub(r"\s+", " ", key).strip()
        found.add(TAG_CANON.get(key, key.replace(" ", "")))
    if TINY_DESK_RE.search(s or ""):
        found.add("tinydesk")
    return found


def es_titulo_generico(nucleo: str) -> bool:
    n = (nucleo or "").strip()
    return n in TITULOS_GENERICOS


def artist_tokens_strong(a: str, b: str) -> bool:
    """Tokens de artista en común (len≥4) o un nombre contenido en el otro. Sin fuzzy."""
    if not a or not b or is_generic_channel(a) or is_generic_channel(b):
        return False
    pa, pb = artist_parts(a), artist_parts(b)
    if any(len(x) >= 4 for x in (pa & pb)):
        return True
    na, nb = normalize(a), normalize(b)
    if na and nb and min(len(na), len(nb)) >= 4 and (na in nb or nb in na):
        return True
    return False


def tiene_432(s: str) -> bool:
    return bool(HZ432_RE.search(s or ""))


TOPIC_SUF = re.compile(r"\s*-\s*(?:topic|tema)(?:\s+del(?:\s+canal)?)?\s*$", re.I)
COPY_SUF = re.compile(r"(?:\s+copia|\s+copy|\s+duplicate|-\d+)$", re.I)
PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
SPACES = re.compile(r"\s+")
SPLIT_ARTISTS = re.compile(
    r"\s*(?:,|&| x | × |/|\+| y | and | feat\.? | ft\.? | featuring | con )\s*",
    re.I,
)
MIX_TITLE = re.compile(
    r"\b(?:full\s+(?:album|tape|mix)|1\s*hour|one\s+hour|tribute\s+album|"
    r"lofi hip hop radio|beats to (?:chill|study)|best of|anthology|"
    r"dj mix|hour loop|hour of|"
    r"tiny desk concert|npr music tiny desk|"
    r"from the block performance)\b",
    re.I,
)
DUR_OK = 10.0
DUR_CONFLICT = 15.0
DUR_MISMA_SIN_VERSION = 40.0  # misma canción si no hay marca de versión distinta
DUR_TINY_DESK_MISMA = 5.0  # misma grabación si YTM aún no tiene el sufijo
MIX_MIN_SEC = 600.0  # 10 min: video/mix largo
TITLE_SEPS = (" - ", ": ", " – ", " — ", " | ", " |", "| ", "|")

DERIVADO_ALBUM = re.compile(
    r"lofi|lo-fi|lo fi|hip hop radio|quest to|mashup|remix anthology|tribute|made lofi",
    re.I,
)
OFICIAL_CANAL = re.compile(r"(?:\s+-\s+topic|\s+-\s+tema|vevo|official artist channel)\s*$", re.I)


def album_es_derivado(album: str) -> bool:
    return bool(album and DERIVADO_ALBUM.search(album))


def es_canal_oficial(track: dict) -> bool:
    ch = track.get("channelTitle") or track.get("artist") or ""
    return bool(OFICIAL_CANAL.search(ch.strip()))



def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn")


def normalize(s: str) -> str:
    """Minúsculas, sin tildes ni puntuación; quita feat/con, remaster, live, official, - Topic."""
    if not s:
        return ""
    s = strip_accents(s).lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("_", " ").replace("/", " ").replace(":", " ").replace("|", " ")
    s = TOPIC_SUF.sub("", s)
    s = COPY_SUF.sub("", s.strip()).strip()
    s = JUNK_PAREN.sub(" ", s)
    s = REMASTER_TAIL.sub("", s)
    s = YEAR_PAREN.sub(" ", s)
    s = YEAR_TAIL.sub("", s)
    s = FEAT_PAREN.sub(" ", s)
    s = FEAT_SUFFIX.sub(" ", s)
    # «(Tiny Desk)» y «(Tiny Desk Concert)» quedan como la misma marca de versión.
    s = TINY_DESK_RE.sub("tinydesk", s)
    s = s.replace("'", "")
    s = PUNCT.sub(" ", s)
    s = SPACES.sub(" ", s).strip()
    return COPY_SUF.sub("", s).strip() or s


def drop_artist_prefix(title: str, artist: str = "") -> str:
    """Quita un prefijo 'Artista - ' o 'Artista: ' del título si está."""
    raw = (title or "").strip()
    for sep in TITLE_SEPS:
        if sep not in raw:
            continue
        left, right = raw.split(sep, 1)
        if not right.strip():
            continue
        if not artist or normalize(left) == normalize(artist) or normalize(left) in artist_parts(artist):
            return right.strip()
        # Prefijo de un canal de sesión (NPR Music, etc.)
        if normalize(left) in CANALES_GENERICOS or normalize(left).endswith(' uploads'):
            return right.strip()
        # Ofrecer el lado derecho también como variante (lo hace title_variants).
        break
    return raw



def leading_artist(title: str) -> str:
    """Si el título es «Artista - Canción», devuelve el artista del lado izquierdo."""
    raw = (title or "").strip()
    for sep in TITLE_SEPS:
        if sep not in raw:
            continue
        left, right = raw.split(sep, 1)
        if left.strip() and right.strip():
            return left.strip()
    return ""



VERSION_PAREN_HINT = re.compile(
    r"\b(live|en vivo|remaster|remastered|remasterizado|version|versi[oó]n|"
    r"mix|edit|extended|vip|dub|club|radio|unplugged|acoustic|instrumental|"
    r"remix|cover|lofi|lo-fi|slowed|sped|bootleg|mashup|tribute|session|"
    r"sessions|visualizer|official|oficial|tiny desk)\b",
    re.I,
)


def looks_like_version_paren(inner: str) -> bool:
    """True si el paréntesis es una marca de versión (live, mix, remaster…) y no un crédito de artista."""
    if not (inner or "").strip():
        return True
    if TINY_DESK_RE.search(inner):
        return True
    if JUNK_PAREN.search(f"({inner})"):
        return True
    if VERSION_PAREN_HINT.search(inner):
        return True
    return False


def strip_credit_parens(title: str, artist: str = "") -> str:
    """Quita paréntesis finales que son créditos de artista (listas o nombres ya en el campo artista)."""
    s = (title or "").strip()
    artist_tokens = set(normalize(artist).split()) if artist else set()
    while True:
        m = re.search(r"\s*[\(\[]([^)\]]+)[\)\]]\s*$", s)
        if not m:
            break
        inner = m.group(1).strip()
        if looks_like_version_paren(inner):
            break
        inner_toks = set(normalize(inner).split())
        is_list = bool(re.search(r",|&| x | × |/|\+| feat| ft\.| featuring", inner, re.I))
        is_in_artist = bool(inner_toks and artist_tokens and inner_toks <= artist_tokens)
        if not (is_list or is_in_artist):
            break
        s = s[: m.start()].rstrip()
    return s


def sin_tiny_desk(title: str) -> str:
    """Quita «(Tiny Desk)» / «Tiny Desk Concert» y paréntesis que queden vacíos."""
    s = TINY_DESK_RE.sub(" ", title or "")
    s = re.sub(r"\s*[\(\[]\s*[\)\]]", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -–—")
    return s.strip()


def nucleo_titulo(title: str) -> str:
    """Título núcleo: sin feat, sin Tiny Desk y sin paréntesis finales de créditos de artista."""
    s = sin_tiny_desk(title or "")
    s = FEAT_PAREN.sub(" ", s)
    s = FEAT_SUFFIX.sub(" ", s)
    while True:
        m = re.search(r"\s*[\(\[]([^)\]]+)[\)\]]\s*$", s)
        if not m:
            break
        if looks_like_version_paren(m.group(1)):
            break
        s = s[: m.start()].rstrip()
    return normalize(s)


def title_variants(title: str, artist: str = "") -> set[str]:
    out = set()
    seeds = {title or "", drop_artist_prefix(title or "", artist)}
    for raw in list(seeds):
        stripped_td = sin_tiny_desk(raw)
        if stripped_td:
            seeds.add(stripped_td)
        cred = strip_credit_parens(raw, artist)
        if cred:
            seeds.add(cred)
        cred_td = strip_credit_parens(stripped_td, artist) if stripped_td else ""
        if cred_td:
            seeds.add(cred_td)
        for sep in TITLE_SEPS:
            if sep in raw:
                right = raw.split(sep, 1)[-1].strip()
                seeds.add(right)
                cred2 = strip_credit_parens(right, artist)
                if cred2:
                    seeds.add(cred2)
    for raw in seeds:
        n = normalize(raw)
        if n:
            out.add(n)
    return out


def artist_parts(s: str) -> set[str]:
    if not s:
        return set()
    parts = set()
    nfull = normalize(s)
    if nfull:
        parts.add(nfull)
    for p in SPLIT_ARTISTS.split(s):
        pn = normalize(p)
        if pn and pn not in {"the", "and", "los", "las", "del", "topic", "tema"}:
            parts.add(pn)
    return parts


def is_generic_channel(name: str) -> bool:
    n = normalize(name)
    return n in CANALES_GENERICOS or n.endswith(" uploads") or n == "music library uploads"


# En la biblioteca de Gianca, Spinetta y sus bandas son el mismo artista
# («Spinetta y las Bandas Eternas»). «Invisible» y «Almendra» solo cuentan
# como nombre exacto, no como subcadena.
SPINETTA_FAMILIA_EXACTOS = {
    "spinetta",
    "luis alberto spinetta",
    "spinetta y las bandas eternas",
    "spinetta las bandas eternas",
    "spinetta y los socios del desierto",
    "spinetta los socios del desierto",
    "socios del desierto",
    "los socios del desierto",
    "spinetta jade",
    "invisible",
    "pescado rabioso",
    "almendra",
    "spinetta garcia ferron",
}
SPINETTA_FAMILIA_FRASES = (
    "socios del desierto",
    "bandas eternas",
    "pescado rabioso",
    "spinetta jade",
)


def en_familia_spinetta(name: str) -> bool:
    n = normalize(name)
    if not n:
        return False
    if n in SPINETTA_FAMILIA_EXACTOS:
        return True
    parts = set(n.split())
    if "spinetta" in parts:
        return True
    return any(frase in n for frase in SPINETTA_FAMILIA_FRASES)


def artistas_equivalentes(a: str, b: str) -> bool:
    """True si son el mismo artista, incluido Spinetta y sus bandas."""
    return bool(a and b and en_familia_spinetta(a) and en_familia_spinetta(b))


SUF_ARTISTA_CANAL = re.compile(
    r"(?:\s+-\s+(?:topic|tema)|\s+oficial|\s+official(?:\s+artist(?:\s+channel)?)?|\s+vevo|\s+canal(?:\s+oficial)?)\s*$",
    re.I,
)


def limpiar_artista(s: str) -> str:
    """Quita sufijos de canal («OFICIAL», «- Topic», «Canal Oficial») del nombre."""
    prev = s or ""
    for _ in range(3):
        nxt = SUF_ARTISTA_CANAL.sub("", prev).strip(" -")
        if nxt == prev:
            break
        prev = nxt
    return prev


def artist_overlap(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    a, b = limpiar_artista(a), limpiar_artista(b)
    if not a or not b:
        return 0.0
    if is_generic_channel(a) or is_generic_channel(b):
        return 0.0
    if artistas_equivalentes(a, b):
        return 1.0
    pa, pb = artist_parts(a), artist_parts(b)
    if not pa or not pb:
        return 0.0
    if pa & pb:
        raw = len(pa & pb) / min(len(pa), len(pb))
        # «Spinetta» compartido entre «Spinetta & las Bandas Eternas» y
        # «Spinetta Y Los Socios Del Desierto» no debe quedar en 0.33 (Revisar).
        if any(len(x) >= 4 for x in (pa & pb)):
            return max(raw, 0.5)
        return raw
    na, nb = normalize(a), normalize(b)
    if na in nb or nb in na:
        return 0.9
    return max((_ratio(x, y) for x in pa for y in pb), default=0.0) if pa and pb else 0.0


def title_sim(a: str, b: str, artist_a: str = "", artist_b: str = "") -> float:
    va, vb = title_variants(a, artist_a), title_variants(b, artist_b)
    va.discard(""); vb.discard("")
    if not va or not vb:
        return 0.0
    if va & vb:
        return 1.0
    # «Sky Lab» = «Skylab»
    ca, cb = {x.replace(" ", "") for x in va}, {x.replace(" ", "") for x in vb}
    compact_hit = bool(ca & cb)
    best = max(_ratio(x, y) for x in va for y in vb)
    if compact_hit:
        best = max(best, 0.98)
    return best


def version_words(s: str) -> set[str]:
    n = normalize(s)
    words = set(n.split())
    found = set()
    if "lofi" in words or "lo fi" in n:
        found.add("lofi")
    for w in VERSION_WORDS:
        if w in words:
            found.add(w)
    vols = tuple(sorted(set(VOL_RE.findall(s or "") + VOL_RE.findall(n))))
    if vols:
        found.add("vol:" + ",".join(vols))
    return found


# En el álbum solo cuentan marcas que describen la grabación, no compilados («Remix Anthology Vol. 2»).
ALBUM_TAG_RE = re.compile(
    r"\b(tiny\s+desk(?:\s+concert)?|spotify\s+singles|mtv\s+unplugged|"
    r"unplugged|en\s+vivo|live\s+(?:at|in|on|en)\b|sesi[oó]n(?:es)?|"
    r"colors?\s+show)\b",
    re.I,
)

SOFT_VERSION_TAGS = {"tinydesk", "sesion", "spotifysingles", "albumv"}


def album_version_tags(album: str) -> set[str]:
    found = set()
    for m in ALBUM_TAG_RE.finditer(album or ""):
        key = strip_accents(m.group(1)).lower()
        key = re.sub(r"\s+", " ", key).strip()
        found.add(TAG_CANON.get(key, key.replace(" ", "")))
        if TINY_DESK_RE.search(m.group(0)):
            found.add("tinydesk")
    return found


def versions_compatible(mac: str, ytm: str, dur_delta: float | None = None,
                        mac_album: str = "", ytm_album: str = "") -> bool:
    """Las marcas de versión (lofi, remix, live, extended, vol, etc.) deben coincidir.

    Tiny Desk / sesión / Spotify Singles son distintivos respecto de la de estudio.
    Excepción estrecha: si solo un lado lo tiene y la duración difiere ≤5s, se
    acepta (mismo audio, título o álbum aún sin la etiqueta).
    """
    a, b = version_words(mac), version_words(ytm)
    ra = raw_version_tags(mac) | album_version_tags(mac_album)
    rb = raw_version_tags(ytm) | album_version_tags(ytm_album)
    va, vb = {x for x in a if x.startswith("vol:")}, {x for x in b if x.startswith("vol:")}
    if va != vb:
        return False
    hard = VERSION_DISTINTIVA - SOFT_VERSION_TAGS
    da = {x for x in (a | ra) if x in hard or x.startswith("vol:")}
    db = {x for x in (b | rb) if x in hard or x.startswith("vol:")}
    if da != db:
        return False
    soft_a = {x for x in ra | a if x in SOFT_VERSION_TAGS}
    soft_b = {x for x in rb | b if x in SOFT_VERSION_TAGS}
    if soft_a != soft_b:
        only = (soft_a | soft_b) - (soft_a & soft_b)
        # «Album Version» no es otra grabación: cuenta como la de estudio hasta 40s.
        if only <= {"albumv"} and dur_delta is not None and dur_delta <= DUR_MISMA_SIN_VERSION:
            return True
        # ±10s: misma grabación con etiqueta (sesión, Tiny Desk) aún no puesta en YTM.
        if dur_delta is not None and dur_delta <= DUR_OK:
            return True
        return False
    return True


def duration_ok(d1: float | None, d2: float | None, mac_blob: str = "", ytm_blob: str = "") -> str:
    """'match' ±10s, 'off' entre 10 y 40s (misma canción, sin marca distinta),
    'conflict' si pasa de 40s, 'unknown' si falta alguna.

    Las copias 432Hz van un ~1.85% más lentas: si el título lo indica y la
    diferencia calza con esa proporción, se cuenta como match.
    """
    if d1 is None or d2 is None:
        return "unknown"
    x, y = float(d1), float(d2)
    delta = abs(x - y)
    # Un recorte corto y un video/mix largo no son la misma grabación.
    if min(x, y) < MIX_MIN_SEC <= max(x, y):
        if delta <= DUR_OK:
            return "match"
        if delta > DUR_CONFLICT:
            return "conflict"
        return "off"
    if (tiene_432(mac_blob) or tiene_432(ytm_blob)) and min(x, y) > 0:
        # 440→432 ≈ *440/432; tolerancia extra de 4s por fades.
        expected = min(x, y) * (440.0 / 432.0)
        if abs(max(x, y) - expected) <= 4.0 or delta / min(x, y) <= 0.035:
            return "match"
    # Misma marca de versión en los dos lados (los dos en vivo, etc.): un recorte de hasta 20s no es otra grabación.
    if mac_blob or ytm_blob:
        common = raw_version_tags(mac_blob) & raw_version_tags(ytm_blob) & (VERSION_DISTINTIVA | {"tinydesk", "live", "colorshow", "b2b", "albumv"})
        if common and delta <= 20.0:
            return "match"
    if delta <= DUR_OK:
        return "match"
    # Sin marca de versión distinta (ya filtrada en _score_pair): hasta 40s es la misma canción.
    if delta <= DUR_MISMA_SIN_VERSION:
        return "off"
    return "conflict"


def es_video_mix(track: dict) -> bool:
    dur = track.get("duration")
    title = " ".join(filter(None, [track.get("title") or "", track.get("title_raw") or ""]))
    if dur is not None and float(dur) >= MIX_MIN_SEC:
        return True
    if MIX_TITLE.search(title or ""):
        return True
    return False


def _strict_ratio(a: str, b: str) -> float:
    """Similitud estricta (no token_set ni partial: evitan falsos 'Best Of')."""
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except Exception:  # noqa: BLE001
        return SequenceMatcher(None, a, b).ratio()


def album_parece_mix(album: str, mix_title: str) -> bool:
    """El álbum del Mac es el mismo proyecto que un video/mix de YTM.

    Usa igualdad, contención de un nombre largo, o ratio estricto ≥ 0.86.
    No usa partial/token_set: «The Best Of Earth, Wind & Fire» no es «Her's | Best Of».
    """
    na, nb = normalize(album), normalize(mix_title)
    if not na or not nb or len(na) < 8:
        return False
    if na == nb:
        return True
    if len(na) >= 12 and na in nb:
        return True
    if len(nb) >= 12 and nb in na:
        return True
    return _strict_ratio(na, nb) >= 0.86


def puntuacion_album_mix(album: str, mix_title: str) -> float:
    """Para elegir el video fuente: exacto > contención (penaliza 'radio 2') > ratio."""
    if not album_parece_mix(album, mix_title):
        return 0.0
    na, nb = normalize(album), normalize(mix_title)
    if na == nb:
        return 1.0
    if na in nb and nb:
        return 0.90 + 0.09 * (len(na) / len(nb))
    if nb in na and na:
        return 0.90 + 0.09 * (len(nb) / len(na))
    return _strict_ratio(na, nb)


def leyenda_marcadores() -> str:
    return (
        "Leyenda: 🔗 Ambos = en el Mac y en YouTube Music; "
        "🎞️ De un video/mix = pista del Mac que sale de un video o mix de YTM "
        "(si existe la pista suelta subida, se usa esa; si no, se enlaza al video fuente); "
        "💾 Solo Mac = solo en el Mac; ☁️ Solo YTM = solo en YouTube Music; "
        "🔎 Revisar = posible coincidencia de baja confianza, no se cuenta como Ambos. "
        "Misma canción sin marca de versión distinta (live, remix, Tiny Desk, extended, edit) "
        "cuenta como Ambos hasta 40 s de diferencia; si pasa de 10 s queda anotada en el informe. "
        "Rolling Sets 🎪 no entra a este cruce (script aparte)."
    )


def _genre_esperado(playlist_ids: list[str]) -> str | None:
    if not mapeo_generos or not playlist_ids:
        return None
    folder = mapeo_generos.carpeta_mac_destino(playlist_ids)
    return mapeo_generos.etiqueta_genero(folder) if folder else None


def diferencias(mac: dict, ytm: dict, playlist_ids: list[str] | None = None) -> list[dict]:
    """Metadatos que no coinciden entre el archivo del Mac y el ítem de YTM."""
    diffs = []
    mt, yt = (mac.get("title") or "").strip(), (ytm.get("title") or ytm.get("title_ytm") or "").strip()
    if normalize(mt) != normalize(yt) and title_sim(mt, yt, mac.get("artist") or "", ytm.get("artist") or "") < 1.0:
        diffs.append({"campo": "título", "mac": mt, "ytm": yt})
    ma, ya = (mac.get("artist") or "").strip(), (ytm.get("artist") or ytm.get("artist_ytm") or "").strip()
    if artist_overlap(ma, ya) < 0.8 and not is_generic_channel(ya):
        if normalize(ma) != normalize(ya):
            diffs.append({"campo": "artista", "mac": ma, "ytm": ya})
    elif is_generic_channel(ya) and ma:
        diffs.append({"campo": "artista", "mac": ma, "ytm": ya, "nota": "en YTM figura el canal, no el artista"})
    malb, yalb = (mac.get("album") or "").strip(), (ytm.get("album") or "").strip()
    if malb and yalb and normalize(malb) != normalize(yalb):
        diffs.append({"campo": "álbum", "mac": malb, "ytm": yalb})
    elif malb and not yalb:
        diffs.append({"campo": "álbum", "mac": malb, "ytm": "(no disponible en este inventario de YTM)"})
    esperado = _genre_esperado(playlist_ids or ytm.get("playlist_ids") or [])
    mg = (mac.get("genre") or "").strip()
    if esperado and mapeo_generos:
        if mapeo_generos.normalizar_etiqueta(mg) != esperado:
            diffs.append({"campo": "género", "mac": mg, "ytm_regla": esperado})
    mac_c = bool(mac.get("has_cover"))
    ytm_c = bool(ytm.get("thumbnail") or ytm.get("has_cover"))
    if mac_c != ytm_c:
        diffs.append({"campo": "carátula", "mac": "sí" if mac_c else "no", "ytm": "sí" if ytm_c else "no"})
    if mac.get("cover_hash") and ytm.get("cover_hash") and mac["cover_hash"] != ytm["cover_hash"]:
        diffs.append({"campo": "carátula_hash", "mac": "distinta", "ytm": "distinta",
                      "distancia": mac.get("cover_hash_dist")})
    elif mac.get("cover_same") is False:
        diffs.append({"campo": "carátula_hash", "mac": "distinta de la miniatura de YTM"})
    elif mac.get("cover_same") is True:
        diffs.append({"campo": "carátula_hash", "mac": "igual (hash perceptual)"})
    return diffs


# Casos revisados a mano por Gianca (18 nov 2026): misma canción pese a 15-30 s de diferencia.
# Se cuentan como 🔗 Ambos. (artista normalizado, núcleo del título).
YA_REVISADOS_AMBOS = {
    ("isla de caras", "mi droga favorita"),
    ("mi amigo invencible", "acto de fe"),
    ("mi amigo invencible", "olimpica"),
    ("nicolas y los fumadores", "bailando triste"),
    ("usted senalemelo", "salto al espacio"),
    ("sol y lluvia", "para que nunca mas"),
    ("bronko yotte", "abajo"),
    ("bronko yotte", "prenda"),
    ("arctic monkeys", "r u mine"),
    ("cookin soul", "funkorama"),
}


def es_ya_revisado(artist: str, title: str) -> bool:
    """True si artista+título calzan con un caso revisado, tolerando '&' vs 'y'."""
    nuc = nucleo_titulo(title or "")
    nart = normalize(artist or "")
    parts = artist_parts(artist or "") | set(nart.split())
    stop = {"the", "and", "y", "los", "las", "del", "de", "el", "la"}
    for a, t in YA_REVISADOS_AMBOS:
        title_ok = (
            nuc == t
            or nuc.endswith(t)
            or t in {nucleo_titulo(v) for v in title_variants(title or "", artist or "")}
        )
        if not title_ok:
            continue
        if a == nart or a in parts or nart in a or a in nart:
            return True
        need = {w for w in a.split() if w not in stop and len(w) >= 3}
        if need and need <= parts:
            return True
    return False


def _score_pair(mac: dict, ytm: dict) -> dict | None:
    mac_vid = (mac.get("videoId") or "").strip()
    ytm_vid = (ytm.get("videoId") or "").strip()
    if mac_vid and ytm_vid and mac_vid == ytm_vid:
        dur = duration_ok(mac.get("duration"), ytm.get("duration"))
        return {"kind": "exacta", "confidence": 1.0, "reason": "mismo videoId",
                "title_sim": 1.0, "artist_overlap": 1.0, "duration": dur}
    mac_title = mac.get("title") or mac.get("parsed_title") or ""
    mac_artist = mac.get("artist") or mac.get("parsed_artist") or ""
    mac_parsed_artist = mac.get("parsed_artist") or ""
    ytm_title = ytm.get("title") or ytm.get("title_ytm") or ytm.get("title_raw") or ""
    ytm_artist = ytm.get("artist") or ytm.get("artist_ytm") or ""
    ytm_channel = ytm.get("channelTitle") or ""
    generic = is_generic_channel(ytm_artist) or is_generic_channel(ytm_channel)
    if generic:
        # El canal de subida no es el artista: no penalizar.
        ov = 1.0 if not ytm_artist or is_generic_channel(ytm_artist) else artist_overlap(mac_artist, ytm_artist)
    else:
        ov = artist_overlap(mac_artist, ytm_artist) or artist_overlap(mac_artist, ytm_channel)
    if mac_parsed_artist and not generic:
        ov = max(ov, artist_overlap(mac_parsed_artist, ytm_artist), artist_overlap(mac_parsed_artist, ytm_channel))
    # En muchos videoclips el «artista» de YTM es el canal y el artista real va en el título
    # («Enny - He's Not Into You», «Spinetta Jade - Sexo»).
    lead = leading_artist(ytm_title)
    if lead:
        ov = max(ov, artist_overlap(mac_artist, lead))
        if mac_parsed_artist:
            ov = max(ov, artist_overlap(mac_parsed_artist, lead))

    # Solo título (y artista): el álbum de un radio/mix no puede impedir el match
    # con la pista suelta subida (p. ej. «If J. Cole made lofi hip hop radio»).
    mac_blob = f"{mac_artist} {mac_title}"
    ytm_blob = f"{ytm_artist} {ytm_title}"
    mac_album = mac.get("album") or ""
    ytm_album = ytm.get("album") or ""
    mac_vers = f"{mac_blob} {mac_album}"
    ytm_vers = f"{ytm_blob} {ytm_album}"
    _md, _yd = mac.get("duration"), ytm.get("duration")
    _ddelta = abs(float(_md) - float(_yd)) if _md is not None and _yd is not None else None
    if not versions_compatible(
        mac_blob, ytm_blob if not generic else ytm_title, _ddelta,
        mac_album=mac_album, ytm_album=ytm_album if not generic else "",
    ):
        return None

    sim = title_sim(mac_title, ytm_title, mac_artist, ytm_artist)
    # también título vs "artista - título" inverso
    if mac.get("parsed_title"):
        sim = max(sim, title_sim(mac["parsed_title"], ytm_title, mac_artist, ytm_artist))
    dur = duration_ok(mac.get("duration"), ytm.get("duration"), mac_blob, ytm_blob)
    mix = es_video_mix(ytm)
    # Mismo núcleo de título + mismo artista + duración ±3 s (p. ej. «Jungle (Room Version)»).
    ytm_core = drop_artist_prefix(ytm_title, ytm_artist) or ytm_title
    nucleos_mac = {nucleo_titulo(mac_title)}
    if mac.get("parsed_title"):
        nucleos_mac.add(nucleo_titulo(mac["parsed_title"]))
    nucleos_mac.discard("")
    nucleo_eq = bool(nucleos_mac and nucleo_titulo(ytm_core) in nucleos_mac)
    # El artista del otro lado a veces va en el título o en el nombre de archivo
    # («C. Tangana - Cada uno en su lugar (Crema)», «Amerigo Gazaway - Runnin'»).
    if ov < 0.34 and not generic:
        ov = max(
            ov,
            artist_overlap(mac_artist, leading_artist(ytm_title)),
            artist_overlap(mac_title, ytm_artist),  # «(Crema)» en el título local
            artist_overlap(mac_artist, ytm_title),
        )
    if nucleo_eq and dur == "match" and (ov >= 0.34 or generic):
        sim = max(sim, 1.0)
    # Título genérico («Girl», «23», «Waves», «Outside») sin tokens de artista en común: no es match.
    art_strong = (
        artist_tokens_strong(mac_artist, ytm_artist)
        or artist_tokens_strong(mac_artist, lead)
        or artist_tokens_strong(mac_parsed_artist, ytm_artist)
        or artist_tokens_strong(mac_parsed_artist, lead)
        or artist_tokens_strong(mac_title, ytm_artist)
    )
    if es_titulo_generico(nucleo_titulo(ytm_core)) or (nucleos_mac and any(es_titulo_generico(x) for x in nucleos_mac)):
        if not art_strong and not generic:
            return None

    # Clasificación
    kind = None
    conf = 0.0
    reason = ""
    mac_n = title_variants(mac_title, mac_artist)
    ytm_n = title_variants(ytm_title, ytm_artist)
    exact_title = bool(mac_n and ytm_n and (mac_n & ytm_n) or sim >= 0.999)

    if exact_title and (ov >= 0.34 or generic):
        if normalize(mac_title) == normalize(ytm_title) and (ov >= 0.8 or generic) and dur in {"match", "unknown"}:
            kind, conf, reason = "exacta", 1.0 if dur == "match" else 0.97, "título y artista equivalentes"
        else:
            kind, conf, reason = "normalizada", 0.95 if dur == "match" else 0.92, "título equivalente tras normalizar"
        if dur == "match":
            conf = min(1.0, conf + 0.02)
            reason += ", duración ±10s"
        elif dur == "off" and not mix:
            # 10-40s, mismo título y artista, sin marca de versión distinta: misma grabación.
            delta = abs(float(mac.get("duration") or 0) - float(ytm.get("duration") or 0))
            kind, conf, reason = "normalizada", 0.9, (
                f"título coincide, duración se desvía {delta:.0f}s (entre 10 y 40s)"
            )
        elif dur == "conflict" and not mix:
            delta = abs(float(mac.get("duration") or 0) - float(ytm.get("duration") or 0))
            # Más de 40 s, o un caso ya revisado a mano que igual cuenta como Ambos.
            if es_ya_revisado(mac_artist, mac_title) and es_ya_revisado(ytm_artist, ytm_title):
                kind, conf, reason = "normalizada", 0.9, (
                    f"revisado a mano: misma canción ({delta:.0f}s)"
                )
            else:
                # Otra versión (radio, extendida, en vivo, etc.) o diferencia demasiado grande.
                return None
    elif sim >= 0.90 and (ov >= 0.34 or generic):
        kind, conf, reason = "fuzzy", 0.90 + 0.08 * (sim - 0.90), f"fuzzy título {sim:.2f}, artista {ov:.2f}"
        if dur == "match":
            conf = min(0.96, conf + 0.04)
            reason += ", duración ±10s"
        elif dur == "off" and not mix and (nucleo_eq or art_strong):
            delta = abs(float(mac.get("duration") or 0) - float(ytm.get("duration") or 0))
            kind, conf, reason = "normalizada", 0.9, (
                f"título equivalente, duración se desvía {delta:.0f}s (entre 10 y 40s)"
            )
        elif dur == "off" and not mix:
            kind, conf, reason = "revisar", min(conf, 0.72), reason + " (duración 10-40s)"
        elif dur == "conflict" and not mix:
            return None
    elif sim >= 0.84 and ov >= 0.8:
        kind, conf, reason = "fuzzy", 0.86, f"fuzzy título {sim:.2f}, artista fuerte {ov:.2f}"
        if dur == "match":
            kind, conf, reason = "fuzzy", 0.91, reason + ", duración ±10s"
        elif dur == "off" and not mix and nucleo_eq:
            delta = abs(float(mac.get("duration") or 0) - float(ytm.get("duration") or 0))
            kind, conf, reason = "normalizada", 0.9, (
                f"título equivalente, duración se desvía {delta:.0f}s (entre 10 y 40s)"
            )
        elif dur == "off" and not mix:
            kind, conf, reason = "revisar", 0.68, reason + " (duración 10-40s)"
        elif dur == "conflict" and not mix:
            return None
    elif sim >= 0.82 and dur == "match" and (ov >= 0.34 or generic):
        kind, conf, reason = "fuzzy", 0.88, f"duración ±10s y título {sim:.2f}"
    elif (nucleo_eq or (sim >= 0.95 and not es_titulo_generico(nucleo_titulo(ytm_core)))) and dur == "match":
        # Mismo núcleo/título y misma duración: el artista puede ir en el título o ser un canal.
        kind, conf, reason = "normalizada", 0.9, f"título y duración coinciden, artista {ov:.2f}"
    elif sim >= 0.86 or (sim >= 0.80 and (ov >= 0.5 or generic)):
        if dur == "conflict":
            return None
        # Mismo título con otro artista (Flume vs Tory Lanez, un cover, etc.): no es match.
        if not (art_strong or ov >= 0.34 or generic):
            return None
        kind, conf, reason = "revisar", 0.62 + 0.2 * sim, f"posible: título {sim:.2f}, artista {ov:.2f}"
    else:
        return None

    if mix and kind != "revisar" and dur != "match" and (mac.get("duration") or 0) < MIX_MIN_SEC:
        # Un video largo no es la pista suelta; se trata después como 🎞️, no como match 1:1.
        return None

    return {"kind": kind, "confidence": round(conf, 3), "reason": reason,
            "title_sim": round(sim, 3), "artist_overlap": round(ov, 3), "duration": dur}


def preparar_ytm(tracks: list[dict], video_meta: dict | None = None) -> list[dict]:
    """Une duración/miniatura y playlist_ids por videoId."""
    by_id: dict[str, dict] = {}
    for t in tracks:
        vid = t.get("videoId")
        if not vid:
            continue
        rec = by_id.setdefault(vid, dict(t))
        rec.setdefault("playlist_ids", [])
        pid = t.get("playlistId")
        if pid and pid not in rec["playlist_ids"]:
            rec["playlist_ids"].append(pid)
        rec.setdefault("playlists", [])
        pln = t.get("playlist") or t.get("source") or ""
        if pln and pln not in rec["playlists"]:
            rec["playlists"].append(pln)
        rec["title"] = rec.get("title_ytm") or rec.get("title") or t.get("title") or ""
        rec["artist"] = rec.get("artist_ytm") or rec.get("artist") or t.get("artist") or ""
        rec["channelTitle"] = rec.get("channelTitle") or t.get("channelTitle") or ""
        rec["title_raw"] = rec.get("title_raw") or t.get("title") or rec["title"]
    meta = (video_meta or {}).get("videos") if video_meta and "videos" in (video_meta or {}) else (video_meta or {})
    for vid, rec in by_id.items():
        m = meta.get(vid) or {}
        if m.get("duration") is not None:
            rec["duration"] = m["duration"]
        if m.get("thumbnail"):
            rec["thumbnail"] = m["thumbnail"]
        if m.get("title") and not rec.get("title"):
            rec["title"] = m["title"]
        if is_generic_channel(rec.get("artist") or "") and not is_generic_channel(rec.get("channelTitle") or rec.get("artist") or ""):
            pass
        rec["is_mix"] = es_video_mix(rec)
        rec["is_upload"] = is_generic_channel(rec.get("channelTitle") or "") or is_generic_channel(rec.get("artist") or "")
    # Rolling Sets no entra al cruce si el tema no está también en un género o To Check.
    if mapeo_generos:
        return [rec for rec in by_id.values() if not mapeo_generos.solo_en_descarga_aparte(rec.get("playlist_ids") or [])]
    return list(by_id.values())


def _index(tracks: list[dict]):
    by_title = defaultdict(list)
    by_token = defaultdict(set)
    variants: list[set[str]] = []
    for i, t in enumerate(tracks):
        vs = title_variants(t.get("title") or "", t.get("artist") or "")
        variants.append(vs)
        for v in vs:
            if not v:
                continue
            by_title[v].append(i)
            for tok in v.split():
                if len(tok) >= 4:
                    by_token[tok].add(i)
    return by_title, by_token, variants


def _candidatos(mac: dict, tracks: list[dict], by_title, by_token, variants) -> list[int]:
    titles = title_variants(mac.get("title") or "", mac.get("artist") or "")
    if mac.get("parsed_title"):
        titles |= title_variants(mac["parsed_title"], mac.get("parsed_artist") or mac.get("artist") or "")
    out = []
    seen = set()
    for v in titles:
        for i in by_title.get(v, []):
            if i not in seen:
                seen.add(i); out.append(i)
    # fuzzy pool: pistas del mismo artista si hay pocos candidatos exactos
    if len(out) < 8:
        arts = artist_parts(mac.get("artist") or "")
        for i, t in enumerate(tracks):
            if i in seen:
                continue
            if arts and (artist_parts(t.get("artist") or "") & arts):
                if title_sim(mac.get("title") or "", t.get("title") or "", mac.get("artist") or "", t.get("artist") or "") >= 0.6:
                    seen.add(i); out.append(i)
    # Contención de títulos largos (p. ej. «Tiny Desk Concert» dentro de
    # «Aminé: NPR Music Tiny Desk Concert»), vía índice de tokens.
    long_titles = [v for v in titles if len(v) >= 12]
    if long_titles:
        pool: set[int] = set()
        for v in long_titles:
            for tok in v.split():
                if len(tok) >= 4:
                    pool |= by_token.get(tok, set())
        for i in pool:
            if i in seen:
                continue
            yvs = variants[i]
            if any(a in b or b in a for a in long_titles for b in yvs if b and min(len(a), len(b)) >= 12):
                seen.add(i)
                out.append(i)
    return out


def emparejar(mac_rows: list[dict], ytm_tracks: list[dict], video_meta: dict | None = None) -> dict:
    """Asigna cada archivo del Mac a lo sumo un ítem de YTM (salvo 🎞️ many-to-one a un mix)."""
    tracks = preparar_ytm(ytm_tracks, video_meta)
    by_title, by_token, variants = _index(tracks)
    mixes = [t for t in tracks if t.get("is_mix")]

    # Álbum del Mac → video/mix de YTM (por nombre)
    album_to_mix: dict[str, dict] = {}
    albums = defaultdict(list)
    for m in mac_rows:
        alb = (m.get("album") or "").strip()
        if alb:
            albums[alb].append(m)
    for alb, members in albums.items():
        if len(members) < 2 and not any(es_video_mix({"title": alb, "duration": members[0].get("duration")}) for _ in [0] if members):
            # una sola pista larga con álbum tipo tribute también cuenta
            if members and (members[0].get("duration") or 0) >= MIX_MIN_SEC:
                pass
            elif len(members) < 2:
                continue
        cands = []
        for mx in mixes:
            s = puntuacion_album_mix(alb, mx.get("title") or "")
            if s > 0:
                cands.append((s, mx))
        cands.sort(key=lambda x: -x[0])
        # Un solo video, o un ganador claro. Si hay varios «Tiny Desk Concert»,
        # no se asigna el álbum entero: cada pista se resuelve por artista.
        if len(cands) == 1 or (len(cands) >= 2 and cands[0][0] >= cands[1][0] + 0.05):
            album_to_mix[alb] = cands[0][1]

    # 1) candidatos 1:1 (no mixes, salvo que la pista del Mac también sea larga)
    edges = []  # (conf, kind_rank, mac_idx, ytm_idx, info)
    kind_rank = {"exacta": 3, "normalizada": 2, "fuzzy": 1, "revisar": 0}
    assigned_mac: dict[int, dict] = {}
    used_ytm: set[int] = set()
    by_vid = {t.get("videoId"): i for i, t in enumerate(tracks) if t.get("videoId")}
    for mi, mac in enumerate(mac_rows):
        vid = (mac.get("videoId") or "").strip()
        if vid and vid in by_vid:
            yi = by_vid[vid]
            if yi in used_ytm:
                continue
            info = _score_pair(mac, tracks[yi]) or {
                "kind": "exacta", "confidence": 1.0, "reason": "mismo videoId",
                "title_sim": 1.0, "artist_overlap": 1.0,
                "duration": duration_ok(mac.get("duration"), tracks[yi].get("duration")),
            }
            assigned_mac[mi] = {"ytm_index": yi, "info": info, "marca": MARCA_AMBOS, "tipo": "exacta"}
            used_ytm.add(yi)
    for mi, mac in enumerate(mac_rows):
        if mi in assigned_mac:
            continue
        mac_long = (mac.get("duration") or 0) >= MIX_MIN_SEC
        cands = _candidatos(mac, tracks, by_title, by_token, variants)
        # always include album mix for later, but 1:1 skips short-mac vs long-mix
        derivado = album_es_derivado(mac.get("album") or "") or album_es_derivado(mac.get("title") or "")
        for i in cands:
            t = tracks[i]
            if t.get("is_mix") and not mac_long:
                continue
            # Recortes de un mix/tribute/lofi radio: no enganchar el original de catálogo (Topic/VEVO).
            if derivado and es_canal_oficial(t) and not t.get("is_upload"):
                continue
            info = _score_pair(mac, t)
            if not info:
                continue
            edges.append((info["confidence"], kind_rank.get(info["kind"], 0), int(bool(t.get("is_upload"))), mi, i, info))
    edges.sort(key=lambda x: (-x[0], -x[1], -x[2]))

    revisar_cands: dict[int, list] = defaultdict(list)
    for _conf, _kr, _upl, mi, yi, info in edges:
        if mi in assigned_mac or yi in used_ytm:
            continue
        if info["kind"] == "revisar":
            revisar_cands[mi].append((yi, info))
            continue
        assigned_mac[mi] = {"ytm_index": yi, "info": info, "marca": MARCA_AMBOS, "tipo": info["kind"]}
        used_ytm.add(yi)

    # 2) Recortes de un video/mix: los que no quedaron 1:1, si su álbum (o título) apunta a un mix
    mix_links = 0
    for mi, mac in enumerate(mac_rows):
        if mi in assigned_mac:
            continue
        alb = (mac.get("album") or "").strip()
        mx = album_to_mix.get(alb)
        if not mx:
            best, best_s = None, 0.0
            clave = alb or mac.get("title") or ""
            art = mac.get("artist") or ""
            for cand in mixes:
                s = puntuacion_album_mix(clave, cand.get("title") or "")
                if s <= 0:
                    continue
                # Preferir el mix cuyo título incluye al artista del Mac
                # («Lianne La Havas: NPR Music Tiny Desk Concert», no Ab-Soul).
                if art and normalize(art) in normalize(cand.get("title") or ""):
                    s += 0.5
                elif art and artist_overlap(art, cand.get("title") or "") >= 0.5:
                    s += 0.3
                if s > best_s:
                    best, best_s = cand, s
            mx = best
        if not mx:
            continue
        # No enlazar si la pista del Mac es tan larga como el mix (es el mix entero: debería haber hecho 1:1)
        if duration_ok(mac.get("duration"), mx.get("duration")) == "match":
            # es el propio mix: forzar 1:1 si nadie lo reclamó
            try:
                yi = tracks.index(mx) if mx in tracks else next(i for i, t in enumerate(tracks) if t.get("videoId") == mx.get("videoId"))
            except StopIteration:
                yi = None
            if yi is not None and yi not in used_ytm:
                assigned_mac[mi] = {"ytm_index": yi, "info": {
                    "kind": "normalizada", "confidence": 0.96, "reason": "el archivo es el video/mix completo (duración)",
                    "title_sim": 1.0, "artist_overlap": 1.0, "duration": "match",
                }, "marca": MARCA_AMBOS, "tipo": "normalizada"}
                used_ytm.add(yi)
            continue
        assigned_mac[mi] = {
            "ytm_index": next(i for i, t in enumerate(tracks) if t.get("videoId") == mx.get("videoId")),
            "info": {
                "kind": "mix", "confidence": 0.9,
                "reason": f"parte del video/mix «{mx.get('title')}»",
                "title_sim": _ratio(normalize(alb or mac.get("title") or ""), normalize(mx.get("title") or "")),
                "artist_overlap": 0.0, "duration": "mix",
            },
            "marca": MARCA_MIX,
            "tipo": "mix",
        }
        mix_links += 1

    # 3) Revisar: los que no se asignaron pero tienen candidato de baja confianza
    revisar = []
    for mi, _mac in enumerate(mac_rows):
        if mi in assigned_mac:
            continue
        cands = list(revisar_cands.get(mi) or [])
        if not cands:
            continue
        cands.sort(key=lambda x: -x[1]["confidence"])
        yi, info = cands[0]
        revisar.append((mi, yi, info))
        assigned_mac[mi] = {"ytm_index": yi, "info": info, "marca": MARCA_REVISAR, "tipo": "revisar"}
        # Revisar no «gasta» el videoId en exclusivo, pero tampoco cuenta como Ambos

    results = []
    for mi, mac in enumerate(mac_rows):
        rec = dict(mac)
        got = assigned_mac.get(mi)
        if not got:
            rec.update({"marca": MARCA_SOLO_MAC, "tipo": None, "confidence": 0.0,
                        "reason": "sin coincidencia", "ytm": None, "diffs": []})
            results.append(rec)
            continue
        ytm = tracks[got["ytm_index"]]
        diffs = diferencias(mac, ytm, ytm.get("playlist_ids") or [])
        rec.update({
            "marca": got["marca"],
            "tipo": got["tipo"],
            "confidence": got["info"]["confidence"],
            "reason": got["info"]["reason"],
            "title_sim": got["info"].get("title_sim"),
            "duration_signal": got["info"].get("duration"),
            "ytm": {
                "videoId": ytm.get("videoId"),
                "title": ytm.get("title"),
                "artist": ytm.get("artist"),
                "channelTitle": ytm.get("channelTitle"),
                "duration": ytm.get("duration"),
                "thumbnail": ytm.get("thumbnail"),
                "playlist_ids": ytm.get("playlist_ids") or [],
                "playlists": ytm.get("playlists") or [],
                "is_mix": ytm.get("is_mix"),
                "is_upload": ytm.get("is_upload"),
            },
            "diffs": diffs,
        })
        md, yd = mac.get("duration"), ytm.get("duration")
        if md is not None and yd is not None:
            dur_delta = abs(float(md) - float(yd))
            rec["dur_delta"] = round(dur_delta, 3)
            if got["marca"] == MARCA_AMBOS and dur_delta > DUR_OK:
                rec["nota_duracion"] = (
                    f"Mac {float(md):.0f}s vs YTM {float(yd):.0f}s "
                    f"(diferencia {dur_delta:.0f}s)"
                )
                diffs.append({
                    "campo": "duración",
                    "mac": f"{float(md):.0f}s",
                    "ytm": f"{float(yd):.0f}s",
                    "nota": (
                        f"diferencia {dur_delta:.0f}s; misma canción sin marca "
                        "de versión distinta (hasta 40s)"
                    ),
                })
                rec["diffs"] = diffs
        results.append(rec)

    claimed = {r["ytm"]["videoId"] for r in results if r.get("ytm") and r["marca"] in {MARCA_AMBOS, MARCA_MIX}}
    all_ids = {t.get("videoId") for t in tracks if t.get("videoId")}
    solo_ytm = []
    for t in tracks:
        vid = t.get("videoId")
        if vid and vid not in claimed:
            # un mix usado solo como 🎞️ sigue «claimed»
            solo_ytm.append(t)

    # counts
    def nmarca(m):
        return sum(1 for r in results if r["marca"] == m)

    # No bajar automáticamente lo que quedó en «revisar»: se guarda en una lista aparte.
    ids_revisar = {
        r["ytm"]["videoId"] for r in results
        if r.get("ytm") and r["marca"] == MARCA_REVISAR and r["ytm"].get("videoId")
    }
    solo_ytm_descargable = [t for t in solo_ytm if t.get("videoId") not in ids_revisar]
    revisar_pares = [
        {
            "mac_path": r.get("path"),
            "mac_folder": r.get("folder"),
            "mac_artist": r.get("artist"),
            "mac_title": r.get("title"),
            "mac_duration": r.get("duration"),
            "ytm_videoId": (r.get("ytm") or {}).get("videoId"),
            "ytm_artist": (r.get("ytm") or {}).get("artist"),
            "ytm_title": (r.get("ytm") or {}).get("title"),
            "ytm_duration": (r.get("ytm") or {}).get("duration"),
            "reason": r.get("reason"),
            "confidence": r.get("confidence"),
            "title_sim": r.get("title_sim"),
            "duration_signal": r.get("duration_signal"),
        }
        for r in results if r["marca"] == MARCA_REVISAR
    ]
    counts = {
        "mac": len(mac_rows),
        "mac_biblioteca": sum(1 for r in mac_rows if r.get("origen") != "downloads"),
        "ytm_unique": len(all_ids),
        "ambos": nmarca(MARCA_AMBOS) + nmarca(MARCA_MIX),
        "ambos_pista": nmarca(MARCA_AMBOS),
        "de_un_video_mix": nmarca(MARCA_MIX),
        "solo_mac": sum(1 for r in results if r["marca"] == MARCA_SOLO_MAC and r.get("origen") != "downloads"),
        "solo_ytm": len(solo_ytm),
        "solo_ytm_descargable": len(solo_ytm_descargable),
        "revisar": nmarca(MARCA_REVISAR),
        "exacta": sum(1 for r in results if r.get("tipo") == "exacta"),
        "normalizada": sum(1 for r in results if r.get("tipo") == "normalizada"),
        "fuzzy": sum(1 for r in results if r.get("tipo") == "fuzzy"),
        "mix": nmarca(MARCA_MIX),
        "dur_10_40": sum(1 for r in results if r.get("nota_duracion") and r["marca"] == MARCA_AMBOS),
    }
    dur_10_40 = [
        {
            "mac_path": r.get("path"),
            "mac_folder": r.get("folder"),
            "mac_artist": r.get("artist"),
            "mac_title": r.get("title"),
            "mac_duration": r.get("duration"),
            "ytm_videoId": (r.get("ytm") or {}).get("videoId"),
            "ytm_artist": (r.get("ytm") or {}).get("artist"),
            "ytm_title": (r.get("ytm") or {}).get("title"),
            "ytm_duration": (r.get("ytm") or {}).get("duration"),
            "delta": r.get("dur_delta"),
            "nota": r.get("nota_duracion"),
            "reason": r.get("reason"),
        }
        for r in results if r.get("nota_duracion") and r["marca"] == MARCA_AMBOS
    ]
    return {
        "results": results, "counts": counts, "solo_ytm": solo_ytm,
        "solo_ytm_descargable": solo_ytm_descargable,
        "ids_revisar": ids_revisar, "revisar_pares": revisar_pares, "tracks": tracks,
        "dur_10_40": dur_10_40,
    }



def escribir_informe(path, resultado: dict, old: dict | None = None, notas: list[str] | None = None) -> None:
    """Escribe el informe de cruce y diferencias de metadatos (markdown)."""
    from collections import Counter
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Australia/Brisbane")
    now = datetime.now(tz)
    results = resultado["results"]
    c = resultado["counts"]
    lines = []
    lines.append("# Cruce Mac ↔ YouTube Music y diferencias de metadatos")
    lines.append("")
    lines.append(
        f"Generado el {now.strftime('%Y-%m-%d %H:%M')} hora Brisbane (Australia/Brisbane). "
        "Solo lectura: no se modificó el Mac ni YouTube Music."
    )
    lines.append("")
    lines.append(leyenda_marcadores())
    lines.append("")
    lines.append("## Totales (cruce nuevo)")
    lines.append("")
    lines.append(f"- Archivos en el Mac: **{c['mac']}**")
    lines.append(f"- Canciones únicas en YouTube Music (por videoId): **{c['ytm_unique']}**")
    lines.append(f"- {MARCA_AMBOS}: **{c['ambos']}** (pistas 1:1: {c['ambos_pista']}; {MARCA_MIX}: {c['de_un_video_mix']})")
    lines.append(f"- {MARCA_SOLO_MAC}: **{c['solo_mac']}**")
    lines.append(f"- {MARCA_SOLO_YTM}: **{c['solo_ytm']}**")
    lines.append(f"- {MARCA_REVISAR}: **{c['revisar']}** (no se cuentan como Ambos ni como Solo Mac)")
    lines.append(
        f"- Duración 10-40 s (misma canción, anotadas): **{c.get('dur_10_40') or 0}**"
    )
    lines.append(
        f"- Calidad de los 1:1: exacta {c['exacta']}, normalizada {c['normalizada']}, fuzzy {c['fuzzy']}."
    )
    lines.append("")
    if old:
        lines.append("## Comparación con el cruce anterior (mismos datos de hoy)")
        lines.append("")
        lines.append("| | Cruce anterior (`best_match`) | Cruce nuevo |")
        lines.append("|---|---:|---:|")
        lines.append(f"| Mac | {old.get('mac', '—')} | {c['mac']} |")
        lines.append(f"| YTM únicas | {old.get('ytm_unique', '—')} | {c['ytm_unique']} |")
        lines.append(f"| {MARCA_AMBOS} (antes: matched) | {old.get('ambos', old.get('matched', '—'))} | {c['ambos']} |")
        lines.append(f"| {MARCA_MIX} | — (no existía) | {c['de_un_video_mix']} |")
        lines.append(f"| {MARCA_SOLO_MAC} (antes: faltante) | {old.get('solo_mac', old.get('faltante', '—'))} | {c['solo_mac']} |")
        lines.append(f"| {MARCA_REVISAR} (antes: dudosa) | {old.get('revisar', old.get('dudosa', '—'))} | {c['revisar']} |")
        lines.append(f"| {MARCA_SOLO_YTM} | {old.get('solo_ytm', '—')} | {c['solo_ytm']} |")
        lines.append("")
        if old.get("nota"):
            lines.append(old["nota"])
            lines.append("")

    # Mix groups
    mixes = [r for r in results if r["marca"] == MARCA_MIX]
    lines.append(f"## {MARCA_MIX} ({len(mixes)})")
    lines.append("")
    lines.append(
        "Pistas del Mac recortadas de un video o mix. Si existía la pista suelta en YTM "
        "(incluida una subida a Music Library Uploads), se usó esa y cuenta como Ambos 1:1, no aquí. "
        "Si no, se enlazan al video fuente. No se cuentan como Solo Mac ni se emparejan por fuzzy "
        "con el original de catálogo."
    )
    lines.append("")
    by_src = {}
    for r in mixes:
        y = r.get("ytm") or {}
        key = (y.get("videoId") or "?", y.get("title") or "")
        by_src.setdefault(key, []).append(r)
    for (vid, title), rs in sorted(by_src.items(), key=lambda x: (-len(x[1]), x[0][1].casefold())):
        lines.append(f"### {len(rs)} → {title} [`{vid}`]")
        lines.append("")
        for r in sorted(rs, key=lambda x: (x.get("title") or "").casefold()):
            lines.append(f"- {r.get('folder')}/{r.get('file')} — {r.get('artist')} — {r.get('title')}")
        lines.append("")

    # Solo Mac
    solos = [r for r in results if r["marca"] == MARCA_SOLO_MAC]
    lines.append(f"## {MARCA_SOLO_MAC} ({len(solos)})")
    lines.append("")
    if not solos:
        lines.append("Ninguna.")
        lines.append("")
    else:
        for r in sorted(solos, key=lambda x: ((x.get("folder") or ""), (x.get("file") or "").casefold())):
            lines.append(
                f"- ({r.get('folder')}) {r.get('artist')} — {r.get('title')} "
                f"[{r.get('album') or 'sin álbum'}]"
            )
        lines.append("")

    # Revisar
    rev = [r for r in results if r["marca"] == MARCA_REVISAR]
    lines.append(f"## {MARCA_REVISAR} ({len(rev)})")
    lines.append("")
    lines.append("Posible coincidencia, no auto-emparejada (duración distinta, artista débil, etc.).")
    lines.append("")
    for r in sorted(rev, key=lambda x: ((x.get("folder") or ""), (x.get("file") or "").casefold())):
        y = r.get("ytm") or {}
        lines.append(
            f"- ({r.get('folder')}) {r.get('artist')} — {r.get('title')} → "
            f"{y.get('artist')} — {y.get('title')} [{y.get('videoId')}] — {r.get('reason')}"
        )
    if not rev:
        lines.append("Ninguna.")
    lines.append("")

    anchos = [r for r in results if r.get("nota_duracion") and r["marca"] == MARCA_AMBOS]
    lines.append(f"## Duración 10-40 s, misma canción ({len(anchos)})")
    lines.append("")
    lines.append(
        "Pares 🔗 Ambos con el mismo título y artista, sin marca de versión distinta "
        "(live, remix, Tiny Desk, extended, edit, etc.), cuya duración difiere más de 10 s "
        "y hasta 40 s. Cuentan como que ya están en el Mac; se anotan para verlas después."
    )
    lines.append("")
    if not anchos:
        lines.append("Ninguna.")
        lines.append("")
    else:
        for r in sorted(anchos, key=lambda x: (-(x.get("dur_delta") or 0), (x.get("artist") or "").casefold())):
            y = r.get("ytm") or {}
            md, yd = r.get("duration"), y.get("duration")
            delta = r.get("dur_delta")
            lines.append(
                f"- ({r.get('folder')}) {r.get('artist')} — {r.get('title')}: "
                f"Mac {float(md):.0f}s vs YTM {float(yd):.0f}s "
                f"(diferencia {float(delta):.0f}s)"
                + (f" [{y.get('videoId')}]" if y.get("videoId") else "")
            )
        lines.append("")

    # Metadata diffs among Ambos (not mix, not revisar)
    ambos = [r for r in results if r["marca"] == MARCA_AMBOS]
    from collections import defaultdict
    campo = Counter()
    ejemplos = defaultdict(list)
    for r in ambos:
        seen = set()
        for d in r.get("diffs") or []:
            campo[d["campo"]] += 1
            if len(ejemplos[d["campo"]]) < 8 and r.get("path") not in seen:
                ejemplos[d["campo"]].append(r)
                seen.add(r.get("path"))
    lines.append("## Diferencias de metadatos en pares 🔗 Ambos (1:1)")
    lines.append("")
    lines.append(f"De **{len(ambos)}** pares auto-emparejados:")
    lines.append("")
    if not campo:
        lines.append("Ninguna diferencia detectada.")
        lines.append("")
    else:
        lines.append("| Campo | Pares con diferencia |")
        lines.append("|---|---:|")
        for k, n in campo.most_common():
            lines.append(f"| {k} | {n} |")
        lines.append("")
        for k, rs in ejemplos.items():
            lines.append(f"### Ejemplos: {k}")
            lines.append("")
            for r in rs:
                diffs = [d for d in (r.get("diffs") or []) if d["campo"] == k]
                y = r.get("ytm") or {}
                bits = "; ".join(
                    f"Mac: {d.get('mac', '')!s} · YTM: {d.get('ytm', d.get('ytm_regla', ''))!s}"
                    + (f" ({d['nota']})" if d.get("nota") else "")
                    for d in diffs
                )
                lines.append(f"- {r.get('artist')} — {r.get('title')} → {y.get('artist')} — {y.get('title')}: {bits}")
            lines.append("")

    lines.append("## Política propuesta (no aplicada)")
    lines.append("")
    lines.append(
        "- **Género:** ya manda YouTube Music, vía `mapeo_generos.py` (Del Baúl cede; Indies → Indie; "
        "tag Spinetta = Spinettiano; nunca «Alternative»). Cualquier diferencia de género en este "
        "informe es solo para retocar el Mac, no YTM."
    )
    lines.append(
        "- **Título y artista, catálogo oficial (canal Topic/VEVO):** YTM como referencia al "
        "alinear etiquetas del Mac, salvo que la pista del Mac sea claramente otra versión "
        "(LoFi, live, remix) que YTM no tiene como tal."
    )
    lines.append(
        "- **Subidas (canal Music Library Uploads):** el canal no es el artista. Conviene dejar "
        "en el Mac el artista/título reales (p. ej. J. Cole — Lights Please (LoFi Version)) y, "
        "si se edita YTM, no usar «Music Library Uploads» como artista."
    )
    lines.append(
        "- **Álbum:** YTM Data API casi no trae álbum; no se propone borrar el álbum del Mac. "
        "En recortes 🎞️, el álbum del Mac (nombre del mix) es útil y debe conservarse."
    )
    lines.append(
        "- **Carátula:** se comparó presencia (embebiada en el Mac vs miniatura de YTM). "
        "Un hash perceptual a escala queda pendiente (haría falta extraer el arte de cada m4a "
        "y bajar cada miniatura). Propuesta: en catálogo oficial, si la carátula del Mac falta "
        "o es distinta, usar la de YTM; en subidas propias, conservar la del Mac."
    )
    lines.append(
        "- **Recortes de un video/mix:** no retitular la pista del Mac con el nombre del mix "
        "completo; no fusionarlas con el original de catálogo. Si más adelante se suben las "
        "pistas sueltas a YTM, el cruce debe preferir esas subidas (como ya hace con J. Cole LoFi)."
    )
    lines.append(
        "- No se aplica ningún cambio en esta corrida. Descargas, el trabajo de las 11:11 y el "
        "LaunchAgent siguen en pausa."
    )
    lines.append("")
    if notas:
        lines.append("## Notas")
        lines.append("")
        for n in notas:
            lines.append(f"- {n}")
        lines.append("")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
