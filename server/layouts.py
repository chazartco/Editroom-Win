"""Volume curves, moving frames (zoom/pan over a clip), crops and split screens, as plain edits on the project.

Shared by Claude's tools (mcp_server.py), Local Magic (planner.py) and the export, so it imports nothing from
the server: just dicts in, dicts out.

The project model this adds (all optional, so older projects load unchanged):
  audio clip  "volume":    [{"t": seconds from the clip's start, "db": change in dB}, ...] joined by straight lines,
                           held flat before the first point and after the last. On top of gainDB, the track and fades.
  clip        "transform": {"scale", "x", "y",                       as before (1 = fitted, x/y = fraction of frame from centre)
                            "crop": {"l", "t", "r", "b"},            fraction of the source cut off each side
                            "to": {"scale", "x", "y"}}               where the frame ends up at the clip's end (zoom/pan)
"""
from __future__ import annotations

import json
import uuid

from . import ramps

# ---------------------------------------------------------------- Volume curves


def clean_points(points: list[dict]) -> list[dict]:
    out = []
    for p in points or []:
        t, db = float(p["t"]), max(-60.0, min(24.0, float(p["db"])))
        out.append({"t": round(t, 4), "db": round(db, 2)})
    out.sort(key=lambda p: p["t"])
    # Two points at the same time make a step: keep both (the second wins from then on).
    return out


def volume_db(points: list[dict] | None, t: float) -> float:
    """The curve's dB at t seconds from the clip's start."""
    if not points:
        return 0.0
    if t <= points[0]["t"]:
        return points[0]["db"]
    for a, b in zip(points, points[1:]):
        if t < b["t"]:
            span = b["t"] - a["t"]
            return a["db"] if span <= 1e-9 else a["db"] + (b["db"] - a["db"]) * (t - a["t"]) / span
    return points[-1]["db"]


def volume_expr(points: list[dict]) -> str:
    """The curve as an FFmpeg expression in dB of t (seconds from the clip's start)."""
    pts = clean_points(points)
    expr = f"{pts[-1]['db']:.3f}"
    for a, b in reversed(list(zip(pts, pts[1:]))):
        span = b["t"] - a["t"]
        seg = f"{a['db']:.3f}" if span <= 1e-9 else f"({a['db']:.3f}+({b['db'] - a['db']:.3f})*(t-{a['t']:.4f})/{span:.4f})"
        expr = f"if(lt(t,{b['t']:.4f}),{seg},{expr})"
    return f"if(lt(t,{pts[0]['t']:.4f}),{pts[0]['db']:.3f},{expr})"


def shift_volume(c: dict, d: float) -> None:
    """After the clip's start moves d seconds later in its source (a head trim or the tail of a split), its curve stays put."""
    if c.get("volume"):
        c["volume"] = [{"t": round(p["t"] - d, 4), "db": p["db"]} for p in c["volume"]]


def trim_volume(c: dict) -> None:
    """Drops points well outside the clip, keeping one either side so the line into it is unchanged."""
    pts = c.get("volume")
    if not pts:
        return
    inside = [i for i, p in enumerate(pts) if 0 <= p["t"] <= c["duration"]]
    lo = max(0, (inside[0] if inside else next((i for i, p in enumerate(pts) if p["t"] > c["duration"]), len(pts))) - 1)
    hi = min(len(pts), (inside[-1] if inside else lo) + 2)
    c["volume"] = pts[lo:hi] or None


def duck_points(spans: list[tuple[float, float]], length: float, depth: float = -12.0, ramp: float = 0.35,
                merge: float = 0.8) -> list[dict]:
    """A curve that dips to `depth` dB during each span (seconds from the clip's start), easing down and up over `ramp`."""
    spans = sorted((max(0.0, a), min(length, b)) for a, b in spans if b > 0 and a < length and b - a > 0.15)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a - merged[-1][1] < merge + 2 * ramp:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    if not merged:
        return []
    pts = [{"t": 0.0, "db": 0.0}]
    for a, b in merged:
        down, up = max(0.0, a - ramp), min(length, b + ramp)
        if down > pts[-1]["t"]:
            pts.append({"t": round(down, 3), "db": 0.0})
        pts.append({"t": round(max(down, a), 3), "db": depth})
        pts.append({"t": round(b, 3), "db": depth})
        pts.append({"t": round(up, 3), "db": 0.0})
    return clean_points(pts)


# ---------------------------------------------------------------- Frames

