"""
live/manager.py

Starts and stops the one live video chat (live/session.py) inside the
server: the mic loop, the camera stream (via the menubar), Escanor's voice,
tools through the usual permission gate, and the transcript written into the
current conversation so the HUD shows it.

[live] max_minutes caps a session, daily_minutes caps a day (counted in
~/.escanor/state.json); a chat can't start without the Gemini key or with
the day's minutes used.
"""
from __future__ import annotations
import asyncio
import logging
import time
from datetime import date
from typing import Callable
from .. import config, state, telemetry
from ..models.base import ModelResponse, ToolCall
from .session import LiveSession

log = logging.getLogger(__name__)


class LiveManager:
    def __init__(self, app, hub, local_audio, sensors, open_mic, confirmer_for: Callable, settings: dict):
        self.app, self.hub, self.audio, self.sensors = app, hub, local_audio, sensors
        self.open_mic, self.confirmer_for, self.settings = open_mic, confirmer_for, settings
        self.session: LiveSession | None = None
        self._task: asyncio.Task | None = None
        self._mic_task: asyncio.Task | None = None
        self.held = False          # [live] turn_taking = "hold": ⌃⌥Space is down (D-B14)

    @property
    def on(self) -> bool:
        return self._task is not None and not self._task.done()

    def minutes_today(self) -> float:
        return float(state.get(f"live_minutes_{date.today().isoformat()}", 0.0))

    def status(self) -> dict:
        s = self.session
        return {"on": self.on, "minutes_today": round(self.minutes_today(), 1),
                **({"exchanges": s.stats.exchanges, "frames": s.stats.frames, "audio_chunks": s.stats.audio_chunks,
                    "audio_dropped": s.stats.audio_dropped, "received": s.stats.received, "mic_error": s.stats.mic_error,
                    "trace": s.trace} if s and self.on else {})}

    async def start(self) -> str:
        if self.on:
            return "A video chat is already on."
        live = self.settings.get("live", {})
        if self.minutes_today() >= float(live.get("daily_minutes", 60)):
            return f"Today's video-chat time ({live.get('daily_minutes', 60)} min) is used up."
        key = config.get_api_key("gemini")
        if not key:
            return "Video chat needs GEMINI_API_KEY."
        if self.audio is None:
            return "Video chat needs the voice (this server runs without it)."
        spec = self.settings["vision"]["live_model"]
        model = spec.split(":", 1)[1] if spec.startswith("gemini:") else spec
        conversation = self.hub.session("latest")
        confirmer = self.confirmer_for(conversation)
        agent = self.app.agent

        async def run_tool(call: ToolCall) -> str:
            token = telemetry.current_trace.set(self.session.trace)
            try:
                result = await agent.gate.dispatch(call, agent.tools, confirmer, conversation)
            finally:
                telemetry.current_trace.reset(token)
            return result.output

        async def on_text(heard: str, said: str) -> None:
            if heard:
                conversation.append_user(heard)
                await self.hub.broadcast(conversation.id, {"type": "user", "text": heard})
            if said:
                conversation.append_assistant(ModelResponse(text=said), f"gemini:{model}")
                await self.hub.broadcast(conversation.id, {"type": "text", "text": said})
                await self.hub.broadcast(conversation.id, {"type": "done", "stop_reason": "end_turn"})

        self.session = LiveSession(
            model=model, api_key=key, say=lambda text: self.audio.say(text), interrupt_speech=self.audio.interrupt,
            speaking=lambda: self.audio.speaking, run_tool=run_tool, tool_schemas=agent.tools.schemas(),
            on_text=on_text, max_minutes=float(live.get("max_minutes", 15)),
            persona_style=self.settings["persona"]["style"])
        self.sensors.on("frame", self._frame)
        await self.sensors.send({"type": "stream", "fps": float(live.get("video_fps", 1))})
        self._mic_task = asyncio.ensure_future(self._mic())
        self._task = asyncio.ensure_future(self._run())
        return "Video chat started: I can hear and see you. Say goodbye, or press ⌃⌥Esc, to end it."

    async def _run(self) -> None:
        started = time.time()
        try:
            await self.session.run()
        except Exception as e:  # noqa: BLE001
            log.warning("live session ended: %s", e)
            self.session.ended_because = self.session.ended_because or str(e)
        finally:
            used = (time.time() - started) / 60
            state.set(f"live_minutes_{date.today().isoformat()}", round(self.minutes_today() + used, 2))
            if self._mic_task is not None:
                self._mic_task.cancel()
            await self.sensors.send({"type": "stream", "fps": 0})
            handlers = self.sensors.handlers.get("frame", [])
            if self._frame in handlers:
                handlers.remove(self._frame)

    @property
    def hold_mode(self) -> bool:
        return self.settings.get("live", {}).get("turn_taking", "auto") == "hold"

    def hold(self, down: bool) -> None:
        """Hold-to-talk during a live chat: only what you say while holding is sent."""
        if self.session is None or not self.on or down == self.held:
            return
        self.held = down
        if self.audio is not None and down:
            self.audio.interrupt()         # talking over Escanor: he stops
        self.session.activity(down)

    async def _mic(self) -> None:
        try:
            mic = self.open_mic()
        except Exception as e:  # noqa: BLE001 -- say so; a silent mic looks like Gemini ignoring you
            log.warning("live chat: no microphone: %s", e)
            if self.session is not None:
                self.session.stats.mic_error = str(e)[:200]
            return
        from ..voice.listen import FRAME, RATE, EnergyVAD
        vad, talking, quiet, pre_roll = EnergyVAD(), False, 0.0, []
        seconds = FRAME / RATE
        try:
            async for frame in mic:
                session = self.session
                if session is None:
                    continue
                if self.audio is not None and self.audio.speaking and not self.held:
                    if talking:               # never leave a turn open while Escanor talks
                        session.activity(False)
                        talking = False
                    pre_roll.clear()
                    continue
                pcm = frame.astype("<i2").tobytes()
                if self.hold_mode:                  # only while ⌃⌥Space is held: nobody else gets through
                    if self.held:
                        session.add_audio(pcm)
                    continue
                speech = vad.is_speech(frame)
                if not talking:
                    pre_roll = (pre_roll + [pcm])[-4:]         # keep the start of the first word
                    if speech:
                        talking, quiet = True, 0.0
                        session.activity(True)
                        for chunk in pre_roll:
                            session.add_audio(chunk)
                        pre_roll = []
                    continue
                session.add_audio(pcm)
                quiet = 0.0 if speech else quiet + seconds
                if quiet >= 0.8:                               # you've finished: Gemini may answer
                    session.activity(False)
                    talking = False
        except Exception as e:  # noqa: BLE001
            log.warning("live chat: microphone failed: %s", e)
            if self.session is not None:
                self.session.stats.mic_error = str(e)[:200]
        finally:
            mic.close()

    def _frame(self, message: dict) -> None:
        import base64
        if self.session is not None and message.get("jpeg"):
            try:
                self.session.add_frame(base64.b64decode(message["jpeg"]))
            except ValueError:
                pass

    async def stop(self, reason: str = "you ended it") -> str:
        if not self.on:
            return "No video chat is on."
        self.session.stop(reason)
        try:
            await asyncio.wait_for(self._task, 10)
        except (asyncio.TimeoutError, Exception):  # noqa: BLE001
            pass
        s = self.session.stats
        return f"Video chat ended ({s.exchanges} exchanges)."
