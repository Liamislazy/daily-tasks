"""Build Daily Tasks into a real Windows app and add it to the Desktop, Start Menu and login.

    .venv\\Scripts\\python install.py              build + install shortcuts + open at login
    .venv\\Scripts\\python install.py --no-login   same, but don't pop up at login
    .venv\\Scripts\\python install.py --uninstall  remove the shortcuts and the login entry

Needs the build tools once:  .venv\\Scripts\\pip install pyinstaller pillow

The built app goes to Documents\\Project\\DailyTasks on the system drive, so it still starts at login
when the drive holding the source code isn't plugged in. Build scratch files go to %TEMP%.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
INSTALL_DIR = Path(os.environ["USERPROFILE"]) / "Documents" / "Project"
EXE = INSTALL_DIR / "DailyTasks" / "DailyTasks.exe"
WORK_DIR = Path(tempfile.gettempdir()) / "DailyTasks-build"
ICON = APP_DIR / "icon.ico"
FAVICON = APP_DIR / "web" / "icon.png"

PROGRAMS = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
SHORTCUTS = {
    "desktop": Path(os.environ["USERPROFILE"]) / "Desktop" / "Daily Tasks.lnk",
    "start_menu": PROGRAMS / "Daily Tasks.lnk",
}
LOGIN_SHORTCUT = PROGRAMS / "Startup" / "Daily Tasks (Today).lnk"
OLD_LOGIN_LAUNCHER = PROGRAMS / "Startup" / "DailyTasksBriefing.vbs"  # from the earlier Tk version


def make_icon() -> None:
    """Draw the app icon: a white check mark on a rounded blue square."""
    from PIL import Image, ImageDraw

    size, scale = 256, 4  # draw big and downsample for smooth edges
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8 * scale, 8 * scale, big - 8 * scale, big - 8 * scale],
                        radius=56 * scale, fill=(35, 131, 226, 255))
    d.line([(70 * scale, 132 * scale), (112 * scale, 174 * scale), (190 * scale, 86 * scale)],
           fill="white", width=26 * scale, joint="curve")
    for x, y in [(70, 132), (190, 86)]:  # round line caps
        r = 13 * scale
        d.ellipse([x * scale - r, y * scale - r, x * scale + r, y * scale + r], fill="white")
    img = img.resize((size, size), Image.LANCZOS)
    img.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.resize((128, 128), Image.LANCZOS).save(FAVICON)


def build() -> None:
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        sys.executable, "-m", "PyInstaller", str(APP_DIR / "app.py"),
        "--name", "DailyTasks", "--noconsole", "--onedir", "--noconfirm", "--clean",
        "--distpath", str(INSTALL_DIR), "--workpath", str(WORK_DIR), "--specpath", str(WORK_DIR),
        "--icon", str(ICON),
        "--add-data", f"{APP_DIR / 'web'}{os.pathsep}web",
        "--collect-data", "googleapiclient",  # bundled API discovery documents
    ], cwd=APP_DIR, check=True)
    shutil.rmtree(WORK_DIR, ignore_errors=True)


def shortcut(path: Path, args: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "LNK": str(path), "TARGET": str(EXE), "ARGS": args,
           "WORKDIR": str(EXE.parent), "ICON": f"{EXE},0"}
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); "
          "$s.TargetPath = $env:TARGET; $s.Arguments = $env:ARGS; $s.WorkingDirectory = $env:WORKDIR; "
          "$s.IconLocation = $env:ICON; $s.Description = 'Google Tasks + Calendar, Notion style'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True)


def uninstall() -> None:
    for p in [*SHORTCUTS.values(), LOGIN_SHORTCUT, OLD_LOGIN_LAUNCHER]:
        if p.exists():
            p.unlink()
            print(f"removed {p}")


def main() -> None:
    if "--uninstall" in sys.argv:
        return uninstall()
    if not shutil.which("pyinstaller", path=str(Path(sys.executable).parent)):
        sys.exit("Install the build tools first:  .venv\\Scripts\\pip install pyinstaller pillow")

    make_icon()
    build()
    for p in SHORTCUTS.values():
        shortcut(p)
        print(f"shortcut: {p}")
    OLD_LOGIN_LAUNCHER.unlink(missing_ok=True)
    if "--no-login" in sys.argv:
        LOGIN_SHORTCUT.unlink(missing_ok=True)
    else:
        shortcut(LOGIN_SHORTCUT, "--startup")
        print(f"opens at login: {LOGIN_SHORTCUT}")
    print(f"\nDone. App: {EXE}")


if __name__ == "__main__":
    main()
