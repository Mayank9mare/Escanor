"""
desktop/

Escanor's eyes and hands on this Mac (docs/desktop-agent/PLAN.md). Phase 1
is the eyes: observe.py looks at the screen (capture.py), reads the front
app's buttons and fields (ax.py, or ocr.py when an app exposes none),
numbers them on the screenshot (marks.py) and asks the screen model.
privacy.py decides when not to look at all.

Everything here needs Escanor.app's permissions (macos/app.py) and pyobjc;
imports of Apple frameworks stay inside functions so the rest of Escanor
(and the tests) run anywhere.
"""
