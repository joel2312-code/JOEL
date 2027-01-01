"""
JOEL's "hands": things he can actually do on your computer.

The AI reads the descriptions in TOOLS and decides by itself when to use each one,
so "should I take an umbrella?" triggers the weather tool without the word "weather".

To add a new skill:
  1. Write a function that returns a short text result.
  2. Add a description of it to TOOLS.
  3. Add it to the FUNCTIONS dictionary at the bottom.
"""

import json
import platform
import subprocess
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

import errlog
import config

TURN = 0  # counts the user's requests (lets send_email tell a fresh "yes" from the same request)
import desktop
import features
import accounts
import extras
import macos

SYSTEM = platform.system()  # "Windows", "Darwin" (Mac) or "Linux"

_speak = print  # replaced by JOEL's real voice at start-up


def set_speaker(speak_function):
    global _speak
    _speak = speak_function


# --------------------------------------------------------------------------- skills

def _fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "JOEL-assistant"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


WEATHER_CODES = {
    0: "clear skies", 1: "mostly clear skies", 2: "partly cloudy skies", 3: "overcast skies",
    45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "heavy freezing drizzle", 61: "light rain", 63: "rain",
    65: "heavy rain", 66: "freezing rain", 67: "heavy freezing rain", 71: "light snow",
    73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
    95: "a thunderstorm", 96: "a thunderstorm with hail", 99: "a severe thunderstorm with hail",
}


def get_weather(city=None):
    """Current weather and today's forecast from Open-Meteo (free, no key needed)."""
    city = city or config.CITY
    geo = _fetch_json(
        "https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(city)
    )
    if not geo.get("results"):
        return f"Could not find a place called {city}."
    place = geo["results"][0]
    data = _fetch_json(
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={place['latitude']}&longitude={place['longitude']}"
        "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        "&timezone=auto&forecast_days=1" + _units()
    )
    now, today = data["current"], data["daily"]
    deg, wind = ("°F", "mph") if _fahrenheit() else ("°C", "km/h")
    return (
        f"{place['name']}: {round(now['temperature_2m'])}{deg} now "
        f"(feels like {round(now['apparent_temperature'])}{deg}), "
        f"{WEATHER_CODES.get(now['weather_code'], 'unknown conditions')}, "
        f"wind {round(now['wind_speed_10m'])} {wind}. "
        f"Today: high {round(today['temperature_2m_max'][0])}{deg}, "
        f"low {round(today['temperature_2m_min'][0])}{deg}, "
        f"{today['precipitation_probability_max'][0]}% chance of rain."
    )


def _fahrenheit():
    return str(getattr(config, "TEMPERATURE_UNIT", "C")).strip().upper().startswith("F")


def _units():
    return "&temperature_unit=fahrenheit&wind_speed_unit=mph" if _fahrenheit() else ""


def weather_brief(city=None):
    """Short weather line for the HUD, e.g. '25°C CLEAR SKIES'."""
    city = city or config.CITY
    geo = _fetch_json("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(city))
    place = geo["results"][0]
    now = _fetch_json(
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={place['latitude']}&longitude={place['longitude']}&current=temperature_2m,weather_code"
        + _units()
    )["current"]
    unit = "°F" if _fahrenheit() else "°C"
    return f"{round(now['temperature_2m'])}{unit} {WEATHER_CODES.get(now['weather_code'], '').upper()}"


def open_website(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}"


def search_web(query):
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(query))
    return f"Opened Google search results for '{query}'"


def play_on_youtube(query):
    webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query))
    return f"Opened YouTube results for '{query}'"


WINDOWS_APPS = {
    "notepad": "notepad", "calculator": "calc", "paint": "mspaint", "file explorer": "explorer",
    "explorer": "explorer", "command prompt": "cmd", "task manager": "taskmgr",
    "settings": "ms-settings:", "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "chrome": "chrome", "edge": "msedge", "spotify": "spotify:", "camera": "microsoft.windows.camera:",
}
MAC_APPS = {
    "notepad": "TextEdit", "calculator": "Calculator", "file explorer": "Finder",
    "explorer": "Finder", "finder": "Finder", "settings": "System Settings",
    "terminal": "Terminal", "chrome": "Google Chrome", "spotify": "Spotify", "safari": "Safari",
    "word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint",
    "music": "Music", "camera": "Photo Booth", "edge": "Microsoft Edge", "task manager": "Activity Monitor",
    "command prompt": "Terminal", "paint": "Preview", "mail": "Mail", "messages": "Messages",
    "calendar": "Calendar", "notes": "Notes", "app store": "App Store", "system preferences": "System Settings",
    "control panel": "System Settings", "photos": "Photos", "maps": "Maps", "facetime": "FaceTime",
}


def open_app(app_name):
    name = app_name.lower().strip()
    try:
        if SYSTEM == "Windows":
            launched = desktop.launch_start_app(app_name)  # anything in the Start menu
            if launched:
                return launched
            target = WINDOWS_APPS.get(name, name)
            subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
        elif SYSTEM == "Darwin":
            if name in MAC_APPS and macos.open_app(MAC_APPS[name]):
                return f"Launched {MAC_APPS[name]}."
            launched = desktop.launch_start_app(app_name)  # anything in Applications, matched by name
            if launched:
                return launched
            if not macos.open_app(app_name):
                return f"Could not find an app called {app_name}."
        else:
            subprocess.Popen([name.replace(" ", "-")])
        return f"Launched {app_name}"
    except Exception as error:
        return f"Could not open {app_name}: {error}"


