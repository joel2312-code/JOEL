# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Privacy
- **JOEL listens for his name on your computer.** While he waits for "Hey Joel", a small offline check drops every
  phrase without his name before anything is sent to a speech service. It adds one new part (`sherpa-onnx`), so
  update with `Install JOEL.bat`. Without that part he only listens when you click the reactor.

### Changed
- **The phone QR code opens the JOEL app, not a web page.** It now holds a `joel://` link. This needs a version of
  the [Android app](https://github.com/joel2312-code/JOEL-Android) that knows these links; older versions can still
  pair by pasting the address under the code.

## [2.1.4] - 2026-12-19

### Changed
- **A cleaner, friendlier HUD menu.** It opens with a greeting for the time of day and a line on how JOEL is set
  up right now. Voice, Mic and Focus are three big switches at the top. Colours fit in one row of themes, with
  **+** for the bright colours and your own pick. The rest is grouped with icons and plainer names: *Everyday*,
  *Make it mine*, and *Behind the scenes* (health check, model tests, approvals, backup, data folder and log),
  which stays folded until you open it.

## [2.1.3] - 2026-12-19

### Fixed
- **Installing failed on Python 3.15** ("No matching distribution found for onnxruntime"): some of JOEL's parts
  don't have Python 3.15 versions yet. The installers now use Python 3.10-3.14 (newest first, so 3.14 when you
  have it), and `Install JOEL.bat` rebuilds a JOEL environment that was made with an unsupported Python by
  itself. If JOEL is still running it asks you to quit him first. `update_joel` explains what to do instead of
  failing with pip errors.

### Changed
- **JOEL's code moved to `app/`.** The main folder now holds only the installers, `run_joel`, `config.py` and
  `supervisor.py` (which the shortcuts, taskbar pin and start-at-login use, so they keep working). Updating
  with `Install JOEL.bat` removes the old copies of the moved files from the main folder.
- **Tidy-up, no behaviour changes:** errors that were ignored silently are now noted in joel.log, and the longest
  functions in joel.py (`run`, `hud_action`, `quick_command`) are split into smaller helpers.
- **Approval dialog** in JOEL's own style on Windows, and the HUD window now uses the JOEL logo on the taskbar.

## 2.1.0 - 2.1.2 (2026-12-16)

### Changed
- **Helper scripts moved to `scripts/`.** The installers and `run_joel` stay in the main folder; set_api_key,
  connect_accounts, update_joel, run_joel_debug, install_browser, clean-up and start-at-login scripts are now in
  `scripts/`. JOEL's messages point to the new places.
- **`joel.py` split up:** the microphone and voice are in `audio.py`, the AI providers, keys and brain classes in
  `brain.py`. joel.py went from 3,700 to about 1,600 lines. Nothing changes in how JOEL behaves.
- **Phone companion is safer on shared Wi-Fi:** it switches itself off after an hour with no phone using it
  (`COMPANION_IDLE_MINUTES`), its key is replaced every 30 days (`COMPANION_KEY_DAYS`), and showing the QR code on
  a different network makes a new key and warns you.
- Errors JOEL used to ignore silently are now written to joel.log (each one at most 3 times).

### Added
- **Phone access stays on at home** (`COMPANION_AUTOSTART`, on by default): once a phone is paired, JOEL turns
  phone access on by itself whenever he starts on that same network and keeps it on, so the JOEL phone app always
  connects without clicking Show QR. If the computer leaves that network, phone access switches off. On any other
  network nothing starts on its own.
- **One-double-click Windows install:** `Install JOEL.bat`. On its own it downloads JOEL into
  `%LOCALAPPDATA%\JOEL`; inside the JOEL folder it installs in place. Installs Python 3.12 per-user if missing
  (winget, else python.org), sets up the venv, starts JOEL (setup guide asks for the key, shortcuts are created).
  Re-running updates JOEL and keeps data/, .env and venv. `install_windows.bat` now just calls it.
