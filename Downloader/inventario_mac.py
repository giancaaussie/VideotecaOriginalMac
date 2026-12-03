#!/usr/bin/env python3
"""Inventario de YouTube Music hecho en el MacBook (solo lectura en YouTube).

1. Baja las playlists de Videoteca Original ☯️ con YouTube Data API v3 (OAuth propio,
   el mismo de fetch_ytmusic_dataapi.py) → ytmusic_dataapi.json.
2. Lo enriquece (duración, álbum, artista real) con la foto anterior ytmusic_library.json,
   subidas_propias.json y videos.list, y reescribe ytmusic_library.json en su lugar.
3. Reescribe los inventarios vivos inventario_musica.txt/json en
   «🎵 Listas De Música/ytmusic» del Drive del Mac (build_inventory.render).

Credenciales: ytm_oauth.json y ytm_client_secret.json en esta misma carpeta, con chmod 600.
Nunca dentro del Drive. No imprime tokens.
Uso: python3 inventario_mac.py           (Data API + inventario; lo llama la corrida de las 11:11)
     python3 inventario_mac.py --local   (reíndice + espejo + inventario, sin gastar cuota)
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
AQUI = DATA_DIR
sys.path.insert(0, str(SCRIPT_DIR))
TOKEN = AQUI / "ytm_oauth.json"
CLIENT = AQUI / "ytm_client_secret.json"
CRUDO = AQUI / "ytmusic_dataapi.json"
LIB = AQUI / "ytmusic_library.json"
SUBIDAS = AQUI / "subidas_propias.json"
UPLOADS_CANAL = "Music Library Uploads"


def drive_ytmusic() -> Path | None:
    for base in (Path.home() / "Drive", Path.home() / "Drive" / "Mi unidad"):
        cand = base / "🤖 Grok Bot" / "🎵 Listas De Música" / "ytmusic"
        if cand.is_dir():
            return cand
    cloud = Path.home() / "Library" / "CloudStorage"
    for pat in ("GoogleDrive-*/Mi unidad/🤖 Grok Bot/🎵 Listas De Música/ytmusic",
                "GoogleDrive-*/My Drive/🤖 Grok Bot/🎵 Listas De Música/ytmusic"):
        for p in cloud.glob(pat):
            if p.is_dir():
                return p
    return None


def escribir(dest: Path, texto: str) -> None:
    tmp = dest.with_name("." + dest.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    tmp.replace(dest)


def iso_seg(d: str | None) -> int | None:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", d or "")
    if not m:
        return None
    a, b, c, e = (int(x or 0) for x in m.groups())
    return a * 86400 + b * 3600 + c * 60 + e


def _music() -> Path:
    return Path.home() / "Music"


def _entrada_indice(v) -> dict:
    """artist/title/videoId from an indice_local_cache.json row."""
    if not isinstance(v, list) or len(v) < 6:
        return {}
    vid = v[5] or ""
    if not (isinstance(vid, str) and len(vid) == 11):
        return {}
    return {"videoId": vid, "artist": v[2] or "", "title": v[3] or ""}


def meta_por_videoid(indice: dict) -> dict[str, dict]:
    """videoId → {artist, title, paths} from the local index (existing files only)."""
    out: dict[str, dict] = {}
    for path, row in (indice or {}).items():
        rec = _entrada_indice(row)
        if not rec or not Path(path).is_file():
            continue
        item = out.setdefault(rec["videoId"], {"videoId": rec["videoId"], "artist": rec["artist"],
                                               "title": rec["title"], "paths": []})
        item["paths"].append(path)
        if rec["artist"] and not item["artist"]:
            item["artist"] = rec["artist"]
        if rec["title"] and not item["title"]:
            item["title"] = rec["title"]
    return out


def aplicar_meta_a_playlists(playlists: list[dict], meta: dict[str, dict],
                             vids_quitados: set[str] | None = None) -> int:
    """Keeps every remaining track's videoId; updates title/artist from the Mac and drops deletions."""
    quitados = vids_quitados or set()
    n = 0
    for pl in playlists:
        kept = []
        for t in pl.get("tracks") or []:
            vid = t.get("videoId")
            if vid in quitados:
                n += 1
                continue
            m = meta.get(vid) if vid else None
            if m:
                if m.get("title") and m["title"] != t.get("title"):
                    t["title"] = m["title"]
                    n += 1
                if m.get("artist") and m["artist"] != t.get("artist"):
                    t["artist"] = m["artist"]
                    n += 1
            kept.append(t)
        pl["tracks"] = kept
    return n


