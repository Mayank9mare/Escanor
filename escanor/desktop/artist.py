"""
desktop/artist.py

Pictures for draw_on_screen. The chat model sketching coordinates mid-conversation drew a 2-shape apple; asked
on its own, with an illustrator's brief, a model writes a polished SVG that macOS renders natively (NSImage) --
measured: Gemini's apple and cat were shaded, detailed icons; gpt-oss's were simpler but fine (desktop-agent D17).

draw(description) -> (svg, spec). Tries [vision] draw_model, then the fallbacks given (the chat model) when one
is busy or fails. The SVG is cleaned (tools.clean_svg) before it reaches the screen.
"""
from __future__ import annotations
import time
from typing import Callable
from .. import telemetry
from ..models.base import Model

BRIEF = """You are an illustrator. Reply with ONE complete SVG and nothing else:
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">...</svg>
Style: a polished, instantly recognisable flat illustration, like a modern icon set: smooth Bezier curves (C/Q) for
organic shapes, 2-3 shades per colour (a darker shade on one side for depth, a soft highlight), linearGradient where
it helps, rounded line caps, the subject filling about 80% of the box and centred. 15-50 elements. Bright, saturated
colours that read on a dark screen. TRANSPARENT background: no background rectangle, tile or frame. No text unless
the request asks for words; no images, no external links, no scripts."""


class Artist:
    def __init__(self, models: list[Callable[[], tuple[Model, str]]]):
        self.models = models                    # tried in order; each builds lazily (a missing key is skipped)

    def draw(self, description: str) -> tuple[str, str]:
        from .tools import clean_svg
        trace = telemetry.current_trace.get()
        problems = []
        for build in self.models:
            try:
                model, spec = build()
            except (ValueError, RuntimeError) as e:
                problems.append(str(e)[:80])
                continue
            started = time.time()
            with telemetry.span(trace, "draw", "artist") as detail:
                detail.update({"model": spec, "picture": description[:120]})
                try:
                    response = model.chat([{"role": "system", "content": BRIEF},
                                           {"role": "user", "content": f"Draw {description}."}])
                    svg, problem = clean_svg(response.text or "")
                except Exception as e:  # noqa: BLE001 -- busy (503), rate limit, timeout: try the next
                    svg, problem = "", f"{type(e).__name__}: {str(e)[:120]}"
                detail.update({"chars": len(svg), "seconds": round(time.time() - started, 1)})
                if svg:
                    return svg, spec
                detail["status"] = problem
                problems.append(f"{spec}: {problem}")
        raise RuntimeError("couldn't draw it: " + "; ".join(problems))
