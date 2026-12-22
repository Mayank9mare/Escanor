"""
desktop/observe.py

One look at the screen, step by step, each step a span in the turn's
trace (escanor trace / the Traces page):

  privacy     may we look at all? (privacy.py)    -> a pause ends here
  capture     screenshot, Escanor's windows left out (capture.py)
  ax          the front app's controls (ax.py)
  ocr         only if the app exposed fewer than `min_elements` (ocr.py)
  marks       numbers drawn on the screenshot (marks.py); the image path is
              kept in the span, so the Traces page can show what was seen

The result, an Observation, is kept (the latest few) so later steps --
pointing and acting in phases 2 and 3 -- can refer to "element 12 of the
last look" without looking again.
"""
from __future__ import annotations
import itertools
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from .. import telemetry
from .ax import AppView, Element
from .capture import Shot
from .privacy import ScreenState, pause_reason


class Paused(Exception):
    """Escanor may not look right now; the message says why."""


@dataclass
class Observation:
    id: str
    app: str
    bundle: str
    window: str
    shot: Shot
    elements: list[Element]
    marked: Path
    used_ocr: bool = False
    taken: float = field(default_factory=time.time)

    def element(self, element_id: int) -> Element | None:
        return next((e for e in self.elements if e.id == element_id), None)

    def listing(self) -> str:
        return "\n".join(e.describe() for e in self.elements)


class Observer:
    def __init__(self, folder: Path, read_state: Callable[[], ScreenState], capture: Callable[..., Shot],
                 read_front: Callable[..., AppView], read_text: Callable[..., list[Element]] | None,
                 draw: Callable[..., Path], private_apps: list[str] | None = None, max_elements: int = 150,
                 min_elements: int = 5, keep_days: float = 7, prune: Callable[[Path, float], None] | None = None):
        self.folder = folder
        self._read_state, self._capture, self._read_front = read_state, capture, read_front
        self._read_text, self._draw = read_text, draw
        self.private_apps = private_apps or []
        self.max_elements, self.min_elements = max_elements, min_elements
        self.keep_days, self._prune = keep_days, prune
        self._ids = itertools.count(1)
        self.recent: OrderedDict[str, Observation] = OrderedDict()

    def observe(self) -> Observation:
        trace = telemetry.current_trace.get()
        with telemetry.span(trace, "screen", "privacy check") as detail:
            state = self._read_state()
            reason = pause_reason(state, self.private_apps)
            detail["front"] = state.front_name
            if reason:
                detail["status"], detail["reason"] = "paused", reason
        if reason:
            raise Paused(reason)
        number = next(self._ids)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        with telemetry.span(trace, "screen", "capture") as detail:
            shot = self._capture(self.folder, name=f"{stamp}-{number}-raw.png")
            detail.update({"size": f"{shot.width}x{shot.height}", "excluded_windows": shot.excluded, "method": shot.method})
        with telemetry.span(trace, "screen", "accessibility") as detail:
            view = self._read_front(shot.width, shot.height, limit=self.max_elements)
            detail.update({"app": view.app, "elements": len(view.elements), "nodes": view.nodes_read})
        elements, used_ocr = list(view.elements), False
        if len(elements) < self.min_elements and self._read_text is not None:
            with telemetry.span(trace, "screen", "text recognition") as detail:
                elements += self._read_text(shot.path, shot.width, shot.height, start_id=len(elements),
                                            limit=max(0, self.max_elements - len(elements)))
                used_ocr = True
                detail["elements"] = len(elements)
        with telemetry.span(trace, "screen", "marks") as detail:
            marked = self._draw(shot.path, elements, self.folder / f"{stamp}-{number}.jpg")
            detail["image"] = str(marked)
        shot.path.unlink(missing_ok=True)       # the raw full-size capture isn't kept; the marked copy is
        if self._prune is not None:
            self._prune(self.folder, self.keep_days)
        observation = Observation(id=f"look-{number}", app=view.app, bundle=view.bundle, window=view.window,
                                  shot=shot, elements=elements, marked=marked, used_ocr=used_ocr)
        self.recent[observation.id] = observation
        while len(self.recent) > 5:
            self.recent.popitem(last=False)
        return observation

    @property
    def latest(self) -> Observation | None:
        return next(reversed(self.recent.values()), None) if self.recent else None


def mac_observer(settings: dict, folder: Path, sensors=None) -> Observer:
    """The real thing, wired to this Mac. `sensors` (server/sensors.py) adds the
    menubar's pid, so the overlay is left out of screenshots even when this
    server wasn't started by that menubar."""
    from . import ax, capture, marks, ocr, privacy
    desktop = settings["desktop"]

    def capture_screen(folder: Path, name: str | None = None):
        return capture.capture(folder, exclude_pids=capture.own_pids() | (sensors.pids if sensors else set()), name=name)
    return Observer(folder, privacy.read_state, capture_screen, ax.read_front, ocr.read_text, marks.draw,
                    private_apps=list(desktop.get("private_apps", [])), max_elements=int(desktop.get("max_elements", 150)),
                    keep_days=float(desktop.get("keep_screens_days", 7)), prune=capture.prune)
