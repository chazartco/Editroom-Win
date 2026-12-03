"""Local Magic: a typed request turned into an edit with the local model, the analysis and the planner,
all on your own machines. Every Magic edit comes back as a new project the browser can undo."""
from __future__ import annotations

import copy
import dataclasses
import re
import statistics

from . import analysis, generate, jobs, planner, projects, thumbnail, tools
from .ai import brain, eleven, llm, setup, speech, tags as scene

CANT = ("Local can't do {what}. It can change the length, the pace, the look, the music, the frame shape (vertical, square), "
        "the speed, add a title, level the audio, zoom the shots, make a split screen, dip the music under talking, "
        "add transitions, video effects and audio effects (reverb, echo, compressor, noise reduction…), "
        "and pick which files to use or take out, by name or by what they show. "
        "For anything more, connect Claude Desktop (Settings › Claude).")


def _progress(pid: str, text: str) -> None:
    jobs.events.emit("magic", project=pid, status=text)


def _shows(project: dict):
    by_id = {a["id"]: a for a in project["assets"]}

    def shows(aid: str):
        a = by_id.get(aid)
        return scene.cached(a["path"]) if a else None
    return shows


def clip_loudness(asset: dict, start: float, dur: float) -> float | None:
    r = tools.run([tools.ffmpeg(), "-hide_banner", "-nostats", "-ss", f"{max(0, start):.3f}", "-t", f"{max(0.4, dur):.3f}", "-i", asset["path"],
                   "-vn", "-af", "ebur128=framelog=quiet", "-f", "null", "-"], timeout=300)
    m = re.findall(r"I:\s+(-?[\d.]+|-inf)\s+LUFS", r.stderr.decode(errors="replace"))
    if not m or m[-1] == "-inf" or float(m[-1]) < -60:
        return None
    return float(m[-1])


def level_gains(project: dict) -> tuple[dict, list[str]]:
    """Clip gains that bring every audible audio clip to the same loudness (the middle one's), as heard."""
    muted = {t["id"] for t in project["audioTracks"] if t.get("muted") or t.get("locked")}
    measured, silent = {}, []
    for c in project["clips"]:
        if c["kind"] != "audio" or c["trackID"] in muted:
            continue
        a = projects.asset(project, c.get("assetID"))
        if not a:
            continue
        loud = clip_loudness(a, c["sourceStart"], c["duration"] * float(c.get("speed") or 1))
        if loud is None:
            silent.append(a["name"])
            continue
        measured[c["id"]] = (loud + float(c.get("gainDB") or 0), float(c.get("gainDB") or 0))
    if not measured:
        return {}, silent
    target = statistics.median(v[0] for v in measured.values())
    return {cid: max(-30.0, min(20.0, g + (target - heard))) for cid, (heard, g) in measured.items()}, sorted(set(silent))


def _ensure_analysis(pid: str, assets: list[dict]) -> list[tuple[dict, dict]]:
    out = []
    for i, a in enumerate(assets):
        an = analysis.cached_clip(a["path"])
        if an is None:
            _progress(pid, f"Looking at {a['name']} ({i + 1} of {len(assets)})")
            jobs.set_state(a["path"], "analysis", "working")
            an = analysis.clip(a)
            jobs.set_state(a["path"], "analysis", "ready" if an else "failed")
        if an:
            out.append((a, an))
    return out


