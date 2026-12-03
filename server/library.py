"""Media files: reading what they are, browser-playable copies, posters, filmstrips and waveforms."""
from __future__ import annotations

import datetime as dt
import os
import re
import uuid
from pathlib import Path

import numpy as np

from . import jobs, tools
from .config import settings, sub

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mxf", ".mts", ".m2ts", ".ts", ".3gp", ".wmv", ".flv", ".mpg", ".mpeg", ".dv"}
AUDIO_EXT = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma", ".caf"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".dng"}
BROWSER_IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
BROWSER_VIDEO = {"h264", "vp9", "av1", "vp8"}
BROWSER_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac", None}

PROXIES = sub("proxies")
THUMBS = sub("thumbs")
WAVES = sub("waves")
STRIP_FRAMES = 40


def kind_of(path: str) -> str | None:
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    return None


def _rate(s: str | None) -> float:
    try:
        a, b = (s or "0/1").split("/")
        return float(a) / float(b) if float(b) else 0.0
    except Exception:
        return 0.0


def _rotation(stream: dict) -> int:
    rot = 0
    try:
        rot = int(stream.get("tags", {}).get("rotate", 0))
    except Exception:
        pass
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            try:
                rot = int(sd["rotation"])
            except Exception:
                pass
    return rot % 360


def _created(info: dict, path: str) -> str:
    tags = {k.lower(): v for k, v in (info.get("format", {}).get("tags") or {}).items()}
    for key in ("com.apple.quicktime.creationdate", "creation_time", "date"):
        if key in tags:
            try:
                return dt.datetime.fromisoformat(tags[key].replace("Z", "+00:00")).isoformat()
            except Exception:
                pass
    st = os.stat(path)
    return dt.datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_mtime)).isoformat()


def read_asset(path: str) -> dict:
    """What a file is, as the Mac app's MediaAsset (same field names), plus what the browser needs."""
    path = str(Path(path).resolve())
    kind = kind_of(path)
    if not kind:
        raise ValueError(f"Not a media file: {Path(path).name}")
    info = tools.probe(path)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if kind == "video" and not v:
        kind = "audio" if a else None
    if kind is None:
        raise ValueError(f"No picture or sound in {Path(path).name}")
    duration = float(info.get("format", {}).get("duration") or 0)
    if kind == "image":
        duration = 5.0
    w = int(v.get("width", 0)) if v else 0
    h = int(v.get("height", 0)) if v else 0
    if v and _rotation(v) in (90, 270):
        w, h = h, w
    fps = _rate(v.get("avg_frame_rate") or v.get("r_frame_rate")) if v and kind == "video" else 0
    asset = {
        "id": str(uuid.uuid4()).upper(),
        "path": path,
        "name": Path(path).name,
        "kind": kind,
        "duration": round(duration, 4),
        "width": w,
        "height": h,
        "fps": round(fps, 3),
        "hasAudio": a is not None,
        "created": _created(info, path),
        "codec": (v or a or {}).get("codec_name"),
        "audioCodec": (a or {}).get("codec_name"),
        "pixFmt": (v or {}).get("pix_fmt"),
    }
    asset["needsProxy"] = needs_proxy(asset)
    return asset


def needs_proxy(a: dict) -> bool:
    ext = Path(a["path"]).suffix.lower()
    if a["kind"] == "image":
        # Pictures over 4096 a side are copied smaller too: an 8K PNG is a 300 MB texture and a long decode, which
        # stutters the viewer (exports read the original, at the size they need: export.still).
        return ext not in BROWSER_IMAGE or max(a.get("width", 0), a.get("height", 0)) > IMAGE_PREVIEW_MAX
    if a["kind"] == "audio":
        return a.get("audioCodec") not in BROWSER_AUDIO or ext in {".aif", ".aiff", ".caf", ".wma"}
    if ext not in {".mp4", ".mov", ".m4v", ".webm"}:
        return True
    if a.get("codec") not in BROWSER_VIDEO:
        return True
    if a.get("pixFmt") and ("10" in a["pixFmt"] or "422" in a["pixFmt"] or "444" in a["pixFmt"]):
        return True
    if a.get("hasAudio") and a.get("audioCodec") not in BROWSER_AUDIO:
        return True
    return max(a.get("width", 0), a.get("height", 0)) > 4096


