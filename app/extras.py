"""
JOEL extras: personal knowledge base, routines, keyboard shortcuts, Downloads tidy-up, power
actions, Wi-Fi/Bluetooth, adding calendar events, WhatsApp, news headlines, backup/restore and
self-diagnosis.
"""

import datetime
import json
import math
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from collections import Counter
from pathlib import Path

import errlog
import config
import macos

SYSTEM = platform.system()
IS_MAC = SYSTEM == "Darwin"
BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
NO_WINDOW = 0x08000000 if SYSTEM == "Windows" else 0


def _load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(name, value):
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, DATA / name)


def _powershell(script, timeout=30):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)


# ========================================================================= KNOWLEDGE BASE
TEXT_TYPES = {".txt", ".md", ".docx", ".pptx", ".pdf", ".csv", ".rtf"}
_index_lock = threading.Lock()
_index = {"chunks": [], "built": 0}


def _is_cloud_only(path):
    """OneDrive files that aren't downloaded - reading them would trigger a (slow) download."""
    try:
        attributes = os.stat(path).st_file_attributes  # Windows only
        return bool(attributes & 0x400000) or bool(attributes & 0x1000)
    except (AttributeError, OSError):
        return False


def _xml_text(data):
    text = re.sub(r"</w:p>|</a:p>", "\n", data)
    text = re.sub(r"<[^>]+>", "", text)
    for entity, char in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(entity, char)
    return text


def read_text(path):
    """Plain text from txt/md/csv/rtf/docx/pptx/pdf (pdf needs the pypdf package)."""
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md", ".csv"):
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".rtf":
        return re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", path.read_text(encoding="utf-8", errors="ignore"))
    if suffix in (".docx", ".pptx"):
        with zipfile.ZipFile(path) as z:
            names = ["word/document.xml"] if suffix == ".docx" else sorted(
                (n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
            return "\n".join(_xml_text(z.read(n).decode("utf-8", errors="ignore")) for n in names)
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return ""
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:60])
    return ""


def _words(text):
    return re.findall(r"[a-z0-9]{2,}", text.lower())


def knowledge_folders():
    import desktop
    names = getattr(config, "KNOWLEDGE_FOLDERS", ["Documents", "Desktop"])
    roots = [r for r in desktop.personal_folders() if r.name in names]
    extra = [Path(p) for p in getattr(config, "EXTRA_KNOWLEDGE_FOLDERS", []) if Path(p).is_dir()]
    return roots + extra


def build_index():
    """Read documents into searchable chunks. Cached in data/kb_cache.json so it's quick next time."""
    import desktop
    cache = _load("kb_cache.json", {})
    chunks, fresh_cache, files = [], {}, 0
    for entry in desktop._scan(knowledge_folders(), max_depth=5, time_limit=25, max_entries=60000):
        path = Path(entry.path)
        if path.suffix.lower() not in TEXT_TYPES or files >= 2500:
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        if stat.st_size > 25_000_000 or _is_cloud_only(entry.path):
            continue
        files += 1
        key = f"{entry.path}|{int(stat.st_mtime)}"
        if key in cache:
            text = cache[key]
        else:
            try:
                text = read_text(path)
            except Exception as _err:
                errlog.note('extras.build_index', _err)
                text = ""
            text = re.sub(r"\s+", " ", text).strip()[:200_000]
        fresh_cache[key] = text
        for start in range(0, len(text), 700):
            piece = text[start:start + 900]
            if len(piece) > 40:
                chunks.append({"file": entry.path, "text": piece, "words": Counter(_words(piece))})
    _save("kb_cache.json", fresh_cache)
    with _index_lock:
        _index["chunks"], _index["built"] = chunks, time.time()
    print(f"[knowledge] Indexed {files} documents ({len(chunks)} passages).")
    return files


