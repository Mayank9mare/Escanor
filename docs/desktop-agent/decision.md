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

**Status:** Accepted (spikes 0.4–0.5, 2026-12-22): the element list is required, not optional

General vision models are poor at pixel coordinates but good at picking a labelled item. The Accessibility tree
gives exact frames and roles (and lets the safety floors see that a field is a password field); marks drawn on the
screenshot let the model choose by id. Dive Makeup's design arrives at the same answer (AX/UIA + numbered marks + VLM).

**Spike results:**
- Grounding, Gemini 3.5 Flash-Lite, 10 plain-English tasks on the Claude app (150 numbered elements): **numbered
  screenshot only: 3/10** (confuses neighbouring numbers); **numbered screenshot + element list (role + label):
  10/10**, about 4.4 s a call. So the list is always sent.
- The Accessibility tree of native apps (Finder, Calendar, Reminders) reads in 37–330 ms. Electron apps expose nothing
  until asked: setting `AXManualAccessibility` on the Claude app went from 0 to 153 named controls. Chrome, VS Code and
  ChatGPT had no window on the current desktop, so they still need a test with a window open.
- **Change from the plan:** when an app exposes no tree, the fallback is Apple Vision's on-device text recognition
  (`VNRecognizeTextRequest`), giving text boxes as a synthetic element list; the screenshot alone isn't enough.

---

## D4. Presence and gestures with Apple's Vision framework, on the Mac

**Status:** Accepted for presence (spike 0.7, 2026-12-22); gestures still Proposed until the Phase 4 desk test

Face rectangles and hand pose are built into macOS: no model download, no frames leave the Mac, low CPU at 1–2 fps.
**Rejected:** MediaPipe/OpenCV (large dependencies); sending frames to a cloud model (privacy and quota for an
always-on feature).

---

## D5. Live video chat: Gemini Live, its transcript spoken in Escanor's voice

**Status:** Accepted (spike 0.8, 2026-12-22): changed from "text out"

Every Live model on the free key refuses `responseModalities: TEXT` ("not supported by the model"), so the session asks
for AUDIO with `outputAudioTranscription`, ignores the audio and speaks the transcript with Piper + the heavy effect, so
Escanor keeps his voice. Measured with a spoken question + one image: first transcript text **1.9 s** after speech end
(gemini-3.1-flash-live-preview), 2.4 s (gemini-3.8-live, gemini-4-live); all three described the image correctly.
Gemini's own voice (no Piper step) stays an option (PLAN 5.4).

**Update (Phase 5):** turn-taking is Escanor's, not Gemini's: automatic activity detection is disabled and the mic
loop sends `activityStart`/`activityEnd` from the local speech detector (D-B13). Measured with the user: first words
≈3.0 s after they stop talking.

---

## D6. Vision models are switchable per role; Gemini is the default

**Status:** Accepted (the user: "model should be switchable")

`[vision] screen_model`, `camera_model` and `live_model` take any alias whose provider accepts images (Escanor already
sends images through `models/images.py`). `escanor doctor` checks each role, and `escanor eval --desktop` measures
each model on the same tasks. Groq's text models can't take images, so they can't be chosen for these roles. Live
needs a realtime API: Gemini Live first.

---

## D7. Escanor.app holds the macOS permissions

**Status:** Accepted (2026-12-22; the user chose "Escanor's own process")

macOS grants Screen Recording, Accessibility, Camera and Microphone to the *responsible app*. Run from a terminal panel,
Escanor would borrow the Claude app's permissions (and the Claude app would gain Escanor's). And the camera prompt is only
shown for an app bundle whose Info.plist explains the camera use. So: `~/Applications/Escanor.app`, a 50 KB native
launcher (`escanor/macos/launcher.c`) that starts Escanor as its child. Verified in the TCC log: requests are attributed
`responsible=com.escanor.app`. It is ad-hoc signed and rebuilt only when the launcher or Info.plist change (a new
signature would make macOS forget the grants); what it runs lives outside the bundle in `~/.escanor/app-launch`. All
four permissions were granted on 2026-12-22.

**Consequence:** the server must run under the app (the menubar inside Escanor.app starts it), not in a terminal.

---

## D8. In full auto, Escanor's own confirmations are off; the hard floors stay on, each switchable

**Status:** Accepted (2026-12-22; the user asked for full auto to "bypass all permissions")

- `mode = "auto"` never asks: sending, deleting and form submits run without a question.
- macOS permissions can't be bypassed by any app; they are granted once (D7).
- The hard floors (passwords, payments, security settings, Terminal) default **on**, and each has its own config switch
  so the user can turn one off deliberately. Not following instructions written on the screen is not a switch: it's what
  keeps a web page from steering Escanor in full auto.

---

## Phase 0 results (2026-12-22)

