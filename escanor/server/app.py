"""
server/app.py

`escanor serve`: the web UI and its WebSocket, on 127.0.0.1 only (a phone
reaches it through Tailscale, paired by token: server/remote.py).

One WebSocket per browser tab carries a conversation:

  browser -> server                        server -> browser
  {type: "text", text}                     {type: "hello", conversation, model, history, speech}
  {type: "audio", data: <base64 WAV>}      {type: "user", text}          (transcript)
  {type: "interrupt"}                      {type: "text", text}          (reply fragment)
  {type: "confirm", id, approved}          {type: "tool_started" / "tool_finished", ...}
  {type: "model", name}                    {type: "confirm_request", id, summary}
                                           {type: "done", stop_reason} / {type: "error", message}
                                           {type: "model_switched", model}
                                           {type: "speaking", on} / {type: "audio", data} / {type: "stop_audio"}
                                           {type: "listening", on}       (push-to-talk on the Mac)

Turns also start on the Mac itself (the menubar's hotkeys, server/desk.py);
their events go to every page showing that conversation (server/hub.py).

Speech output ("speech" query parameter) -- replies to voice input are
spoken; typed messages too with speak_typed=1:
  local   -- played on the Mac through the shared AudioOut (default)
  browser -- WAVs sent to the page (the default on a phone)
  off     -- text only

Sending a new message (or pressing the mic) while Escanor is talking
interrupts it: the running turn is cancelled and speech stops.
"""
from __future__ import annotations
import asyncio
import base64
import itertools
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any
# Module-level on purpose: with `from __future__ import annotations`, FastAPI
# resolves the `ws: WebSocket` annotation by name from module globals. Imported
# inside create_server(), it was unresolvable and FastAPI treated `ws` as a
# required query parameter, rejecting every connection (B12).
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from ..app import Escanor, build_model
from ..core.persona import line
from ..core.events import Error, ModelSwitched, TextDelta, ToolFinished, ToolStarted, TurnDone
from ..core.session import Session, SessionStore
from ..models.base import ToolCall
from ..voice.audio_out import CONFIRM, AudioOut
from ..voice.conversation import VoiceConfirmer, speak_turn
from ..voice.envelope import STEP, wav_envelope
from ..voice.ptt import PushToTalk, default_mic, hear_once
from ..voice.web_player import WebSocketPlayer
from .. import telemetry
from . import remote
from .desk import DeskConfirmer, display_text, explain_prompt
from .hub import Hub, Viewer
from .remote import origin_allowed  # noqa: F401 -- re-exported; tests and older imports use it here

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"

# What a paired phone may use besides the page and the WebSocket. The Mac's
# own controls (mic, hotkeys, menubar) stay local-only.
REMOTE_API = {"/api/models", "/api/persona", "/api/voice"}


def _history(session: Session) -> list[dict]:
    out = []
    for m in session.messages:
        if m["role"] == "user":
            out.append({"role": "user", "text": display_text(m["content"])})
        elif m["role"] == "assistant" and m.get("content"):
            out.append({"role": "assistant", "text": m["content"]})
    return out


class WebConfirmer:
    """Shows a confirm dialog in the page (and says the question aloud)."""

    def __init__(self, send, audio: AudioOut | None):
        self._send = send
        self._audio = audio
        self._ids = itertools.count(1)
        self.pending: dict[int, asyncio.Future] = {}

    async def confirm(self, call: ToolCall, summary: str) -> bool:
        request_id = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        await self._send({"type": "confirm_request", "id": request_id, "summary": summary})
        if self._audio is not None:
            self._audio.say(line("confirm", summary=summary), CONFIRM)
        try:
            return await future
        finally:
            self.pending.pop(request_id, None)

    def answer(self, request_id: int, approved: bool) -> None:
        future = self.pending.get(request_id)
        if future is not None and not future.done():
            future.set_result(bool(approved))


def _event_message(event) -> dict | None:
    if isinstance(event, TextDelta):
        return {"type": "text", "text": event.text}
    if isinstance(event, ToolStarted):
        return {"type": "tool_started", "name": event.call.name, "arguments": event.call.arguments}
    if isinstance(event, ToolFinished):
        return {"type": "tool_finished", "name": event.call.name, "ok": event.result.ok,
                "output": event.result.output[:500]}
    if isinstance(event, TurnDone):
        return {"type": "done", "stop_reason": event.stop_reason, "usage": event.usage}
    if isinstance(event, ModelSwitched):
        return {"type": "model_switched", "model": event.model_spec}
    if isinstance(event, Error):
        return {"type": "error", "message": event.message}
    return None


