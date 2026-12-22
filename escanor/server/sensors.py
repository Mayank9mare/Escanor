"""
server/sensors.py

The server's line to the menubar (desktop-agent D2): the menubar owns the
Mac's native windows and devices -- the overlay, and in Phase 4 the camera
-- and connects to /ws/sensors when it starts.

  server -> menubar   {"type": "point", "frame": [x, y, w, h], "label", "ttl"}
                      {"type": "status", "text"} · {"type": "clear"}
                      {"type": "photo", "id"} (Phase 4)
  menubar -> server   {"type": "hello", "pid", "windows": [ids]}
                      {"type": "stop"}  (⌃⌥Esc)
                      events: presence, gestures, photo results (Phase 4)

Local only, and only from a program, not a web page (no Origin): a site
must not be able to draw on your screen or pose as your camera. The
menubar's pid joins the capture exclusions, so the overlay is never in a
screenshot even when the server wasn't started by this menubar.
"""
from __future__ import annotations
import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

Handler = Callable[[dict], Awaitable[None] | None]


class SensorHub:
    def __init__(self) -> None:
        self._photos: dict[str, "concurrent.futures.Future"] = {}
        self.camera: dict = {}            # the menubar camera's latest health report
        self.gestures_muted_until = 0.0   # time.monotonic(): while you show the camera something
        self.talk_photo: tuple[str, float] | None = None   # (path, monotonic): snapped as you let go of the talk key
        self._clients: list[Callable[[dict], Awaitable[None]]] = []
        self.pids: set[int] = set()
        self.handlers: dict[str, list[Handler]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    @property
    def connected(self) -> bool:
        return bool(self._clients)

    def on(self, kind: str, handler: Handler) -> None:
        self.handlers.setdefault(kind, []).append(handler)

    def join(self, send: Callable[[dict], Awaitable[None]], hello: dict) -> None:
        self.loop = asyncio.get_running_loop()
        self._clients.append(send)
        if isinstance(hello.get("pid"), int):
            self.pids.add(hello["pid"])

    def leave(self, send, hello: dict) -> None:
        if send in self._clients:
            self._clients.remove(send)
        self.pids.discard(hello.get("pid"))

    async def send(self, message: dict) -> bool:
        """To the menubar(s). False if none is connected."""
        delivered = False
        for client in list(self._clients):
            try:
                await client(message)
                delivered = True
            except Exception:  # noqa: BLE001 -- a menubar that just quit
                pass
        return delivered

    def send_threadsafe(self, message: dict, timeout: float = 2.0) -> bool:
        """From a tool's worker thread."""
        if self.loop is None or not self._clients:
            return False
        try:
            return asyncio.run_coroutine_threadsafe(self.send(message), self.loop).result(timeout)
        except Exception:  # noqa: BLE001
            return False

    def request_photo(self, timeout: float = 14.0) -> dict:
        """Ask the menubar's camera for one photo (from a tool's thread; the menubar shows
        the camera window with a 3-2-1 countdown first, so the timeout allows for that). Returns
        {"path"} or {"error"}."""
        import concurrent.futures
        import time
        import uuid
        # Holding something up to the camera looks like an open palm (= stop): mute gestures while you show it.
        self.gestures_muted_until = time.monotonic() + timeout + 15
        request_id = uuid.uuid4().hex[:10]
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._photos[request_id] = future
        try:
            if not self.send_threadsafe({"type": "photo", "id": request_id}):
                return {"error": "the menubar isn't running (start Escanor with `open -a Escanor`)"}
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            return {"error": f"no photo within {timeout:.0f} s"}
        finally:
            self._photos.pop(request_id, None)
            self.gestures_muted_until = time.monotonic() + 15

    def gestures_muted(self) -> bool:
        import time
        return time.monotonic() < self.gestures_muted_until

    def recent_talk_photo(self, max_age: float = 20.0) -> str | None:
        """The photo snapped when you let go of the talk key, if it's fresh: what you were showing
        while you spoke ("what am I showing?"), better than a new photo seconds later."""
        import time
        if self.talk_photo and time.monotonic() - self.talk_photo[1] <= max_age:
            path, self.talk_photo = self.talk_photo[0], None      # use it once
            from pathlib import Path
            kept = Path(path).with_name(Path(path).name.replace("talk-", "photo-", 1))
            try:
                Path(path).rename(kept)          # looked at: keep it like any photo (its trace shows it)
                return str(kept)
            except OSError:
                return path
        return None

    def photo_result(self, message: dict) -> None:
        if str(message.get("id", "")).startswith("talk-") and message.get("path"):
            import time
            self.talk_photo = (message["path"], time.monotonic())
            return
        future = self._photos.get(str(message.get("id")))
        if future is not None and not future.done():
            future.set_result(message)

    async def receive(self, message: dict) -> None:
        if message.get("type") == "photo_result":
            self.photo_result(message)
            return
        if message.get("type") == "camera_status":
            self.camera = {k: v for k, v in message.items() if k != "type"}
            return
        for handler in self.handlers.get(message.get("type", ""), []):
            try:
                result = handler(message)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # noqa: BLE001 -- one bad handler mustn't drop the menubar
                log.exception("sensor handler for %s failed", message.get("type"))


def decode(text: str) -> dict:
    try:
        message = json.loads(text)
    except ValueError:
        return {}
    return message if isinstance(message, dict) else {}


def frame_of(element: Any) -> list[float]:
    return [round(v, 1) for v in element.frame]
