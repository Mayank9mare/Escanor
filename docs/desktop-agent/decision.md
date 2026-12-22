# Desktop agent: decisions

What we chose, what we rejected, what we're trading away. Plan: [PLAN.md](PLAN.md).
Status values: Accepted · Proposed (awaiting a spike or the user) · Superseded by Dn.

---

## D1. Full auto by default, with hard floors no mode can lift

**Status:** Accepted (the user's choice, 2026-12-22)

| Option | Pros | Cons |
|---|---|---|
| Guide only | Safest; no input permission | You always do the clicking |
| Guide + act with approval | Balanced | A question before every risky step |
| **Full auto** (chosen) | Fastest; really "does it for me" | A wrong or tricked click acts immediately |

**Trade-offs accepted:** speed over per-step review. Mitigated by the hard floors (PLAN Safety 1–6, checked in code
against the live element under the target), "asks first" for sending/deleting, takeover by hotkey/voice/palm/mouse,
a step budget, and per-step screenshots in traces. Modes `approve` and `guide` stay one switch away.

---

## D2. The menubar owns overlay and camera; the server owns thinking and acting

**Status:** Accepted

Cocoa windows and AVFoundation want a running Cocoa loop; the menubar already has one (hotkeys, D51 in
escanor-core). The agent, models and permission gate stay in the server, so safety is enforced in one place. The two
talk over a local-only WebSocket `/ws/sensors`.

**Rejected:** everything in the server (no Cocoa loop: overlay windows and camera callbacks would need a second
run loop on a thread, which is fragile with pyobjc); a separate `escanor eyes` helper (a third process to run).

---

## D3. Accessibility tree first, numbered marks second, raw coordinates last

**Status:** Proposed: confirmed by spikes 0.4–0.5

General vision models are poor at pixel coordinates but good at picking a labelled item. The Accessibility tree
gives exact frames and roles (and lets the safety floors see that a field is a password field); marks drawn on the
screenshot let the model choose by id. Dive Makeup's design arrives at the same answer (AX/UIA + numbered marks + VLM).

---

## D4. Presence and gestures with Apple's Vision framework, on the Mac

**Status:** Proposed: confirmed by spike 0.7

Face rectangles and hand pose are built into macOS: no model download, no frames leave the Mac, low CPU at 1–2 fps.
**Rejected:** MediaPipe/OpenCV (large dependencies); sending frames to a cloud model (privacy and quota for an
always-on feature).

---

## D5. Live video chat: Gemini Live with text out, spoken in Escanor's voice

**Status:** Proposed: confirmed by spike 0.8

Gemini Live takes audio + video and can answer as text; Piper + the heavy effect then speaks it, so Escanor keeps
his voice. Costs some latency versus Gemini's native audio, which remains an option (PLAN 5.4).

---

## D6. Vision models are switchable per role; Gemini is the default

**Status:** Accepted (the user: "model should be switchable")

`[vision] screen_model`, `camera_model` and `live_model` take any alias whose provider accepts images (Escanor already
sends images through `models/images.py`). `escanor doctor` checks each role, and `escanor eval --desktop` measures
each model on the same tasks. Groq's text models can't take images, so they can't be chosen for these roles. Live
needs a realtime API: Gemini Live first.
