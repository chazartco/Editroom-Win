"""Local Magic's cut (port of AutoPlanner.swift) and turning it, or a recipe, into timeline edits.

AutoPlanner.decide is ported step for step: frame scores, best windows, round-robin in filming order,
whole-beat shot lengths, ending on a bar, starting the song where it lifts, dissolves on phrases.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from . import captions, fx, layouts, projects, ramps
from .ai.brain import Recipe


@dataclass
class Shot:
    asset: dict
    source: float
    duration: float
    exposure: float
    gainDB: float
    dissolve: bool
    score: float


@dataclass
class Music:
    asset: dict
    source: float
    duration: float
    fadeOut: float


@dataclass
class Decision:
    shots: list
    music: Music | None
    title: str
    look: str
    bpm: float | None
    titleAtEnd: bool = False
    notes: list = field(default_factory=list)


def percentile(v: list[float], p: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int((len(s) - 1) * p))] if s else 0.0


def scorer(all_samples: list[dict]):
    sharp_log = [math.log1p(s["sharpness"]) for s in all_samples]
    s10 = percentile(sharp_log, 0.1)
    s90 = max(percentile(sharp_log, 0.9), s10 + 1e-6)
    m90 = max(percentile([s["motion"] for s in all_samples], 0.9), 0.02)
    c90 = max(percentile([s["color"] for s in all_samples], 0.9), 0.05)

    def score(s: dict) -> float:
        sharp = min(1, max(0, (math.log1p(s["sharpness"]) - s10) / (s90 - s10)))
        exposure = 1 - min(1, abs(s["luma"] - 0.45) / 0.38)
        color = min(1, s["color"] / c90)
        motion = s["motion"] / m90
        q = 0.36 * sharp + 0.2 * exposure + 0.14 * color
        q += 0.16 if s.get("faces", 0) > 0 else 0
        q += 0.26 * (s["aesthetic"] + 1) / 2 if s.get("aesthetic") is not None else 0.12
        if s.get("utility") is True:
            q -= 0.35
        if motion > 1.1:
            q -= min(0.3, (motion - 1.1) * 0.3)
        return q
    return score


def _created_key(a: dict):
    try:
        return dt.datetime.fromisoformat(a["created"]).timestamp() if a.get("created") else None
    except Exception:
        return None


def decide(clips: list[tuple[dict, dict]], music: tuple[dict, dict] | None, recipe: Recipe = Recipe()) -> Decision | None:
    usable = [(a, an) for a, an in clips if an and an.get("samples")]
    if not usable:
        return None
    score = scorer([s for _, an in usable for s in an["samples"]])

    sources = []
    for i, (a, an) in enumerate(usable):
        sources.append({"i": i, "asset": a, "analysis": an, "scores": [score(s) for s in an["samples"]], "picked": []})
    sources.sort(key=lambda s: (_created_key(s["analysis"]) is None and _created_key(s["asset"]) is None,
                                _created_key(s["analysis"]) or _created_key(s["asset"]) or 0, s["i"]))
    all_scores = [x for s in sources for x in s["scores"]]
    floor = percentile(all_scores, 0.3)

    period = 60 / music[1]["bpm"] if music else None
    wanted = max(recipe.shots or 0, len(sources)) if recipe.every else recipe.shots
    sub = 1
    pace = 0.55 if recipe.pace == "fast" else 1.7 if recipe.pace == "calm" else 1
    long_beats, short_beats = 4, 2
    if period:
        long_beats = next((b for b in [2, 4, 8, 16] if b * period >= 1.5 * pace), 16)
        short_beats = long_beats // 2 if (long_beats // 2) * period >= 0.8 else long_beats
    per_shot = None
    if wanted:
        length = recipe.seconds or wanted * (2.5 if recipe.pace == "calm" else 0.9 if recipe.pace == "fast" else 1.5)
        per_shot = max(0.2 if recipe.every else 0.35, length / wanted)
        if recipe.every and period and per_shot < period * 0.9:
            sub = 2
            period = period / 2
        if period:
            b = max(1, int(per_shot / period))
            long_beats = short_beats = b
    rhythm = [True, False, False, True, True, False]

    def beats_for(k):
        return long_beats if rhythm[k % 6] else short_beats

    def length_for(k):
        if period:
            return beats_for(k) * period
        if per_shot:
            return per_shot * [1.08, 0.94, 1.0, 1.06, 0.92, 1.0][k % 6]
        return [2.4, 1.8, 2.1, 2.8, 1.7, 2.2][k % 6] * pace

    good = 0.0
    for s in sources:
        an = s["analysis"]
        step = an["duration"] / len(an["samples"]) if len(an["samples"]) > 1 else 2.5
        good += sum(1 for x in s["scores"] if x >= floor) * step
    target = recipe.seconds or (per_shot * (wanted or 1) if per_shot else min(40, max(12, good * 0.5)))
    if music:
        target = min(target, music[1]["duration"] - 2)

    def best_window(s, length, apart=0.3):
        an = s["analysis"]
        if s["asset"]["kind"] == "image":
            return (0.0, s["scores"][0] if s["scores"] else 0) if not s["picked"] else None
        limit = min(an["duration"], s["asset"]["duration"])
        if limit < length + 0.1:
            return None
        best = None
        best_wanted = None
        wanted_t = recipe.moments.get(s["asset"]["id"], [])
        times = [x["time"] for x in an["samples"]]
        start = 0.05
        while start + length <= limit - 0.05:
            end = start + length
            clear = all(end + apart <= p0 or start >= p1 + apart for p0, p1 in s["picked"])
            if clear:
                inside = [k for k, t in enumerate(times) if start <= t <= end]
                if inside:
                    vals = [s["scores"][k] for k in inside]
                    v = sum(vals) / len(vals) * 0.75 + min(vals) * 0.25
                    if best is None or v > best[1]:
                        best = (start, v)
                    edge = min(0.3, length / 4)
                    if any(start + edge <= w <= end - edge for w in wanted_t) and (best_wanted is None or v > best_wanted[1]):
                        best_wanted = (start, v)
            start += 0.25
        return best_wanted or best

    shots: list[Shot] = []
    shot_beats: list[int] = []
    total = 0.0
    rnd = 0
    while total < target:
        added = 0
        for s in sources:
            if not (total < target or (recipe.every and rnd == 0)):
                continue
            if rnd > 0 and min(s["analysis"]["duration"], s["asset"]["duration"]) < 12:
                continue
            apart = 4.0 if rnd > 0 else 0.3
            length = length_for(len(shots))
            beats = beats_for(len(shots))
            found = best_window(s, length + 0.08, apart)
            if found is None and (beats != short_beats or period is None):
                beats = short_beats
                length = short_beats * period if period else min(1.6, per_shot or 1.6)
                found = best_window(s, length + 0.08, apart)
            if found is None:
                continue
            w_start, w_score = found
            threshold = percentile(all_scores, 0.12) if (rnd == 0 or total < 18) else floor
            if not ((recipe.every and rnd == 0) or w_score >= threshold):
                continue
            if shots and shots[-1].asset["id"] == s["asset"]["id"] and len(sources) > 1:
                continue
            s["picked"].append((w_start, w_start + length))
            luma = [x["luma"] for x in s["analysis"]["samples"] if w_start <= x["time"] <= w_start + length]
            m = sum(luma) / len(luma) if luma else 0.45
            exposure = round(max(-0.5, min(0.5, math.log2(0.45 / max(0.05, m)) * 0.5)) * 10) / 10
            shots.append(Shot(s["asset"], w_start, length, exposure, 0, False, w_score))
            shot_beats.append(beats)
            total += length
            added += 1
        if added == 0:
            break
        rnd += 1
        if recipe.every:
            break

    # Short of the length: shots grow a beat (or a quarter second) at a time, in turn, as their clips allow.
    unit = period or 0.25
    grew = True
    an_dur = {s["asset"]["id"]: s["analysis"]["duration"] for s in sources}
    while total + unit <= target + 0.05 and grew:
        grew = False
        for i, s in enumerate(shots):
            if total + unit > target + 0.05:
                break
            if s.asset["kind"] != "video":
                continue
            if s.source + s.duration + unit > min(s.asset["duration"], an_dur.get(s.asset["id"], s.asset["duration"])) - 0.05:
                continue
            end = s.source + s.duration + unit
            if not all(j == i or o.asset["id"] != s.asset["id"] or end + 0.1 <= o.source or o.source + o.duration <= s.source
                       for j, o in enumerate(shots)):
                continue
            s.duration += unit
            shot_beats[i] += 1
            total += unit
            grew = True

    if recipe.every and recipe.seconds:
        limit = recipe.seconds
        while total > limit + 0.15 and len(shots) > len(sources):
            total -= shots.pop().duration
            shot_beats.pop()
        if total > limit + 0.15 and shots:
            last = len(shots) - 1
            if period:
                while total > limit + 0.15 and shot_beats[last] > 1:
                    shot_beats[last] -= 1
                    shots[last].duration -= period
                    total -= period
            else:
                cut = min(total - limit, shots[last].duration - 0.3)
                shots[last].duration -= max(0, cut)
                total -= max(0, cut)
    if not shots:
        return None

    asked = ("Title" if recipe.title == "" else recipe.title) if recipe.title is not None else ""
    d = Decision(shots, None, asked, "" if recipe.look in (None, "none") else recipe.look, None, recipe.titleAtEnd)

    if music and music[1].get("beats"):
        asset, m = music
        d.bpm = m["bpm"]
        grid, energy = list(m["beats"]), list(m["energy"])
        if sub == 2:
            g2 = []
            for i, b in enumerate(m["beats"]):
                g2.append(b)
                if i + 1 < len(m["beats"]):
                    g2.append((b + m["beats"][i + 1]) / 2)
            grid = g2
            energy = [e for e in m["energy"] for _ in (0, 1)]
        bar = 4 * sub
        phase = m["barPhase"] * sub
        step = (60 / m["bpm"]) / sub
        count = sum(shot_beats)
        extra = 0 if (recipe.every and recipe.seconds) else (bar - count % bar) % bar
        if extra > 0:
            last = len(d.shots) - 1
            s = d.shots[last]
            needed = s.duration + extra * step

            def fits(start):
                if s.asset["kind"] != "video":
                    return True
                if start < 0 or start + needed > s.asset["duration"] - 0.05:
                    return False
                return all(j == last or o.asset["id"] != s.asset["id"] or start + needed + 0.1 <= o.source
                           or start >= o.source + o.duration + 0.1 for j, o in enumerate(d.shots))
            start = next((x for x in [s.source, s.source - (needed - s.duration)] if fits(x)), None)
            if start is not None:
                shot_beats[last] += extra
                d.shots[last].source = start
            elif shot_beats[last] > bar - extra:
                shot_beats[last] -= bar - extra
            elif shot_beats[last] == bar - extra and last > 0 and not recipe.every:
                shot_beats.pop()
                d.shots.pop()
        total_beats = sum(shot_beats)
        while total_beats + 2 >= len(grid) and len(shot_beats) > 1:
            total_beats -= shot_beats.pop()
            d.shots.pop()
        best_beat, best_score = phase, -math.inf
        look = 8 * sub
        b = phase
        while b + total_beats + 1 < len(grid) and b + total_beats <= len(energy):
            window = energy[b:b + total_beats]
            mean = sum(window) / max(1, len(window))
            before = sum(energy[b - look:b]) / look if b >= look else mean
            seg = energy[b:min(len(energy), b + look)]
            after = sum(seg) / max(1, len(seg))
            sc = mean + 0.5 * max(0, after - before) - (0.05 if b == phase and b < bar else 0)
            if sc > best_score:
                best_beat, best_score = b, sc
            b += bar
        b0 = best_beat
        at = b0
        for i in range(len(d.shots)):
            nxt = min(at + shot_beats[i], len(grid) - 1)
            d.shots[i].duration = grid[nxt] - grid[at]
            d.shots[i].dissolve = sub == 1 and i > 0 and (at - b0) % 16 == 0
            at = nxt
        length = grid[at] - grid[b0]
        tail = min(1.2, max(0, m["duration"] - grid[at]))
        d.music = Music(asset, grid[b0], length + tail, tail + 0.6)
        for s in d.shots:
            if s.asset.get("hasAudio"):
                s.gainDB = -16
    else:
        for i, s in enumerate(d.shots):
            s.dissolve = i > 0 and i % 4 == 0
    for s in d.shots:
        if s.asset["kind"] == "video":
            s.source = max(0, min(s.source, s.asset["duration"] - s.duration - 0.02))
    return d


def moments(an: dict, limit: float, length: float = 2, count: int = 5, score=None) -> list[dict]:
    score = score or scorer(an["samples"])
    scores = [score(s) for s in an["samples"]]
    windows = []
    end = min(an["duration"], limit)
    ln = min(length, end)
    start = 0.0
    while start + ln <= end + 1e-6:
        inside = [k for k, s in enumerate(an["samples"]) if start <= s["time"] <= start + ln]
        if inside:
            vals = [scores[k] for k in inside]
            v = sum(vals) / len(vals) * 0.75 + min(vals) * 0.25
            windows.append((start, v, max(an["samples"][k]["faces"] for k in inside)))
        start += 0.25
    picked = []
    for w in sorted(windows, key=lambda w: -w[1]):
        if len(picked) >= count:
            break
        if all(w[0] + ln <= p["start"] or w[0] >= p["end"] for p in picked):
            picked.append({"start": round(w[0], 2), "end": round(w[0] + ln, 2), "score": round(w[1], 3), "faces": w[2]})
    return picked


# ---------------------------------------------------------------- Onto the timeline

FRAMES = {"vertical": (1080, 1920), "horizontal": (1920, 1080), "square": (1080, 1080)}


def fill_scale(asset: dict | None, w: int, h: int) -> float:
    """Scale (where 1 is fitted) that fills the frame with no bars."""
    if not asset or not asset.get("width") or not asset.get("height"):
        return 1.0
    aw, ah = asset["width"], asset["height"]
    fit = min(w / aw, h / ah)
    fill = max(w / aw, h / ah)
    return round(fill / fit, 4)


def is_song(a: dict) -> bool:
    if a.get("generated"):
        return a["generated"] == "music"  # made music is music at any length; a voiceover never is
    return a["kind"] == "audio" and a["duration"] >= 20


def style_title(c: dict, style: str | None) -> dict:
    """A title in a text preset (bold unless they asked for another), popping in."""
    c["text"].update({"size": 130, "fx": {"preset": style or "bold"}, "animation": "pop"})
    c["fadeIn"] = 0.12
    return c


def build(project: dict, d: Decision, title_style: str | None = None) -> dict:
    """A new cut from the decision, in place of what's on the timeline (Magic can be undone)."""
    p = dict(project)
    v1, v2 = p["videoTracks"][0]["id"], p["videoTracks"][1]["id"] if len(p["videoTracks"]) > 1 else None
    if not v2:
        p["videoTracks"] = p["videoTracks"] + [projects.track("video")]
        v2 = p["videoTracks"][1]["id"]
    if len(p["audioTracks"]) < 2:
        p["audioTracks"] = p["audioTracks"] + [projects.track("audio") for _ in range(2 - len(p["audioTracks"]))]
    a1, a2 = p["audioTracks"][0]["id"], p["audioTracks"][1]["id"]
    clips = []
    t = 0.0
    for i, s in enumerate(d.shots):
        grade = None
        if d.look or abs(s.exposure) > 0.01:
            grade = {"look": d.look or None, "lookIntensity": 1.0, "exposure": s.exposure, "contrast": 0, "saturation": 0,
                     "temperature": 0, "tint": 0}
        kind = "image" if s.asset["kind"] == "image" else "video"
        link = projects.new_id() if s.asset.get("hasAudio") and kind == "video" else None
        transform = None
        sc = fill_scale(s.asset, p["width"], p["height"])
        if abs(sc - 1) > 0.02 and p["width"] < p["height"]:
            transform = {"scale": sc, "x": 0, "y": 0}
        c = projects.clip(v1, kind, round(t, 4), round(s.duration, 4), assetID=s.asset["id"], sourceStart=round(s.source, 4),
                          grade=grade, linkID=link, transform=transform)
        if s.dissolve and i > 0:
            c["transitionIn"] = {"kind": "dissolve", "duration": 0.5}
        clips.append(c)
        if link:
            clips.append(projects.clip(a1, "audio", round(t, 4), round(s.duration, 4), assetID=s.asset["id"],
                                       sourceStart=round(s.source, 4), gainDB=s.gainDB, linkID=link))
        t += s.duration
    if d.music:
        clips.append(projects.clip(a2, "audio", 0.0, round(d.music.duration, 4), assetID=d.music.asset["id"],
                                   sourceStart=round(d.music.source, 4), fadeIn=0.2, fadeOut=round(min(d.music.fadeOut, d.music.duration / 2), 3)))
    if d.title:
        length = min(3.0, max(1.5, t / 4))
        start = max(0.0, t - length) if d.titleAtEnd else 0.0
        c = projects.clip(v2, "text", round(start, 4), round(length, 4), fadeIn=0.4, fadeOut=0.4)
        c["text"]["string"] = d.title
        clips.append(style_title(c, title_style))
    p["clips"] = clips
    return p


