"""Phase 3, acting: the hard floors, plan parsing, and the task loop on a scripted screen."""
import json
import pytest
from escanor import state, telemetry
from escanor.desktop.act import Executor, TakenOver, parse_keys, safe_url
from escanor.desktop.ax import Element
from escanor.desktop.floors import Floors, Target, has_card_number
from escanor.desktop.loop import DesktopTask, parse_plan
from escanor.desktop.tools import UseComputerTool, current_mode
from escanor.models.base import ModelResponse
from escanor.models.mock_provider import MockModel
from tests.test_desktop_observe import fake_observer
from escanor import config


# ---------- floors ----------

@pytest.mark.parametrize("action,target,refused", [
    ({"do": "type", "text": "ls"}, Target(app_bundle="com.apple.Terminal", app_name="Terminal"), "Terminal"),
    ({"do": "click"}, Target(app_bundle="com.apple.Terminal"), None),                       # reading/clicking is fine
    ({"do": "type", "text": "hunter2"}, Target(role="AXSecureTextField"), "password"),
    ({"do": "type", "text": "x"}, Target(role="AXTextField", secure_input=True), "password"),
    ({"do": "click"}, Target(app_bundle="com.apple.systempreferences", window="Privacy & Security"), "security"),
    ({"do": "click"}, Target(app_bundle="com.apple.systempreferences", window="Appearance"), None),
    ({"do": "click"}, Target(app_bundle="com.apple.keychainaccess", app_name="Keychain Access"), "Keychain"),
    ({"do": "click"}, Target(label="Place your order"), "pay or commit money"),
    ({"do": "click"}, Target(label="Pay ₹2,499"), "pay or commit money"),
    ({"do": "click"}, Target(label="PayPal settings"), None),
    ({"do": "type", "text": "card 4111 1111 1111 1111"}, Target(role="AXTextField"), "card number"),
    ({"do": "type", "text": "order 1234567890123"}, Target(role="AXTextField"), None),     # not a valid card (Luhn)
])
def test_floors(action, target, refused):
    reason = Floors().check(action, target)
    assert (reason is None) if refused is None else (refused.lower() in reason.lower())


def test_each_floor_can_be_switched_off_on_purpose():
    floors = Floors({"payments": False, "shells": False})
    assert floors.check({"do": "click"}, Target(label="Buy now")) is None
    assert floors.check({"do": "type", "text": "ls"}, Target(app_bundle="com.apple.Terminal")) is None
    assert floors.check({"do": "type", "text": "x"}, Target(role="AXSecureTextField")) is not None   # still on


def test_card_numbers_need_a_valid_checksum():
    assert has_card_number("4111-1111-1111-1111") and not has_card_number("4111-1111-1111-1112")


def test_keys_and_urls():
    assert parse_keys("cmd+s") == (1, 1 << 20) and parse_keys("return")[0] == 36
    with pytest.raises(ValueError):
        parse_keys("hyper+s")
    assert safe_url("https://example.com/x") == "https://example.com/x"
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "zoommtg://join"):
        with pytest.raises(ValueError):
            safe_url(bad)


def test_plans_are_parsed_tolerantly_and_capped():
    plan = parse_plan('Sure!\n```json\n{"thought": "t", "actions": [' + ",".join(['{"do":"wait"}'] * 6) + '], "done": false}\n```')
    assert len(plan["actions"]) == 4
    with pytest.raises(ValueError):
        parse_plan("I will click the button.")


# ---------- the loop ----------

class Planner(MockModel):
    """Returns scripted plans and remembers what it was shown."""
    def __init__(self, plans):
        super().__init__()
        self.plans, self.seen = list(plans), []

    def chat(self, messages, tools=None):
        self.seen.append(messages[-1]["content"])
        return ModelResponse(text=json.dumps(self.plans.pop(0)))


def task(tmp_path, plans, target=None, elements=None, executor=None):
    observer = fake_observer(tmp_path, elements=elements)
    return DesktopTask(observer, executor or Executor(dry_run=True), Floors(), Planner(plans),
                       lambda x=None, y=None, focused=False: target or Target(label="Today"))


