"""
desktop/overlay.py

Escanor's marks on your screen (runs in the menubar process, which has the
Cocoa run loop: desktop-agent D2). One transparent, click-through window per
display, above everything (full-screen apps and every Space too):

  point    a glowing ring around an element and a short label beside it,
           with a small sun "cursor" that glides there from where it last was
  status   a pill at the top of the screen ("Escanor is working · ⌃⌥Esc to stop")
  clear    removes everything

Marks fade out after their ttl. Coordinates arrive as Accessibility frames:
screen points, top-left origin of the main display (Quartz global space),
and are converted per window here. The overlay never takes clicks or focus,
and the server leaves its windows out of every screenshot (capture.py), so
Escanor never sees his own marks.
"""
from __future__ import annotations
import math
import time
from dataclasses import dataclass, field

SUN = (1.0, 0.69, 0.0)          # #ffb000, the HUD's sunlight
FLARE = (1.0, 0.42, 0.07)       # #ff6a13


@dataclass
class Mark:
    kind: str                                   # "point" | "status"
    frame: tuple[float, float, float, float] = (0, 0, 0, 0)
    label: str = ""
    born: float = field(default_factory=time.monotonic)
    ttl: float = 10.0

    def alpha(self, now: float) -> float:
        age = now - self.born
        if age < 0.25:
            return age / 0.25
        left = self.ttl - age
        return max(0.0, min(1.0, left / 0.6))


def to_local(frame, screen_frame, main_height):
    """Quartz global (top-left origin) → a flipped view's local coordinates on one screen."""
    x, y, w, h = frame
    sx, sy, sw, sh = screen_frame
    top = main_height - sy - sh                 # the screen's top edge in Quartz y
    return (x - sx, y - top, w, h)


def glide(start, end, t):
    """Ease-out between two points, t in [0, 1]."""
    t = 1 - (1 - max(0.0, min(1.0, t))) ** 3
    return (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)


