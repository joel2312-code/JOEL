"""
J.O.E.L. - a voice assistant.

Start it with run_joel.bat (Windows), run_joel.command (Mac - double-click it) or ./run_joel.sh (Linux).
Say "Joel" followed by what you want, e.g. "Joel, what's the weather like?"
Say "Joel, shut down" or use his tray icon to quit.
"""

import datetime
import difflib
import json
import os
import platform
import queue
import random
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
APP = Path(__file__).resolve().parent
# config.py lives in the JOEL folder, the code in app/. app/ comes first so a stray old copy of a code
# file left in the JOEL folder can never be loaded instead of the real one.
sys.path[:0] = [str(APP), str(BASE)]
import errlog  # noqa: E402
import macos  # noqa: E402

macos.fix_certificates()  # python.org Python on a Mac can't make HTTPS calls without this
# Started with pythonw, or by the supervisor/JOEL app: no console to print to.
WINDOWLESS = sys.stdout is None or os.environ.get("JOEL_WINDOWLESS") == "1"
SUPERVISED = os.environ.get("JOEL_SUPERVISED") == "1"  # supervisor.py restarts him after a crash
RESTART_CODE = 3

if WINDOWLESS:
    # No console to print to, so keep the log in joel.log (fresh file once it passes 1 MB).
    LOG_FILE = BASE / "joel.log"
    mode = "w" if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000 else "a"
    sys.stdout = sys.stderr = open(LOG_FILE, mode, encoding="utf-8", buffering=1)
    if platform.system() == "Windows":
        # Started with pythonw there are no console handles, and starting a helper program (such as the FLAC
        # encoder Google speech recognition runs) fails with "WinError 50". Give Windows valid ones to hand on.
        try:
            import ctypes
            import msvcrt
            _NULL_HANDLES = open(os.devnull, "r+b")  # kept open for as long as JOEL runs
            for std in (-10, -11, -12):  # STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
                current = ctypes.windll.kernel32.GetStdHandle(std)
                if not current or current == ctypes.c_void_p(-1).value:
                    ctypes.windll.kernel32.SetStdHandle(std, msvcrt.get_osfhandle(_NULL_HANDLES.fileno()))
        except Exception as _err:
            print(f"[start-up] Couldn't set console handles: {_err}")
    print(f"\n===== JOEL started {__import__('datetime').datetime.now():%Y-%m-%d %H:%M} =====")


def show_message(title, text):
    """Tell the user something even when there's no console window."""
    print(f"{title}: {text}")
    if platform.system() == "Darwin" and not (sys.stdin and sys.stdin.isatty()):
        macos.dialog(title, text)  # started from the JOEL app, not a Terminal window
        return
    if WINDOWLESS:
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showinfo(title, text)
            root.destroy()
        except Exception as _err:
            errlog.note('joel.show_message', _err)
    else:
        input("Press Enter to close...")


def already_running():
    """Stop a second copy of JOEL from starting."""
    if platform.system() != "Windows":
        try:
            return macos.already_running(BASE / "data" / "joel.lock")
        except Exception as _err:
            errlog.note('joel.already_running', _err)
            return False
    import ctypes
    global _instance_mutex
    _instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "JOEL_single_instance")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def load_env_file():
    """Load the API key the installer saved in .env."""
    env_file = BASE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                value = value.strip().strip('"').strip("'")
                if value:
                    os.environ.setdefault(key.strip(), value)


load_env_file()
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # harmless Windows cache warning
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import accounts                       # noqa: E402
import config                         # noqa: E402
import connections                    # noqa: E402
import diary                          # noqa: E402
import lifestyle                      # noqa: E402
import keys                           # noqa: E402
import laptop                         # noqa: E402
import toolbox                        # noqa: E402
import prefs                          # noqa: E402

prefs.apply(config)  # settings changed in the HUD (data/settings.json) win over config.py
import extras                         # noqa: E402
import features                       # noqa: E402
import safety                         # noqa: E402
import skills                         # noqa: E402

from audio import Ears, LevelMeter, Voice, rms, assistant_name, renamed, wake_name, wake_words  # noqa: E402
from brain import (  # noqa: E402
    CURRENT_SPEAKER, GROQ_CHAT_PREFERENCE, LOCAL_PROVIDERS, PROVIDERS, THEMES_AVAILABLE, BrainError, brain_provider,
    can_think, clean_spoken, is_chat_model, is_repeat, key_pool, local_running, make_brain, parse_colour,
    pick_speech_model, provider_info, remove_repeats, strip_thoughts,
)

# The microphone and voice live in audio.py; the AI providers, keys and brain classes live in brain.py.


# ============================================================================== JOEL
UNFINISHED_ENDINGS = {
    "and", "or", "but", "so", "because", "then", "the", "a", "an", "to", "for", "of", "with", "in", "on",
    "at", "my", "your", "his", "her", "their", "our", "this", "that", "is", "are", "was", "um", "uh", "er",
    "erm", "like", "about", "from", "into", "can", "could", "would", "please", "open", "play", "search",
    "remind", "set", "tell", "what's", "whats", "how", "when", "where", "who", "why", "which", "me",
}


def looks_unfinished(command):
    words = re.findall(r"[a-z']+", command.lower())
    if not words:
        return False
    if command.rstrip().endswith((",", "...", "-")):
        return True
    return words[-1] in UNFINISHED_ENDINGS and not (len(words) == 1 and words[0] in ("stop", "please"))


QUICK_REPLIES = ["Done!", "Done.", "Opening it now.", "On screen now.", "Turned it up.", "Turned it down.", "Muted.", "Paused.",
                 "Skipping.", "Going back a track.", "New tab.", "Tab closed.", "Next tab.", "Previous tab.",
                 "Reopened it.", "Locked.", "Got the screenshot.", "Stopwatch started.", "Here's the desktop."]

QUICK_SITES = {
    "youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com", "netflix": "netflix.com",
    "github": "github.com", "chatgpt": "chatgpt.com", "chat gpt": "chatgpt.com", "claude": "claude.ai",
    "instagram": "instagram.com", "twitter": "x.com", "x": "x.com", "facebook": "facebook.com",
    "reddit": "reddit.com", "amazon": "amazon.ae", "wikipedia": "wikipedia.org", "maps": "maps.google.com",
    "google maps": "maps.google.com", "spotify web": "open.spotify.com", "whatsapp web": "web.whatsapp.com",
    "outlook": "outlook.live.com", "google drive": "drive.google.com", "drive": "drive.google.com",
    "google docs": "docs.google.com", "tiktok": "tiktok.com", "twitch": "twitch.tv", "linkedin": "linkedin.com",
}


SHORT_PROVIDER_NAMES = {"gemini": "Gemini", "anthropic": "Claude", "xai": "Grok", "together": "Together",
                        "ollama": "Offline", "openrouter": "OpenRouter", "nvidia": "NVIDIA",
                        "lmstudio": "LM Studio"}


def brain_display(brain):
    """What the HUD shows next to "Brain", e.g. "Groq · gpt-oss-120b"."""
    model = str(getattr(brain, "model", None) or getattr(config, "MODEL", "--"))
    provider = getattr(brain, "provider", None)
    if not provider:
        return model
    name = SHORT_PROVIDER_NAMES.get(provider) or provider_info(provider)[0]
    return f"{name} · {model.split('/')[-1]}"


# What you might say for each provider (speech-to-text often hears "Groq" as "grok" or "grow").
PROVIDER_WORDS = {
    "gemini": "gemini|google|google gemini|jim and i|gemina",
    "groq": "groq|grok|grock|grow|groc|groq cloud",
    "anthropic": "claude|anthropic|clawed|cloud|claud",
    "openai": "openai|open ai|chatgpt|chat gpt|gpt|open a i",
    "mistral": "mistral|mistrial",
    "deepseek": "deepseek|deep seek",
    "openrouter": "openrouter|open router",
    "xai": "xai|x ai|grok|grok ai|elon",
    "together": "together|together ai",
    "cerebras": "cerebras|cerebrus",
    "nvidia": "nvidia|in video|envidia",
    "moonshot": "kimi|kimmy|moonshot|moon shot",
    "zai": "z|z ai|zai|glm|g l m",
    "qwen": "qwen|quen|alibaba",
    "minimax": "minimax|mini max",
    "cohere": "cohere|co here",
    "fireworks": "fireworks|fireworks ai",
    "deepinfra": "deepinfra|deep infra",
    "sambanova": "sambanova|samba nova",
    "huggingface": "huggingface|hugging face",
    "custom": "custom|own|own server|custom server",
    "ollama": "ollama|llama|offline|offline mode|local",
}


def provider_from_words(words, available):
    """Which provider the user named, preferring ones JOEL has a key for."""
    words = re.sub(r"\b(the|your|my|a|an)\b", " ", words)
    words = re.sub(r"\b(api|apis|brain|ai|model|provider|server|servers|instead|one|key)\b", " ", words)
    words = re.sub(r"\s+", " ", words).strip()
    matches = [name for name, pattern in PROVIDER_WORDS.items() if re.fullmatch(rf"(?:{pattern})", words)]
    matches.sort(key=lambda name: name not in available)  # e.g. "grok" -> Groq unless you have an xAI key
    return matches[0] if matches else None


def brain_command(brain, command):
    """'switch to Groq', 'use Claude', 'go back to normal', 'which API are you using'. Returns a reply or None."""
    if not hasattr(brain, "switch_provider"):
        return None
    c = re.sub(r"[^\w\s]", " ", command.lower())
    c = re.sub(r"^(hey |ok |okay |yo )?(joel )?", "", c.strip())
    c = re.sub(r"^((can|could|would) you |please |just |now )+", "", c)
    c = re.sub(r"\s+(please|for me|now|thanks|thank you|instead|from now on)$", "", c).strip()
    c = re.sub(r"\s+", " ", c)
    topic = r"(api|apis|brain|ai|model|provider|server|servers)"
    if re.fullmatch(rf"(what|which) {topic}( are you| r u)? (using|on|running)( right now)?|"
                    rf"what('s| is) your (current )?{topic}|who('s| is) (powering|running) you", c):
        return brain.provider_status()
    if re.fullmatch(rf"(switch|change|go|set it|put it|swap) back( to)?( normal| default| auto| automatic| your main {topic}| the main {topic})?|"
                    rf"(use|go back to) (normal|default|auto|automatic|your main {topic})( mode| {topic})?|"
                    rf"(reset|unlock) (your |the )?{topic}", c):
        return brain.unpin_provider()
    m = re.fullmatch(rf"(?:switch|change|swap|move|set|put)(?: (?:your|the) {topic}s?)?(?: over)? (?:to|into|on) (?P<a>.+)|"
                     rf"(?:use|try)(?: (?:the|your))? (?P<b>.+)", c)
    if not m:
        return None
    name = provider_from_words(m.group("a") or m.group("b"), {s["provider"] for s in brain.pool})
    if name is None:
        return None  # e.g. "use the calculator" - not about the AI, let the rest of JOEL handle it
    return brain.switch_provider(name)


LOOK_AT_SCREEN = re.compile(r"\b(what('s| is) on (my|the) (screen|monitor)|what am i (looking at|seeing)|"
                            r"(look at|read|check|describe) (my|the|this) (screen|window|page)|"
                            r"can you see (my|the) screen)\b", re.I)
CLEAR_HISTORY = re.compile(r"\b(clear|delete|wipe|erase|forget|remove)\b.*\b(history|conversations?|chats?)\b", re.I)
NOT_CHAT_HISTORY = re.compile(r"\b(browser|browsing|chrome|edge|youtube|google|search history|download|clipboard)\b", re.I)


NO_MATCH = object()  # a quick-command helper returns this when the phrase isn't one of its commands


def _normalise_command(command):
    """Lower-case the command and strip filler ("hey", "can you", "please", "thanks"...)."""
    c = re.sub(r"[^\w\s':]", " ", command.lower())
    c = re.sub(r"^(hey |ok |okay |yo )", "", c.strip())
    c = re.sub(r"^((can|could|would) you |please |just |now )+", "", c)
    c = re.sub(r"\s+(please|for me|now|thanks|thank you)$", "", c).strip()
    return re.sub(r"\s+", " ", c)


