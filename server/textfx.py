"""Styled text: fonts, effects and animations, drawn once here (Pillow) and used everywhere text appears:
the viewer (as a picture from /api/textfx), the export (as an overlay) and thumbnails. So it looks the same in all three.

A text clip's "text" dict (older fields kept):
  string, size (points for a 1080-tall frame), x, y (centre, 0..1), color {r,g,b,a}, fontName, bold
  fx: {                                     effects; any left out come from the preset
    "preset": "clickbait" | "bold" | …       see PRESETS
    "font": "Anton",                        see FONTS (fontName works too)
    "color": "#FFE600",                     fill (overrides color)
    "gradient": ["#FFE259", "#FFA751"],     top-to-bottom fill instead of one colour
    "stroke": {"width": 8, "color": "#000"},        outline, in points
    "shadow": {"x": 0, "y": 8, "blur": 6, "color": "#000000B0"},
    "glow": {"radius": 18, "color": "#00E5FF"},
    "box": {"color": "#E62117", "padding": 18, "radius": 12},   a block behind each line
    "highlight": {"words": ["crazy"], "color": "#FFE600"},       those words in another colour
    "uppercase": true, "rotate": -3 (degrees), "wrap": 0.9 (max width, fraction of the frame), "spacing": 1.05
  }
  animation: "none" | "pop" | "slide_up" | "slide_down" | "slide_left" | "slide_right" | "zoom"
"""
from __future__ import annotations

import functools
import hashlib
import json
import math
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONT_DIRS = [HERE.parent / "fonts", Path("/app/fonts"), Path("/usr/share/fonts/truetype/dejavu")]

# name -> (file, weight for variable fonts or None)
FONTS = {
    "Montserrat": ("Montserrat-Variable.ttf", 700),
    "Montserrat Black": ("Montserrat-Variable.ttf", 900),
    "Inter": ("Inter-Variable.ttf", 700),
    "Inter Black": ("Inter-Variable.ttf", 900),
    "Poppins": ("Poppins-Bold.ttf", None),
    "Poppins Black": ("Poppins-Black.ttf", None),
    "Anton": ("Anton-Regular.ttf", None),
    "Bebas Neue": ("BebasNeue-Regular.ttf", None),
    "Oswald": ("Oswald-Variable.ttf", 700),
    "Archivo Black": ("ArchivoBlack-Regular.ttf", None),
    "Bangers": ("Bangers-Regular.ttf", None),
    "Luckiest Guy": ("LuckiestGuy-Regular.ttf", None),
    "Titan One": ("TitanOne-Regular.ttf", None),
    "Bowlby One": ("BowlbyOneSC-Regular.ttf", None),
    "Russo One": ("RussoOne-Regular.ttf", None),
    "Black Ops One": ("BlackOpsOne-Regular.ttf", None),
    "Rubik Mono One": ("RubikMonoOne-Regular.ttf", None),
    "Permanent Marker": ("PermanentMarker-Regular.ttf", None),
    "Caveat Brush": ("CaveatBrush-Regular.ttf", None),
    "Lobster": ("Lobster-Regular.ttf", None),
    "Pacifico": ("Pacifico-Regular.ttf", None),
    "DejaVu Sans": ("DejaVuSans-Bold.ttf", None),
}