def hook_title(project: dict) -> str:
    """A short thumbnail-style title for the video, written by the local model from what's said and shown in it."""
    said, shows = [], []
    in_edit = {c.get("assetID") for c in project["clips"] if c["kind"] in ("video", "audio")}
    for a in project["assets"]:
        if a["kind"] != "video" or (in_edit and a["id"] not in in_edit):
            continue
        t = speech.cached(a["path"])
        if t and t.get("words"):
            said.append(" ".join(w["text"] for w in t["words"][:80]))
        tg = scene.cached(a["path"])
        if tg:
            shows += [x["name"] for x in sorted(tg.get("tags", []), key=lambda x: -x.get("confidence", 0))[:5]]
    fallback = (project.get("name") or "WATCH THIS").upper()
    if not said and not shows:
        return fallback
    try:
        out = llm.chat("You write YouTube thumbnail titles. Reply with ONE title only: 2 to 5 words, ALL CAPS, a curiosity "
                       "hook or surprise that fits the video, no emojis, no hashtags, no quotes, no full stop.",
                       "What's said in the video: " + " / ".join(said)[:2500] + "\nWhat it shows: " + ", ".join(dict.fromkeys(shows)),
                       temperature=0.8)
    except llm.LLMError:
        return fallback
    line = next((l for l in out.splitlines() if l.strip()), "").strip().strip('"\'“”*#').rstrip(".")
    words = line.upper().split()
    return " ".join(words[:6]) if words else fallback


def _about(p: dict) -> tuple[str, str]:
    """(what's said, what it shows) in the edit, for the local model."""
    said, shows = [], []
    in_edit = {c.get("assetID") for c in p["clips"]}
    for a in p["assets"]:
        if a["kind"] != "video" or (in_edit and a["id"] not in in_edit):
            continue
        t = speech.cached(a["path"])
        if t and t.get("words"):
            said.append(" ".join(w["text"] for w in t["words"][:80]))
        tg = scene.cached(a["path"])
        if tg:
            shows += [x["name"] for x in sorted(tg.get("tags", []), key=lambda x: -x.get("confidence", 0))[:5]]
    return " / ".join(said)[:2500], ", ".join(dict.fromkeys(shows))


def music_brief(p: dict, request: str) -> str:
    """A prompt for ElevenLabs music that fits the video, written by the local model."""
    said, shows = _about(p)
    length = projects.duration(p)
    looks = {(c.get("grade") or {}).get("look") for c in p["clips"]} - {None}
    fallback = "Upbeat modern instrumental, warm and positive, light drums and synths, 110 BPM, builds gently, clean ending"
    try:
        out = llm.chat("You write prompts for an AI music generator, to score a video. Reply with ONE line under 45 words: genre, "
                       "mood, tempo in BPM, main instruments, and how the energy moves. Instrumental. No artist or song names.",
                       f"The person asked: {request}\nWhat's said in the video: {said or 'nothing'}\nWhat it shows: {shows or 'unknown'}\n"
                       f"Length: {length:.0f} seconds. Colour look: {', '.join(looks) or 'natural'}.", temperature=0.7)
    except llm.LLMError:
        return fallback
    line = next((l for l in out.splitlines() if l.strip()), "").strip().strip('"\'“”*')
    return line[:400] or fallback


def narration(p: dict, request: str, at_end: bool) -> str:
    """A short voiceover script, written by the local model."""
    said, shows = _about(p)
    where = "the end (a sign-off that invites a follow or comment)" if at_end else "the start (a hook that makes people keep watching)"
    try:
        out = llm.chat(f"You write voiceovers for short videos. Write one for {where}: one or two spoken sentences, under 30 words, "
                       "natural and friendly. Reply with the words only, no quotes, no stage directions.",
                       f"The person asked: {request}\nWhat's said in the video: {said or 'nothing'}\nWhat it shows: {shows or 'unknown'}",
                       temperature=0.7)
    except llm.LLMError:
        return hook_title(p).capitalize() + "."
    text = " ".join(l.strip() for l in out.splitlines() if l.strip()).strip('"\'“”')
    return text[:400] or hook_title(p).capitalize() + "."


