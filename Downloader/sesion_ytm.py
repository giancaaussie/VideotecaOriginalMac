#!/usr/bin/env python3
"""Sesión de YouTube Music para Videoteca (cuenta Videoteca Original), una sola para todos.

Método principal (permanente): OAuth de Google Cloud (YouTube Data API v3) con
ytm_oauth.json + ytm_client_secret.json (proyecto 848776992133, canal Videoteca Original ☯️).
El access token se renueva solo y se guarda atómicamente (chmod 600). La app está en
Producción: el refresh token no vence. Si una llamada vuelve 401, se refresca y se
reintenta una vez.

Las cookies del navegador (cookies.txt) son un respaldo silencioso: nunca disparan
la campanita. La campanita 🔔 avisa solo si falla el OAuth permanente de verdad
(invalid_grant, sin credenciales, etc.).

estado_sesion.json mantiene los campos que ya conoce la app (revisado, ok_local,
metodo, detalle) y agrega ok_oauth. metodo: "oauth" | "local" | "ninguna".

Nunca imprime cookies ni tokens.

Uso:
  python3 sesion_ytm.py --revisar      # prueba el OAuth permanente y escribe estado_sesion.json
"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import os
import sys
import tempfile
import time
import urllib.error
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
TZ = ZoneInfo("Australia/Brisbane")
COOKIES = AQUI / "cookies.txt"
ESTADO = AQUI / "estado_sesion.json"
ORIGIN = "https://music.youtube.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
NOMBRES_SESION = ("SID", "HSID", "SSID", "APISID", "SAPISID", "__Secure-1PSID", "__Secure-1PAPISID",
                  "__Secure-1PSIDTS", "__Secure-3PSID", "__Secure-3PAPISID", "__Secure-3PSIDTS",
                  "LOGIN_INFO", "SIDCC", "__Secure-1PSIDCC", "__Secure-3PSIDCC")
TOKEN_URI = "https://oauth2.googleapis.com/token"


def ahora() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _escribir(path: Path, data: dict, modo: int = 0o600) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, modo)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fd = -1
        os.replace(tmp, path)
        os.chmod(path, modo)
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if os.path.exists(tmp) and not path.exists():
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _limpio(msg: str, n: int = 160) -> str:
    s = " ".join(str(msg or "").split())
    for marca in ("SAPISID", "Bearer ", "access_token", "refresh_token", "cookie", "client_secret"):
        if marca.lower() in s.lower():
            return "error de sesión (detalle oculto)"
    return s[:n]


class OauthError(RuntimeError):
    """Fallo real del OAuth permanente (invalid_grant, sin credenciales, etc.)."""

    def __init__(self, reason: str, detalle: str = ""):
        self.reason = reason
        super().__init__(detalle or reason)


def _razon_oauth(body: str, code: int) -> str:
    try:
        err = json.loads(body or "{}")
        return str(err.get("error") or ((err.get("error") or {}) if False else "") or
                   (err.get("error_description") if isinstance(err.get("error"), str) else "") or code)
    except Exception:  # noqa: BLE001
        return str(code)


def _razon_oauth_http(body: str, code: int) -> str:
    try:
        err = json.loads(body or "{}")
        if isinstance(err, dict):
            if isinstance(err.get("error"), str) and err.get("error"):
                return err["error"]
            errors = (err.get("error") or {})
            if isinstance(errors, dict):
                lst = errors.get("errors") or []
                if lst and isinstance(lst[0], dict) and lst[0].get("reason"):
                    return str(lst[0]["reason"])
                if errors.get("status"):
                    return str(errors["status"])
                if errors.get("message"):
                    return "error de sesión (detalle oculto)" if any(
                        m in str(errors["message"]).lower()
                        for m in ("token", "bearer", "cookie", "secret")
                    ) else str(errors["message"])[:120]
    except Exception:  # noqa: BLE001
        pass
    return str(code)


# ---------------------------------------------------------------- cookies (respaldo silencioso, nunca alertan)
def _cabeceras_desde_cookies() -> dict | None:
    if not COOKIES.is_file():
        return None
    cj = http.cookiejar.MozillaCookieJar(str(COOKIES))
    try:
        cj.load(ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError):
        return None
    yt = {c.name: c.value for c in cj if c.domain.endswith("youtube.com")}
    if not (yt.get("SAPISID") or yt.get("__Secure-3PAPISID")):
        return None
    sapisid = yt.get("SAPISID") or yt.get("__Secure-3PAPISID")
    ts = str(int(time.time()))
    firma = hashlib.sha1(f"{ts} {sapisid} {ORIGIN}".encode()).hexdigest()
    return {
        "cookie": "; ".join(f"{k}={v}" for k, v in yt.items()),
        "authorization": f"SAPISIDHASH {ts}_{firma}",
        "x-goog-authuser": "0",
        "origin": ORIGIN,
        "x-origin": ORIGIN,
        "user-agent": UA,
        "accept": "*/*",
        "content-type": "application/json",
    }


_LOCAL = None
_LOCAL_PROBADA = False
_DETALLE_LOCAL = ""
_DETALLE_OAUTH = ""


def ytmusic_local():
    """YTMusic con la sesión local del navegador, o None si venció o falla (se prueba una vez)."""
    global _LOCAL, _LOCAL_PROBADA, _DETALLE_LOCAL
    if _LOCAL_PROBADA:
        return _LOCAL
    _LOCAL_PROBADA = True
    cab = _cabeceras_desde_cookies()
    if not cab:
        _DETALLE_LOCAL = "cookies.txt no tiene una sesión iniciada en YouTube Music"
        return None
    try:
        from ytmusicapi import YTMusic
        yt = YTMusic(json.dumps(cab))
        listas = yt.get_library_playlists(limit=5) or []
        if not listas:
            _DETALLE_LOCAL = "la sesión local no ve tus playlists (venció o no está iniciada)"
            return None
        _LOCAL = yt
        return yt
    except Exception as e:  # noqa: BLE001
        _DETALLE_LOCAL = "la sesión local falló: " + _limpio(f"{type(e).__name__} {e}")
        return None


# ---------------------------------------------------------------- 1. OAuth permanente de Google Cloud
class _Cred:
    def __init__(self, tokf: Path, csf: Path):
        self.tokf = tokf
        self.tok = json.loads(tokf.read_text(encoding="utf-8"))
        cs = json.loads(csf.read_text(encoding="utf-8"))
        inner = cs.get("installed") or cs.get("web") or cs
        self.cid = inner.get("client_id") or self.tok.get("client_id")
        self.sec = inner.get("client_secret")
        if not self.tok.get("refresh_token") or not self.cid or not self.sec:
            raise OauthError("sin_credenciales", "faltan refresh token o cliente OAuth")

    def _guardar(self) -> None:
        fd, tmp = tempfile.mkstemp(prefix=self.tokf.name + ".", suffix=".tmp", dir=str(self.tokf.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.tok, f, indent=1)
                f.write("\n")
                fd = -1
            os.replace(tmp, self.tokf)
            os.chmod(self.tokf, 0o600)
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if os.path.exists(tmp) and tmp != str(self.tokf):
                try:
                    if not self.tokf.exists() or os.path.samefile(tmp, tmp):
                        if Path(tmp).exists() and Path(tmp) != self.tokf:
                            Path(tmp).unlink(missing_ok=True)
                except OSError:
                    pass

    def access(self, force: bool = False) -> str:
        if (not force and self.tok.get("access_token")
                and float(self.tok.get("expires_at") or 0) >= time.time() + 300):
            return self.tok["access_token"]
        data = urllib.parse.urlencode({
            "grant_type": "refresh_token", "refresh_token": self.tok["refresh_token"],
            "client_id": self.cid, "client_secret": self.sec,
        }).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(TOKEN_URI, data=data),
                                        timeout=60) as r:
                fresh = json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="ignore")
            reason = _razon_oauth_http(body, e.code)
            if reason == "invalid_grant" or "invalid_grant" in (body or ""):
                raise OauthError("invalid_grant", "invalid_grant") from e
            raise OauthError(reason, "no pude renovar el access token") from e
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
            raise OauthError("red", "no pude renovar el access token") from e
        if not fresh.get("access_token"):
            raise OauthError("sin_token", "Google no devolvió un access token")
        self.tok["access_token"] = fresh["access_token"]
        if fresh.get("refresh_token"):
            self.tok["refresh_token"] = fresh["refresh_token"]
        self.tok["expires_at"] = int(time.time() + float(fresh.get("expires_in", 3600)))
        if "expires_in" in fresh:
            self.tok["expires_in"] = fresh["expires_in"]
        self._guardar()
        return self.tok["access_token"]


class Oauth:
    """Data API v3 con las credenciales permanentes de Google Cloud."""

    def __init__(self):
        self.creds: list[_Cred] = []
        for tok, cs in (("ytm_oauth.json", "ytm_client_secret.json"),
                        ("ytm_oauth_backup2.json", "ytm_client_secret_backup2.json")):
            try:
                self.creds.append(_Cred(AQUI / tok, AQUI / cs))
            except Exception:  # noqa: BLE001
                continue
        self.ci = 0

    def ok(self) -> bool:
        return bool(self.creds)

    def call(self, method: str, resource: str, params: dict | None = None, body: dict | None = None) -> dict:
        if not self.creds:
            return {"_error": 0, "_reason": "sin_credenciales"}
        intentos = 0
        refrescado_401 = False
        while True:
            c = self.creds[self.ci]
            url = "https://www.googleapis.com/youtube/v3/" + resource + (
                "?" + urllib.parse.urlencode(params) if params else "")
            try:
                token = c.access()
            except OauthError as e:
                return {"_error": 401, "_reason": e.reason}
            req = urllib.request.Request(
                url, data=json.dumps(body).encode() if body is not None else None, method=method,
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                b = e.read().decode(errors="ignore")
                reason = _razon_oauth_http(b, e.code)
                if reason in ("quotaExceeded", "dailyLimitExceeded") and self.ci + 1 < len(self.creds):
                    self.ci += 1
                    refrescado_401 = False
                    continue
                if e.code == 401 and not refrescado_401:
                    refrescado_401 = True
                    try:
                        c.access(force=True)
                    except OauthError as oe:
                        return {"_error": 401, "_reason": oe.reason}
                    continue
                if e.code in (500, 503) and intentos < 3:
                    intentos += 1
                    time.sleep(3)
                    continue
                return {"_error": e.code, "_reason": reason}

    def items(self, pid: str) -> list[dict]:
        out, p = [], {"part": "snippet,status", "playlistId": pid, "maxResults": 50}
        while True:
            r = self.call("GET", "playlistItems", p)
            if r.get("_error"):
                raise RuntimeError(f"playlistItems {r.get('_reason')}")
            for x in r.get("items", []):
                sn = x.get("snippet") or {}
                vid = (sn.get("resourceId") or {}).get("videoId") or ""
                titulo = sn.get("title") or ""
                muerto = titulo in ("Deleted video", "Private video") or (
                    (x.get("status") or {}).get("privacyStatus") == "private" and not sn.get("videoOwnerChannelId"))
                out.append({"videoId": vid, "itemId": x["id"], "title": titulo, "available": not muerto})
            if not r.get("nextPageToken"):
                return out
            p["pageToken"] = r["nextPageToken"]

    def probar(self, force_refresh: bool = False) -> tuple[bool, str]:
        """Prueba barata: renueva el token si hace falta y llama channels.list?mine=true (1 cuota)."""
        if not self.creds:
            return False, "sin credenciales OAuth de Google Cloud"
        if force_refresh:
            try:
                self.creds[self.ci].access(force=True)
            except OauthError as e:
                return False, e.reason
        r = self.call("GET", "channels", {"part": "id", "mine": "true"})
        if r.get("_error"):
            return False, str(r.get("_reason") or r.get("_error"))
        if not r.get("items"):
            return False, "OAuth no ve el canal de YouTube"
        return True, ""


# Alias del nombre anterior (los otros scripts pueden seguir importando Respaldo).
Respaldo = Oauth

_OAUTH: Oauth | None = None


def respaldo() -> Oauth | None:
    """OAuth permanente (el nombre histórico era «respaldo»)."""
    global _OAUTH
    if _OAUTH is None:
        _OAUTH = Oauth()
    return _OAUTH if _OAUTH.ok() else None


def oauth() -> Oauth | None:
    return respaldo()


# ---------------------------------------------------------------- estado para la campanita
def registrar_estado(metodo: str, detalle: str | None = None) -> dict:
    if detalle is None:
        if metodo == "oauth":
            detalle = ""
        elif metodo == "local":
            detalle = _DETALLE_OAUTH or "OAuth permanente no respondió; usé la sesión local"
        else:
            detalle = _DETALLE_OAUTH or _DETALLE_LOCAL or "sin sesión permanente de YouTube Music"
    data = {
        "revisado": ahora(),
        "ok_local": metodo == "local",
        "ok_oauth": metodo == "oauth",
        "metodo": metodo,
        "detalle": detalle,
    }
    try:
        _escribir(ESTADO, data, 0o600)
    except OSError:
        pass
    try:
        import notificaciones as noti
        if metodo == "oauth":
            noti.resolver_sesion()
        else:
            noti.alerta_sesion(metodo)
    except Exception:  # noqa: BLE001
        pass
    return data


def metodo(force_refresh: bool = False) -> str:
    """Prueba el OAuth permanente primero. Las cookies solo entran si el OAuth falla."""
    global _DETALLE_OAUTH
    rs = respaldo()
    if rs is not None:
        ok, det = rs.probar(force_refresh=force_refresh)
        if ok:
            _DETALLE_OAUTH = ""
            registrar_estado("oauth")
            return "oauth"
        _DETALLE_OAUTH = det
    else:
        _DETALLE_OAUTH = "sin credenciales OAuth de Google Cloud"
    if ytmusic_local() is not None:
        registrar_estado("local")
        return "local"
    registrar_estado("ninguna")
    return "ninguna"


# ---------------------------------------------------------------- operaciones de playlist
def items_playlist(pid: str) -> list[dict]:
    """[{videoId, itemId, title, available}] de una playlist (OAuth permanente primero)."""
    rs = respaldo()
    if rs is not None:
        try:
            return rs.items(pid)
        except Exception:  # noqa: BLE001
            pass
    yt = ytmusic_local()
    if yt is not None:
        pl = yt.get_playlist(pid, limit=None) or {}
        return [{"videoId": t.get("videoId") or "", "itemId": t.get("setVideoId") or "",
                 "title": t.get("title") or "", "available": t.get("isAvailable", True) is not False}
                for t in pl.get("tracks") or [] if isinstance(t, dict)]
    raise RuntimeError("sin sesión de YouTube Music")


def quitar(pid: str, vids: set[str]) -> tuple[int, list[str]]:
    """Saca de la playlist todas las entradas de esos videoId. Devuelve (sacadas, errores)."""
    vids = {v for v in vids if v}
    if not vids:
        return 0, []
    rs = respaldo()
    if rs is not None:
        try:
            items = [it for it in rs.items(pid) if it["videoId"] in vids and it["itemId"]]
        except Exception:  # noqa: BLE001
            items = None
        else:
            if not items:
                return 0, []
            ok, errs = 0, []
            for it in items:
                r = rs.call("DELETE", "playlistItems", {"id": it["itemId"]})
                if r.get("_error"):
                    errs.append(str(r.get("_reason")))
                else:
                    ok += 1
            return ok, errs
    yt = ytmusic_local()
    if yt is not None:
        pl = yt.get_playlist(pid, limit=None) or {}
        items = [{"videoId": t.get("videoId") or "", "itemId": t.get("setVideoId") or ""}
                 for t in pl.get("tracks") or [] if isinstance(t, dict)
                 and t.get("videoId") in vids and t.get("setVideoId")]
        if not items:
            return 0, []
        try:
            yt.remove_playlist_items(pid, [{"videoId": it["videoId"], "setVideoId": it["itemId"]} for it in items])
            return len(items), []
        except Exception as e:  # noqa: BLE001
            return 0, [_limpio(f"{type(e).__name__} {e}")]
    return 0, ["sin sesión de YouTube Music"]


def agregar(pid: str, vids: list[str]) -> tuple[int, list[str]]:
    vids = [v for v in dict.fromkeys(vids) if v]
    if not vids:
        return 0, []
    rs = respaldo()
    if rs is not None:
        ok, errs = 0, []
        for v in vids:
            r = rs.call("POST", "playlistItems", {"part": "snippet"}, {
                "snippet": {"playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": v}}})
            if r.get("_error"):
                errs.append(str(r.get("_reason")))
            else:
                ok += 1
        if ok or not ytmusic_local():
            return ok, errs
    yt = ytmusic_local()
    if yt is not None:
        try:
            yt.add_playlist_items(pid, vids, duplicates=False)
            return len(vids), []
        except Exception as e:  # noqa: BLE001
            return 0, [_limpio(f"{type(e).__name__} {e}")]
    return 0, ["sin sesión de YouTube Music"]


def video_vivo(vid: str) -> bool | None:
    """True si el video sigue público en YouTube (oEmbed, sin cuenta ni cuota); None si no se sabe."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(
        f"https://www.youtube.com/watch?v={vid}", safe="")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403, 404):
            return False
        return None
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


if __name__ == "__main__":
    if "--revisar" in sys.argv:
        m = metodo(force_refresh=True)
        print(json.dumps({"metodo": m}, ensure_ascii=False))
        sys.exit(0 if m == "oauth" else 1)
    print(__doc__)
