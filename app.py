"""Daily Tasks - a Notion-style to-do app for Google Tasks + Google Calendar.

    python app.py            open the board
    python app.py --startup  open the "Today" page (used at Windows login)

Starts a small local server and shows the UI in the app's own window (WebView2), or in an Edge/Chrome
app window if WebView2 is missing. If the app is already open, its window is brought to the front.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path

from webview.errors import WebViewException

from google_client import DATA_DIR
from server import run_until_idle, serve
from window import focus_existing, show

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


WINDOW_TITLE = "Daily Tasks"  # <title> in web/index.html


def app_windows() -> set[int]:
    """Handles of the visible Daily Tasks browser windows."""
    user32, found = ctypes.windll.user32, set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(wintypes.HWND(hwnd), title, 128)
        user32.GetClassNameW(wintypes.HWND(hwnd), cls, 64)
        if title.value == WINDOW_TITLE and cls.value.startswith("Chrome_WidgetWin") and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            found.add(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def maximize_new_window(before: set[int], timeout: float = 20) -> None:
    """Fill the screen. Edge ignores --start-maximized when it is already running, so do it here too."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        new = app_windows() - before
        if new:
            for hwnd in new:
                ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 3)  # SW_MAXIMIZE
                ctypes.windll.user32.SetForegroundWindow(wintypes.HWND(hwnd))
            return
        time.sleep(0.1)


def claim_single_instance(timeout: float = 40) -> bool:
    """True: we are the only copy, go ahead. False: another copy is open and now in front.

    Launching twice in a row is easy because the window takes a few seconds to appear, so wait for the
    first copy's window, or for that copy to finish closing.
    """
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    mutex = kernel32.CreateMutexW(None, False, "DailyTasks-single-instance")  # released when we exit
    deadline = time.monotonic() + timeout
    while kernel32.WaitForSingleObject(mutex, 200) not in (0, 0x80):  # acquired / its owner exited
        if focus_existing():
            return False
        info = running_instance()
        if info and info.get("browser"):
            open_window(info, "board")
            return False
        if time.monotonic() > deadline:
            return False
    return True


def open_window(info: dict, view: str) -> None:
    url = f"http://127.0.0.1:{info['port']}/?t={info['token']}#{view}"
    for exe in [*BROWSERS, shutil.which("msedge"), shutil.which("chrome")]:
        if exe and Path(exe).exists():
            before = app_windows()
            subprocess.Popen([str(exe), f"--app={url}", "--start-maximized"])
            threading.Thread(target=maximize_new_window, args=(before,)).start()
            return
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--startup", action="store_true", help="open the Today page (login popup)")
    view = "today" if parser.parse_args().startup else "board"

    if not claim_single_instance():
        return

    token = secrets.token_urlsafe(24)
    httpd, app = serve(token)
    info = {"port": httpd.server_address[1], "token": token}
    STATE_FILE.write_text(json.dumps(info))
    try:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            show(f"http://127.0.0.1:{info['port']}/?t={token}&native=1#{view}")
            app.finish_requests()
            STATE_FILE.unlink(missing_ok=True)
            os._exit(0)  # skip the .NET runtime's slow shutdown
        except WebViewException:  # no WebView2 on this PC: use an Edge/Chrome window instead
            httpd.shutdown()
            STATE_FILE.write_text(json.dumps({**info, "browser": True}))
        open_window(info, view)
        run_until_idle(httpd, app)
    finally:
        STATE_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
