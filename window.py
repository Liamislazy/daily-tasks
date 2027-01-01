"""The app's own window: a normal Windows window (snap, resize, animations) without the title bar.

The page draws its own minimize / maximize / close buttons, so the UI reaches the top of the screen.
"""

from __future__ import annotations

import ctypes
import threading
import winreg
from ctypes import wintypes

import webview

from google_client import DATA_DIR

TITLE = "Daily Tasks"

GWLP_WNDPROC = -4
WM_SIZE, WM_CLOSE, WM_NCCALCSIZE, WM_NCLBUTTONDOWN, WM_SYSCOMMAND = 0x0005, 0x0010, 0x0083, 0x00A1, 0x0112
WM_START_DRAG, WM_FIX_SIZE = 0x8001, 0x8002  # our own messages (WM_APP range)
SIZE_RESTORED, SIZE_MINIMIZED = 0, 1
HTCAPTION = 2
SC_MINIMIZE, SC_MAXIMIZE, SC_RESTORE = 0xF020, 0xF030, 0xF120
SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 33, 92
SWP_FRAMECHANGED_ONLY = 0x0037  # no size, no move, no z-order, no activate, frame changed


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("min_pos", wintypes.POINT), ("max_pos", wintypes.POINT), ("normal", wintypes.RECT)]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32 = ctypes.WinDLL("user32")
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CallWindowProcW.restype = ctypes.c_ssize_t
user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.PostMessageW.argtypes = user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
for _f in (user32.IsZoomed, user32.IsIconic, user32.SetForegroundWindow, user32.GetDpiForWindow):
    _f.argtypes = [wintypes.HWND]


def find_window() -> int | None:
    """Handle of an open Daily Tasks window that belongs to another copy of the app."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(wintypes.HWND(hwnd), title, 64)
        user32.GetClassNameW(wintypes.HWND(hwnd), cls, 64)
        if title.value == TITLE and cls.value.startswith("WindowsForms") and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def focus_existing() -> bool:
    hwnd = find_window()
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE: back to how it was, maximized or not
    bring_to_front(hwnd)
    return True


def bring_to_front(hwnd: int) -> None:
    """Windows may refuse focus to a program started in the background, so also lift the window briefly."""
    for order in (-1, -2):  # HWND_TOPMOST, then back to HWND_NOTOPMOST
        user32.SetWindowPos(hwnd, order, 0, 0, 0, 0, 0x0043)  # keep size and position, show
    user32.SetForegroundWindow(hwnd)


class Controls:
    """Called by the page's window buttons (window.pywebview.api)."""

    def __init__(self):
        self._hwnd = None

    def _command(self, command: int) -> None:
        user32.PostMessageW(self._hwnd, WM_SYSCOMMAND, command, 0)

    def minimize(self) -> None:
        self._command(SC_MINIMIZE)

    def toggle_maximize(self) -> None:
        self._command(SC_RESTORE if user32.IsZoomed(self._hwnd) else SC_MAXIMIZE)

    def drag(self) -> None:
        user32.PostMessageW(self._hwnd, WM_START_DRAG, 0, 0)

    def close(self) -> None:
        # Slightly later, so this call can return to the page before the page is gone.
        threading.Timer(0.1, user32.PostMessageW, (self._hwnd, WM_CLOSE, 0, 0)).start()


def remove_title_bar(hwnd: int) -> WNDPROC:
    """Give the title bar's space to the page; keep the side and bottom resize borders."""
    original = None
    before_minimize = None  # (x, y, width, height)

    @WNDPROC
    def proc(h, msg, wparam, lparam):
        nonlocal before_minimize
        if msg == WM_START_DRAG:  # hand over to Windows' own move loop, which also does snapping
            user32.ReleaseCapture()
            user32.SendMessageW(h, WM_NCLBUTTONDOWN, HTCAPTION, 0)
            return 0
        if msg == WM_SIZE and wparam == SIZE_MINIMIZED:
            place = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
            user32.GetWindowPlacement(h, place)
            r = place.normal
            before_minimize = (r.left, r.top, r.right - r.left, r.bottom - r.top)
        elif msg == WM_SIZE and wparam == SIZE_RESTORED and before_minimize:
            user32.PostMessageW(h, WM_FIX_SIZE, 0, 0)
        elif msg == WM_FIX_SIZE:  # WinForms adds the removed title bar's height when un-minimizing
            if before_minimize and not user32.IsZoomed(h) and not user32.IsIconic(h):
                user32.SetWindowPos(h, None, *before_minimize, 0x0014)  # no z-order, no activate
                before_minimize = None
            return 0
        if msg == WM_NCCALCSIZE and wparam:
            rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT))
            top = rect[0].top
            result = user32.CallWindowProcW(original, h, msg, wparam, lparam)
            rect[0].top = top
            if user32.IsZoomed(h):  # a maximized window hangs over the screen edge by its frame
                dpi = user32.GetDpiForWindow(h)
                rect[0].top += (user32.GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                                + user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi))
            return result
        return user32.CallWindowProcW(original, h, msg, wparam, lparam)

    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_void_p
    original = user32.GetWindowLongPtrW(hwnd, GWLP_WNDPROC)
    user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(proc, ctypes.c_void_p))
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED_ONLY)
    return proc


def dark_mode() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def show(url: str) -> None:
    """Open the window, maximized, and return once it is closed. Call from the main thread."""
    controls = Controls()
    window = webview.create_window(TITLE, html="<title>Daily Tasks</title>", js_api=controls, maximized=True,
                                   width=1280, height=820, min_size=(720, 520), text_select=True,
                                   background_color="#171d23" if dark_mode() else "#f1f3f5")
    keep = []  # the window procedure must outlive the window

    def setup():
        window.events.shown.wait()
        window.events.loaded.wait()
        from System import Action

        form = window.native

        def attach(*_):  # on the window's own thread, with its own handle
            controls._hwnd = form.Handle.ToInt64()
            keep.append(remove_title_bar(controls._hwnd))

        def install():
            attach()
            form.HandleCreated += attach  # Windows Forms sometimes recreates a window

        form.Invoke(Action(install))
        window.load_url(url)
        user32.ShowWindow(wintypes.HWND(controls._hwnd), 3)  # SW_MAXIMIZE
        bring_to_front(controls._hwnd)

    webview.start(setup, private_mode=False, storage_path=str(DATA_DIR / "webview"))
