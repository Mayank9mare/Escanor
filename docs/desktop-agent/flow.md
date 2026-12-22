# Desktop agent: flow

Where it starts, what calls what, how it ends. Built: Phase 1 (seeing). Planned: the rest ([PLAN.md](PLAN.md)).
Last synced: Phase 5, 2026-12-22.

## Entrypoints

| # | Trigger | Path | Status |
|---|---|---|---|
| A1 | "what's on my screen?" / "where's the X?" | agent → `observe_screen` ([desktop/tools.py](../../escanor/desktop/tools.py)) → [Observer.observe](../../escanor/desktop/observe.py) → screen model ([vision.py](../../escanor/vision.py)) | **built** |
| A1b | `escanor screen "question"` | relaunches inside Escanor.app (`--here`) → same tool, traced as source `screen-cli` | **built** |
| A2 | "show me how to …" | observe_screen → `point_at` ([desktop/tools.py](../../escanor/desktop/tools.py)) → SensorHub ([server/sensors.py](../../escanor/server/sensors.py)) → `/ws/sensors` → menubar → [Overlay](../../escanor/desktop/overlay.py); next step on the user's "done" | **built** |
| A2b | ⌃⌥Esc | menubar → `{"type":"stop"}` → server: stop desktop task, interrupt speech, cancel the turn, clear the overlay | **built** |
| A3 | "do … for me" | `use_computer` → [DesktopTask.run](../../escanor/desktop/loop.py): look → screen-model plan (JSON, ≤4 actions) → per action: front app still the looked-at app? element still there? → [floors](../../escanor/desktop/floors.py) (live target) → overlay ring → [Executor](../../escanor/desktop/act.py) → next look | **built** |
| A3b | `escanor eval --desktop` | [desktop/evals.py](../../escanor/desktop/evals.py) → Safari + `/sandbox/<page>` → `POST /api/desktop/task` → graded on `/sandbox/results` + the trace | **built** |
| A4 | "what am I holding?" | `look_at_camera` → `SensorHub.request_photo` → menubar [Camera.photo](../../escanor/desktop/camera.py) → `photo_result` → camera model | **built** |
| A5 | you sit down / walk away | menubar Camera (Vision faces, ~4 fps) → [Presence](../../escanor/desktop/senses.py) → `presence` → greet / pause proactive | **built** (live events not yet observed) |
| A6 | thumbs-up / still palm / wave | Camera (hand pose) → [classify + Gestures](../../escanor/desktop/senses.py) → `gesture` → answer pending confirmation / stop everything / "Yes?" and listen | **built** (muted while showing the camera something) |
| A7 | "let's video chat" / menubar / `POST /api/live/start` | `video_chat` → [LiveManager.start](../../escanor/live/manager.py): menubar camera `stream` 1 fps → `frame` events; mic → EnergyVAD → activityStart/audio/activityEnd → [LiveSession](../../escanor/live/session.py) → Gemini Live → outputTranscription → SentenceChunker → AudioOut (Escanor's voice); toolCall → permission gate → toolResponse; transcript into the conversation (HUD) | **built** |

## One look (A1), step by step — each step is a span in the turn's trace

```
observe_screen(question)
  ├─ privacy check      privacy.read_state → pause_reason        → Paused("1Password is in front") ends here
  ├─ capture            capture.capture (ScreenCaptureKit, Escanor's windows excluded by id; screencapture fallback)
  ├─ accessibility      ax.read_front: batched attributes, breadth-first, controls before list rows, ≤150, 3 s budget
  ├─ text recognition   ocr.read_text, only when fewer than 5 elements (Apple Vision, on the Mac)
  ├─ marks              marks.draw → ~/.escanor/screens/<time>-<n>.jpg (span keeps the path; Traces page shows it)
  └─ model              screen model (traced copy, component "screen"): numbered image + element list + question
                        busy (503/429) → one retry → "the screen model didn't answer" (never blamed on permissions)
→ "Looked at the screen (look-3, via gemini:…): Notes — …" + answer + the cited elements, fenced as untrusted
```

## Exits

Answer · paused by a privacy floor · screen model unavailable · capture/AX failure (permissions: `escanor app permissions`).

## Process layout

Escanor.app (launcher, holds the permissions) → `python -m escanor menubar` → `python -m escanor serve`. A server started
from a terminal has the terminal's permissions, not Escanor's.

## Task exits (A3)

done · blocked (needs the user: a password, a payment, a choice) · refused (second floor refusal) · stopped (⌃⌥Esc,
"stop", any interrupt, or the user's own mouse/keys) · stuck (screen unchanged twice) · budget (15 looks) · paused
(privacy floor) · error.