def _desktop_mode() -> str | None:
    try:
        from ..desktop.tools import current_mode
        from .. import config
        return current_mode(config.load_settings())
    except Exception:  # noqa: BLE001
        return None


def create_server(app: Escanor, store: SessionStore, speech: Any | None, local_audio: AudioOut | None,
                  open_mic=default_mic):
    """`speech` has transcribe(wav)->str and synthesize(text)->wav (SpeechEngine),
    or None for a text-only server. `local_audio` speaks on this Mac.
    `open_mic` opens the Mac's microphone (for push-to-talk)."""
    web = FastAPI(title="Escanor")
    web.mount("/static", StaticFiles(directory=STATIC), name="static")
    hub = Hub(store)
    web.state.hub = hub
    sensors = app.services.get("sensors")
    if sensors is None:
        from .sensors import SensorHub
        sensors = app.services["sensors"] = SensorHub()
    web.state.sensors = sensors

    async def stop_everything(_message: dict) -> None:
        """⌃⌥Esc (or an open palm): stop acting, stop talking, end the turn and any video chat."""
        stopper = app.services.get("desktop_stop")
        if stopper is not None:
            stopper()
        live_chat = app.services.get("live")
        if live_chat is not None and live_chat.on:
            await live_chat.stop("stopped (⌃⌥Esc or palm)")
        if local_audio is not None:
            local_audio.interrupt()
        latest = store.latest_id()
        if latest is not None:
            await hub.cancel(latest)
        await sensors.send({"type": "clear"})
    sensors.on("stop", stop_everything)

    def schedule(message: dict) -> None:
        asyncio.get_running_loop().create_task(hub.broadcast_local(message))

    # ---- narration while he works on the screen (desktop/loop.py, from a worker thread) ----
    server_loop: dict = {}       # set by the first request (the access middleware below)

    if local_audio is not None:
        from ..voice.audio_out import TIMER
        narrating: dict = {"last": None}

        def narrate(text: str) -> None:
            """Speak a few words below replies and confirmations; if the last one is still playing or
            queued, this one is skipped -- he's moved on, and a backlog of old steps would only lag."""
            loop = server_loop.get("loop") or sensors.loop
            if loop is None or loop.is_closed():
                return

            def start() -> None:
                last = narrating["last"]
                if last is not None and not last.done():
                    return
                narrating["last"] = local_audio.say(text, TIMER)
            loop.call_soon_threadsafe(start)
        app.services["narrate"] = narrate

    if local_audio is not None:  # one speaker on the Mac: every local page sees it talk
        local_audio.on_speaking = lambda on: schedule({"type": "speaking", "on": on})
        local_audio.on_play = lambda wav: schedule({"type": "envelope", "step": STEP, "values": wav_envelope(wav)})

    # ---- access: this Mac, or a paired device; never another site's page ----

    @web.middleware("http")
    async def guard(request: Request, call_next):
        server_loop.setdefault("loop", asyncio.get_running_loop())
        headers = request.headers
        local = remote.is_local(headers)
        if not local:
            token = remote.load_token()
            if token is None:
                return JSONResponse({"error": "remote access is off (run `escanor pair` on the Mac)"}, status_code=403)
            if request.url.path == "/" and remote.token_matches(request.query_params.get("pair"), token):
                response = RedirectResponse("/", status_code=303)   # drop the token from the address bar
                response.set_cookie(remote.COOKIE, token, max_age=remote.COOKIE_MAX_AGE, httponly=True,
                                    samesite="strict", secure=remote.is_https(headers, request.url.scheme))
                return response
            if not remote.token_matches(request.cookies.get(remote.COOKIE), token):
                return HTMLResponse(remote.PAIR_PAGE, status_code=401)
            if request.url.path == "/traces" or request.url.path.startswith("/sandbox") or (request.url.path.startswith("/api/")
                                                 and request.url.path not in REMOTE_API):
                return JSONResponse({"error": "only available on the Mac"}, status_code=403)
        if request.method != "GET" and not origin_allowed(headers.get("origin"), remote.request_host(headers),
                                                         remote_ok=not local):
            return JSONResponse({"error": "cross-site request refused"}, status_code=403)
        return await call_next(request)

    def websocket_allowed(ws: WebSocket) -> bool:
        local = remote.is_local(ws.headers)
        if not local and not remote.token_matches(ws.cookies.get(remote.COOKIE), remote.load_token()):
            return False
        return origin_allowed(ws.headers.get("origin"), remote.request_host(ws.headers), remote_ok=not local)

    # ---- pages ----

    @web.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @web.get("/traces")
    def traces_page() -> FileResponse:
        return FileResponse(STATIC / "traces.html")

    @web.get("/api/traces")
    def traces(limit: int = 40) -> JSONResponse:
        return JSONResponse(telemetry.get_store().recent_turns(max(1, min(limit, 200))))

    @web.get("/api/traces/image")
    def trace_image(path: str):
        """A numbered screenshot from a look (Traces page). Only files in Escanor's screens folder.
        Registered before /api/traces/{trace_id}, which would otherwise take "image" as an id."""
        from .. import config
        folder = (config.data_dir() / "screens").resolve()
        target = Path(path).resolve()
        if not target.is_relative_to(folder) or not target.is_file():
            return JSONResponse({"error": "not a screenshot"}, status_code=404)
        return FileResponse(target)

    @web.get("/api/traces/{trace_id}")
    def trace(trace_id: str) -> JSONResponse:
        store = telemetry.get_store()
        turn = store.turn(trace_id)
        return JSONResponse({"turn": turn, "timeline": store.timeline(turn["trace_id"]) if turn else []})

    @web.get("/manifest.webmanifest")
    def manifest(request: Request) -> JSONResponse:
        # A home-screen app on iOS keeps its own cookies, apart from Safari's: its
        # start URL carries the pairing so it pairs itself on first launch.
        token = remote.load_token()
        start = f"/?pair={token}" if token and not remote.is_local(request.headers) else "/"
        return JSONResponse({
            "name": "Escanor", "short_name": "Escanor", "start_url": start, "display": "standalone",
            "background_color": "#0c0703", "theme_color": "#0c0703",
            "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }, media_type="application/manifest+json")

    # ---- practice pages for Escanor's hands (sandbox.py; this Mac only) ----

    @web.get("/sandbox/{name}")
    def sandbox_page(name: str):
        from .sandbox import PAGES
        if name == "results":
            from .sandbox import RESULTS
            return JSONResponse(RESULTS)
        if name not in PAGES:
            return JSONResponse({"error": "no such page"}, status_code=404)
        return HTMLResponse(PAGES[name])

    @web.post("/sandbox/result")
    async def sandbox_result(request: Request) -> JSONResponse:
        from .sandbox import record
        try:
            record(await request.json())
        except ValueError:
            return JSONResponse({"ok": False}, status_code=400)
        return JSONResponse({"ok": True})

    @web.post("/api/desktop/task")
    async def desktop_task(request: Request) -> JSONResponse:
        """Run one use_computer task directly (escanor eval --desktop), traced as a turn."""
        import time as _time
        body = await request.json()
        tool = app.agent.tools.get("use_computer")
        if tool is None:
            return JSONResponse({"ok": False, "error": "desktop is off"}, status_code=409)
        trace = telemetry.new_trace_id()
        started, clock = _time.time(), _time.monotonic()

        def run_it():
            token = telemetry.current_trace.set(trace)
            try:
                return tool.run(task=str(body.get("task", "")), model=body.get("model") or None)
            finally:
                telemetry.current_trace.reset(token)
        result = await asyncio.to_thread(run_it)
        calls = [i for i in telemetry.get_store().timeline(trace) if i["kind"] == "model"]
        telemetry.record_turn({"trace_id": trace, "started_at": telemetry._iso(started), "source": "desktop-eval",
                               "model": body.get("model") or app.settings["vision"]["screen_model"],
                               "text": str(body.get("task", ""))[:300],
                               "duration_ms": (_time.monotonic() - clock) * 1000, "steps": len(calls), "tools": 1,
                               "input_tokens": sum(c["detail"].get("in") or 0 for c in calls),
                               "output_tokens": sum(c["detail"].get("out") or 0 for c in calls),
                               "outcome": "stop" if result.ok else "error"})
        return JSONResponse({"ok": result.ok, "output": result.output, "trace": trace})

    @web.get("/api/persona")
    def persona() -> JSONResponse:
        return JSONResponse({"style": app.settings["persona"]["style"]})

    # ---- the voice switch (HUD button, menubar) ----

    def voice_info() -> dict:
        if speech is None or not hasattr(speech, "voices"):
            return {"available": False}
        names = list(speech.voices)
        following = names[(names.index(speech.current) + 1) % len(names)]
        return {"available": len(names) > 1, "current": speech.current, "label": speech.label(),
                "next": following, "next_label": speech.label(following),
                "voices": {name: speech.label(name) for name in names}}

    @web.get("/api/voice")
    def get_voice() -> JSONResponse:
        return JSONResponse(voice_info())

    @web.post("/api/voice")
    async def set_voice(choice: str = "toggle") -> JSONResponse:
        if speech is None or not hasattr(speech, "use"):
            return JSONResponse({"ok": False, "error": "voice is off on this server"}, status_code=409)
        try:
            name = await asyncio.to_thread(speech.use, choice)   # may load a voice model (a second or two)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        from .. import state
        state.set("voice", name)
        if local_audio is not None:
            local_audio.interrupt()
            local_audio.say(line("voice_switched"))   # a taste of the new voice
        return JSONResponse({"ok": True, **voice_info()})

    @web.get("/api/models")
    def models() -> JSONResponse:
        return JSONResponse({"current": app.agent.model_spec, "aliases": app.settings["models"]["aliases"]})

    # ---- one turn, wherever it came from ----

    async def run(session: Session, text: str, speaker: AudioOut | None, confirmer,
                  source: str = "hud", trace: str | None = None) -> None:
        async def sink(event) -> None:
            message = _event_message(event)
            if message:
                await hub.broadcast(session.id, message)
        try:
            await speak_turn(app.agent, session, text, speaker, confirmer, sink,
                             patience=float(app.settings["voice"].get("defer_after_seconds", 0)) or None,
                             source=source, trace_id=trace)
        except asyncio.CancelledError:
            await hub.broadcast(session.id, {"type": "done", "stop_reason": "interrupted"})
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("turn failed")
            await hub.broadcast(session.id, {"type": "error", "message": str(e)})

    # ---- the Mac's controls: menubar and hotkeys (local only) ----

    talk = PushToTalk(open_mic)
    talk_state = {"listening": False}

    async def voice_confirm(call: ToolCall, summary: str) -> bool:
        listen = lambda: hear_once(open_mic, speech.transcribe)  # noqa: E731
        return await VoiceConfirmer(local_audio, listen).confirm(call, summary)

    def desk_confirmer(session: Session) -> DeskConfirmer:
        voice = voice_confirm if (speech is not None and local_audio is not None) else None
        return DeskConfirmer(hub, session.id, voice)

    @web.get("/api/status")
    def status() -> JSONResponse:
        proactive = app.services.get("proactive")
        dj = app.services.get("dj")
        paused = getattr(proactive, "paused_until", None)
        speaking = bool(local_audio is not None and local_audio.speaking)
        state = ("listening" if talk.recording else "speaking" if speaking
                 else "thinking" if hub.busy else "idle")
        return JSONResponse({
            "state": state, "model": app.agent.model_spec,
            "quiet_until": paused.strftime("%H:%M") if paused and paused > datetime.now() else None,
            "dj": dj.status() if dj is not None else None,
            "voice": voice_info(),
            "overlay": sensors.connected,
            "desktop_mode": _desktop_mode(),
            "live": app.services["live"].status() if app.services.get("live") else None,
            "camera": sensors.camera or None,
        })

    def stop_desktop() -> None:
        stopper = app.services.get("desktop_stop")
        if stopper is not None:
            stopper()

    @web.post("/api/desktop/mode")
    def desktop_mode(mode: str) -> JSONResponse:
        from ..desktop.tools import MODES
        from .. import state
        if mode not in MODES:
            return JSONResponse({"ok": False, "error": f"mode must be one of {', '.join(MODES)}"}, status_code=400)
        state.set("desktop_mode", mode)
        return JSONResponse({"ok": True, "mode": mode})

    @web.post("/api/camera/watch")
    async def camera_watch(on: bool) -> JSONResponse:
        """Presence & gestures on/off (the menubar runs the camera)."""
        ok = await sensors.send({"type": "watch", "on": on})
        return JSONResponse({"ok": ok, **({} if ok else {"error": "the menubar isn't running"})}, status_code=200 if ok else 409)

    @web.post("/api/camera/preview")
    async def camera_preview(on: bool) -> JSONResponse:
        """The floating camera window on/off (the menubar draws it)."""
        ok = await sensors.send({"type": "preview", "on": on})
        return JSONResponse({"ok": ok, **({} if ok else {"error": "the menubar isn't running"})}, status_code=200 if ok else 409)

    @web.post("/api/camera/lab")
    async def camera_lab(seconds: float = 40) -> JSONResponse:
        """Tuning: the menubar logs per-frame face counts and hand joints (numbers, no images)."""
        ok = await sensors.send({"type": "lab", "seconds": seconds})
        return JSONResponse({"ok": ok}, status_code=200 if ok else 409)

    @web.post("/api/interrupt")
    def interrupt_speech() -> JSONResponse:
        stop_desktop()
        if local_audio is not None:
            local_audio.interrupt()
        return JSONResponse({"ok": True})

    @web.post("/api/talk/start")
    async def talk_start() -> JSONResponse:
        """Hotkey down: stop Escanor mid-sentence and start recording."""
        if speech is None or local_audio is None:
            return JSONResponse({"ok": False, "error": "voice is off on this server"}, status_code=409)
        live_chat = app.services.get("live")
        if live_chat is not None and live_chat.on:     # during a live chat the key is its hold-to-talk
            live_chat.hold(True)
            return JSONResponse({"ok": True, "live": True})
        local_audio.interrupt()
        stop_desktop()
        await hub.cancel(hub.session("latest").id)
        try:
            talk.start()
        except RuntimeError as e:  # no microphone support installed
            return JSONResponse({"ok": False, "error": str(e)}, status_code=409)
        if not talk_state["listening"]:
            talk_state["listening"] = True
            local_audio.hold()     # music down while you talk
            await hub.broadcast_local({"type": "listening", "on": True})
        return JSONResponse({"ok": True})

    async def finish_talk() -> dict:
        wav = await talk.stop()
        if talk_state["listening"]:
            talk_state["listening"] = False
            local_audio.release()
            await hub.broadcast_local({"type": "listening", "on": False})
        if wav is None:  # a tap: that just stops Escanor talking
            return {"ok": True, "heard": ""}
        trace = telemetry.new_trace_id()
        with telemetry.span(trace, "stt", "push-to-talk") as detail:
            text = (await asyncio.to_thread(speech.transcribe, wav)).strip()
            detail["chars"] = len(text)
        if not text:
            return {"ok": True, "heard": ""}
        session = hub.session("latest")
        await hub.broadcast(session.id, {"type": "user", "text": text})
        await hub.start(session.id, run(session, text, local_audio, desk_confirmer(session), "hotkey", trace))
        return {"ok": True, "heard": text}

    talk.on_timeout = finish_talk

    # ---- the camera's events (desktop/camera.py in the menubar; desktop-agent Phase 4) ----

    away = {"since": None}

    def note(event: str, text: str) -> str:
        """Each camera event shows up on the Traces page as a small entry."""
        import time as _time
        trace = telemetry.new_trace_id()
        telemetry.record_event(trace, "camera", event)
        telemetry.record_turn({"trace_id": trace, "started_at": telemetry._iso(_time.time()), "source": "camera",
                               "model": "", "text": text, "duration_ms": 0, "steps": 0, "tools": 0, "outcome": "stop"})
        return trace

    async def on_presence(message: dict) -> None:
        import time as _time
        state = message.get("state")
        if message.get("resync"):
            return            # the menubar re-stating presence after reconnecting: nothing changed
        note(f"presence: {state}", "you arrived" if state == "arrived" else "you left")
        proactive = app.services.get("proactive")
        if state == "left":
            away["since"] = _time.time()
            if proactive is not None:
                proactive.pause(24 * 60)          # quiet until you're back
        elif state == "arrived":
            since, away["since"] = away["since"], None
            if proactive is not None and since is not None:
                proactive.paused_until = None
            minutes = float(app.settings["camera"].get("welcome_back_after_minutes", 5))
            if since is not None and _time.time() - since >= minutes * 60 and local_audio is not None:
                local_audio.say(line("welcome_back"))

    async def on_gesture(message: dict) -> None:
        gesture = message.get("gesture")
        if sensors.gestures_muted():          # you're showing the camera something (D-B10)
            note(f"gesture ignored: {gesture}", f"gesture ignored while showing the camera: {gesture}")
            return
        note(f"gesture: {gesture}", f"gesture: {gesture}")
        if gesture == "open_palm":
            await stop_everything(message)
        elif gesture == "thumbs_up":
            hub.answer_pending(True)
        elif gesture == "wave" and speech is not None and local_audio is not None:
            await local_audio.say(line("wave"))
            text = await hear_once(open_mic, speech.transcribe)
            if text:
                session = hub.session("latest")
                await hub.broadcast(session.id, {"type": "user", "text": text})
                await hub.start(session.id, run(session, text, local_audio, desk_confirmer(session), "wave"))

    sensors.on("presence", on_presence)
    sensors.on("gesture", on_gesture)

    # ---- live video chat (live/; desktop-agent Phase 5) ----

    from ..live.manager import LiveManager
    live = LiveManager(app, hub, local_audio, sensors, open_mic, desk_confirmer, app.settings)
    app.services["live"] = live

    @web.post("/api/live/start")
    async def live_start() -> JSONResponse:
        message = await live.start()
        return JSONResponse({"ok": live.on, "message": message}, status_code=200 if live.on else 409)

    @web.post("/api/live/stop")
    async def live_stop() -> JSONResponse:
        return JSONResponse({"ok": True, "message": await live.stop()})

    @web.post("/api/talk/stop")
    async def talk_stop() -> JSONResponse:
        """Hotkey up: transcribe what was said and answer it aloud."""
        if speech is None or local_audio is None:
            return JSONResponse({"ok": False, "error": "voice is off on this server"}, status_code=409)
        live_chat = app.services.get("live")
        if live_chat is not None and live_chat.on:
            live_chat.hold(False)
            return JSONResponse({"ok": True, "live": True})
        return JSONResponse(await finish_talk())

    @web.post("/api/explain")
    async def explain(request: Request) -> JSONResponse:
        """⌃⌥E: explain the selection in the HUD. If no page shows the
        conversation, the menubar opens one; the turn waits for it a moment
        so the whole answer streams in."""
        try:
            body = await request.json()
        except ValueError:
            body = {}
        text, path = str(body.get("text") or ""), str(body.get("path") or "")
        if not text.strip() and not path.strip():
            return JSONResponse({"ok": False, "error": "nothing selected"}, status_code=400)
        session = hub.session("latest")
        viewers = len(hub.viewers_of(session.id))
        prompt = explain_prompt(text, path)
        aloud = bool(app.settings["hotkeys"].get("explain_aloud")) and local_audio is not None

        async def go() -> None:
            if not viewers:
                await hub.wait_for_viewer(session.id, timeout=6.0)
            await hub.broadcast(session.id, {"type": "user", "text": display_text(prompt)})
            await run(session, prompt, local_audio if aloud else None, desk_confirmer(session), "explain")

        await hub.start(session.id, go())
        return JSONResponse({"ok": True, "viewers": viewers})

    @web.post("/api/quiet")
    def quiet(minutes: float = 60) -> JSONResponse:
        proactive = app.services.get("proactive")
        if proactive is None:
            return JSONResponse({"ok": False, "error": "proactive mode is off"}, status_code=409)
        until = proactive.pause(minutes) if minutes > 0 else None
        if until is None:
            proactive.paused_until = None
        return JSONResponse({"ok": True, "quiet_until": until.strftime("%H:%M") if until else None})

    @web.post("/api/model")
    def switch_model(name: str) -> JSONResponse:
        try:
            model, spec = build_model(name, app.settings)
        except (ValueError, RuntimeError) as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        app.agent.set_model(model, spec)
        return JSONResponse({"ok": True, "model": spec})

    # ---- the page's conversation ----

    @web.websocket("/ws/sensors")
    async def sensor_link(ws: WebSocket) -> None:
        """The menubar: overlay out, camera and stop events in (sensors.py). Local programs only."""
        from .sensors import decode
        if not remote.is_local(ws.headers) or ws.headers.get("origin"):
            await ws.close(code=1008)   # a web page (or another device) may not draw on your screen
            return
        await ws.accept()
        lock = asyncio.Lock()

        async def send(message: dict) -> None:
            async with lock:
                await ws.send_text(json.dumps(message))
        hello = decode(await ws.receive_text())
        sensors.join(send, hello)
        try:
            while True:
                await sensors.receive(decode(await ws.receive_text()))
        except WebSocketDisconnect:
            pass
        finally:
            sensors.leave(send, hello)

    @web.websocket("/ws")
    async def conversation(ws: WebSocket) -> None:
        if not websocket_allowed(ws):
            await ws.close(code=1008)  # policy violation: another site's page, or an unpaired device
            return
        await ws.accept()
        params = ws.query_params
        if remote.is_local(ws.headers):
            default_mode = "local" if local_audio else "off"
        else:
            default_mode = "browser"   # a phone: speech plays on the phone
        mode = params.get("speech", default_mode)
        if speech is None:
            mode = "off"
        session = hub.session(params.get("conversation", "latest"))

        send_lock = asyncio.Lock()

        async def send(message: dict) -> None:
            async with send_lock:
                await ws.send_text(json.dumps(message, default=str))

        if mode == "browser":
            audio: AudioOut | None = AudioOut(speech.synthesize, WebSocketPlayer(send, asyncio.get_running_loop()))
            audio.on_speaking = lambda on: asyncio.get_running_loop().create_task(send({"type": "speaking", "on": on}))
        elif mode == "local":
            audio = local_audio
        else:
            audio = None

        local_page = remote.is_local(ws.headers)
        viewer = Viewer(session.id, send, local_speech=mode == "local")
        viewer.confirmer = WebConfirmer(send, audio)
        speak_typed = params.get("speak_typed") == "1"

        async def interrupt() -> None:
            stop_desktop()
            if audio is not None:
                audio.interrupt()
            await hub.cancel(session.id)

        await send({"type": "hello", "conversation": session.id, "model": app.agent.model_spec,
                    "history": _history(session), "speech": mode})
        hub.join(viewer)
        try:
            while True:
                message = json.loads(await ws.receive_text())
                kind = message.get("type")
                if kind == "interrupt":
                    await interrupt()
                elif kind == "confirm":
                    viewer.confirmer.answer(int(message.get("id", 0)), bool(message.get("approved")))
                elif kind == "model":
                    try:
                        model, spec = build_model(str(message.get("name", "")), app.settings)
                    except (ValueError, RuntimeError) as e:
                        await send({"type": "error", "message": str(e)})
                    else:
                        app.agent.set_model(model, spec)
                        await send({"type": "model_switched", "model": spec})
                elif kind in ("text", "audio"):
                    await interrupt()
                    trace = telemetry.new_trace_id()
                    if kind == "audio":
                        if speech is None:
                            await send({"type": "error", "message": "Voice input isn't enabled on this server."})
                            continue
                        await send({"type": "transcribing"})
                        wav = base64.b64decode(message.get("data", ""))
                        with telemetry.span(trace, "stt", "page mic") as detail:
                            text = (await asyncio.to_thread(speech.transcribe, wav)).strip()
                            detail["chars"] = len(text)
                        if not text:
                            await send({"type": "error", "message": line("not_heard")})
                            continue
                    else:
                        text = str(message.get("text", "")).strip()
                        if not text:
                            continue
                    await hub.broadcast(session.id, {"type": "user", "text": text})
                    speaker = audio if (kind == "audio" or speak_typed) else None
                    await hub.start(session.id, run(session, text, speaker, viewer.confirmer,
                                                    "phone" if not local_page else "hud", trace), owner=viewer)
        except WebSocketDisconnect:
            pass
        finally:
            hub.leave(viewer)
            if await hub.cancel_owned_by(viewer) and audio is not None:
                audio.interrupt()   # this page's own reply: stop saying it
            if mode == "browser" and audio is not None:
                await audio.close()

    return web
