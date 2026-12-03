"""Transitions and video effects: names, what they look like, and how the export renders them. The viewer draws the same
ones in WebGL (web/js/viewer.js), Claude picks them by name (mcp_server.py), and Magic applies them (planner.py).

A clip's "transitionIn": {"kind": <name>, "duration": seconds}; the incoming clip starts `duration` early over the outgoing
one (dips and flashes don't: they happen around the cut).
A video or image clip's "effects": [{"type": <name>, "amount": 0..1, "colors": ["#hex", "#hex"] (duotone)}], in order.
An audio clip's "audioEffects": [{"type": <name>, "amount": 0..1}], in order (AUDIO_EFFECTS; the viewer plays them with
Web Audio, the export with FFmpeg's filters).
"""
from __future__ import annotations

import hashlib

# kind: fade (incoming fades in), mask (revealed through a shape), slide (moves in), zoom (grows or settles, fading in),
# dip (through black or white around the cut). mask: when the incoming clip shows, as an FFmpeg geq expression of X, Y, W,
# H and P (0..1 through the transition), true where it shows.
TRANSITIONS: dict[str, dict] = {
    "dissolve": {"label": "Dissolve", "kind": "fade", "about": "a soft cross-fade"},
    "dipToBlack": {"label": "Dip to black", "kind": "dip", "about": "fades out to black and back in"},
    "dipToWhite": {"label": "Dip to white", "kind": "dip", "about": "fades through white (dreamy, bright)"},
    "flash": {"label": "Flash", "kind": "dip", "about": "a quick white camera flash on the cut (punchy)"},
    "wipe": {"label": "Wipe right", "kind": "mask", "mask": "lt(X/W,P)", "about": "an edge sweeps left to right"},
    "wipeLeft": {"label": "Wipe left", "kind": "mask", "mask": "gt(X/W,1-P)", "about": "an edge sweeps right to left"},
    "wipeUp": {"label": "Wipe up", "kind": "mask", "mask": "gt(Y/H,1-P)", "about": "an edge sweeps bottom to top"},
    "wipeDown": {"label": "Wipe down", "kind": "mask", "mask": "lt(Y/H,P)", "about": "an edge sweeps top to bottom"},
    "wipeDiagonal": {"label": "Diagonal wipe", "kind": "mask", "mask": "lt((X/W+Y/H)/2,P)", "about": "a diagonal edge from the top left"},
    "softWipe": {"label": "Soft wipe", "kind": "mask", "mask": "clip((P*1.3-X/W)/0.3,0,1)", "about": "a feathered wipe"},
    "circleOpen": {"label": "Circle open", "kind": "mask", "mask": "lt(hypot(X-W/2,Y-H/2),P*hypot(W/2,H/2))", "about": "an iris opening from the centre"},
    "circleClose": {"label": "Circle close", "kind": "mask", "mask": "gt(hypot(X-W/2,Y-H/2),(1-P)*hypot(W/2,H/2))", "about": "an iris closing in from the edges"},
    "diamond": {"label": "Diamond", "kind": "mask", "mask": "lt(abs(X/W-0.5)+abs(Y/H-0.5),P)", "about": "a diamond opening from the centre"},
    "boxOpen": {"label": "Box open", "kind": "mask", "mask": "lt(max(abs(X/W-0.5),abs(Y/H-0.5)),P/2)", "about": "a rectangle opening from the centre"},
    "clockWipe": {"label": "Clock wipe", "kind": "mask", "mask": "lt(mod(atan2(X-W/2,H/2-Y)+2*PI,2*PI)/(2*PI),P)", "about": "a clock hand sweeping round"},
    "blinds": {"label": "Blinds", "kind": "mask", "mask": "lt(mod(Y*10/H,1),P)", "about": "horizontal slats opening"},
    "bars": {"label": "Vertical bars", "kind": "mask", "mask": "lt(mod(X*10/W,1),P)", "about": "vertical bars opening"},
    "checker": {"label": "Checkerboard", "kind": "mask", "mask": "lt(mod(floor(X*12/W)*7+floor(Y*12/H)*13,23)/23,P)", "about": "squares appear one by one"},
    "slideLeft": {"label": "Slide in from right", "kind": "slide", "dx": 1, "dy": 0, "about": "the next shot slides in from the right"},
    "slideRight": {"label": "Slide in from left", "kind": "slide", "dx": -1, "dy": 0, "about": "the next shot slides in from the left"},
    "slideUp": {"label": "Slide in from below", "kind": "slide", "dx": 0, "dy": 1, "about": "the next shot slides up from below"},
    "slideDown": {"label": "Slide in from above", "kind": "slide", "dx": 0, "dy": -1, "about": "the next shot drops in from above"},
    "zoomIn": {"label": "Zoom in", "kind": "zoom", "from": 0.6, "about": "the next shot grows in from the middle (energetic)"},
    "zoomOut": {"label": "Zoom out", "kind": "zoom", "from": 1.5, "about": "the next shot settles in from close up"},
}
DIPS = {k for k, v in TRANSITIONS.items() if v["kind"] == "dip"}
# Magic's mix when they ask for variety: lively but not chaotic.
VARIETY = ["slideLeft", "zoomIn", "circleOpen", "dissolve", "wipe", "flash", "clockWipe", "slideUp", "diamond", "dipToWhite"]

