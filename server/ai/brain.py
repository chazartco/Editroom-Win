"""Reads what the person typed into a recipe for Local Magic (port of LocalBrain.swift).

The Mac app asks Apple's on-device model for structured settings; here the same instructions and the
same fields go to the local model (Ollama/vLLM on the Spark or this PC) as a JSON schema. The word
rules around it, which keep a small model from filling in settings nobody asked for, are the same.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import llm, speech, tags as scene

LOOKS = ["Warm film", "Golden hour", "Film print", "Teal and orange", "Pastel", "Bleach bypass", "Mono", "Cool night", "Faded"]


@dataclass
class Recipe:
    seconds: float | None = None
    pace: str = "unchanged"  # unchanged, calm, fast
    look: str | None = None  # a look, "none", or None for leave colour alone
    music: str = "unchanged"  # unchanged, off, add
    frame: str = "unchanged"  # unchanged, vertical, horizontal, square
    cannotDo: str = ""
    keepOnly: set = field(default_factory=set)
    takeOut: set = field(default_factory=set)
    mediaNames: list = field(default_factory=list)
    clearRest: bool = False
    moments: dict = field(default_factory=dict)
    shown: list = field(default_factory=list)
    asked: str = ""
    wholeLibrary: bool = False
    shots: int | None = None
    every: bool = False
    onlyAsked: bool = False
    speed: float | None = None
    soundEffects: bool = False
    askedJudgement: bool = False
    title: str | None = None
    titleAtEnd: bool = False
    levelAudio: bool = False
    zoom: str = ""            # "", slow (zoom across each shot), punch (every other shot closer), none (take moves off)
    layout: str = ""          # "", or a split-screen layout (grid, side_by_side, stacked, pip, corners, three_across…)
    layoutMain: str = "cell"  # cell, background (the cells play over the main video) or none
    layoutAt: str = "start"   # start, middle, end
    duck: bool = False        # music dips under talking
    thumbnail: bool = False   # make a thumbnail from the frames
    captions: bool = False    # closed captions from the transcripts
    captionStyle: str = "captions"
    titleStyle: str | None = None  # a text preset for the title (clickbait, youtube, neon…)
    voiceover: bool = False   # an ElevenLabs voiceover
    voiceText: str | None = None   # its words (quoted); None: written for them
    voiceHint: str | None = None   # "british female"…
    voiceAt: str = "start"
    genMusic: bool = False    # new music composed by ElevenLabs to fit the video
    ramp: bool = False        # speed ramps into cuts
    improve: bool = False     # make the edit that's there better, without recutting it
    scope: str = ""           # "", "selection" (this clip / the selected ones) or "playhead" (here)
    removeTargets: bool = False  # "remove this clip"
    transition: str | None = None  # a transition name, "vary" (a lively mix) or "none"
    effects: list = field(default_factory=list)  # effect names, or ["none"] to take them off
    effectAmount: float = 0.5
    audioEffects: list = field(default_factory=list)  # audio effect names for the sound, or ["none"]
    audioAmount: float = 0.5

    @property
    def is_empty(self) -> bool:
        return (self.seconds is None and self.pace == "unchanged" and self.look is None and self.music == "unchanged"
                and self.frame == "unchanged" and not self.keepOnly and not self.takeOut and self.speed is None
                and not self.soundEffects and not self.levelAudio and self.title is None and not self.wholeLibrary and self.shots is None
                and not self.zoom and not self.layout and not self.duck and not self.thumbnail and not self.captions
                and not self.voiceover and not self.genMusic and not self.ramp and not self.improve and not self.removeTargets
                and not self.transition and not self.effects and not self.audioEffects)

    @property
    def summary(self) -> str:
        parts = []
        if self.seconds:
            parts.append(f"{int(self.seconds)}s")
        if self.pace != "unchanged":
            parts.append(self.pace)
        if self.look:
            parts.append("no look" if self.look == "none" else self.look)
        if self.music == "off":
            parts.append("no music")
        elif self.music == "add":
            parts.append("music added")
        if self.frame != "unchanged":
            parts.append(self.frame)
        if self.speed:
            parts.append(f"speed ×{self.speed:g}")
        if self.shots:
            parts.append(f"{self.shots}+ shots")
        if self.soundEffects:
            parts.append("sound effects")
        if self.levelAudio:
            parts.append("audio levelled")
        if self.zoom:
            parts.append({"slow": "slow zooms", "punch": "punch-ins", "none": "no zooms"}[self.zoom])
        if self.layout:
            parts.append(f"{self.layout.replace('_', ' ')} split screen" + (" over the main video" if self.layoutMain == "background" else ""))
        if self.duck:
            parts.append("music ducked under talking")
        if self.captions:
            parts.append(f"captions ({self.captionStyle})")
        if self.titleStyle:
            parts.append(f"{self.titleStyle} title")
        if self.thumbnail:
            parts.append("thumbnail")
        if self.voiceover:
            parts.append("voiceover" + (f" ({self.voiceHint})" if self.voiceHint else ""))
        if self.genMusic:
            parts.append("new music (ElevenLabs)")
        if self.ramp:
            parts.append("speed ramps")
        if self.improve:
            parts.append("improve in place")
        if self.removeTargets:
            parts.append("remove them")
        if self.transition:
            parts.append({"vary": "mixed transitions", "none": "no transitions"}.get(self.transition, f"{self.transition} transitions"))
        if self.effects:
            parts.append("no effects" if self.effects == ["none"] else "effects: " + ", ".join(self.effects))
        if self.audioEffects:
            parts.append("no audio effects" if self.audioEffects == ["none"] else "audio effects: " + ", ".join(self.audioEffects))
        if self.scope:
            parts.append("only " + ("the selected clips" if self.scope == "selection" else "at the playhead"))
        if self.keepOnly:
            parts.append("only " + ", ".join(self.mediaNames))
        if self.takeOut:
            parts.append(", ".join(self.mediaNames) + " out")
        return ", ".join(parts)


def _any(t: str, words) -> bool:
    return any(w in t for w in words)


def is_general(r: str) -> bool:
    return _any(r.lower(), ["improve", "better", "tighten", "tidy", "clean", "polish", "fix", "best", "nicer", "good", "shorter",
                            "trim", "cut it down", "make it work", "edit it", "magic", "beat", "rhythm", "recut", "re-cut", "re-edit"])


def asks_judgement(r: str) -> bool:
    t = r.lower()
    return "?" in t or _any(t, ["do you think", "should i", "should we", "would it", "if so", "if you think", "worth", "any good",
                                "makes sense", "if it fits", "where it fits", "if needed", "only if"])


NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
                "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30}


def shot_count(r: str) -> int | None:
    t = r.lower()
    for w, n in NUMBER_WORDS.items():
        t = re.sub(rf"\b{w}\b", str(n), t)
    m = re.search(r"(\d+)\s*(\+\s*)?(different |unique |separate |short |quick |fast )?(clips|shots|cuts|scenes|videos)", t)
    if not m:
        return None
    n = int(m.group(1))
    return n if 2 <= n <= 200 else None


def wants_every(r: str) -> bool:
    t = r.lower()
    things = "(clips|videos|shots|footage|media|files)"
    return bool(re.search(r"\b(all|every one of|each of)\s+(of\s+)?(the\s+|my\s+|our\s+)?" + things, t)
                or re.search(r"\b(every|each)\s+(single\s+)?(clip|video|shot|file)\b", t))


def wants_library(r: str) -> bool:
    return _any(r.lower(), ["most of the clips", "most clips", "all the clips", "all clips", "all of the clips", "all my clips", "every clip",
                            "more clips", "more shots", "other clips", "other shots", "the rest of the clips", "whole library", "all my media",
                            "media folder", "all the media", "all of my", "from scratch", "start over", "make a new", "create a new",
                            "new video", "new cut", "new edit", "create ", "montage"])


def quoted_words(r: str) -> str | None:
    for pat in [r'"([^"]{1,120})"', r"“([^”]{1,120})”", r"(?:^|\s)'(.{1,120}?)'(?=$|\s|[.,!?;:])", r"(?:^|\s)‘(.{1,120}?)’(?=$|\s|[.,!?;:])"]:
        m = re.search(pat, r)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def title_asked(r: str) -> str | None:
    t = r.lower()
    quoted = quoted_words(r) is not None
    asks = (quoted and "caption" in t) or _any(t, ["title", "heading", "text on", "words on", "add text", "put text", "some text", "call it",
                                                     "name it", "text saying", "text that says"])
    refuses = _any(t, ["no title", "without a title", "without title", "no text", "without text", "remove the title", "take out the title"])
    if not asks or refuses:
        return None
    return quoted_words(r) or ""


def wants_sound_effects(r: str) -> bool:
    return _any(r.lower(), ["sfx", "sound effect", "sound fx", "soundfx", "fx sound", "whoosh", "swoosh", "foley", "sound design"])


def wants_levels(r: str) -> bool:
    t = r.lower()
    about = _any(t, ["audio", "sound", "volume", "loud", "level", "clip", "voice", "music", "db"])
    even = _any(t, ["equaliz", "equalis", "normaliz", "normalis", "even out", "same level", "same volume", "same loudness", "same output",
                    "consistent", "match", "balance", "level out", "level the", "levels the same", "too quiet and"])
    return about and even


def zoom_asked(r: str) -> str:
    t = r.lower()
    if _any(t, ["no zoom", "without zoom", "remove the zoom", "take out the zoom", "stop zooming", "no ken burns", "no movement"]):
        return "none"
    if _any(t, ["punch in", "punch-in", "punchin", "punch-ins", "punch ins", "jump zoom", "snap zoom"]):
        return "punch"
    if _any(t, ["ken burns", "zoom", "push in", "push-in", "pushing in", "slow push", "pan across", "camera move", "movement to the shots"]):
        return "slow"
    return ""


def layout_asked(r: str) -> tuple[str, str]:
    """(layout, main) from words like "split screen", "four videos at once", "picture in picture"."""
    t = r.lower()
    for w, n in NUMBER_WORDS.items():
        t = re.sub(rf"\b{w}\b", str(n), t)
    together = _any(t, ["at once", "at the same time", "same time", "together", "simultaneous", "side by side", "split screen",
                        "split-screen", "splitscreen", "grid", "collage", "multi-screen", "multiscreen", "layer", "layered", "overlay"])
    over = _any(t, ["over the main", "over a main", "on top of the main", "over the top of", "on top of", "over the background",
                    "over the video", "over one", "over another", "in the corners", "corners"])
    if _any(t, ["picture in picture", "picture-in-picture", "pip ", " pip", "inset"]):
        return "pip", "cell"
    m = re.search(r"\b([2-4])\s*(videos|clips|shots|screens|panels|boxes|squares)\b", t)
    n = int(m.group(1)) if m else None
    if not together and not (over and n):
        return "", "cell"
    if over and (n == 4 or "corner" in t or n is None):
        return "corners", "background"
    if n == 4 or _any(t, ["grid", "2x2", "four-way", "quad", "collage"]):
        return "grid", "background" if over else "cell"
    if n == 3:
        return "three_across", "background" if over else "cell"
    if n == 2 or _any(t, ["split screen", "split-screen", "splitscreen", "side by side"]):
        return "side_by_side", "cell"
    if _any(t, ["grid", "collage", "layer", "layered"]):
        return "grid", "cell"
    return "", "cell"


def wants_thumbnail(r: str) -> bool:
    return _any(r.lower(), ["thumbnail", "thumb nail", "cover image", "cover photo", "cover art", "poster image", "poster frame"])


def captions_asked(r: str) -> tuple[bool, str]:
    t = " " + r.lower() + " "
    asked = _any(t, ["captions", "subtitles", "subtitle", "closed caption", "closed-caption", " cc ", " cc.", " cc,", "(cc)", " subs "])
    if not asked or _any(t, ["no captions", "remove the captions", "without captions", "no subtitles", "remove the subtitles"]):
        return False, "captions"
    style = ("karaoke" if _any(t, ["karaoke", "word by word", "word-by-word", "each word", "every word", "tiktok", "highlight"])
             else "boxed" if _any(t, ["box", "boxed", "white background"]) else "captions")
    return True, style


TITLE_STYLES = [("clickbait", ["clickbait", "click bait", "mrbeast", "mr beast", "eye catching", "eye-catching", "attention"]),
                ("youtube", ["red box", "youtube style", "youtube-style", "banner"]), ("neon", ["neon", "glow"]),
                ("comic", ["comic", "cartoon"]), ("gradient", ["gradient"]), ("marker", ["handwritten", "hand written", "marker"]),
                ("boxed", ["white box", "boxed"]), ("minimal", ["minimal", "simple", "clean", "subtle"])]


def title_style(r: str) -> str | None:
    t = r.lower()
    style = next((name for name, words in TITLE_STYLES if _any(t, words)), None)
    # Only a clickbait request stands alone; "a subtle VHS effect" isn't about titles.
    if style and style != "clickbait" and not _any(t, ["title", "text", "heading", "thumbnail", "caption", "words"]):
        return None
    return style


VOICE_WORDS = ["male", "female", "man", "woman", "british", "american", "australian", "irish", "scottish", "indian", "deep", "young",
               "old", "calm", "energetic", "warm", "raspy", "soft", "excited", "narrator", "documentary", "news", "storyteller"]


def voiceover_asked(r: str) -> tuple[bool, str | None, str | None, str]:
    """(asked, its words if quoted, a voice hint, start or end)."""
    t = r.lower()
    asked = _any(t, ["voiceover", "voice over", "voice-over", "narration", "narrate", "narrator", "voice track", "read it out",
                     "say it out loud", "spoken intro", "spoken outro"])
    if not asked:
        return False, None, None, "start"
    hint = " ".join(w for w in VOICE_WORDS if re.search(rf"\b{w}\b", t)) or None
    return True, quoted_words(r), hint, "end" if _any(t, AT_END) else "start"


def wants_new_music(r: str) -> bool:
    t = r.lower()
    music = _any(t, ["music", "song", "soundtrack", "score", "beat ", "track for"])
    # Specific phrases only: "cut it to match the music" or "create a montage with music" use the library's music.
    make = _any(t, ["generate", "compose", "create music", "create a song", "create a soundtrack", "create some music", "make some music",
                    "make music", "make a song", "make me a song", "make me some music", "write a song", "write music", "elevenlabs",
                    "original music", "custom music", "new music", "different music", "music that matches", "music that fits",
                    "song that matches", "song that fits", "matching music", "fits the vibe", "match the vibe", "matches the vibe",
                    "for the vibe", "soundtrack for"])
    return music and make


TRANSITION_WORDS = [("dip to white", "dipToWhite"), ("through white", "dipToWhite"), ("flash", "flash"), ("dip to black", "dipToBlack"),
                    ("fade to black", "dipToBlack"), ("circle", "circleOpen"), ("iris", "circleOpen"), ("diamond", "diamond"),
                    ("clock", "clockWipe"), ("blinds", "blinds"), ("bars", "bars"), ("checker", "checker"), ("box", "boxOpen"),
                    ("slide", "slideLeft"), ("push", "slideLeft"), ("zoom", "zoomIn"), ("soft wipe", "softWipe"), ("diagonal", "wipeDiagonal"),
                    ("wipe", "wipe"), ("crossfade", "dissolve"), ("cross fade", "dissolve"), ("cross-fade", "dissolve"),
                    ("dissolve", "dissolve")]


def transition_asked(r: str) -> str | None:
    t = r.lower()
    if not _any(t, ["transition", "crossfade", "cross fade", "cross-fade", "dissolves between", "wipes between"]):
        return None
    if _any(t, ["no transition", "remove the transition", "take out the transition", "without transition", "hard cut", "just cuts",
                "straight cuts", "remove transitions", "remove all transitions"]):
        return "none"
    if _any(t, ["mix", "different", "variety", "various", "random", "fun", "cool", "creative", "interesting", "all kinds", "assorted"]):
        return "vary"
    return next((name for w, name in TRANSITION_WORDS if w in t), "vary")


EFFECT_WORDS = [("film grain", "grain"), ("grain", "grain"), ("vhs", "vhs"), ("retro", "vhs"), ("glitch", "rgbSplit"), ("rgb split", "rgbSplit"),
                ("chromatic", "rgbSplit"), ("soft focus", "blur"), ("blur", "blur"), ("sharpen", "sharpen"), ("vignette", "vignette"),
                ("sepia", "sepia"), ("old photo", "sepia"), ("invert", "invert"), ("photo negative", "invert"), ("posteriz", "posterize"),
                ("pixelat", "pixelate"), ("pixel", "pixelate"), ("censor", "pixelate"), ("upside down", "flipV"), ("flip vertical", "flipV"),
                ("flip it", "flipH"), ("flip horizontal", "flipH"), ("mirror image", "flipH"), ("mirror", "mirror"), ("dreamy", "glow"),
                ("bloom", "glow"), ("glow", "glow"), ("sketch", "edges"), ("drawing", "edges"), ("edge detect", "edges"),
                ("emboss", "emboss"), ("rainbow", "hueCycle"), ("psychedelic", "hueCycle"), ("trippy", "hueCycle"), ("shake", "shake"),
                ("earthquake", "shake"), ("handheld", "shake"), ("letterbox", "letterbox"), ("cinematic bars", "letterbox"),
                ("black bars", "letterbox"), ("duotone", "duotone"), ("two tone", "duotone"), ("two-tone", "duotone")]


AUDIO_EFFECT_WORDS = [("compressor", "compressor"), ("compress the voice", "compressor"), ("compress the audio", "compressor"),
                      ("compress the sound", "compressor"), ("compress the vocals", "compressor"), ("noise gate", "gate"),
                      ("gate the", "gate"), ("limiter", "limiter"), ("noise reduction", "denoise"), ("denoise", "denoise"),
                      ("de-noise", "denoise"), ("background noise", "denoise"), ("remove the hiss", "denoise"), ("hum", "denoise"),
                      ("echo", "echo"), ("reverb", "reverb"), ("in a cathedral", "reverb"), ("concert hall", "reverb"),
                      ("low cut", "lowCut"), ("high pass", "lowCut"), ("highpass", "lowCut"), ("rumble", "lowCut"),
                      ("wind noise", "lowCut"), ("high cut", "highCut"), ("low pass", "highCut"), ("lowpass", "highCut"),
                      ("muffle", "highCut"), ("bass boost", "bassBoost"), ("boost the bass", "bassBoost"), ("more bass", "bassBoost"),
                      ("telephone", "telephone"), ("phone call", "telephone"), ("radio voice", "telephone"), ("walkie", "telephone")]


def audio_effects_asked(r: str) -> tuple[list, float]:
    t = r.lower()
    if _any(t, ["remove the audio effects", "no audio effects", "clear the audio effects", "remove audio effects"]):
        return ["none"], 0.5
    found = []
    for w, name in AUDIO_EFFECT_WORDS:
        if name in found:
            continue
        if w == "hum" and not re.search(r"\bhum\b", t):
            continue
        if w in t:
            found.append(name)
    amount = 0.3 if _any(t, ["subtle", "light ", "slight", "a bit of", "a little", "gentle"]) else \
        0.85 if _any(t, ["strong", "heavy", "lots of", "extreme", "intense", "crazy"]) else 0.5
    return found, amount


def effects_asked(r: str) -> tuple[list, float]:
    t = r.lower()
    if _any(t, ["remove the effects", "no effects", "clear the effects", "clear effects", "take the effects off", "take off the effects",
                "without effects", "remove effects", "remove all effects"]):
        return ["none"], 0.5
    found = []
    for w, name in EFFECT_WORDS:
        if w in t and name not in found and not (name == "glow" and "title" in t):
            found.append(name)
    amount = 0.3 if _any(t, ["subtle", "light ", "slight", "a bit of", "a little", "gentle"]) else \
        0.85 if _any(t, ["strong", "heavy", "lots of", "extreme", "intense", "crazy"]) else 0.5
    return found, amount


def scope_asked(r: str) -> str:
    """Whether they mean only some clips: the selected ones, or what's at the playhead."""
    t = r.lower()
    if _any(t, ["this clip", "these clips", "this shot", "these shots", "selected", "selection", "this one", "these ones",
                "this part", "that clip", "those clips"]):
        return "selection"
    if "(the playhead)" in t or _any(t, ["at the playhead", "under the playhead", "right here", "this moment"]) or re.search(r"\bhere\b", t):
        return "playhead"
    return ""