def search_documents(question):
    if not _index["chunks"] or time.time() - _index["built"] > 3600:
        build_index()
    with _index_lock:
        chunks = list(_index["chunks"])
    terms = [w for w in _words(question) if w not in {"the", "what", "does", "my", "in", "is", "of", "about",
                                                       "and", "to", "a", "an", "for", "how", "say", "said", "do"}]
    if not terms or not chunks:
        return "I couldn't find anything about that in your documents."
    n = len(chunks)
    document_frequency = {t: sum(1 for c in chunks if t in c["words"]) for t in set(terms)}
    scored = []
    for chunk in chunks:
        score = 0.0
        for term in terms:
            tf = chunk["words"].get(term, 0)
            if tf:
                idf = math.log(1 + (n - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2)
        name_hits = sum(1 for t in terms if t in Path(chunk["file"]).stem.lower())
        score += name_hits * 1.5
        if score > 0:
            scored.append((score, chunk))
    if not scored:
        return "I couldn't find anything about that in your documents."
    scored.sort(key=lambda s: s[0], reverse=True)
    results, used = [], set()
    for score, chunk in scored:
        if len(results) == 4:
            break
        tag = (chunk["file"], chunk["text"][:50])
        if tag in used:
            continue
        used.add(tag)
        results.append(f"[{Path(chunk['file']).name}] {chunk['text']}")
    return "Passages from the user's documents (answer from these and mention the file name):\n" + "\n".join(results)


# =============================================================================== ROUTINES
DEFAULT_ROUTINES = {
    "study mode": {"say": "Study mode on. Twenty five minutes of focus, starting now. You've got this.",
                   "steps": [{"tool": "start_focus", "args": {"minutes": 25, "task": "study"}},
                             {"tool": "set_volume", "args": {"level": 30}},
                             {"tool": "play_on_youtube", "args": {"query": "lofi hip hop radio"}}]},
    "good night": {"say": "Night night. Here's tomorrow:",
                   "steps": [{"tool": "set_brightness", "args": {"level": 30}},
                             {"tool": "set_volume", "args": {"level": 20}},
                             {"tool": "calendar_events", "args": {"when": "tomorrow"}, "speak": True},
                             {"tool": "list_reminders", "args": {}, "speak": True}]},
    "focus mode": {"say": "Focus mode. Desktop cleared and a 50 minute timer's running.",
                   "steps": [{"tool": "window_action", "args": {"name": "", "action": "show_desktop"}},
                             {"tool": "start_focus", "args": {"minutes": 50}}]},
}


def routines():
    saved = _load("routines.json", None)
    if saved is None:
        _save("routines.json", DEFAULT_ROUTINES)
        return dict(DEFAULT_ROUTINES)
    return saved


def find_routine(command):
    text = re.sub(r"[^a-z0-9 ]", " ", command.lower())
    text = re.sub(r"^(run|start|begin|activate|turn on|switch to|enable|go into|enter|do)( my| the)? ", "", text.strip())
    text = re.sub(r" (routine|please|now)$", "", text.strip()).strip()
    for name in routines():
        if text == name or text == name.replace(" mode", "") + " mode" or text == name.replace(" mode", ""):
            return name
    return None


def create_routine(name, steps, say=""):
    """steps: list of commands in words, e.g. ['set volume to 30', 'open spotify']."""
    name = name.strip().lower()
    if not name or not steps:
        return "A routine needs a name and at least one step."
    all_routines = routines()
    all_routines[name] = {"say": say or f"{name.title()} is on.", "steps": [str(s) for s in steps]}
    _save("routines.json", all_routines)
    return f"Routine '{name}' saved with {len(steps)} steps. Say '{name}' to run it."


def delete_routine(name):
    all_routines = routines()
    if name.lower() not in all_routines:
        return f"There's no routine called {name}."
    del all_routines[name.lower()]
    _save("routines.json", all_routines)
    return f"Deleted the '{name}' routine."


def list_routines():
    names = list(routines())
    return "Routines: " + ", ".join(names) + "." if names else "No routines yet."


# ======================================================================== KEYBOARD SHORTCUTS
KEY_NAMES = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "page up": 0x21, "pagedown": 0x22, "page down": 0x22, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, "printscreen": 0x2C, "capslock": 0x14,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE,
}
KEY_NAMES.update({f"f{i}": 0x6F + i for i in range(1, 13)})


