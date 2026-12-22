"""
desktop/frontmost.py

Which app is in front, *now*. NSWorkspace.frontmostApplication only
refreshes in a process that runs a Cocoa event loop; Escanor's server
doesn't, so it kept answering with whatever was in front when the server
started (D-B6: looks read the wrong app, "didn't come to the front" fired
for apps that had). The Accessibility system's focused application is
live, so that's asked first.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class FrontApp:
    pid: int
    name: str
    bundle: str


def frontmost() -> FrontApp:
    from AppKit import NSRunningApplication, NSWorkspace
    from ApplicationServices import AXUIElementCopyAttributeValue, AXUIElementCreateSystemWide, AXUIElementGetPid
    error, app = AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), "AXFocusedApplication", None)
    if error == 0 and app is not None:
        error, pid = AXUIElementGetPid(app, None)
        if error == 0:
            running = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if running is not None:
                return FrontApp(int(pid), str(running.localizedName() or ""), str(running.bundleIdentifier() or ""))
    front = NSWorkspace.sharedWorkspace().frontmostApplication()      # fallback (may be stale)
    return FrontApp(int(front.processIdentifier()), str(front.localizedName() or ""), str(front.bundleIdentifier() or ""))
