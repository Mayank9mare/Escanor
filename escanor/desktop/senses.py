"""
desktop/senses.py

What the camera's frames mean, as plain logic (no camera, no Apple
frameworks), so it's tested exactly: are you here, and is that a gesture?

Presence: a face in view -> present. "arrived" fires once you've been in view
for `settle` seconds after being away; "left" once no face has been seen for
`away_after` seconds. Short glances away (reaching for coffee) don't count.

Gestures, from Apple Vision's hand pose (21 joints, normalised image
coordinates with y up, each with a confidence):

  thumbs_up   thumb tip well above its base, the four fingers curled
  open_palm   all five fingers extended and spread, held still (a moving palm is a wave in the making)
  wave        an open palm moving side to side (2+ direction changes in ~1.5 s)

A gesture must hold for `hold` consecutive frames to count, then the same
gesture is ignored for `cooldown` seconds, so one thumbs-up is one "yes".
"""
from __future__ import annotations
import math
from collections import deque
from dataclasses import dataclass, field

FINGERS = {"index": ("indexMCP", "indexPIP", "indexTip"), "middle": ("middleMCP", "middlePIP", "middleTip"),
           "ring": ("ringMCP", "ringPIP", "ringTip"), "little": ("littleMCP", "littlePIP", "littleTip")}


@dataclass
class Presence:
    away_after: float = 90.0
    settle: float = 2.0
    present: bool | None = None          # None until the first decision
    _last_face: float = -1e9
    _seen_since: float | None = None

    def update(self, now: float, faces: int) -> str | None:
        """Feed one frame's face count; returns "arrived" / "left" when that changes."""
        if faces > 0:
            self._last_face = now
            if self._seen_since is None:
                self._seen_since = now
            if self.present is not True and now - self._seen_since >= self.settle:
                self.present = True
                return "arrived"
            return None
        self._seen_since = None
        if self.present is not False and now - self._last_face >= self.away_after:
            first = self.present is None
            self.present = False
            return None if first else "left"
        return None


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def classify(joints: dict[str, tuple[float, float, float]], aspect: float = 4 / 3, min_conf: float = 0.25) -> str | None:
    """One hand's pose -> "thumbs_up" | "open_palm" | None. joints: name -> (x, y, confidence), normalised, y up.

    Tuned on a recorded session (camera lab): x is stretched by the frame's aspect (640x480: sideways distances
    were squashed 4:3), confidence is judged on the whole hand (single joints often read 0.0), and a palm doesn't
    need spread fingers -- people show a palm with fingers together."""
    needed = ["wrist", "thumbTip", "thumbIP", "thumbMP"] + [j for f in FINGERS.values() for j in f]
    if any(name not in joints for name in needed):
        return None
    if sum(joints[n][2] for n in needed) / len(needed) < min_conf:
        return None
    j = {name: (x * aspect, y) for name, (x, y, _) in joints.items()}
    wrist = j["wrist"]
    palm = max(_dist(wrist, j["middleMCP"]), 1e-6)            # hand size, for scale-free tests
    ratios = {finger: _dist(j[tip], wrist) / max(_dist(j[pip], wrist), 1e-6) for finger, (mcp, pip, tip) in FINGERS.items()}
    if any(r > 4 for r in ratios.values()):                    # a joint misplaced by the detector
        return None
    extended = sum(r > 1.1 for r in ratios.values())
    curled = sum(r < 1.0 for r in ratios.values())
    thumb_up = (j["thumbTip"][1] - j["thumbMP"][1]) > 0.45 * palm and j["thumbTip"][1] > j["indexPIP"][1]
    if thumb_up and curled >= 3:
        return "thumbs_up"
    if extended == 4 and sum(ratios.values()) / 4 >= 1.15:
        return "open_palm"
    return None


@dataclass
class Gestures:
    hold: int = 3                 # frames in a row for a thumbs-up (at ~4 fps: ~0.75 s)
    palm_hold: int = 5            # a stop sign must be held still ~1.25 s: it stops everything (D-B16; the recorded
                                  # deliberate palm was 5 frames still, so 6 would miss it)
    still: float = 0.03           # how far the wrist may drift (normalised x) and still be "held still"
    cooldown: float = 3.0
    wave_window: float = 2.0
    _run_kind: str | None = None
    _run: int = 0
    _last_fired: dict[str, float] = field(default_factory=dict)
    _palm_x: deque = field(default_factory=lambda: deque(maxlen=12))

    def update(self, now: float, pose: str | None, wrist_x: float | None = None, facing: bool = True) -> str | None:
        """Feed one frame's classification; returns a gesture when one is made.

        Tuned on a recorded session: at ~4 frames a second a wave looks like a palm drifting sideways, so a palm
        that travels far enough is a wave, and only a palm held still is a stop sign. `facing`: a face was seen in the
        last ~1.5 s (a waving hand hides the face for a moment) -- a hand of someone walking past, or yours while you
        step away, isn't a gesture (D-B16)."""
        if not facing:
            pose = None
        if pose == "open_palm" and wrist_x is not None:
            self._palm_x.append((now, wrist_x))
            if self._is_wave(now):
                self._palm_x.clear()
                self._run_kind, self._run = None, 0
                return self._fire(now, "wave")
            recent = [x for _, x in list(self._palm_x)[-self.palm_hold:]]
            if len(recent) >= 2 and max(recent) - min(recent) >= self.still:
                pose = "moving_palm"          # not a stop sign: maybe a wave
        elif self._palm_x and now - self._palm_x[-1][0] > 0.75:
            self._palm_x.clear()      # the palm is really gone (one blurred frame mid-wave isn't)
        if pose == self._run_kind and pose is not None:
            self._run += 1
        else:
            self._run_kind, self._run = pose, 1 if pose else 0
        needed = self.palm_hold if pose == "open_palm" else self.hold
        if pose and pose != "moving_palm" and self._run == needed:
            return self._fire(now, pose)
        return None

    def _is_wave(self, now: float) -> bool:
        points = [(t, x) for t, x in self._palm_x if now - t <= self.wave_window]
        if len(points) < 3:
            return False
        xs = [x for _, x in points]
        travel = max(xs) - min(xs)
        changes, direction = 0, 0
        for a, b in zip(xs, xs[1:]):
            if abs(b - a) < 0.02:
                continue
            new = 1 if b > a else -1
            if direction and new != direction:
                changes += 1
            direction = new
        return travel > 0.12 or (changes >= 2 and travel > 0.06)

    def _fire(self, now: float, kind: str) -> str | None:
        if now - self._last_fired.get(kind, -1e9) < self.cooldown:
            return None
        self._last_fired[kind] = now
        return kind
