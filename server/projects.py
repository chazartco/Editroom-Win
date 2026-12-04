"""Projects on disk, in the Mac app's field names (width, height, fps, videoTracks, audioTracks, clips, assets…)."""
from __future__ import annotations

import datetime as dt
import json
import threading
import uuid
from pathlib import Path

from .config import sub

FOLDER = sub("projects")
_lock = threading.Lock()


def new_id() -> str:
    return str(uuid.uuid4()).upper()


def track(kind: str) -> dict:
    return {"id": new_id(), "kind": kind, "hidden": False, "muted": False, "gainDB": 0, "solo": False, "locked": False}


def blank(name: str = "Untitled") -> dict:
    return {
        "id": new_id(),
        "name": name,
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "settingsLocked": False,
        "videoTracks": [track("video"), track("video")],
        "audioTracks": [track("audio"), track("audio")],
        "clips": [],
        "assets": [],
        "markers": [],
        "inPoint": None,
        "outPoint": None,
        "magicHistory": [],
        "modified": dt.datetime.now().isoformat(),
    }


def clip(track_id: str, kind: str, start: float, duration: float, **kw) -> dict:
    c = {
        "id": new_id(), "trackID": track_id, "kind": kind, "assetID": None, "start": start, "duration": duration,
        "sourceStart": 0.0, "speed": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "gainDB": 0.0, "linkID": None,
        "color": {"r": 0.16, "g": 0.16, "b": 0.2, "a": 1},
        "text": {"string": "Text", "fontName": "", "bold": True, "size": 110, "color": {"r": 1, "g": 1, "b": 1, "a": 1}, "x": 0.5, "y": 0.5},
        "grade": None, "transform": None, "transitionIn": None, "freeze": None, "reversed": None,
    }
    c.update(kw)
    return c


def path(pid: str) -> Path:
    safe = "".join(ch for ch in pid if ch.isalnum() or ch == "-")
    return FOLDER / f"{safe}.json"


def load(pid: str) -> dict:
    p = path(pid)
    if not p.exists():
        raise FileNotFoundError(pid)
    return json.loads(p.read_text("utf-8"))


def now() -> str:
    return dt.datetime.now().isoformat(timespec="microseconds")


def keep_new_media(project: dict) -> list[dict]:
    """A whole project sent back to be saved (by the editor or an agent) was loaded at some point; media imported since
    then isn't in it. Without this, saving that older copy dropped the new media: an upload while Claude was making a
    voiceover vanished when the voiceover was saved. Media added after the copy's `modified` time is kept (media
    removed in the copy was there when it was loaded, so it stays removed). Returns the media it kept."""
    base = project.get("modified")
    try:
        stored = load(project["id"])
    except (FileNotFoundError, ValueError):
        return []
    if not base:
        return []
    base_t = _when(base)
    have = {a["id"] for a in project.get("assets", [])}
    kept = [a for a in stored.get("assets", []) if a["id"] not in have and a.get("added") and _when(a["added"]) > base_t]
    project.setdefault("assets", []).extend(kept)
    return kept


def _when(s: str) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return dt.datetime.min


def save(project: dict) -> dict:
    project["modified"] = now()
    with _lock:
        p = path(project["id"])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(project, indent=1), "utf-8")
        tmp.replace(p)
    return project


def copy_of(project: dict, name: str, empty: bool = False) -> dict:
    """Save As: a new project with the same media (and so all their tags, transcripts and analysis, which are kept per
    file). empty: nothing on the timeline (fresh tracks, no markers, no in/out)."""
    p = json.loads(json.dumps(project))
    p["id"], p["name"] = new_id(), name
    for a in p.get("assets", []):
        a.pop("status", None)
    if empty:
        fresh = blank(name)
        for k in ("videoTracks", "audioTracks", "clips", "markers", "inPoint", "outPoint", "magicHistory"):
            p[k] = fresh[k]
    return p


def listing() -> list[dict]:
    out = []
    for p in FOLDER.glob("*.json"):
        try:
            d = json.loads(p.read_text("utf-8"))
            out.append({"id": d["id"], "name": d.get("name", "Untitled"), "modified": d.get("modified"),
                        "clips": len(d.get("clips", [])), "assets": len(d.get("assets", []))})
        except Exception:
            continue
    return sorted(out, key=lambda d: d.get("modified") or "", reverse=True)


def delete(pid: str) -> None:
    path(pid).unlink(missing_ok=True)


def asset(project: dict, aid: str | None) -> dict | None:
    return next((a for a in project["assets"] if a["id"] == aid), None) if aid else None


def duration(project: dict) -> float:
    return max((c["start"] + c["duration"] for c in project["clips"]), default=0.0)
