"""What each clip looks like over time and where a song's beats fall (port of MediaAnalyzer.swift).

Same measures as the Mac app (brightness, Laplacian-variance focus, frame-to-frame motion, Hasler and
Süsstrunk colourfulness, faces) so the planner scores shots the same way. Apple's aesthetics score has
no stand-in here, so it's left out and the planner gives every frame the same neutral value for it,
exactly as the Mac app does on systems without it.
"""
from __future__ import annotations

import json
import math

import cv2
import numpy as np

from . import tools
from .config import sub

FOLDER = sub("analysis")
VERSION = 2
_faces = None


def _cache(path: str, kind: str):
    return FOLDER / f"{tools.stamp(path)}-{kind}-v{VERSION}.json"


def _cached(f):
    if f.exists():
        try:
            return json.loads(f.read_text("utf-8"))
        except Exception:
            return None
    return None


def cached_clip(path: str):
    return _cached(_cache(path, "clip"))


def cached_music(path: str):
    return _cached(_cache(path, "beat"))


def _face_count(gray320: np.ndarray) -> int:
    global _faces
    if _faces is None:
        try:
            _faces = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        except Exception:
            _faces = False
        if _faces is not False and _faces.empty():
            _faces = False
    if _faces is False:
        return 0
    h, w = gray320.shape
    found = _faces.detectMultiScale(gray320, scaleFactor=1.15, minNeighbors=5, minSize=(14, 14))
    # Tiny faces in the background don't count.
    return int(sum(1 for (_, _, fw, fh) in found if (fw * fh) / (w * h) > 0.004))


class FrameMeasure:
    W, H = 160, 90

    def __init__(self) -> None:
        self.previous: np.ndarray | None = None

    def sample(self, rgb: np.ndarray, time: float) -> dict:
        gray_full = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray = cv2.resize(gray_full, (self.W, self.H), interpolation=cv2.INTER_AREA).astype(np.float64)
        small = cv2.resize(rgb, (48, 27), interpolation=cv2.INTER_AREA).astype(np.float64)
        luma = gray.mean() / 255
        # Laplacian variance: a standard measure of focus.
        c = gray[1:-1, 1:-1] * 4
        n = gray[1:-1, :-2] + gray[1:-1, 2:] + gray[:-2, 1:-1] + gray[2:, 1:-1]
        lap = n - c
        variance = float(lap.var())
        motion = 0.0
        g8 = gray.astype(np.uint8)
        if self.previous is not None:
            motion = float(np.abs(g8.astype(int) - self.previous.astype(int)).mean() / 255)
        self.previous = g8
        r, g, b = small[..., 0].ravel(), small[..., 1].ravel(), small[..., 2].ravel()
        rg = r - g
        yb = 0.5 * (r + g) - b
        color = (math.hypot(rg.std(), yb.std()) + 0.3 * math.hypot(rg.mean(), yb.mean())) / 110
        return {"time": round(time, 3), "luma": round(float(luma), 4), "sharpness": round(variance, 2), "motion": round(motion, 4),
                "color": round(min(1.5, color), 4), "faces": 0, "aesthetic": None, "utility": None}


def clip(asset: dict) -> dict | None:
    f = _cache(asset["path"], "clip")
    hit = _cached(f)
    if hit is not None:
        return hit
    result = _photo(asset) if asset["kind"] == "image" else _video(asset)
    if result:
        f.write_text(json.dumps(result), "utf-8")
    return result


def _decode(path: str, w: int, h: int, start: float = 0.0, fps: float | None = None, frames: int | None = None):
    vf = f"scale={w}:{h}:flags=area"
    if fps:
        vf = f"fps={fps:.6f}," + vf
    args = [tools.ffmpeg(), "-v", "error"]
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", path, "-an", "-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo"]
    if frames:
        args += ["-frames:v", str(frames)]
    args += ["-"]
    proc = tools.popen(args, stdout=-1, stderr=-1)
    size = w * h * 3
    try:
        while True:
            buf = proc.stdout.read(size)
            if not buf or len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        proc.stdout.close()
        proc.wait()


def _photo(asset: dict) -> dict | None:
    frame = next(_decode(asset["path"], 320, 180, frames=1), None)
    if frame is None:
        return None
    s = FrameMeasure().sample(frame, 0)
    s["faces"] = _face_count(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY))
    return {"duration": 5, "created": asset.get("created"), "samples": [s]}


def _video(asset: dict) -> dict | None:
    duration = float(asset["duration"])
    if duration <= 0.2:
        return None
    step = max(0.25, duration / 60)
    measure = FrameMeasure()
    samples = []
    t = step / 2
    for frame in _decode(asset["path"], 320, 180, start=step / 2, fps=1 / step):
        if t >= duration - 0.04:
            break
        s = measure.sample(frame, t)
        # Faces on every other frame, as the Mac app.
        if len(samples) % 2 == 0:
            s["faces"] = _face_count(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY))
        else:
            s["faces"] = samples[-1]["faces"]
        samples.append(s)
        t += step
    if not samples:
        return None
    return {"duration": duration, "created": asset.get("created"), "samples": samples}


# ---------------------------------------------------------------- Music