# Cells as (centre x, centre y, width, height), fractions of the frame. The first cell is the main one.
LAYOUTS = {
    "grid": [(.25, .25, .5, .5), (.75, .25, .5, .5), (.25, .75, .5, .5), (.75, .75, .5, .5)],
    "side_by_side": [(.25, .5, .5, 1), (.75, .5, .5, 1)],
    "stacked": [(.5, .25, 1, .5), (.5, .75, 1, .5)],
    "three_across": [(1 / 6, .5, 1 / 3, 1), (.5, .5, 1 / 3, 1), (5 / 6, .5, 1 / 3, 1)],
    "three_stacked": [(.5, 1 / 6, 1, 1 / 3), (.5, .5, 1, 1 / 3), (.5, 5 / 6, 1, 1 / 3)],
    "pip": [(.5, .5, 1, 1), (.77, .77, .36, .36)],
    # Four insets in the corners, over a full-frame main (use with main="background").
    "corners": [(.19, .19, .3, .3), (.81, .19, .3, .3), (.19, .81, .3, .3), (.81, .81, .3, .3)],
}
ALIASES = {"2x2": "grid", "four": "grid", "quad": "grid", "1x2": "side_by_side", "2x1": "stacked", "split": "side_by_side",
           "1x3": "three_across", "3x1": "three_stacked", "picture_in_picture": "pip"}


def layout_cells(layout: str, gap: float = 0.0, cells: list[dict] | None = None) -> list[tuple[float, float, float, float]]:
    """The layout's cells, or custom ones: [{"x", "y", "w", "h"}] as the cell's centre and size, fractions of the frame."""
    if cells:
        return [(float(c["x"]), float(c["y"]), max(0.02, float(c["w"])), max(0.02, float(c["h"]))) for c in cells]
    name = ALIASES.get(layout, layout)
    if name not in LAYOUTS:
        raise ValueError(f"No layout {layout}. Use one of: {', '.join(LAYOUTS)}")
    cells = LAYOUTS[name]
    if gap <= 0 or name == "pip":
        return list(cells)
    return [(cx, cy, max(0.05, w - gap), max(0.05, h - gap)) for cx, cy, w, h in cells]


def cell_transform(asset: dict | None, W: float, H: float, cell: tuple[float, float, float, float]) -> dict:
    """A transform that fills the cell with the source: cropped to the cell's shape, then sized and placed."""
    cx, cy, cw, ch = cell
    aw, ah = (asset or {}).get("width") or W, (asset or {}).get("height") or H
    src, box = aw / ah, (cw * W) / (ch * H)
    crop = {"l": 0.0, "t": 0.0, "r": 0.0, "b": 0.0}
    if src > box:
        cut = (1 - box / src) / 2
        crop["l"] = crop["r"] = round(cut, 4)
    elif src < box:
        cut = (1 - src / box) / 2
        crop["t"] = crop["b"] = round(cut, 4)
    fitted_w = min(W, H * box)  # the cropped source, fitted in the frame
    t = {"scale": round(cw * W / fitted_w, 4), "x": round(cx - .5, 4), "y": round(cy - .5, 4)}
    if any(v > 1e-4 for v in crop.values()):
        t["crop"] = crop
    return t


def cropped_size(asset: dict | None, tr: dict | None, W: float, H: float) -> tuple[float, float]:
    """The source's size after its crop (the frame's when unknown)."""
    aw, ah = ((asset or {}).get("width") or W), ((asset or {}).get("height") or H)
    cr = (tr or {}).get("crop") or {}
    return aw * max(0.02, 1 - cr.get("l", 0) - cr.get("r", 0)), ah * max(0.02, 1 - cr.get("t", 0) - cr.get("b", 0))


def frame_at(tr: dict | None, k: float) -> tuple[float, float, float]:
    """(scale, x, y) at k (0 at the clip's start, 1 at its end)."""
    tr = tr or {}
    s, x, y = float(tr.get("scale", 1)), float(tr.get("x", 0)), float(tr.get("y", 0))
    to = tr.get("to")
    if not to:
        return s, x, y
    k = min(1.0, max(0.0, k))
    return (s + (float(to.get("scale", s)) - s) * k, x + (float(to.get("x", x)) - x) * k, y + (float(to.get("y", y)) - y) * k)


def retime_move(c: dict, old_start: float, old_duration: float) -> None:
    """After a cut or trim, a moving frame carries on where it was: the clip now starts and ends at the frames the move
    reached at its new start and end (instead of replaying the whole move in each piece)."""
    tr = c.get("transform")
    if not tr or not tr.get("to") or old_duration <= 1e-6:
        return
    k0 = (c["start"] - old_start) / old_duration
    k1 = (c["start"] + c["duration"] - old_start) / old_duration
    s0, x0, y0 = frame_at(tr, k0)
    s1, x1, y1 = frame_at(tr, k1)
    tr["scale"], tr["x"], tr["y"] = round(s0, 4), round(x0, 4), round(y0, 4)
    tr["to"] = {"scale": round(s1, 4), "x": round(x1, 4), "y": round(y1, 4)}


