"""Speed ramps: a clip's speed changing over its footage (the Mac app's SpeedRamp, same fields and maths).

A clip's "ramp": {"inFrom", "inTo", "outFrom", "outTo", "startSpeed", "endSpeed"}, times in seconds of the clip's source
file. It plays at startSpeed up to inFrom, eases to the clip's own speed by inTo, holds it until outFrom, then eases to
endSpeed by outTo. Easing is smoothstep in log speed (100% to 400% feels as even as 400% to 100%). Because the marks are
in the footage, trimming or splitting a clip just shows a different part of the same curve.
"""
from __future__ import annotations

import math

MARKS = ("inFrom", "inTo", "outFrom", "outTo")


def _blend(a: float, b: float, u: float) -> float:
    e = u * u * (3 - 2 * u)
    return math.exp(math.log(a) + (math.log(b) - math.log(a)) * e)


def speed_at(r: dict, s: float, mid: float) -> float:
    if s < r["inTo"]:
        if s <= r["inFrom"]:
            return r["startSpeed"]
        return _blend(r["startSpeed"], mid, (s - r["inFrom"]) / max(1e-9, r["inTo"] - r["inFrom"]))
    if s > r["outFrom"]:
        if s >= r["outTo"]:
            return r["endSpeed"]
        return _blend(mid, r["endSpeed"], (s - r["outFrom"]) / max(1e-9, r["outTo"] - r["outFrom"]))
    return mid


def _piece(r: dict, a: float, b: float, mid: float) -> float:
    if b <= a:
        return 0.0
    va, vb, vm = speed_at(r, a, mid), speed_at(r, b, mid), speed_at(r, (a + b) / 2, mid)
    if abs(va - vb) < 1e-12 and abs(va - vm) < 1e-12:
        return (b - a) / va
    n = 24
    h = (b - a) / n
    total = 1 / va + 1 / vb + sum((2 if i % 2 == 0 else 4) / speed_at(r, a + i * h, mid) for i in range(1, n))
    return total * h / 3


def span(r: dict, s0: float, s1: float, mid: float) -> float:
    """Timeline seconds to play the footage from s0 to s1."""
    if s1 < s0:
        return -span(r, s1, s0, mid)
    total, a = 0.0, s0
    for m in sorted(r[k] for k in MARKS) + [s1]:
        if m <= a:
            continue
        b = min(m, s1)
        total += _piece(r, a, b, mid)
        a = b
        if a >= s1:
            break
    return total


def source(r: dict, s0: float, dt: float, mid: float) -> float:
    """The footage reached after playing dt timeline seconds from s0 (dt >= 0)."""
    if dt <= 1e-12:
        return s0
    left, a = dt, s0
    for m in sorted(r[k] for k in MARKS if r[k] > s0):
        t = span(r, a, m, mid)
        if t >= left:
            lo, hi = 0.0, 1.0
            for _ in range(40):
                x = (lo + hi) / 2
                if span(r, a, a + (m - a) * x, mid) < left:
                    lo = x
                else:
                    hi = x
            return a + (m - a) * (lo + hi) / 2
        left -= t
        a = m
    return a + left * speed_at(r, a + 1e-9, mid)


def drawn(s0: float, s1: float, points: tuple[float, float, float, float], start: float, end: float, mid: float) -> dict | None:
    """A ramp over footage s0..s1 with each point a fraction of the way across: `start` speed up to points[0], easing to
    the clip's speed by points[1], holding until points[2], then easing to `end` by points[3]. None if there's no ramp."""
    L = s1 - s0
    p1, p2, p3, p4 = points
    has_in, has_out = p2 - p1 > 0.001, p4 - p3 > 0.001
    if not (has_in or has_out) or L <= 0:
        return None
    at = lambda f: s0 + L * min(1.0, max(0.0, f))
    in_from, in_to = (at(p1), at(p2)) if has_in else (s0, s0)
    out_from, out_to = (max(in_to, at(p3)), max(in_to, at(p4))) if has_out else (s1, s1)
    return {"inFrom": round(in_from, 5), "inTo": round(in_to, 5), "outFrom": round(out_from, 5), "outTo": round(out_to, 5),
            "startSpeed": float(start if has_in else mid), "endSpeed": float(end if has_out else mid)}


# ---------------------------------------------------------------- On clips


def mid(c: dict) -> float:
    return float(c.get("speed") or 1)


def ramped(c: dict) -> bool:
    return bool(c.get("ramp")) and not c.get("freeze") and not c.get("reversed")


def source_at(c: dict, t: float) -> float:
    """Where in its file a clip is at timeline time t."""
    if ramped(c):
        return source(c["ramp"], c["sourceStart"], t - c["start"], mid(c))
    return c["sourceStart"] + (t - c["start"]) * mid(c)


def source_end(c: dict) -> float:
    return source_at(c, c["start"] + c["duration"])


def set_ramp(c: dict, start_speed: float, end_speed: float, ease_in: float = 0.3, ease_out: float = 0.3) -> None:
    """A ramp across the clip's footage as it is now (the footage it shows stays; its length on the timeline changes).
    start_speed/end_speed: speeds (1 = normal) at the clip's start and end; ease_in/ease_out: fraction of the clip each
    ease takes. Speeds equal to the clip's own speed (or eases of 0) leave that end flat."""
    s0, s1 = c["sourceStart"], source_end(c)
    m = mid(c)
    start_speed = max(0.1, min(16, start_speed))
    end_speed = max(0.1, min(16, end_speed))
    ei = ease_in if abs(start_speed - m) > 1e-3 else 0
    eo = ease_out if abs(end_speed - m) > 1e-3 else 0
    r = drawn(s0, s1, (0, ei, 1 - eo, 1), start_speed, end_speed, m)
    c["ramp"] = r
    c["duration"] = round(span(r, s0, s1, m) if r else (s1 - s0) / m, 4)


def clear_ramp(c: dict) -> None:
    if not c.get("ramp"):
        return
    s0, s1 = c["sourceStart"], source_end(c)
    c["ramp"] = None
    c["duration"] = round((s1 - s0) / mid(c), 4)


def set_speed(c: dict, speed: float) -> None:
    """A new middle speed, keeping the footage shown (and the ramp's marks)."""
    s0, s1 = c["sourceStart"], source_end(c)
    c["speed"] = speed
    c["duration"] = round(span(c["ramp"], s0, s1, speed) if ramped(c) else (s1 - s0) / speed, 4)


def knots(c: dict, a: float, b: float, n: int = 24) -> list[tuple[float, float]]:
    """(seconds from a on the timeline, seconds in the file) at n+1 points from a to b: the ramp as straight pieces."""
    return [((b - a) * i / n, source_at(c, a + (b - a) * i / n)) for i in range(n + 1)]


def piecewise(points: list[tuple[float, float]], var: str) -> str:
    """An FFmpeg expression of `var` through (x, y) points, straight between them and continuing beyond the ends."""
    pts = sorted(points)
    def seg(p, q):
        dx = q[0] - p[0]
        return f"({p[1]:.5f}+({q[1] - p[1]:.5f})*({var}-{p[0]:.5f})/{dx:.5f})" if dx > 1e-9 else f"{p[1]:.5f}"
    expr = seg(pts[-2], pts[-1])
    for p, q in reversed(list(zip(pts[:-2], pts[1:-1]))):
        expr = f"if(lt({var},{q[0]:.5f}),{seg(p, q)},{expr})"
    return expr
