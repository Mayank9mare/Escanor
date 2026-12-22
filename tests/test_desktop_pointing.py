"""Phase 2: the menubar link (/ws/sensors) and point_at."""
import pytest
from starlette.websockets import WebSocketDisconnect
from escanor.desktop.ax import Element
from escanor.desktop.overlay import Mark, glide, to_local
from escanor.desktop.tools import PointAtTool
from escanor.server.sensors import SensorHub
from tests.test_desktop_observe import fake_observer
from tests.test_server import _client


def test_overlay_geometry():
    # main screen 1728x1117; a frame at the top-left maps to the view's top-left (flipped view)
    assert to_local((10, 20, 50, 30), (0, 0, 1728, 1117), 1117) == (10, 20, 50, 30)
    # a second screen above the main one (Cocoa y = 1117): its top edge is Quartz y = -1080
    assert to_local((100, -1000, 40, 40), (0, 1117, 1920, 1080), 1117) == (100, 80, 40, 40)
    assert glide((0, 0), (100, 100), 1.0) == (100, 100) and glide((0, 0), (100, 0), 0)[0] == 0
    mark = Mark("point", ttl=3.0)
    assert mark.alpha(mark.born + 0.1) < 1.0                     # fading in
    assert mark.alpha(mark.born + 1.0) == 1.0                    # fully shown
    assert 0 < mark.alpha(mark.born + 2.8) < 1.0                 # fading out over the last 0.6 s
    assert mark.alpha(mark.born + 3.2) == 0.0


def test_sensor_link_is_local_programs_only(store):
    client, app, _ = _client(store, [])
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/sensors", headers={"origin": "http://127.0.0.1:8770"}) as ws:
            ws.receive_text()        # even Escanor's own page may not pose as the menubar


def test_point_at_reaches_the_menubar_and_stop_comes_back(store, tmp_path):
    client, app, _ = _client(store, [])
    sensors = app.services["sensors"]
    observer = fake_observer(tmp_path)
    observer.observe()
    tool = PointAtTool(observer, sensors)
    stopped = []
    app.services["desktop_stop"] = lambda: stopped.append(True)
    with client, client.websocket_connect("/ws/sensors") as ws:
        ws.send_json({"type": "hello", "pid": 4242, "windows": [7]})
        import time
        for _ in range(50):
            if sensors.connected:
                break
            time.sleep(0.02)
        assert 4242 in sensors.pids
        result = tool.run(element=0, note="Click Today")
        assert result.ok and 'Pointing at [0] Button "Today"' in result.output
        assert ws.receive_json() == {"type": "point", "frame": [10, 10, 50, 20], "label": "Click Today", "ttl": 12}
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "clear"}
    assert stopped == [True]


def test_point_at_without_a_look_or_overlay_explains(tmp_path):
    observer = fake_observer(tmp_path)
    assert "observe_screen first" in PointAtTool(observer, SensorHub()).run(element=0).output
    observer.observe()
    assert "no element 99" in PointAtTool(observer, SensorHub()).run(element=99).output
    assert "overlay isn't running" in PointAtTool(observer, SensorHub()).run(element=0).output