def set_duration(c: dict, duration: float) -> None:
    """Shortens (or lengthens) a clip from its end, keeping a move continuous."""
    s, d = c["start"], c["duration"]
    c["duration"] = duration
    retime_move(c, s, d)


def zoom(tr: dict | None, by: float, x: float | None = None, y: float | None = None) -> dict:
    """A move from the frame as it is to `by` times closer (optionally drifting to x, y) over the clip."""
    t = json.loads(json.dumps(tr)) if tr else {"scale": 1, "x": 0, "y": 0}
    t["to"] = {"scale": round(float(t.get("scale", 1)) * by, 4), "x": t.get("x", 0) if x is None else x,
               "y": t.get("y", 0) if y is None else y}
    return t


# ---------------------------------------------------------------- Split screens


def _nid() -> str:
    return str(uuid.uuid4()).upper()


def _track(kind: str) -> dict:
    return {"id": _nid(), "kind": kind, "hidden": False, "muted": False, "gainDB": 0, "solo": False, "locked": False}


def _clip(track_id: str, kind: str, start: float, duration: float, **kw) -> dict:
    c = {"id": _nid(), "trackID": track_id, "kind": kind, "assetID": None, "start": start, "duration": duration, "sourceStart": 0.0,
         "speed": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "gainDB": 0.0, "linkID": None, "color": {"r": .16, "g": .16, "b": .2, "a": 1},
         "text": {"string": "Text", "fontName": "", "bold": True, "size": 110, "color": {"r": 1, "g": 1, "b": 1, "a": 1}, "x": .5, "y": .5},
         "grade": None, "transform": None, "transitionIn": None, "freeze": None, "reversed": None}
    c.update(kw)
    return c


def trim_head(c: dict, t: float) -> None:
    d = t - c["start"]
    old = (c["start"], c["duration"])
    if c["kind"] in ("video", "audio") and not c.get("freeze"):
        # Where the footage is at the new start (along a speed ramp, if it has one).
        c["sourceStart"] = max(0.0, ramps.source_at(c, t) if ramps.ramped(c) else c["sourceStart"] + d * (c.get("speed") or 1))
    c["start"] = t
    c["duration"] -= d
    shift_volume(c, d)
    retime_move(c, *old)


def split_at(p: dict, t: float, ids: set) -> None:
    """Cuts the given clips at t (linked partners stay linked: heads with heads, tails with tails)."""
    relink: dict = {}
    made = []
    for c in list(p["clips"]):
        if c["id"] not in ids or not (c["start"] + 1 / 60 < t < c["start"] + c["duration"] - 1 / 60):
            continue
        tail = json.loads(json.dumps(c))
        tail["id"] = _nid()
        trim_head(tail, t)
        tail["fadeIn"], tail["transitionIn"] = 0, None
        if tail.get("linkID"):
            tail["linkID"] = relink.setdefault(tail["linkID"], _nid())
        set_duration(c, t - c["start"])
        c["fadeOut"] = 0
        made.append(tail)
    p["clips"] += made


def _busy(p: dict, tid: str, a: float, b: float) -> bool:
    return any(c["trackID"] == tid and c["start"] < b - 1e-6 and c["start"] + c["duration"] > a + 1e-6 for c in p["clips"])


def picture_tracks(p: dict, n: int, a: float, b: float) -> list[str]:
    """n video tracks above V1 that are free from a to b, under any track that holds text (titles stay on top)."""
    vt = p["videoTracks"]
    texty = [i for i, t in enumerate(vt) if i > 0 and any(c["trackID"] == t["id"] and c["kind"] == "text" for c in p["clips"])]
    floor = texty[0] if texty else len(vt)
    free = [vt[i]["id"] for i in range(1, floor) if not _busy(p, vt[i]["id"], a, b)]
    while len(free) < n:
        t = _track("video")
        vt.insert(floor, t)
        floor += 1
        free.append(t["id"])
    return free[:n]


def audio_tracks(p: dict, n: int, a: float, b: float) -> list[str]:
    at = p["audioTracks"]
    free = [t["id"] for t in at if not _busy(p, t["id"], a, b)]
    while len(free) < n:
        t = _track("audio")
        at.append(t)
        free.append(t["id"])
    return free[:n]


