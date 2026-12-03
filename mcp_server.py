"""Editroom for Claude Desktop (MCP over stdio): Claude edits the project open in Editroom, as in the Mac app.

Add to Claude Desktop's config (Settings › Developer › Edit Config):

  "mcpServers": {
    "editroom": {
      "command": "C:\\\\Editroom\\\\.venv\\\\Scripts\\\\python.exe",
      "args": ["C:\\\\Editroom\\\\mcp_server.py"],
      "env": {"EDITROOM_URL": "http://127.0.0.1:7860"}
    }
  }

Every change is saved to the project and the open editor reloads it (one Ctrl+Z undoes it there).
"""
from __future__ import annotations

import json
import os
import time
import uuid

import logging

import httpx
from mcp.server.fastmcp import FastMCP, Image

from server import fx, layouts, ramps

logging.getLogger("httpx").setLevel(logging.WARNING)

URL = os.environ.get("EDITROOM_URL", "http://127.0.0.1:7860").rstrip("/")
http = httpx.Client(base_url=URL, timeout=600)

mcp = FastMCP("editroom", instructions="""
Editroom is a video editor. Times are in seconds. Video tracks are V1, V2, … (V1 is the bottom; higher tracks cover lower
ones) and audio tracks are A1, A2, …. A video with sound is placed as a linked pair (picture on a V track, sound on an A
track); moving, trimming or deleting either moves both. Placing or moving a clip over another on the same track overwrites
what's underneath. Start with get_project and list_media; analyze_media finds a clip's best moments or a song's beats;
look_at_media shows you a clip, get_frame shows you the cut; search_media finds shots by what they show or what's said;
get_transcript gives sentences with times. auto_edit builds a whole cut with the local planner, and export renders a file
(vertical, square or portrait too, at a loudness target). Everything runs on the user's own GPU machine.
Text can be styled like a YouTube thumbnail: add_text / set_text_style take a preset (clickbait, youtube, bold, neon, comic,
gradient, boxed, marker, minimal, captions, karaoke), a font, colour, outline, shadow, glow, box, highlighted words, tilt
and an animation (pop, slide_up…); text_styles lists them. make_thumbnail builds a thumbnail from the video's frames (one or
several in a layout) with styled text, and shows it to you. add_captions puts closed captions from the transcripts on the
timeline; export(captions=…) burns them in and writes an .srt.
Voiceovers and music come from ElevenLabs: generate_voiceover (list_voices to choose a voice) and generate_music (describe
genre, mood, tempo and instruments to fit the video) put new audio on a track; move, trim, split and speed it like any clip.
save_project_as copies the project (media, tags, transcripts) with or without the edit; later calls then work on the copy.
Transitions (23: dissolve, dips to black/white, flash, wipes, circle, diamond, box, clock, blinds, bars, checker, slides,
zooms) and video effects (20: blur, glow, film grain, VHS, RGB split, sepia, duotone, pixelate, shake, letterbox, mirror…)
are yours to use where they help the story: list_transitions_and_effects, apply_transitions, set_clip(transition_in=…),
add_effect / set_effects. Prefer purposeful choices (a flash on a beat drop, a dissolve for time passing) over decoration.
Audio clips take audio effects (10: compressor, noise gate, limiter, noise reduction, echo, reverb, low cut, high cut,
bass boost, telephone) with add_audio_effect / set_audio_effects: e.g. low cut + noise reduction + compressor on a voice.
Tracks are unlimited: add_track / remove_track / set_track (mute, hide, solo, lock, level), and add_clip takes any track.
Sound can be shaped over time: set_volume_curve draws a clip's volume with points (dips, swells, ramps), and
duck_under_speech lowers music wherever someone talks. Pictures can be framed and layered: set_clip's scale/x/y zoom and
place a clip and crop cuts its edges (both still), zoom_to/zoom_x/zoom_y make it zoom or pan across its length, and
split_screen plays several videos at once (grid, side by side, stacked, corners over a full-frame main, pip, or your own cells).
""")


def nid() -> str:
    return str(uuid.uuid4()).upper()


def _pid(project_id: str | None) -> str:
    if project_id:
        return project_id
    lst = http.get("/api/projects").raise_for_status().json()
    if not lst:
        raise ValueError("No project. Open Editroom and make one.")
    return lst[0]["id"]


def load(project_id: str | None = None) -> dict:
    return http.get(f"/api/projects/{_pid(project_id)}").raise_for_status().json()


def store(p: dict, said: str) -> None:
    for a in p["assets"]:
        a.pop("status", None)
        a.pop("missing", None)
    http.put(f"/api/projects/{p['id']}", json=p).raise_for_status()
    http.post(f"/api/projects/{p['id']}/changed", json={"by": "claude", "said": said})


def track_id(p: dict, name: str) -> str:
    name = name.upper().strip()
    kind, n = name[0], int(name[1:] or 1)
    tracks = p["videoTracks"] if kind == "V" else p["audioTracks"]
    while len(tracks) < n:
        tracks.append({"id": nid(), "kind": "video" if kind == "V" else "audio", "hidden": False, "muted": False, "gainDB": 0,
                       "solo": False, "locked": False})
    return tracks[n - 1]["id"]


def track_name(p: dict, tid: str) -> str:
    for i, t in enumerate(p["videoTracks"]):
        if t["id"] == tid:
            return f"V{i + 1}"
    for i, t in enumerate(p["audioTracks"]):
        if t["id"] == tid:
            return f"A{i + 1}"
    return "?"


def asset(p: dict, aid: str) -> dict:
    a = next((x for x in p["assets"] if x["id"] == aid or x["name"] == aid), None)
    if not a:
        raise ValueError(f"No media {aid}. Use list_media for ids.")
    return a


def find(p: dict, cid: str) -> dict:
    c = next((x for x in p["clips"] if x["id"] == cid), None)
    if not c:
        raise ValueError(f"No clip {cid}. Use get_project for ids.")
    return c


def linked(p: dict, ids: set) -> set:
    links = {c["linkID"] for c in p["clips"] if c["id"] in ids and c.get("linkID")}
    return ids | {c["id"] for c in p["clips"] if c.get("linkID") in links}


def new_clip(tid: str, kind: str, start: float, dur: float, **kw) -> dict:
    c = {"id": nid(), "trackID": tid, "kind": kind, "assetID": None, "start": start, "duration": dur, "sourceStart": 0.0, "speed": 1.0,
         "fadeIn": 0.0, "fadeOut": 0.0, "gainDB": 0.0, "linkID": None, "color": {"r": .16, "g": .16, "b": .2, "a": 1},
         "text": {"string": "Text", "fontName": "", "bold": True, "size": 110, "color": {"r": 1, "g": 1, "b": 1, "a": 1}, "x": .5, "y": .5},
         "grade": None, "transform": None, "transitionIn": None, "freeze": None, "reversed": None}
    c.update(kw)
    return c


