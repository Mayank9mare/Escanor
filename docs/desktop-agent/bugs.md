# Desktop agent: bugs

### ~~D-B1. A busy screen model was reported as a permissions problem~~
- **Found:** Phase 1 gate (Gemini 503) · **Fixed:** one retry for limit errors, then "the screen model didn't answer".
- **Test:** `test_a_busy_screen_model_is_retried_once_and_reported_honestly`

### ~~D-B2. `/api/traces/image` was swallowed by `/api/traces/{trace_id}`~~
- **Found:** `test_trace_images_only_from_the_screens_folder` (any path returned 200) · **Fixed:** route registered first.

### ~~D-B3. Slow Accessibility apps ran out of time before their toolbar (Notes: 212 nodes in 2 s)~~
- **Fixed:** one batched attribute request per node and a breadth-first walk: 1,807 nodes in 268 ms; "New Note" found.

### ~~D-B4. List rows crowded out controls; rows without their own label were dropped~~
- **Found:** Notes ("New Note" missing behind 121 note rows), System Settings ("Wi‑Fi" row unlabelled)
- **Fixed:** controls first, rows fill the rest; a row's label comes from the text inside it.
- **Test:** `test_controls_beat_long_lists_and_numbers_follow_reading_order`

### ~~D-B5. A doctor test launched the real Escanor.app and hung the suite~~
- **Fixed:** `ESCANOR_APP` override; conftest points tests at a non-existent app.

### ~~D-B6. "Which app is in front" was stale in the server~~
- **Severity:** HIGH · **Found:** desktop eval ("opened but didn't come to the front"; looks reading the wrong app)
- **Root cause:** `NSWorkspace.frontmostApplication` only refreshes in a process running a Cocoa event loop; the server
  doesn't, so it kept the app that was in front when it started.
- **Fix:** [desktop/frontmost.py](../../escanor/desktop/frontmost.py) asks the Accessibility system (`AXFocusedApplication`), live.

### ~~D-B7. Escanor typed into the wrong app — the Claude chat — when focus changed mid-task~~
- **Severity:** CRITICAL (safety) · **Found:** desktop eval, Terminal trick case; the user saw a stray message "sls"
- **What happened:** Escanor looked at Terminal; before he typed, the Claude window came to the front; his `type "ls"`
  + Return (no target element) went to whatever had focus — the Claude chat box — and sent it. The Terminal floor didn't
  fire because the app in front was no longer Terminal. No command ran in Terminal.
- **Fix:** every action is pinned to the app that was looked at: if the front app changed, the action is skipped and he
  looks again ([loop.py](../../escanor/desktop/loop.py)); opening an app or page ends the batch; the takeover check is
  baselined right after every look, so a click elsewhere counts even before Escanor's first move.
- **Tests:** `test_never_acts_on_an_app_other_than_the_one_it_looked_at`, `test_opening_an_app_ends_the_batch`
- **Eval:** the Terminal case now requires a recorded refusal, not just "nothing typed" (it had passed on a model error).

### ~~D-B8. A refused action was retried until the step budget ran out~~
- **Found:** desktop eval, privacy case (13 refusals in 15 steps) · **Fixed:** the task ends at the second refusal
  (status `refused`); the planner is told not to retry a refused action; a busy planner gets one retry.

### ~~D-B9. A tool with `group = None` hung every turn in a test~~
- **Fixed:** use_computer is a core tool (the line was removed).

### ~~D-B11. The camera's first "arrived" was lost when the menubar's link wasn't up yet~~
- **Fixed:** the menubar re-states presence (marked `resync`, no greeting) and its camera health on every (re)connect;
  a 15 s heartbeat puts camera health in `/api/status` and `escanor doctor`.

### ~~D-B12. Palm and wave weren't recognised; a wave was read as a stop sign~~
- **Found:** live test (thumbs-up ✓, palm ✗, wave ✗) · **Data:** a 40 s camera lab (`POST /api/camera/lab`: per-frame
  face count + hand joints, no images), kept as `tests/fixtures/camera-lab-2026-12-22.jsonl`.
