"""
JOEL's "hands": things he can actually do on your computer.

The AI reads the descriptions in TOOLS and decides by itself when to use each one,
so "should I take an umbrella?" triggers the weather tool without the word "weather".

To add a new skill:
  1. Write a function that returns a short text result.
  2. Add a description of it to TOOLS.
  3. Add it to the FUNCTIONS dictionary at the bottom.
"""

import datetime
import json
import platform
import subprocess
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

import config

TURN = 0  # counts the user's requests (lets send_email tell a fresh "yes" from the same request)
import desktop
import features
import accounts
import extras

NOTES_FILE = Path(__file__).resolve().parent / "notes.txt"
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
        "&timezone=auto&forecast_days=1"
    )
    now, today = data["current"], data["daily"]
    return (
        f"{place['name']}: {round(now['temperature_2m'])}°C now "
        f"(feels like {round(now['apparent_temperature'])}°C), "
        f"{WEATHER_CODES.get(now['weather_code'], 'unknown conditions')}, "
        f"wind {round(now['wind_speed_10m'])} km/h. "
        f"Today: high {round(today['temperature_2m_max'][0])}°C, "
        f"low {round(today['temperature_2m_min'][0])}°C, "
        f"{today['precipitation_probability_max'][0]}% chance of rain."
    )