def trim_head(c: dict, t: float) -> None:
    layouts.trim_head(c, t)  # also keeps its volume curve and any move in place


def clear_range(p: dict, tid: str, a: float, b: float, keep: set) -> None:
    out = []
    for c in p["clips"]:
        s, e = c["start"], c["start"] + c["duration"]
        if c["trackID"] != tid or c["id"] in keep or e <= a + 1e-6 or s >= b - 1e-6:
            out.append(c)
            continue
        if s < a and e > b:
            tail = json.loads(json.dumps(c))
            tail["id"], tail["linkID"], tail["transitionIn"] = nid(), None, None
            trim_head(tail, b)
            layouts.set_duration(c, a - s)
            out += [c, tail]
        elif s < a:
            layouts.set_duration(c, a - s)
            out.append(c)
        elif e > b:
            trim_head(c, b)
            out.append(c)
    p["clips"] = out


def _track_view(name: str, t: dict):
    flags = [k for k in ("muted", "hidden", "solo", "locked") if t.get(k)]
    if not flags and not t.get("gainDB"):
        return name
    return {"track": name, **{k: True for k in flags}, **({"gain_db": t["gainDB"]} if t.get("gainDB") else {})}


def r3(x: float) -> float:
    return round(float(x), 3)


def clip_view(p: dict, c: dict) -> dict:
    d = {"id": c["id"], "kind": c["kind"], "track": track_name(p, c["trackID"]), "start": r3(c["start"]), "end": r3(c["start"] + c["duration"])}
    if c.get("assetID"):
        a = next((x for x in p["assets"] if x["id"] == c["assetID"]), None)
        d["media"] = a["name"] if a else "missing"
        d["source_in"] = r3(c["sourceStart"])
    if c["kind"] == "text":
        d["text"] = c["text"]["string"]
    if (c.get("speed") or 1) != 1:
        d["speed"] = c["speed"]
    if c.get("effects"):
        d["effects"] = c["effects"]
    if c.get("audioEffects"):
        d["audio_effects"] = c["audioEffects"]
    if c.get("ramp"):
        r = c["ramp"]
        d["speed_ramp"] = {"start_speed": r["startSpeed"], "end_speed": r["endSpeed"], "in_footage": [r["inFrom"], r["inTo"]],
                           "out_footage": [r["outFrom"], r["outTo"]]}
    for k, n in [("gainDB", "gain_db"), ("fadeIn", "fade_in"), ("fadeOut", "fade_out")]:
        if c.get(k):
            d[n] = r3(c[k])
    if c.get("grade"):
        d["grade"] = {k: v for k, v in c["grade"].items() if v not in (None, 0, 0.0)}
    if c.get("transitionIn"):
        d["transition_in"] = c["transitionIn"]
    if c.get("transform"):
        d["frame"] = c["transform"]
    if c.get("volume"):
        # Shown in timeline seconds, as set_volume_curve takes them.
        d["volume_curve"] = [{"time": r3(c["start"] + q["t"]), "db": q["db"]} for q in c["volume"]]
    if c.get("linkID"):
        d["linked"] = c["linkID"][:8]
    return d


# ---------------------------------------------------------------- Reading


@mcp.tool()
def get_project(project_id: str | None = None) -> dict:
    """The sequence (size, frame rate, length), tracks, markers, and every clip with its id, track, times, source, grade, sound and transition."""
    p = load(project_id)
    end = max((c["start"] + c["duration"] for c in p["clips"]), default=0)
    return {"id": p["id"], "name": p.get("name"), "width": p["width"], "height": p["height"], "fps": p["fps"], "duration": r3(end),
            "tracks": [_track_view(f"V{i + 1}", t) for i, t in enumerate(p["videoTracks"])]
                      + [_track_view(f"A{i + 1}", t) for i, t in enumerate(p["audioTracks"])],
            "markers": [{"time": r3(m["time"]), "name": m.get("name", "")} for m in p.get("markers") or []],
            "clips": [clip_view(p, c) for c in sorted(p["clips"], key=lambda c: (c["start"], track_name(p, c["trackID"])))]}


@mcp.tool()
def list_media(project_id: str | None = None) -> list:
    """Everything in the library: id, name, kind, length, size, and what it shows (scene tags) when studied."""
    p = load(project_id)
    out = []
    for a in p["assets"]:
        info = http.get(f"/api/media/{p['id']}/{a['id']}/info").json()
        tags = [t["name"] for t in sorted((info.get("tags") or {}).get("tags", []), key=lambda t: -t["confidence"])[:10]]
        tr = info.get("transcript")
        out.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "duration": r3(a["duration"]),
                    "size": f"{a['width']}x{a['height']}" if a.get("width") else None, "has_audio": a.get("hasAudio"),
                    "shows": tags, "talking": bool(tr and tr.get("sentences")),
                    "bpm": round(info["music"]["bpm"], 1) if info.get("music") else None})
    return out


@mcp.tool()
def search_media(query: str, project_id: str | None = None) -> list:
    """Finds library items by what they show ("dog", "beach", "laughing") or what's said in them, with times in the file."""
    p = load(project_id)
    return http.get(f"/api/projects/{p['id']}/search", params={"q": query}).json()


@mcp.tool()
def get_transcript(asset_id: str, words: bool = False, project_id: str | None = None) -> dict:
    """What's said in a video or sound file: sentences with their times in the file (and every word's time if asked)."""
    p = load(project_id)
    a = asset(p, asset_id)
    info = http.get(f"/api/media/{p['id']}/{a['id']}/info", params={"words": words}).json()
    return info.get("transcript") or {"note": "No transcript yet (still being made, or no speech engine installed)."}


@mcp.tool()
def analyze_media(asset_id: str, moment_length: float = 2.0, project_id: str | None = None) -> dict:
    """For a video or photo: its best moments, scored for focus, exposure, colour, faces and steadiness. For music: tempo, beats and where bars start."""
    p = load(project_id)
    a = asset(p, asset_id)
    return http.post(f"/api/projects/{p['id']}/analyze/{a['id']}", params={"moment_length": moment_length}).json()


@mcp.tool()
def look_at_media(asset_id: str, frames: int = 6, times: list[float] | None = None, project_id: str | None = None) -> Image:
    """Shows you a library item: a photo, or frames from across a video in a grid, each marked with its time in the file."""
    p = load(project_id)
    a = asset(p, asset_id)
    params = {"frames": frames}
    if times:
        params["times"] = ",".join(str(t) for t in times[:12])
    r = http.get(f"/api/media/{p['id']}/{a['id']}/sheet", params=params).raise_for_status()
    return Image(data=r.content, format="jpeg")