def _press_key(code, times=1):
    """Windows: simulate a media/volume key on the keyboard."""
    import ctypes
    import time
    for _ in range(times):
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)  # key up
        time.sleep(0.01)


def set_volume(level):
    level = max(0, min(100, int(level)))
    if SYSTEM == "Windows":
        _press_key(VK["volume_down"], 50)          # each step is 2%: go to 0 first...
        _press_key(VK["volume_up"], round(level / 2))  # ...then up to the level
    elif SYSTEM == "Darwin":
        subprocess.run(["osascript", "-e", f"set volume output volume {level}"])
    else:
        subprocess.run(["amixer", "-D", "pulse", "sset", "Master", f"{level}%"], capture_output=True)
    return f"Volume set to about {level} percent."


def change_volume(direction, amount=10):
    amount = max(2, min(100, int(amount)))
    if SYSTEM == "Windows":
        if direction == "mute":
            _press_key(VK["volume_mute"])
            return "Toggled mute."
        _press_key(VK["volume_up" if direction == "up" else "volume_down"], round(amount / 2))
        return f"Volume turned {direction} by about {amount} percent."
    if SYSTEM == "Darwin":
        if direction == "mute":
            subprocess.run(["osascript", "-e", "set volume output muted not (output muted of (get volume settings))"])
            return "Toggled mute."
        sign = "+" if direction == "up" else "-"
        subprocess.run(["osascript", "-e",
                        f"set volume output volume ((output volume of (get volume settings)) {sign} {amount})"])
        return f"Volume turned {direction}."
    arg = "toggle" if direction == "mute" else f"{amount}%{'+' if direction == 'up' else '-'}"
    subprocess.run(["amixer", "-D", "pulse", "sset", "Master", arg], capture_output=True)
    return f"Volume {direction}."


def media_control(action):
    """Play/pause, next or previous track in whatever is playing (Spotify, YouTube, etc.)."""
    if action not in ("play_pause", "next", "previous", "stop"):
        return "Unknown media action."
    if SYSTEM == "Windows":
        _press_key(VK[action])
    elif SYSTEM == "Darwin":
        try:
            app = macos.media(action)
        except Exception as error:
            return f"Couldn't control the music ({str(error)[:100]})."
        if not app:
            return "Nothing's playing in Spotify or Music. (Browser videos can be paused with the space bar.)"
        return f"{app}: {action.replace('_', ' ')}."
    else:
        linux = {"play_pause": "play-pause", "next": "next", "previous": "previous", "stop": "stop"}
        subprocess.run(["playerctl", linux[action]], capture_output=True)
    return f"Media: {action.replace('_', ' ')}."


def lock_computer():
    if SYSTEM == "Windows":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    elif SYSTEM == "Darwin":
        macos.lock_screen()
    else:
        subprocess.run(["loginctl", "lock-session"])
    return "Computer locked."


def system_status():
    """Battery level and charging state."""
    if SYSTEM == "Windows":
        import ctypes

        class PowerStatus(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                        ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

        status = PowerStatus()
        ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        percent = status.BatteryLifePercent & 0xFF
        if percent == 255:
            return "No battery detected; running on mains power."
        plugged = "plugged in" if status.ACLineStatus == 1 else "on battery"
        return f"Battery at {percent} percent, {plugged}."
    if SYSTEM == "Darwin":
        try:
            percent, charging = macos.battery()
        except Exception as _err:
            errlog.note('skills.system_status', _err)
            return "Battery information unavailable."
        if percent is None:
            return "No battery detected; running on mains power."
        return f"Battery at {percent:.0f} percent, {'charging' if charging else 'on battery'}."
    try:
        capacity = Path("/sys/class/power_supply/BAT0/capacity").read_text().strip()
        state = Path("/sys/class/power_supply/BAT0/status").read_text().strip()
        return f"Battery at {capacity} percent, {state.lower()}."
    except OSError:
        return "Battery information unavailable."


# ------------------------------------------------------------- descriptions for the AI

def _tool(name, description, properties=None, required=None):
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": properties or {}, "required": required or []},
    }


TOOL_IDS = ["catchup", "plan", "meeting", "mailtasks", "screen", "find", "organise", "rename", "copied", "week",
            "checkup", "clips", "duplicates", "space", "screentime", "workspaces", "battery", "awake", "power", "breaks"]   # the Tools page
