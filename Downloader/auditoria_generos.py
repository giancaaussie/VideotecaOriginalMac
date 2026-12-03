#!/usr/bin/env python3
"""🔎 Auditoría por género: YouTube Music ↔ carpetas de ~/Music ↔ Music.app (Vishva, 20 nov 2026).

Solo lectura: no baja, no borra, no mueve, no toca playlists. Compara por género:
  • YTM: playlist de género (mapeo_generos.PLAYLISTS_GENERO) + Rolling Sets 🎪.
  • Carpeta: ~/Music/<Género>/*.m4a (mismas reglas de escaneo que descargar_faltantes.py).
  • Music.app: playlist de usuario del género (nombre_playlist_musica: «Hip-Hop 🧯», «🌙 Lo-Fi»…).
Cruce YTM → archivo con las mismas reglas del descargador (videoId exacto, alias verificados,
existe_local con la guardia de versiones). Una canción cuenta una sola vez por género.

Uso:  python3 auditoria_generos.py [--snapshot] [--sin-music] [--genero Hip-Hop] [--json salida.json]
Salida: «📋 Auditoría Por Género.txt» en la carpeta del script y en 🎵 Listas De Música del Drive.
Sin tokens: YTM se lee con yt-dlp (cookies privadas, nunca se imprimen) o con el snapshot local.
Código de salida: 0 todo igual · 1 hay diferencias · 2 no se pudo leer algo.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

# --- Rutas (empaquetado en la app): SCRIPT_DIR = código inmutable; DATA_DIR = datos vivos ---
import os as _os
from pathlib import Path as _P
SCRIPT_DIR = _P(__file__).resolve().parent
DATA_DIR = _P(_os.environ.get("VIDEOTECA_DATA_DIR") or (_P.home() / "Library/Application Support/Videoteca/Downloader"))
APP = DATA_DIR
sys.path.insert(0, str(SCRIPT_DIR))
import descargar_faltantes as df  # noqa: E402
import mapeo_generos as mg  # noqa: E402


def generos() -> list[tuple[str, str, str]]:
    """[(playlistId, nombre YTM, carpeta)]"""
    out = [(pid, nombre, carpeta) for pid, (nombre, carpeta) in mg.PLAYLISTS_GENERO.items()]
    for pid, info in mg.PLAYLISTS_DESCARGA_APARTE.items():
        out.append((pid, mg.PLAYLISTS_ESPECIALES.get(pid) or info.get("album") or pid, info["carpeta"]))
    return out


def cargar_propias() -> dict[str, dict]:
    try:
        data = json.loads((APP / "subidas_propias.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {c["videoId"]: c for c in data.get("canciones") or [] if c.get("videoId")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", action="store_true", help="YTM desde el snapshot local (sin red)")
    ap.add_argument("--snapshot-file", default="", help="JSON {tracks:[{videoId, playlist_ids…}]} (p. ej. ytmusic_playlists_ytdlp.json)")
    ap.add_argument("--sin-music", action="store_true", help="No consultar Music.app")
    ap.add_argument("--genero", default="", help="Solo esta carpeta (p. ej. Hip-Hop)")
    ap.add_argument("--music", default=str(Path.home() / "Music"))
    ap.add_argument("--json", default="")
    ap.add_argument("--sin-escribir", action="store_true", help="No guarda el informe (solo pantalla)")
    a = ap.parse_args()
    music = Path(a.music)

    df.cargar_alias()
    filas = df.escanear_mac(music)
    df.indice_local(music)
    por_carpeta: dict[str, list[dict]] = defaultdict(list)
    for f in filas:
        por_carpeta[f["folder"]].append(f)

    try:
        if a.snapshot_file:
            tracks = json.loads(Path(a.snapshot_file).read_text(encoding="utf-8"))["tracks"]
            fuente = f"archivo {a.snapshot_file}"
        else:
            tracks, fuente = df.listar_ytm(None, a.snapshot)
    except Exception as e:  # noqa: BLE001
        print(f"No pude leer YouTube Music: {e}")
        return 2
    propias = cargar_propias()
    vid_a_carpetas: dict[str, set[str]] = defaultdict(set)
    ytm_por_pid: dict[str, list[dict]] = defaultdict(list)
    for t in tracks:
        for pid in t.get("playlist_ids") or []:
            ytm_por_pid[pid].append(t)

    filas_rep = []
    total_ok = True
    detalle: list[str] = []
    resumen: dict = {}
    for pid, nombre, carpeta in generos():
        if a.genero and carpeta != a.genero:
            continue
        locales = por_carpeta.get(carpeta, [])
        rutas_carpeta = {df._nfc(f["path"]) for f in locales}
        vids_ytm: set[str] = set()
        emparejadas: set[str] = set()
        falta: list[str] = []
        otra_carpeta: list[str] = []
        funados: list[str] = []
        items = ytm_por_pid.get(pid, [])
        for t in items:
            vid = t.get("videoId") or ""
            if not vid or vid in vids_ytm:
                continue
            vids_ytm.add(vid)
            if carpeta not in ("Rolling Sets", "🎪 Rolling Sets"):
                vid_a_carpetas[vid].add(carpeta)
            p = propias.get(vid) or {}
            rec = {"videoId": vid, "artist": t.get("artist") or p.get("artist") or "",
                   "title": t.get("title") or p.get("title") or "",
                   "duration": t.get("duration") or p.get("duration"),
                   "channelTitle": t.get("channelTitle") or ""}
            etiqueta = f"{rec['artist']} — {rec['title']} [{vid}]"
            if df.es_funado(rec):
                funados.append(etiqueta)
                continue
            exactos = [df._nfc(str(x)) for x in df._paths_de_videoid(vid)]
            en_carpeta = [x for x in exactos if x in rutas_carpeta]
            hallado = None
            if en_carpeta:
                emparejadas.update(en_carpeta)  # cortes (Tiny Desk) con el mismo videoId
                continue
            if rec["title"]:
                hallado = df.buscar_por_videoid(vid, rec["artist"], rec["title"], rec["duration"],
                                                rec["channelTitle"]) or df.existe_local(rec, music)
            if hallado and df._nfc(str(hallado)) in rutas_carpeta:
                emparejadas.add(df._nfc(str(hallado)))
            elif hallado:
                otra_carpeta.append(f"{etiqueta} → {Path(hallado).parent.name}/{Path(hallado).name}")
            else:
                falta.append(etiqueta)
        sobra = sorted(Path(x).name for x in rutas_carpeta - emparejadas)

        n_music = None
        falta_music: list[str] = []
        sobra_music: list[str] = []
        dup_music = 0
        if not a.sin_music:
            pl = df.nombre_playlist_musica(carpeta)
            rutas = df._rutas_en_playlist_musica(pl) if pl else None
            if rutas is None:
                n_music = -1
            else:
                norm = [df._nfc(x.replace("file://", "")) for x in rutas]
                dup_music = len(norm) - len(set(norm))
                n_music = len(set(norm))
                falta_music = sorted(Path(x).name for x in rutas_carpeta - set(norm))
                sobra_music = sorted(x for x in set(norm) - rutas_carpeta)
        n_ytm = len(vids_ytm) - len(funados)
        igual = (not falta and not otra_carpeta and not sobra and not falta_music and not sobra_music
                 and dup_music == 0 and n_music not in (-1,)
                 and n_ytm == len(rutas_carpeta) == (n_music if n_music is not None else len(rutas_carpeta)))
        total_ok &= igual
        filas_rep.append(f"{'✅' if igual else '❌'} {carpeta:<22} YTM {n_ytm:>4} · carpeta {len(rutas_carpeta):>4} · "
                         f"Music.app {('—' if n_music is None else ('sin respuesta' if n_music == -1 else n_music)):>4}")
        resumen[carpeta] = {"ytm": n_ytm, "carpeta": len(rutas_carpeta), "music": n_music, "igual": igual,
                            "falta_en_carpeta": falta, "en_otra_carpeta": otra_carpeta, "sobra_en_carpeta": sobra,
                            "falta_en_music": falta_music, "sobra_en_music": sobra_music,
                            "duplicados_music": dup_music, "funados_en_ytm": funados}
        if not igual:
            detalle.append(f"\n── {carpeta} ({nombre})")
            for titulo, lista in (("☁️ En YTM, sin archivo", falta), ("📁 En YTM, archivo en otra carpeta", otra_carpeta),
                                  ("💾 En la carpeta, no en YTM", sobra), ("🎵 En la carpeta, no en Music.app", falta_music),
                                  ("🎵 En Music.app, no en la carpeta", sobra_music), ("🚫 Funados en YTM", funados)):
                if lista:
                    detalle.append(f"  {titulo} ({len(lista)}):")
                    detalle.extend(f"    - {x}" for x in lista[:60])
                    if len(lista) > 60:
                        detalle.append(f"    … y {len(lista) - 60} más")
            if dup_music:
                detalle.append(f"  🎵 Repetidas en la playlist de Music.app: {dup_music}")

    cruzados = {v: sorted(c) for v, c in vid_a_carpetas.items() if len(c) > 1}
    if cruzados and not a.genero:
        total_ok = False
        detalle.append(f"\n── Mismo videoId en 2+ géneros de YTM ({len(cruzados)})")
        detalle.extend(f"    - {v}: {', '.join(c)}" for v, c in sorted(cruzados.items()))
    texto = "\n".join([
        f"🔎 Auditoría por género · {df.stamp()}",
        f"Fuente YTM: {fuente}",
        "Resultado: " + ("✅ TODO IGUAL" if total_ok else "❌ hay diferencias"),
        "", *filas_rep, *detalle, "",
    ])
    print(texto)
    if not a.genero and not a.sin_escribir:
        try:
            df.escribir_en_salidas("📋 Auditoría Por Género.txt", texto)
        except Exception as e:  # noqa: BLE001
            print(f"(no pude escribir el informe: {e})")
    if a.json:
        Path(a.json).write_text(json.dumps({"resumen": resumen, "cruzados": cruzados, "fuente": fuente},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if total_ok else 1


if __name__ == "__main__":
    sys.exit(main())
