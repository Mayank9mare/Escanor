"""Phase 5: the live video chat protocol, on a scripted fake Gemini Live."""
import asyncio
import json
from escanor import telemetry
from escanor.live.session import LiveSession, gemini_tools


class FakeLive:
    """Replays server messages, records what the client sends."""
    def __init__(self, script):
        self.script, self.sent, self.closed = list(script), [], False
        self._more = asyncio.Event()

    async def send(self, text):
        self.sent.append(json.loads(text))
        if "toolResponse" in self.sent[-1]:
            self._more.set()

    async def recv(self):
        return json.dumps({"setupComplete": {}})

    def __aiter__(self):
        return self

    async def __anext__(self):
        while True:
            if self.script:
                item = self.script.pop(0)
                if item == "WAIT_FOR_TOOL":
                    await self._more.wait()
                    continue
                await asyncio.sleep(0)
                return json.dumps(item)
            await asyncio.sleep(3600)

    async def close(self):
        self.closed = True


def make(script, speaking=False):
    said, interrupts, texts, calls = [], [], [], []
    ws = FakeLive(script)

    async def run_tool(call):
        calls.append(call)
        return "It is 9:30."

    async def connect():
        return ws
    session = LiveSession(model="gemini-live-test", api_key="k", say=said.append, interrupt_speech=lambda: interrupts.append(1),
                          speaking=lambda: speaking, run_tool=run_tool,
                          tool_schemas=[{"name": "get_time", "description": "time", "input_schema": {"type": "object", "properties": {}}},
                                        {"name": "brain_write", "description": "x", "input_schema": {"type": "object"}}],
                          on_text=lambda heard, s: texts.append((heard, s)), connect=connect, max_minutes=1)
    return session, ws, said, interrupts, texts, calls


async def test_an_exchange_is_spoken_in_sentences_and_recorded():
    script = [{"serverContent": {"inputTranscription": {"text": "what do you "}}},
              {"serverContent": {"inputTranscription": {"text": "see?"}}},
              {"serverContent": {"outputTranscription": {"text": "I see a mug. It"}}},
              {"serverContent": {"outputTranscription": {"text": " is blue."}}},
              {"serverContent": {"turnComplete": True}},
              {"goAway": {"timeLeft": "1s"}}]
    session, ws, said, interrupts, texts, _ = make(script)
    stats = await asyncio.wait_for(session.run(), 5)
    assert said == ["I see a mug.", "It is blue."]
    assert texts == [("what do you see?", "I see a mug. It is blue.")]
    assert stats.exchanges == 1 and ws.closed and "time limit" in session.ended_because
    setup = ws.sent[0]["setup"]
    assert setup["generationConfig"]["responseModalities"] == ["AUDIO"] and "outputAudioTranscription" in setup
    assert [d["name"] for d in setup["tools"][0]["functionDeclarations"]] == ["get_time"]    # only live-safe tools
    receipt = telemetry.get_store().turn(session.trace)
    assert receipt["source"] == "live" and receipt["steps"] == 1


async def test_tool_calls_go_through_the_runner_and_back():
    script = [{"toolCall": {"functionCalls": [{"id": "f1", "name": "get_time", "args": {}}]}}, "WAIT_FOR_TOOL",
              {"serverContent": {"outputTranscription": {"text": "Half past nine."}}},
              {"serverContent": {"turnComplete": True}}, {"goAway": {}}]
    session, ws, said, _, _, calls = make(script)
    await asyncio.wait_for(session.run(), 5)
    assert calls[0].name == "get_time"
    response = next(m for m in ws.sent if "toolResponse" in m)["toolResponse"]["functionResponses"][0]
    assert response == {"id": "f1", "name": "get_time", "response": {"result": "It is 9:30."}}
    assert said == ["Half past nine."]


async def test_being_interrupted_stops_escanor_and_the_mic_is_muted_while_he_speaks():
    session, ws, said, interrupts, _, _ = make([{"serverContent": {"interrupted": True}}, {"goAway": {}}])
    await asyncio.wait_for(session.run(), 5)
    assert interrupts                                     # stopped his speech (and once more at the end)
    talking, _, _, _, _, _ = make([], speaking=True)
    talking.add_audio(b"\x00" * 3200)
    assert talking.audio.empty()                          # half duplex: Gemini never hears Escanor


async def test_stop_and_time_limit_end_the_session():
    session, ws, *_ = make([])
    async def stop_soon():
        await asyncio.sleep(0.05)
        session.stop("you ended it")
    asyncio.ensure_future(stop_soon())
    await asyncio.wait_for(session.run(), 5)
    assert session.ended_because == "you ended it" and ws.closed


def test_tool_declarations_drop_unsupported_schema_keywords():
    tools = gemini_tools([{"name": "weather", "description": "w", "input_schema": {
        "type": "object", "additionalProperties": False, "properties": {"city": {"type": "string", "default": "x"}}}}])
    assert tools[0]["functionDeclarations"][0]["parameters"] == {"type": "object", "properties": {"city": {"type": "string"}}}


async def test_turns_are_marked_by_escanor_not_gemini():
    """D-B13: with Gemini's own voice detection, room noise kept the turn open and it never answered."""
    session, ws, *_ = make([])
    session.activity(True)
    session.add_audio(b"\x01\x00" * 1280)
    session.activity(False)
    setup = session.setup_message()["setup"]
    assert setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"] is True
    async def stop_soon():
        await asyncio.sleep(0.05)
        session.stop("done")
    asyncio.ensure_future(stop_soon())
    await asyncio.wait_for(session.run(), 5)
    kinds = [next(iter(m["realtimeInput"])) for m in ws.sent if "realtimeInput" in m]
    assert kinds == ["activityStart", "audio", "activityEnd"]


async def test_hold_to_talk_sends_only_while_held():
    from escanor.live.manager import LiveManager
    session, *_ = make([])
    manager = LiveManager.__new__(LiveManager)
    manager.session, manager.held, manager.audio = session, False, None
    manager.settings = {"live": {"turn_taking": "hold"}}
    manager._task = asyncio.ensure_future(asyncio.sleep(10))     # "on"
    manager.hold(True)
    manager.hold(True)                                           # key repeat: once
    manager.hold(False)
    markers = [session.audio.get_nowait() for _ in range(session.audio.qsize())]
    assert markers == ["start", "end"] and manager.hold_mode
    manager._task.cancel()