def press_keys(keys, times=1):
    """Press a shortcut in the user's window, e.g. 'ctrl+b', 'f5', 'right', 'ctrl+shift+n', 'alt+tab'.
    On a Mac use 'cmd+b' etc.; 'win'/'windows' also mean Command there."""
    if IS_MAC:
        import features
        parts = [p.strip().lower() for p in re.split(r"\s*\+\s*", keys) if p.strip()]
        if not parts:
            return "Which keys should I press?"
        if parts == ["alt", "tab"] or parts == ["cmd", "tab"]:
            parts = ["cmd", "tab"]
        try:
            macos.key_action(parts)  # check the keys before touching anything
            features._focus_user_window()
            time.sleep(0.15)
            macos.press(parts, max(1, min(50, int(times))))
        except (ValueError, PermissionError) as error:
            return str(error)
        except Exception as error:
            return f"macOS wouldn't press that ({str(error)[:120]})."
        return f"Pressed {keys}" + (f" {times} times." if int(times) > 1 else ".")
    if SYSTEM != "Windows":
        return "Keyboard shortcuts are only supported on Windows and macOS in this version."
    import ctypes
    import features
    codes = []
    for part in [p.strip().lower() for p in re.split(r"\s*\+\s*", keys) if p.strip()]:
        if part in KEY_NAMES:
            codes.append(KEY_NAMES[part])
        elif len(part) == 1 and part.isalnum():
            codes.append(ord(part.upper()))
        else:
            return f"I don't know the key '{part}'."
    if not codes:
        return "Which keys should I press?"
    features._focus_user_window()
    time.sleep(0.15)
    user32 = ctypes.windll.user32
    for _ in range(max(1, min(50, int(times)))):
        for code in codes:
            user32.keybd_event(code, 0, 0, 0)
            time.sleep(0.02)
        for code in reversed(codes):
            user32.keybd_event(code, 0, 2, 0)
            time.sleep(0.02)
        time.sleep(0.05)
    return f"Pressed {keys}" + (f" {times} times." if int(times) > 1 else ".")


# =========================================================================== TIDY DOWNLOADS
CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".svg", ".tif", ".tiff"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xls", ".xlsx", ".csv",
                  ".ppt", ".pptx", ".odp", ".ods", ".epub"},
    "Installers": {".exe", ".msi", ".msix", ".appx", ".dmg", ".pkg"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".iso"},
    "Videos": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv"},
    "Music": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"},
    "Code": {".py", ".js", ".html", ".css", ".java", ".cpp", ".c", ".json", ".ipynb"},
}


def _downloads():
    import desktop
    for root in desktop.personal_folders():
        if root.name == "Downloads":
            return root
    return Path.home() / "Downloads"


def tidy_downloads(confirmed=False):
    folder = _downloads()
    plan = []
    for item in folder.iterdir():
        if not item.is_file() or item.name.startswith(".") or item.suffix.lower() in (".crdownload", ".part", ".tmp"):
            continue
        if time.time() - item.stat().st_mtime < 120:
            continue  # still downloading / just arrived
        category = next((c for c, exts in CATEGORIES.items() if item.suffix.lower() in exts), "Other")
        plan.append((item, folder / category / item.name))
    if not plan:
        return "Downloads is already tidy."
    counts = Counter(target.parent.name for _, target in plan)
    summary = ", ".join(f"{n} into {c}" for c, n in counts.most_common())
    if not confirmed:
        return (f"PLAN, nothing moved yet: {len(plan)} files - {summary}. Ask the user to confirm, "
                "then call again with confirmed=true. (It can be undone.)")
    moved = []
    for source, target in plan:
        target.parent.mkdir(exist_ok=True)
        destination = target
        counter = 1
        while destination.exists():
            destination = target.with_name(f"{target.stem} ({counter}){target.suffix}")
            counter += 1
        try:
            shutil.move(str(source), str(destination))
            moved.append([str(destination), str(source)])
        except OSError:
            continue
    _save("tidy_undo.json", moved)
    return f"Tidied {len(moved)} files: {summary}. Say 'undo the tidy-up' to put them back."


