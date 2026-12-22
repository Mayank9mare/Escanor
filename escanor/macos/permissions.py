"""
macos/permissions.py

The macOS permissions Escanor's eyes and hands need, checked and requested.
They belong to whichever app runs the code, so `escanor app permissions`
runs the request inside Escanor.app (macos/app.py).

  screen         Screen Recording: see the screen
  accessibility  Accessibility: read buttons and fields, click and type
  camera         Camera: look at you, presence, gestures, live video
  microphone     Microphone: hear you
"""
from __future__ import annotations
import json
import time
from pathlib import Path

LABELS = {0: "not asked yet", 1: "restricted", 2: "denied", 3: "granted"}


def status() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        from ApplicationServices import AXIsProcessTrusted
        out["accessibility"] = "granted" if AXIsProcessTrusted() else "not granted"
    except ImportError:
        out["accessibility"] = "unknown (pyobjc missing)"
    try:
        import Quartz
        out["screen"] = "granted" if Quartz.CGPreflightScreenCaptureAccess() else "not granted"
    except ImportError:
        out["screen"] = "unknown (pyobjc missing)"
    try:
        import AVFoundation as av
        out["camera"] = LABELS[int(av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeVideo))]
        out["microphone"] = LABELS[int(av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeAudio))]
    except ImportError:
        out["camera"] = out["microphone"] = "unknown (pyobjc missing)"
    return out


def request(wait_seconds: float = 120.0) -> dict[str, str]:
    """Show macOS's prompts for whatever isn't granted yet, then report."""
    import AVFoundation as av
    import Quartz
    from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
    from Foundation import NSDate, NSRunLoop

    current = status()
    if current["accessibility"] != "granted":
        AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
    if current["screen"] != "granted":
        Quartz.CGRequestScreenCaptureAccess()
    answered = {"camera": current["camera"] != "not asked yet", "microphone": current["microphone"] != "not asked yet"}
    for kind, media in (("camera", av.AVMediaTypeVideo), ("microphone", av.AVMediaTypeAudio)):
        if not answered[kind]:
            av.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
                media, lambda granted, kind=kind: answered.__setitem__(kind, True))
    deadline = time.monotonic() + wait_seconds
    while not all(answered.values()) and time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.2))
    return status()


def report_path() -> Path:
    from .. import config
    return config.data_dir() / "logs" / "permissions.json"


def request_and_report() -> int:
    result = request()
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n")
    return 0


def app_status() -> dict[str, str]:
    """The permissions as Escanor.app has them (they differ from a terminal's):
    asks the app to report, without prompting. Empty if the app isn't installed."""
    from . import app
    if not app.app_path().exists():
        return {}
    report_path().unlink(missing_ok=True)
    app.run_in_app(["app", "_status"])
    try:
        return json.loads(report_path().read_text())
    except (OSError, ValueError):
        return {}