@mcp.tool()
def get_frame(time: float, project_id: str | None = None) -> Image:
    """The edit at a time on the timeline, exactly as it exports (grades, titles, transforms)."""
    p = load(project_id)
    r = http.post(f"/api/projects/{p['id']}/frame", json={"time": time}).raise_for_status()
    return Image(data=r.content, format="jpeg")


# ---------------------------------------------------------------- Editing


@mcp.tool()
def add_clip(asset_id: str, start: float, track: str = "V1", source_start: float = 0.0, duration: float | None = None,
             audio_track: str | None = None, with_sound: bool = True, project_id: str | None = None) -> dict:
    """Puts a library item on the timeline at `start`, on any track (V3, A5…; tracks are made as needed). Overwrites what's on
    that track there. Video with sound brings its sound, linked: on A1 when it's on V1, otherwise on the first audio track free
    there (or audio_track), so layering never cuts the sound underneath. with_sound false: picture only."""
    p = load(project_id)
    a = asset(p, asset_id)
    length = duration or (5.0 if a["kind"] == "image" else a["duration"] - source_start)
    made = []
    if a["kind"] == "audio":
        tid = track_id(p, track if track.upper().startswith("A") else "A1")
        made.append(new_clip(tid, "audio", start, length, assetID=a["id"], sourceStart=source_start))
    else:
        tid = track_id(p, track if track.upper().startswith("V") else "V1")
        link = nid() if a["kind"] == "video" and a.get("hasAudio") and with_sound else None
        made.append(new_clip(tid, a["kind"], start, length, assetID=a["id"], sourceStart=source_start, linkID=link))
        if link:
            if audio_track:
                atid = track_id(p, audio_track)
            elif tid == p["videoTracks"][0]["id"]:
                atid = track_id(p, "A1")
            else:
                atid = layouts.audio_tracks(p, 1, start, start + length)[0]
            made.append(new_clip(atid, "audio", start, length, assetID=a["id"], sourceStart=source_start, linkID=link))
    for c in made:
        clear_range(p, c["trackID"], c["start"], c["start"] + c["duration"], set())
    p["clips"] += made
    store(p, f"added {a['name']} at {start:.2f}s")
    return {"added": [clip_view(p, c) for c in made]}


@mcp.tool()
def move_clip(clip_id: str, start: float, track: str | None = None, project_id: str | None = None) -> dict:
    """Moves a clip (and its linked partner) to a new start, and optionally to another track of the same kind. Overwrites what's there."""
    p = load(project_id)
    c = find(p, clip_id)
    shift = start - c["start"]
    ids = linked(p, {c["id"]})
    for k in p["clips"]:
        if k["id"] in ids:
            k["start"] = max(0.0, k["start"] + shift)
    if track:
        c["trackID"] = track_id(p, track)
    for k in [x for x in p["clips"] if x["id"] in ids]:
        clear_range(p, k["trackID"], k["start"], k["start"] + k["duration"], ids)
    store(p, f"moved a clip to {start:.2f}s")
    return clip_view(p, c)


@mcp.tool()
def trim_clip(clip_id: str, start: float | None = None, end: float | None = None, project_id: str | None = None) -> dict:
    """Trims a clip's head to `start` and/or its tail to `end` (timeline seconds); its linked partner follows."""
    p = load(project_id)
    c = find(p, clip_id)
    for k in [x for x in p["clips"] if x["id"] in linked(p, {c["id"]})]:
        if start is not None and start > k["start"]:
            trim_head(k, start)
        elif start is not None and start < k["start"]:
            trim_head(k, max(start, k["start"] - k["sourceStart"] / (k.get("speed") or 1)))
        if end is not None:
            layouts.set_duration(k, max(1 / 60, end - k["start"]))
    store(p, "trimmed a clip")
    return clip_view(p, c)


@mcp.tool()
def delete_clips(clip_ids: list[str], ripple: bool = False, project_id: str | None = None) -> dict:
    """Deletes clips (and their linked partners). With ripple, later clips on the same tracks move left to close the gaps."""
    p = load(project_id)
    ids = linked(p, set(clip_ids))
    gone = [c for c in p["clips"] if c["id"] in ids]
    p["clips"] = [c for c in p["clips"] if c["id"] not in ids]
    if ripple:
        for g in sorted(gone, key=lambda c: -c["start"]):
            for c in p["clips"]:
                if c["trackID"] == g["trackID"] and c["start"] >= g["start"] + g["duration"] - 1e-6:
                    c["start"] -= g["duration"]
    store(p, f"deleted {len(gone)} clips")
    return {"deleted": len(gone)}


@mcp.tool()
def split(time: float, clip_ids: list[str] | None = None, project_id: str | None = None) -> dict:
    """Cuts clips at a timeline time: the ones given (with their partners), or everything under that time."""
    p = load(project_id)
    ids = linked(p, set(clip_ids)) if clip_ids else {c["id"] for c in p["clips"] if c["start"] < time < c["start"] + c["duration"]}
    made = []
    relink = {}
    for c in list(p["clips"]):
        if c["id"] not in ids or not (c["start"] + 1 / 60 < time < c["start"] + c["duration"] - 1 / 60):
            continue
        tail = json.loads(json.dumps(c))
        tail["id"] = nid()
        trim_head(tail, time)
        tail["fadeIn"], tail["transitionIn"] = 0, None
        if tail.get("linkID"):
            tail["linkID"] = relink.setdefault(tail["linkID"], nid())
        layouts.set_duration(c, time - c["start"])
        c["fadeOut"] = 0
        made.append(tail)
    p["clips"] += made
    store(p, f"split at {time:.2f}s")
    return {"new_clips": [clip_view(p, c) for c in made]}