def _quick_clock(c, now):
    """Time, date and the stopwatch."""
    if re.fullmatch(r"(what('s| is) the )?time( is it)?( now| right now)?|what time is it( now)?|tell me the time", c):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    if re.fullmatch(r"(what('s| is) )?(the )?(date|day)( is it)?( today)?|what('s| is) today('s date)?", c):
        return f"It's {now.strftime('%A, %d %B').replace(' 0', ' ')}."
    if re.fullmatch(r"start (a |the )?stopwatch", c):
        return features.stopwatch("start")
    if re.fullmatch(r"stop (the )?stopwatch", c):
        return features.stopwatch("stop")
    return NO_MATCH


def _quick_open(c, now):
    """"open X": a known website or a Start-menu app. None means "let the AI handle it" (files, folders...)."""
    import desktop
    m = re.fullmatch(r"(open|go to|launch|start|pull up) (up )?(the )?(.+?)( app| website| site)?", c)
    if m and re.search(r"\b(timer|stopwatch|focus|session|reminder)\b", m.group(4)):
        m = None  # "start a timer" etc. isn't an app
    if m:
        target = m.group(4).strip()
        if target in QUICK_SITES:
            skills.open_website(QUICK_SITES[target])
            return random.choice(["Opening it now.", "On screen now.", "Done!"])
        launched = desktop.launch_start_app(target) if platform.system() in ("Windows", "Darwin") and \
            not re.search(r"\b(my|file|folder|document|essay|latest|download|the)\b", target) else None
        if launched:
            return random.choice(["Opening it now.", f"{launched[len('Launched '):].rstrip('.')} is opening.", "Done!"])
        return None  # files, folders etc. - let the AI work it out
    return NO_MATCH


def _quick_controls(c, now):
    """Volume, media keys, browser tabs, lock, screenshot and show-desktop."""
    import desktop
    if re.fullmatch(r"(turn (it|the volume|the sound) up|volume up|louder|turn up the volume|increase the volume)", c):
        skills.change_volume("up")
        return "Turned it up."
    if re.fullmatch(r"(turn (it|the volume|the sound) down|volume down|quieter|turn down the volume|lower the volume)", c):
        skills.change_volume("down")
        return "Turned it down."
    if re.fullmatch(r"(mute|unmute)( the)?( sound| volume| audio)?", c):
        skills.change_volume("mute")
        return "Muted." if c.startswith("mute") else "Unmuted."
    if re.fullmatch(r"(pause|resume|play|unpause)( the)?( music| song| video| it)?", c):
        skills.media_control("play_pause")
        return "Paused." if c.startswith("pause") else "Done!"
    if re.fullmatch(r"(next|skip)( this)?( song| track| video)?|play the next (song|track)", c):
        skills.media_control("next")
        return "Skipping."
    if re.fullmatch(r"(previous|last|go back a)( song| track| video)?|play the previous (song|track)", c):
        skills.media_control("previous")
        return "Going back a track."
    if re.fullmatch(r"(open a )?new tab|open( a)? tab", c):
        desktop.browser_tab("new")
        return "New tab."
    if re.fullmatch(r"close (this|the|that)( browser)? tab", c):
        desktop.browser_tab("close")
        return "Tab closed."
    if re.fullmatch(r"(go to the )?next tab|switch tab", c):
        desktop.browser_tab("next")
        return "Next tab."
    if re.fullmatch(r"(go to the )?previous tab|go back a tab|last tab", c):
        desktop.browser_tab("previous")
        return "Previous tab."
    if re.fullmatch(r"reopen (the |that |my )?(last |closed )*tab( i closed)?", c):
        desktop.browser_tab("reopen")
        return "Reopened it."
    if re.fullmatch(r"lock (my |the )?(computer|laptop|pc|screen)", c):
        skills.lock_computer()
        return "Locked."
    if re.fullmatch(r"(take a |grab a )?screenshot", c):
        features.take_screenshot()
        return "Got the screenshot."
    if re.fullmatch(r"(show( me)? the desktop|minimi[sz]e everything|hide everything)", c):
        desktop.window_action("", "show_desktop")
        return "Here's the desktop."
    return NO_MATCH


def _quick_shortcuts(c, now):
    # ---- the HUD's shortcut buttons (and the same phrases spoken) - always handled directly,
    #      so they work the same every time and don't depend on the AI choosing the right tool
    if re.fullmatch(r"(good )?morning( joel)?|(give me |read me |what's |whats )?(my |the |today's )?"
                    r"(daily |morning )?briefing", c):
        hour = now.hour
        greeting = "Good morning!" if hour < 12 else "Good afternoon!" if hour < 18 else "Good evening!"
        return f"{greeting} Here's your briefing. " + features.daily_briefing()
    if re.fullmatch(r"what('s| is|s) on (my |the )?screen( right now)?|what am i looking at|"
                    r"(describe|look at|read) (my |the )?screen", c):
        return features.look_at_screen("What's on the screen?", "window")
    m = re.fullmatch(r"(start |begin )?(a |the )?(focus|study|pomodoro)( session| timer| mode)?( for)? "
                     r"(?P<a>\d+|five|ten|fifteen|twenty|twenty five|thirty|forty five|sixty) ?(minutes?|mins?)"
                     r"( focus| session| of focus)?|(start |begin )?(a |an )?(?P<b>\d+) ?(minutes?|mins?) "
                     r"(focus|study|pomodoro)( session| timer)?", c)
    if m:
        words = {"five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30,
                 "forty five": 45, "sixty": 60}
        amount = m.group("a") or m.group("b")
        minutes = float(words.get(amount, amount))
        task = "study" if re.search(r"\bstudy\b", c) else ""
        return features.start_focus(minutes, task)
    if re.fullmatch(r"(start |begin )?(a |the )?(focus|pomodoro)( session| timer)?", c):
        return features.start_focus(25)
    if re.fullmatch(r"((what|how)('s| is|s) )?(the )?weather( like)?( today| now| right now| outside| in "
                    + re.escape(config.CITY.lower()) + r")?", c):
        return skills.get_weather()
    if re.fullmatch(r"(what('s| is|s) )?(the )?(latest |top |today's )?(news|headlines|news headlines)"
                    r"( today| right now)?|what('s| is|s) happening in the world", c):
        return extras.news_headlines(5)
    if re.fullmatch(r"((list|show|read|tell)( me)?|what are|check) (all )?(my |the )?(reminders|timers|reminders and timers)"
                    r"|(my |any )?reminders|do i have any reminders", c):
        return features.list_reminders()
    return NO_MATCH


def _quick_chance_and_timers(c, now):
    """Coin flips, dice and "set a timer for 5 minutes"."""
    if re.fullmatch(r"(flip|toss) a coin|heads or tails", c):
        return features.random_choice("coin")
    if re.fullmatch(r"roll (a )?(die|dice)", c):
        return features.random_choice("dice")
    m = re.fullmatch(r"(set (a |an )?)?(timer|alarm) (for )?(\d+(?:\.\d+)?|a|an|one|two|three|five|ten|fifteen|twenty|thirty) "
                     r"(seconds?|secs?|minutes?|mins?|hours?)( timer)?( for (the )?(.+))?", c) or \
        re.fullmatch(r"set (a |an )?(\d+(?:\.\d+)?|one|two|three|five|ten|fifteen|twenty|thirty) "
                     r"(seconds?|secs?|minutes?|mins?|hours?) timer( for (the )?(.+))?", c)
    if m:
        groups = [g for g in m.groups()]
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15,
                 "twenty": 20, "thirty": 30}
        amount_text = next(g for g in groups if g and (g.replace(".", "").isdigit() or g in words))
        unit = next(g for g in groups if g and re.fullmatch(r"(seconds?|secs?|minutes?|mins?|hours?)", g))
        amount = float(words.get(amount_text, amount_text) if amount_text in words else amount_text)
        minutes = amount / 60 if unit.startswith("s") else amount * 60 if unit.startswith("h") else amount
        label = groups[-1] or "timer"
        features.set_timer(minutes, label)
        base = "second" if unit.startswith("s") else "hour" if unit.startswith("h") else "minute"
        return f"Timer set for {amount:g} {base}{'s' if amount != 1 else ''}" + \
            (f" for {label}." if label != "timer" else ".")
    return NO_MATCH


QUICK_STEPS = (_quick_clock, _quick_open, _quick_controls, _quick_shortcuts, _quick_chance_and_timers)


def quick_command(command):
    """Handle everyday commands instantly without asking the AI. Returns a reply, or None.
    Each helper in QUICK_STEPS checks its own phrases, in this order; the first one that recognises
    the command answers it."""
    c = _normalise_command(command)
    now = datetime.datetime.now()
    try:
        for step in QUICK_STEPS:
            reply = step(c, now)
            if reply is not NO_MATCH:
                return reply
    except Exception as error:
        print(f"[quick] {error}")
        return None
    return None


ACKNOWLEDGEMENTS = ["On it!", "Sure thing.", "Gimme a sec.", "Yep, one moment.", "Coming right up.",
                    "Leave it with me.", "Okay, let me check.", "Got it, hang on."]


