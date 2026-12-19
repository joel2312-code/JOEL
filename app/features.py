"""
JOEL's core helpers, used all over the code: reminders & timers that survive restarts, long-term
memory, web answers, the morning briefing, screenshots, dictation, sounds and the desktop shortcut/icon,
plus the conversation history, token counts and saved settings.
Everything is stored in the data folder next to this file.

(Not to be confused with extras.py - the larger "do something for the user" actions - or skills.py,
which lists every action the AI may call.)
"""

import ctypes
import datetime
import json
import math
import os
import platform
import re
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
import zlib
from pathlib import Path

import errlog
import config
import macos

SYSTEM = platform.system()
IS_MAC = SYSTEM == "Darwin"
BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
_lock = threading.RLock()


def _load(name, default):
    path = DATA / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(name, value):
    path = DATA / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ============================================================================ REMINDERS
# A reminder is {"id", "text", "due" (unix time), "kind": "reminder" | "timer"}.

def _spoken_time(ts):
    due = datetime.datetime.fromtimestamp(ts)
    today = datetime.date.today()
    clock = due.strftime("%I:%M %p").lstrip("0")
    if due.date() == today:
        return f"at {clock}"
    if due.date() == today + datetime.timedelta(days=1):
        return f"tomorrow at {clock}"
    return due.strftime("on %A %d %B at ") + clock


def parse_when(when):
    """Understand '17:30', '5pm', '5:15 pm', 'tomorrow 9am', '2026-12-20 18:00' or 'in 20 minutes'."""
    text = str(when).strip().lower()
    now = datetime.datetime.now()
    m = re.search(r"in\s+(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr|day)", text)
    if m:
        amount, unit = float(m.group(1)), m.group(2)
        seconds = amount * {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400}[unit]
        return time.time() + seconds
    m = re.search(r"(\d{4}-\d{2}-\d{2})[ t](\d{1,2}):(\d{2})", text)
    if m:
        return datetime.datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M").timestamp()
    text = text.replace("midnight", "12am").replace("noon", "12pm").replace("midday", "12pm")
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", text)
    if not m:
        raise ValueError(f"I couldn't understand the time '{when}'.")
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if half == "pm" and hour < 12:
        hour += 12
    if half == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError(f"'{when}' isn't a valid time.")
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if "tomorrow" in text:
        due += datetime.timedelta(days=1)
    elif due <= now:
        if not half and hour < 12 and due + datetime.timedelta(hours=12) > now:
            due += datetime.timedelta(hours=12)  # "at 5" in the afternoon means 5 pm
        else:
            due += datetime.timedelta(days=1)
    return due.timestamp()


def add_reminder(text, due, kind="reminder", urgent=False):
    with _lock:
        items = _load("reminders.json", [])
        item = {"id": uuid.uuid4().hex[:8], "text": text.strip() or kind, "due": due, "kind": kind}
        if urgent:
            item["urgent"] = True  # gets through focus mode
        items.append(item)
        _save("reminders.json", items)
    return item


def set_reminder(text, when, urgent=False):
    try:
        due = parse_when(when)
    except ValueError as error:
        return str(error)
    add_reminder(text, due, urgent=bool(urgent))
    return f"{'Urgent reminder' if urgent else 'Reminder'} set {_spoken_time(due)}: {text}."


def set_timer(minutes, label="timer"):
    minutes = float(minutes)
    if minutes <= 0 or minutes > 24 * 60:
        return "Timers must be between a few seconds and 24 hours."
    add_reminder(label or "timer", time.time() + minutes * 60, kind="timer")
    length = f"{minutes:g} minute{'s' if minutes != 1 else ''}" if minutes >= 1 else f"{round(minutes * 60)} seconds"
    return f"Timer '{label}' set for {length}."


def upcoming():
    with _lock:
        return sorted(_load("reminders.json", []), key=lambda r: r["due"])


def list_reminders():
    items = upcoming()
    if not items:
        return "There are no reminders or timers set."
    parts = []
    for r in items[:8]:
        if r["kind"] in ("timer", "focus"):
            left = max(0, int(r["due"] - time.time()))
            parts.append(f"timer '{r['text']}' with {left // 60} minutes {left % 60} seconds left")
        else:
            parts.append(f"'{r['text']}' {_spoken_time(r['due'])}")
    return "Upcoming: " + "; ".join(parts) + "."


def cancel_reminder(which):
    with _lock:
        items = _load("reminders.json", [])
        if not items:
            return "There's nothing to cancel."
        if str(which).lower() in ("all", "everything", "all reminders", "all timers"):
            kind = "timer" if "timer" in str(which).lower() else None
            keep = [r for r in items if kind and r["kind"] != kind]
            _save("reminders.json", keep)
            return f"Cancelled {len(items) - len(keep)} item(s)."
        from desktop import match_score
        best = max(items, key=lambda r: match_score(which, r["text"] + " " + r["kind"]))
        if match_score(which, best["text"] + " " + best["kind"]) < 50 and len(items) > 1:
            return f"I couldn't tell which one you meant. {list_reminders()}"
        items.remove(best)
        _save("reminders.json", items)
    return f"Cancelled the {best['kind']} '{best['text']}'."


def due_reminders():
    """Remove and return every reminder whose time has come."""
    with _lock:
        items = _load("reminders.json", [])
        now = time.time()
        due = [r for r in items if r["due"] <= now]
        if due:
            _save("reminders.json", [r for r in items if r["due"] > now])
    return due


# =============================================================================== MEMORY
def remember(fact):
    import memory  # checks for secrets and near-duplicates
    _saved, message = memory.add(fact)
    return message


def forget(what):
    with _lock:
        facts = _load("memory.json", [])
        if str(what).lower() in ("everything", "all", "all of it"):
            _save("memory.json", [])
            return f"Forgotten all {len(facts)} things you told me."
        from desktop import match_score
        matches = [f for f in facts if match_score(what, f) >= 60]
        if not matches:
            return f"I don't have anything remembered about '{what}'."
        _save("memory.json", [f for f in facts if f not in matches])
    return "Forgotten: " + "; ".join(matches) + "."


