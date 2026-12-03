"""Finds a model server on its own and gets the models Magic needs, so there's nothing to configure.

1. Looks for Ollama where it usually is: the address in Settings (if any), the Ollama container next to this one,
   Ollama on this machine (also from inside Docker), and the Docker host's gateway.
2. Picks models that fit: ones already pulled first (no download), otherwise the ones sized for this GPU.
3. Pulls what's missing, with progress for the browser.
4. Gets Whisper and SigLIP ready on the GPU too, so the first import doesn't wait on a download.
A DGX Spark (or any other machine) is just an address in Settings.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from urllib.parse import urlparse

import httpx

from .. import jobs, tools
from ..config import settings

STATE: dict = {
    "step": "idle",        # idle, searching, pulling, warming, ready, none, error
    "url": None,           # the model server in use
    "provider": None,
    "local": None,         # on this machine (so this GPU's memory sizes the models)
    "model": None, "vision_model": None,
    "chosen_because": "",
    "models": [],          # what the server has
    "pulls": {},           # name -> {"percent", "status"}
    "warm": {},            # whisper / siglip -> state
    "tried": [],
    "note": "",
    "error": "",
}
_lock = threading.Lock()
_running = False

# Good at reading a request into fixed JSON fields, smallest first within each tier.
TEXT_KNOWN = ["qwen3:8b", "qwen3:14b", "qwen3:30b", "qwen3:4b", "qwen2.5:7b", "qwen2.5:14b", "llama3.1:8b", "gemma3:12b",
              "gemma3:27b", "mistral-small3.2", "gpt-oss:20b", "phi4"]
# Can look at a frame and list what's in it.
VISION_KNOWN = ["qwen2.5vl:7b", "qwen2.5vl:3b", "qwen3-vl:8b", "qwen3-vl:4b", "gemma3:12b", "gemma3:4b", "minicpm-v", "llava:7b"]


def _emit() -> None:
    jobs.events.emit("setup", **{k: STATE[k] for k in ("step", "url", "model", "vision_model", "pulls", "warm", "note", "error", "chosen_because")})


def _set(**kw) -> None:
    with _lock:
        STATE.update(kw)
    _emit()


def _gateway() -> str | None:
    """The Docker host as seen from a Linux container (the default route)."""
    try:
        for line in open("/proc/net/route"):
            f = line.split()
            if f[1] == "00000000" and f[7] == "00000000":
                g = int(f[2], 16)
                return socket.inet_ntoa(g.to_bytes(4, "little"))
    except Exception:
        pass
    return None


def candidates() -> list[tuple[str, str]]:
    """(url, provider) to try, in order."""
    c = settings["llm"]
    out: list[tuple[str, str]] = []
    if c.get("url") and c["url"] != "auto":
        out.append((c["url"].rstrip("/"), c.get("provider", "ollama")))
    for u in ["http://ollama:11434", "http://host.docker.internal:11434", "http://127.0.0.1:11434", "http://localhost:11434"]:
        out.append((u, "ollama"))
    g = _gateway()
    if g:
        out.append((f"http://{g}:11434", "ollama"))
    seen, uniq = set(), []
    for u, p in out:
        if u not in seen:
            seen.add(u)
            uniq.append((u, p))
    return uniq


def probe(url: str, provider: str) -> list[str] | None:
    """The models a server has, or None if nothing answers there."""
    try:
        if provider == "ollama":
            r = httpx.get(f"{url}/api/tags", timeout=2.5)
            if r.status_code != 200:
                return None
            return [m["name"] for m in r.json().get("models", [])]
        if provider == "anthropic":
            from . import llm

            return llm.models({**effective(), "url": url, "provider": "anthropic"})
        key = effective().get("api_key")
        r = httpx.get(f"{url}/v1/models", timeout=6, headers={"Authorization": f"Bearer {key}"} if key else {})
        return [m["id"] for m in r.json().get("data", [])] if r.status_code == 200 else None
    except Exception:
        return None


def is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("ollama", "host.docker.internal", "127.0.0.1", "localhost", _gateway() or "-")


def has(models: list[str], name: str) -> str | None:
    """The installed name for a model: exact, or name:latest / any tag when no tag was asked."""
    for m in models:
        if m == name or (":" not in name and m.split(":")[0] == name):
            return m
    if name.endswith(":latest"):
        return has(models, name[:-7])
    return None


def tier(local: bool) -> dict:
    """Models sized for the GPU that runs them. A remote server (the Spark) gets the full-size ones."""
    gb = tools.gpu_memory_gb() if local else 99
    if gb >= 10:
        return {"model": "qwen3:8b", "vision_model": "qwen2.5vl:7b", "why": f"{gb:.0f} GB GPU" if local else "a separate machine"}
    if gb >= 5:
        return {"model": "qwen3:4b", "vision_model": "qwen2.5vl:3b", "why": f"{gb:.0f} GB GPU"}
    return {"model": "qwen3:4b", "vision_model": "", "why": "no NVIDIA GPU found, so frame keywords are off"}


def choose(models: list[str], local: bool) -> tuple[str, str, str, list[str]]:
    """(model, vision model, why, to pull). Settings win; then what's installed; then what fits this GPU."""
    c = settings["llm"]
    t = tier(local)
    pull = []
    why = []
    if c.get("model") and c["model"] != "auto":
        model = has(models, c["model"]) or c["model"]
        why.append("model from Settings")
    else:
        model = has(models, t["model"]) or next((has(models, k) for k in TEXT_KNOWN if has(models, k)), None)
        if model:
            why.append(f"{model} already installed")
        else:
            model = t["model"]
            why.append(f"{model} for {t['why']}")
    if not has(models, model):
        pull.append(model)
    vm = c.get("vision_model", "auto")
    if vm and vm != "auto":
        vision = has(models, vm) or vm
    elif vm == "":
        vision = ""
    else:
        vision = has(models, t["vision_model"]) if t["vision_model"] else None
        vision = vision or next((has(models, k) for k in VISION_KNOWN if has(models, k)), None) or t["vision_model"]
    if vision and not has(models, vision):
        pull.append(vision)
    return model, vision, "; ".join(why), pull


