"""
config.py

Where Escanor's settings come from:

- API keys: environment variables only (ANTHROPIC_API_KEY, ...), so a
  key is never written into code or the config file. `.env` in the
  project root is loaded too, if present (see load_dotenv()).
- Everything else: ~/.escanor/config.toml (ESCANOR_CONFIG to override),
  merged over the DEFAULTS below. The file is optional.

Model aliases
-------------
A model is named "provider:model-id" (e.g. "anthropic:claude-haiku-5-5",
"ollama:qwen3:8b") or by an alias from [models.aliases]. resolve_model()
turns either into (provider, model_id). Only the first ":" splits, so
Ollama tags like "qwen3:8b" survive.
"""
from __future__ import annotations
import copy
import os
import tomllib
from pathlib import Path
from typing import Any

_ENV_VAR_BY_PROVIDER = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "elevenlabs": "ELEVENLABS_API_KEY",
    "sarvam": "SARVAM_API_KEY",
}

PROVIDERS = ("anthropic", "openai", "gemini", "groq", "openrouter", "ollama", "mock")

# OpenAI-compatible endpoints: provider -> (base URL, where to get a key).
COMPATIBLE = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "https://aistudio.google.com/apikey"),
    "groq": ("https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    "openrouter": ("https://openrouter.ai/api/v1", "https://openrouter.ai/keys"),
}

