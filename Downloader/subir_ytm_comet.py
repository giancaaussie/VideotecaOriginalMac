#!/opt/homebrew/bin/python3
"""Sube a YouTube Music, con ☄️ Comet Bot, una canción que bajó sin ficha (siempre con tu OK).

Flujo (Gianca, 2 dic 2026): descargar_faltantes.py detecta un video sin ficha recién bajado
(no venía de un canal «- Topic» o su carátula se generó) y deja un aviso «subida_pendiente» en
la campanita 🔔 de 🌌 Videoteca Original. Ahí Gianca aprieta «Subir a YT Music» u «Omitir».

Este script hace la subida en una pestaña de fondo de ☄️ Comet Bot (DevTools en
http://127.0.0.1:9222, sin robar foco: jamás Page.bringToFront ni Target.activateTarget):
  1. abre music.youtube.com/library/uploaded_songs y verifica la sesión (cuenta
     videotecaoriginal@gmail.com; si el Bot está en otra cuenta, cambia y se queda ahí);
  2. anota los videoId de tus subidas antes de subir;
  3. abre «Upload music» con el selector interceptado y pasa el .m4a (DOM.setFileInputFiles);
  4. espera el videoId nuevo de tu subida;
  5. lo anota en subidas_propias.json (el viejo en «reemplazadas») y en alias_videoid.json,
     lo suma a sus playlists + Videoteca 🌌 con el OAuth permanente (sesion_ytm.py), saca el
     videoId viejo solo después de confirmar el alta, reescribe ytm:<nuevo> en el .m4a y
     refresca índice, espejo e inventario (inventario_mac.refrescar_local).
Nunca escribe contraseñas: si Google pide iniciar sesión, para y avisa. No imprime tokens.

Uso (solo stdlib; lo llama la app):
  subir_ytm_comet.py --verificar-comet
  subir_ytm_comet.py --notif ID                 (ID = subida_pendiente:<videoId> o el videoId)
  subir_ytm_comet.py --archivo RUTA.m4a --video-id VIDEO_ID_VIEJO
  subir_ytm_comet.py --omitir ID
Imprime una sola línea JSON: {"ok": true, ...} o {"ok": false, "error": "..."}.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime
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

TZ = ZoneInfo("Australia/Brisbane")
CDP = "http://127.0.0.1:9222"
COMET_BOT = "/Applications/☄️ Comet Bot.app"
URL_SUBIDAS = "https://music.youtube.com/library/uploaded_songs"
CUENTA = "videotecaoriginal@gmail.com"
CANAL = "@VideotecaOriginal"
OMITIDAS = AQUI / "subidas_omitidas.json"
SUBIDAS = AQUI / "subidas_propias.json"
ALIAS = AQUI / "alias_videoid.json"
ESTADO_ESPEJO = AQUI / "estado_espejo.json"
INDICE = AQUI / "indice_local_cache.json"
LOCK = AQUI / "subir_ytm_comet.lock"
LOG = AQUI / "Logs" / "subir_ytm_comet.log"
DRIVE_SCRIPTS = Path.home() / "Drive/🤖 Grok Bot/🛠️ Scripts/💻 Solo MacBook/🎵 Descargas De Música"
VIDEO_ID = re.compile(r"^[\w-]{11}$")
PROHIBIDOS = {"Page.bringToFront", "Target.activateTarget"}
MSG_ABRIR = "Abre ☄️ Comet Bot desde el Dock y vuelve a intentar."
ESPERA_SUBIDA_S = 15 * 60


class Falla(RuntimeError):
    """Error con mensaje claro en español para la campanita."""


def ahora() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{ahora()} {msg}\n")
    except OSError:
        pass


def leer_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def escribir_json(path: Path, data, indent: int | None = 1) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")
    os.replace(tmp, path)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold()
    return "".join(ch for ch in s if ch.isalnum())


# ---------------------------------------------------------------- CDP mínimo (solo stdlib)
class CDPError(RuntimeError):
    pass


class WS:
    """WebSocket cliente mínimo para el DevTools de ☄️ Comet Bot (127.0.0.1:9222)."""

    def __init__(self, url: str, timeout: float = 20):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + (f"?{u.query}" if u.query else "")
        self.sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("Comet Bot cerró la conexión")
            resp += chunk
        head, self.buf = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CDPError("Comet Bot rechazó la conexión")
        self.n = 0
        self.eventos: list[dict] = []

    def _exacto(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise CDPError("Comet Bot cerró la conexión")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _enviar(self, op: int, data: bytes) -> None:
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            hdr = bytes([0x80 | op, 0x80 | n])
        elif n < 65536:
            hdr = bytes([0x80 | op, 0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr = bytes([0x80 | op, 0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(hdr + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

    def _recibir(self) -> dict:
        partes = []
        while True:
            b1, b2 = self._exacto(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exacto(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exacto(8))[0]
            if b2 & 0x80:
                m = self._exacto(4)
                data = bytes(x ^ m[i & 3] for i, x in enumerate(self._exacto(n)))
            else:
                data = self._exacto(n)
            if op == 0x9:
                self._enviar(0xA, data)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                raise CDPError("Comet Bot cerró la conexión")
            partes.append(data)
            if b1 & 0x80:
                return json.loads(b"".join(partes).decode("utf-8", "replace"))

    def call(self, method: str, params: dict | None = None, session: str | None = None,
             timeout: float = 30) -> dict:
        if method in PROHIBIDOS:
            raise CDPError(f"{method} está prohibido (roba el foco)")
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self._enviar(0x1, json.dumps(msg).encode())
        fin = time.time() + timeout
        while True:
            self.sock.settimeout(max(0.2, fin - time.time()))
            try:
                m = self._recibir()
            except socket.timeout:
                raise CDPError(f"Comet Bot no respondió a {method}") from None
            if m.get("id") == self.n:
                if "error" in m:
                    raise CDPError(f"{method}: {str(m['error'].get('message'))[:160]}")
                return m.get("result") or {}
            if "method" in m:
                self.eventos.append(m)
                del self.eventos[:-200]

    def evento(self, nombre: str, session: str | None, timeout: float) -> dict | None:
        fin = time.time() + timeout
        while True:
            for i, e in enumerate(self.eventos):
                if e.get("method") == nombre and (session is None or e.get("sessionId") == session):
                    return self.eventos.pop(i)
            resta = fin - time.time()
            if resta <= 0:
                return None
            self.sock.settimeout(max(0.2, resta))
            try:
                m = self._recibir()
            except socket.timeout:
                return None
            if "method" in m:
                self.eventos.append(m)

    def close(self) -> None:
        try:
            self._enviar(0x8, b"")
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class Pestana:
    """Pestaña de fondo propia (Target.createTarget background) con sesión CDP plana."""

    def __init__(self, ws: WS, url: str):
        self.ws = ws
        self.tid = ws.call("Target.createTarget", {"url": "about:blank", "background": True,
                                                         "newWindow": False})["targetId"]
        self.sid = ws.call("Target.attachToTarget", {"targetId": self.tid, "flatten": True})["sessionId"]
        self.call("Page.enable")
        self.call("Runtime.enable")
        # De fondo pero «activa» para la página (menús y selector de archivos), sin robar el foco del Mac.
        self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        try:
            self.call("Page.setWebLifecycleState", {"state": "active"})
        except CDPError:
            pass
        self.ir(url)

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        return self.ws.call(method, params, self.sid, timeout)

    def ir(self, url: str, espera: float = 25) -> None:
        self.call("Page.navigate", {"url": url})
        self.esperar("document.readyState === 'complete' && location.href !== 'about:blank'", espera)

    def js(self, expr: str, timeout: float = 30, gesto: bool = False):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                           "awaitPromise": True, "userGesture": gesto}, timeout)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise CDPError(str((d.get("exception") or {}).get("description") or d.get("text"))[:200])
        return (r.get("result") or {}).get("value")

    def esperar(self, expr: str, segundos: float) -> bool:
        fin = time.time() + segundos
        while time.time() < fin:
            try:
                if self.js(f"!!({expr})", timeout=10):
                    return True
            except CDPError:
                pass
            time.sleep(0.5)
        return False

    def cerrar(self) -> None:
        try:
            self.ws.call("Target.closeTarget", {"targetId": self.tid}, timeout=10)
        except (CDPError, OSError):
            pass


def cdp_version(timeout: float = 3) -> dict | None:
    try:
        with urllib.request.urlopen(CDP + "/json/version", timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8") or "{}")
            return d if d.get("webSocketDebuggerUrl") else None
    except (OSError, ValueError):
        return None


def asegurar_comet(arrancar: bool = True) -> tuple[dict, bool]:
    """(versión, estaba_encendido). Si no responde, abre ☄️ Comet Bot de fondo y espera 10 s."""
    v = cdp_version()
    if v:
        return v, True
    if not arrancar:
        raise Falla(f"☄️ Comet Bot no responde. {MSG_ABRIR}")
    if Path(COMET_BOT).is_dir():
        subprocess.run(["/usr/bin/open", "-g", "-a", COMET_BOT], capture_output=True, timeout=20, check=False)
    fin = time.time() + 10
    while time.time() < fin:
        time.sleep(0.5)
        v = cdp_version(2)
        if v:
            return v, False
    raise Falla(f"☄️ Comet Bot no respondió en 10 segundos. {MSG_ABRIR}")


# ---------------------------------------------------------------- YouTube Music en la pestaña
JS_MENU = """(() => { const d=[...document.querySelectorAll('ytmusic-popup-container tp-yt-iron-dropdown')].find(x=>getComputedStyle(x).display!=='none');
  return d ? d.innerText.split('\\n').map(s=>s.trim()).filter(Boolean).slice(0,40) : []; })()"""

JS_SIN_SESION = """(() => /accounts\\.google\\.com/.test(location.href) ||
  (!document.querySelector('ytmusic-settings-button img') &&
   [...document.querySelectorAll('a')].some(a => /ServiceLogin|signin/i.test(a.href))))()"""

JS_RECT_MENU = """(() => { const b=document.querySelector('ytmusic-settings-button');
  if(!b) return null; b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect();
  return r.width ? {x: r.left + r.width/2, y: r.top + r.height/2} : null; })()"""

JS_CERRAR_MENU = """(() => { document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',keyCode:27,bubbles:true}));
  const p=document.querySelector('ytmusic-popup-container tp-yt-iron-dropdown'); if(p && p.close) p.close(); return true; })()"""

JS_RECT_TEXTO = """((textos) => { const ok = t => textos.some(x => t === x.toLowerCase());
  const els=[...document.querySelectorAll('ytmusic-popup-container tp-yt-paper-item, ytmusic-popup-container a, ytmusic-popup-container ytd-compact-link-renderer, ytmusic-popup-container yt-formatted-string')];
  const e=els.find(el => el.offsetParent !== null && ok((el.innerText||'').trim().toLowerCase()));
  if(!e) return null; const t=e.closest('tp-yt-paper-item, a, ytd-compact-link-renderer')||e; t.scrollIntoView({block:'center'});
  const r=t.getBoundingClientRect(); return r.width ? {x: r.left + r.width/2, y: r.top + r.height/2} : null; })"""

JS_ELEGIR_CUENTA = """((email) => { const secs=[...document.querySelectorAll('ytd-account-item-section-renderer')];
  const s=secs.find(x=>((x.querySelector('ytd-account-item-section-header-renderer')||{}).textContent||'').includes(email));
  if(!s) return 'sin_cuenta'; const it=s.querySelector('ytd-account-item-renderer'); if(!it) return 'sin_item';
  (it.querySelector('tp-yt-paper-icon-item, a, #contentIcon')||it).click(); return 'ok'; })"""

JS_IDS_SUBIDAS = """(async (vueltas) => { const sleep=ms=>new Promise(r=>setTimeout(r,ms)); const ids=new Map();
  const juntar=()=>document.querySelectorAll('ytmusic-section-list-renderer ytmusic-responsive-list-item-renderer').forEach(row=>{
    const a=row.querySelector('a[href*="watch?v="]'); if(!a) return; const m=/[?&]v=([\\w-]{11})/.exec(a.getAttribute('href')||'');
    if(m && !ids.has(m[1])) ids.set(m[1], ((row.querySelector('.title')||a).textContent||'').trim()); });
  juntar(); let alto=0, quieto=0;
  for(let i=0;i<vueltas;i++){ window.scrollTo(0, document.documentElement.scrollHeight); await sleep(900); juntar();
    const h=document.documentElement.scrollHeight; if(h===alto){ if(++quieto>=3) break; } else { quieto=0; alto=h; } }
  window.scrollTo(0,0); return [...ids.entries()]; })"""

JS_ESTADO_SUBIDA = """(() => { const t=(document.body.innerText||'').slice(0,20000);
  return { lista: /upload complete|uploads? complete|subida completa|carga completa|se complet[oó] la (carga|subida)|ir a la biblioteca|go to library/i.test(t),
           error: /couldn.t upload|can.t upload|upload failed|unsupported|no se pudo (subir|cargar)|formato no compatible|error al (subir|cargar)/i.test(t),
           dialogo: !!document.querySelector('tp-yt-paper-dialog[opened], ytmusic-dialog[opened], tp-yt-paper-dialog:not([aria-hidden="true"])') }; })()"""

JS_ACEPTAR_TERMINOS = """(() => { const d=[...document.querySelectorAll('tp-yt-paper-dialog, ytmusic-dialog')].filter(x=>x.offsetParent!==null);
  for (const dd of d) { if(!/upload|subir|cargar|terms|condiciones/i.test(dd.innerText||'')) continue;
    const b=[...dd.querySelectorAll('button, tp-yt-paper-button, yt-button-renderer')].find(x=>/^(accept|aceptar|agree|acepto)$/i.test((x.innerText||'').trim()));
    if(b){ b.click(); return true; } } return false; })()"""


def clic_real(tab: Pestana, x: float, y: float) -> None:
    """Clic de mouse dentro de la página de Comet Bot (eventos CDP de la pestaña, no la pantalla del Mac)."""
    base = {"x": x, "y": y, "button": "left", "clickCount": 1, "pointerType": "mouse"}
    tab.call("Input.dispatchMouseEvent", dict(base, type="mouseMoved", button="none"))
    tab.call("Input.dispatchMouseEvent", dict(base, type="mousePressed", buttons=1))
    tab.call("Input.dispatchMouseEvent", dict(base, type="mouseReleased", buttons=0))


def clic_texto(tab: Pestana, textos: list[str]) -> bool:
    pos = tab.js(JS_RECT_TEXTO + "(" + json.dumps(textos) + ")")
    if not pos:
        return False
    clic_real(tab, pos["x"], pos["y"])
    return True


def menu_cuenta(tab: Pestana) -> list[str]:
    lineas = tab.js(JS_MENU) or []
    if lineas:
        return lineas
    pos = tab.js(JS_RECT_MENU)
    if not pos:
        return []
    clic_real(tab, pos["x"], pos["y"])
    for _ in range(10):
        time.sleep(0.5)
        lineas = tab.js(JS_MENU) or []
        if lineas:
            break
    return lineas


def cerrar_menu(tab: Pestana) -> None:
    try:
        tab.js(JS_CERRAR_MENU)
    except CDPError:
        pass
    time.sleep(0.5)


def cuenta_activa(lineas: list[str]) -> str:
    for ln in lineas[:4]:
        if "@" in ln and "." in ln:
            return ln.strip()
        if ln.strip() == CANAL:
            return CUENTA
    return ""


def cambiar_cuenta(tab: Pestana, email: str) -> None:
    menu_cuenta(tab)
    if not clic_texto(tab, ["switch account", "cambiar de cuenta", "cambiar cuenta"]):
        cerrar_menu(tab)
        raise Falla("No encontré «Cambiar de cuenta» en YouTube Music de Comet Bot.")
    time.sleep(2.5)
    r = tab.js(JS_ELEGIR_CUENTA + "(" + json.dumps(email) + ")", gesto=True)
    if r != "ok":
        cerrar_menu(tab)
        raise Falla(f"Comet Bot no tiene sesión abierta de {email}. Inicia sesión ahí en ☄️ Comet Bot y vuelve a intentar.")
    time.sleep(5)
    tab.esperar("document.readyState === 'complete' && !!document.querySelector('ytmusic-settings-button')", 20)


def preparar_sesion(tab: Pestana) -> str:
    """Deja la pestaña en la cuenta de Videoteca Original. Si estaba en otra, cambia y se queda ahí."""
    tab.esperar("!!document.querySelector('ytmusic-settings-button') || /accounts\\.google/.test(location.href)", 20)
    if tab.js(JS_SIN_SESION):
        raise Falla("YouTube Music pide iniciar sesión en ☄️ Comet Bot. Inicia sesión ahí (yo nunca escribo contraseñas) y vuelve a intentar.")
    lineas = menu_cuenta(tab)
    cerrar_menu(tab)
    previa = cuenta_activa(lineas)
    if not previa:
        raise Falla("No pude leer la cuenta de YouTube Music en ☄️ Comet Bot.")
    if previa == CUENTA:
        return previa
    cambiar_cuenta(tab, CUENTA)
    tab.ir(URL_SUBIDAS)
    lineas = menu_cuenta(tab)
    cerrar_menu(tab)
    if cuenta_activa(lineas) != CUENTA:
        raise Falla("No pude dejar YouTube Music de Comet Bot en la cuenta Videoteca Original.")
    return CUENTA


def ids_subidas(tab: Pestana, vueltas: int) -> dict[str, str]:
    tab.esperar("document.querySelectorAll('ytmusic-section-list-renderer ytmusic-responsive-list-item-renderer').length > 0"
                " || /No songs uploaded|No has subido/i.test(document.body.innerText)", 25)
    pares = tab.js(JS_IDS_SUBIDAS + f"({int(vueltas)})", timeout=180) or []
    return {vid: titulo for vid, titulo in pares}


def subir_archivo(tab: Pestana, archivo: str) -> None:
    """Abre «Upload music» con el selector interceptado y le pasa el archivo del Mac."""
    tab.call("DOM.enable")
    tab.call("Page.setInterceptFileChooserDialog", {"enabled": True})
    try:
        menu_cuenta(tab)
        if not clic_texto(tab, ["upload music", "subir música", "subir musica", "sube música"]):
            cerrar_menu(tab)
            raise Falla("No encontré «Upload music» en el menú de YouTube Music.")
        ev = tab.ws.evento("Page.fileChooserOpened", tab.sid, 15)
        if ev and ev.get("params", {}).get("backendNodeId"):
            tab.call("DOM.setFileInputFiles", {"files": [archivo], "backendNodeId": ev["params"]["backendNodeId"]})
            return
        # Respaldo: un <input type=file> ya creado por la página.
        r = tab.call("Runtime.evaluate", {"expression": "[...document.querySelectorAll('input[type=file]')].pop() || null"})
        oid = (r.get("result") or {}).get("objectId")
        if not oid:
            raise Falla("YouTube Music no abrió el selector de archivos para subir.")
        tab.call("DOM.setFileInputFiles", {"files": [archivo], "objectId": oid})
    finally:
        try:
            tab.call("Page.setInterceptFileChooserDialog", {"enabled": False})
        except CDPError:
            pass


# ---------------------------------------------------------------- archivos locales
def cargar_notif(ident: str) -> dict | None:
    import notificaciones as noti
    data = noti.cargar()
    for it in data["items"]:
        if it.get("id") == ident or (it.get("tipo") == "subida_pendiente"
                                     and ident in (it.get("video_id"), it.get("videoId"))):
            return it
    return None


def editar_notif(ident: str, cambios: dict) -> None:
    import notificaciones as noti
    data = noti.cargar()
    for it in data["items"]:
        if it.get("id") == ident:
            it.update(cambios)
            noti.guardar(data)
            return


def ruta_por_video(vid: str) -> str:
    idx = leer_json(INDICE, {})
    if isinstance(idx, dict):
        for p, val in idx.items():
            if isinstance(val, list) and len(val) > 5 and val[5] == vid and os.path.isfile(p):
                return unicodedata.normalize("NFC", p)
    return ""


def omitir(ident: str) -> dict:
    it = cargar_notif(ident)
    if not it:
        return {"ok": False, "error": "No encontré ese aviso."}
    vid = it.get("video_id") or it.get("videoId") or ""
    om = leer_json(OMITIDAS, {})
    if not isinstance(om, dict):
        om = {}
    om.setdefault("REGLA", "videoId de canciones sin ficha que Gianca no quiere subir a YouTube Music; "
                           "descargar_faltantes.py no vuelve a preguntar por ellas.")
    om.setdefault("ids", {})
    if VIDEO_ID.match(vid):
        om["ids"][vid] = {"artist": it.get("artist") or "", "title": it.get("title") or "", "fecha": ahora()}
    escribir_json(OMITIDAS, om)
    editar_notif(it["id"], {"estado": "descartada", "resuelta_en": ahora(), "accion": "omitida"})
    log(f"omitida {vid} ({it.get('artist')} - {it.get('title')})")
    return {"ok": True, "video_id": vid}


def registrar_subida(nuevo: str, viejo: str, meta: dict, nombres: list[str]) -> None:
    data = leer_json(SUBIDAS, {})
    if not isinstance(data, dict) or not isinstance(data.get("canciones"), list):
        raise Falla("subidas_propias.json no se pudo leer; no toqué nada.")
    filas = data["canciones"]
    if not any(isinstance(c, dict) and c.get("videoId") == nuevo for c in filas):
        filas.append({"videoId": nuevo, "artist": meta.get("artist") or "", "title": meta.get("title") or "",
                      "album": meta.get("album") or "", "duration": meta.get("duration"),
                      "playlists": nombres, "fecha": ahora()[:10], "origen": "subir_ytm_comet.py"})
    if viejo and viejo != nuevo:
        data.setdefault("reemplazadas", {})[viejo] = {
            "nuevo": nuevo, "artist": meta.get("artist") or "", "title": meta.get("title") or "",
            "playlist": ", ".join(nombres), "fecha": ahora()[:10],
            "nota": "video sin ficha reemplazado por subida propia con Comet Bot (aprobada en la campanita)"}
    data["total"] = len(filas)
    data["generado"] = ahora()
    escribir_json(SUBIDAS, data)
    if DRIVE_SCRIPTS.is_dir():
        try:
            shutil.copy2(SUBIDAS, DRIVE_SCRIPTS / SUBIDAS.name)
        except OSError:
            pass
    if viejo and viejo != nuevo:
        alias = leer_json(ALIAS, {})
        if isinstance(alias, dict):
            alias[viejo] = nuevo
            escribir_json(ALIAS, dict(sorted(alias.items())), indent=2)


def reubicar_espejo(viejo: str, nuevo: str) -> None:
    """El tema pasa del videoId viejo al nuevo en estado_espejo.json (nunca a la Papelera)."""
    est = leer_json(ESTADO_ESPEJO, {})
    tracks = est.get("tracks") if isinstance(est, dict) else None
    if not isinstance(tracks, dict) or viejo not in tracks:
        return
    t = tracks.pop(viejo)
    previo = tracks.get(nuevo) or {}
    t["generos"] = sorted(set(t.get("generos") or []) | set(previo.get("generos") or []))
    t["videoteca"] = bool(t.get("videoteca") or previo.get("videoteca"))
    tracks[nuevo] = t
    escribir_json(ESTADO_ESPEJO, est)


def actualizar_playlists(nuevo: str, viejo: str, pids: list[str]) -> tuple[list[str], list[str]]:
    """Suma el nuevo a cada playlist; saca el viejo solo de las que confirmaron el alta."""
    import sesion_ytm as ses
    hechas, errores = [], []
    for pid in pids:
        try:
            ya = {it.get("videoId") for it in ses.items_playlist(pid)}
            if nuevo not in ya:
                n_ok, errs = ses.agregar(pid, [nuevo])
                if not n_ok or errs:
                    errores.append(f"{pid}: {(errs or ['sin confirmación'])[0]}")
                    continue
            hechas.append(pid)
        except Exception as e:  # noqa: BLE001
            errores.append(f"{pid}: {type(e).__name__}")
    if viejo and viejo != nuevo:
        for pid in hechas:
            try:
                _n, errs = ses.quitar(pid, {viejo})
                if errs:
                    errores.append(f"quitar {pid}: {errs[0]}")
            except Exception as e:  # noqa: BLE001
                errores.append(f"quitar {pid}: {type(e).__name__}")
    return hechas, errores


def subir(archivo: str, viejo: str, notif: dict | None) -> dict:
    import espejo
    import mapeo_generos as mg
    import ytdlp_musica as ytm

    p = Path(archivo)
    if not p.is_file() and viejo:
        alt = ruta_por_video(viejo)
        p = Path(alt) if alt else p
    if not p.is_file():
        raise Falla("No encontré el archivo .m4a en el Mac (¿se movió o se borró?).")
    tags = ytm.ffprobe_tags(p)
    meta = {"artist": (notif or {}).get("artist") or tags.get("artist") or "",
            "title": (notif or {}).get("title") or tags.get("title") or p.stem,
            "album": (notif or {}).get("album") or tags.get("album") or "",
            "duration": (notif or {}).get("duration") or tags.get("duration")}
    if not tags.get("has_cover"):
        raise Falla("El archivo todavía no tiene carátula; no lo subo así.")
    pids = [x for x in ((notif or {}).get("playlist_ids") or []) if x in mg.PLAYLISTS_GENERO]
    pids.append(mg.ID_VIDEOTECA)
    nombres = [mg.PLAYLISTS_GENERO[x][0] for x in pids if x in mg.PLAYLISTS_GENERO] + ["Videoteca 🌌"]
    propias = espejo.ids_subidas_canonicos()

    _v, _encendido = asegurar_comet(arrancar=True)
    ws = WS(_v["webSocketDebuggerUrl"])
    tab = sondeo = None
    nuevo = ""
    try:
        tab = Pestana(ws, URL_SUBIDAS)
        preparar_sesion(tab)
        antes = ids_subidas(tab, vueltas=4)
        log(f"subiendo {p.name} (viejo {viejo or '-'}) · subidas visibles antes {len(antes)}")
        subir_archivo(tab, str(p))
        time.sleep(3)
        tab.js(JS_ACEPTAR_TERMINOS, gesto=True)
        sondeo = Pestana(ws, URL_SUBIDAS)
        objetivo = norm(meta["title"])
        fin = time.time() + ESPERA_SUBIDA_S
        while time.time() < fin and not nuevo:
            time.sleep(20)
            est = tab.js(JS_ESTADO_SUBIDA) or {}
            if est.get("error"):
                raise Falla("YouTube Music no aceptó el archivo (error al subir).")
            sondeo.ir(URL_SUBIDAS)
            vistos = ids_subidas(sondeo, vueltas=0)
            candidatos = [(v, t) for v, t in vistos.items() if v not in antes and v not in propias and v != viejo]
            iguales = [v for v, t in candidatos if objetivo and (norm(t) == objetivo or objetivo in norm(t) or norm(t) in objetivo)]
            if iguales:
                nuevo = iguales[0]
            elif len(candidatos) == 1 and est.get("lista"):
                nuevo = candidatos[0][0]
        if not nuevo:
            raise Falla("La subida no apareció en tus subidas de YouTube Music en 15 minutos. Revisa en music.youtube.com.")
    finally:
        for t in (sondeo,):
            if t:
                t.cerrar()
        if tab:
            tab.cerrar()
        ws.close()

    log(f"subida confirmada {viejo or '-'} → {nuevo}")
    registrar_subida(nuevo, viejo, meta, nombres)
    if viejo:
        reubicar_espejo(viejo, nuevo)
    hechas, errores = actualizar_playlists(nuevo, viejo, pids)
    try:
        espejo._parchar_library(
            {pid: {viejo} for pid in hechas} if viejo else {},
            {pid: [{"videoId": nuevo, "title": meta["title"], "artist": meta["artist"],
                    "available": True, "playlistId": pid}] for pid in hechas})
    except Exception as e:  # noqa: BLE001
        errores.append(f"library {type(e).__name__}")
    try:
        ytm.reescribir_comment_ytm(p, nuevo, motivo=f"subida propia con Comet Bot (antes {viejo or '-'})")
    except Exception as e:  # noqa: BLE001
        errores.append(f"tag {type(e).__name__}")
    try:
        import inventario_mac as inv
        inv.refrescar_local(motivo="subida", vids_quitados=[viejo] if viejo and viejo != nuevo else [])
    except Exception as e:  # noqa: BLE001
        errores.append(f"inventario {type(e).__name__}")
    for e in errores:
        log(f"aviso tras subir {nuevo}: {e}")
    return {"ok": True, "nuevo_video_id": nuevo, "viejo": viejo, "playlists": len(hechas),
            "avisos": errores[:5], "path": str(p)}


def verificar() -> dict:
    v = cdp_version()
    if v:
        try:
            ws = WS(v["webSocketDebuggerUrl"], timeout=8)
            try:
                b = ws.call("Browser.getVersion", timeout=8)
            finally:
                ws.close()
            return {"ok": True, "comet_bot": "encendido", "navegador": b.get("product", v.get("Browser", ""))}
        except (CDPError, OSError):
            pass
    return {"ok": False, "comet_bot": "cerrado", "error": f"☄️ Comet Bot no responde en 127.0.0.1:9222. {MSG_ABRIR}"}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--verificar-comet", action="store_true")
    ap.add_argument("--omitir")
    ap.add_argument("--notif")
    ap.add_argument("--archivo")
    ap.add_argument("--video-id", default="")
    a = ap.parse_args(argv)
    try:
        if a.verificar_comet:
            r = verificar()
        elif a.omitir:
            r = omitir(a.omitir)
        elif a.notif or a.archivo:
            LOCK.touch()
            with LOCK.open("w") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    raise Falla("Ya hay una subida con Comet Bot en curso; espera a que termine.") from None
                notif = None
                if a.notif:
                    notif = cargar_notif(a.notif)
                    if not notif:
                        raise Falla("No encontré ese aviso.")
                    if notif.get("estado") == "resuelta":
                        raise Falla("Esa canción ya se subió.")
                archivo = a.archivo or (notif or {}).get("path") or ""
                viejo = a.video_id or (notif or {}).get("video_id") or (notif or {}).get("videoId") or ""
                if notif:
                    editar_notif(notif["id"], {"subiendo_desde": ahora(), "error_subida": ""})
                try:
                    r = subir(archivo, viejo, notif)
                except Exception as e:
                    if notif:
                        msg = str(e) if isinstance(e, Falla) else f"No pude subirla ({type(e).__name__})."
                        editar_notif(notif["id"], {"error_subida": msg, "subiendo_desde": ""})
                    raise
                if notif:
                    editar_notif(notif["id"], {"estado": "resuelta", "resuelta_en": ahora(), "accion": "subida",
                                               "nuevo_video_id": r["nuevo_video_id"], "subiendo_desde": ""})
        else:
            print(__doc__)
            return 0
    except Falla as e:
        log(f"falla: {e}")
        r = {"ok": False, "error": str(e)}
    except (CDPError, OSError) as e:
        log(f"falla CDP: {type(e).__name__} {str(e)[:160]}")
        r = {"ok": False, "error": f"Se cortó la conexión con ☄️ Comet Bot. {MSG_ABRIR}"}
    except Exception as e:  # noqa: BLE001
        log(f"falla inesperada: {type(e).__name__} {str(e)[:160]}")
        r = {"ok": False, "error": f"No pude completar la subida ({type(e).__name__})."}
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