IMAGE_PREVIEW_MAX = 4096   # pictures bigger than this (either side) get a browser copy...
IMAGE_PREVIEW_SIZE = 2560  # ...that fits in this square


def refresh(a: dict) -> dict:
    """Pictures added before big ones got browser copies: work it out again (cheap; from the size on file)."""
    if a.get("kind") == "image" and a.get("path"):
        a["needsProxy"] = needs_proxy(a)
    return a


def _alpha(a: dict) -> bool:
    return bool(re.search(r"rgba|bgra|argb|abgr|ya\d|yuva|gbrap|pal8", a.get("pixFmt") or ""))


def proxy_path(a: dict) -> Path:
    ext = {"video": ".mp4", "audio": ".m4a", "image": ".jpg"}[a["kind"]]
    if a["kind"] == "image" and _alpha(a):
        ext = ".png"  # keeps see-through parts
    return PROXIES / (tools.stamp(a["path"]) + ext)


def playable(a: dict) -> str:
    """The file the browser plays: the original, or its copy once made."""
    refresh(a)
    if a.get("needsProxy"):
        p = proxy_path(a)
        if p.exists():
            return str(p)
    return a["path"]


def make_proxy(a: dict) -> None:
    out = proxy_path(a)
    if out.exists():
        return
    tmp = out.with_suffix(".part" + out.suffix)
    src = a["path"]
    ff = tools.ffmpeg()
    if a["kind"] == "image":
        m = IMAGE_PREVIEW_SIZE
        vf = f"scale='min({m},iw)':'min({m},ih)':force_original_aspect_ratio=decrease:flags=lanczos"
        vf += ",format=rgba" if out.suffix == ".png" else ""
        args = [ff, "-y", "-v", "error", "-threads", "1", "-i", src, "-frames:v", "1", "-vf", vf, "-q:v", "2",
                "-compression_level", "1", str(tmp)]
    elif a["kind"] == "audio":
        args = [ff, "-y", "-v", "error", "-i", src, "-vn", "-c:a", "aac", "-b:a", "192k", "-f", "mp4", str(tmp)]
    else:
        h = int(settings["video"]["proxy_height"])
        gpu = tools.nvenc() and settings["video"]["encoder"] != "x264"

        def video_args(gpu: bool) -> list[str]:
            pre = ["-hwaccel", "cuda"] if gpu and tools.hwdecode() else []
            # Short keyframe spacing so scrubbing lands quickly; 8-bit 4:2:0 so every browser decodes it.
            enc = (["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"] if gpu
                   else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"])
            vf = f"scale=-2:'min({h},ih)':flags=bicubic,format=yuv420p"
            return [ff, "-y", "-v", "error", *pre, "-i", src, "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, *enc, "-g", "15",
                    "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-movflags", "+faststart", "-f", "mp4", str(tmp)]

        args = video_args(gpu)
    r = tools.run(args, timeout=60 * 60 * 3)
    if r.returncode != 0 and a["kind"] == "video" and gpu:
        # A GPU hiccup (or a format NVDEC won't take): do it on the CPU.
        r = tools.run(video_args(False), timeout=60 * 60 * 3)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(r.stderr.decode(errors="replace")[-400:])
    tmp.replace(out)


def poster_path(a: dict) -> Path:
    return THUMBS / (tools.stamp(a["path"]) + ".jpg")


def strip_path(a: dict) -> Path:
    return THUMBS / (tools.stamp(a["path"]) + f"-strip{STRIP_FRAMES}.jpg")


def make_poster(a: dict) -> None:
    out = poster_path(a)
    if out.exists() or a["kind"] == "audio":
        return
    seek = [] if a["kind"] == "image" else ["-ss", f"{min(1.0, a['duration'] * 0.1):.3f}"]
    r = tools.run([tools.ffmpeg(), "-y", "-v", "error", *seek, "-i", a["path"], "-frames:v", "1",
                   "-vf", "scale=320:-2", "-q:v", "4", str(out)], timeout=120)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(r.stderr.decode(errors="replace")[-300:])


def make_strip(a: dict) -> None:
    """Frames from across a video in one image, for clips on the timeline: STRIP_FRAMES tiles of 160x90."""
    out = strip_path(a)
    if out.exists() or a["kind"] != "video":
        return
    n = STRIP_FRAMES
    rate = n / max(0.1, a["duration"])
    vf = f"fps={rate:.6f},scale=160:90:force_original_aspect_ratio=increase,crop=160:90,tile={n}x1"
    pre = ["-hwaccel", "cuda"] if tools.hwdecode() else []
    args = [tools.ffmpeg(), "-y", "-v", "error", *pre, "-skip_frame", "nokey", "-i", a["path"], "-vf", vf, "-frames:v", "1", "-q:v", "5", str(out)]
    r = tools.run(args, timeout=60 * 30)
    if r.returncode != 0 or not out.exists():
        # Keyframes only can be too few in short clips: read every frame instead.
        args = [x for x in args if x not in ("-skip_frame", "nokey", "-hwaccel", "cuda")]
        r = tools.run(args, timeout=60 * 30)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode(errors="replace")[-300:])