def wants_improve(r: str) -> bool:
    t = r.lower()
    asks = _any(t, ["improve", "make it better", "better", "polish", "tighten", "clean it up", "clean up", "tidy", "fix it", "refine",
                    "punch it up", "snappier"])
    fresh = _any(t, ["recut", "re-cut", "from scratch", "start over", "new cut", "new edit", "new video", "remake", "redo it", "re-edit"])
    return asks and not fresh


def wants_duck(r: str) -> bool:
    t = r.lower()
    return _any(t, ["duck", "under the voice", "under the talking", "under the speech", "under the dialogue", "under the dialog",
                    "under the voices", "music down when", "lower the music when", "quieter when", "hear the talking",
                    "hear the voices", "hear what", "hear the speech", "hear people", "hear them talk", "music dips",
                    "dip the music", "drop the music when", "when someone talks", "when people talk", "while talking"])


def speed(r: str) -> float | None:
    t = r.lower()
    about = _any(t, ["speed", "faster", "slower", "fast", "slow", "sped", "timelapse", "time lapse", "playback"])
    if _any(t, ["slow motion", "slow-mo", "slowmo"]):
        return 0.5
    if _any(t, ["double speed", "twice as fast"]):
        return 2
    if _any(t, ["half speed", "half as fast"]):
        return 0.5
    if _any(t, ["normal speed", "real time", "realtime"]):
        return 1
    if not about:
        return None
    m = re.search(r"(\d+(\.\d+)?)\s*%", t)
    if m:
        return min(100, max(0.05, float(m.group(1)) / 100))
    m = re.search(r"(\d+(\.\d+)?)\s*(x|times)\b", t)
    if m:
        return min(100, max(0.05, float(m.group(1))))
    return None