def undo_tidy():
    moved = _load("tidy_undo.json", [])
    restored = 0
    for destination, original in moved:
        if os.path.exists(destination) and not os.path.exists(original):
            shutil.move(destination, original)
            restored += 1
    _save("tidy_undo.json", [])
    return f"Put {restored} files back where they were." if restored else "There's nothing to undo."


# ================================================================================== POWER
def power_action(action, confirmed=False):
    commands = {"shutdown": ["shutdown", "/s", "/t", "60"], "restart": ["shutdown", "/r", "/t", "60"],
                "logoff": ["shutdown", "/l"], "cancel": ["shutdown", "/a"]}
    if action not in commands:
        return "Unknown power action."
    if IS_MAC:
        if action != "cancel" and not confirmed:
            return f"Not done: ask the user to confirm they want to {action}, then call again with confirmed=true."
        if action == "cancel":
            return "Cancelled - your Mac will stay on." if macos.power("cancel") else "There was no shutdown or restart to cancel."
        macos.power(action)
        return {"shutdown": "Shutting down in one minute. Say 'cancel the shutdown' to stop it.",
                "restart": "Restarting in one minute. Say 'cancel the restart' to stop it.",
                "logoff": "Logging you out. macOS will ask you to save anything open."}[action]
    if SYSTEM != "Windows":
        return "Power actions are only supported on Windows and macOS in this version."
    if action != "cancel" and not confirmed:
        return f"Not done: ask the user to confirm they want to {action}, then call again with confirmed=true."
    result = subprocess.run(commands[action], capture_output=True, text=True, creationflags=NO_WINDOW)
    if action == "cancel":
        return "Cancelled the shutdown." if result.returncode == 0 else "There was no shutdown to cancel."
    return {"shutdown": "Shutting down in one minute. Say 'cancel the shutdown' to stop it.",
            "restart": "Restarting in one minute. Say 'cancel the restart' to stop it.",
            "logoff": "Signing you out."}[action]


# ============================================================================ WIFI / BLUETOOTH
RADIO_SCRIPT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
Function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$radio = $radios | Where-Object { $_.Kind -eq '__KIND__' } | Select-Object -First 1
if (-not $radio) { Write-Output 'NONE'; exit }
Write-Output (Await ($radio.SetStateAsync('__STATE__')) ([Windows.Devices.Radios.RadioAccessStatus]))
"""


def set_radio(kind, state):
    if IS_MAC:
        on = str(state).lower() in ("on", "true", "1", "enable")
        if kind.lower().replace("-", "") in ("wifi", "wlan", "wireless"):
            return macos.set_wifi(on)
        return macos.set_bluetooth(on)
    if SYSTEM != "Windows":
        return "Only supported on Windows and macOS in this version."
    kind = "WiFi" if kind.lower().replace("-", "") in ("wifi", "wlan", "wireless") else "Bluetooth"
    state = "On" if str(state).lower() in ("on", "true", "1", "enable") else "Off"
    result = _powershell(RADIO_SCRIPT.replace("__KIND__", kind).replace("__STATE__", state))
    output = result.stdout.strip()
    if "NONE" in output:
        return f"This computer doesn't seem to have {kind}."
    if "Allowed" in output:
        extra = " Heads up: I need the internet for most things, so I'll be limited until it's back on." \
            if kind == "WiFi" and state == "Off" else ""
        return f"{'Wi-Fi' if kind == 'WiFi' else 'Bluetooth'} turned {state.lower()}.{extra}"
    return f"Windows didn't let me change {kind} ({output or result.stderr.strip()[:120]})."


def do_not_disturb():
    if SYSTEM == "Windows":
        os.startfile("ms-settings:notifications")  # noqa: E1101
        return ("Opened notification settings - Windows doesn't let apps flip Do Not Disturb directly, so "
                "switch it on at the top there (or click the bell in the bottom-right corner).")
    if IS_MAC:
        macos.open_settings("focus")
        return ("Opened Focus settings - macOS doesn't let apps switch Do Not Disturb on directly, so turn it on "
                "there, or click Control Centre in the top-right corner and choose Focus.")
    return "Only supported on Windows and macOS in this version."


# ====================================================================== CALENDAR (ADD EVENT)
def add_calendar_event(title, start, end="", location=""):
    """Opens the user's calendar (Google or Outlook) with the event filled in; they click Save."""
    import features
    try:
        begin = datetime.datetime.fromtimestamp(features.parse_when(start))
    except ValueError as error:
        return str(error)
    try:
        finish = datetime.datetime.fromtimestamp(features.parse_when(end)) if end else begin + datetime.timedelta(hours=1)
    except ValueError:
        finish = begin + datetime.timedelta(hours=1)
    import connections
    kinds = {a["provider"] for a in connections.accounts("calendar")}
    if "google" in kinds and "outlook" not in kinds:
        webbrowser.open("https://calendar.google.com/calendar/render?" + urllib.parse.urlencode({
            "action": "TEMPLATE", "text": title, "dates": f"{begin:%Y%m%dT%H%M%S}/{finish:%Y%m%dT%H%M%S}", "location": location}))
        return (f"Opened Google Calendar with '{title}' on {begin.strftime('%A %d %B at %I:%M %p').replace(' 0', ' ')} "
                "filled in - just click Save.")
    query = urllib.parse.urlencode({"subject": title, "startdt": begin.strftime("%Y-%m-%dT%H:%M:%S"),
                                    "enddt": finish.strftime("%Y-%m-%dT%H:%M:%S"), "location": location,
                                    "path": "/calendar/action/compose", "rru": "addevent"})
    webbrowser.open("https://outlook.live.com/calendar/0/deeplink/compose?" + query)
    return (f"Opened Outlook with '{title}' on {begin.strftime('%A %d %B at %I:%M %p').replace(' 0', ' ')} "
            "filled in - just click Save.")