PRESETS = {
    "plain": {"font": "Montserrat", "color": "#FFFFFF", "shadow": {"x": 0, "y": 3, "blur": 4, "color": "#00000080"}},
    "bold": {"font": "Montserrat Black", "color": "#FFFFFF", "stroke": {"width": 6, "color": "#000000"},
             "shadow": {"x": 0, "y": 6, "blur": 8, "color": "#000000A0"}},
    "clickbait": {"font": "Anton", "color": "#FFE600", "uppercase": True, "stroke": {"width": 10, "color": "#000000"},
                  "shadow": {"x": 0, "y": 10, "blur": 0, "color": "#000000"}, "highlight": {"words": [], "color": "#FFFFFF"},
                  "rotate": -3},
    "youtube": {"font": "Montserrat Black", "color": "#FFFFFF", "uppercase": True,
                "box": {"color": "#E62117", "padding": 18, "radius": 12}, "shadow": {"x": 0, "y": 6, "blur": 10, "color": "#00000099"}},
    "neon": {"font": "Montserrat Black", "color": "#FFFFFF", "stroke": {"width": 2, "color": "#7DF9FF"},
             "glow": {"radius": 22, "color": "#00E5FF"}},
    "comic": {"font": "Bangers", "color": "#FFD400", "stroke": {"width": 8, "color": "#000000"},
              "shadow": {"x": 8, "y": 8, "blur": 0, "color": "#000000"}, "rotate": -4},
    "gradient": {"font": "Luckiest Guy", "gradient": ["#FFF35C", "#FF8A00"], "stroke": {"width": 8, "color": "#2B1300"},
                 "shadow": {"x": 0, "y": 8, "blur": 4, "color": "#000000B0"}},
    "marker": {"font": "Permanent Marker", "color": "#FFFFFF", "shadow": {"x": 0, "y": 4, "blur": 6, "color": "#000000A0"}},
    "minimal": {"font": "Inter", "color": "#FFFFFF", "shadow": {"x": 0, "y": 2, "blur": 3, "color": "#00000066"}},
    "boxed": {"font": "Inter Black", "color": "#111111", "box": {"color": "#FFFFFF", "padding": 14, "radius": 10}},
    "captions": {"font": "Montserrat Black", "color": "#FFFFFF", "stroke": {"width": 7, "color": "#000000"},
                 "shadow": {"x": 0, "y": 4, "blur": 6, "color": "#00000099"}, "wrap": 0.86},
    "karaoke": {"font": "Montserrat Black", "color": "#FFFFFF", "uppercase": True, "stroke": {"width": 8, "color": "#000000"},
                "shadow": {"x": 0, "y": 5, "blur": 4, "color": "#000000A0"}, "highlight": {"words": [], "color": "#FFE600"},
                "wrap": 0.86},
}
ANIMATIONS = ["none", "pop", "slide_up", "slide_down", "slide_left", "slide_right", "zoom"]

NAMED = {"white": "#FFFFFF", "black": "#000000", "yellow": "#FFE600", "red": "#E62117", "green": "#2BD96B", "blue": "#2D7FF9",
         "cyan": "#00E5FF", "pink": "#FF4FD8", "orange": "#FF8A00", "purple": "#8B5CF6", "gold": "#FFC400"}


def rgba(c, default=(255, 255, 255, 255)) -> tuple[int, int, int, int]:
    """'#RRGGBB', '#RRGGBBAA', a colour name, or {r,g,b,a} in 0..1."""
    if c is None:
        return default
    if isinstance(c, dict):
        to = lambda v: max(0, min(255, int(round(float(v) * 255))))
        return to(c.get("r", 1)), to(c.get("g", 1)), to(c.get("b", 1)), to(c.get("a", 1))
    s = NAMED.get(str(c).lower(), str(c)).lstrip("#")
    if len(s) in (6, 8):
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16) if len(s) == 8 else 255
    return default


def to_dict(c) -> dict:
    r, g, b, a = rgba(c)
    return {"r": round(r / 255, 4), "g": round(g / 255, 4), "b": round(b / 255, 4), "a": round(a / 255, 4)}


def resolve(text: dict) -> dict:
    """The effects in force: the preset, then anything set on the clip."""
    fx = dict(text.get("fx") or {})
    base = json.loads(json.dumps(PRESETS.get(fx.get("preset") or "plain", PRESETS["plain"])))
    out = {**base, **{k: v for k, v in fx.items() if k != "preset"}}
    if not fx:
        # Text from before effects: its own font (if it's one of ours) and colour.
        if text.get("fontName") in FONTS:
            out["font"] = text["fontName"]
        if text.get("color"):
            out["color"] = text["color"]
    if "color" in fx:
        out.pop("gradient", None)  # a colour picked on the clip beats the preset's gradient
    out.setdefault("font", "Montserrat")
    return out


@functools.lru_cache(maxsize=256)
def font(name: str, px: int) -> ImageFont.FreeTypeFont:
    file, weight = FONTS.get(name, FONTS["Montserrat"])
    for d in FONT_DIRS:
        f = d / file
        if f.exists():
            ft = ImageFont.truetype(str(f), px)
            if weight:
                try:
                    axes = ft.get_variation_axes()
                    names = [(a.get("name") or b"") for a in axes]
                    names = [(n.decode(errors="ignore") if isinstance(n, bytes) else str(n)).lower() for n in names]
                    ft.set_variation_by_axes([max(a["minimum"], min(a["maximum"], weight)) if ("weight" in n or "wght" in n)
                                              else a.get("default", a["minimum"]) for a, n in zip(axes, names)])
                except Exception:
                    pass
            return ft
    for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"]:
        if Path(f).exists():
            return ImageFont.truetype(f, px)
    return ImageFont.load_default(px)