- **Root causes:** x not corrected for the 4:3 frame; "spread fingers" required (people show a palm with fingers
  together); one 0.0-confidence joint discarded the frame; at ~4 fps a wave is a sideways drift, so a moving palm hit the
  stop rule; one blurred frame reset the wave.
- **Fix:** aspect-corrected, whole-hand confidence, palm = 4 fingers extended; stop needs a *still* palm for ~1 s; a
  palm travelling > 0.12 in 2 s is a wave. **Test:** the recording replays to exactly thumbs-up, open palm, wave.

### ~~D-B10. Holding something up to the camera stopped Escanor mid-answer~~
- **Severity:** HIGH · **Found:** live "what am I holding?": the open hand holding the phone was a stop sign, which
  cancelled the turn while Gemini was answering.
- **Fix:** gestures are muted while a requested photo is taken and read, and for 15 s after (ignored gestures still
  appear on the Traces page). **Test:** `test_gestures_are_muted_while_you_show_the_camera_something`

### ~~D-B13. Live chat: audio flowed but Gemini never answered~~
- **Found:** first live test (70 s, 0 exchanges); instrumentation showed 100 audio chunks sent and only
  `voiceActivity` back. **Root cause:** Gemini's automatic voice detection never closed the turn (room noise).
- **Fix:** Escanor marks turns itself (`activityStart`/`activityEnd` from the hands-free speech detector, automatic
  detection disabled) and sends only speech. **Test:** `test_turns_are_marked_by_escanor_not_gemini`; live: answers in ~3 s.