NOT_THINGS = {"make", "the", "and", "use", "using", "only", "just", "clip", "clips", "shot", "shots", "video", "videos", "cut", "edit", "fast",
              "slow", "with", "out", "take", "remove", "keep", "all", "some", "more", "less", "seconds", "second", "minute", "music", "song",
              "look", "vertical", "square", "from", "into", "this", "that", "these", "show", "shows", "showing", "see", "want", "give",
              "put", "add", "where", "who", "any", "little", "big"}


def _bare(name: str) -> str:
    return Path(name).stem.lower()


def named(request: str, media: list[dict]) -> list[dict]:
    text = request.lower()
    words = set(w for w in re.split(r"[^\w\-]", text) if w)
    out = []
    for a in media:
        bare = _bare(a["name"])
        if len(bare) >= 3 and re.search(r"(?<![\w])" + re.escape(bare) + r"(?![\w])", text):
            out.append(a)
            continue
        nums = [n for n in re.split(r"\D+", bare) if len(n) >= 3]
        if any(n in words for n in nums):
            out.append(a)
    return out


def showing(words: list[str], media: list[dict], shows) -> list[dict]:
    general = {"people", "person", "adult"}
    scored = []
    for a in media:
        t = shows(a["id"])
        s = 0.0
        if t:
            for w in words:
                if not scene.shows(t, w):
                    continue
                tg = scene.matching(t, w)
                part = [x["confidence"] for x in tg if x["name"] not in general]
                particular = max(part) if part else (1 if not tg else 0)
                s += 1 + 0.5 * particular
        scored.append((a, s))
    best = max((s for _, s in scored), default=0)
    if best <= 0:
        return []
    return [a for a, s in scored if s == best]


