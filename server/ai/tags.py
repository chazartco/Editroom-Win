"""What a clip or photo shows ("pool", "dog", "sunset"), with the times it shows (replaces Apple's Vision).

SigLIP on CUDA scores every frame against a fixed list of labels, each on its own (yes/no, like Vision's
classifier), so a frame can be "beach" and "people" and "sunset" at once. A vision model on Ollama
(e.g. on the Spark) can add free keywords for a few frames, as Apple Intelligence did on macOS 27.
Kept on disk as {"tags": [{"name", "confidence", "times"}]}, the Mac app's SceneTags.
"""
from __future__ import annotations

import io
import json
import threading
from pathlib import Path

import numpy as np

from .. import tools
from ..config import settings, sub
from . import llm

FOLDER = sub("scenes")
VOCAB = json.loads((Path(__file__).parent / "vocab.json").read_text("utf-8"))
LABELS: list[str] = VOCAB["labels"]
ALIASES: dict[str, list[str]] = VOCAB["aliases"]
PROMPT_OVERRIDES = {
    "sunset sunrise": "a sunset or sunrise",
    "water body": "a body of water",
    "people": "people",
    "adult": "an adult person",
    "indoor": "an indoor scene",
    "outdoor": "an outdoor scene",
    "daytime": "a scene in daylight",
    "nighttime": "a scene at night",
    "screenshot": "a screenshot of a computer or phone screen",
}
SURE = 0.35  # as the Mac app: kept where fairly sure somewhere in the clip
VERSION = 1

_model = None
_lock = threading.Lock()


def cache_file(path: str):
    return FOLDER / (tools.stamp(path) + f"-v{VERSION}.json")


def cached(path: str) -> dict | None:
    f = cache_file(path)
    if f.exists():
        try:
            return json.loads(f.read_text("utf-8"))
        except Exception:
            return None
    return None


def _load():
    global _model
    if _model is not None:
        return _model
    import open_clip
    import torch

    cfg = settings["tags"]
    device = tools.torch_device(cfg["device"])
    model, _, preprocess = open_clip.create_model_and_transforms(cfg["model"], pretrained=cfg["pretrained"], device=device)
    model.eval()
    if device == "cuda":
        model = model.half()
    tokenizer = open_clip.get_tokenizer(cfg["model"])
    prompts = [f"a photo of {PROMPT_OVERRIDES.get(l, l)}." for l in LABELS]
    with torch.no_grad():
        t = tokenizer(prompts).to(device)
        text = model.encode_text(t)
        text = text / text.norm(dim=-1, keepdim=True)
    scale = float(model.logit_scale.exp())
    bias = float(model.logit_bias) if getattr(model, "logit_bias", None) is not None else -10.0
    _model = {"model": model, "pre": preprocess, "text": text, "device": device, "scale": scale, "bias": bias}
    return _model


def engine() -> str | None:
    if _model is None:
        return None
    return f"{settings['tags']['model']} ({_model['device']})"