def pull(url: str, name: str) -> None:
    """Downloads a model through Ollama, reporting progress across its layers."""
    STATE["pulls"][name] = {"percent": 0, "status": "starting"}
    _emit()
    layers: dict[str, tuple[int, int]] = {}
    last = 0.0
    with httpx.stream("POST", f"{url}/api/pull", json={"model": name, "stream": True}, timeout=httpx.Timeout(30, read=None)) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            m = json.loads(line)
            if m.get("error"):
                raise RuntimeError(m["error"])
            if m.get("digest") and m.get("total"):
                layers[m["digest"]] = (int(m.get("completed") or 0), int(m["total"]))
            total = sum(t for _, t in layers.values())
            done = sum(c for c, _ in layers.values())
            STATE["pulls"][name] = {"percent": round(100 * done / total, 1) if total else 0, "status": m.get("status", ""),
                                    "gb": round(total / 1e9, 1)}
            if time.time() - last > 0.5 or m.get("status") == "success":
                _emit()
                last = time.time()
    STATE["pulls"][name] = {"percent": 100, "status": "done"}
    _emit()


def warm() -> None:
    """Loads Whisper and SigLIP once (downloading their weights the first time), in the GPU lane."""
    from . import speech, tags

    def one(key: str, load, engine) -> None:
        def job():
            STATE["warm"][key] = "loading"
            _emit()
            try:
                load()
                STATE["warm"][key] = engine() or "ready"
            except Exception as e:
                STATE["warm"][key] = f"failed: {str(e)[:160]}"
                raise
            finally:
                _emit()
        jobs.gpu_lane.submit(f"setup:{key}", "warm", job, urgent=True)

    try:
        import faster_whisper  # noqa: F401
        has_speech = True
    except Exception:
        try:
            import transformers  # noqa: F401
            has_speech = tools.torch_device() == "cuda"
        except Exception:
            has_speech = False
    if has_speech:
        one("whisper", speech._load, speech.engine)
    try:
        import open_clip  # noqa: F401
        one("siglip", tags._load, tags.engine)
    except Exception:
        pass