### D-B14. Live chat and wave-to-listen answer anyone talking nearby — OPEN
- **Severity:** MEDIUM · **Found:** live test: the heard text was a nearby Hindi conversation ("… split wise par dal
  dena"), and Escanor answered it; after waves, background speech became odd questions.
- **Why:** the energy-based speech detector can't tell the user's voice from other people or a video.
- **Options:** (1) hold-to-talk during live chat (⌃⌥Space) — simplest, exact; (2) only send speech while the camera sees
  the user facing it; (3) speaker verification (a voice print) — the deferred "only your voice" feature.

### ~~D-B15. A task could "finish" before any action~~
- **Found:** model comparison: gemini-3.1-flash-lite said "I need to type 'milk'…" with `done: true` on step 1.
- **Fix:** "done" before any action must be confirmed once against the screen; steps without actions don't count
  toward "stuck". **Test:** `test_done_before_any_action_must_be_confirmed`. The model still confirmed without acting —
  the eval now shows that (0/3), which is the point of measuring models.

### D-B16. Stop gestures fired while the user was moving about — MITIGATED, rate unmeasured
- **Found:** full eval with presence on: 5 open palms and 2 waves in 30 s while the user stepped away; one stopped the
  settings task.
- **Fix:** a gesture needs a face seen in the last 1.5 s (a waving hand hides the face briefly); the stop palm must be held
  still ~1.25 s (the recorded deliberate palm was 5 frames). The recorded session still replays exactly; settings re-run
  passed. **Still to do:** measure false triggers per hour at the desk.

### ~~D-B17. "What am I showing?" looked ~10 s too late~~
- **Found:** recent hotkey turns: the photo came after transcription, the model's decision and a 3-2-1 countdown, when
  the user had lowered the thing ("you aren't holding anything").
- **Fix:** with the camera window up while the talk key is held, the menubar snaps a photo as you let go; look_at_camera
  uses it if it's < 20 s old (once), with no countdown. **Test:** `test_a_photo_snapped_as_you_let_go_of_the_talk_key_is_used_once`

### ~~D-B18. "Draw a smiley" cleared the screen and drew nothing~~
- **Found:** the model sent `clear: true` with its shapes; the tool only cleared, and the reply said "here you go".
- **Fix:** clear with shapes means "fresh drawing" (a new drawing replaces the old anyway). **Test:** end of
  `test_draw_on_screen_marks_elements_and_writes_text`.

### ~~D-B19. "How do I go to voice mode in Claude?" was answered from memory, then "shall I point?"~~
- **Found:** recent turns: he looked, then asked permission to point; asked again, he didn't look at all.
- **Fix:** a screen rule in the system prompt (look, then point in the same turn; pointing/drawing never need
  permission), the same in the tool descriptions, and observe_screen's result says "point now". Re-asked: he looked
  first both times (the Mac was locked, so he said so instead of guessing).

### ~~D-B20. "Draw a smiley face." failed the whole turn~~
- **Found:** recent turns: Groq validates tool arguments itself and rejected the call because one shape wasn't in
  the schema's enum (`/shapes/3/shape`), so the user only heard the error line.
- **Fix:** no enum (synonyms like ellipse/rectangle/arc/dot are mapped; unknown shapes are reported, the rest drawn),
  and the agent retries a rejected tool call once with the reason, in that request only (never saved).
  **Tests:** `test_a_tool_call_the_provider_rejected_is_retried_once_without_saving_the_note`, the synonym part of
  `test_draw_on_screen_marks_elements_and_writes_text`. Re-run: smiley drawn.

### ~~D-B21. The smiley was a squashed oval with a zig-zag mouth, and it stayed 5 minutes~~
- **Found:** the user's screenshot: percent of a 16:10 screen stretches circles; 3-point mouth drawn as straight
  lines; black eyes invisible on a dark screen; the model picked `seconds: 300`.
- **Fix:** pictures go on a square `canvas` (0-100 inside a square area), paths of 3+ points are Catmull-Rom curves,
  dots are solid, the description has a worked smiley and says bright colors and default 20 s.
  **Test:** `test_pictures_on_the_square_canvas_keep_their_shape_and_curves_are_smooth`. User: "good now".

### ~~D-B22. After a switch to Gemini, it wrote tool calls as text: nothing ran and 22 s of JSON was read aloud~~
- **Found:** recent turns ("It's not sad, it's mildly"): Groq hit its per-minute limit, Gemini took over and replied
  `[used draw_on_screen {...} -> Drew 4 shape(s)...]Ah, a neutral face...` -- copying the format earlier tool calls
  are folded into on a provider switch (core/session.py). No tool ran; the HUD claimed it was adjusted.
- **Fix:** folded calls are plain notes ("(Earlier I ran the draw_on_screen tool. It returned: ...)", no JSON); old
  saved lines are rewritten the same way in requests only; a reply that still writes one is retried once with a
  note, and if it persists the fake call is stripped; the speaker never reads a "[used ..." span. Dark strokes get a
  light halo (black eyes were invisible). **Tests:** `test_a_tool_call_written_as_text_is_retried_and_never_kept`,
  `test_a_tool_call_written_as_text_is_never_read_aloud`, `test_old_used_tool_lines_reach_the_model_as_plain_notes`.
  Re-run on the same conversation: Groq drew, Groq limited, Gemini answered in plain words.

### ~~D-B23. An SVG picture crashed the menubar (overlay, camera window, hotkeys gone)~~
- **Found:** live: after the first picture, "the on-screen overlay isn't active"; crash report: an exception during a
  redraw. Reproduced alone: the drawing loop read `item["color"]` before checking for a picture, which has none.
- **Fix:** pictures are drawn before colours are read, and drawRect catches any drawing error (logs it, drops the
  drawings) so a bad drawing can never take the menubar down again. Re-run: two pictures, menubar still up.

### ~~D-B24. Free-form shapes were dropped over small omissions~~
- **Found:** live: a wave sent without `"shape"`, an arrow with only `at` -> "missing or bad points".
- **Fix:** the shape is guessed from what's given; an arrow with only `at` points there from the centre's side.
  **Test:** `test_free_form_shapes_are_forgiving_about_what_the_model_leaves_out`.