def _generate(p: dict, r, pid: str, request: str, said: list, notes: list) -> str | None:
    """New music and/or a voiceover from ElevenLabs. Returns an error to show when nothing else was done."""
    err = None
    if r.genMusic:
        try:
            _progress(pid, "Writing a music brief")
            brief = music_brief(p, request)
            _progress(pid, "Composing music with ElevenLabs (up to a minute or two)")
            a, c = generate.music(p, brief, replace=True)
            said.append(f"composed {c['duration']:.0f} s of music for it (\"{brief[:90]}\")")
        except (eleven.ElevenError, ValueError) as e:
            err = str(e)
            notes.append(err)
    if r.voiceover:
        try:
            text = r.voiceText or narration(p, request, r.voiceAt == "end")
            _progress(pid, "Recording the voiceover with ElevenLabs")
            a, c = generate.voiceover(p, text, start=0.3, voice=r.voiceHint, duck=False)
            if r.voiceAt == "end":
                end = max((k["start"] + k["duration"] for k in p["clips"] if k["kind"] in ("video", "image")), default=c["duration"])
                c["start"] = round(max(0.0, end - c["duration"] - 0.3), 4)
            generate.duck_music(p)
            said.append(f"added a voiceover: \"{text[:100]}\"")
        except (eleven.ElevenError, ValueError) as e:
            err = str(e)
            notes.append(err)
    return err


