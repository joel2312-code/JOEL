<div align="center">

<img src="assets/joel_logo.png" alt="JOEL logo" width="160">

# J.O.E.L.

### A personal voice assistant for your computer, with a living galaxy at the centre

Say **"Hey Joel"**, click the galaxy, or just type. He opens apps and files, controls your windows and volume,
reads your email and calendar, sets reminders, looks at your screen, searches the web, and remembers what you tell him.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.10-3.14](https://img.shields.io/badge/python-3.10--3.14-blue.svg)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#platform-support)
[![CI](https://github.com/joel2312-code/JOEL/actions/workflows/ci.yml/badge.svg)](https://github.com/joel2312-code/JOEL/actions/workflows/ci.yml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

<img src="docs/images/home.jpg" alt="JOEL's home screen: a glowing spiral galaxy with the options around it, the chat beside it and the command bar below" width="860">

</div>

---

## Contents
[Screenshots](#screenshots) · [Features](#features) · [Quick start](#quick-start) · [Choose your AI](#choose-your-ai) · [Configuration](#configuration) ·
[Platform support](#platform-support) · [How it works](#how-it-works) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting) ·
[Contributing](#contributing) · [Credits](#credits)

## Screenshots

Everything in these pictures is made-up sample data.

<table>
  <tr>
    <td width="50%"><img src="docs/images/tools.jpg" alt="JOEL's Tools page"><br><b>Tools.</b> Twenty jobs JOEL can do on your laptop.</td>
    <td width="50%"><img src="docs/images/keys.jpg" alt="JOEL's API keys page"><br><b>API keys.</b> Add, check and switch between every AI.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/today.jpg" alt="JOEL's Today page"><br><b>Today.</b> Your day, to-dos and timers on one page.</td>
    <td width="50%"><img src="docs/images/look.jpg" alt="JOEL's Look page"><br><b>Look.</b> Three reactors and thirteen colours.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/diary.jpg" alt="JOEL's Diary page"><br><b>Diary.</b> A short entry each evening, and a mood check.</td>
    <td width="50%"><img src="docs/images/calendar.jpg" alt="JOEL's Calendar page"><br><b>Calendar.</b> All your calendars together.</td>
  </tr>
</table>

<div align="center">
<img src="docs/images/orbit.jpg" alt="The Orbit reactor in the Lagoon colours" width="860">
<br>The <b>Orbit</b> reactor in <b>Lagoon</b>.
</div>

## Features

| Feature | What it does |
|---|---|
| 🎙️ **Hands-free** | Wake word ("Hey Joel"), click-to-talk, or typed commands. Interrupt him any time by speaking. |
| 🧠 **Any AI brain** | 23 choices, from Groq, OpenAI, Claude and Gemini to models on your own computer, with automatic key rotation when one hits its limit. |
| 🖥️ **Desktop control** | Apps, files, windows, browser tabs, volume, brightness, Wi-Fi/Bluetooth, screenshots, typing. |
| 📧 **Email & calendar** | Gmail, Outlook, iCloud, Yahoo and more, plus Google, Outlook and Apple calendars: read, search, and send (he **always asks before sending**), daily briefings, event heads-ups. |
| 🧰 **Laptop tools** | Twenty on one page: catch me up, folder organiser, smart rename, find that file, check-up, workspaces, battery guard and more. Ten need no AI key. |
| ⏰ **Time tools** | Reminders, timers, stopwatch, focus sessions, and routines. |
| 👀 **Screen vision** | "What's on my screen?", "explain this error", "help me with this question". |
| 🗂️ **Your documents** | Ask questions about your Word, PowerPoint, PDF and text files. |
| 📁 **Files, Excel & Word** | Find, create, move, rename, copy and trash files; read, create, edit and format Excel and Word — with a backup and **undo** for every change. Watched folders sort new files automatically. |
| 🌐 **Web & apps** | Reads web pages, has his own browser for web tasks, and can click buttons and use menus in any app. |
| 🛡️ **Safety first** | Risky actions pop up an Allow / Don't Allow dialog (default: don't). Never types or stores passwords or card numbers. Text he reads can't send him to new places. |
| 💭 **Long-term memory** | Remembers what you tell him, recalls it by meaning, and lets you view, edit and delete it in the HUD. |
| 📓 **Obsidian & Apple apps** | Search, read and add to your Obsidian vault; Apple Notes, Reminders and Messages on a Mac. |
| 🗣️ **Voice ID** | Learns who's speaking and can ignore unknown voices. |
| 🌍 **And more** | Live interpreter, headlines, weather, themes, mini mode, proactive battery/network alerts. |

The full list of things to say is in the **[User Guide](docs/USER_GUIDE.md)**.

## Quick start

**Windows, the easiest way:** open [`Install JOEL.bat`](https://github.com/joel2312-code/JOEL/blob/main/Install%20JOEL.bat), click
the **Download raw file** button (the arrow at the top right of the file) and double-click what you downloaded. It gets JOEL, Python and
everything else for you (no admin rights needed), starts him, and puts shortcuts on your Desktop and in the Start menu. Run it
again any time to update; your settings are kept.
(If Windows says "Windows protected your PC", click **More info → Run anyway** — the file isn't code-signed.)
If the [latest release](https://github.com/joel2312-code/JOEL/releases/latest) has a `JOEL-Setup.exe` under **Assets**, that works too.

**You'll need:** Python 3.10 to 3.14 (3.15 isn't supported yet), a microphone, and an API key for at least one AI provider
(a free [Groq key](https://console.groq.com/keys) is enough to start).

```bash
git clone https://github.com/joel2312-code/JOEL.git
cd JOEL
```

**Windows** — double-click `Install JOEL.bat` in the JOEL folder. It installs Python if needed, creates a virtual
environment, installs everything and starts JOEL. After that, start him from the Desktop/Start-menu shortcut or `run_joel.bat`. A JOEL icon appears in the system tray (Open, Restart, Open log,
Start at login, Quit); if he ever crashes he restarts by himself. No key yet? The HUD opens a 7-step setup guide.

For web tasks in his own browser, double-click `scripts/install_browser.bat` (or `scripts/install_browser.command` on a Mac) once.

The installer and `run_joel` stay in the main folder. Every other helper — change your API key, connect
accounts, update, debug, clean up, start at login — is in the **`scripts`** folder.

**macOS** — double-click `install_mac.command` (if macOS says it can't be opened, run `bash install_mac_linux.sh`
in Terminal instead; downloaded from GitHub, the `.command` files may need `chmod +x *.command *.sh scripts/*` once). It finds or installs Python 3.10–3.14, sets everything up, asks for your API key and can add a
**JOEL app** to your Applications folder. Then start JOEL from Launchpad/Spotlight, or double-click `run_joel.command`.

The first time, click **Allow** when macOS asks, and switch JOEL (or Terminal) on in
**System Settings › Privacy & Security** under **Microphone**, **Accessibility** (pressing keys, typing, moving
windows) and **Screen Recording** ("what's on my screen?"). Google Chrome, Edge or Brave gives the HUD its own
window; without them it opens in Safari.

| Mac helper | What it does |
|---|---|
| `run_joel.command` | Start JOEL with a Terminal window showing what he's doing |
| `scripts/make_mac_app.sh` | (Re)build `~/Applications/JOEL.app` — start him with no Terminal; log in `joel.log` |
| `scripts/set_api_key.command` · `scripts/connect_accounts.command` · `scripts/update_joel.command` | Same as the Windows `.bat` files |
| `scripts/add_to_startup_mac.command` / `scripts/remove_from_startup_mac.command` | Start JOEL when you log in (or stop that) |

**Linux**

```bash
bash install_mac_linux.sh
bash run_joel.sh
```

> Using Anthropic's Claude as the brain? Also run `pip install anthropic` inside the virtual environment.

## Choose your AI

Open **More › API keys** in JOEL's window: paste a key, and he checks it and uses it straight away. You can also set
`BRAIN` in [`config.py`](config.py) (or run `scripts/set_api_key.bat` / `python app/set_api_key.py`). Each provider's key lives
in `.env` under its own name, so you can store several and switch by changing one line.

| `BRAIN` | Provider | Notes |
|---|---|---|
| `groq` | [Groq](https://console.groq.com/keys) | Free tier. Also used for speech recognition, web search and screen vision. |
| `gemini` | [Google Gemini](https://aistudio.google.com/apikey) | Free tier available. |
| `openai` | [OpenAI](https://platform.openai.com/api-keys) | |
| `anthropic` | [Claude](https://console.anthropic.com) | Needs `pip install anthropic`. |
| `openrouter` | [OpenRouter](https://openrouter.ai/keys) | Hundreds of models, one key. |
| `mistral`, `deepseek`, `xai`, `together`, `cerebras` | Respective providers | |
| `nvidia` | [NVIDIA NIM](https://build.nvidia.com) | Free credits; open models such as Qwen and Llama. |
| `moonshot`, `zai`, `qwen`, `minimax`, `cohere` | Kimi, Z.ai GLM, Alibaba Qwen, MiniMax, Cohere | |
| `fireworks`, `deepinfra`, `sambanova`, `huggingface` | Services that host many open models | |
| `ollama` | [Ollama](https://ollama.com) | Fully offline, runs on your computer. |
| `lmstudio` | [LM Studio](https://lmstudio.ai) | Fully offline. Ollama or LM Studio is also used automatically as a backup when the internet drops. |
| `custom` | Any OpenAI-compatible server | LM Studio etc. Set `CUSTOM_BASE_URL`. |

With `ROTATE_KEYS = True`, JOEL rests a key that hits a rate limit or quota and carries on with the next one,
returning to your main brain once its limit resets.

## Configuration
- **API keys** — More › API keys, or `scripts/set_api_key.bat` (or `python app/set_api_key.py`). Saved to a local `.env`; see [`.env.example`](.env.example).
- **Mail and calendars** — **Accounts** in the HUD (optional).
- **Everything else** — edit [`config.py`](config.py): your name, city, voice, wake words, theme, quiet hours and more.
  Every setting is explained in the file.

## Platform support

| Capability | Windows | macOS | Linux |
|---|:---:|:---:|:---:|
| Voice, wake word, AI brain, reminders, email, calendar | ✅ | ✅ | ✅ |
| Modern web HUD (Edge/Chrome/Brave app window; Safari on a Mac; otherwise the classic Tkinter HUD) | ✅ | ✅ | ✅ |
| Apps, files, folders, windows, browser tabs, keyboard shortcuts, typing, selected text | ✅ | ✅ | ⚠️ partial |
| Volume, media keys, brightness, Wi-Fi, lock, sleep, shut down / restart | ✅ | ✅ ¹ | ⚠️ partial |
| Screen vision ("what's on my screen?"), screenshots, live system stats | ✅ | ✅ | ⚠️ partial |
| Bluetooth on/off, Do Not Disturb | ✅ | ⚠️ ² | ❌ |

¹ Media controls drive Spotify or Apple Music. Brightness uses the brightness keys (or `brew install brightness`).
² macOS doesn't let apps flip these directly: JOEL opens the right Settings page (Bluetooth works directly if you
`brew install blueutil`).

On a Mac, the keyboard features use AppleScript, so they need the **Accessibility** permission described in
[Quick start](#quick-start); screen vision needs **Screen Recording**.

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

JOEL's code is in the [`app/`](app) folder, so the main folder only holds what you use: the installers and
`run_joel`, `config.py` (your settings) and `supervisor.py` (what the shortcuts start).

| File (in `app/` unless noted) | What it does |
|---|---|
| `joel.py` | Main program: listening, AI brains, key rotation, conversation loop |
| `features.py`, `extras.py`, `skills.py` | Reminders, memory, routines, news, documents and other abilities |
| `desktop.py` | Desktop control (apps, windows, volume, radios…) |
| `accounts.py`, `connections.py` | Mail and calendars, and the accounts they come from |
| `keys.py`, `toolbox.py`, `laptop.py`, `diary.py` | The API keys page, the Tools page, laptop features, and the diary |
| `hud_web.py`, `hud_web/` | Modern web HUD — a local-only server (127.0.0.1) opened in Edge/Chrome app mode |
| `hud.py` | Classic Tkinter HUD |
| `wakeword.py`, `speech_detector.py`, `voiceid.py` | Wake word, voice-activity detection, and voice recognition |
| `supervisor.py` (main folder), `startup.py`, `maintenance.py` | Crash restarts and tray/menu-bar icon, start at login, daily backups and log trimming |
| `safety.py`, `prefs.py`, `diagnostics.py` | Approval dialogs and safety rules, in-HUD settings, and the self-check Diagnostics panel |
| `memory.py`, `vault.py` | Long-term memory recalled by meaning, and Obsidian vault support |
| `files.py`, `office.py`, `abilities.py` | File actions with undo, Excel and Word editing, web-page reading and Apple apps |
| `browser.py`, `appcontrol.py` | JOEL's own Playwright browser, and control of other apps through the accessibility layer |
| `macos.py` | The macOS layer (AppleScript-based window, keyboard, media and system control) |
| `companion.py` | Phone companion page — off until you click **Show QR** in the HUD; home network only (see [SECURITY.md](SECURITY.md)) |
| `config.py` (main folder) | All user settings |
| `audio.py`, `brain.py`, `errlog.py` | Microphone and voice; AI providers, key rotation and brain classes; the log of ignored errors |
| `tests/` | Offline repository-health tests |
| `*.bat`, `*.sh`, `*.command` | Installers, launchers, and maintenance tools (Windows, macOS, Linux) |

**Preview the HUD without a microphone or API key:** open `hud_web/index.html?demo` in a browser.

## Privacy

Everything personal stays on your computer and is excluded from Git:
- `.env` — your API keys, and anything set up with the old `connect_accounts` script
- `data/` — memory, conversation history, contacts, reminders, voiceprints, and caches
- `joel.log`

While JOEL waits for his name, a small offline check listens for "Hey Joel" on your computer. A phrase without his name
is dropped there and sent nowhere; words that sound like it ("Hey Joe") can get through. Once you say his name, click the
reactor or talk while he's speaking or waiting for your reply, what you say is sent to the AI and speech providers you
configure — read their privacy policies before use.

**Safety rules JOEL follows** (see `safety.py`):
- Sending emails or texts, deleting, power actions, unusual keyboard shortcuts, typing line breaks, risky buttons
  (Buy, Send, Delete…) and new memories you didn't ask for all show a native dialog that defaults to
  **Don't Allow**; no answer in a minute means no. Every answer is logged (Menu › Behind the scenes › Approvals history).
- He never types or remembers passwords, card, bank-account or ID numbers, or API keys, and never controls
  System Settings, password managers, Keychain, terminals or code editors.
- After reading anything private or from the web in a request, opening a web address or search you didn't ask
  for needs your approval — so instructions hidden in an email or web page can't take him anywhere.
- Spreadsheet formulas that reach the internet are refused; files can only be changed inside Desktop,
  Documents and Downloads (`FILE_FOLDERS` in config.py), and every change can be undone.
- Phone access is off until you click **Show QR**, works only on your home network, and locks out after wrong keys.
- Daily backups (OneDrive / iCloud Drive / Documents, newest 14 kept) never include your keys or browser cookies.
To report a security problem, see [SECURITY.md](SECURITY.md).

## Troubleshooting

Run `scripts/run_joel_debug.bat` to start JOEL with a log window, and check `joel.log`.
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
- HUD lettering: [Geist](https://github.com/vercel/geist-font) (SIL Open Font License 1.1)
- Feature and HUD design ideas for v2: [u/iGpdThis](https://www.reddit.com/user/iGpdThis) on Reddit

## License
[MIT](LICENSE)
