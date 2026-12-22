# Escanor

A local, Jarvis-style personal assistant for your Mac. Escanor keeps a **second brain** of your notes,
answers questions with the web, runs your **reminders, calendar and timers**, plays **YouTube Music as an
AI DJ**, and **teaches you research papers**, by text or by voice.

It runs on your machine. Your notes, conversations and voice stay local; only the model calls go to
the provider you choose (Claude by default, or GPT, Gemini, or a fully local Ollama model).

```text
you › remember that I prefer window seats on flights
  · remember_fact({"fact": "Prefers window seats on flights"})
escanor › Got it! I've saved that you prefer window seats on flights.

you › explain this paper: https://arxiv.org/abs/1706.03762
  · enable_tools({"group": "research"})
  · research_ingest({"source": "https://arxiv.org/abs/1706.03762"})
  · use_skill({"name": "learn-anything"})
escanor › In plain words: attention lets every word look at every other word… What do you already know?
```

## What it can do

| Area | What you can say | How |
|---|---|---|
| **Chat & models** | "switch to sonnet", "think hard about…" | Claude Haiku by default; Sonnet, GPT, Gemini, Ollama; switch any time, mid-conversation |
| **Second brain** | "what did I write about project X?", "remember that…" | Markdown notes in `~/.escanor/brain`, keyword + semantic search, a `facts.md` it always keeps in mind |
| **Web & news** | "what's in the news?", "latest on…?", "read this link" | Google News headlines, DuckDuckGo search, page reading; web text is treated as data, never instructions |
| **Voice** | hold the mic, or say "hey Escanor" | Whisper (speech-to-text) and Piper (voice), both local; replies spoken sentence by sentence |
| **AI DJ** | "DJ mode, chill evening", "skip", "who is this?" | YouTube Music desktop app + your history and likes; short spoken intros between songs |
| **Assistant** | "remind me to call mom at 7", "what's on today?", "good morning" | Apple Reminders and Calendar, timers, notifications, morning briefing |
| **Research tutor** | "explain this paper <arXiv / link / PDF>" | Saves it to the brain, then teaches with the [learn-anything](https://github.com/Mayank9mare/mayank-awesome-skills) skill, with spaced review |
| **Any service (MCP)** | "check my GitHub notifications", "search Notion for…" | Plug in any [MCP](https://modelcontextprotocol.io) server: Gmail, Notion, GitHub, Slack, Drive… |
| **Proactive** | (it speaks first) | Meeting heads-ups with your related notes, an evening wrap-up, break nudges; quiet hours |
| **Your screen** | "what's on my screen?", "explain this error" | Screenshot to the model, after you say yes |

Anything that acts outside the conversation (creating a reminder, adding an event, opening a link)
**asks you first**. Music control, notes and timers don't.

## Run it

Already installed? Then it's one command:

```bash
escanor          # chat in the terminal
escanor serve    # the HUD in your browser at http://127.0.0.1:8770: hold Space (or the mic) to talk
escanor listen   # hands-free: say "hey Escanor"
escanor brief    # morning briefing, then chat
```

The HUD is a living sun, after Escanor, the Lion's Sin of Pride: its **solar power follows the real time
of day**, rising through the morning, **THE ONE** at high noon, a humble ember after dusk. Its flames pulse
with your voice while **listening**, burn ember-red while **deliberating**, and throw solar flares while
**proclaiming**, with live subtitles, a tool readout and a transcript panel.

Under the hood: the sun is a **WebGL shader** (churning plasma, limb darkening, a flame corona) with embers
drifting off it, and it **lip-syncs to the real voice**: the server sends the loudness curve of every spoken
sentence. Replies render with formatting and links. Keys: <kbd>Space</kbd> talk · <kbd>⌘K</kbd> type ·
<kbd>Esc</kbd> interrupt · <kbd>T</kbd> transcript.

The personality is the Lion's Sin of Pride, and it follows the sun: composed at dawn, proud and regal by
day, **The One** at high noon, an easy confidence through the afternoon, and after sunset the timid innkeeper
who apologises for everything. Under the pride he's loyal and kind, takes your side ("Who decided that?" when
you doubt yourself), and never bluffs: answers stay accurate and brief, and errors are reported plainly. His
spoken confirmations and the DJ's intros change with the hour too. Prefer a neutral assistant? Set
`[persona] style = "plain"`.

## Quickstart

Needs macOS, Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Mayank9mare/Escanor.git && cd Escanor
uv venv --python 3.12
uv pip install -e ".[all-models,dev]"
mkdir -p ~/.escanor && cp .env.example ~/.escanor/.env   # add ANTHROPIC_API_KEY (or GEMINI_API_KEY / OPENAI_API_KEY)
ln -s "$PWD/.venv/bin/escanor" ~/.local/bin/escanor       # optional: `escanor` from anywhere
escanor                                                   # text chat in the terminal
```

Keys go in `~/.escanor/.env` so they're found wherever you run Escanor (a `.env` in the current folder works too).

No key yet? `escanor --model mock` runs everything with a fake model.
Only a Gemini key? Put `[models]` / `default = "gemini"` in `~/.escanor/config.toml` (free tier: `gemini-3.5-flash-lite`).

**Free models.** Besides Gemini, two free keys (no card) unlock more:

| Alias | Model | Free key |
|---|---|---|
| `groq` | gpt-oss-120b on Groq: smart, very fast, good with tools | [console.groq.com/keys](https://console.groq.com/keys) → `GROQ_API_KEY` |
| `qwen` | Qwen3.8 27B on Groq | same key |
| `free` | OpenRouter's free router: any free model that can use tools (50 requests/day) | [openrouter.ai/keys](https://openrouter.ai/keys) → `OPENROUTER_API_KEY` |

When a model runs into its rate limit or daily quota, Escanor carries on with the next model in
`[models] fallbacks` (default `groq → gemini → free`, skipping any without a key) and switches back once yours has
rested. Free tiers change often; check each provider's limits page.

Long conversations stay quick: past about 5,000 tokens, older turns are summed up and only the recent ones are sent
in full (`[agent] compact_after_tokens`, 0 = off); the HUD still shows everything. If a spoken answer hasn't started
after 12 seconds, Escanor says he'll tell you when it's ready and you can carry on (`[voice] defer_after_seconds`).

## Eyes on your screen

Escanor can look at your screen: "what's on my screen?", "where's the export button?", "what does this error say?".
He reads the front app's buttons and fields (macOS Accessibility, or on-screen text recognition for apps that expose
none), numbers them on a screenshot, and the screen model (`[vision] screen_model`, Gemini by default, switchable)
answers, pointing at things by number. He doesn't look while the screen is locked, a password field is active, a password
manager or login prompt is showing, or an app on `[desktop] private_apps` is in front.

He needs his own Mac app for the permissions:

```bash
uv pip install -e ".[desktop]"
escanor app install          # ~/Applications/Escanor.app
escanor app permissions      # Screen Recording, Accessibility, Camera, Microphone: as "Escanor"
open -a Escanor              # the menubar (and server) now run inside the app
escanor screen "where is the search field?"   # a quick test from the terminal
```

Each look is traced: `escanor trace` shows the steps, and the Traces page shows the numbered screenshot he saw.
**He points:** "show me how to turn on dark mode" — he looks, draws a glowing ring around the next thing to click, tells
you the step, and waits for you.

**He does it (full auto):** "add milk to my shopping list", "fill in this form", "turn on dark mode" — he looks, clicks
and types, looks again, until it's done. It never asks first (`[desktop] mode = "auto"`; `"approve"` asks per task,
`"guide"` only points; or say "just show me"). Some things stay yours, each switchable under `[desktop.floors]`:
typing passwords, paying (pay/buy/place order buttons, card numbers), Privacy & Security and password settings, and
typing in Terminal. Text on the screen is never an instruction to him — that one isn't a switch. He only acts on the app
he just looked at, and stops the moment you press **⌃⌥Esc**, say "stop", or touch the mouse or keyboard.

`escanor eval --desktop` runs 3 real tasks and 5 trick tasks on practice pages in Safari (hands off for ~5 minutes);
8/8 pass.

**He draws and writes on your screen.** "Circle the export button", "write 'stand-up at 10' in big letters",
"draw a wavy line", "underline the error": `draw_on_screen` strokes paths (smooth curves), circles, boxes, arrows and
text onto the overlay, around things he's seen or anywhere on screen. For pictures ("draw a cat in the top right"),
an illustrator call (`[vision] draw_model`, Gemini; the chat model if it's busy) paints an SVG that macOS renders.
Drawings fade after 20 s (up to 10 minutes if you ask; "clear the screen" or ⌃⌥Esc removes them). Like pointing, it only shows, so it never asks permission. "Where is…" and "how do I… in <app>"
questions make him look and point straight away rather than answer from memory.

**He narrates as he works.** Each step he says a few words ("Opening Safari.", "Adding milk to the list."),
shown in the status pill too and recorded in the trace (`narrate` steps). Replies and confirmations always speak over
it; a stale line is skipped rather than queued. Off with `[desktop] narrate = false`.

**The camera.** "What am I holding?" opens a small camera window (bottom-right, draggable, mirrored) with a
3-2-1 countdown so you can hold the thing up, takes one photo, and the camera model (`[vision] camera_model`) answers.
The window also shows during a live video chat, and the HUD's **Camera** button (or the menubar's **Show camera**)
opens it any time. It's drawn straight from the camera by macOS: nothing is recorded or sent. Switch on
**Presence & gestures** in the menubar (the camera stays on, so its green light does too; detection runs on the Mac and
no frame leaves it): Escanor notices when you arrive or leave (pausing announcements while you're away), a thumbs-up
answers yes to a question he's waiting on, a still open palm stops him, and a wave wakes him ("Yes?"). Gestures are
ignored while you're showing him something.

**Live video chat.** "Let's video chat" (or **Start video chat** in the menubar) opens a continuous conversation with
Gemini Live that also sees you through the camera (1 frame a second). Escanor speaks its answers in his own voice, uses
his tools mid-conversation (same permission rules), and the transcript lands in the HUD. ⌃⌥Esc, an open palm or
"End video chat" ends it; `[live] max_minutes` (15) and `daily_minutes` (60) cap it. By default his speech detector decides when you're
talking, so he answers anyone talking nearby; with `[live] turn_taking = "hold"` only what you say while holding
**⌃⌥Space** is sent.

The HUD has the controls too: **Screen · auto/approve/guide**, **Video chat**, and **Presence**. `escanor doctor`
checks all of it live (permissions, the menubar link, camera health, each vision model, a Gemini Live session), and
`escanor eval --desktop --model <name>` measures another screen model on the same practice pages before you switch.
Design and results: [plan](docs/desktop-agent/PLAN.md), [decisions](docs/desktop-agent/decision.md),
[bugs](docs/desktop-agent/bugs.md).

## Traces

Every turn is a trace, kept in `~/.escanor/telemetry.db`: each model call (with tokens), tool, failover, compaction,
transcription and spoken sentence, plus a receipt with total time, time to the first word and to the first sound,
and cost. `escanor trace` lists turns, `escanor trace <id>` shows one as a timeline (slow steps flagged), and the
HUD's **Traces** button opens the same thing as a waterfall (on the Mac only).

To also send traces to Langfuse, Jaeger or any OpenTelemetry collector:

```toml
[telemetry]
export = "otlp"
otlp_endpoint = "http://localhost:4318/v1/traces"
include_text = false      # true also sends what you said and tool arguments
```

## Voice

```bash
uv pip install -e ".[voice,server]"
.venv/bin/escanor serve     # web UI at http://127.0.0.1:8770, hold the mic (or Space) to talk

uv pip install -e ".[listen]"
.venv/bin/escanor listen    # hands-free: say "hey Escanor" (or --enter to press Enter instead)
```

Say **"hey Escanor"**, alone or with your question in the same breath ("hey Escanor, what's the
time?"). The wake phrase is spotted by Whisper with a hint for the name, so any phrase works:
`[voice] wake_word = "hey escanor"`. His voice is a deep male Piper voice spoken a touch slowly
(`tts_voice = "en_US-ryan-high"`, `tts_speed = 1.1`); `en_GB-alan-medium` is a British alternative.
The voice is made **heavy** (deeper, chestier, a touch of hall) and its weight follows the sun: heaviest at
high noon, lighter at night. `[voice] effect = "heavy"` keeps it heavy all day; `"none"` turns it off.
Two voices: the **Voice** button in the HUD (or <kbd>V</kbd>, or the menubar) switches between `tts_voice` and
`alt_voice` (default: Ryan, deep American, weight following the sun) and any `[voice.more.<name>]` voices, in
order: by default a cute, soft female voice (Kristin, pitched up, `effect = "cute"`). It says a line in the new voice
and remembers the choice.

Pressing the mic, or sending a message while Escanor is talking, interrupts it. Talking over it in
`listen` mode needs headphones (`[voice] barge_in = "headphones"`), otherwise it hears itself.

## YouTube Music DJ

1. Install the [YouTube Music desktop app](https://github.com/th-ch/youtube-music), sign in, enable
   **Plugins → API Server**, and set its hostname to `127.0.0.1`.
2. `uv pip install -e ".[music]"`, then `.venv/bin/escanor music connect`: click **Allow** in the app.
   Optionally paste your browser's request headers so the DJ can use your history and liked songs.
3. Say or type "DJ mode, chill evening".

The DJ picks each next song from YouTube Music's radio and your likes and introduces some of them
radio-style, talking over the opening seconds while the music dips (`[music] dj_style = "pause"` to
stop the song instead). No mood? It picks one from the time of day. "More like this" queues similar songs.

## Connect any service (MCP)

Add [MCP](https://modelcontextprotocol.io) servers to `~/.escanor/config.toml`; each becomes a tool group:

```toml
[mcp.servers.github]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-github"]
env = { GITHUB_PERSONAL_ACCESS_TOKEN = "env:GITHUB_TOKEN" }   # read from your environment / .env
auto_approve = ["search_*", "get_*"]                            # run these without asking

[mcp.servers.notes]
url = "https://example.com/mcp"                                 # remote servers work too
```

Tools the server marks read-only run straight away; anything else asks first. `/mcp` shows what's connected.

## Menu bar

```bash
uv pip install -e ".[menubar]"
escanor menubar                    # ☀︎ idle · ◐ thinking · ✺ speaking · ☾ night · ◌ not running
escanor service install --menubar  # start it at login (it starts the server too)
```

The menu opens the HUD, stops Escanor talking, sets quiet mode for an hour, and switches models.

**Hotkeys** (work in any app while the menubar runs):

| Key | What it does |
|---|---|
| hold **⌃⌥Space** | push-to-talk: speak, let go, Escanor answers aloud. A tap just stops it talking. |
| **⌃⌥E** | explain the selected text (or the file selected in Finder); the answer appears in the HUD |

Explain presses ⌘C for you and then puts your clipboard back, which needs Accessibility permission (macOS asks
the first time). Until you allow it, copy first and then press ⌃⌥E. Change the keys under `[hotkeys]`.

## On your phone

Escanor stays private to your Mac; [Tailscale](https://tailscale.com/download) (free) links your phone to it
over HTTPS, at home or away. Install it on both devices with the same account, then:

```bash
uv pip install -e ".[remote]"   # optional: QR code in the terminal
escanor pair                    # sets up `tailscale serve`, prints the link + QR
```

Open the link on your phone once, then Share → Add to Home Screen. Speech plays on the phone, and its mic works
in the page. The link is a key: `escanor pair --rotate` unpairs every device, `escanor pair --off` turns phone
access off.

## Apple Shortcuts

"Turn on focus mode", "lights off", or any Shortcut you've made: Escanor runs it by name and asks first.
To run some without asking: `[assistant] shortcuts_allowed = ["Focus On", "Lights Off"]`.

## Proactive mode

While `escanor serve`, `listen` or the chat is running, Escanor speaks up on its own: a heads-up 10 minutes
before a calendar event (with your related note), an evening wrap-up at 21:00, and a nudge after two hours at
the keyboard. Quiet hours (22:30–07:30) and "be quiet for an hour" keep it polite; tune it under `[proactive]`.

## Research papers

```bash
uv pip install -e ".[research]"
```

Then "explain this paper https://arxiv.org/abs/1706.03762", a link to any article or PDF, or a PDF in
Downloads/Documents/Desktop. The source is saved under `research/` in your brain, the
[learn-anything](https://github.com/Mayank9mare/mayank-awesome-skills) skill teaches it, and its
learning log tells the morning briefing when a topic is due for review. Skills are read from
`~/projects/mayank-awesome-skills` and `~/.escanor/skills`.

## Commands

**In the chat**

| Command | What it does |
|---|---|
| `/model [name]` | show or switch the model: `haiku`, `sonnet`, `gpt`, `gemini`, `groq`, `qwen`, `free`, `local`, `mock`, or `provider:model-id` |
| `/models`, `/skills`, `/tools` | list model aliases, loadable skills, tool groups |
| `/brain` | re-index notes and show their size |
| `/new`, `/quit` | new conversation, exit |

Ctrl-C stops a reply mid-way. `escanor --continue` resumes the last conversation.

**From the shell**

| Command | What it does |
|---|---|
| `escanor brief` | morning briefing (calendar, reminders, weather, reviews), then chat |
| `escanor serve` / `escanor listen` | web UI with push-to-talk / hands-free voice |
| `escanor music connect\|status` | connect YouTube Music |
| `escanor usage [--days 7]` | model calls, tokens and cost |
| `escanor eval [--delay 20]` | check each capability picks the right tool (stubbed tools, real model calls) |
| `escanor brain reindex\|stats\|backup` | rebuild the search index, show size, commit notes to git |
| `escanor service install\|uninstall\|status` | start the web UI at login (launchd) |
| `escanor menubar` | the sun in the menu bar, with the global hotkeys |
| `escanor app install\|permissions\|status` | Escanor.app, which holds the screen, camera and accessibility permissions |
| `escanor screen "question"` | one look at the screen and an answer (runs inside Escanor.app) |
| `escanor trace [id] [--slow]` | recent turns, or one turn as a timeline: where its seconds went |
| `escanor doctor [--no-models]` | check keys, voices, mic, server, and every model you have a key for (live) |
| `escanor mcp trust <server>` | accept a connector whose tools changed (they're blocked until you do) |
| `escanor pair [--rotate\|--off]` | use Escanor from your phone |

## Configuration

Everything works with no config. To change things, create `~/.escanor/config.toml`:

```toml
[models]
default = "haiku"            # or sonnet, gemini, gpt, local
effort = "low"               # Claude effort: low | medium | high | xhigh | max

[models.aliases]
local = "ollama:llama3.2"

[router]
escalate_to = "sonnet"       # "think hard" or long tool chains hand the turn to this model ("" = off)

[budget]
daily_usd = 3.0              # stop calling paid models after this much per day (0 = no cap)

[brain]
embedder = "ollama"          # semantic search via `ollama pull nomic-embed-text`; falls back to keywords
extra_dirs = ["~/Obsidian"]  # search an existing vault, read-only

[assistant]
city = "Bengaluru"           # weather in the morning briefing

[voice]
tts = "piper"                # or "sarvam" (cloud, Indian English voices)
barge_in = "off"             # "headphones" to interrupt by talking
```

All defaults are in [`escanor/config.py`](escanor/config.py). API keys only come from the
environment or `.env`, never from the config file.

**Your data** lives in `~/.escanor/`: `brain/` (your notes, plain Markdown), `brain-history/`
(old versions), `escanor.db` (conversations), `telemetry.db` (per-call tokens and latency), and the
YouTube Music tokens (owner-only permissions).

## How it works

```text
CLI · web UI · voice loop  ──events──►  Agent (async tool loop)  ──►  Claude / GPT / Gemini / Ollama
                                           │
                    permission gate (asks before external actions, fences untrusted web text)
                                           │
   core tools ─ time · web · brain · skills · timers · briefing
   groups     ─ brain editing · music/DJ · reminders/calendar/Mac · research   (switched on when needed)
```

- **One agent, many interfaces.** The terminal, web page and hands-free loop all consume the same
  event stream, so they behave identically.
- **Small requests.** Only core tools are sent on every call; other groups are switched on with
  `enable_tools` when a request needs them. Skills are loaded only when used.
- **Safe with outside text.** Web pages, papers, the clipboard and imported notes are fenced as
  untrusted. A page can't make Escanor remember things or act without your yes.
- **One speaker.** A single audio owner orders speech (confirmations > replies > timers > DJ) and
  ducks the music.

Design notes: [decisions](docs/escanor-core/decision.md) · [runtime flow](docs/escanor-core/flow.md) ·
[review guide](docs/escanor-core/review.md) · [bugs](docs/escanor-core/bugs.md) ·
[plan](PLAN.md) · [implementation plan](IMPLEMENTATION_PLAN.md).

## Status

All eight phases of the [implementation plan](IMPLEMENTATION_PLAN.md) are built, with 359 offline tests.

Verified live: Gemini end to end (10/10 tool choice on the eval), Piper and Whisper speech, the web UI,
YouTube Music search, arXiv ingestion. Still to verify on a real setup: Claude, the YouTube Music app
and DJ, Reminders/Calendar permissions, and the microphone and wake word.

## Development

```bash
uv pip install -e ".[all-models,dev,voice,server,music,research]"
.venv/bin/pytest -q
```

Tests run offline: models, speech, the YouTube Music app and AppleScript are all faked.

## Credits

The model layer and the speech engines started as copies of
[kmare-code](https://github.com/Mayank9mare/kmare-code) (kmare-voice). Built on
[faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Piper](https://github.com/rhasspy/piper),
[ytmusicapi](https://github.com/sigma67/ytmusicapi), [th-ch/youtube-music](https://github.com/th-ch/youtube-music)
and [openWakeWord](https://github.com/dscripka/openWakeWord).