def memories():
    import memory
    return memory.facts()


def recall_memory(question):
    import memory
    found = memory.recall(question)
    return ("Related things I remember: " + "; ".join(found) + ".") if found else "I don't remember anything about that."


def list_memories():
    facts = memories()
    return ("Things you've asked me to remember: " + "; ".join(facts) + ".") if facts else \
        "You haven't asked me to remember anything yet."


# ========================================================================= WEB ANSWERS
def _groq_chat(model, messages, max_tokens=700, timeout=60):
    request = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode(),
        headers={"Authorization": f"Bearer {os.environ.get('GROQ_API_KEY', '').strip()}",
                 "Content-Type": "application/json", "User-Agent": "JOEL-assistant/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))["choices"][0]["message"].get("content", "")


def web_answer(question):
    """Answer a question using live web search (Groq's compound models)."""
    if not os.environ.get("GROQ_API_KEY", "").strip():
        return "Live web search needs a Groq key."
    try:
        import brain  # imported here: brain.py imports this module
        available = brain.groq_models()
    except Exception as _err:
        errlog.note('features.web_answer', _err)
        available = []
    models = [m for m in ("groq/compound", "groq/compound-mini") if not available or m in available]
    if not models:
        return "Live web search isn't available on this Groq account. Use search_web to open results instead."
    today = datetime.date.today().strftime("%A %d %B %Y")
    for model in models:
        try:
            answer = _groq_chat(model, [
                {"role": "system", "content": f"Today is {today}. The user is in {config.CITY}. Search the web "
                                              "and answer factually in at most 4 short sentences."},
                {"role": "user", "content": question},
            ])
            if answer:
                return "Web search result: " + re.sub(r"\s+", " ", answer).strip()
        except urllib.error.HTTPError as error:
            print(f"[web] {model}: HTTP {error.code} {error.read()[:200]!r}")
        except Exception as error:
            print(f"[web] {model}: {error}")
    return "Web search failed just now. Use search_web to open results in the browser instead."


# ============================================================================= BRIEFING
def daily_briefing():
    import skills
    now = datetime.datetime.now()
    parts = [f"It's {now.strftime('%A %d %B')}, {now.strftime('%I:%M %p').lstrip('0')}."]
    try:
        parts.append("Weather: " + skills.get_weather())
    except Exception as _err:
        errlog.note('features.daily_briefing', _err)
        parts.append("Weather unavailable.")
    import accounts
    if os.environ.get("OUTLOOK_CALENDAR_ICS", "").strip():
        parts.append(accounts.calendar_events("today"))
    if os.environ.get("GMAIL_APP_PASSWORD", "").strip():
        mail = accounts.check_email(count=10, unread_only=True)
        parts.append("Email: " + (mail.split(":")[0] if mail.startswith("Latest") else mail))
    today = [r for r in upcoming() if datetime.datetime.fromtimestamp(r["due"]).date() == now.date()]
    parts.append(("Today: " + "; ".join(f"{r['text']} {_spoken_time(r['due'])}" for r in today) + ".")
                 if today else "No reminders today.")
    try:
        parts.append(skills.system_status())
    except Exception as _err:
        errlog.note('features.daily_briefing', _err)
    return " ".join(parts)


# ================================================================= SCREENSHOTS & TYPING
def take_screenshot():
    if SYSTEM == "Windows":
        from desktop import hotkey, VK
        VK.setdefault("printscreen", 0x2C)
        hotkey("win", "printscreen")  # Windows saves it to Pictures\Screenshots
        return "Screenshot saved to your Pictures, Screenshots folder."
    if SYSTEM == "Darwin":
        folder = macos.screenshot_folder()
        path = folder / f"Screenshot {datetime.datetime.now():%Y-%m-%d at %H.%M.%S}.png"
        subprocess.run(["screencapture", "-x", str(path)])
        if not path.exists():
            return macos.SCREEN_HELP
        return f"Screenshot saved to your {folder.name} folder."
    return "Screenshots aren't supported on this system yet."


def type_text(text):
    """Type text into whichever window is in front."""
    if IS_MAC:
        try:
            macos.focus_user_app()  # give focus back from the HUD if the command was typed there
            time.sleep(0.3)
            macos.type_text(text)
        except PermissionError as error:
            return str(error)
        return f"Typed {len(text)} characters."
    if SYSTEM != "Windows":
        return "Typing is only supported on Windows and macOS in this version."
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    send = ctypes.windll.user32.SendInput
    _focus_user_window()  # give focus back from the HUD if the command was typed there
    time.sleep(0.3)
    for char in text:
        if char == "\n":
            codes = [(0x0D, 0, 0), (0x0D, 0, 2)]  # Enter
        else:
            codes = [(0, ord(char), 4), (0, ord(char), 4 | 2)]  # KEYEVENTF_UNICODE (+ KEYUP)
        for vk, scan, flags in codes:
            event = INPUT(type=1)
            event.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
            send(1, ctypes.byref(event), ctypes.sizeof(event))
        time.sleep(0.004)
    return f"Typed {len(text)} characters."


# =============================================================================== SOUNDS
SOUNDS = {
    "wake": [(880, 0.07), (1320, 0.11)],
    "done": [(1320, 0.06), (990, 0.09)],
    "alert": [(988, 0.14), (0, 0.06), (988, 0.14), (0, 0.06), (1319, 0.22)],
    "error": [(330, 0.16), (247, 0.22)],
    "startup": [(220, 0.05), (330, 0.05), (440, 0.05), (587, 0.06), (880, 0.09), (0, 0.04), (1175, 0.22)],
    "notice": [(1047, 0.08), (1319, 0.12)],
    "camera": [(2093, 0.025), (0, 0.04), (1568, 0.05)],                       # shutter click
    "milestone": [(523, 0.09), (659, 0.09), (784, 0.09), (0, 0.03), (1047, 0.28)],  # habit streak fanfare
}


def _make_sound(path, notes, rate=22050):
    frames = bytearray()
    for freq, length in notes:
        count = int(rate * length)
        for i in range(count):
            envelope = min(1.0, i / (rate * 0.008), (count - i) / (rate * 0.03))
            value = 0.32 * envelope * (math.sin(2 * math.pi * freq * i / rate)
                                       + 0.25 * math.sin(4 * math.pi * freq * i / rate)) if freq else 0
            frames += struct.pack("<h", int(max(-1, min(1, value)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def play_sound(name):
    if not getattr(config, "SOUND_EFFECTS", True) or name not in SOUNDS:
        return
    if name != "alert" and is_quiet_time():
        return  # quiet hours: only reminder/timer alerts make a sound
    if name != "alert" and name != "camera":
        try:
            import lifestyle
            if lifestyle.in_focus():
                return  # focus mode: no chimes
        except Exception as _err:
            errlog.note('features.play_sound', _err)
    path = DATA / "sounds" / f"{name}.wav"
    try:
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            _make_sound(path, SOUNDS[name])
        if SYSTEM == "Windows":
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        elif SYSTEM == "Darwin":
            subprocess.Popen(["afplay", str(path)])
        else:
            subprocess.Popen(["aplay", "-q", str(path)], stderr=subprocess.DEVNULL)
    except Exception as error:
        print(f"[sound] {error}")


# ======================================================================== ICON & SHORTCUT
def _png(size=256):
    """Fallback icon, drawn as a PNG (no image libraries needed), if assets/ is missing."""
    c = size / 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = math.hypot(x + 0.5 - c, y + 0.5 - c) / c
            angle = (math.degrees(math.atan2(y - c, x - c)) + 360) % 360
            r = g = b = a = 0
            if d <= 0.98:
                r, g, b, a = 4, 12, 22, 255  # dark disc
            if 0.86 <= d <= 0.94 and int(angle // 15) % 2 == 0:
                r, g, b = 31, 182, 255
            if 0.66 <= d <= 0.76 and (angle % 120) < 80:
                r, g, b = 77, 230, 255
            if d < 0.48:
                glow = max(0.0, 1 - d / 0.48)
                r, g, b = int(31 + 224 * glow ** 2), int(182 + 73 * glow ** 1.5), 255
            if d < 0.16:
                r, g, b = 255, 255, 255
            row += bytes((r, g, b, a))
        rows.append(bytes(row))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


ASSETS = BASE / "assets"


def icon_files():
    """Put JOEL's logo in data/joel.png and data/joel.ico (refreshed whenever the logo in assets/ changes)."""
    png_path, ico_path = DATA / "joel.png", DATA / "joel.ico"
    for name, target in (("joel.png", png_path), ("joel.ico", ico_path)):
        source = ASSETS / name
        try:
            if source.exists() and (not target.exists() or target.read_bytes() != source.read_bytes()):
                target.write_bytes(source.read_bytes())
        except OSError as error:
            print(f"[icon] {error}")
    if not png_path.exists() or not ico_path.exists():
        png_small, png_big = _png(64), _png(256)
        png_path.write_bytes(png_small)
        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png_big), 6 + 16)
        ico_path.write_bytes(header + entry + png_big)
    return png_path, ico_path


def create_shortcuts():
    """Add JOEL to the Desktop and Start menu (Windows, once)."""
    flag = DATA / "joel_shortcuts_created_v2"
    if SYSTEM != "Windows" or flag.exists():
        return
    try:
        _, ico = icon_files()
        pythonw = Path(os.sys.executable).with_name("pythonw.exe")
        if not pythonw.exists():
            pythonw = Path(os.sys.executable)
        script = BASE / "supervisor.py"  # keeps JOEL running and adds the tray icon
        ps = (
            "$w = New-Object -ComObject WScript.Shell; "
            "foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {"
            "  $s = $w.CreateShortcut((Join-Path $folder 'JOEL.lnk'));"
            f"  $s.TargetPath = '{pythonw}'; $s.Arguments = '\"{script}\"';"
            f"  $s.WorkingDirectory = '{BASE}'; $s.IconLocation = '{ico}';"
            "  $s.Description = 'J.O.E.L. voice assistant'; $s.Save() }"
        )
        result = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                                timeout=30, creationflags=0x08000000)
        if result.returncode == 0:
            flag.write_text("ok")
            print("[setup] Created JOEL shortcuts on the Desktop and in the Start menu.")
        else:
            print(f"[setup] Shortcut creation failed: {result.stderr[:300]}")
    except Exception as error:
        print(f"[setup] Shortcut creation failed: {error}")


# ============================================================================ SYSTEM STATS
class SystemStats:
    """CPU, memory and battery, refreshed once a second (Windows APIs, Mach calls on a Mac, /proc on Linux)."""

    def __init__(self):
        self.cpu = self.memory = None
        self.battery = None
        self.charging = False
        self._last_cpu = None
        self._last_update = 0

    def update(self):
        if time.time() - self._last_update < 1.0:
            return
        self._last_update = time.time()
        try:
            if SYSTEM == "Windows":
                self._update_windows()
            elif IS_MAC:
                self._update_mac()
            elif SYSTEM == "Linux":
                self._update_linux()
        except Exception as _err:
            errlog.note('features.SystemStats.update', _err)

    def _update_mac(self):
        try:
            now = macos.cpu_ticks()
            if self._last_cpu and now[1] > self._last_cpu[1]:
                busy, total = now[0] - self._last_cpu[0], now[1] - self._last_cpu[1]
                self.cpu = max(0.0, min(100.0, 100.0 * busy / total))
            self._last_cpu = now
        except Exception as _err:
            errlog.note('features.SystemStats._update_mac', _err)
        try:
            self.memory = macos.memory_percent()
        except Exception as _err:
            errlog.note('features.SystemStats._update_mac', _err)
        if time.time() - getattr(self, "_last_battery_check", 0) > 20:  # pmset is a process: not every second
            self._last_battery_check = time.time()
            try:
                self.battery, self.charging = macos.battery()
            except Exception as _err:
                errlog.note('features.SystemStats._update_mac', _err)

    def _update_windows(self):
        k32 = ctypes.windll.kernel32

        class FileTime(ctypes.Structure):
            _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

        idle, kernel, user = FileTime(), FileTime(), FileTime()
        k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        as_int = lambda ft: (ft.high << 32) | ft.low  # noqa: E731
        now = (as_int(idle), as_int(kernel) + as_int(user))
        if self._last_cpu:
            idle_delta, total_delta = now[0] - self._last_cpu[0], now[1] - self._last_cpu[1]
            if total_delta > 0:
                self.cpu = max(0.0, min(100.0, 100.0 * (1 - idle_delta / total_delta)))
        self._last_cpu = now

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + \
                       [(name, ctypes.c_uint64) for name in ("tp", "ap", "tf", "af", "tv", "av", "aev")]

        memory = MemoryStatus()
        memory.length = ctypes.sizeof(MemoryStatus)
        if k32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            self.memory = float(memory.load)

        class PowerStatus(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte),
                        ("reserved", ctypes.c_byte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]

        power = PowerStatus()
        if k32.GetSystemPowerStatus(ctypes.byref(power)):
            percent = power.percent & 0xFF
            self.battery = None if percent == 255 else float(percent)
            self.charging = power.ac == 1

    def _update_linux(self):
        with open("/proc/stat") as f:
            values = [int(v) for v in f.readline().split()[1:]]
        now = (values[3] + values[4], sum(values))
        if self._last_cpu and now[1] > self._last_cpu[1]:
            self.cpu = 100.0 * (1 - (now[0] - self._last_cpu[0]) / (now[1] - self._last_cpu[1]))
        self._last_cpu = now
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, value = line.split(":")
                info[key] = int(value.split()[0])
        self.memory = 100.0 * (1 - info["MemAvailable"] / info["MemTotal"])


# ============================================================================ DIAGNOSTICS
def _stats():
    stats = SystemStats()
    stats.update()
    time.sleep(0.6)
    stats._last_update = 0
    stats.update()
    return stats


def internet_ok(timeout=2.5):
    import socket
    for host in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            socket.create_connection(host, timeout=timeout).close()
            return True
        except OSError:
            continue
    return False


def run_diagnostics():
    import shutil
    stats = _stats()
    parts = []
    if stats.cpu is not None:
        parts.append(f"Processor at {stats.cpu:.0f} percent")
    if stats.memory is not None:
        parts.append(f"memory {stats.memory:.0f} percent in use")
    if stats.battery is not None:
        parts.append(f"battery {stats.battery:.0f} percent" + (" and charging" if stats.charging else " on battery power"))
    try:
        drive = "C:\\" if SYSTEM == "Windows" else "/"
        usage = shutil.disk_usage(drive)
        parts.append(f"{usage.free / 1e9:.0f} gigabytes free on the main drive")
    except OSError:
        pass
    start = time.time()
    online = internet_ok()
    parts.append(f"internet connected, {int((time.time() - start) * 1000)} millisecond response" if online
                 else "no internet connection")
    if SYSTEM in ("Windows", "Darwin"):
        if IS_MAC:
            up = macos.uptime_seconds()
        else:
            import ctypes
            up = ctypes.windll.kernel32.GetTickCount64() // 1000
        parts.append(f"computer running for {up // 3600} hours {up % 3600 // 60} minutes")
    parts.append(f"{len(memories())} memories and {len(upcoming())} reminders stored")
    return "Diagnostics: " + "; ".join(parts) + "."


class Monitor:
    """Notices things worth mentioning, like the JOEL in the films. Call check() every second."""

    def __init__(self, speak):
        self.speak = speak
        self.next_check = time.time() + 8  # let the greeting come first
        self.last_battery = None
        self.last_charging = None
        self.offline_count = 0
        self.announced_offline = False
        self.cpu_high_since = None
        self.quiet_until = {}

    def _once(self, key, every, message):
        if time.time() >= self.quiet_until.get(key, 0):
            self.quiet_until[key] = time.time() + every
            play_sound("notice")
            self.speak(message)

    def check(self):
        if not getattr(config, "PROACTIVE_ALERTS", True) or time.time() < self.next_check:
            return
        quiet = is_quiet_time()
        self.next_check = time.time() + 20
        try:
            if not hasattr(self, "stats"):
                self.stats = SystemStats()
            self.stats._last_update = 0
            self.stats.update()
            s = self.stats
            # charger plugged in / unplugged
            if s.battery is not None:
                if self.last_charging is not None and s.charging != self.last_charging and not quiet:
                    self.speak(f"Charger's in. Battery's at {s.battery:.0f} percent." if s.charging
                               else f"Heads up, we're on battery now. {s.battery:.0f} percent left.")
                self.last_charging = s.charging
                if not s.charging:
                    for level in (20, 10, 5):
                        if s.battery <= level and (self.last_battery is None or self.last_battery > level):
                            self._once(f"battery{level}", 600,
                                       f"Battery's down to {s.battery:.0f} percent. "
                                       + ("Might want to plug in." if level > 5 else "We're running on fumes here!"))
                            break
                elif s.battery >= 100 and self.last_battery is not None and self.last_battery < 100 and not quiet:
                    self._once("full", 3600, "Battery's fully charged, you can unplug.")
                self.last_battery = s.battery
            # sustained heavy load
            if s.cpu is not None and s.cpu > 90:
                self.cpu_high_since = self.cpu_high_since or time.time()
                if time.time() - self.cpu_high_since > 60 and not quiet:
                    self._once("cpu", 900, "Your processor's been maxed out for a minute now. Something's "
                                           "working really hard.")
            else:
                self.cpu_high_since = None
        except Exception as error:
            print(f"[monitor] {error}")
        # calendar: heads-up ~10 minutes before events
        try:
            import accounts
            for event in accounts.upcoming_event_alerts(minutes=10):
                if event["id"] not in self.quiet_until:
                    self.quiet_until[event["id"]] = time.time() + 86400
                    left = max(1, round((event["start"] - datetime.datetime.now().astimezone()).total_seconds() / 60))
                    play_sound("notice")
                    self.speak(f"Heads up, {event['title']} starts in {left} minute{'s' if left != 1 else ''}"
                               + (f", at {event['where']}." if event["where"] else "."))
        except Exception as error:
            print(f"[monitor] calendar: {error}")
        # internet
        if internet_ok():
            if self.announced_offline:
                self.speak("Internet's back!")
            self.offline_count, self.announced_offline = 0, False
        else:
            self.offline_count += 1
            if self.offline_count == 2 and not self.announced_offline:
                self.announced_offline = True
                play_sound("error")
                self.speak("Uh oh, the internet just dropped. I'll tell you when it's back.")
        # disk space
        try:
            import shutil
            free = shutil.disk_usage("C:\\" if SYSTEM == "Windows" else "/").free / 1e9
            if free < 5:
                self._once("disk", 86400, f"Your main drive's nearly full, only {free:.0f} gigabytes left.")
        except OSError:
            pass


# ========================================================================= VOICE PROFILE
class VoiceProfile:
    """Remembers how long the user pauses mid-sentence, so JOEL neither cuts them off
    nor waits around after they've finished."""

    MIN, MAX = 0.55, 1.2

    def __init__(self):
        data = _load("voice_profile.json", {})
        start = getattr(config, "START_PAUSE", 0.65)
        # Profiles saved by older versions crept up too high, which made JOEL slow: start fresh.
        self.pause = float(data.get("pause", start)) if data.get("version") == 2 else start
        self.pause = max(self.MIN, min(self.MAX, self.pause))

    def adjust(self, cut_off):
        if cut_off:
            self.pause = min(self.MAX, self.pause + 0.07)  # we interrupted them: be a bit more patient
        else:
            self.pause = max(self.MIN, self.pause - 0.025)  # all good: get snappier
        _save("voice_profile.json", {"pause": round(self.pause, 3), "version": 2})


# ============================================================================ CLIPBOARD
def _clipboard_get():
    if SYSTEM != "Windows":
        if SYSTEM == "Darwin":
            return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
        return subprocess.run(["xclip", "-o", "-selection", "clipboard"], capture_output=True, text=True).stdout
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetClipboardData.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    for _ in range(10):
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("the clipboard is busy")
    try:
        handle = u32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return ""
        pointer = k32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer)
        finally:
            k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()


def _clipboard_set(text):
    if SYSTEM != "Windows":
        command = ["pbcopy"] if SYSTEM == "Darwin" else ["xclip", "-selection", "clipboard"]
        subprocess.run(command, input=text, text=True)
        return
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    handle = k32.GlobalAlloc(0x0042, size)  # GMEM_MOVEABLE | GMEM_ZEROINIT
    pointer = k32.GlobalLock(handle)
    ctypes.memmove(pointer, data, size)
    k32.GlobalUnlock(handle)
    for _ in range(10):
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("the clipboard is busy")
    try:
        u32.EmptyClipboard()
        u32.SetClipboardData(13, handle)
    finally:
        u32.CloseClipboard()


def read_clipboard():
    try:
        text = _clipboard_get()
    except Exception as error:
        return f"Couldn't read the clipboard: {error}"
    if not text.strip():
        return "The clipboard is empty (or holds a picture or file, not text)."
    clipped = text if len(text) <= 6000 else text[:6000] + " ... (cut off)"
    return f"Clipboard text ({len(text)} characters): {clipped}"


def copy_to_clipboard(text):
    try:
        _clipboard_set(text)
    except Exception as error:
        return f"Couldn't copy: {error}"
    return "Copied to the clipboard."


def _focus_user_window():
    """If the HUD has focus (e.g. after typing a command), give it back to the user's window."""
    if IS_MAC:
        macos.focus_user_app()
        return
    if SYSTEM != "Windows":
        return
    from desktop import list_window_handles, focus_window
    front = ctypes.windll.user32.GetForegroundWindow()
    title = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(front, title, 256)
    if title.value == "J.O.E.L.":
        others = [w for w in list_window_handles() if w[1] != "J.O.E.L."]
        if others:
            focus_window(others[0][0])


def get_selected_text():
    """Copy whatever is highlighted in the user's window, then put their clipboard back."""
    if IS_MAC:
        try:
            selected = macos.selected_text()
        except PermissionError as error:
            return str(error)
        if not selected.strip():
            return "Nothing seems to be selected. Highlight some text first."
        clipped = selected if len(selected) <= 6000 else selected[:6000] + " ... (cut off)"
        return f"Selected text ({len(selected)} characters): {clipped}"
    if SYSTEM != "Windows":
        return "Reading the selection is only supported on Windows and macOS in this version."
    from desktop import hotkey
    try:
        previous = _clipboard_get()
    except Exception as _err:
        errlog.note('features.get_selected_text', _err)
        previous = None
    marker = f"__joel_{uuid.uuid4().hex}__"
    try:
        _clipboard_set(marker)
        _focus_user_window()
        time.sleep(0.2)
        hotkey("ctrl", "c")
        selected = ""
        for _ in range(10):
            time.sleep(0.1)
            selected = _clipboard_get()
            if selected != marker:
                break
    finally:
        try:
            _clipboard_set(previous if previous is not None else "")
        except Exception as _err:
            errlog.note('features.get_selected_text', _err)
    if not selected or selected == marker or not selected.strip():
        return "Nothing seems to be selected. Highlight some text first."
    clipped = selected if len(selected) <= 6000 else selected[:6000] + " ... (cut off)"
    return f"Selected text ({len(selected)} characters): {clipped}"


# ======================================================================= FOCUS & STOPWATCH
def start_focus(minutes=25, task=""):
    minutes = max(1.0, min(180.0, float(minutes)))
    label = f"focus: {task}".strip(": ") if task else "focus session"
    with _lock:
        items = [r for r in _load("reminders.json", []) if r.get("kind") != "focus"]
        _save("reminders.json", items)
    add_reminder(label, time.time() + minutes * 60, kind="focus")
    try:
        import lifestyle
        lifestyle.focus_on(minutes)  # quiet JOEL and a dimmed HUD for the session
    except Exception as error:
        print(f"[focus] {error}")
    if getattr(config, "FOCUS_SHOWS_DESKTOP", False) and SYSTEM == "Windows":
        from desktop import hotkey
        hotkey("win", "d")
    elif getattr(config, "FOCUS_SHOWS_DESKTOP", False) and IS_MAC:
        try:
            macos.hide_other_apps()
        except Exception as _err:
            errlog.note('features.start_focus', _err)
    return f"Focus session started for {minutes:g} minutes" + (f" on {task}" if task else "") + \
        ". I'll stay quiet and tell you when it's break time."


def stopwatch(action="start"):
    state = _load("stopwatch.json", {})
    now = time.time()

    def spoken(seconds):
        seconds = int(seconds)
        h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
        parts = ([f"{h} hour{'s' * (h != 1)}"] if h else []) + ([f"{m} minute{'s' * (m != 1)}"] if m else []) \
            + [f"{s} second{'s' * (s != 1)}"]
        return ", ".join(parts)

    if action == "start":
        _save("stopwatch.json", {"start": now})
        return "Stopwatch started."
    if not state.get("start"):
        return "There's no stopwatch running."
    elapsed = now - state["start"]
    if action == "stop":
        _save("stopwatch.json", {})
        return f"Stopwatch stopped at {spoken(elapsed)}."
    return f"Stopwatch is at {spoken(elapsed)}."


# =============================================================================== DISPLAY
def set_brightness(level=None, change=None):
    """Laptop screen brightness (built-in displays only)."""
    if IS_MAC:
        try:
            return macos.set_brightness(level, change)
        except PermissionError as error:
            return str(error)
    if SYSTEM != "Windows":
        return "Brightness control is only supported on Windows and macOS in this version."

    def ps(command):
        return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True,
                              timeout=20, creationflags=0x08000000)

    if level is None:
        current = ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
        try:
            now = int(current.stdout.strip().splitlines()[0])
        except (ValueError, IndexError):
            return "I can't control this screen's brightness (it may be an external monitor)."
        level = now + int(change or 0)
    level = max(0, min(100, int(level)))
    result = ps("Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
                f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={level}}}")
    if result.returncode != 0:
        return "I can't control this screen's brightness (it may be an external monitor)."
    return f"Brightness set to {level} percent."