class Overlay:
    def __init__(self) -> None:
        import objc
        from AppKit import (NSBackingStoreBuffered, NSColor, NSScreen, NSScreenSaverWindowLevel, NSView, NSWindow,
                            NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
                            NSWindowCollectionBehaviorStationary, NSWindowCollectionBehaviorIgnoresCycle,
                            NSWindowStyleMaskBorderless)
        self.marks: list[Mark] = []
        self.cursor = None                       # (x, y) global, where the sun cursor is drawn
        self._cursor_from = None
        self._cursor_to = None
        self._cursor_started = 0.0
        self._timer = None
        overlay = self

        class OverlayView(NSView):
            def isFlipped(self):
                return True

            def drawRect_(self, rect):
                overlay._draw(self)

        self._view_class = OverlayView
        self.windows = []
        main_height = NSScreen.mainScreen().frame().size.height
        self._main_height = main_height
        for screen in NSScreen.screens():
            frame = screen.frame()
            window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
            window.setOpaque_(False)
            window.setBackgroundColor_(NSColor.clearColor())
            window.setIgnoresMouseEvents_(True)
            window.setHasShadow_(False)
            window.setLevel_(NSScreenSaverWindowLevel)
            window.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary
                                          | NSWindowCollectionBehaviorFullScreenAuxiliary
                                          | NSWindowCollectionBehaviorIgnoresCycle)
            view = OverlayView.alloc().initWithFrame_(((0, 0), (frame.size.width, frame.size.height)))
            view.screen_frame = (frame.origin.x, frame.origin.y, frame.size.width, frame.size.height)
            window.setContentView_(view)
            window.orderFrontRegardless()
            self.windows.append(window)

    # ---- commands (main thread) ----

    def window_numbers(self) -> list[int]:
        return [int(w.windowNumber()) for w in self.windows]

    def point(self, frame, label: str = "", ttl: float = 10.0) -> None:
        self.marks = [m for m in self.marks if m.kind != "point"]   # one thing at a time: no clutter
        self.marks.append(Mark("point", tuple(frame), label[:80], ttl=ttl))
        x, y, w, h = frame
        target = (x + w / 2, y + h / 2)
        self._cursor_from = self.cursor or (target[0] - 120, target[1] - 80)
        self._cursor_to = target
        self._cursor_started = time.monotonic()
        self._animate()

    def status(self, text: str, ttl: float = 3600.0) -> None:
        self.marks = [m for m in self.marks if m.kind != "status"]
        if text:
            self.marks.append(Mark("status", label=text[:120], ttl=ttl))
        self._animate()

    def clear(self) -> None:
        self.marks = []
        self.cursor = self._cursor_to = None
        self._redraw()

    # ---- animation ----

    def _animate(self) -> None:
        from Foundation import NSTimer
        if self._timer is None:
            self._timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(1 / 60, True, lambda t: self._tick())
        self._redraw()

    def _tick(self) -> None:
        now = time.monotonic()
        if self._cursor_to is not None:
            self.cursor = glide(self._cursor_from, self._cursor_to, (now - self._cursor_started) / 0.45)
        self.marks = [m for m in self.marks if m.alpha(now) > 0 or now - m.born < 0.25]
        self._redraw()
        if not self.marks and self._timer is not None:
            self._timer.invalidate()
            self._timer = None
            self.cursor = self._cursor_to = None
            self._redraw()

    def _redraw(self) -> None:
        for window in self.windows:
            window.contentView().setNeedsDisplay_(True)

    # ---- drawing ----

    def _draw(self, view) -> None:
        from AppKit import (NSBezierPath, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName,
                            NSShadow, NSString)
        now = time.monotonic()
        for mark in self.marks:
            alpha = mark.alpha(now)
            if mark.kind == "point":
                x, y, w, h = to_local(mark.frame, view.screen_frame, self._main_height)
                pulse = 4 + 2 * math.sin((now - mark.born) * 5)
                glow = NSShadow.alloc().init()
                glow.setShadowBlurRadius_(14)
                glow.setShadowColor_(NSColor.colorWithRed_green_blue_alpha_(*SUN, 0.9 * alpha))
                glow.set()
                ring = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    ((x - pulse, y - pulse), (w + 2 * pulse, h + 2 * pulse)), 8, 8)
                ring.setLineWidth_(3)
                NSColor.colorWithRed_green_blue_alpha_(*SUN, alpha).setStroke()
                ring.stroke()
                if mark.label:
                    self._bubble(view, mark.label, x, y + h + pulse + 8, alpha)
            elif mark.kind == "status":
                width = view.bounds().size.width
                self._bubble(view, "☀︎  " + mark.label, None, 36, alpha, centre=width / 2)
        if self.cursor is not None:
            cx, cy, _, _ = to_local((*self.cursor, 0, 0), view.screen_frame, self._main_height)
            glow = NSShadow.alloc().init()
            glow.setShadowBlurRadius_(18)
            glow.setShadowColor_(NSColor.colorWithRed_green_blue_alpha_(*FLARE, 0.9))
            glow.set()
            NSColor.colorWithRed_green_blue_alpha_(*SUN, 0.95).setFill()
            NSBezierPath.bezierPathWithOvalInRect_(((cx - 7, cy - 7), (14, 14))).fill()

    def _bubble(self, view, text, x, y, alpha, centre=None) -> None:
        from AppKit import (NSBezierPath, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName,
                            NSShadow, NSString)
        NSShadow.alloc().init().set()            # no glow on text
        attributes = {NSFontAttributeName: NSFont.boldSystemFontOfSize_(14),
                      NSForegroundColorAttributeName: NSColor.colorWithRed_green_blue_alpha_(1, 0.95, 0.84, alpha)}
        string = NSString.stringWithString_(text)
        size = string.sizeWithAttributes_(attributes)
        left = (centre - size.width / 2 - 12) if centre is not None else x
        box = ((left, y), (size.width + 24, size.height + 12))
        NSColor.colorWithRed_green_blue_alpha_(0.09, 0.03, 0.02, 0.88 * alpha).setFill()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, 10, 10).fill()
        NSColor.colorWithRed_green_blue_alpha_(*SUN, 0.8 * alpha).setStroke()
        border = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, 10, 10)
        border.setLineWidth_(1.5)
        border.stroke()
        string.drawAtPoint_withAttributes_((left + 12, y + 6), attributes)
