"""Local HTTP server: serves the web UI from ./web and a small JSON API over GoogleClient.

Security: binds to 127.0.0.1 only, checks the Host header (DNS-rebinding), and every API call must
carry the per-session random token in an X-Token header. A custom header can't be sent cross-site
without a CORS preflight, which this server never approves, so other websites can't call the API.
"""

from __future__ import annotations

import datetime as dt
import json
import mimetypes
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from google_client import GoogleClient, wait_for_internet

# Inside a PyInstaller build the bundled files are unpacked to sys._MEIPASS.
WEB_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "web"
STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/styles.css": "styles.css",
                "/icon.png": "icon.png"}

WINDOW_TIMEOUT = 180  # s without a heartbeat before a window counts as closed (hidden tabs are throttled)
STARTUP_GRACE = 120  # s to wait for the first window to load
BYE_GRACE = 8  # s after a window closes, in case it was only reloading


class App:
    def __init__(self, token: str):
        self.token = token
        self.api_lock = threading.Lock()  # googleapiclient's transport isn't thread-safe
        self._client: GoogleClient | None = None
        self.windows: dict[str, float] = {}
        self.pending = 0  # API calls being handled or waiting for the lock
        self.pending_lock = threading.Lock()
        self.started = time.monotonic()
        self.last_bye = 0.0

    @property
    def client(self) -> GoogleClient:
        if self._client is None:
            wait_for_internet()
            self._client = GoogleClient()
        return self._client

    def count_request(self, change: int) -> None:
        with self.pending_lock:
            self.pending += change

    def finish_requests(self, timeout: float = 20) -> None:
        """After the window closed: let changes that are still on their way reach Google."""
        deadline = time.monotonic() + timeout
        time.sleep(0.5)  # requests sent at the very last moment
        while self.pending and time.monotonic() < deadline:
            time.sleep(0.1)

    def reset_client(self) -> None:
        self._client = None

    # ------------------------------------------------------- API actions
    def state(self, day: dt.date) -> dict:
        lists = self.client.task_lists()
        return {"lists": lists, "tasks": self.client.list_tasks(lists), "events": self.client.events_on(day)}

    def handle(self, path: str, query: dict, body: dict):
        c = self.client
        if path == "state":
            return self.state(dt.date.fromisoformat(query["day"]))
        if path == "history":
            return {"tasks": c.finished_tasks(c.task_lists())}
        if path == "events":
            return {"events": c.events_on(dt.date.fromisoformat(query["day"]))}
        if path == "task/create":
            return c.add_task(body["list_id"], body["title"], body.get("notes", ""), body.get("due"),
                              body.get("previous"))
        if path == "task/update":
            return c.update_task(body["list_id"], body["id"], body["changes"])
        if path == "task/move":
            return c.move_task(body["list_id"], body["id"], body.get("dest_list_id"), body.get("previous"))
        if path == "task/delete":
            return c.delete_task(body["list_id"], body["id"]) or {}
        if path == "list/create":
            return c.create_list(body["title"])
        if path == "event/create":
            e = c.add_event(body["title"], body["start"], body["end"], body.get("description", ""))
            return {"id": e["id"]}
        if path == "event/move":
            c.move_event(body["calendar_id"], body["id"], body["start"], body["end"])
            return {}
        if path == "event/delete":
            return c.delete_event(body["calendar_id"], body["id"]) or {}
        raise KeyError(path)

    # -------------------------------------------------- window tracking
    def heartbeat(self, window: str) -> None:
        self.windows[window] = time.monotonic()

    def bye(self, window: str) -> None:
        self.windows.pop(window, None)
        self.last_bye = time.monotonic()

    def idle(self) -> bool:
        now = time.monotonic()
        self.windows = {w: t for w, t in self.windows.items() if now - t < WINDOW_TIMEOUT}
        if self.windows or now - self.last_bye < BYE_GRACE:
            return False
        return self.last_bye > 0 or now - self.started > STARTUP_GRACE


def make_handler(app: App, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):  # keep the console quiet
            pass

        def _send(self, status: int, payload: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def _json(self, status: int, data) -> None:
            self._send(status, json.dumps(data).encode(), "application/json; charset=utf-8")

        def _dispatch(self) -> None:
            if self.headers.get("Host") not in allowed_hosts:
                return self._json(HTTPStatus.FORBIDDEN, {"error": "bad host"})
            url = urlparse(self.path)

            if not url.path.startswith("/api/"):
                name = STATIC_FILES.get(url.path)
                if self.command != "GET" or name is None:
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
                if not ctype.startswith("image/"):
                    ctype += "; charset=utf-8"
                return self._send(HTTPStatus.OK, (WEB_DIR / name).read_bytes(), ctype)

            if self.headers.get("X-Token") != app.token:
                return self._json(HTTPStatus.FORBIDDEN, {"error": "bad token"})
            path = url.path[len("/api/"):]
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}

            if path == "ping":
                return self._json(HTTPStatus.OK, {"ok": True})
            if path == "heartbeat":
                app.heartbeat(body.get("window", ""))
                return self._json(HTTPStatus.OK, {})
            if path == "bye":
                app.bye(body.get("window", ""))
                return self._json(HTTPStatus.OK, {})
            app.count_request(1)
            try:
                with app.api_lock:
                    try:
                        result = app.handle(path, query, body)
                    except RefreshError:  # sign-in expired while running: sign in again, then retry
                        app.reset_client()
                        result = app.handle(path, query, body)
                self._json(HTTPStatus.OK, result if result is not None else {})
            except HttpError as e:
                self._json(e.status_code or 502, {"error": e.reason or str(e)})
            except KeyError as e:
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"missing or unknown: {e}"})
            except Exception as e:  # noqa: BLE001 - shown to the user as a toast
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
            finally:
                app.count_request(-1)

        do_GET = _dispatch
        do_POST = _dispatch

    return Handler


PREFERRED_PORT = 47821  # fixed so the page's origin (and its saved settings) stays the same between launches


def serve(token: str) -> tuple[ThreadingHTTPServer, App]:
    """Bind to localhost (preferred port, else any free one). Call run_until_idle() to serve."""
    app = App(token)
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", PREFERRED_PORT), None)
    except OSError:  # port taken by something else
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), None)
    httpd.RequestHandlerClass = make_handler(app, httpd.server_address[1])
    httpd.daemon_threads = True
    return httpd, app


def run_until_idle(httpd: ThreadingHTTPServer, app: App) -> None:
    """Serve until every app window has been closed."""
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    while not app.idle():
        time.sleep(5)
    httpd.shutdown()
