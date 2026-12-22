"""
core/agent.py

The agent loop: send the conversation to the model, stream its reply
out as events, run any tools it asks for, feed the results back, and
repeat until it answers without a tool call (or a limit is hit).

It is async because a personal assistant has to do several things at
once: ask "are you sure?" mid-turn and wait for the answer, stop the
moment you interrupt it, and (later) let the DJ keep running while you
talk. The providers and tools are ordinary blocking code; astream()
and asyncio.to_thread() run them on worker threads so the event loop
stays free.

Cancelling the task that iterates run_turn() stops the turn. The
session stays valid: an unanswered tool call gets a "cancelled" result
the next time a turn starts (Session.repair()).
"""
from __future__ import annotations
import re
import asyncio
import json
import logging
import time
import threading
from typing import AsyncIterator, Callable, Iterator, Protocol, TypeVar
from ..models.base import Model, ModelResponse, ToolCall
from ..tools.base import ToolResult
from ..tools.permissions import DECLINED
from ..tools.registry import ToolRegistry
from .events import Error, Event, ModelSwitched, TextDelta, ToolFinished, ToolStarted, TurnDone
from .. import telemetry
from .costs import DailyBudget
from .failover import Failover, is_limit_error

_BAD_CALL = ("tool call validation failed", "did not match schema", "failed to call a function",
             "tool_use_failed", "invalid tool call")


_FAKE_CALL = re.compile(r"\[used [a-z_]+ \{", re.I)


def _fake_tool_call(text: str) -> bool:
    """The model wrote a tool call as text (copying an old folded-history format) instead of calling it."""
    return bool(text and _FAKE_CALL.search(text))


def _bad_tool_call(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _BAD_CALL)
from .prompts import PromptBuilder
from .router import Router, same_provider
from .session import Session

T = TypeVar("T")
log = logging.getLogger(__name__)


class Confirmer(Protocol):
    """How an interface asks the user to approve a tool call: a y/n prompt
    in the CLI, a dialog in the web UI, a spoken "yes" in voice."""

    async def confirm(self, call: ToolCall, summary: str) -> bool: ...


class Gate(Protocol):
    """Decides whether a tool call may run (see tools/permissions.py)."""

    async def dispatch(self, call: ToolCall, tools: ToolRegistry, confirmer: Confirmer, session: Session) -> ToolResult: ...


class AllowAllGate:
    """Runs every tool without asking. Only for tests and tool-less use."""

    async def dispatch(self, call: ToolCall, tools: ToolRegistry, confirmer: Confirmer, session: Session) -> ToolResult:
        return await tools.dispatch_async(call)


class DenyConfirmer:
    """A Confirmer that always says no -- the safe default."""

    async def confirm(self, call: ToolCall, summary: str) -> bool:
        return False


