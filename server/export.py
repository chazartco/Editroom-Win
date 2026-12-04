"""Renders the timeline to a file with FFmpeg: decoding on NVDEC, encoding on NVENC when the GPU has them.

The picture is built in pieces (chunks cut where no fade or transition is running), each from only the
clips in it, then joined without re-encoding, so a long edit never holds hundreds of decoders open. The
sound is mixed once for the whole edit, measured (EBU R128) and brought to the loudness target, then
put with the picture.
"""
from __future__ import annotations

import functools
import math
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from . import captions, fx, jobs, layouts, looks, projects, ramps, textfx, tools
from .config import sub

OUT = sub("exports")

SHAPES = {"vertical": (9, 16), "square": (1, 1), "portrait": (4, 5), "horizontal": (16, 9)}
CURVES = {"linear": "tri", "easeIn": "cub", "easeOut": "cbr", "smooth": "qsin"}


@functools.cache
def ffmpeg_major() -> int:
    r = tools.run([tools.ffmpeg(), "-version"], timeout=10)
    m = re.search(r"ffmpeg version n?(\d+)\.", r.stdout.decode(errors="replace"))
    return int(m.group(1)) if m else 99  # git builds: new


def _script_args(path: str) -> list[str]:
    return ["-/filter_complex", path] if ffmpeg_major() >= 7 else ["-filter_complex_script", path]


def esc(s: str) -> str:
    """A value inside a filtergraph: quoted, with Windows paths' backslashes and drive colons made safe."""
    s = s.replace("\\", "/").replace("'", r"'\''").replace(":", r"\:")
    return f"'{s}'"