def run(pull_models: bool | None = None, url: str | None = None) -> dict:
    """The whole setup, in a background thread. Safe to call again (e.g. after Ollama starts, or from Settings)."""
    global _running
    if _running:
        return STATE
    _running = True

    def go():
        global _running
        try:
            _set(step="searching", error="", note="", tried=[])
            found = None
            c = settings["llm"]
            chosen = c.get("provider", "ollama") != "ollama" and c.get("url") not in (None, "", "auto")
            # A service chosen in Settings (Claude, ChatGPT, Grok, MiniMax, a local server) is the only one tried: never
            # swapped for Ollama behind your back.
            tries = ([(url.rstrip("/"), c.get("provider", "ollama"))] if url else
                     [(c["url"].rstrip("/"), c["provider"])] if chosen else candidates())
            problem, note_extra = "", ""
            for u, prov in tries:
                if prov == "anthropic":
                    try:
                        from . import llm
                        models = llm.models({**effective(), "url": u, "provider": prov})
                    except Exception as e:
                        models, problem = None, str(e)[:160]
                else:
                    models = probe(u, prov)
                STATE["tried"].append(u)
                if models is not None:
                    found = (u, prov, models)
                    break
            if not found and chosen:
                # It didn't list its models (or refused the key): use it as set, and say what it answered.
                found = (c["url"].rstrip("/"), c["provider"], [])
                note_extra = problem or "it didn't list its models; check the address and key"
            if not found:
                _set(step="none", url=None, error="No Ollama found. Start one (start script, or ollama serve) or set an address in Settings.")
                return
            u, prov, models = found
            local = is_local(u)
            configured = settings["llm"].get("url")
            note = f"{configured} didn't answer; using {u}" if configured not in (None, "", "auto") and configured.rstrip("/") != u else ""
            note = "; ".join(x for x in (note, note_extra) if x)
            if prov != "ollama":
                c = settings["llm"]
                model = c["model"] if c["model"] != "auto" else (models[0] if models else "")
                vision = c.get("vision_model") if c.get("vision_model") != "auto" else ""
                name = {"anthropic": "Claude"}.get(prov, "OpenAI-compatible server")
                _set(url=u, provider=prov, local=local, models=models, model=model, vision_model=vision, note=note,
                     chosen_because=f"{name}: models as set (no downloads)")
            else:
                model, vision, why, missing = choose(models, local)
                _set(url=u, provider=prov, local=local, models=models, model=model, vision_model=vision, note=note, chosen_because=why)
                auto = settings["llm"].get("auto_pull", True) if pull_models is None else pull_models
                if missing and auto:
                    _set(step="pulling")
                    for name in missing:
                        try:
                            pull(u, name)
                        except Exception as e:
                            STATE["pulls"][name] = {"percent": 0, "status": f"failed: {e}"}
                            if name == vision:
                                _set(vision_model="", note=(note + "; " if note else "") + f"couldn't pull {name}, frame keywords off")
                            else:
                                raise
                    STATE["models"] = probe(u, prov) or STATE["models"]
                elif missing:
                    _set(note=(note + "; " if note else "") + "missing: " + ", ".join(missing) + " (turn on automatic downloads, or pull them)")
            _set(step="warming")
            warm()
            _set(step="ready")
        except Exception as e:
            _set(step="error", error=str(e)[:300])
        finally:
            _running = False

    threading.Thread(target=go, daemon=True, name="setup").start()
    return STATE


def watch() -> None:
    """Keeps looking while no server is found (Ollama may start after Editroom), every 20 seconds."""
    def loop():
        while True:
            time.sleep(20)
            if STATE["step"] in ("none", "error") and not _running:
                run()
    threading.Thread(target=loop, daemon=True, name="setup-watch").start()


def effective() -> dict:
    """The model server settings in force: Settings, with "auto" filled in by what setup found."""
    c = dict(settings["llm"])
    keys = c.get("api_keys") or {}
    service = c.get("service") or ""
    # Each service has its own key: from .env first, else the one typed in Settings.
    c["api_key"] = settings.secret(service) or keys.get(service) or c.get("api_key") or ""
    if STATE.get("url"):
        c["url"] = STATE["url"]
        c["provider"] = STATE.get("provider") or c.get("provider", "ollama")
    elif not c.get("url") or c["url"] == "auto":
        c["url"] = "http://127.0.0.1:11434"
    if not c.get("model") or c["model"] == "auto":
        c["model"] = STATE.get("model") or "qwen3:8b"
    if c.get("vision_model") == "auto":
        c["vision_model"] = STATE.get("vision_model") or ""
    return c
