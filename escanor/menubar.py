"""
menubar.py

`escanor menubar` -- a sun in the macOS menu bar.

The icon shows what Escanor is doing (from the server's /api/status,
polled every second):

    ☀︎  idle (day)   ☾  idle (night)   ◉  listening   ◐  thinking   ✺  speaking   ◌  not running

Menu: open the HUD, stop talking, quiet for an hour, switch model, and
start/stop the Escanor server. If no server is running when the menubar
starts, it starts `escanor serve` itself (logs in ~/.escanor/logs/).
It only talks to 127.0.0.1, sending no Origin, so the server's
cross-site check lets it through.

It also draws Escanor's on-screen marks (desktop/overlay.py) and is the
server's line to the Mac's windows and devices: it connects to /ws/sensors
and draws the rings and status the server sends (server/sensors.py).

It also owns the global hotkeys ([hotkeys], hotkeys.py):
  ⌃⌥Space  hold to talk, let go to send (a tap just stops Escanor talking)
  ⌃⌥E      explain the selected text, or the file selected in Finder, in the HUD
  ⌃⌥Esc    stop: Escanor stops acting on your screen and stops talking
Requests go through one worker thread, in order, so a key-up can't
overtake its key-down and the menu never freezes on a slow call.
"""
from __future__ import annotations
import json
import queue
import subprocess
import threading
import sys
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

ICONS = {"idle_day": "☀︎", "idle_night": "☾", "listening": "◉", "thinking": "◐", "speaking": "✺", "offline": "◌"}


def icon_for(status: dict | None, now: datetime | None = None) -> str:
    if status is None:
        return ICONS["offline"]
    state = status.get("state", "idle")
    if state == "idle":
        hour = (now or datetime.now()).hour
        return ICONS["idle_day"] if 6 <= hour < 18 else ICONS["idle_night"]
    return ICONS.get(state, ICONS["idle_day"])


class Client:
    """Tiny HTTP client for the local server's control API."""

    def __init__(self, base_url: str, timeout: float = 0.6):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None, timeout: float | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(self.base_url + path, method=method, data=data, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
            return json.loads(response.read() or b"null")

    def status(self) -> dict | None:
        try:
            return self._call("GET", "/api/status")
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def post(self, path: str, body: dict | None = None, timeout: float | None = None) -> Any:
        try:
            return self._call("POST", path, body, timeout)
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read())
            except ValueError:
                return {"ok": False, "error": str(e)}
        except (urllib.error.URLError, OSError) as e:
            return {"ok": False, "error": str(e)}


