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

    async def receive(self, message: dict) -> None:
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
