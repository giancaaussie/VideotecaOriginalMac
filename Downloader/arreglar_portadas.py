#!/usr/bin/env python3
"""Cambia portadas rectangulares de canciones ya bajadas por la portada original cuadrada. Si no hay original, genera un póster estilo Videoteca (no recorta la miniatura de YouTube).

Solo en el Mac, desde Videoteca/Downloader (lee plan_descargas.json de la carpeta actual).
Uso: python3 arreglar_portadas.py   (-h / --help muestra esta ayuda y sale)
"""
import json, os, subprocess, tempfile, sys
from pathlib import Path
if any(a in ("-h", "--help") for a in sys.argv[1:]):
    print(__doc__); sys.exit(0)
import portadas, ytdlp_musica as y
p = json.load(open("plan_descargas.json")); p = p if isinstance(p, list) else p.get("plan", p.get("items", []))
ok = sin = rev = 0; sinlista = []
for r in p:
    f = Path(r.get("dest") or "")
    if not f.is_file(): continue
    pr = subprocess.run(["ffprobe","-v","error","-select_streams","v","-show_entries","stream=width,height","-of","json",str(f)],capture_output=True,text=True)
    st = json.loads(pr.stdout or "{}").get("streams") or []
    if st and st[0].get("width") == st[0].get("height"): continue  # ya cuadrada
    rev += 1
    hit = portadas.buscar(r.get("artist",""), r.get("title",""), r.get("duration"))
    with tempfile.TemporaryDirectory() as td:
        img = y.bajar_miniatura(hit[0], Path(td)/"c.jpg") if hit else None
        if not img:
            img = Path(td)/"c.jpg"
            try:
                img = portadas.generar_portada(r.get("artist") or "", r.get("title") or "", img)
                hit = (None, "generada")
            except Exception:
                sin += 1; sinlista.append(f"{r.get('artist')} - {r.get('title')}"); continue
        tmp = f.with_name(f".~{f.stem}.__sqtmp__.m4a")
        q = subprocess.run(["ffmpeg","-y","-loglevel","error","-i",str(f),"-i",str(img),"-map","0:a","-map","1:v","-map_metadata","0",
                            "-c:a","copy","-c:v","mjpeg","-disposition:v:0","attached_pic","-movflags","+faststart",str(tmp)])
        if q.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 10000:
            s = f.stat(); tmp.replace(f); os.utime(f,(s.st_atime,s.st_mtime)); ok += 1
            print(f"✅ {hit[1]}: {f.name}", flush=True)
        else:
            tmp.unlink(missing_ok=True); sin += 1; sinlista.append(f.name)
Path("📋 Portadas Sin Original.txt").write_text("\n".join(sinlista) + "\n")
print(f"Revisadas rectangulares={rev} cambiadas={ok} sin_original={sin}", flush=True)