@mcp.tool()
def set_clip(clip_id: str, speed: float | None = None, gain_db: float | None = None, fade_in: float | None = None, fade_out: float | None = None,
             transition_in: str | None = None, transition_duration: float = 0.5, look: str | None = None, exposure: float | None = None,
             contrast: float | None = None, saturation: float | None = None, temperature: float | None = None, tint: float | None = None,
             scale: float | None = None, x: float | None = None, y: float | None = None, text: str | None = None,
             crop: dict | None = None, zoom_to: float | None = None, zoom_x: float | None = None, zoom_y: float | None = None,
             still: bool = False, project_id: str | None = None) -> dict:
    """Changes a clip. speed (1 = normal; the clip's length follows), gain_db (sound, on the clip or its linked sound),
    fade_in/fade_out seconds, transition_in: none or a transition name from list_transitions_and_effects (dissolve,
    dipToBlack, dipToWhite, flash, wipe, wipeLeft, wipeUp, wipeDown, wipeDiagonal, softWipe, circleOpen, circleClose, diamond,
    boxOpen, clockWipe, blinds, bars, checker, slideLeft, slideRight, slideUp, slideDown, zoomIn, zoomOut), transition_duration s. Grade: look (Warm film, Golden hour,
    Film print, Teal and orange, Pastel, Bleach bypass, Mono, Cool night, or none), exposure (stops, -2..2), contrast,
    temperature, tint (-50..50), saturation (-100..100).
    Frame (still): scale (1 = fitted, 2 = twice as close), x, y (fraction of the frame from centre; scale 1.6 with x 0.2
    zooms in on the right side). crop: {"l","t","r","b"} fraction of the source cut off each side, 0..0.45 (all 0 removes it);
    the clip then shows only what's left, fitted and scaled as before.
    Movement: zoom_to / zoom_x / zoom_y are the scale and position the frame reaches at the clip's end, moving smoothly from
    scale/x/y (zoom_to 1.2 = slow push-in; below the start scale = pull out; same scale, other zoom_x = pan). still true
    removes the movement. text: new words for a text clip."""
    p = load(project_id)
    c = find(p, clip_id)
    group = [k for k in p["clips"] if k["id"] in linked(p, {c["id"]})]
    if speed:
        for k in group:
            ratio = (k.get("speed") or 1) / speed
            ramps.set_speed(k, speed)  # same footage, new length (a speed ramp keeps its shape)
            if k.get("volume"):  # the curve follows the sound it was drawn on
                k["volume"] = [{"t": round(v["t"] * ratio, 4), "db": v["db"]} for v in k["volume"]]
    if gain_db is not None:
        for k in group:
            if k["kind"] == "audio":
                k["gainDB"] = gain_db
    if fade_in is not None:
        c["fadeIn"] = min(fade_in, c["duration"])
    if fade_out is not None:
        c["fadeOut"] = min(fade_out, c["duration"])
    if transition_in is not None:
        if transition_in != "none" and transition_in not in fx.TRANSITIONS:
            raise ValueError(f"No transition {transition_in}. Use one of: {', '.join(fx.TRANSITIONS)}")
        c["transitionIn"] = None if transition_in == "none" else {"kind": transition_in, "duration": transition_duration}
    if any(v is not None for v in (look, exposure, contrast, saturation, temperature, tint)):
        g = c.get("grade") or {"look": None, "lookIntensity": 1, "exposure": 0, "contrast": 0, "saturation": 0, "temperature": 0, "tint": 0}
        if look is not None:
            g["look"] = None if look == "none" else look
        for k, v in [("exposure", exposure), ("contrast", contrast), ("saturation", saturation), ("temperature", temperature), ("tint", tint)]:
            if v is not None:
                g[k] = v
        c["grade"] = g
    if any(v is not None for v in (scale, x, y)):
        t = c.get("transform") or {"scale": 1, "x": 0, "y": 0}
        if scale is not None:
            t["scale"] = scale
        if x is not None:
            t["x"] = x
        if y is not None:
            t["y"] = y
        c["transform"] = t
    if any(v is not None for v in (zoom_to, zoom_x, zoom_y)) or still or crop is not None:
        t = c.get("transform") or {"scale": 1, "x": 0, "y": 0}
        if still:
            t.pop("to", None)
        if any(v is not None for v in (zoom_to, zoom_x, zoom_y)):
            to = t.get("to") or {"scale": t.get("scale", 1), "x": t.get("x", 0), "y": t.get("y", 0)}
            if zoom_to is not None:
                to["scale"] = zoom_to
            if zoom_x is not None:
                to["x"] = zoom_x
            if zoom_y is not None:
                to["y"] = zoom_y
            t["to"] = to
        if crop is not None:
            cr = {k: max(0.0, min(0.45, float(crop.get(k, 0)))) for k in "ltrb"}
            if any(v > 1e-4 for v in cr.values()):
                t["crop"] = cr
            else:
                t.pop("crop", None)
        c["transform"] = t
    if text is not None and c["kind"] == "text":
        c["text"]["string"] = text
    store(p, "changed a clip")
    return clip_view(p, c)


def _sound_of(p: dict, clip_id: str) -> dict:
    """An audio clip, or the sound linked to a video clip."""
    c = find(p, clip_id)
    if c["kind"] == "audio":
        return c
    a = next((k for k in p["clips"] if k["kind"] == "audio" and c.get("linkID") and k.get("linkID") == c["linkID"]), None)
    if not a:
        raise ValueError(f"Clip {clip_id} has no sound.")
    return a


@mcp.tool()
def set_volume_curve(clip_id: str, points: list[dict], project_id: str | None = None) -> dict:
    """Draws a volume curve on a clip's sound (an audio clip, or the sound linked to a video clip). points: [{"time": timeline
    seconds, "db": change in dB}] joined by straight lines, held flat before the first and after the last. 0 dB is the clip's
    own level (gain_db): the curve rides on top of it and its fades. Music under a line of dialogue at 10-14 s:
    [{"time": 9.6, "db": 0}, {"time": 10, "db": -14}, {"time": 14, "db": -14}, {"time": 14.4, "db": 0}]. A swell at the
    end: [{"time": 50, "db": -6}, {"time": 55, "db": 3}]. An empty list removes the curve."""
    p = load(project_id)
    a = _sound_of(p, clip_id)
    a["volume"] = layouts.clean_points([{"t": float(q["time"]) - a["start"], "db": q["db"]} for q in points]) or None
    store(p, "drew a volume curve")
    return clip_view(p, a)


