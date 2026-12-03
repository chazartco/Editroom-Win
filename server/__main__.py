"""python -m server  [--host 0.0.0.0] [--port 7860] [--no-browser]"""
import argparse
import os
import shutil
import subprocess
import sys
import threading
import webbrowser

import uvicorn

from .config import settings


def open_window(url: str) -> None:
    """On Windows, an app window (Edge or Chrome without tabs and address bar); elsewhere, the default browser."""
    if sys.platform.startswith("win"):
        pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        for exe in [shutil.which("msedge"), *[os.path.join(p, "Microsoft", "Edge", "Application", "msedge.exe") for p in pf if p],
                    shutil.which("chrome"), *[os.path.join(p, "Google", "Chrome", "Application", "chrome.exe") for p in pf if p]]:
            if exe and os.path.exists(exe):
                subprocess.Popen([exe, f"--app={url}", "--window-size=1600,1000"])
                return
    webbrowser.open(url)


def main() -> None:
    ap = argparse.ArgumentParser(description="Editroom server")
    ap.add_argument("--host", default=settings["host"], help="0.0.0.0 to open it from other machines on your network")
    ap.add_argument("--port", type=int, default=settings["port"])
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '::') else a.host}:{a.port}/"
    print(f"Editroom is running at {url}")
    if not a.no_browser:
        threading.Timer(1.5, lambda: open_window(url)).start()
    uvicorn.run("server.app:app", host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