def _words(s: str) -> list[str]:
    return s.split()


def _key(w: str) -> str:
    return re.sub(r"[^\w']", "", w.lower())


def _wrap(text: str, ft, max_w: float) -> list[list[str]]:
    lines: list[list[str]] = []
    for para in text.split("\n"):
        cur: list[str] = []
        for w in _words(para):
            trial = " ".join(cur + [w])
            if cur and ft.getlength(trial) > max_w:
                lines.append(cur)
                cur = [w]
            else:
                cur.append(w)
        lines.append(cur)
    return lines


def render(text: dict, W: int, H: int, k: float) -> tuple[Image.Image, int, int]:
    """The text as a transparent picture, and where its top-left goes in a W×H frame. k: pixels per point (H/1080 usually)."""
    fx = resolve(text)
    s = (text.get("string") or "").strip("\n") or " "
    if fx.get("uppercase"):
        s = s.upper()
    px = max(4, int(round(float(text.get("size") or 110) * k)))
    ft = font(fx["font"], px)
    P = lambda v: float(v or 0) * k  # points -> pixels
    lines = _wrap(s, ft, float(fx.get("wrap", 0.9)) * W)
    asc, desc = ft.getmetrics()
    lh = int((asc + desc) * float(fx.get("spacing", 1.0)))
    space = ft.getlength(" ")
    widths = [ft.getlength(" ".join(l)) for l in lines]
    tw, th = int(max(widths or [1])) + 1, lh * len(lines)
    stroke = fx.get("stroke") or {}
    sw = int(round(P(stroke.get("width"))))
    sh = fx.get("shadow") or {}
    gl = fx.get("glow") or {}
    bx = fx.get("box") or {}
    pad = int(P(bx.get("padding", 14))) if bx else 0
    margin = sw + pad + int(abs(P(sh.get("x"))) + abs(P(sh.get("y"))) + 3 * P(sh.get("blur"))) + int(3 * P(gl.get("radius"))) + 4
    cw, ch = tw + 2 * margin, th + 2 * margin
    hi = fx.get("highlight") or {}
    hi_words = {_key(w) for w in hi.get("words") or []}
    hi_col = rgba(hi.get("color"), (255, 230, 0, 255))

    def draw_text(img: Image.Image, fill, stroke_w=0, stroke_fill=None, per_word=False):
        d = ImageDraw.Draw(img)
        for i, line in enumerate(lines):
            x = margin + (tw - widths[i]) / 2
            y = margin + i * lh
            if not per_word:
                d.text((x, y), " ".join(line), font=ft, fill=fill, stroke_width=stroke_w, stroke_fill=stroke_fill)
                continue
            for w in line:
                d.text((x, y), w, font=ft, fill=hi_col if _key(w) in hi_words else fill, stroke_width=stroke_w, stroke_fill=stroke_fill)
                x += ft.getlength(w) + space

    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    # A block behind each line.
    if bx:
        d = ImageDraw.Draw(out)
        for i, line in enumerate(lines):
            if not line:
                continue
            x0 = margin + (tw - widths[i]) / 2 - pad
            y0 = margin + i * lh - pad * 0.6
            d.rounded_rectangle([x0, y0, x0 + widths[i] + 2 * pad, y0 + lh + pad * 1.2], radius=int(P(bx.get("radius", 10))),
                                fill=rgba(bx.get("color"), (230, 33, 23, 255)))
    # The letters' shape (with outline), for glow and shadow.
    mask = Image.new("L", (cw, ch), 0)
    draw_text(mask, 255, sw, 255)
    if gl:
        r = max(1.0, P(gl.get("radius", 18)))
        col = rgba(gl.get("color"), (0, 229, 255, 255))
        halo = mask.filter(ImageFilter.GaussianBlur(r))
        layer = Image.new("RGBA", (cw, ch), col[:3] + (0,))
        layer.putalpha(halo.point(lambda v: min(255, int(v * 1.6 * col[3] / 255))))
        out = Image.alpha_composite(out, layer)
        out = Image.alpha_composite(out, layer)
    if sh:
        col = rgba(sh.get("color"), (0, 0, 0, 160))
        m = Image.new("L", (cw, ch), 0)
        m.paste(mask, (int(round(P(sh.get("x")))), int(round(P(sh.get("y"))))))
        if P(sh.get("blur")) > 0.5:
            m = m.filter(ImageFilter.GaussianBlur(P(sh.get("blur"))))
        layer = Image.new("RGBA", (cw, ch), col[:3] + (0,))
        layer.putalpha(m.point(lambda v: v * col[3] // 255))
        out = Image.alpha_composite(out, layer)
    if sw > 0:
        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        draw_text(layer, rgba(stroke.get("color"), (0, 0, 0, 255)), sw, rgba(stroke.get("color"), (0, 0, 0, 255)))
        out = Image.alpha_composite(out, layer)
    # The fill: one colour (highlighted words in theirs) or a gradient.
    if fx.get("gradient"):
        g0, g1 = rgba(fx["gradient"][0]), rgba(fx["gradient"][-1])
        grad = Image.new("RGBA", (1, ch))
        for yy in range(ch):
            t_ = min(1, max(0, (yy - margin) / max(1, th)))
            grad.putpixel((0, yy), tuple(int(g0[j] + (g1[j] - g0[j]) * t_) for j in range(4)))
        grad = grad.resize((cw, ch))
        fm = Image.new("L", (cw, ch), 0)
        draw_text(fm, 255)
        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        layer.paste(grad, (0, 0), fm)
        if hi_words:
            hl = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            draw_text(hl, (0, 0, 0, 0), per_word=True)
            layer = Image.alpha_composite(layer, hl)
        out = Image.alpha_composite(out, layer)
    else:
        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        draw_text(layer, rgba(fx.get("color")), per_word=bool(hi_words))
        out = Image.alpha_composite(out, layer)
    rot = float(fx.get("rotate") or 0)
    if abs(rot) > 0.05:
        out = out.rotate(rot, resample=Image.BICUBIC, expand=True)
    bbox = out.getbbox()
    cx, cy = out.width / 2, out.height / 2
    if bbox:  # trim empty edges but keep the text's centre where it was
        out = out.crop(bbox)
        cx, cy = cx - bbox[0], cy - bbox[1]
    left = int(round(float(text.get("x", 0.5)) * W - cx))
    top = int(round(float(text.get("y", 0.5)) * H - cy))
    return out, left, top


CACHE = Path(tempfile.gettempdir()) / "editroom-textfx"


def png(text: dict, W: int, H: int, k: float) -> tuple[str, int, int, int, int]:
    """render() saved as a PNG (cached by its settings): (path, left, top, width, height)."""
    key = hashlib.sha1(json.dumps([text, W, H, round(k, 5)], sort_keys=True, default=str).encode()).hexdigest()[:20]
    CACHE.mkdir(parents=True, exist_ok=True)
    f, meta = CACHE / f"{key}.png", CACHE / f"{key}.json"
    if f.exists() and meta.exists():
        m = json.loads(meta.read_text())
        return str(f), m["left"], m["top"], m["w"], m["h"]
    img, left, top = render(text, W, H, k)
    img.save(f)
    meta.write_text(json.dumps({"left": left, "top": top, "w": img.width, "h": img.height}))
    return str(f), left, top, img.width, img.height


# ---------------------------------------------------------------- Animations, as FFmpeg expressions of a time in the clip


def _ease(t: str, d: float) -> str:
    """1-(1-k)^3 with k = clip(t/d): fast in, gentle stop."""
    return f"(1-pow(1-clip(({t})/{d},0,1),3))"


def anim_scale(name: str | None, t: str, clip_dur: float) -> str | None:
    if name == "pop":
        # Grows from 40 % with a soft overshoot (ease-out-back, about 6 % over) and settles, all in one smooth curve.
        q = f"(clip(({t})/0.45,0,1)-1)"
        return f"(0.4+0.6*(1+2.70158*pow({q},3)+1.70158*pow({q},2)))"
    if name == "zoom":
        return f"(1+0.1*clip(({t})/{max(0.1, clip_dur):.4f},0,1))"
    return None


def anim_offset(name: str | None, t: str, W: float, H: float) -> tuple[str, str]:
    """(dx, dy) in pixels."""
    e = _ease(t, 0.4)
    if name == "slide_up":
        return "0", f"(1-{e})*{0.08 * H:.2f}"
    if name == "slide_down":
        return "0", f"(-1)*(1-{e})*{0.08 * H:.2f}"  # (FFmpeg can't read a minus straight before a bracket)
    if name == "slide_left":
        return f"(1-{e})*{0.12 * W:.2f}", "0"
    if name == "slide_right":
        return f"(-1)*(1-{e})*{0.12 * W:.2f}", "0"
    return "0", "0"


def catalogue() -> dict:
    """What the UI and Claude can choose from."""
    return {"fonts": list(FONTS), "presets": {k: v for k, v in PRESETS.items()}, "animations": ANIMATIONS}
