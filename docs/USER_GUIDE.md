# J.O.E.L. — your personal voice assistant

## Starting and stopping
- **Start:** double-click the **JOEL** icon on your Desktop or in the Start menu (or `run_joel.bat`).
  On a Mac: open **JOEL** from Launchpad/Spotlight (or double-click `run_joel.command`).
- **Close the window:** JOEL keeps running and listening in the tray / menu bar. Click his icon there, or his shortcut, to
  open him again. (Settings can make closing the window quit him instead.)
- **Stop:** right-click his tray icon and choose **Quit JOEL**, or say *"Joel, shut down"*.
- **Troubleshooting:** `scripts/run_joel_debug.bat` starts him with a log window. The log is also saved in `joel.log`.

## Three ways to talk to him
1. **Say "Hey Joel"** followed by what you want: *"Hey Joel, what's the weather?"*
   A small check on your computer listens for "Hey Joel" (just "Joel" works too, but "Hey Joel" works best).
   Until it hears his name, nothing you say is sent anywhere.
2. **Click the reactor**, then just speak — no need to say "Joel".
3. **Type** in the command box at the bottom of the HUD and press Enter.

After he answers, you have a few seconds to reply **without saying "Joel"** (the status under the reactor says "Listening").

**Interrupt him any time** — just start talking and he stops and listens (or press **Esc** / click the reactor).

**He learns your rhythm.** If you pause mid-sentence ("open my… book report") he waits for the rest and
becomes more patient; if you speak in quick, complete sentences he replies faster. This is saved in
`data\voice_profile.json` (delete it to start fresh).

## The HUD at a glance
- **The galaxy** is the middle of everything: click it to talk. The options sit around it. With the Classic reactor the options are labels beside the dial, and with Orbit they're electrons. Each opens a whole page, and the galaxy moves
  beside it and keeps working. Click Home or press Esc to go back. Alt+1 to Alt+9 open pages too.
- **The chat** is beside the galaxy, with the box to type in. In a small window it's under Chat in the menu instead.
- **Today**: the weather, your day as a bar with what's planned marked on it, your to-do list, a mood check, timers, habits and headlines.
- **Focus**: a focus timer, background sound, and a one-minute breathing break.
- **Look**: three reactors (Galaxy, Classic and Orbit) and thirteen colours, two of them light. Or mix your own by picking a main and a second colour. Mix them as you like.
- **Tools**: twenty jobs for your laptop, see below.
- **More**: the voice, mic and focus switches, memory, accounts, your phone and settings.
- **The reactor**: click to talk, right-click for mini mode. Its inner ring follows your microphone.
- **The command bar**: ask anything, or type the name of a panel or setting and pick it with the arrow keys.
  Sums, units and dates (`18% of 240`, `5 km in miles`, `days until 25 December`) are answered on the spot, without the AI. So are `time in Tokyo`, and `flip a coin`.
- **Shortcuts** are your own one-tap buttons. **Text** works on anything you paste, or a text file you drop on the window.

## Tools
Open **Tools** in the menu, or ask: *"catch me up"*, *"keep the laptop awake for two hours"*, *"shut down in an hour"*, *"open my work workspace"*.

**With your AI key.** Each page says what goes to your AI. Lines with a card number, password or code are left out of your mail and files.

| Tool | What it does |
|---|---|
| Catch me up | Unread mail, calendar, reminders and to-dos in a few lines |
| Plan my day | Fits your to-dos around your calendar, and can remind you at each time |
| Meeting prep | What the emails say about your next meeting, and what people are waiting for |
| To-dos from my mail | Finds what people asked you to do, one click to add |
| Copy from screen | Text, tables or error messages you can't select. You get four seconds to click the window |
| Find that file | Describe a file. Only your description is sent; the search runs on your laptop |
| Folder organiser | Suggests folders for a messy Downloads, Desktop or Documents. You approve, and can put it all back |
| Smart rename | Gives files like `scan0012.pdf` a clear name from what's inside. You approve, and can undo |
| Work on what I copied | Sum up, simplify, translate or reply to the text on your clipboard |
| Weekly review | What got done, what's stuck, what's next |

**No key needed.** Nothing leaves your laptop.