DEFAULTS: dict[str, Any] = {
    "models": {
        "default": "haiku",
        # Claude effort: low | medium | high | xhigh | max. "low" keeps a
        # voice assistant snappy; raise it (or switch to sonnet) for hard work.
        "effort": "low",
        # When a model hits its rate limit or daily quota, carry on with the next one
        # here that has a key (core/failover.py). [] = no failover.
        "fallbacks": ["groq", "gemini", "free"],
        "fallback_cooldown_minutes": 15,
        "aliases": {
            "haiku": "anthropic:claude-haiku-5-5",
            "sonnet": "anthropic:claude-sonnet-5-5",
            "gpt": "openai:gpt-5",
            "gemini": "gemini:gemini-3.5-flash-lite",
            # Free tiers (keys free, no card): Groq is fast and smart; OpenRouter's
            # "free" router picks any free model that can use tools (50 requests/day).
            "groq": "groq:openai/gpt-oss-120b",
            "qwen": "groq:qwen/qwen3.8-27b",
            "free": "openrouter:openrouter/free",
            "local": "ollama:qwen3:8b",
            "mock": "mock:mock-model",
        },
    },
    "agent": {
        "max_steps": 8,
        # Long conversations: past this many tokens of history, older turns are
        # summed up and only ~keep_recent_tokens are sent exactly (core/compaction.py).
        # 0 = never compact.
        "compact_after_tokens": 5000,
        "keep_recent_tokens": 1500,
    },
    "persona": {
        # "escanor": proud and regal by day, at his peak at high noon, humble at night
        # (core/persona.py). "plain": a neutral assistant.
        "style": "escanor",
    },
    "skills": {
        # Folders containing <skill>/SKILL.md. Earlier folders win on a name clash.
        "dirs": ["~/.escanor/skills", "~/projects/mayank-awesome-skills"],
        # Only these are offered; most of that repo is engineering tooling.
        # "kb" is deliberately absent: it would keep a second notes store.
        "allow": ["learn-anything", "grill-me"],
    },
    "brain": {
        # "ollama" (local semantic search; needs `ollama pull nomic-embed-text`),
        # "none" (keyword search only) or "hash" (crude, offline).
        "embedder": "ollama",
        "embed_model": "nomic-embed-text",
        # Folders to search read-only, e.g. an existing Obsidian vault.
        "extra_dirs": [],
    },
    "voice": {
        "stt": "faster-whisper",      # faster-whisper (local) | sarvam (cloud) | mock
        "whisper_model": "base",      # tiny | base | small ... (bigger = slower, more accurate)
        "tts": "piper",               # piper (local) | sarvam (cloud, Indian English) | mock
        "tts_voice": "en_US-ryan-high",   # deep male; or en_GB-alan-medium (British male)
        "tts_speed": 1.1,             # Piper length_scale: >1 slower and weightier
        # Voice weight (voice/effects.py): "sun" = heaviest at noon, lighter at night;
        # "heavy" = always deep and chesty; "none" = the plain TTS voice.
        "effect": "sun",
        # The second voice for the HUD / menubar voice switch ("" = no switch).
        "alt_voice": "en_US-ryan-high",
        "alt_effect": "sun",
        # More voices for the switch, in order: [voice.more.<name>] voice / effect.
        "more": {"cute": {"voice": "en_US-kristin-medium", "effect": "cute"}},
        # A phrase ("hey escanor": spotted by transcribing speech, any phrase works)
        # or an openWakeWord model name ("hey_jarvis": a dedicated detector).
        "wake_word": "hey escanor",
        # "off": no talking over Escanor (safe on laptop speakers).
        # "headphones": interrupt it by talking (needs headphones; see listen.py).
        "barge_in": "off",
        # A spoken answer that hasn't started after this long: Escanor says he'll
        # tell you when it's ready, and you can carry on (0 = always wait).
        "defer_after_seconds": 12,
    },
    "music": {
        "enabled": True,
        "api_url": "http://127.0.0.1:26538",   # YouTube Music app's API Server plugin
        "dj_model": "haiku",                    # picks tracks + writes intros
        "patter_every": 2,                      # introduce every Nth track
        "dj_style": "talk_over",                # radio-style over the song's opening; "pause" = stop, speak, play
        "daily_model_calls": 150,               # DJ spend cap per day
        "duck_level": 20,                       # music volume while Escanor talks/listens
    },
    "assistant": {
        "enabled": True,      # Apple Reminders/Calendar, Mac actions, timers, briefing
        "city": "",           # for the weather in the morning briefing, e.g. "Bengaluru"
        "news_region": "IN:en",  # Google News edition, country:language (e.g. "US:en", "IN:hi")
        # Apple Shortcuts that run without asking ("Focus On", "Lights Off"); all others ask first.
        "shortcuts_allowed": [],
    },
    "proactive": {
        "enabled": True,              # Escanor speaks up on its own (see assistant/proactive.py)
        "meeting_lead_minutes": 10,   # 0 = no meeting heads-ups
        "evening_wrap": "21:00",      # "" = off
        "break_after_minutes": 120,   # 0 = no break nudges
        "quiet_hours": "22:30-07:30",
        "max_per_hour": 4,
        "poll_seconds": 60,
    },
    "research": {
        "enabled": True,
        # Local files research_ingest may read (the model chooses the path).
        "allowed_dirs": ["~/Downloads", "~/Documents", "~/Desktop"],
    },
    "router": {
        # Hand a turn to a stronger model on "think hard", or after N tool steps
        # (same provider only). escalate_to = "" turns escalation off.
        "escalate_to": "sonnet",
        "after_steps": 4,
    },
    "budget": {
        "daily_usd": 3.0,     # stop calling paid models after this much today (0 = no cap)
        "prices": {},         # extra $/million tokens, e.g. "gpt-5" = [1.25, 10.0]
    },
    "mcp": {
        # [mcp.servers.<name>]: command/args/env (local) or url (remote); see connectors/mcp_client.py
        "servers": {},
    },
    "hotkeys": {
        # Global keys, handled by `escanor menubar`. Names: ctrl/control, option/alt,
        # cmd/command, shift + a key ("space", "e", "f5"...). macOS refuses combos of
        # only option (+shift), so keep ctrl or cmd in them. "" turns one off.
        "talk": "ctrl+option+space",     # hold, speak, let go
        "explain": "ctrl+option+e",      # explain the selected text (or Finder file)
        "stop": "ctrl+option+escape",    # stop: no more actions on screen, no more talking
        "explain_aloud": False,          # also speak the explanation, not just show it
    },
    "vision": {
        # Models that look (vision.py): any alias or provider:model-id that takes images.
        "screen_model": "gemini",
        "camera_model": "gemini",
        "live_model": "gemini:gemini-3.1-flash-live-preview",
        # Draws pictures for draw_on_screen as SVG (desktop/artist.py); text-only models work too. If it's busy,
        # the chat model draws instead. Measured: Gemini's are detailed (~5-9 s), gpt-oss on Groq simpler (~2 s).
        "draw_model": "gemini",
    },
    "desktop": {
        # Escanor's eyes and hands on this Mac (desktop/). Needs Escanor.app's permissions:
        # `escanor app install` then `escanor app permissions`.
        "enabled": True,
        "mode": "auto",            # auto: acts without asking · approve: asks first · guide: only points
        "private_apps": [],        # bundle ids or app names Escanor never looks at, e.g. ["Signal", "com.apple.MobileSMS"]
        "max_elements": 150,       # buttons/fields listed per look (the model picks by number)
        "keep_screens_days": 7,    # numbered screenshots kept for traces
        "max_steps": 15,           # looks per task before giving up
        "narrate": True,             # say a few words as he works on the screen ("Opening Safari.")
        # Hard limits, each on unless set false (desktop/floors.py). Not following instructions
        # written on the screen is not a switch.
        "floors": {"passwords": True, "payments": True, "security_settings": True, "shells": True},
    },
    "camera": {
        # The Mac's camera (desktop/camera.py, in the menubar). Photos only when you ask.
        "enabled": True,
        # Presence + gestures keep the camera on (green light) while switched on; menubar toggle.
        "watch": False,
        "away_after_seconds": 90,            # no face this long = you've left
        "welcome_back_after_minutes": 5,     # greet you if you were away at least this long
        "photo_countdown": 3,                # seconds of camera view before a photo you asked for (0 = none)
        "view_while_talking": True,          # show the camera window while you hold the talk key
    },
    "live": {
        # Live video chat (live/): Gemini Live, its transcript spoken in Escanor's voice.
        "max_minutes": 15,        # per chat
        "daily_minutes": 60,      # per day (it streams continuously)
        "video_fps": 1,           # camera frames a second
        # "auto": Escanor's speech detector decides when you're talking (answers anyone nearby);
        # "hold": only what you say while holding ⌃⌥Space is sent.
        "turn_taking": "auto",
    },
    "telemetry": {
        # Traces stay in ~/.escanor/telemetry.db (`escanor trace`, the HUD's Traces page).
        # export = "otlp" also sends each turn to an OpenTelemetry endpoint (export.py).
        "export": "",
        "otlp_endpoint": "",
        "otlp_headers": {},
        "include_text": False,   # true also sends what you said and tool arguments
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8770,
    },
    "web": {
        # web_fetch refuses localhost / private-network addresses unless true.
        "allow_private_hosts": False,
    },
}