def weather_brief(city=None):
    """Short weather line for the HUD, e.g. '25°C CLEAR SKIES'."""
    city = city or config.CITY
    geo = _fetch_json("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(city))
    place = geo["results"][0]
    now = _fetch_json(
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={place['latitude']}&longitude={place['longitude']}&current=temperature_2m,weather_code"
    )["current"]
    return f"{round(now['temperature_2m'])}°C {WEATHER_CODES.get(now['weather_code'], '').upper()}"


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
    "word": "Microsoft Word", "excel": "Microsoft Excel", "music": "Music", "camera": "Photo Booth",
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
            target = MAC_APPS.get(name, app_name)
            result = subprocess.run(["open", "-a", target], capture_output=True, text=True)
            if result.returncode != 0:
                return f"Could not find an app called {app_name}."
        else:
            subprocess.Popen([name.replace(" ", "-")])
        return f"Launched {app_name}"
    except Exception as error:
        return f"Could not open {app_name}: {error}"


def save_note(text):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with NOTES_FILE.open("a", encoding="utf-8") as notes:
        notes.write(f"[{stamp}] {text}\n")
    return "Note saved."


def read_notes():
    if not NOTES_FILE.exists() or not NOTES_FILE.read_text(encoding="utf-8").strip():
        return "There are no notes yet."
    lines = NOTES_FILE.read_text(encoding="utf-8").strip().splitlines()
    return "Most recent notes:\n" + "\n".join(lines[-10:])


def clear_notes():
    NOTES_FILE.write_text("", encoding="utf-8")
    return "All notes deleted."


VK = {"volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "next": 0xB0,
      "previous": 0xB1, "stop": 0xB2, "play_pause": 0xB3}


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
        apple = {"play_pause": "playpause", "next": "next track", "previous": "previous track", "stop": "pause"}
        subprocess.run(["osascript", "-e", f'tell application "Music" to {apple[action]}'], capture_output=True)
    else:
        linux = {"play_pause": "play-pause", "next": "next", "previous": "previous", "stop": "stop"}
        subprocess.run(["playerctl", linux[action]], capture_output=True)
    return f"Media: {action.replace('_', ' ')}."


def lock_computer():
    if SYSTEM == "Windows":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    elif SYSTEM == "Darwin":
        subprocess.run(["pmset", "displaysleepnow"])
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
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
        return out.strip().splitlines()[-1] if out else "Battery information unavailable."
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
                    "or 'YYYY-MM-DD HH:MM'."}}, ["text", "when"]),
    _tool("list_reminders", "List upcoming reminders and running timers."),
    _tool("cancel_reminder", "Cancel a reminder or timer by name, or 'all'.",
          {"which": {"type": "string"}}, ["which"]),
    _tool("remember", "Permanently remember a fact about the user or their preferences "
          "(e.g. 'my favourite team is Arsenal'). Write it as a short fact about the user.",
          {"fact": {"type": "string"}}, ["fact"]),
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
    _tool("check_email", "Check the user's Gmail inbox: newest emails with sender, subject and a preview.",
          {"count": {"type": "integer", "description": "How many (default 5, max 10)."},
           "unread_only": {"type": "boolean", "description": "Only unread (default true)."},
           "search": {"type": "string", "description": "Optional Gmail search, e.g. 'from:mum', 'homework', "
                      "'subject:invoice', 'newer_than:2d'."}}),
    _tool("read_email", "Read a whole email: by its number from the last check_email list, or the newest "
          "one matching a Gmail search.",
          {"number": {"type": "integer"}, "search": {"type": "string"}}),
    _tool("send_email", "Send an email from the user's Gmail. FIRST call without confirmed to get a draft, read "
          "it back, and only call with confirmed=true after the user clearly says yes.",
          {"to": {"type": "string", "description": "Full email address."}, "subject": {"type": "string"},
           "body": {"type": "string"}, "confirmed": {"type": "boolean"}}, ["to", "subject", "body"]),
    _tool("find_email_address", "Find someone's email address from the user's recent mail.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("calendar_events", "What's in the user's Outlook calendar: today, tomorrow, a weekday, 'this week' "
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
    _tool("press_keys", "Press a keyboard shortcut in the user's current app, e.g. 'ctrl+b' (bold), 'ctrl+z' "
          "(undo), 'f5' (start PowerPoint slideshow), 'right' (next slide), 'ctrl+s' (save), 'alt+tab'. "
          "Use your knowledge of app shortcuts for requests like 'make it bold' or 'next slide'.",
          {"keys": {"type": "string"}, "times": {"type": "integer"}}, ["keys"]),
    _tool("tidy_downloads", "Sort the Downloads folder into subfolders by type. First call without confirmed to "
          "get the plan, then with confirmed=true after the user agrees.", {"confirmed": {"type": "boolean"}}),
    _tool("undo_tidy", "Undo the last Downloads tidy-up."),
    _tool("power_action", "Shut down, restart, sign out, or cancel a pending shutdown. Needs confirmed=true "
          "after the user agrees (except cancel).",
          {"action": {"type": "string", "enum": ["shutdown", "restart", "logoff", "cancel"]},
           "confirmed": {"type": "boolean"}}, ["action"]),
    _tool("set_radio", "Turn Wi-Fi or Bluetooth on or off.",
          {"kind": {"type": "string", "enum": ["wifi", "bluetooth"]},
           "state": {"type": "string", "enum": ["on", "off"]}}, ["kind", "state"]),
    _tool("do_not_disturb", "Help the user turn on Do Not Disturb / silence notifications."),
    _tool("add_calendar_event", "Add an event to the user's Outlook calendar (opens it filled in; they click Save).",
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
    _tool("change_theme", "Change JOEL's colour: a preset theme (arc, iron, frost, matrix, stealth), any colour "
          "name ('pink', 'neon green', 'gold') or a hex code like '#ff00aa'.",
          {"theme": {"type": "string", "description": "theme name, colour name or #hex"}}, ["theme"]),
    _tool("hud_mode", "Switch the HUD between mini mode (small, always on top) and full size.",
          {"mode": {"type": "string", "enum": ["mini", "full"]}}, ["mode"]),
    _tool("start_translation", "Start live translation: JOEL translates everything said between English and "
          "another language out loud until told to stop.",
          {"language": {"type": "string", "description": "e.g. Arabic, Hindi, Malayalam, French"}}, ["language"]),
    _tool("save_note", "Save a note for the user to read later.",
          {"text": {"type": "string"}}, ["text"]),
    _tool("read_notes", "Read back the user's saved notes."),
    _tool("clear_notes", "Delete all saved notes. Only when the user clearly asks."),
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
    "save_note": save_note, "read_notes": read_notes, "clear_notes": clear_notes,
    "set_volume": set_volume, "change_volume": change_volume, "media_control": media_control,
    "lock_computer": lock_computer, "system_status": system_status,
    "open_file": desktop.open_file, "open_folder": desktop.open_folder,
    "open_latest_file": desktop.open_latest_file, "list_windows": desktop.list_windows,
    "switch_to_window": desktop.switch_to_window, "window_action": desktop.window_action,
    "browser_tab": desktop.browser_tab,
}

desktop.preload()  # read the Start menu in the background so "open <app>" is instant


def run(name, arguments):
    """Run a tool the AI asked for and return its result as text."""
    function = FUNCTIONS.get(name)
    if function is None:
        return f"Unknown tool {name}"
    try:
        return str(function(**(arguments or {})))
    except Exception as error:
        return f"The {name} tool failed: {error}"