- **Change the wake word:** Menu › Settings › Wake word (e.g. "Friday" → say "Hey Friday"). Takes effect
  immediately, no restart; the HUD labels follow it. Saved in data/settings.json; default stays "Joel".
- Unit tests for JOEL's own logic (`tests/test_core.py`): key rotation, model choice, reply clean-up, sentence
  splitting, Whisper clean-up, brain-switching commands, the phone companion's keys and the error log.

### Fixed
- "Use grok" always picked Groq, even when you only had an xAI key (found by the new tests).
- The HUD forgot its neural-panel options and panel sizes after every restart (it used a random local port);
  it now uses a fixed port and also keeps them in data/settings.json.
- A crash during start-up could hide the real error behind "cannot access local variable 'traceback'".

### Added
- **First-run guide, shorter:** welcome → choose brain → paste key → try one real command (JOEL answers with
  your key before anything is saved) → finish. Name, city and start-at-login are optional on the last page.
- **Memory viewer** (Menu › Memory viewer): every saved fact grouped by topic, suggestions, past conversations
  (delete one or clear all), habits, the settings JOEL follows and your routines, with search, edit and delete.
- **Focus mode:** "Joel, focus mode for an hour" (or Menu › Focus mode). JOEL goes quiet, the HUD dims to a slow
  pulse; timers, urgent reminders, a nearly flat battery and meetings about to start still get through,
  everything else is read out when focus ends. Pomodoro sessions (start_focus) switch it on too.
- **Habit streaks:** "Joel, I drank water today" logs a habit; HUD rings fill towards the next milestone
  (3, 7, 14, 21, 30... days), streaks reset after a missed day, and JOEL celebrates milestones.
- **Desk clock:** after a few idle minutes (Settings, 0 = off) the HUD becomes a big clock with weather, the
  next reminder and habit rings. Any key, mouse move or "Hey Joel" brings the HUD back.
- **Camera (opt-in, off by default):** "what am I holding?" takes ONE photo through the HUD window, shows it,
  sends it to the vision model and discards it. Turn on in Settings.
- Urgent reminders ("remind me urgently...") that break through focus mode.
- **Customisable Neural Activity panel:** a ⚙ button on the panel opens its settings: layout (Ring, Orbit, Web, Stars),
  theme or spectrum colours, idle activity, spike speed, node size, and switches for labels, links, dust, trails
  and cascades. Nodes can be shown or hidden, and you can add your own nodes that light up when a tool whose name
  contains your words runs. Settings are saved in the HUD.
- **Interactive neural graph:** hover a node to see its tool calls and the last tool it caught, click it to poke it,
  drag it to move it (double-click snaps it back), and click the core to pulse every node.

## [2.0.2] - 2026-12-15

### Fixed
- If Ollama or LM Studio was the brain but wasn't installed or running, every reply was "My offline brain isn't
  running". JOEL now checks whether they're running (at least every 30 seconds) and switches to the next brain
  automatically: at startup, mid-conversation, or when you ask for one that isn't there. He goes back to it once
  it's running again.

### Changed
- Ollama and LM Studio are added to the end of the key rotation as a last-resort backup, used only while running.

## [2.0.1] - 2026-12-15

### Fixed
- Saying "switch to Ollama" (or LM Studio / a custom local server) while JOEL was on another brain answered
  "I don't have a Ollama key saved". Local servers don't need a key, so JOEL now switches to them by voice
  straight away.

## [2.0.0] - 2026-12-15

### Added
- **Reliability (Windows + Mac):** `supervisor.py` restarts JOEL after a crash (3 times in 10 minutes, then a
  message), adds a tray / menu-bar icon (Restart, Open log, Start at login, Quit), makes a daily backup
  (newest 14, no keys or cookies) and trims logs over 5 MB. The Mac app now starts through a compiled launcher
  so macOS grants permissions to JOEL rather than /bin/bash.