def asked_phrase(request: str, matched: list[str]) -> str:
    words = [w for w in re.split(r"[^\w\-']", request.lower()) if w]
    hits = [i for i, w in enumerate(words) if w in matched]
    if not hits:
        return ""
    first, last = hits[0], hits[-1]
    describing = {"little", "small", "big", "young", "old", "baby", "red", "blue", "white", "black", "happy", "funny", "cute"}
    if first > 0 and words[first - 1] in describing:
        first -= 1
    return " ".join(words[first:last + 1])


def moments(words: list[str], media: list[dict], shows) -> dict:
    out = {}
    for a in media:
        if a["kind"] != "video":
            continue
        t = shows(a["id"])
        if not t:
            continue
        times = sorted({x for w in words for tg in scene.matching(t, w) for x in tg["times"]})
        if times:
            out[a["id"]] = times
    return out


def apply_media(r: Recipe, named_: list[dict], action: str, request: str, pointed: set, has_edit: bool) -> None:
    if not named_:
        return
    text = request.lower()
    only = _any(text, ["only", "just ", "nothing else", "nothing but", "except", "solely", "keep ", "use the ", "using the "])
    remove = _any(text, ["remove", "take out", "without", "delete", "drop", "get rid", "cut out", "no more", "lose "])
    explicit = all(a["id"] in pointed for a in named_)
    everyday = all(all(ch.isalpha() or ch == " " for ch in Path(a["name"]).stem) for a in named_)
    if everyday and not explicit and not only and not remove:
        return
    among = _any(text, ["also", " too", "include", "as well", "most", "all ", "every", "the rest", "other"])
    picked = "only" if (not explicit and action == "remove" and not remove) else action
    fallback = "unchanged" if has_edit else (picked if not explicit else ("only" if not among and action != "remove" else "unchanged"))
    mode = "only" if only and not remove else "remove" if remove and not only else fallback
    ids = {a["id"] for a in named_}
    if mode == "only":
        r.keepOnly = ids
    elif mode == "remove":
        r.takeOut = ids
    else:
        return
    r.mediaNames = [a["name"] for a in named_]
    r.clearRest = mode == "only" and _any(text, ["nothing else", "everything else", "anything else", "on the timeline", "on timeline"])
    if any(a["name"].lower() in r.cannotDo.lower() for a in named_):
        r.cannotDo = ""


