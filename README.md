<div align="center">

# J.O.E.L.

### A personal voice assistant for your computer — with a glowing Iron-Man-style HUD

Say **"Hey Joel"**, click the arc reactor, or just type. He opens apps and files, controls your windows and volume,
reads your email and calendar, sets reminders, looks at your screen, searches the web, and remembers what you tell him.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#platform-support)
[![CI](https://github.com/joel2312-code/JOEL/actions/workflows/ci.yml/badge.svg)](https://github.com/joel2312-code/JOEL/actions/workflows/ci.yml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

<img src="docs/images/hud.png" alt="The JOEL HUD: system stats, calendar and timers on the left, the glowing arc reactor in the centre, conversation on the right" width="860">
<br><br>
<img src="docs/images/JOEL.gif" alt="JOEL demo: booting up, changing the theme, and opening the news" width="860">

</div>

---

## Contents
[Features](#features) · [Quick start](#quick-start) · [Choose your AI](#choose-your-ai) · [Configuration](#configuration) ·
[Platform support](#platform-support) · [How it works](#how-it-works) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting) ·
[Contributing](#contributing) · [Credits](#credits)

## Features

|Feature | What it does |
|---|---|
| 🎙️ **Hands-free** | Wake word ("Hey Joel"), click-to-talk, or typed commands. Interrupt him any time by speaking. |
| 🧠 **Any AI brain** | 10+ providers plus local models, with automatic key rotation when one hits its limit. |
| 🖥️ **Desktop control** | Apps, files, windows, browser tabs, volume, brightness, Wi-Fi/Bluetooth, screenshots, typing. |
| 📧 **Email & calendar** | Gmail and Outlook Calendar: read, search, and send (he **always asks before sending**), daily briefings, event heads-ups. |
| ⏰ **Time tools** | Reminders, timers, stopwatch, focus sessions, and routines. |
| 👀 **Screen vision** | "What's on my screen?", "explain this error", "help me with this question". |
| 🗂️ **Your documents** | Ask questions about your Word, PowerPoint, PDF and text files. |
| 🗣️ **Voice ID** | Learns who's speaking and can ignore unknown voices. |
| 🌍 **And more** | Live interpreter, news ticker, weather, themes, mini mode, proactive battery/network alerts. |

The full list of things to say is in the **[User Guide](docs/USER_GUIDE.md)**.

## Quick start

**You'll need:** Python 3.10 or newer, a microphone, and an API key for at least one AI provider
(a free [Groq key](https://console.groq.com/keys) is enough to start).

```bash
git clone https://github.com/joel2312-code/JOEL.git
cd JOEL
```

**Windows** — double-click `install_windows.bat`. It creates a virtual environment, installs everything, and asks
for your API key. Then start JOEL with `run_joel.bat`.

**macOS / Linux**

```bash
bash install_mac_linux.sh
./run_joel.sh
```

> Using Anthropic's Claude as the brain? Also run `pip install anthropic` inside the virtual environment.

## Choose your AI

Set `BRAIN` in [`config.py`](config.py) (or run `set_api_key.bat` / `python set_api_key.py`). Each provider's key lives
in `.env` under its own name, so you can store several and switch by changing one line.

| `BRAIN` | Provider | Notes |
|---|---|---|
| `groq` | [Groq](https://console.groq.com/keys) | Free tier. Also used for speech recognition, web search and screen vision. |
| `gemini` | [Google Gemini](https://aistudio.google.com/apikey) | Free tier available. |
| `openai` | [OpenAI](https://platform.openai.com/api-keys) | |
| `anthropic` | [Claude](https://console.anthropic.com) | Needs `pip install anthropic`. |
| `openrouter` | [OpenRouter](https://openrouter.ai/keys) | Hundreds of models, one key. |
| `mistral`, `deepseek`, `xai`, `together`, `cerebras` | Respective providers | |
| `ollama` | [Ollama](https://ollama.com) | Fully offline, runs on your computer. |
| `custom` | Any OpenAI-compatible server | LM Studio etc. Set `CUSTOM_BASE_URL`. |

With `ROTATE_KEYS = True`, JOEL rests a key that hits a rate limit or quota and carries on with the next one,
returning to your main brain once its limit resets.

## Configuration
- **API keys** — `set_api_key.bat` (or `python set_api_key.py`). Saved to a local `.env`; see [`.env.example`](.env.example).
- **Gmail / Outlook Calendar** — `connect_accounts.bat` (optional).
- **Everything else** — edit [`config.py`](config.py): your name, city, voice, wake words, theme, quiet hours and more.
  Every setting is explained in the file.

## Platform support

| Capability | Windows | macOS | Linux |
|---|:---:|:---:|:---:|
| Voice, wake word, AI brain, reminders, email, calendar | ✅ | ✅ | ✅ |
| Modern web HUD (needs Edge, Chrome or Chromium; otherwise the classic Tkinter HUD is used) | ✅ | ✅ | ✅ |
| Desktop control (windows, volume, radios, brightness…) | ✅ | ⚠️ partial | ⚠️ partial |

JOEL is built for **Windows** first. On macOS and Linux the core assistant runs, but many desktop-control features
are Windows-only.

## How it works

```mermaid
flowchart LR
    Mic([Microphone]) --> VAD[Voice activity<br/>speech_detector.py]
    VAD --> Wake[Wake word &<br/>Voice ID]
    Wake --> Core{{joel.py<br/>conversation loop}}
    Typed([Typed command]) --> Core
    Core <--> Brain[AI brains with<br/>key rotation]
    Core --> Skills[features · extras · skills<br/>reminders, memory, news, docs]
    Core --> Desk[desktop.py<br/>apps, windows, volume]
    Core --> Acc[accounts.py<br/>Gmail, Outlook Calendar]
    Core --> HUD[hud_web.py<br/>web HUD]
    Core --> TTS([Spoken reply])
```

| File | What it does |
|---|---|
| `joel.py` | Main program: listening, AI brains, key rotation, conversation loop |
| `features.py`, `extras.py`, `skills.py` | Reminders, memory, routines, news, documents and other abilities |
| `desktop.py` | Desktop control (apps, windows, volume, radios…) |
| `accounts.py` | Gmail and Outlook Calendar |
| `hud_web.py`, `hud_web/` | Modern web HUD — a local-only server (127.0.0.1) opened in Edge/Chrome app mode |
| `hud.py` | Classic Tkinter HUD |
| `wakeword.py`, `speech_detector.py`, `voiceid.py` | Wake word, voice-activity detection, and voice recognition |
| `companion.py` | *Experimental* phone companion server — not started by default (see [SECURITY.md](SECURITY.md)) |
| `config.py` | All user settings |
| `tests/` | Offline repository-health tests |
| `*.bat`, `*.sh` | Installers, launchers, and maintenance tools |

**Preview the HUD without a microphone or API key:** open `hud_web/index.html?demo` in a browser.

## Privacy

Everything personal stays on your computer and is excluded from Git:
- `.env` — your API keys, Gmail app password, and calendar link
- `data/` — memory, conversation history, contacts, reminders, voiceprints, and caches
- `joel.log`

What you say is sent to the AI and speech providers you configure — read their privacy policies before use.
To report a security problem, see [SECURITY.md](SECURITY.md).

## Troubleshooting

Run `run_joel_debug.bat` to start JOEL with a log window, and check `joel.log`.
More fixes are in the [User Guide](docs/USER_GUIDE.md#troubleshooting). Still stuck? [Open an issue](../../issues/new/choose)
with the error message.

## Contributing

Bug reports, ideas, and pull requests are very welcome — see **[CONTRIBUTING.md](CONTRIBUTING.md)**.
Before sending a PR, run the checks:

```bash
python -m unittest discover -s tests -v
```

## Credits
- Voice activity detection: [Silero VAD](https://github.com/snakers4/silero-vad) (MIT), via the helper from
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT)
- Neural voices: [edge-tts](https://github.com/rany2/edge-tts)

## License
[MIT](LICENSE)
