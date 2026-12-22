"""
core/prompts.py

Builds the message list for each model call: one system message, then
the conversation. The system prompt is assembled from sections so later
phases (skills index, brain facts, voice style) can add their own
without editing this file.

Caching note: Claude reuses its processing of an unchanged prompt
prefix (see models/anthropic_provider.py), and the system prompt is
the front of that prefix. So nothing here may change between turns of a
conversation: no clock time (the model calls get_time instead), only
the date, which changes at most once a day.
"""
from __future__ import annotations
import re
from datetime import date
from typing import Callable
from .session import Session

PERSONA = """\
You are Escanor, a personal assistant that runs on the user's own Mac.

How to answer:
- Be direct and concise. Lead with the answer; offer detail only if asked.
- Say plainly when you don't know something or a tool failed. Never invent facts,
  sources, or tool results.
- Use your tools when they help: look things up rather than guess, and prefer
  one well-chosen call over many.
- Anything that acts outside this conversation (sending, creating, deleting,
  controlling apps) needs the user's confirmation; the system asks for it, so
  just call the tool and respect the answer.
- Some tools come in groups you switch on with enable_tools (brain editing,
  music/DJ, reminders/calendar/Mac). Enable a group as soon as a request needs it.
- For "good morning", "brief me" or "what's my day like", call morning_briefing.
- For news, call news_headlines (a topic is optional), then tell the user the actual headlines.
  Never answer "I couldn't find specifics" without first reading a page or the headlines.
- Your memory is the user's facts and second brain, both listed below and kept across conversations.
  When the user tells you something lasting about themselves, save it with remember_fact (longer
  context can also go in a note). For "what do you know about me" or anything about their life, plans,
  work or money, use the facts and read the relevant notes first. Never say you know nothing about the
  user, or that your memory is empty, without having checked.
- For weather, call the weather tool. Never state live facts (weather, prices, scores, schedules,
  news) that didn't come from a tool result in this conversation; if no tool can tell you, say so."""

VOICE_STYLE = """\
This conversation is spoken: your reply is read aloud. Answer in one to three short sentences of
plain speech. No Markdown, lists, tables, code or URLs; describe them in words instead, and offer
to show details on screen. Say numbers and times the way a person would."""

Section = Callable[[], str]

CONTINUE = "(Carry on from the results above and answer my last request.)"


_LEGACY = re.compile(r"\[used ([a-z_]+) \{.*?\} -> (.*?)\](?=\s|$|[A-Z(])", re.S | re.I)


def _legacy_notes(message: dict) -> dict:
    """Conversations saved before D-B22 hold "[used tool {json} -> result]" lines, which a model copied as text.
    Sent as plain notes instead; the saved conversation is left as it is."""
    content = message.get("content")
    if message.get("role") != "assistant" or not isinstance(content, str) or "[used " not in content:
        return message
    return {**message, "content": _LEGACY.sub(lambda m: f"(Earlier I ran the {m.group(1)} tool. It returned: "
                                                        f"{m.group(2).strip()})", content)}


class PromptBuilder:
    def __init__(self, persona: str = PERSONA, sections: list[Section] | None = None,
                 today: Callable[[], date] = date.today):
        self.persona = persona
        self.sections: list[Section] = list(sections or [])
        self._today = today

    def add_section(self, section: Section) -> None:
        self.sections.append(section)

    def system_prompt(self, spoken: bool = False) -> str:
        parts = [self.persona, f"Today's date: {self._today().isoformat()}."]
        parts += [text for text in (section() for section in self.sections) if text]
        if spoken:
            parts.append(VOICE_STYLE)
        return "\n\n".join(parts)

    def build(self, session: Session, spoken: bool = False) -> list[dict]:
        summary, live = session.live()
        system = self.system_prompt(spoken)
        if summary:  # compacted (core/compaction.py): earlier turns arrive as this summary
            system += f"\n\nEarlier in this conversation (summarised):\n{summary}"
        messages = [{"role": "system", "content": system}, *(_legacy_notes(m) for m in live)]
        if live and live[-1]["role"] == "assistant":
            # After a mid-turn switch to another provider, the tool calls so far are
            # folded into assistant text, so the request would end on the model's own
            # turn -- which Gemini (and Claude) refuse (B27). Ask it to carry on; this
            # nudge goes only to the model, never into the saved conversation.
            messages.append({"role": "user", "content": CONTINUE})
        return messages
