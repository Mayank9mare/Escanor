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