def frame_jpeg(path: str, t: float, size: int = 640) -> bytes | None:
    seek = ["-ss", f"{max(0, t):.3f}"] if t > 0 else []
    r = tools.run([tools.ffmpeg(), "-v", "error", *seek, "-i", path, "-frames:v", "1",
                   "-vf", f"scale='min({size},iw)':-2", "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "-"], timeout=60)
    return r.stdout if r.returncode == 0 and r.stdout else None


def classify(images: list) -> list[list[tuple[str, float]]]:
    """Per image, the labels at 0.2 or more, with a 0-1 confidence."""
    import torch

    m = _load()
    batch = torch.stack([m["pre"](im) for im in images]).to(m["device"])
    if m["device"] == "cuda":
        batch = batch.half()
    with torch.no_grad():
        f = m["model"].encode_image(batch)
        f = f / f.norm(dim=-1, keepdim=True)
        logits = (f @ m["text"].T).float() * m["scale"] + m["bias"]
    # Zero-shot SigLIP is shy: raw scores for a right label are often 0.05-0.5. The offset (Settings ›
    # tags › offset) lifts them to Vision-like confidences; tune it on your own footage if tags are too few.
    offset = float(settings["tags"].get("offset", 4.0))
    probs = torch.sigmoid(logits + offset).cpu().numpy()
    out = []
    for row in probs:
        idx = np.argsort(-row)[:12]
        out.append([(LABELS[i], float(row[i])) for i in idx if row[i] >= 0.2])
    return out


def _gather(seen: list[tuple[float, list[tuple[str, float]]]]) -> dict:
    best: dict[str, list] = {}
    for t, labels in seen:
        for name, c in labels:
            e = best.setdefault(name, [0.0, []])
            e[0] = max(e[0], c)
            if c >= SURE:
                e[1].append(round(t, 2))
    tags = [{"name": k, "confidence": round(v[0], 2), "times": v[1]} for k, v in best.items() if v[0] >= SURE]
    return {"tags": sorted(tags, key=lambda d: -d["confidence"])}


def _add_described(tags: dict, described: list[tuple[float, list[str]]]) -> None:
    for t, words in described:
        for w in set(words):
            hit = next((x for x in tags["tags"] if x["name"] == w), None)
            if hit:
                if t not in hit["times"]:
                    hit["times"].append(t)
            else:
                tags["tags"].append({"name": w, "confidence": 0.6, "times": [t]})


def see(path: str, kind: str, duration: float) -> dict:
    hit = cached(path)
    if hit is not None:
        return hit
    from PIL import Image

    if kind == "image":
        times = [0.0]
    else:
        n = min(20, max(8, int(round(duration))))
        times = [duration * (i + 0.5) / n for i in range(n)]
    frames: list[tuple[float, bytes]] = []
    for t in times:
        b = frame_jpeg(path, t)
        if b:
            frames.append((t, b))
    if not frames:
        raise RuntimeError("No frames could be read")
    images = [Image.open(io.BytesIO(b)).convert("RGB") for _, b in frames]
    with _lock:
        labels = []
        for i in range(0, len(images), 16):
            labels += classify(images[i:i + 16])
    tags = _gather(list(zip([t for t, _ in frames], labels)))
    # Keywords from a vision model for a few frames: vehicles, expressions, actions the fixed labels miss.
    if settings["llm"].get("vision_model"):
        k = 1 if kind == "image" else min(6, max(2, int(duration / 3)))
        picks = sorted({frames[int(i * len(frames) / k)] for i in range(k)}, key=lambda f: f[0])
        described = []
        for t, b in picks:
            words = llm.keywords(b)
            if words:
                described.append((round(t, 2), words))
        _add_described(tags, described)
    cache_file(path).write_text(json.dumps(tags), "utf-8")
    return tags


# ---------------------------------------------------------------- Matching (SceneTags.swift)


def singular(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _stem(w: str) -> str:
    for end in ["ing", "ter", "ers", "er", "ed", "es", "s"]:
        if len(w) > len(end) + 3 and w.endswith(end):
            w = w[: -len(end)]
            break
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def same_stem(a: str, b: str) -> bool:
    return len(a) >= 5 and len(b) >= 5 and _stem(a) == _stem(b)


def _words(tag: str) -> list[str]:
    return tag.split(" ") + ALIASES.get(tag, [])


def matching(tags: dict | None, word: str, typing: bool = False) -> list[dict]:
    if not tags:
        return []
    w = singular(word.lower())
    if len(w) < 2:
        return []
    out = []
    for tag in tags["tags"]:
        for p in _words(tag["name"]):
            if p == w or singular(p) == w or (typing and p.startswith(w)) or same_stem(p, w):
                out.append(tag)
                break
    return out


def shows(tags: dict | None, word: str, typing: bool = False) -> bool:
    return bool(matching(tags, word, typing))


def top(tags: dict | None, n: int) -> list[str]:
    if not tags:
        return []
    return [t["name"] for t in sorted(tags["tags"], key=lambda t: -t["confidence"])[:n]]