LENGTH_WORDS = ["second", "sec", "minute", "min", "long", "short", "length", "s "]
PACE_WORDS = ["pace", "pacing", "calm", "slow", "relax", "chill", "gentle", "fast", "quick", "punch", "snappy", "energ", "rhythm", "tempo"]
LOOK_WORDS = ["look", "grade", "colour", "color", "film", "warm", "cool", "mono", "black and white", "b&w", "bw", "vintage", "fade", "pastel",
              "teal", "orange", "golden", "night", "bleach", "filter", "tone", "cinematic", "moody", "natural", "lut"]
MUSIC_WORDS = ["music", "song", "soundtrack", "track", "tune", "audio", "beat"]
FRAME_WORDS = ["vertical", "portrait", "tiktok", "tik tok", "reel", "shorts", "story", "stories", "phone", "horizontal", "landscape",
               "widescreen", "youtube", "square", "instagram", "9:16", "16:9", "1:1"]


def checked(r: Recipe, request: str) -> Recipe:
    text = request.lower()
    says = lambda ws: _any(text, ws)
    timed = re.search(r"\d+(\.\d+)?\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes)\b|\d+:\d\d", text) is not None
    worded = says(["long", "length", "duration"]) and any(ch.isdigit() for ch in text)
    if r.seconds is not None and not (timed or worded):
        r.seconds = None
    if r.pace != "unchanged" and not says(PACE_WORDS):
        r.pace = "unchanged"
    if r.look is not None and not says(LOOK_WORDS):
        r.look = None
    if r.music != "unchanged" and not says(MUSIC_WORDS):
        r.music = "unchanged"
    if r.music == "off" and not says(["no ", "without", "remove", "off", "mute", "silent", "drop", "take out"]):
        r.music = "unchanged"
    if r.frame != "unchanged" and not says(FRAME_WORDS):
        r.frame = "unchanged"
    handled = ((MUSIC_WORDS if r.music != "unchanged" else []) + (LOOK_WORDS if r.look else []) + (FRAME_WORDS if r.frame != "unchanged" else [])
               + (PACE_WORDS if r.pace != "unchanged" else []) + (LENGTH_WORDS if r.seconds else []))
    request_words = {w for w in re.split(r"[^a-z]+", text) if len(w) >= 4}
    parts = [p.strip() for chunk in r.cannotDo.split(",") for p in chunk.split(" and ") if p.strip()]
    kept = []
    for part in parts:
        p = part.lower()
        shares = any(len(w) >= 4 and any(rw.startswith(w[:5]) for rw in request_words) for w in re.split(r"[^a-z]+", p) if w)
        if shares and not any(h in p for h in handled):
            kept.append(part)
    r.cannotDo = ", ".join(kept)
    return r


