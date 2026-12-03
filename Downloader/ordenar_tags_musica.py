#!/usr/bin/env python3
"""Ordena las etiquetas de la música del Mac (~/Music/<Género>/): feats, álbumes y duplicados.

Regla de Gianca (29 nov 2026):
- Los feats van en el TÍTULO con el formato que más se repite en la biblioteca: «(feat. A, B & C)».
  Ahí solo van artistas «random», de los que no tiene otra música.
- Si tiene música de ese artista (es artista principal de otra pista o artista del álbum),
  va en ARTISTA, unido con « & » («A & B»), y sale del título.
- «Tener música de X» = X es el primer artista de alguna pista, o artista del álbum de alguna
  pista, o el artista real entre paréntesis de una pista de 🎪 Rolling Sets.
- Artista del álbum: el artista principal (el primero), nunca la lista de feats, así el álbum no
  se parte. «Various Artists» se respeta. Dentro de un mismo álbum gana el artista del álbum que más
  se repite.
- 🎪 Rolling Sets no se toca (su artista es el nombre de la lista por diseño).
- Discos (29 nov 2026, por Jewelcase en el iPhone): un solo año por disco (el del lanzamiento del álbum,
  según YouTube Music si está), ninguna pista con el mismo número (los del álbum original si YTM tiene la
  lista; si no, números nuevos después del último), disco 1/1 y recopilación solo en «Various Artists».
- Una carátula por disco (Gianca, 29 nov 2026): si una pista nueva trae otra carátula, copia la que ya tiene
  el disco (la que más se repite; si empatan, la de la pista más antigua). La vieja va a la Papelera del Mac.
  Nunca toca el audio, el género ni el comment ytm:<id>. No renombra archivos.

Uso (en el Mac):
  ordenar_tags_musica.py                 # dry run: muestra el plan, no escribe nada
  ordenar_tags_musica.py --aplicar       # escribe los tags (solo ©nam, ©ART, aART, ©alb)
  ordenar_tags_musica.py --auditar       # código 1 si queda algo fuera de regla (feats, duplicados seguros,
                                         #   año partido, números de pista repetidos, recopilación mezclada)
  ordenar_tags_musica.py --json plan.json --duplicados dup.json
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



MUSIC = Path.home() / "Music"
POR_BORRAR = "⏳ Por Borrar"  # nombre viejo, solo para ignorarlo si reaparece; nunca se crea
NO_CARPETAS = {"Music", "Audio Music Apps", "Doppler", "GarageBand", "⬇️ Descargas", POR_BORRAR}
ESPECIALES = {"🎪 Rolling Sets"}          # artista = nombre de la lista; el real va entre paréntesis
EXT = {".m4a", ".mp3"}
FEAT = "feat."                           # el formato que más se repite (252 de 271 el 29 nov 2026)
VARIOS = {"variousartists", "variosartistas", "various"}

# Nombres de un solo acto que llevan «,», «&» o « x » adentro: nunca se parten.
PROTEGIDOS = [
    "Tyler, The Creator", "Earth, Wind & Fire", "Bob Marley & The Wailers", "Kool & The Gang",
    "Anderson .Paak & The Free Nationals", "Grover Washington, Jr.", "Of Monsters and Men",
    "Toro y Moi", "Nicolás y los Fumadores", "Palta & the mood", "Parks, Squares and Alleys",
    "Catfish and the Bottlemen", "Sol y Lluvia", "Big Brother & The Holding Company",
    "Heavy D & The Boyz", "Illya Kuryaki & The Valderramas", "Pete Rock & C.L. Smooth",
    "Rae & Christian", "Showbiz & A.G.", "Camo & Krooked", "Edo & Jo", "49th & Main",
    "Silvestre y La Naranja", "Spinetta y las Bandas Eternas", "Spinetta y los Socios del Desierto",
    "Toots and the Maytals", "Musicologo Y Menes", "Method Man & Redman", "Eric B. & Rakim",
    "Daryl Hall & John Oates", "Hall & Oates", "DOMi & JD BECK", "Kembe X", "Years & Years",
    "Simon & Garfunkel", "Crosby, Stills & Nash", "Crosby, Stills, Nash & Young", "Sly & The Family Stone",
    "Echo & The Bunnymen", "Florence + The Machine", "Hootie & The Blowfish", "Marina and the Diamonds",
    "Huey Lewis & The News", "Tom Petty & The Heartbreakers", "Mumford & Sons", "Iron & Wine",
    "Chase & Status", "Nick Cave & The Bad Seeds", "Rod & Lucas", "Black Moon",
    "Lords of the Underground", "Gang Starr", "Run The Jewels", "Peter, Bjorn & John",
    "Kid Cudi & Kanye West = KIDS SEE GHOSTS", "Hijos de las Hojas", "Whilk & Misky",
    "Rivers Prayer & Soaking", "Dizzy Gillespie, Sonny Rollins & Sonny Stitt",
]
# Créditos entre «(con …)» que no son artistas: se dejan tal cual.
NO_ARTISTAS = {"selloalerce"}
# Variantes del mismo acto que se escriben igual (forma canónica).
ALIAS = {"toro&moi": "Toro y Moi", "sol&lluvia": "Sol y Lluvia", "nicolas&losfumadores": "Nicolás y los Fumadores",
         "darylhall,johnoates": "Daryl Hall & John Oates", "ericb.,rakim": "Eric B. & Rakim"}


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().replace("&", "and")
    return "".join(c for c in s if c.isalnum() or c == "$")


_PROT = sorted(PROTEGIDOS, key=len, reverse=True)
_SEP = re.compile(r"\s*,\s*|\s+&\s+|(?<=\w\w)\s+[xX]\s+(?=[^\s&,])|\s+(?:feat\.?|ft\.?|featuring)\s+|\s+/\s+|\s+\+\s+|\s*\|\s*", re.I)


def _proteger(s: str) -> tuple[str, list[str]]:
    guard: list[str] = []
    for name in _PROT:
        pat = re.compile(r"(?<!\w)" + re.escape(name).replace(r"\ ", r"\s+") + r"(?!\w)", re.I)
        def rep(m):
            guard.append(m.group(0))
            return f"\x00{len(guard)-1}\x00"
        s = pat.sub(rep, s)
    return s, guard


def partir_artistas(s: str) -> list[str]:
    s = re.sub(r"\s+", " ", nfc(s).strip())
    if not s:
        return []
    k = re.sub(r"\s+", "", s.casefold().replace(" y ", "&").replace(" and ", "&"))
    for a, canon in ALIAS.items():
        if norm(a) == norm(k):
            return [canon]
    p, guard = _proteger(s)
    out = []
    for part in _SEP.split(p):
        part = re.sub(r"\x00(\d+)\x00", lambda m: guard[int(m.group(1))], part).strip()
        if part:
            out.append(part)
    return out


def partir_feat(s: str) -> list[str]:
    """Lista dentro de «(feat. A, B & C)»; « y » solo cuenta como separador final tras una coma."""
    s = nfc(s).strip()
    p, guard = _proteger(s)
    if "," in p:
        p = re.sub(r"\s+y\s+(?=[^,]*$)", " & ", p)
    out = []
    for part in re.split(r"\s*,\s*|\s+&\s+", p):
        part = re.sub(r"\x00(\d+)\x00", lambda m: guard[int(m.group(1))], part).strip()
        if part:
            out.append(part)
    return out


def grupos_titulo(t: str) -> list[tuple[str, str]]:
    """Divide el título en tramos ('txt', texto) y ('par', '(…)' o '[…]') de primer nivel."""
    out, buf, depth, start = [], "", 0, 0
    i = 0
    while i < len(t):
        c = t[i]
        if depth == 0 and c in "([":
            if buf:
                out.append(("txt", buf)); buf = ""
            depth, start = 1, i
        elif depth > 0:
            if c in "([":
                depth += 1
            elif c in ")]":
                depth -= 1
                if depth == 0:
                    out.append(("par", t[start:i + 1]))
        else:
            buf += c
        i += 1
    if depth > 0:
        buf += t[start:]
    if buf:
        out.append(("txt", buf))
    return out


_FEAT_GRUPO = re.compile(r"^[\(\[]\s*(?:feat\.?|ft\.?|featuring|with|con|w/)\s+(.+?)\s*[\)\]]$", re.I)
_FEAT_SUELTO = re.compile(r"\s+(?:feat\.|ft\.|featuring)\s+(.+)$", re.I)


def separar_titulo(t: str) -> tuple[list[tuple[str, str]], list[str], int]:
    """(tramos sin los grupos de feat, nombres de feat, posición del primer feat o -1)."""
    gs, feats, pos, rest = grupos_titulo(nfc(t)), [], -1, []
    for kind, txt in gs:
        m = _FEAT_GRUPO.match(txt) if kind == "par" else None
        if m and norm(m.group(1)) not in NO_ARTISTAS and not m.group(1).endswith("..."):
            if pos < 0:
                pos = len(rest)
            feats += partir_feat(m.group(1))
            continue
        if kind == "txt" and not rest:
            m2 = _FEAT_SUELTO.search(txt)
            if m2:
                feats += partir_feat(m2.group(1))
                txt = txt[:m2.start()]
                pos = 1
        rest.append((kind, txt))
    return rest, feats, pos


def armar_titulo(rest: list[tuple[str, str]], randoms: list[str], pos: int) -> str:
    partes = [t for _, t in rest]
    if randoms:
        g = f"({FEAT} " + (randoms[0] if len(randoms) == 1 else ", ".join(randoms[:-1]) + " & " + randoms[-1]) + ")"
        if pos < 0 or pos > len(partes):
            partes.append(g)
        else:
            partes.insert(pos, g)
    s = " ".join(p.strip() for p in partes if p.strip())
    return re.sub(r"\s+", " ", s).strip()


def _dedupe(names: list[str]) -> list[str]:
    seen, out = set(), []
    for n in names:
        k = norm(n)
        if k and k not in seen:
            seen.add(k); out.append(n)
    return out


# ---------------------------------------------------------------- tags
def _mp4():
    try:
        from mutagen.mp4 import MP4
        return MP4
    except ImportError:
        for root in Path("/opt/homebrew/Cellar/yt-dlp").glob("*/libexec/lib/python*/site-packages"):
            if str(root) not in sys.path:
                sys.path.append(str(root))
        from mutagen.mp4 import MP4
        return MP4


def leer(path: Path) -> dict:
    MP4 = _mp4()
    import mutagen
    f = mutagen.File(str(path))
    r = {"path": str(path), "folder": path.relative_to(MUSIC).parts[0], "dur": round(f.info.length, 2),
         "br": int(getattr(f.info, "bitrate", 0) or 0)}
    t = f.tags or {}
    if isinstance(f, MP4):
        def g(k):
            v = t.get(k)
            return str(v[0]) if isinstance(v, list) and v else ""
        r.update(kind="mp4", title=g("\xa9nam"), artist=g("\xa9ART"), aa=g("aART"), album=g("\xa9alb"),
                 date=g("\xa9day"), comment=g("\xa9cmt"), cover=len(t.get("covr", []) or []),
                 covh=(hashlib.md5(bytes(t["covr"][0])).hexdigest()[:12] if t.get("covr") else ""),
                 trkn=list((t.get("trkn") or [(0, 0)])[0]),
                 disk=list((t.get("disk") or [(0, 0)])[0]), cpil=bool(t.get("cpil")))
    else:
        def g(k):
            v = t.get(k) if t else None
            return str(v.text[0]) if v and getattr(v, "text", None) else ""
        com = " ".join(str(c.text[0]) for c in t.getall("COMM")) if t else ""
        def par(v):
            a, _, b = (v or "").partition("/")
            return [int(a) if a.isdigit() else 0, int(b) if b.isdigit() else 0]
        r.update(kind="id3", title=g("TIT2"), artist=g("TPE1"), aa=g("TPE2"), album=g("TALB"), date=g("TDRC"),
                 comment=com, cover=len(t.getall("APIC")) if t else 0, trkn=par(g("TRCK")), disk=par(g("TPOS")),
                 cpil=g("TCMP") == "1")
    return r


def escanear(music: Path = MUSIC) -> list[dict]:
    out = []
    for d in sorted(music.iterdir()):
        if not d.is_dir() or d.name in NO_CARPETAS or d.name.startswith("."):
            continue
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() in EXT and not p.name.startswith("."):
                try:
                    out.append(leer(p))
                except Exception as e:  # noqa: BLE001
                    out.append({"path": str(p), "folder": d.name, "err": str(e)[:200]})
    return out


def escribir(path: str, cambios: dict) -> None:
    """Escribe título, artista, artista del álbum, álbum, año, n.º de pista/disco y la marca de recopilación.
    Nunca la carátula."""
    import mutagen
    MP4 = _mp4()
    f = mutagen.File(path)
    if isinstance(f, MP4):
        keys = {"title": "\xa9nam", "artist": "\xa9ART", "aa": "aART", "album": "\xa9alb", "date": "\xa9day"}
        for k, v in cambios.items():
            if k in keys:
                f.tags[keys[k]] = [v]
            elif k in ("trkn", "disk"):
                f.tags[k] = [tuple(v)]
            elif k == "cpil":
                f.tags["cpil"] = bool(v)
        f.save()
    else:
        from mutagen.id3 import TIT2, TPE1, TPE2, TALB, TDRC, TRCK, TPOS, TCMP
        cls = {"title": TIT2, "artist": TPE1, "aa": TPE2, "album": TALB, "date": TDRC}
        for k, v in cambios.items():
            if k in cls:
                f.tags.setall(cls[k].__name__, [cls[k](encoding=3, text=[v])])
            elif k in ("trkn", "disk"):
                c = TRCK if k == "trkn" else TPOS
                f.tags.setall(c.__name__, [c(encoding=3, text=[f"{v[0]}/{v[1]}" if v[1] else str(v[0])])])
            elif k == "cpil":
                f.tags.setall("TCMP", [TCMP(encoding=3, text=["1" if v else "0"])])
        f.save()


# ---------------------------------------------------------------- plan
_RS = re.compile(r"\(([^()]+)\)\s*$")


def conocidos(recs: list[dict]) -> tuple[set[str], dict[str, str]]:
    """Artistas de los que Gianca tiene música, y su forma canónica (la que más se repite)."""
    formas: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    known: set[str] = set()
    for r in recs:
        if "err" in r:
            continue
        if r["folder"] in ESPECIALES:
            m = _RS.search(r.get("title") or "")
            if m:
                for n in partir_artistas(m.group(1))[:1]:
                    known.add(norm(n)); formas[norm(n)][nfc(n)] += 1
            continue
        arts = partir_artistas(r.get("artist") or "")
        for n in arts:
            formas[norm(n)][nfc(n)] += 1
        if arts:
            known.add(norm(arts[0]))
        aa = partir_artistas(r.get("aa") or "")
        if aa and norm(aa[0]) not in VARIOS:
            known.add(norm(aa[0])); formas[norm(aa[0])][nfc(aa[0])] += 1
        for n in separar_titulo(r.get("title") or "")[1]:
            formas[norm(n)][nfc(n)] += 1

    def tildes(x: str) -> int:
        d = unicodedata.normalize("NFD", x)   # solo tildes sobre letras latinas (no kana ni otros)
        return sum(1 for i, ch in enumerate(d) if unicodedata.combining(ch) and i and d[i - 1].isascii())

    def elegir(c: collections.Counter) -> str:
        # Gana la forma con tildes (Páez, Víctor, García); entre iguales, la que más se repite.
        return sorted(c.items(), key=lambda kv: (-tildes(kv[0]), -kv[1], -sum(ch.isupper() for ch in kv[0])))[0][0]
    canon = {k: elegir(c) for k, c in formas.items()}
    return known, canon


def regla_feats(artist: str, title: str, known: set[str], canon: dict[str, str]) -> tuple[str, str, str]:
    """Devuelve (artista, título, nota). nota != '' si la pista se deja para revisar a mano."""
    arts = partir_artistas(artist)
    if not arts:
        return nfc(artist), nfc(title), ""
    if any(re.search(r"[\(\)\[\]]", a) for a in arts):
        return nfc(artist), nfc(title), "artista con paréntesis o corchetes"
    rest, tfeats, pos = separar_titulo(title)
    # «(con Curren$y y Harry Fraud)»: « y » separa si alguno de los dos es un artista conocido.
    tf2 = []
    for n in tfeats:
        partes = re.split(r"\s+y\s+", n)
        if len(partes) > 1 and norm(n) not in known and any(norm(p) in known for p in partes):
            tf2 += [p.strip() for p in partes if p.strip()]
        else:
            tf2.append(n)
    tfeats = tf2
    lead, otros = arts[0], _dedupe([a for a in arts[1:] + tfeats if norm(a) != norm(arts[0])])
    c = lambda n: canon.get(norm(n), nfc(n))  # noqa: E731
    en_artista = [c(n) for n in otros if norm(n) in known]
    randoms = [nfc(n) for n in otros if norm(n) not in known]
    new_artist = " & ".join([c(lead)] + en_artista)
    new_title = armar_titulo(rest, randoms, pos)
    if not new_title:
        return nfc(artist), nfc(title), "título vacío"
    return new_artist, new_title, ""


def aa_principal(aa: str, lead: str, canon: dict[str, str]) -> str:
    partes = partir_artistas(aa)
    if not partes:
        return canon.get(norm(lead), lead)
    if norm(partes[0]) in VARIOS:
        return "Various Artists"
    a = partes[0]
    # artista del álbum cortado por un error viejo («Toro» por «Toro y Moi», «Of Monsters»…)
    if norm(lead).startswith(norm(a)) and norm(lead) != norm(a) and lead.casefold().startswith(a.casefold() + " "):
        a = lead
    return canon.get(norm(a), nfc(a))


def planear(recs: list[dict]) -> tuple[list[dict], list[dict]]:
    known, canon = conocidos(recs)
    plan, revisar = [], []
    nuevos = {}
    for r in recs:
        if "err" in r or r["folder"] in ESPECIALES:
            continue
        a, t, nota = regla_feats(r.get("artist") or "", r.get("title") or "", known, canon)
        if nota:
            revisar.append({"path": r["path"], "motivo": nota, "artist": r.get("artist"), "title": r.get("title")})
        lead = partir_artistas(a)[0] if partir_artistas(a) else a
        aa = nfc(r.get("aa") or "") if nota else aa_principal(r.get("aa") or "", lead, canon)
        nuevos[r["path"]] = {"title": t, "artist": a, "aa": aa, "album": nfc(r.get("album") or "")}
    # Unificar álbumes: mismo nombre de álbum (sin mayúsculas/tildes) → un solo artista del álbum
    # y una sola forma del nombre, cuando son el mismo disco.
    grupos = collections.defaultdict(list)
    for r in recs:
        if r["path"] in nuevos and (r.get("album") or "").strip():
            grupos[norm(r["album"])].append(r)
    for k, rs in grupos.items():
        if not k or len(rs) < 2:
            continue
        por_aa = collections.defaultdict(list)
        for r in rs:
            por_aa[norm(nuevos[r["path"]]["aa"])].append(r)
        if len(por_aa) > 1:
            orden = sorted(por_aa.items(), key=lambda kv: -len(kv[1]))
            main_k, main = orden[0]
            main_aa = collections.Counter(nuevos[r["path"]]["aa"] for r in main).most_common(1)[0][0]
            main_names = {norm(n) for r in main for n in partir_artistas(nuevos[r["path"]]["artist"]) + [nuevos[r["path"]]["aa"]]}
            main_years = {str(r.get("date") or "")[:4] for r in main}
            for kk, sub in orden[1:]:
                sub_names = {norm(n) for r in sub for n in partir_artistas(nuevos[r["path"]]["artist"]) + [nuevos[r["path"]]["aa"]]}
                sub_years = {str(r.get("date") or "")[:4] for r in sub}
                solapan = bool(main_names & sub_names - VARIOS) and norm(main_aa) not in VARIOS and kk not in VARIOS
                mismo_disco = (len(main) >= 2 and len(main) > len(sub) and len(main_years) == 1
                               and main_years == sub_years and "" not in main_years
                               and norm(main_aa) not in VARIOS and kk not in VARIOS)
                if solapan or mismo_disco:
                    for r in sub:
                        nuevos[r["path"]]["aa"] = main_aa
        # misma forma del nombre del álbum dentro de cada artista del álbum
        por_aa2 = collections.defaultdict(list)
        for r in rs:
            por_aa2[norm(nuevos[r["path"]]["aa"])].append(r)
        for sub in por_aa2.values():
            nombre = collections.Counter(nuevos[r["path"]]["album"] for r in sub).most_common(1)[0][0]
            for r in sub:
                nuevos[r["path"]]["album"] = nombre
    for r in recs:
        n = nuevos.get(r["path"])
        if not n:
            continue
        cambios = {k: v for k, v in n.items() if v != (r.get(k) or "")}
        if cambios:
            plan.append({"path": r["path"], "antes": {k: r.get(k) or "" for k in cambios}, "despues": cambios})
    return plan, revisar


# ---------------------------------------------------------------- año, n.º de pista y recopilación
# Jewelcase y Apple Music en el iPhone parten un disco si sus pistas tienen años distintos, y se ven
# mal si dos pistas comparten número. Regla (Gianca, 29 nov 2026): un solo año por disco (el del
# lanzamiento del álbum), números de pista sin repetir (ojalá los del álbum original) y la marca de
# recopilación solo en los discos de «Various Artists».
NEO = _dd()
CACHE_ANIO = NEO / "caches/anio_original_cache.json"
CACHE_ALBUM = NEO / "caches/album_tracklist_cache.json"
ANIO_FIJO = {"exodus30thanniversaryedition": "2007", "movingpictures": "1981"}   # revisados a mano
_AA_ANIO = str(__import__("datetime").date.today().year)


def _json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _vid(r: dict) -> str:
    m = re.search(r"ytm:([A-Za-z0-9_-]{11})", r.get("comment") or "")
    return m.group(1) if m else ""


def _tracklist(album_id: str, cache: dict, red: bool) -> dict | None:
    """Lista oficial del álbum en YouTube Music (pública, sin cuenta), guardada en caché."""
    if album_id in cache:
        return cache[album_id]
    if not red:
        return None
    try:
        try:
            from ytmusicapi import YTMusic
            a = YTMusic().get_album(album_id)
        except ImportError:   # el python del sistema no trae ytmusicapi: se pide al de Homebrew
            code = ("import json,sys;from ytmusicapi import YTMusic;"
                    "print(json.dumps(YTMusic().get_album(sys.argv[1])))")
            r = subprocess.run(["/opt/homebrew/bin/python3", "-c", code, album_id],
                               capture_output=True, text=True, timeout=60)
            a = json.loads(r.stdout)
        info = {"title": a.get("title"), "year": str(a.get("year") or ""), "trackCount": a.get("trackCount"),
                "tracks": [[t.get("trackNumber") or i + 1, t.get("title") or "", t.get("videoId") or ""]
                           for i, t in enumerate(a.get("tracks") or [])]}
    except Exception:  # noqa: BLE001
        info = None
    cache[album_id] = info
    return info


def _core(title: str) -> str:
    rest, _f, _p = separar_titulo(title or "")
    return norm(" ".join(t for k, t in rest if k == "txt"))


def grupos_album(recs: list[dict]) -> dict:
    g = collections.defaultdict(list)
    for r in recs:
        if "err" in r or r["folder"] in ESPECIALES or not (r.get("album") or "").strip():
            continue
        g[(norm(r["album"]), norm(r.get("aa") or ""))].append(r)
    return g


def planear_meta(recs: list[dict], red: bool = True) -> tuple[list[dict], dict]:
    """Plan de año / pista / disco / recopilación. Devuelve (plan, contadores)."""
    anios = _json(CACHE_ANIO)
    tl_cache = _json(CACHE_ALBUM)
    alias = _json(NEO / "alias_videoid.json")
    cambios: dict[str, dict] = collections.defaultdict(dict)
    cont = collections.Counter()
    for (kalb, kaa), rs in grupos_album(recs).items():
        es_va = kaa in VARIOS
        for r in rs:                                      # recopilación = solo Various Artists
            if bool(r.get("cpil")) != es_va:
                cambios[r["path"]]["cpil"] = es_va
                cont["cpil"] += 1
        if len(rs) < 2:
            # Single suelto / disco de una sola pista: si no tiene número, queda 1/1.
            for r in rs:
                tr = list(r.get("trkn") or [0, 0])
                if not tr[0]:
                    cambios[r["path"]]["trkn"] = [1, 1]
            continue
        # álbum oficial en YTM (por los videoId de sus pistas)
        ids = collections.Counter()
        cand_anio = []
        for r in rs:
            c = anios.get("ytm:" + _vid(r)) or {}
            if c.get("albumId") and norm(c.get("album") or "") == kalb:
                ids[c["albumId"]] += 1
                if c.get("year"):
                    cand_anio.append(str(c["year"])[:4])
        # --- año
        yrs = [str(r.get("date") or "")[:4] for r in rs if str(r.get("date") or "")[:4].isdigit()]
        if kalb in ANIO_FIJO:
            y = ANIO_FIJO[kalb]
        elif cand_anio:
            cnt = collections.Counter(cand_anio)
            y = max(v for v, n in cnt.items() if n == max(cnt.values()))
        elif yrs:
            pool = [v for v in yrs if v < _AA_ANIO] or yrs   # el año actual suele ser la fecha de descarga
            m = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", rs[0]["album"])
            if es_va:
                y = m.group(1) if m else max(pool)
            else:
                cnt = collections.Counter(pool)
                y = max(v for v, n in cnt.items() if n == max(cnt.values()))
        else:
            y = ""
        if y and (len(set(yrs)) > 1 or len(yrs) < len(rs)):   # solo si el disco está partido o sin año
            if any(str(r.get("date") or "")[:4] != y for r in rs):
                cont["albumes_anio"] += 1
            for r in rs:
                if str(r.get("date") or "")[:4] != y:
                    cambios[r["path"]]["date"] = y
        # --- disco: si todas dicen disco 1 de 1 o nada, queda 1/1 para todas
        discos = {tuple(r.get("disk") or [0, 0]) for r in rs}
        multi = any(d[0] > 1 for d in discos)
        if not multi:
            for r in rs:
                if tuple(r.get("disk") or [0, 0]) != (1, 1):
                    cambios[r["path"]]["disk"] = [1, 1]
        # --- números de pista (por disco)
        porno = collections.defaultdict(list)
        for r in rs:
            d = (r.get("disk") or [0, 0])[0] if multi else 1
            porno[d].append(r)
        for d, sub in porno.items():
            nums = [(r.get("trkn") or [0, 0])[0] for r in sub]
            choque = len(set(nums)) < len(nums) or 0 in nums
            tot_actual = {(r.get("trkn") or [0, 0])[1] for r in sub}
            if not choque and len(tot_actual) == 1 and next(iter(tot_actual)) >= max(nums):
                continue
            nuevo: dict[str, int] = {}
            tot = 0
            if choque:
                cont["albumes_pista"] += 1
                tl = _tracklist(ids.most_common(1)[0][0], tl_cache, red) if (ids and not multi) else None
                if tl and tl.get("tracks"):
                    tot = int(tl.get("trackCount") or len(tl["tracks"]))
                    por_id = {v: n for n, _t, v in tl["tracks"] if v}
                    por_tit = {}
                    for n, t, _v in tl["tracks"]:
                        por_tit.setdefault(_core(t), n)
                    usados = set()
                    for r in sorted(sub, key=lambda r: r["path"]):
                        v = _vid(r)
                        n = por_id.get(v) or por_id.get(alias.get(v, "")) or por_tit.get(_core(r.get("title") or ""))
                        if n and n not in usados:
                            nuevo[r["path"]] = n
                            usados.add(n)
                            cont["pista_original"] += 1
                else:
                    vistos = set()
                    for r in sorted(sub, key=lambda r: ((r.get("trkn") or [0, 0])[0] or 999, r["path"])):
                        n = (r.get("trkn") or [0, 0])[0]
                        if n and n not in vistos:
                            nuevo[r["path"]] = n
                            vistos.add(n)
                            cont["pista_conservada"] += 1
                sig = max([tot, *nuevo.values()] or [0]) + 1
                for r in sorted(sub, key=lambda r: ((r.get("trkn") or [0, 0])[0] or 999, r.get("title") or "")):
                    if r["path"] not in nuevo:
                        nuevo[r["path"]] = sig
                        sig += 1
                        cont["pista_asignada"] += 1
            else:
                nuevo = {r["path"]: (r.get("trkn") or [0, 0])[0] for r in sub}
            tot = max([tot, *nuevo.values()])
            for r in sub:
                nt = [nuevo[r["path"]], tot]
                if list(r.get("trkn") or [0, 0]) != nt:
                    cambios[r["path"]]["trkn"] = nt
    try:
        CACHE_ALBUM.write_text(json.dumps(tl_cache, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass
    by = {r["path"]: r for r in recs}
    plan = [{"path": p, "antes": {k: by[p].get(k) for k in ch}, "despues": ch} for p, ch in cambios.items()]
    return plan, cont


def problemas_jewelcase(recs: list[dict]) -> dict:
    """Lo que parte o desordena un disco en Jewelcase / Apple Music del iPhone."""
    out = collections.Counter()
    for (_kalb, kaa), rs in grupos_album(recs).items():
        if len(rs) < 2:
            continue
        if len({str(r.get("date") or "")[:4] for r in rs}) > 1:
            out["anio_partido"] += 1
        if len({bool(r.get("cpil")) for r in rs}) > 1:
            out["recopilacion_mixta"] += 1
        multi = any((r.get("disk") or [0, 0])[0] > 1 for r in rs)
        pares = [((r.get("disk") or [0, 0])[0] if multi else 1, (r.get("trkn") or [0, 0])[0]) for r in rs]
        if len(set(pares)) < len(pares) or any(n == 0 for _d, n in pares):
            out["pistas_repetidas"] += 1
        if len({r.get("covh") for r in rs if r.get("kind") == "mp4"}) > 1:
            out["caratula_mezclada"] += 1
    return out


def planear_caratulas(recs: list[dict]) -> list[tuple[str, str]]:
    """Una carátula por disco (Gianca, 29 nov 2026): si un disco quedó con carátulas distintas
    (p. ej. una pista nueva trae la miniatura de su single), las pistas que no coinciden copian la
    carátula que ya tiene el disco: la que más se repite y, si empatan, la de la pista más antigua.
    Devuelve (pista, pista de referencia). Solo m4a."""
    plan = []
    for _k, rs in grupos_album(recs).items():
        rs = [r for r in rs if r.get("kind") == "mp4" and r.get("covh")]
        if len({r["covh"] for r in rs}) < 2:
            continue
        cnt = collections.Counter(r["covh"] for r in rs)
        edad = {h: min(os.stat(r["path"]).st_mtime for r in rs if r["covh"] == h) for h in cnt}
        top = sorted(cnt, key=lambda h: (-cnt[h], edad[h]))[0]
        ref = next(r["path"] for r in rs if r["covh"] == top)
        plan += [(r["path"], ref) for r in rs if r["covh"] != top]
    return plan


def escribir_caratula(path: str, ref: str, guardar: Path | None = None) -> None:
    """Copia la carátula de `ref` a `path`. La vieja va a la Papelera del Mac (nunca rm)."""
    import tempfile
    import confirmar_borrados as cb
    MP4 = _mp4()
    from mutagen.mp4 import MP4Cover
    src = (MP4(ref).tags or {})["covr"][0]
    m = MP4(path)
    vieja = (m.tags or {}).get("covr") or []
    if vieja:
        ext = "png" if vieja[0].imageformat == MP4Cover.FORMAT_PNG else "jpg"
        tmpdir = Path(tempfile.mkdtemp(prefix="caratula-vieja-"))
        tmp = tmpdir / f"{Path(path).stem[:80]}.{hashlib.md5(bytes(vieja[0])).hexdigest()[:10]}.{ext}"
        tmp.write_bytes(bytes(vieja[0]))
        cb.a_la_papelera(tmp)
        try:
            tmpdir.rmdir()
        except OSError:
            pass
    st = os.stat(path)
    m.tags["covr"] = [MP4Cover(bytes(src), imageformat=src.imageformat)]
    m.save()
    os.utime(path, (st.st_atime, st.st_mtime))


# ---------------------------------------------------------------- duplicados
_VERSION = re.compile(r"\b(live|en vivo|vivo|remix|mix|edit|tiny desk|session|sesi[oó]n|acoustic|ac[uú]stic|demo|"
                      r"instrumental|lo-?fi|slowed|sped|reverb|version|versi[oó]n|remaster\w*|extended|bonus|"
                      r"unplugged|cover|rework|vip|dub|radio|19\d\d|20\d\d)\b", re.I)


def clave_tema(artist: str, title: str) -> tuple[str, str]:
    rest, _f, _p = separar_titulo(title)
    core = " ".join(t for k, t in rest if k == "txt")
    quals = sorted(norm(t) for k, t in rest if k == "par")
    lead = partir_artistas(artist)[:1]
    return (norm(lead[0]) if lead else "") + "|" + norm(core), "|".join(quals)


_RECOP = re.compile(r"best of|greatest hits|grandes [eé]xitos|collection|compilation|antolog", re.I)


def duplicados(recs: list[dict], plan: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """(seguros, dudosos), mirando las etiquetas ya ordenadas por el plan.

    Seguro = mismo artista principal, mismo título y mismos calificadores entre paréntesis, duración ±3 s
    y en la misma carpeta de género (o el mismo ytm:<id> dos veces). El mejor se queda: con ytm:<id>,
    con carátula, más bitrate, m4a.
    Dudoso = mismo tema pero en otra carpeta de género, con calificadores distintos (vivo, remix,
    instrumental…) o con más de 3 s de diferencia: se lista y no se toca. Los grupos ya revisados a mano
    en versiones_verificadas.json no se vuelven a listar.
    """
    despues = {p["path"]: p["despues"] for p in (plan or [])}
    by = collections.defaultdict(list)
    for r in recs:
        if "err" in r or r["folder"] in ESPECIALES:
            continue
        n = despues.get(r["path"], {})
        art, tit = n.get("artist", r.get("artist") or ""), n.get("title", r.get("title") or "")
        k, q = clave_tema(art, tit)
        if k.split("|")[1]:
            by[k].append(dict(r, _q=q))
    seguros, dudosos = [], []

    def score(g):
        tr = g.get("trkn") or [0, 0]
        total = tr[1] if isinstance(tr, list) and len(tr) > 1 else 0
        return (1 if "ytm:" in (g.get("comment") or "") else 0, 1 if g.get("cover") else 0,
                0 if _RECOP.search(g.get("album") or "") else 1,   # el disco original antes que un «Best Of»
                1 if total else 0, g.get("br") or 0, 1 if g["path"].endswith(".m4a") else 0)

    def item(grupo, motivo=""):
        mejor = max(grupo, key=score)
        it = {"queda": mejor["path"], "sobran": [g["path"] for g in grupo if g is not mejor],
              "detalle": [{"path": g["path"], "dur": g.get("dur"), "br": g.get("br"), "cover": g.get("cover"),
                           "id": (g.get("comment") or "")[:20]} for g in grupo]}
        if motivo:
            it["motivo"] = motivo
        return it

    for rs in by.values():
        if len(rs) < 2:
            continue
        rs = sorted(rs, key=lambda r: (r.get("dur") or 0))
        usados = set()
        for i, a in enumerate(rs):
            if a["path"] in usados:
                continue
            grupo = [a] + [b for b in rs[i + 1:] if b["path"] not in usados
                           and abs((b.get("dur") or 0) - (a.get("dur") or 0)) <= 3]
            if len(grupo) < 2:
                continue
            usados.update(g["path"] for g in grupo)
            quals = {g["_q"] for g in grupo}
            carpetas = {g["folder"] for g in grupo}
            if len(quals) == 1 and len(carpetas) == 1:
                seguros.append(item(grupo))
            elif len(quals) > 1:
                dudosos.append(item(grupo, "versiones distintas: " + " / ".join(q or "(sin calificador)" for q in sorted(quals))))
            else:
                dudosos.append(item(grupo, "en carpetas de género distintas: " + ", ".join(sorted(carpetas))))
        resto = [r for r in rs if r["path"] not in usados]
        if len(resto) >= 2 and len({r["_q"] for r in resto}) == 1 and len({r["folder"] for r in resto}) == 1:
            dudosos.append(item(resto, "mismo tema con otra duración (> 3 s): ¿otra versión?"))
    # El mismo ytm:<id> en dos archivos (aunque las etiquetas digan otra cosa).
    ya = {p for it in seguros + dudosos for p in [it["queda"], *it["sobran"]]}
    por_id = collections.defaultdict(list)
    for r in recs:
        if "err" in r or r["folder"] in ESPECIALES:
            continue
        m = re.search(r"ytm:([A-Za-z0-9_-]{11})", r.get("comment") or "")
        if m:
            por_id[m.group(1)].append(r)
    for vid, rs in por_id.items():
        if len(rs) > 1 and not all(r["path"] in ya for r in rs):
            carpetas = {r["folder"] for r in rs}
            if len(carpetas) == 1:
                seguros.append(item(rs))
            else:
                dudosos.append(item(rs, f"mismo ytm:{vid} en carpetas de género distintas: " + ", ".join(sorted(carpetas))))
    ver = verificados()
    if ver:
        def ids_de(it):
            return {re.sub(r"^ytm:", "", d.get("id") or "") for d in it["detalle"]}
        dudosos = [it for it in dudosos if not any(ids_de(it) <= g and "" not in ids_de(it) for g in ver)]
    return seguros, dudosos


VERIFICADOS = _dd() / "versiones_verificadas.json"


def verificados() -> list[set[str]]:
    """Grupos de ytm:<id> ya revisados a mano (duración, huella de audio, YTM): son versiones distintas
    a propósito (instrumental, remix, edit, en vivo…), así que no se vuelven a listar como dudosos."""
    try:
        data = json.loads(VERIFICADOS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    return [set(g.get("ids") or []) for g in data.get("grupos", []) if len(g.get("ids") or []) > 1]


def mover_duplicados(seguros: list[dict], music: Path, fecha: str) -> list[str]:
    """Mueve lo que sobra a la Papelera del Mac (nunca rm), anota el alias
    ytm:<id sobrante> → ytm:<id que queda> en alias_videoid.json y saca esas pistas de Music.app."""
    import confirmar_borrados as cb
    log, hechos = [], []
    alias_path = _dd() / "alias_videoid.json"
    alias = json.loads(alias_path.read_text()) if alias_path.is_file() else {}
    for it in seguros:
        keep_id = re.sub(r"^ytm:", "", next((d["id"] for d in it["detalle"] if d["path"] == it["queda"]), ""))
        for p in it["sobran"]:
            src = Path(p)
            rel = src.relative_to(music)
            old_id = re.sub(r"^ytm:", "", next((d["id"] for d in it["detalle"] if d["path"] == p), ""))
            try:
                sacar_de_music([str(src)])
            except Exception:  # noqa: BLE001
                pass
            msg = cb.a_la_papelera(src)
            if msg.startswith("Papelera falló"):
                log.append(f"⚠️ no pude mandar a la Papelera {rel}: {msg}")
                continue
            hechos.append(str(src))
            if old_id and keep_id and old_id != keep_id:
                alias[old_id] = keep_id
            log.append(f"📦 {rel} → Papelera (queda {Path(it['queda']).relative_to(music)})")
    if hechos:
        alias_path.write_text(json.dumps(dict(sorted(alias.items())), ensure_ascii=False, indent=2) + "\n")
    return log


# ---------------------------------------------------------------- Music.app
def refrescar_music(paths: list[str]) -> str:
    """Pide a Music.app que relea las etiquetas de esos archivos (si está abierta). Nunca la abre."""
    if not paths:
        return "nada que refrescar"
    try:
        r = subprocess.run(["osascript", "-e", 'application "Music" is running'], capture_output=True, text=True, timeout=10)
        if r.stdout.strip() != "true":
            return "Music.app cerrada: relee las etiquetas sola al reproducir"
    except Exception as e:  # noqa: BLE001
        return f"no pude consultar Music.app: {e}"
    js = r"""