def _thumbnail(p: dict, r, pid: str) -> dict:
    _progress(pid, "Making the thumbnail")
    title = r.title if r.title else hook_title(p)
    frames = None
    if r.moments:  # "a thumbnail of the drums": a frame that shows what they named
        aid = next((a for a in r.shown if a in r.moments), next(iter(r.moments)))
        frames = [{"asset_id": aid, "time": r.moments[aid][len(r.moments[aid]) // 2]}]
    return thumbnail.make(p, {"title": title, "style": r.titleStyle or "clickbait", "count": 1, "frames": frames})


def _extras(project: dict, r) -> dict:
    """What a split screen and ducking need: each video's best moment, and when people talk in each file."""
    out: dict = {"notes": []}
    vids = [a for a in project["assets"] if a["kind"] == "video"]
    if r.layout:
        pool = []
        for a in vids:
            an = analysis.cached_clip(a["path"])
            best = planner.moments(an, a["duration"], length=4, count=1) if an and an.get("samples") else []
            pool.append({"asset": a, "source_start": best[0]["start"] if best else min(2.0, max(0.0, a["duration"] - 5))})
        out["pool"] = pool
    if r.duck:
        talk = {}
        for a in vids:
            t = speech.cached(a["path"])
            if t and t.get("words"):
                talk[a["id"]] = [(s["start"], s["end"]) for s in speech.sentences(t)]
        out["speech"] = talk
    return out


def _targets(p: dict, r, selection: list[str] | None, playhead: float | None) -> set:
    """The clips a scoped request means: the selection, or what's under the playhead (with linked partners)."""
    ids: set = set()
    if r.scope == "selection":
        ids = set(selection or [])
    elif r.scope == "playhead" and playhead is not None:
        ids = {c["id"] for c in p["clips"] if c["start"] - 1e-6 <= playhead < c["start"] + c["duration"]
               and not c.get("caption")}
    links = {c["linkID"] for c in p["clips"] if c["id"] in ids and c.get("linkID")}
    return ids | {c["id"] for c in p["clips"] if c.get("linkID") in links}


def _improve(p: dict, r, pid: str, request: str) -> list[str]:
    vids = {c["assetID"] for c in p["clips"] if c["kind"] == "video" and c.get("assetID")}
    assets = [a for a in p["assets"] if a["id"] in vids]
    analyses = {a["id"]: an for a, an in _ensure_analysis(pid, assets)}
    beats = []
    for c in p["clips"]:
        a = projects.asset(p, c.get("assetID"))
        if c["kind"] == "audio" and not c.get("linkID") and a and planner.is_song(a):
            m = analysis.cached_music(a["path"])
            if m and m.get("beats"):
                sp = float(c.get("speed") or 1)
                beats += [c["start"] + (b - c["sourceStart"]) / sp for b in m["beats"]
                          if c["sourceStart"] <= b <= c["sourceStart"] + c["duration"] * sp]
    _progress(pid, "Improving the cut")
    tighten = r.pace == "fast" or brain._any(request.lower(), ["tighten", "snappier", "shorter", "faster", "punch it up"])
    return planner.improve(p, analyses, sorted(beats), tighten)


def run(project: dict, request: str, pointed: list[str] | None = None, selection: list[str] | None = None,
        playhead: float | None = None) -> dict:
    pid = project["id"]
    pointed_set = set(pointed or [])
    media = project["assets"]
    shows = _shows(project)
    has_edit = any(c["kind"] in ("video", "image") for c in project["clips"])
    notes = []
    _progress(pid, "Reading your request")
    try:
        r = brain.recipe(request, media, pointed_set, has_edit, shows)
        engine = f"{llm.settings['llm']['model']}"
    except llm.LLMError as e:
        r = brain.finish(brain.recipe_without_model(request, media, pointed_set, has_edit, shows), request)
        engine = "word rules (the model server didn't answer)"
        notes.append(str(e))
        setup.run()  # look for it again for next time
    from . import looks as _looks
    for lut in _looks.user_luts():  # "use my Kodak LUT": a loaded .cube named in the request
        if lut[4:].lower() in request.lower():
            r.look = lut
            brain._drop_cannot(r, [lut[4:].lower(), "look", "lut"])
    if r.title == "":
        _progress(pid, "Writing a title")
        r.title = hook_title(project)
    # ("create a thumbnail" reads as a new video to the word rules: a thumbnail on its own doesn't recut)
    if r.thumbnail and dataclasses.replace(r, thumbnail=False, titleStyle=None, title=None, wholeLibrary=False, shots=None).is_empty:
        # Only a thumbnail: the edit stays as it is.
        try:
            th = _thumbnail(project, r, pid)
        except (ValueError, RuntimeError) as e:
            return {"changed": False, "said": f"Couldn't make a thumbnail: {e}", "recipe": r.summary, "engine": engine, "notes": notes}
        return {"changed": False, "said": f"Made a thumbnail: {th['file']}" + (f" ({th['title']})" if th.get("title") else "") + ".",
                "thumbnail": th, "recipe": r.summary, "engine": engine, "notes": notes}
    if r.is_empty and not brain.is_general(request):
        what = r.cannotDo or "that"
        text = ("Local only edits your video, so it left it as it was." if "?" in request and not r.cannotDo else CANT.format(what=what))
        return {"changed": False, "said": text, "recipe": r.summary, "engine": engine, "notes": notes}

    p = copy.deepcopy(project)
    said: list[str] = []
    targets = _targets(p, r, selection, playhead)
    if r.scope and not targets:
        return {"changed": False, "said": "Select the clips you mean first (or put the playhead on one), then ask again.",
                "recipe": r.summary, "engine": engine, "notes": notes}
    # "Improve it" works on the cut that's there; a new length, shot count or new music still recuts.
    improving = (r.improve and has_edit and not targets and not r.wholeLibrary and r.seconds is None and r.shots is None
                 and r.music != "add")
    recut = not targets and not improving and (not has_edit or r.wholeLibrary or brain.is_general(request) or r.seconds is not None
                                               or r.pace != "unchanged" or r.shots is not None or r.music == "add")
    if recut:
        if r.frame != "unchanged":
            p["width"], p["height"] = planner.FRAMES[r.frame]
        in_edit = {c.get("assetID") for c in p["clips"] if c["kind"] in ("video", "image")}
        pool = [a for a in media if a["kind"] in ("video", "image") and (r.wholeLibrary or not has_edit or a["id"] in in_edit)]
        if r.keepOnly:
            # Files they named are the ones to use, whether or not they're in the edit yet.
            pool = [a for a in media if a["kind"] in ("video", "image") and a["id"] in r.keepOnly] or pool
        if r.takeOut:
            pool = [a for a in pool if a["id"] not in r.takeOut]
        if not pool:
            return {"changed": False, "said": "There's no video or photo to cut with. Import some first.", "recipe": r.summary,
                    "engine": engine, "notes": notes}
        clips = _ensure_analysis(pid, pool)
        music = None
        if r.music != "off":
            songs = [a for a in media if planner.is_song(a)]
            named = [a for a in songs if a["id"] in r.keepOnly]
            on_timeline = [a for a in songs if any(c.get("assetID") == a["id"] for c in p["clips"])]
            choice = (named or on_timeline or sorted(songs, key=lambda a: -a["duration"]))[:1]
            if choice:
                _progress(pid, f"Finding the beat of {choice[0]['name']}")
                m = analysis.music(choice[0])
                if m:
                    music = (choice[0], m)
        _progress(pid, "Choosing the best moments")
        d = planner.decide(clips, music, r)
        if not d:
            return {"changed": False, "said": "Couldn't find usable moments in the footage.", "recipe": r.summary, "engine": engine, "notes": notes}
        p = planner.build(p, d, r.titleStyle)
        _generate(p, r, pid, request, said, notes)
        total = sum(s.duration for s in d.shots)
        said.append(f"Cut {len(d.shots)} shots into {total:.1f} seconds" + (f", to the beat of {music[0]['name']} ({d.bpm:.0f} BPM)" if music else ""))
        if d.look:
            said.append(f"with {d.look}")
        if r.frame != "unchanged":
            said.append(f"{r.frame}")
        if d.title:
            said.append("with a title" + (" at the end" if d.titleAtEnd else ""))
        # What the cut itself doesn't do: speed, levels.
        follow = brain.Recipe(speed=r.speed, levelAudio=r.levelAudio, zoom=r.zoom, layout=r.layout, layoutMain=r.layoutMain,
                              layoutAt=r.layoutAt, duck=r.duck, captions=r.captions, captionStyle=r.captionStyle, ramp=r.ramp,
                              transition=r.transition, effects=r.effects, effectAmount=r.effectAmount, pace=r.pace,
                              audioEffects=r.audioEffects, audioAmount=r.audioAmount)
        if (follow.speed or follow.levelAudio or follow.zoom or follow.layout or follow.duck or follow.captions or follow.ramp
                or follow.transition or follow.effects or follow.audioEffects):
            gains = level_gains(p)[0] if r.levelAudio else None
            ex = _extras(p, r)
            p, more = planner.apply_recipe(p, follow, gains, ex)
            said += more
            notes += ex["notes"]
    else:
        if r.removeTargets:
            p["clips"] = [c for c in p["clips"] if c["id"] not in targets]
            planner.close_gaps(p)
            said.append(f"took out {len({c for c in targets})} clip{'s' if len(targets) > 1 else ''}")
            targets = set()
        if improving:
            said += _improve(p, r, pid, request)
        gains, silent = (level_gains(p) if r.levelAudio else ({}, []))
        if targets and gains:
            gains = {k: v for k, v in gains.items() if k in targets}
        ex = _extras(p, r)
        ex["targets"], ex["at"] = targets, playhead
        p, more = planner.apply_recipe(p, r, gains, ex)
        said += more
        notes += ex["notes"]
        err = _generate(p, r, pid, request, said, notes)
        if not said and err:
            return {"changed": False, "said": err, "recipe": r.summary, "engine": engine, "notes": notes}
        if silent:
            notes.append("No sound to measure in " + ", ".join(silent))
        if not said:
            return {"changed": False, "said": CANT.format(what=r.cannotDo or "that"), "recipe": r.summary, "engine": engine, "notes": notes}
    th = None
    if r.thumbnail:
        try:
            th = _thumbnail(p, r, pid)
            said.append(f"made a thumbnail ({th['file']})")
        except (ValueError, RuntimeError) as e:
            notes.append(f"Couldn't make a thumbnail: {e}")
    text = ", ".join(said) + "."
    text = text[0].upper() + text[1:]
    if r.cannotDo:
        text += f" It couldn't do: {r.cannotDo}."
    hist = p.get("magicHistory") or []
    p["magicHistory"] = ([{"prompt": request, "agent": "local"}] + hist)[:50]
    return {"changed": True, "said": text, "project": p, "recipe": r.summary, "engine": engine, "notes": notes, "thumbnail": th}
