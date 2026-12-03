"""Background work, one queue per kind of resource, and events for the browser.

- "media": proxies, thumbnails, waveforms (FFmpeg; NVENC/NVDEC when there).
- "gpu": transcripts and scene tags, one at a time so they don't fight over VRAM.
- "cpu": shot analysis and beats.
Each file's state per job ("waiting", "working", "ready", "failed") is pushed to the browser as it changes.
"""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
import traceback
from typing import Callable


class Events:
    def __init__(self) -> None:
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]

    def emit(self, kind: str, **data) -> None:
        msg = json.dumps({"type": kind, **data})
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, msg)
            except Exception:
                pass


events = Events()

# State per file path per job kind.
states: dict[str, dict[str, str]] = {}
_state_lock = threading.Lock()


def set_state(path: str, job: str, state: str, **extra) -> None:
    with _state_lock:
        states.setdefault(path, {})[job] = state
    events.emit("job", path=path, job=job, state=state, **extra)


def get_states(path: str) -> dict[str, str]:
    with _state_lock:
        return dict(states.get(path, {}))


class Lane:
    """A queue with its own worker threads. A job is (key, name, fn); a key already waiting isn't queued twice."""

    def __init__(self, name: str, workers: int = 1) -> None:
        self.name = name
        self.q: queue.PriorityQueue = queue.PriorityQueue()
        self.pending: set[str] = set()
        self.lock = threading.Lock()
        self.count = 0
        for i in range(workers):
            threading.Thread(target=self._run, name=f"{name}-{i}", daemon=True).start()

    def submit(self, path: str, job: str, fn: Callable[[], object], urgent: bool = False) -> bool:
        key = f"{job}:{path}"
        with self.lock:
            if key in self.pending:
                return False
            self.pending.add(key)
            self.count += 1
            order = self.count
        set_state(path, job, "waiting")
        self.q.put((0 if urgent else 1, order, key, path, job, fn))
        return True

    def _run(self) -> None:
        while True:
            _, _, key, path, job, fn = self.q.get()
            set_state(path, job, "working")
            t0 = time.time()
            try:
                fn()
                set_state(path, job, "ready", seconds=round(time.time() - t0, 1))
            except Exception as e:  # keep going with the next file
                traceback.print_exc()
                set_state(path, job, "failed", error=str(e)[:300])
            finally:
                with self.lock:
                    self.pending.discard(key)


media_lane = Lane("media", workers=2)
gpu_lane = Lane("gpu", workers=1)
cpu_lane = Lane("cpu", workers=2)