@mcp.tool()
def duck_under_speech(music_clip_id: str, depth_db: float = -12, ramp: float = 0.35, project_id: str | None = None) -> dict:
    """Draws a curve on a music clip that dips it by depth_db wherever someone talks in the other audible clips (from their
    transcripts), easing down and back up over `ramp` seconds. Replaces that clip's curve; adjust it after with set_volume_curve."""
    p = load(project_id)
    m = _sound_of(p, music_clip_id)
    muted = {t["id"] for t in p["audioTracks"] if t.get("muted")}
    spans = []
    for c in p["clips"]:
        if c["kind"] != "audio" or c["id"] == m["id"] or c["trackID"] == m["trackID"] or c["trackID"] in muted \
                or (c.get("gainDB") or 0) <= -40:
            continue
        a = next((x for x in p["assets"] if x["id"] == c.get("assetID")), None)
        if not a:
            continue
        tr = http.get(f"/api/media/{p['id']}/{a['id']}/info").json().get("transcript") or {}
        sp = c.get("speed") or 1
        for s_ in tr.get("sentences") or []:
            # Sentence times are in the file: onto the timeline, inside the clip, then relative to the music clip.
            a0 = max(c["start"] + (s_["start"] - c["sourceStart"]) / sp, c["start"])
            b0 = min(c["start"] + (s_["end"] - c["sourceStart"]) / sp, c["start"] + c["duration"])
            if b0 > a0:
                spans.append((a0 - m["start"], b0 - m["start"]))
    pts = layouts.duck_points(spans, m["duration"], depth_db, ramp)
    if not pts:
        return {"changed": False, "said": "No talking found under that clip (are the transcripts finished?)."}
    m["volume"] = pts
    store(p, "ducked the music under speech")
    dips = sum(1 for i, q in enumerate(pts) if q["db"] < 0 and (i == 0 or pts[i - 1]["db"] >= 0))
    return {"changed": True, "dips": dips, "clip": clip_view(p, m)}


@mcp.tool()
def split_screen(start: float, duration: float, media: list[dict], layout: str = "grid", main: str = "cell",
                 cells: list[dict] | None = None, sound: str = "main", gap: float = 0.0, project_id: str | None = None) -> dict:
    """Plays several videos at once from `start` for `duration`, each cropped to fill its cell, on its own track.
    layout: grid (2x2), side_by_side, stacked (one above the other: good for vertical), three_across, three_stacked,
    pip (full frame + small inset), corners (four insets over the main video). Or cells: your own, [{"x","y","w","h"}] as the
    cell's centre and size in fractions of the frame (x 0.5, y 0.5, w 1, h 1 = full frame).
    main, what V1 does there: "cell" = it becomes the first cell; "background" = it stays full-frame behind every cell (four
    videos over a main one: layout corners, or grid with a gap); "none" = cleared, media fills every cell.
    media: [{"asset_id", "source_start"}] for the cells (source_start = seconds into the file; analyze_media finds good moments).
    sound: main (only the main video's sound), all (every cell's, on free audio tracks), none. gap: space between grid
    cells, as a fraction of the frame (0.01 = thin lines). Titles on higher tracks stay on top."""
    p = load(project_id)
    items = [{"asset": asset(p, m["asset_id"]), "source_start": float(m.get("source_start") or 0)} for m in media]
    made = layouts.split_screen(p, start, duration, layout, items, main=main, sound=sound, gap=gap, cells=cells)
    store(p, f"made a split screen at {start:.2f}s")
    return {"added": [clip_view(p, c) for c in made], "tracks": [track_name(p, c["trackID"]) for c in made]}


@mcp.tool()
def add_track(kind: str = "video", position: int | None = None, project_id: str | None = None) -> dict:
    """Adds a track (as many as you like). kind: video or audio. position: 1-based place among that kind (V1 is the bottom
    picture; higher covers lower), default on top for video and at the end for audio. Returns its name."""
    p = load(project_id)
    tracks = p["videoTracks"] if kind == "video" else p["audioTracks"]
    t = {"id": nid(), "kind": kind, "hidden": False, "muted": False, "gainDB": 0, "solo": False, "locked": False}
    i = len(tracks) if position is None else max(0, min(len(tracks), position - 1))
    tracks.insert(i, t)
    store(p, f"added a {kind} track")
    return {"track": track_name(p, t["id"]), "tracks": len(tracks)}


@mcp.tool()
def remove_track(track: str, project_id: str | None = None) -> dict:
    """Removes an empty track (move or delete its clips first). There's always at least one of each kind."""
    p = load(project_id)
    kind, n = track.upper()[0], int(track[1:] or 1)
    if n > len(p["videoTracks"] if kind == "V" else p["audioTracks"]):
        raise ValueError(f"There's no {track.upper()}.")
    tid = track_id(p, track)
    if any(c["trackID"] == tid for c in p["clips"]):
        raise ValueError(f"{track} has clips on it.")
    tracks = p["videoTracks"] if track.upper().startswith("V") else p["audioTracks"]
    if len(tracks) <= 1:
        raise ValueError("That's the last track of its kind.")
    tracks[:] = [t for t in tracks if t["id"] != tid]
    store(p, f"removed track {track}")
    return {"removed": track}


@mcp.tool()
def set_track(track: str, muted: bool | None = None, hidden: bool | None = None, solo: bool | None = None,
              locked: bool | None = None, gain_db: float | None = None, project_id: str | None = None) -> dict:
    """A track's switches: muted (sound off), hidden (picture off), solo (hear only soloed tracks), locked, gain_db (its level)."""
    p = load(project_id)
    tid = track_id(p, track)
    t = next(x for x in p["videoTracks"] + p["audioTracks"] if x["id"] == tid)
    for k, v in (("muted", muted), ("hidden", hidden), ("solo", solo), ("locked", locked)):
        if v is not None:
            t[k] = v
    if gain_db is not None:
        t["gainDB"] = max(-60.0, min(12.0, gain_db))
    store(p, f"changed track {track}")
    return _track_view(track.upper(), t) if isinstance(_track_view(track.upper(), t), dict) else {"track": track.upper()}


def _style(c: dict, style, font, color, effects, animation) -> None:
    t = c["text"]
    if style is not None:
        t["fx"] = {"preset": style}
    fx = t.setdefault("fx", {})
    if font is not None:
        fx["font"] = font
    if color is not None:
        fx["color"] = color
    for k, v in (effects or {}).items():
        if v is None:
            fx.pop(k, None)
        else:
            fx[k] = v
    if animation is not None:
        t["animation"] = None if animation == "none" else animation


@mcp.tool()
def text_styles() -> dict:
    """The fonts, text presets (with what each sets) and animations that add_text, set_text_style and make_thumbnail take."""
    return http.get("/api/textfx/catalogue").json()