def data_dir() -> Path:
    """Escanor's local data: conversations, telemetry, later the brain."""
    return Path(os.environ.get("ESCANOR_HOME", str(Path.home() / ".escanor")))


def config_path() -> Path:
    return Path(os.environ.get("ESCANOR_CONFIG", str(data_dir() / "config.toml")))


def _merge(base: dict, override: dict) -> dict:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_settings(path: Path | None = None) -> dict[str, Any]:
    """DEFAULTS merged with the TOML file, if there is one. A broken file
    is an error rather than a silent fallback to defaults, so a typo
    doesn't quietly change which model you're paying for."""
    path = path or config_path()
    if not path.exists():
        return copy.deepcopy(DEFAULTS)
    try:
        with path.open("rb") as f:
            user = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise RuntimeError(f"Could not parse {path}: {e}") from e
    return _merge(DEFAULTS, user)


def resolve_model(name: str, settings: dict[str, Any]) -> tuple[str, str]:
    """'sonnet' -> ('anthropic', 'claude-sonnet-5-5'); 'ollama:llama3.2' ->
    ('ollama', 'llama3.2'). Raises ValueError for anything else."""
    name = name.strip()
    aliases = settings["models"]["aliases"]
    spec = aliases.get(name, name)
    provider, sep, model_id = spec.partition(":")
    if not sep or not model_id or provider not in PROVIDERS:
        known = ", ".join(sorted(aliases))
        raise ValueError(
            f"Unknown model '{name}'. Use an alias ({known}) or provider:model-id "
            f"with provider one of {', '.join(PROVIDERS)}."
        )
    return provider, model_id


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader (KEY=value lines, # comments). Existing
    environment variables win, so an exported key overrides the file."""
    path = path or Path.cwd() / ".env"
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def get_api_key(provider: str) -> str | None:
    env_var = _ENV_VAR_BY_PROVIDER.get(provider)
    return os.environ.get(env_var) if env_var else None


def get_ollama_base_url() -> str:
    """Ollama's HTTP API (no key needed). Defaults to localhost."""
    return os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")


def get_gemini_base_url() -> str:
    """Google's OpenAI-compatible endpoint for Gemini. Get a key at
    https://aistudio.google.com/apikey. The free tier allows Google to use
    prompts to improve its products -- don't send it anything confidential."""
    return os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