def visual(c: dict) -> bool:
    return c["kind"] in ("video", "image", "solid")


def close_gaps(p: dict) -> None:
    """Ripple the main track (and linked partners) so each clip starts where the one before ends: no gaps, no overlaps."""
    v1 = p["videoTracks"][0]["id"]
    main = sorted([c for c in p["clips"] if c["trackID"] == v1], key=lambda c: c["start"])
    t = 0.0
    for c in main:
        shift = c["start"] - t
        if abs(shift) > 1e-6:
            for o in p["clips"]:
                if o is c or (c.get("linkID") and o.get("linkID") == c["linkID"]):
                    o["start"] = round(o["start"] - shift, 4)
        t = c["start"] + c["duration"]


def _partners(p: dict, c: dict) -> list[dict]:
    return [o for o in p["clips"] if o is c or (c.get("linkID") and o.get("linkID") == c["linkID"])]


def apply_ramp(p: dict, targets: set | None = None) -> str:
    """Speed ramps that speed up into the cut: every other shot on the main track (or the targeted ones), with its sound."""
    v1 = p["videoTracks"][0]["id"]
    main = sorted([c for c in p["clips"] if c["kind"] == "video" and not c.get("freeze") and not c.get("reversed")
                   and (c["id"] in targets if targets else c["trackID"] == v1)], key=lambda c: c["start"])
    picked = main if targets else main[::2]
    for c in picked:
        for k in _partners(p, c):
            ramps.set_ramp(k, float(k.get("speed") or 1), 3.0, 0.01, 0.4)
    close_gaps(p)
    return f"added speed ramps to {len(picked)} shots" if picked else ""