@mcp.tool()
def add_text(text: str, start: float, duration: float = 3.0, track: str = "V2", size: float = 110, x: float = 0.5, y: float = 0.5,
             style: str | None = "bold", font: str | None = None, color: str | None = None, effects: dict | None = None,
             animation: str | None = None, project_id: str | None = None) -> dict:
    """A title or caption: text on a video track (above the footage), sized in points for a 1080-tall frame, centred at x, y (0..1);
    a line break splits lines and long lines wrap. style: a preset (clickbait = yellow Anton, thick outline, tilted; youtube =
    white on a red box; bold; neon; comic; gradient; boxed; marker; minimal; captions; karaoke; plain). font: e.g. Anton,
    Bebas Neue, Montserrat Black, Bangers, Luckiest Guy, Permanent Marker (text_styles lists all). color: "#FFE600" or a name.
    effects override the preset: {"stroke": {"width": 8, "color": "#000"}, "shadow": {"x": 0, "y": 8, "blur": 6, "color":
    "#000000B0"}, "glow": {"radius": 18, "color": "#00E5FF"}, "box": {"color": "#E62117", "padding": 16, "radius": 10},
    "highlight": {"words": ["INSANE"], "color": "#FFE600"}, "gradient": ["#FFF35C", "#FF8A00"], "uppercase": true,
    "rotate": -4, "wrap": 0.8}; a key set to null turns that effect off. animation: pop, slide_up, slide_down, slide_left,
    slide_right, zoom or none."""
    p = load(project_id)
    tid = track_id(p, track)
    c = new_clip(tid, "text", start, duration, fadeIn=0.15 if animation == "pop" else 0.3, fadeOut=0.3)
    c["text"].update({"string": text, "size": size, "x": x, "y": y})
    _style(c, style, font, color, effects, animation)
    clear_range(p, tid, start, start + duration, set())
    p["clips"].append(c)
    store(p, f"added text \"{text[:30]}\"")
    return clip_view(p, c)


@mcp.tool()
def set_text_style(clip_id: str, text: str | None = None, style: str | None = None, font: str | None = None, color: str | None = None,
                   effects: dict | None = None, animation: str | None = None, size: float | None = None, x: float | None = None,
                   y: float | None = None, project_id: str | None = None) -> dict:
    """Restyles a text clip: the same choices as add_text (a new style starts from that preset; effects change single parts)."""
    p = load(project_id)
    c = find(p, clip_id)
    if c["kind"] != "text":
        raise ValueError("That's not a text clip.")
    _style(c, style, font, color, effects, animation)
    for k, v in (("string", text), ("size", size), ("x", x), ("y", y)):
        if v is not None:
            c["text"][k] = v
    store(p, "restyled text")
    return clip_view(p, c)


@mcp.tool()
def make_thumbnail(title: str | None = None, style: str = "clickbait", frames: list[dict] | None = None, count: int = 1,
                   layout: str | None = None, size: str | None = None, texts: list[dict] | None = None, title_y: float | None = None,
                   title_size: float | None = None, effects: dict | None = None, punch: bool = True, vignette: bool = True,
                   name: str | None = None, project_id: str | None = None):
    """Makes a thumbnail (JPEG, saved in the exports folder) from the video's frames, and shows it to you.
    frames: [{"asset_id", "time"}] (seconds into the file; look_at_media helps choose) or leave out to pick the best `count`
    (1-4; faces first). layout: single, side_by_side, stacked, grid, three_across, three_stacked, pip or corners (give one more
    frame than cells and the first fills the frame behind). size: youtube (1280x720), vertical (1080x1920), square, project.
    title: big text (a short, punchy hook of a few words works best) in `style` (a text preset; see add_text) at title_y (0..1),
    title_size points; effects override the style. texts: more text, [{"string", "x", "y", "size", "style" or "fx"}].
    punch lifts contrast and colour; vignette darkens the edges. Make it again with changes until it looks right."""
    p = load(project_id)
    opts = {"title": title, "style": style, "frames": frames, "count": count, "layout": layout, "size": size, "texts": texts,
            "fx": effects, "punch": punch, "vignette": vignette, "name": name, "title_y": title_y, "title_size": title_size}
    r = http.post(f"/api/projects/{p['id']}/thumbnail", json={"options": {k: v for k, v in opts.items() if v is not None}})
    if r.status_code != 200:
        raise ValueError(r.json().get("detail", r.text))
    info = r.json()
    import io
    from PIL import Image as PILImage
    img = PILImage.open(io.BytesIO(http.get(info["url"]).content))
    img.thumbnail((960, 960))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return [Image(data=buf.getvalue(), format="jpeg"),
            json.dumps({"saved": info["path"], "download": URL + info["url"] + "?download=true", "frames": info["frames"],
                        "layout": info["layout"], "size": f"{info['width']}x{info['height']}"})]


@mcp.tool()
def add_captions(style: str = "captions", y: float | None = None, size: float | None = None, max_words: int = 5,
                 project_id: str | None = None) -> dict:
    """Closed captions from the transcripts, as text clips on their own top track (replacing earlier captions), timed to the
    words. style: captions (white, outlined), karaoke (each word lights up yellow as it's said), boxed, bold, minimal, youtube,
    neon, comic. y: height on screen (0..1; default lower third). max_words per caption. They can be edited like any text."""
    p = load(project_id)
    r = http.post(f"/api/projects/{p['id']}/captions", json={"project": p, "style": style, "y": y, "size": size,
                                                               "max_words": max_words}).json()
    if not r["count"]:
        return {"added": 0, "said": "No speech found in the edit (are the transcripts finished?)."}
    store(r["project"], f"added {r['count']} captions")
    return {"added": r["count"], "track": f"V{len(r['project']['videoTracks'])}"}


@mcp.tool()
def remove_captions(project_id: str | None = None) -> dict:
    """Takes the captions off the timeline."""
    p = load(project_id)
    r = http.post(f"/api/projects/{p['id']}/captions", json={"project": p, "remove": True}).json()
    store(r["project"], "removed captions")
    return {"removed": r["removed"]}


@mcp.tool()
def set_speed_ramp(clip_id: str, start_speed: float = 1.0, end_speed: float = 1.0, ease_in: float = 0.3, ease_out: float = 0.3,
                   remove: bool = False, project_id: str | None = None) -> dict:
    """A speed ramp: the clip (and its linked sound) plays at start_speed at its start, eases to its own speed over the first
    `ease_in` of it (a fraction, 0-1), holds, then eases to end_speed over the last `ease_out`. Speeds are multipliers
    (0.25 = slow motion, 4 = fast). E.g. speed up into the next cut: start_speed 1, end_speed 4, ease_out 0.4; slow-mo
    landing: start_speed 3, end_speed 0.4. The footage shown stays the same, so the clip's length changes; later clips on its
    track don't move (close_gap or move them). remove: back to a steady speed."""
    p = load(project_id)
    c = find(p, clip_id)
    if c["kind"] not in ("video", "audio") or c.get("freeze") or c.get("reversed"):
        raise ValueError("Speed ramps are for video and sound that play forwards.")
    for k in [x for x in p["clips"] if x["id"] in linked(p, {c["id"]})]:
        if remove:
            ramps.clear_ramp(k)
        else:
            ramps.set_ramp(k, start_speed, end_speed, ease_in, ease_out)
    store(p, "removed a speed ramp" if remove else "added a speed ramp")
    return clip_view(p, c)


