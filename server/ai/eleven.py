"""ElevenLabs: voices, speech (voiceovers) and music. The API key lives in Settings (or ELEVENLABS_API_KEY).

Docs: POST /v1/text-to-speech/{voice_id}, GET /v2/voices, POST /v1/music; auth header xi-api-key; audio comes back as bytes.
Suno has no public API (only an invite-only partner program), so music comes from ElevenLabs.
"""
from __future__ import annotations

import time

import httpx

from ..config import settings


class ElevenError(Exception):
    pass


def _cfg() -> dict:
    c = dict(settings["elevenlabs"])
    c["api_key"] = settings.secret("elevenlabs") or c.get("api_key") or ""  # .env first
    return c


def configured() -> bool:
    return bool(_cfg().get("api_key"))


class _Client(httpx.Client):
    """Can't connect, or the connection dropped: said plainly (not a server error)."""

    def send(self, *args, **kwargs):
        try:
            return super().send(*args, **kwargs)
        except httpx.TransportError as e:
            raise ElevenError(f"Can't reach ElevenLabs at {self.base_url} ({type(e).__name__}). "
                              "Check your connection, and the address in Settings.") from e


def _client(timeout: float = 60) -> httpx.Client:
    c = _cfg()
    if not c.get("api_key"):
        raise ElevenError("ElevenLabs isn't set up: add your API key in Settings (or ELEVENLABS_API_KEY in .env).")
    return _Client(base_url=(c.get("base_url") or "https://api.elevenlabs.io").rstrip("/"),
                        headers={"xi-api-key": c["api_key"]}, timeout=httpx.Timeout(timeout, connect=15))


def _check(r: httpx.Response) -> httpx.Response:
    if r.status_code == 200:
        return r
    try:
        d = r.json().get("detail")
        msg = d.get("message") if isinstance(d, dict) else "; ".join(x.get("msg", str(x)) for x in d) if isinstance(d, list) else str(d)
    except Exception:
        msg = r.text[:300]
    if r.status_code == 401:
        msg = "the API key was refused" + (f" ({msg})" if msg else "")
    raise ElevenError(f"ElevenLabs: {msg or r.status_code}")


_voices: dict = {"at": 0.0, "list": []}


def voices(search: str | None = None, refresh: bool = False) -> list[dict]:
    """Your voices (and the premade ones): [{"id", "name", "category", "labels", "description", "preview_url"}]."""
    if refresh or time.time() - _voices["at"] > 600 or not _voices["list"]:
        out, token = [], None
        with _client() as c:
            for _ in range(10):
                params = {"page_size": 100, **({"next_page_token": token} if token else {})}
                d = _check(c.get("/v2/voices", params=params)).json()
                out += [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"], "category": v.get("category"),
                         "labels": v.get("labels") or {}, "description": v.get("description") or "", "preview_url": v.get("preview_url")}
                        for v in d.get("voices", [])]
                token = d.get("next_page_token")
                if not d.get("has_more") or not token:
                    break
        _voices.update(at=time.time(), list=out)
    vs = _voices["list"]
    if search:
        words = [w for w in search.lower().split() if w]
        scored = []
        for v in vs:
            hay = " ".join([v["name"], v["description"], *map(str, v["labels"].values())]).lower()
            s = sum(1 for w in words if w in hay)
            if s:
                scored.append((s, v))
        vs = [v for _, v in sorted(scored, key=lambda x: -x[0])]
    return vs


def pick_voice(hint: str | None = None) -> str:
    """A voice id: the hint if it is one, else the best match for words like "british female", else the default."""
    vs = voices()
    if hint:
        exact = next((v for v in vs if v["id"] == hint or v["name"].lower() == hint.lower()), None)
        if exact:
            return exact["id"]
        found = voices(hint)
        if found:
            return found[0]["id"]
    if _cfg().get("voice_id"):
        return _cfg()["voice_id"]
    if not vs:
        raise ElevenError("ElevenLabs: no voices on this account.")
    return vs[0]["id"]


def speak(text: str, voice: str | None = None, speed: float = 1.0, stability: float = 0.5, similarity: float = 0.75,
          style: float = 0.0, model: str | None = None) -> bytes:
    """A voiceover as MP3 bytes."""
    if not text.strip():
        raise ElevenError("Nothing to say.")
    vid = pick_voice(voice)
    body = {"text": text, "model_id": model or _cfg().get("tts_model") or "eleven_multilingual_v2",
            "voice_settings": {"stability": stability, "similarity_boost": similarity, "style": style,
                               "use_speaker_boost": True, "speed": max(0.7, min(1.2, speed))}}
    with _client(120) as c:
        return _check(c.post(f"/v1/text-to-speech/{vid}", params={"output_format": "mp3_44100_128"}, json=body)).content


def compose(prompt: str, seconds: float | None = None, instrumental: bool = True, model: str | None = None) -> bytes:
    """Music from a description, as MP3 bytes (3 s to 10 min)."""
    body = {"prompt": prompt, "model_id": model or _cfg().get("music_model") or "music_v1", "force_instrumental": instrumental}
    if seconds:
        body["music_length_ms"] = int(max(3, min(600, seconds)) * 1000)
    with _client(600) as c:
        return _check(c.post("/v1/music", params={"output_format": "mp3_44100_128"}, json=body)).content