# ================================================================================ WHATSAPP
def save_contact(name, phone):
    digits = re.sub(r"[^\d+]", "", phone)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("0") and not digits.startswith("+"):
        digits = getattr(config, "COUNTRY_CODE", "+44") + digits[1:]
    if not digits.startswith("+"):
        digits = "+" + digits
    if len(re.sub(r"\D", "", digits)) < 8:
        return "That doesn't look like a full phone number."
    contacts = _load("contacts.json", {})
    contacts[name.strip().lower()] = {"name": name.strip(), "phone": digits}
    _save("contacts.json", contacts)
    return f"Saved {name}'s number."


def _contact(who):
    contacts = _load("contacts.json", {})
    if re.fullmatch(r"[\d+\s()-]{8,}", who.strip()):
        return who.strip(), re.sub(r"[^\d]", "", who)
    from desktop import match_score
    best = max(contacts.values(), key=lambda c: match_score(who, c["name"]), default=None)
    if best and match_score(who, best["name"]) >= 70:
        return best["name"], re.sub(r"[^\d]", "", best["phone"])
    return None, None


def send_whatsapp(to, message, confirmed=False):
    name, number = _contact(to)
    if not number:
        return (f"I don't have a number for {to}. Ask the user for it and save it with save_contact first.")
    if not confirmed:
        return (f"DRAFT, NOT SENT. WhatsApp to {name}: {message} -- Read it back and ask the user to confirm, "
                "then call again with confirmed=true.")
    url = f"whatsapp://send?phone={number}&text={urllib.parse.quote(message)}"
    try:
        os.startfile(url) if SYSTEM == "Windows" else webbrowser.open(url)  # noqa: E1101
    except OSError:
        webbrowser.open(f"https://wa.me/{number}?text={urllib.parse.quote(message)}")
        return f"Opened WhatsApp Web with the message to {name} - press Send there."
    if SYSTEM == "Windows":
        import ctypes
        for _ in range(16):  # wait for WhatsApp to open the chat, then press Enter to send
            time.sleep(0.5)
            buffer = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), buffer, 256)
            if "whatsapp" in buffer.value.lower():
                time.sleep(1.5)
                ctypes.windll.user32.keybd_event(0x0D, 0, 0, 0)
                ctypes.windll.user32.keybd_event(0x0D, 0, 2, 0)
                return f"Sent to {name} on WhatsApp."
    if IS_MAC:
        try:
            for _ in range(16):  # wait for WhatsApp to come to the front with the chat, then press Return
                time.sleep(0.5)
                front = macos.osa('tell application "System Events" to name of first application '
                                  'process whose frontmost is true', timeout=5)
                if "whatsapp" in front.lower():
                    time.sleep(1.5)
                    macos.press(["return"])
                    return f"Sent to {name} on WhatsApp."
        except Exception as _err:
            errlog.note('extras.send_whatsapp', _err)
    return f"Opened WhatsApp with the message to {name} - press Enter to send it."