SCHEMA = {
    "type": "object",
    "properties": {
        "seconds": {"type": "integer", "minimum": 0, "maximum": 900, "description": "How long the video should be, in seconds; 0 if they didn't say"},
        "pace": {"type": "string", "enum": ["unchanged", "calm", "fast"]},
        "look": {"type": "string", "enum": ["unchanged", "none"] + LOOKS},
        "music": {"type": "string", "enum": ["unchanged", "off", "add"]},
        "frame": {"type": "string", "enum": ["unchanged", "vertical", "horizontal", "square"]},
        "cannotDo": {"type": "string", "description": "What they asked for that these settings can't do, in a few plain words; empty if nothing"},
        "mediaAction": {"type": "string", "enum": ["unchanged", "only", "remove"]},
    },
    "required": ["seconds", "pace", "look", "music", "frame", "cannotDo", "mediaAction"],
    "additionalProperties": False,
}


def instructions(media: list[dict]) -> str:
    return (
        "You turn a person's request for editing their video into settings. Set a field ONLY if their words ask for it; "
        "every other field stays \"unchanged\" (seconds stays 0). Most requests change one or two fields. The editor can only: "
        "set a length, make the pacing calm or fast, put one colour look on every shot or take looks off, turn music off or add "
        "music from their library, and make the frame vertical, horizontal or square. If they ask for something else (sound "
        "effects, a title or text, a particular story, effects), write just that in cannotDo, in their words; otherwise leave "
        "cannotDo empty. Never mention anything they didn't ask for. Their media files are: "
        + ", ".join(a["name"] for a in media)
        + ". If they name files to use only those, mediaAction is \"only\"; to take them out, \"remove\". Naming files isn't "
        "something to put in cannotDo. Fields: seconds (int), pace (calm = longer slower shots, fast = short punchy shots), "
        "look (one colour look for every shot, none to take looks off), music (off, add, unchanged), frame (vertical for phones, "
        "Reels, TikTok, Shorts; horizontal; square), cannotDo, mediaAction. Reply with the JSON only."
    )


AT_END = ["at the end", "the end", "at end", "in the end", "to the end", "end of", "ending", "end screen", "end card", "end title",
          "outro", "closing", "at the close", "last shot", "at the finish", "final shot", "finale"]


