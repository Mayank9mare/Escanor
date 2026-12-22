"""
macos/app.py

`escanor app install|run|status`: Escanor.app in ~/Applications.

Why an app: macOS grants Screen Recording, Accessibility, Camera and
Microphone to whichever *app* is responsible for a process, and shows the
camera/microphone prompt only for an app bundle whose Info.plist says why.
Run from a terminal, Escanor would borrow the terminal's (or the Claude
app's) permissions -- and every other program run there would share them.
Escanor.app is a tiny native launcher (launcher.c) that starts Escanor as its
child, so the permissions are "Escanor"'s alone.

The app is built once and rebuilt only when launcher.c or Info.plist change:
it is ad-hoc signed, and a new signature makes macOS forget what you
granted. What it runs lives outside the bundle, in ~/.escanor/app-launch
(one argument per line), so changing that never touches the signature.
"""
from __future__ import annotations
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from .. import config

SOURCE = Path(__file__).parent
BUNDLE_ID = "com.escanor.app"


def app_path() -> Path:
    """~/Applications/Escanor.app (ESCANOR_APP to override: tests point it elsewhere)."""
    import os
    return Path(os.environ.get("ESCANOR_APP", str(Path.home() / "Applications" / "Escanor.app")))


def launch_file() -> Path:
    return config.data_dir() / "app-launch"


def _fingerprint() -> str:
    digest = hashlib.sha256()
    for name in ("launcher.c", "Info.plist"):
        digest.update((SOURCE / name).read_bytes())
    return digest.hexdigest()[:16]


def set_command(args: list[str]) -> None:
    """What Escanor.app runs next time it starts."""
    path = launch_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(args) + "\n")


def default_command() -> list[str]:
    return [sys.executable, "-m", "escanor", "menubar"]


def install(run=subprocess.run) -> str:
    """Build (only if needed), sign, and point the app at the menubar."""
    app = app_path()
    stamp = app / "Contents" / "Resources" / "build-fingerprint"
    if app.exists() and stamp.exists() and stamp.read_text().strip() == _fingerprint():
        set_command(default_command())
        return f"{app} is up to date (permissions you granted are kept)."
    if shutil.which("clang") is None:
        raise RuntimeError("Needs Xcode's command-line tools: run `xcode-select --install`, then try again.")
    macos_dir = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    if app.exists():
        shutil.rmtree(app)
    macos_dir.mkdir(parents=True)
    resources.mkdir(parents=True)
    shutil.copy(SOURCE / "Info.plist", app / "Contents" / "Info.plist")
    icon = Path(__file__).parents[1] / "server" / "static" / "icon-512.png"
    if icon.exists():
        shutil.copy(icon, resources / "icon.png")
    run(["clang", "-O2", "-Wall", "-mmacosx-version-min=14.0", "-o", str(macos_dir / "escanor-app"),
         str(SOURCE / "launcher.c")], check=True)
    stamp.write_text(_fingerprint() + "\n")
    run(["codesign", "--force", "--sign", "-", "--identifier", BUNDLE_ID, str(app)], check=True)
    set_command(default_command())
    return (f"Built {app}. Start it with `open -a Escanor` (or `escanor app run`); macOS will ask once each for "
            "Screen Recording, Accessibility and Camera, as 'Escanor'.")


def run_in_app(args: list[str], wait: bool = True) -> int:
    """Run an Escanor command inside Escanor.app (so it has the app's permissions),
    then point the app back at the menubar."""
    if not app_path().exists():
        raise RuntimeError("Escanor.app isn't installed: run `escanor app install`.")
    set_command([sys.executable, "-m", "escanor", *args])
    try:
        return subprocess.run(["open", "-n", *(["-W"] if wait else []), str(app_path())]).returncode
    finally:
        if wait:
            set_command(default_command())