async def astream(make_iterator: Callable[[], Iterator[T]]) -> AsyncIterator[T]:
    """Consume a blocking iterator on a worker thread, yielding its items
    to async code as they arrive. If the consumer stops early (break,
    cancellation), the worker stops at the next item and closes the
    iterator, which closes the provider's HTTP stream."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()

    def put(kind: str, value: object) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (kind, value))
        except RuntimeError:
            pass  # the event loop is gone; nobody is listening any more

    def worker() -> None:
        iterator = None
        try:
            # Built inside the try: a provider that fails before its first
            # chunk must surface as an error, not leave the turn waiting forever (B25).
            iterator = make_iterator()
            for item in iterator:
                if stop.is_set():
                    break
                put("item", item)
            put("end", None)
        except BaseException as e:  # noqa: BLE001 -- re-raised on the async side
            put("error", e)
        finally:
            close = getattr(iterator, "close", None)
            if close:
                close()

    loop.run_in_executor(None, worker)
    try:
        while True:
            kind, value = await queue.get()
            if kind == "item":
                yield value  # type: ignore[misc]
            elif kind == "end":
                return
            else:
                raise value  # type: ignore[misc]
    finally:
        stop.set()


class Agent:
    def __init__(self, model: Model, model_spec: str, tools: ToolRegistry | None = None,
                 prompts: PromptBuilder | None = None, gate: Gate | None = None, max_steps: int = 8):
        self.model = model
        self.model_spec = model_spec  # "provider:model-id", recorded on each assistant turn
        self.tools = tools or ToolRegistry()
        self.prompts = prompts or PromptBuilder()
        self.gate: Gate = gate or AllowAllGate()
        self.max_steps = max_steps
        self._pending_switch: tuple[Model, str] | None = None
        self.router: Router | None = None        # escalation to a stronger model (core/router.py)
        self.budget: DailyBudget | None = None   # daily spend cap (core/costs.py)
        self.failover: Failover | None = None    # next model when one is rate-limited (core/failover.py)
        self.compactor = None                    # sums up long histories (core/compaction.py)
        self._failed_over = False

    def set_model(self, model: Model, model_spec: str) -> None:
        """Switch models between turns (the user's choice: it also ends any
        failover). The session's history is fixed up for the new model at
        the start of the next turn."""
        self._use(model, model_spec)
        if self.failover is not None:
            self.failover.preferred = None

    def _use(self, model: Model, model_spec: str) -> None:
        """Switch for the agent's own reasons (escalation, failover)."""
        self.model = model
        self.model_spec = model_spec

    def _fail_over(self, session: Session, target: tuple[Model, str]) -> ModelSwitched:
        if self.failover.preferred is None:
            self.failover.preferred = self.model_spec   # to come back to once it has rested
        self._use(*target)
        self._failed_over = True
        session.collapse_tool_history(target[1])         # another provider can't read this one's tool calls
        return ModelSwitched(target[1])

    def request_model_switch(self, model: Model, model_spec: str) -> None:
        """Switch once the current turn ends (used by the switch_model tool),
        so a turn never sends one model's in-flight tool calls to another."""
        self._pending_switch = (model, model_spec)

    def _apply_pending_switch(self) -> str | None:
        if self._pending_switch is None:
            return None
        model, spec = self._pending_switch
        self._pending_switch = None
        self.set_model(model, spec)
        return spec

    def tool_schemas(self) -> list[dict]:
        return self.tools.schemas()

    async def run_turn(self, session: Session, user_text: str, confirmer: Confirmer | None = None,
                       spoken: bool = False, source: str = "chat", trace_id: str | None = None) -> AsyncIterator[Event]:
        """One turn. spoken=True asks for a reply suited to being read aloud.
        An escalated turn (router) runs on the stronger model and hands back
        to the normal one afterwards.

        The turn is one trace (telemetry.py): `trace_id` (or a new one) tags
        every model call, tool, failover and compaction in it, and a receipt
        row is written when it ends, however it ends. `source` says where it
        came from: chat, hud, voice, hotkey, explain, eval..."""
        home = (self.model, self.model_spec)
        self._failed_over = False
        trace = trace_id or telemetry.new_trace_id()
        receipt = {"started": time.time(), "clock": time.monotonic(), "ttft": None, "tools": 0, "steps": 0,
                   "outcome": None, "error": None, "usage": {}}
        try:
            async for event in self._steps(session, user_text, confirmer or DenyConfirmer(), spoken, trace, source):
                if isinstance(event, TextDelta) and receipt["ttft"] is None:
                    receipt["ttft"] = (time.monotonic() - receipt["clock"]) * 1000
                elif isinstance(event, ToolStarted):
                    receipt["tools"] += 1
                elif isinstance(event, TurnDone):
                    receipt["outcome"], receipt["usage"] = event.stop_reason, event.usage or {}
                elif isinstance(event, Error):
                    receipt["outcome"], receipt["error"] = "error", event.message[:300]
                yield event
        finally:
            escalated = self.model_spec != home[1] and not self._failed_over
            if escalated:
                self._use(*home)
            switched_to = self._apply_pending_switch()
            self._write_receipt(trace, source, session, user_text, receipt)
        if escalated and not switched_to:
            yield ModelSwitched(home[1])
        if switched_to:
            yield ModelSwitched(switched_to)

    def _traced(self, model: Model, trace: str, source: str) -> Model:
        traced = getattr(model, "traced", None)
        return traced(trace, source) if traced else model

    def _write_receipt(self, trace: str, source: str, session: Session, text: str, receipt: dict) -> None:
        try:
            store = telemetry.get_store()
            calls = store.timeline(trace)
            models = [c for c in calls if c["kind"] == "model"]
            from .costs import cost
            rows: dict[tuple, dict] = {}
            for c in models:
                provider, _, model = c["name"].partition("/")
                row = rows.setdefault((provider, model), {"provider": provider, "model": model, "calls": 0,
                                                          "input_tokens": 0, "output_tokens": 0, "avg_duration_ms": 0})
                row["calls"] += 1
                row["input_tokens"] += c["detail"].get("in") or 0
                row["output_tokens"] += c["detail"].get("out") or 0
            usd, priced = cost(list(rows.values()), (self.budget._overrides if self.budget else None))
            unpriced = any(r.get("usd") is None for r in priced)
            telemetry.record_turn({
                "trace_id": trace, "started_at": telemetry._iso(receipt["started"]), "source": source,
                "conversation_id": session.id, "model": self.model_spec, "text": text[:300],
                "duration_ms": (time.monotonic() - receipt["clock"]) * 1000, "ttft_ms": receipt["ttft"],
                "steps": len(models), "tools": receipt["tools"],
                "input_tokens": sum(r["input_tokens"] for r in rows.values()),
                "output_tokens": sum(r["output_tokens"] for r in rows.values()),
                "usd": None if (unpriced and not usd) else usd,
                "outcome": receipt["outcome"] or "interrupted", "error": receipt["error"],
            })
        except Exception:  # noqa: BLE001 -- the receipt must never break a turn
            log.exception("couldn't write the turn receipt")

    def _escalate(self) -> str | None:
        target = self.router.escalation() if self.router else None
        if target is None or target[1] == self.model_spec:
            return None
        self._use(*target)
        return target[1]

    async def _steps(self, session: Session, user_text: str, confirmer: Confirmer, spoken: bool,
                     trace: str = "", source: str = "chat") -> AsyncIterator[Event]:
        if self.failover is not None:
            target = self.failover.back_home(self.model_spec)
            if target is not None:
                self._use(*target)
                yield ModelSwitched(target[1])
            elif self.failover.resting(self.model_spec) and (target := self.failover.next(self.model_spec)):
                telemetry.record_event(trace, "failover", f"{self.model_spec} → {target[1]}",
                                       detail={"reason": "still resting from an earlier limit"})
                yield self._fail_over(session, target)
        if self.router and self.router.wants_escalation(user_text) and (spec := self._escalate()):
            yield ModelSwitched(spec)
        session.repair()
        session.collapse_tool_history(self.model_spec)
        if self.compactor is not None:
            model = self._traced(self.model, trace, "compaction")
            try:
                from .compaction import estimate_tokens
                before = estimate_tokens(session.live()[1])
                started, clock = time.time(), time.monotonic()
                if await asyncio.to_thread(self.compactor.maybe_compact, session, model):
                    summary, live = session.live()
                    telemetry.record_event(trace, "compaction", "summarised older turns",
                                           (time.monotonic() - clock) * 1000, started=started,
                                           detail={"tokens_before": before,
                                                   "tokens_after": estimate_tokens(live) + len(summary) // 4})
            except Exception:  # noqa: BLE001 -- compaction must never cost the user their turn
                log.exception("compaction failed")
        session.append_user(user_text)
        usage = {"input_tokens": 0, "output_tokens": 0}

        for step in range(self.max_steps):
            if (self.router and self.router.after_steps and step == self.router.after_steps):
                target = self.router.escalation()
                if target and target[1] != self.model_spec and same_provider(target[1], self.model_spec):
                    self._use(*target)
                    yield ModelSwitched(target[1])
            if self.budget is not None and (stop := self.budget.check()):
                yield Error(stop)
                return
            attempts = 0
            fixed_call = False
            retry_note: dict | None = None      # only in the retried request, never saved
            while True:
                messages = self.prompts.build(session, spoken) + ([retry_note] if retry_note else [])
                schemas = self.tool_schemas() or None
                model = self._traced(self.model, trace, source)
                response: ModelResponse | None = None
                streamed = False
                try:
                    async for event in astream(lambda: model.chat_stream_tools(messages, schemas)):
                        if event.kind == "text" and event.text:
                            streamed = True
                            yield TextDelta(event.text)
                        elif event.kind == "done":
                            response = event.response
                except RuntimeError as e:
                    # Rate limit / quota before any reply text: same step, next model.
                    if (self.failover is not None and not streamed and is_limit_error(str(e))
                            and attempts < len(self.failover.chain)):
                        attempts += 1
                        self.failover.mark(self.model_spec, str(e))
                        target = self.failover.next(self.model_spec)
                        if target is not None:
                            telemetry.record_event(trace, "failover", f"{self.model_spec} → {target[1]}",
                                                   detail={"reason": str(e)[:200]})
                            yield self._fail_over(session, target)
                            continue
                    if not streamed and not fixed_call and _bad_tool_call(str(e)):
                        # Groq checks tool arguments itself and rejects the whole step over one bad field (D-B20).
                        # Sampling again usually gets it right; one retry, with the reason, before giving up.
                        fixed_call = True
                        telemetry.record_event(trace, "retry", "bad tool call", detail={"reason": str(e)[:300]})
                        retry_note = {"role": "user", "content": f"(Your last tool call was rejected: {str(e)[-300:]} "
                                                                 "Call the tool again with valid arguments.)"}
                        continue
                    yield Error(str(e))
                    return
                if response is not None and not response.tool_calls and _fake_tool_call(response.text):
                    if not fixed_call:
                        fixed_call = True       # D-B22: one retry, telling it to really call the tool
                        telemetry.record_event(trace, "retry", "tool call written as text",
                                               detail={"text": response.text[:300]})
                        retry_note = {"role": "user", "content": "(You wrote a tool call as text, so nothing ran. "
                                      "Call the tool for real now, then answer in plain words.)"}
                        continue
                    from ..voice.chunker import strip_fake_calls
                    text, held = strip_fake_calls(response.text)
                    response.text = (text if held is None else text[:held]).strip()
                break
            if response is None:
                yield Error("The model ended its reply without finishing it.")
                return

            usage["input_tokens"] += response.input_tokens or 0
            usage["output_tokens"] += response.output_tokens or 0

            if response.stop_reason == "max_tokens" and response.tool_calls:
                # A tool call cut off mid-arguments can't be trusted to run.
                # Keep the text, drop the half-written calls.
                session.append_assistant(ModelResponse(text=response.text, stop_reason="max_tokens"), self.model_spec)
                yield Error("The reply was cut off before its tool call was complete.")
                return

            session.append_assistant(response, self.model_spec)
            if not response.tool_calls or response.stop_reason == "refusal":
                yield TurnDone(stop_reason=response.stop_reason, usage=usage)
                return

            for call in response.tool_calls:
                yield ToolStarted(call)
                with telemetry.span(trace, "tool", call.name) as detail:
                    detail["arguments"] = json.dumps(call.arguments, ensure_ascii=False)[:200]
                    token = telemetry.current_trace.set(trace)
                    try:
                        result = await self.gate.dispatch(call, self.tools, confirmer, session)
                    finally:
                        telemetry.current_trace.reset(token)
                    detail["status"] = "ok" if result.ok else ("declined" if result.output == DECLINED else "failed")
                    if not result.ok:
                        detail["output"] = result.output[:200]
                session.append_tool_result(call, result)
                yield ToolFinished(call, result)

        yield Error(f"Stopped after {self.max_steps} tool steps without a final answer.")
