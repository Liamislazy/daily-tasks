"""Daily Tasks - a Notion-style to-do app for Google Tasks + Google Calendar.

    python app.py            open the board
    python app.py --startup  open the "Today" page (used at Windows login)

Starts a small local server (or reuses the one already running) and opens the UI in a
chromeless Edge/Chrome app window. The server exits by itself once all windows are closed.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import urllib.request
import webbrowser
from pathlib import Path

from google_client import DATA_DIR
from server import run_until_idle, serve

STATE_FILE = DATA_DIR / "server.json"  # port + token of the running instance

BROWSERS = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
]


def running_instance() -> dict | None:
    try:
        info = json.loads(STATE_FILE.read_text())
        req = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/ping",
                                     headers={"X-Token": info["token"]})
        with urllib.request.urlopen(req, timeout=2):
            return info
    except (OSError, ValueError, KeyError):
        return None


def open_window(info: dict, view: str) -> None:
    url = f"http://127.0.0.1:{info['port']}/?t={info['token']}#{view}"
    for exe in [*BROWSERS, shutil.which("msedge"), shutil.which("chrome")]:
        if exe and Path(exe).exists():
            subprocess.Popen([str(exe), f"--app={url}", "--window-size=1360,880"])
            return
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--startup", action="store_true", help="open the Today page (login popup)")
    view = "today" if parser.parse_args().startup else "board"

    info = running_instance()
    if info:
        open_window(info, view)
        return

    token = secrets.token_urlsafe(24)
    httpd, app = serve(token)
    info = {"port": httpd.server_address[1], "token": token}
    STATE_FILE.write_text(json.dumps(info))
    try:
        open_window(info, view)
        run_until_idle(httpd, app)
    finally:
        STATE_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
