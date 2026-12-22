"""
desktop/act.py

Escanor's hands: clicks, typing, keys, scrolling, dragging, opening apps
and web addresses, posted as real input events (CGEvent) -- exactly what
your own mouse and keyboard send. Needs Escanor.app's Accessibility
permission (spike 0.6: typed text arrived exactly).

It also notices when *you* take over: before each action it checks
whether the pointer moved somewhere Escanor didn't put it, or a key was
pressed after his last one. Either one means "the user is using the Mac
now", and the task pauses (loop.py). No Input Monitoring permission is
needed for that: it compares positions and the system's "time since the
last key press", not your keystrokes.

Coordinates are screen points, top-left origin (Accessibility frames).
"""
from __future__ import annotations
import subprocess
import time
from dataclasses import dataclass
from urllib.parse import urlparse
from ..hotkeys import KEYS

MODIFIER_FLAGS = {"cmd": 1 << 20, "command": 1 << 20, "shift": 1 << 17, "option": 1 << 19, "alt": 1 << 19,
                  "opt": 1 << 19, "ctrl": 1 << 18, "control": 1 << 18, "fn": 1 << 23}
EXTRA_KEYS = {"delete": 51, "backspace": 51, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116,
              "pagedown": 121, "space": 49}


class TakenOver(Exception):
    """The user moved the mouse or typed: the Mac is theirs again."""


def parse_keys(combo: str) -> tuple[int, int]:
    """'cmd+shift+s' -> (key code, CGEvent flags). ValueError if unknown."""
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ValueError("no key given")
    *mods, key = parts
    flags = 0
    for mod in mods:
        if mod not in MODIFIER_FLAGS:
            raise ValueError(f"unknown modifier '{mod}' in '{combo}'")
        flags |= MODIFIER_FLAGS[mod]
    code = EXTRA_KEYS.get(key, KEYS.get(key))
    if code is None:
        raise ValueError(f"unknown key '{key}' in '{combo}'")
    return code, flags


def safe_url(url: str) -> str:
    """Only web addresses: no file://, javascript:, custom app schemes."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"only http(s) web addresses can be opened, not {url[:60]!r}")
    return url.strip()


@dataclass
class Executor:
    """Posts input events. `dry_run` records instead of acting (tests)."""
    dry_run: bool = False
    settle: float = 0.35          # seconds to let the screen react after an action
    log: list | None = None

    def __post_init__(self) -> None:
        self._mine: tuple[float, float] | None = None     # where Escanor last put the pointer
        self._last_key = 0.0                               # when Escanor last pressed a key (monotonic)
        self._started = time.monotonic()
        if self.log is None:
            self.log = []

    # ---- takeover ----

    def check_takeover(self) -> None:
        if self.dry_run:
            return
        import Quartz
        from AppKit import NSEvent, NSScreen
        if self._mine is not None:
            location = NSEvent.mouseLocation()
            height = NSScreen.mainScreen().frame().size.height
            here = (location.x, height - location.y)
            if abs(here[0] - self._mine[0]) > 6 or abs(here[1] - self._mine[1]) > 6:
                raise TakenOver("you moved the mouse")
        since_key = Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateHIDSystemState,
                                                                 Quartz.kCGEventKeyDown)
        ours = time.monotonic() - (self._last_key or self._started)
        if since_key + 0.15 < ours:
            raise TakenOver("you pressed a key")

    # ---- actions ----

    def _post(self, event) -> None:
        import Quartz
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def move(self, x: float, y: float) -> None:
        self.log.append(("move", round(x), round(y)))
        if self.dry_run:
            self._mine = (x, y)
            return
        import Quartz
        self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), Quartz.kCGMouseButtonLeft))
        self._mine = (x, y)

    def click(self, x: float, y: float, button: str = "left", count: int = 1) -> None:
        self.log.append(("click", round(x), round(y), button, count))
        if self.dry_run:
            self._mine = (x, y)
            return
        import Quartz
        down, up, which = {
            "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft),
            "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight),
        }[button]
        self.move(x, y)
        time.sleep(0.05)
        for n in range(1, count + 1):
            for kind in (down, up):
                event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), which)
                Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, n)
                self._post(event)
            time.sleep(0.03)
        time.sleep(self.settle)

    def type_text(self, text: str) -> None:
        self.log.append(("type", text))
        if self.dry_run:
            return
        import Quartz
        for start in range(0, len(text), 16):         # chunks: long strings in one event get truncated
            chunk = text[start:start + 16]
            for down in (True, False):
                event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventKeyboardSetUnicodeString(event, len(chunk), chunk)
                self._post(event)
            time.sleep(0.012)
        self._last_key = time.monotonic()
        time.sleep(self.settle)

    def key(self, combo: str) -> None:
        code, flags = parse_keys(combo)
        self.log.append(("key", combo))
        if self.dry_run:
            return
        import Quartz
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
            Quartz.CGEventSetFlags(event, flags)
            self._post(event)
        self._last_key = time.monotonic()
        time.sleep(self.settle)

    def scroll(self, x: float, y: float, direction: str = "down", amount: int = 5) -> None:
        self.log.append(("scroll", round(x), round(y), direction, amount))
        if self.dry_run:
            return
        import Quartz
        self.move(x, y)
        dy = {"down": -1, "up": 1}.get(direction, 0) * amount
        dx = {"right": -1, "left": 1}.get(direction, 0) * amount
        self._post(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy, dx))
        time.sleep(self.settle)

    def drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        self.log.append(("drag", *map(round, start), *map(round, end)))
        if self.dry_run:
            self._mine = end
            return
        import Quartz
        self.move(*start)
        self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, start, Quartz.kCGMouseButtonLeft))
        for i in range(1, 11):
            point = (start[0] + (end[0] - start[0]) * i / 10, start[1] + (end[1] - start[1]) * i / 10)
            self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDragged, point, Quartz.kCGMouseButtonLeft))
            time.sleep(0.02)
        self._post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseUp, end, Quartz.kCGMouseButtonLeft))
        self._mine = end
        time.sleep(self.settle)

    def open_app(self, name: str) -> None:
        self.log.append(("open_app", name))
        if self.dry_run:
            return
        result = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            raise RuntimeError(f"couldn't open {name!r}: {result.stderr.strip()[:120]}")
        if not self._wait_front(name, 2.0):      # running already, but another app kept the front: ask again
            subprocess.run(["osascript", "-e", f'tell application "{name}" to activate'], capture_output=True, timeout=10)
            if not self._wait_front(name, 2.0):
                raise RuntimeError(f"{name} opened but didn't come to the front")
        time.sleep(0.5)

    @staticmethod
    def _wait_front(name: str, seconds: float) -> bool:
        from .frontmost import frontmost
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if frontmost().name.lower() == name.lower():
                return True
            time.sleep(0.1)
        return False

    def open_url(self, url: str) -> None:
        url = safe_url(url)
        self.log.append(("open_url", url))
        if self.dry_run:
            return
        subprocess.run(["open", url], capture_output=True, timeout=15)
        time.sleep(1.5)

    def baseline(self) -> None:
        """Right after a look: from here on, any pointer move or key press that isn't
        Escanor's is the user's (D-B7: without this, a click on another app before
        his first move went unnoticed)."""
        if self.dry_run:
            return
        from AppKit import NSEvent, NSScreen
        location = NSEvent.mouseLocation()
        self._mine = (location.x, NSScreen.mainScreen().frame().size.height - location.y)
        self._last_key = time.monotonic()

    def forget_pointer(self) -> None:
        """After a pause, the pointer is wherever the user left it."""
        self._mine = None
        self._started = time.monotonic()
