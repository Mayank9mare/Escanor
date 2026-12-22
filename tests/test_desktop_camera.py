"""Phase 4 wiring: photos through the menubar link, and what gestures do."""
import threading
import time
from PIL import Image
from escanor import telemetry
from escanor.desktop.tools import LookAtCameraTool
from escanor.models.base import ModelResponse, ToolCall
from escanor.server.sensors import SensorHub
from tests.test_desktop_observe import Eyes
from tests.test_server import SendTool, _client, _until


def wait_until(check, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not check():
        time.sleep(0.02)
    return check()


def test_look_at_camera_asks_the_menubar_for_a_photo_and_the_camera_model_answers(store, tmp_path):
    client, app, _ = _client(store, [])
    sensors = app.services["sensors"]
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (64, 48), "orange").save(photo)
    eyes = Eyes("An orange in your hand.")
    tool = LookAtCameraTool(sensors, lambda: (eyes, "gemini:x"))
    with client, client.websocket_connect("/ws/sensors") as ws:
        ws.send_json({"type": "hello", "pid": 1})
        assert wait_until(lambda: sensors.connected)
        box = {}
        worker = threading.Thread(target=lambda: box.update(result=tool.run(question="what am I holding?")))
        worker.start()
        request = ws.receive_json()
        assert request["type"] == "photo"
        ws.send_json({"type": "photo_result", "id": request["id"], "path": str(photo)})
        worker.join(5)
    result = box["result"]
    assert result.ok and "An orange in your hand." in result.output and result.data["image"] == str(photo)
    assert eyes.seen[0][1]["images"] == [str(photo)] and "what am I holding?" in eyes.seen[0][1]["content"]


def test_without_the_menubar_the_photo_fails_clearly():
    tool = LookAtCameraTool(SensorHub(), lambda: (Eyes("x"), "m"))
    assert "menubar isn't running" in tool.run().output


def test_thumbs_up_approves_the_waiting_question_and_open_palm_stops(store):
    script = [ModelResponse(tool_calls=[ToolCall("c1", "send_message", {"to": "mom"})]), ModelResponse(text="Sent.")]
    client, app, send_tool = _client(store, script)
    stopped = []
    app.services["desktop_stop"] = lambda: stopped.append(True)
    with client, client.websocket_connect("/ws?conversation=new") as page, client.websocket_connect("/ws/sensors") as menubar:
        page.receive_json()
        menubar.send_json({"type": "hello", "pid": 2})
        page.send_json({"type": "text", "text": "text mom"})
        _until(page, "confirm_request")
        menubar.send_json({"type": "gesture", "gesture": "thumbs_up"})
        _until(page, "done")
        stopped.clear()                       # (a new message also stops a running desktop task, by design)
        menubar.send_json({"type": "gesture", "gesture": "open_palm"})
        assert menubar.receive_json() == {"type": "clear"}
    assert send_tool.sent == 1 and stopped == [True]
    sources = [t["source"] for t in telemetry.get_store().recent_turns(10)]
    assert "camera" in sources                               # gestures show up on the Traces page


def test_gestures_are_muted_while_you_show_the_camera_something(store):
    """D-B10: holding an object up looked like an open palm and cancelled the answer."""
    client, app, _ = _client(store, [])
    sensors = app.services["sensors"]
    stopped = []
    app.services["desktop_stop"] = lambda: stopped.append(True)
    with client, client.websocket_connect("/ws/sensors") as menubar:
        menubar.send_json({"type": "hello", "pid": 3})
        assert wait_until(lambda: sensors.connected)
        import time as _time
        sensors.gestures_muted_until = _time.monotonic() + 30          # as request_photo sets it
        menubar.send_json({"type": "gesture", "gesture": "open_palm"})
        _time.sleep(0.2)
    assert stopped == []
    assert any("ignored" in t["text"] for t in telemetry.get_store().recent_turns(5))