@mcp.tool()
def list_transitions_and_effects() -> dict:
    """Every transition, video effect and audio effect by name, with what it does."""
    return fx.catalogue()


@mcp.tool()
def apply_transitions(kind: str = "vary", duration: float = 0.5, clip_ids: list[str] | None = None, project_id: str | None = None) -> dict:
    """Sets the transition into each shot on V1 after the first (or into the given clips). kind: a transition name, "vary"
    (a lively mix, a different one at each cut) or "none" (hard cuts). duration: seconds (0.2-2; quick ones feel energetic).
    For one clip, set_clip(transition_in=...) works too."""
    if kind not in ("vary", "none") and kind not in fx.TRANSITIONS:
        raise ValueError(f"No transition {kind}. Use vary, none, or one of: {', '.join(fx.TRANSITIONS)}")
    p = load(project_id)
    v1 = p["videoTracks"][0]["id"]
    if clip_ids:
        shots = [find(p, i) for i in clip_ids]
    else:
        shots = sorted([c for c in p["clips"] if c["trackID"] == v1 and c["kind"] in ("video", "image")], key=lambda c: c["start"])[1:]
    for i, c in enumerate(shots):
        k = fx.VARIETY[i % len(fx.VARIETY)] if kind == "vary" else kind
        c["transitionIn"] = None if k == "none" else {"kind": k, "duration": max(0.1, min(3.0, duration))}
    store(p, f"set {len(shots)} transitions")
    return {"set": [{"clip": c["id"], "start": r3(c["start"]), "transition": (c.get("transitionIn") or {}).get("kind")} for c in shots]}


@mcp.tool()
def set_effects(clip_id: str, effects: list[dict], project_id: str | None = None) -> dict:
    """Replaces a video or image clip's effects: [{"type": name, "amount": 0..1}] applied in order (duotone also takes
    "colors": ["#dark", "#light"]). An empty list removes them. Names from list_transitions_and_effects."""
    p = load(project_id)
    c = find(p, clip_id)
    if c["kind"] not in ("video", "image"):
        raise ValueError("Effects are for video and picture clips.")
    bad = [e.get("type") for e in effects if e.get("type") not in fx.EFFECTS]
    if bad:
        raise ValueError(f"No effect {bad[0]}. Use: {', '.join(fx.EFFECTS)}")
    c["effects"] = [{"type": e["type"], "amount": max(0.0, min(1.0, float(e.get("amount", 0.5)))),
                     **({"colors": e["colors"]} if e.get("colors") else {})} for e in effects] or None
    store(p, "set effects")
    return clip_view(p, c)


@mcp.tool()
def add_effect(clip_id: str, type: str, amount: float = 0.5, colors: list[str] | None = None, project_id: str | None = None) -> dict:
    """Adds one video effect to a clip (or changes its amount if it has it). type: blur, sharpen, vignette, grain, sepia, invert,
    posterize, pixelate, flipH, flipV, mirror, rgbSplit, glow, edges, emboss, hueCycle, vhs, shake, letterbox, duotone.
    amount 0..1 (0.3 subtle, 0.5 normal, 0.85 strong). colors for duotone: ["#dark", "#light"]."""
    if type not in fx.EFFECTS:
        raise ValueError(f"No effect {type}. Use: {', '.join(fx.EFFECTS)}")
    p = load(project_id)
    c = find(p, clip_id)
    if c["kind"] not in ("video", "image"):
        raise ValueError("Effects are for video and picture clips.")
    have = c.get("effects") or []
    e = next((x for x in have if x["type"] == type), None)
    if e:
        e["amount"] = max(0.0, min(1.0, amount))
    else:
        have.append({"type": type, "amount": max(0.0, min(1.0, amount)), **({"colors": colors} if colors else {})})
    c["effects"] = have
    store(p, f"added {type}")
    return clip_view(p, c)


def _audio_clip(p: dict, c: dict) -> dict:
    """The sound of a clip: itself if it's audio, or the audio linked to a video clip."""
    if c["kind"] == "audio":
        return c
    k = next((x for x in p["clips"] if x["kind"] == "audio" and c.get("linkID") and x.get("linkID") == c["linkID"]), None)
    if not k:
        raise ValueError("Audio effects are for audio clips (or video clips with linked sound).")
    return k


@mcp.tool()
def set_audio_effects(clip_id: str, effects: list[dict], project_id: str | None = None) -> dict:
    """Replaces an audio clip's audio effects (a video clip's linked sound works too): [{"type": name, "amount": 0..1}]
    in order. Names: compressor, gate, limiter, denoise, echo, reverb, lowCut, highCut, bassBoost, telephone. An empty
    list removes them."""
    p = load(project_id)
    c = _audio_clip(p, find(p, clip_id))
    bad = [e.get("type") for e in effects if e.get("type") not in fx.AUDIO_EFFECTS]
    if bad:
        raise ValueError(f"No audio effect {bad[0]}. Use: {', '.join(fx.AUDIO_EFFECTS)}")
    c["audioEffects"] = [{"type": e["type"], "amount": max(0.0, min(1.0, float(e.get("amount", 0.5))))} for e in effects] or None
    store(p, "set audio effects")
    return clip_view(p, c)


@mcp.tool()
def add_audio_effect(clip_id: str, type: str, amount: float = 0.5, project_id: str | None = None) -> dict:
    """Adds one audio effect to an audio clip or a video clip's linked sound (or changes its amount if it has it).
    type: compressor (even out a voice), gate (silence noise between words), limiter (louder, no clipping), denoise (hum
    and hiss), echo, reverb (room/hall), lowCut (rumble, wind), highCut (harsh highs), bassBoost, telephone (phone/radio
    voice). amount 0..1 (0.3 subtle, 0.5 normal, 0.85 strong)."""
    if type not in fx.AUDIO_EFFECTS:
        raise ValueError(f"No audio effect {type}. Use: {', '.join(fx.AUDIO_EFFECTS)}")
    p = load(project_id)
    c = _audio_clip(p, find(p, clip_id))
    have = c.get("audioEffects") or []
    e = next((x for x in have if x["type"] == type), None)
    if e:
        e["amount"] = max(0.0, min(1.0, amount))
    else:
        have.append({"type": type, "amount": max(0.0, min(1.0, amount))})
    c["audioEffects"] = have
    store(p, f"added {type}")
    return clip_view(p, c)


@mcp.tool()
def list_looks() -> list:
    """The colour looks set_clip's `look` takes: the built-in ones and any .cube LUTs loaded in Editroom ("lut:<name>")."""
    return http.get("/api/looks").json()


