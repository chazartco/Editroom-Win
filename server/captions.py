"""Closed captions from the transcripts: short phrases timed to the words, as text clips on their own top track
(so they can be edited like any text), and as an .srt file next to an export.

Caption clips carry "caption": true. Style "karaoke" lights up each word as it's said (one clip per word, same phrase).
"""
from __future__ import annotations

import re

from . import projects
from .ai import speech

STYLES = ["captions", "karaoke", "boxed", "bold", "minimal", "youtube", "neon", "comic"]


def _song(p: dict, c: dict) -> bool:
    a = projects.asset(p, c.get("assetID")) or {}
    if a.get("generated"):
        return a["generated"] == "music"  # a generated voiceover gets captions however long it is
    return a.get("kind") == "audio" and a.get("duration", 0) >= 20


def words_on_timeline(p: dict) -> list[dict]:
    """Every spoken word heard in the edit, at its timeline time: [{"start", "end", "text"}], in order."""
    muted = {t["id"] for t in p["audioTracks"] if t.get("muted")}
    solo = {t["id"] for t in p["audioTracks"] if t.get("solo")}
    out = []
    for c in p["clips"]:
        if c["kind"] != "audio" or c["trackID"] in muted or (solo and c["trackID"] not in solo):
            continue
        if (c.get("gainDB") or 0) <= -40 or _song(p, c) or c.get("reversed"):
            continue
        a = projects.asset(p, c.get("assetID"))
        t = speech.cached(a["path"]) if a else None
        if not t or not t.get("words"):
            continue
        sp = float(c.get("speed") or 1)
        end = c["start"] + c["duration"]
        for w in t["words"]:
            s = c["start"] + (w["start"] - c["sourceStart"]) / sp
            e = c["start"] + (w["end"] - c["sourceStart"]) / sp
            mid = (s + e) / 2
            if c["start"] - 1e-3 <= mid < end and w["text"].strip():
                out.append({"start": max(s, c["start"]), "end": min(e, end), "text": w["text"].strip()})
    out.sort(key=lambda w: w["start"])
    # Two clips talking over each other: keep the earlier word's time, drop exact repeats.
    clean = []
    for w in out:
        if clean and abs(w["start"] - clean[-1]["start"]) < 0.02 and w["text"] == clean[-1]["text"]:
            continue
        clean.append(w)
    return clean


def phrases(words: list[dict], max_words: int = 5, max_seconds: float = 2.4, gap: float = 0.6) -> list[dict]:
    """Words grouped into short caption phrases: [{"start", "end", "words": [...]}]."""
    out: list[dict] = []
    cur: list[dict] = []

    def flush():
        if cur:
            out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "words": list(cur)})
            cur.clear()
    for w in words:
        if cur and (len(cur) >= max_words or w["start"] - cur[-1]["end"] > gap or w["end"] - cur[0]["start"] > max_seconds):
            flush()
        cur.append(w)
        if re.search(r"[.!?]$", w["text"]):
            flush()
    flush()
    # Each phrase stays up until the next starts (at most 0.5 s after its last word) and for at least 0.6 s.
    for i, ph in enumerate(out):
        nxt = out[i + 1]["start"] if i + 1 < len(out) else ph["end"] + 0.5
        ph["end"] = max(min(nxt, ph["end"] + 0.5), min(nxt, ph["start"] + 0.6))
    return out


def build(p: dict, style: str = "captions", y: float | None = None, size: float | None = None, max_words: int = 5) -> list[dict]:
    """Caption clips for the edit (added to p on a new top video track, replacing older captions). Returns them."""
    remove(p)
    words = words_on_timeline(p)
    if not words:
        return []
    track = projects.track("video")
    track["captions"] = True
    p["videoTracks"].append(track)
    vertical = p["height"] > p["width"]
    y = y if y is not None else (0.7 if vertical else 0.86)
    size = size or (78 if vertical else 64)
    made = []
    for ph in phrases(words, max_words=max_words):
        text = " ".join(w["text"] for w in ph["words"])
        spans = [(ph["start"], ph["end"], None)]
        if style == "karaoke":
            ws = ph["words"]
            spans = [(w["start"] if i else ph["start"], ws[i + 1]["start"] if i + 1 < len(ws) else ph["end"], w["text"])
                     for i, w in enumerate(ws)]
        for s, e, word in spans:
            if e - s < 0.04:
                continue
            c = projects.clip(track["id"], "text", round(s, 4), round(e - s, 4))
            fx = {"preset": style if style in STYLES else "captions"}
            if word:
                fx["highlight"] = {"words": [word], "color": "#FFE600"}
            c["text"].update({"string": text, "size": size, "x": 0.5, "y": y, "fx": fx})
            c["caption"] = True
            made.append(c)
    p["clips"] += made
    return made


def remove(p: dict) -> int:
    """Takes captions off (and their now-empty track)."""
    n = sum(1 for c in p["clips"] if c.get("caption"))
    p["clips"] = [c for c in p["clips"] if not c.get("caption")]
    used = {c["trackID"] for c in p["clips"]}
    if len(p["videoTracks"]) > 1:
        p["videoTracks"] = [t for t in p["videoTracks"] if not (t.get("captions") and t["id"] not in used)] or p["videoTracks"][:1]
    return n


def srt(p: dict, offset: float = 0.0) -> str:
    """The caption clips as SubRip text (one cue per phrase; karaoke's per-word clips are joined)."""
    cues: list[list] = []
    for c in sorted((c for c in p["clips"] if c.get("caption")), key=lambda c: c["start"]):
        s, e, text = c["start"] - offset, c["start"] + c["duration"] - offset, c["text"]["string"]
        if e <= 0:
            continue
        if cues and cues[-1][2] == text and s - cues[-1][1] < 0.05:
            cues[-1][1] = e
        else:
            cues.append([max(0.0, s), e, text])

    def ts(t: float) -> str:
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{ts(s)} --> {ts(e)}\n{text}\n" for i, (s, e, text) in enumerate(cues, 1))

