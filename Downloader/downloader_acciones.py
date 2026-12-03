#!/usr/bin/env python3
"""Acciones del Downloader nativo de 🌌 Videoteca Original (sin servidor).

Lo llama la app con Process cuando Gianca aprieta un botón y termina al tiro.
Imprime una sola línea JSON: {"ok": true, "n": 1} o {"ok": false, "error": "..."}.

Uso:
  downloader_acciones.py sacar-ytm      [--todas | ID ...]
  downloader_acciones.py mantener-ytm   ID ...
  downloader_acciones.py papelera       [--todas | ID ...]
  downloader_acciones.py mantener-mac   ID ...
  downloader_acciones.py borrar-mac     ID ...   (tras ⌘⌫: sale de su género y de Videoteca 🌌)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

def _dd():
    import os as __o
    from pathlib import Path as __P
    return __P(__o.environ.get("VIDEOTECA_DATA_DIR") or (__P.home() / "Library/Application Support/Videoteca/Downloader"))



NEO = _dd()
if str(NEO) not in sys.path:
    sys.path.insert(0, str(NEO))

import confirmar_borrados as cb  # noqa: E402


def _ids_todas(pendientes: list[dict], con_path: bool) -> list[str]:
    out = []
    for it in pendientes:
        ident = str(it.get("id") or it.get("videoId") or (it.get("path") if con_path else "") or "")
        if ident:
            out.append(ident)
    return out


def aplicar(accion: str, ids: list[str], todas: bool) -> dict:
    borradas = accion in ("sacar-ytm", "mantener-ytm")
    try:
        pendientes = cb.pendientes_borradas_mac() if borradas else cb.pendientes_retiradas_ytm()
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "No pude leer las pendientes."}
    if todas:
        ids = _ids_todas(pendientes, con_path=not borradas)
    if not ids:
        return {"ok": False, "error": "No hay canciones para confirmar."}
    ok_n, errores = 0, []
    for ident in ids:
        try:
            if accion == "sacar-ytm":
                r = cb.sacar_de_ytm(ident, dry=False)
            elif accion == "mantener-ytm":
                r = cb.mantener_en_ytm(ident)
            elif accion == "papelera":
                r = cb.mover_a_papelera_mac(ident, dry=False)
            else:
                r = cb.mantener_en_mac(ident)
        except Exception:  # noqa: BLE001
            r = {"ok": False, "error": "No pude completar eso."}
        if r.get("ok"):
            ok_n += 1
        else:
            errores.append(r.get("error") or "No pude completar eso.")
    if ok_n == 0 and errores:
        return {"ok": False, "error": errores[0]}
    return {"ok": True, "n": ok_n}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    accion, resto = argv[0], argv[1:]
    if accion == "borrar-mac":
        import espejo
        r = espejo.borrar_mac([x.strip() for x in resto if x.strip()])
        print(json.dumps(r, ensure_ascii=False))
        return 0
    if accion not in ("sacar-ytm", "mantener-ytm", "papelera", "mantener-mac"):
        print(json.dumps({"ok": False, "error": "No encontré esa acción."}, ensure_ascii=False))
        return 2
    todas = "--todas" in resto and accion in ("sacar-ytm", "papelera")
    ids = [x.strip() for x in resto if x.strip() and x != "--todas"]
    r = aplicar(accion, ids, todas)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