@mcp.tool()
def export_project_file(include_media: bool = True, project_id: str | None = None) -> dict:
    """Gives a download link for the project as an Editroom project file: .editroom.zip (with its media, transcripts, tags,
    analysis and LUTs, to open on another machine) or .editroom.json (the project alone). Open it in Editroom from
    Projects › Import a project."""
    p = load(project_id)
    return {"download": f"{URL}/api/projects/{p['id']}/package?media={'true' if include_media else 'false'}"}


@mcp.tool()
def list_voices(search: str | None = None) -> list:
    """ElevenLabs voices: id, name, labels (gender, accent, age, use case) and description. search: words like "british female calm"."""
    r = http.get("/api/eleven/voices", params={"search": search} if search else {}).json()
    if r.get("error"):
        raise ValueError(r["error"])
    return [{"id": v["id"], "name": v["name"], "labels": v["labels"], "description": v["description"][:120]} for v in r["voices"][:60]]


def _generated(path: str, body: dict, project_id: str | None, said: str) -> dict:
    p = load(project_id)
    if body.get("track"):
        body["track_id"] = track_id(p, body.pop("track"))
    r = http.post(f"/api/projects/{p['id']}{path}", json={"project": p, **body})
    if r.status_code != 200:
        raise ValueError(r.json().get("detail", r.text))
    d = r.json()
    store(d["project"], said)
    return {"clip": clip_view(d["project"], d["clip"]), "media": {"id": d["asset"]["id"], "name": d["asset"]["name"],
            "duration": r3(d["asset"]["duration"])}}


@mcp.tool()
def generate_voiceover(text: str, start: float = 0.0, track: str | None = None, voice: str | None = None, speed: float = 1.0,
                       stability: float = 0.5, style: float = 0.0, gain_db: float = 0.0, duck_music: bool = True,
                       project_id: str | None = None) -> dict:
    """Records a voiceover with ElevenLabs and puts it on the timeline at `start`: on `track` (e.g. "A3"; made if missing; what's
    there is overwritten) or the first audio track free there. voice: an id or name from list_voices, or words like "british
    female" (default: the voice set in Settings). speed 0.7-1.2 (or change the clip's speed after with set_clip), stability
    0-1 (lower = more expressive), style 0-1 (more exaggerated). duck_music dips music clips under it. It's then a normal
    audio clip in the library and on the timeline (transcribed, so captions include it)."""
    return _generated("/generate/voiceover", {"text": text, "start": start, "track": track, "voice": voice, "speed": speed,
                                              "stability": stability, "style": style, "gain_db": gain_db, "duck": duck_music},
                      project_id, "added a voiceover")


@mcp.tool()
def generate_music(prompt: str, duration: float | None = None, start: float = 0.0, track: str | None = None,
                   instrumental: bool = True, gain_db: float = -6.0, replace_music: bool = False, duck_under_speech: bool = True,
                   project_id: str | None = None) -> dict:
    """Composes music with ElevenLabs and puts it on the timeline. prompt: genre, mood, tempo (BPM), instruments and how the
    energy moves, to fit the video (look at its frames and transcript first); no artist names. duration: seconds (3-600;
    default the edit's length from start). track: e.g. "A2" (made if missing) or the first free one. replace_music takes the
    other music clips off. duck_under_speech dips it wherever someone talks or a voiceover plays. Takes up to a minute or two."""
    return _generated("/generate/music", {"prompt": prompt, "seconds": duration, "start": start, "track": track,
                                          "instrumental": instrumental, "gain_db": gain_db, "replace": replace_music,
                                          "duck": duck_under_speech}, project_id, "added music")


@mcp.tool()
def save_project_as(name: str, empty_timeline: bool = False, project_id: str | None = None) -> dict:
    """Saves a copy of the project under a new name, with all its media and their tags, transcripts and analysis.
    empty_timeline true: the copy starts with nothing on the timeline (same library). The copy becomes the most recent
    project, so later calls without project_id work on it; open it in Editroom from Projects."""
    p = load(project_id)
    r = http.post(f"/api/projects/{p['id']}/save_as", json={"project": p, "name": name, "empty": empty_timeline}).json()
    return {"id": r["id"], "name": r["name"], "media": len(r["assets"]), "clips": len(r["clips"])}


@mcp.tool()
def set_markers(markers: list[dict], project_id: str | None = None) -> dict:
    """Replaces the markers: [{"time": seconds, "name": "..."}]."""
    p = load(project_id)
    p["markers"] = [{"id": nid(), "time": float(m["time"]), "name": m.get("name", ""), "tint": "yellow"} for m in markers]
    store(p, f"set {len(markers)} markers")
    return {"markers": len(markers)}


@mcp.tool()
def auto_edit(request: str, project_id: str | None = None) -> dict:
    """Builds or changes the cut with Local Magic (the local model reads the request; the planner picks moments and cuts to the beat).
    E.g. "a 30 second montage of the best moments, fast, Film print look, vertical"."""
    p = load(project_id)
    r = http.post(f"/api/projects/{p['id']}/magic", json={"request": request}).raise_for_status().json()
    if r.get("changed") and r.get("project"):
        store(r["project"], r["said"])
    return {"said": r["said"], "changed": r.get("changed"), "read_as": r.get("recipe")}


@mcp.tool()
def export(name: str | None = None, shape: str = "project", lufs: float | None = -14, height: int | None = None, codec: str = "h264",
           start: float | None = None, end: float | None = None, captions: bool = False, caption_style: str = "captions",
           project_id: str | None = None) -> dict:
    """Renders the edit to an MP4 on the Editroom machine (NVENC when there). shape: project | horizontal | vertical | square | portrait.
    lufs: -14 (web), -16 (podcasts), -23 (broadcast) or null. height: 720, 1080, 2160 or null for the project's.
    captions true burns in closed captions from the transcripts (caption_style as in add_captions) unless the timeline already
    has captions; either way an .srt is written next to the video whenever there are captions."""
    p = load(project_id)
    opts = {"name": name or p.get("name"), "shape": shape, "lufs": lufs, "height": height, "codec": codec, "start": start, "end": end,
            "captions": captions, "caption_style": caption_style}
    eid = http.post(f"/api/projects/{p['id']}/export", json={"options": opts}).raise_for_status().json()["id"]
    t0 = time.time()
    while time.time() - t0 < 3600:
        s = http.get(f"/api/exports/{eid}").json()
        if s["state"] in ("done", "failed", "cancelled"):
            return s
        time.sleep(2)
    return {"state": "still running", "id": eid}


if __name__ == "__main__":
    mcp.run()