FONT_CANDIDATES = [
    "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def font_file(name: str = "", bold: bool = True) -> str | None:
    if name:
        for folder in ["C:/Windows/Fonts", str(Path.home() / "AppData/Local/Microsoft/Windows/Fonts"), "/usr/share/fonts/truetype"]:
            p = Path(folder)
            if p.exists():
                key = name.lower().replace(" ", "")
                for f in p.rglob("*.tt[fc]"):
                    stem = f.stem.lower().replace(" ", "").replace("-", "")
                    if stem.startswith(key) and (("bd" in stem or "bold" in stem or stem.endswith("b")) == bold or not bold):
                        return str(f)
    for f in FONT_CANDIDATES:
        if Path(f).exists() and (bold or "bold" not in f.lower()):
            return f
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    return None


def hexcolor(c: dict | None, alpha: float = 1.0) -> str:
    c = c or {"r": 1, "g": 1, "b": 1, "a": 1}
    to = lambda v: max(0, min(255, int(round(float(v) * 255))))
    return f"0x{to(c['r']):02x}{to(c['g']):02x}{to(c['b']):02x}@{max(0, min(1, float(c.get('a', 1)) * alpha)):.3f}"


# ---------------------------------------------------------------- The timeline as layers


def _track_order(p: dict) -> dict[str, int]:
    return {t["id"]: i for i, t in enumerate(p["videoTracks"])}


def visible_layers(p: dict) -> list[dict]:
    order = _track_order(p)
    hidden = {t["id"] for t in p["videoTracks"] if t.get("hidden")}
    out = [c for c in p["clips"] if c["kind"] != "audio" and c["trackID"] in order and c["trackID"] not in hidden]
    return sorted(out, key=lambda c: (order[c["trackID"]], c["start"]))


def lead_in(c: dict) -> float:
    """Seconds a clip shows before its start: the incoming half of a dissolve, wipe or dip."""
    t = c.get("transitionIn")
    if not t:
        return 0.0
    d = float(t.get("duration", 0.5))
    if t.get("kind") in fx.DIPS:  # dips and flashes happen around the cut; the clip doesn't start early
        return 0.0
    return d


def chunk_bounds(p: dict, length: float, target: float = 30.0, max_layers: int = 12) -> list[float]:
    """Cut points for the pieces: only where nothing is fading or crossing, about `target` seconds apart, and sooner
    when a piece would hold more than `max_layers` pictures, videos and titles (each one is a decoder and frames in
    memory: a fast montage of big photos in one 30 s piece ran the machine out of memory)."""
    layers = visible_layers(p)
    busy: list[tuple[float, float]] = []
    for c in layers:
        s, e = c["start"], c["start"] + c["duration"]
        if c.get("fadeIn"):
            busy.append((s, s + c["fadeIn"]))
        if c.get("fadeOut"):
            busy.append((e - c["fadeOut"], e))
        li = lead_in(c)
        t = c.get("transitionIn")
        if t:
            d = float(t.get("duration", 0.5))
            busy.append((s - li, s + (d / 2 if t.get("kind") in fx.DIPS else 0.0)))
            if t.get("kind") in fx.DIPS:
                busy.append((s - d / 2, s))
    candidates = sorted({round(c["start"], 6) for c in layers} | {round(c["start"] + c["duration"], 6) for c in layers})
    clean = [t for t in candidates if 0 < t < length and not any(a - 1e-6 < t < b + 1e-6 for a, b in busy)]
    spans = [(c["start"] - lead_in(c), c["start"] + c["duration"]) for c in layers]
    count = lambda a, b: sum(1 for s, e in spans if s < b - 1e-6 and e > a + 1e-6)
    bounds = [0.0]
    prev = None  # the last clean cut point not taken yet
    for t in clean:
        if t - bounds[-1] >= target:
            bounds.append(t)
        elif count(bounds[-1], t) > max_layers and prev is not None and prev > bounds[-1] + 1e-6:
            bounds.append(prev)
        prev = t
    if length - bounds[-1] < 3 and len(bounds) > 1:
        bounds.pop()
    bounds.append(length)
    return bounds


def _fit(asset: dict | None, W: int, H: int, fill: bool) -> tuple[float, float]:
    if not asset or not asset.get("width"):
        return W, H
    aw, ah = asset["width"], asset["height"]
    s = max(W / aw, H / ah) if fill else min(W / aw, H / ah)
    return aw * s, ah * s


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def _placed(w: int, h: int, r: str, cx: str, cy: str, W: int, H: int, fps: float) -> list[str]:
    """Filters that draw a w×h layer scaled by r about its centre at (cx, cy) on a W×H frame, to a fraction of a pixel
    (then laid over at 0,0). Expressions use T, seconds into this piece. Scaling to whole, even sizes and placing at
    whole pixels each frame made slow zooms and moving titles step; perspective maps the corners exactly (bicubic).
    The layer gets a transparent border first, so what lies outside it samples as clear."""
    cw, ch = _even(max(W, w + 4)), _even(max(H, h + 4))
    tt = f"((in-1)/{fps:g})"  # perspective counts frames from 1
    sub_t = lambda e: re.sub(r"\bT\b", tt, e)
    r, cx, cy = sub_t(r), sub_t(cx), sub_t(cy)
    X = f"({cx})-{w / 2:.3f}*({r})"
    Y = f"({cy})-{h / 2:.3f}*({r})"
    xs = [f"{X}+{u - 2}*({r})" for u in (0, cw)]
    ys = [f"{Y}+{v - 2}*({r})" for v in (0, ch)]
    corners = {"x0": xs[0], "y0": ys[0], "x1": xs[1], "y1": ys[0], "x2": xs[0], "y2": ys[1], "x3": xs[1], "y3": ys[1]}
    persp = ":".join(f"{k}='{v}'" for k, v in corners.items())
    return [f"pad={cw}:{ch}:2:2:color=black@0",
            f"perspective={persp}:sense=destination:eval=frame:interpolation=cubic",
            f"crop={W}:{H}:0:0"]


STILLS = sub("stills")


def still(asset: dict, need_w: float, need_h: float, todo: list | None = None) -> str:
    """The picture file an export reads: the original, or (when the original is much bigger than the frame needs,
    an 8K photo in a 1080p edit, say) a copy at the size needed, made once and kept. A 78-megapixel PNG is about
    300 MB a frame decoded; read straight into the graph it filled memory. `todo` collects the copies still to make
    (for make_stills); without it a missing copy is made now."""
    aw, ah = float(asset.get("width") or 0), float(asset.get("height") or 0)
    if aw <= 0 or ah <= 0:
        return asset["path"]
    f = max(need_w / aw, need_h / ah)
    if f >= 0.8:  # near full size already: not worth a copy
        return asset["path"]
    tw, th = _even(math.ceil(aw * f)), _even(math.ceil(ah * f))
    out = STILLS / f"{tools.stamp(asset['path'])}-{tw}x{th}.png"
    if not out.exists():
        if todo is None:
            make_still(asset["path"], tw, th, out)
        elif not any(o == out for _, _, _, o in todo):
            todo.append((asset["path"], tw, th, out))
    return str(out)


def make_still(src: str, tw: int, th: int, out: Path) -> None:
    # One decoder thread: an 8K PNG decoded once is enough memory (several run side by side in make_stills).
    tmp = out.with_name(out.stem + ".part.png")
    r = tools.run([tools.ffmpeg(), "-y", "-v", "error", "-threads", "1", "-i", src, "-frames:v", "1", "-filter_threads", "1",
                   "-vf", f"scale={tw}:{th}:flags=lanczos,format=rgba", "-compression_level", "1", str(tmp)], timeout=600)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Couldn't read {Path(src).name}: " + r.stderr.decode(errors="replace")[-300:])
    tmp.replace(out)


def build_chunk(p: dict, t0: float, t1: float, W: int, H: int, fps: float, fill: bool, focus: float, stills: list | None = None):
    """FFmpeg inputs and filtergraph for the picture from t0 to t1, at W×H (which may differ from the project's).
    Pictures come in at the size this export needs (see still; `stills` collects copies not made yet)."""
    PW, PH = float(p["width"]), float(p["height"])
    # Text is sized for the project's frame (points at 1080 tall) and shrinks with a narrower or smaller export.
    text_k = PH / 1080 * min(W / PW, H / PH)
    inputs: list[list[str]] = []
    graph: list[str] = []
    dur = t1 - t0
    graph.append(f"color=c=black:s={W}x{H}:r={fps:g}:d={dur:.4f},format=yuv420p[base0]")
    cur = "base0"
    n = 0
    decoders: list[int] = []  # the video inputs (their decoder threads are shared out at the end)
    for c in visible_layers(p):
        li = lead_in(c)
        cs, ce = c["start"] - li, c["start"] + c["duration"]
        if ce <= t0 + 1e-6 or cs >= t1 - 1e-6:
            continue
        a = max(cs, t0)
        b = min(ce, t1)
        span = b - a
        local = a - t0
        label = f"c{n}"
        chain: list[str] = []
        motion: dict | None = None  # a layer that moves or grows: {"r", "cx", "cy"} expressions in T (see _placed)
        asset = projects.asset(p, c.get("assetID"))
        speed = float(c.get("speed") or 1.0)
        if c["kind"] in ("video", "image"):
            if not asset:
                continue
            idx = len(inputs)
            if c["kind"] == "image":
                # Decoded once and held (not -loop 1, which decodes the file again for every frame). The file is
                # swapped for one at the needed size below, once that size is known.
                inputs.append(["-framerate", f"{fps:g}", "-i", asset["path"]])
                chain.append(f"[{idx}:v]setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={span + 0.1:.4f},"
                             f"trim=duration={span:.4f},setpts=PTS-STARTPTS")
            elif c.get("freeze"):
                inputs.append(["-ss", f"{max(0, c['sourceStart']):.4f}", "-i", asset["path"]])
                chain.append(f"[{idx}:v]trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={span + 0.1:.4f},"
                             f"trim=duration={span:.4f}")
            else:
                # Where in the file this part starts: the clip's in point, minus any lead-in, plus how far into it we are.
                src = c["sourceStart"] + (a - c["start"]) * speed
                if c.get("reversed"):
                    total = asset["duration"]
                    seg_end = total - src
                    seg_start = max(0, seg_end - span * speed)
                    inputs.append(["-ss", f"{seg_start:.4f}", "-t", f"{span * speed + 0.1:.4f}", "-i", asset["path"]])
                    chain.append(f"[{idx}:v]trim=duration={span * speed:.4f},reverse,setpts=PTS-STARTPTS")
                elif ramps.ramped(c):
                    # A speed ramp: each frame's time on the timeline follows the curve (straight pieces through 24
                    # points), then fps evens the frames out.
                    pts = ramps.knots(c, a, b)
                    s_a, s_b = pts[0][1], pts[-1][1]
                    pre = ["-hwaccel", "cuda"] if tools.hwdecode() and tools.nvenc() else []
                    inputs.append(pre + ["-ss", f"{max(0.0, s_a):.4f}", "-t", f"{s_b - s_a + 0.1:.4f}", "-i", asset["path"]])
                    curve = ramps.piecewise([(src_ - s_a, tl) for tl, src_ in pts], "T")
                    chain.append(f"[{idx}:v]setpts=PTS-STARTPTS,setpts='({curve})/TB'")
                else:
                    src = max(0.0, src)
                    pre = ["-hwaccel", "cuda"] if tools.hwdecode() and tools.nvenc() else []
                    inputs.append(pre + ["-ss", f"{src:.4f}", "-t", f"{span * speed + 0.1:.4f}", "-i", asset["path"]])
                    chain.append(f"[{idx}:v]setpts=PTS-STARTPTS")
                if abs(speed - 1) > 1e-6 and not ramps.ramped(c):
                    chain.append(f"setpts=PTS/{speed:.6f}")
                chain.append(f"fps={fps:g},trim=duration={span:.4f}")
                decoders.append(idx)
            tr = c.get("transform") or {}
            cr = tr.get("crop") or {}
            if any(float(cr.get(k, 0)) > 1e-4 for k in "ltrb"):
                l, t_, r_, b_ = (float(cr.get(k, 0)) for k in "ltrb")
                chain.append(f"crop=w=iw*{max(0.02, 1 - l - r_):.5f}:h=ih*{max(0.02, 1 - t_ - b_):.5f}:x=iw*{l:.5f}:y=ih*{t_:.5f}")
            cw_, ch_ = layouts.cropped_size(asset, tr, W, H)
            fw, fh = _fit({"width": cw_, "height": ch_} if asset.get("width") else None, W, H, fill)
            moving = bool(tr.get("to"))  # (a transition through a shape then falls back to a fade: its mask needs one size)
            if moving:
                # Zoom/pan over the clip: k runs 0..1 across the clip (T is seconds into this piece, which starts at a).
                # Down to the largest size the move reaches once (so grading and fades don't run on a 4K source), then
                # placed each frame to a fraction of a pixel (_placed).
                s0, x0, y0 = layouts.frame_at(tr, 0)
                s1, x1, y1 = layouts.frame_at(tr, 1)
                k = f"clip(({a - c['start']:.4f}+T)/{c['duration']:.4f},0,1)"
                S = f"({s0:.5f}+({s1 - s0:.5f})*{k})"
                w, h = _even(fw * max(s0, s1)), _even(fh * max(s0, s1))
                chain.append(f"scale={w}:{h}:flags=lanczos")
                motion = {"r": f"{fw:.3f}*{S}/{w}",
                          "cx": f"{W / 2:.3f}+({x0:.5f}+({x1 - x0:.5f})*{k})*{W}"
                                + (f"+{focus:.4f}*max({fw:.3f}*{S}-{W},0)/2" if fill else ""),
                          "cy": f"{H / 2:.3f}+({y0:.5f}+({y1 - y0:.5f})*{k})*{H}"}
            else:
                sc = float(tr.get("scale", 1.0))
                w, h = _even(fw * sc), _even(fh * sc)
                x = W / 2 + float(tr.get("x", 0)) * W - w / 2
                y = H / 2 + float(tr.get("y", 0)) * H - h / 2
                if fill and w > W:
                    # "What stays in frame": slide toward the focus.
                    x += focus * (w - W) / 2
                chain.append(f"scale={w}:{h}:flags=bicubic")
            if c["kind"] == "image":
                # The whole picture's size at its largest on screen (w×h is the part left after any crop).
                keep_w = max(0.02, 1 - float(cr.get("l", 0)) - float(cr.get("r", 0)))
                keep_h = max(0.02, 1 - float(cr.get("t", 0)) - float(cr.get("b", 0)))
                inputs[idx][-1] = still(asset, w / keep_w, h / keep_h, stills)
            if not looks.is_neutral(c.get("grade")):
                chain.append(f"format=gbrp,lut3d=file={esc(looks.cube_file(c['grade']))}:interp=tetrahedral")
            chain += fx.effect_filters(c.get("effects"), w, h, n)  # blur, glow, VHS… on the clip itself
            chain.append("format=yuva420p")
        elif c["kind"] == "solid":
            w, h = W, H
            x = y = 0
            chain.append(f"color=c={hexcolor(c.get('color'))}:s={W}x{H}:r={fps:g}:d={span:.4f},format=yuva420p")
        elif c["kind"] == "text":
            # Styled text (fonts, outline, shadow, glow, boxes…) drawn once by textfx, then laid over like a picture.
            img, left, top, iw, ih = textfx.png(c.get("text") or {}, W, H, text_k)
            idx = len(inputs)
            inputs.append(["-loop", "1", "-framerate", f"{fps:g}", "-t", f"{span + 0.1:.4f}", "-i", img])
            chain.append(f"[{idx}:v]trim=duration={span:.4f},setpts=PTS-STARTPTS")
            anim = (c.get("text") or {}).get("animation")
            here = f"({a - c['start']:.4f}+T)"  # seconds into the clip (T: into this piece)
            sc = textfx.anim_scale(anim, here, c["duration"])
            dx, dy = textfx.anim_offset(anim, here, W, H)
            chain.append("format=yuva420p")
            w, h = iw, ih
            x, y = left, top
            if sc or dx != "0" or dy != "0":
                # Grows and slides about its centre, placed to a fraction of a pixel.
                motion = {"r": sc or "1", "cx": f"{left + iw / 2:.3f}+({dx})", "cy": f"{top + ih / 2:.3f}+({dy})"}
        else:
            continue
        # Fades and transitions, in this piece's own time (the piece never starts or ends inside one).
        fi, fo = float(c.get("fadeIn") or 0), float(c.get("fadeOut") or 0)
        t = c.get("transitionIn")
        clip_local_start = c["start"] - a  # where the clip's own start falls in this part (≥0 when it starts here)
        if fi > 0 and c["start"] >= t0 - 1e-6:
            chain.append(f"fade=t=in:st={clip_local_start:.4f}:d={fi:.4f}:alpha=1")
        if fo > 0 and ce <= t1 + 1e-6:
            # A fade longer than what's left of the clip (a 0.2 s title with a 0.4 s fade) would start before it;
            # FFmpeg rejects a negative start, so the fade starts with the clip instead.
            chain.append(f"fade=t=out:st={max(0.0, span - fo):.4f}:d={min(fo, span):.4f}:alpha=1")
        starts_here = bool(t) and c["start"] >= t0 - 1e-6
        tname, tk = (t or {}).get("kind") or "", fx.kind_of(t)
        spec = fx.TRANSITIONS.get(tname, {})
        steady = motion is None  # a shape needs a steady size and place
        masked = starts_here and tk == "mask" and li > 0 and steady
        into = max(0.0, a - (c["start"] - li))  # how far into the transition this piece starts (a still mid-way, say)
        if starts_here:
            d = float(t.get("duration", 0.5))
            if tname == "dipToBlack":
                chain.append(f"fade=t=in:st={clip_local_start:.4f}:d={d / 2:.4f}:alpha=1")
            elif li > 0 and (tk in ("fade", "zoom") or (tk == "mask" and not masked)):
                chain.append(f"fade=t=in:st=0:d={li:.4f}:alpha=1")
            if tk in ("zoom", "slide") and li > 0 and motion is None:
                motion = {"r": "1", "cx": f"{x + w / 2:.3f}", "cy": f"{y + h / 2:.3f}"}
            e = f"(1-pow(1-clip((T+{into:.4f})/{li:.4f},0,1),3))" if li > 0 else "1"  # ease over the lead-in
            if tk == "zoom" and motion:
                # Grows (or settles) about its centre over the lead-in, on top of any move of its own.
                z0 = float(spec.get("from", 0.6))
                motion["r"] = f"({motion['r']})*({z0:.3f}+({1 - z0:.3f})*{e})"
            if tk == "slide" and motion:
                # Moves in from a side over the lead-in.
                motion["cx"] = f"{motion['cx']}+{spec['dx']}*(1-{e})*{W}"
                motion["cy"] = f"{motion['cy']}+{spec['dy']}*(1-{e})*{H}"
        if motion:
            chain += _placed(w, h, motion["r"], motion["cx"], motion["cy"], W, H, fps)
            x = y = 0
        chain.append(f"setpts=PTS+{local:.4f}/TB")
        graph.append(",".join(chain) + f"[{label}]")
        if masked:
            # A shape (wipe, circle, clock…): drawn small as a grey mask over the lead-in, held white after, and used as
            # the incoming clip's alpha.
            mw, mh = max(2, _even(w / 2)), max(2, _even(h / 2))  # half size: smooth edges, quick
            expr = re.sub(r"\bP\b", f"clip((T+{into:.4f})/{li:.4f},0,1)", spec["mask"])  # P alone (not the P of PI)
            # The shape runs for what's left of the lead-in; after it the clip is fully shown (solid white, not the
            # last drawn frame held: that one is a frame short of open, which left an iris's corners black for good).
            md = max(1 / fps, li - into)
            graph.append(f"color=c=black:s={mw}x{mh}:r={fps:g}:d={md:.4f},format=gray,geq=lum='255*({expr})',scale={w}:{h},"
                         f"tpad=stop_mode=add:color=white:stop_duration={max(0.0, span - md) + 0.1:.4f},trim=duration={span:.4f},"
                         f"setpts=PTS+{local:.4f}/TB[wm{n}]")
            graph.append(f"[{label}][wm{n}]alphamerge[{label}w]")
            label = f"{label}w"
        graph.append(f"[{cur}][{label}]overlay=x={x:.1f}:y={y:.1f}:eof_action=pass:format=auto[v{n}]")
        cur = f"v{n}"
        if starts_here and tname in ("dipToWhite", "flash"):
            # Through white: a white layer rises to full at the cut and falls away (a flash: fast up, slower down).
            dd = float(t.get("duration", 0.5)) if tname == "dipToWhite" else min(0.45, float(t.get("duration", 0.5)))
            up = dd / 2 if tname == "dipToWhite" else dd * 0.2
            w0 = max(0.0, c["start"] - up - t0)
            graph.append(f"color=c=white:s={W}x{H}:r={fps:g}:d={dd:.4f},format=yuva420p,fade=t=in:st=0:d={up:.4f}:alpha=1,"
                         f"fade=t=out:st={up:.4f}:d={dd - up:.4f}:alpha=1,setpts=PTS+{w0:.4f}/TB[wf{n}]")
            graph.append(f"[{cur}][wf{n}]overlay=eof_action=pass:format=auto[v{n}f]")
            cur = f"v{n}f"
        n += 1
    # Dip to black: the outgoing clip fades out over the first half of the dip.
    graph.append(f"[{cur}]format=yuv420p,trim=duration={dur:.4f}[out]")
    # Each decoder would otherwise start a thread per core, each holding frames: with many videos in a piece that
    # is gigabytes. Share a fixed number out between them (the GPU decoder ignores this).
    if decoders:
        per = max(2, min(8, 24 // len(decoders)))
        for i in decoders:
            inputs[i] = ["-threads", str(per)] + inputs[i]
    return inputs, graph


def outgoing_dips(p: dict) -> None:
    """Dip to black also fades out the clip before: written as that clip's fade-out (in a copy of the project)."""
    by_track: dict[str, list] = {}
    for c in p["clips"]:
        by_track.setdefault(c["trackID"], []).append(c)
    for cs in by_track.values():
        cs.sort(key=lambda c: c["start"])
        for prev, nxt in zip(cs, cs[1:]):
            t = nxt.get("transitionIn")
            if t and t.get("kind") == "dipToBlack" and abs(prev["start"] + prev["duration"] - nxt["start"]) < 1e-3:
                prev["fadeOut"] = max(float(prev.get("fadeOut") or 0), float(t.get("duration", 0.5)) / 2)


def _tempo(speed: float) -> list[str]:
    """atempo steps for a speed (each step 0.5..2), keeping the pitch."""
    out, s = [], speed
    while s > 2.0:
        out.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        out.append("atempo=0.5")
        s /= 0.5
    out.append(f"atempo={s:.6f}")
    return out


def audio_graph(p: dict, length: float):
    inputs, graph, labels = [], [], []
    tracks = {t["id"]: t for t in p["audioTracks"]}
    solo = any(t.get("solo") for t in p["audioTracks"])
    n = 0
    for c in p["clips"]:
        if c["kind"] != "audio" or c["trackID"] not in tracks:
            continue
        tr = tracks[c["trackID"]]
        if tr.get("muted") or (solo and not tr.get("solo")):
            continue
        asset = projects.asset(p, c.get("assetID"))
        if not asset or not asset.get("hasAudio", True):
            continue
        speed = float(c.get("speed") or 1)
        src = max(0.0, c["sourceStart"])
        dur = c["duration"]
        idx = len(inputs)
        if ramps.ramped(c):
            # A speed ramp: the sound in 12 pieces, each at its own steady speed (pitch kept), joined end to end.
            pts = ramps.knots(c, c["start"], c["start"] + dur, 12)
            pieces = []
            for k, ((t0_, s0_), (t1_, s1_)) in enumerate(zip(pts, pts[1:])):
                j = len(inputs)
                inputs.append(["-ss", f"{max(0.0, s0_):.4f}", "-t", f"{s1_ - s0_ + 0.05:.4f}", "-i", asset["path"]])
                graph.append(f"[{j}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                             + ",".join(_tempo((s1_ - s0_) / max(1e-6, t1_ - t0_))) + f",atrim=duration={t1_ - t0_:.4f}[r{n}_{k}]")
                pieces.append(f"[r{n}_{k}]")
            chain = ["".join(pieces) + f"concat=n={len(pieces)}:v=0:a=1"]
            speed = 1.0  # done above
        elif c.get("reversed"):
            seg_end = asset["duration"] - src
            inputs.append(["-ss", f"{max(0, seg_end - dur * speed):.4f}", "-t", f"{dur * speed + 0.05:.4f}", "-i", asset["path"]])
            chain = [f"[{idx}:a]atrim=duration={dur * speed:.4f},areverse,asetpts=PTS-STARTPTS"]
        else:
            inputs.append(["-ss", f"{src:.4f}", "-t", f"{dur * speed + 0.05:.4f}", "-i", asset["path"]])
            chain = [f"[{idx}:a]asetpts=PTS-STARTPTS"]
        chain.append("aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo")
        if abs(speed - 1) > 1e-6:
            chain += _tempo(speed)
        chain.append(f"atrim=duration={dur:.4f}")
        # Audio effects (compressor, reverb, EQ…), in order, before the level and fades.
        chain += fx.audio_filters(c.get("audioEffects"))
        if c.get("volume"):
            # The volume curve, in the clip's own time (t is 0 at its start here). Short frames keep the ramps smooth.
            chain.append(f"asetnsamples=n=480:p=0,volume=volume='pow(10,({layouts.volume_expr(c['volume'])})/20)':eval=frame")
        gain =float(c.get("gainDB") or 0) + float(tr.get("gainDB") or 0)
        if abs(gain) > 1e-3:
            chain.append(f"volume={gain:.2f}dB")
        if c.get("fadeIn"):
            chain.append(f"afade=t=in:st=0:d={c['fadeIn']:.4f}:curve={CURVES.get(c.get('fadeInCurve') or 'linear', 'tri')}")
        if c.get("fadeOut"):
            chain.append(f"afade=t=out:st={max(0, dur - c['fadeOut']):.4f}:d={c['fadeOut']:.4f}:curve={CURVES.get(c.get('fadeOutCurve') or 'linear', 'tri')}")
        ms = int(round(c["start"] * 1000))
        chain.append(f"adelay={ms}:all=1")
        graph.append(",".join(chain) + f"[a{n}]")
        labels.append(f"[a{n}]")
        n += 1
    if not labels:
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.4f}[aout]")
    else:
        # A silent bed of exactly the edit's length goes first, and amix ends with it (duration=first): that pads
        # short mixes and cuts long ones. Don't put apad/atrim after amix instead: recent FFmpeg builds treat
        # amix's brief stall where a delayed clip starts as the end, so atrim cuts the sound there and apad
        # pads forever (a mix.wav of hundreds of GB, export stuck on "Mixing sound").
        graph.append(f"anullsrc=r=48000:cl=stereo:d={length:.4f}[bed]")
        graph.append("[bed]" + "".join(labels) + f"amix=inputs={len(labels) + 1}:normalize=0:dropout_transition=0:duration=first[aout]")
    return inputs, graph


def measure_loudnorm(wav: str, target: float) -> dict | None:
    """First pass of FFmpeg's two-pass loudnorm (EBU R128), for a precise second pass."""
    import json as _json

    r = tools.run([tools.ffmpeg(), "-hide_banner", "-nostats", "-i", wav, "-af", f"loudnorm=I={target}:TP=-1:LRA=11:print_format=json",
                   "-f", "null", "-"], timeout=60 * 30)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr.decode(errors="replace"), re.S)
    if not m:
        return None
    d = _json.loads(m.group(0))
    if d.get("input_i") in (None, "-inf"):
        return None
    return d


def measure_lufs(wav: str) -> float | None:
    r = tools.run([tools.ffmpeg(), "-hide_banner", "-nostats", "-i", wav, "-af", "ebur128=framelog=quiet", "-f", "null", "-"], timeout=60 * 30)
    m = re.findall(r"I:\s+(-?[\d.]+|-inf)\s+LUFS", r.stderr.decode(errors="replace"))
    if not m or m[-1] == "-inf":
        return None
    return float(m[-1])


class Export:
    def __init__(self, project: dict, opts: dict) -> None:
        self.id = projects.new_id()
        self.project = project
        self.opts = opts
        self.progress = 0.0
        self.state = "waiting"
        self.message = ""
        self.output: str | None = None
        self.cancelled = False
        self.started = time.time()
        self.proc = None

    def emit(self) -> None:
        jobs.events.emit("export", id=self.id, state=self.state, progress=round(self.progress, 3), message=self.message, output=self.output,
                         seconds=round(time.time() - self.started, 1))

    def cancel(self) -> None:
        self.cancelled = True
        if self.proc:
            try:
                self.proc.kill()
            except Exception:
                pass

    def _run(self, args: list[str], span: float, base: float, weight: float) -> None:
        if self.cancelled:
            raise RuntimeError("Cancelled")
        self.proc = tools.popen(args + ["-progress", "pipe:1", "-nostats"], stdout=-1, stderr=-1, text=True)
        err: list[str] = []

        def drain():
            for line in self.proc.stderr:
                err.append(line)
        th = threading.Thread(target=drain, daemon=True)
        th.start()
        last = 0.0
        for line in self.proc.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    t = int(line.split("=")[1]) / 1e6
                except ValueError:
                    continue
                self.progress = base + weight * min(1.0, t / max(0.01, span))
                if time.time() - last > 0.4:
                    self.emit()
                    last = time.time()
        self.proc.wait()
        th.join(timeout=2)
        if self.proc.returncode != 0:
            raise RuntimeError("".join(err)[-1500:] or "FFmpeg failed")

    def make_stills(self, todo: list) -> None:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        done = 0
        self.message = f"Preparing pictures (0 of {len(todo)})"
        self.emit()
        # Three at once: an 8K PNG takes 300-600 MB while it's read, so more would only trade speed for memory.
        with ThreadPoolExecutor(3) as pool:
            jobs_ = [pool.submit(make_still, *t) for t in todo]
            for f in as_completed(jobs_):
                f.result()
                done += 1
                if self.cancelled:
                    for j in jobs_:
                        j.cancel()
                    raise RuntimeError("Cancelled")
                self.message = f"Preparing pictures ({done} of {len(todo)})"
                self.emit()

    def run(self) -> None:
        import copy

        self.state = "working"
        self.emit()
        work = Path(tempfile.mkdtemp(prefix="editroom-export-"))
        try:
            p = copy.deepcopy(self.project)
            outgoing_dips(p)
            o = self.opts
            if o.get("captions") and not any(c.get("caption") for c in p["clips"]):
                # Closed captions burned in, from the transcripts (the timeline's own captions win if it has some).
                self.message = "Writing captions"
                self.emit()
                captions.build(p, o.get("caption_style") or "captions")
            rng = (o.get("start"), o.get("end"))
            length = projects.duration(p)
            if rng[0] is not None or rng[1] is not None:
                a, b = float(rng[0] or 0), float(rng[1] or length)
                p = crop(p, a, b)
                length = b - a
            if length <= 0:
                raise RuntimeError("The timeline is empty.")
            PW, PH = int(p["width"]), int(p["height"])
            shape = o.get("shape") or "project"
            if shape in SHAPES:
                sw, sh = SHAPES[shape]
                short = min(PW, PH)
                W, H = (short, short * sh / sw) if sw < sh else (short * sw / sh, short) if sw > sh else (short, short)
            else:
                W, H = PW, PH
            res = o.get("height")  # 720, 1080, 2160 or None (as the project)
            if res:
                k = float(res) / min(W, H)
                W, H = W * k, H * k
            W, H = _even(W), _even(H)
            fps = float(o.get("fps") or p.get("fps") or 30)
            fill = shape in SHAPES and (SHAPES[shape][0] / SHAPES[shape][1]) != (PW / PH)
            focus = float(o.get("focus") or 0)
            hevc = o.get("codec") == "hevc"
            enc = tools.video_encoder(o.get("encoder", "auto"), hevc=hevc)
            name = re.sub(r"[^\w\- .()]+", "_", o.get("name") or p.get("name") or "Editroom").strip() or "Editroom"
            folder = Path(o.get("folder") or OUT)
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / f"{name}.mp4"
            k = 2
            while out.exists() and not o.get("overwrite"):
                out = folder / f"{name} {k}.mp4"
                k += 1

            # Sound: the whole mix, then its loudness.
            self.message = "Mixing sound"
            self.emit()
            mix = work / "mix.wav"
            ain, agraph = audio_graph(p, length)
            (work / "audio.txt").write_text(";\n".join(agraph), "utf-8")
            args = [tools.ffmpeg(), "-y", "-hide_banner", "-v", "error"]
            for i in ain:
                args += i
            if not ain:
                args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            # -t caps the file at the edit's length whatever the graph does, so a runaway mix can't fill the disk.
            args += _script_args(str(work / "audio.txt")) + ["-map", "[aout]", "-c:a", "pcm_f32le", "-ar", "48000",
                                                             "-t", f"{length:.4f}", str(mix)]
            self._run(args, length, 0.0, 0.08)
            target = o.get("lufs")
            norm = None
            if target is not None:
                norm = measure_loudnorm(str(mix), float(target))
                if norm:
                    self.message = f"Sound {float(norm['input_i']):.1f} LUFS → {float(target):.0f} LUFS"

            # Picture, in pieces.
            bounds = chunk_bounds(p, length)
            # Big pictures first: each one at the size this export needs, a few at a time (cached for next time).
            todo: list = []
            for i in range(len(bounds) - 1):
                build_chunk(p, bounds[i], bounds[i + 1], W, H, fps, fill, focus, todo)
            if todo:
                self.make_stills(todo)
            parts = []
            done = 0.0
            for i in range(len(bounds) - 1):
                t0, t1 = bounds[i], bounds[i + 1]
                self.message = f"Picture {i + 1} of {len(bounds) - 1}" + (" on the GPU" if "nvenc" in " ".join(enc) else "")
                vin, vgraph = build_chunk(p, t0, t1, W, H, fps, fill, focus)
                script = work / f"video{i}.txt"
                script.write_text(";\n".join(vgraph), "utf-8")
                part = work / f"part{i:04d}.mp4"
                args = [tools.ffmpeg(), "-y", "-hide_banner", "-v", "error"]
                for x in vin:
                    args += x
                if not vin:
                    args += ["-f", "lavfi", "-i", "anullsrc"]
                gop = ["-g", str(int(fps * 2)), "-bf", "2"]
                args += _script_args(str(script)) + ["-map", "[out]", *enc, *gop, "-pix_fmt", "yuv420p", "-r", f"{fps:g}",
                                                     "-an", "-video_track_timescale", "90000", str(part)]
                share = 0.88 * (t1 - t0) / length
                self._run(args, t1 - t0, 0.08 + done, share)
                done += share
                parts.append(part)

            # Together.
            self.message = "Finishing"
            self.emit()
            lst = work / "parts.txt"
            lst.write_text("".join(f"file '{x.as_posix()}'\n" for x in parts), "utf-8")
            af = []
            if target is not None and norm:
                af.append(f"loudnorm=I={float(target)}:TP=-1:LRA=11:measured_I={norm['input_i']}:measured_TP={norm['input_tp']}:"
                          f"measured_LRA={norm['input_lra']}:measured_thresh={norm['input_thresh']}:offset={norm['target_offset']}:"
                          "linear=true,aresample=48000")
            args = [tools.ffmpeg(), "-y", "-hide_banner", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(mix),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy"]
            if af:
                args += ["-af", ",".join(af)]
            args += ["-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out)]
            self._run(args, length, 0.96, 0.04)
            self.output = str(out)
            if any(c.get("caption") for c in p["clips"]):
                out.with_suffix(".srt").write_text(captions.srt(p), "utf-8")  # the same captions as a file, for YouTube etc.
            self.progress = 1.0
            self.state = "done"
            self.message = f"Exported {W}×{H}" + (f", {float(target):.0f} LUFS" if target is not None else "")
        except Exception as e:
            self.state = "cancelled" if self.cancelled else "failed"
            self.message = "Cancelled" if self.cancelled else str(e)[-1200:]
        finally:
            shutil.rmtree(work, ignore_errors=True)
            self.emit()


def crop(p: dict, a: float, b: float) -> dict:
    """Just the part between a and b, moved to start at zero."""
    import copy

    q = copy.deepcopy(p)
    out = []
    for c in q["clips"]:
        s, e = c["start"], c["start"] + c["duration"]
        if e <= a + 1e-6 or s >= b - 1e-6:
            continue
        if s < a:
            cut = a - s
            if c["kind"] in ("video", "audio") and not c.get("freeze"):
                c["sourceStart"] += cut * float(c.get("speed") or 1)
            c["duration"] -= cut
            c["start"] = a
            c["fadeIn"] = 0
            c["transitionIn"] = None
        if c["start"] + c["duration"] > b:
            c["duration"] = b - c["start"]
            c["fadeOut"] = 0
        c["start"] -= a
        out.append(c)
    q["clips"] = out
    return q


exports: dict[str, Export] = {}


def start(project: dict, opts: dict) -> Export:
    e = Export(project, opts)
    exports[e.id] = e
    threading.Thread(target=e.run, daemon=True).start()
    return e