def wave_path(a: dict) -> Path:
    return WAVES / (tools.stamp(a["path"]) + ".u8")


WAVE_RATE = 100  # peaks per second


def make_wave(a: dict) -> None:
    out = wave_path(a)
    if out.exists() or not a.get("hasAudio"):
        return
    sr = 8000
    r = tools.run([tools.ffmpeg(), "-v", "error", "-i", a["path"], "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                  timeout=60 * 30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
    x = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    hop = sr // WAVE_RATE
    n = len(x) // hop
    if n == 0:
        out.write_bytes(b"")
        return
    peaks = np.abs(x[: n * hop]).reshape(n, hop).max(axis=1)
    # A gentle curve so quiet speech still shows.
    out.write_bytes((np.sqrt(np.clip(peaks, 0, 1)) * 255).astype(np.uint8).tobytes())


def warm(a: dict) -> None:
    """Everything the browser needs for a new file, in the background."""
    p = a["path"]
    refresh(a)
    if a.get("needsProxy") and not proxy_path(a).exists():
        jobs.media_lane.submit(p, "proxy", lambda: make_proxy(a), urgent=True)
    if a["kind"] != "audio" and not poster_path(a).exists():
        jobs.media_lane.submit(p, "poster", lambda: make_poster(a), urgent=True)
    if a["kind"] == "video" and not strip_path(a).exists():
        jobs.media_lane.submit(p, "strip", lambda: make_strip(a))
    if a.get("hasAudio") and not wave_path(a).exists():
        jobs.media_lane.submit(p, "wave", lambda: make_wave(a))


def browse(folder: str | None) -> dict:
    """A folder's subfolders and media files, inside the allowed roots only."""
    roots = settings.roots()
    if not folder:
        return {"path": None, "parent": None, "dirs": [{"name": str(r), "path": str(r)} for r in roots if r.exists()], "files": []}
    p = Path(folder).resolve()
    if not any(p == r.resolve() or r.resolve() in p.parents for r in roots):
        raise PermissionError("That folder is outside the media folders set in Settings.")
    dirs, files = [], []
    try:
        for e in sorted(p.iterdir(), key=lambda e: e.name.lower()):
            if e.name.startswith("."):
                continue
            if e.is_dir():
                dirs.append({"name": e.name, "path": str(e)})
            elif kind_of(e.name):
                files.append({"name": e.name, "path": str(e), "kind": kind_of(e.name), "size": e.stat().st_size})
    except PermissionError:
        pass
    in_root = any(p == r.resolve() for r in roots)
    return {"path": str(p), "parent": None if in_root else str(p.parent), "dirs": dirs, "files": files}


def allowed(path: str) -> bool:
    p = Path(path).resolve()
    data = sub("").resolve()
    return any(p == r.resolve() or r.resolve() in p.parents for r in settings.roots()) or data in p.parents
