"""Settings and folders. Kept in one JSON file in the data folder, editable from Settings in the app."""
from __future__ import annotations

import json
import os
import platform
import threading
from pathlib import Path


def data_dir() -> Path:
    env = os.environ.get("EDITROOM_DATA")
    if env:
        d = Path(env)
    elif platform.system() == "Windows":
        d = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "EditroomWeb"
    else:
        d = Path.home() / ".editroom-web"
    d.mkdir(parents=True, exist_ok=True)
    return d


DATA = data_dir()


def sub(name: str) -> Path:
    d = DATA / name
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS: dict = {
    "host": "127.0.0.1",
    "port": 7860,
    # Folders the library browser may open. Empty: the user's home folder.
    "media_roots": [],
    # Where uploads from the browser are kept.
    "upload_dir": str(DATA / "uploads"),
    "llm": {
        # "ollama" (native API) or "openai" (vLLM, llama.cpp server, LM Studio, anything OpenAI-compatible).
        "provider": "ollama",
        # "auto": find Ollama by itself (its container, this machine, the Docker host).
        # Or an address, e.g. your DGX Spark: http://spark.local:11434
        "url": "auto",
        # "auto": what's installed, else what fits this GPU (qwen3:8b on 10 GB+, qwen3:4b below).
        "model": "auto",
        # A model that can see images, for keywords on frames. "auto" picks one; empty turns this off.
        "vision_model": "auto",
        # Download missing models through Ollama by itself.
        "auto_pull": True,
        "api_key": "",
        # Which service that is (ollama, local, openai, anthropic, xai, minimax, custom), and a key kept for each.
        "service": "ollama",
        "api_keys": {},
        "timeout": 120,
    },
    "speech": {
        # "auto": large-v3-turbo on a GPU with 5 GB or more, small otherwise. Or name one.
        "model": "auto",
        # "auto" picks cuda when there is one.
        "device": "auto",
        "compute_type": "auto",
        # Empty: detect the language.
        "language": "",
    },
    "tags": {
        # open_clip model and weights. SigLIP gives independent yes/no scores per label, like Apple's Vision.
        "model": "ViT-B-16-SigLIP",
        "pretrained": "webli",
        "device": "auto",
        # Lifts SigLIP's shy zero-shot scores toward Vision-like confidences. Higher: more tags.
        "offset": 3.0,
    },
    "video": {
        # "auto": NVENC when the GPU has it, else x264.
        "encoder": "auto",
        # Longest side of the browser preview copies made for formats a browser can't play.
        "proxy_height": 1080,
    },
    # ElevenLabs: voiceovers and music. The key can also come from ELEVENLABS_API_KEY (e.g. in .env).
    "elevenlabs": {
        "api_key": "",
        "base_url": "https://api.elevenlabs.io",
        "voice_id": "",                       # empty: the first of your voices
        "tts_model": "eleven_multilingual_v2",
        "music_model": "music_v1",
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


# API keys from the environment (.env, passed in by docker compose). They're kept in memory only, never written to
# settings.json, and win over a key typed in Settings.
SECRET_ENV = {
    "elevenlabs": "ELEVENLABS_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "xai": "XAI_API_KEY",
    "minimax": "MINIMAX_API_KEY",
    "local": "LOCAL_LLM_API_KEY",
    "custom": "OPENAI_COMPAT_API_KEY",
    "ollama": "OLLAMA_API_KEY",
}


class Settings:
    def __init__(self) -> None:
        self.path = DATA / "settings.json"
        self._lock = threading.Lock()
        self.values = dict(DEFAULTS)
        if self.path.exists():
            try:
                self.values = _merge(DEFAULTS, json.loads(self.path.read_text("utf-8")))
            except Exception:
                pass
        # Environment wins, so a Docker container on the Spark can be set up without the UI.
        env = os.environ
        # The start scripts' defaults ("auto", the model in .env) don't undo a choice made in Settings (e.g. ChatGPT).
        chosen = self.values["llm"].get("provider") in ("openai", "anthropic") or self.values["llm"].get("url") not in (None, "", "auto")
        if env.get("EDITROOM_LLM_URL") and (env["EDITROOM_LLM_URL"] != "auto" or not chosen):
            self.values["llm"]["url"] = env["EDITROOM_LLM_URL"]
        if env.get("EDITROOM_LLM_MODEL") and not chosen:
            self.values["llm"]["model"] = env["EDITROOM_LLM_MODEL"]
        if env.get("EDITROOM_HOST"):
            self.values["host"] = env["EDITROOM_HOST"]
        if env.get("EDITROOM_PORT"):
            self.values["port"] = int(env["EDITROOM_PORT"])
        self.secrets = {name: env.get(var, "").strip() for name, var in SECRET_ENV.items() if env.get(var, "").strip()}
        if env.get("ELEVENLABS_BASE_URL"):
            self.values["elevenlabs"]["base_url"] = env["ELEVENLABS_BASE_URL"]
        if env.get("EDITROOM_MEDIA_ROOTS"):
            self.values["media_roots"] = [p for p in env["EDITROOM_MEDIA_ROOTS"].split(os.pathsep) if p]
        Path(self.values["upload_dir"]).mkdir(parents=True, exist_ok=True)

    def secret(self, name: str) -> str:
        """A key from .env for a service ("elevenlabs", "anthropic", "openai", "xai", "minimax", "local", "custom"), or ""."""
        return self.secrets.get(name, "")

    def __getitem__(self, key: str):
        return self.values[key]

    def update(self, changes: dict) -> dict:
        with self._lock:
            self.values = _merge(self.values, changes)
            self.path.write_text(json.dumps(self.values, indent=2), "utf-8")
            Path(self.values["upload_dir"]).mkdir(parents=True, exist_ok=True)
            return self.values

    def roots(self) -> list[Path]:
        roots = [Path(p) for p in self.values.get("media_roots") or [] if p]
        roots.append(Path(self.values["upload_dir"]))
        if not self.values.get("media_roots"):
            roots.insert(0, Path.home())
        return roots


settings = Settings()
