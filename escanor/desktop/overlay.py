"""
desktop/overlay.py

Escanor's marks on your screen (runs in the menubar process, which has the
Cocoa run loop: desktop-agent D2). One transparent, click-through window per
display, above everything (full-screen apps and every Space too):

  point    a glowing ring around an element and a short label beside it,
           with a small sun "cursor" that glides there from where it last was
  status   a pill at the top of the screen ("Escanor is working · ⌃⌥Esc to stop")
  draw     drawings and writing you asked for: paths, ovals, arrows and text,
           stroked on one after another (draw_on_screen; see shapes())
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
COLORS = {"sun": SUN, "orange": FLARE, "red": (0.95, 0.2, 0.2), "white": (1, 1, 1), "black": (0.05, 0.05, 0.05),
          "blue": (0.25, 0.6, 1.0), "green": (0.2, 0.85, 0.4), "yellow": (1.0, 0.9, 0.2), "pink": (1.0, 0.45, 0.75),
          "purple": (0.65, 0.45, 1.0)}
TEXT_SIZES = {"small": 18, "medium": 28, "large": 44, "huge": 72}
STAGGER, STROKE = 0.25, 0.6     # seconds between items, seconds to draw one


def to_global(point, space: str, main_size, canvas=None) -> tuple[float, float]:
    """A drawing point -> Quartz global. "percent": 0-100 of the main screen (x right, y down). "canvas": 0-100
    inside a SQUARE area (centre at percent of the screen, side = size percent of the screen height), so a picture
    keeps its proportions on a wide screen (a circle stays round)."""
    x, y = float(point[0]), float(point[1])
    if space == "percent":
        return (x / 100 * main_size[0], y / 100 * main_size[1])
    if space == "canvas":
        cx, cy, size = canvas or (50, 50, 50)
        side = min(size / 100 * main_size[1], main_size[0], main_size[1])
        left, top = cx / 100 * main_size[0] - side / 2, cy / 100 * main_size[1] - side / 2
        left = max(0.0, min(left, main_size[0] - side))       # "top right corner" mustn't hang off the screen
        top = max(0.0, min(top, main_size[1] - side))
        return (left + x / 100 * side, top + y / 100 * side)
    return (x, y)


def smooth(points: list, steps: int = 10) -> list:
    """A Catmull-Rom curve through the points: a mouth of 5 points becomes a smile, not a zig-zag."""
    if len(points) < 3:
        return list(points)
    padded = [points[0], *points, points[-1]]
    out = []
    for i in range(1, len(padded) - 2):
        p0, p1, p2, p3 = padded[i - 1], padded[i], padded[i + 1], padded[i + 2]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                                    + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3) for k in (0, 1)))
    out.append(tuple(points[-1]))
    return out


def oval_points(frame, n: int = 48) -> list[tuple[float, float]]:
    x, y, w, h = frame
    return [(x + w / 2 + w / 2 * math.cos(2 * math.pi * i / n - math.pi / 2),
             y + h / 2 + h / 2 * math.sin(2 * math.pi * i / n - math.pi / 2)) for i in range(n + 1)]


def shapes(items: list[dict], main_size) -> list[dict]:
    """Drawing items (from draw_on_screen) -> polylines and texts in Quartz global points."""
    out = []
    for item in items:
        space = item.get("space", "percent")
        canvas = item.get("canvas")
        color = COLORS.get(str(item.get("color", "sun")).lower(), SUN)
        width = max(1.0, min(float(item.get("width", 4)), 20.0))
        kind = item.get("kind")
        if kind == "svg":
            (x0, y0), (x1, y1) = to_global((0, 0), "canvas", main_size, canvas), to_global((100, 100), "canvas", main_size, canvas)
            out.append({"kind": "svg", "svg": str(item.get("svg", "")), "frame": (x0, y0, x1 - x0, y1 - y0)})
            continue
        if kind == "text":
            out.append({"kind": "text", "at": to_global(item["at"], space, main_size, canvas), "text": str(item["text"])[:200],
                        "size": TEXT_SIZES.get(item.get("size", "medium"), 28), "color": color})
            continue
        if kind == "oval":
            x, y, w, h = item["frame"]
            if space != "global":
                (x0, y0), (x1, y1) = to_global((x, y), space, main_size, canvas), to_global((x + w, y + h), space, main_size, canvas)
                x, y, w, h = x0, y0, x1 - x0, y1 - y0
            points = oval_points((x, y, w, h))
        elif kind in ("path", "arrow"):
            points = [to_global(p, space, main_size, canvas) for p in item["points"]]
            if item.get("closed") and len(points) > 2:
                points.append(points[0])
            if item.get("smooth") and kind == "path":
                points = smooth(points)
        else:
            continue
        if len(points) >= 2:
            out.append({"kind": kind if kind == "arrow" else "path", "points": points, "color": color, "width": width,
                        "fill": (item.get("fill") or False) if (kind == "oval" or item.get("closed")) else False})
    return out


def revealed(index: int, age: float) -> float:
    """How much of item `index` is drawn `age` seconds after the drawing appeared (0..1)."""
    return max(0.0, min(1.0, (age - index * STAGGER) / STROKE))


@dataclass
class Mark:
    kind: str                                   # "point" | "status" | "drawing"
    frame: tuple[float, float, float, float] = (0, 0, 0, 0)
    label: str = ""
    items: list = field(default_factory=list)   # drawing: shapes() output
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
                # A Python error while drawing becomes an Objective-C exception that kills the whole menubar
                # (an SVG picture did, D-B23): log it and drop the drawings instead.
                try:
                    overlay._draw(self)
                except Exception:  # noqa: BLE001
                    import traceback
                    traceback.print_exc()
                    overlay.marks = [m for m in overlay.marks if m.kind != "drawing"]

        self._view_class = OverlayView
        self.windows = []
        main_height = NSScreen.mainScreen().frame().size.height
        self._main_height = main_height
        self._main_size = (NSScreen.mainScreen().frame().size.width, main_height)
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

    def draw(self, items: list[dict], ttl: float = 30.0, keep: bool = False) -> None:
        """Your drawing or writing; replaces the last one unless keep (add to it)."""
        if not keep:
            self.marks = [m for m in self.marks if m.kind != "drawing"]
        drawn = shapes(items, self._main_size)
        if drawn:
            self.marks.append(Mark("drawing", items=drawn, ttl=max(2.0, min(ttl, 600.0))))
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
            elif mark.kind == "drawing":
                self._drawing(view, mark, now - mark.born, alpha)
        if self.cursor is not None:
            cx, cy, _, _ = to_local((*self.cursor, 0, 0), view.screen_frame, self._main_height)
            glow = NSShadow.alloc().init()
            glow.setShadowBlurRadius_(18)
            glow.setShadowColor_(NSColor.colorWithRed_green_blue_alpha_(*FLARE, 0.9))
            glow.set()
            NSColor.colorWithRed_green_blue_alpha_(*SUN, 0.95).setFill()
            NSBezierPath.bezierPathWithOvalInRect_(((cx - 7, cy - 7), (14, 14))).fill()

    def _drawing(self, view, mark: Mark, age: float, alpha: float) -> None:
        from AppKit import (NSBezierPath, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName,
                            NSShadow, NSString, NSStrokeColorAttributeName, NSStrokeWidthAttributeName)
        local = lambda p: to_local((p[0], p[1], 0, 0), view.screen_frame, self._main_height)[:2]  # noqa: E731
        for index, item in enumerate(mark.items):
            shown = revealed(index, age)
            if shown <= 0:
                continue
            if item["kind"] == "svg":
                image = item.get("image")
                if image is None:
                    from AppKit import NSData, NSImage
                    data = item["svg"].encode()
                    image = item["image"] = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data))) or False
                if image:
                    x, y = local(item["frame"][:2])
                    NSShadow.alloc().init().set()
                    image.drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                        ((x, y), item["frame"][2:]), ((0, 0), (0, 0)), 2, alpha * shown, True, None)   # 2 = sourceOver
                continue
            color = NSColor.colorWithRed_green_blue_alpha_(*item["color"], alpha)
            glow = NSShadow.alloc().init()
            glow.setShadowBlurRadius_(8)
            r, g, b = item["color"]
            dark = 0.3 * r + 0.59 * g + 0.11 * b < 0.35       # black eyes vanished on a dark screen: light halo
            glow.setShadowColor_(NSColor.colorWithRed_green_blue_alpha_(*((1, 1, 1) if dark else (0, 0, 0)),
                                                                          (0.85 if dark else 0.55) * alpha))
            glow.set()
            if item["kind"] == "text":
                attributes = {NSFontAttributeName: NSFont.boldSystemFontOfSize_(item["size"]),
                              NSForegroundColorAttributeName: NSColor.colorWithRed_green_blue_alpha_(*item["color"], alpha * shown),
                              NSStrokeColorAttributeName: NSColor.colorWithRed_green_blue_alpha_(0, 0, 0, 0.7 * alpha * shown),
                              NSStrokeWidthAttributeName: -2.0}
                text = NSString.stringWithString_(item["text"])
                size = text.sizeWithAttributes_(attributes)
                text.drawAtPoint_withAttributes_((x - size.width / 2, y - size.height / 2), attributes)
                continue
            points = [local(p) for p in item["points"]]
            count = max(2, int(round(len(points) * shown)))
            path = NSBezierPath.bezierPath()
            path.setLineWidth_(item["width"])
            path.setLineCapStyle_(1)            # round
            path.setLineJoinStyle_(1)
            path.moveToPoint_(points[0])
            for point in points[1:count]:
                path.lineToPoint_(point)
            color.setStroke()
            if item.get("fill") and shown >= 1:
                NSColor.colorWithRed_green_blue_alpha_(*item["color"], (1.0 if item["fill"] == "solid" else 0.25) * alpha).setFill()
                path.fill()
            path.stroke()
            if item["kind"] == "arrow" and shown >= 1:
                (x1, y1), (x2, y2) = points[-2], points[-1]
                angle, head = math.atan2(y2 - y1, x2 - x1), 10 + item["width"] * 2.5
                tip = NSBezierPath.bezierPath()
                tip.setLineWidth_(item["width"])
                tip.setLineCapStyle_(1)
                tip.moveToPoint_((x2 - head * math.cos(angle - 0.45), y2 - head * math.sin(angle - 0.45)))
                tip.lineToPoint_((x2, y2))
                tip.lineToPoint_((x2 - head * math.cos(angle + 0.45), y2 - head * math.sin(angle + 0.45)))
                tip.stroke()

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