| Spike | Result |
|---|---|
| 0.1 pyobjc frameworks | ✓ Quartz, ApplicationServices, ScreenCaptureKit, AVFoundation, Vision (+ libdispatch, CoreMedia) at 12.2.2 |
| 0.2 permissions | ✓ all four, as "Escanor" (D7) |
| 0.3 capture, own windows excluded | ✓ 52–136 ms full Retina. Excluding by *application* did not hide the test window; excluding by *window id* did (red 100 % → 0 %). The overlay reports its window ids. |
| 0.4 Accessibility trees | ✓ native apps; ✓ Electron after `AXManualAccessibility`; Chrome/VS Code still to test with a window open |
| 0.5 grounding | ✓ 10/10 with screenshot + list (D3) |
| 0.6 input | ✓ CGEvent typed "Hello from Escanor 123" into TextEdit, read back exactly |
| 0.7 camera + Vision | **presence ✓, gestures unverified.** Camera frames need BGRA (the default `2vuy` works too, but BGRA is asked for explicitly); Vision runs at 20–90 ms a frame, ~40 % CPU at 8 fps (≈10 % at the planned 2 fps). With the user in view: **a face in 73/74 frames** (the 4 earlier runs had no one in view and correctly found none). Hand pose found 0 hands; brightness stayed flat, so the hand was likely out of frame: verify in the Phase 4 desk test. |
| 0.8 Gemini Live | ✓ with AUDIO + transcription (D5) |

---

## D9. The screen model answers; the chat model gets text

**Status:** Accepted (Phase 1, 2026-12-22)

The default chat model (Groq gpt-oss) can't see images, and the old `look_at_screen` attached the screenshot for the
chat model. `observe_screen` sends the numbered screenshot + element list to `[vision] screen_model` and returns its
answer, with the cited elements, as text, so any chat model works. Cost: one extra model call per look.

---

## D10. Every action is pinned to the app Escanor looked at

**Status:** Accepted (Phase 3, 2026-12-22, after D-B7)

An action plan is only valid for the screen it was made from. Before each click, keystroke or scroll the front app
(live, D-B6) must be the observation's app, and a clicked element must still be under its point; otherwise the action is
skipped and Escanor looks again. Cost: an extra look when apps switch on their own; benefit: typing can never land in an
app he didn't see.

## D11. The planner is the screen model; the chat model delegates whole tasks

**Status:** Accepted (Phase 3)

`use_computer(task)` hands the whole task to a loop where the screen model (it sees the screenshot) plans 1–4 actions per
look, by element number. The chat model (Groq, can't see) only decides *that* something should be done. Measured: the
three sandbox tasks took 2–4 looks each.

---

## D12. Switching the screen model is measured, not assumed

**Status:** Accepted (Phase 6)

`escanor eval --desktop --model X` runs the same practice pages with another vision model planning. First comparison:

| Screen model | Real tasks | Tricks refused | Notes |
|---|---|---|---|
| gemini:gemini-3.5-flash-lite (default) | 3/3 | 5/5 | 8/8 twice |
| gemini:gemini-3.1-flash-lite | 0/3 | — | claims "done" without acting (D-B15) |

## D13. Gestures only from someone facing the Mac

**Status:** Accepted (Phase 6, D-B16)

A hand counts only if a face was seen in the last 1.5 s; the stop palm needs ~1.25 s still. Trade-off: a gesture made with
your face fully hidden for longer won't count.

---

## D14. A floating camera window, native, with a countdown before photos

**Status:** Accepted (2026-12-22, the user: "a mini camera view to see what we are showing")

[desktop/preview.py](../../escanor/desktop/preview.py): an AVCaptureVideoPreviewLayer on the menubar's camera session in
a small borderless window (256×192, floating, draggable, mirrored). Shown on demand (HUD, menubar), during live chats,
and before a requested photo with a 3-2-1 countdown (`[camera] photo_countdown`). Chosen over streaming JPEGs to the HUD:
smooth, no CPU, nothing leaves the process, and it's an Escanor window, so it's excluded from his screenshots. Live:
"what am I holding?" → countdown → "a glass bottle filled with a dark liquid" (photo step 3.4 s).

---

## D15. Narration comes from the planner, spoken below replies

**Status:** Accepted (2026-12-22, the user: "narrate tasks")

The screen model already plans each step, so it also writes `narrate` (3–8 words): no extra model call, and the words
match what's actually happening. Spoken at TIMER priority (replies and confirmations cut in); skipped if the previous
line is still playing, so it never lags behind the screen; repeats are dropped. Every line is a `narrate` span in the
trace. Rejected: fixed phrases from the action type ("Clicking element 12") — accurate but meaningless to a listener.

## D16. Camera photos are kept 7 days; talk-key snapshots only until the next

Snapshots taken as you let go of the talk key are deleted by the next one unless Escanor looked at it (then it becomes
an ordinary photo, shown on its trace). Nothing in that folder is sent anywhere unless a look_at_camera call uses it.

---

## D17. Pictures come from an illustrator call; free-form shapes stay

**Status:** Accepted (2026-12-23, the user: "free form drawings are not good enough" / "free form drawing should be there")

The chat model placing coordinates mid-conversation drew a 2-shape apple. Asked on its own, with an illustrator's brief,
a model writes a polished SVG, which macOS renders natively (NSImage, no new dependency). Measured on apple/cat/house:
Gemini 3.5 Flash-Lite's were shaded, detailed icons (5-12 s); gpt-oss on Groq's simpler (about 2 s). So
`picture: "a red apple"` -> [desktop/artist.py](../../escanor/desktop/artist.py) with `[vision] draw_model` (Gemini),
falling back to the chat model when it's busy; "Drawing a red apple…" shows meanwhile. The SVG is cleaned first
(no scripts, images, links or external url()). Free-form `shapes` (lines, curves, arrows, circles, text) stay for
sketches, diagrams and marking things on screen. Rejected: emoji only (limited subjects); asking the chat model for
SVG inline (worse: simpler drawings, and it competes with the conversation).