TOOLS = [
    _tool("get_weather", "Get current weather and today's forecast. Use for any weather, "
          "temperature, rain, umbrella or what-to-wear question.",
          {"city": {"type": "string", "description": "City name. Omit to use the user's home city."}}),
    _tool("open_website", "Open a website in the browser.",
          {"url": {"type": "string", "description": "e.g. youtube.com"}}, ["url"]),
    _tool("search_web", "Open a Google search in the browser so the user can see results.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("play_on_youtube", "Search YouTube for a song, video or channel and open the results.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("open_app", "Open (launch) an application, e.g. notepad, calculator, Spotify, Discord, Word. "
          "If the app is already open and the user wants to go to it, use switch_to_window instead.",
          {"app_name": {"type": "string"}}, ["app_name"]),
    _tool("set_timer", "Start a countdown timer (shown in the HUD). JOEL announces when it finishes.",
          {"minutes": {"type": "number", "description": "Length in minutes; 0.5 = 30 seconds."},
           "label": {"type": "string", "description": "Short name, e.g. 'pasta'."}}, ["minutes"]),
    _tool("set_reminder", "Remind the user about something at a specific time; JOEL says it out loud then. "
          "Use for 'remind me at 5pm to...', 'remind me tomorrow at 9 to...', 'remind me in 20 minutes to...'.",
          {"text": {"type": "string", "description": "What to remind them about."},
           "when": {"type": "string", "description": "e.g. '17:30', '5pm', 'tomorrow 9am', 'in 20 minutes', "
                    "or 'YYYY-MM-DD HH:MM'."},
           "urgent": {"type": "boolean", "description": "True only if the user says it's urgent or important - "
                      "urgent reminders still get through focus mode."}}, ["text", "when"]),
    _tool("list_reminders", "List upcoming reminders and running timers."),
    _tool("cancel_reminder", "Cancel a reminder or timer by name, or 'all'.",
          {"which": {"type": "string"}}, ["which"]),
    _tool("remember", "Permanently remember a fact about the user or their preferences "
          "(e.g. 'my favourite team is Arsenal'). Write it as a short fact about the user.",
          {"fact": {"type": "string"}}, ["fact"]),
    _tool("recall_memory", "Look up what you remember about the user on a topic (by meaning), e.g. 'my family', "
          "'food I like'. Use when they ask what you know or remember about something.",
          {"question": {"type": "string"}}, ["question"]),
    _tool("forget", "Forget remembered facts matching some words, or 'everything'.",
          {"what": {"type": "string"}}, ["what"]),
    _tool("list_memories", "List everything the user has asked JOEL to remember."),
    _tool("web_answer", "Look up live information on the internet and get an answer: news, sports scores, "
          "prices, opening times, recent events, or any fact that may have changed. Prefer this over "
          "search_web when the user wants an answer spoken rather than a browser opened.",
          {"question": {"type": "string"}}, ["question"]),
    _tool("daily_briefing", "Get a briefing: date, time, weather, today's reminders and battery. Use when the "
          "user says good morning or asks for a briefing or what's happening today."),
    _tool("run_diagnostics", "Full system status report: processor, memory, battery, disk space, internet, "
          "uptime. Use for 'run diagnostics', 'system status', 'how's the computer doing'."),
    _tool("take_screenshot", "Take a screenshot of the whole screen."),
    _tool("type_text", "Type text into the window the user is using (dictation), e.g. 'type hello everyone'.",
          {"text": {"type": "string", "description": "Exactly what to type. Use \\n for a new line."}}, ["text"]),
    _tool("learn_voice", "Learn someone's voice so JOEL recognises who is speaking. Use for 'learn my voice', "
          "'remember my voice', 'learn Maya's voice'. It guides them through reading 3 sentences.",
          {"name": {"type": "string", "description": "The person's name, or 'owner' for the main user if "
                    "they didn't give one."}}),
    _tool("forget_voice", "Forget a learned voice by name, or 'all'.", {"name": {"type": "string"}}, ["name"]),
    _tool("list_voices", "List the voices JOEL can recognise."),
    _tool("who_is_speaking", "Say whose voice JOEL thinks is speaking ('who am I?', 'do you recognise me?')."),
    _tool("read_clipboard", "Read the text the user has copied, e.g. 'what did I copy?', 'summarise what I copied'."),
    _tool("copy_to_clipboard", "Put text on the clipboard so the user can paste it (e.g. 'copy that').",
          {"text": {"type": "string"}}, ["text"]),
    _tool("get_selected_text", "Get the text the user has highlighted in any app, to read, summarise, explain, "
          "translate or fix it ('summarise this', 'what does this say', 'translate what I've selected')."),
    _tool("start_focus", "Start a focus / study / pomodoro session; JOEL says when it's break time.",
          {"minutes": {"type": "number", "description": "Default 25."},
           "task": {"type": "string", "description": "Optional: what they're working on."}}),
    _tool("focus_mode", "Focus mode: JOEL goes quiet, the HUD dims, and only timers and urgent things interrupt; "
          "everything else is saved and read out when focus ends. Use for 'focus mode', 'don't disturb me', "
          "'I need to concentrate', 'quiet mode for an hour', 'end focus mode'. (For a timed study/pomodoro "
          "session with a break reminder, use start_focus instead - it switches focus mode on too.)",
          {"action": {"type": "string", "enum": ["on", "off", "status"]},
           "minutes": {"type": "number", "description": "Optional: how long. Leave out for 'until I say so'."}},
          ["action"]),
    _tool("habit_check_in", "Log a habit as done, to build a daily streak: 'I drank water today', 'I went for a "
          "run', 'did my reading', 'log meditation'. Creates the habit the first time.",
          {"habit": {"type": "string", "description": "Short, consistent habit name, e.g. 'drink water', 'run', "
                     "'read', 'meditate'."},
           "day": {"type": "string", "enum": ["today", "yesterday"], "description": "Default today."}}, ["habit"]),
    _tool("habit_status", "Say the user's habit streaks ('how are my streaks?', 'how many days of running?').",
          {"habit": {"type": "string", "description": "Optional: one habit. Empty for all."}}),
    _tool("habit_undo", "Remove a habit check-in logged by mistake.",
          {"habit": {"type": "string"}, "day": {"type": "string", "enum": ["today", "yesterday"]}}, ["habit"]),
    _tool("habit_remove", "Stop tracking a habit altogether.", {"habit": {"type": "string"}}, ["habit"]),
    _tool("look_through_camera", "Take ONE photo with the webcam and look at it. Only when the user explicitly "
          "asks you to use the camera or look at something they're showing you: 'open the camera', 'take a photo', "
          "'what am I holding?', 'look at this', 'what is this plant?', 'can you see this?'. Never use it on your "
          "own initiative, and never say the camera is open or that you can see something without calling it.",
          {"question": {"type": "string", "description": "What they want to know about the photo."}}),
    _tool("set_camera_access", "Switch JOEL's camera permission on or off. Only when the user explicitly asks to "
          "turn on / allow / enable (or turn off / disable) the camera.",
          {"enabled": {"type": "boolean"}}, ["enabled"]),
    _tool("stopwatch", "Start, check or stop a stopwatch.",
          {"action": {"type": "string", "enum": ["start", "check", "stop"]}}, ["action"]),
    _tool("set_brightness", "Set the laptop screen brightness to a level, or change it up/down.",
          {"level": {"type": "integer", "description": "0-100"},
           "change": {"type": "integer", "description": "e.g. 20 brighter or -20 dimmer (when no level given)"}}),
    _tool("random_choice", "Flip a coin, roll dice, pick a random number, or pick randomly from options.",
          {"kind": {"type": "string", "enum": ["coin", "dice", "number", "pick"]},
           "options": {"type": "array", "items": {"type": "string"}},
           "sides": {"type": "integer"}, "count": {"type": "integer"},
           "low": {"type": "integer"}, "high": {"type": "integer"}}, ["kind"]),
    _tool("sleep_computer", "Put the computer to sleep. Ask the user to confirm first, then call with confirmed=true.",
          {"confirmed": {"type": "boolean"}}),
    _tool("look_at_screen", "See what's on the user's screen and answer a question about it: 'what's on my screen', "
          "'explain this error', 'what does this say', 'summarise this page', 'help me with this question'.",
          {"question": {"type": "string", "description": "What to find out about the screen."},
           "scope": {"type": "string", "enum": ["window", "screen"],
                     "description": "'window' = the app they're using (default), 'screen' = everything."}}),
    _tool("clear_history", "Delete all saved chat history (past conversations with JOEL). Use when the user "
          "asks to clear, delete or wipe chat/conversation history. Not for browser history or remembered facts."),
    _tool("search_conversations", "Search past conversations with the user ('what did we talk about yesterday', "
          "'what was that film you recommended').",
          {"query": {"type": "string", "description": "Words to look for; empty for everything recent."},
           "days": {"type": "number", "description": "How many days back to search (default 30)."}}),
    _tool("check_email", "Check the user's inboxes (every connected account): newest emails with sender, subject and a preview.",
          {"count": {"type": "integer", "description": "How many (default 5, max 10)."},
           "unread_only": {"type": "boolean", "description": "Only unread (default true)."},
           "search": {"type": "string", "description": "Optional Gmail search, e.g. 'from:mum', 'homework', "
                      "'subject:invoice', 'newer_than:2d'."},
           "account": {"type": "string", "description": "Only when the user names one mailbox, e.g. 'work' or 'gmail'."}}),
    _tool("read_email", "Read a whole email: by its number from the last check_email list, or the newest "
          "one matching a Gmail search.",
          {"number": {"type": "integer"}, "search": {"type": "string"}}),
    _tool("send_email", "Send an email from the user's own mailbox. FIRST call without confirmed to get a draft, read "
          "it back, and only call with confirmed=true after the user clearly says yes.",
          {"to": {"type": "string", "description": "Full email address."}, "subject": {"type": "string"},
           "body": {"type": "string"}, "confirmed": {"type": "boolean"},
           "account": {"type": "string", "description": "Only when the user names one mailbox, e.g. 'work' or 'gmail'."}}, ["to", "subject", "body"]),
    _tool("find_email_address", "Find someone's email address from the user's recent mail.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("calendar_events", "What's in the user's calendars (all of them): today, tomorrow, a weekday, 'this week' "
          "or a YYYY-MM-DD date.", {"when": {"type": "string"}}),
    _tool("play_on_spotify", "Open Spotify searching for a song, artist, album or playlist.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("search_documents", "Search the user's own documents (Documents/Desktop: Word, PowerPoint, PDF, text) "
          "to answer questions about their notes, coursework, essays or files.",
          {"question": {"type": "string"}}, ["question"]),
    _tool("run_routine", "Run one of the user's routines (e.g. 'study mode', 'good night').",
          {"name": {"type": "string"}}, ["name"]),
    _tool("create_routine", "Create a routine: a name plus steps written as commands, e.g. name 'gaming mode', "
          "steps ['set volume to 70', 'open discord', 'open steam'].",
          {"name": {"type": "string"}, "steps": {"type": "array", "items": {"type": "string"}},
           "say": {"type": "string", "description": "What JOEL says when it runs (optional)."}},
          ["name", "steps"]),
    _tool("delete_routine", "Delete a routine.", {"name": {"type": "string"}}, ["name"]),
    _tool("list_routines", "List the user's routines."),
    _tool("press_keys", ("Press a keyboard shortcut in the user's current app. This is a Mac, so use cmd for "
          "shortcuts: 'cmd+b' (bold), 'cmd+z' (undo), 'cmd+shift+return' (PowerPoint slideshow), 'right' "
          "(next slide), 'cmd+s' (save), 'cmd+tab'. " if SYSTEM == "Darwin" else
          "Press a keyboard shortcut in the user's current app, e.g. 'ctrl+b' (bold), 'ctrl+z' "
          "(undo), 'f5' (start PowerPoint slideshow), 'right' (next slide), 'ctrl+s' (save), 'alt+tab'. ")
          + "Use your knowledge of app shortcuts for requests like 'make it bold' or 'next slide'.",
          {"keys": {"type": "string"}, "times": {"type": "integer"}}, ["keys"]),
    _tool("tidy_downloads", "Sort the Downloads folder into subfolders by type. First call without confirmed to "
          "get the plan, then with confirmed=true after the user agrees.", {"confirmed": {"type": "boolean"}}),
    _tool("undo_tidy", "Undo the last Downloads tidy-up."),
    # ---- files (only inside Desktop, Documents, Downloads by default; every change can be undone)
    _tool("find_files", "Find files by name in the user's Desktop, Documents and Downloads.",
          {"name": {"type": "string"}, "kind": {"type": "string", "description": "optional: pdf, word, excel, photo..."}},
          ["name"]),
    _tool("read_file", "Read a text, Word, PDF, PowerPoint, CSV or Excel file's contents (to answer questions about it "
          "or summarise it).", {"name": {"type": "string", "description": "File name or part of it."}}, ["name"]),
    _tool("create_file", "Create a new text/markdown file (or .docx) with some text.",
          {"name": {"type": "string"}, "text": {"type": "string"},
           "folder": {"type": "string", "description": "Desktop, Documents, Downloads or a subfolder like 'Documents/Work'."}},
          ["name"]),
    _tool("move_file", "Move a file to another folder.", {"name": {"type": "string"}, "to_folder": {"type": "string"}},
          ["name", "to_folder"]),
    _tool("rename_file", "Rename a file.", {"name": {"type": "string"}, "new_name": {"type": "string"}},
          ["name", "new_name"]),
    _tool("copy_file", "Copy a file (to another folder, or next to itself).",
          {"name": {"type": "string"}, "to_folder": {"type": "string"}}, ["name"]),
    _tool("trash_file", "Move a file to the Recycle Bin/Trash (asks the user first).", {"name": {"type": "string"}},
          ["name"]),
    _tool("undo_file_action", "Undo the last file change (create, move, rename, copy, trash, or an Excel/Word edit)."),
    _tool("watch_folder", "Set up a rule that sorts new files as they arrive, e.g. move new PDFs from Downloads to "
          "Documents/Invoices. Asks the user to approve once.",
          {"folder": {"type": "string"}, "destination": {"type": "string"},
           "kinds": {"type": "string", "description": "e.g. 'pdf', 'photo, video', or empty for all files"}},
          ["folder", "destination"]),
    _tool("list_watch_rules", "List the watched-folder rules."),
    _tool("remove_watch_rule", "Stop a watched-folder rule by its number.", {"number": {"type": "integer"}}, ["number"]),
    # ---- Excel & Word
    _tool("excel_read", "Read an Excel sheet (optionally a range like 'A1:D20').",
          {"name": {"type": "string"}, "sheet": {"type": "string"}, "cells": {"type": "string"}}, ["name"]),
    _tool("excel_create", "Create an Excel file from rows (first row = headers).",
          {"name": {"type": "string"}, "rows": {"type": "array", "items": {"type": "array", "items": {}}},
           "folder": {"type": "string"}}, ["name"]),
    _tool("excel_edit", "Change an Excel file: set a cell or range's value, add a row, or format it (bold, fill "
          "colour like '#FFFF00', number format like '0.00' or 'dd/mm/yyyy'). A backup is kept for undo.",
          {"name": {"type": "string"}, "cell": {"type": "string", "description": "e.g. B2 or A1:C1"},
           "value": {}, "sheet": {"type": "string"}, "bold": {"type": "boolean"}, "fill": {"type": "string"},
           "append_row": {"type": "array", "items": {}}, "number_format": {"type": "string"}}, ["name"]),
    _tool("word_read", "Read a Word document.", {"name": {"type": "string"}}, ["name"]),
    _tool("word_create", "Create a Word document. Lines starting '# ' become headings, '- ' bullet points.",
          {"name": {"type": "string"}, "text": {"type": "string"}, "folder": {"type": "string"},
           "title": {"type": "string"}}, ["name", "text"]),
    _tool("word_edit", "Change a Word document: append text or a heading, replace words, or make matching text "
          "bold / a font size. A backup is kept for undo.",
          {"name": {"type": "string"}, "append": {"type": "string"}, "heading": {"type": "string"},
           "find": {"type": "string"}, "replace": {"type": "string"}, "bold": {"type": "boolean"},
           "font_size": {"type": "number"}}, ["name"]),
    # ---- web
    _tool("read_webpage", "Read a web page's text (to summarise it or answer from it).", {"url": {"type": "string"}},
          ["url"]),
    _tool("browser_open", "Open a page in JOEL's own browser window, for web tasks that need clicking or forms "
          "(not just reading). Returns the page text, links and fields.", {"url": {"type": "string"}}, ["url"]),
    _tool("browser_read", "Read the page currently open in JOEL's browser."),
    _tool("browser_click", "Click a link or button (by its text) in JOEL's browser.", {"text": {"type": "string"}},
          ["text"]),
    _tool("browser_type", "Type into a field (by its label/placeholder) in JOEL's browser; press_enter submits.",
          {"field": {"type": "string"}, "text": {"type": "string"}, "press_enter": {"type": "boolean"}},
          ["field", "text"]),
    _tool("browser_back", "Go back a page in JOEL's browser."),
    _tool("browser_close", "Close JOEL's browser."),
    # ---- any app
    _tool("app_look", "List the buttons, fields, links, tabs and menus of the app window in front, so you can "
          "click things by name. Use before app_click."),
    _tool("app_click", "Click a button/link/tab by its name in the app in front.", {"name": {"type": "string"}},
          ["name"]),
    _tool("app_menu", "Use the menu bar of the app in front, e.g. 'File > Export > PDF'.", {"path": {"type": "string"}},
          ["path"]),
    _tool("dark_mode", "Turn the computer's dark mode on, off or toggle it.",
          {"state": {"type": "string", "enum": ["on", "off", "toggle"]}}),
    # ---- Obsidian
    _tool("vault_search", "Search the user's Obsidian vault notes.", {"query": {"type": "string"}}, ["query"]),
    _tool("vault_read", "Read a note from the Obsidian vault.", {"name": {"type": "string"}}, ["name"]),
    _tool("vault_list", "List notes in the Obsidian vault (optionally in a folder).", {"folder": {"type": "string"}}),
    _tool("vault_save", "Save a new note to the Obsidian vault, or append to one (asks the user first).",
          {"title": {"type": "string", "description": "Note name, may include a folder like 'Work/Ideas'."},
           "text": {"type": "string"}, "append": {"type": "boolean"}}, ["title", "text"]),
    _tool("power_action", "Shut down, restart, sign out, or cancel a pending shutdown. Needs confirmed=true "
          "after the user agrees (except cancel).",
          {"action": {"type": "string", "enum": ["shutdown", "restart", "logoff", "cancel"]},
           "confirmed": {"type": "boolean"}}, ["action"]),
    _tool("set_radio", "Turn Wi-Fi or Bluetooth on or off.",
          {"kind": {"type": "string", "enum": ["wifi", "bluetooth"]},
           "state": {"type": "string", "enum": ["on", "off"]}}, ["kind", "state"]),
    _tool("do_not_disturb", "Help the user turn on Do Not Disturb / silence notifications."),
    _tool("add_calendar_event", "Add an event to the user's calendar (opens it filled in; they click Save).",
          {"title": {"type": "string"}, "start": {"type": "string", "description": "e.g. 'thursday 5pm' as "
           "'YYYY-MM-DD HH:MM', or 'tomorrow 9am'"}, "end": {"type": "string"}, "location": {"type": "string"}},
          ["title", "start"]),
    _tool("save_contact", "Save someone's phone number for WhatsApp.",
          {"name": {"type": "string"}, "phone": {"type": "string"}}, ["name", "phone"]),
    _tool("send_whatsapp", "Send a WhatsApp message. First call without confirmed to get a draft, read it back, "
          "and call with confirmed=true only after the user says yes.",
          {"to": {"type": "string"}, "message": {"type": "string"}, "confirmed": {"type": "boolean"}},
          ["to", "message"]),
    _tool("list_contacts", "List saved WhatsApp contacts."),
    _tool("news_headlines", "Today's top news headlines.", {"count": {"type": "integer"}}),
    _tool("backup_joel", "Back up JOEL's memory, voices, reminders and settings."),
    _tool("restore_joel", "Restore JOEL from the latest backup (needs confirmed=true after the user agrees).",
          {"confirmed": {"type": "boolean"}}),
    _tool("diagnose_myself", "Check JOEL's own log for problems ('what's wrong with you', 'why are you slow', "
          "'run a self check')."),
    _tool("change_theme", "Change JOEL's colour: a preset theme (cosmos, orchid, ember, copper, citrus, moss, lagoon, arctic, cobalt, plum, mono, paper, sand), any colour "
          "name ('pink', 'neon green', 'gold') or a hex code like '#ff00aa'.",
          {"theme": {"type": "string", "description": "theme name, colour name or #hex"}}, ["theme"]),
    _tool("keep_awake", "Stop the laptop going to sleep for some hours (0 = back to normal).", {"hours": {"type": "number"}}, ["hours"]),
    _tool("power_timer", "Put the laptop to sleep or shut it down after some minutes (0 = cancel the timer).", {
        "minutes": {"type": "number"}, "kind": {"type": "string", "enum": ["sleep", "shutdown"]}}, ["minutes"]),
    _tool("battery_guard", "Tell the user when the battery is charged enough to unplug and when it's getting low.", {
        "on": {"type": "boolean"}, "high": {"type": "integer"}, "low": {"type": "integer"}}, ["on"]),
    _tool("break_reminder", "Remind the user to take a break after this many minutes of using the laptop (0 = off).", {"minutes": {"type": "integer"}}, ["minutes"]),
    _tool("screen_time", "How long the user has used the laptop today and in which apps."),
    _tool("laptop_checkup", "Check the laptop: free space, memory, what starts with Windows, battery health."),
    _tool("open_workspace", "Open one of the user's saved workspaces: a set of apps, websites and files.", {"name": {"type": "string"}}, ["name"]),
    _tool("open_tool", "Open and start one of the tools on the Tools page: catchup (unread mail, calendar and to-dos in short), plan (plan today), meeting (prepare for "
          "the next meeting), mailtasks (find to-dos in the mail), screen (copy text from the screen), find (find a file by describing it), organise (sort a folder), "
          "rename (clear names for vaguely named files), checkup (laptop check-up), copied (sum up the clipboard), week (weekly review), clips (clipboard history), duplicates, space (big files), and settings "
          "pages for the rest.", {"tool": {"type": "string", "enum": TOOL_IDS}}, ["tool"]),
    _tool("add_task", "Add one thing to the user's to-do list (no time attached; for a time use a reminder).", {"text": {"type": "string"}}, ["text"]),
    _tool("complete_task", "Tick something off the to-do list.", {"which": {"type": "string"}}, ["which"]),
    _tool("remove_task", "Take something off the to-do list without doing it.", {"which": {"type": "string"}}, ["which"]),
    _tool("list_tasks", "Read the to-do list."),
    _tool("write_diary", "Write (or rewrite) today's entry in your own diary about what you did for the user today. Read the "
          "entry out afterwards."),
    _tool("read_diary", "Read a diary entry: 'today', 'yesterday', a weekday or YYYY-MM-DD.", {"when": {"type": "string"}}),
    _tool("log_mood", "Save how the user says they feel today. Only use it when they tell you themselves; never guess. Say back what "
          "the tool returns.", {"mood": {"type": "string", "enum": ["rough", "low", "okay", "good", "great"]},
                                "note": {"type": "string", "description": "Their own words, if they gave a reason."}}, ["mood"]),
    _tool("rename_assistant", "Change the assistant's own name and wake word, only when the user clearly asks for it "
          "('call yourself Nova', 'I want to rename you').", {"name": {"type": "string"}}, ["name"]),
    _tool("hud_mode", "Switch the HUD between mini mode (small, always on top) and full size.",
          {"mode": {"type": "string", "enum": ["mini", "full"]}}, ["mode"]),
    _tool("start_translation", "Start live translation: JOEL translates everything said between English and "
          "another language out loud until told to stop.",
          {"language": {"type": "string", "description": "e.g. Arabic, Hindi, Malayalam, French"}}, ["language"]),
    _tool("set_volume", "Set the computer's speaker volume to an exact level.",
          {"level": {"type": "integer", "description": "0 to 100"}}, ["level"]),
    _tool("change_volume", "Turn the volume up or down, or toggle mute.",
          {"direction": {"type": "string", "enum": ["up", "down", "mute"]},
           "amount": {"type": "integer", "description": "Percent to change by, default 10."}}, ["direction"]),
    _tool("media_control", "Control music or video that is playing: pause, resume, skip or go back.",
          {"action": {"type": "string", "enum": ["play_pause", "next", "previous", "stop"]}}, ["action"]),
    _tool("lock_computer", "Lock the computer screen."),
    _tool("open_file", "Find a file in the user's Desktop, Documents, Downloads, Pictures, Music, Videos "
          "and OneDrive folders by (part of) its name, and open it.",
          {"name": {"type": "string", "description": "Words from the file name, e.g. 'maths homework'."},
           "kind": {"type": "string", "description": "Optional type: pdf, word, excel, powerpoint, photo, "
                    "video, music, text, code, zip."}}, ["name"]),
    _tool("open_folder", "Open a folder: Desktop, Documents, Downloads, Pictures, Music, Videos, This PC, "
          "Recycle Bin, or any folder in the user's personal folders by name.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("open_latest_file", "Open the newest file in a folder, e.g. 'my latest download'.",
          {"folder": {"type": "string", "description": "downloads (default), desktop, documents, pictures..."},
           "kind": {"type": "string", "description": "Optional type, e.g. pdf or photo."}}),
    _tool("list_windows", "List the windows currently open on the screen."),
    _tool("switch_to_window", "Bring an open window to the front, e.g. 'switch to Word' or 'go to Chrome'.",
          {"name": {"type": "string", "description": "App name or words from the window title."}}, ["name"]),
    _tool("window_action", "Minimise, maximise, restore or close a window, or show the desktop.",
          {"name": {"type": "string", "description": "Which window; use 'this' for the current one."},
           "action": {"type": "string", "enum": ["minimize", "maximize", "restore", "close", "show_desktop"]}},
          ["action"]),
    _tool("browser_tab", "Control browser tabs: new, close, next, previous, reopen a closed tab, refresh, "
          "back, forward, go to tab by number, or find a tab by its title (e.g. 'the YouTube tab').",
          {"action": {"type": "string", "enum": ["new", "close", "next", "previous", "reopen", "refresh",
                                                 "back", "forward", "number", "find"]},
           "number": {"type": "integer", "description": "Tab number for action 'number' (9 = last tab)."},
           "name": {"type": "string", "description": "Words from the tab title for action 'find'."}},
          ["action"]),
    _tool("system_status", "Get the laptop's battery level and whether it is charging."),
]

FUNCTIONS = {
    "get_weather": get_weather, "open_website": open_website, "search_web": search_web,
    "play_on_youtube": play_on_youtube, "open_app": open_app, "set_timer": features.set_timer,
    "set_reminder": features.set_reminder, "list_reminders": features.list_reminders,
    "cancel_reminder": features.cancel_reminder, "remember": features.remember, "forget": features.forget,
    "list_memories": features.list_memories, "web_answer": features.web_answer,
    "daily_briefing": features.daily_briefing, "take_screenshot": features.take_screenshot,
    "run_diagnostics": features.run_diagnostics, "read_clipboard": features.read_clipboard,
    "copy_to_clipboard": features.copy_to_clipboard, "get_selected_text": features.get_selected_text,
    "start_focus": features.start_focus, "stopwatch": features.stopwatch,
    "set_brightness": features.set_brightness, "random_choice": features.random_choice,
    "sleep_computer": features.sleep_computer, "look_at_screen": features.look_at_screen,
    "search_conversations": features.search_conversations, "clear_history": features.clear_history,
    "recall_memory": features.recall_memory,
    "check_email": accounts.check_email, "read_email": accounts.read_email, "send_email": accounts.send_email,
    "find_email_address": accounts.find_email_address, "calendar_events": accounts.calendar_events,
    "play_on_spotify": accounts.play_on_spotify,
    "search_documents": extras.search_documents, "create_routine": extras.create_routine,
    "delete_routine": extras.delete_routine, "list_routines": extras.list_routines,
    "press_keys": extras.press_keys, "tidy_downloads": extras.tidy_downloads, "undo_tidy": extras.undo_tidy,
    "power_action": extras.power_action, "set_radio": extras.set_radio, "do_not_disturb": extras.do_not_disturb,
    "add_calendar_event": extras.add_calendar_event, "save_contact": extras.save_contact,
    "send_whatsapp": extras.send_whatsapp, "list_contacts": extras.list_contacts,
    "news_headlines": extras.news_headlines, "backup_joel": extras.backup_joel,
    "restore_joel": extras.restore_joel, "diagnose_myself": extras.diagnose_myself,
    "type_text": features.type_text,
    "set_volume": set_volume, "change_volume": change_volume, "media_control": media_control,
    "lock_computer": lock_computer, "system_status": system_status,
    "open_file": desktop.open_file, "open_folder": desktop.open_folder,
    "open_latest_file": desktop.open_latest_file, "list_windows": desktop.list_windows,
    "switch_to_window": desktop.switch_to_window, "window_action": desktop.window_action,
    "browser_tab": desktop.browser_tab,
    "look_through_camera": features.look_through_camera,
}

import lifestyle  # noqa: E402  (focus mode and habit streaks)

FUNCTIONS.update({
    "focus_mode": lifestyle.focus_mode, "habit_check_in": lifestyle.habit_check_in,
    "habit_status": lifestyle.habit_status, "habit_undo": lifestyle.habit_undo,
    "habit_remove": lifestyle.habit_remove,
})

import abilities  # noqa: E402
import appcontrol  # noqa: E402
import browser  # noqa: E402
import files  # noqa: E402
import office  # noqa: E402
import swarm_link  # noqa: E402
import vault  # noqa: E402

FUNCTIONS.update({
    "find_files": files.find_files, "read_file": files.read_file, "create_file": files.create_file,
    "move_file": files.move_file, "rename_file": files.rename_file, "copy_file": files.copy_file,
    "trash_file": files.trash_file, "undo_file_action": files.undo_file_action, "watch_folder": files.watch_folder,
    "list_watch_rules": files.list_watch_rules, "remove_watch_rule": files.remove_watch_rule,
    "excel_read": office.excel_read, "excel_create": office.excel_create, "excel_edit": office.excel_edit,
    "word_read": office.word_read, "word_create": office.word_create, "word_edit": office.word_edit,
    "read_webpage": abilities.read_webpage, "dark_mode": abilities.dark_mode,
    "browser_open": browser.browser_open, "browser_read": browser.browser_read, "browser_click": browser.browser_click,
    "browser_type": browser.browser_type, "browser_back": browser.browser_back, "browser_close": browser.browser_close,
    "app_look": appcontrol.app_look, "app_click": appcontrol.app_click, "app_menu": appcontrol.app_menu,
    "vault_search": vault.vault_search, "vault_read": vault.vault_read, "vault_list": vault.vault_list,
    "vault_save": vault.vault_save, "tell_swarm": swarm_link.tell_swarm,
})
TOOLS.append(_tool("tell_swarm", "Give an order to SWARM, the user's separate app with a crew of workers. Only use it when they mention "
                   "the swarm or one of its workers.",
                   {"order": {"type": "string", "description": "What to do, in plain words, e.g. 'sort my downloads'."}}, ["order"]))

if SYSTEM == "Darwin":  # Apple's own apps
    TOOLS += [
        _tool("apple_note", "Add a note to Apple Notes (when the user says 'in Notes' / 'Apple Notes').",
              {"title": {"type": "string"}, "body": {"type": "string"}}, ["title"]),
        _tool("notes_read", "Search and read Apple Notes.", {"query": {"type": "string"}}),
        _tool("apple_reminder", "Add a reminder to Apple Reminders (syncs to their iPhone), optionally with a time.",
              {"text": {"type": "string"}, "when": {"type": "string"}}, ["text"]),
        _tool("send_text", "Send an iMessage/text through the Messages app (the user approves every text).",
              {"to": {"type": "string", "description": "Saved contact name or phone number."},
               "message": {"type": "string"}}, ["to", "message"]),
    ]
    FUNCTIONS.update({"apple_note": abilities.apple_note, "notes_read": abilities.notes_read,
                      "apple_reminder": abilities.apple_reminder, "send_text": abilities.send_text})

desktop.preload()  # read the Start menu in the background so "open <app>" is instant


on_tool = None  # set by JOEL: lets the HUD light up the part of his "brain" each tool belongs to


def run(name, arguments):
    """Run a tool the AI asked for and return its result as text."""
    function = FUNCTIONS.get(name)
    if function is None:
        return f"Unknown tool {name}"
    import safety
    verdict = safety.check_tool(name, arguments or {})  # approvals, blocked apps, secrets, injection guard
    if verdict:
        print(f"[safety] {name}: {verdict}")
        return verdict
    if on_tool:
        try:
            on_tool(name)
        except Exception as _err:
            errlog.note('skills.run', _err)
    try:
        return str(function(**(arguments or {})))
    except Exception as error:
        return f"The {name} tool failed: {error}"
