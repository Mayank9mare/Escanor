"""Phase 4 logic: presence and gestures from synthetic Vision output."""
from escanor.desktop.senses import Gestures, Presence, classify


def test_presence_settles_ignores_glances_and_notices_leaving():
    p = Presence(away_after=90, settle=2)
    assert p.update(0, 1) is None and p.update(1, 1) is None
    assert p.update(2.1, 1) == "arrived"
    assert p.update(3, 0) is None and p.update(50, 0) is None      # looked away briefly
    assert p.update(51, 1) is None                                  # back: no second "arrived"
    assert p.update(142, 0) == "left"
    assert p.update(143, 1) is None and p.update(145.5, 1) == "arrived"


def test_nobody_there_at_start_is_not_a_departure():
    p = Presence(away_after=5)
    assert p.update(0, 0) is None and p.update(10, 0) is None and p.present is False


def hand(thumb_up=False, fingers_out=False, spread=True, x=0.5):
    """A right hand in normalised coordinates (y up), wrist at the bottom."""
    j = {"wrist": (x, 0.2), "thumbMP": (x - 0.08, 0.30), "thumbIP": (x - 0.10, 0.36)}
    j["thumbTip"] = (x - 0.10, 0.50) if thumb_up else ((x - 0.22, 0.40) if fingers_out else (x - 0.04, 0.33))
    for i, finger in enumerate(("index", "middle", "ring", "little")):
        fx = x - 0.05 + i * (0.05 if spread else 0.02)
        j[f"{finger}MCP"] = (fx, 0.40)
        j[f"{finger}PIP"] = (fx, 0.47)
        j[f"{finger}Tip"] = (fx + (i - 1.5) * (0.03 if spread else 0), 0.60) if fingers_out else (fx, 0.38)
    return {k: (v[0], v[1], 0.9) for k, v in j.items()}


def test_classify_thumbs_up_open_palm_and_nothing():
    assert classify(hand(thumb_up=True)) == "thumbs_up"
    assert classify(hand(fingers_out=True)) == "open_palm"
    assert classify(hand(fingers_out=True, spread=False)) == "open_palm"      # fingers together still count
    assert classify(hand()) is None                                    # a fist
    low = {k: (v[0], v[1], 0.1) for k, v in hand(thumb_up=True).items()}
    assert classify(low) is None                                       # unsure: nothing


def test_gestures_hold_cooldown_and_wave_without_a_stray_stop():
    g = Gestures(hold=3, cooldown=3)
    assert [g.update(t, "thumbs_up") for t in (0, 0.25, 0.5)] == [None, None, "thumbs_up"]
    assert g.update(0.75, "thumbs_up") is None and g.update(1.0, None) is None
    assert [g.update(t, "thumbs_up") for t in (1.25, 1.5, 1.75)] == [None, None, None]   # cooling down
    g = Gestures(hold=3)
    xs = [0.40, 0.55, 0.40, 0.55, 0.40]
    fired = [g.update(i * 0.25, "open_palm", x) for i, x in enumerate(xs)]
    assert "wave" in fired and "open_palm" not in fired
    g = Gestures(hold=3)
    assert [g.update(i * 0.25, "open_palm", 0.5) for i in range(5)][-1] == "open_palm"   # held still ~1.25 s: stop
    g = Gestures(hold=3)
    assert all(g.update(i * 0.25, "open_palm", 0.5, facing=False) is None for i in range(10))   # nobody facing: no stop
    g = Gestures(hold=3)
    drift = [0.72, 0.75, 0.74, 0.80, 0.86]                     # recorded: a wave at 4 fps is a sideways drift
    fired = [g.update(i * 0.25, "open_palm", x) for i, x in enumerate(drift)]
    assert "wave" in fired and "open_palm" not in fired


def test_one_blurred_frame_does_not_break_a_wave():
    g = Gestures()
    frames = [(0.0, "open_palm", 0.72), (0.25, "open_palm", 0.75), (0.5, "open_palm", 0.74),
              (0.75, "open_palm", 0.73), (1.0, None, None), (1.25, "open_palm", 0.86)]   # recorded, with a blur at 1.0 s
    assert [g.update(t, p, x) for t, p, x in frames][-1] == "wave"


def test_recorded_session_replays_to_exactly_what_the_user_did():
    """A real 40 s camera-lab recording (joint numbers only): thumbs-up, open palm, wave, in that order."""
    import json
    from pathlib import Path
    rows = [json.loads(l) for l in (Path(__file__).parent / "fixtures" / "camera-lab-2026-12-22.jsonl").read_text().splitlines()]
    g = Gestures()
    fired, last_face = [], -1e9
    for r in rows:
        joints = {k: tuple(v) for k, v in r["joints"].items()}
        last_face = r["t"] if r["faces"] else last_face
        gesture = g.update(r["t"], classify(joints) if joints else None, joints["wrist"][0] if joints else None,
                           facing=r["t"] - last_face <= 1.5)
        if gesture:
            fired.append(gesture)
    assert fired == ["thumbs_up", "open_palm", "wave"]
    assert sum(r["faces"] > 0 for r in rows) / len(rows) > 0.9