# ================================================================================== FUN
def random_choice(kind="coin", options=None, sides=6, count=1, low=1, high=100):
    import random as _random
    if kind == "coin":
        return "Coin flip: " + _random.choice(["heads", "tails"]) + "."
    if kind == "dice":
        sides, count = max(2, int(sides)), max(1, min(10, int(count)))
        rolls = [_random.randint(1, sides) for _ in range(count)]
        return f"Rolled {', '.join(map(str, rolls))}" + (f" (total {sum(rolls)})" if count > 1 else "") + "."
    if kind == "number":
        low, high = int(low), int(high)
        if low > high:
            low, high = high, low
        return f"Random number: {_random.randint(low, high)}."
    if kind == "pick":
        choices = [o for o in (options or []) if str(o).strip()]
        return f"Picked: {_random.choice(choices)}." if choices else "Give me some options to pick from."
    return "Unknown kind."


# =============================================================================== POWER
def sleep_computer(confirmed=False):
    if not confirmed:
        return "Not done: ask the user to confirm they want the computer put to sleep, then call again with confirmed=true."
    if SYSTEM == "Windows":
        command = ["powershell", "-NoProfile", "-Command",
                   "Add-Type -AssemblyName System.Windows.Forms; "
                   "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"]
    elif SYSTEM == "Darwin":
        command = ["pmset", "sleepnow"]
    else:
        command = ["systemctl", "suspend"]
    threading.Timer(4, lambda: subprocess.Popen(command, creationflags=0x08000000 if SYSTEM == "Windows" else 0)).start()
    return "Putting the computer to sleep in a few seconds."


