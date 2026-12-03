"""Thumbnails from the video's own frames: one frame or several in a layout, made punchier, with styled text
(the same fonts and effects as text in the video). Saved as a JPEG in the exports folder.

options:
  size:    "youtube" (1280×720, default for horizontal) | "vertical" (1080×1920) | "square" | "project"
  frames:  [{"asset_id", "time"}]  (seconds into the file); left out, the best frames are picked (faces first)
  count:   how many frames to pick when they're not given (1–4)
  layout:  "single" | "side_by_side" | "stacked" | "grid" | "three_across" | "three_stacked" | "pip" | "corners",
           or cells: [{"x","y","w","h"}]; default fits the number of frames
  title:   big text over the picture; style: a text preset (default clickbait); title_y: 0..1 (default near the bottom)
  texts:   more text: [{"string", "x", "y", "size", "fx": {...}}] as in a text clip
  punch:   true (default) lifts contrast, colour and sharpness; vignette: true (default) darkens the edges
  name:    file name (without extension)
"""
from __future__ import annotations

import base64
import functools
import io
import math
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from . import analysis, layouts, planner, projects, textfx, tools
from .config import sub

OUT = sub("exports")
SIZES = {"youtube": (1280, 720), "horizontal": (1280, 720), "vertical": (1080, 1920), "square": (1080, 1080)}


def grab(path: str, t: float) -> Image.Image:
    """A frame (kept for a while, so previews redraw quickly)."""
    return Image.open(io.BytesIO(_grab(path, round(max(0.0, t), 2)))).convert("RGB")


