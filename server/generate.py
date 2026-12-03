"""Voiceovers and music from ElevenLabs, as ordinary media on the timeline: the file is saved with the project's uploads,
added to the library (so it gets a waveform, transcript and beat like any import) and placed as an audio clip that can be
moved, trimmed, cut and sped up like any other. Used by the editor, Claude (mcp_server.py) and Magic.

Generated media carry "generated": "voiceover" | "music" and what made them ("text" or "prompt") in the library.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import captions, layouts, library, projects
from .ai import eleven
from .config import settings


def _save(pid: str, data: bytes, stem: str) -> str:
    dest = Path(settings["upload_dir"]) / pid / "generated"
    dest.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\- ]+", "", stem).strip()[:48] or "audio"
    f, k = dest / f"{stem}.mp3", 2
    while f.exists():
        f, k = dest / f"{stem} {k}.mp3", k + 1
    f.write_bytes(data)
    return str(f)


def add_asset(p: dict, path: str, **meta) -> dict:
    a = library.read_asset(path)
    a.update(meta)
    p["assets"].append(a)
    return a


def place(p: dict, a: dict, start: float, track_id: str | None = None, gain_db: float = 0.0, fade_in: float = 0.0,
          fade_out: float = 0.0, length: float | None = None) -> dict:
    """The audio on a track at `start`: the given track (overwriting what's there) or the first one free there."""
    dur = min(length or a["duration"], a["duration"])
    start = max(0.0, start)
    if track_id:
        if not any(t["id"] == track_id for t in p["audioTracks"]):
            raise ValueError("That's not an audio track.")
        layouts._clear(p, track_id, start, start + dur)
    else:
        track_id = layouts.audio_tracks(p, 1, start, start + dur)[0]
    c = projects.clip(track_id, "audio", round(start, 4), round(dur, 4), assetID=a["id"], gainDB=gain_db,
                      fadeIn=min(fade_in, dur / 2), fadeOut=min(fade_out, dur / 2))
    p["clips"].append(c)
    return c


def _asset_of(p: dict, c: dict) -> dict:
    return projects.asset(p, c.get("assetID")) or {}


def is_music(p: dict, c: dict) -> bool:
    a = _asset_of(p, c)
    if c["kind"] != "audio" or c.get("linkID") or a.get("generated") == "voiceover":
        return False
    return a.get("generated") == "music" or (a.get("kind") == "audio" and a.get("duration", 0) >= 20)


def talking(p: dict) -> list[tuple[float, float]]:
    """When someone talks in the edit (from transcripts) or a voiceover plays: timeline spans."""
    spans = [(w["start"], w["end"]) for w in captions.words_on_timeline(p)]
    spans += [(c["start"], c["start"] + c["duration"]) for c in p["clips"]
              if c["kind"] == "audio" and _asset_of(p, c).get("generated") == "voiceover"]
    return spans


def duck_music(p: dict, depth: float = -12.0) -> int:
    """Volume curves that dip every music clip under talking and voiceovers. Returns how many clips got one."""
    spans = talking(p)
    n = 0
    for m in p["clips"]:
        if not is_music(p, m):
            continue
        pts = layouts.duck_points([(a - m["start"], b - m["start"]) for a, b in spans], m["duration"], depth)
        if pts:
            m["volume"] = pts
            n += 1
    return n


def duck_clip(p: dict, clip_id: str, depth: float = -12.0) -> int:
    """A curve on one clip that dips it under talking and voiceovers elsewhere. Returns how many dips."""
    m = next((c for c in p["clips"] if c["id"] == clip_id), None)
    if not m or m["kind"] != "audio":
        raise ValueError("Pick a sound clip.")
    own = _asset_of(p, m).get("id")
    spans = [(w["start"], w["end"]) for w in captions.words_on_timeline(p)]
    # Not its own words (when it's someone talking, not music).
    if not is_music(p, m):
        mine = captions.words_on_timeline({**p, "clips": [m]})
        spans = [s for s in spans if s not in {(w["start"], w["end"]) for w in mine}]
    spans += [(c["start"], c["start"] + c["duration"]) for c in p["clips"]
              if c["id"] != clip_id and c["kind"] == "audio" and _asset_of(p, c).get("generated") == "voiceover" and _asset_of(p, c).get("id") != own]
    pts = layouts.duck_points([(a - m["start"], b - m["start"]) for a, b in spans], m["duration"], depth)
    m["volume"] = pts or None
    return sum(1 for i, q in enumerate(pts) if q["db"] < 0 and (i == 0 or pts[i - 1]["db"] >= 0))


def voiceover(p: dict, text: str, start: float = 0.0, track_id: str | None = None, voice: str | None = None, speed: float = 1.0,
              stability: float = 0.5, style: float = 0.0, gain_db: float = 0.0, duck: bool = True) -> tuple[dict, dict]:
    data = eleven.speak(text, voice, speed=speed, stability=stability, style=style)
    words = " ".join(text.split()[:6])
    a = add_asset(p, _save(p["id"], data, f"Voiceover - {words}"), generated="voiceover", text=text, voice=voice)
    c = place(p, a, start, track_id, gain_db)
    if duck:
        duck_music(p)
    return a, c


def music(p: dict, prompt: str, seconds: float | None = None, start: float = 0.0, track_id: str | None = None,
          instrumental: bool = True, gain_db: float = -6.0, fade_out: float = 2.0, duck: bool = True,
          replace: bool = False) -> tuple[dict, dict]:
    """A new piece of music; seconds defaults to the edit's length. replace takes the old music off first."""
    if not seconds:
        length = projects.duration(p)
        seconds = max(10.0, min(600.0, length - start + 1.5)) if length > 0 else 30.0
    data = eleven.compose(prompt, seconds, instrumental)
    a = add_asset(p, _save(p["id"], data, "Music - " + " ".join(prompt.split()[:5])), generated="music", prompt=prompt)
    if replace:
        p["clips"] = [c for c in p["clips"] if not is_music(p, c)]
    c = place(p, a, start, track_id, gain_db, fade_in=0.3, fade_out=fade_out)
    if duck:
        duck_music(p)
    return a, c