# ================================================================================ VISION
def _capture_windows(rect=None):
    """Screenshot via Windows GDI (no extra packages). Returns (width, height, RGB numpy array)."""
    import numpy as np
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    try:  # capture at real pixel size on high-DPI screens
        old_context = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception as _err:
        errlog.note('features._capture_windows', _err)
        old_context = None
    try:
        if rect is None:  # main monitor
            left, top, width, height = 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        else:
            left, top, right, bottom = rect
            width, height = right - left, bottom - top
        screen_dc = user32.GetDC(0)
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        gdi32.SelectObject(memory_dc, bitmap)
        gdi32.BitBlt(memory_dc, 0, 0, width, height, screen_dc, left, top, 0x00CC0020 | 0x40000000)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(0, screen_dc)
    finally:
        if old_context is not None:
            try:
                user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old_context))
            except Exception as _err:
                errlog.note('features._capture_windows', _err)
    pixels = np.frombuffer(buffer.raw, dtype=np.uint8).reshape(height, width, 4)
    return width, height, pixels[:, :, 2::-1].copy()  # BGRA -> RGB


def _encode_png(rgb):
    height, width = rgb.shape[:2]
    rows = b"".join(b"\x00" + rgb[y].tobytes() for y in range(height))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def _shrink(rgb, max_width=1280):
    import numpy as np
    height, width = rgb.shape[:2]
    if width <= max_width:
        return rgb
    step = int(math.ceil(width / max_width))
    h, w = height // step * step, width // step * step
    return rgb[:h, :w].reshape(h // step, step, w // step, step, 3).mean(axis=(1, 3)).astype(np.uint8)


def screen_image(scope="window"):
    """PNG of the user's current window (or whole screen), shrunk for the vision model."""
    if IS_MAC:
        rect, title = None, ""
        if scope == "window":
            handle, app = macos.user_window()
            if handle:
                title = f"{handle[1]} - {app}" if handle[1] else app
                rect = macos.window_rect(handle)
        return macos.capture_png(rect), title
    if SYSTEM != "Windows":
        raise RuntimeError("Screen vision is only supported on Windows and macOS in this version.")
    rect = None
    title = ""
    if scope == "window":
        import desktop
        hwnd, title = desktop.active_window_handle()
        if hwnd:
            from ctypes import wintypes
            box = wintypes.RECT()
            try:
                ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(box), ctypes.sizeof(box))
            except Exception as _err:
                errlog.note('features.screen_image', _err)
                ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(box))
            if box.right - box.left > 200 and box.bottom - box.top > 150:
                rect = (max(0, box.left), max(0, box.top), box.right, box.bottom)
    _w, _h, rgb = _capture_windows(rect)
    for width in (1280, 1024, 800):  # keep under the vision model's 4 MB image limit
        png = _encode_png(_shrink(rgb, width))
        if len(png) < 2_800_000:
            break
    return png, title