def _window(an: dict, score, start: float, length: float) -> float | None:
    vals = [score(s) for s in an["samples"] if start <= s["time"] <= start + length]
    return sum(vals) / len(vals) * 0.75 + min(vals) * 0.25 if vals else None


def improve(p: dict, analyses: dict, beats: list[float], tighten: bool = False) -> list[str]:
    """Makes the cut that's there better without recutting it: each shot moves to its best moment nearby (same length),
    exposure is evened out, the weakest shots go, long shots are tightened (if asked) and cuts land on the beat."""
    v1 = p["videoTracks"][0]["id"]
    main = lambda: sorted([c for c in p["clips"] if c["trackID"] == v1 and c["kind"] in ("video", "image")], key=lambda c: c["start"])
    shots = [c for c in main() if c["kind"] == "video" and c.get("assetID") in analyses and not c.get("freeze")
             and not c.get("reversed") and not c.get("ramp")]
    samples = [s for c in shots for s in analyses[c["assetID"]]["samples"]]
    if not shots or not samples:
        return []
    score = scorer(samples)
    said, moved, graded = [], 0, 0
    scores = {}
    for c in shots:
        an, a = analyses[c["assetID"]], projects.asset(p, c["assetID"])
        length = c["duration"] * float(c.get("speed") or 1)
        limit = min(an["duration"], a["duration"]) - length - 0.05
        others = [(o["sourceStart"], o["sourceStart"] + o["duration"] * float(o.get("speed") or 1)) for o in shots
                  if o is not c and o["assetID"] == c["assetID"]]
        cur = _window(an, score, c["sourceStart"], length)
        best, best_v = c["sourceStart"], cur if cur is not None else -1e9
        x = max(0.05, c["sourceStart"] - 3)
        while x <= min(limit, c["sourceStart"] + 3):
            if all(x + length + 0.1 <= o0 or x >= o1 + 0.1 for o0, o1 in others):
                v = _window(an, score, x, length)
                if v is not None and v > best_v + 0.03:
                    best, best_v = x, v
            x += 0.25
        if abs(best - c["sourceStart"]) > 0.05:
            for k in _partners(p, c):
                k["sourceStart"] = round(best, 4)
            moved += 1
        scores[c["id"]] = best_v
        # Even exposure, as a new cut would (only where nobody set one).
        luma = [s["luma"] for s in an["samples"] if best <= s["time"] <= best + length]
        g = c.get("grade") or {}
        if luma and not g.get("exposure"):
            m = sum(luma) / len(luma)
            ev = round(max(-0.5, min(0.5, math.log2(0.45 / max(0.05, m)) * 0.5)) * 10) / 10
            if abs(ev) >= 0.1:
                c["grade"] = {"look": None, "lookIntensity": 1.0, "contrast": 0, "saturation": 0, "temperature": 0, "tint": 0, **g, "exposure": ev}
                graded += 1
    if moved:
        said.append(f"moved {moved} shots to their best moments")
    if graded:
        said.append(f"evened the exposure on {graded}")
    # The weakest shots go (at most a fifth of them, and only when there are more than four).
    if len(shots) > 4:
        floor = percentile(list(scores.values()), 0.2)
        weak = sorted((c for c in shots if scores.get(c["id"], 0) < floor and not (c.get("transform") or {}).get("crop")),
                      key=lambda c: scores[c["id"]])[:len(shots) // 5]
        if weak:
            gone = {k["id"] for c in weak for k in _partners(p, c)}
            p["clips"] = [c for c in p["clips"] if c["id"] not in gone]
            close_gaps(p)
            said.append(f"dropped {len(weak)} weak shot{'s' if len(weak) > 1 else ''}")
    if tighten:
        n = 0
        for c in main():
            if c["kind"] == "video" and c["duration"] > 3.5 and not c.get("ramp"):
                for k in _partners(p, c):
                    layouts.set_duration(k, 3.0)
                n += 1
        close_gaps(p)
        if n:
            said.append(f"tightened {n} long shots")
    if beats:
        n = 0
        for c in main()[:-1]:
            end = c["start"] + c["duration"]
            nb = min(beats, key=lambda b: abs(b - end))
            a = projects.asset(p, c.get("assetID")) or {}
            new = nb - c["start"]
            room = (a.get("duration", 1e9) - c["sourceStart"]) / float(c.get("speed") or 1) if c["kind"] == "video" else 1e9
            if 0.02 < abs(nb - end) <= 0.3 and 0.5 <= new <= room and not c.get("ramp"):
                for k in _partners(p, c):
                    layouts.set_duration(k, round(new, 4))
                close_gaps(p)
                n += 1
        if n:
            said.append(f"put {n} cuts on the beat")
    return said


def apply_zoom(p: dict, how: str, targets: set | None = None) -> str:
    """Moves on the main track's shots: slow (in and out in turn, Ken Burns), punch (every other shot closer), none."""
    v1 = p["videoTracks"][0]["id"]
    main = sorted([c for c in p["clips"] if (c["id"] in targets if targets else c["trackID"] == v1) and c["kind"] in ("video", "image")
                   and not (c.get("transform") or {}).get("crop")], key=lambda c: c["start"])  # cells of a split screen keep still
    if how == "none":
        n = 0
        for c in main:
            if (c.get("transform") or {}).get("to"):
                c["transform"].pop("to")
                n += 1
        return f"took the zoom off {n} shots" if n else ""
    for i, c in enumerate(main):
        base = dict(c.get("transform") or {"scale": 1, "x": 0, "y": 0})
        base.pop("to", None)
        s = float(base.get("scale", 1))
        if how == "slow":
            if i % 2 == 0:  # push in
                c["transform"] = layouts.zoom(base, 1.12)
            else:           # ease back out
                c["transform"] = {**base, "scale": round(s * 1.12, 4), "to": {"scale": s, "x": base.get("x", 0), "y": base.get("y", 0)}}
        elif how == "punch" and i % 2 == 1:
            c["transform"] = {**base, "scale": round(s * 1.3, 4)}
    return {"slow": f"added a slow zoom to {len(main)} shots", "punch": f"punched in on {len(main) // 2} shots"}[how] if main else ""


def apply_layout(p: dict, r: Recipe, pool: list[dict], at: float | None = None) -> tuple[str, str]:
    """A split-screen section (about 4 s) at the start, middle or end of the cut. Returns (said, note)."""
    v1 = p["videoTracks"][0]["id"]
    main = sorted([c for c in p["clips"] if c["trackID"] == v1 and c["kind"] in ("video", "image")], key=lambda c: c["start"])
    if not main:
        return "", "No shots on the main track for a split screen."
    end = main[-1]["start"] + main[-1]["duration"]
    dur = min(4.0, end)
    anchor = {"start": main[0]["start"], "middle": end / 2 - dur / 2, "end": end - dur,
              "playhead": at if at is not None else main[0]["start"]}[r.layoutAt]
    cuts = sorted({c["start"] for c in main} | {end})
    a = min((x for x in cuts if x <= end - min(2.0, dur)), key=lambda x: abs(x - anchor), default=main[0]["start"])
    dur = min(dur, end - a)
    layout = r.layout
    if p["width"] < p["height"]:  # vertical: stack rather than squeeze side by side
        layout = {"side_by_side": "stacked", "three_across": "three_stacked"}.get(layout, layout)
    n = len(layouts.layout_cells(layout)) - (1 if r.layoutMain == "cell" else 0)
    there = next((c for c in main if c["start"] <= a + 1e-6 < c["start"] + c["duration"]), None)
    mine = (there or {}).get("assetID")
    picks = [m for m in pool if m["asset"]["id"] != mine] or pool
    if not picks:
        return "", "A split screen needs more than one video."
    items = [picks[i % len(picks)] if i < len(picks) else {**picks[i % len(picks)], "source_start": picks[i % len(picks)]["source_start"] + 5 * (i // len(picks))}
             for i in range(n)]
    layouts.split_screen(p, a, dur, layout, items, main=r.layoutMain, sound="main", gap=0.006 if layout == "grid" else 0.0)
    where = {"start": "at the start", "middle": "in the middle", "end": "at the end", "playhead": "at the playhead"}[r.layoutAt]
    over = " over the main video" if r.layoutMain == "background" else ""
    return f"made a {layout.replace('_', ' ')} split screen{over} {where} ({dur:.1f} s)", ""


def apply_duck(p: dict, speech: dict) -> tuple[str, str]:
    """Volume curves that dip the music wherever someone talks (speech: asset id -> [(start, end)] in the file)."""
    songs = [c for c in p["clips"] if c["kind"] == "audio" and not c.get("linkID")
             and is_song(projects.asset(p, c.get("assetID")) or {"kind": "", "duration": 0})]
    if not songs:
        return "", "There's no music to duck."
    talk = []
    for c in p["clips"]:
        if c["kind"] != "audio" or not c.get("linkID") or c.get("assetID") not in speech:
            continue
        sp = c.get("speed") or 1
        heard = False
        for s0, s1 in speech[c["assetID"]]:
            a0 = max(c["start"] + (s0 - c["sourceStart"]) / sp, c["start"])
            b0 = min(c["start"] + (s1 - c["sourceStart"]) / sp, c["start"] + c["duration"])
            if b0 > a0:
                talk.append((a0, b0))
                heard = True
        if heard and (c.get("gainDB") or 0) < -3:
            c["gainDB"] = 0.0  # the talking comes up to full now the music makes room for it
    if not talk:
        return "", "No talking found under the music (are the transcripts finished?)."
    dips = 0
    for m in songs:
        pts = layouts.duck_points([(a0 - m["start"], b0 - m["start"]) for a0, b0 in talk], m["duration"], -14.0)
        if pts:
            m["volume"] = pts
            dips += sum(1 for i, q in enumerate(pts) if q["db"] < 0 and (i == 0 or pts[i - 1]["db"] >= 0))
    return (f"dipped the music under the talking ({'once' if dips == 1 else f'{dips} times'})", "") if dips else ("", "No talking found under the music.")


def apply_recipe(project: dict, r: Recipe, levels: dict | None = None, extras: dict | None = None) -> tuple[dict, list[str]]:
    """Changes asked of the edit that's there, without recutting it: look, frame, speed, music off, which files, levels,
    zoom, a split screen, music ducked under talking. extras: {"pool": split-screen media, "speech": talking times, "notes": []}."""
    import copy

    p = copy.deepcopy(project)
    said = []
    extras = extras or {}
    notes = extras.setdefault("notes", [])
    T = extras.get("targets") or set()  # only these clips, when they said "this clip" or "here"
    mine = lambda c: not T or c["id"] in T
    if r.frame != "unchanged":
        w, h = FRAMES[r.frame]
        p["width"], p["height"] = w, h
        for c in p["clips"]:
            if c["kind"] in ("video", "image"):
                sc = fill_scale(projects.asset(p, c.get("assetID")), w, h)
                c["transform"] = {"scale": sc, "x": 0, "y": 0} if abs(sc - 1) > 0.02 else None
        said.append(f"made it {r.frame} ({w}×{h})")
    if r.look is not None:
        for c in p["clips"]:
            if visual(c) and mine(c):
                g = dict(c.get("grade") or {"lookIntensity": 1.0, "exposure": 0, "contrast": 0, "saturation": 0, "temperature": 0, "tint": 0})
                g["look"] = None if r.look == "none" else r.look
                c["grade"] = g
        where = "the selected clips" if T else "every shot"
        name = "LUT " + r.look[4:] if str(r.look).startswith("lut:") else r.look
        said.append(f"took the looks off {where}" if r.look == "none" else f"put {name} on {where}")
    removed = set()
    if r.takeOut:
        removed |= {c["id"] for c in p["clips"] if c.get("assetID") in r.takeOut}
        said.append("took out " + ", ".join(r.mediaNames))
    if r.keepOnly:
        removed |= {c["id"] for c in p["clips"] if c.get("assetID") and c["assetID"] not in r.keepOnly
                    and (r.clearRest or c["kind"] != "audio" or not is_song(projects.asset(p, c["assetID"]) or {"kind": "", "duration": 0}))}
        if r.clearRest:
            removed |= {c["id"] for c in p["clips"] if c["kind"] in ("text", "solid")}
        said.append("kept only " + ", ".join(r.mediaNames))
    if r.music == "off":
        songs = {c["id"] for c in p["clips"] if c["kind"] == "audio" and not c.get("linkID")
                 and is_song(projects.asset(p, c.get("assetID")) or {"kind": "", "duration": 0})}
        removed |= songs
        if songs:
            said.append("took the music out")
    if removed:
        p["clips"] = [c for c in p["clips"] if c["id"] not in removed]
        close_gaps(p)
    if r.speed and abs(r.speed - 1) > 1e-6:
        v1 = p["videoTracks"][0]["id"]
        main = sorted([c for c in p["clips"] if (c["id"] in T if T else c["trackID"] == v1) and c["kind"] == "video"],
                      key=lambda c: c["start"])
        for c in main:
            old = c["duration"]
            asset = projects.asset(p, c.get("assetID"))
            new = old * c.get("speed", 1) / r.speed
            if asset and r.speed < 1:
                # Slower needs more source than the clip may have after it; keep inside the file.
                new = min(new, (asset["duration"] - c["sourceStart"]) / r.speed)
            for o in p["clips"]:
                if o is c or (c.get("linkID") and o.get("linkID") == c["linkID"]):
                    o["speed"] = r.speed
                    o["duration"] = round(new, 4)
        close_gaps(p)
        said.append(f"set the speed to {r.speed:g}×")
    if r.levelAudio and levels:
        n = 0
        for c in p["clips"]:
            if c["id"] in levels and mine(c):
                c["gainDB"] = round(levels[c["id"]], 1)
                n += 1
        said.append(f"brought {n} audio clips to one level")
    if r.title is not None:
        v2 = p["videoTracks"][1]["id"] if len(p["videoTracks"]) > 1 else None
        if not v2:
            p["videoTracks"].append(projects.track("video"))
            v2 = p["videoTracks"][-1]["id"]
        # Over the picture: the end of the last shot, not the music's tail.
        end = max((c["start"] + c["duration"] for c in p["clips"] if visual(c)), default=projects.duration(p))
        length = min(3.0, max(1.5, end / 4)) if end else 3.0
        start = max(0.0, end - length) if r.titleAtEnd else 0.0
        if extras.get("at") is not None and r.scope == "playhead":
            start = float(extras["at"])  # "a title here"
        c = projects.clip(v2, "text", round(start, 4), round(length, 4), fadeIn=0.4, fadeOut=0.4)
        c["text"]["string"] = r.title or "Title"
        p["clips"].append(style_title(c, r.titleStyle))
        said.append("added a title" + (" at the end" if r.titleAtEnd else ""))
    if r.layout:
        done, note = apply_layout(p, r, extras.get("pool") or [], extras.get("at"))
        said += [done] if done else []
        notes += [note] if note else []
    if r.zoom:
        done = apply_zoom(p, r.zoom, T or None)
        said += [done] if done else []
    if r.transition:
        # Transitions into each shot on the main track after the first (or into the clips they meant).
        v1 = p["videoTracks"][0]["id"]
        shots = sorted([c for c in p["clips"] if c["kind"] in ("video", "image") and (c["id"] in T if T else c["trackID"] == v1)],
                       key=lambda c: c["start"])
        shots = shots if T else shots[1:]
        length = 0.35 if r.pace == "fast" else 0.8 if r.pace == "calm" else 0.5
        for i, c in enumerate(shots):
            kind = fx.VARIETY[i % len(fx.VARIETY)] if r.transition == "vary" else r.transition
            c["transitionIn"] = None if kind == "none" else {"kind": kind, "duration": length}
        if shots:
            said.append("took the transitions out" if r.transition == "none" else
                        f"added {'a mix of ' if r.transition == 'vary' else ''}{fx.TRANSITIONS.get(r.transition, {}).get('label', '').lower() + ' ' if r.transition != 'vary' else ''}"
                        f"transitions into {len(shots)} shots")
    if r.effects:
        clips = [c for c in p["clips"] if c["kind"] in ("video", "image") and mine(c)]
        if r.effects == ["none"]:
            n = sum(1 for c in clips if c.get("effects"))
            for c in clips:
                c["effects"] = None
            said += [f"took the effects off {n} clips"] if n else []
        else:
            for c in clips:
                have = c.get("effects") or []
                for name in r.effects:
                    if name in fx.EFFECTS:
                        e = next((x for x in have if x["type"] == name), None)
                        if e:
                            e["amount"] = r.effectAmount
                        else:
                            have.append({"type": name, "amount": r.effectAmount})
                c["effects"] = have
            labels = ", ".join(fx.EFFECTS[n]["label"].lower() for n in r.effects if n in fx.EFFECTS)
            said += [f"added {labels} to {'the selected clips' if T else f'{len(clips)} clips'}"] if clips and labels else []
    if r.audioEffects:
        # The sound of the chosen clips (a chosen video clip's linked sound too); otherwise the talking: sound from the
        # camera files and voiceovers, not the music (or every sound clip, when that's all there is).
        links = {c.get("linkID") for c in p["clips"] if c["id"] in T and c.get("linkID")}
        sound = [c for c in p["clips"] if c["kind"] == "audio"]
        if T:
            clips = [c for c in sound if c["id"] in T or c.get("linkID") in links]
        else:
            def talking(c):
                a = projects.asset(p, c.get("assetID")) or {}
                return a.get("kind") == "video" or "voice" in (a.get("name") or "").lower()
            clips = [c for c in sound if talking(c)] or sound
        if r.audioEffects == ["none"]:
            n = sum(1 for c in clips if c.get("audioEffects"))
            for c in clips:
                c["audioEffects"] = None
            said += [f"took the audio effects off {n} clips"] if n else []
        else:
            for c in clips:
                have = c.get("audioEffects") or []
                for name in r.audioEffects:
                    if name in fx.AUDIO_EFFECTS:
                        e = next((x for x in have if x["type"] == name), None)
                        if e:
                            e["amount"] = r.audioAmount
                        else:
                            have.append({"type": name, "amount": r.audioAmount})
                c["audioEffects"] = have
            labels = ", ".join(fx.AUDIO_EFFECTS[n]["label"].lower() for n in r.audioEffects if n in fx.AUDIO_EFFECTS)
            said += [f"added {labels} to the sound of {'the selected clips' if T else f'{len(clips)} clips'}"] if clips and labels else []
    if r.ramp:
        done = apply_ramp(p, T or None)
        said += [done] if done else []
    if r.duck:
        done, note = apply_duck(p, extras.get("speech") or {})
        said += [done] if done else []
        notes += [note] if note else []
    if r.titleStyle and r.title is None:
        n = 0
        for c in p["clips"]:
            if c["kind"] == "text" and not c.get("caption"):
                style_title(c, r.titleStyle)
                n += 1
        said += [f"made the titles {r.titleStyle}"] if n else []
    if r.captions:
        n = len(captions.build(p, r.captionStyle))
        if n:
            said.append(f"added {n} captions" + (" (word by word)" if r.captionStyle == "karaoke" else ""))
        else:
            notes.append("No speech found for captions (are the transcripts finished?).")
    return p, said