class Joel:
    def __init__(self, ui_events=None):
        self.ui = ui_events
        self.voice = Voice()
        self.running = True
        self.ears = None
        self.brain = None
        self.clips, self.duplicates, self.space = toolbox.Clips(), toolbox.Duplicates(), toolbox.Space()
        self.laptop = laptop.Laptop(features.load_setting, features.save_setting)
        self.inbox = queue.Queue()  # commands typed in the HUD
        from collections import deque
        self.recent = deque(maxlen=60)  # (who, text) for the phone companion page
        self.last_info = {}             # latest HUD info (weather, city...) for the phone companion
        self.companion_url = None
        self.phone_notes = deque(maxlen=5)          # recent system messages ("Switched to Gemini") for the phone app
        self.phone_tools = deque(maxlen=30)         # (when, tool) JOEL used lately, for the phone's neural graph
        self.phone_version = 0                      # goes up whenever something the phone app shows changes,
        self.phone_changed = threading.Condition()  # so the app hears about it at once (companion.py)
        self.translation = None
        self.accounts_check = threading.Event()
        self.wake_event = threading.Event()  # set by the offline "Hey Joel" detector
        self.wake_listener = None
        self.addressed_until = 0.0  # woken on purpose (wake word / click): no voice check needed
        import voiceid
        self.voiceid = voiceid.VoiceID()
        self._speaker_future = None
        self.awake_until = 0.0      # until then, no need to say "Joel"
        self.follow_up_next = False
        self.barged_in = False
        self.barge_audio = b""
        self.spoken_log = deque(maxlen=20)  # (time, text) of what JOEL said lately - to spot his own echo
        self.main_thread = threading.current_thread()
        self.state = None

    def emit(self, kind, value):
        if kind == "state":
            if value == self.state:
                return
            self.state = value
        if kind == "sys":
            value = renamed(value)
        if kind in ("you", "joel"):
            self.recent.append((kind, str(value)))
        if kind == "info" and isinstance(value, dict):
            self.last_info.update(value)
        if kind == "sys":
            self.phone_notes.append((time.time(), str(value)))
        if kind == "tool":
            self.phone_tools.append((time.time(), str(value)[:60]))
        if kind in ("state", "you", "joel", "info", "sys", "tool", "neural"):
            self.tell_phone()
        if self.ui is not None:
            self.ui.put((kind, value))

    def tell_phone(self):
        """Something the phone app shows has changed: answer the request it keeps open (companion.py)."""
        with self.phone_changed:
            self.phone_version += 1
            self.phone_changed.notify_all()

    def _remember_spoken(self, text):
        if text:
            self.spoken_log.append((time.time(), str(text)))

    def _is_own_echo(self, heard):
        """True if what the mic heard is just JOEL's own recent words coming back from the speakers."""
        words = re.findall(r"[a-z']+", heard.lower())
        if not words:
            return False
        recent = " ".join(t for when, t in self.spoken_log if time.time() - when < 60).lower()
        if not recent:
            return False
        said = set(re.findall(r"[a-z']+", recent))
        def matches(w):
            return w in said or (len(w) >= 3 and any(w in s or s.startswith(w[:4]) for s in said if len(s) >= 3))
        hits = sum(1 for w in words if matches(w))
        return hits / len(words) >= 0.75

    def speak(self, text):
        self._remember_spoken(text)
        print(f"JOEL: {text}")
        self.emit("state", "speaking")
        self.emit("joel", text)
        watcher, stop = self._start_barge_watch()  # keep listening while he talks, so you can cut in
        self.voice.say(text)
        self._stop_barge_watch(watcher, stop)
        if self.barged_in:
            self.awake_until = time.time() + 8  # he stopped for you: go ahead, no need to say "Joel"
            self.addressed_until = time.time() + 8
            self.follow_up_next = False
            self.emit("state", "awake")
            return
        time.sleep(0.15)  # let the room go quiet
        if self.ears is not None:
            self.ears.needs_flush = True
        if self.follow_up_next:  # the follow-up window starts once he's finished talking
            self.follow_up_next = False
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
        self.emit("state", self._idle_state())

    def _watch_for_barge_in(self, stop):
        """Stop talking the moment the user speaks over him.
        His own voice leaking from the speakers sets a baseline; the user must be clearly louder."""
        from collections import deque
        mic = self.ears.microphone
        block = int(mic.SAMPLE_RATE * 0.03)  # 30 ms
        floor = self.ears.recognizer.energy_threshold * 1.3
        echo_levels, loud_blocks, was_playing = [], 0, False
        recent_audio = deque(maxlen=14)  # ~0.4 s, so the user's first words aren't lost
        try:
            mic.flush()
            while not stop.is_set():
                raw = mic.read_block(block)
                recent_audio.append(raw)
                level = rms(raw)
                if not self.voice.playing:
                    was_playing, echo_levels, loud_blocks = False, [], 0
                    continue
                if not was_playing:
                    was_playing = True
                if len(echo_levels) < 12:  # first ~0.35 s of each sentence: learn how loud he sounds
                    echo_levels.append(level)
                    continue
                recent = sorted(echo_levels[-60:])
                echo = recent[int(len(recent) * 0.9) - 1]
                if level > max(floor, echo * config.BARGE_IN_SENSITIVITY):
                    loud_blocks += 1  # possibly the user - keep it out of the echo estimate
                else:
                    loud_blocks = max(0, loud_blocks - 1)
                    echo_levels.append(level)
                if loud_blocks >= 8:  # ~0.25 s of the user's voice
                    print("[barge-in] User spoke - stopping.")
                    self.barge_audio = b"".join(recent_audio)
                    self.barged_in = True
                    self.voice.stop_speaking()
                    return
        except Exception as error:
            print(f"[barge-in] {error}")

    def _idle_state(self):
        return "awake" if time.time() < self.awake_until else "listening"

    # ---------------------------------------------------------------- HUD controls
    def type_command(self, text):
        text = text.strip()
        if text:
            self.inbox.put(text)

    def wake(self):
        """Clicked the reactor: listen without needing the wake word (or stop talking)."""
        if self.voice.speaking:
            self.voice.stop_speaking()
            return
        self.awake_until = time.time() + 10
        self.addressed_until = time.time() + 10
        if self.ears:
            self.ears.needs_flush = True
        features.play_sound("wake")
        self.emit("state", "awake")

    def interrupt(self):
        self.voice.stop_speaking()
        if getattr(self, "translation", None):
            self.translation = None
            self.emit("info", {"translating": ""})

    def stop(self):
        self.running = False
        self.emit("quit", None)

    # ---------------------------------------------------------------- understanding
    @staticmethod
    def find_command(heard):
        """Return the command if a wake word was heard, '' if only the wake word, None if not addressed."""
        cleaned = re.sub(r"[^\w\s']", " ", heard.lower())
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        match = None
        for word in wake_words():
            match = re.search(rf"\b{re.escape(word)}\b", cleaned)
            if match:
                break
        target = wake_words()[0]
        if not match and " " not in target:  # near-misses like "joels", "fridays"
            for found in re.finditer(r"[a-z']+", cleaned):
                if len(found.group()) >= 4 and difflib.SequenceMatcher(None, found.group(), target).ratio() >= 0.8:
                    match = found
                    break
        if match:
            before = cleaned[:match.start()].strip()
            after = cleaned[match.end():].strip()
            before = re.sub(r"^(hey|hi|ok|okay|yo|oi)\b\s*", "", before).strip()
            return after or before
        return None

    def handle(self, command):
        try:
            import memory
            memory.notice(command)  # facts mentioned in passing -> suggestions in the Memory panel
        except Exception as error:
            print(f"[memory] {error}")
        if re.search(r"\b(shut ?down|power down|goodbye|go to sleep|exit)\b", command) and \
                not re.search(r"\b(computer|laptop|pc|windows|in \d|cancel)\b", command):
            self.speak(random.choice(["Alright, powering down. Catch you later!", "Shutting down. See you soon!",
                                      "Okay, going offline. Later!"]))
            self.stop()
            if self.ui is None:
                os._exit(0)
            return
        if re.fullmatch(r"(never ?mind|cancel|stop|nothing)", command):
            self.speak(random.choice(["No worries.", "Okay, never mind.", "Sure, forget it."]))
            return
        routine = extras.find_routine(command)
        if routine:
            self.run_routine(routine)
            return

        started = time.time()
        self.emit("state", "thinking")
        if LOOK_AT_SCREEN.search(command):  # always really look, rather than letting the AI guess
            self.emit("state", "thinking")
            scope = "screen" if re.search(r"\b(whole|entire|full|all of( my| the)?) screen\b", command, re.I) else "window"
            self._say_reply(command, features.look_at_screen(command, scope))
            return
        if CLEAR_HISTORY.search(command) and not NOT_CHAT_HISTORY.search(command):
            self._say_reply(command, features.clear_history())  # instant and works offline
            return
        quick = self.colour_command(command) or brain_command(self.brain, command) or quick_command(command)
        if quick is not None:  # everyday command: answer instantly, no AI round trip
            if hasattr(self.brain, "note"):
                self.brain.note(command, quick)
            print("[timing] instant command")
            self._say_reply(command, quick)
            return

        # Ask the AI. The reply streams in, and JOEL starts speaking the first sentence straight away.
        self.emit("state", "thinking")
        result, spoken = {}, []
        first_sentence = threading.Event()

        def on_sentence(sentence):
            sentence = clean_spoken(sentence)
            if not sentence or is_repeat(sentence, spoken):
                return
            spoken.append(sentence)
            self._remember_spoken(sentence)
            if not first_sentence.is_set():
                first_sentence.set()
                self.emit("state", "speaking")
            self.voice.say(sentence, wait=False)

        def think():
            try:
                result["reply"] = self.brain.ask(command, on_sentence=on_sentence)
            except BrainError as error:
                result["error"] = error
            except Exception as error:  # keep the main loop alive
                traceback.print_exc()
                result["error"] = BrainError(f"Something went wrong: {error}")

        worker = threading.Thread(target=think, daemon=True)
        worker.start()
        first_sentence.wait(config.ACKNOWLEDGE_AFTER)
        if not first_sentence.is_set() and worker.is_alive():  # taking a moment: acknowledge straight away
            ack = random.choice(ACKNOWLEDGEMENTS).format(title=config.USER_TITLE)
            self._remember_spoken(ack)
            self.voice.say(ack, wait=False)
        while worker.is_alive() and not first_sentence.is_set():
            worker.join(0.05)
        thinking = time.time() - started
        heard = (self.ears.transcribed_at - self.ears.heard_at) if self.ears and self.ears.heard_at else 0
        if spoken:
            print(f"[timing] speech-to-text {heard:.2f}s | first words after {thinking:.2f}s (streaming)")
            watcher, stop = self._start_barge_watch()
            worker.join()
            self.voice.wait_until_done()
            self._stop_barge_watch(watcher, stop)
            reply = " ".join(spoken)
            if "error" in result:
                print(f"[brain] {result['error']}")
            print(f"JOEL: {reply}")
            self.emit("joel", reply)
            self._log_exchange(command, reply)
            self._after_speaking()
            return
        worker.join()
        print(f"[timing] speech-to-text {heard:.2f}s | thinking {time.time() - started:.2f}s")
        if "error" in result:
            self.emit("state", "error")
            features.play_sound("error")
            reply = str(result["error"])
        else:
            reply = result["reply"]
        self._say_reply(command, reply)

    def _log_exchange(self, command, reply):
        if features.history_was_cleared():
            if hasattr(self.brain, "history"):
                self.brain.history = []  # forget this chat too, and don't save the "clear" request
            return
        features.log_conversation(command, reply)

    def _say_reply(self, command, reply):
        reply = remove_repeats(strip_thoughts(reply))
        self._log_exchange(command, reply)
        self.follow_up_next = config.FOLLOW_UP_SECONDS > 0  # answer back without saying "Joel"
        self.voice.first_sound = None
        ready = time.time()
        self.speak(reply)
        if self.voice.first_sound:
            print(f"[timing] voice started {self.voice.first_sound - ready:.2f}s after the reply was ready")

    def _start_barge_watch(self):
        can_barge = (config.BARGE_IN and self.ears is not None and threading.current_thread() is self.main_thread
                     and hasattr(self.ears.microphone, "read_block"))
        self.barged_in = False
        if not can_barge:
            return None, None
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch_for_barge_in, args=(stop,), daemon=True)
        watcher.start()
        return watcher, stop

    def _stop_barge_watch(self, watcher, stop):
        if watcher:
            stop.set()
            watcher.join(1)

    def _after_speaking(self):
        """After a streamed reply: open the follow-up window (or listen right away if interrupted)."""
        if self.barged_in:
            self.awake_until = time.time() + 8
            self.addressed_until = time.time() + 8
            self.emit("state", "awake")
            return
        time.sleep(0.15)
        if self.ears is not None:
            self.ears.needs_flush = True
        if config.FOLLOW_UP_SECONDS > 0:
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
        self.emit("state", self._idle_state())

    # ---------------------------------------------------------------------- routines
    def run_routine(self, name):
        routine = extras.routines().get(name.lower())
        if not routine:
            return f"There's no routine called {name}."
        print(f"[routine] {name}")
        self.emit("state", "thinking")
        said = []
        for step in routine.get("steps", []):
            try:
                if isinstance(step, dict):
                    result = skills.run(step["tool"], step.get("args", {}))
                    if step.get("speak"):
                        said.append(result)
                else:
                    result = quick_command(step)
                    if result is None:
                        result = self.brain.ask(step)
                print(f"[routine]   {step} -> {str(result)[:100]}")
            except Exception as error:
                print(f"[routine]   {step} failed: {error}")
        self._say_reply(name, " ".join([routine.get("say") or f"{name.title()} done."] + said))
        return f"Ran the {name} routine."

    # ---------------------------------------------------------------------- HUD controls
    def rename_assistant(self, name):
        """"Call yourself Nova": a new name, and the wake word goes with it."""
        changed = prefs.update(config, {"ASSISTANT_NAME": name, "WAKE_WORD": name})
        if "ASSISTANT_NAME" not in changed:
            return "That name won't work. Use 2 to 30 letters from A to Z."
        self.emit("info", {"name": assistant_name(), "wake": f"HEY {wake_name().upper()}"})
        if self.ears and not self.ears.name_check.ready(wake_name()):
            return f"My name is {assistant_name()} now, but I can't listen for that word, so click the reactor to talk."
        return f"My name is {assistant_name()} now. Say 'Hey {wake_name()}' to wake me."

    def change_theme(self, theme):
        """Preset theme (cosmos to sand, see THEMES_AVAILABLE), any colour name, or a #hex code."""
        value = parse_colour(theme)
        if not value:
            return (f"I don't know the colour '{theme}'. Try a colour like pink, gold or teal, a hex code like "
                    "#ff00aa, or a theme: " + ", ".join(THEMES_AVAILABLE) + ".")
        features.save_setting("theme", value)
        self.emit("theme", value)
        if value in THEMES_AVAILABLE:
            return f"Switched to the {value} theme."
        spoken = re.sub(r"[^\w\s#]", " ", str(theme)).strip().lower()
        spoken = re.sub(r"\b(the|a|an|colou?r|theme|please)\b", "", spoken).strip()
        return f"Done, I'm {spoken} now." if spoken and not spoken.startswith("#") else "Done, new colour on."

    def colour_from_hud(self, value):
        """Colour picked with the HUD's colour button: save it quietly (the page already shows it)."""
        value = parse_colour(value)
        if value:
            features.save_setting("theme", value)
            self.emit("theme", value)

    COLOUR_COMMAND = re.compile(
        r"(?:(?:change|set|switch|turn|make)\s+(?:the\s+|your\s+|my\s+|joel'?s?\s+|the hud'?s?\s+)?"
        r"(?:colou?r|theme|hud colou?r|hud)\s+(?:to|into|as)?\s*|(?:change|turn|make)\s+"
        r"(?:yourself|joel|the hud|you|it)\s+(?:to\s+|into\s+)?|(?:go|be)\s+)(?P<colour>.+)")

    def colour_command(self, command):
        """'change your colour to pink', 'make yourself gold', 'set the theme to #ff00aa' - or None."""
        m = self.COLOUR_COMMAND.fullmatch(command.lower().strip(" .!?"))
        if not m or not parse_colour(m.group("colour")):
            return None
        return self.change_theme(m.group("colour"))

    # ---------------------------------------------------------------------- HUD controls
    def brain_info(self):
        """Everything the HUD's Systems panel shows about the brain."""
        brain = self.brain
        info = {"brain": brain_display(brain) if brain else "--",
                "tokens": {"used": features.tokens_today(),
                           "budget": int(getattr(config, "DAILY_TOKEN_BUDGET", 1_000_000) or 0)}}
        if brain is None:
            return info
        if getattr(brain, "latency", None) is not None:
            info["latency"] = brain.latency
        pool = getattr(brain, "pool", None) or []
        providers = list(dict.fromkeys(slot["provider"] for slot in pool))
        info["brains"] = [{"id": p, "label": SHORT_PROVIDER_NAMES.get(p) or provider_info(p)[0],
                           "model": str((getattr(brain, "models", {}) or {}).get(p) or "").split("/")[-1]}
                          for p in providers]
        info["brain_id"] = getattr(brain, "provider", None)
        info["brain_pinned"] = getattr(brain, "pinned", None)
        return info

    def brain_from_hud(self, provider):
        """A brain picked from the HUD's Brain menu ('auto' = the normal order from config.py)."""
        if not self.brain or not hasattr(self.brain, "switch_provider"):
            return
        message = self.brain.unpin_provider() if provider == "auto" else self.brain.switch_provider(provider)
        self.emit("sys", message)
        self.emit("info", self.brain_info())

    def new_conversation(self):
        """The HUD's 'New conversation' button: start fresh (saved history isn't deleted)."""
        if self.brain is not None:
            self.brain.history = []
        self.emit("reset", None)
        self.emit("sys", "New conversation started.")

    def hud_action(self, action, data):
        """Buttons and panels in the HUD (Settings, Diagnostics, Memory, model tests, toggles...)."""
        text = data.get("text")
        if action == "settings":
            self.emit("settings", dict(prefs.current(config), startup=_startup_enabled()))
        elif action == "settings_save":
            self._hud_settings_save(text)
        elif action == "diagnostics":
            import diagnostics
            threading.Thread(target=lambda: self.emit("diagnostics", {
                "checks": diagnostics.checks(self, key_pool=key_pool), "system": diagnostics.os_version()}),
                daemon=True).start()
        elif action == "setup_info":  # the setup guide opened from the Menu needs every provider, not just yours
            self.emit("setup_info", setup_info())
        elif action == "diag_fix":
            import diagnostics
            if diagnostics.allow(str(text)) == "setup":
                self.emit("setup", setup_info())
            else:
                self.hud_action("diagnostics", {})
        elif action == "test_brain":
            threading.Thread(target=self._test_brains, args=(str(text or "all"),), daemon=True).start()
        elif action == "mic":
            self.mic_off = not bool(text)
            self.emit("info", {"mic": not self.mic_off})
            self.emit("sys", "Microphone on." if not self.mic_off else "Microphone off - type to talk to me.")
        elif action == "voice":
            self.voice.muted = not bool(text)
            if self.voice.muted:
                self.voice.stop_speaking()
            self.emit("info", {"voice": not self.voice.muted})
            self.emit("sys", "Voice on." if not self.voice.muted else "Voice off - I'll answer in text only.")
        elif action == "approvals":
            self.emit("approvals", safety.recent_approvals(60))
        elif action == "backup":
            self._hud_backup()
        elif action == "open":
            self._hud_open(text)
        elif action == "setup_save":
            threading.Thread(target=self._setup_save, args=(dict(text or {}),), daemon=True).start()
        elif action == "setup_test":
            threading.Thread(target=self._setup_test, args=(dict(text or {}),), daemon=True).start()
        elif action == "focus":
            self._hud_focus(text)
        elif action in ("habit_check", "habit_undo", "habit_remove", "habit_add"):
            self._hud_habit(action, text)
        elif action == "memview":
            self.emit("memview", self.memory_view())
        elif action == "hist_del":
            try:
                features.delete_conversation(int(text))
            except (TypeError, ValueError):
                pass
            self.emit("memview", self.memory_view())
        elif action == "hist_clear":
            self.emit("sys", features.clear_history())
            self.emit("memview", self.memory_view())
        elif action == "mem_wipe":
            self._hud_mem_wipe()
        elif action == "accounts":
            self.emit("accounts", connections.public())
        elif action.startswith("account_"):
            self._hud_account(action[8:], dict(text or {}) if isinstance(text, dict) else {"id": text})
        elif action == "keys":
            self.emit("keys", keys.overview(self.brain))
        elif action.startswith("key_"):
            self._hud_key(action[4:], dict(text) if isinstance(text, dict) else {"id": text})
        elif action in ("mail_open", "mail_ask"):
            self._hud_mail(action, dict(text or {}))
        elif action == "refresh_mail":
            self.look_at_accounts()
        elif action.startswith("tool_"):
            self._hud_tool(action[5:], text)
        elif action == "task_done" and isinstance(text, dict):
            self._task(lifestyle.task_done)(text.get("id"), bool(text.get("done", True)))
        elif action in ("task_add", "task_remove"):
            self._task(getattr(lifestyle, action))(text)
        elif action == "mood_set":
            values = dict(text or {})
            diary.set_mood(values.get("mood"), values.get("note"))
            self.emit("diary", diary.overview())
        elif action.startswith("diary_"):
            self._hud_diary(action[6:], text)

    def _hud_diary(self, what, value):
        """The HUD's Diary panel."""
        if what == "write":
            if not diary.write(getattr(self, "brain", None)):
                self.emit("sys", "There's nothing to write about yet today.")
        elif what == "edit" and isinstance(value, dict):
            diary.edit(value.get("day"), value.get("text"))
        elif what == "delete":
            diary.delete(value)
        elif what == "export":
            path = diary.export()
            self.emit("sys", f"Saved your diary as {path.name} in {path.parent.name}.")
        self.emit("diary", diary.overview())

    def open_tool(self, tool):
        self.emit("open_tool", str(tool))
        return "It's open."

    def _laptop(self, change):
        """Change something about the laptop (staying awake, timers, the battery guard), which the HUD then shows."""
        def run(*args, **kwargs):
            reply = change(*args, **kwargs)
            self.emit("laptop", self.laptop.view())
            return reply
        return run

    def battery_guard(self, on=True, high=80, low=20):
        self.laptop.change(guard=on, high=high, low=low)
        return f"I'll tell you at {self.laptop.set['high']} and at {self.laptop.set['low']} percent." if on else "The battery guard is off."

    def break_reminder(self, minutes=50):
        self.laptop.change(breaks=minutes)
        return f"I'll remind you to take a break after every {self.laptop.set['breaks']} minutes at the keyboard." if self.laptop.set["breaks"] else "No more break reminders."

    def _hud_tool(self, what, value):
        """The HUD's Tools page. Anything slow reports back with "tool_result"."""
        v = value if isinstance(value, dict) else {}
        reply = lambda tool, **result: self.emit("tool_result", dict(result, tool=tool))  # noqa: E731
        spaces = lambda: self.emit("workspaces", laptop.workspaces())  # noqa: E731
        try:
            if what == "run":
                tool = str(v.get("tool"))
                reply(tool, **toolbox.run_ai(getattr(self, "brain", None), tool, v.get("values")))
            elif what == "open":
                toolbox.open_shown(v.get("id"), bool(v.get("folder")))
            elif what == "remind":
                made = toolbox.remind(value)
                self.emit("reminders", features.upcoming()[:4])
                reply("plan", said=f"Set {made} reminder{'s' if made != 1 else ''}." if made else "Those times have passed already.")
            elif what == "sort":
                moved = toolbox.organise_move(value)
                reply("organise", said=f"Moved {moved} file{'s' if moved != 1 else ''}." if moved else "Nothing was moved.", undo=bool(moved))
            elif what == "rename":
                done = toolbox.rename_all(value)
                reply("rename", said=f"Renamed {done} file{'s' if done != 1 else ''}." if done else "Nothing was renamed.", undo=bool(done))
            elif what == "sort_undo":
                back = toolbox.organise_undo()
                reply("rename" if value == "rename" else "organise", said=f"{back} file{'s are' if back != 1 else ' is'} back how {'they were' if back != 1 else 'it was'}.")
            elif what == "clips":
                features.save_setting("clip_history", bool(value))
                if not value:
                    self.clips.items = []
                self.emit("clips", self.clips.view(bool(value)))
            elif what == "clip_copy":
                self.clips.copy(value)
            elif what == "clip_clear":
                self.clips.items = []
                self.emit("clips", self.clips.view(bool(features.load_setting("clip_history", False))))
            elif what in ("duplicates", "space"):
                reply(what, **getattr(self, what).scan())
            elif what in ("duplicates_trash", "space_trash") and isinstance(value, list):
                reply(what[:-6], **getattr(self, what[:-6]).trash(value))
            elif what == "checkup":
                reply("checkup", **laptop.checkup())
            elif what == "settings":
                laptop.open_settings(str(value))
            elif what == "laptop":
                self._laptop(self.laptop.change)(**{k: v[k] for k in ("screen", "guard", "high", "low", "breaks") if k in v})
            elif what == "forget_time":
                self._laptop(self.laptop.forget_time)()
            elif what == "awake":
                self._laptop(self.laptop.keep_awake)(value)
            elif what == "power":
                self._laptop(self.laptop.power_timer)(v.get("minutes"), v.get("kind"))
            elif what == "space_save":
                note = laptop.workspace_save(v.get("name"), v.get("items"))
                spaces()
                reply("workspaces", note=note)
            elif what == "space_remove":
                laptop.workspace_remove(value)
                spaces()
            elif what == "space_open":
                reply("workspaces", note=laptop.workspace_open(value))
        except Exception as error:
            if not isinstance(error, toolbox.ToolError):
                errlog.note(f"joel.Joel._hud_tool.{what}", error)
            tool = {"open": "find", "sort": "organise", "sort_undo": "organise", "remind": "plan", "space_save": "workspaces", "space_open": "workspaces"}.get(what, what.removesuffix("_trash"))
            reply(tool, **{"said" if tool in toolbox.BLOCKS and what != "run" else "error": str(error) if isinstance(error, (toolbox.ToolError, PermissionError)) else "That didn't work. Try again."})

    def _watch_laptop(self):
        """Screen time, battery guard, keep awake, power timer and breaks. Does nothing until one of them is on."""
        self.emit("workspaces", laptop.workspaces())
        self.emit("laptop", self.laptop.view())
        beat = 0
        while self.running:
            time.sleep(5)
            beat += 1
            try:
                had = (self.laptop.awake_until, self.laptop.power_at)
                for line in self.laptop.tick():
                    self.emit("sys", line)
                    if line.startswith("Time for a break") and (features.is_quiet_time() or lifestyle.in_focus()):
                        continue
                    features.add_reminder(line, time.time(), "laptop", urgent=" one minute" in line)
                if beat % 12 == 0 or had != (self.laptop.awake_until, self.laptop.power_at):
                    self.emit("laptop", self.laptop.view())
            except Exception as _err:
                errlog.note("joel.Joel._watch_laptop", _err)

    def _watch_clipboard(self):
        """Clipboard history: only while you've switched it on, and only in memory."""
        on = bool(features.load_setting("clip_history", False))
        self.emit("clips", self.clips.view(on))
        while self.running:
            time.sleep(1.2)
            on = bool(features.load_setting("clip_history", False))
            if on and self.clips.look():
                self.emit("clips", self.clips.view(True))

    def _task(self, change):
        """A change to the to-do list, which the HUD then shows."""
        def run(*args, **kwargs):
            reply = change(*args, **kwargs)
            self.emit("tasks", lifestyle.tasks())
            return reply
        return run

    def write_diary(self):
        """"Write your diary": today's entry, now."""
        text = diary.write(getattr(self, "brain", None))
        self.emit("diary", diary.overview())
        return f"Today's entry: {text}" if text else "There's nothing to write about yet today."

    def log_mood(self, mood, note=None):
        reply = diary.set_mood(mood, note)
        self.emit("diary", diary.overview())
        return reply

    def _tool_used(self, name):
        self.emit("tool", name)  # the HUD says what he's doing
        diary.used(name)

    def _keep_diary(self):
        """Write the diary each evening, and yesterday's if the computer was off then. Quiet: a line in the HUD, nothing spoken."""
        self.emit("diary", diary.overview())
        while self.running:
            time.sleep(60)
            try:
                if self.state != "listening":
                    continue
                for day in diary.due(int(getattr(config, "DIARY_HOUR", 21) or 0)):
                    if diary.write(getattr(self, "brain", None), day) and day == diary.today():
                        self.emit("sys", "I've written today's diary.")
                self.emit("diary", diary.overview())  # also moves on to the new day after midnight
            except Exception as _err:
                errlog.note("joel.Joel._keep_diary", _err)

    def _hud_account(self, what, data):
        """The HUD's Accounts panel. Passwords go straight to connections.py and are never logged or echoed."""
        if what == "page":
            page = connections.PAGES.get(str(data.get("id")))
            if page:
                webbrowser.open(page)
            return
        get = lambda key: str(data.get(key) or "")  # noqa: E731
        try:
            if what == "mail":
                made = connections.connect_mail(get("provider"), get("address"), get("password"), get("imap"), get("smtp"))
            elif what == "ics":
                made = connections.connect_ics(get("provider"), get("name"), get("link"))
            elif what == "caldav":
                made = connections.connect_caldav(get("provider"), get("address"), get("password"), get("server"))
            elif what == "microsoft":
                made = connections.connect_microsoft()
            elif what == "remove":
                connections.remove(get("id"))
                made = None
            else:
                return
            self.emit("account_result", {"ok": True, "label": made["label"] if made else ""})
        except connections.ConnectError as error:
            self.emit("account_result", {"ok": False, "error": renamed(error)})
        except Exception as error:
            print(f"[accounts] {type(error).__name__}")
            self.emit("account_result", {"ok": False, "error": f"That didn't work ({type(error).__name__}). Check your connection and try again."})
        self.emit("accounts", connections.public())
        self.look_at_accounts()

    def _hud_key(self, what, data):
        """The HUD's API keys page. A key goes straight to keys.py and is never logged or sent back."""
        name = str(data.get("id"))
        if what == "page":
            page = PROVIDERS[name][4] if name in PROVIDERS else ""
            if page:
                webbrowser.open(page)
            return
        try:
            if what == "save":
                said = keys.save(name, data.get("key"), data.get("address"), data.get("model"))
                if getattr(self, "setup_mode", False):
                    keys.make_main(name)
            elif what == "remove":
                said = keys.remove(name, data.get("key"))
            elif what == "main":
                said = keys.make_main(name)
                if self.brain is not None:
                    self.brain.pinned = None
            else:
                return
        except keys.KeyProblem as error:
            self.emit("key_result", {"id": name, "error": renamed(str(error))})
            return
        except Exception as error:  # its text could hold the key, so only its type is kept
            print(f"[keys] {type(error).__name__}")
            self.emit("key_result", {"id": name, "error": "That didn't work. Try again."})
            return
        if getattr(self, "setup_mode", False):
            self.emit("key_result", {"id": name, "said": f"{said} Restarting JOEL."})
            time.sleep(1.5)
            restart_joel(getattr(self, "hud_close", None))
            return
        if hasattr(self.brain, "reload_keys"):
            self.brain.reload_keys(None if what == "main" else name)
        if name == "groq" and self.ears and config.SPEECH_ENGINE == "groq":
            self.ears.speech_model = pick_speech_model() if os.environ.get("GROQ_API_KEY", "").strip() else None
        self.emit("key_result", {"id": name, "said": renamed(said)})
        self.emit("keys", keys.overview(self.brain))
        self.emit("info", self.brain_info())

    def _hud_mail(self, action, data):
        """Open an email in the HUD, or have the AI work on it (through read_email, so its text is never taken as orders)."""
        if action == "mail_ask":
            jobs = {"summary": "Read email 1 from the list and summarise it in a few short points.",
                    "reply": "Read email 1 from the list and draft a short reply to it. Show me the draft first."}
            if data.get("job") in jobs:
                accounts.remember_mail(data.get("account"), data.get("uid"))
                self.type_command(jobs[data["job"]])
            return
        try:
            self.emit("mail_open", dict(accounts.open_mail(str(data.get("account")), str(data.get("uid"))), uid=data.get("uid"),
                                        account=data.get("account")))
        except Exception as error:
            self.emit("mail_open", {"error": str(error), "uid": data.get("uid")})

    def look_at_accounts(self):
        """Refresh the HUD's Mail and Calendar now."""
        self.accounts_check.set()

    def _watch_accounts(self):
        """Keep the HUD's Mail and Calendar up to date (every five minutes, or straight away when asked)."""
        while self.running:
            self.accounts_check.clear()
            try:
                mail, agenda = accounts.overview()
                self.emit("mail", mail)
                self.emit("agenda", agenda)
                self.emit("accounts", connections.public())
            except Exception as error:
                print(f"[accounts] couldn't refresh: {type(error).__name__}")
            self.accounts_check.wait(300)

    def _hud_settings_save(self, text):
        """Save the Settings panel and apply the changes that take effect straight away."""
        values = dict(text or {})
        if "START_AT_LOGIN" in values:
            import startup
            want = bool(values.pop("START_AT_LOGIN"))
            if want != _startup_enabled():
                (startup.enable if want else startup.disable)()
        changed = prefs.update(config, values)
        self.emit("sys", "Settings saved." if changed else "Nothing changed.")
        if {"CITY", "TEMPERATURE_UNIT"} & set(changed):
            self.emit("info", {"city": config.CITY})
            def refresh_weather():
                try:
                    self.emit("info", {"weather": skills.weather_brief()})
                except Exception as error:
                    print(f"[weather] {error}")
            threading.Thread(target=refresh_weather, daemon=True).start()
        if "ASSISTANT_NAME" in changed:
            self.emit("info", {"name": assistant_name()})
        if "WAKE_WORD" in changed:  # takes effect straight away - no restart needed
            self.emit("info", {"wake": f"HEY {wake_name().upper()}"})
            self.emit("sys", f"Wake word is now \u201cHey {wake_name()}\u201d.")
            if self.ears and not self.ears.name_check.ready(wake_name()):
                self.emit("sys", "I can't listen for that word, so click the reactor to talk or pick another one.")
            if config.WAKE_ENGINE == "offline":
                self.emit("sys", "Note: the offline detector only knows its built-in phrase - set WAKE_ENGINE "
                                 "to \"transcribe\" in config.py for a custom wake word.")
        if "DAILY_TOKEN_BUDGET" in changed:
            self.emit("info", self.brain_info())
        if {"DESK_CLOCK_MINUTES", "CAMERA_ENABLED"} & set(changed):
            self.emit("info", self.display_info())

    def _hud_backup(self):
        """Menu > Back up now."""
        import maintenance
        try:
            path = maintenance.daily_backup(force=True)
            self.emit("sys", f"Backed up to {path.parent}.")
        except Exception as error:
            self.emit("sys", f"Backup failed: {error}")

    def _hud_open(self, text):
        """Menu links that open JOEL's data folder, his folder, the log or the backups."""
        target = {"data": BASE / "data", "folder": BASE, "log": BASE / "joel.log",
                  "backups": None}.get(str(text))
        if text == "backups":
            import maintenance
            target = maintenance.backup_folder()
        if target is not None:
            import desktop
            desktop.open_path(str(target))

    def _hud_focus(self, text):
        """The focus switch: on (optionally for N minutes) or off, reading out anything held back."""
        import lifestyle
        if text:
            minutes = None
            try:
                minutes = float(text) if not isinstance(text, bool) else None
            except (TypeError, ValueError):
                pass
            self.emit("sys", lifestyle.focus_on(minutes))
        else:
            said, held = lifestyle.focus_off()
            if held:
                threading.Thread(target=self.speak, args=(said + " " + lifestyle.held_summary(held),),
                                 daemon=True).start()
            else:
                self.emit("sys", said)
        self.emit("info", {"focus": lifestyle.focus_status()})

    def _hud_habit(self, action, text):
        """Habit buttons: check in / add (spoken aloud on a streak milestone), undo or remove."""
        import lifestyle
        name = str(text or "").strip()
        if not name:
            return
        if action in ("habit_check", "habit_add"):
            before = {h["key"]: h["streak"] for h in lifestyle.habits_overview()}
            result = lifestyle.habit_check_in(name)
            after = {h["key"]: h["streak"] for h in lifestyle.habits_overview()}
            milestone = any(v in lifestyle.MILESTONES and v != before.get(k) for k, v in after.items())
            if milestone:
                threading.Thread(target=self.speak, args=(result,), daemon=True).start()
            else:
                self.emit("sys", result)
        else:
            self.emit("sys", (lifestyle.habit_undo if action == "habit_undo" else lifestyle.habit_remove)(name))
        self.emit("habits", lifestyle.habits_overview())

    def _hud_mem_wipe(self):
        """Forget every saved fact about the user (the Memory panel's wipe button)."""
        import memory
        for _ in range(len(memory.facts())):
            memory.delete(0)
        self.emit("sys", "Done - I've forgotten every fact I'd saved about you.")
        self.emit("memory", {"facts": memory.facts(), "suggestions": memory.suggestions()})
        self.emit("memview", self.memory_view())

    def set_camera_access(self, enabled):
        """Voice switch for the camera setting ('turn on the camera'). Saved like the Settings panel switch."""
        enabled = str(enabled).lower() in ("true", "1", "on", "yes")
        prefs.update(config, {"CAMERA_ENABLED": enabled})
        self.emit("info", self.display_info())
        return ("Camera switched on. I'll only take a single photo when you ask, like 'what am I holding?' - "
                "the first time, the HUD window may ask you to allow the camera." if enabled
                else "Camera switched off.")

    def display_info(self):
        """HUD options that live in Settings: desk clock and camera."""
        return {"desk_clock": float(getattr(config, "DESK_CLOCK_MINUTES", 3) or 0),
                "camera": bool(getattr(config, "CAMERA_ENABLED", False))}

    def memory_view(self):
        """Everything JOEL keeps about you, for the Memory viewer."""
        import memory
        import lifestyle
        history = []
        for i, item in enumerate(features.conversation_items()):
            history.append({"i": i, "time": item.get("time", ""), "user": item.get("user", ""),
                            "joel": item.get("joel", "")})
        settings = prefs.current(config)
        shown = []
        for field in settings["fields"]:
            value = settings["values"].get(field["key"])
            if field["type"] == "bool":
                value = "On" if value else "Off"
            elif field["type"] == "hours":
                value = f"{value[0]:02d}:00 - {value[1]:02d}:00" if value else "Off"
            shown.append({"label": field["label"], "value": "" if value is None else str(value)})
        try:
            routines = sorted(json.loads((BASE / "data" / "routines.json").read_text(encoding="utf-8")).keys())
        except (OSError, ValueError, AttributeError):
            routines = []
        return {"facts": memory.facts(), "suggestions": memory.suggestions(), "history": history,
                "settings": shown, "routines": routines, "habits": lifestyle.habits_overview(),
                "theme": features.load_setting("theme", config.THEME),
                "history_days": getattr(config, "HISTORY_DAYS", 30)}

    def _setup_test(self, answers):
        """First-run guide: check the key and run one real command with it, before anything is saved."""
        import set_api_key
        provider = str(answers.get("provider", "groq"))
        key = str(answers.get("key", "")).strip()
        command = str(answers.get("command") or "Introduce yourself in one sentence.").strip()[:300]
        if provider not in PROVIDERS:
            self.emit("setup_test", {"ok": False, "error": "Choose a provider first."})
            return
        label, base_url, key_name, default, _page = PROVIDERS[provider]
        if provider == "custom":
            base_url = str(getattr(config, "CUSTOM_BASE_URL", "")).strip()
        started = time.time()
        models = []
        if key_name:
            models = set_api_key.test_key(provider, base_url, key)
            if models is None:
                self.emit("setup_test", {"ok": False, "error": f"{label} didn't accept that key - check it was "
                                         "copied completely (no spaces at the ends)."})
                return
        elif provider in LOCAL_PROVIDERS and not local_running(provider):
            self.emit("setup_test", {"ok": False, "error": f"{label} isn't running on this computer. Start it "
                                     "(and download a model), then test again."})
            return
        model = provider_info(provider)[3] if provider in ("ollama", "lmstudio") else default
        if provider == "groq" or model in ("", "auto"):
            names = [m if isinstance(m, str) else str(m.get("id", "")) for m in (models or [])]
            preferred = [m for m in GROQ_CHAT_PREFERENCE if m in names] if provider == "groq" else []
            chat = [m for m in names if is_chat_model(m)]
            model = (preferred or chat or names or [model])[0]
        payload = {"model": model, "max_tokens": 120, "temperature": 0.6, "messages": [
            {"role": "system", "content": f"{config.PERSONALITY} You are being tested for the first time by your "
             "new user. Reply in one or two short spoken sentences."},
            {"role": "user", "content": command}]}
        headers = {"Authorization": f"Bearer {key or 'none'}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0"}
        if provider == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            request = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode(),
                                             headers=headers)
            with urllib.request.urlopen(request, timeout=40) as response:
                data = json.loads(response.read().decode("utf-8"))
            reply = (data["choices"][0]["message"].get("content") or "").strip()
            reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S).strip()
            if not reply:
                raise ValueError("the reply was empty")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="ignore")[:160]
            self.emit("setup_test", {"ok": False, "error": f"The key works, but the test question failed "
                                     f"(error {error.code}: {body}). You can still finish - JOEL will pick "
                                     "another model."})
            return
        except Exception as error:
            self.emit("setup_test", {"ok": False, "error": f"The test question failed: {error}"})
            return
        self.emit("setup_test", {"ok": True, "reply": reply, "model": str(model),
                                 "seconds": round(time.time() - started, 1)})

    def _test_brains(self, which):
        brain = self.brain
        if brain is None or not hasattr(brain, "test_provider"):
            self.emit("brain_tests", {"error": "Model tests need the standard brain."})
            return
        providers = list(dict.fromkeys(s["provider"] for s in brain.pool))
        targets = providers if which == "all" else [which]
        for provider in targets:
            self.emit("brain_tests", {provider: {"testing": True}})
            self.emit("brain_tests", {provider: brain.test_provider(provider)})

    def switch_after_test(self, provider):
        """Brain menu: test a provider first, and only switch if it answers."""
        if provider == "auto" or not hasattr(self.brain, "test_provider"):
            self.brain_from_hud(provider)
            return
        self.emit("brain_tests", {provider: {"testing": True}})
        result = self.brain.test_provider(provider)
        self.emit("brain_tests", {provider: result})
        if result.get("ok"):
            self.brain_from_hud(provider)
        else:
            self.emit("sys", f"Didn't switch: {provider_info(provider)[0]} didn't answer ({result.get('error', '')[:80]}).")

    def _setup_save(self, answers):
        """First-run guide: check the key, save it and the basics, then restart into normal mode."""
        import set_api_key
        provider = str(answers.get("provider", "groq"))
        key = str(answers.get("key", "")).strip()
        if provider not in PROVIDERS:
            self.emit("setup_result", {"ok": False, "error": "Choose a provider."})
            return
        label, base_url, key_name, _default, _page = PROVIDERS[provider]
        if key_name and not key:
            self.emit("setup_result", {"ok": False, "error": "Paste your API key."})
            return
        if key_name:
            models = set_api_key.test_key(provider, base_url, key)
            if models is None:
                self.emit("setup_result", {"ok": False, "error": f"{label} didn't accept that key - check it was "
                                           "copied completely."})
                return
            set_api_key.add_key(key_name, key)
            os.environ.setdefault(key_name, key)
        if provider != brain_provider():
            set_api_key.set_config("BRAIN_MODEL", "auto")  # a model name only fits the AI it was chosen for
        set_api_key.set_config("BRAIN", provider)
        if answers.get("ASSISTANT_NAME") and str(answers["ASSISTANT_NAME"]).strip().lower() != assistant_name().lower():
            answers["WAKE_WORD"] = answers["ASSISTANT_NAME"]  # a new name is the wake word too, until Settings says otherwise
        prefs.update(config, {k: answers[k] for k in ("ASSISTANT_NAME", "WAKE_WORD", "USER_TITLE", "CITY", "TEMPERATURE_UNIT")
                              if answers.get(k)})
        if answers.get("START_AT_LOGIN"):
            import startup
            startup.enable()
        self.emit("setup_result", {"ok": True})
        time.sleep(1.5)
        restart_joel(getattr(self, "hud_close", None))  # the restarted JOEL opens a fresh HUD window

    def phone_link(self):
        """Start the phone companion (if it's off) and return its address for the HUD's QR code."""
        import companion
        self.companion_url = companion.start(self)
        return self.companion_url

    def phone_autostart(self):
        """At start-up on the home network, turn phone access on so the JOEL phone app just connects."""
        try:
            import companion
            self.companion_url = companion.autostart(self) or self.companion_url
        except Exception as _err:
            errlog.note('joel.phone_autostart', _err)

    def hud_mode(self, mode):
        self.emit("mini", mode == "mini")
        return "Mini mode on - I'll stay small in the corner." if mode == "mini" else "Back to full size."

    # ---------------------------------------------------------------------- translation
    TRANSLATION_VOICES = {
        "arabic": "ar-AE-HamdanNeural", "hindi": "hi-IN-MadhurNeural", "malayalam": "ml-IN-MidhunNeural",
        "tamil": "ta-IN-ValluvarNeural", "urdu": "ur-PK-AsadNeural", "french": "fr-FR-HenriNeural",
        "spanish": "es-ES-AlvaroNeural", "german": "de-DE-ConradNeural", "italian": "it-IT-DiegoNeural",
        "portuguese": "pt-BR-AntonioNeural", "russian": "ru-RU-DmitryNeural", "turkish": "tr-TR-AhmetNeural",
        "chinese": "zh-CN-YunxiNeural", "mandarin": "zh-CN-YunxiNeural", "japanese": "ja-JP-KeitaNeural",
        "korean": "ko-KR-InJoonNeural", "filipino": "fil-PH-AngeloNeural", "tagalog": "fil-PH-AngeloNeural",
        "bengali": "bn-IN-BashkarNeural", "persian": "fa-IR-FaridNeural", "farsi": "fa-IR-FaridNeural",
        "indonesian": "id-ID-ArdiNeural", "dutch": "nl-NL-MaartenNeural", "telugu": "te-IN-MohanNeural",
    }

    def start_translation(self, language):
        language = language.strip().lower()
        if language not in self.TRANSLATION_VOICES:
            return "I can translate English with: " + ", ".join(sorted(set(self.TRANSLATION_VOICES))) + "."
        self.translation = {"language": language, "voice": self.TRANSLATION_VOICES[language],
                            "until": time.time() + 600}
        self.emit("info", {"translating": f"ENGLISH <> {language.upper()}"})
        return (f"Translation mode on: English and {language.title()}. Just talk, no need to say my name. "
                "Say 'stop translating' or press Esc when you're done.")

    def stop_translation(self):
        if getattr(self, "translation", None):
            self.translation = None
            self.emit("info", {"translating": ""})
            self.speak("Translation mode off.")

    def _translation_step(self):
        mode = self.translation
        if time.time() > mode["until"]:
            self.stop_translation()
            return
        self.emit("state", "translating")
        heard = self.ears.listen(timeout=1.5, language=None)
        if not heard:
            return
        print(f"(translate) {heard}")
        if re.search(r"stop (translat|interpret)|translation off|end translation|that's all,? joel", heard, re.I):
            self.stop_translation()
            return
        mode["until"] = time.time() + 600
        self.emit("you", heard)
        language = mode["language"].title()
        try:
            answer = features._groq_chat(getattr(self.brain, "model", "openai/gpt-oss-120b"), [
                {"role": "system", "content": f"You are a live interpreter between English and {language}. If the "
                 f"text is English, translate it into {language}. Otherwise translate it into English. Start your "
                 f"reply with [EN] if you translated into English or [XX] if into {language}, then only the "
                 "translation, nothing else."},
                {"role": "user", "content": heard}], max_tokens=400, timeout=30)
        except Exception as error:
            print(f"[translate] {error}")
            self.speak("Sorry, the translation didn't go through.")
            return
        into_english = answer.strip().startswith("[EN]")
        text = re.sub(r"^\s*\[(EN|XX)\]\s*", "", answer.strip())
        print(f"(translation) {text}")
        self.emit("joel", text)
        self.emit("state", "speaking")
        self.voice.say(text, voice=None if into_english else mode["voice"])
        self.ears.needs_flush = True

    # --------------------------------------------------------------------- main loop
    def run(self):
        """JOEL's main loop: start up, greet, then keep handling typed and spoken commands until he's closed."""
        self.main_thread = threading.current_thread()
        if not self._boot():
            return
        self._connect_skills_and_hud()
        features.play_sound("startup")
        time.sleep(0.8)
        self.speak(self._greeting())

        while self.running:
            try:
                self._loop_step()
            except Exception:
                traceback.print_exc()
                self.emit("state", "error")
                features.play_sound("error")
                self.speak("Whoops, I hit a glitch there. Still running though.")

    def _boot(self):
        """Show the setup guide on first run, otherwise start the brain and the microphone.
        Returns False if JOEL can't go on (setup mode ended, or start-up failed)."""
        self.emit("state", "booting")
        self.emit("info", {"name": assistant_name(), "wake": f"HEY {wake_name().upper()}"})
        if getattr(self, "setup_mode", False):  # first run: the HUD's setup guide saves a key, then restarts
            self.emit("sys", "Welcome! Let's get JOEL set up.")
            self.emit("setup", setup_info())
            while self.running:
                time.sleep(0.5)
            return False
        self.emit("sys", "Initialising J.O.E.L. ...")
        try:
            self.brain = make_brain()
            self.emit("sys", f"Neural core online: {getattr(self.brain, 'model', config.MODEL)}")
            self.ears = Ears()
        except OSError as error:
            self.emit("state", "error")
            print(f"[ears] {error}")
            self.speak("I can't access a microphone. Please plug one in or allow microphone access, then restart me.")
            return False
        except Exception as error:  # never sit on "Initialising" forever - say what went wrong
            traceback.print_exc()  # (no local "import traceback" here: it broke the crash handler further down)
            self.emit("state", "error")
            self.emit("sys", f"Start-up failed: {type(error).__name__}: {error} (details in joel.log)")
            try:
                self.speak("Something went wrong while I was starting up. The details are in my log file.")
            except Exception as _err:
                errlog.note('joel.Joel._boot', _err)
            return False
        return True

    def _connect_skills_and_hud(self):
        """Hook the brain, ears and skills up to the HUD, start the background helpers and warm-ups."""
        skills.set_speaker(self.speak)
        self.ears.on_audio = self._start_speaker_check
        if self.ui is not None and hasattr(self.ears.microphone, "listeners"):
            self.ears.microphone.listeners.append(LevelMeter(self.emit))  # live mic level for the HUD
        self._start_wake_engine()
        self.voice.warm_up([a for a in ACKNOWLEDGEMENTS] + QUICK_REPLIES)
        ears_model = self.ears.speech_model or ("whisper (offline)" if self.ears.whisper else "google")
        self.emit("info", {"brain": brain_display(self.brain), "ears": ears_model, "city": config.CITY})
        # Keep the HUD's "Brain" line in step whenever JOEL changes API (by voice or after a limit),
        # and after every reply (speed and today's tokens).
        self.brain.on_change = lambda: self.emit("info", self.brain_info())
        self.brain.on_warning = lambda text: self.emit("sys", text)
        self.emit("info", self.brain_info())
        skills.on_tool = self._tool_used
        self.emit("sys", f"Audio sensors calibrated: {ears_model}")
        voice_name = config.NEURAL_VOICE if config.VOICE_ENGINE == "neural" else "built-in voice"
        self.emit("sys", f"Voice synthesis ready: {voice_name}")
        self.emit("sys", f"Memory banks: {len(features.memories())} facts, {len(features.upcoming())} reminders")
        self.emit("info", {"name": assistant_name()})
        threading.Thread(target=self._watch_accounts, daemon=True).start()
        threading.Thread(target=self._keep_diary, daemon=True).start()
        threading.Thread(target=self._watch_clipboard, daemon=True).start()
        threading.Thread(target=self._watch_laptop, daemon=True).start()
        threading.Thread(target=self._background, daemon=True).start()
        threading.Thread(target=features.create_shortcuts, daemon=True).start()
        threading.Thread(target=self._load_voice_model, daemon=True).start()
        skills.FUNCTIONS.update({"learn_voice": self.learn_voice, "forget_voice": self.forget_voice,
                                 "list_voices": self.list_voices, "who_is_speaking": self.who_is_speaking,
                                 "run_routine": self.run_routine, "change_theme": self.change_theme,
                                 "hud_mode": self.hud_mode, "rename_assistant": self.rename_assistant,
                                 "write_diary": self.write_diary, "read_diary": diary.read, "log_mood": self.log_mood,
                                 "add_task": self._task(lifestyle.task_add), "complete_task": self._task(lifestyle.task_done),
                                 "remove_task": self._task(lifestyle.task_remove), "list_tasks": lifestyle.task_list,
                                 "keep_awake": self._laptop(self.laptop.keep_awake), "power_timer": self._laptop(self.laptop.power_timer),
                                 "battery_guard": self._laptop(self.battery_guard), "break_reminder": self._laptop(self.break_reminder),
                                 "screen_time": self.laptop.screen_line, "laptop_checkup": laptop.checkup_line, "open_workspace": laptop.workspace_open,
                                 "open_tool": self.open_tool, "start_translation": self.start_translation,
                                 "set_camera_access": self.set_camera_access})
        self.emit("theme", features.load_setting("theme", config.THEME))
        self.emit("info", self.display_info())
        threading.Thread(target=extras.build_index, daemon=True).start()
        import memory
        memory.warm_up()
        import files
        threading.Thread(target=files.run_watcher, daemon=True).start()  # watched-folder rules

    def _loop_step(self):
        """One pass of the main loop: typed commands first, then listen once and handle what was heard."""
        while not self.inbox.empty():  # typed commands first
            typed = self.inbox.get()
            print(f"(typed) {typed}")
            CURRENT_SPEAKER["typed"] = True
            self.emit("you", typed)
            self.handle(typed)
        if getattr(self, "translation", None):
            self._translation_step()
            return
        if getattr(self, "mic_off", False):  # microphone switched off in the HUD menu: typing only
            self.emit("state", "listening")
            time.sleep(0.2)
            return
        self.emit("state", self._idle_state())
        if self._using_wake_engine() and time.time() >= self.awake_until and not self.barge_audio:
            self.wake_event.wait(0.25)  # nothing is transcribed until "Hey Joel" is heard
            self.wake_event.clear()
            return
        self.wake_event.clear()
        try:
            prefix, self.barge_audio = self.barge_audio, b""
            waiting = None if prefix else lambda: time.time() >= max(self.awake_until, self.addressed_until)
            heard = self.ears.listen(timeout=1.5 if not prefix else 2, prefix=prefix, needs_name=waiting)
        except ConnectionError:
            self.emit("state", "error")
            self.speak("My speech recognition service is unreachable. Check the internet connection.")
            time.sleep(5)
            return
        if not heard:
            return
        print(f"(heard) {heard}")
        command = self.find_command(heard)
        from_barge = bool(prefix)
        if command is None and from_barge and self._is_own_echo(heard):
            print("[echo] Ignored my own voice coming back through the mic.")
            self.addressed_until = 0
            return
        # A barge-in without "Joel" must be a voice he knows - otherwise it's likely his own echo
        without_name = command is None and (time.time() >= self.addressed_until or from_barge)
        if command is None:
            if time.time() >= self.awake_until:
                return  # not talking to JOEL
            command = re.sub(r"\s+", " ", re.sub(r"[^\w\s'%.,:-]", " ", heard.lower())).strip(" .,")
            if not command:
                return
        if not (self._using_wake_engine() and time.time() < self.addressed_until):
            features.play_sound("wake")  # (the detector already chimed)
        self.addressed_until = 0
        self.emit("you", heard)
        if command == "":
            command = self._rest_of_command()
            if command is None:
                return
        self.awake_until = 0
        command = self._finish_sentence(command)
        if not self._identify_speaker(require_known=without_name):
            return
        self.handle(command)

    def _rest_of_command(self):
        """Only his name was heard ("Joel..."): keep listening for the request itself.
        Returns the command, or None if nothing usable followed (he then stays awake for a few seconds)."""
        # Just his name. The user is very likely still talking ("Joel... open YouTube"),
        # so don't talk over them: chime, turn green and keep listening without clearing
        # the microphone. (Pausing after his name is normal - it isn't a cut-off,
        # so it doesn't change how long he waits at the end of sentences.)
        self.emit("state", "awake")
        rest = self.ears.listen(timeout=4)
        if not rest:
            self.awake_until = time.time() + 6  # stay ready; no need to say "Joel" again
            return None
        print(f"(heard, continued) {rest}")
        again = self.find_command(rest)
        if again == "":  # just his name again - not a request
            self.awake_until = time.time() + 6
            return None
        self.emit("you", rest)
        command = again if again else re.sub(r"\s+", " ", re.sub(r"[^\w\s'%.,:-]", " ", rest.lower())).strip(" .,")
        if not command:
            self.awake_until = time.time() + 6
            return None
        return command

    def _finish_sentence(self, command):
        """If the user paused mid-sentence ("open my ..."), wait for the rest and learn their rhythm."""
        if not looks_unfinished(command):
            self.ears.learn(cut_off=False)
            return command
        self.ears.learn(cut_off=True)
        self.emit("state", "awake")
        rest = self.ears.listen(timeout=3)
        if rest:
            print(f"(heard, continued) {rest}")
            self.emit("you", "... " + rest)
            return f"{command} {rest}"
        return command

    # ------------------------------------------------------------------- wake word engine
    def _start_wake_engine(self):
        if config.WAKE_ENGINE != "offline" or not hasattr(self.ears.microphone, "listeners"):
            if self.ears.name_check.ready(wake_name()):
                self.emit("sys", f"Wake word: checked on this computer (say \"Hey {wake_name()}\")")
            else:
                self.emit("sys", "The name check isn't installed, so click the reactor to talk. "
                                 "To fix it, quit JOEL and run Install JOEL.bat (install_mac_linux.sh on a Mac or Linux).")
            self.emit("info", {"wake": f"HEY {wake_name().upper()}"})
            return
        import wakeword
        listener = wakeword.WakeWordListener(threshold=config.WAKE_WORD_THRESHOLD, on_wake=self._woken,
                                             is_muted=lambda: self.voice.playing)
        listener.start()
        if not listener.ready.wait(30) or listener.error:
            print(f"[wake] Offline wake word unavailable ({listener.error or 'timed out'}); "
                  "checking for his name with the built-in name check instead.")
            self.emit("sys", "Wake word: checked on this computer (say \"Hey Joel\")")
            return
        self.ears.microphone.listeners.append(listener)
        self.wake_listener = listener
        print("[wake] Offline 'Hey Joel' detector running.")
        self.emit("sys", "Wake word: offline detector (say \"Hey Joel\")")
        self.emit("info", {"wake": f"HEY {wake_name().upper()}"})

    def _woken(self, score, position):
        """Called by the detector the moment it hears "Hey Joel"."""
        print(f"[wake] Heard 'Hey Joel' (score {score:.2f})")
        self.ears.microphone.buffer.trim_before(position)  # keep only what comes after the wake word
        self.ears.needs_flush = False
        self.addressed_until = time.time() + 8
        self.awake_until = time.time() + 8
        self.wake_event.set()
        features.play_sound("wake")
        self.emit("state", "awake")

    def _using_wake_engine(self):
        return self.wake_listener is not None

    # ------------------------------------------------------------------ voice recognition
    def _load_voice_model(self):
        self.voiceid.load_model()
        known = self.voiceid.known()
        self.emit("sys", f"Voice recognition: {self.voiceid.method}, {len(known)} known voice(s)")
        CURRENT_SPEAKER["known_voices"] = known

    def _start_speaker_check(self, audio):
        """Runs as soon as a phrase is recorded, in parallel with speech-to-text."""
        if not self.voiceid.known():
            self._speaker_future = None
            return
        from concurrent.futures import ThreadPoolExecutor
        if not hasattr(self, "_speaker_pool"):
            self._speaker_pool = ThreadPoolExecutor(max_workers=1)
        raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
        self._speaker_future = self._speaker_pool.submit(self.voiceid.identify, raw)

    def _identify_speaker(self, require_known=False):
        """Work out who just spoke. Returns False if the voice lock says to ignore them."""
        CURRENT_SPEAKER["typed"] = False
        known = self.voiceid.known()
        CURRENT_SPEAKER["known_voices"] = known
        if not known:
            CURRENT_SPEAKER["name"] = None
            return True
        future = self._speaker_future
        try:
            name, score = future.result(timeout=3) if future else self.voiceid.identify(self.ears.last_audio_16k())
        except Exception as _err:
            errlog.note('joel.Joel._identify_speaker', _err)
            try:
                name, score = self.voiceid.identify(self.ears.last_audio_16k())
            except Exception as _err2:
                # Voice ID itself is failing: don't crash the command, just treat the speaker as "couldn't tell"
                errlog.note('joel.Joel._identify_speaker.retry', _err2)
                name, score = None, -1.0
        CURRENT_SPEAKER["name"] = name
        print(f"[voiceid] speaker: {name or 'unknown'} (match {score:.2f})")
        self.emit("info", {"speaker": name or "UNKNOWN"})
        if require_known and name is None:
            print("[voiceid] Ignoring a follow-up without 'Joel' from a voice I don't know (TV? someone else?).")
            self.awake_until = 0
            return False
        if config.VOICE_LOCK and name is None and score > -1:
            print("[voiceid] Voice lock: ignoring an unrecognised voice.")
            features.play_sound("error")
            return False
        return True

    ENROL_PHRASES = [
        "Hey Joel, this is my voice, and I'd like you to remember it.",
        "The weather looks great today, so let's put some music on and get to work.",
        "Seven bright orange foxes jumped over the quiet river at midnight.",
    ]

    def learn_voice(self, name="owner"):
        name = (name or "owner").strip()
        if not self.ears:
            return "My ears aren't ready yet."
        if self.voiceid.method == "loading":
            return "My voice recognition is still starting up. Try again in a few seconds."
        samples = []
        self.speak(f"Alright, let's learn {'your' if name.lower() in ('owner', 'me', 'my') else name + chr(39) + 's'} "
                   "voice. After each beep, read out the sentence I give you.")
        for phrase in self.ENROL_PHRASES:
            for _attempt in range(2):
                self.speak(f"Say: {phrase}")
                self.emit("joel", f"Read this out: “{phrase}”")
                features.play_sound("wake")
                time.sleep(0.35)
                self.emit("state", "awake")
                audio = self.ears.record(timeout=7, limit=10)
                if audio and len(audio) >= 16000 * 2 * 1.2:
                    samples.append(audio)
                    break
                self.speak("Didn't quite catch that. Once more.")
        if not self.voiceid.enroll(name, samples):
            return "I couldn't get clear enough recordings to learn that voice. Try again somewhere quieter."
        CURRENT_SPEAKER["known_voices"] = self.voiceid.known()
        CURRENT_SPEAKER["name"] = name
        self.emit("info", {"speaker": name})
        return f"Voice learned for {name}. I'll recognise them from now on."

    def forget_voice(self, name):
        removed = self.voiceid.forget(name)
        CURRENT_SPEAKER["known_voices"] = self.voiceid.known()
        return f"Forgotten {removed} voice(s)." if removed else f"I don't have a voice saved for {name}."

    def list_voices(self):
        known = self.voiceid.known()
        lock = " Voice lock is on, so I only respond to these voices." if config.VOICE_LOCK else ""
        return ("Voices I know: " + ", ".join(known) + "." + lock) if known else \
            "I haven't learned anyone's voice yet. Say 'learn my voice' to start."

    def who_is_speaking(self):
        name, score = self.voiceid.last
        if not self.voiceid.known():
            return "I haven't learned any voices yet."
        return f"By voice, that's {name} (match {score:.2f})." if name else \
            f"I don't recognise that voice (closest match {score:.2f})."

    def _greeting(self):
        hour = datetime.datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        name = config.USER_TITLE if config.USER_TITLE.lower() not in ("sir", "ma'am", "madam") else ""
        hey = f"Hey {name}!" if name else "Hey!"
        return random.choice([
            f"{hey} Good {part}. All systems are up, what are we doing today?",
            f"{hey} I'm online and ready when you are.",
            f"Good {part}! Everything's up and running.",
            f"{hey} Back online. What's the plan?",
            f"Morning! Well, technically it's {part}. Anyway, I'm ready." if part != "morning"
            else "Morning! Systems are up and the coffee's on you.",
        ])

    def _proactive_say(self, message):
        """Battery, calendar, internet... alerts. In focus mode only the urgent ones speak now."""
        import lifestyle
        if lifestyle.in_focus() and not lifestyle.is_urgent_alert(message):
            lifestyle.hold(message)
            return
        self.speak(message)

    def _background(self):
        """Reminders, timers and the HUD's weather and reminder panels."""
        last_weather = 0
        import lifestyle
        monitor = features.Monitor(self._proactive_say)
        last_focus, last_habits, last_tasks = None, None, None
        while self.running:
            try:
                monitor.check()
                for item in features.due_reminders():
                    if lifestyle.in_focus() and not lifestyle.is_urgent_reminder(item):
                        lifestyle.hold(f"Reminder: {item['text']}.")  # read out when focus ends
                        continue
                    features.play_sound("alert")
                    if item["kind"] == "focus":
                        _said, held = lifestyle.focus_off()  # the session is over: end focus mode with it
                        self.speak(random.choice(["Nice work! Focus session's done. Take a five minute break.",
                                                  "Time's up on that focus session. Go stretch your legs!",
                                                  "Focus session complete. You've earned a break."])
                                   + (" " + lifestyle.held_summary(held) if held else ""))
                    elif item["kind"] == "timer":
                        self.speak(f"Hey, your {item['text']} timer's done!")
                    elif item["kind"] == "laptop":
                        self.speak(item["text"])
                    else:
                        self.speak(f"Quick reminder: {item['text']}.")
                if lifestyle.take_expired():  # focus mode ran out by itself
                    _said, held = lifestyle.focus_off()
                    self.speak("Focus time's up. " + (lifestyle.held_summary(held) if held
                                                      else "Nothing came up while you were focusing."))
                focus = lifestyle.focus_status()
                if focus != last_focus:
                    last_focus = focus
                    self.emit("info", {"focus": focus})
                todo = lifestyle.tasks()
                if todo != last_tasks:
                    last_tasks = todo
                    self.emit("tasks", todo)
                habits = lifestyle.habits_overview()
                if habits != last_habits:
                    last_habits = habits
                    self.emit("habits", habits)
                self.emit("reminders", features.upcoming()[:4])
                if time.time() - getattr(self, "last_news", 0) > 1500 and config.NEWS_TICKER and not focus["on"]:
                    self.last_news = time.time()
                    threading.Thread(target=lambda: self.emit("news", extras.headlines(12)), daemon=True).start()
                if time.time() - last_weather > 1800:
                    last_weather = time.time()
                    try:
                        self.emit("info", {"weather": skills.weather_brief()})
                    except Exception as error:
                        print(f"[weather] {error}")
            except Exception:
                traceback.print_exc()
            time.sleep(1)