VISION_PREFERENCE = ["meta-llama/llama-4-scout-17b-16e-instruct", "meta-llama/llama-4-maverick-17b-128e-instruct"]
# Seeing the screen: Gemini first (works on the free key), then Groq, then OpenAI.
GEMINI_VISION_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
OPENAI_VISION_MODEL = "gpt-4.1-mini"


def _env_keys(name):
    """GEMINI_API_KEY, GEMINI_API_KEY_2, ... in order."""
    keys = [os.environ.get(name, "").strip()]
    keys += [os.environ.get(f"{name}_{n}", "").strip() for n in range(2, 10)]
    return [k for k in keys if k]


def _openai_style_chat(base_url, key, model, messages, max_tokens=600, timeout=60):
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "JOEL-assistant/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))["choices"][0]["message"].get("content", "") or ""


def _vision_candidates():
    """(label, base URL, key, model) to try, best first."""
    found = []
    for key in _env_keys("GEMINI_API_KEY"):
        for model in GEMINI_VISION_MODELS:
            found.append(("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", key, model))
    if os.environ.get("GROQ_API_KEY", "").strip():
        try:
            import brain  # imported here: brain.py imports this module
            available = brain.groq_models()
        except Exception as _err:
            errlog.note('features._vision_candidates', _err)
            available = []
        models = [m for m in VISION_PREFERENCE if m in available] + \
                 [m for m in available if ("vision" in m or "llama-4" in m) and m not in VISION_PREFERENCE]
        for model in models[:2]:
            found.append(("Groq", "https://api.groq.com/openai/v1", os.environ["GROQ_API_KEY"].strip(), model))
    for key in _env_keys("OPENAI_API_KEY")[:1]:
        found.append(("OpenAI", "https://api.openai.com/v1", key, OPENAI_VISION_MODEL))
    return found


