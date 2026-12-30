"""Thin wrapper around the Google Tasks and Google Calendar APIs (returns plain JSON-able dicts)."""

from __future__ import annotations

import datetime as dt
import socket
import time
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Per-user data lives outside the app folder so rebuilding the .exe never loses it. Not under
# %APPDATA%: Windows redirects AppData writes made from packaged (MSIX) apps into a private copy,
# so tools launched from such apps and the real app would see different files.
DATA_DIR = Path.home() / ".daily-tasks"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CREDENTIALS_FILE = DATA_DIR / "credentials.json"  # OAuth client downloaded from Google Cloud
TOKEN_FILE = DATA_DIR / "token.json"  # created after the first sign-in

SCOPES = [
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]


def wait_for_internet(timeout: float = 90) -> bool:
    """At login Wi-Fi is often not connected yet, so poll until Google is reachable."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("www.googleapis.com", 443), timeout=3).close()
            return True
        except OSError:
            time.sleep(3)
    return False


def _local_tz() -> dt.tzinfo:
    return dt.datetime.now().astimezone().tzinfo


def _day_bounds(day: dt.date) -> tuple[str, str]:
    start = dt.datetime.combine(day, dt.time.min, _local_tz())
    return start.isoformat(), (start + dt.timedelta(days=1)).isoformat()


def load_credentials() -> Credentials:
    """Load the saved token, refreshing it or running the browser sign-in when needed."""
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
            return creds
        except RefreshError:
            pass  # token revoked/expired (Testing-mode apps expire after 7 days) -> sign in again
    if not CREDENTIALS_FILE.exists():
        raise FileNotFoundError(f"Missing {CREDENTIALS_FILE}. See README.md for how to create it.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    TOKEN_FILE.write_text(creds.to_json())
    return creds


class GoogleClient:
    def __init__(self):
        creds = load_credentials()
        self.tasks = build("tasks", "v1", credentials=creds, cache_discovery=False)
        self.calendar = build("calendar", "v3", credentials=creds, cache_discovery=False)

    # ------------------------------------------------------------- tasks
    def task_lists(self) -> list[dict]:
        resp = self.tasks.tasklists().list(maxResults=100).execute()
        return [{"id": tl["id"], "title": tl["title"]} for tl in resp.get("items", [])]

    def create_list(self, title: str) -> dict:
        tl = self.tasks.tasklists().insert(body={"title": title}).execute()
        return {"id": tl["id"], "title": tl["title"]}

    def _fetch(self, list_id: str, **params) -> list[dict]:
        items, page_token = [], None
        while True:
            resp = self.tasks.tasks().list(
                tasklist=list_id, maxResults=100, pageToken=page_token, **params
            ).execute()
            items += resp.get("items", [])
            page_token = resp.get("nextPageToken")
            if not page_token:
                return items

    def list_tasks(self, lists: list[dict]) -> list[dict]:
        """Open tasks from every list, plus tasks completed today (for the Done column)."""
        today_start, _ = _day_bounds(dt.date.today())
        out = []
        for tl in lists:
            raw = self._fetch(tl["id"], showCompleted=False)
            raw += [
                t for t in self._fetch(tl["id"], showCompleted=True, showHidden=True, completedMin=today_start)
                if t.get("status") == "completed"
            ]
            for t in raw:
                if not t.get("title", "").strip() or t.get("deleted"):
                    continue
                out.append(self._task_json(t, tl["id"]))
        return out

    def finished_tasks(self, lists: list[dict], days: int = 371) -> list[dict]:
        """Tasks completed in the last `days` days, not counting today (list_tasks returns those)."""
        today = dt.date.today()
        start, _ = _day_bounds(today - dt.timedelta(days))
        end, _ = _day_bounds(today)
        return [
            self._task_json(t, tl["id"])
            for tl in lists
            for t in self._fetch(tl["id"], showCompleted=True, showHidden=True, completedMin=start, completedMax=end)
            if t.get("status") == "completed" and t.get("title", "").strip()
        ]

    @staticmethod
    def _task_json(t: dict, list_id: str) -> dict:
        return {
            "id": t["id"],
            "list_id": list_id,
            "title": t.get("title", ""),
            "notes": t.get("notes", ""),
            # Tasks API keeps only the date part of `due`; the time is always 00:00 UTC.
            "due": t["due"][:10] if t.get("due") else None,
            "done": t.get("status") == "completed",
            "completed": t.get("completed"),  # UTC timestamp, or None
            "parent": t.get("parent"),
            "position": t.get("position", ""),
        }

    def add_task(self, list_id: str, title: str, notes: str = "", due: str | None = None,
                 previous: str | None = None) -> dict:
        body = {"title": title}
        if notes:
            body["notes"] = notes
        if due:
            body["due"] = f"{due}T00:00:00.000Z"
        t = self.tasks.tasks().insert(tasklist=list_id, body=body, previous=previous).execute()
        return self._task_json(t, list_id)

    def update_task(self, list_id: str, task_id: str, changes: dict) -> dict:
        body = {}
        if "title" in changes:
            body["title"] = changes["title"]
        if "notes" in changes:
            body["notes"] = changes["notes"]
        if "due" in changes:
            body["due"] = f"{changes['due']}T00:00:00.000Z" if changes["due"] else None
        if "done" in changes:
            body["status"] = "completed" if changes["done"] else "needsAction"
            if not changes["done"]:
                body["completed"] = None
        t = self.tasks.tasks().patch(tasklist=list_id, task=task_id, body=body).execute()
        return self._task_json(t, list_id)

    def move_task(self, list_id: str, task_id: str, dest_list_id: str | None = None,
                  previous: str | None = None) -> dict:
        params = {"tasklist": list_id, "task": task_id}
        if previous:
            params["previous"] = previous
        if dest_list_id and dest_list_id != list_id:
            params["destinationTasklist"] = dest_list_id
        t = self.tasks.tasks().move(**params).execute()
        return self._task_json(t, dest_list_id or list_id)

    def delete_task(self, list_id: str, task_id: str) -> None:
        self.tasks.tasks().delete(tasklist=list_id, task=task_id).execute()

    # ----------------------------------------------------------- calendar
    def calendars(self) -> list[dict]:
        resp = self.calendar.calendarList().list().execute()
        return [c for c in resp.get("items", []) if c.get("selected") or c.get("primary")]

    def events_on(self, day: dt.date) -> list[dict]:
        time_min, time_max = _day_bounds(day)
        events = []
        for cal in self.calendars():
            resp = self.calendar.events().list(
                calendarId=cal["id"], timeMin=time_min, timeMax=time_max,
                singleEvents=True, orderBy="startTime", maxResults=100,
            ).execute()
            for e in resp.get("items", []):
                if e.get("status") == "cancelled":
                    continue
                all_day = "date" in e["start"]
                events.append({
                    "id": e["id"],
                    "calendar_id": cal["id"],
                    "calendar": cal.get("summaryOverride") or cal.get("summary", ""),
                    "color": cal.get("backgroundColor", "#4285f4"),
                    "title": e.get("summary", "(no title)"),
                    "all_day": all_day,
                    "start": e["start"].get("date") or e["start"]["dateTime"],
                    "end": e["end"].get("date") or e["end"]["dateTime"],
                    "location": e.get("location", ""),
                    "link": e.get("htmlLink", ""),
                    # Only events you organise on a calendar you can write to can be dragged.
                    "editable": cal.get("accessRole") in ("owner", "writer")
                                and e.get("organizer", {}).get("self", True),
                })
        return events

    def add_event(self, title: str, start: str, end: str, description: str = "",
                  calendar_id: str = "primary") -> dict:
        body = {"summary": title, "start": {"dateTime": start}, "end": {"dateTime": end}}
        if description:
            body["description"] = description
        return self.calendar.events().insert(calendarId=calendar_id, body=body).execute()

    def move_event(self, calendar_id: str, event_id: str, start: str, end: str) -> dict:
        body = {"start": {"dateTime": start}, "end": {"dateTime": end}}
        return self.calendar.events().patch(calendarId=calendar_id, eventId=event_id, body=body).execute()

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        self.calendar.events().delete(calendarId=calendar_id, eventId=event_id).execute()