@functools.lru_cache(maxsize=48)
def _grab(path: str, t: float) -> bytes:
    r = subprocess.run([tools.ffmpeg(), "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1",
                        "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=120)
    if not r.stdout:
        raise RuntimeError(f"Couldn't read a frame at {t:.2f}s from {Path(path).name}")
    return r.stdout


def best_frames(p: dict, count: int) -> list[dict]:
    """The strongest frames, from different files where possible: sharp, well lit, colourful, and with faces."""
    in_edit = [c.get("assetID") for c in p["clips"] if c["kind"] in ("video", "image")]
    vids = [a for a in p["assets"] if a["kind"] == "video" and (a["id"] in in_edit or not in_edit)]
    picks = []
    for a in vids:
        an = analysis.cached_clip(a["path"])
        if not an or not an.get("samples"):
            picks.append((0.0, a, a["duration"] / 2))
            continue
        score = planner.scorer(an["samples"])
        for s in an["samples"]:
            if 0.3 < s["time"] < a["duration"] - 0.3:
                picks.append((score(s) + (0.35 if s.get("faces") else 0), a, s["time"]))
    picks.sort(key=lambda x: -x[0])
    out, used = [], set()
    for sc, a, t in picks:  # one per file first
        if a["id"] not in used:
            out.append({"asset_id": a["id"], "time": round(t, 2)})
            used.add(a["id"])
        if len(out) >= count:
            return out
    for sc, a, t in picks:  # then more from the same files, a few seconds apart
        if len(out) >= count:
            break
        if all(o["asset_id"] != a["id"] or abs(o["time"] - t) > 3 for o in out):
            out.append({"asset_id": a["id"], "time": round(t, 2)})
    return out


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """The picture filling w×h, cut to that shape around its centre."""
    k = max(w / img.width, h / img.height)
    img = img.resize((max(1, math.ceil(img.width * k)), max(1, math.ceil(img.height * k))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def vignette(img: Image.Image, strength: float = 0.45) -> Image.Image:
    w, h = img.size
    m = Image.new("L", (w // 8 or 1, h // 8 or 1), 0)
    d = ImageDraw.Draw(m)
    mw, mh = m.size
    d.ellipse([-mw * 0.15, -mh * 0.2, mw * 1.15, mh * 1.2], fill=255)
    m = m.filter(ImageFilter.GaussianBlur(max(mw, mh) / 6)).resize((w, h), Image.BICUBIC)
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(img, Image.blend(img, dark, strength), m)


def make(p: dict, opts: dict | None = None) -> dict:
    o = dict(opts or {})
    size = o.get("size") or ("vertical" if p["height"] > p["width"] else "youtube")
    W, H = (int(p["width"]), int(p["height"])) if size == "project" else SIZES.get(size, SIZES["youtube"])
    frames = o.get("frames") or best_frames(p, max(1, min(4, int(o.get("count") or 1))))
    if not frames:
        raise ValueError("No video to take frames from.")
    n = len(frames)
    layout = o.get("layout") or {1: "single", 2: ("stacked" if H > W else "side_by_side"), 3: ("three_stacked" if H > W else "three_across"),
                                 4: "grid"}.get(n, "grid")
    cells = [(.5, .5, 1, 1)] if layout == "single" and not o.get("cells") else layouts.layout_cells(layout, 0, o.get("cells"))
    canvas = Image.new("RGB", (W, H), (12, 12, 12))
    base_cells = cells
    if layout in ("pip", "corners") and n == len(cells) + 1:
        base_cells = [(.5, .5, 1, 1)] + list(cells)  # the first frame fills the frame, the rest are insets
    for f, (cx, cy, cw, ch) in zip(frames, base_cells):
        a = projects.asset(p, f.get("asset_id"))
        if not a:
            raise ValueError(f"No media {f.get('asset_id')}")
        img = grab(a["path"], float(f.get("time") or 0)) if a["kind"] == "video" else Image.open(a["path"]).convert("RGB")
        w, h = max(2, round(cw * W)), max(2, round(ch * H))
        tile = cover(img, w, h)
        if layout in ("pip", "corners") and (cw, ch) != (1, 1):
            border = max(4, W // 200)
            framed = Image.new("RGB", (w + 2 * border, h + 2 * border), (255, 255, 255))
            framed.paste(tile, (border, border))
            canvas.paste(framed, (round(cx * W - w / 2) - border, round(cy * H - h / 2) - border))
        else:
            canvas.paste(tile, (round(cx * W - w / 2), round(cy * H - h / 2)))
    if o.get("punch", True):
        canvas = ImageEnhance.Contrast(canvas).enhance(1.12)
        canvas = ImageEnhance.Color(canvas).enhance(1.25)
        canvas = ImageEnhance.Sharpness(canvas).enhance(1.4)
    if o.get("vignette", True):
        canvas = vignette(canvas)
    canvas = canvas.convert("RGBA")
    k = H / 1080
    texts = list(o.get("texts") or [])
    if o.get("title"):
        style = o.get("style") or "clickbait"
        texts.insert(0, {"string": o["title"], "x": 0.5, "y": float(o.get("title_y", 0.8 if H > W else 0.78)),
                         "size": float(o.get("title_size") or (150 if H > W else 170)), "fx": {"preset": style, **(o.get("fx") or {})}})
    fitted = []
    for t in texts:
        t = {"string": "", "x": 0.5, "y": 0.5, "size": 140, **t}
        if not t.get("fx") and t.get("style"):
            t["fx"] = {"preset": t["style"]}
        if not str(t.get("string") or "").strip():
            fitted.append(t["size"])
            continue
        img, left, top = textfx.render(t, W, H, k)
        if t.get("fit", True):
            # Keep it inside the frame: smaller until it fits (3% margins), then nudged in from the edges.
            mw, mh = W * 0.03, H * 0.03
            for _ in range(5):
                over = max(img.width / (W - 2 * mw), img.height / (H - 2 * mh))
                if over <= 1:
                    break
                t["size"] = float(t["size"]) / over * 0.97
                img, left, top = textfx.render(t, W, H, k)
            left = int(min(max(left, mw), max(mw, W - mw - img.width)))
            top = int(min(max(top, mh), max(mh, H - mh - img.height)))
        fitted.append(round(float(t["size"]), 1))
        canvas.paste(img, (left, top), img)  # the text's own alpha as the mask
    if o.get("preview"):
        small = canvas.convert("RGB")
        small.thumbnail((int(o.get("preview_size") or 960),) * 2)
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=85)
        return {"preview": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "width": W, "height": H,
                "frames": frames, "layout": layout, "sizes": fitted}
    name = re.sub(r"[^\w\- .()]+", "_", o.get("name") or f"{p.get('name') or 'Editroom'} thumbnail").strip() or "thumbnail"
    OUT.mkdir(parents=True, exist_ok=True)
    out, i = OUT / f"{name}.jpg", 2
    while out.exists() and not o.get("overwrite"):
        out, i = OUT / f"{name} {i}.jpg", i + 1
    canvas.convert("RGB").save(out, quality=92)
    return {"path": str(out), "file": out.name, "url": f"/api/thumbnails/{out.name}", "width": W, "height": H,
            "frames": frames, "layout": layout, "title": o.get("title"), "sizes": fitted}