def _cargar_subidas() -> tuple[dict[str, dict], set[str]]:
    """({videoId: cancion}, ids canónicos vigentes: canciones menos id viejos de reemplazadas)."""
    if not SUBIDAS.is_file():
        return {}, set()
    try:
        data = json.loads(SUBIDAS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, set()
    by = {c["videoId"]: c for c in (data.get("canciones") or [])
          if isinstance(c, dict) and isinstance(c.get("videoId"), str) and len(c["videoId"]) == 11}
    vigentes = set(by)
    reempl = data.get("reemplazadas") or {}
    if isinstance(reempl, dict):
        vigentes -= set(reempl)
        vigentes |= {v.get("nuevo") for v in reempl.values()
                     if isinstance(v, dict) and isinstance(v.get("nuevo"), str) and len(v["nuevo"]) == 11}
    return by, vigentes


def _pid_de_nombre(nombre: str) -> str:
    import mapeo_generos as mg
    n = (nombre or "").strip()
    if not n:
        return ""
    for pid, (pl, _carpeta) in mg.PLAYLISTS_GENERO.items():
        if n == pl or n == " ".join(reversed(pl.split(" ", 1))):
            return pid
    for pid, alias in mg.ALIAS_PLAYLISTS_ESPECIALES.items():
        if n in alias:
            return pid
    for pid, pl in mg.PLAYLISTS_ESPECIALES.items():
        if n == pl or n == " ".join(reversed(str(pl).split(" ", 1))):
            return pid
    return ""


def fusionar_subidas_en_playlists(playlists: list[dict]) -> int:
    """Asegura que cada subida propia VIVA aparezca con su videoId real.

    La Data API a veces las omite o las devuelve como «Music Library Uploads».
    Nunca reinserta id viejos de reemplazadas. Devuelve cuántos cambios hizo.
    """
    import mapeo_generos as mg
    subs, vigentes = _cargar_subidas()
    if not vigentes:
        return 0
    # ids presentes en la foto (todas las playlists)
    presentes: set[str] = set()
    por_pid: dict[str, dict] = {}
    for pl in playlists:
        pid = pl.get("playlistId")
        if pid:
            por_pid[pid] = pl
        for t in pl.get("tracks") or []:
            vid = t.get("videoId")
            if vid:
                presentes.add(vid)
            if vid in vigentes:
                t["subida_propia"] = True
                c = subs.get(vid) or {}
                if c.get("artist") and (not t.get("artist") or t.get("artist") == UPLOADS_CANAL):
                    t["artist"] = c["artist"]
                if c.get("title") and not t.get("title"):
                    t["title"] = c["title"]
                if c.get("album") and not t.get("album"):
                    t["album"] = c["album"]
                if t.get("channelTitle") == UPLOADS_CANAL:
                    t["channelTitle"] = c.get("artist") or t.get("channelTitle")
            elif t.get("channelTitle") == UPLOADS_CANAL:
                t["subida_propia"] = True

    # Alias oficial → subida: si la foto trae el id ajeno y no el de la subida, cámbialo.
    alias_a_subida: dict[str, str] = {}
    alias_path = AQUI / "alias_videoid.json"
    if alias_path.is_file():
        try:
            alias = json.loads(alias_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            alias = {}
        if isinstance(alias, dict):
            for a, b in alias.items():
                if a in vigentes and b not in vigentes:
                    alias_a_subida[b] = a
                elif b in vigentes and a not in vigentes:
                    alias_a_subida[a] = b
    n = 0
    if alias_a_subida:
        for pl in playlists:
            for t in pl.get("tracks") or []:
                vid = t.get("videoId")
                if vid in alias_a_subida:
                    nuevo = alias_a_subida[vid]
                    t["videoId"] = nuevo
                    t["subida_propia"] = True
                    c = subs.get(nuevo) or {}
                    if c.get("artist"):
                        t["artist"] = c.get("artist") or t.get("artist")
                    if c.get("title"):
                        t["title"] = c.get("title") or t.get("title")
                    presentes.discard(vid)
                    presentes.add(nuevo)
                    n += 1

    # Vivas = vigentes que ya están en la foto o que tienen archivo local (siguen subidas).
    indice = {}
    idx_path = AQUI / "indice_local_cache.json"
    if idx_path.is_file():
        try:
            indice = json.loads(idx_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            indice = {}
    ids_indice = {v[5] for v in indice.values() if isinstance(v, list) and len(v) > 5 and v[5]}
    ytdlp_ids: set[str] = set()
    ytd = AQUI / "ytmusic_playlists_ytdlp.json"
    if ytd.is_file():
        try:
            ytdlp_ids = {t["videoId"] for t in (json.loads(ytd.read_text(encoding="utf-8")).get("tracks") or [])
                         if isinstance(t, dict) and t.get("videoId")}
        except (OSError, json.JSONDecodeError):
            ytdlp_ids = set()
    vivas = {vid for vid in vigentes if vid in presentes or vid in ytdlp_ids or vid in ids_indice}
    id_vt = getattr(mg, "ID_VIDEOTECA", "PLMhayPdDwPYs")

    def asegurar_playlist(pid: str, nombre: str) -> dict | None:
        pl = por_pid.get(pid)
        if pl is not None:
            return pl
        pl = {"name": nombre, "playlistId": pid, "tracks": []}
        playlists.append(pl)
        por_pid[pid] = pl
        return pl

    for vid in sorted(vivas):
        if vid in presentes:
            continue
        c = subs.get(vid) or {"videoId": vid, "artist": "", "title": "", "playlists": []}
        track = {
            "videoId": vid,
            "artist": c.get("artist") or "",
            "title": c.get("title") or "",
            "album": c.get("album") or "",
            "duration": c.get("duration"),
            "available": True,
            "subida_propia": True,
        }
        destinos = list(c.get("playlists") or [])
        if not destinos:
            destinos = ["Videoteca 🌌"]
        metio = False
        for nom in destinos:
            pid = _pid_de_nombre(nom)
            if not pid:
                continue
            pl = asegurar_playlist(pid, nom)
            if any(t.get("videoId") == vid for t in (pl.get("tracks") or [])):
                metio = True
                continue
            pl.setdefault("tracks", []).append(dict(track))
            metio = True
            n += 1
        if metio:
            presentes.add(vid)
    return n


def pistas_solo_mac(ids_ytm: set[str]) -> list[dict]:
    """Archivos de ~/Music que no tienen pareja en las playlists de YouTube Music."""
    idx_path = AQUI / "indice_local_cache.json"
    if not idx_path.is_file():
        return []
    try:
        indice = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    alias: dict[str, str] = {}
    paths_espejo: set[str] = set()
    try:
        import espejo
        alias = espejo._alias()
        estado = espejo.leer(espejo.ESTADO, {})
        if isinstance(estado, dict):
            for rec in (estado.get("tracks") or {}).values():
                for rp in rec.get("paths") or []:
                    paths_espejo.add(rp)
            ids_ytm = set(ids_ytm) | set((estado.get("tracks") or {}))
    except Exception:
        alias = {}
    # También los id canónicos de la foto de YTM
    ids_canon = {alias.get(v, v) for v in ids_ytm} | set(ids_ytm)
    out = []
    seen = set()
    for path, val in indice.items():
        if not isinstance(val, list) or len(val) < 6:
            continue
        if not Path(path).is_file():
            continue
        if "/Music/Music/" in path:
            continue
        if path in paths_espejo:
            continue
        vid = val[5] or ""
        cv = alias.get(vid, vid) if vid else ""
        if vid and (vid in ids_canon or cv in ids_canon):
            continue
        key = path
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "artist": val[2] or "",
            "title": val[3] or Path(path).stem,
            "videoId": vid,
            "path": path,
            "path_name": Path(path).name,
        })
    out.sort(key=lambda t: ((t["artist"] or "").lower(), (t["title"] or "").lower(), t["path_name"]))
    return out


def escribir_inventario_desde_library(lib: dict, nota: str) -> list[Path]:
    """Rewrites inventario_musica.txt/json from the local library photo (no Data API)."""
    dest = drive_ytmusic()
    if not dest:
        return []
    import build_inventory as bi
    fusionar_subidas_en_playlists(lib.get("playlists") or [])
    by = {p["playlistId"]: p for p in lib.get("playlists") or [] if p.get("playlistId")}
    data = {}
    for nombre, pid in bi.PLAYLISTS:
        p = by.get(pid)
        if not p:
            continue
        tr = []
        for t in p.get("tracks") or []:
            r = bi.trk(t)
            r["available"] = t.get("available", True) is not False
            if t.get("subida_propia"):
                r["note"] = "⬆️ Subida"
            if t.get("note") and not r.get("note"):
                r["note"] = t["note"]
            tr.append(r)
        data[pid] = {"name": nombre, "tracks": tr}
    if not data:
        return []
    motivo = bi.motivo_colapso(data, dest / "inventario_musica.json")
    if motivo:
        print(f"inventario: no sobrescribo ({motivo})", flush=True)
        return []
    todos = {t["videoId"] for p in lib.get("playlists") or [] for t in p.get("tracks") or [] if t.get("videoId")}
    sin_tc = {t["videoId"] for p in lib.get("playlists") or [] if not str(p.get("name") or "").startswith("To Check")
              for t in p.get("tracks") or [] if t.get("videoId")}
    solo = pistas_solo_mac(todos)
    extra_solo = ""
    if solo:
        extra_solo = f" 💾 Solo en el Mac: {len(solo)} (p. ej. temas inéditos sin publicar en YouTube Music)."
    fuente = [nota, f"Canciones únicas en TODAS tus playlists (videoId): {len(todos)}; sin To Check: {len(sin_tc)}. "
              "Videoteca 🌌 es la lista madre (casi todo está también en un género), así que no se suma; "
              "Rolling Sets 🎪 va aparte." + extra_solo]
    dest.mkdir(parents=True, exist_ok=True)
    txt = bi.render(data, fuente, [], bi.parse_prev(dest / "inventario_musica.txt"), solo_mac=solo)
    bi.write_atomic(dest / "inventario_musica.txt", txt)
    payload = {"generated": bi.now().isoformat(), "sources": fuente, "playlists": data}
    if solo:
        payload["solo_mac"] = solo
    bi.write_atomic(dest / "inventario_musica.json", json.dumps(payload, ensure_ascii=False, indent=1))
    return [dest / "inventario_musica.txt", dest / "inventario_musica.json"]


def refrescar_local(motivo: str = "cambio", vids_quitados: list[str] | None = None) -> dict:
    """Updates indice_local_cache.json, estado_espejo.json and inventario_musica.txt/json
    after an add, delete or tag edit. Never calls the Data API (no quota)."""
    import descargar_faltantes as df
    import espejo
    quitados = {v for v in (vids_quitados or []) if isinstance(v, str) and len(v) == 11}
    try:
        df.indice_local(_music())
        indice = df._leer_cache_indice()
    except Exception as e:  # noqa: BLE001
        indice = {}
        print(f"inventario local: no pude reindexar ({type(e).__name__})", flush=True)
    if not indice:
        try:
            indice = df._leer_cache_indice()
        except Exception:
            indice = {}
    meta = meta_por_videoid(indice)

    # estado_espejo: drop deletions, refresh paths / match ids, keep videoId + updated tags
    try:
        estado = espejo.leer(espejo.ESTADO, {})
        if isinstance(estado, dict) and estado.get("tracks") is not None:
            for vid in quitados:
                estado["tracks"].pop(vid, None)
            for vid, t in list(estado["tracks"].items()):
                m = meta.get(vid)
                if not m:
                    continue
                if m.get("title"):
                    t["title"] = m["title"]
                if m.get("artist"):
                    t["artist"] = m["artist"]
            espejo.escribir(espejo.ESTADO, estado)
        espejo.refrescar(reindexar=False)
    except Exception as e:  # noqa: BLE001
        print(f"inventario local: no pude actualizar el espejo ({type(e).__name__})", flush=True)

    # ytmusic_library.json local photo: same videoIds, refreshed tags, deletions applied
    n_lib = 0
    if LIB.is_file():
        try:
            lib = json.loads(LIB.read_text(encoding="utf-8"))
            # On tag edits, copy the new title/artist (videoId stays). On deletions,
            # drop those videoIds. A sync/add only re-renders: YTM names stay official.
            n_lib = aplicar_meta_a_playlists(
                lib.get("playlists") or [],
                meta if motivo in {"edicion", "manual"} else {},
                quitados,
            )
            if n_lib or quitados:
                lib["method"] = f"{lib.get('method', '')} · inventario local ({motivo})".strip(" ·")
                escribir(LIB, json.dumps(lib, ensure_ascii=False))
            escritos = escribir_inventario_desde_library(
                lib,
                f"Inventario local ({motivo}) desde el MacBook, {__import__('build_inventory', fromlist=['now']).now().strftime('%Y-%m-%d %H:%M')} "
                "Brisbane; sin Data API (se conserva el videoId de cada tema).",
            )
        except Exception as e:  # noqa: BLE001
            escritos = []
            print(f"inventario local: no pude reescribir inventario_musica ({type(e).__name__})", flush=True)
    else:
        escritos = []

    n_idx = sum(1 for row in indice.values() if _entrada_indice(row))
    resumen = {
        "ok": True,
        "motivo": motivo,
        "indice_con_videoid": n_idx,
        "quitados": len(quitados),
        "library_cambios": n_lib,
        "inventario": [str(p) for p in escritos],
    }
    print(f"inventario local: {motivo} · índice con videoId {n_idx} · "
          f"quitados {len(quitados)} · inventario {'sí' if escritos else 'no'}", flush=True)
    return resumen


def main() -> int:
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        return 0
    if "--local" in sys.argv[1:]:
        r = refrescar_local(motivo="manual")
        return 0 if r.get("ok") else 1
    for p in (TOKEN, CLIENT):
        if not p.is_file():
            print(f"inventario_mac: falta {p.name}", flush=True)
            return 2
        if "CloudStorage" in str(p.resolve()):
            print("inventario_mac: las credenciales no pueden vivir en el Drive", flush=True)
            return 3
        os.chmod(p, 0o600)
    import fetch_ytmusic_dataapi as f
    f.TOKEN, f.CLIENT, f.OUT = TOKEN, CLIENT, CRUDO
    code = f.main()
    if code != 0 or not CRUDO.is_file():
        print(f"inventario_mac: la Data API falló (código {code}); queda la foto anterior", flush=True)
        return code or 1
    nuevo = json.loads(CRUDO.read_text(encoding="utf-8"))
    viejo = json.loads(LIB.read_text(encoding="utf-8")) if LIB.is_file() else {"playlists": []}
    old = {}
    for p in viejo.get("playlists") or []:
        for t in p.get("tracks") or []:
            old.setdefault(t.get("videoId"), t)
    subs, _vigentes = _cargar_subidas()
    falta = set()
    for p in nuevo.get("playlists") or []:
        for t in p.get("tracks") or []:
            v = t.get("videoId")
            c = subs.get(v)
            if c:
                t.update(artist=c.get("artist") or t.get("artist"), title=c.get("title") or t.get("title"),
                         album=c.get("album"), duration=c.get("duration"), subida_propia=True)
                continue
            if t.get("channelTitle") == UPLOADS_CANAL:
                t["subida_propia"] = True  # falta agregarla a subidas_propias.json
            o = old.get(v)
            if o:
                for k in ("duration", "album", "thumbnail"):
                    if o.get(k) is not None:
                        t.setdefault(k, o[k])
                if o.get("artist") and o.get("artist") != UPLOADS_CANAL:
                    t["artist"] = o["artist"]
            if t.get("duration") is None and v:
                falta.add(v)
    fusionar_subidas_en_playlists(nuevo.get("playlists") or [])
    if falta:
        api = f.API()
        lista = sorted(falta)
        durs = {}
        for i in range(0, len(lista), 50):
            j = api.get("videos", {"part": "contentDetails", "id": ",".join(lista[i:i + 50]), "maxResults": 50})
            for it in j.get("items") or []:
                durs[it["id"]] = iso_seg((it.get("contentDetails") or {}).get("duration"))
        for p in nuevo["playlists"]:
            for t in p["tracks"]:
                if t.get("videoId") in durs:
                    t["duration"] = durs[t["videoId"]]
    nuevo["method"] = f"{nuevo.get('method', '')} · enriquecido en el Mac (foto anterior + subidas_propias + videos.list)"
    escribir(LIB, json.dumps(nuevo, ensure_ascii=False))
    sin_reg = sorted({t["videoId"] for p in nuevo["playlists"] for t in p["tracks"]
                      if t.get("channelTitle") == UPLOADS_CANAL and t.get("videoId") not in subs})
    # Inventario vivo (mismo formato que build_inventory.py)
    dest = drive_ytmusic()
    if dest:
        import build_inventory as bi
        by = {p["playlistId"]: p for p in nuevo["playlists"]}
        data = {}
        for nombre, pid in bi.PLAYLISTS:
            p = by.get(pid)
            if not p:
                continue
            tr = []
            for t in p["tracks"]:
                r = bi.trk(t)
                r["available"] = t.get("available", True) is not False
                if t.get("subida_propia"):
                    r["note"] = "⬆️ Subida"
                tr.append(r)
            data[pid] = {"name": nombre, "tracks": tr}
        todos = {t["videoId"] for p in nuevo["playlists"] for t in p["tracks"] if t.get("videoId")}
        sin_tc = {t["videoId"] for p in nuevo["playlists"] if not p["name"].startswith("To Check")
                  for t in p["tracks"] if t.get("videoId")}
        fuente = [f"YouTube Data API v3 (OAuth Videoteca Original ☯️) desde el MacBook, {bi.now().strftime('%Y-%m-%d %H:%M')} "
                  "Brisbane; ⬆️ = subida propia.",
                  f"Canciones únicas en TODAS tus playlists (videoId): {len(todos)}; sin To Check: {len(sin_tc)}. "
                  "Videoteca 🌌 es la lista madre (casi todo está también en un género), así que no se suma; "
                  "Rolling Sets 🎪 va aparte. Sumar las 18 playlists daría ~6700, que cuenta lo mismo 2 o 3 veces."]
        motivo = bi.motivo_colapso(data, dest / "inventario_musica.json")
        if motivo:
            print(f"inventario_mac: no sobrescribo el inventario ({motivo})", flush=True)
        else:
            todos_ids = {t["videoId"] for p in nuevo["playlists"] for t in p["tracks"] if t.get("videoId")}
            solo = pistas_solo_mac(todos_ids)
            if solo:
                fuente[1] += f" 💾 Solo en el Mac: {len(solo)}."
            txt = bi.render(data, fuente, [], bi.parse_prev(dest / "inventario_musica.txt"), solo_mac=solo)
            bi.write_atomic(dest / "inventario_musica.txt", txt)
            payload = {"generated": bi.now().isoformat(), "sources": fuente, "playlists": data}
            if solo:
                payload["solo_mac"] = solo
            bi.write_atomic(dest / "inventario_musica.json", json.dumps(payload, ensure_ascii=False, indent=1))
    unicos = len({t["videoId"] for p in nuevo["playlists"] for t in p["tracks"] if t.get("videoId")})
    print(f"inventario_mac: OK {unicos} canciones únicas (videoId) en "
          f"{len(nuevo['playlists'])} playlists; subidas sin registrar: {len(sin_reg)} {' '.join(sin_reg[:20])}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