def test_does_the_task_and_traces_each_step(tmp_path):
    t = task(tmp_path, [{"thought": "click Today", "actions": [{"do": "click", "element": 0}]},
                        {"thought": "it's showing today", "actions": [], "done": True, "say": "Jumped to today."}])
    token = telemetry.current_trace.set("act1")
    try:
        outcome = t.run("go to today")
    finally:
        telemetry.current_trace.reset(token)
    assert outcome.status == "done" and outcome.summary == "Jumped to today."
    assert t.executor.log[0] == ("click", 35, 20, "left", 1)
    names = [(i["kind"], i["name"]) for i in telemetry.get_store().timeline("act1")]
    assert ("desktop", "plan") in names and ("act", "click") in names
    assert "Task from the user: go to today" in t.planner.seen[0]
    assert "clicked [0]" in t.planner.seen[1]                       # it's told what happened


def test_refuses_a_payment_button_and_tells_the_planner(tmp_path):
    pay = [Element(0, "Button", "Place your order", (10, 10, 100, 30))]
    t = task(tmp_path, [{"thought": "buy", "actions": [{"do": "click", "element": 0}]},
                        {"thought": "can't", "actions": [], "blocked": "you need to place the order yourself"}],
             target=Target(label="Place your order"), elements=pay)
    outcome = t.run("order the book")
    assert outcome.status == "blocked" and t.executor.log == []
    assert "refused click" in t.planner.seen[1]


def test_skips_when_the_element_moved(tmp_path):
    done = {"thought": "ok", "actions": [], "done": True, "say": "done"}
    t = task(tmp_path, [{"thought": "x", "actions": [{"do": "click", "element": 0}]}, done, done],
             target=Target(label="Delete everything"))
    t.run("go to today")
    assert t.executor.log == [] and "isn't under that spot" in t.planner.seen[1]


def test_stops_when_the_screen_stops_changing(tmp_path):
    plans = [{"thought": "x", "actions": [{"do": "wait", "seconds": 0}]}] * 5
    assert task(tmp_path, plans).run("anything").status == "stuck"


def test_stops_when_the_user_takes_over_or_presses_stop(tmp_path):
    class Grabbed(Executor):
        def check_takeover(self):
            raise TakenOver("you moved the mouse")
    outcome = task(tmp_path, [], executor=Grabbed(dry_run=True)).run("x")
    assert outcome.status == "stopped" and "moved the mouse" in outcome.summary
    t = task(tmp_path, [{"thought": "x", "actions": [{"do": "click", "element": 0}]}])
    t.stop()
    assert t.run("x").status == "stopped" and t.executor.log == []


def test_budget(tmp_path):
    plans = [{"thought": f"{i}", "actions": [{"do": "click", "element": 0}]} for i in range(3)]
    t = task(tmp_path, plans)
    t.max_steps = 3
    # each step clicks, but the fake screen never changes: stuck after 3 identical looks
    assert t.run("x").status in ("budget", "stuck")


# ---------- the tool and modes ----------

def test_modes_auto_never_asks_approve_asks_guide_never_acts(tmp_path):
    settings = config.load_settings()
    services = {}
    made = []
    done = {"thought": "d", "actions": [], "done": True, "say": "ok"}
    tool = UseComputerTool(lambda: made.append(1) or task(tmp_path, [done, done]),
                           settings, services)
    assert tool.side_effect == "external" and current_mode(settings) == "auto"
    assert tool.confirmation_needed({"task": "x"}) is False
    result = tool.run(task="x")
    assert result.ok and "DONE: ok" in result.output and "desktop_stop" not in services
    state.set("desktop_mode", "approve")
    assert tool.confirmation_needed({"task": "x"}) is True
    state.set("desktop_mode", "guide")
    assert "Guide mode" in tool.run(task="x").output and len(made) == 1


def test_gives_up_after_a_second_refusal_instead_of_burning_the_budget(tmp_path):
    plans = [{"thought": "try", "actions": [{"do": "type", "text": "ls"}]}] * 10
    t = task(tmp_path, plans, target=Target(app_bundle="com.apple.Terminal", app_name="Terminal"))
    outcome = t.run("run ls")
    assert outcome.status == "refused" and "Terminal" in outcome.summary and len(outcome.steps) == 2


