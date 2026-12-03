#!/usr/bin/env python3
"""Solo lectura: baja playlists propias, 🌌 Videoteca y Liked Music (LM) por YouTube Data API v3.
No escribe en YouTube ni en el inventario vivo del Drive. No imprime tokens.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN = Path("/home/box/state/ytmusic/oauth.json")
CLIENT = Path("/home/box/.secrets/ytmusic_client_secret.json")
OUT = Path("/workspace/_tmp/neo/ytmusic_library.json")
TZ = ZoneInfo("Australia/Brisbane")
SECRETISH = re.compile(r"[A-Za-z0-9_\-./+=]{24,}")
DRIVE_PREFIX = "/workspace/"


def sanitize(msg: str) -> str:
    return SECRETISH.sub("[…]", str(msg).replace("\n", " "))[:300]


def read_json(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


class Failure(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


class API:
    def __init__(self):
        if str(TOKEN.resolve()).startswith(DRIVE_PREFIX) or str(CLIENT.resolve()).startswith(DRIVE_PREFIX):
            raise Failure(3, "las credenciales no pueden vivir dentro de /workspace")
        self.token = read_json(TOKEN)
        self.client = read_json(CLIENT)
        self.calls = 0
        self.ensure()

    def ensure(self):
        if not self.token.get("access_token") and not self.token.get("refresh_token"):
            raise Failure(2, "Sesión OAuth incompleta.")
        expiry = float(self.token.get("expires_at") or 0)
        if not self.token.get("access_token") or expiry < time.time() + 300:
            self.refresh()

    def refresh(self):
        if not self.token.get("refresh_token"):
            raise Failure(2, "Falta refresh_token; renovar sesión.")
        inner = self.client.get("installed") or self.client.get("web") or self.client
        if not inner.get("client_id") or not inner.get("client_secret"):
            raise Failure(3, "Cliente OAuth incompleto.")
        data = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": self.token["refresh_token"],
            "client_id": inner["client_id"],
            "client_secret": inner["client_secret"],
        }).encode()
        try:
            req = urllib.request.Request("https://oauth2.googleapis.com/token", data=data)
            with urllib.request.urlopen(req, timeout=60) as r:
                fresh = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise Failure(2, f"Error renovando OAuth (HTTP {e.code}).")
        except Exception:
            raise Failure(1, "Error de red/respuesta renovando OAuth.")
        if not fresh.get("access_token"):
            raise Failure(2, "Respuesta OAuth sin access_token.")
        self.token.update({k: fresh[k] for k in fresh if k != "refresh_token" or fresh.get("refresh_token")})
        self.token["expires_at"] = time.time() + float(fresh.get("expires_in", 3600))
        tmp = TOKEN.with_name(TOKEN.name + ".tmp")
        fd_mode = 0o600
        import os
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, fd_mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.token, f, indent=1)
        tmp.replace(TOKEN)

    def get(self, resource, params, retry=True):
        self.ensure()
        url = "https://www.googleapis.com/youtube/v3/" + resource + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.token["access_token"]})
        try:
            self.calls += 1
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()
            except Exception:  # noqa: S110 (cuerpo de error opcional)
                pass
            reason = ""
            try:
                reason = (json.loads(body).get("error") or {}).get("errors", [{}])[0].get("reason", "")
            except Exception:  # noqa: S110 (cuerpo de error opcional)
                pass
            if retry and e.code == 401:
                self.refresh()
                return self.get(resource, params, retry=False)
            if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
                raise Failure(1, f"Cuota Data API agotada ({reason}).")
            if e.code == 401 or reason in ("authError", "insufficientPermissions", "forbidden"):
                raise Failure(2, f"OAuth rechazado por Data API ({reason or e.code}).")
            # some special playlists may 404
            if e.code in (404, 403):
                return {"_error": e.code, "_reason": reason or sanitize(body), "items": []}
            raise Failure(1, f"Data API HTTP {e.code}: {sanitize(reason or body)}")

    def pages(self, resource, **params):
        params = dict(params)
        params.setdefault("maxResults", 50)
        seen = set()
        while True:
            page = self.get(resource, params)
            if page.get("_error"):
                yield page
                return
            yield from page.get("items") or []
            token = page.get("nextPageToken")
            if not token:
                return
            if token in seen:
                return
            seen.add(token)
            params["pageToken"] = token


def artist_from_channel(channel: str) -> str:
    if not channel:
        return ""
    ch = channel.strip()
    for suf in (" - Topic", " - Tema", " - Tema del canal", " - Topic Channel"):
        if ch.endswith(suf):
            return ch[: -len(suf)].strip()
    if ch.endswith("VEVO"):
        return re.sub(r"VEVO$", "", ch).strip()
    return ch


def track_from_item(item: dict, source: str, playlist: str = "", playlist_id: str = "") -> dict:
    s = item.get("snippet") or {}
    title = s.get("title") or ""
    channel = s.get("videoOwnerChannelTitle") or ""
    vid = (item.get("contentDetails") or {}).get("videoId") or (s.get("resourceId") or {}).get("videoId")
    available = bool(title and title not in ("Deleted video", "Private video"))
    return {
        "title": title or "(sin título)",
        "artist": artist_from_channel(channel) or channel or "(artista desconocido)",
        "channelTitle": channel,
        "videoId": vid,
        "available": available,
        "source": source,
        "playlist": playlist,
        "playlistId": playlist_id,
    }


def fetch_playlist_tracks(api: API, pid: str, name: str, source: str) -> dict:
    tracks = []
    err = None
    for item in api.pages("playlistItems", part="snippet,contentDetails,status", playlistId=pid):
        if isinstance(item, dict) and item.get("_error"):
            err = f"HTTP {item.get('_error')} {item.get('_reason')}"
            break
        tracks.append(track_from_item(item, source, name, pid))
    return {
        "name": name,
        "playlistId": pid,
        "trackCount": len(tracks),
        "error": err,
        "tracks": tracks,
    }


def main() -> int:
    try:
        api = API()
        result = {
            "generated": dt.datetime.now(TZ).isoformat(),
            "account_note": "Videoteca Original (videotecaoriginal@gmail.com)",
            "method": "YouTube Data API v3 (playlists.list mine=true + playlistItems.list + LM)",
            "ytmusicapi_note": "ytmusicapi OAuth devolvió HTTP 400; se usó Data API. Uploads de YouTube Music no se pudieron listar por InnerTube; el canal de YouTube tiene 0 vídeos.",
            "playlists": [],
            "liked": [],
            "library_songs": [],
            "uploads": [],
            "errors": [],
            "counts": {},
        }

        print("listando playlists propias...", flush=True)
        seen_ids = set()
        for pl in api.pages("playlists", part="snippet,contentDetails", mine="true"):
            if pl.get("_error"):
                result["errors"].append({"where": "playlists.list", "error": str(pl.get("_reason"))})
                break
            pid = pl.get("id") or ""
            name = (pl.get("snippet") or {}).get("title") or "(sin nombre)"
            hint = (pl.get("contentDetails") or {}).get("itemCount")
            if not pid or pid in seen_ids:
                continue
            seen_ids.add(pid)
            print(f"  {name} [{pid}] hint={hint}", flush=True)
            got = fetch_playlist_tracks(api, pid, name, f"playlist:{name}")
            result["playlists"].append(got)
            if got.get("error"):
                result["errors"].append({"where": f"playlist {name}", "error": got["error"]})
            print(f"      -> {got['trackCount']}", flush=True)

        print("liked music LM...", flush=True)
        liked = fetch_playlist_tracks(api, "LM", "Liked Music", "liked")
        result["liked"] = liked["tracks"]
        if liked.get("error"):
            result["errors"].append({"where": "LM", "error": liked["error"]})
        print(f"  liked={liked['trackCount']}", flush=True)

        # Channel uploads (YouTube, not YT Music uploads)
        try:
            chans = list(api.pages("channels", part="snippet,contentDetails,statistics", mine="true"))
            uploads_pid = None
            video_count = None
            for ch in chans:
                if ch.get("_error"):
                    break
                rel = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {})
                uploads_pid = rel.get("uploads")
                video_count = (ch.get("statistics") or {}).get("videoCount")
                break
            result["uploads_note"] = {
                "youtube_channel_videoCount": video_count,
                "uploads_playlist": uploads_pid,
            }
            if uploads_pid and str(video_count) not in ("0", "None"):
                up = fetch_playlist_tracks(api, uploads_pid, "Channel uploads", "uploads")
                result["uploads"] = up["tracks"]
            else:
                result["uploads"] = []
                print("  channel uploads=0 (YT Music uploads no listables por Data API)", flush=True)
        except Failure as e:
            result["errors"].append({"where": "channels", "error": e.message})

        # unique
        seen = set()
        unique = 0
        all_tracks = []
        for pl in result["playlists"]:
            all_tracks.extend(pl["tracks"])
        all_tracks.extend(result["liked"])
        all_tracks.extend(result["uploads"])
        for t in all_tracks:
            key = t.get("videoId") or (t.get("artist"), t.get("title"))
            if key not in seen:
                seen.add(key)
                unique += 1
        result["counts"] = {
            "playlists": len(result["playlists"]),
            "playlist_tracks": sum(p["trackCount"] for p in result["playlists"]),
            "liked": len(result["liked"]),
            "uploads": len(result["uploads"]),
            "unique_by_videoId": unique,
            "api_calls": api.calls,
            "errors": len(result["errors"]),
        }
        tmp = OUT.with_suffix(OUT.suffix + ".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(OUT)
        print("OK " + json.dumps(result["counts"], ensure_ascii=False), flush=True)
        return 0 if not result["errors"] else 1
    except Failure as e:
        print(f"FAIL {e.code}: {e.message}", file=sys.stderr)
        return e.code
    except Exception as e:
        print("ERROR_INTERNO: " + sanitize(f"{type(e).__name__}: {e}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__.strip() + f"\nUso: fetch_ytmusic_dataapi.py  (sin argumentos; escribe {OUT})")
        sys.exit(0)
    sys.exit(main())