EFFECTS: dict[str, dict] = {
    "blur": {"label": "Blur", "about": "soft focus"},
    "sharpen": {"label": "Sharpen", "about": "crisper detail"},
    "vignette": {"label": "Vignette", "about": "darker edges that pull the eye in"},
    "grain": {"label": "Film grain", "about": "moving film grain"},
    "sepia": {"label": "Sepia", "about": "warm old-photo brown"},
    "invert": {"label": "Invert", "about": "a photo negative"},
    "posterize": {"label": "Posterize", "about": "flat poster colours"},
    "pixelate": {"label": "Pixelate", "about": "big square pixels (censor or retro)"},
    "flipH": {"label": "Flip horizontal", "about": "mirror image left to right"},
    "flipV": {"label": "Flip vertical", "about": "upside down"},
    "mirror": {"label": "Mirror", "about": "the left half reflected onto the right"},
    "rgbSplit": {"label": "RGB split", "about": "red and blue pulled apart (glitchy)"},
    "glow": {"label": "Glow", "about": "dreamy bloom on the highlights"},
    "edges": {"label": "Sketch", "about": "drawn-looking edges"},
    "emboss": {"label": "Emboss", "about": "a raised, stamped look"},
    "hueCycle": {"label": "Rainbow", "about": "colours cycle through the rainbow"},
    "vhs": {"label": "VHS", "about": "retro tape: noise, colour bleed, soft"},
    "shake": {"label": "Camera shake", "about": "handheld/earthquake jitter"},
    "letterbox": {"label": "Letterbox", "about": "cinematic black bars top and bottom"},
    "duotone": {"label": "Duotone", "about": "two-colour poster look (colors: [dark, light])"},
}


AUDIO_EFFECTS: dict[str, dict] = {
    "compressor": {"label": "Compressor", "about": "evens out loud and quiet parts (voices sit forward)"},
    "gate": {"label": "Noise gate", "about": "silences the hiss and room noise between words"},
    "limiter": {"label": "Limiter", "about": "stops peaks from clipping, louder overall"},
    "denoise": {"label": "Noise reduction", "about": "takes steady hum and hiss out"},
    "echo": {"label": "Echo", "about": "distinct repeats (canyon, stadium)"},
    "reverb": {"label": "Reverb", "about": "the sound of a room or hall around it"},
    "lowCut": {"label": "Low cut", "about": "removes rumble, wind and handling thumps"},
    "highCut": {"label": "High cut", "about": "softens harsh, hissy highs (muffled at full)"},
    "bassBoost": {"label": "Bass boost", "about": "more low end and warmth"},
    "telephone": {"label": "Telephone", "about": "thin, phone-call / radio voice"},
}


def catalogue() -> dict:
    return {"transitions": [{"name": k, "label": v["label"], "about": v["about"], "kind": v["kind"]} for k, v in TRANSITIONS.items()],
            "effects": [{"name": k, "label": v["label"], "about": v["about"]} for k, v in EFFECTS.items()],
            "audioEffects": [{"name": k, "label": v["label"], "about": v["about"]} for k, v in AUDIO_EFFECTS.items()],
            "variety": VARIETY}


def _sample(path) -> None:
    """A small made-up scene for effect previews: sky, sun, hills, a figure (colour, edges and highlights to show off)."""
    from PIL import Image, ImageDraw
    W, H = 320, 180
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(40 + 200 * k), int(90 + 90 * k), int(200 - 60 * k)))
    d.ellipse([214, 26, 274, 86], fill=(255, 214, 110))
    d.polygon([(0, 128), (70, 92), (150, 120), (230, 84), (320, 118), (320, 180), (0, 180)], fill=(46, 120, 70))
    d.polygon([(0, 150), (110, 124), (210, 146), (320, 132), (320, 180), (0, 180)], fill=(28, 84, 52))
    d.rectangle([60, 104, 76, 150], fill=(150, 40, 40))
    d.ellipse([56, 86, 80, 108], fill=(240, 200, 170))
    d.rectangle([140, 132, 200, 160], fill=(240, 240, 235))
    d.rectangle([150, 140, 162, 160], fill=(60, 60, 70))
    im.save(path)