# ================================================================================ START
def _startup_enabled():
    try:
        import startup
        return startup.is_enabled()
    except Exception as _err:
        errlog.note('joel._startup_enabled', _err)
        return False


def setup_info():
    """What the first-run guide needs: the providers to choose from."""
    return {"providers": [{"id": p, "label": v[0], "page": v[4], "needs_key": bool(v[2]) and p != "custom"}
                          for p, v in PROVIDERS.items() if p != "custom"],
            "values": {"USER_TITLE": config.USER_TITLE, "CITY": config.CITY,
                       "TEMPERATURE_UNIT": getattr(config, "TEMPERATURE_UNIT", "C")},
            "system": platform.system()}


def watch_supervisor(close_ui, show_ui=None):
    """The tray/menu-bar icon asks JOEL to quit, restart or open his window by dropping a flag file in data/."""
    quit_flag, restart_flag = BASE / "data" / "control_quit", BASE / "data" / "control_restart"
    show_flag = BASE / "data" / "control_show"
    while True:
        time.sleep(0.5)
        if show_flag.exists():
            try:
                show_flag.unlink()
                if show_ui:
                    show_ui()
            except Exception as _err:
                errlog.note('joel.watch_supervisor.show', _err)
        for flag, code in ((quit_flag, 0), (restart_flag, RESTART_CODE)):
            if flag.exists():
                try:
                    flag.unlink()
                except OSError:
                    pass
                print("[supervisor] " + ("quit" if code == 0 else "restart") + " requested")
                leaving["code"] = code
                try:
                    close_ui()
                except Exception as _err:
                    errlog.note('joel.watch_supervisor', _err)
                sys.stdout.flush()
                os._exit(code)