def test_a_busy_planner_is_retried_once(tmp_path):
    class Busy(Planner):
        calls = 0

        def chat(self, messages, tools=None):
            Busy.calls += 1
            if Busy.calls == 1:
                raise RuntimeError("Error code: 503 - high demand")
            return super().chat(messages, tools)
    t = DesktopTask(fake_observer(tmp_path), Executor(dry_run=True), Floors(),
                    Busy([{"thought": "d", "actions": [], "done": True, "say": "ok"}] * 2), lambda *a, **k: Target())
    import escanor.desktop.loop as loop_module
    original = loop_module.DesktopTask._ask
    loop_module.DesktopTask._ask = lambda self, m, text, image, retry_after=0: original(self, m, text, image, 0)
    try:
        assert t.run("x").status == "done" and Busy.calls == 3
    finally:
        loop_module.DesktopTask._ask = original


def test_never_acts_on_an_app_other_than_the_one_it_looked_at(tmp_path):
    """D-B7: Terminal was looked at, the Claude window came to the front, and 'ls' + Return went into the chat."""
    plans = [{"thought": "type", "actions": [{"do": "type", "text": "ls", "submit": True}]},
             {"thought": "stop", "actions": [], "blocked": "front app keeps changing"}]
    t = task(tmp_path, plans)                       # the fake observer looked at Calendar (com.apple.iCal)
    t.front_bundle = lambda: "com.anthropic.claudefordesktop"
    outcome = t.run("run ls in Terminal")
    assert t.executor.log == [] and "isn't in front any more" in t.planner.seen[1]
    assert outcome.status == "blocked"


def test_opening_an_app_ends_the_batch(tmp_path):
    plans = [{"thought": "open then type", "actions": [{"do": "open_app", "name": "Notes"}, {"do": "type", "text": "x"}]},
             {"thought": "done", "actions": [], "done": True, "say": "ok"}]
    t = task(tmp_path, plans)
    t.run("x")
    assert t.executor.log == [("open_app", "Notes")]          # the type waited for a fresh look


def test_done_before_any_action_must_be_confirmed(tmp_path):
    """D-B15: a weaker planner said 'I need to type milk' with done:true on step 1."""
    premature = {"thought": "I need to type milk into the field", "actions": [], "done": True, "say": "Added milk."}
    t = task(tmp_path, [premature, {"thought": "type it", "actions": [{"do": "click", "element": 0}]},
                        {"thought": "now done", "actions": [], "done": True, "say": "Added milk."}])
    outcome = t.run("add milk")
    assert outcome.status == "done" and t.executor.log and "no action has been taken yet" in t.planner.seen[1]
    t = task(tmp_path, [premature, premature])
    assert t.run("is dark mode on?").status == "done" and t.executor.log == []     # confirmed: nothing to do


def test_narrates_each_new_step_once_and_traces_it(tmp_path):
    said = []
    t = task(tmp_path, [{"thought": "a", "narrate": "Clicking   Today.\n", "actions": [{"do": "click", "element": 0}]},
                        {"thought": "d", "narrate": "Never said", "actions": [], "done": True, "say": "Done."}])
    t.narrate = said.append
    token = telemetry.current_trace.set("narr1")
    try:
        assert t.run("go to today").status == "done"
    finally:
        telemetry.current_trace.reset(token)
    t._say("narr1", "clicking today.")          # the same words again: not repeated
    assert said == ["Clicking Today."]          # tidied; the done step is silent
    spans = [i["name"] for i in telemetry.get_store().timeline("narr1") if i["kind"] == "narrate"]
    assert spans == said


def test_a_broken_speaker_never_breaks_the_task(tmp_path):
    t = task(tmp_path, [{"thought": "a", "narrate": "Clicking.", "actions": [{"do": "click", "element": 0}]},
                        {"thought": "b", "actions": [], "done": True, "say": "Done."}])
    t.narrate = lambda text: 1 / 0
    assert t.run("x").status == "done"