function run(argv){
  const want = new Set(JSON.parse(argv[0]));
  const M = Application('Music');
  const lib = M.libraryPlaylists[0];
  const tr = lib.fileTracks;
  const locs = tr.location();
  let n = 0, miss = 0;
  for (let i = 0; i < locs.length; i++){
    const p = locs[i] ? locs[i].toString().normalize('NFC') : '';
    if (want.has(p)) { try { tr[i].refresh(); n++; } catch(e) { miss++; } }
  }
  return n + ' refrescadas, ' + miss + ' con error';
}"""
    try:
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", js, json.dumps([nfc(p) for p in paths])],
                           capture_output=True, text=True, timeout=900)
        return (r.stdout or r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return f"refresco de Music.app falló: {e}"


def sacar_de_music(paths: list[str]) -> str:
    """Saca de la biblioteca de Music.app las pistas de esos archivos (el archivo no se borra)."""
    try:
        r = subprocess.run(["osascript", "-e", 'application "Music" is running'], capture_output=True, text=True, timeout=10)
        if r.stdout.strip() != "true":
            return "Music.app cerrada: sacar a mano después"
    except Exception as e:  # noqa: BLE001
        return f"no pude consultar Music.app: {e}"
    js = r"""
function run(argv){
  const want = new Set(JSON.parse(argv[0]));
  const M = Application('Music');
  const tr = M.libraryPlaylists[0].fileTracks;
  const locs = tr.location();
  const ids = tr.persistentID();
  let n = 0;
  for (let i = 0; i < locs.length; i++){
    const p = locs[i] ? locs[i].toString().normalize('NFC') : '';
    if (want.has(p)) { try { M.delete(M.libraryPlaylists[0].tracks.whose({persistentID: ids[i]})[0]); n++; } catch(e) {} }
  }
  return n + ' sacadas de la biblioteca';
}"""
    try:
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", js, json.dumps([nfc(p) for p in paths])],
                           capture_output=True, text=True, timeout=900)
        return (r.stdout or r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return f"no pude sacar las pistas de Music.app: {e}"


def ordenar(music: Path | None = None, dry: bool = False, music_app: bool = True) -> list[str]:
    """Paso final del job de descargas: aplica la regla de feats y unifica álbumes en toda ~/Music.
    Los duplicados solo se avisan (el job diario no mueve archivos). Devuelve líneas para el registro."""
    global MUSIC
    if music is not None:
        MUSIC = Path(music)
    recs = escanear(MUSIC)
    plan, revisar = planear(recs)
    seg, dud = duplicados(recs, plan)
    out = [f"🎼 Tags (feats y álbumes): {len(plan)} pistas {'por cambiar (dry-run)' if dry else 'cambiadas'}"
           f" · {len(revisar)} para revisar · duplicados {len(seg)} seguros, {len(dud)} dudosos"]
    if dry or not plan:
        out += [f"   {Path(p['path']).name}: " + ", ".join(f"{k} → {v}" for k, v in p["despues"].items()) for p in plan[:40]]
        out += ordenar_meta(recs, dry, music_app)
        return out
    fallas = 0
    for p in plan:
        try:
            escribir(p["path"], p["despues"])
            out.append(f"   ✏️ {Path(p['path']).name}: " + ", ".join(f"{k} → {v}" for k, v in p["despues"].items()))
        except Exception as e:  # noqa: BLE001
            fallas += 1
            out.append(f"   ❌ {Path(p['path']).name}: {str(e)[:160]}")
    if music_app:
        out.append("   🎵 Music.app: " + refrescar_music([p["path"] for p in plan]))
    if fallas:
        out.append(f"   {fallas} no se pudieron escribir")
    for it in seg:
        out.append("   ⚠️ duplicado: " + " = ".join(Path(d["path"]).name for d in it["detalle"])
                   + " (correr ordenar_tags_musica.py --mover-duplicados: van a la Papelera)")
    out += ordenar_meta(escanear(MUSIC), dry, music_app)
    return out


def ordenar_meta(recs: list[dict], dry: bool, music_app: bool) -> list[str]:
    """Un año por disco, números de pista sin repetir (los del álbum original si YTM los tiene)."""
    plan, c = planear_meta(recs, red=True)
    cov = planear_caratulas(recs)
    out = [f"💿 Discos (año, n.º de pista, recopilación): {len(plan)} pistas {'por cambiar (dry-run)' if dry else 'cambiadas'}"
           f" · {c['albumes_anio']} discos con año partido · {c['albumes_pista']} con números repetidos"
           f" ({c['pista_original']} originales, {c['pista_asignada']} asignados)"
           f" · {len(cov)} carátulas {'por unificar' if dry else 'unificadas'}"]
    if dry:
        return out
    if cov:
        import datetime
        for path, ref in cov:
            try:
                escribir_caratula(path, ref)
            except Exception as e:  # noqa: BLE001
                out.append(f"   ❌ carátula {Path(path).name}: {str(e)[:160]}")
        if music_app:
            out.append("   🎵 Music.app (carátulas): " + refrescar_music([p for p, _r in cov]))
    if not plan:
        return out
    fallas = 0
    for p in plan:
        try:
            escribir(p["path"], p["despues"])
        except Exception as e:  # noqa: BLE001
            fallas += 1
            out.append(f"   ❌ {Path(p['path']).name}: {str(e)[:160]}")
    if music_app:
        out.append("   🎵 Music.app: " + refrescar_music([p["path"] for p in plan]))
    if fallas:
        out.append(f"   {fallas} no se pudieron escribir")
    return out


def main() -> int:
    global MUSIC
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="escribe los tags del plan")
    ap.add_argument("--auditar", action="store_true", help="sale con 1 si queda algo fuera de regla")
    ap.add_argument("--music", default=str(Path.home() / "Music"))
    ap.add_argument("--json", help="guarda el plan en este JSON")
    ap.add_argument("--duplicados", help="guarda los duplicados (seguros y dudosos) en este JSON")
    ap.add_argument("--sin-music-app", action="store_true", help="no refresca Music.app")
    ap.add_argument("--mover-duplicados", action="store_true", help="manda los duplicados seguros a la Papelera del Mac (con --aplicar)")
    ap.add_argument("-q", "--quiet", action="store_true")
    a = ap.parse_args()
    MUSIC = Path(a.music).expanduser()
    recs = escanear(MUSIC)
    plan, revisar = planear(recs)
    seg, dud = duplicados(recs, plan)
    if a.json:
        Path(a.json).write_text(json.dumps({"plan": plan, "revisar": revisar}, ensure_ascii=False, indent=1))
    if a.duplicados:
        Path(a.duplicados).write_text(json.dumps({"seguros": seg, "dudosos": dud}, ensure_ascii=False, indent=1))
    if not a.quiet:
        for p in plan:
            print(f"{Path(p['path']).relative_to(MUSIC)}")
            for k, v in p["despues"].items():
                print(f"   {k}: {p['antes'][k]!r} → {v!r}")
    print(f"🎼 {len(recs)} pistas · {len(plan)} con cambios · {len(revisar)} para revisar a mano · "
          f"duplicados: {len(seg)} seguros, {len(dud)} dudosos")
    if not a.aplicar:
        meta, c = planear_meta(recs, red=not a.auditar)
        jw = problemas_jewelcase(recs)
        print(f"💿 discos: {len(meta)} pistas por ajustar (año/pista/disco/recopilación) · Jewelcase: "
              f"{jw['anio_partido']} con año partido, {jw['pistas_repetidas']} con números repetidos, "
              f"{jw['recopilacion_mixta']} con recopilación mezclada, {jw['caratula_mezclada']} con carátulas mezcladas")
    if a.aplicar and plan:
        ok = 0
        for p in plan:
            try:
                escribir(p["path"], p["despues"]); ok += 1
            except Exception as e:  # noqa: BLE001
                print(f"❌ {p['path']}: {e}")
        print(f"✅ escritas {ok}/{len(plan)}")
        if not a.sin_music_app:
            print("🎵 Music.app:", refrescar_music([p["path"] for p in plan]))
    if a.aplicar and a.mover_duplicados and seg:
        import datetime
        for linea in mover_duplicados(seg, MUSIC, datetime.date.today().isoformat()):
            print(linea)
    if a.aplicar:
        for linea in ordenar_meta(escanear(MUSIC), False, not a.sin_music_app):
            print(linea)
        recs2 = escanear(MUSIC)
        plan2, _ = planear(recs2)
        seg2, _ = duplicados(recs2, plan2)
        meta2, _ = planear_meta(recs2, red=False)
        jw2 = problemas_jewelcase(recs2)
        print(f"🔁 segunda pasada: {len(plan2)} cambios pendientes · {len(seg2)} duplicados seguros · "
              f"{len(meta2)} ajustes de disco pendientes · Jewelcase {sum(jw2.values())} problemas")
        try:
            import inventario_mac as inv
            inv.refrescar_local(motivo="edicion")
        except Exception as e:  # noqa: BLE001
            print(f"inventario local no se actualizó ({type(e).__name__})")
        return 1 if (plan2 or meta2 or sum(jw2.values())) else 0
    if a.auditar:
        return 1 if (plan or seg or meta or sum(jw.values())) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