| Tool | What it does |
|---|---|
| Laptop check-up | Free space, memory, battery health and what starts with Windows. With an AI key you can also describe a problem |
| Clipboard history | The last 30 texts you copied, kept in memory only, and off until you turn it on |
| Duplicate finder | Exact copies in your folders. One of each always stays |
| Space hunter | Your biggest files, and which ones you haven't touched in a year |
| Screen time | Hours per app. Off until you turn it on; app names only, kept 30 days on your computer |
| Workspaces | Opens a set of apps, websites and files together |
| Battery guard | Tells you when to unplug and when to plug in |
| Keep awake | No sleep for 1 to 8 hours |
| Power timer | Sleep or shut down later, with a warning a minute before. Save your work first |
| Break reminder | Counts only while you're at the keyboard |

## Diary and mood
Each evening at nine JOEL writes a short entry about what he did for you that day. Open **Diary** to read, edit or delete entries, or
save them all as one file. Say *"write your diary"* or *"read me yesterday's diary"*. Change the hour in Settings, or set it to 0 to turn it off.

With an AI brain, the day's conversation goes to that AI to be summarised, just as it did when you had it. Anything that looks like a
password or card number is left out. If you use an Obsidian vault, a copy goes there.

Tap a face to save how you feel, and add a note if you like. Moods and mood notes stay in `data\diary.json` on your computer and aren't
sent to the AI with the diary. If you tell JOEL your mood by voice, those words do go through the AI like anything else you say to him.

## Give him another name
Open Settings and change **Name**. The wake word follows it unless you choose a different one. Or say *"Joel, I want to call you Nova"*.

## New things to try
- *"Find my quote PDF and move it to Documents"* · *"Rename it to Supplier quote"* · *"Undo that"*
- *"Make an Excel file of these suppliers and prices…"* · *"Make B2 bold and yellow"* · *"Add a heading to my meeting notes"*
- *"Whenever a PDF lands in Downloads, move it to Documents/Invoices"* (you approve the rule once)
- *"Summarise this page: example.com/article"* · *"Use your browser to find train times to Brighton"*
- *"Click Export in this window"* · *"Use the menu File > Export > PDF"* · *"Turn on dark mode"*
- *"What do you remember about my family?"* · *"Search my Obsidian vault for the press layout"*
- Mac: *"Add milk to Apple Reminders for 6 pm"* · *"Text Maya that I'm running late"* (you approve every text)

## Staying safe
Anything risky shows a pop-up — **Allow** or **Don't Allow** (the default; no answer in a minute counts as no).
Menu › Behind the scenes › **Approvals history** lists every answer. JOEL never types or saves passwords, card or account numbers.

## The tray / menu-bar icon
JOEL's icon (Windows: bottom-right tray, Mac: top menu bar) can open his window, restart him, open his log, switch
**Start at login** on or off, and quit. If JOEL crashes he restarts by himself.

## Connect your accounts
Open **Accounts** on the left and pick a service. Each one shows its own short steps.
- **Gmail, iCloud, Yahoo**: an *app password* you make on their site, not your normal password.
- **Outlook**: Microsoft's own sign-in page, for mail and calendars together.
- **Google Calendar**: its *Secret address in iCal format*. Add one for each calendar.
- **Apple Calendar**: an app-specific password. All your iCloud calendars come along.
- **Any link** and **CalDAV**: school, sports, Fastmail, Nextcloud and others.

You can add as many as you like. JOEL checks them all when you ask about your mail or your day.