- **Safety:** native approval dialogs (default Don't Allow, 60-second timeout) with an approvals log; secrets
  filter for memory and typing; blocked apps (settings, password managers, terminals, code editors);
  prompt-injection guard; cleaned, length-limited dialog text; phone access LAN-only with lockout.
- **Memory:** meaning-based recall (local MiniLM model, word matching until it's ready), duplicate skipping,
  suggestions from things mentioned in passing (saved only when accepted), Memory panel, `recall_memory` tool.
- **Dashboard:** resizable and foldable panels, full-screen panels (double-click a title), saved layout,
  Menu › Sizes, Settings panel (saved in data/settings.json), Diagnostics with permission buttons, Model tests,
  Approvals log, 7-step first-run guide, voice and microphone on/off, daily token limit (warn / ask / stop).
- **Brains:** NVIDIA NIM provider; LM Studio as an offline backup alongside Ollama; switching tests the model first.
- **Abilities:** file actions with undo, watched-folder rules, Excel and Word (read, create, edit, format, undo),
  web page reading, JOEL's own Playwright browser, app control via Accessibility / UI Automation, dark mode,
  Obsidian vault (search, read, save with approval, Markdown copies of chats and memory), and on a Mac
  Apple Notes, Reminders and Messages.
- **Full macOS support** (`macos.py`): window, tab and app control, keyboard shortcuts and typing, selected text,
  screen vision, live CPU/memory/battery, brightness, Wi-Fi/Bluetooth, lock, shut down/restart with cancel,
  Spotify/Music controls, iCloud Drive folders, single-instance lock and Mac-friendly messages.
- Mac launchers: `install_mac.command`, `run_joel.command`, `set_api_key.command`, `connect_accounts.command`,
  `update_joel.command`, `add_to_startup_mac.command`/`remove_from_startup_mac.command` and `make_mac_app.sh`
  (builds `~/Applications/JOEL.app` with the microphone permission text macOS requires).
- **New HUD design**: violet theme, Neural Activity panel (lights up whichever skill JOEL is using), Notes panel,
  Brain picker with response time, daily token counter, phone companion QR code, Menu (colours and shortcuts),
  and new quick buttons (Explain this, New conversation).
- `TEMPERATURE_UNIT` ("C"/"F") and `DAILY_TOKEN_BUDGET` settings in `config.py`.
- Bug-report and feature-request issue forms, a pull-request template, and an animated demo in the README.

### Changed
- README, `SECURITY.md` and the User Guide describe the new features, the macOS support and the safety rules.
- README Features table now has a header row; Linux/macOS launch commands use `bash` so they work without the
  executable bit (GitHub's web upload drops it).

### Fixed
- HTTPS failed on python.org's Mac Python (missing certificates); `certifi` is now used automatically.
- The phone companion crashed when opened (it read a conversation log JOEL never kept).
- The Mac installer now finds Python 3.10+ even when the built-in 3.9 comes first, and no longer requires Homebrew.

### Thanks
- [u/iGpdThis](https://www.reddit.com/user/iGpdThis) on Reddit, for feature ideas and HUD design ideas.

## [1.0.0] - 2026-12-14

First public release.

### Added
- README with screenshot, provider table, platform matrix and architecture diagram.
- `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`.
- Offline repository-health tests (`tests/`) and a GitHub Actions workflow that runs them on Linux and Windows.
- `.editorconfig` and `pyproject.toml` (lint configuration).

### Fixed
- macOS/Linux installer asked for "Python 3.14"; it now checks for Python 3.10+, matching the README.
- macOS/Linux installer still installed offline Whisper, which the Windows installer and `config.py` had dropped.
- `companion.py` read a `COMPANION_PORT` setting that didn't exist; it now defaults to port 8765.
- Removed unused imports in `skills.py` and `joel.py`.

[Unreleased]: https://github.com/joel2312-code/JOEL/compare/v2.1.4...HEAD
[2.1.4]: https://github.com/joel2312-code/JOEL/compare/v2.1.3...v2.1.4
[2.1.3]: https://github.com/joel2312-code/JOEL/compare/v2.1.2...v2.1.3
[2.0.1]: https://github.com/joel2312-code/JOEL/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/joel2312-code/JOEL/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/joel2312-code/JOEL/releases/tag/v1.0.0
