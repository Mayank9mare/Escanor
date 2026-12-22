# Desktop agent: flow

Where it starts, what calls what, how it ends. **Planned**, not built yet: see [PLAN.md](PLAN.md). Last synced: plan.

## Entrypoints (planned)

| # | Trigger | Path |
|---|---|---|
| A1 | "what's on my screen?" | `observe_screen` → capture → Accessibility tree → marks → screen_model |
| A2 | "show me how to …" | guide loop: observe → `point_at` → overlay (menubar via `/ws/sensors`) → wait for your click → observe |
| A3 | "do … for me" | task loop: observe → propose 1–4 actions → hard floors → execute → verify → repeat |
| A4 | "what am I holding?" | `look_at_camera` → menubar still photo → camera_model |
| A5 | you sit down / walk away | menubar presence (Vision) → `/ws/sensors` event → proactive greet / pause |
| A6 | thumbs-up / open palm / wave | menubar gestures (Vision) → event → confirm yes / stop / wake |
| A7 | "let's video chat" | Gemini Live session: mic + camera frames in → text → Piper (Escanor's voice) |

## Exits (planned)

Task done · step budget reached · stopped (hotkey, voice, palm, your own input) · a hard floor refused · asks before
an external action · a privacy floor paused capture.