def _ask_vision(url, prompt):
    """Send one image (a data: URL) and a prompt to the first vision model that answers. Text or None."""
    messages = [{"role": "user", "content": [
        {"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}]
    failed = set()  # (provider, key) pairs that are out of action: skip their other models
    for label, base, key, model in _vision_candidates():
        if (label, key) in failed:
            continue
        try:
            answer = _openai_style_chat(base, key, model, messages)
            if answer.strip():
                return re.sub(r"\s+", " ", answer).strip()
        except urllib.error.HTTPError as error:
            print(f"[vision] {label} {model}: HTTP {error.code} {error.read()[:200]!r}")
            if error.code in (401, 402, 403, 429):
                failed.add((label, key))
        except Exception as error:
            print(f"[vision] {label} {model}: {error}")
    return None


# The HUD window takes the photo (it already has camera access through the browser); JOEL sets this at start.
# camera_capture(timeout) -> "data:image/jpeg;base64,..." or raises RuntimeError with a reason.
camera_capture = None


def look_through_camera(question="What can you see?"):
    """One photo from the webcam, only when the user asks. Never saved, never continuous."""
    if not getattr(config, "CAMERA_ENABLED", False):
        return ("CAMERA IS SWITCHED OFF, so no photo was taken. Tell the user that plainly, and that they can say "
                "'turn on the camera' or switch it on in Menu > Settings > Camera. Don't pretend you looked.")
    if not _vision_candidates():
        return "To see through the camera I need a Gemini, Groq or OpenAI key."
    if camera_capture is None:
        return "The camera works through my HUD window, and it isn't open right now."
    try:
        url = camera_capture(20)
    except Exception as error:
        return f"I couldn't take the photo: {error}"
    play_sound("camera")
    prompt = (f"The user took this photo with their webcam and asks: {question} "
              "Identify what they're showing or holding as specifically as you can (brand, model, species, title "
              "etc. when visible). Read any important text exactly. Answer in at most 4 sentences. If it's a "
              "product, say what it's called so it can be searched for.")
    answer = _ask_vision(url, prompt)
    return ("From the photo: " + answer) if answer else "I took the photo but couldn't get it analysed just now."


def look_at_screen(question="What's on the screen?", scope="window"):
    import base64
    candidates = _vision_candidates()
    if not candidates:
        return "To see the screen I need a Gemini, Groq or OpenAI key."
    try:
        png, title = screen_image(scope)
    except Exception as error:
        return f"Couldn't capture the screen: {error}"
    url = "data:image/png;base64," + base64.b64encode(png).decode()
    where = f"the '{title}' window" if title and scope == "window" else "the screen"
    prompt = (f"This is a screenshot of {where} on the user's computer. {question} "
              "Answer helpfully and concisely (max 5 sentences). Read out any important text exactly.")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}]
    failed = set()  # (provider, key) pairs that are out of action: skip their other models
    for label, base, key, model in candidates:
        if (label, key) in failed:
            continue
        try:
            answer = _openai_style_chat(base, key, model, messages)
            if answer.strip():
                return f"Looking at {where}: " + re.sub(r"\s+", " ", answer).strip()
        except urllib.error.HTTPError as error:
            print(f"[vision] {label} {model}: HTTP {error.code} {error.read()[:200]!r}")
            if error.code in (401, 402, 403, 429):
                failed.add((label, key))
        except Exception as error:
            print(f"[vision] {label} {model}: {error}")
    return "I couldn't get a look at the screen just now."


# ======================================================================= CONVERSATION LOG
_history_cleared = False


def log_conversation(user, reply):
    try:
        with _lock:
            path = DATA / "conversations.jsonl"
            with open(path, "a", encoding="utf-8") as log:
                log.write(json.dumps({"time": datetime.datetime.now().isoformat(timespec="seconds"),
                                      "user": user, "joel": reply}, ensure_ascii=False) + "\n")
            _trim_history(path)
    except OSError:
        pass
    try:
        import vault
        vault.mirror_conversation(user, reply)  # Markdown copy in the Obsidian vault, if one is set up
    except Exception as _err:
        errlog.note('features.log_conversation', _err)


def _trim_history(path):
    """Keep only recent conversations: the last HISTORY_DAYS days, at most HISTORY_MAX exchanges."""
    days = getattr(config, "HISTORY_DAYS", 30)
    most = getattr(config, "HISTORY_MAX", 500)
    lines = path.read_text(encoding="utf-8").splitlines()
    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    kept = []
    for line in lines[-most:]:
        try:
            if datetime.datetime.fromisoformat(json.loads(line)["time"]) < cutoff:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        kept.append(line)
    if len(kept) != len(lines):
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(l + "\n" for l in kept), encoding="utf-8")
        os.replace(tmp, path)


def clear_history():
    """Delete every saved conversation. JOEL also forgets the current chat."""
    global _history_cleared
    path = DATA / "conversations.jsonl"
    with _lock:
        try:
            count = len(path.read_text(encoding="utf-8").splitlines())
        except OSError:
            count = 0
        try:
            path.write_text("", encoding="utf-8")
        except OSError as error:
            return f"I couldn't clear the history: {error}"
        _history_cleared = True
    return f"Done. I've cleared our chat history ({count} conversations)." if count else \
        "Done. There was no chat history to clear."


def conversation_items():
    """Saved conversations, oldest first (for the Memory viewer)."""
    try:
        lines = (DATA / "conversations.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    items = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            item = None
        items.append(item if isinstance(item, dict) else {"time": "", "user": "(damaged line)", "joel": ""})
    return items


def delete_conversation(index):
    """Delete one saved exchange (by its position in conversation_items())."""
    path = DATA / "conversations.jsonl"
    with _lock:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return False
        if not 0 <= index < len(lines):
            return False
        del lines[index]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
        os.replace(tmp, path)
    return True


def history_was_cleared():
    """True once after clear_history() - so the current chat is wiped too, and not saved again."""
    global _history_cleared
    with _lock:
        cleared, _history_cleared = _history_cleared, False
    return cleared


def recent_conversation(turns=6):
    """The last few exchanges, so JOEL picks up where you left off after a restart."""
    path = DATA / "conversations.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-turns:]
    except OSError:
        return []
    history = []
    for line in lines:
        try:
            item = json.loads(line)
            user, reply = item["user"], item.get("joel")
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # skip a damaged line instead of failing to start
        if not isinstance(user, str) or not isinstance(reply, str):
            continue
        history += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
    return history


def search_conversations(query="", days=30):
    path = DATA / "conversations.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "There are no past conversations saved yet."
    cutoff = datetime.datetime.now() - datetime.timedelta(days=float(days))
    from desktop import match_score
    found = []
    for line in lines:
        try:
            item = json.loads(line)
            when = datetime.datetime.fromisoformat(item["time"])
        except (ValueError, KeyError):
            continue
        if when < cutoff:
            continue
        text = f"{item.get('user', '')} {item.get('joel', '')}"
        score = match_score(query, text) if query.strip() else 100
        if score >= 55:
            found.append((score, when, item))
    if not found:
        return f"I couldn't find anything about '{query}' in our conversations from the last {days:g} days."
    found.sort(key=lambda f: (f[0], f[1]), reverse=True)
    parts = [f"{w.strftime('%a %d %b %I:%M %p')}: you said '{i.get('user', '')}', I said '{str(i.get('joel', ''))[:160]}'"
             for _, w, i in sorted(found[:6], key=lambda f: f[1])]
    return "From past conversations: " + " | ".join(parts)


# ============================================================================ TOKEN USAGE
def add_tokens(count):
    """Count the brain's tokens per day (for the HUD's 'Tokens' line). Keeps the last 30 days."""
    today = datetime.date.today().isoformat()
    with _lock:
        usage = _load("token_usage.json", {})
        usage[today] = int(usage.get(today, 0)) + max(0, int(count or 0))
        for day in sorted(usage)[:-30]:
            usage.pop(day, None)
        _save("token_usage.json", usage)
        return usage[today]


def tokens_today():
    return int(_load("token_usage.json", {}).get(datetime.date.today().isoformat(), 0))


# ============================================================================= SETTINGS
def load_setting(name, default=None):
    return _load("settings.json", {}).get(name, default)


def save_setting(name, value):
    with _lock:
        settings = _load("settings.json", {})
        settings[name] = value
        _save("settings.json", settings)


def is_quiet_time():
    """Late at night JOEL speaks softly and skips non-essential sounds and alerts."""
    hours = getattr(config, "QUIET_HOURS", None)
    if not hours:
        return False
    start, end = hours
    hour = datetime.datetime.now().hour
    return (start <= hour or hour < end) if start > end else (start <= hour < end)
