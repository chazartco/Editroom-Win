"""Colour grades as 3D lookup tables (port of ColorGrade.swift).

The Mac app bakes a whole grade (look, then adjustments and wheels) into one 32-point cube so the
viewer and the export run the same single lookup per pixel. Same here: the browser viewer draws the
cube in WebGL and the export runs it through FFmpeg's lut3d, so what you see is what you export.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import math

import numpy as np

from .config import sub

DIM = 32
FOLDER = sub("luts")
USER = sub("user_luts")  # .cube files people load; a grade's look "lut:<name>" uses <name>.cube from here


def lut_path(look: str) -> str | None:
    if look and look.startswith("lut:"):
        f = USER / (look[4:] + ".cube")
        return str(f) if f.exists() else None
    return look if look and look.lower().endswith(".cube") else None


def user_luts() -> list[str]:
    return sorted("lut:" + f.stem for f in USER.glob("*.cube"))

LOOK_NAMES = ["Warm film", "Golden hour", "Film print", "Teal and orange", "Pastel", "Bleach bypass", "Mono", "Cool night"]


def _clamp(x):
    return np.clip(x, 0, 1)


def _luma(r, g, b):
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def recipe_apply(c, exposure=0.0, contrast=0.0, saturation=0.0, temperature=0.0, tint=0.0,
                 shadows=(0, 0, 0), midtones=(0, 0, 0), highlights=(0, 0, 0), lift=(0, 0, 0), fade=0.0):
    r, g, b = c
    gain = 2 ** exposure
    r, g, b = r * gain, g * gain, b * gain
    t, ti = temperature / 50 * 0.12, tint / 50 * 0.1
    r, b, g = r + t, b - t, g - ti
    l = np.clip(_luma(r, g, b), 0, 1)
    sh, mid = 1 - l, 4 * l * (1 - l)
    r = r + shadows[0] * sh + midtones[0] * mid + highlights[0] * l + lift[0]
    g = g + shadows[1] * sh + midtones[1] * mid + highlights[1] * l + lift[1]
    b = b + shadows[2] * sh + midtones[2] * mid + highlights[2] * l + lift[2]
    k = 1 + contrast / 50 * 0.6
    r, g, b = (r - 0.5) * k + 0.5, (g - 0.5) * k + 0.5, (b - 0.5) * k + 0.5
    if fade:
        r, g, b = r * (1 - fade) + fade, g * (1 - fade) + fade, b * (1 - fade) + fade
    l2 = _luma(r, g, b)
    s = 1 + saturation / 100
    return (l2 + (r - l2) * s, l2 + (g - l2) * s, l2 + (b - l2) * s)


# ---------------------------------------------------------------- LookMath


def _each(c, f):
    return tuple(f(x) for x in c)


def _contrast(c, k):
    def f(x):
        x = _clamp(x)
        s = x * x * (3 - 2 * x)
        return _clamp(x + k * (s - x) * 2)
    return _each(c, f)


def _fade(c, f):
    return _each(c, lambda x: f + (1 - f) * x)


def _saturate(c, s):
    l = _luma(*c)
    return _each(c, lambda x: _clamp(l + s * (x - l)))


def _add(c, t, w=1.0):
    return (_clamp(c[0] + t[0] * w), _clamp(c[1] + t[1] * w), _clamp(c[2] + t[2] * w))


def _split(c, shadows, highlights):
    l = _clamp(_luma(*c))
    return _add(_add(c, shadows, (1 - l) * (1 - l)), highlights, l * l)


def _to_hsv(c):
    r, g, b = c
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn
    safe = np.where(d > 1e-6, d, 1)
    h = np.where(mx == r, 60 * np.fmod((g - b) / safe, 6), np.where(mx == g, 60 * ((b - r) / safe + 2), 60 * ((r - g) / safe + 4)))
    h = np.where(d > 1e-6, h, 0)
    h = np.where(h < 0, h + 360, h)
    s = np.where(mx > 0, d / np.where(mx > 0, mx, 1), 0)
    return h, s, mx


def _from_hsv(h, s, v):
    c = v * s
    x = c * (1 - np.abs(np.fmod(h / 60, 2) - 1))
    m = v - c
    z = np.zeros_like(h)
    conds = [h < 60, h < 120, h < 180, h < 240, h < 300]
    r = np.select(conds, [c, x, z, z, x], c) + m
    g = np.select(conds, [x, c, c, x, z], z) + m
    b = np.select(conds, [z, z, x, c, c], x) + m
    return r, g, b


def _hue_band(c, center, width, shift, sat, value=1.0):
    h, s, v = _to_hsv(c)
    d = np.abs(h - center)
    d = np.where(d > 180, 360 - d, d)
    inside = d < width
    w = (0.5 + 0.5 * np.cos(d / width * math.pi)) * np.minimum(1, s * 2.5)
    h2 = np.fmod(h + shift * w + 360, 360)
    s2 = _clamp(s * (1 + (sat - 1) * w))
    v2 = _clamp(v * (1 + (value - 1) * w))
    r, g, b = _from_hsv(h2, s2, v2)
    return (np.where(inside, r, c[0]), np.where(inside, g, c[1]), np.where(inside, b, c[2]))


FILM_PRINT = [0.1260, 0.0872, 0.1130, 0.9273, 4.3723, 1.1754, -6.7912, 0.8993, -3.0058, 1.0943,
              -0.2338, -0.1982, -0.2908, -0.1016, -0.0275, -0.0710, 0.1846, 0.8248, 1.0324, 1.0304]


def film_print(c):
    p = FILM_PRINT
    c = _add(_each(c, _clamp), (p[0], p[1], p[2]))
    c = _each(c, lambda x: np.power(_clamp(x), p[3]))
    c = _hue_band(c, 28, 22, p[4], p[5])
    c = _hue_band(c, 110, 60, p[6], p[7])
    c = _hue_band(c, 210, 45, p[8], p[9])
    c = _split(c, (p[10], p[11], p[12]), (p[13], p[14], p[15]))
    c = _contrast(c, p[16])
    c = _saturate(c, p[17])
    c = _hue_band(c, 356, 20, 0, p[18], p[19])
    return _fade(c, 0.035)


def golden_hour(c):
    c = _split(c, (-0.012, 0, 0.03), (0.085, 0.04, -0.06))
    c = _contrast(c, 0.08)
    return _saturate(c, 1.08)


def bleach_bypass(c):
    c = _saturate(_each(c, _clamp), 0.42)
    c = _contrast(c, 0.42)
    return _add(c, (-0.01, 0, 0.008))


def pastel(c):
    c = _each(c, lambda x: np.power(_clamp(x), 0.8))
    c = _contrast(c, -0.36)
    c = _fade(c, 0.14)
    c = _split(c, (0.03, 0, 0.05), (0.01, 0, 0.012))
    return _saturate(c, 0.8)


LOOKS = {
    "Warm film": lambda c: recipe_apply(c, contrast=8, saturation=-8, temperature=18, lift=(0.02, 0, -0.02), fade=0.03),
    "Golden hour": golden_hour,
    "Film print": film_print,
    "Teal and orange": lambda c: recipe_apply(c, contrast=12, saturation=10, shadows=(-0.05, 0.01, 0.05), highlights=(0.06, 0.01, -0.05)),
    "Pastel": pastel,
    "Bleach bypass": bleach_bypass,
    "Mono": lambda c: recipe_apply(c, contrast=14, saturation=-100),
    "Cool night": lambda c: recipe_apply(c, exposure=-0.25, contrast=6, saturation=-15, temperature=-22),
    # Retired in the Mac app but still read.
    "Faded": lambda c: recipe_apply(c, contrast=-18, saturation=-20, fade=0.07),
}


def wheel_offset(p: dict | None):
    if not p:
        return (0.0, 0.0, 0.0)
    x, y = float(p.get("x", 0)), float(p.get("y", 0))
    m = min(1.0, math.hypot(x, y)) * 0.22
    if m <= 0:
        return (0.0, 0.0, 0.0)
    a = math.atan2(y, x)
    third = 2 * math.pi / 3
    return (math.cos(a) * m, math.cos(a - third) * m, math.cos(a + third) * m)


def is_neutral(grade: dict | None) -> bool:
    if not grade:
        return True
    if grade.get("look"):
        return False
    keys = ["exposure", "contrast", "saturation", "temperature", "tint"]
    if any(abs(float(grade.get(k, 0) or 0)) > 1e-9 for k in keys):
        return False
    return all(wheel_offset(grade.get(w)) == (0.0, 0.0, 0.0) for w in ("shadows", "midtones", "highlights"))


def read_cube(path: str) -> tuple[int, np.ndarray] | None:
    size, vals = 0, []
    try:
        for raw in open(path, encoding="utf-8", errors="replace"):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if parts[0] == "LUT_3D_SIZE":
                size = int(parts[1])
            elif len(parts) == 3:
                try:
                    vals.append([float(p) for p in parts])
                except ValueError:
                    pass
    except OSError:
        return None
    if size < 2 or len(vals) != size ** 3:
        return None
    # File order: red fastest → array[b, g, r]
    return size, np.array(vals, np.float32).reshape(size, size, size, 3)


def _sample_cube(size: int, cube: np.ndarray, c):
    """Trilinear lookup into a .cube LUT."""
    n = size - 1

    def split(v):
        p = np.clip(v, 0, 1) * n
        i = np.minimum(size - 2, p.astype(int))
        return i, i + 1, p - i
    r0, r1, fr = split(c[0])
    g0, g1, fg = split(c[1])
    b0, b1, fb = split(c[2])
    out = []
    for ch in range(3):
        at = lambda r, g, b: cube[b, g, r, ch]
        c00 = at(r0, g0, b0) * (1 - fr) + at(r1, g0, b0) * fr
        c10 = at(r0, g1, b0) * (1 - fr) + at(r1, g1, b0) * fr
        c01 = at(r0, g0, b1) * (1 - fr) + at(r1, g0, b1) * fr
        c11 = at(r0, g1, b1) * (1 - fr) + at(r1, g1, b1) * fr
        out.append((c00 * (1 - fg) + c10 * fg) * (1 - fb) + (c01 * (1 - fg) + c11 * fg) * fb)
    return tuple(out)


def bake(grade: dict) -> np.ndarray:
    """The grade as a DIM³ RGB cube, array[b, g, r, ch] (red fastest, as .cube files)."""
    lin = np.linspace(0, 1, DIM)
    b, g, r = np.meshgrid(lin, lin, lin, indexing="ij")
    c = (r, g, b)
    look = grade.get("look")
    mix = min(1.0, max(0.0, float(grade.get("lookIntensity", 1.0))))
    if look and mix > 0:
        if look in LOOKS:
            looked = LOOKS[look](c)
        else:
            path = lut_path(look)
            cube = read_cube(path) if path else None
            looked = _sample_cube(cube[0], cube[1], c) if cube else c
        c = tuple(c[i] + (looked[i] - c[i]) * mix for i in range(3))
    c = recipe_apply(c, exposure=float(grade.get("exposure", 0)), contrast=float(grade.get("contrast", 0)),
                     saturation=float(grade.get("saturation", 0)), temperature=float(grade.get("temperature", 0)),
                     tint=float(grade.get("tint", 0)), shadows=wheel_offset(grade.get("shadows")),
                     midtones=wheel_offset(grade.get("midtones")), highlights=wheel_offset(grade.get("highlights")))
    return np.stack([np.clip(x, 0, 1) for x in c], axis=-1).astype(np.float32)


def key(grade: dict) -> str:
    keep = {k: grade.get(k) for k in ["look", "lookIntensity", "exposure", "contrast", "saturation", "temperature", "tint",
                                      "shadows", "midtones", "highlights"]}
    path = lut_path(grade.get("look") or "")
    if path:  # a LUT file replaced under the same name makes a new cube
        try:
            keep["lutFile"] = Path(path).stat().st_mtime
        except OSError:
            pass
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:16]


def cube_file(grade: dict) -> str:
    """The grade written as a .cube file (cached), for FFmpeg's lut3d."""
    f = FOLDER / f"{key(grade)}.cube"
    if not f.exists():
        data = bake(grade).reshape(-1, 3)
        lines = ["TITLE \"Editroom grade\"", f"LUT_3D_SIZE {DIM}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
        lines += [f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}" for v in data]
        tmp = f.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", "ascii")
        tmp.replace(f)
    return str(f)


def cube_png(grade: dict) -> bytes:
    """The grade as a PNG strip for WebGL: DIM tiles side by side (one per blue slice), each DIM×DIM (r across, g down)."""
    import cv2

    cube = bake(grade)  # [b, g, r, ch]
    strip = np.concatenate([cube[bi] for bi in range(DIM)], axis=1)  # (g, b*r, ch)
    img = (np.clip(strip, 0, 1) * 255 + 0.5).astype(np.uint8)
    ok, png = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    return png.tobytes()
