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


def test_svg_pictures_are_cleaned_placed_on_a_square_and_drawn_first():
    """Free-form shapes made a 2-shape 'apple'; pictures are now an SVG the model writes, rendered by macOS."""
    from escanor.desktop.overlay import shapes
    from escanor.desktop.tools import DrawOnScreenTool, clean_svg
    nasty = ('```svg\n<svg viewBox="0 0 100 100"><script>alert(1)</script><image href="http://x/y.png"/>'
             '<circle cx="50" cy="50" r="40" fill="url(#g)" onclick="x()" style="fill:url(http://evil/a)"/>'
             '<a href="https://x"><rect/></a><use xlink:href="http://x#y"/></svg>\n```')
    svg, problem = clean_svg(nasty)
    assert not problem and svg.startswith('<svg xmlns="http://www.w3.org/2000/svg"') and svg.endswith("</svg>")
    for gone in ("script", "<image", "http://x", "http://evil", "https://x", "onclick", "<a ", "</a>", "<use"):
        assert gone not in svg
    assert "<rect/>" in svg                                              # a link's content stays, unwrapped
    assert 'fill="url(#g)"' in svg                                       # local gradients still work
    assert clean_svg("a red apple")[1] == "not an <svg>...</svg> drawing"

    sensors = Sent()
    tool = DrawOnScreenTool(None, sensors)
    result = tool.run(svg='<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="red"/></svg>',
                      canvas={"at": [25, 50], "size": 40}, shapes=[{"shape": "text", "text": "Apple", "at": [50, 95]}])
    assert result.ok and "Drew 2 shape(s)" in result.output
    items = sensors.messages[-1]["items"]
    assert items[0]["kind"] == "svg" and items[0]["canvas"] == [25.0, 50.0, 40.0]
    picture = shapes(items, (1728, 1117))[0]
    x, y, w, h = picture["frame"]
    assert w == pytest.approx(h) == pytest.approx(0.4 * 1117) and x + w / 2 == pytest.approx(0.25 * 1728)
    assert not tool.run(svg="just words").ok                              # nothing else to draw: says why


def test_pictures_come_from_the_illustrator_and_fall_back_when_it_is_busy():
    from escanor.desktop.artist import Artist
    from escanor.desktop.tools import DrawOnScreenTool
    from escanor.models.base import Model, ModelResponse

    class Busy(Model):
        name = "busy"

        def chat(self, messages, tools=None):
            raise RuntimeError("Error code: 503 - model overloaded")

    class Painter(Model):
        name = "painter"

        def __init__(self):
            self.asked = []

        def chat(self, messages, tools=None):
            self.asked.append(messages)
            return ModelResponse(text='Here:\n<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="red"/></svg>')

    painter = Painter()
    artist = Artist([lambda: (Busy(), "gemini:x"), lambda: (_ for _ in ()).throw(RuntimeError("no key")),
                     lambda: (painter, "groq:y")])
    sensors = Sent()
    result = DrawOnScreenTool(None, sensors, artist).run(picture="a red apple", canvas={"at": [70, 40], "size": 30})
    assert result.ok and "drawn by groq:y" in result.output
    assert "Draw a red apple." in painter.asked[0][-1]["content"] and "TRANSPARENT" in painter.asked[0][0]["content"]
    assert sensors.messages[0] == {"type": "status", "text": "Drawing a red apple…"}       # shown while he draws
    item = sensors.messages[-1]["items"][0]
    assert item["kind"] == "svg" and item["canvas"] == [70.0, 40.0, 30.0] and "<circle" in item["svg"]
    from escanor.desktop.overlay import to_global
    assert to_global((0, 0), "canvas", (1728, 1117), [80, 10, 30])[1] == 0.0       # top-right corner stays on screen
    # no illustrator works: says so, and the model can fall back to shapes
    nobody = DrawOnScreenTool(None, Sent(), Artist([lambda: (Busy(), "gemini:x")])).run(picture="a cat")
    assert not nobody.ok and "draw it with shapes instead" in nobody.output



def test_free_form_shapes_are_forgiving_about_what_the_model_leaves_out():
    """Live: the model sent a wave without "shape", then an arrow with only "at" -- both were dropped."""
    from escanor.desktop.tools import DrawOnScreenTool
    sensors = Sent()
    result = DrawOnScreenTool(None, sensors).run(shapes=[
        {"points": [[10, 50], [30, 40], [50, 60], [70, 40], [90, 50]], "color": "white"},   # no name: a path
        {"shape": "arrow", "at": [10, 10]},                                                  # point at the top left
        {"text": "Hi"}])
    assert result.ok and "Drew 3 shape(s)" in result.output and "Problems" not in result.output
    path, arrow, text = sensors.messages[-1]["items"]
    assert path["kind"] == "path" and path["smooth"] and text["kind"] == "text"
    (sx, sy), tip = arrow["points"]
    assert tip == [10.0, 10.0] and sx > 10 and sy > 10                  # comes in from the centre's side
