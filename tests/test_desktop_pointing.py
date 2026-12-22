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


# ---------- draw_on_screen ----------

class Sent:
    def __init__(self):
        self.messages = []

    def send_threadsafe(self, message):
        self.messages.append(message)
        return True


def test_drawing_shapes_become_polylines_and_text_in_screen_points():
    from escanor.desktop.overlay import revealed, shapes
    drawn = shapes([{"kind": "path", "points": [[0, 0], [50, 100]], "space": "percent", "color": "red"},
                    {"kind": "oval", "frame": [40, 40, 20, 20], "space": "percent"},
                    {"kind": "text", "at": [50, 10], "text": "Hello", "size": "large", "space": "percent"},
                    {"kind": "arrow", "points": [[10, 10], [200, 300]], "space": "global"}], (1000, 500))
    assert drawn[0]["points"] == [(0.0, 0.0), (500.0, 500.0)] and drawn[0]["color"] == (0.95, 0.2, 0.2)
    xs = [p[0] for p in drawn[1]["points"]]
    assert min(xs) == pytest.approx(400) and max(xs) == pytest.approx(600)        # 40%-60% of 1000 wide
    assert drawn[2] == {"kind": "text", "at": (500.0, 50.0), "text": "Hello", "size": 44, "color": (1.0, 0.69, 0.0)}
    assert drawn[3]["kind"] == "arrow" and drawn[3]["points"][-1] == (200.0, 300.0)
    assert revealed(0, 0.0) == 0 and revealed(0, 0.6) == 1 and revealed(2, 0.5) == 0      # stroked on one by one


def test_draw_on_screen_marks_elements_and_writes_text(tmp_path):
    from escanor.desktop.tools import DrawOnScreenTool
    observer = fake_observer(tmp_path)
    observer.observe()
    sensors = Sent()
    tool = DrawOnScreenTool(observer, sensors)
    from escanor.tools.base import READ
    assert tool.side_effect == READ                      # shows only: the gate never asks
    result = tool.run(shapes=[{"shape": "circle", "element": 0}, {"shape": "text", "text": "Click here", "element": 0},
                              {"shape": "text", "text": "Hi!", "at": [50, 20], "size": "huge", "color": "pink"},
                              {"shape": "path", "points": [[10, 10], [20, 20], [30, 10]], "closed": True},
                              {"shape": "circle", "element": 99}, {"shape": "wiggle"}], seconds=45)
    assert result.ok and "Drew 4 shape(s)" in result.output
    assert "no element 99" in result.output and "'wiggle'" in result.output
    message = sensors.messages[-1]
    assert message["type"] == "draw" and message["ttl"] == 45 and not message["keep"]
    kinds = [i["kind"] for i in message["items"]]
    assert kinds == ["oval", "text", "text", "path"]
    assert message["items"][0]["space"] == "global" and message["items"][2]["space"] == "percent"
    assert tool.run(clear=True).ok and sensors.messages[-1] == {"type": "clear"}
    assert not tool.run(shapes=[]).ok
    # D-B18: the model sent clear:true with its smiley -> only cleared, then said "here you go"
    assert tool.run(clear=True, shapes=[{"shape": "circle", "at": [50, 50], "size": 20}]).ok
    assert sensors.messages[-1]["type"] == "draw" and not sensors.messages[-1]["keep"]
    # D-B20: Groq rejected a whole smiley over one shape name outside the enum; synonyms are mapped instead
    assert "enum" not in str(tool.input_schema)
    result = tool.run(shapes=[{"shape": "ellipse", "at": [50, 50], "size": [20, 30]}, {"shape": "dot", "at": [45, 45]},
                              {"shape": "arc", "points": [[44, 55], [50, 58], [56, 55]]},
                              {"shape": "triangle", "points": [[1, 1], [2, 2], [3, 1]]}, "nonsense"])
    assert result.ok and "Drew 4 shape(s)" in result.output and "not a shape" in result.output
    items = sensors.messages[-1]["items"]
    assert [i["kind"] for i in items] == ["oval", "oval", "path", "path"] and items[1]["fill"] and items[3]["closed"]


def test_pictures_on_the_square_canvas_keep_their_shape_and_curves_are_smooth():
    """The first smiley: % of a wide screen squashed the face into an oval and the mouth was a zig-zag."""
    from escanor.desktop.overlay import shapes
    from escanor.desktop.tools import DrawOnScreenTool
    sensors = Sent()
    tool = DrawOnScreenTool(None, sensors)
    assert tool.run(canvas={"at": [50, 50], "size": 50}, shapes=[
        {"shape": "circle", "at": [50, 50], "size": [90, 90]}, {"shape": "dot", "at": [35, 38], "size": 9},
        {"shape": "path", "points": [[28, 62], [38, 74], [50, 78], [62, 74], [72, 62]]}]).ok
    message = sensors.messages[-1]
    assert message["ttl"] == 20                                        # gone in 20 s unless asked otherwise
    face, eye, mouth = shapes(message["items"], (1728, 1117))
    xs, ys = [p[0] for p in face["points"]], [p[1] for p in face["points"]]
    assert max(xs) - min(xs) == pytest.approx(max(ys) - min(ys))       # round on a 1728x1117 screen
    assert (max(xs) + min(xs)) / 2 == pytest.approx(864)               # centred
    assert eye["fill"] == "solid"
    assert len(mouth["points"]) > 20                                    # a curve, not 4 straight lines
