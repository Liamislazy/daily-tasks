# Daily Tasks

A drag-and-drop to-do app for Windows, backed by **Google Tasks** and **Google Calendar**.
Everything syncs with Google, so changes also show up on your phone, in Gmail and in Google Calendar.

> **🛠️ Vibecoded personal tool.** I vibecoded this project with an AI coding assistant (Claude Code) as a
> personal tool for my own day-to-day planning. It does what I need, but it isn't a polished or supported
> product: expect rough edges, Windows-only bits and no tests. Feel free to fork it and bend it to your own workflow.

## Views

- **Today**: what's overdue, due today and due in the next 3 days, plus the **next step** from each list with a
  *Do today* button. This is the page that pops up, filling the screen, when you log in.
  At the top: your **streak** (days in a row with a finished task) and a GitHub-style year calendar, brighter = more
  tasks finished that day. It's read from Google Tasks, so tasks you delete there stop counting.
- **Board**: Kanban columns by date: *No date · Overdue · Today · Tomorrow · Upcoming · Done today*.
  **Drag a card to another column to change its due date** (dropping on *Upcoming* sets it to one week out; *Done today* completes it).
- **Lists**: one column per Google Tasks list. **Drag to reorder** or **drag to another list to move it**. Subtasks are shown under their parent.
  The **Finished** column holds the past year's completed tasks: drop a task there to finish it, drag one out to reopen it.
- **Calendar** (right side): a day timeline of all your checked calendars.
  - **Drag a task onto the timeline** to schedule it as a 30-minute event at that time.
  - **Drag an event** to move it, drag its **bottom edge** to change its length.
  - ‹ › to change day; the amber line is now.
  - Hide it with the panel button in its header (or press `C`) for more room; bring it back with the **Calendar** button. It remembers your choice.

Click a list under **Show only** in the left sidebar to see just that list. The colors follow Windows' light/dark setting.

Click any card to open its side panel: rename it, set the due date, move it to another list, write notes,
or schedule it on the calendar for a specific time and duration. Changes save automatically.

On Board and Lists the **mouse wheel scrolls sideways**; `Shift` + wheel scrolls the column under the pointer, and holding
the wheel button while dragging pans in any direction.

Drag the inner edge of either sidebar to resize it; double-click the edge to reset.

**Shortcuts:** `N` new task · `/` or `Ctrl+K` search · `1` `2` `3` switch views · `R` refresh · `B` show/hide left sidebar · `C` show/hide calendar · `Esc` close panel.

## How it works

`app.py` starts a tiny local server (bound to 127.0.0.1, every API call needs a random per-session key) and
shows the UI in the app's own window (`window.py`, using Windows' built-in WebView2). The window has no title bar: drag the
top strip to move it, double-click the strip to maximize or restore. Without WebView2 it falls back to an Edge/Chrome app window.
The server stops when you close the window.
Your Google sign-in never leaves your computer: it's stored in `%USERPROFILE%\.daily-tasks\`.

## Setup

Requires Windows, Python 3.10+ (built and tested on 3.14) and Microsoft Edge (or Chrome).

### 1. Create your own Google OAuth client (one time, ~5 min)

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project.
2. **APIs & Services → Library:** enable **Google Tasks API** and **Google Calendar API**.
3. **Google Auth Platform → Branding / Audience:** choose **External**, fill in the app name and your email,
   and add your own Gmail address as a **test user**.
4. **Google Auth Platform → Clients → Create client:** type **Desktop app**. Download the JSON and save it as
   `%USERPROFILE%\.daily-tasks\credentials.json`.

> While the app is in Google's "Testing" mode, Google signs you out about every 7 days; the app then simply
> opens the Google sign-in page again.

### 2. Run it

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

The first run opens your browser to sign in to Google and approve access to Tasks and Calendar.

### 3. Turn it into an app (optional)

```bash
.venv\Scripts\pip install pyinstaller pillow
.venv\Scripts\python install.py
```

This builds the app into `Documents\Project\DailyTasks\DailyTasks.exe` (kept on the system drive, so it still
starts at login even if the source code lives on an external drive) and adds **Daily Tasks** to your Desktop and Start Menu, plus a
Startup shortcut that opens the Today page every time you log in. Options: `--no-login` (skip the login popup),
`--uninstall` (remove the shortcuts). Re-run it after changing the code (close the app first).

The login popup appears when you **log in** (boot or sign-out/sign-in), not when the laptop wakes from sleep.

## Files

| File | What it is |
| --- | --- |
| `app.py` | Launcher (`--startup` opens the Today page) |
| `window.py` | The app window, without a title bar |
| `server.py` | Local server + JSON API |
| `google_client.py` | Google Tasks + Calendar calls and sign-in |
| `web/` | The UI: `index.html`, `styles.css`, `app.js` |
| `install.py` | Builds the `.exe` and creates the shortcuts |
| `run.bat` | Double-click to run from source |
| `%USERPROFILE%\.daily-tasks\` | `credentials.json` + `token.json` — your secrets, never commit them |
