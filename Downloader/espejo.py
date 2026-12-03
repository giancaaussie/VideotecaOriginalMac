#!/usr/bin/env python3
"""Espejo triple de Videoteca: playlists de género ↔ Videoteca 🌌 ↔ archivos del Mac.

Guarda en estado_espejo.json la última foto sincronizada (videoId → playlists de género,
Videoteca 🌌 y archivo del Mac). En cada pasada compara la foto con YouTube Music y:

  a) Mac → YTM: lo que borras en 🌌 Videoteca Original sale de su género y de Videoteca 🌌
     (`--borrar-mac ID…`, lo llama la app al confirmar ⌘⌫). Sin red o sin sesión queda
     pendiente en borradas_mac.json (Downloader → Borradas en Mac).
  b) Lo sacas de su playlist de género → sale de Videoteca 🌌 y el archivo va a la Papelera.
  c) Lo sacas de Videoteca 🌌 → sale de su género y el archivo va a la Papelera.
  d) Tema nuevo en un género → entra a Videoteca 🌌; la descarga y el match de videoId
     los hace descargar_faltantes.py, y `--refrescar` pone la foto al día.

Nunca borra lo que YouTube dio de baja (video eliminado, privado o no disponible): eso solo
se avisa en la campanita 🔔 para que decidas. Tope de seguridad: si más de 20 temas se
irían a la Papelera en una pasada, no toca nada y avisa. Nunca rm: todo va a la Papelera.

Uso:
  python3 espejo.py --inicializar            # foto inicial desde el estado actual 1:1
  python3 espejo.py --sincronizar [--dry-run]
  python3 espejo.py --refrescar              # solo rehace los match videoId ↔ archivo (sin red)
  python3 espejo.py --borrar-mac ID [ID…]    # tras ⌘⌫ en la app
  python3 espejo.py --paridad                # informe de paridad (JSON)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
AQUI = DATA_DIR
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import mapeo_generos as mg  # noqa: E402
import notificaciones as noti  # noqa: E402
import sesion_ytm as ses  # noqa: E402

TZ = ZoneInfo("Australia/Brisbane")
ESTADO = AQUI / "estado_espejo.json"
LIBRARY = AQUI / "ytmusic_library.json"
INDICE = AQUI / "indice_local_cache.json"
ALIAS = AQUI / "alias_videoid.json"
SUBIDAS = AQUI / "subidas_propias.json"
LOG = AQUI / "Logs" / "espejo.log"
MUSIC = Path.home() / "Music"
TOPE_PAPELERA = 20
TOPE_ALTAS = 150
ID_VT = mg.ID_VIDEOTECA
ID_RS = "PLUnY8Wt2KAkM"
CARPETA_RS = "🎪 Rolling Sets"
GENEROS = list(mg.PLAYLISTS_GENERO) + [ID_RS]  # Rolling Sets cuenta como lista madre de sus temas
AUDIO = {".m4a", ".mp3", ".aac", ".flac", ".wav", ".alac", ".aiff", ".ogg", ".m4p"}


def ahora() -> datetime:
    return datetime.now(TZ)


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{ahora().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


def leer(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def escribir(path: Path, data) -> None:
    if path.resolve() == ESTADO.resolve() and isinstance(data, dict):
        prev = leer(ESTADO, {})
        nuevo_n = int(data.get("n_temas") or len(data.get("tracks") or {}))
        if isinstance(prev, dict):
            antes = int(prev.get("n_temas") or len(prev.get("tracks") or {}))
            if antes >= 100 and nuevo_n < max(100, int(antes * 0.9)):
                log(f"escribir: no sobrescribo estado_espejo.json ({antes} → {nuevo_n})")
                return
        if nuevo_n == 0:
            log("escribir: no sobrescribo estado_espejo.json vacío")
            return
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- alias y archivos del Mac
def ids_subidas_canonicos() -> set[str]:
    """videoIds de subidas propias vigentes: las de «canciones» menos los id viejos de «reemplazadas»."""
    data = leer(SUBIDAS, {})
    filas = data.get("canciones") if isinstance(data, dict) else data
    ids = {c["videoId"] for c in (filas or [])
           if isinstance(c, dict) and isinstance(c.get("videoId"), str) and len(c["videoId"]) == 11}
    reempl = data.get("reemplazadas") if isinstance(data, dict) else {}
    if isinstance(reempl, dict):
        ids -= set(reempl)
        ids |= {v.get("nuevo") for v in reempl.values()
                if isinstance(v, dict) and isinstance(v.get("nuevo"), str) and len(v["nuevo"]) == 11}
    return ids


def _alias() -> dict[str, str]:
    """videoId → representante de su grupo de alias (alias_videoid.json, en cualquier sentido).

    Los alias pueden ir en los dos sentidos (A→B y B→A), así que se arman grupos y todos los
    videoId equivalentes comparten un mismo representante. Si el grupo incluye una subida propia
    vigente, ese videoId (el de la subida de Gianca) es siempre el canónico: nunca un id oficial."""
    data = leer(ALIAS, {})
    pares = [("kkPWhXSfeBg", "CzgQLpt5B3g")]
    if isinstance(data, dict):
        pares += [(k.strip(), v.strip()) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)]
    padre: dict[str, str] = {}

    def raiz(x: str) -> str:
        padre.setdefault(x, x)
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for x, y in pares:
        if x and y:
            rx, ry = raiz(x), raiz(y)
            if rx != ry:
                padre[max(rx, ry)] = min(rx, ry)
    propias = ids_subidas_canonicos()
    grupos: dict[str, list[str]] = {}
    for x in list(padre):
        grupos.setdefault(raiz(x), []).append(x)

    def mejor(a: str, b: str) -> str:
        a_p, b_p = a in propias, b in propias
        if a_p != b_p:
            return a if a_p else b
        return a if a < b else b

    rep: dict[str, str] = {}
    for members in grupos.values():
        best = members[0]
        for m in members[1:]:
            best = mejor(best, m)
        for m in members:
            rep[m] = best
    return rep


def canon(vid: str, alias: dict[str, str]) -> str:
    v = (vid or "").strip()
    return alias.get(v, v)


def archivos_por_vid(alias: dict[str, str]) -> dict[str, list[str]]:
    """videoId canónico → archivos que existen en ~/Music (del índice con match id)."""
    idx = leer(INDICE, {})
    out: dict[str, list[str]] = {}
    if not isinstance(idx, dict):
        return out
    for key, val in idx.items():
        if not isinstance(val, list) or len(val) < 6 or not isinstance(val[5], str) or not val[5]:
            continue
        p = nfc(key)
        if Path(p).suffix.lower() not in AUDIO or "/Music/Music/" in p or not os.path.exists(p):
            continue
        out.setdefault(canon(val[5], alias), []).append(p)
    return out


def subidas() -> dict[str, list[str]]:
    """Subidas propias (subidas_propias.json → canciones): videoId → playlists registradas.

    La Data API de respaldo no ve las subidas, así que el espejo nunca las da por sacadas."""
    data = leer(SUBIDAS, {})
    out: dict[str, list[str]] = {}
    filas = data.get("canciones") if isinstance(data, dict) else data
    for c in filas or []:
        if isinstance(c, dict) and isinstance(c.get("videoId"), str) and len(c["videoId"]) == 11:
            out[c["videoId"]] = [str(x) for x in c.get("playlists") or []]
    return out


def ids_subidas() -> set[str]:
    return set(subidas())


def _pid_por_nombre(nombre: str) -> str:
    n = nfc(nombre).strip()
    for pid, (pl, _carpeta) in mg.PLAYLISTS_GENERO.items():
        if n == pl or n == " ".join(reversed(pl.split(" ", 1))):
            return pid
    for pid, alias in mg.ALIAS_PLAYLISTS_ESPECIALES.items():
        if n in alias:
            return pid
    return ""


def emparejar_huerfanos(dry: bool = False) -> list[tuple[str, str, str]]:
    """Match ID automático: archivos del Mac cuyo videoId no está en YouTube Music se emparejan
    con el tema de YTM sin archivo que tiene el mismo título y la misma duración (±4 s).
    Reescribe el comment del archivo con el videoId de YTM y deja el alias. Sin red."""
    import confirmar_borrados as cb
    alias = _alias()
    lib = leer(LIBRARY, {})
    ytm: dict[str, dict] = {}
    for pl in (lib.get("playlists") or []) if isinstance(lib, dict) else []:
        if pl.get("playlistId") not in set(GENEROS) | {ID_VT}:
            continue
        for t in pl.get("tracks") or []:
            v = canon(str(t.get("videoId") or ""), alias)
            if len(v) == 11 and t.get("available") is not False:
                ytm.setdefault(v, t)
    idx = leer(INDICE, {})
    files: dict[str, list[tuple[str, list]]] = {}
    for k, val in (idx.items() if isinstance(idx, dict) else []):
        if isinstance(val, list) and len(val) >= 6 and isinstance(val[5], str) and val[5] and os.path.exists(k) \
                and "/Music/Music/" not in k and Path(k).suffix.lower() in AUDIO:
            files.setdefault(canon(val[5], alias), []).append((nfc(k), val))
    propias = {canon(v, alias) for v in ids_subidas()}
    huerf_mac = {v: fs for v, fs in files.items() if v not in ytm and v not in propias}
    sin_archivo = {v: t for v, t in ytm.items() if v not in files}
    pares = []
    usados: set[str] = set()
    for v_mac, fs in huerf_mac.items():
        if len(fs) != 1:
            continue
        path, val = fs[0]
        t_mac, d_mac = cb.clean_title(val[3] or Path(path).stem.split(" - ", 1)[-1]), val[4]
        cands = []
        for v_y, t in sin_archivo.items():
            if v_y in usados:
                continue
            if cb.clean_title(str(t.get("title") or "")) != t_mac or not t_mac:
                continue
            try:
                if d_mac is None or t.get("duration") is None or abs(float(d_mac) - float(t["duration"])) > 4:
                    continue
            except (TypeError, ValueError):
                continue
            cands.append(v_y)
        if len(cands) == 1:
            usados.add(cands[0])
            v_y = cands[0]
            # Nunca pisar una subida propia vigente con un id ajeno.
            if v_mac in propias and v_y not in propias:
                continue
            if v_y not in propias:
                for alt in (v_y, *([k for k, r in alias.items() if r == v_y] if isinstance(alias, dict) else [])):
                    if alt in ids_subidas_canonicos():
                        v_y = alt
                        break
            pares.append((path, v_mac, v_y))
    if pares and not dry:
        import descargar_faltantes as df
        df.cargar_alias()
        for path, _v_mac, v_y in pares:
            try:
                df.aplicar_match_id_local(path, v_y)
            except Exception as e:  # noqa: BLE001
                log(f"match id: no pude reescribir {Path(path).name} ({type(e).__name__})")
        df.guardar_alias()
        idx2 = leer(INDICE, {})
        for path, _v_mac, v_y in pares:
            for k in (path, unicodedata.normalize("NFD", path)):
                if isinstance(idx2.get(k), list) and len(idx2[k]) >= 6:
                    idx2[k][5] = v_y
        escribir(INDICE, idx2)
        log(f"match id: {len(pares)} archivos emparejados con su videoId de YouTube Music")
    return pares


# ---------------------------------------------------------------- foto de YouTube Music
def foto_ytm(max_horas: float = 3.0) -> tuple[dict[str, dict], str]:
    """{pid: {"name", "tracks": [{videoId, title, artist, available}]}} de las listas del espejo.

    Usa ytmusic_library.json si es de las últimas horas (lo acaba de escribir el inventario);
    si no, lista en vivo con la sesión (OAuth permanente primero)."""
    lib = leer(LIBRARY, {})
    pls = {}
    gen = ""
    if isinstance(lib, dict):
        gen = str(lib.get("generated") or "")
        for p in lib.get("playlists") or []:
            if isinstance(p, dict) and p.get("playlistId") in set(GENEROS) | {ID_VT}:
                pls[p["playlistId"]] = {"name": p.get("name") or "", "tracks": p.get("tracks") or []}
    try:
        fresca = datetime.fromisoformat(gen) > ahora() - timedelta(hours=max_horas)
    except ValueError:
        fresca = False
    if fresca and all(pid in pls for pid in GENEROS + [ID_VT]):
        return pls, "ytmusic_library.json " + gen[:16]
    vivo = {}
    for pid in GENEROS + [ID_VT]:
        items = ses.items_playlist(pid)
        nombre = (mg.PLAYLISTS_GENERO.get(pid) or (mg.PLAYLISTS_ESPECIALES.get(pid, pid),))[0]
        vivo[pid] = {"name": nombre, "tracks": items}
    return vivo, "en vivo (" + ses.metodo() + ")"


def foto_actual(pls: dict[str, dict], alias: dict[str, str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for pid, pl in pls.items():
        for t in pl.get("tracks") or []:
            vid = canon(str(t.get("videoId") or ""), alias)
            if len(vid) != 11:
                continue
            r = out.setdefault(vid, {"generos": [], "videoteca": False, "disponible": True,
                                     "title": "", "artist": ""})
            if t.get("available") is False or t.get("isAvailable") is False:
                r["disponible"] = False
            r["title"] = r["title"] or str(t.get("title") or "")
            r["artist"] = r["artist"] or str(t.get("artist") or t.get("channelTitle") or "")
            if pid == ID_VT:
                r["videoteca"] = True
            elif pid not in r["generos"]:
                r["generos"].append(pid)
    return out


def _foto_valida(pls: dict[str, dict], prev: dict | None) -> str:
    """'' si la foto se ve completa; si no, el motivo (nunca se actúa sobre una foto rota)."""
    for pid in GENEROS + [ID_VT]:
        if pid not in pls:
            return f"falta la playlist {pid}"
    if not pls[ID_VT]["tracks"]:
        return "Videoteca 🌌 vino vacía"
    if prev:
        antes = int(prev.get("n_videoteca") or 0)
        ahora_n = len(pls[ID_VT]["tracks"])
        if antes and ahora_n < antes * 0.9:
            return f"Videoteca 🌌 bajó de {antes} a {ahora_n} de golpe"
    return ""


def armar_estado(actual: dict[str, dict], alias: dict[str, str], pls: dict[str, dict], fuente: str) -> dict:
    files = archivos_por_vid(alias)
    tracks = {}
    for vid, r in actual.items():
        tracks[vid] = {
            "generos": sorted(r["generos"]),
            "videoteca": r["videoteca"],
            "disponible": r["disponible"],
            "title": r["title"],
            "artist": r["artist"],
            "paths": files.get(vid, []),
        }
    return {
        "version": 1,
        "updated": ahora().isoformat(timespec="seconds"),
        "fuente": fuente,
        "n_videoteca": len(pls.get(ID_VT, {}).get("tracks") or []),
        "n_temas": len(tracks),
        "n_con_archivo": sum(1 for t in tracks.values() if t["paths"]),
        "tracks": tracks,
    }


# ---------------------------------------------------------------- acciones locales
def _papelera(path: str) -> str:
    import confirmar_borrados as cb
    p = Path(nfc(path))
    if p.is_file():
        try:
            import ordenar_tags_musica as tags
            tags.sacar_de_music([str(p)])
        except Exception:  # noqa: BLE001
            pass
    msg = cb.a_la_papelera(p)
    if not msg.startswith("Papelera falló"):
        cb.quitar_de_videoteca(str(p))
        _sacar_de_indice([str(p)])
    return msg


def _sacar_de_indice(paths: list[str]) -> None:
    idx = leer(INDICE, {})
    if not isinstance(idx, dict):
        return
    cambio = False
    for p in paths:
        for k in (p, nfc(p), unicodedata.normalize("NFD", p)):
            if k in idx:
                idx.pop(k)
                cambio = True
    if cambio:
        escribir(INDICE, idx)


def _parchar_library(quitados: dict[str, set[str]], agregados: dict[str, list[dict]]) -> None:
    """Refleja en ytmusic_library.json lo que se hizo, para que la próxima foto no lo repita."""
    lib = leer(LIBRARY, {})
    if not isinstance(lib, dict):
        return
    for p in lib.get("playlists") or []:
        pid = p.get("playlistId")
        if pid in quitados:
            p["tracks"] = [t for t in p.get("tracks") or [] if t.get("videoId") not in quitados[pid]]
        if pid in agregados:
            p.setdefault("tracks", []).extend(agregados[pid])
    escribir(LIBRARY, lib)


def _marcar_borrada(vid: str, r: dict, paths: list[str], origen: str) -> None:
    """borradas_mac.json: queda como resuelta (removed_ytm) para que nadie la vuelva a bajar ni preguntar."""
    import confirmar_borrados as cb
    rec = cb.registrar_borrada_mac({
        "path": paths[0] if paths else "", "title": r.get("title") or "", "artist": r.get("artist") or "",
        "videoId": vid, "status": "removed_ytm",
    })
    items = cb.cargar_borradas()
    for it in items:
        if it.get("id") == rec.get("id"):
            it["status"] = "removed_ytm"
            it["origen"] = origen
            it["resolved_at"] = ahora().isoformat(timespec="seconds")
    cb.guardar_borradas(items)


# ---------------------------------------------------------------- comandos
def inicializar() -> dict:
    alias = _alias()
    pls, fuente = foto_ytm(max_horas=24 * 7)
    motivo = _foto_valida(pls, None)
    if motivo:
        raise SystemExit(f"No inicialicé el espejo: {motivo}")
    estado = armar_estado(foto_actual(pls, alias), alias, pls, fuente)
    escribir(ESTADO, estado)
    log(f"inicializar: {estado['n_temas']} temas, {estado['n_con_archivo']} con archivo, fuente {fuente}")
    return estado


def refrescar(reindexar: bool = True) -> dict:
    """Rehace los match videoId ↔ archivo sin tocar YouTube Music (nuevas descargas, tags cambiados)."""
    if reindexar:
        try:
            import descargar_faltantes as df
            df.indice_local(MUSIC)
        except Exception as e:  # noqa: BLE001
            log(f"refrescar: no pude reindexar ({type(e).__name__})")
    try:
        emparejar_huerfanos()
    except Exception as e:  # noqa: BLE001
        log(f"refrescar: match id falló ({type(e).__name__})")
    prev = leer(ESTADO, {})
    if not isinstance(prev, dict) or not prev.get("tracks"):
        return inicializar()
    alias = _alias()
    pls, fuente = foto_ytm(max_horas=24 * 7)
    motivo = _foto_valida(pls, prev)
    if not motivo:
        estado = armar_estado(foto_actual(pls, alias), alias, pls, fuente)
        escribir(ESTADO, estado)
        if leer(ESTADO, {}).get("updated") == estado.get("updated"):
            return estado
    # Fallback: reclavea con el canónico (subida propia vigente manda) y refresca rutas.
    files = archivos_por_vid(alias)
    nuevo: dict[str, dict] = {}
    for vid, t in prev["tracks"].items():
        cv = canon(vid, alias)
        if cv in nuevo:
            for pth in t.get("paths") or []:
                if pth not in nuevo[cv]["paths"]:
                    nuevo[cv]["paths"].append(pth)
            if t.get("videoteca"):
                nuevo[cv]["videoteca"] = True
            for g in t.get("generos") or []:
                if g not in nuevo[cv]["generos"]:
                    nuevo[cv]["generos"].append(g)
        else:
            rec = dict(t)
            rec["generos"] = list(t.get("generos") or [])
            rec["paths"] = list(t.get("paths") or [])
            nuevo[cv] = rec
    for vid, t in nuevo.items():
        t["paths"] = files.get(vid, [])
    prev["tracks"] = nuevo
    prev["updated"] = ahora().isoformat(timespec="seconds")
    prev["n_temas"] = len(nuevo)
    prev["n_con_archivo"] = sum(1 for t in nuevo.values() if t["paths"])
    escribir(ESTADO, prev)
    return prev


def avisar_app() -> None:
    """Si 🌌 Videoteca Original está abierta, le pide releer ~/Music (videoteca://refrescar). No la abre."""
    import subprocess
    try:
        if subprocess.run(["/usr/bin/pgrep", "-f", "Videoteca Original.app/Contents/MacOS"],
                          capture_output=True).returncode == 0:
            subprocess.run(["/usr/bin/open", "-g", "videoteca://refrescar"], capture_output=True, timeout=10)
    except Exception:  # noqa: BLE001
        pass


def sincronizar(dry: bool = False) -> str:
    prev = leer(ESTADO, {})
    if not isinstance(prev, dict) or not prev.get("tracks"):
        est = inicializar()
        return f"Espejo: foto inicial creada ({est['n_temas']} temas)"
    alias = _alias()
    metodo = ses.metodo()
    if metodo == "oauth":
        noti.resolver_sesion()
    else:
        noti.alerta_sesion(metodo)
    try:
        pls, fuente = foto_ytm()
    except Exception as e:  # noqa: BLE001
        return f"Espejo: no pude leer YouTube Music ({type(e).__name__}); no toqué nada"
    motivo = _foto_valida(pls, prev)
    if motivo:
        log(f"sincronizar: abortado, {motivo}")
        return f"Espejo: foto incompleta ({motivo}); no toqué nada"
    actual = foto_actual(pls, alias)
    antes: dict[str, dict] = prev["tracks"]
    files = archivos_por_vid(alias)
    propias = ids_subidas()
    _sub = leer(SUBIDAS, {})
    reemplazadas = set((_sub.get("reemplazadas") or {}) if isinstance(_sub, dict) else {})

    bajas, papelera, altas = [], [], []
    for vid, a in antes.items():
        n = actual.get(vid)
        if n is None and vid in propias:
            continue  # subida propia: el respaldo no ve las subidas; nunca se da por sacada
        if n is None and vid in reemplazadas:
            continue  # su archivo ahora es tu subida propia (subir_ytm_comet.py): nunca a la Papelera
        if n and not n["disponible"]:
            bajas.append((vid, n))
            continue
        g_antes, g_ahora = set(a.get("generos") or []), set((n or {}).get("generos") or [])
        vt_antes, vt_ahora = bool(a.get("videoteca")), bool((n or {}).get("videoteca"))
        paths = files.get(vid) or [p for p in a.get("paths") or [] if os.path.exists(p)]
        if g_antes and not g_ahora and vt_ahora:
            papelera.append({"vid": vid, "r": a, "paths": paths, "quitar_de": [ID_VT], "origen": "género"})
        elif vt_antes and not vt_ahora and g_ahora:
            papelera.append({"vid": vid, "r": a, "paths": paths, "quitar_de": sorted(g_ahora),
                             "origen": "Videoteca 🌌"})
        elif (g_antes or vt_antes) and not g_ahora and not vt_ahora:
            papelera.append({"vid": vid, "r": a, "paths": paths, "quitar_de": [], "origen": "YouTube Music"})
        elif ID_RS in g_antes and ID_RS not in g_ahora and g_ahora:
            rs_paths = [p for p in paths if f"/{CARPETA_RS}/" in p]
            if rs_paths:
                papelera.append({"vid": vid, "r": a, "paths": rs_paths, "quitar_de": [], "origen": "Rolling Sets 🎪"})
    for vid, n in actual.items():
        if n["disponible"] and n["generos"] and not n["videoteca"]:
            altas.append(vid)

    for vid, n in bajas:
        noti.baja_youtube(vid, n.get("title") or "", n.get("artist") or "", (files.get(vid) or [""])[0])

    # Lo que desapareció sin rastro: si YouTube lo eliminó, es una baja (se avisa, no se borra).
    seguros = []
    for c in papelera:
        if c["origen"] == "YouTube Music" and c["vid"] not in propias:
            vivo = ses.video_vivo(c["vid"])
            if vivo is False:
                noti.baja_youtube(c["vid"], c["r"].get("title") or "", c["r"].get("artist") or "",
                                  (c["paths"] or [""])[0])
                continue
            if vivo is None:
                continue  # sin certeza: se revisa en la próxima pasada
        seguros.append(c)
    con_archivo = [c for c in seguros if c["paths"]]

    if len(con_archivo) > TOPE_PAPELERA:
        noti.tope_papelera(len(con_archivo))
        log(f"sincronizar: tope, {len(con_archivo)} a la Papelera de golpe; no toqué nada")
        return f"Espejo: {len(con_archivo)} temas saldrían de golpe (tope {TOPE_PAPELERA}); no toqué nada y te avisé"

    if dry:
        return (f"Espejo (simulación): a la Papelera {len(con_archivo)} · solo YTM {len(seguros) - len(con_archivo)}"
                f" · altas a Videoteca 🌌 {len(altas)} · bajas de YouTube {len(bajas)} · fuente {fuente}")

    quitados: dict[str, set[str]] = {}
    hechos_papelera = 0
    errores = 0
    for c in seguros:
        ok = True
        for pid in c["quitar_de"]:
            try:
                n_ok, errs = ses.quitar(pid, {c["vid"]})
            except Exception:  # noqa: BLE001
                n_ok, errs = 0, ["sin red"]
            if errs:
                ok = False
            quitados.setdefault(pid, set()).add(c["vid"])
        if not ok:
            errores += 1
            log(f"sincronizar: no pude sacar {c['vid']} de {c['quitar_de']}; reintento en la próxima pasada")
            continue
        for p in c["paths"]:
            msg = _papelera(p)
            if not msg.startswith("Papelera falló"):
                hechos_papelera += 1
        _marcar_borrada(c["vid"], c["r"], c["paths"], "espejo")
        if c["paths"]:
            noti.movida_papelera(c["vid"], c["r"].get("title") or "", c["r"].get("artist") or "", c["origen"])
        log(f"sincronizar: {c['vid']} fuera ({c['origen']}) · archivos {len(c['paths'])}")

    agregados: dict[str, list[dict]] = {}
    if altas:
        lote = altas[:TOPE_ALTAS]
        try:
            n_ok, errs = ses.agregar(ID_VT, lote)
        except Exception:  # noqa: BLE001
            n_ok, errs = 0, ["sin red"]
        if n_ok and not errs:
            agregados[ID_VT] = [{"videoId": v, "title": actual[v]["title"], "artist": actual[v]["artist"],
                                 "available": True, "playlistId": ID_VT} for v in lote]
            log(f"sincronizar: {len(lote)} temas nuevos sumados a Videoteca 🌌")
        elif errs:
            errores += 1
            log(f"sincronizar: no pude sumar {len(lote)} a Videoteca 🌌 ({errs[0]})")
    try:
        emparejar_huerfanos()
    except Exception as e:  # noqa: BLE001
        log(f"sincronizar: match id falló ({type(e).__name__})")
    if quitados or agregados:
        _parchar_library(quitados, agregados)
        import confirmar_borrados as cb
        cb.marcar_refresh()
        pls, fuente = foto_ytm(max_horas=24)
        actual = foto_actual(pls, alias)
    escribir(ESTADO, armar_estado(actual, alias, pls, fuente))
    avisar_app()
    try:
        import inventario_mac as inv
        inv.refrescar_local(motivo="sincronizar")
    except Exception as e:  # noqa: BLE001
        log(f"sincronizar: inventario local no se actualizó ({type(e).__name__})")
    return (f"Espejo: a la Papelera {hechos_papelera} · fuera de YTM {len(seguros)} · "
            f"altas a Videoteca 🌌 {len(agregados.get(ID_VT, []))} · bajas de YouTube {len(bajas)}"
            + (f" · reintentos {errores}" if errores else "") + f" · sesión {metodo}")


def borrar_mac(ids: list[str]) -> dict:
    """Tras ⌘⌫ en la app: saca de su género y de Videoteca 🌌 lo que ya está en borradas_mac.json."""
    import confirmar_borrados as cb
    items = cb.cargar_borradas()
    hechos, pendientes = 0, 0
    estado = leer(ESTADO, {})
    vids_ok: list[str] = []
    for ident in ids:
        it = cb._buscar_item(items, ident)
        if not it:
            pendientes += 1
            continue
        r = cb.sacar_de_ytm(str(it.get("id") or ident))
        if r.get("ok"):
            hechos += 1
            vid = cb.video_id_ok(it.get("videoId"))
            if vid:
                vids_ok.append(vid)
            if isinstance(estado, dict) and vid in (estado.get("tracks") or {}):
                estado["tracks"].pop(vid, None)
        else:
            pendientes += 1
    if hechos and isinstance(estado, dict):
        tracks = estado.get("tracks") or {}
        estado["tracks"] = tracks
        estado["updated"] = ahora().isoformat(timespec="seconds")
        estado["n_temas"] = len(tracks)
        estado["n_con_archivo"] = sum(1 for t in tracks.values() if t.get("paths"))
        if "n_videoteca" in estado:
            estado["n_videoteca"] = sum(1 for t in tracks.values() if t.get("videoteca"))
        escribir(ESTADO, estado)
    if hechos:
        try:
            import inventario_mac as inv
            inv.refrescar_local(motivo="baja", vids_quitados=vids_ok)
        except Exception as e:  # noqa: BLE001
            log(f"borrar-mac: inventario local no se actualizó ({type(e).__name__})")
    log(f"borrar-mac: {hechos} fuera de YouTube Music · {pendientes} quedan en Downloader")
    return {"ok": True, "n": hechos, "pendientes": pendientes}


def paridad() -> dict:
    alias = _alias()
    pls, fuente = foto_ytm(max_horas=24 * 7)
    gen_union: set[str] = set()
    for pid in GENEROS:
        gen_union |= {canon(t.get("videoId") or "", alias) for t in pls[pid]["tracks"]
                      if t.get("available") is not False}
    vt = {canon(t.get("videoId") or "", alias) for t in pls[ID_VT]["tracks"] if t.get("available") is not False}
    files = archivos_por_vid(alias)
    mac = set(files)
    idx = leer(INDICE, {})
    sin_id = sorted(nfc(k) for k, v in idx.items() if isinstance(v, list) and len(v) >= 6 and not v[5]
                    and os.path.exists(k) and Path(k).suffix.lower() in AUDIO and "/Music/Music/" not in k)
    propias = {canon(v, alias) for v in ids_subidas()}
    return {
        "fuente": fuente,
        "videoteca": len(vt), "union_generos_rs": len(gen_union), "mac_videoids": len(mac),
        "mac_archivos": sum(len(v) for v in files.values()),
        "genero_sin_videoteca": sorted(gen_union - vt),
        "videoteca_sin_genero": sorted(vt - gen_union),
        "ytm_sin_mac": sorted((gen_union | vt) - mac),
        "mac_sin_ytm": sorted(mac - (gen_union | vt) - propias),
        "mac_sin_ytm_propias": sorted((mac - (gen_union | vt)) & propias),
        "archivos_sin_videoid": sin_id,
    }


def main(argv: list[str]) -> int:
    if "--inicializar" in argv:
        e = inicializar()
        print(f"Espejo inicial: {e['n_temas']} temas · {e['n_con_archivo']} con archivo")
    elif "--sincronizar" in argv:
        print(sincronizar(dry="--dry-run" in argv))
    elif "--refrescar" in argv:
        e = refrescar(reindexar="--sin-indice" not in argv)
        print(f"Espejo: match videoId al día ({e.get('n_con_archivo')} con archivo)")
    elif "--borrar-mac" in argv:
        ids = [x for x in argv if not x.startswith("--")]
        print(json.dumps(borrar_mac(ids), ensure_ascii=False))
    elif "--paridad" in argv:
        print(json.dumps(paridad(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