## Things to try
| Say | What happens |
|---|---|
| "Joel, good morning" | Briefing: date, time, weather, calendar, unread email, reminders, battery |
| "Joel, what's on my screen?" / "explain this error" / "help me with this question" | He looks at the window you're using |
| "Joel, check my email" / "read the second one" / "any emails from Mum?" | Gmail |
| "Joel, email Mr Khan saying I'll hand it in Monday" | He drafts it, reads it back, and only sends when you say yes |
| "Joel, what's on my calendar today?" / "am I free tomorrow?" | Outlook Calendar — plus a heads-up 10 minutes before events |
| "Joel, play Blinding Lights on Spotify" | Opens Spotify search (Free accounts can't auto-play specific songs) |
| "Joel, what did we talk about yesterday?" | He remembers past conversations |
| "Joel, what's the latest football news?" | Live answer from the web |
| "Joel, what's the weather in London?" | Weather anywhere (your CITY by default) |
| "Joel, remind me at 5 pm to call Mum" | Spoken reminder at 5 pm (also "tomorrow at 9", "in 20 minutes") |
| "Joel, set a timer for 10 minutes for pasta" | Countdown shown in the HUD |
| "Joel, what reminders do I have?" / "cancel the pasta timer" | Manage reminders and timers |
| "Joel, remember that my favourite team is Arsenal" | He remembers it from now on |
| "Joel, what do you remember about me?" / "forget my favourite team" | Manage his memory |
| "Joel, open my book report" | Finds and opens files in Desktop, Documents, Downloads, OneDrive… |
| "Joel, open my latest download" / "open my school folder" | Newest download / any folder |
| "Joel, open Discord" | Any app in your Start menu |
| "Joel, switch to Word" / "minimise Chrome" / "show the desktop" | Window control |
| "Joel, new tab" / "close this tab" / "switch to the YouTube tab" | Browser tab control |
| "Joel, play lofi on YouTube" / "pause" / "next song" | Music and video |
| "Joel, turn it up" / "mute" / "set the volume to 30" | Volume |
| "Joel, take a screenshot" | Saved to Pictures › Screenshots |
| "Joel, type: see you at 7" | Types into the window you're using |
| "Joel, lock my computer" / "how's my battery?" | System |
| "Joel, run diagnostics" | Full system status report |
| "Joel, learn my voice" / "learn Maya's voice" | Teaches him who's who — read 3 sentences after the beeps |
| "Joel, who am I?" / "what voices do you know?" / "forget Maya's voice" | Voice recognition |
| "Joel, summarise what I've selected" / "translate this" | Works on highlighted text in any app |
| "Joel, what did I copy?" / "copy that" | Clipboard |
| "Joel, focus for 25 minutes on maths" | Focus session; he tells you when to take a break |
| "Joel, start a stopwatch" / "how long has it been?" / "stop the stopwatch" | Stopwatch |
| "Joel, brightness to 40" / "make the screen brighter" | Laptop screen brightness |
| "Joel, flip a coin" / "roll two dice" / "pick between pizza, sushi or tacos" | Fun |
| "Joel, put the laptop to sleep" | He'll check with you first |
| "Joel, what can you do?" | He'll tell you |

## Even more
| Say | What happens |
|---|---|
| "Hey Joel, study mode" / "good night" / "focus mode" | Routines: several actions at once |
| "Hey Joel, create a routine called gaming mode: volume 70, open Discord, open Steam" | Make your own |
| "Hey Joel, what do my science notes say about photosynthesis?" | Searches your own Word/PowerPoint/PDF/text files in Documents & Desktop |
| "Hey Joel, translate to Spanish" | Live interpreter: speak either language, he says it in the other. "Stop translating" or Esc to end |
| "Hey Joel, make it bold" / "next slide" / "undo that" | Keyboard shortcuts in whatever app you're using |
| "Hey Joel, tidy up my downloads" / "undo the tidy-up" | Sorts Downloads into folders (asks first) |
| "Hey Joel, turn off Bluetooth" / "turn on Wi-Fi" / "do not disturb" | Radios and notifications |
| "Hey Joel, shut down the laptop" / "restart" / "cancel the shutdown" | Asks first; 1-minute countdown |
| "Hey Joel, put football on Thursday at 5" | Opens Outlook with the event filled in — click Save |
| "Hey Joel, save Mum's number 07700 900123" then "WhatsApp Mum I'll be late" | Reads it back, sends when you say yes |
| "Hey Joel, what's the news?" | Headlines (also in the Today panel) |
| "Hey Joel, change the theme to lagoon" (cosmos, orchid, ember, copper, citrus, moss, lagoon, arctic, cobalt, plum, mono, paper, sand) | The whole look: background and both reactor colours |
| "Hey Joel, mini mode" (or right-click the reactor) | Small always-on-top reactor; right-click again for full size |
| "Hey Joel, back yourself up" / "restore from backup" | Backups go to Documents › JOEL Backups |
| "Hey Joel, what's wrong with you?" / "why are you slow?" | He checks his own log and explains |

**Quiet hours** (10 pm – 7 am): softer voice, no chimes, only important alerts.

**Offline brain (optional):** install Ollama from https://ollama.com, then in a terminal run
`ollama pull qwen2.5:3b` (about 2 GB). When the internet drops, JOEL switches to it automatically.

## Customise him — open `config.py` in Notepad
- `USER_TITLE` — "sir", "ma'am", "boss", or your name
- `CITY` — your city for the weather
- `PERSONALITY` — how he talks (currently casual and friendly)
- `VOICE_LOCK` — `True` = he only responds to voices he's learned (needs "learn my voice" first)
- `VOICE_MATCH_THRESHOLD` — raise (e.g. 0.55) if he mistakes others for you, lower (0.35) if he doesn't recognise you
- `NEURAL_VOICE` — `en-GB-RyanNeural` (current), `en-GB-ThomasNeural`, `en-GB-SoniaNeural` (female)
- `NEURAL_RATE` — speaking speed, e.g. `"-10%"` or `"+15%"`
- `FOLLOW_UP_SECONDS` — reply-without-"Joel" window; set `0` in noisy rooms
- `SOUND_EFFECTS` — chimes on/off
- `BARGE_IN` / `BARGE_IN_SENSITIVITY` — interrupting by talking; raise the number (e.g. 3.5) if he stops for his own voice on laptop speakers, lower it (e.g. 1.8) if he doesn't notice you
- `WAKE_ENGINE` — `"transcribe"` (default: say "Hey Joel" or just "Joel") or `"offline"` (old offline detector — its downloaded model only understands one built-in phrase, not "Hey Joel")
- `WAKE_WORD_THRESHOLD` — raise to 0.65 if he wakes by mistake, lower to 0.35 if he misses you
- `GROQ_SPEECH_MODEL` — `whisper-large-v3` (most accurate) or `whisper-large-v3-turbo` (slightly faster)
- `THEME`, `NEWS_TICKER`, `QUIET_HOURS`, `STREAM_REPLIES`, `KNOWLEDGE_FOLDERS`
- `WAKE_WORDS` — words he wakes up to

Restart JOEL after changing settings.

## Several API keys (automatic switching)
Open **More › API keys**, pick an AI and paste a key. You can also run `scripts/set_api_key.bat` and choose **A = add another key**. Add as many keys as you like, from any providers.
When a key hits its limit (rate limit, daily quota, out of credit, or rejected), JOEL rests it and carries straight on with
the next one, then goes back to your main brain once its limit resets. Settings are in `config.py`
(`ROTATE_KEYS`, `BRAIN_ROTATION`, `BACKUP_MODELS`); rested keys are remembered in `data/key_status.json` (no keys stored there).

## Other files
- `scripts/set_api_key.bat` — choose which AI powers JOEL (Groq, OpenAI, Claude, Gemini, OpenRouter, Mistral, DeepSeek, xAI, Together, Cerebras, Ollama or any OpenAI-compatible server), paste its key and pick a model (this is also where you change the Groq key used for speech recognition, web search and screen vision)
- `scripts/update_joel.bat` — installs any new parts after an upgrade
- `scripts/add_to_startup_windows.bat` — start JOEL when you log in
- `data\` — his memory, reminders, learned voices, sounds and icon

## Troubleshooting
| Problem | Fix |
|---|---|
| He doesn't hear you | Run `python app/list_mics.py` and set `MIC_INDEX` in config.py; check Windows microphone privacy settings |
| Mac: "macOS needs permission first" | System Settings › Privacy & Security › **Accessibility** (keys, typing, windows) or **Screen Recording** (seeing the screen): switch on JOEL or Terminal, then restart him |
| Mac: the .command files won't open | Run `bash install_mac_linux.sh` in Terminal once — it makes them double-clickable |
| He reacts to background talk | Set `FOLLOW_UP_SECONDS = 0` |
| He stops talking by himself | Raise `BARGE_IN_SENSITIVITY` to 3.5, or use headphones |
| "... key rejected" | Add a new key under More › API keys |
| "Couldn't find a working model" | Set `BRAIN_MODEL` in config.py to a model name your provider lists |
| "Free usage limit" | Wait a minute; Groq's free tier has per-minute limits |
| Anything else | Run `scripts/run_joel_debug.bat` and screenshot the error |