def _drop_cannot(r: Recipe, words: list[str]) -> None:
    parts = [p.strip() for p in r.cannotDo.split(",") if p.strip()]
    r.cannotDo = ", ".join(p for p in parts if not any(w in p.lower() for w in words))


def finish(r: Recipe, request: str) -> Recipe:
    """The word rules the Mac app applies after the model's reading (MagicPopover's Local run)."""
    r.speed = speed(request)
    r.soundEffects = wants_sound_effects(request)
    r.askedJudgement = asks_judgement(request)
    r.title = title_asked(request)
    r.titleAtEnd = _any(request.lower(), AT_END)
    r.wholeLibrary = wants_library(request)
    r.shots = shot_count(request)
    r.every = wants_every(request)
    if r.every:
        r.wholeLibrary = True
    if r.title is not None:
        _drop_cannot(r, ["title", "text", "caption", "heading", "name"])
    if wants_levels(request):
        r.levelAudio = True
        _drop_cannot(r, ["level", "volume", "loud", "equaliz", "equalis", "normaliz", "normalis", "balance", "db", "gain", "audio"])
    if r.soundEffects:
        _drop_cannot(r, ["sound", "sfx", "effect", "whoosh"])
    if r.speed is not None:
        _drop_cannot(r, ["speed", "fast", "slow", "%"])
    r.zoom = zoom_asked(request)
    if r.zoom:
        _drop_cannot(r, ["zoom", "ken burns", "push", "punch", "pan", "movement"])
    r.layout, r.layoutMain = layout_asked(request)
    if r.layout:
        t = request.lower()
        r.layoutAt = "end" if _any(t, AT_END) else "middle" if _any(t, ["middle", "halfway", "half way", "centre of the video", "center of the video"]) else "start"
        _drop_cannot(r, ["split", "screen", "grid", "same time", "at once", "together", "picture", "layer", "overlay", "corner", "side by side",
                         "inset", "over the", "on top", "videos", "clips"])
        # "4 videos at once" counts the cells, not shots for a new cut: the edit stays and gets a split screen.
        r.shots, r.every = None, False
    r.thumbnail = wants_thumbnail(request)
    r.captions, r.captionStyle = captions_asked(request)
    r.titleStyle = title_style(request)
    if r.titleStyle == "clickbait" and r.title is None and not r.thumbnail:
        r.title = ""  # "a clickbait title": the words get written for them
    low = request.lower()
    if r.titleStyle and r.title == "" and _any(low, ["the title", "the titles", "my title", "my titles", "titles "]) \
            and not _any(low, ["add a title", "add title", "add the title", "add a clickbait", "new title", "put a title", "with a title",
                               "another title"]):
        r.title = None  # "make the title neon": restyle the titles that are there, don't add one
    if r.captions and r.title is not None and quoted_words(request) is None and "title" not in request.lower():
        r.title = None  # "add captions" isn't a title
    if r.thumbnail or r.captions or r.titleStyle:
        _drop_cannot(r, ["thumbnail", "cover", "caption", "subtitle", "clickbait", "font", "text", "title", "style", "cc"])
    r.voiceover, r.voiceText, r.voiceHint, r.voiceAt = voiceover_asked(request)
    if r.voiceover and r.voiceText and r.title == r.voiceText:
        r.title = None  # the quoted words are for the voice, not a title
    r.genMusic = wants_new_music(request)
    if r.genMusic:
        r.music = "unchanged"  # made for it, not picked from the library
        if not _any(request.lower(), ["level", "equaliz", "equalis", "normaliz", "normalis", "same volume", "same level", "loudness",
                                      "balance", "even out"]):
            r.levelAudio = False  # "music that matches the vibe" isn't a request to match levels
    if r.voiceover or r.genMusic:
        _drop_cannot(r, ["voice", "narrat", "music", "song", "soundtrack", "compose", "generate", "elevenlabs", "speak", "say"])
    # Looks by name, whatever the model read: "black and white" is Mono, and a look named outright is that look.
    low = request.lower()
    if _any(low, ["black and white", "black & white", "b&w", "monochrome", "greyscale", "grayscale"]):
        r.look = "Mono"
    else:
        named_look = next((l for l in LOOKS if l.lower() in low), None)
        if named_look and not _any(low, ["no look", "take the look", "remove the look", "without"]):
            r.look = named_look
    if r.look and r.look != "none":
        _drop_cannot(r, ["black", "white", "mono", "grey", "gray", "look", "colour", "color"] + [l.lower() for l in LOOKS])
    r.transition = transition_asked(request)
    if not r.transition and _any(low, ["fun ", "hype", "energetic", "dynamic", "exciting", "creative", "flashy"]):
        r.transition = "vary"  # a lively cut gets lively transitions
    if r.transition and "zoom" in low and _any(low, ["zoom transition", "zoom in transition", "zooming transition"]):
        r.zoom = ""  # "zoom transitions" are transitions, not moving shots
    r.effects, r.effectAmount = effects_asked(request)
    r.audioEffects, r.audioAmount = audio_effects_asked(request)
    if r.audioEffects:
        _drop_cannot(r, ["audio", "sound", "voice", "effect", "echo", "reverb", "noise"] + [w for w, _ in AUDIO_EFFECT_WORDS])
    if r.transition or r.effects:
        _drop_cannot(r, ["transition", "effect", "dissolve", "wipe", "slide", "flash", "fade"] + [w for w, _ in EFFECT_WORDS])
    r.ramp = _any(request.lower(), ["speed ramp", "speed-ramp", "ramp up", "ramp it", "ramps", "ramp into", "speed up into", "whoosh into"])
    r.scope = scope_asked(request)
    r.removeTargets = bool(r.scope) and _any(request.lower(), ["remove", "delete", "cut out", "take out", "get rid", "drop "])
    r.improve = wants_improve(request)
    if r.scope == "playhead" and r.layout:
        r.layoutAt = "playhead"
    if r.ramp or r.improve or r.scope:
        _drop_cannot(r, ["ramp", "improve", "better", "polish", "tighten", "this clip", "selected", "here", "playhead", "remove", "delete"])
    r.duck = wants_duck(request)
    if r.duck:
        _drop_cannot(r, ["duck", "music", "voice", "talk", "speech", "dialog", "volume", "quiet", "hear"])
    r.onlyAsked = not is_general(request)
    return r


