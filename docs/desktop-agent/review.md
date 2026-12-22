# Desktop agent: review guide

Phase 0 (spikes) and Phase 1 (seeing the screen). Read in this order.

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

- [ ] **VERIFY** `open -a Escanor` (stop any `escanor serve` in a terminal first), then in the HUD: "what's on my screen?"
- [ ] **VERIFY** `escanor trace` → the look's spans; the Traces page shows the numbered screenshot.

## Tests
`tests/test_desktop_observe.py`, `tests/test_macos_app.py`, plus additions in test_screen.py and test_tracing.py: 430 in all.
