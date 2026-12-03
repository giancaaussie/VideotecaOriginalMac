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
"""Job diario (11:11, LaunchAgent en el Mac) que baja las canciones faltantes.

Compara las playlists de género de YouTube Music con ~/Music y descarga las
que faltan a su carpeta de género, con etiquetas y carátula. Rolling Sets se
trata aparte, solo lo nuevo, con la portada de la lista. 🔎 To Check nunca
se lista, sincroniza ni se baja al MacBook
(Gianca, 22 nov 2026; mapeo_generos.PLAYLISTS_SIN_DESCARGA). Sin tokens,
sin IA y sin rutina de Grok: corre local con launchd.

Si un tema de catálogo es solo Premium, busca una subida pública de la misma
canción (duración ±3 s) y anota lo que se salteó. No pisa archivos ni
carátulas ya existentes. El Mac es solo aditivo: este job nunca borra ni
mueve archivos de ~/Music ni pistas de la biblioteca de Music.app, aunque
YouTube Music quite una canción. Si nosotros la sacamos de las playlists y el video
sigue en YouTube, borrar_retiradas.py la anota para que Videoteca Downloader te pregunte (nunca borra sola)
(en --dry-run solo simula). Después del cruce corre recuperar_ytm_caidas.py:
si una pista de la lista quedó no disponible, busca una alternativa oficial
(o sube el archivo del Mac) y la agrega a la misma lista; el archivo local
se queda. Las cookies, si se usan, viven fuera del Drive y nunca se imprimen.
Al terminar una corrida que sí bajó temas, los agrega en su lugar a Music.app
y a la playlist de su carpeta; si Música no responde, lo anota en el log y
termina igual.

Uso:
  python3 descargar_faltantes.py --dry-run
  python3 descargar_faltantes.py --sin-descargar
  python3 descargar_faltantes.py --dry-run --limit 1
  python3 descargar_faltantes.py --solo-plan
  python3 descargar_faltantes.py --limit 1
  python3 descargar_faltantes.py --desde-launchd
"""
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher
import os
import random
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
sys.path.insert(0, str(SCRIPT_DIR))
# En el Drive, los módulos compartidos (emparejar_mac_ytm, mapeo_generos) viven en
# «🛠️ Scripts/🎵 Inventario De Música»; en el Mac están en la misma carpeta Videoteca/Downloader.
# Va al FINAL de sys.path para que en el Mac siempre gane la copia local.
_COMPARTIDOS = Path(__file__).resolve().parents[2] / "🎵 Inventario De Música" if len(Path(__file__).resolve().parents) > 2 else None
if _COMPARTIDOS and _COMPARTIDOS.is_dir():
    sys.path.append(str(_COMPARTIDOS))
import emparejar_mac_ytm as emp
import mapeo_generos
import ytdlp_musica as ytm

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



TZ = ZoneInfo("Australia/Brisbane")
MUSIC_DEFAULT = ytm.MUSIC_DEFAULT
APP_SUPPORT = ytm.APP_SUPPORT
LOG_NOMBRE = "📋 Registro De Descargas.txt"
PENDIENTES_TXT = "📋 Pendientes De Música.txt"
PENDIENTES_JSON = "📋 Pendientes De Música.json"
REVISAR_TXT = "📋 Por Revisar.txt"
REVISAR_JSON = "📋 Por Revisar.json"
DUPLICADOS_TXT = "📋 Duplicados Locales.txt"
LOCK_NAME = "descargar_faltantes.lock"
CARPETAS_IGNORADAS = {"Audio Music Apps", "GarageBand", "⏳ Por Borrar"}  # nombre viejo, nunca se crea; se ignora si reaparece
# No se crean géneros nuevos; igual se escanea cualquier otra carpeta de ~/Music.
CARPETAS_EXTRA = {"Lo-Fi", "Music"}
CARPETAS_INTERNAS_MUSIC = {"Music Library.musiclibrary", "Media.localized"}
EXTENSIONES_AUDIO = {".m4a", ".mp3", ".flac", ".aac", ".m4p"}
CARPETAS_ESPECIALES_LOCAL = {"🎪 Rolling Sets", "Rolling Sets"}
ARTISTAS_FUNADOS_JSON = "artistas_funados.json"
# Tolerancia ancha para juntar candidatos por artista+duración en existe_en_mac.
# emparejar_mac_ytm ya no exporta este nombre (hoy tiene DUR_OK=10); si vuelve, se usa el de allá.
DUR_MISMA_SIN_VERSION = float(getattr(emp, "DUR_MISMA_SIN_VERSION", 40))
# Alias entre videoIds que son el mismo tema (p. ej. dos subidas del mismo mix).
ALIAS_VIDEOID_NOMBRE = "alias_videoid.json"
ALIAS_VIDEOID_SEMILLA = {"kkPWhXSfeBg": "CzgQLpt5B3g"}
# Duración «casi igual»: ±2 % o ±5 s (se usa la ventana más holgada).
DUR_FUZZY_PCT = 0.02
DUR_FUZZY_ABS = 5.0
# Mix largo: títulos parecidos + misma duración = el mismo tema.
MIX_LARGO_SEC = 1200.0  # 20 min
# En títulos cortos (<3 tokens), el artista tiene que parecerse (no letra por letra).
ARTISTA_SIM_UMBRAL = 0.8


def nombre_playlist_musica(carpeta: str) -> str | None:
    """Nombre vivo de la playlist de YouTube Music (y de Music.app) para una carpeta de ~/Music."""
    if not carpeta:
        return None
    carpeta = mapeo_generos.carpeta_disco(carpeta)
    for _pid, (nombre, folder) in mapeo_generos.PLAYLISTS_GENERO.items():
        if folder != carpeta:
            continue
        # En YTM, 🌙 Lo-Fi lleva el emoji al inicio; el resto de géneros lo lleva al final.
        if folder == mapeo_generos.CARPETA_LOFI or nombre.startswith("🌙"):
            return nombre
        partes = nombre.split(" ", 1)
        if len(partes) == 2:
            return f"{partes[1]} {partes[0]}"
        return nombre
    for pid, info in mapeo_generos.PLAYLISTS_DESCARGA_APARTE.items():
        if info.get("carpeta") == carpeta:
            return mapeo_generos.PLAYLISTS_ESPECIALES.get(pid) or info.get("album")
    return None