def preview(name: str, out_dir) -> "Path":
    """A still of one video effect on the sample scene (cached), made with the same filters the export uses."""
    from pathlib import Path
    from . import tools
    if name not in EFFECTS:
        raise KeyError(name)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / "sample.png"
    if not src.exists():
        _sample(src)
    # (The rainbow cycles with time, so a still shows it part way round.)
    chain = "hue=h=140" if name == "hueCycle" else ",".join(effect_filters([{"type": name, "amount": 0.7}], 320, 180, 0))
    # Named by its filters too: change an effect and its card is made again.
    out = out_dir / f"{name}-{hashlib.md5(chain.encode()).hexdigest()[:8]}.jpg"
    if not out.exists():
        tmp = out.with_suffix(".tmp.jpg")
        r = tools.run([tools.ffmpeg(), "-v", "error", "-y", "-i", str(src), "-filter_complex",
                       f"[0:v]format=yuv420p,{chain},format=yuvj420p[o]", "-map", "[o]", "-frames:v", "1", "-q:v", "3", str(tmp)], timeout=30)
        if r.returncode != 0 or not tmp.exists():
            raise RuntimeError((r.stderr or b"").decode("utf-8", "replace")[-300:])
        tmp.replace(out)
    return out


def audio_filters(effects: list[dict] | None) -> list[str]:
    """FFmpeg audio filters for a clip's audio effects, in order (48 kHz stereo float in and out)."""
    out: list[str] = []
    for e in effects or []:
        name = e.get("type")
        a = max(0.0, min(1.0, float(e.get("amount", 0.5))))
        if name == "compressor":
            ratio, thr = 2 + 8 * a, -12 - 18 * a
            makeup = min(64.0, 10 ** ((-thr * (1 - 1 / ratio) * 0.5) / 20))
            out.append(f"acompressor=threshold={thr:.1f}dB:ratio={ratio:.2f}:attack=8:release=160:makeup={makeup:.3f}")
        elif name == "gate":
            out.append(f"agate=threshold={0.004 + 0.06 * a:.4f}:ratio={4 + 16 * a:.1f}:attack=4:release=140")
        elif name == "limiter":
            out.append(f"volume={2 + 8 * a:.1f}dB,alimiter=limit={10 ** ((-1 - 2 * a) / 20):.4f}:attack=5:release=60:level=0")
        elif name == "denoise":
            out.append(f"afftdn=nr={6 + 30 * a:.1f}:nf=-40")
        elif name == "echo":
            d = 180 + 520 * a
            out.append(f"aecho=0.9:0.9:{d:.0f}|{2 * d:.0f}|{3 * d:.0f}:{0.25 + 0.3 * a:.2f}|{0.12 + 0.2 * a:.2f}|{0.05 + 0.1 * a:.2f}")
        elif name == "reverb":
            taps = [31, 43, 59, 73, 97, 113, 137, 163, 191, 229]
            size = 0.6 + 1.6 * a
            ds = "|".join(f"{t * size:.0f}" for t in taps)
            dec = "|".join(f"{(0.42 + 0.3 * a) * (0.86 ** i):.3f}" for i in range(len(taps)))
            out.append(f"aecho=0.85:0.8:{ds}:{dec}")
        elif name == "lowCut":
            out.append(f"highpass=f={60 + 340 * a:.0f}:poles=2")
        elif name == "highCut":
            out.append(f"lowpass=f={14000 - 11500 * a:.0f}:poles=2")
        elif name == "bassBoost":
            out.append(f"bass=g={3 + 12 * a:.1f}:f=110:w=0.7")
        elif name == "telephone":
            out.append(f"highpass=f={250 + 350 * a:.0f}:poles=2,highpass=f={250 + 350 * a:.0f}:poles=2,"
                       f"lowpass=f={4200 - 1400 * a:.0f}:poles=2,lowpass=f={4200 - 1400 * a:.0f}:poles=2,volume=4dB")
    return out


def kind_of(t: dict | None) -> str:
    return TRANSITIONS.get((t or {}).get("kind") or "", TRANSITIONS["dissolve"])["kind"] if t else ""


def _hex(c: str, default: tuple) -> tuple:
    s = str(c or "").lstrip("#")
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except (ValueError, IndexError):
        return default


