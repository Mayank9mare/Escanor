"""
vision.py

The models that look: one per role, each any model that takes images.

    [vision]
    screen_model = "gemini"     # reads screenshots (observe_screen)
    camera_model = "gemini"     # camera photos ("what am I holding?")
    live_model   = "gemini:gemini-3.1-flash-live-preview"   # live video chat (Gemini Live)

Switch a role with an alias or provider:model-id: "sonnet", "gpt",
"openrouter:qwen/qwen3-vl-235b-a22b", "ollama:qwen2.5vl:7b"... Groq's
models only read text, so they're refused for these roles. The chat model
stays whatever you chose: the vision model answers in text, and the chat
model (which may not see images at all) works from that.
"""
from __future__ import annotations
from typing import Callable
from .models.base import Model

ROLES = ("screen_model", "camera_model", "live_model")
TEXT_ONLY_PROVIDERS = {"groq"}


def build(settings: dict, role: str, build_model: Callable[[str, dict], tuple[Model, str]]) -> tuple[Model, str]:
    """The model for a role. ValueError if it can't take images, RuntimeError if it has no key."""
    name = settings["vision"][role]
    model, spec = build_model(name, settings)
    if spec.split(":", 1)[0] in TEXT_ONLY_PROVIDERS:
        raise ValueError(f"[vision] {role} = {name!r} ({spec}) can't see images; pick a vision model such as 'gemini'.")
    return model, spec


def ask(model: Model, system: str, text: str, images: list[str]) -> str:
    """One vision request: the pictures plus a question; returns the answer text."""
    response = model.chat([{"role": "system", "content": system},
                           {"role": "user", "content": text, "images": [str(p) for p in images]}])
    return (response.text or "").strip()
