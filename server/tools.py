"""FFmpeg, the GPU, and small shared helpers."""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = sys.platform.startswith("win")
# No console windows popping up for every ffmpeg run on Windows.
NO_WINDOW = 0x08000000 if WINDOWS else 0


def _find(name: str) -> str:
    env = os.environ.get(f"EDITROOM_{name.upper()}")
    if env and Path(env).exists():
        return env
    exe = name + (".exe" if WINDOWS else "")
    local = ROOT / "bin" / exe
    if local.exists():
        return str(local)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"{name} not found. Run scripts/install.ps1, or put {exe} in the bin folder or on PATH.")


@functools.cache
def ffmpeg() -> str:
    return _find("ffmpeg")


@functools.cache
def ffprobe() -> str:
    return _find("ffprobe")


def _quiet(args: list[str]) -> list[str]:
    # FFmpeg reads keys from stdin; in a server thread that can stall it. Never let it.
    if args and Path(args[0]).stem.lower() == "ffmpeg" and "-nostdin" not in args:
        return [args[0], "-nostdin", *args[1:]]
    return args


def run(args: list[str], timeout: float | None = None, input: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(_quiet(args), capture_output=True, timeout=timeout, input=input, creationflags=NO_WINDOW,
                          stdin=None if input is not None else subprocess.DEVNULL)


def popen(args: list[str], **kw) -> subprocess.Popen:
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.Popen(_quiet(args), creationflags=NO_WINDOW, **kw)


def probe(path: str) -> dict:
    r = run([ffprobe(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-400:])
    return json.loads(r.stdout or b"{}")


def stamp(path: str) -> str:
    """A name for a file's cached results: changes when the file does (path, size, date), like the Mac app."""
    try:
        st = os.stat(path)
        key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        key = path
    h = hashlib.sha1(key.encode()).hexdigest()[:12]
    return f"{Path(path).stem[:40]}-{h}"


# ---------------------------------------------------------------- GPU


@functools.cache
def nvidia_gpus() -> list[dict]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    try:
        r = run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"], timeout=10)
        out = []
        for line in r.stdout.decode().strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                try:
                    mem = int(float(parts[1]))
                except ValueError:
                    # Unified memory (DGX Spark's GB10) reports [N/A]: the GPU shares system RAM.
                    mem = _system_ram_mb()
                    parts[0] += " (unified memory)"
                out.append({"name": parts[0], "memory_mb": mem, "driver": parts[2]})
        return out
    except Exception:
        return []


def _system_ram_mb() -> int:
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


def gpu_memory_gb() -> float:
    """The biggest NVIDIA GPU's memory in GB, 0 without one. EDITROOM_GPU_GB overrides it (to size models by hand)."""
    if os.environ.get("EDITROOM_GPU_GB"):
        return float(os.environ["EDITROOM_GPU_GB"])
    gpus = nvidia_gpus()
    if gpus:
        return max(g["memory_mb"] for g in gpus) / 1024
    try:
        import torch

        if torch.cuda.is_available():
            return torch.cuda.get_device_properties(0).total_memory / 2**30
    except Exception:
        pass
    return 0.0


def in_docker() -> bool:
    return os.path.exists("/.dockerenv") or os.environ.get("EDITROOM_DOCKER") == "1"


@functools.cache
def nvenc() -> bool:
    """Whether FFmpeg can really encode on the GPU here (listed encoders aren't enough without a driver)."""
    try:
        r = run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.2",
                 "-c:v", "h264_nvenc", "-f", "null", "-"], timeout=30)
        return r.returncode == 0
    except Exception:
        return False


@functools.cache
def hwdecode() -> bool:
    try:
        r = run([ffmpeg(), "-hide_banner", "-hwaccels"], timeout=10)
        return b"cuda" in r.stdout and bool(nvidia_gpus())
    except Exception:
        return False


@functools.cache
def torch_device(pref: str = "auto") -> str:
    if pref and pref != "auto":
        return pref
    try:
        import torch  # noqa: F401

        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def video_encoder(setting: str = "auto", hevc: bool = False) -> list[str]:
    """Encoder arguments for good-quality output: NVENC on the GPU, or x264/x265."""
    use_gpu = setting == "nvenc" or (setting == "auto" and nvenc())
    if use_gpu:
        return ["-c:v", "hevc_nvenc" if hevc else "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "19",
                "-b:v", "0", "-spatial-aq", "1"] + (["-tag:v", "hvc1"] if hevc else [])
    if hevc:
        return ["-c:v", "libx265", "-preset", "fast", "-crf", "21", "-tag:v", "hvc1"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]


def system_info() -> dict:
    info = {"gpus": nvidia_gpus(), "nvenc": False, "cuda_decode": False, "torch": None, "ffmpeg": None}
    try:
        info["ffmpeg"] = ffmpeg()
        info["nvenc"] = nvenc()
        info["cuda_decode"] = hwdecode()
    except Exception as e:
        info["ffmpeg_error"] = str(e)
    try:
        import torch

        info["torch"] = {"version": torch.__version__, "cuda": torch.cuda.is_available(),
                         "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}
    except Exception:
        pass
    return info