def split_screen(p: dict, start: float, duration: float, layout: str, media: list[dict], main: str = "cell",
                 sound: str = "main", gap: float = 0.0, cells: list[dict] | None = None) -> list[dict]:
    """Several videos playing at once from `start` for `duration`, each cropped to fill a cell of the layout.

    main: what happens to what's on V1 there.
      "cell"       it becomes the first cell (keeping its sound); `media` fills the rest.
      "background" it stays full-frame underneath (keeping its sound); `media` fills every cell on top of it.
      "none"       it's cleared; `media` fills every cell (the first one on V1).
    media items: {"asset": asset dict, "source_start": seconds}.
    sound: "main" (only the main video's sound: V1's, or the first cell's when main is "none"), "all" (every cell's sound
    as well, on free audio tracks), "none" (silence the main sound there too).
    Each new cell goes on its own video track above V1 and below any titles; tracks are added as needed.
    Returns the new clips."""
    if main not in ("cell", "background", "none"):
        raise ValueError('main is "cell", "background" or "none"')
    a, b = start, start + duration
    W, H = float(p["width"]), float(p["height"])
    cl = layout_cells(layout, gap, cells)
    v1 = p["videoTracks"][0]["id"]
    made: list[dict] = []
    if main in ("cell", "background"):
        under = {c["id"] for c in p["clips"] if c["trackID"] == v1 and c["start"] < b and c["start"] + c["duration"] > a}
        if not under:
            raise ValueError(f'Nothing on V1 there to use as the main video. Use main "none", or another time.')
        split_at(p, a, _linked(p, under))
        under = {c["id"] for c in p["clips"] if c["trackID"] == v1 and c["start"] < b and c["start"] + c["duration"] > a}
        split_at(p, b, _linked(p, under))
        inside = [c for c in p["clips"] if c["trackID"] == v1 and c["start"] >= a - 1e-6 and c["start"] + c["duration"] <= b + 1e-6]
        if main == "cell":
            for c in inside:
                if c["kind"] in ("video", "image"):
                    asset = next((x for x in p["assets"] if x["id"] == c.get("assetID")), None)
                    c["transform"] = cell_transform(asset, W, H, cl[0])
                    c["transitionIn"] = None
            cl = cl[1:]
        if sound == "none":
            links = {c.get("linkID") for c in inside if c.get("linkID")}
            for c in p["clips"]:
                if c["kind"] == "audio" and c.get("linkID") in links:
                    c["gainDB"] = -60.0
    else:
        _clear(p, v1, a, b)
    if len(media) < len(cl):
        have = len(media) + (1 if main == "cell" else 0)
        raise ValueError(f"That layout needs {len(cl) + (1 if main == 'cell' else 0)} videos; got {have}.")
    items = media[:len(cl)]
    tracks = ([v1] if main == "none" else []) + picture_tracks(p, len(items) - (1 if main == "none" else 0), a, b)
    first_heard = main == "none" and sound in ("main", "all")
    n_sound = len(items) if sound == "all" else 1 if first_heard else 0
    sound_tracks = audio_tracks(p, n_sound, a, b) if n_sound else []
    for i, (item, cell, tid) in enumerate(zip(items, cl, tracks)):
        asset = item["asset"]
        src = max(0.0, float(item.get("source_start") or 0))
        if asset["kind"] == "video":
            src = max(0.0, min(src, asset["duration"] - duration - 0.02))
        kind = "image" if asset["kind"] == "image" else "video"
        heard = sound == "all" or (first_heard and i == 0)
        link = _nid() if heard and kind == "video" and asset.get("hasAudio") else None
        c = _clip(tid, kind, round(a, 4), round(duration, 4), assetID=asset["id"], sourceStart=round(src, 4), linkID=link,
                  transform=cell_transform(asset, W, H, cell))
        made.append(c)
        if link:
            made.append(_clip(sound_tracks[min(i, len(sound_tracks) - 1)], "audio", round(a, 4), round(duration, 4),
                              assetID=asset["id"], sourceStart=round(src, 4), linkID=link))
    p["clips"] += made
    return made


def _linked(p: dict, ids: set) -> set:
    links = {c["linkID"] for c in p["clips"] if c["id"] in ids and c.get("linkID")}
    return ids | {c["id"] for c in p["clips"] if c.get("linkID") in links}


def _clear(p: dict, tid: str, a: float, b: float) -> None:
    hit = {c["id"] for c in p["clips"] if c["trackID"] == tid and c["start"] < b - 1e-6 and c["start"] + c["duration"] > a + 1e-6}
    ids = _linked(p, hit)
    split_at(p, a, ids)
    ids = _linked(p, {c["id"] for c in p["clips"] if c["trackID"] == tid and c["start"] < b - 1e-6 and c["start"] + c["duration"] > a + 1e-6})
    split_at(p, b, ids)
    gone = {c["id"] for c in p["clips"] if c["trackID"] == tid and c["start"] >= a - 1e-6 and c["start"] + c["duration"] <= b + 1e-6}
    gone = _linked(p, gone)
    p["clips"] = [c for c in p["clips"] if c["id"] not in gone]
