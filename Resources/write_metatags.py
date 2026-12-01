#!/usr/bin/env python3
"""Write selected audio tags with mutagen, leaving every other tag untouched.

Reads a JSON object from stdin and prints a JSON result to stdout.
Only keys present in "fields" are written. File permissions are restored
after a save so a rewrite cannot silently flip mode bits.
"""
from __future__ import annotations

import json
import os
import sys
import traceback


def _read_artwork(fields: dict) -> tuple[bytes | None, str | None, bool]:
    remove = bool(fields.get("remove_artwork"))
    raw = fields.get("artwork_base64")
    path = fields.get("artwork_path")
    if remove:
        return None, None, True
    data = None
    if isinstance(raw, str) and raw:
        import base64

        data = base64.b64decode(raw)
    elif isinstance(path, str) and path:
        with open(path, "rb") as handle:
            data = handle.read()
    if not data:
        return None, None, False
    mime = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return data, mime, False


def _text(fields: dict, key: str) -> str | None:
    if key not in fields:
        return None
    value = fields[key]
    if value is None:
        return ""
    return str(value)


def _write_mp4(path: str, fields: dict, art: bytes | None, mime: str | None, remove_art: bool) -> None:
    from mutagen.mp4 import MP4, MP4Cover

    audio = MP4(path)
    mapping = {
        "title": "\xa9nam",
        "artist": "\xa9ART",
        "album": "\xa9alb",
        "album_artist": "aART",
        "genre": "\xa9gen",
        "year": "\xa9day",
    }
    for field, atom in mapping.items():
        value = _text(fields, field)
        if value is None:
            continue
        if value == "":
            audio.pop(atom, None)
        else:
            audio[atom] = [value]
    if "track_number" in fields:
        number = fields["track_number"]
        if number in (None, ""):
            audio.pop("trkn", None)
        else:
            audio["trkn"] = [(int(number), 0)]
    if remove_art:
        audio.pop("covr", None)
    elif art is not None:
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(art, imageformat=fmt)]
    audio.save()


def _write_mp3(path: str, fields: dict, art: bytes | None, mime: str | None, remove_art: bool) -> None:
    from mutagen.id3 import (
        APIC,
        ID3,
        ID3NoHeaderError,
        TALB,
        TCON,
        TDRC,
        TIT2,
        TPE1,
        TPE2,
        TRCK,
    )

    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()

    frames = {
        "title": TIT2,
        "artist": TPE1,
        "album": TALB,
        "album_artist": TPE2,
        "genre": TCON,
        "year": TDRC,
    }
    for field, frame in frames.items():
        value = _text(fields, field)
        if value is None:
            continue
        frame_id = frame.__name__
        if value == "":
            tags.delall(frame_id)
        else:
            tags.setall(frame_id, [frame(encoding=3, text=value)])
    if "track_number" in fields:
        number = fields["track_number"]
        if number in (None, ""):
            tags.delall("TRCK")
        else:
            tags.setall("TRCK", [TRCK(encoding=3, text=str(int(number)))])
    if remove_art:
        tags.delall("APIC")
    elif art is not None:
        tags.delall("APIC")
        tags.add(
            APIC(
                encoding=3,
                mime=mime or "image/jpeg",
                type=3,
                desc="Cover",
                data=art,
            )
        )
    tags.save(path, v2_version=4)


def _write_flac(path: str, fields: dict, art: bytes | None, mime: str | None, remove_art: bool) -> None:
    from mutagen.flac import FLAC, Picture

    audio = FLAC(path)
    mapping = {
        "title": "title",
        "artist": "artist",
        "album": "album",
        "album_artist": "albumartist",
        "genre": "genre",
        "year": "date",
    }
    for field, key in mapping.items():
        value = _text(fields, field)
        if value is None:
            continue
        if value == "":
            audio.pop(key, None)
        else:
            audio[key] = [value]
    if "track_number" in fields:
        number = fields["track_number"]
        if number in (None, ""):
            audio.pop("tracknumber", None)
        else:
            audio["tracknumber"] = [str(int(number))]
    if remove_art:
        audio.clear_pictures()
    elif art is not None:
        audio.clear_pictures()
        picture = Picture()
        picture.type = 3
        picture.mime = mime or "image/jpeg"
        picture.desc = "Cover"
        picture.data = art
        audio.add_picture(picture)
    audio.save()


def _write_ogg(path: str, fields: dict, art: bytes | None, mime: str | None, remove_art: bool, cls) -> None:
    import base64
    from mutagen.flac import Picture

    audio = cls(path)
    mapping = {
        "title": "title",
        "artist": "artist",
        "album": "album",
        "album_artist": "albumartist",
        "genre": "genre",
        "year": "date",
    }
    for field, key in mapping.items():
        value = _text(fields, field)
        if value is None:
            continue
        if value == "":
            audio.pop(key, None)
        else:
            audio[key] = [value]
    if "track_number" in fields:
        number = fields["track_number"]
        if number in (None, ""):
            audio.pop("tracknumber", None)
        else:
            audio["tracknumber"] = [str(int(number))]
    if remove_art or art is not None:
        for key in list(audio.keys()):
            if key.lower() in {"metadata_block_picture", "coverart", "coverartmime"}:
                audio.pop(key, None)
    if art is not None and not remove_art:
        picture = Picture()
        picture.type = 3
        picture.mime = mime or "image/jpeg"
        picture.desc = "Cover"
        picture.data = art
        audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
    audio.save()


def write_tags(path: str, fields: dict) -> None:
    art, mime, remove_art = _read_artwork(fields)
    ext = os.path.splitext(path)[1].lower()
    if ext in {".m4a", ".m4b", ".mp4", ".aac"}:
        _write_mp4(path, fields, art, mime, remove_art)
        return
    if ext in {".mp3", ".mp2"}:
        _write_mp3(path, fields, art, mime, remove_art)
        return
    if ext == ".flac":
        _write_flac(path, fields, art, mime, remove_art)
        return
    if ext in {".opus", ".ogg", ".oga"}:
        if ext == ".opus":
            from mutagen.oggopus import OggOpus as cls
        else:
            from mutagen.oggvorbis import OggVorbis as cls
        _write_ogg(path, fields, art, mime, remove_art, cls)
        return
    raise RuntimeError(f"Formato no soportado: {ext or 'sin extensión'}")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        path = payload.get("path")
        fields = payload.get("fields") or {}
        if not path or not os.path.isfile(path):
            raise RuntimeError("No se encontró el archivo de audio")
        mode = os.stat(path)
        write_tags(path, fields)
        try:
            os.chmod(path, mode.st_mode)
        except OSError:
            pass
        json.dump({"ok": True}, sys.stdout)
        sys.stdout.write("\n")
        return 0
    except Exception as error:  # noqa: BLE001
        json.dump(
            {
                "ok": False,
                "error": str(error),
                "trace": traceback.format_exc(),
            },
            sys.stdout,
        )
        sys.stdout.write("\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