def effect_filters(effects: list[dict] | None, w: int, h: int, n: int) -> list[str]:
    """FFmpeg filters for a clip's effects, in order, at its size w×h (labels are unique per clip n)."""
    out: list[str] = []
    for i, e in enumerate(effects or []):
        name = e.get("type")
        a = max(0.0, min(1.0, float(e.get("amount", 0.5))))
        tag = f"fx{n}_{i}"
        if name == "blur":
            out.append(f"gblur=sigma={0.5 + a * h / 60:.2f}")
        elif name == "sharpen":
            out.append(f"unsharp=5:5:{0.5 + 2 * a:.2f}")
        elif name == "vignette":
            out.append(f"vignette=angle={0.25 + 0.6 * a:.3f}")
        elif name == "grain":
            out.append(f"noise=alls={int(8 + 50 * a)}:allf=t")
        elif name == "sepia":
            s = [[.393, .769, .189], [.349, .686, .168], [.272, .534, .131]]
            m = [[(1 - a) * (1 if r == c else 0) + a * s[r][c] for c in range(3)] for r in range(3)]
            # Blend the sepia matrix with "no change" by the amount; the zeros are the alpha columns.
            row = lambda r: [f"{m[r][0]:.3f}", f"{m[r][1]:.3f}", f"{m[r][2]:.3f}", "0"]
            out.append("colorchannelmixer=" + ":".join(row(0) + row(1) + row(2)[:3]))
        elif name == "invert":
            out.append("negate")
        elif name == "posterize":
            step = 256 // max(2, round(16 - 13 * a))
            v = f"floor(val/{step})*{step}+{step // 2}"
            out.append(f"format=rgb24,lutrgb=r='{v}':g='{v}':b='{v}'")
        elif name == "pixelate":
            b = int(4 + 36 * a)
            out.append(f"scale={max(2, w // b)}:{max(2, h // b)},scale={w}:{h}:flags=neighbor")
        elif name == "flipH":
            out.append("hflip")
        elif name == "flipV":
            out.append("vflip")
        elif name == "mirror":
            out.append(f"split=2[{tag}a][{tag}b];[{tag}b]crop=iw/2:ih:0:0,hflip[{tag}m];[{tag}a][{tag}m]overlay=W/2:0")
        elif name == "rgbSplit":
            p = int(2 + 18 * a)
            out.append(f"format=gbrp,rgbashift=rh=-{p}:bh={p}")
        elif name == "glow":
            # In RGB: a screen blend on YUV frames lifts the colour planes too and turns the picture magenta.
            out.append(f"format=gbrp,split=2[{tag}a][{tag}b];[{tag}b]gblur=sigma={h / 40:.1f}[{tag}g];[{tag}a][{tag}g]blend=all_mode=screen:all_opacity={0.25 + 0.55 * a:.2f}")
        elif name == "edges":
            out.append(f"edgedetect=mode=colormix:high={0.3 - 0.2 * a:.2f}:low={0.12 - 0.08 * a:.2f}")
        elif name == "emboss":
            k = "-2 -1 0 -1 1 1 0 1 2"
            out.append(f"format=gbrp,convolution='{k}:{k}:{k}:{k}'")
        elif name == "hueCycle":
            out.append(f"hue=h=t*{60 + 300 * a:.0f}")
        elif name == "vhs":
            out.append(f"noise=alls={int(6 + 20 * a)}:allf=t,format=gbrp,rgbashift=rh=-{int(2 + 5 * a)}:bh={int(2 + 5 * a)},"
                       f"eq=saturation={1.1 + 0.4 * a:.2f}:contrast=1.08,gblur=sigma={0.4 + 1.2 * a:.2f}")
        elif name == "shake":
            m = 0.03 * w * (0.25 + 0.75 * a)
            out.append(f"scale={2 * int(w * 1.07 / 2)}:{2 * int(h * 1.07 / 2)},"
                       f"crop=w={w}:h={h}:x='(iw-ow)/2+{m:.1f}*sin(t*37)*cos(t*13)':y='(ih-oh)/2+{m:.1f}*cos(t*29)*sin(t*17)'")
        elif name == "letterbox":
            b = 0.06 + 0.08 * a
            out.append(f"drawbox=x=0:y=0:w=iw:h=ih*{b:.3f}:color=black:t=fill,drawbox=x=0:y=ih-ih*{b:.3f}:w=iw:h=ih*{b:.3f}:color=black:t=fill")
        elif name == "duotone":
            cols = e.get("colors") or ["#1B1464", "#FF6B9D"]
            d, l = _hex(cols[0], (27, 20, 100)), _hex(cols[-1], (255, 107, 157))
            ch = lambda i: f"{d[i]}+({l[i] - d[i]})*val/255"
            out.append(f"format=gray,format=rgb24,lutrgb=r='{ch(0)}':g='{ch(1)}':b='{ch(2)}'")
    return out