def _as_quote_applescript(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')



def _nfc(s: str) -> str:
    """Normaliza rutas y nombres a Unicode NFC (APFS a veces entrega NFD)."""
    return unicodedata.normalize("NFC", s or "")


def _music_respondio(msg: str) -> bool:
    """True si osascript devolvió el nombre de la app Música (Music / Música)."""
    plano = unicodedata.normalize("NFKD", msg or "").encode("ascii", "ignore").decode().casefold()
    return "music" in plano


def _osascript(script: str, timeout: int, lang: str | None = None) -> tuple[int, str]:
    cmd = ["/usr/bin/osascript"]
    if lang:
        cmd += ["-l", lang]
    try:
        proc = subprocess.run(
            cmd,
            input=script,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    if proc.returncode:
        return proc.returncode, (proc.stderr or proc.stdout or "").strip()
    return 0, (proc.stdout or "ok").strip()


def _rutas_en_playlist_musica(playlist: str) -> list[str] | None:
    """Rutas (posiblemente repetidas) de una playlist de usuario. None si Música no responde."""
    want = json.dumps(_nfc(playlist), ensure_ascii=False)
    js = (
        "const app = Application('Music');\n"
        f"const want = {want};\n"
        "const ups = app.userPlaylists;\n"
        "const names = ups.name();\n"
        "const locs = [];\n"
        "for (let i = 0; i < names.length; i++) {\n"
        "  if (names[i] !== want) continue;\n"
        "  try {\n"
        "    const raw = ups[i].fileTracks.location();\n"
        "    for (let j = 0; j < raw.length; j++) {\n"
        "      if (raw[j]) locs.push(String(raw[j]));\n"
        "    }\n"
        "  } catch (e) {}\n"
        "  break;\n"
        "}\n"
        "locs.join('\\n');\n"
    )
    code, out = _osascript(js, 600, lang="JavaScript")
    if code != 0:
        return None
    if not out or out == "ok":
        return []
    return [ln for ln in out.splitlines() if ln]


def _deduplicar_playlist_musica(playlist: str, log_lines: list[str]) -> int:
    """Saca de la playlist (nunca de la biblioteca ni del disco) entradas repetidas por ruta NFC."""
    locs = _rutas_en_playlist_musica(playlist)
    if locs is None:
        return 0
    seen: set[str] = set()
    # índices 1-based a borrar, de atrás hacia adelante
    borrar: list[int] = []
    for i, loc in enumerate(locs, 1):
        k = _nfc(loc)
        if k in seen:
            borrar.append(i)
        else:
            seen.add(k)
    if not borrar:
        return 0
    pl = _as_quote_applescript(playlist)
    # borrar de mayor a menor índice
    for i in reversed(borrar):
        script = (
            "with timeout of 600 seconds\n"
            'tell application "Music"\n'
            f'  delete file track {i} of user playlist "{pl}"\n'
            "end tell\n"
            "end timeout\n"
        )
        c, msg = _osascript(script, 630)
        if c != 0:
            log_lines.append(
                f"Music.app: no pude sacar un duplicado de {playlist}: "
                f"{ytm.sanitizar_error(msg, 200)}"
            )
            return 0
    return len(borrar)


def ordenar_tags_post(log_lines: list[str], music: Path, dry: bool) -> None:
    """Paso final de cada corrida (29 nov 2026, regla de Gianca): feats en el título solo para
    artistas random, «A & B» en Artista si tiene música de ellos, un solo artista del álbum por disco.
    Lo hace ordenar_tags_musica.py en toda ~/Music. Solo toca etiquetas de texto (nunca carátula ni
    audio) y avisa duplicados sin mover nada. Si falla, la corrida sigue igual."""
    try:
        import ordenar_tags_musica as otm
        lineas = otm.ordenar(music, dry=dry, music_app=not dry)
    except Exception as e:  # noqa: BLE001
        lineas = [f"🎼 Tags: no pude ordenar ({ytm.sanitizar_error(str(e), 200)}); la corrida sigue igual."]
    for x in lineas:
        if x.startswith(("🎼", "💿")):
            print(x, flush=True)
    log_lines.extend(lineas)


def agregar_descargas_a_music_app(plan: list[dict], log_lines: list[str]) -> None:
    """Al terminar una corrida, agrega a Music.app (en su lugar, sin copiar) lo recién bajado
    y lo pone en la playlist de género de su carpeta.

    Verifica por ruta NFC cuáles entraron de verdad; si una tanda omite archivos,
    los agrega de a uno. No duplica lo que ya está en la playlist. Si Música no
    responde, lo anota en el log y no interrumpe la corrida.
    """
    if sys.platform != "darwin":
        return
    nuevos: list[tuple[Path, str]] = []
    for r in plan:
        if r.get("dry_run") or r.get("skipped") or r.get("subida_propia") or not r.get("ok"):
            continue
        path = Path(r.get("path") or r.get("dest") or "")
        if not path.is_file():
            continue
        pl = nombre_playlist_musica(r.get("folder") or path.parent.name)
        if not pl:
            log_lines.append(
                f"Music.app: sin playlist para {path.name} (carpeta {r.get('folder')}); no se agregó"
            )
            continue
        nuevos.append((path, pl))
    if not nuevos:
        return

    code, msg = _osascript(
        "with timeout of 30 seconds\n"
        'tell application "Music" to get name\n'
        "end timeout\n",
        45,
    )
    if code != 0 or not _music_respondio(msg):
        linea = (
            "Music.app: no respondió al agregar las descargas "
            f"({ytm.sanitizar_error(msg, 200)}); la corrida sigue igual."
        )
        print(linea, flush=True)
        log_lines.append(linea)
        return

    def _add_batch(paths: list[Path], playlist: str) -> tuple[bool, str]:
        files = ", ".join(f'POSIX file "{_as_quote_applescript(str(p))}"' for p in paths)
        pl = _as_quote_applescript(playlist)
        script = (
            "with timeout of 3600 seconds\n"
            'tell application "Music"\n'
            f'  if not (exists user playlist "{pl}") then\n'
            f'    make new user playlist with properties {{name:"{pl}"}}\n'
            "  end if\n"
            f'  add {{{files}}} to user playlist "{pl}"\n'
            '  return "ok"\n'
            "end tell\n"
            "end timeout\n"
        )
        c, m = _osascript(script, 3630)
        return c == 0, m

    ok_n = 0
    fail_n = 0
    skip_ya = 0
    por: dict[str, list[Path]] = {}
    for path, pl in nuevos:
        por.setdefault(pl, []).append(path)

    for pl, paths in por.items():
        ya = _rutas_en_playlist_musica(pl)
        if ya is None:
            linea = (
                f"Music.app: no pude leer la playlist {pl}; "
                "no agrego esta tanda y la corrida sigue igual."
            )
            print(linea, flush=True)
            log_lines.append(linea)
            fail_n += len(paths)
            continue
        ya_nfc = {_nfc(x) for x in ya}
        pendientes: list[Path] = []
        for path in paths:
            if _nfc(str(path)) in ya_nfc:
                skip_ya += 1
            else:
                pendientes.append(path)
        # asegurar que la playlist existe antes de agregar
        if pendientes:
            pl_q = _as_quote_applescript(pl)
            _osascript(
                "with timeout of 600 seconds\n"
                'tell application "Music"\n'
                f'  if not (exists user playlist "{pl_q}") then\n'
                f'    make new user playlist with properties {{name:"{pl_q}"}}\n'
                "  end if\n"
                "end tell\n"
                "end timeout\n",
                630,
            )
        for i in range(0, len(pendientes), 50):
            batch = pendientes[i:i + 50]
            _add_batch(batch, pl)
            # no confiar en el ok: verificar por ruta
        locs = _rutas_en_playlist_musica(pl)
        if locs is None:
            log_lines.append(
                f"Music.app: no pude verificar {pl} después de agregar; la corrida sigue igual."
            )
            continue
        tienen = {_nfc(x) for x in locs}
        faltan = [p for p in pendientes if _nfc(str(p)) not in tienen]
        ok_n += len(pendientes) - len(faltan)
        for one in faltan:
            ok1, err1 = _add_batch([one], pl)
            locs2 = _rutas_en_playlist_musica(pl)
            tienen2 = {_nfc(x) for x in (locs2 or [])}
            if locs2 is not None and _nfc(str(one)) in tienen2:
                ok_n += 1
            else:
                fail_n += 1
                log_lines.append(
                    f"Music.app: no pude agregar {one.name} a {pl}: "
                    f"{ytm.sanitizar_error(err1 if not ok1 else 'no apareció en la playlist', 200)}"
                )
        sacados = _deduplicar_playlist_musica(pl, log_lines)
        if sacados:
            log_lines.append(
                f"Music.app: saqué {sacados} entrada(s) duplicada(s) de {pl} (solo de la playlist)."
            )

    linea = (
        f"Music.app: agregadas {ok_n} de {len(nuevos)} descargas nuevas "
        "a su playlist de género."
    )
    if skip_ya:
        linea += f" {skip_ya} ya estaban."
    if fail_n:
        linea += f" {fail_n} no se pudieron agregar (la corrida de descarga sigue igual)."
    print(linea, flush=True)
    log_lines.append(linea)


def cargar_funados() -> dict:
    """Lee artistas_funados.json (misma carpeta del script). Sin archivo, no bloquea nada."""
    p = DATA_DIR / ARTISTAS_FUNADOS_JSON
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"reglas": [], "excepciones": [], "videoIds": set()}
    reglas = []
    for a in data.get("artistas") or []:
        for pat in a.get("patrones") or []:
            try:
                reglas.append((a.get("nombre") or pat, re.compile(pat, re.I)))
            except re.error:
                pass
    exc = []
    for pat in data.get("excepciones") or []:
        try:
            exc.append(re.compile(pat, re.I))
        except re.error:
            pass
    vids = {v.get("videoId") if isinstance(v, dict) else v for v in data.get("videoIds") or []}
    return {"reglas": reglas, "excepciones": exc, "videoIds": {v for v in vids if v}}


_FUNADOS: dict | None = None


def es_funado(rec: dict) -> str | None:
    """Nombre del artista bloqueado si el tema es suyo (principal o feat), si no None."""
    global _FUNADOS
    if _FUNADOS is None:
        _FUNADOS = cargar_funados()
    vid = rec.get("videoId") or ""
    if vid and vid in _FUNADOS["videoIds"]:
        return f"videoId bloqueado {vid}"
    texto = " | ".join(str(rec.get(k) or "") for k in ("artist", "title", "channelTitle", "album"))
    for ex in _FUNADOS["excepciones"]:
        texto = ex.sub(" ", texto)
    for nombre, rx in _FUNADOS["reglas"]:
        if rx.search(texto):
            return nombre
    return None


def ahora() -> datetime:
    return datetime.now(TZ)


def stamp() -> str:
    return ahora().strftime("%Y-%m-%d %H:%M") + " hora Brisbane (Australia/Brisbane)"


def app_support() -> Path:
    APP_SUPPORT.mkdir(parents=True, exist_ok=True)
    return APP_SUPPORT


def logs_dir() -> Path:
    d = _dd() / "Logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def drive_listas() -> Path | None:
    """Carpeta 🎵 Listas De Música en el Drive sincronizado, si está montado."""
    candidatos = [
        Path.home() / "Drive/🤖 Grok Bot/🎵 Listas De Música",
        Path.home() / "Drive/Mi unidad/🤖 Grok Bot/🎵 Listas De Música",
        Path("/workspace/Drive/🤖 Grok Bot/🎵 Listas De Música"),
        Path.home() / "Library/CloudStorage/GoogleDrive-giancaaussie@gmail.com/My Drive/🤖 Grok Bot/🎵 Listas De Música",
        Path.home() / "Google Drive/🤖 Grok Bot/🎵 Listas De Música",
        Path.home() / "Google Drive/My Drive/🤖 Grok Bot/🎵 Listas De Música",
    ]
    for p in candidatos:
        if p.is_dir():
            return p
    # búsqueda corta por el folder de CloudStorage
    cloud = Path.home() / "Library/CloudStorage"
    if cloud.is_dir():
        # En este Mac la carpeta se llama «Mi unidad» (Drive en español), no «My Drive».
        for patron in ("GoogleDrive-*/My Drive/🤖 Grok Bot/🎵 Listas De Música",
                       "GoogleDrive-*/Mi unidad/🤖 Grok Bot/🎵 Listas De Música"):
            for p in cloud.glob(patron):
                if p.is_dir():
                    return p
    return None


def rutas_salida() -> list[Path]:
    """Dónde se escriben el registro y los pendientes (local + Drive si hay)."""
    rutas = [app_support()]
    d = drive_listas()
    if d:
        rutas.append(d)
    return rutas


def _escribir_un_archivo(dest: Path, texto: str, append: bool = False, intentos: int = 1) -> None:
    """Escribe un archivo; reintenta en Errno 11/16/35 (deadlock/busy de Drive)."""
    import errno as _errno
    import time as _time
    dest.parent.mkdir(parents=True, exist_ok=True)
    ultimo_err: OSError | None = None
    for i in range(max(1, intentos)):
        try:
            if append:
                with dest.open("a", encoding="utf-8") as fh:
                    fh.write(texto)
            else:
                tmp = dest.with_name(f".~{dest.name}.__wtmp__")
                tmp.write_text(texto, encoding="utf-8")
                tmp.replace(dest)
            return
        except OSError as e:
            ultimo_err = e
            transitorio = e.errno in {_errno.EAGAIN, _errno.EDEADLK, getattr(_errno, "EBUSY", 16), 11}
            if transitorio and i + 1 < intentos:
                _time.sleep(1.5 * (i + 1))
                continue
            raise
    if ultimo_err:
        raise ultimo_err


def escribir_en_salidas(nombre: str, texto: str, append: bool = False) -> Path:
    """Escribe primero en local (Application Support) y después en Drive, con reintento."""
    local = app_support() / nombre
    _escribir_un_archivo(local, texto, append, intentos=1)
    ultimo = local
    for carpeta in rutas_salida():
        dest = carpeta / nombre
        if dest.resolve() == local.resolve():
            continue
        try:
            _escribir_un_archivo(dest, texto, append, intentos=3)
            ultimo = dest
        except OSError as e:
            # El original local ya quedó; un deadlock de Drive no tumba la corrida.
            print(f"  ⚠️ no pude escribir {nombre} en {carpeta}: {e}", flush=True)
    return ultimo


AUTOCHEQUEO_NOMBRE = "📋 Autochequeo Del Plan.txt"



def ids_autochequeo_conocidos() -> set[str]:
    """videoIds marcados a propósito (conciertos, 432Hz, mixes) para que el autochequeo no los flaggee."""
    p = app_support() / "autochequeo_conocidos.json"
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    items = data.get("items") if isinstance(data, dict) else data
    out: set[str] = set()
    for it in items or []:
        if isinstance(it, str) and it:
            out.add(it)
        elif isinstance(it, dict) and it.get("videoId"):
            out.add(str(it["videoId"]))
    return out


def autochequeo_plan(tracks: list[dict], plan: list[dict], resultado: dict, music: Path) -> dict:
    """Último paso del armado: cada canción única de YTM tiene que quedar explicada.

    Estados válidos: en el Mac (cruce o existe_local), en el plan, la misma canción con otro
    videoId (en el plan o en el Mac), subida propia, no disponible, solo To Check (no se baja).
    Lo que quede sin explicar se anota en «📋 Autochequeo Del Plan.txt» (carpeta del script y Drive).
    """
    to_check = set(mapeo_generos.ids_sin_descarga())
    plan_ids = {r.get("videoId") for r in plan if r.get("videoId") and not r.get("skipped")}
    ya_ids = {r.get("videoId") for r in plan if r.get("videoId") and r.get("skipped")}
    plan_claves = {clave_cancion(r.get("artist") or "", r.get("title") or "") for r in plan}
    plan_bases: dict[str, list] = {}
    for r in plan:
        for tt in _titulos_candidatos(r.get("artist") or "", r.get("title") or ""):
            plan_bases.setdefault(_base_titulo(tt), []).append(r.get("duration"))

    def _base_en_plan(t: dict) -> bool:
        try:
            dur = float(t.get("duration") or 0)
        except (TypeError, ValueError):
            return False
        for tt in _titulos_candidatos(t.get("artist") or "", t.get("title") or ""):
            b = _base_titulo(tt)
            if len(b.replace(" ", "")) < 6:
                continue
            for d in plan_bases.get(b, []):
                try:
                    if dur and d and abs(float(d) - dur) <= 3:
                        return True
                except (TypeError, ValueError):
                    continue
        return False

    claimed = {(r.get("ytm") or {}).get("videoId") for r in resultado.get("results") or []
               if r.get("marca") in (emp.MARCA_AMBOS, emp.MARCA_MIX)}
    estados: dict[str, int] = {}
    sin_explicar: list[str] = []
    vistos: set[str] = set()
    for t in tracks:
        vid = t.get("videoId") or ""
        if not vid or vid in vistos:
            continue
        vistos.add(vid)
        pids = {p for p in (t.get("playlist_ids") or []) if p not in mapeo_generos.IDS_AUXILIARES_CRUCE}
        if pids and pids <= to_check:
            est = "solo To Check"
        elif t.get("available") is False:
            est = "no disponible"
        elif vid in claimed or vid in ya_ids:
            est = "en el Mac (cruce)"
        elif vid in plan_ids:
            est = "en el plan"
        elif ytm.motivo_subida_propia({"videoId": vid, "artist": t.get("artist"), "title": t.get("title"),
                                       "duration": t.get("duration"), "channelTitle": t.get("channelTitle")}):
            est = "subida propia"
        elif existe_local({"videoId": vid, "artist": t.get("artist") or "", "title": t.get("title") or "",
                           "duration": t.get("duration")}, music):
            est = "en el Mac (otro nombre)"
        elif vid in ids_autochequeo_conocidos():
            est = "conocido / intencional"
        elif clave_cancion(t.get("artist") or "", t.get("title") or "") in plan_claves or _base_en_plan(t):
            est = "misma canción en el plan (otro videoId)"
        else:
            est = "SIN EXPLICAR"
            sin_explicar.append(f"{t.get('artist') or '?'} - {t.get('title') or '?'} [{vid}] · "
                                f"{', '.join(t.get('playlists') or [])} · {t.get('duration') or '?'} s")
        estados[est] = estados.get(est, 0) + 1
    resumen = (f"Autochequeo: {len(vistos)} canciones únicas de YTM · "
               + " · ".join(f"{k} {v}" for k, v in sorted(estados.items(), key=lambda kv: -kv[1])))
    texto = f"{resumen}\n\n" + ("Sin explicar (revisar a mano):\n" + "\n".join(f"- {x}" for x in sin_explicar)
                                if sin_explicar else "✅ Ningún hueco sin explicar.") + "\n"
    texto = f"## {stamp()}\n{texto}"
    rutas = [app_support()]
    d = drive_listas()
    if d:
        rutas.append(d)
    for carpeta in rutas:
        try:
            dest = carpeta / AUTOCHEQUEO_NOMBRE
            tmp = dest.with_name("." + dest.name + ".tmp")
            tmp.write_text(texto, encoding="utf-8")
            tmp.replace(dest)
        except OSError:
            continue
    return {"resumen": resumen, "sin_explicar": sin_explicar, "estados": estados}


def correr_inventario_ytm(timeout: int = 900) -> str:
    """Corre inventario_mac.py (Data API → ytmusic_library.json + inventario_musica.txt/json).

    Si falla o tarda, sigue la corrida normal con la foto anterior. Nunca imprime tokens.
    """
    script = SCRIPT_DIR / "inventario_mac.py"
    if not script.is_file():
        return ""
    try:
        import borrar_retiradas as _br
        _br.guardar_previa()
    except Exception as e:  # noqa: BLE001
        print(f"retiradas: no pude guardar la foto previa ({ytm.sanitizar_error(str(e), 160)})", flush=True)
    try:
        r = subprocess.run([sys.executable, str(script)], cwd=str(app_support()), capture_output=True,
                           text=True, timeout=timeout)
        ultima = ((r.stdout or "").strip().splitlines() or ["(sin salida)"])[-1]
        msg = ytm.sanitizar_error(ultima, 300)
    except subprocess.TimeoutExpired:
        msg = "inventario_mac: se pasó del tiempo; sigue con la foto anterior"
    except OSError as e:
        msg = f"inventario_mac: {ytm.sanitizar_error(str(e), 200)}"
    print(msg, flush=True)
    return msg


def escribir_inventarios(music: Path, mac_rows: list[dict] | None = None,
                         tracks: list[dict] | None = None, fuente: str = "") -> list[Path]:
    """Inventarios vivos (se reescriben en su lugar, sin copias):

    - ytmusic/mac_music_list.txt: todos los audios de ~/Music («./Género/Archivo»).
    - ytmusic/ytmusic_playlists_ytdlp.json: lo que yt-dlp vio en las playlists hoy.
    Se escriben en la carpeta del script y en «🎵 Listas De Música/ytmusic» del Drive del Mac.
    """
    escritos: list[Path] = []
    rutas = [app_support()]
    d = drive_listas()
    if d:
        rutas.append(d / "ytmusic")
    archivos = [p for p in iter_audio(music)] if mac_rows is None else [Path(r["path"]) for r in mac_rows if r.get("origen") != "downloads"]
    lista = "\n".join("./" + str(p.relative_to(music)) for p in sorted(archivos) if str(p).startswith(str(music))) + "\n"
    snap = None
    if tracks is not None:
        snap = json.dumps({"generated": ahora().isoformat(), "fuente": fuente, "tracks": tracks}, ensure_ascii=False)
    for carpeta in rutas:
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            for nombre, texto in (("mac_music_list.txt", lista), ("ytmusic_playlists_ytdlp.json", snap)):
                if texto is None:
                    continue
                dest = carpeta / nombre
                tmp = dest.with_name(dest.name + ".tmp")
                tmp.write_text(texto, encoding="utf-8")
                tmp.replace(dest)
                escritos.append(dest)
        except OSError:
            continue
    return escritos


def notificar(cuerpo: str) -> None:
    if sys.platform != "darwin":
        return
    # osascript con argv para no romper si hay comillas en el texto.
    script = 'on run argv\n display notification (item 2 of argv) with title (item 1 of argv)\nend run'
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", script, "Neo 🌀 Música", cuerpo],
            check=False, capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def parsear_nombre(path: Path) -> tuple[str, str]:
    """Artista y título según el nombre de archivo «Artista - Título»."""
    stem = path.stem
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        return a.strip(), t.strip()
    return "", stem


def _es_audio(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix.lower() not in EXTENSIONES_AUDIO:
        return False
    if path.name.startswith(".~") or ".__" in path.name or path.name.startswith("."):
        return False
    return True


def _saltar_parte(part: str) -> bool:
    return (
        part.startswith(".")
        or part in CARPETAS_IGNORADAS
        or part in CARPETAS_INTERNAS_MUSIC
        or part.endswith(".musiclibrary")
    )


def iter_audio(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    out: list[Path] = []
    # os.walk podando carpetas saltadas: rglob entraba igual a ~/Music/Music y se colgaba (Vishva 20 nov)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _saltar_parte(d) and not (d == "Music" and Path(dirpath) == root)]
        for fn in filenames:
            path = Path(dirpath) / fn
            if _es_audio(path):
                out.append(path)
    return sorted(out)


def fila_de_archivo(path: Path, folder: str, origen: str, cache: dict | None = None) -> dict:
    parsed_artist, parsed_title = parsear_nombre(path)
    if cache is not None:
        c = _entrada_indice(path, cache)
        artist = c[2] or parsed_artist
        title = c[3] or parsed_title
        album, album_artist, genre = (c[6] if len(c) > 6 else ""), (c[7] if len(c) > 7 else ""), (c[8] if len(c) > 8 else "")
        bit_rate = c[9] if len(c) > 9 else ""
        has_cover = bool(c[10]) if len(c) > 10 else False
        duration, video_id = c[4], (c[5] or "")
    else:
        tags = ytm.ffprobe_tags(path)
        artist = tags.get("artist") or parsed_artist
        title = tags.get("title") or parsed_title
        album = tags.get("album") or ""
        album_artist = tags.get("album_artist") or ""
        genre = tags.get("genre") or ""
        bit_rate = tags.get("bit_rate") or ""
        has_cover = bool(tags.get("has_cover"))
        duration, video_id = tags.get("duration"), tags.get("videoId") or ""
    return {
        "path": str(path),
        "folder": folder,
        "file": path.name,
        "origen": origen,
        "title": title,
        "artist": artist,
        "parsed_title": parsed_title,
        "parsed_artist": parsed_artist,
        "album": album,
        "album_artist": album_artist,
        "genre": genre,
        "duration": duration,
        "bit_rate": bit_rate,
        "has_cover": has_cover,
        "videoId": video_id,
    }


def escanear_mac(music: Path, extra_roots: list[Path] | None = None) -> list[dict]:
    """Escanea toda ~/Music (cualquier carpeta) y, si se pide, ~/Downloads.

    Las carpetas internas de Music.app y Audio Music Apps/GarageBand se omiten.
    Lo de Downloads solo sirve para no volver a bajar algo que ya está ahí;
    no cuenta como «solo Mac» para subir a YouTube Music.
    """
    global _IDX_LISTO
    filas: list[dict] = []
    cache = _leer_cache_indice()
    if not _IDX:
        _IDX.update({"claves": {}, "titulos": {}, "vids": {}, "por_dur": {}, "vids_rev": {}})
    if music.is_dir():
        pref = _nfc(str(music))
        for path in iter_audio(music):
            try:
                folder = path.relative_to(music).parts[0] if path.parent != music else "(raíz)"
            except ValueError:
                folder = path.parent.name
            fila = fila_de_archivo(path, folder, "music", cache)
            filas.append(fila)
            _indice_agregar(
                path, fila.get("artist") or "", fila.get("title") or "",
                fila.get("duration"), fila.get("videoId") or "",
            )
        music_cache = {k: v for k, v in cache.items() if k == pref or k.startswith(pref + "/")}
        _guardar_cache_indice(music_cache)
        _IDX_LISTO = True
    for root in extra_roots or []:
        if not root.is_dir():
            continue
        for path in iter_audio(root):
            try:
                rel = path.relative_to(root)
                folder = f"Downloads/{rel.parts[0]}" if len(rel.parts) > 1 else "Downloads"
            except ValueError:
                folder = "Downloads"
            filas.append(fila_de_archivo(path, folder, "downloads", cache))
    return filas


def snapshot_ytm_paths() -> list[Path]:
    d = drive_listas()
    return [
        app_support() / "ytmusic_library.json",
        Path("/workspace/_tmp/neo/ytmusic_library.json"),
        *( [d / "ytmusic_library.json", d / "ytmusic" / "ytmusic_library.json"] if d else [] ),
        Path("/workspace/Drive/🤖 Grok Bot/🎵 Listas De Música/ytmusic/inventario_musica.json"),
    ]


def cargar_snapshot() -> dict | None:
    for p in snapshot_ytm_paths():
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and (data.get("playlists") or data.get("tracks")):
                data["_snapshot_path"] = str(p)
                return data
    return None


def listar_ytm(browser: str | None, usar_snapshot: bool) -> tuple[list[dict], str]:
    """Devuelve (tracks con playlist_ids, fuente)."""
    if not usar_snapshot:
        tracks: dict[str, dict] = {}
        errores: list[str] = []
        # Nunca incluye 🔎 To Check (PLAYLISTS_SIN_DESCARGA).
        ids = mapeo_generos.ids_para_descarga()
        for pid in ids:
            nombre = (mapeo_generos.PLAYLISTS_GENERO.get(pid) or (mapeo_generos.PLAYLISTS_ESPECIALES.get(pid), ""))[0]
            try:
                items = ytm.listar_playlist(pid, browser)
            except Exception as e:  # noqa: BLE001
                errores.append(f"{nombre or pid}: {e}")
                continue
            for t in items:
                vid = t.get("videoId") or ""
                if not vid:
                    continue
                rec = tracks.setdefault(vid, {**t, "playlist_ids": []})
                if pid not in rec["playlist_ids"]:
                    rec["playlist_ids"].append(pid)
                rec.setdefault("playlists", [])
                if nombre and nombre not in rec["playlists"]:
                    rec["playlists"].append(nombre)
        if tracks and errores:
            # Playlists que yt-dlp no puede listar (p. ej. Rolling Sets: «The playlist
            # does not exist»): se completan con la foto de la Data API (inventario_mac.py, de hoy).
            snap = cargar_snapshot()
            fallidas = [pid for pid in ids if any(pid in e or (mapeo_generos.PLAYLISTS_GENERO.get(pid) or
                        (mapeo_generos.PLAYLISTS_ESPECIALES.get(pid), ""))[0] in e for e in errores)]
            rellenas = []
            for pl in (snap or {}).get("playlists") or []:
                pid = pl.get("playlistId") or ""
                if pid not in fallidas:
                    continue
                nombre = pl.get("name") or ""
                for t in pl.get("tracks") or []:
                    vid = t.get("videoId") or ""
                    if not vid or t.get("available") is False:
                        continue
                    rec = tracks.setdefault(vid, {**t, "playlist_ids": [], "playlists": []})
                    if pid not in rec["playlist_ids"]:
                        rec["playlist_ids"].append(pid)
                    rec.setdefault("playlists", [])
                    if nombre and nombre not in rec["playlists"]:
                        rec["playlists"].append(nombre)
                rellenas.append(nombre or pid)
            if rellenas and len(rellenas) == len(fallidas):
                return list(tracks.values()), "yt-dlp + Data API para " + ", ".join(rellenas)
        if tracks and not errores:
            return list(tracks.values()), "yt-dlp (playlists vivas)"
        if tracks and errores:
            return list(tracks.values()), "yt-dlp (parcial: " + "; ".join(errores[:4]) + ")"
        # si falló todo, cae al snapshot
        last_err = "; ".join(errores[:4]) if errores else "sin temas"
        snap = cargar_snapshot()
        if snap:
            return tracks_de_snapshot(snap), f"snapshot (yt-dlp falló: {last_err})"
        raise RuntimeError(f"No pude listar YouTube Music: {last_err}")
    snap = cargar_snapshot()
    if not snap:
        raise RuntimeError("No hay snapshot de YouTube Music y se pidió no listar en vivo.")
    return tracks_de_snapshot(snap), f"snapshot {snap.get('_snapshot_path')}"


def tracks_de_snapshot(snap: dict) -> list[dict]:
    by_id: dict[str, dict] = {}
    for pl in snap.get("playlists") or []:
        pid = pl.get("playlistId") or pl.get("id") or ""
        nombre = pl.get("name") or pl.get("title") or ""
        for t in pl.get("tracks") or []:
            vid = t.get("videoId") or ""
            if not vid or t.get("available") is False:
                continue
            rec = by_id.setdefault(vid, {**t, "playlist_ids": [], "playlists": []})
            if pid and pid not in rec["playlist_ids"]:
                rec["playlist_ids"].append(pid)
            if nombre and nombre not in rec["playlists"]:
                rec["playlists"].append(nombre)
    return list(by_id.values())


def indice_mac(mac_rows: list[dict]):
    """Índice por título, núcleo, artista+duración, stem y videoId."""
    by_title: dict[str, list[dict]] = {}
    by_nucleo: dict[str, list[dict]] = {}
    by_artist_dur: dict[tuple[str, int], list[dict]] = {}
    by_stem: dict[str, Path] = {}
    by_stem_row: dict[str, dict] = {}
    by_path: dict[str, dict] = {}
    by_vid: dict[str, list] = {}
    for row in mac_rows:
        path = row.get("path") or ""
        if path:
            stem = Path(row.get("file") or path).stem.casefold()
            by_stem.setdefault(stem, Path(path))
            by_stem_row.setdefault(stem, row)
            by_path.setdefault(path, row)
        vid = (row.get("videoId") or "").strip()
        if vid and path:
            lista = by_vid.setdefault(vid, [])
            if Path(path) not in lista and str(path) not in {str(x) for x in lista}:
                lista.append(Path(path))
        variants = emp.title_variants(row.get("title") or "", row.get("artist") or "")
        variants |= emp.title_variants(row.get("parsed_title") or "", row.get("parsed_artist") or "")
        for v in variants:
            if v:
                by_title.setdefault(v, []).append(row)
        for raw in (row.get("title"), row.get("parsed_title"), Path(path).stem if path else ""):
            n = emp.nucleo_titulo(emp.drop_artist_prefix(raw or "", row.get("artist") or "") or (raw or ""))
            if n:
                by_nucleo.setdefault(n, []).append(row)
        dur = row.get("duration")
        if dur is not None:
            keyd = int(round(float(dur)))
            arts = emp.artist_parts(row.get("artist") or "") | emp.artist_parts(row.get("parsed_artist") or "")
            lead = emp.leading_artist(row.get("title") or "")
            if lead:
                arts |= emp.artist_parts(lead)
            for a in arts:
                by_artist_dur.setdefault((a, keyd), []).append(row)
    return {
        "by_title": by_title,
        "by_nucleo": by_nucleo,
        "by_artist_dur": by_artist_dur,
        "by_stem": by_stem,
        "by_stem_row": by_stem_row,
        "by_path": by_path,
        "by_vid": by_vid,
    }


def existe_en_mac(
    artist: str,
    title: str,
    duration: float | None,
    by_title: dict,
    by_stem: dict,
    dest_dir: Path | None = None,
    video_id: str = "",
    by_vid: dict | None = None,
    revisar_extra: list | None = None,
    channel_title: str = "",
    idx: dict | None = None,
) -> Path | None:
    """Busca un archivo ya existente por videoId, título+artista o título+duración.

    El mismo nombre de archivo no basta: también tiene que calzar la duración
    y la marca de versión (Tiny Desk, en vivo, extended, etc.).
    Sin marca distinta, hasta 40 s cuenta como la misma canción.
    Mira toda ~/Music y ~/Downloads (no solo la carpeta de género de destino).
    """
    vid = (video_id or "").strip()
    hallado = buscar_por_videoid(vid, artist, title, duration, channel_title, by_vid=by_vid)
    if hallado:
        return hallado
    if not title and not artist:
        return None
    cands: list[dict] = []
    seen: set[str] = set()

    def _add_rows(rows) -> None:
        for row in rows or []:
            p = row.get("path") or ""
            if p and p not in seen:
                seen.add(p)
                cands.append(row)

    # Mismo stem o archivo: se suma como candidato y se verifica duración/versión abajo.
    if title:
        stem = Path(ytm.nombre_archivo(artist, title)).stem.casefold()
        if stem in by_stem:
            row = (idx or {}).get("by_stem_row", {}).get(stem)
            if row:
                _add_rows([row])
            else:
                _add_rows([{"path": str(by_stem[stem]), "title": title, "artist": artist,
                            "duration": None, "album": ""}])
    if dest_dir and title:
        existing = ytm.ya_existe(dest_dir, Path(ytm.nombre_archivo(artist, title)).stem)
        if existing:
            row = None
            if idx:
                row = (idx.get("by_path") or {}).get(str(existing))
            if row:
                _add_rows([row])
            else:
                _add_rows([{"path": str(existing), "title": title, "artist": artist,
                            "duration": None, "album": ""}])

    for v in emp.title_variants(title, artist):
        _add_rows(by_title.get(v, []))
    nucleo = emp.nucleo_titulo(emp.drop_artist_prefix(title, artist) or title)
    if nucleo:
        if idx:
            _add_rows(idx.get("by_nucleo", {}).get(nucleo, []))
        _add_rows(by_title.get(nucleo, []))
    # Artista (o el del título «Artista - Canción») + duración hasta ±40 s.
    if idx and duration is not None:
        d0 = int(round(float(duration)))
        arts = emp.artist_parts(artist) | emp.artist_parts(emp.leading_artist(title))
        for a in arts:
            if emp.is_generic_channel(a):
                continue
            tol = int(round(DUR_MISMA_SIN_VERSION))
            for dd in range(d0 - tol, d0 + tol + 1):
                _add_rows(idx.get("by_artist_dur", {}).get((a, dd), []))
    best: Path | None = None
    best_conf = 0.0
    best_review: tuple[Path, dict, dict] | None = None
    for row in cands:
        info = emp._score_pair(
            {
                "title": row.get("title") or "",
                "artist": row.get("artist") or "",
                "parsed_title": row.get("parsed_title") or "",
                "parsed_artist": row.get("parsed_artist") or "",
                "duration": row.get("duration"),
                "album": row.get("album") or "",
                "videoId": row.get("videoId") or "",
            },
            {"title": title, "artist": artist, "duration": duration, "channelTitle": channel_title or "", "videoId": video_id},
        )
        if not info:
            continue
        path = row.get("path") or ""
        if not path:
            continue
        if info.get("kind") == "revisar":
            # Solo bloquea si es la misma grabación (±10 s) o un caso
            # de 10-40 s sin marca de versión (queda en Por Revisar, no se baja).
            # Live / Tiny Desk / extended no bloquean la de estudio.
            sim = info.get("title_sim", 0)
            ov = info.get("artist_overlap", 0)
            dur = info.get("duration")
            mac_d, ytm_d = row.get("duration"), duration
            delta = abs(float(mac_d) - float(ytm_d)) if mac_d is not None and ytm_d is not None else None
            misma = dur == "match" and (sim >= 0.86 and ov >= 0.34 or sim >= 0.95)
            if (
                not misma
                and dur in {"off", "conflict"}
                and delta is not None
                and emp.DUR_OK < delta <= DUR_MISMA_SIN_VERSION
                and sim >= 0.95
            ):
                misma = True
            if misma:
                if best_review is None or info.get("confidence", 0) > best_review[1].get("confidence", 0):
                    best_review = (Path(path), info, row)
            continue
        if info.get("confidence", 0) >= 0.86:
            if info["confidence"] > best_conf:
                best_conf = info["confidence"]
                best = Path(path)
    # Si las marcas de versión no coinciden (Tiny Desk, en vivo, extended),
    # no se bloquea la descarga: son grabaciones distintas.
    if best and artista_ok_si_corto(artist, title, duration, best, channel_title=channel_title):
        return best
    if best_review:
        path, info, row = best_review
        if revisar_extra is not None:
            revisar_extra.append({
                "mac_path": str(path),
                "mac_folder": row.get("folder") or Path(path).parent.name,
                "mac_artist": row.get("artist") or "",
                "mac_title": row.get("title") or "",
                "mac_duration": row.get("duration"),
                "ytm_videoId": video_id,
                "ytm_artist": artist,
                "ytm_title": title,
                "ytm_duration": duration,
                "reason": (info.get("reason") or "posible duplicado; no se descarga") + " (guardia anti-duplicado)",
                "confidence": info.get("confidence"),
                "title_sim": info.get("title_sim"),
                "duration_signal": info.get("duration"),
            })
        if artista_ok_si_corto(artist, title, duration, path, loc_artist=row.get("artist") or "", loc_title=row.get("title") or "", channel_title=channel_title):
            return path
        return None
    fuzzy = buscar_fuzzy_local(artist, title, duration, video_id, channel_title)
    if fuzzy:
        return fuzzy
    return None


def existe_titulo_duracion(mac_rows: list[dict], title: str, duration: float | None) -> Path | None:
    """Compatibilidad: busca por título normalizado y duración (hasta ±40 s) en toda la biblioteca."""
    if not title:
        return None
    idx = indice_mac(mac_rows)
    by_title, by_stem, by_vid = idx["by_title"], idx["by_stem"], idx["by_vid"]
    return existe_en_mac("", title, duration, by_title, by_stem, by_vid=by_vid, idx=idx)



def _marcas_version(title: str) -> frozenset[str]:
    """Marcas que distinguen grabaciones (Tiny Desk, live, lofi, remix, extended, vol:…)."""
    tags = emp.version_words(title or "") | emp.raw_version_tags(title or "")
    # «Album V» / Album Version no es marca distintiva: suele ser la de estudio.
    return frozenset(
        x for x in tags
        if (x in emp.VERSION_DISTINTIVA or x.startswith("vol:") or x == "tinydesk")
        and x not in {"albumv"}
    )


def clave_cancion(artist: str, title: str) -> str:
    """Clave para no listar dos veces la misma canción (artista + título núcleo).

    Remix, lofi, live, Tiny Desk, extended, etc. sí se distinguen.
    """
    art = (artist or "").strip()
    lead = emp.leading_artist(title or "")
    if emp.is_generic_channel(art) and lead:
        art = lead
    nucleo = emp.nucleo_titulo(title or "")
    vers = ",".join(sorted(_marcas_version(title or "")))
    return f"{emp.normalize(art)}|{nucleo}|{vers}"


# Marcas que, en el cruce difuso, distinguen estudio de otra grabación.
# «tribute» y el relleno Official/Audio no entran: son ruido del título.
# «lofi» sí: una versión Lo-Fi no es la de estudio. Las partes (part/parte/pt N)
# distinguen recortes de un concierto o de una compilación.
_MARCAS_FUZZY = frozenset({
    "live", "remix", "tinydesk", "acoustic", "extended", "unplugged", "lofi",
})
_PART_RE = re.compile(
    r"\b(?:part(?:e|es)?|pts?|pt)\.?\s*(?:#\s*)?(\d+|[ivxlcdm]{1,6})\b",
    re.I,
)
_RUIDO_FRASES_RE = re.compile(
    r"\b("
    r"(?:official|oficial)(?:\s+\w+)?"
    r"|music\s+video|lyric[s]?\s+video|visualizer"
    r"|provided\s+to\s+youtube"
    r"|tribute(?:\s+album)?|full\s+album"
    r"|lo[\s\-]?fi"
    r"|(?:official\s+)?(?:audio|video|vídeo|visualizer)"
    r"|lyrics?|letra"
    r"|youtube|topic"
    r"|hd|hq|4k"
    r"|album\s+v(?:ersion)?"
    r")\b",
    re.I,
)
_STOP_TITULO = frozenset({
    "el", "la", "los", "las", "the", "a", "an", "de", "del", "y", "and", "or",
    "of", "en", "un", "una", "und", "et", "da", "di", "le", "les", "des",
    "i", "me", "my", "you", "your", "all",
})
_STOP_ARTISTA = frozenset({
    "the", "el", "la", "los", "las", "a", "an", "and", "y", "et", "und",
    "feat", "ft", "featuring", "with", "con", "dj",
})
_TITULOS_CORTOS_GENERICOS = frozenset({
    "one", "sol", "time", "waves", "yeti", "girl", "23", "hands", "intro",
    "outro", "interlude", "untitled", "tema", "track",
}) | {x for x in getattr(emp, "TITULOS_GENERICOS", set())}
_FEAT_EN_TITULO_RE = re.compile(
    r"[\(\[]\s*(?:feat\.?|ft\.?|featuring|con|with)\s+([^)\]]+)[)\]]",
    re.I,
)
_SPLIT_COLAB_RE = re.compile(
    r"\s*(?:&|/|;)\s*|\s+(?:feat\.?|ft\.?|featuring|with|con)\s+|\s+y\s+|\s+and\s+",
    re.I,
)

_ALIAS: dict[str, str] = {}
_ALIAS_REV: dict[str, set[str]] = {}
_ALIAS_CARGADO = False
_ALIAS_SUCIO = False


def _ruta_alias() -> Path:
    env = (os.environ.get("NEO_ALIAS_VIDEOID") or "").strip()
    return Path(env) if env else (app_support() / ALIAS_VIDEOID_NOMBRE)


def cargar_alias(ruta: Path | None = None) -> dict[str, str]:
    """Carga alias_videoid.json (y la semilla) a memoria. Idempotente."""
    global _ALIAS_CARGADO
    if not _ALIAS_CARGADO or ruta is not None:
        _ALIAS.clear()
        _ALIAS_REV.clear()
        for src, dst in ALIAS_VIDEOID_SEMILLA.items():
            _alias_poner(src, dst, sucio=False)
        dest = ruta or _ruta_alias()
        try:
            data = json.loads(dest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            for src, dst in data.items():
                if isinstance(src, str) and isinstance(dst, str) and src.strip() and dst.strip():
                    _alias_poner(src.strip(), dst.strip(), sucio=False)
        _ALIAS_CARGADO = True
    return dict(_ALIAS)


def _alias_poner(src: str, dst: str, sucio: bool = True) -> None:
    global _ALIAS_SUCIO
    src, dst = (src or "").strip(), (dst or "").strip()
    if not src or not dst or src == dst:
        return
    prev = _ALIAS.get(src)
    _ALIAS[src] = dst
    _ALIAS_REV.setdefault(dst, set()).add(src)
    if prev and prev != dst:
        bag = _ALIAS_REV.get(prev)
        if bag:
            bag.discard(src)
            if not bag:
                _ALIAS_REV.pop(prev, None)
    if sucio:
        _ALIAS_SUCIO = True


def ids_subidas_canonicos() -> set[str]:
    """videoIds de subidas propias vigentes (canciones menos id viejos de reemplazadas)."""
    ruta = app_support() / "subidas_propias.json"
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    filas = data.get("canciones") if isinstance(data, dict) else data
    ids = {c["videoId"] for c in (filas or [])
           if isinstance(c, dict) and isinstance(c.get("videoId"), str) and len(c["videoId"]) == 11}
    reempl = data.get("reemplazadas") if isinstance(data, dict) else {}
    if isinstance(reempl, dict):
        ids -= set(reempl)
        ids |= {v.get("nuevo") for v in reempl.values()
                if isinstance(v, dict) and isinstance(v.get("nuevo"), str) and len(v["nuevo"]) == 11}
    return ids


def registrar_alias(src: str, dst: str) -> None:
    """Registra src → dst. Si src es una subida propia vigente, el canónico es esa subida:
    se invierte el alias (id ajeno → subida) para no perder el match con lo subido."""
    cargar_alias()
    src, dst = (src or "").strip(), (dst or "").strip()
    if not src or not dst or src == dst:
        return
    propias = ids_subidas_canonicos()
    if src in propias and dst not in propias:
        src, dst = dst, src
    _alias_poner(src, dst, sucio=True)
    if dst in propias and _ALIAS.get(dst) and _ALIAS[dst] != dst:
        borrar_alias(dst)


def _id_duplicado_en_otro_genero(video_id: str, dest_folder: str, except_path: Path | None = None) -> Path | None:
    """Si el id ya está en otra carpeta de género (no Rolling Sets), devuelve esa ruta."""
    vid = (video_id or "").strip()
    if not vid:
        return None
    dest_esp = ytm.es_carpeta_especial_match(dest_folder or "")
    except_n = _nfc(str(except_path)) if except_path else ""
    idx = _IDX or {}
    rutas = list((idx.get("vids") or {}).get(vid) or [])
    # también equivalentes? no: el duplicado es el mismo id exacto en dos géneros
    for sp in rutas:
        q = Path(sp)
        if except_n and _nfc(str(q)) == except_n:
            continue
        if not q.is_file():
            continue
        fo = ytm.carpeta_inmediata(q)
        if ytm.es_carpeta_especial_match(fo) or dest_esp:
            continue
        # las dos son de género y no son la misma carpeta
        if (fo or "") != (dest_folder or "") and not ytm.es_carpeta_especial_match(dest_folder or ""):
            # compare without emoji
            def _clave(s):
                s = _nfc(s or "")
                for pre in ("🎴 ", "🪷 ", "🎧 ", "🚪 ", "⚡ ", "🧯 ", "🌕 ", "🏞 ", "🌙 ", "📼 ", "🎤 ", "🌴 ", "🎸 ", "🌞 ", "🌃 ", "🧢 ", "🎪 "):
                    if s.startswith(pre):
                        s = s[len(pre):]
                return s
            if _clave(fo) != _clave(dest_folder):
                return q
    return None


def aplicar_match_id_local(path: Path | str | None, video_id: str, rec: dict | None = None, dry: bool = False) -> dict:
    """Si el archivo no tiene el comment exacto del videoId actual de YTM, lo reescribe y lo anota.

    El alias viejo → nuevo queda registrado. No se toca el archivo en dry-run.
    """
    out: dict = {"cambio": False}
    if not path or not video_id:
        return out
    path = Path(path)
    if not path.is_file():
        return out
    loc = ytm.video_id_de_tags(ytm.ffprobe_tags(path)) or _video_id_de_path(path)
    comment = (ytm.ffprobe_tags(path).get("comment") or "").strip()
    if ytm.comment_es_exacto(comment, video_id):
        return out
    if dry:
        out["cambio"] = True
        out["antes"] = comment
        out["despues"] = ytm.comment_ytm(video_id)
        if rec is not None:
            rec["match_id_actualizado"] = f"{comment or loc or 'sin id'} → ytm:{video_id} (dry)"
        return out
    try:
        res = ytm.reescribir_comment_ytm(path, video_id, motivo="id actual de la lista YTM")
    except Exception as e:  # noqa: BLE001
        if rec is not None:
            rec["error"] = (rec.get("error") or "") + f" · no pude actualizar el match ID: {e}"
        return {"cambio": False, "error": str(e)}
    if loc and loc != video_id:
        registrar_alias(loc, video_id)
    if rec is not None and res.get("cambio"):
        rec["match_id_actualizado"] = f"{res.get('antes') or loc} → {res.get('despues')}"
        rec["alias_de"] = video_id
    return res



def borrar_alias(src: str) -> None:
    """Saca un alias que ya no calza con las reglas actuales."""
    global _ALIAS_SUCIO
    cargar_alias()
    src = (src or "").strip()
    dst = _ALIAS.pop(src, None)
    if not dst:
        return
    bag = _ALIAS_REV.get(dst)
    if bag:
        bag.discard(src)
        if not bag:
            _ALIAS_REV.pop(dst, None)
    _ALIAS_SUCIO = True


def guardar_alias(ruta: Path | None = None) -> Path | None:
    """Escribe alias_videoid.json si hubo cambios. No pisa si no se puede escribir."""
    global _ALIAS_SUCIO
    cargar_alias()
    dest = ruta or _ruta_alias()
    if not _ALIAS_SUCIO and dest.is_file():
        return dest
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        payload = dict(ALIAS_VIDEOID_SEMILLA)
        payload.update(_ALIAS)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(dest)
        _ALIAS_SUCIO = False
        return dest
    except OSError:
        return None


def canon_videoid(vid: str) -> str:
    """Sigue la cadena de alias hasta el videoId canónico."""
    cargar_alias()
    cur = (vid or "").strip()
    vistos: set[str] = set()
    while cur and cur in _ALIAS and cur not in vistos:
        vistos.add(cur)
        cur = _ALIAS[cur]
    return cur or (vid or "").strip()


def ids_equivalentes(vid: str) -> set[str]:
    """videoId + canónico + todos los que apuntan al mismo canónico."""
    cargar_alias()
    vid = (vid or "").strip()
    if not vid:
        return set()
    c = canon_videoid(vid)
    out = {vid, c}
    out |= set(_ALIAS_REV.get(c) or ())
    # también los que apuntan a vid si vid no era el canónico
    out |= set(_ALIAS_REV.get(vid) or ())
    return {x for x in out if x}


def _norm_artista(s: str) -> str:
    """Minúsculas, sin tildes, sin the/feat/&/y/and, sin signos."""
    s = emp.strip_accents(s or "").lower()
    s = s.replace("&", " ").replace("+", " ")
    s = re.sub(r"\b(?:feat\.?|ft\.?|featuring)\b.*$", " ", s, flags=re.I)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    toks = [x for x in s.split() if x and x not in _STOP_ARTISTA]
    return " ".join(toks)


def _partes_colab(s: str) -> list[str]:
    """Partes de una lista de colaboradores. No parte «Tyler, The Creator» en dos."""
    raw = (s or "").strip()
    if not raw:
        return []
    # «Tyler, The Creator» / «Earth, Wind & Fire»: la coma delante de the/a/an no corta.
    suave = re.sub(r",\s+(the|a|an|el|la)\s+", r" \1 ", raw, flags=re.I)
    partes = [raw, suave]
    for trozo in _SPLIT_COLAB_RE.split(suave):
        trozo = trozo.strip(" ,")
        if trozo:
            partes.append(trozo)
            # También cortar listas tipo «Jay Rock, Kendrick Lamar»
            if "," in trozo and not re.search(r",\s+(the|a|an|el|la)\b", trozo, re.I):
                partes.extend(x.strip() for x in trozo.split(",") if x.strip())
    vistos: set[str] = set()
    out: list[str] = []
    for x in partes:
        k = _norm_artista(x)
        if k and k not in vistos:
            vistos.add(k)
            out.append(x)
    return out


def _nombres_artista(artist: str, title: str = "", canal: str = "") -> list[str]:
    """Artista, canal, colaboradores y los que vienen en el título (feat./con)."""
    nombres: list[str] = []
    for raw in (artist, canal):
        if raw and raw.strip():
            nombres.extend(_partes_colab(raw))
    lead = emp.leading_artist(title or "")
    if lead:
        nombres.extend(_partes_colab(lead))
    for m in _FEAT_EN_TITULO_RE.finditer(title or ""):
        nombres.extend(_partes_colab(m.group(1) or ""))
    vistos: set[str] = set()
    out: list[str] = []
    for x in nombres:
        k = _norm_artista(x)
        if k and k not in vistos:
            vistos.add(k)
            out.append(x)
    return out


def artistas_parecidos(a: str, b: str, title_a: str = "", title_b: str = "",
                       canal_a: str = "", canal_b: str = "",
                       umbral: float = ARTISTA_SIM_UMBRAL) -> bool:
    """True si los artistas se parecen lo suficiente (umbral ~0.8), no letra por letra.

    Sirve «Spinetta» vs «Luis Alberto Spinetta», «Tyler, The Creator» vs
    «Tyler the Creator», «Beyoncé» vs «Beyonce», o el principal vs una lista con feat.
    No junta «DJ Transe» con «Puma Blue».
    """
    nombres_a = _nombres_artista(a, title_a, canal_a)
    nombres_b = _nombres_artista(b, title_b, canal_b)
    if not nombres_a or not nombres_b:
        return False
    norms_a = [_norm_artista(x) for x in nombres_a]
    norms_b = [_norm_artista(x) for x in nombres_b]
    for na in norms_a:
        if not na:
            continue
        ta = set(na.split())
        for nb in norms_b:
            if not nb:
                continue
            if na == nb:
                return True
            # Un nombre contenido en el otro («spinetta» en «luis alberto spinetta»).
            if (na in nb or nb in na) and min(len(na), len(nb)) >= 4:
                return True
            tb = set(nb.split())
            if ta and tb:
                if ta <= tb or tb <= ta:
                    return True
                jac = len(ta & tb) / len(ta | tb)
                if jac >= umbral:
                    return True
            if SequenceMatcher(None, na, nb).ratio() >= umbral:
                return True
    return False


def _titulo_corto_o_generico(tokens: frozenset[str], title: str = "") -> bool:
    if len(tokens) < 3:
        return True
    nuc = emp.nucleo_titulo(title or "") if title else ""
    if nuc and nuc in _TITULOS_CORTOS_GENERICOS:
        return True
    unido = " ".join(sorted(tokens))
    return unido in _TITULOS_CORTOS_GENERICOS or (len(tokens) == 1 and next(iter(tokens)) in _TITULOS_CORTOS_GENERICOS)


def _meta_de_path(path: Path | str | None) -> tuple[str, str, object]:
    """(artist, title, duration) de un archivo en el índice, si está."""
    if not path:
        return "", "", None
    key = _nfc(str(path))
    for items in (_IDX.get("por_dur") or {}).values():
        for item in items or []:
            if len(item) >= 4 and _nfc(str(item[1])) == key:
                return item[2] or "", item[3] or "", item[0]
    try:
        pa, pt = parsear_nombre(Path(path))
    except Exception:  # noqa: BLE001
        return "", Path(str(path)).stem, None
    return pa, pt, None


def artista_ok_si_corto(
    artist: str, title: str, duration,
    path: Path | str | None = None,
    loc_artist: str = "", loc_title: str = "",
    channel_title: str = "",
) -> bool:
    """En títulos cortos exige artistas parecidos; en mixes largos no."""
    try:
        if duration is not None and float(duration) >= MIX_LARGO_SEC:
            return True
    except (TypeError, ValueError):
        pass
    if not loc_artist and path:
        la, lt, _ = _meta_de_path(path)
        loc_artist = loc_artist or la
        loc_title = loc_title or lt
    toks = _tokens_titulo(title, [artist or "", loc_artist or ""])
    if not _titulo_corto_o_generico(toks, title):
        return True
    return artistas_parecidos(artist, loc_artist, title, loc_title, channel_title, "")


def duracion_casi_igual(d1, d2) -> bool:
    """True si |d1-d2| ≤ máx(5 s, 2 % de la más larga)."""
    if d1 is None or d2 is None:
        return False
    try:
        a, b = float(d1), float(d2)
    except (TypeError, ValueError):
        return False
    if a <= 0 or b <= 0:
        return False
    return abs(a - b) <= max(DUR_FUZZY_ABS, DUR_FUZZY_PCT * max(a, b))


def _marcas_fuzzy(title: str) -> frozenset[str]:
    """live/en vivo, remix, Tiny Desk, acústico, extended, lofi y part:N."""
    raw = emp.raw_version_tags(title or "") | emp.version_words(title or "")
    marks: set[str] = set()
    for x in raw:
        if x == "envivo":
            x = "live"
        if x in _MARCAS_FUZZY:
            marks.add(x)
    for m in _PART_RE.finditer(title or ""):
        num = (m.group(1) or "").strip().lstrip("0") or "0"
        marks.add("part:" + num.lower())
    return frozenset(marks)


def _tokens_titulo(title: str, artistas: list[str] | None = None) -> frozenset[str]:
    """Título sin artista, sin ruido (Official, Audio, Lo-Fi, Tribute Album…) y tokenizado."""
    t = title or ""
    for a in artistas or []:
        if a:
            t = emp.drop_artist_prefix(t, a) or t
    t = _FEAT_EN_TITULO_RE.sub(" ", t)
    t = re.sub(r"[\(\[]\s*original(?:\s+(?:mix|version))?\s*[\)\]]", " ", t, flags=re.I)
    t = _RUIDO_FRASES_RE.sub(" ", t)
    t = emp.normalize(t)
    t = _RUIDO_FRASES_RE.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    toks = [x for x in t.split() if x and x not in _STOP_TITULO]
    art_toks: set[str] = set()
    for a in artistas or []:
        if not a:
            continue
        an = emp.normalize(a)
        art_toks.update(x for x in an.split() if x and len(x) >= 3)
    toks = [x for x in toks if x not in art_toks]
    return frozenset(toks)


def _tokens_compatibles(a: frozenset[str], b: frozenset[str], mix_largo: bool) -> bool:
    """Mismos tokens, o uno contenido en el otro sin palabras de más (salvo mix largo)."""
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if shorter <= longer:
        extras = longer - shorter
        if not extras:
            return True
        # Mix >20 min: «Spinetta Lo-Fi - Toda La Vida Tiene LO-FI - Tribute Album»
        # y «Toda La Vida Tiene Lo-Fi» son el mismo, aunque quede algún token suelto.
        if mix_largo and len(shorter) >= 2:
            return True
        return False
    return False


def mismo_tema_fuzzy(
    artist_a: str, title_a: str, dur_a,
    artist_b: str, title_b: str, dur_b,
    canal_a: str = "", canal_b: str = "",
) -> bool:
    """Mismo tema aunque cambien videoId, artista o la escritura del título.

    Exige duración casi igual (±2 % o ±5 s) y las mismas marcas de versión
    (live/en vivo, remix, Tiny Desk, acústico, extended, lofi, part:N).
    Los 7 Kendrick Lofi no calzan entre sí: tras quitar «Lo-Fi» quedan títulos distintos.
    """
    if not duracion_casi_igual(dur_a, dur_b):
        return False
    if _marcas_fuzzy(title_a) != _marcas_fuzzy(title_b):
        return False
    arts = [artist_a or "", artist_b or "", canal_a or "", canal_b or ""]
    if otra_version(title_a, dur_a, title_b, dur_b, arts):
        return False
    ta = _tokens_titulo(title_a, arts)
    tb = _tokens_titulo(title_b, arts)
    try:
        mix = float(dur_a) >= MIX_LARGO_SEC and float(dur_b) >= MIX_LARGO_SEC
    except (TypeError, ValueError):
        mix = False
    if not _tokens_compatibles(ta, tb, mix):
        return False
    # Títulos cortos o genéricos: el artista también tiene que parecerse.
    # Los mixes largos (>20 min) quedan fuera de esta regla.
    if not mix and (_titulo_corto_o_generico(ta, title_a) or _titulo_corto_o_generico(tb, title_b)):
        if not artistas_parecidos(artist_a, artist_b, title_a, title_b, canal_a, canal_b):
            return False
    return True


# ── Versiones distintas no son alias (Vishva, 20 nov 2026) ──────────────────
# «Norton Commander (Album V)» ≠ «(All We Need)», «Sonría… (Valdivia, 2018)» ≠ estudio,
# «Time» ≠ «Night Time». Se compara el título núcleo (fuera de paréntesis) y los
# calificadores entre paréntesis; la duración desempata los calificadores de un solo lado.
_QUAL_RE = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_QUAL_SALTAR_RE = re.compile(r"^\s*(?:feat\.?|ft\.?|featuring|con|with|prod\.?|produced\s+by)\b", re.I)
_QUAL_FRASES_RUIDO_RE = re.compile(
    r"\b(?:original\s+mix|music\s+video|lyric\s+video|provided\s+to\s+youtube|full\s+hd)\b", re.I)
_QUAL_RUIDO = frozenset({
    "official", "oficial", "audio", "video", "videoclip", "clip", "visualizer", "visualiser",
    "lyric", "lyrics", "letra", "letras", "hd", "hq", "4k", "remaster", "remastered",
    "remasterizado", "remasterizada", "remasterizacion", "explicit", "clean", "topic", "mv",
})
_QUAL_PISTAS = frozenset({
    "vivo", "live", "session", "sessions", "sesion", "sesiones", "concierto", "concert",
    "festival", "acoustic", "acustico", "acustica", "unplugged", "bossa", "cover", "version",
    "mix", "remix", "edit", "demo", "instrumental", "jazz", "piano", "sinfonico", "orchestral",
    "tour", "desde", "album", "single", "rework", "dub", "slowed", "reverb", "sped",
})
_ANIO_RE = re.compile(r"^(?:19|20)\d\d$")


def _sin_prefijo_artista(title: str, artistas: list[str]) -> str:
    """«Free Nationals, Mac Miller - Time» → «Time» si el tramo de la izquierda es el artista.

    Lo que sobra del tramo (p. ej. «Strano Session #7») vuelve como calificador «(…)».
    """
    segs = [x for x in re.split(r"\s+[-–—]\s+", title or "") if x.strip()]
    if len(segs) < 2:
        return title or ""
    izq = emp.normalize(segs[0])
    for a in artistas:
        an = emp.normalize(a or "")
        if an and len(an) >= 3 and (an in izq or izq in an):
            art_toks = {x for b in artistas for x in emp.normalize(b or "").split() if x}
            resto = [x for x in izq.split() if x not in art_toks]
            pista = [x for x in resto if x in _QUAL_PISTAS or _ANIO_RE.match(x)]
            cola = " - ".join(segs[1:])
            return f"{cola} ({' '.join(resto)})" if pista else cola
    return title or ""


def _calificadores(title: str) -> frozenset[str]:
    out: set[str] = set()
    for m in _QUAL_RE.finditer(title or ""):
        dentro = m.group(1) or ""
        if _QUAL_SALTAR_RE.search(dentro):
            continue
        dentro = _QUAL_FRASES_RUIDO_RE.sub(" ", dentro)
        toks = [x for x in emp.normalize(dentro).split() if x]
        remaster = any(x.startswith("remaster") for x in toks)
        for x in toks:
            if x in _QUAL_RUIDO or x in _STOP_TITULO:
                continue
            if remaster and _ANIO_RE.match(x):
                continue
            out.add(x)
    return frozenset(out)


def _con_pista(q: frozenset[str]) -> bool:
    return any(x in _QUAL_PISTAS or _ANIO_RE.match(x) for x in q)


def otra_version(title_a: str, dur_a, title_b: str, dur_b, artistas: list[str] | None = None) -> bool:
    """True si son grabaciones o temas distintos (no se pueden tratar como alias)."""
    arts = [x for x in (artistas or []) if x]
    ta = _sin_prefijo_artista(title_a or "", arts)
    tb = _sin_prefijo_artista(title_b or "", arts)
    na = _tokens_titulo(_PARENTESIS_RE.sub(" ", ta), arts)
    nb = _tokens_titulo(_PARENTESIS_RE.sub(" ", tb), arts)
    if na and nb and na != nb:
        corto, largo = (na, nb) if len(na) <= len(nb) else (nb, na)
        # «Time» ⊂ «Night Time»: título corto con palabras de más = otro tema.
        if corto <= largo and len(corto) <= 2:
            return True
    qa, qb = _calificadores(ta), _calificadores(tb)
    if qa and qb and not (qa <= qb or qb <= qa):
        return True  # (Album V) vs (All We Need), (Live 2019) vs (Remix)…
    uno = qa ^ qb if (bool(qa) != bool(qb)) else frozenset()
    uno = uno - {"album", "version", "v"}  # «(Album Version)» de un solo lado = la de estudio
    if uno and _con_pista(uno):
        try:
            if dur_a is not None and dur_b is not None and abs(float(dur_a) - float(dur_b)) > 3:
                return True  # (Valdivia, 2018) en vivo vs estudio
        except (TypeError, ValueError):
            pass
    return False


def _meta_local(path: Path | str) -> tuple[str, str, object]:
    """(artista, título del nombre de archivo, duración) de un archivo del índice."""
    pa, pt = parsear_nombre(Path(path))
    dur = (_IDX.get("meta") or {}).get(_nfc(str(path)))
    return pa, pt, dur


def es_otra_version_local(rec: dict, path: Path | str | None) -> bool:
    """Guardia común: el archivo local hallado es otra versión/tema que el ítem de YTM."""
    if not path:
        return False
    vid = (rec.get("videoId") or rec.get("videoId_usado") or "").strip()
    if vid and _video_id_de_path(path) == vid:
        return False  # el videoId exacto manda
    pa, pt, dur = _meta_local(path)
    title = rec.get("title") or rec.get("title_yt") or ""
    arts = [rec.get("artist") or "", rec.get("artist_yt") or "", rec.get("channelTitle") or "", pa]
    return otra_version(title, rec.get("duration"), pt or Path(str(path)).stem, dur, arts)


def _video_id_de_path(path: Path | str | None) -> str:
    if not path:
        return ""
    s = _nfc(str(path))
    rev = _IDX.get("vids_rev") or {}
    return (rev.get(s) or rev.get(str(path)) or "").strip()


def _paths_de_videoid(vid: str, by_vid: dict | None = None) -> list[Path]:
    """Todos los archivos locales que tienen exactamente este videoId."""
    vid = (vid or "").strip()
    if not vid:
        return []
    crudos: list = []
    if by_vid and vid in by_vid:
        val = by_vid[vid]
        crudos.extend(val if isinstance(val, list) else [val])
    else:
        val = (_IDX.get("vids") or {}).get(vid)
        if val:
            crudos.extend(val if isinstance(val, list) else [val])
    out: list[Path] = []
    vistos: set[str] = set()
    test = os.environ.get("NEO_ALIAS_TEST") == "1"
    for x in crudos:
        if not x:
            continue
        path = Path(x)
        key = _nfc(str(path))
        if key in vistos:
            continue
        if path.is_file() or test:
            vistos.add(key)
            out.append(path)
    return out


def _desempatar_videoid(
    paths: list[Path],
    artist: str = "",
    title: str = "",
    duration=None,
    channel_title: str = "",
) -> Path | None:
    """Si un videoId tiene varios archivos, desempata por título y duración."""
    if not paths:
        return None
    if len(paths) == 1:
        return paths[0]
    if not title and duration is None:
        return None
    mejores: list[Path] = []
    for path in paths:
        art = tit = ""
        dur = None
        # metadatos del índice por_dur / vids_rev
        for items in (_IDX.get("por_dur") or {}).values():
            for item in items or []:
                if len(item) >= 4 and _nfc(str(item[1])) == _nfc(str(path)):
                    dur = item[0]
                    art = item[2] or art
                    tit = item[3] or tit
        if not tit:
            pa, pt = parsear_nombre(path)
            art = art or pa
            tit = pt or path.stem
        if mismo_tema_fuzzy(artist, title or "", duration, art, tit, dur, channel_title, ""):
            mejores.append(path)
    if len(mejores) == 1:
        return mejores[0]
    if len(mejores) > 1 and duration is not None:
        # el de duración más cercana
        def _delta(path: Path):
            for items in (_IDX.get("por_dur") or {}).values():
                for item in items or []:
                    if len(item) >= 2 and _nfc(str(item[1])) == _nfc(str(path)):
                        try:
                            return abs(float(item[0]) - float(duration))
                        except (TypeError, ValueError):
                            return 10**9
            return 10**9
        return min(mejores, key=_delta)
    return None


def buscar_por_videoid(
    video_id: str,
    artist: str = "",
    title: str = "",
    duration=None,
    channel_title: str = "",
    by_vid: dict | None = None,
    usar_alias: bool = True,
) -> Path | None:
    """El videoId exacto manda, en cualquier carpeta.

    Un solo archivo con ese id: se devuelve tal cual.
    Varios (compilación, cortes de un set): se desempata por título y duración.
    Los alias se verifican con el cruce inteligente; un alias que ya no calza no cuenta.
    """
    vid = (video_id or "").strip()
    if not vid:
        return None
    exactos = _paths_de_videoid(vid, by_vid)
    if exactos:
        if len(exactos) == 1:
            return exactos[0]
        elegido = _desempatar_videoid(exactos, artist, title, duration, channel_title)
        if elegido:
            return elegido
        return None  # no adivinar cuál de los cortes
    if not usar_alias:
        return None
    cargar_alias()
    for eq in ids_equivalentes(vid):
        if eq == vid:
            continue
        cands = _paths_de_videoid(eq, by_vid)
        if not cands:
            continue
        elegido = _desempatar_videoid(cands, artist, title, duration, channel_title) if len(cands) > 1 else cands[0]
        if not elegido:
            continue
        # Verificar el alias con las reglas nuevas (título + duración + artista si es corto).
        art = tit = ""
        dur = None
        for items in (_IDX.get("por_dur") or {}).values():
            for item in items or []:
                if len(item) >= 5 and _nfc(str(item[1])) == _nfc(str(elegido)):
                    dur, art, tit = item[0], item[2] or art, item[3] or tit
                    break
        if title and (dur is not None or duration is not None):
            if not mismo_tema_fuzzy(artist, title, duration, art, tit or elegido.stem, dur if dur is not None else duration, channel_title, ""):
                continue
        if vid != eq:
            registrar_alias(vid, eq)
        return elegido
    return None


def _motivo_ya_estaba(video_id: str, path: Path | None) -> str:
    """Mensaje de omisión; si hay otro videoId local, registra y anota el alias."""
    loc = _video_id_de_path(path) if path else ""
    vid = (video_id or "").strip()
    if vid and loc and vid != loc:
        registrar_alias(vid, loc)
        return f"ya estaba (alias {vid} → {loc}); se omite"
    if vid and loc and vid == loc:
        return "ya estaba; se omite"
    if vid and path:
        return f"ya estaba (mismo tema que {Path(path).name}); se omite"
    return "ya estaba; se omite"


def _candidatos_por_duracion(duration) -> list[tuple]:
    """Entradas de _IDX['por_dur'] dentro de la ventana ±2 % / ±5 s."""
    if duration is None:
        return []
    try:
        d0 = float(duration)
        keyd = int(round(d0))
    except (TypeError, ValueError):
        return []
    ventana = int(max(DUR_FUZZY_ABS, DUR_FUZZY_PCT * max(d0, 1.0)) + 1)
    out: list[tuple] = []
    por = _IDX.get("por_dur") or {}
    for dd in range(keyd - ventana, keyd + ventana + 1):
        out.extend(por.get(dd) or [])
    return out


def buscar_fuzzy_local(
    artist: str, title: str, duration,
    video_id: str = "", channel_title: str = "",
) -> Path | None:
    """Busca en el índice local un tema equivalente (título difuso + duración)."""
    if not title or duration is None:
        return None
    cargar_alias()
    vistos: set[str] = set()
    for item in _candidatos_por_duracion(duration):
        # (dur, path, artist, title, videoId, marcas)
        if not item or len(item) < 5:
            continue
        d, p, art, tit = item[0], item[1], item[2], item[3]
        if not p or p in vistos:
            continue
        vistos.add(p)
        if mismo_tema_fuzzy(artist, title, duration, art or "", tit or "", d, channel_title, ""):
            hallado = Path(p)
            if hallado.is_file() or os.environ.get("NEO_ALIAS_TEST") == "1":
                loc = (item[4] if len(item) > 4 else "") or _video_id_de_path(hallado)
                if video_id and loc and video_id != loc:
                    registrar_alias(video_id, loc)
                return hallado
    return None


def deduplicar_plan_ytm(plan: list[dict]) -> list[dict]:
    """Si YTM tiene el mismo tema con varios videoIds, se planea una sola descarga."""
    kept: list[dict] = []
    for rec in plan:
        if rec.get("skipped") or rec.get("subida_propia") or not rec.get("videoId"):
            kept.append(rec)
            continue
        match = None
        for prev in kept:
            if not prev.get("videoId"):
                continue
            if mismo_tema_fuzzy(
                rec.get("artist") or "", rec.get("title") or "", rec.get("duration"),
                prev.get("artist") or "", prev.get("title") or "", prev.get("duration"),
                rec.get("channelTitle") or "", prev.get("channelTitle") or "",
            ):
                match = prev
                break
        if match:
            loc = _video_id_de_path(match.get("path") or "") or (match.get("videoId") or "")
            if rec["videoId"] and loc and rec["videoId"] != loc:
                registrar_alias(rec["videoId"], loc)
            rec["ok"] = True
            rec["skipped"] = True
            rec["alias_de"] = loc
            rec["error"] = _motivo_ya_estaba(rec["videoId"], Path(match["path"]) if match.get("path") else None)
            if "alias " not in (rec.get("error") or "") and loc:
                rec["error"] = f"ya estaba (alias {rec['videoId']} → {loc}); se omite"
            if match.get("path"):
                rec["path"] = match["path"]
        kept.append(rec)
    return kept


INDICE_CACHE_NOMBRE = "indice_local_cache.json"
_IDX: dict = {}
_IDX_LISTO = False



def reclasificar_cruce(resultado: dict, music: Path) -> dict:
    """Aplica al cruce de emparejar los mismos alias y el mismo fuzzy que el plan.

    Los «solo YTM» que ya están en el Mac pasan a ambos, para que los conteos cuadren.
    """
    if not resultado:
        return resultado
    solo = list(resultado.get("solo_ytm") or [])
    quedan: list[dict] = []
    movidos = 0
    results = resultado.setdefault("results", [])
    for t in solo:
        existing = existe_local({
            "artist": t.get("artist") or "",
            "title": t.get("title") or "",
            "duration": t.get("duration"),
            "videoId": t.get("videoId") or "",
            "channelTitle": t.get("channelTitle") or "",
        }, music)
        if not existing:
            quedan.append(t)
            continue
        movidos += 1
        results.append({
            "marca": emp.MARCA_AMBOS,
            "tipo": "alias_fuzzy",
            "path": str(existing),
            "folder": Path(existing).parent.name,
            "artist": t.get("artist") or "",
            "title": t.get("title") or "",
            "duration": t.get("duration"),
            "origen": "music",
            "ytm": {
                "videoId": t.get("videoId") or "",
                "artist": t.get("artist") or "",
                "title": t.get("title") or "",
                "duration": t.get("duration"),
                "playlists": t.get("playlists") or [],
            },
            "reason": "cruce inteligente / alias",
        })
    resultado["solo_ytm"] = quedan
    ids_revisar = resultado.get("ids_revisar") or set()
    resultado["solo_ytm_descargable"] = [t for t in quedan if t.get("videoId") not in ids_revisar]
    counts = resultado.setdefault("counts", {})
    counts["ambos"] = int(counts.get("ambos") or 0) + movidos
    counts["solo_ytm"] = len(quedan)
    counts["solo_ytm_descargable"] = len(resultado["solo_ytm_descargable"])
    return resultado


def guardar_plan_descargas(plan: list[dict], fuente: str, counts_cruce: dict,
                           ruta: Path | None = None, extra: dict | None = None) -> Path:
    """Escribe plan_descargas.json (siempre, aunque no queden pendientes)."""
    dest = ruta or (app_support() / "plan_descargas.json")
    payload = {"fuente": fuente, "cruce": counts_cruce or {}, "plan": plan}
    if extra:
        payload.update(extra)
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest


def _leer_cache_indice() -> dict:
    """Lee indice_local_cache.json y re-clavea las rutas a NFC."""
    try:
        cache = json.loads((app_support() / INDICE_CACHE_NOMBRE).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(cache, dict):
        return {}
    return {_nfc(k): v for k, v in cache.items()}


def _guardar_cache_indice(cache: dict) -> None:
    try:
        dest = app_support() / INDICE_CACHE_NOMBRE
        if dest.is_file():
            try:
                prev = json.loads(dest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                prev = {}
            if isinstance(prev, dict) and len(prev) >= 1000 and len(cache) < max(100, int(len(prev) * 0.9)):
                print(f"indice: no sobrescribo {dest.name} ({len(prev)} → {len(cache)})", flush=True)
                return
        if not cache:
            return
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_text(
            json.dumps({_nfc(k): v for k, v in cache.items()}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(dest)
    except OSError:
        pass


def _entrada_indice(path: Path, cache: dict) -> list:
    """[mtime, size, artist, title, duration, videoId, album, album_artist, genre, bit_rate, has_cover]."""
    try:
        st = path.stat()
    except OSError:
        return [0, 0, "", "", None, "", "", "", "", "", False]
    key = _nfc(str(path))
    c = cache.get(key)
    if c and len(c) >= 6 and c[0] == st.st_mtime and c[1] == st.st_size:
        # Caché vieja (6 campos) o nueva (11): no se vuelve a hacer ffprobe si mtime+tamaño coinciden.
        c = list(c) + [""] * (11 - len(c))
        return c[:11]
    tags = ytm.ffprobe_tags(path)
    c = [
        st.st_mtime, st.st_size,
        tags.get("artist") or "", tags.get("title") or "",
        tags.get("duration"), tags.get("videoId") or "",
        tags.get("album") or "", tags.get("album_artist") or "",
        tags.get("genre") or "", tags.get("bit_rate") or "",
        bool(tags.get("has_cover")),
    ]
    cache[key] = c
    return c


def _primer_artista(a: str) -> str:
    partes = ytm._artistas(a or "")
    return partes[0] if partes else (a or "")


def _claves_de(artist: str, title: str) -> set[str]:
    """Claves normalizadas (sin tildes, puntuación, feat., relleno ni canal) de una canción."""
    out: set[str] = set()
    pares = {((artist or "").strip(), (title or "").strip())}
    try:
        pares.add(ytm.limpiar_artista_titulo(artist or "", title or ""))
    except Exception:  # noqa: BLE001, S110  (si la limpieza falla, quedan los nombres crudos)
        pass
    for a, t in pares:
        if not t:
            continue
        t2 = ytm.quitar_relleno(t)
        for tt in {t, t2}:
            k = clave_cancion(a, tt)
            out.add(k)
            _art, nuc, vers = k.split("|", 2)
            out.add(f"{ytm._compacto(_primer_artista(a))}|{nuc}|{vers}")
    return {k for k in out if k.split("|")[1]}


def _clave_titulo(title: str) -> str:
    t = ytm.quitar_relleno(title or "")
    vers = ",".join(sorted(_marcas_version(t)))
    return f"{emp.nucleo_titulo(t)}|{vers}"


_PARENTESIS_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")


def _base_titulo(title: str) -> str:
    """Núcleo del título sin NADA entre paréntesis/corchetes ni relleno (HD, Official…).

    Solo se usa junto con la duración ±3 s: «Pharcyde Of The Moon (Bonus : Bizarre Tribe…)»
    y «Amerigo Gazaway - Pharcyde of The Moon HD» son la misma pista de 302 s.
    """
    t = _PARENTESIS_RE.sub("", ytm.quitar_relleno(title or ""))
    return emp.nucleo_titulo(t)


def _titulos_candidatos(artist: str, title: str) -> set[str]:
    """Título tal cual, sin relleno, limpio, y cada tramo tras « - » (canales que suben «Artista - Tema»)."""
    out = {title, ytm.quitar_relleno(title)}
    try:
        out.add(ytm.limpiar_artista_titulo(artist, title)[1])
    except Exception:  # noqa: BLE001, S110  (si la limpieza falla, quedan los títulos crudos)
        pass
    partes = [x.strip() for x in re.split(r"\s+[-–—]\s+", title or "") if x.strip()]
    for i in range(1, len(partes)):
        out.add(" - ".join(partes[i:]))
    return {x for x in out if x}


def _indice_agregar(path: Path, tag_artist: str, tag_title: str, dur, video_id: str = "") -> None:
    if video_id:
        lista = _IDX.setdefault("vids", {}).setdefault(video_id, [])
        if not isinstance(lista, list):
            lista = [lista]
            _IDX["vids"][video_id] = lista
        sp = str(path)
        if sp not in lista and _nfc(sp) not in lista:
            lista.append(sp)
        _IDX.setdefault("vids_rev", {})[_nfc(sp)] = video_id
        _IDX["vids_rev"][sp] = video_id
    if dur is not None:
        try:
            keyd = int(round(float(dur)))
            _IDX.setdefault("por_dur", {}).setdefault(keyd, []).append(
                (float(dur), str(path), tag_artist or "", tag_title or "", video_id or "",
                 _marcas_fuzzy(tag_title or path.stem))
            )
        except (TypeError, ValueError):
            pass
    pa, pt = parsear_nombre(path)
    _IDX.setdefault("meta", {})[_nfc(str(path))] = dur
    if dur is not None and (pa, pt) != (tag_artist, tag_title) and pt:
        try:
            keyd = int(round(float(dur)))
            _IDX.setdefault("por_dur", {}).setdefault(keyd, []).append(
                (float(dur), str(path), pa or "", pt or "", video_id or "",
                 _marcas_fuzzy(pt or path.stem))
            )
        except (TypeError, ValueError):
            pass
    for a, t in ((pa, pt), (tag_artist, tag_title)):
        if not t:
            continue
        for k in _claves_de(a, t):
            _IDX["claves"].setdefault(k, str(path))
        try:
            limpio_t = ytm.limpiar_artista_titulo(a, t)[1]
        except Exception:  # noqa: BLE001
            limpio_t = t
        for tt in {t, limpio_t}:
            ct = _clave_titulo(tt)
            marcas = _marcas_version(tt)
            if len(ct.split("|")[0]) >= 4:
                _IDX["titulos"].setdefault(ct, []).append((dur, str(path), marcas))
                # Núcleo y base: solo se usan si la marca de versión coincide (ver existe_local).
                _IDX["titulos"].setdefault("N|" + ct.split("|")[0], []).append((dur, str(path), marcas))
            bt = _base_titulo(tt)
            if len(bt.replace(" ", "")) >= 6:
                _IDX["titulos"].setdefault("B|" + bt, []).append((dur, str(path), marcas))


def indice_local(music: Path) -> dict:
    """Índice de TODA ~/Music (todas las carpetas): nombre de archivo y etiquetas artist/title + duración.

    Las etiquetas se leen con ffprobe y se guardan en un caché (ruta NFC → mtime, tamaño).
    Si escanear_mac ya construyó el índice en esta corrida, se reutiliza (sin segundo ffprobe).
    """
    global _IDX_LISTO
    if _IDX_LISTO and _IDX:
        return _IDX
    _IDX.clear()
    _IDX.update({"claves": {}, "titulos": {}, "vids": {}, "por_dur": {}, "vids_rev": {}})
    cache = _leer_cache_indice()
    nuevo: dict = {}
    for path in iter_audio(music):
        c = _entrada_indice(path, cache)
        nuevo[_nfc(str(path))] = c
        _indice_agregar(path, c[2], c[3], c[4], c[5] or "")
    _guardar_cache_indice(nuevo)
    _IDX_LISTO = True
    return _IDX


def existe_local(rec: dict, music: Path) -> Path | None:
    """Como _existe_local_base, pero descarta otra versión u otro tema (otra_version)."""
    hallado = _existe_local_base(rec, music)
    if hallado and es_otra_version_local(rec, hallado):
        return None
    return hallado


def _existe_local_base(rec: dict, music: Path) -> Path | None:
    """Copia local de la misma canción en cualquier carpeta de ~/Music.

    1) misma clave normalizada artista+título (casefold, sin tildes ni puntuación,
       sin feat./relleno/canal; «6:16» = «6-16»), con las mismas marcas de versión
       (live, remix, Tiny Desk, lofi…); 2) mismo título núcleo y duración ±3 s.
    """
    idx = indice_local(music)
    hallado = buscar_por_videoid(
        rec.get("videoId") or rec.get("videoId_usado") or "",
        rec.get("artist") or rec.get("artist_yt") or "",
        rec.get("title") or rec.get("title_yt") or "",
        rec.get("duration"),
        rec.get("channelTitle") or "",
    )
    if hallado:
        return hallado
    pares = [(rec.get("artist") or "", rec.get("title") or ""),
             (rec.get("artist_yt") or "", rec.get("title_yt") or "")]
    for a, t in pares:
        if not t:
            continue
        for k in _claves_de(a, t):
            p = idx["claves"].get(k)
            if p and Path(p).is_file() and artista_ok_si_corto(
                rec.get("artist") or a, rec.get("title") or t, rec.get("duration"), p,
                channel_title=rec.get("channelTitle") or "",
            ):
                return Path(p)
    dur = rec.get("duration")
    if dur:
        def _dur_ok(item) -> Path | None:
            if not item:
                return None
            d, p = item[0], item[1]
            try:
                if d and abs(float(d) - float(dur)) <= 3 and Path(p).is_file():
                    return Path(p)
            except (TypeError, ValueError, IndexError):
                return None
            return None

        def _marcas_de_item(item) -> frozenset[str]:
            if item and len(item) > 2 and item[2] is not None:
                return frozenset(item[2])
            p = item[1] if item and len(item) > 1 else ""
            return _marcas_version(Path(p).stem if p else "")

        for a, t in pares:
            if not t:
                continue
            for tt in _titulos_candidatos(a, t):
                ct = _clave_titulo(tt)
                bt = _base_titulo(tt)
                marcas_q = _marcas_version(tt)
                # La clave ct ya incluye la marca de versión.
                for item in idx["titulos"].get(ct, []):
                    hallado = _dur_ok(item)
                    if hallado and artista_ok_si_corto(
                        rec.get("artist") or a, rec.get("title") or t, rec.get("duration"), hallado,
                        channel_title=rec.get("channelTitle") or "",
                    ):
                        return hallado
                extra = idx["titulos"].get("B|" + bt, []) if len(bt.replace(" ", "")) >= 6 else []
                nucleos = idx["titulos"].get("N|" + ct.split("|")[0], [])
                for item in nucleos + extra:
                    if _marcas_de_item(item) != marcas_q:
                        continue
                    hallado = _dur_ok(item)
                    if hallado and artista_ok_si_corto(
                        rec.get("artist") or a, rec.get("title") or t, rec.get("duration"), hallado,
                        channel_title=rec.get("channelTitle") or "",
                    ):
                        return hallado
    hallado = buscar_fuzzy_local(
        rec.get("artist") or rec.get("artist_yt") or "",
        rec.get("title") or rec.get("title_yt") or "",
        rec.get("duration"),
        rec.get("videoId") or rec.get("videoId_usado") or "",
        rec.get("channelTitle") or "",
    )
    if hallado:
        return hallado
    return None


def preparar_rec(rec: dict) -> dict:
    """Subidas propias → omitidas (no cuentan). Resto: nombre limpio «Artista - Título».

    Guarda el nombre viejo (con canal) en dest_viejo para que ya_existe encuentre
    archivos con cualquiera de los dos nombres y no se bajen duplicados.
    """
    if rec.get("kind") != "genero":
        return rec
    motivo = ytm.motivo_subida_propia(rec)
    if motivo:
        rec["ok"] = True
        rec["skipped"] = True
        rec["subida_propia"] = True
        rec["error"] = f"{motivo}; se omite"
        return rec
    if rec.get("skipped") or not rec.get("videoId"):
        return rec
    a_yt = rec.get("artist_yt", rec.get("artist") or "")
    t_yt = rec.get("title_yt", rec.get("title") or "")
    a, t = ytm.limpiar_artista_titulo(a_yt, t_yt, rec.get("videoId") or "", rec.get("channelTitle") or "")
    viejo = Path(rec.get("dest") or "")
    nuevo_nombre = ytm.nombre_archivo(a, t)
    if (a, t) != (rec.get("artist"), rec.get("title")) or (viejo.name and viejo.name != nuevo_nombre):
        rec["artist_yt"], rec["title_yt"] = a_yt, t_yt
        rec["artist"], rec["title"] = a, t
        if viejo.name and viejo.name != nuevo_nombre:
            rec["dest_viejo"] = str(viejo)
            rec["dest"] = str(viejo.with_name(nuevo_nombre))
            if not rec.get("ok"):
                rec["path"] = rec["dest"]
    return rec




def anotar_borradas_finder(music: Path, log_lines: list[str] | None, dry: bool) -> int:
    """Antes de escanear: lo que estaba en el inventario del Mac y ya no está en el disco
    (borrado desde el Finder) se anota en borradas_mac.json como pendiente (origen "finder").
    Así aparece en Downloader → Borradas en Mac y es_borrada_en_mac() impide volver a bajarlo.
    Va antes de indice_local(), que reescribe el caché solo con lo que sigue en el disco."""
    try:
        import confirmar_borrados as cb
        nuevas = cb.detectar_borradas_finder(music=music, existentes=iter_audio(music), dry=dry)
    except Exception as e:  # noqa: BLE001
        print(f"Borradas desde el Finder: no pude revisar ({type(e).__name__})")
        return 0
    if nuevas:
        msg = (f"🗑️ Borradas desde el Finder: {len(nuevas)} (no se vuelven a bajar; "
               "confírmalas en Downloader → Borradas en Mac)")
        print(msg)
        for r in nuevas[:20]:
            print(f"   · {r.get('artist') or ''} - {r.get('title') or ''}".rstrip(" -"))
        if log_lines is not None:
            log_lines.append(msg)
    return len(nuevas)


def es_borrada_en_mac(rec: dict) -> bool:
    """True si la sacaste del Mac a propósito (pendiente o mantener en YT Music)."""
    try:
        import confirmar_borrados as cb
        return cb.esta_bloqueada_para_descarga(rec)
    except Exception:  # noqa: BLE001
        return False


def plan_genero(solo_ytm: list[dict], music: Path, mac_rows: list[dict] | None = None,
                ids_revisar: set[str] | None = None,
                revisar_extra: list | None = None) -> list[dict]:
    plan = []
    mac_rows = mac_rows or []
    idx = indice_mac(mac_rows)
    by_title, by_stem, by_vid = idx["by_title"], idx["by_stem"], idx["by_vid"]
    ids_revisar = ids_revisar or set()
    revisar_extra = revisar_extra if revisar_extra is not None else []
    vistos: set[str] = set()
    for t in solo_ytm:
        if (t.get("videoId") or "") in ids_revisar:
            continue
        pids = t.get("playlist_ids") or []
        if mapeo_generos.solo_en_descarga_aparte(pids):
            continue
        if mapeo_generos.solo_en_sin_descarga(pids):
            continue  # 🔎 To Check: no se baja al Mac
        folder = mapeo_generos.carpeta_mac_destino(pids)
        if not folder:
            continue
        artist = (t.get("artist") or "").strip()
        title = (t.get("title") or "").strip()
        clave = clave_cancion(artist, title)
        if clave in vistos:
            continue
        vistos.add(clave)
        rec_ex = {"videoId": t.get("videoId"), "artist": artist, "title": title,
                  "channelTitle": t.get("channelTitle"), "album": t.get("album")}
        if es_funado(rec_ex):
            continue  # artista bloqueado (artistas_funados.json): ni se planea ni se baja
        if es_borrada_en_mac(rec_ex):
            continue  # la sacaste del Mac: no se vuelve a bajar
        if emp.is_generic_channel(artist):
            # El canal de subidas no es el artista; se intenta igual por título+duración más abajo.
            pass
        stem = Path(ytm.nombre_archivo(artist, title)).stem
        dest_dir = music / folder
        stem_limpio = Path(ytm.nombre_limpio(artist, title, t.get("videoId") or "", t.get("channelTitle") or "")).stem
        existing = buscar_por_videoid(
            t.get("videoId") or "", artist, title, t.get("duration"),
            t.get("channelTitle") or "", by_vid=by_vid,
        )
        if not existing:
            existing = ytm.ya_existe_alguno(dest_dir, [stem, stem_limpio])
        if not existing:
            existing = existe_local({
                "artist": artist, "title": title, "duration": t.get("duration"),
                "videoId": t.get("videoId") or "", "channelTitle": t.get("channelTitle") or "",
            }, music)
        if not existing:
            existing = existe_en_mac(
                artist, title, t.get("duration"), by_title, by_stem, dest_dir,
                video_id=t.get("videoId") or "", by_vid=by_vid,
                revisar_extra=revisar_extra,
                channel_title=t.get("channelTitle") or "",
                idx=idx,
            )
        if existing and es_otra_version_local({
            "videoId": t.get("videoId") or "", "artist": artist, "title": title,
            "duration": t.get("duration"), "channelTitle": t.get("channelTitle") or "",
        }, existing):
            existing = None  # otra versión (live, álbum, remix…) u otro tema: se baja aparte
        rec = {
            "kind": "genero",
            "videoId": t.get("videoId") or "",
            "artist": artist,
            "title": title,
            "folder": folder,
            "tag": mapeo_generos.etiqueta_genero(folder),
            "album": t.get("album") or "",
            "year": t.get("year") or t.get("release_year") or "",
            "duration": t.get("duration"),
            "thumbnail": t.get("thumbnail") or "",
            "channelTitle": t.get("channelTitle") or "",
            "playlist_ids": pids,
            "path": str(existing or (dest_dir / f"{stem}.m4a")),
            "dest": str(dest_dir / f"{stem}.m4a"),
            "ok": False,
            "skipped": False,
            "dry_run": False,
            "fallback": "",
            "error": "",
        }
        if not rec["videoId"]:
            rec["error"] = "falta videoId"
        elif existing:
            rec["ok"] = True
            rec["skipped"] = True
            rec["error"] = _motivo_ya_estaba(rec["videoId"], existing)
            loc = _video_id_de_path(existing)
            if rec["videoId"] and loc and rec["videoId"] != loc:
                rec["alias_de"] = loc
        plan.append(preparar_rec(rec))
    return plan



def existe_especial(dest_dir: Path, playlist_artist: str, title: str, duration, mac_rows: list[dict], video_id: str = "") -> Path | None:
    """Busca la pista especial ya bajada, aunque el artista entre paréntesis o un 'Original Mix' no coincida letra por letra."""
    hallado = buscar_por_videoid(video_id, playlist_artist, title, duration, "", by_vid=None)
    if hallado:
        return hallado
    # También por videoId exacto en mac_rows (cualquier carpeta), por si el índice aún no lo tiene.
    if video_id:
        exactos = []
        for row in mac_rows or []:
            if (row.get("videoId") or "") == video_id and row.get("path"):
                path = Path(row["path"])
                if path.is_file() or os.environ.get("NEO_ALIAS_TEST") == "1":
                    exactos.append(path)
        if len(exactos) == 1:
            return exactos[0]
        if len(exactos) > 1:
            elegido = _desempatar_videoid(exactos, playlist_artist, title, duration, "")
            if elegido:
                return elegido
    stem = Path(ytm.nombre_archivo(playlist_artist, title)).stem
    existing = ytm.ya_existe(dest_dir, stem)
    if existing:
        return existing
    fuzzy = buscar_fuzzy_local(playlist_artist, title, duration, video_id, "")
    if fuzzy:
        return fuzzy
    for row in mac_rows or []:
        path = row.get("path") or ""
        if not path:
            continue
        if mismo_tema_fuzzy(
            playlist_artist, title, duration,
            row.get("artist") or row.get("parsed_artist") or "",
            row.get("title") or row.get("parsed_title") or Path(path).stem,
            row.get("duration"),
        ):
            p = Path(path)
            if p.is_file() or os.environ.get("NEO_ALIAS_TEST") == "1":
                loc = row.get("videoId") or ""
                if video_id and loc and video_id != loc:
                    registrar_alias(video_id, loc)
                return p
    dest_s = str(dest_dir)
    for row in mac_rows or []:
        path = row.get("path") or ""
        if not path:
            continue
        parent = str(Path(path).parent)
        if parent != dest_s and row.get("folder") != dest_dir.name:
            continue
        info = emp._score_pair(
            row,
            {"title": title, "artist": playlist_artist, "duration": duration, "videoId": video_id},
        )
        if info and info.get("kind") != "revisar" and info.get("confidence", 0) >= 0.86:
            if artista_ok_si_corto(playlist_artist, title, duration, path, loc_artist=row.get("artist") or "", loc_title=row.get("title") or ""):
                return Path(path)
        # Núcleo del título en la carpeta especial: «Apple (Wongo)» cubre
        # «Apple (feat. Jade Alice) (Wongo, Jade Alice)» aunque el paréntesis no coincida.
        nucleo = emp.nucleo_titulo(title)
        file_titles = [
            row.get("parsed_title") or "",
            row.get("title") or "",
            emp.drop_artist_prefix(Path(path).stem, playlist_artist),
            Path(path).stem,
        ]
        if nucleo and any(emp.nucleo_titulo(x) == nucleo for x in file_titles if x):
            if artista_ok_si_corto(playlist_artist, title, duration, path, loc_artist=row.get("artist") or "", loc_title=row.get("title") or ""):
                return Path(path)
        if duration is not None and row.get("duration") is not None:
            if emp.duration_ok(float(duration), float(row["duration"])) == "match":
                sim = max(
                    emp.title_sim(title, row.get("parsed_title") or "", playlist_artist, row.get("parsed_artist") or ""),
                    emp.title_sim(title, row.get("title") or "", playlist_artist, row.get("artist") or ""),
                    emp.title_sim(title, Path(path).stem, playlist_artist, ""),
                )
                if sim >= 0.86 and artista_ok_si_corto(playlist_artist, title, duration, path, loc_artist=row.get("artist") or "", loc_title=row.get("title") or ""):
                    return Path(path)
    return None


def plan_especiales(tracks: list[dict], music: Path, mac_rows: list[dict] | None = None) -> list[dict]:
    por_pl: dict[str, list[dict]] = {pid: [] for pid in mapeo_generos.PLAYLISTS_DESCARGA_APARTE}
    for t in tracks:
        for pid in t.get("playlist_ids") or []:
            if pid in por_pl:
                por_pl[pid].append(t)
    plan: list[dict] = []
    for pid, items in por_pl.items():
        cfg = mapeo_generos.PLAYLISTS_DESCARGA_APARTE[pid]
        album = mapeo_generos.PLAYLISTS_ESPECIALES.get(pid) or cfg["album"]
        # Si hay un nombre vivo en los tracks, úsalo.
        vivos = [n for t in items for n in (t.get("playlists") or []) if n]
        if vivos:
            album = vivos[0]
        dest_dir = music / cfg["carpeta"]
        usados: dict[str, int] = {}
        total = len(items)
        for i, t in enumerate(items, 1):
            real = (t.get("artist") or "").strip() or "artista desconocido"
            if emp.is_generic_channel(real):
                real = (t.get("title") or real).split(" - ")[0].strip() or real
            title = mapeo_generos.titulo_con_artista_real(t.get("title") or "", real)
            stem = Path(ytm.nombre_archivo(cfg["artista"], title)).stem
            if stem.casefold() in usados:
                usados[stem.casefold()] += 1
                stem = f"{stem} - {usados[stem.casefold()]:02d}"
            else:
                usados[stem.casefold()] = 1
            dest = dest_dir / f"{stem}.m4a"
            rec_ex = {
                "videoId": t.get("videoId"),
                "artist": real,
                "title": t.get("title") or title,
                "channelTitle": t.get("channelTitle"),
                "album": t.get("album"),
            }
            if es_funado(rec_ex):
                continue
            if es_borrada_en_mac(rec_ex):
                continue  # la sacaste del Mac: no se vuelve a bajar
            existing = existe_especial(dest_dir, cfg["artista"], title, t.get("duration"), mac_rows or [], t.get("videoId") or "")
            rec = {
                "kind": "especial",
                "videoId": t.get("videoId") or "",
                "artist": cfg["artista"],
                "album_artist": cfg["artista"],
                "title": title,
                "artista_real": real,
                "folder": cfg["carpeta"],
                "tag": "",
                "album": album,
                "year": t.get("year") or t.get("release_year") or "",
                "track": f"{i}/{total}",
                "duration": t.get("duration"),
                "thumbnail": t.get("thumbnail") or "",
                "playlistId": pid,
                "path": str(existing or dest),
                "dest": str(dest),
                "ok": False,
                "skipped": bool(existing),
                "dry_run": False,
                "fallback": "",
                "error": (_motivo_ya_estaba(t.get("videoId") or "", existing) if existing else ("" if t.get("videoId") else "falta videoId")),
            }
            if existing:
                rec["ok"] = True
                loc = _video_id_de_path(existing)
                if rec.get("videoId") and loc and rec["videoId"] != loc:
                    rec["alias_de"] = loc
            plan.append(rec)
    return plan


def caratula_especial(playlist_id: str) -> Path | None:
    d = drive_listas()
    candidatos = {
        "PLUnY8Wt2KAkM": [
            app_support() / "caratulas" / "circus Rolling Sets.jpg",
            app_support() / "caratulas" / "🎪 Rolling Sets Vista Previa.jpg",
            *( [d / "🖼️ Carátulas De Listas" / "🎪 Rolling Sets Vista Previa.jpg"] if d else [] ),
        ],
    }
    for p in candidatos.get(playlist_id, []):
        if p.is_file():
            return p
    return None


def duracion_catalogo(rec: dict, browser: str | None) -> float | None:
    d = rec.get("duration")
    try:
        if d is not None:
            return float(d)
    except (TypeError, ValueError):
        pass
    if not rec.get("videoId"):
        return None
    info = ytm.info_video(rec["videoId"], browser)
    if info.get("duration") is not None:
        rec["duration"] = info["duration"]
    if info.get("thumbnail") and not rec.get("thumbnail"):
        rec["thumbnail"] = info["thumbnail"]
    if info.get("album") and not rec.get("album"):
        rec["album"] = info["album"]
    return rec.get("duration")


def _es_error_transitorio(err: str) -> bool:
    """True para fallos de red/5xx/timeout. No reintenta premium, privado, 429 ni rate-limit."""
    if not err:
        return False
    if ytm.es_error_premium(err) or ytm.es_error_privado(err):
        return False
    n = err.casefold()
    if any(x in n for x in ("rate-limit", "rate limited", "http error 429", "too many requests", "confirm you")):
        return False
    marcas = (
        "timed out", "timeout", "temporar", "connection", "reset by peer",
        "network is unreachable", "ssl", "eof occurred", "broken pipe",
        "http error 500", "http error 502", "http error 503", "http error 504",
        "service unavailable", "temporarily unavailable", "i/o error",
        "name or service not known", "connection refused", "connection reset",
    )
    return any(m in n for m in marcas)


def _bajar_m4a_con_reintentos(video_id: str, tmp: Path, browser: str | None, intentos: int = 3):
    """Llama a yt-dlp; si falla por red, espera 15s y 30s y reintenta (máx. 2 reintentos)."""
    ultimo = ""
    for i in range(intentos):
        produced, err = ytm.bajar_m4a(video_id, tmp, browser)
        if produced:
            return produced, err or ""
        ultimo = err or ""
        if i + 1 < intentos and _es_error_transitorio(ultimo):
            espera = 15 * (i + 1)
            print(f"  ↻ error transitorio, reintento {i + 1}/{intentos - 1} en {espera}s…", flush=True)
            time.sleep(espera)
            continue
        return produced, ultimo
    return None, ultimo


SUBIDAS_OMITIDAS_JSON = "subidas_omitidas.json"
_TOPIC_RE = re.compile(r"-\s*Topic$", re.I)


def es_video_sin_ficha(rec: dict) -> bool:
    """Canción recién bajada desde un video sin ficha (Gianca, 2 dic 2026).

    Cuenta si no es Rolling Sets / especial ni subida propia y su carátula se generó
    (portadas.generar_portada) o el video no venía de un canal «- Topic» (canción oficial)."""
    if rec.get("kind") != "genero" or not rec.get("ok") or rec.get("skipped") or rec.get("dry_run"):
        return False
    if rec.get("subida_propia") or not rec.get("videoId") or not rec.get("path"):
        return False
    if rec.get("portada") == "generada":
        return True
    canal = (rec.get("channelTitle") or "").strip()
    return bool(canal) and not _TOPIC_RE.search(canal) and canal.casefold() != "music library uploads"


def avisar_subida_pendiente(rec: dict) -> bool:
    """Deja en la campanita 🔔 la pregunta «¿La subo a YouTube Music con Comet Bot?» (una vez por videoId)."""
    if not es_video_sin_ficha(rec):
        return False
    vid = rec["videoId"]
    try:
        om = json.loads((app_support() / SUBIDAS_OMITIDAS_JSON).read_text(encoding="utf-8"))
        if vid in ((om or {}).get("ids") or {}):
            return False
    except (OSError, ValueError, AttributeError):
        pass
    try:
        import espejo
        import notificaciones as noti
        propias = espejo.ids_subidas_canonicos()
        reempl = (espejo.leer(espejo.SUBIDAS, {}) or {}).get("reemplazadas") or {}
        if vid in propias or vid in reempl:
            return False
        pids = [x for x in (rec.get("playlist_ids") or []) if x in mapeo_generos.PLAYLISTS_GENERO]
        nombres = [mapeo_generos.PLAYLISTS_GENERO[x][0] for x in pids]
        noti.subida_pendiente(
            vid, str(rec.get("path") or ""), rec.get("artist") or "", rec.get("title") or "",
            album=rec.get("album") or "", duration=rec.get("duration"),
            playlists=nombres, playlist_ids=pids,
        )
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  (campanita: no pude dejar el aviso de subida: {type(e).__name__})", flush=True)
        return False


def bajar_item(rec: dict, music: Path, dry: bool, browser: str | None, tmp_root: Path) -> dict:
    funado = es_funado(rec)
    if funado:
        rec["ok"] = True
        rec["skipped"] = True
        rec["error"] = f"artista bloqueado ({funado}); se omite"
        return rec
    if es_borrada_en_mac(rec):
        rec["ok"] = True
        rec["skipped"] = True
        rec["error"] = "la sacaste del Mac; no se vuelve a bajar"
        return rec
    if rec.get("skipped") or (rec.get("error") and not rec.get("ok")):
        if rec.get("error") and not rec.get("ok") and not rec.get("skipped"):
            return rec
        if rec.get("skipped") and not dry and rec.get("videoId"):
            aplicar_match_id_local(rec.get("path") or rec.get("dest"), rec["videoId"], rec, dry=False)
        return rec
    dest = Path(rec["dest"])
    dest_dir = dest.parent
    if dry:
        rec["ok"] = True
        rec["dry_run"] = True
        rec["path"] = str(dest)
        return rec
    viejo = Path(rec["dest_viejo"]) if rec.get("dest_viejo") else None
    existente = dest if dest.is_file() else (viejo if viejo and viejo.is_file() else None)
    if not existente and rec.get("kind") == "genero":
        existente = ytm.ya_existe_alguno(dest_dir, [dest.stem, viejo.stem if viejo else ""])
    if not existente and rec.get("kind") == "genero":
        existente = existe_local(rec, music)
    if existente:
        rec["ok"] = True
        rec["skipped"] = True
        rec["error"] = "ya estaba; se omite"
        rec["path"] = str(existente)
        aplicar_match_id_local(existente, rec.get("videoId") or "", rec, dry=False)
        return rec
    dest_dir.mkdir(parents=True, exist_ok=True)
    video_id = rec["videoId"]
    dup = _id_duplicado_en_otro_genero(video_id, rec.get("folder") or dest_dir.name, except_path=None)
    if dup and rec.get("kind") != "especial":
        rec["ok"] = False
        rec["error"] = (
            f"videoId {video_id} ya está en {dup.parent.name}/{dup.name}; "
            "no se duplica en otra carpeta de género (Rolling Sets sí se permite)"
        )
        return rec
    tmp = dest_dir / f".~{dest.stem}.__ytdlptmp__.m4a"
    produced, err = _bajar_m4a_con_reintentos(video_id, tmp, browser)
    usado = video_id
    if not produced:
        if ytm.es_error_premium(err):
            dur = duracion_catalogo(rec, browser)
            alt = ytm.buscar_publica(rec.get("artista_real") or rec.get("artist") or "", rec.get("title") or "", dur, browser, excluir=video_id)
            if alt:
                produced, err2 = _bajar_m4a_con_reintentos(alt["videoId"], tmp, browser)
                if produced:
                    usado = alt["videoId"]
                    rec["fallback"] = (
                        f"catálogo Premium; usada subida pública {alt['videoId']} "
                        f"({alt.get('channelTitle') or 'canal'}) dur {alt.get('duration')}s "
                        f"(catálogo {dur}s)"
                    )
                else:
                    rec["error"] = (
                        f"catálogo Premium y la subida pública {alt['videoId']} también falló: {err2}"
                    )
                    return rec
            else:
                if ytm.es_error_privado(err) and not (rec.get("artist_yt", rec.get("artist")) or rec.get("title_yt", rec.get("title"))):
                    rec["ok"] = True
                    rec["skipped"] = True
                    rec["subida_propia"] = True
                    rec["error"] = "subida propia o video privado sin datos; se omite"
                    return rec
                rec["error"] = (
                    f"catálogo Premium; no encontré una subida pública de la misma duración (±3 s). {err}"
                )
                return rec
        else:
            rec["error"] = err
            return rec
    if not produced:
        return rec

    cover = None
    info = None
    cuadrada = None
    if rec.get("kind") == "especial":
        cover = caratula_especial(rec.get("playlistId") or "")
    else:
        thumb = rec.get("thumbnail") or ""
        import portadas
        try:
            cuadrada = portadas.buscar(
                rec.get("artist") or "", rec.get("title") or "", rec.get("duration"),
                video_id=usado or rec.get("videoId") or "",
            )
        except Exception:  # noqa: BLE001
            cuadrada = None
        if cuadrada and cuadrada[0]:
            cover = ytm.bajar_miniatura(cuadrada[0], tmp_root / f"{dest.stem}.jpg")
            rec["portada"] = cuadrada[1]
        if not cover:
            # Miniatura de video (no cuadrada): se genera un póster estilo Videoteca
            # en lugar de recortarla (Gianca, 25 nov 2026).
            gen = tmp_root / f"{dest.stem}.gen.jpg"
            try:
                cover = portadas.generar_portada(rec.get("artist") or "", rec.get("title") or "", gen)
                rec["portada"] = "generada"
            except Exception:  # noqa: BLE001
                cover = None

    # Álbum y año: info_video si faltan (no solo si falta miniatura), luego portada de confianza, luego fallback.
    resolved = ytm.resolver_album_anio(
        artist=rec.get("artist") or "",
        title=rec.get("title") or "",
        video_id=usado or rec.get("videoId") or "",
        duration=rec.get("duration"),
        album=rec.get("album") or "",
        year=rec.get("year") or "",
        album_fuente=rec.get("album_fuente") or "",
        year_fuente=rec.get("year_fuente") or "",
        browser=browser,
        info=info,
        portada_hit=cuadrada,
        buscar_portada=True,
    )
    rec["album"] = resolved.get("album") or ""
    rec["year"] = resolved.get("year") or ""
    rec["album_fuente"] = resolved.get("album_fuente") or ""
    rec["year_fuente"] = resolved.get("year_fuente") or ""
    if not rec.get("track") and resolved.get("track"):
        rec["track"] = resolved["track"]
        rec["track_fuente"] = resolved.get("track_fuente") or ""
    if not rec.get("thumbnail") and (resolved.get("info") or {}).get("thumbnail"):
        rec["thumbnail"] = resolved["info"]["thumbnail"]

    metadatos = {
        "artist": rec.get("artist") or "",
        "title": rec.get("title") or "",
        "album": rec.get("album") or "",
        "album_artist": rec.get("album_artist") or rec.get("artist") or "",
        "date": rec.get("year") or "",
        "track": rec.get("track") or "1/1",
    }
    if (rec.get("track") or "1/1") == "1/1":
        metadatos["disc"] = "1/1"
    if rec.get("tag"):
        metadatos["genre"] = rec["tag"]
    metadatos = ytm.metadatos_con_video_id(metadatos, rec.get("videoId") or "", usado)
    try:
        ytm.etiquetar_m4a(produced, dest, metadatos, cover)
    except Exception as e:  # noqa: BLE001
        rec["error"] = str(e)[-400:]
        dest.unlink(missing_ok=True)
        Path(produced).unlink(missing_ok=True)
        return rec
    Path(produced).unlink(missing_ok=True)
    rec["ok"] = True
    rec["path"] = str(dest)
    if _IDX:
        # La canción recién bajada cuenta para las siguientes del plan (misma canción en dos videos).
        _indice_agregar(dest, rec.get("artist") or "", rec.get("title") or "", rec.get("duration"), rec.get("videoId") or "")
    rec["videoId_usado"] = usado
    return rec


def linea_progreso(rec: dict, i: int, n: int) -> str:
    label = f"{rec.get('artist') or ''} - {rec.get('title') or rec.get('videoId')}".strip(" -")
    folder = rec.get("folder") or "?"
    if rec.get("subida_propia"):
        return f"[{i}/{n}] ⏭️  {label} ({folder}) subida propia, no cuenta"
    if rec.get("skipped"):
        extra = ""
        if rec.get("alias_de"):
            extra = f" · alias {rec.get('videoId')} → {rec['alias_de']}"
        elif "alias " in (rec.get("error") or ""):
            extra = f" · {rec.get('error')}"
        if rec.get("match_id_actualizado"):
            extra += f" · match ID {rec['match_id_actualizado']}"
        return f"[{i}/{n}] ⏭️  {label} ({folder}) ya estaba{extra}"
    def _album_anio() -> str:
        partes = []
        if rec.get("album"):
            fu = rec.get("album_fuente") or ""
            partes.append(f"álbum {rec['album']}" + (f" [{fu}]" if fu else ""))
        if rec.get("year"):
            fu = rec.get("year_fuente") or ""
            partes.append(f"año {rec['year']}" + (f" [{fu}]" if fu else ""))
        return (" · " + " · ".join(partes)) if partes else ""
    if rec.get("ok") and rec.get("dry_run"):
        extra = " se bajaría" + (" · fallback público" if rec.get("fallback") else "") + _album_anio()
        return f"[{i}/{n}] ✅ {label} ({folder}){extra}"
    if rec.get("ok"):
        extra = (f" · {rec['fallback']}" if rec.get("fallback") else "") + _album_anio()
        return f"[{i}/{n}] ✅ {label} ({folder}){extra}"
    return f"[{i}/{n}] ❌ {label} ({folder}) {rec.get('error') or 'falló'}"


def resumen_cuentas(plan: list[dict], dry: bool) -> dict:
    propias = sum(1 for r in plan if r.get("subida_propia"))
    plan = [r for r in plan if not r.get("subida_propia")]
    would = sum(1 for r in plan if r.get("ok") and r.get("dry_run") and not r.get("skipped"))
    ok = sum(1 for r in plan if r.get("ok") and not r.get("skipped") and not r.get("dry_run"))
    skip = sum(1 for r in plan if r.get("skipped"))
    fail = sum(1 for r in plan if not r.get("ok") and not r.get("skipped"))
    fallback = sum(1 for r in plan if r.get("fallback") and r.get("ok"))
    return {"would": would, "ok": ok, "skip": skip, "fail": fail, "fallback": fallback, "total": len(plan), "dry": dry, "propias": propias}



def duplicados_locales(mac_rows: list[dict]) -> dict:
    """Grupos de archivos locales que parecen la misma canción. No borra nada."""
    from collections import defaultdict
    por_vid: dict[str, list[dict]] = defaultdict(list)
    por_clave: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in mac_rows:
        if r.get("origen") == "downloads":
            continue
        vid = (r.get("videoId") or "").strip()
        if vid:
            por_vid[vid].append(r)
        art = emp.normalize(r.get("artist") or r.get("parsed_artist") or "")
        tit = emp.normalize(r.get("title") or r.get("parsed_title") or "")
        if tit:
            por_clave[(art, tit)].append(r)

    def es_permitido(grupo: list[dict]) -> bool:
        folders = {g.get("folder") or "" for g in grupo}
        if folders & CARPETAS_ESPECIALES_LOCAL and len(folders) >= 2:
            return True
        return False

    def serial(grupo: list[dict]) -> list[dict]:
        return [{
            "path": g.get("path"), "folder": g.get("folder"),
            "artist": g.get("artist"), "title": g.get("title"),
            "duration": g.get("duration"), "videoId": g.get("videoId") or "",
        } for g in grupo]

    por_video, por_titulo, permitidos = [], [], []
    vistos_paths: set[frozenset] = set()
    for vid, grupo in por_vid.items():
        if len(grupo) < 2:
            continue
        clave = frozenset(g["path"] for g in grupo)
        vistos_paths.add(clave)
        rec = {"motivo": "mismo videoId", "videoId": vid, "archivos": serial(grupo)}
        if es_permitido(grupo):
            rec["permitido"] = True
            permitidos.append(rec)
        else:
            por_video.append(rec)
    for (art, tit), grupo in por_clave.items():
        if len(grupo) < 2:
            continue
        clave = frozenset(g["path"] for g in grupo)
        if clave in vistos_paths:
            continue
        # Si las duraciones conocidas difieren más de 3 s, no es el mismo take.
        durs = [g.get("duration") for g in grupo if g.get("duration") is not None]
        if len(durs) >= 2 and max(durs) - min(durs) > emp.DUR_OK:
            continue
        rec = {"motivo": "mismo artista+título", "artist": art, "title": tit, "archivos": serial(grupo)}
        if es_permitido(grupo):
            rec["permitido"] = True
            permitidos.append(rec)
        else:
            por_titulo.append(rec)
    return {
        "por_videoId": por_video,
        "por_titulo": por_titulo,
        "permitidos_especiales": permitidos,
        "n_problema": len(por_video) + len(por_titulo),
        "n_permitidos": len(permitidos),
    }


def escribir_revisar(pares: list[dict]) -> None:
    lineas = [
        f"Actualizado: {stamp()}",
        f"Casos para revisar a mano: {len(pares)}",
        "No se descargan solos. Si es la misma canción, no hay que bajarla; si no, se puede bajar después.",
        "",
    ]
    for i, p in enumerate(pares, 1):
        mac = f"{p.get('mac_artist') or ''} - {p.get('mac_title') or ''}".strip(" -")
        ytm = f"{p.get('ytm_artist') or ''} - {p.get('ytm_title') or ''}".strip(" -")
        lineas.append(
            f"{i}. Mac: ({p.get('mac_folder')}) {mac}  [{p.get('mac_duration')}s]"
        )
        lineas.append(
            f"   YTM: {ytm}  [{p.get('ytm_duration')}s]  {p.get('ytm_videoId') or ''}"
        )
        lineas.append(f"   Motivo: {p.get('reason') or ''} (conf {p.get('confidence')})")
        lineas.append("")
    escribir_en_salidas(REVISAR_TXT, "\n".join(lineas) + "\n")
    escribir_en_salidas(REVISAR_JSON, json.dumps({"updated": ahora().isoformat(), "n": len(pares), "pares": pares}, ensure_ascii=False, indent=2) + "\n")


def escribir_duplicados(dup: dict) -> None:
    lineas = [
        f"Actualizado: {stamp()}",
        f"Duplicados locales (no se borró nada): {dup.get('n_problema') or 0}",
        f"Copias permitidas (Rolling Sets + género): {dup.get('n_permitidos') or 0}",
        "",
    ]
    def bloquear(titulo: str, grupos: list[dict]) -> None:
        lineas.append(titulo)
        if not grupos:
            lineas.append("  (ninguno)")
            lineas.append("")
            return
        for g in grupos:
            lineas.append(f"- {g.get('motivo')} {g.get('videoId') or g.get('title') or ''}")
            for a in g.get("archivos") or []:
                lineas.append(f"    {a.get('folder')}/{Path(a.get('path') or '').name}  [{a.get('duration')}s]")
        lineas.append("")
    bloquear("Posibles duplicados no intencionales:", (dup.get("por_videoId") or []) + (dup.get("por_titulo") or []))
    bloquear("Copias permitidas en listas especiales:", dup.get("permitidos_especiales") or [])
    escribir_en_salidas(DUPLICADOS_TXT, "\n".join(lineas) + "\n")


def _fila_faltante(r: dict) -> dict:
    return {
        "kind": r.get("kind"),
        "folder": r.get("folder"),
        "artist": r.get("artist"),
        "title": r.get("title"),
        "videoId": r.get("videoId"),
        "duration": r.get("duration"),
        "channelTitle": r.get("channelTitle") or "",
        "artista_real": r.get("artista_real") or "",
    }


def faltantes_tras_corrida(plan: list[dict], dry_run: bool) -> list[dict]:
    """Temas que todavía habría que bajar, ya terminada la corrida (o en dry-run)."""
    out: list[dict] = []
    for r in plan:
        if r.get("subida_propia") or r.get("fuera_de_limite") or r.get("skipped"):
            continue
        if dry_run:
            if r.get("error") and not r.get("videoId"):
                continue
        elif r.get("ok"):
            continue
        out.append(_fila_faltante(r))
    return out


def escribir_pendientes_de_corrida(
    plan: list[dict],
    *,
    dry_run: bool = False,
    fuente: str = "",
    counts_cruce: dict | None = None,
    plan_g: list[dict] | None = None,
    plan_e: list[dict] | None = None,
    pares: list[dict] | None = None,
    dup: dict | None = None,
    resultado: dict | None = None,
) -> None:
    """Reescribe 📋 Pendientes De Música al final de la corrida, no antes de bajar."""
    counts_cruce = counts_cruce or {}
    pares = pares or []
    dup = dup or {}
    resultado = resultado or {}
    faltantes = faltantes_tras_corrida(plan, dry_run)
    por_genero: dict[str, int] = {}
    for r in faltantes:
        por_genero[r.get("folder") or "?"] = por_genero.get(r.get("folder") or "?", 0) + 1
    por_genero = dict(sorted(por_genero.items(), key=lambda kv: (-kv[1], kv[0])))
    if dry_run:
        gen_n = sum(1 for r in (plan_g or []) if not r.get("skipped") and not r.get("error"))
        esp_n = sum(1 for r in (plan_e or []) if not r.get("skipped") and not r.get("error"))
    else:
        gen_n = sum(1 for r in faltantes if r.get("kind") != "especial")
        esp_n = sum(1 for r in faltantes if r.get("kind") == "especial")
    escribir_pendientes(
        int(counts_cruce.get("solo_mac") or 0),
        len(faltantes),
        {
            "fuente": fuente,
            "cruce": counts_cruce,
            "genero_nuevos": gen_n,
            "especiales_nuevos": esp_n,
            "revisar": len(pares),
            "duplicados_locales": {
                "problema": dup.get("n_problema") or 0,
                "permitidos": dup.get("n_permitidos") or 0,
            },
            "por_genero": por_genero,
            "faltantes": faltantes,
            "dur_10_40": list(resultado.get("dur_10_40") or []),
        },
    )


def escribir_pendientes(solo_mac: int, solo_ytm_descargable: int, extra: dict) -> None:
    por_genero = extra.get("por_genero") or {}
    faltantes = extra.get("faltantes") or []
    lineas = [
        f"Actualizado: {stamp()}",
        f"💾 Solo Mac (para subir a YouTube Music): {solo_mac}",
        f"☁️ Solo YTM (se pueden bajar, playlists de género + especiales nuevas): {solo_ytm_descargable}",
        f"🔎 Por revisar (sin descarga automática): {extra.get('revisar') or 0}",
        f"📑 Duplicados locales (no se borró nada): {(extra.get('duplicados_locales') or {}).get('problema') or 0}",
        f"⏱️ Duración 10-40 s (misma canción, anotadas): {len(extra.get('dur_10_40') or [])}",
        "",
        "Por género / carpeta:",
    ]
    for folder, n in por_genero.items():
        lineas.append(f"  {folder}: {n}")
    anchos = extra.get("dur_10_40") or []
    if anchos:
        lineas.append("")
        lineas.append("Misma canción con duración entre 10 y 40 s (sin marca de versión distinta):")
        for r in anchos:
            md, yd, delta = r.get("mac_duration"), r.get("ytm_duration"), r.get("delta")
            def _s(x):
                try:
                    return f"{float(x):.0f}s"
                except (TypeError, ValueError):
                    return "?"
            lineas.append(
                f"  - ({r.get('mac_folder') or ''}) {r.get('mac_artist') or ''} — {r.get('mac_title') or ''}: "
                f"Mac {_s(md)} vs YTM {_s(yd)} (diferencia {_s(delta)})"
            )
    if faltantes:
        lineas.append("")
        lineas.append("Lista de faltantes (no se descargó nada en dry-run):")
        for r in faltantes:
            dur = r.get("duration")
            dur_s = f"  [{int(dur)}s]" if isinstance(dur, (int, float)) else ""
            lineas.append(f"  - {r.get('artist') or ''} — {r.get('title') or ''}  ({r.get('folder') or ''}{dur_s})")
    escribir_en_salidas(PENDIENTES_TXT, "\n".join(lineas) + "\n")
    data = {
        "updated": ahora().isoformat(),
        "solo_mac": solo_mac,
        "solo_ytm": solo_ytm_descargable,
        **extra,
    }
    escribir_en_salidas(PENDIENTES_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def append_registro(lineas: list[str]) -> Path:
    bloque = "\n".join(lineas) + "\n\n"
    return escribir_en_salidas(LOG_NOMBRE, bloque, append=True)


def abrir_terminal(script_command: Path, extra_args: list[str]) -> None:
    if sys.platform != "darwin":
        return
    # Abre Terminal con el .command y los args (plan ya calculado).
    args = " ".join(sh_quote(a) for a in extra_args)
    apple = f'''tell application "Terminal"
        activate
        do script {sh_quote(str(script_command) + " " + args)}
    end tell'''
    try:
        subprocess.run(["/usr/bin/osascript", "-e", apple], check=False, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        pass


def sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def command_path() -> Path | None:
    for p in (
        app_support() / "🎵 Descargar Faltantes.command",
        Path(__file__).resolve().parent / "🎵 Descargar Faltantes.command",
        Path.home() / "Desktop" / "🎵 Descargar Faltantes.command",
    ):
        if p.is_file():
            return p
    return None


def lock_path() -> Path:
    return app_support() / LOCK_NAME


def adquirir_lock() -> int | None:
    path = lock_path()
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return None
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    return fd



def correr_recuperacion_caidas(dry: bool, log_lines: list[str], music: Path,
                               browser: str | None, limit: int | None = None) -> None:
    """Detecta canciones no disponibles en YouTube Music y deja pendientes para la app.

    Nunca borra archivos del Mac ni pistas de Music.app. Si falla, lo anota
    y la corrida de descargas sigue igual.
    """
    try:
        import recuperar_ytm_caidas as rec
    except ImportError as e:
        linea = f"Recuperación YTM: no pude importar recuperar_ytm_caidas ({ytm.sanitizar_error(str(e), 160)})"
        print(linea, flush=True)
        log_lines.append(linea)
        return
    try:
        # Solo detecta y escribe pendientes; aplicar es desde Videoteca Downloader (Aprobar).
        info = rec.correr(dry=True, music=music, browser=browser, limit=limit, log_print=False)
        resumen = (info or {}).get("resumen") or "Recuperación YTM: sin resumen"
        print(resumen, flush=True)
        log_lines.append(resumen)
    except Exception as e:  # noqa: BLE001
        linea = f"Recuperación YTM: {ytm.sanitizar_error(str(e), 300)}"
        print(linea, flush=True)
        log_lines.append(linea)


def correr_borrado_retiradas(dry: bool, log_lines: list[str], music: Path,
                             mac_rows: list[dict] | None = None) -> None:
    """Espejo triple (espejo.py): género ↔ Videoteca 🌌 ↔ Mac, con tope de 20 a la Papelera.

    Lo que Gianca saca de un género o de Videoteca 🌌 sale del otro lado y su archivo va a la
    Papelera del Mac; lo que YouTube dio de baja nunca se borra (solo aviso en la campanita).
    Antes rehace el índice local para que las descargas de esta corrida queden con su videoId."""
    try:
        global _IDX_LISTO
        if not dry:
            _IDX_LISTO = False
            indice_local(music)
        import espejo
        resumen = espejo.sincronizar(dry=dry)
        print(resumen, flush=True)
        log_lines.append(resumen)
    except Exception as e:  # noqa: BLE001
        linea = f"Espejo: {ytm.sanitizar_error(str(e), 300)}"
        print(linea, flush=True)
        log_lines.append(linea)


def correr_sync_likes(log_lines: list[str] | None = None, dry: bool = False) -> None:
    """Sincroniza likes YTM ↔ Videoteca. Nunca debe cortar una corrida de descargas."""
    if dry:
        return
    script = SCRIPT_DIR / "sync_likes.py"
    if not script.is_file():
        return
    try:
        proc = subprocess.run(
            [sys.executable, "-u", str(script), "--pull"],
            cwd=str(app_support()),
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        linea = ""
        if out:
            linea = out.splitlines()[-1].strip()
        elif err:
            linea = "likes: " + ytm.sanitizar_error(err, 200)
        elif proc.returncode:
            linea = f"likes: el sync salió con código {proc.returncode}"
        else:
            linea = "likes: sincronizados"
        if linea:
            print(linea, flush=True)
            if log_lines is not None:
                log_lines.append(linea)
    except Exception as e:  # noqa: BLE001
        linea = "likes: no se pudieron sincronizar (" + ytm.sanitizar_error(str(e), 200) + "); la corrida sigue igual."
        print(linea, flush=True)
        if log_lines is not None:
            log_lines.append(linea)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default=MUSIC_DEFAULT, help="Raíz de ~/Music")
    ap.add_argument("--dry-run", action="store_true", help="Lista lo que bajaría; no escribe ni descarga")
    ap.add_argument("--sin-descargar", action="store_true", help="Igual que --dry-run: arma el plan y no baja nada")
    ap.add_argument("--limit", type=int, default=None, help="Máximo de temas nuevos a bajar (para probar)")
    ap.add_argument("--desde-launchd", action="store_true", help="Arranque silencioso del job de las 11:11")
    ap.add_argument("--plan", help="JSON con un plan ya calculado (lo usa la ventana de progreso)")
    ap.add_argument("--solo-plan", action="store_true", help="Calcula el plan y sale, sin bajar")
    ap.add_argument("--snapshot", action="store_true", help="No listas en vivo; usa el snapshot local/Drive")
    ap.add_argument("--cookies-from-browser", dest="browser", default="", help="chrome, safari, brave o firefox")
    ap.add_argument("--sin-notificar", action="store_true")
    ap.add_argument("--solo-inventario", action="store_true",
                    help="Solo reescribe los inventarios vivos de ~/Music (no baja nada, no usa el lock)")
    ap.add_argument("--solo-recuperar", action="store_true",
                    help="Solo detecta y recupera canciones caídas en YouTube Music; no descarga")
    a = ap.parse_args()
    if a.sin_descargar:
        a.dry_run = True

    if a.solo_inventario:
        fd_inv = adquirir_lock()
        if fd_inv is None:
            print("Ya hay otra corrida de descargar_faltantes.py.", file=sys.stderr)
            return 4
        try:
            anotar_borradas_finder(Path(a.dest), None, a.dry_run)
            correr_inventario_ytm()
            for p_inv in escribir_inventarios(Path(a.dest)):
                print("inventario:", p_inv)
            log_inv: list[str] = []
            correr_borrado_retiradas(a.dry_run or True, log_inv, Path(a.dest))
            # --solo-inventario es solo foto de listas: el borrado va en simulación aquí.
            correr_sync_likes(log_inv, False)
            return 0
        finally:
            try:
                os.close(fd_inv)
            except OSError:
                pass

    fd = adquirir_lock()
    if fd is None:
        print("Ya hay otra corrida de descargar_faltantes.py.", file=sys.stderr)
        return 4

    browser = a.browser or None
    music = Path(a.dest)
    log_lines: list[str] = [f"## {stamp()}"]
    cargar_alias()
    anotar_borradas_finder(music, log_lines, a.dry_run)
    plan_g: list[dict] | None = None
    plan_e: list[dict] | None = None
    pares: list[dict] | None = None
    dup: dict | None = None
    resultado: dict | None = None
    counts_cruce: dict = {}
    fuente = ""
    plan: list[dict] = []
    mac_rows: list[dict] | None = None

    try:
        if getattr(a, "solo_recuperar", False) and not a.plan:
            correr_recuperacion_caidas(a.dry_run, log_lines, music, browser, a.limit)
            correr_sync_likes(log_lines, a.dry_run)
            append_registro(log_lines)
            return 0
        if a.plan:
            data = json.loads(Path(a.plan).read_text(encoding="utf-8"))
            plan = data.get("plan") or data
            plan = [preparar_rec(r) for r in plan]
            fuente = data.get("fuente") or "plan"
            counts_cruce = data.get("cruce") or {}
        else:
            r_inv = correr_inventario_ytm()
            if r_inv:
                log_lines.append(f"Inventario YTM: {r_inv}")
            print("Listando playlists de YouTube Music…", flush=True)
            tracks, fuente = listar_ytm(browser, a.snapshot)
            print(f"  fuente: {fuente} · {len(tracks)} temas únicos", flush=True)
            print("Escaneando ~/Music y ~/Downloads…", flush=True)
            mac_rows = escanear_mac(music, extra_roots=[Path.home() / "Downloads"])
            n_lib = sum(1 for r in mac_rows if r.get("origen") != "downloads")
            n_dl = sum(1 for r in mac_rows if r.get("origen") == "downloads")
            print(f"  {n_lib} en ~/Music · {n_dl} en ~/Downloads", flush=True)
            try:
                for p_inv in escribir_inventarios(music, mac_rows, tracks, fuente):
                    log_lines.append(f"Inventario: {p_inv}")
            except Exception as e:  # noqa: BLE001
                log_lines.append(f"Inventario no escrito: {ytm.sanitizar_error(str(e), 200)}")
            print("Cruzando Mac ↔ YouTube Music…", flush=True)
            resultado = emp.emparejar(mac_rows, tracks)
            resultado = reclasificar_cruce(resultado, music)
            counts_cruce = resultado["counts"]
            ids_revisar = resultado.get("ids_revisar") or set()
            extra_revisar: list[dict] = []
            plan_g = plan_genero(resultado.get("solo_ytm_descargable") or resultado.get("solo_ytm") or [], music, mac_rows, ids_revisar, extra_revisar)
            plan_e = plan_especiales(tracks, music, mac_rows)
            # Especiales: solo ítems nuevos (los ya existentes quedan skipped).
            plan = deduplicar_plan_ytm(plan_g + plan_e)
            guardar_alias()
            try:
                chequeo = autochequeo_plan(tracks, plan, resultado, music)
                log_lines.append(chequeo["resumen"])
                print(chequeo["resumen"], flush=True)
            except Exception as e:  # noqa: BLE001
                log_lines.append(f"Autochequeo no corrió: {ytm.sanitizar_error(str(e), 200)}")
            dup = duplicados_locales(mac_rows)
            pares = list(resultado.get("revisar_pares") or [])
            seen_rev: set[tuple] = {
                ((p.get("ytm_videoId") or ""), (p.get("mac_path") or "")) for p in pares
            }
            for p in extra_revisar:
                key = ((p.get("ytm_videoId") or ""), (p.get("mac_path") or ""))
                if key not in seen_rev:
                    pares.append(p)
                    seen_rev.add(key)
            escribir_revisar(pares)
            escribir_duplicados(dup)
            nuevos = [r for r in plan if not r.get("skipped") and not r.get("error")]
            por_genero: dict[str, int] = {}
            for r in nuevos:
                por_genero[r.get("folder") or "?"] = por_genero.get(r.get("folder") or "?", 0) + 1
            por_genero = dict(sorted(por_genero.items(), key=lambda kv: (-kv[1], kv[0])))
            # 📋 Pendientes De Música se escribe al final de la corrida, cuando ya se sabe qué se bajó.
            print(
                f"  🔗 Ambos {counts_cruce.get('ambos')} · "
                f"💾 Solo Mac {counts_cruce.get('solo_mac')} · "
                f"☁️ Solo YTM descargable {sum(1 for r in plan if not r.get('skipped') and not r.get('error'))} · "
                f"🔎 Revisar {len(pares)} · "
                f"📑 Duplicados locales {dup.get('n_problema') or 0} · "
                f"⏱️ Duración 10-40s {len(resultado.get('dur_10_40') or [])}",
                flush=True,
            )

        nuevos = [r for r in plan if not r.get("skipped") and not (r.get("error") and not r.get("videoId"))]
        # Los que tienen error de falta videoId cuentan como fallidos del plan, no se "bajan".
        if a.limit is not None:
            # Aplica el límite solo a los que se intentarían bajar.
            recortados = 0
            limitados = []
            for r in plan:
                if r.get("skipped") or (r.get("error") and not r.get("ok")):
                    limitados.append(r)
                    continue
                if recortados < a.limit:
                    limitados.append(r)
                    recortados += 1
                else:
                    # Fuera del límite: no se tocan en esta corrida (no cuentan como fallidas).
                    r = dict(r)
                    r["skipped"] = True
                    r["ok"] = True
                    r["error"] = "fuera del --limit de esta corrida"
                    r["fuera_de_limite"] = True
                    limitados.append(r)
            plan = limitados
            nuevos = [r for r in plan if not r.get("skipped") and not r.get("fuera_de_limite") and not (r.get("error") and not r.get("videoId"))]

        nuevos = [r for r in nuevos if not r.get("subida_propia")]
        n_nuevos = len(nuevos)
        propias = [r for r in plan if r.get("subida_propia")]
        n_skip = sum(1 for r in plan if r.get("skipped") and not r.get("fuera_de_limite") and not r.get("subida_propia"))
        print(f"Plan: {n_nuevos} para bajar, {n_skip} ya estaban. Fuente: {fuente}", flush=True)
        if propias:
            linea_p = f"⏭️ Subidas propias omitidas (no cuentan): {len(propias)} · " + ", ".join(
                f"{(r.get('artist') or '').strip()} - {(r.get('title') or '').strip()}".strip(" -") or r.get("videoId") or "?" for r in propias[:5]
            ) + (" …" if len(propias) > 5 else "")
            print(linea_p, flush=True)
            log_lines.append(linea_p)
        log_lines.append(f"Fuente: {fuente}")
        log_lines.append(f"Plan: {n_nuevos} para bajar, {n_skip} ya estaban (de {len(plan)} del plan).")
        for r in plan:
            alias = r.get("alias_de") or ""
            err = r.get("error") or ""
            if alias or "alias " in err:
                vid = r.get("videoId") or "?"
                destino = alias or ""
                if not destino and "alias " in err:
                    # 'ya estaba (alias SRC → DST); se omite'
                    try:
                        destino = err.split("→", 1)[1].split(")", 1)[0].strip()
                    except IndexError:
                        destino = "?"
                linea_a = (
                    f"Alias: {vid} → {destino} · "
                    f"{(r.get('artist') or '').strip()} - {(r.get('title') or '').strip()}".strip(" -")
                )
                log_lines.append(linea_a)
                print(linea_a, flush=True)
        guardar_alias()

        solo_mac = int((counts_cruce or {}).get("solo_mac") or 0)
        if not a.sin_notificar and (n_nuevos > 0 or solo_mac > 0) and not a.plan:
            partes = []
            if n_nuevos:
                partes.append(f"☁️ {n_nuevos} para bajar")
            if solo_mac:
                partes.append(f"💾 {solo_mac} para subir a YTM")
            notificar(" · ".join(partes))

        if a.solo_plan or (a.desde_launchd and n_nuevos == 0 and not a.dry_run):
            # Silencioso si no hay nada que bajar (launchd). Pendientes se escriben ahora, ya cerrado el plan.
            if not a.plan:
                try:
                    escribir_pendientes_de_corrida(
                        plan, dry_run=a.dry_run or a.solo_plan, fuente=fuente,
                        counts_cruce=counts_cruce, plan_g=plan_g, plan_e=plan_e,
                        pares=pares, dup=dup, resultado=resultado,
                    )
                except NameError:
                    pass
                except Exception as e:  # noqa: BLE001
                    log_lines.append(f"Pendientes no escritos: {ytm.sanitizar_error(str(e), 200)}")
                correr_recuperacion_caidas(a.dry_run or a.solo_plan, log_lines, music, browser, a.limit)
                correr_borrado_retiradas(a.dry_run or a.solo_plan, log_lines, music, mac_rows)
                if not a.solo_plan and not a.dry_run:
                    ordenar_tags_post(log_lines, music, dry=False)
            if a.solo_plan:
                out = guardar_plan_descargas(plan, fuente, counts_cruce)
                print(f"Plan guardado en {out}")
                if n_nuevos == 0 and not a.dry_run:
                    log_lines.append("Nada nuevo que bajar.")
                    append_registro(log_lines)
                    if not a.desde_launchd:
                        print("Nada nuevo que bajar.")
                elif any("Alias:" in x for x in log_lines) or any(r.get("alias_de") for r in plan):
                    append_registro(log_lines)
                return 0
            if n_nuevos == 0 and not a.dry_run:
                log_lines.append("Nada nuevo que bajar.")
                correr_sync_likes(log_lines, False)
                append_registro(log_lines)
                if not a.desde_launchd:
                    print("Nada nuevo que bajar.")
                return 0

        if a.desde_launchd and n_nuevos > 0 and not a.dry_run:
            plan_path = app_support() / "plan_descargas.json"
            plan_path.write_text(json.dumps({"fuente": fuente, "cruce": counts_cruce, "plan": plan, "limit": a.limit}, ensure_ascii=False), encoding="utf-8")
            # Sin ventana de Terminal: desde launchd baja en este mismo proceso (la ventana fallaba en silencio).
            cmd = command_path() if os.environ.get("NEO_VENTANA") == "1" else None
            if cmd:
                abrir_terminal(cmd, ["--plan", str(plan_path)] + (["--dry-run"] if a.dry_run else []))
                print(f"Abrí la ventana de progreso para {n_nuevos} temas.")
                return 0
            # Si no hay .command, sigue en este proceso (log de launchd).
            # Ventana visual: Terminal que sigue el log en vivo (la descarga corre aquí igual).
            if sys.platform == "darwin":
                log_out = DATA_DIR / "Logs/launchd.out.log"
                visor = f'clear; echo "🎵 Descargas de música, avance en vivo (puedes cerrar esta ventana, la descarga sigue igual)"; echo; tail -n 15 -f {sh_quote(str(log_out))}'
                apple = f'tell application "Terminal"\nactivate\ndo script {json.dumps(visor)}\nend tell'
                try:
                    subprocess.run(["/usr/bin/osascript", "-e", apple], check=False, capture_output=True, text=True, timeout=20)
                except (OSError, subprocess.TimeoutExpired):
                    pass

        # Ventana / corrida visible: bajar uno a uno.
        a_bajar = [r for r in plan if not r.get("skipped") and not r.get("fuera_de_limite")]
        n = len(a_bajar)
        with tempfile.TemporaryDirectory(prefix="caratulas-faltantes-") as tmpd:
            tmp_root = Path(tmpd)
            i = 0
            _prev_skip = False
            for rec in plan:
                if rec.get("skipped") or rec.get("fuera_de_limite"):
                    continue
                i += 1
                if i > 1 and not a.dry_run and not _prev_skip:
                    # Regla: 20–40 s entre canciones; descanso de 5 min cada 30.
                    if (i - 1) % 30 == 0:
                        print("⏸️ Descanso de 5 minutos para no pasar el límite de YouTube", flush=True)
                        restante = 300
                        while restante > 0:
                            paso = 30 if restante >= 30 else restante
                            time.sleep(paso)
                            restante -= paso
                            if restante > 0:
                                m, s = divmod(restante, 60)
                                print(f"⏸️ Descanso: quedan {m}:{s:02d}", flush=True)
                    else:
                        espera = random.randint(20, 40)
                        print(f"⏳ Pausa de {espera} s entre canciones", flush=True)
                        time.sleep(espera)
                rec = bajar_item(rec, music, a.dry_run, browser, tmp_root)
                _prev_skip = bool(rec.get("skipped"))
                _err = (rec.get("error") or "").lower()
                if not rec.get("ok") and ("rate-limited" in _err or "confirm you" in _err or "try again later" in _err or "http error 429" in _err):
                    rec["error"] = ""
                    rec["fuera_de_limite"] = True
                    linea = f"⛔ YouTube limitó la sesión en [{i}/{n}]; me detengo aquí. La próxima corrida retoma desde esta canción."
                    print(linea, flush=True)
                    log_lines.append(linea)
                    break
                # refleja el rec actualizado en el plan
                for j, old in enumerate(plan):
                    if old is rec or (old.get("dest") == rec.get("dest") and old.get("kind") == rec.get("kind")):
                        plan[j] = rec
                        break
                linea = linea_progreso(rec, i, n)
                print(linea, flush=True)
                log_lines.append(linea)
                if not a.dry_run and avisar_subida_pendiente(rec):
                    linea = f"  🔔 sin ficha: te pregunto en la campanita si la subo a YouTube Music ({rec.get('videoId')})"
                    print(linea, flush=True)
                    log_lines.append(linea)

        c = resumen_cuentas(plan, a.dry_run)
        if a.dry_run:
            resumen = (
                f"Resumen dry-run: se bajarían={c['would']} omitidas={c['skip']} "
                f"fallidas={c['fail']} (de {c['total']})"
            )
        else:
            extra_fb = f" · fallback público={c['fallback']}" if c['fallback'] else ""
            resumen = (
                f"Resumen: ok={c['ok']} omitidas={c['skip']} fallidas={c['fail']}"
                f"{extra_fb} (de {c['total']})"
                + (f" · subidas propias omitidas={c['propias']} (no cuentan)" if c.get("propias") else "")
            )
        print(resumen, flush=True)
        log_lines.append(resumen)
        fallidas = [r for r in plan if not r.get("ok") and not r.get("skipped") and not r.get("fuera_de_limite")]
        if fallidas:
            log_lines.append("Fallidas:")
            for r in fallidas:
                log_lines.append(f"  - {r.get('artist')} - {r.get('title')} ({r.get('folder')}): {r.get('error')}")
        try:
            escribir_pendientes_de_corrida(
                plan, dry_run=a.dry_run, fuente=fuente,
                counts_cruce=counts_cruce,
                plan_g=plan_g, plan_e=plan_e, pares=pares, dup=dup, resultado=resultado,
            )
        except Exception as e:  # noqa: BLE001
            log_lines.append(f"Pendientes no escritos: {ytm.sanitizar_error(str(e), 200)}")
        if not a.dry_run:
            try:
                agregar_descargas_a_music_app(plan, log_lines)
            except Exception as e:  # noqa: BLE001
                linea = (
                    "Music.app: no respondió al agregar las descargas "
                    f"({ytm.sanitizar_error(str(e), 200)}); la corrida sigue igual."
                )
                print(linea, flush=True)
                log_lines.append(linea)
        if a.plan or not a.solo_plan:
            try:
                dest = Path(a.plan) if a.plan else (app_support() / "plan_descargas.json")
                extra = {"limit": a.limit} if a.limit is not None else None
                guardar_plan_descargas(plan, fuente, counts_cruce, dest, extra)
            except (OSError, TypeError, ValueError):
                pass
        correr_recuperacion_caidas(a.dry_run, log_lines, music, browser, a.limit)
        correr_borrado_retiradas(a.dry_run, log_lines, music, mac_rows)
        ordenar_tags_post(log_lines, music, dry=a.dry_run)
        correr_sync_likes(log_lines, a.dry_run)
        append_registro(log_lines)

        if not a.sin_notificar and not a.dry_run:
            if c["ok"] or c["fail"]:
                notificar(f"✅ {c['ok']} bajadas · ❌ {c['fail']} fallidas")
        return 0 if c["fail"] == 0 else 1
    except Exception as e:  # noqa: BLE001
        msg = ytm.sanitizar_error(str(e), 600)
        print(msg, file=sys.stderr)
        log_lines.append(f"❌ Error: {msg}")
        try:
            append_registro(log_lines)
        except Exception:  # noqa: S110  (ya hay un error en curso; el registro es secundario)
            pass
        if not a.sin_notificar:
            notificar(f"No pude completar las descargas: {msg[:120]}")
        return 1
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
