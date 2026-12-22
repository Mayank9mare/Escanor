"""
desktop/capture.py

A screenshot of the main display, at point resolution (one image pixel per
screen point, so Accessibility frames line up with the image), with
Escanor's own windows left out -- the overlay must never appear in what
the model sees.

ScreenCaptureKit does the capture. Excluding Escanor's *application* did
not hide its windows in the spike (the windows belong to the Python child,
not Escanor.app); excluding the windows themselves did, so every on-screen
window owned by one of Escanor's processes is excluded by id (spike 0.3).
If ScreenCaptureKit fails, `screencapture` is the fallback (then nothing
can be excluded, which is fine while there's no overlay).
"""
from __future__ import annotations
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass
class Shot:
    path: Path
    width: int          # points
    height: int
    excluded: int = 0   # Escanor windows left out
    method: str = "screencapturekit"


def own_pids() -> set[int]:
    """This process and its Escanor ancestors (server → menubar → Escanor.app)."""
    pids, pid = {os.getpid()}, os.getppid()
    for _ in range(4):
        if pid <= 1:
            break
        pids.add(pid)
        try:
            out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
            pid = int(out.stdout.strip() or 0)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            break
    return pids


def prune(folder: Path, keep_days: float) -> None:
    cutoff = time.time() - keep_days * 86400
    for old in folder.glob("*.*"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass


def _wait(start) -> tuple:
    """Run an async ScreenCaptureKit call and wait for its completion handler."""
    done, box = threading.Event(), {}

    def handler(*args):
        box["args"] = args
        done.set()
    start(handler)
    if not done.wait(10):
        raise RuntimeError("ScreenCaptureKit didn't answer within 10 s")
    return box["args"]


def capture(folder: Path, exclude_pids: set[int] | None = None, name: str | None = None) -> Shot:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name or f"screen-{datetime.now():%Y%m%d-%H%M%S-%f}.png")
    try:
        return _capture_sck(path, exclude_pids if exclude_pids is not None else own_pids())
    except Exception as e:  # noqa: BLE001 -- fall back to the command-line tool
        shot = _capture_cli(path)
        shot.method = f"screencapture (ScreenCaptureKit failed: {type(e).__name__})"
        return shot


def _capture_sck(path: Path, exclude_pids: set[int]) -> Shot:
    import Quartz
    import ScreenCaptureKit as SCK
    content, error = _wait(SCK.SCShareableContent.getShareableContentWithCompletionHandler_)
    if content is None:
        raise RuntimeError(f"no shareable content: {error}")
    main_id = Quartz.CGMainDisplayID()
    display = next((d for d in content.displays() if d.displayID() == main_id), content.displays()[0])
    mine = [w for w in content.windows()
            if w.owningApplication() is not None and w.owningApplication().processID() in exclude_pids]
    content_filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(display, mine)
    config = SCK.SCStreamConfiguration.alloc().init()
    config.setWidth_(display.width())
    config.setHeight_(display.height())
    config.setShowsCursor_(False)
    image, error = _wait(lambda h: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
        content_filter, config, h))
    if image is None:
        raise RuntimeError(f"capture failed: {error}")
    url = Quartz.CFURLCreateWithFileSystemPath(None, str(path), Quartz.kCFURLPOSIXPathStyle, False)
    destination = Quartz.CGImageDestinationCreateWithURL(url, "public.png", 1, None)
    Quartz.CGImageDestinationAddImage(destination, image, None)
    if not Quartz.CGImageDestinationFinalize(destination):
        raise RuntimeError("couldn't write the screenshot")
    return Shot(path, int(display.width()), int(display.height()), excluded=len(mine))


def _capture_cli(path: Path) -> Shot:
    result = subprocess.run(["screencapture", "-x", "-m", "-t", "png", str(path)], capture_output=True, text=True, timeout=20)
    if result.returncode != 0 or not path.exists() or path.stat().st_size == 0:
        raise RuntimeError("Couldn't capture the screen: Escanor.app needs Screen Recording "
                           "(run `escanor app permissions`).")
    from PIL import Image
    with Image.open(path) as image:
        pixels = image.size
    import Quartz
    bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    width, height = int(bounds.size.width), int(bounds.size.height)
    if pixels != (width, height):   # Retina: bring it to points so frames line up
        with Image.open(path) as image:
            image.resize((width, height)).save(path)
    return Shot(path, width, height, method="screencapture")