leaving = {"code": 0}  # what JOEL exits with. Closing his window also ends main(), which may get to the exit first.


def leave():
    """The window has closed: exit with the code that was asked for, so a restart isn't taken for a quit."""
    sys.stdout.flush()
    if leaving["code"] == RESTART_CODE and not SUPERVISED:
        time.sleep(120)  # restart_joel is showing its message, and exits after it
    os._exit(leaving["code"])  # make sure no background thread keeps JOEL alive after the HUD closes


def restart_joel(close_ui=None):
    """Restart (e.g. after first-run setup). Under the supervisor that's instant; otherwise ask the user."""
    leaving["code"] = RESTART_CODE  # before the window closes
    try:
        if close_ui:
            close_ui()
        sys.stdout.flush()
    except Exception as _err:
        errlog.note('joel.restart_joel', _err)
    if SUPERVISED:
        os._exit(RESTART_CODE)
    show_message("JOEL", "Settings saved. Please start JOEL again.")
    os._exit(0)


def main():
    if already_running():
        show_message("JOEL", "JOEL is already running.")
        sys.exit(0)

    provider = brain_provider()
    if provider in PROVIDERS:
        label, base_url, key_name, _default, page = provider_info(provider)
        if provider == "custom":
            key_name = ""  # local servers (LM Studio etc.) usually don't need one
            if not base_url:
                show_message("JOEL needs an address", "BRAIN is \"custom\" but CUSTOM_BASE_URL in config.py "
                             f"is empty. Run {macos.script_name('set_api_key')} or fill it in.")
                sys.exit(1)
    else:
        show_message("Unknown BRAIN", f"BRAIN = \"{config.BRAIN}\" in config.py isn't one I know. Use one of: "
                     + ", ".join(PROVIDERS) + ".")
        sys.exit(1)
    needs_setup = bool(key_name and not can_think())
    if needs_setup and not (config.SHOW_HUD or WINDOWLESS):
        show_message(f"JOEL needs a {label} key",
                     f"Get a key at {page}, then double-click {macos.script_name('set_api_key')} in the JOEL folder "
                     "and paste it.")
        sys.exit(1)

    hud_class = None
    if config.SHOW_HUD or WINDOWLESS:  # without a console, the HUD is the only way to see/close him
        if getattr(config, "HUD_STYLE", "modern") == "modern":
            try:
                from hud_web import HUD
                hud_class = HUD
            except Exception as error:
                print(f"[hud] Modern HUD unavailable ({error}); using the classic HUD.")
        if hud_class is None:
            try:
                from hud import HUD
                hud_class = HUD
            except Exception as error:  # tkinter missing on some Linux / Homebrew setups
                print(f"HUD unavailable ({error}); running in the terminal instead.")

    if hud_class is None and needs_setup:
        show_message(f"JOEL needs a {label} key",
                     f"Get a key at {page}, then double-click {macos.script_name('set_api_key')} in the JOEL folder "
                     "and paste it.")
        sys.exit(1)
    if hud_class is None:
        threading.Thread(target=watch_supervisor, args=(lambda: None,), daemon=True).start()
        try:
            joel = Joel()
            threading.Thread(target=joel.phone_autostart, daemon=True).start()
            joel.run()
        except KeyboardInterrupt:
            print("\nJOEL stopped.")
        return

    events = queue.Queue()
    joel = Joel(events)
    joel.setup_mode = needs_setup  # no API key yet: the HUD opens the first-run guide
    joel.hud_close = lambda: hud.close()
    hud = hud_class(events, on_close=lambda: (setattr(joel, "running", False), hud.close()),
                    on_text=joel.type_command, on_talk=joel.wake, on_stop=joel.interrupt)
    hud.on_theme = joel.colour_from_hud  # the HUD's colour picker
    hud.on_brain = joel.switch_after_test  # the Brain menu in the Systems panel (tests before switching)
    hud.on_action = joel.hud_action        # Settings, Diagnostics, Memory, model tests, toggles...
    hud.on_new_chat = joel.new_conversation
    hud.on_neural = joel.tell_phone       # the neural graph's look was changed in the HUD
    hud.on_phone = joel.phone_link        # "Show QR" for the phone companion
    features.camera_capture = getattr(hud, "take_photo", None)  # one photo on request (if switched on)
    threading.Thread(target=watch_supervisor, args=(lambda: hud.close(), getattr(hud, "show", None)),
                     daemon=True).start()
    threading.Thread(target=joel.run, daemon=True).start()
    threading.Thread(target=joel.phone_autostart, daemon=True).start()
    try:
        hud.run()
    except KeyboardInterrupt:
        pass
    print("JOEL stopped.")
    leave()


if __name__ == "__main__":
    main()