def run(settings: dict, start_server: bool = True) -> None:
    try:
        import rumps
    except ImportError:
        raise RuntimeError("Install the menubar extra (`uv pip install -e '.[menubar]'`) for the menu-bar icon.")
    from urllib.parse import quote
    from . import config, selection
    from . import hotkeys as hk

    host, port = settings["server"]["host"], int(settings["server"]["port"])
    url = f"http://{host}:{port}"
    client = Client(url)
    logs = config.data_dir() / "logs"

    class EscanorBar(rumps.App):
        def __init__(self) -> None:
            super().__init__("Escanor", title=ICONS["offline"], quit_button=None)
            self.server: subprocess.Popen | None = None
            self.status_item = rumps.MenuItem("Escanor · starting…")
            self.quiet_item = rumps.MenuItem("Quiet for 1 hour", callback=self.toggle_quiet)
            self.server_item = rumps.MenuItem("Start Escanor", callback=self.toggle_server)
            self.voice_item = rumps.MenuItem("Switch voice", callback=self.switch_voice)
            self.camera = None
            self.watch_item = rumps.MenuItem("Presence & gestures (camera on)", callback=self.toggle_watch)
            self.live_item = rumps.MenuItem("Start video chat", callback=self.toggle_live)
            self.preview = None
            self.preview_manual = False          # opened by you (menubar / HUD), not by a photo or a live chat
            self.preview_item = rumps.MenuItem("Show camera", callback=lambda _s: self.set_preview(not self.preview_manual))
            self.jobs: queue.Queue = queue.Queue()
            threading.Thread(target=self._work, daemon=True).start()
            self.talking = False
            self.asked_accessibility = False
            self.keys = None
            models = rumps.MenuItem("Model")
            for alias, spec in settings["models"]["aliases"].items():
                if alias != "mock":
                    models.add(rumps.MenuItem(f"{alias} · {spec}", callback=self._switcher(alias)))
            self.menu = [
                self.status_item, None,
                rumps.MenuItem("Open Escanor", callback=self.open_hud, key="o"),
                rumps.MenuItem("Stop talking", callback=self.stop_talking),
                self.quiet_item, self.voice_item, models, self.watch_item, self.live_item, self.preview_item, None,
                *self._hotkey_rows(), None,
                self.server_item,
                rumps.MenuItem("Quit", callback=self.quit_all, key="q"),
            ]
            self.last: dict | None = None
            if start_server and client.status() is None:
                self.start_server()
            self.overlay = None
            try:
                from .desktop.overlay import Overlay
                self.overlay = Overlay()
            except Exception as e:  # noqa: BLE001 -- no pyobjc desktop extra: the rest still works
                print(f"overlay unavailable: {e}", flush=True)
            self.sensor_send = None
            threading.Thread(target=self._sensor_loop, daemon=True).start()
            from . import state as saved
            if saved.get("camera_watch", settings.get("camera", {}).get("watch", False)):
                self.toggle_watch(None, on=True)
            self._setup_hotkeys()
            rumps.Timer(self.refresh, 1).start()
            rumps.Timer(lambda _t: self.camera is not None and self._camera_event(self.camera.health()), 15).start()

        # ---- hotkeys ----
        def _hotkey_rows(self) -> list:
            rows = []
            for name, text in (("talk", "Hold {} to talk"), ("explain", "{} explains the selection")):
                try:
                    rows.append(rumps.MenuItem(text.format(hk.label(settings["hotkeys"][name]))))
                except (ValueError, KeyError):
                    pass
            return rows

        def _setup_hotkeys(self) -> None:
            keys = settings["hotkeys"]
            try:
                self.keys = hk.Hotkeys()
            except (OSError, RuntimeError) as e:
                rumps.notification("Escanor", "Hotkeys unavailable", str(e))
                return
            for combo, press, release in ((keys.get("talk"), self.talk_down, self.talk_up),
                                          (keys.get("explain"), None, self.explain),
                                          (keys.get("stop"), self.stop_everything, None)):
                if not combo:
                    continue
                try:
                    self.keys.register(combo, press, release)
                except (ValueError, RuntimeError) as e:
                    rumps.notification("Escanor", "Hotkey not set", str(e))

        # ---- the server's line to the overlay (and, later, the camera) ----
        def _sensor_loop(self) -> None:
            import json
            import os
            import time
            from PyObjCTools import AppHelper
            from websockets.sync.client import connect
            ws_url = f"ws://{host}:{port}/ws/sensors"
            while True:
                try:
                    with connect(ws_url, open_timeout=3) as ws:
                        windows = self.overlay.window_numbers() if self.overlay else []
                        ws.send(json.dumps({"type": "hello", "pid": os.getpid(), "windows": windows}))
                        self.sensor_send = lambda message: ws.send(json.dumps(message))
                        if self.camera is not None:     # events from before the link was up were dropped:
                            self._camera_event(self.camera.health())       # say where things stand now
                            if self.camera.presence.present is not None:
                                self._camera_event({"type": "presence", "state": "arrived" if self.camera.presence.present
                                                    else "left", "resync": True})
                        for raw in ws:
                            AppHelper.callAfter(self._on_sensor, json.loads(raw))
                except Exception:  # noqa: BLE001 -- server not up yet, or restarted: try again
                    pass
                self.sensor_send = None
                time.sleep(2)

        # ---- the camera (desktop/camera.py) ----
        def _camera(self):
            if self.camera is None:
                from .desktop.camera import Camera
                from .desktop.senses import Presence
                away = float(settings.get("camera", {}).get("away_after_seconds", 90))
                self.camera = Camera(config.data_dir() / "camera", self._camera_event, presence=Presence(away_after=away))
            return self.camera

        def _camera_event(self, event: dict) -> None:
            if self.sensor_send is not None:
                try:
                    self.sensor_send(event)
                except Exception:  # noqa: BLE001 -- server restarting: the event is dropped
                    pass

        def toggle_live(self, _sender) -> None:
            live = bool(self.last and (self.last.get("live") or {}).get("on"))
            self.jobs.put(lambda: self._check(client.post("/api/live/stop" if live else "/api/live/start", timeout=20),
                                              "Video chat"))

        # ---- the floating camera window (desktop/preview.py) ----
        def _show_preview(self, caption: str = "") -> None:
            try:
                session = self._camera().preview(True)
                if self.preview is None:
                    from .desktop.preview import CameraPreview
                    self.preview = CameraPreview()
                if session is not None:
                    self.preview.attach(session)
                self.preview.set_caption(caption)
                self.preview.show()
            except Exception as e:  # noqa: BLE001
                rumps.notification("Escanor", "Camera view unavailable", str(e))

        def _hide_preview(self, force: bool = False) -> None:
            live = self.camera is not None and self.camera.stream_fps > 0
            if self.preview is None or (not force and (self.preview_manual or live)):
                return
            self.preview.hide()
            if self.camera is not None:
                self.camera.preview(False)

        def set_preview(self, on: bool) -> None:
            self.preview_manual = on
            self.preview_item.state = on
            if on:
                self._show_preview()
            else:
                self._hide_preview(force=not (self.camera is not None and self.camera.stream_fps > 0))

        def _photo_with_countdown(self, request_id: str) -> None:
            """Show what the camera sees, count 3-2-1 so you can hold the thing up, then take the photo."""
            seconds = int(settings.get("camera", {}).get("photo_countdown", 3))
            if seconds <= 0:
                self._camera().photo(request_id)
                return
            self._show_preview("Hold it up for Escanor…")

            def snap() -> None:
                self._camera().photo(request_id, settle=0.05)
                self.preview.flash()
                from Foundation import NSTimer
                NSTimer.scheduledTimerWithTimeInterval_repeats_block_(2.5, False, lambda t: self._hide_preview())
            self.preview.countdown(seconds, snap)

        def toggle_watch(self, _sender, on: bool | None = None) -> None:
            from . import state as saved
            on = (not self.watch_item.state) if on is None else on
            try:
                self._camera().watch(on)
            except Exception as e:  # noqa: BLE001
                rumps.notification("Escanor", "Camera unavailable", str(e))
                return
            self.watch_item.state = on
            saved.set("camera_watch", on)

        def _on_sensor(self, message: dict) -> None:
            kind = message.get("type")
            if kind == "watch":
                self.toggle_watch(None, on=bool(message.get("on")))
                return
            if kind == "preview":
                self.set_preview(bool(message.get("on")))
                return
            if kind == "stream":
                try:
                    fps = float(message.get("fps", 0))
                    self._camera().stream(fps)
                    if fps > 0:
                        self._show_preview("● Live · video chat")
                    else:
                        self._hide_preview()
                except Exception as e:  # noqa: BLE001
                    rumps.notification("Escanor", "Camera unavailable", str(e))
                return
            if kind == "lab":
                try:
                    self._camera().record_lab(config.data_dir() / "logs" / "camera-lab.jsonl", float(message.get("seconds", 40)))
                except Exception as e:  # noqa: BLE001
                    rumps.notification("Escanor", "Camera lab failed", str(e))
                return
            if kind == "photo":
                try:
                    self._photo_with_countdown(str(message.get("id")))
                except Exception as e:  # noqa: BLE001
                    self._camera_event({"type": "photo_result", "id": message.get("id"), "error": str(e)})
                return
            if self.overlay is None:
                return
            if kind == "point":
                self.overlay.point(message["frame"], message.get("label", ""), float(message.get("ttl", 10)))
            elif kind == "status":
                self.overlay.status(message.get("text", ""))
            elif kind == "draw":
                self.overlay.draw(message.get("items") or [], float(message.get("ttl", 30)), bool(message.get("keep")))
            elif kind == "clear":
                self.overlay.clear()

        def stop_everything(self) -> None:
            """⌃⌥Esc: stop acting and talking, now."""
            if self.overlay is not None:
                self.overlay.clear()
            if self.sensor_send is not None:
                try:
                    self.sensor_send({"type": "stop"})
                except Exception:  # noqa: BLE001
                    pass
            self.jobs.put(lambda: client.post("/api/interrupt"))

        def _work(self) -> None:
            while True:
                job = self.jobs.get()
                try:
                    job()
                except Exception as e:  # noqa: BLE001 -- keep the worker alive
                    rumps.notification("Escanor", "Something went wrong", str(e))

        def _check(self, result, what: str) -> bool:
            if result and result.get("ok"):
                return True
            rumps.notification("Escanor", what, (result or {}).get("error", "Is Escanor running?"))
            return False

        def talk_down(self) -> None:
            if self.talking:
                return
            self.talking = True
            self.title = ICONS["listening"]
            if settings.get("camera", {}).get("view_while_talking", True):
                self._show_preview("● Listening…")        # see yourself while you talk to him
            self.jobs.put(lambda: self._check(client.post("/api/talk/start", timeout=5), "Couldn't start listening"))

        def talk_up(self) -> None:
            if not self.talking:
                return
            self.talking = False
            self.title = ICONS["thinking"]
            if self.camera is not None and self.camera.previewing:
                # what you were showing while you talked: kept a few seconds in case he looks (D-B17)
                import time as _time
                self.camera.photo(f"talk-{int(_time.time())}", settle=0.0)
            if self.preview is not None and self.preview.visible:
                from Foundation import NSTimer
                NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                    1.5, False, lambda t: None if self.talking else self._hide_preview())
            # transcribing can take a few seconds on a slow Mac
            self.jobs.put(lambda: self._check(client.post("/api/talk/stop", timeout=60), "Couldn't hear that"))

        def explain(self) -> None:
            self.jobs.put(self._explain)

        def _explain(self) -> None:
            trusted = selection.accessibility_trusted()
            if not trusted and not self.asked_accessibility:
                self.asked_accessibility = True
                selection.accessibility_trusted(prompt=True)
                rumps.notification("Escanor", "One-key explain needs Accessibility",
                                   "Allow it in System Settings. Until then, copy (⌘C) first, then press the key.")
            picked = selection.grab(selection.MacPasteboard(), selection.press_copy, lambda: trusted)
            if picked is None:
                rumps.notification("Escanor", "Nothing selected", "Select some text, or a file in Finder, first.")
                return
            result = client.post("/api/explain", {"text": picked.text, "path": picked.path}, timeout=5)
            if self._check(result, "Couldn't explain that") and result.get("viewers") == 0:
                webbrowser.open(url)   # the answer appears there

        # ---- server lifecycle ----
        def start_server(self) -> None:
            logs.mkdir(parents=True, exist_ok=True)
            log = (logs / "serve.log").open("a")
            self.server = subprocess.Popen([sys.executable, "-m", "escanor", "serve"], stdout=log, stderr=log,
                                           cwd=str(Path.home()))

        def stop_server(self) -> None:
            if self.server is not None:
                self.server.terminate()
                try:
                    self.server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.server.kill()
                self.server = None

        def toggle_server(self, _sender) -> None:
            if self.last is None and self.server is None:
                self.start_server()
            else:
                self.stop_server()

        # ---- actions ----
        def open_hud(self, _sender) -> None:
            webbrowser.open(url)

        def stop_talking(self, _sender) -> None:
            client.post("/api/interrupt")

        def toggle_quiet(self, _sender) -> None:
            quiet = bool(self.last and self.last.get("quiet_until"))
            result = client.post(f"/api/quiet?minutes={0 if quiet else 60}")
            if not result or not result.get("ok", False):
                rumps.notification("Escanor", "Couldn't change quiet mode", (result or {}).get("error", ""))

        def switch_voice(self, _sender) -> None:
            # loading the other voice takes a second or two: off the main thread
            self.jobs.put(lambda: self._check(client.post("/api/voice?choice=toggle", timeout=20),
                                              "Couldn't switch voice"))

        def _switcher(self, alias: str):
            def switch(_sender) -> None:
                result = client.post(f"/api/model?name={quote(alias)}")
                if not result or not result.get("ok"):
                    rumps.notification("Escanor", f"Couldn't switch to {alias}", (result or {}).get("error", ""))
            return switch

        def quit_all(self, _sender) -> None:
            if self.keys is not None:
                self.keys.close()
            self.stop_server()
            rumps.quit_application()

        # ---- polling ----
        def refresh(self, _timer) -> None:
            status = client.status()
            self.last = status
            self.title = ICONS["listening"] if self.talking else icon_for(status)
            if status is None:
                starting = self.server is not None and self.server.poll() is None
                self.status_item.title = "Escanor · starting…" if starting else "Escanor · not running"
                self.server_item.title = "Stop Escanor" if starting else "Start Escanor"
                return
            line = f"Escanor · {status['state']} · {status['model'].split(':', 1)[-1]}"
            if status.get("quiet_until"):
                line += f" · quiet until {status['quiet_until']}"
            self.status_item.title = line
            live = status.get("live") or {}
            self.live_item.title = "End video chat" if live.get("on") else "Start video chat"
            voice = status.get("voice") or {}
            if voice.get("available"):
                self.voice_item.title = f"Voice: {voice['label']}  →  switch to {voice['next_label']}"
            else:
                self.voice_item.title = "Switch voice (set [voice] alt_voice or [voice.more])"
            self.quiet_item.title = "Resume announcements" if status.get("quiet_until") else "Quiet for 1 hour"
            self.server_item.title = "Stop Escanor" if self.server is not None else "Escanor runs elsewhere"

    EscanorBar().run()