def recipe(request: str, media: list[dict], pointed: set | None = None, has_edit: bool = False, shows=lambda _id: None) -> Recipe:
    pointed = pointed or set()
    words = [w for w in speech.tokens(request) if len(w) >= 3 and w not in NOT_THINGS]
    show = showing(words, media, shows)
    names = [a for a in media if a["id"] in pointed or len(named(request, [a])) == 1]
    names += [a for a in show if a["id"] not in pointed and len(named(request, [a])) != 1]
    out = llm.chat_json(instructions(media), request, SCHEMA)
    # Models that don't follow the schema exactly (some cloud and local ones) send lists for text, "30s" for 30,
    # or "Vertical" for vertical: take what they meant, and anything unusable counts as unchanged.
    out = out if isinstance(out, dict) else {}

    def text(v) -> str:
        if isinstance(v, (list, tuple)):
            return ", ".join(str(x).strip() for x in v if str(x).strip())
        return "" if v is None else str(v).strip()

    def pick(v, allowed: tuple) -> str | None:
        v = text(v).lower()
        return next((a for a in allowed if a.lower() == v), None)

    r = Recipe()
    m = re.search(r"\d+(\.\d+)?", text(out.get("seconds")))
    secs = float(m.group(0)) if m else 0.0
    r.seconds = secs if 0 < secs <= 900 else None
    r.pace = pick(out.get("pace"), ("calm", "fast")) or "unchanged"
    look = pick(out.get("look"), ("none", *LOOKS))
    r.look = look  # None leaves the colour alone
    r.music = pick(out.get("music"), ("off", "add")) or "unchanged"
    r.frame = pick(out.get("frame"), ("vertical", "horizontal", "square")) or "unchanged"
    r.cannotDo = text(out.get("cannotDo"))
    r = checked(r, request)
    apply_media(r, names, pick(out.get("mediaAction"), ("only", "remove")) or "unchanged", request, pointed, has_edit)
    r.shown = [a["id"] for a in show]
    if show:
        t = shows(show[0]["id"])
        if t:
            r.asked = asked_phrase(request, [w for w in words if scene.shows(t, w)])
    r.moments = moments(words, show, shows)
    return finish(r, request)
    return r


def recipe_without_model(request: str, media: list[dict], pointed: set | None = None, has_edit: bool = False,
                         shows=lambda _id: None) -> Recipe:
    """When the local model can't be reached: the word rules alone (lengths, looks and frames by keyword)."""
    t = request.lower()
    r = Recipe()
    m = re.search(r"(\d+(\.\d+)?)\s*(s|sec|secs|second|seconds)\b", t)
    if m:
        r.seconds = float(m.group(1))
    m = re.search(r"(\d+(\.\d+)?)\s*(m|min|mins|minute|minutes)\b", t)
    if m:
        r.seconds = float(m.group(1)) * 60
    if _any(t, ["calm", "slow pace", "relax", "chill", "gentle"]):
        r.pace = "calm"
    elif _any(t, ["fast", "quick", "punchy", "snappy", "energetic"]):
        r.pace = "fast"
    for look in LOOKS:
        if look.lower() in t:
            r.look = look
    if _any(t, ["black and white", "b&w"]):
        r.look = "Mono"
    if _any(t, ["no music", "without music", "remove the music", "mute the music"]):
        r.music = "off"
    elif _any(t, ["add music", "with music", "to the music", "to the beat"]):
        r.music = "add"
    if _any(t, ["vertical", "portrait", "tiktok", "reel", "shorts", "9:16"]):
        r.frame = "vertical"
    elif _any(t, ["square", "1:1"]):
        r.frame = "square"
    elif _any(t, ["horizontal", "landscape", "16:9"]):
        r.frame = "horizontal"
    pointed = pointed or set()
    words = [w for w in speech.tokens(request) if len(w) >= 3 and w not in NOT_THINGS]
    show = showing(words, media, shows)
    names = [a for a in media if a["id"] in pointed or len(named(request, [a])) == 1]
    apply_media(r, names, "unchanged", request, pointed, has_edit)
    r.shown = [a["id"] for a in show]
    r.moments = moments(words, show, shows)
    return finish(r, request)