def list_contacts():
    contacts = _load("contacts.json", {})
    return ("Saved numbers: " + ", ".join(c["name"] for c in contacts.values()) + ".") if contacts \
        else "No saved numbers yet."


# ==================================================================================== NEWS
_news_cache = {"time": 0, "items": []}


def headlines(limit=8):
    if time.time() - _news_cache["time"] < 1500 and _news_cache["items"]:
        return _news_cache["items"][:limit]
    import xml.etree.ElementTree as ET
    items = []
    for feed in getattr(config, "NEWS_FEEDS", ["https://feeds.bbci.co.uk/news/world/rss.xml"]):
        try:
            request = urllib.request.Request(feed, headers={"User-Agent": "JOEL-assistant"})
            with urllib.request.urlopen(request, timeout=15) as response:
                root = ET.fromstring(response.read())
            for item in root.iter("item"):
                title = (item.findtext("title") or "").strip()
                if title and title not in items:
                    items.append(title)
                if len(items) >= 20:
                    break
        except Exception as error:
            print(f"[news] {feed}: {error}")
    if items:
        _news_cache.update(time=time.time(), items=items)
    return items[:limit]


def news_headlines(count=5):
    items = headlines(int(count))
    return ("Top headlines: " + "; ".join(items) + ".") if items else "I couldn't get the news right now."


# =========================================================================== BACKUP/RESTORE
def _backup_folder():
    import maintenance
    return maintenance.backup_folder()


def backup_joel():
    """Back up memory, voices, reminders, notes and settings (API keys and browser cookies are left out)."""
    import maintenance
    target = maintenance.make_backup(f"JOEL backup {datetime.datetime.now():%Y-%m-%d %H.%M}.zip")
    return f"Backed up my memory, voices, reminders and settings to {target.parent.parent.name}, JOEL Backups."


def restore_joel(confirmed=False):
    folder = _backup_folder()
    backups = sorted(list(folder.glob("JOEL backup *.zip")) + list(folder.glob("JOEL daily *.zip")),
                     key=lambda p: p.stat().st_mtime)
    if not backups:
        return "There are no backups to restore."
    latest = backups[-1]
    if not confirmed:
        return (f"Not done: the newest backup is '{latest.stem}'. Restoring replaces my current memory and settings. "
                "Ask the user to confirm, then call again with confirmed=true.")
    base = BASE.resolve()
    with zipfile.ZipFile(latest) as z:
        for member in z.namelist():
            target = (BASE / member).resolve()
            if member.startswith(("data/", "config.py", "notes.txt")) and base in target.parents:
                z.extract(member, BASE)
    return "Restored from the latest backup. Restart me to load everything."


# ========================================================================= SELF-DIAGNOSIS
def diagnose_myself():
    log = BASE / "joel.log"
    try:
        lines = log.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return "I don't have a log to check."
    start = max((i for i, line in enumerate(lines) if line.startswith("===== JOEL started")), default=0)
    session = lines[start:]
    problems = [l for l in session if re.search(r"error|failed|unavailable|traceback|exception|rejected|"
                                                r"couldn't|can't|limit|timed out|HTTP \d{3}", l, re.I)
                and "warn" not in l.lower()]
    timings = [l for l in session if l.startswith("[timing]")][-5:]
    info = [l for l in session[:12] if l.startswith("[")]
    return ("Startup: " + " | ".join(info) + ". Recent problems: " + (" | ".join(problems[-8:]) or "none")
            + ". Recent timings: " + (" | ".join(timings) or "none") + ". Explain any problems in plain words "
            "and suggest a fix (settings are in config.py).")
