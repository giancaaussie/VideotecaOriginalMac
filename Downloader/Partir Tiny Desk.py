#!/usr/bin/env python3
"""Split official NPR Music Tiny Desk Concerts into tagged m4a tracks.

Template notes (Gianca's Aminé file, inspected 18 Nov 2026):
  path:  /Users/aussiehygge/Music/Hip-Hop/Aminé - Tiny Desk Concert.m4a
  title: Tiny Desk Concert
  artist / album_artist: Aminé
  album: NPR Music          # actual tag; new split albums use '<Artist>: Tiny Desk Concert'
  date: 2017                # year only
  genre: Hip-Hop            # matches the Mac folder
  track: 1/1
  audio: AAC LC ~128 kb/s, 44100 Hz, stereo
  cover: 400x400 JPEG attached_pic
  filename: <Artist> - <Title>.m4a

The existing Aminé file is the unsplitted 12:38 concert, not per-song tracks.
New concerts are split; album is '<Artist>: Tiny Desk Concert' (or
'Tiny Desk (Home) Concert' for C. Tangana), track n/N, year from the
official NPR/YouTube date, genre from mapeo_generos / Mac folder.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("VIDEOTECA_DATA_DIR") or (Path.home() / "Library/Application Support/Videoteca/Downloader"))
ROOT = Path(os.environ.get("TINYDESK_ROOT") or (DATA_DIR / "tinydesk"))
AUDIO = ROOT / "audio"
COVERS = ROOT / "covers"
TRACKS = ROOT / "tracks"
FRAMES = ROOT / "frames"

# Official NPR Music videos
CONCERTS = [
    {
        "slug": "31minutos",
        "video_id": "UEqTIwRrWvA",
        "source": AUDIO / "31minutos.webm",
        "cover_src": COVERS / "31minutos_3000.jpg",
        "artist": "31 Minutos",
        "album": "31 Minutos: Tiny Desk Concert",
        "album_artist": "31 Minutos",
        "year": "2025",
        "genre": "Latino",
        "folder": "Latino",
        "duration": 1269.0,
        "recut": False,  # cuts confirmed; only re-embed the new illustrated cover
        "timestamp_source": "Official NPR set list. Start times from official English captions: each cut begins at the attached character sketch/intro that presents the song (not mid-sketch). Yo Nunca starts at the fake sign-off (17:31.617) that leads into the last song. Rechecked against silence/energy; transitions are spoken, not silent, so caption times were kept. Cover re-embedded with ffmpeg -c copy (no second encode).",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz; later cover-only remux with ffmpeg -c copy.",
        "tracks": [
            ("Mi Equilibrio Espiritual", 0.000),
            ("Bailan sin Cesar", 172.029),
            ("Objeción Denegada", 300.074),
            ("Calurosa Navidad", 508.657),
            ("Mi Muñeca me Habló", 702.518),
            ("Arwrarwrirwrarwro", 833.524),
            ("Yo Nunca Vi Televisión (Y Luego Sí Pero Después No)", 1051.617),
        ],
    },
    {
        "slug": "absoul",
        "video_id": "KgDPEW_ypj8",
        "source": AUDIO / "absoul.webm",
        "cover_src": COVERS / "absoul_3000.jpg",
        "artist": "Ab-Soul",
        "album": "Ab-Soul: Tiny Desk Concert",
        "album_artist": "Ab-Soul",
        "year": "2023",
        "genre": "Hip-Hop",
        "folder": "Hip-Hop",
        "duration": 1205.0,
        "end": 1199.0,
        "timestamp_source": "RECUT 2026-11-29 (Gianca: FOMF cortada). Verified by auto-captions + per-window tempo (FOMF ~136 BPM, Terrorist Threats ~123, FALLACY ~92) + silences. MESSAGE IN A BOTTLE 0:00–1:13.8. Bohemian Grove 1:13.8 (the \u201cyes, Tiny Desk… what do you bring to the table\u201d interlude; the old 1:49 cut was really IT BE LIKE THAT\u2019s intro). IT BE LIKE THAT 1:49.4 to 5:05.6 (includes the \u201cLord knows it\u2019s been like that\u201d tail that used to open FOMF). FOMF 5:05.6–7:29.6 (old cut ended mid-song at 6:27). Terrorist Threats 7:29.6 = band intro over the 123 BPM beat, ending in the 8:19 silence. FALLACY 8:19.25. DO BETTER 10:41.1 to 14:18.25 (keeps applause/thank-you). The Book of Soul 14:18.25 (Mac file ends 14:47.6). GOTTA RAP 14:48.2 unchanged. Trimmed at 19:59.",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz from the original download.",
        "tracks": [
            ("MESSAGE IN A BOTTLE", 0.000),
            ("Bohemian Grove", 73.800),
            ("IT BE LIKE THAT", 109.400),
            ("FOMF", 305.600),
            ("Terrorist Threats", 449.600),
            ("FALLACY", 499.250),
            ("DO BETTER", 641.100),
            ("The Book of Soul", 858.250),
            ("GOTTA RAP", 888.200),
        ],
    },
    {
        "slug": "paak",
        "video_id": "ferZnZ0_rSM",
        "source": AUDIO / "paak.webm",
        "cover_src": COVERS / "paak_3000.jpg",
        "artist": "Anderson .Paak & The Free Nationals",
        "album": "Anderson .Paak & The Free Nationals: Tiny Desk Concert",
        "album_artist": "Anderson .Paak & The Free Nationals",
        "year": "2016",
        "genre": "Hip-Hop",
        "folder": "Hip-Hop",
        "duration": 938.0,
        "timestamp_source": "Official NPR set list. Public times from JamBase, fullsets.fm and Reddit (0:07 / 3:44 / 7:34–7:35 / 11:58) refined to energy valleys: Come Down 0:06.5 (end of bumper), Heart Don’t Stand A Chance 3:44.200, Put Me Thru 7:34.900 (previous 7:16.3 cut was post-song silence/talk; talk stays on the previous track), Suede 11:57.150.",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz from the original download.",
        "tracks": [
            ("Come Down", 6.500),
            ("Heart Don't Stand A Chance", 224.200),
            ("Put Me Thru", 454.900),
            ("Suede", 717.150),
        ],
    },
    {
        "slug": "macmiller",
        "video_id": "QrR_gm6RqCo",
        "source": AUDIO / "macmiller.webm",
        "cover_src": COVERS / "macmiller_3000.jpg",
        "artist": "Mac Miller",
        "album": "Mac Miller: Tiny Desk Concert",
        "album_artist": "Mac Miller",
        "year": "2018",
        "genre": "Hip-Hop",
        "folder": "Hip-Hop",
        "duration": 1029.0,
        "file_title": {
            "Small Worlds": "Small Worlds (Tiny Desk Concert)",
            "2009": "2009 (Tiny Desk Concert)",
        },
        "timestamp_source": "Official YouTube chapters and NPR set list, refined with energy valleys. Small Worlds now starts at the official 0:16 chapter (the 16 s introduction is no longer attached). What’s the Use? at 5:43.050 (silence just before the 5:44 chapter). 2009 at 11:41.350 (just before the 11:42 chapter).",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz from the original download.",
        "tracks": [
            ("Small Worlds", 16.000),
            ("What's the Use? (feat. Thundercat)", 343.050),
            ("2009", 701.350),
        ],
    },
    {
        "slug": "bronson",
        "video_id": "CUN8pdgA0m8",
        "source": AUDIO / "bronson.webm",
        "cover_src": COVERS / "bronson_3000.jpg",
        "artist": "Action Bronson",
        "album": "Action Bronson: Tiny Desk Concert",
        "album_artist": "Action Bronson",
        "year": "2023",
        "genre": "Hip-Hop",
        "folder": "Hip-Hop",
        "duration": 1673.0,
        "timestamp_source": "RECUT 2026-11-29. Auto-captions + energy: Dmtri 0:00 to 5:23 (song ends with applause at 5:20; YouTube chapter puts Live from the Moon at 5:30). Live from the Moon 5:23 (band intros stay at its end). Latin Grammys 11:45.050 unchanged. Terry 15:57.700 to 21:54. Baby Blue 21:54 (the a cappella \u201cwhy you always on my back\u201d hook at ~21:57 used to sit at the end of Terry; old start was 22:47.3).",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz from the original download.",
        "tracks": [
            ("Dmtri", 0.000),
            ("Live from the Moon", 323.000),
            ("Latin Grammys", 705.050),
            ("Terry", 957.700),
            ("Baby Blue", 1314.000),
        ],
    },
    {
        "slug": "tangana",
        "video_id": "SW6L_lTrIFg",
        "source": AUDIO / "tangana.webm",
        "cover_src": COVERS / "tangana_3000.jpg",
        "artist": "C. Tangana",
        "album": "C. Tangana: Tiny Desk (Home) Concert",
        "album_artist": "C. Tangana",
        "year": "2021",
        "genre": "Latino",
        "folder": "Latino",
        "duration": 931.0,
        "end": 904.0,
        "timestamp_source": "Official NPR set list. Starts from fullsets.fm and official Tiny Desk live lengths (Me Maten 4:02, Los Tontos 4:11), refined with energy valleys: Los Tontos kept at official 4:02; Demasiadas Mujeres 8:15.750 (clean silence); Tú Me Dejaste De Querer 11:33.000 (valley just after the 11:32 public time). Last track still trimmed at 15:04 before trailing silence.",
        "reencode": "Opus 251 (48 kHz) re-encoded once to AAC 256k stereo 44.1 kHz from the original download.",
        "tracks": [
            ("Me Maten (feat. Antonio Carmona)", 0.000),
            ("Los Tontos (feat. Kiko Veneno)", 242.000),
            ("Demasiadas Mujeres", 495.750),
            ("Tú Me Dejaste De Querer (feat. La Húngara and Niño De Elche)", 693.000),
        ],
    },
]


SAFE_CHARS = re.compile(r'[\\/:*?"<>|]')


def fs_title(title: str) -> str:
    t = title.replace("?", "_").replace("/", "-").replace(":", " -")
    t = SAFE_CHARS.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def filename_for(artist: str, title: str) -> str:
    return f"{fs_title(artist)} - {fs_title(title)}.m4a"


def cartoonize(im: Image.Image, colors: int = 28) -> Image.Image:
    im = im.convert("RGB")
    im = im.filter(ImageFilter.MedianFilter(size=5))
    im = im.filter(ImageFilter.SMOOTH_MORE)
    q = im.quantize(colors=colors, method=Image.Quantize.MEDIANCUT).convert("RGB")
    edges = im.convert("L").filter(ImageFilter.FIND_EDGES)
    edges = ImageOps.invert(edges)
    edges = edges.point(lambda x: 0 if x < 70 else 255)
    edges = edges.filter(ImageFilter.MinFilter(3))
    e = np.array(edges, dtype=np.float32) / 255.0
    arr = (np.array(q, dtype=np.float32) * e[..., None]).clip(0, 255).astype(np.uint8)
    return Image.fromarray(arr)


def add_white_border(im: Image.Image, frac: float = 0.025) -> Image.Image:
    w, h = im.size
    b = max(8, int(round(min(w, h) * frac)))
    canvas = Image.new("RGB", (w + 2 * b, h + 2 * b), (255, 255, 255))
    canvas.paste(im, (b, b))
    return canvas


def upscale_cover(src: Path, dest: Path, size: int = 3000) -> None:
    im = Image.open(src).convert("RGB")
    if im.size != (size, size):
        im = im.resize((size, size), Image.Resampling.LANCZOS)
    im.save(dest, "JPEG", quality=93, subsampling=0, optimize=True)


def build_31minutos_cover(dest: Path, size: int = 3000) -> None:
    """Cartoonize the official group still and stamp typography from the photo cover."""
    photo = Image.open(FRAMES / "31minutos_ref.jpg").convert("RGB")
    # Start from the typography-composited generated photo (better layout), stylize the photo area
    layout = Image.open(COVERS / "31minutos_photo_1024.jpg").convert("RGB")
    stylized = cartoonize(photo.resize(layout.size, Image.Resampling.LANCZOS), colors=32)
    # Keep typography regions (top logo card and bottom-right signature) from the layout image
    w, h = layout.size
    # very light blend so it isn't a raw photo: 0.55 stylized + 0.45 layout for mid band
    arr_s = np.array(stylized, dtype=np.float32)
    arr_l = np.array(layout, dtype=np.float32)
    # Use layout (which already has logo + signature + composition) as the deliverable if stylize is harsh;
    # mix 70/30 layout/stylize in the middle, keep layout typography fully.
    mix = arr_l * 0.72 + arr_s * 0.28
    # typography masks: keep top card and bottom-right signature 100% from layout
    yy, xx = np.mgrid[0:h, 0:w]
    typo = ((yy < h * 0.28) & (xx > w * 0.22) & (xx < w * 0.78)) | ((yy > h * 0.82) & (xx > w * 0.62))
    mix[typo] = arr_l[typo]
    out = Image.fromarray(mix.clip(0, 255).astype(np.uint8))
    out = out.resize((size, size), Image.Resampling.LANCZOS)
    out.save(dest, "JPEG", quality=93, subsampling=0, optimize=True)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def ffprobe(path: Path) -> dict:
    r = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format_tags:format=duration,bit_rate,size:stream=codec_type,codec_name,bit_rate,sample_rate,channels,width,height",
        "-of", "json", str(path),
    ])
    return json.loads(r.stdout)


def encode_track(src: Path, start: float, end: float, dest: Path, tags: dict, cover: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.m4a")
    tagged = dest.with_suffix(".tagged.m4a")
    if tmp.exists():
        tmp.unlink()
    if tagged.exists():
        tagged.unlink()
    # Accurate cuts from the original Opus, one AAC encode, 44.1 kHz to match the Mac library.
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src),
        "-vn", "-c:a", "aac", "-b:a", "256k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
    ]
    for k, v in tags.items():
        cmd.extend(["-metadata", f"{k}={v}"])
    cmd.append(str(tmp))
    run(cmd)
    # Attach cover as JPEG attached_pic, copy audio
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(tmp), "-i", str(cover),
        "-map", "0:a", "-map", "1:v",
        "-c:a", "copy", "-c:v", "mjpeg",
        "-disposition:v:0", "attached_pic",
        str(tagged),
    ])
    os.replace(tagged, dest)
    tmp.unlink(missing_ok=True)


def reembed_cover(src_m4a: Path, cover: Path) -> None:
    """Replace attached_pic only; copy the existing AAC bitstream."""
    tmp = src_m4a.with_suffix(".recover.m4a")
    if tmp.exists():
        tmp.unlink()
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src_m4a), "-i", str(cover),
        "-map", "0:a", "-map", "1:v",
        "-c:a", "copy", "-c:v", "mjpeg",
        "-disposition:v:0", "attached_pic",
        "-movflags", "+faststart",
        str(tmp),
    ])
    os.replace(tmp, src_m4a)


def build_covers() -> None:
    COVERS.mkdir(parents=True, exist_ok=True)
    build_31minutos_cover(COVERS / "31minutos_3000.jpg")
    print("cover 31minutos", (COVERS / "31minutos_3000.jpg").stat().st_size)
    for slug in ("absoul", "paak", "macmiller", "bronson", "tangana"):
        dest = COVERS / f"{slug}_3000.jpg"
        upscale_cover(COVERS / f"{slug}_1024.jpg", dest)
        im = Image.open(dest)
        print("cover", slug, im.size, dest.stat().st_size)


def split_all() -> list[dict]:
    report = []
    for c in CONCERTS:
        src = c["source"]
        if not src.exists():
            raise FileNotFoundError(src)
        cover = c["cover_src"]
        if not cover.exists():
            raise FileNotFoundError(cover)
        n = len(c["tracks"])
        ends = []
        for i, _track in enumerate(c["tracks"]):
            if i + 1 < n:
                ends.append(c["tracks"][i + 1][1])
            else:
                ends.append(float(c.get("end") or c["duration"]))
        out_dir = TRACKS / c["slug"]
        out_dir.mkdir(parents=True, exist_ok=True)
        do_split = c.get("split", True)
        files = []
        file_title = c.get("file_title") or {}
        if c.get("recut") is False and do_split:
            # Keep existing audio; only refresh the attached cover.
            for i, ((title, start), end) in enumerate(zip(c["tracks"], ends, strict=True), start=1):
                fn = filename_for(c["artist"], file_title.get(title, title))
                dest = out_dir / fn
                if not dest.exists():
                    raise FileNotFoundError(dest)
                print(f"reembed {c['slug']} {i}/{n} cover -> {fn}")
                reembed_cover(dest, cover)
                info = ffprobe(dest)
                files.append({"file": str(dest), "title": title, "start": start, "end": end, "probe": info, "track": f"{i}/{n}"})
            report.append({"concert": c, "files": files})
            continue
        # Recut from the original source: drop leftover files first (e.g. unsplitted concert).
        for old in out_dir.glob("*.m4a"):
            old.unlink()
        if not do_split:
            # one file, like Aminé
            title, start = c["tracks"][0]
            fn = filename_for(c["artist"], file_title.get(title, title))
            dest = out_dir / fn
            tags = {
                "title": title,
                "artist": c["artist"],
                "album_artist": c["album_artist"],
                "album": c["album"],
                "date": c["year"],
                "genre": c["genre"],
                "track": "1/1",
            }
            print(f"encode {c['slug']} FULL {start:.3f}-{c['duration']:.3f} -> {fn}")
            encode_track(src, start, c["duration"], dest, tags, cover)
            info = ffprobe(dest)
            files.append({"file": str(dest), "title": title, "start": start, "end": c["duration"], "probe": info})
        else:
            for i, ((title, start), end) in enumerate(zip(c["tracks"], ends, strict=True), start=1):
                fn = filename_for(c["artist"], file_title.get(title, title))
                dest = out_dir / fn
                tags = {
                    "title": title,
                    "artist": c["artist"],
                    "album_artist": c["album_artist"],
                    "album": c["album"],
                    "date": c["year"],
                    "genre": c["genre"],
                    "track": f"{i}/{n}",
                }
                print(f"encode {c['slug']} {i}/{n} {start:.3f}-{end:.3f} -> {fn}")
                encode_track(src, start, end, dest, tags, cover)
                info = ffprobe(dest)
                files.append({"file": str(dest), "title": title, "start": start, "end": end, "probe": info, "track": f"{i}/{n}"})
        report.append({"concert": c, "files": files})
    return report


def write_tracklist(report: list[dict]) -> None:
    lines = ["# Tiny Desk splits — review list", ""]
    lines.append("Template: Gianca’s existing `Aminé - Tiny Desk Concert.m4a` in Hip-Hop.")
    lines.append("")
    for block in report:
        c = block["concert"]
        lines.append(f"## {c['album']}")
        lines.append("")
        lines.append(f"- Official video: https://www.youtube.com/watch?v={c['video_id']}")
        lines.append(f"- Mac folder: `/Users/aussiehygge/Music/{c['folder']}/`")
        lines.append(f"- Genre tag: {c['genre']}")
        lines.append(f"- Cover: `{c['cover_src']}`")
        lines.append(f"- Quality: {c['reencode']}")
        lines.append(f"- Timestamps: {c['timestamp_source']}")
        if c.get("setlist") and not c.get("split", True):
            lines.append("- Official set list (not split — timestamps unverified):")
            for i, t in enumerate(c["setlist"], 1):
                lines.append(f"  {i}. {t}")
        lines.append("")
        lines.append("| # | Title | Start | End | File | Duration | Bitrate |")
        lines.append("|---|-------|-------|-----|------|----------|---------|")
        for f in block["files"]:
            info = f["probe"]
            dur = float(info.get("format", {}).get("duration") or 0)
            br = info.get("format", {}).get("bit_rate")
            tr = f.get("track", "1/1")
            lines.append(
                f"| {tr} | {f['title']} | {f['start']:.3f} | {f['end']:.3f} | `{Path(f['file']).name}` | {dur:.3f}s | {br} |"
            )
        lines.append("")
    path = ROOT / "tracklist.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("wrote", path)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd in ("covers", "all"):
        build_covers()
    if cmd in ("split", "all"):
        report = split_all()
        (ROOT / "split_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        write_tracklist(report)


if __name__ == "__main__":
    main()
