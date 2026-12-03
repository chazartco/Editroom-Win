"""What's said in a file, word by word with times (replaces Apple's on-device SpeechTranscriber).

faster-whisper on CUDA where CTranslate2 has a GPU (Windows/Linux x86 with NVIDIA). Where it doesn't but
PyTorch does (DGX Spark's ARM64 CUDA), Whisper through transformers. Else faster-whisper on the CPU.
Kept on disk as {"words": [{"start", "end", "text"}], "language"}, the Mac app's Transcript.
"""
from __future__ import annotations

import json
import threading

import numpy as np

from .. import tools
from ..config import settings, sub

FOLDER = sub("transcripts")
_model = None
_engine = None
_lock = threading.Lock()

HF_NAMES = {
    "large-v3-turbo": "openai/whisper-large-v3-turbo",
    "turbo": "openai/whisper-large-v3-turbo",
    "large-v3": "openai/whisper-large-v3",
    "medium": "openai/whisper-medium",
    "small": "openai/whisper-small",
    "base": "openai/whisper-base",
    "tiny": "openai/whisper-tiny",
}


def cache_file(path: str):
    return FOLDER / (tools.stamp(path) + ".json")


def cached(path: str) -> dict | None:
    f = cache_file(path)
    if f.exists():
        try:
            return json.loads(f.read_text("utf-8"))
        except Exception:
            return None
    return None


def _windows_dlls() -> None:
    """CTranslate2 on Windows needs cuBLAS and cuDNN DLLs: use the ones pip installed (nvidia-* wheels, or PyTorch's own)."""
    import os
    import sys
    import site

    if not sys.platform.startswith("win"):
        return
    from pathlib import Path

    for base in site.getsitepackages() + [site.getusersitepackages()]:
        for d in list(Path(base).glob("nvidia/*/bin")) + [Path(base) / "torch" / "lib"]:
            if d.is_dir():
                try:
                    os.add_dll_directory(str(d))
                    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                except OSError:
                    pass


def _ct2_cuda() -> bool:
    _windows_dlls()
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _load():
    global _model, _engine
    if _model is not None:
        return _model, _engine
    cfg = settings["speech"]
    name = cfg["model"]
    want = cfg["device"]
    torch_cuda = tools.torch_device() == "cuda"
    if name in ("", "auto"):
        name = "large-v3-turbo" if tools.gpu_memory_gb() >= 5 and want != "cpu" else "small"
    if want in ("auto", "cuda") and _ct2_cuda():
        from faster_whisper import WhisperModel

        _model = WhisperModel(name, device="cuda", compute_type=cfg["compute_type"] if cfg["compute_type"] != "auto" else "float16")
        _engine = "faster-whisper (CUDA)"
    elif want in ("auto", "cuda") and torch_cuda:
        import torch
        from transformers import pipeline

        _model = pipeline("automatic-speech-recognition", model=HF_NAMES.get(name, name), torch_dtype=torch.float16,
                          device="cuda:0")
        _engine = "transformers Whisper (CUDA)"
    else:
        from faster_whisper import WhisperModel

        cpu_name = name if want == "cpu" else ("small" if "large" in name else name)
        _model = WhisperModel(cpu_name, device="cpu", compute_type="int8")
        _engine = f"faster-whisper (CPU, {cpu_name})"
    return _model, _engine


def engine() -> str | None:
    return _engine


def _audio16k(path: str) -> np.ndarray:
    r = tools.run([tools.ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], timeout=60 * 60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def transcribe(path: str) -> dict:
    hit = cached(path)
    if hit is not None:
        return hit
    audio = _audio16k(path)
    words: list[dict] = []
    language = settings["speech"]["language"] or None
    if len(audio) < 1600 or float(np.abs(audio).max(initial=0)) < 1e-3:
        out = {"words": [], "language": language or ""}
    else:
        with _lock:
            model, eng = _load()
            if eng.startswith("transformers"):
                kw = {"generate_kwargs": {"language": language}} if language else {}
                res = model(audio.copy(), return_timestamps="word", chunk_length_s=30, batch_size=8, **kw)
                for ch in res.get("chunks", []):
                    a, b = ch.get("timestamp") or (None, None)
                    text = (ch.get("text") or "").strip()
                    if text and a is not None:
                        words.append({"start": round(float(a), 3), "end": round(float(b if b is not None else a + 0.3), 3), "text": text})
                detected = language or ""
            else:
                segments, info = model.transcribe(audio, language=language, word_timestamps=True, vad_filter=True,
                                                  beam_size=5, condition_on_previous_text=False)
                for seg in segments:
                    for w in seg.words or []:
                        text = w.word.strip()
                        if text:
                            words.append({"start": round(w.start, 3), "end": round(w.end, 3), "text": text})
                detected = info.language
        out = {"words": sorted(words, key=lambda w: w["start"]), "language": detected}
    cache_file(path).write_text(json.dumps(out), "utf-8")
    return out


# ---------------------------------------------------------------- Transcript helpers (Transcripts.swift)


def tokens(s: str) -> list[str]:
    out, cur = [], []
    for ch in s.lower():
        if ch.isalnum() or ch == "'":
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def text(t: dict) -> str:
    return " ".join(w["text"] for w in t["words"])


def sentences(t: dict, gap: float = 0.8) -> list[dict]:
    out: list[list] = []
    for w in t["words"]:
        ends = True if not out else out[-1][2][-1].endswith((".", "?", "!"))
        if out and not ends and w["start"] - out[-1][1] < gap:
            out[-1][1] = w["end"]
            out[-1][2].append(w["text"])
        else:
            out.append([w["start"], w["end"], [w["text"]]])
    return [{"start": a, "end": b, "text": " ".join(ws)} for a, b, ws in out]


def says(t: dict, phrase: str, typing: bool = False) -> bool:
    want = tokens(phrase)
    if not want:
        return False
    have = tokens(text(t))
    for i in range(0, len(have) - len(want) + 1):
        run = have[i:i + len(want)]
        whole = run[:-1] == want[:-1]
        last = run[-1].startswith(want[-1]) if typing else run[-1] == want[-1]
        if whole and last:
            return True
    return False


def occurrences(t: dict, phrase: str) -> list[dict]:
    want = tokens(phrase)
    ws = t["words"]
    have = [(tokens(w["text"]) or [""])[0] for w in ws]
    out = []
    for i in range(0, len(ws) - len(want) + 1):
        if want and have[i:i + len(want)] == want:
            lo, hi = max(0, i - 4), min(len(ws), i + len(want) + 5)
            out.append({"start": ws[i]["start"], "end": ws[i + len(want) - 1]["end"],
                        "context": " ".join(w["text"] for w in ws[lo:hi])})
    return out
