#!/usr/bin/env python3
"""Inventario de música — Videoteca Original ☯️ (YouTube Music). Versión auditada (5 nov 2026).

SOLO LECTURA contra YouTube Music (get_library_playlists, get_playlist). Nunca escribe en YouTube.
- Escribe inventario_musica.txt / .json en la carpeta de datos (--base).
- Compara con el inventario actual (si existe) y escribe «Cambios desde la versión anterior» en el archivo vivo. No crea copias en inventario_historial/ (carpeta borrada el 17 nov 2026; Gianca no quiere respaldos).
- Añade «Cambios desde la versión anterior» (agregadas / quitadas por playlist).
- Nunca imprime, copia ni abre por su cuenta el archivo de sesión (solo se lo pasa a ytmusicapi).
- Sesión: OAuth (oauth.json + client_secret, ambos FUERA de Drive) si existe; si no, browser.json en --base.

Uso:
  /home/box/venvs/ytmusic/bin/python build_inventory.py [--base CARPETA] [--modo auto|oauth|browser]
      [--auth NOMBRE] [--oauth RUTA] [--client-secret RUTA]

Códigos de salida:
  0  inventario escrito
  1  error de red / inesperado (no se tocó el inventario)
  2  sesión vencida o rechazada por YouTube (no se tocó el inventario)
  3  falta algo para correr: carpeta, archivo de sesión o ytmusicapi
  64 uso incorrecto
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mapeo_generos
import emparejar_mac_ytm

DEFAULT_BASE = os.environ.get("YTMUSIC_BASE", "/workspace/Drive/🤖 Grok Bot/🎵 Listas De Música/ytmusic")
DEFAULT_AUTH = os.environ.get("YTMUSIC_AUTH", "browser.json")
DEFAULT_OAUTH = os.environ.get("YTMUSIC_OAUTH", "/home/box/state/ytmusic/oauth.json")
DEFAULT_CLIENT = os.environ.get("YTMUSIC_CLIENT_SECRET", "/home/box/.secrets/ytmusic_client_secret.json")
DRIVE_PREFIX = "/workspace/"  # las credenciales OAuth nunca pueden vivir dentro de /workspace (se sube a Drive)
TZ = ZoneInfo("Australia/Brisbane")
AUTH_PAT = re.compile(r"401|403|unauthori|sign.?in|log.?in|expired|vencid|credential|authenticat|"
                      r"0 playlists|SAPISID|cookie", re.I)
SECRETISH = re.compile(r"[A-Za-z0-9_\-./+=]{24,}")

# Orden de presentación: géneros en el orden de mapeo_generos.py, luego las
# especiales que sí entran en este inventario (hoy: To Check).
# Videoteca y Rolling Sets no se listan aquí (mapeo_generos.py).
PLAYLISTS = [(nombre, pid) for pid, (nombre, _carpeta) in mapeo_generos.PLAYLISTS_GENERO.items()]
PLAYLISTS += mapeo_generos.especiales_en_inventario()


class SesionVencida(Exception):
    pass


def now() -> dt.datetime:
    return dt.datetime.now(TZ)


def sanitize(msg: str) -> str:
    """Recorta y tapa cualquier cadena larga que pudiera ser un token/cookie."""
    return SECRETISH.sub("[…]", msg.replace("\n", " "))[:200]


def trk(t: dict) -> dict:
    """Normaliza un track de ytmusicapi."""
    ar = t.get("artists") or t.get("artist") or []
    arts = ar if isinstance(ar, str) else ", ".join(
        (a.get("name") or "") if isinstance(a, dict) else str(a) for a in ar)
    return {"title": t.get("title") or "(sin título)", "artist": arts or "(artista desconocido)",
            "videoId": t.get("videoId"), "available": t.get("isAvailable", True) is not False, "note": ""}


def load_client(path: Path) -> tuple[str, str]:
    """Lee client_id / client_secret (formato de Google: {"installed": {...}} o plano). Nunca los imprime."""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    inner = d.get("installed") or d.get("web") or d
    cid, sec = inner.get("client_id"), inner.get("client_secret")
    if not (isinstance(cid, str) and isinstance(sec, str) and cid and sec):
        raise ValueError("el archivo de cliente OAuth no trae client_id/client_secret")
    return cid, sec


def elegir_sesion(modo: str, base: Path, auth_name: str, oauth: Path, client: Path) -> tuple[str, Path] | str:
    """Devuelve ("oauth"|"browser", ruta) o un texto que dice exactamente qué falta."""
    browser = base / Path(auth_name).name  # solo un nombre: nunca rutas fuera de --base
    if modo in ("auto", "oauth"):
        if oauth.is_file() and client.is_file():
            if str(oauth.resolve()).startswith(DRIVE_PREFIX) or str(client.resolve()).startswith(DRIVE_PREFIX):
                return "las credenciales OAuth no pueden estar dentro de /workspace (se suben a Drive)"
            return "oauth", oauth
        if modo == "oauth":
            falta = [str(x) for x in (oauth, client) if not x.is_file()]
            return "falta para OAuth: " + ", ".join(falta)
    if browser.is_file():
        return "browser", browser
    return (f"falta la sesión: ni OAuth ({oauth}) ni {browser.name} en la carpeta de datos"
            if modo == "auto" else f"falta el archivo de sesión ({browser.name}) en la carpeta de datos")


def fetch_live(kind: str, auth: Path, client: Path) -> tuple[dict, list[str], list[str]]:
    from ytmusicapi import YTMusic  # import aquí: si falta, main() lo clasifica como exit 3

    if kind == "oauth":
        from ytmusicapi import OAuthCredentials

        cid, sec = load_client(client)
        yt = YTMusic(str(auth), oauth_credentials=OAuthCredentials(client_id=cid, client_secret=sec))
    else:
        yt = YTMusic(str(auth))
    lib = yt.get_library_playlists(limit=None)
    if not lib:
        raise SesionVencida("get_library_playlists devolvió 0 playlists (sesión vencida o sin login)")
    data = {}
    for name, pid in PLAYLISTS:
        pl = yt.get_playlist(pid, limit=None)
        data[pid] = {"name": name, "tracks": [trk(t) for t in pl.get("tracks") or []]}
    if not any(d["tracks"] for d in data.values()):
        raise SesionVencida("todas las playlists vinieron vacías (sesión probablemente vencida)")
    known = {p for _, p in PLAYLISTS}
    others = [f"{p.get('title')} [{p.get('playlistId')}] ({p.get('count') or '?'})" for p in lib
              if p.get("playlistId") not in known]
    fuente = f"live: ytmusicapi {kind} (get_library_playlists + get_playlist), cuenta Videoteca Original ☯️"
    return data, [fuente], others


def parse_prev(path: Path) -> dict | None:
    if not path.exists():
        return None
    prev: dict = {}
    cur = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = re.match(r"^## (.+) \[([\w-]+)\] — \d+ canciones", line)
            if m:
                cur = m.group(2)
                prev[cur] = {"name": m.group(1), "items": {}}
                continue
            if line.startswith(("## ", "=== ")):
                cur = None
                continue
            m = re.match(r"^\s*\d+\. (.*) \[([\w-]+|sin videoId)\]", line)
            if cur and m and m.group(2) != "sin videoId":
                prev[cur]["items"][m.group(2)] = m.group(1)
    return prev


def line_of(t: dict) -> str:
    s = f"{t['title']} — {t['artist']} [{t['videoId'] or 'sin videoId'}]"
    if not t["available"]:
        s += " (no disponible)"
    if t["note"]:
        s += f" * {t['note']}"
    return s


def render(data: dict, sources: list[str], others: list[str], prev: dict | None, solo_mac: list[dict] | None = None) -> str:
    ts = now()
    total = sum(len(d["tracks"]) for d in data.values())
    uniq = {t["videoId"] for d in data.values() for t in d["tracks"] if t["videoId"]}
    out = ["Inventario de música — Videoteca Original ☯️",
           f"Generado: {ts.strftime('%Y-%m-%d %H:%M')} (hora de Brisbane, AEST UTC+10)",
           "Fuente de datos: " + sources[0], *[f"  - {s}" for s in sources[1:]],
           f"Total de playlists: {len(data)}",
           f"Total de canciones (sumando playlists): {total}",
           f"Canciones únicas (videoId distintos): {len(uniq)}", "",
           "=== Resumen ==="]
    out += [
        "",
        emparejar_mac_ytm.leyenda_marcadores(),
        "Las carpetas del Mac las dicta mapeo_generos.py (YTM manda; Del Baúl cede a otro género; "
        "Indies → Indie; tag Spinetta = Spinettiano; nunca «Alternative»).",
    ]
    w = max(len(d["name"]) for d in data.values()) + 2
    for d in data.values():
        out.append(f"  {d['name'].ljust(w)} {str(len(d['tracks'])).rjust(5)}")
    out.append(f"  {'TOTAL'.ljust(w)} {str(total).rjust(5)}")
    if others:
        out += ["", "Otras playlists en la biblioteca (no inventariadas):", *[f"  - {o}" for o in others]]
    for pid, d in data.items():
        folder = mapeo_generos.carpeta_de_playlist(pid)
        extra = ""
        if folder:
            tag = mapeo_generos.etiqueta_genero(folder)
            extra = f" — carpeta Mac: {folder}" + (f" (tag {tag})" if tag != folder else "")
        out += ["", f"## {d['name']} [{pid}] — {len(d['tracks'])} canciones{extra}"]
        out += [f"{i:4d}. {line_of(t)}" for i, t in enumerate(d["tracks"], 1)]
    where: dict = {}
    for d in data.values():
        for t in d["tracks"]:
            if t["videoId"]:
                where.setdefault(t["videoId"], [t, []])[1].append(d["name"])
    multi = [(v, t, sorted(set(ns), key=ns.index)) for v, (t, ns) in where.items() if len(set(ns)) > 1]
    if multi:
        multi.sort(key=lambda x: (x[1]["artist"].lower(), x[1]["title"].lower()))
        out += ["", f"=== Canciones en más de una playlist ({len(multi)}) ==="]
        out += [f"{i:4d}. {t['title']} — {t['artist']} [{v}] → {', '.join(ns)}"
                for i, (v, t, ns) in enumerate(multi, 1)]
    if prev is not None:
        out += ["", "=== Cambios desde la versión anterior ==="]
        any_change = False
        for pid, d in data.items():
            cur = {t["videoId"]: f"{t['title']} — {t['artist']}" for t in d["tracks"] if t["videoId"]}
            old = prev.get(pid, {}).get("items")
            if old is None:
                out.append(f"  {d['name']}: playlist nueva en el inventario ({len(cur)} canciones)")
                any_change = True
                continue
            add = [v for v in cur if v not in old]
            rem = [v for v in old if v not in cur]
            if add or rem:
                any_change = True
                out.append(f"  {d['name']}: +{len(add)} / -{len(rem)}")
                out += [f"      + {cur[v]} [{v}]" for v in add] + [f"      - {old[v]} [{v}]" for v in rem]
        for pid, p in prev.items():
            if pid not in data:
                any_change = True
                out.append(f"  {p['name']}: ya no está en el inventario")
        if not any_change:
            out.append("  Sin cambios.")
    if solo_mac:
        out += ["", f"=== 💾 Solo en el Mac ({len(solo_mac)}) ===",
                "Temas que están en ~/Music y no tienen pareja en tus playlists de YouTube Music."]
        for i, t in enumerate(solo_mac, 1):
            vid = t.get("videoId") or "sin videoId"
            extra = f"  ·  {t['path_name']}" if t.get("path_name") else ""
            out.append(f"{i:4d}. {t.get('title') or '(sin título)'} — {t.get('artist') or '(sin artista)'} [{vid}]{extra}")
    return "\n".join(out) + "\n"


def unicos(data: dict) -> set[str]:
    return {t["videoId"] for d in data.values() for t in d["tracks"] if t.get("videoId")}


def motivo_colapso(data: dict, prev_json: Path, minimo: int = 3000) -> str:
    """'' si el inventario se puede escribir; si no, el motivo (nunca se pisa con uno vacío o colapsado)."""
    ids = unicos(data) if data else set()
    if not data or not ids:
        return "inventario vacío o sin videoId"
    if len(ids) < minimo:
        return f"inventario colapsado ({len(ids)} únicos, mínimo {minimo})"
    if prev_json.is_file():
        try:
            prev = json.loads(prev_json.read_text(encoding="utf-8"))
            old = unicos(prev.get("playlists") or {}) if isinstance(prev, dict) else set()
        except (OSError, json.JSONDecodeError, TypeError):
            old = set()
        if old and len(ids) < max(100, int(len(old) * 0.9)):
            return f"inventario colapsado ({len(old)} → {len(ids)})"
    return ""


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def main(argv: list[str]) -> int:
    class P(argparse.ArgumentParser):
        def error(self, message: str) -> None:
            self.print_usage(sys.stderr)
            print(f"error: {message}", file=sys.stderr)
            sys.exit(64)

    p = P(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", default=DEFAULT_BASE, help="carpeta de datos del inventario")
    p.add_argument("--modo", choices=("auto", "oauth", "browser"), default="auto",
                   help="sesión: auto (OAuth si existe, si no browser.json), oauth o browser")
    p.add_argument("--auth", default=DEFAULT_AUTH, help="nombre del browser.json dentro de --base")
    p.add_argument("--oauth", default=DEFAULT_OAUTH, help=f"token OAuth fuera de Drive (defecto {DEFAULT_OAUTH})")
    p.add_argument("--client-secret", default=DEFAULT_CLIENT, help=f"cliente OAuth (defecto {DEFAULT_CLIENT})")
    a = p.parse_args(argv)
    base = Path(a.base)
    out_txt, out_json = base / "inventario_musica.txt", base / "inventario_musica.json"
    if not base.is_dir():
        print(f"ERROR_SETUP: no existe la carpeta de datos {base}", file=sys.stderr)
        return 3
    sesion = elegir_sesion(a.modo, base, a.auth, Path(a.oauth), Path(a.client_secret))
    if isinstance(sesion, str):
        print(f"ERROR_SETUP: {sesion}", file=sys.stderr)
        return 3
    kind, auth = sesion
    if kind == "oauth":
        try:
            load_client(Path(a.client_secret))
        except (OSError, ValueError) as e:
            print(f"ERROR_SETUP: cliente OAuth ilegible ({type(e).__name__})", file=sys.stderr)
            return 3
    try:
        data, sources, others = fetch_live(kind, auth, Path(a.client_secret))
    except ImportError as e:
        print(f"ERROR_SETUP: falta ytmusicapi en este Python ({type(e).__name__})", file=sys.stderr)
        return 3
    except SesionVencida as e:
        print(f"ERROR_SESION: {sanitize(str(e))}. No se modificó el inventario.", file=sys.stderr)
        return 2
    except Exception as e:
        msg = sanitize(f"{type(e).__name__}: {e}")
        kind = "ERROR_SESION" if AUTH_PAT.search(msg) else "ERROR"
        print(f"{kind}: {msg}. No se modificó el inventario.", file=sys.stderr)
        return 2 if kind == "ERROR_SESION" else 1
    order = [pid for _, pid in PLAYLISTS]
    data = {pid: data[pid] for pid in order if pid in data}
    prev = parse_prev(out_txt)
    txt = render(data, sources, others, prev)
    # No archivar copias en inventario_historial/ (se borró el 17 nov 2026).
    # parse_prev(out_txt) ya leyó el archivo vivo para la sección de cambios.
    write_atomic(out_txt, txt)
    write_atomic(out_json, json.dumps({"generated": now().isoformat(), "sources": sources, "playlists": data},
                                      ensure_ascii=False, indent=1))
    print("escrito:", out_txt)
    for d in data.values():
        print(f"  {d['name']}: {len(d['tracks'])}")
    print("  TOTAL:", sum(len(d["tracks"]) for d in data.values()))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
