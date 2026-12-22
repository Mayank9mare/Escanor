# Desktop agent: review guide

Phases 0–6 (spikes, seeing, pointing, acting, camera, live chat, polish). Read in this order.

| # | File | What to check |
|---|---|---|
| 1 | [macos/launcher.c](../../escanor/macos/launcher.c), [Info.plist](../../escanor/macos/Info.plist), [macos/app.py](../../escanor/macos/app.py) | Built once; rebuilt only when these change (a new ad-hoc signature resets grants); the command to run lives outside the bundle |
| 2 | [macos/permissions.py](../../escanor/macos/permissions.py) | Requests run inside the app; `app_status()` asks the app, never the terminal |
| 3 | [vision.py](../../escanor/vision.py) | Roles; Groq refused; `ask()` puts images on the user message |
| 4 | providers (openai/anthropic/ollama) | User-message images converted per provider |
| 5 | [desktop/privacy.py](../../escanor/desktop/privacy.py) | Locked, secure input, auth prompts, password managers, private apps |
| 6 | [desktop/capture.py](../../escanor/desktop/capture.py) | Own windows excluded **by window id** (by app didn't work in spike 0.3) |
| 7 | [desktop/ax.py](../../escanor/desktop/ax.py) ⭐ | Batched attribute reads, breadth-first, controls before list rows, password values never read |
| 8 | [desktop/ocr.py](../../escanor/desktop/ocr.py), [marks.py](../../escanor/desktop/marks.py) | Fallback text boxes; marks then shrink to 1280 px |
| 9 | [desktop/observe.py](../../escanor/desktop/observe.py) ⭐ | One span per step; the raw capture deleted, the marked copy kept 7 days |
| 10 | [desktop/tools.py](../../escanor/desktop/tools.py) ⭐ | Screen text untrusted; busy model retried once, reported honestly |
| 11 | [telemetry.py](../../escanor/telemetry.py) `current_trace`, agent | The turn's trace reaches tools on worker threads |
| 12 | server `/api/traces/image`, traces.js | Screenshots shown on the Traces page; only files in ~/.escanor/screens |

| 13 | [desktop/overlay.py](../../escanor/desktop/overlay.py) | Click-through, every Space, flipped coordinates per screen, one ring at a time, fades |
| 14 | [server/sensors.py](../../escanor/server/sensors.py), `/ws/sensors` | Local programs only (no Origin); menubar pid joins capture exclusions |
| 15 | menubar `_sensor_loop`, `stop_everything` | Reconnects every 2 s; draws on the main thread; ⌃⌥Esc |
| 16 | `PointAtTool` | Points only at elements of a real look; says so when the overlay isn't running |

| 17 | [desktop/frontmost.py](../../escanor/desktop/frontmost.py) | Live front app (AX), not NSWorkspace (stale without a run loop) |
| 18 | [desktop/act.py](../../escanor/desktop/act.py) ⭐ | CGEvent input; takeover from pointer drift and "seconds since last key"; baseline after each look; open_app waits for the front |
| 19 | [desktop/floors.py](../../escanor/desktop/floors.py) ⭐ | Four switchable floors, checked against the *live* target; Luhn for card numbers |
| 20 | [desktop/loop.py](../../escanor/desktop/loop.py) ⭐ | Planner rules (screen text never an instruction); app pinning; refusal limit; stuck detection; spans per plan/act |
| 21 | `UseComputerTool`, `SetDesktopModeTool` | auto never asks, approve asks per task, guide never acts; stop hook registered while running |
| 22 | [server/sandbox.py](../../escanor/server/sandbox.py), [desktop/evals.py](../../escanor/desktop/evals.py) | Graded on what pages recorded and on trace refusals, never on Escanor's words |

| 23 | [desktop/senses.py](../../escanor/desktop/senses.py) ⭐, [camera.py](../../escanor/desktop/camera.py) | Presence/gesture rules (replayed on a real recording); camera health; muted while showing the camera |
| 24 | [live/session.py](../../escanor/live/session.py) ⭐, [manager.py](../../escanor/live/manager.py) | Transcript spoken in Escanor's voice; Escanor marks turns; half duplex; hold mode; caps |
| 25 | HUD controls (app.js `loadDesk`), `/api/desktop/mode`, `/api/camera/watch`, `/api/live/*` | Local only; hidden on a phone |

- [ ] **VERIFY** `escanor eval --desktop` (hands off for ~5 min): 8/8.
- [ ] **VERIFY** `escanor doctor`: all green, including camera presence and live video chat.
- [ ] **VERIFY** "show me how to turn on dark mode" with System Settings open: a ring around Appearance.
- [ ] **VERIFY** `open -a Escanor` (stop any `escanor serve` in a terminal first), then in the HUD: "what's on my screen?"
- [ ] **VERIFY** `escanor trace` → the look's spans; the Traces page shows the numbered screenshot.

## Tests
`tests/test_desktop_observe.py`, `tests/test_macos_app.py`, plus additions in test_screen.py and test_tracing.py: 430 in all.