def read_mono(path: str, rate: int) -> np.ndarray | None:
    r = tools.run([tools.ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"], timeout=60 * 30)
    if r.returncode != 0 or not r.stdout:
        return None
    return np.frombuffer(r.stdout, dtype=np.float32)


def music(asset: dict) -> dict | None:
    f = _cache(asset["path"], "beat")
    hit = _cached(f)
    if hit is not None:
        return hit
    x = read_mono(asset["path"], 22050)
    if x is None:
        return None
    result = beats(x, 22050.0)
    if result:
        f.write_text(json.dumps(result), "utf-8")
    return result


def beats(x: np.ndarray, rate: float) -> dict | None:
    """Tempo and beats: spectral-flux onsets, tempo by autocorrelation (favouring ~120 BPM), the best-fitting
    beat grid nudged to the onsets, and where bars start (where the bass hits hardest). Same steps and
    constants as the Mac app."""
    n, hop = 1024, 512
    if len(x) <= n * 8 or len(x) <= rate * 6:
        return None
    frames = (len(x) - n) // hop
    half = n // 2
    low_bins = max(2, int(150 / (rate / n)))
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    window = np.hanning(n + 1)[:n].astype(np.float32)  # periodic Hann
    framed = x[idx] * window
    rms = np.sqrt((framed ** 2).mean(axis=1))
    # vDSP's normalised Hann and packed real FFT scale magnitudes by ~3.27 against numpy's; match them,
    # since log1p(100·mag) isn't scale-free.
    mag = np.abs(np.fft.rfft(framed, axis=1))[:, :half] * 3.266
    v = np.log1p(100 * mag[:, 1:])
    d = np.diff(np.vstack([np.zeros((1, v.shape[1]), v.dtype), v]), axis=0)
    d[d < 0] = 0
    flux = d.sum(axis=1)
    low = d[:, : low_bins - 1].sum(axis=1)

    fps = rate / hop

    def detrend(a: np.ndarray) -> np.ndarray:
        r = max(1, int(fps * 0.25))
        prefix = np.concatenate([[0.0], np.cumsum(a, dtype=np.float64)])
        i = np.arange(len(a))
        lo = np.maximum(0, i - r)
        hi = np.minimum(len(a), i + r + 1)
        m = (prefix[hi] - prefix[lo]) / (hi - lo)
        return np.maximum(0, a - m)

    env = detrend(flux)
    bass_env = detrend(low)

    best_bpm, best_score = 120.0, -math.inf
    for bpm10 in range(700, 1801, 2):
        bpm = bpm10 / 10
        lag = 60 / bpm * fps
        l0 = int(lag)
        frac = lag - l0
        m = len(env) - l0 - 1
        if m <= 0:
            continue
        vv = env[l0:l0 + m] * (1 - frac) + env[l0 + 1:l0 + 1 + m] * frac
        s = float((env[:m] * vv).sum())
        octave = math.log2(bpm / 120)
        weighted = s / max(1, m) * math.exp(-0.5 * octave * octave / (0.9 * 0.9))
        if weighted > best_score:
            best_bpm, best_score = bpm, weighted
    period = 60 / best_bpm * fps

    env_top = max(env.max(initial=1), 1e-6)
    bass_top = max(bass_env.max(initial=1), 1e-6)
    pulse = env / env_top + bass_env / bass_top
    phase, phase_score = 0.0, -1.0
    p = 0.0
    while p < period:
        ts = np.arange(p, len(pulse), period).astype(int)
        s = float(pulse[ts].sum())
        if s > phase_score:
            phase_score, phase = s, p
        p += 0.5

    beat_frames = [phase]
    t = phase
    while True:
        predicted = t + period
        if int(predicted) >= len(pulse) - 1:
            break
        lo = max(0, int(predicted - period * 0.08))
        hi = min(len(pulse) - 1, int(predicted + period * 0.08))
        seg = pulse[lo:hi + 1]
        top = 0.0
        at = predicted
        if len(seg):
            k = int(np.argmax(seg))
            if seg[k] > 0:
                top, at = float(seg[k]), float(lo + k)
        t = predicted + (at - predicted) * 0.5 if top > 0 else predicted
        beat_frames.append(t)

    if len(beat_frames) > 8:
        b = np.array(beat_frames)
        i = np.arange(len(b), dtype=np.float64)
        slope, intercept = np.polyfit(i, b, 1)
        fitted = intercept + slope * i
        residual = math.sqrt(float(((b - fitted) ** 2).mean())) / fps
        if residual < 0.03:
            beat_frames = [f for f in fitted.tolist() if f >= 0]
        else:
            beat_frames = [float(b[max(0, j - 1):min(len(b), j + 2)].mean()) for j in range(len(b))]
    if len(beat_frames) > 1:
        bpm = 60 / ((beat_frames[-1] - beat_frames[0]) / (len(beat_frames) - 1) / fps)
    else:
        bpm = best_bpm

    bar_phase, bar_score = 0, -1.0
    for m in range(4):
        s = 0.0
        for j, bf in enumerate(beat_frames):
            if j % 4 == m:
                k = max(0, min(len(bass_env) - 1, int(round(bf))))
                s += float(bass_env[k]) + 0.25 * float(env[k])
        if s > bar_score:
            bar_score, bar_phase = s, m

    energy = []
    for j, bf in enumerate(beat_frames):
        lo = int(bf)
        hi = min(len(rms), int(beat_frames[j + 1] if j + 1 < len(beat_frames) else bf + period))
        energy.append(float(rms[lo:hi].mean()) if hi > lo else 0.0)
    top = max(energy, default=1) or 1
    energy = [round(e / top, 4) for e in energy]
    offset = (n / 2) / rate
    return {"duration": round(len(x) / rate, 3), "bpm": round(bpm, 3), "beats": [round(bf / fps + offset, 4) for bf in beat_frames],
            "barPhase": bar_phase, "energy": energy}
