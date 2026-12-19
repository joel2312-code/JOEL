"""
JOEL desktop control: find and open files, folders and apps, manage windows and browser tabs.

Window and tab control use Windows' own APIs on Windows and AppleScript on a Mac (see macos.py),
with no extra installs. File and folder search works on every system.
"""

import ctypes
import difflib
import json
import os
import platform
import re
import subprocess
import threading
import time
from pathlib import Path

import errlog
import macos

SYSTEM = platform.system()
IS_MAC = SYSTEM == "Darwin"
HOME = Path.home()

# =============================================================================== MATCHING
FILLER_WORDS = {"the", "my", "a", "an", "file", "document", "doc", "folder", "called", "named",
                "please", "open", "up", "app", "application", "window", "program", "for", "me"}


def _words(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in FILLER_WORDS]


def match_score(query, candidate):
    """How well a spoken name matches a file, folder, window or app name (0-100)."""
    q_words = _words(query)
    if not q_words:
        return 0
    q = " ".join(q_words)
    c = " ".join(re.findall(r"[a-z0-9]+", candidate.lower()))
    if not c:
        return 0
    if q == c:
        return 100
    if re.search(rf"\b{re.escape(q)}\b", c):
        return 90
    if q in c.replace(" ", "") or q.replace(" ", "") in c.replace(" ", ""):
        return 80
    c_words = c.split()
    hits = sum(1 for w in q_words if any(w == cw or (len(w) > 3 and cw.startswith(w)) for cw in c_words))
    if hits == len(q_words):
        return 75
    fuzzy = max((difflib.SequenceMatcher(None, w, cw).ratio() for w in q_words for cw in c_words), default=0)
    partial = hits / len(q_words)
    return int(max(partial * 60, fuzzy * 55, difflib.SequenceMatcher(None, q, c).ratio() * 60))


def best_matches(query, items, key=lambda x: x, minimum=55, limit=5):
    scored = [(match_score(query, key(item)), item) for item in items]
    scored = [pair for pair in scored if pair[0] >= minimum]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[:limit]


# ================================================================================== FILES
KIND_EXTENSIONS = {
    "pdf": {".pdf"},
    "word": {".doc", ".docx", ".odt", ".rtf"},
    "document": {".doc", ".docx", ".odt", ".rtf", ".pdf", ".txt", ".md"},
    "excel": {".xls", ".xlsx", ".xlsm", ".csv", ".ods"},
    "spreadsheet": {".xls", ".xlsx", ".xlsm", ".csv", ".ods"},
    "powerpoint": {".ppt", ".pptx", ".odp", ".key"},
    "presentation": {".ppt", ".pptx", ".odp", ".key"},
    "photo": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".svg"},
    "video": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv"},
    "music": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"},
    "text": {".txt", ".md"},
    "code": {".py", ".js", ".ts", ".html", ".css", ".java", ".cpp", ".c", ".cs", ".json"},
    "zip": {".zip", ".rar", ".7z"},
}
SKIP_FOLDERS = {"node_modules", ".git", "__pycache__", "venv", ".venv", "appdata", "$recycle.bin",
                "site-packages", "cache", ".cache", "temp", "tmp"}
PERSONAL_FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Movies"]
ICLOUD_DRIVE = HOME / "Library" / "Mobile Documents" / "com~apple~CloudDocs"


_known_folders_cache = None


def _windows_known_folders():
    """Real locations of Desktop, Documents etc., even when OneDrive has moved them."""
    global _known_folders_cache
    if _known_folders_cache is not None:
        return _known_folders_cache
    found = {}
    if SYSTEM == "Windows":
        try:
            import ctypes
            import uuid
            from ctypes import wintypes
            ids = {
                "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
                "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
                "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
                "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
                "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
                "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
            }

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            for name, text in ids.items():
                u = uuid.UUID(text)
                guid = GUID(u.time_low, u.time_mid, u.time_hi_version,
                            (ctypes.c_ubyte * 8)(*u.bytes[8:]))
                ptr = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(guid), 0, None, ctypes.byref(ptr)) == 0:
                    found[name] = Path(ptr.value)
                    ctypes.windll.ole32.CoTaskMemFree(ptr)
        except Exception as error:
            print(f"[desktop] Could not read Windows folder locations ({error}).")
    _known_folders_cache = found
    return found


def personal_folders():
    """The user's main folders, including OneDrive copies. The real (Windows) ones come first."""
    bases = [HOME] + sorted(p for p in HOME.glob("OneDrive*") if p.is_dir())
    if IS_MAC:  # iCloud Drive (its own Desktop/Documents when "Desktop & Documents" syncing is on)
        bases += [ICLOUD_DRIVE] if ICLOUD_DRIVE.is_dir() else []
        bases += sorted(p for p in (HOME / "Library" / "CloudStorage").glob("*") if p.is_dir()) \
            if (HOME / "Library" / "CloudStorage").is_dir() else []
    roots = [f for f in _windows_known_folders().values() if f.is_dir()]
    for base in bases:
        for name in PERSONAL_FOLDERS:
            folder = base / name
            if folder.is_dir() and folder not in roots:
                roots.append(folder)
        if base != HOME and base not in roots:
            roots.append(base)  # OneDrive root itself
    return roots


def _scan(roots, want_folders=False, max_depth=6, time_limit=6.0, max_entries=150_000):
    """Walk folders quickly, skipping system/junk folders. Yields os.DirEntry objects."""
    start, seen = time.time(), 0
    stack = [(str(root), 0) for root in roots]
    visited = set()
    while stack:
        folder, depth = stack.pop()
        if folder in visited:
            continue
        visited.add(folder)
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen > max_entries or time.time() - start > time_limit:
                return
            name = entry.name
            if name.startswith((".", "~$")) or name.lower() in SKIP_FOLDERS:
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if want_folders:
                    yield entry
                if depth < max_depth:
                    stack.append((entry.path, depth + 1))
            elif not want_folders:
                yield entry


def _modified(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def _where(path):
    """A short spoken description of where a file lives, e.g. 'Documents'."""
    p = Path(path)
    for root in personal_folders():
        try:
            relative = p.parent.relative_to(root)
            return root.name if str(relative) == "." else f"{root.name}, {relative.parts[-1]}"
        except ValueError:
            continue
    return p.parent.name


def open_path(path):
    if SYSTEM == "Windows":
        os.startfile(path)  # noqa: E1101 (Windows only)
    elif SYSTEM == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def open_file(name, kind=None):
    extensions = KIND_EXTENSIONS.get((kind or "").lower().rstrip("s"), None) or KIND_EXTENSIONS.get((kind or "").lower())
    candidates = []
    for entry in _scan(personal_folders()):
        stem, ext = os.path.splitext(entry.name)
        if extensions and ext.lower() not in extensions:
            continue
        score = match_score(name, stem)
        if score >= 55:
            candidates.append((score, _modified(entry.path), entry.path))
    if not candidates:
        what = f"{kind} file" if kind else "file"
        return f"I couldn't find a {what} matching '{name}' in your Desktop, Documents, Downloads or other personal folders."
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)  # best match, then most recent
    best = candidates[0][2]
    open_path(best)
    result = f"Opened {os.path.basename(best)} from {_where(best)}."
    others = [os.path.basename(c[2]) for c in candidates[1:4] if c[0] >= candidates[0][0] - 10]
    if others:
        result += " Other close matches: " + ", ".join(others) + "."
    return result


KNOWN_FOLDERS = {
    "desktop": "Desktop", "documents": "Documents", "my documents": "Documents",
    "downloads": "Downloads", "pictures": "Pictures", "photos": "Pictures",
    "music": "Music", "videos": "Movies" if IS_MAC else "Videos", "movies": "Movies",
}


def open_folder(name):
    key = " ".join(_words(name)) or name.lower().strip()
    if key in ("this pc", "my computer", "computer", "pc") and SYSTEM == "Windows":
        subprocess.Popen(["explorer.exe", "shell:MyComputerFolder"])
        return "Opened This PC."
    if key in ("recycle bin", "bin", "trash") and SYSTEM == "Windows":
        subprocess.Popen(["explorer.exe", "shell:RecycleBinFolder"])
        return "Opened the Recycle Bin."
    if IS_MAC and key in ("trash", "bin", "recycle bin", "rubbish bin"):
        subprocess.Popen(["open", str(HOME / ".Trash")])
        return "Opened the Trash."
    if IS_MAC and key in ("this mac", "my mac", "computer", "my computer", "this pc"):
        subprocess.Popen(["osascript", "-e", 'tell application "Finder" to open computer container',
                          "-e", 'tell application "Finder" to activate'])
        return "Opened your Mac in Finder."
    if IS_MAC and key in ("applications", "apps"):
        open_path("/Applications")
        return "Opened your Applications folder."
    if IS_MAC and key in ("icloud", "icloud drive") and ICLOUD_DRIVE.is_dir():
        open_path(str(ICLOUD_DRIVE))
        return "Opened iCloud Drive."
    if key in ("screenshots", "screenshot", "screen shots") and IS_MAC:
        folder = macos.screenshot_folder()
        open_path(str(folder))
        return f"Opened {folder.name}, where your Mac saves screenshots."
    if key in ("screenshots", "screenshot", "screen shots"):
        pictures = _windows_known_folders().get("Pictures", HOME / "Pictures")
        for folder in (pictures / "Screenshots", HOME / "Pictures" / "Screenshots"):
            if folder.is_dir():
                open_path(str(folder))
                return "Opened your Screenshots folder."
    if key in KNOWN_FOLDERS:
        wanted = KNOWN_FOLDERS[key]
        real = _windows_known_folders().get(wanted)
        if real and real.is_dir():
            open_path(str(real))
            return f"Opened your {wanted} folder."
        for root in personal_folders():
            if root.name == wanted:
                open_path(str(root))
                return f"Opened your {wanted} folder."
    matches = []
    for entry in _scan(personal_folders(), want_folders=True):
        score = match_score(name, entry.name)
        if score >= 60:
            matches.append((score, _modified(entry.path), entry.path))
    if not matches:
        return f"I couldn't find a folder called '{name}'."
    matches.sort(key=lambda m: (m[0], m[1]), reverse=True)
    open_path(matches[0][2])
    return f"Opened the {os.path.basename(matches[0][2])} folder in {_where(matches[0][2])}."


def open_latest_file(folder="downloads", kind=None):
    wanted = KNOWN_FOLDERS.get(" ".join(_words(folder or "downloads")), "Downloads")
    extensions = KIND_EXTENSIONS.get((kind or "").lower().rstrip("s")) or KIND_EXTENSIONS.get((kind or "").lower())
    roots = [r for r in personal_folders() if r.name == wanted]
    newest = None
    for entry in _scan(roots, max_depth=1):
        if entry.name.lower().endswith((".crdownload", ".part", ".tmp", ".ini")):
            continue
        if extensions and os.path.splitext(entry.name)[1].lower() not in extensions:
            continue
        modified = _modified(entry.path)
        if newest is None or modified > newest[0]:
            newest = (modified, entry.path)
    if not newest:
        return f"There are no matching files in {wanted}."
    open_path(newest[1])
    return f"Opened {os.path.basename(newest[1])}, the newest file in {wanted}."


# =================================================================================== APPS
_start_apps = None
_start_apps_lock = threading.Lock()


def _load_start_apps():
    """Every app in the Windows Start menu: {name: AppID}."""
    global _start_apps
    with _start_apps_lock:
        if _start_apps is not None:
            return _start_apps
        apps = {}
        try:
            output = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=40, creationflags=0x08000000,  # no console window
            ).stdout
            data = json.loads(output) if output.strip() else []
            if isinstance(data, dict):
                data = [data]
            apps = {item["Name"]: item["AppID"] for item in data if item.get("Name") and item.get("AppID")}
        except Exception as error:
            print(f"[desktop] Could not read the Start menu ({error}).")
        _start_apps = apps
        return apps


def preload():
    if SYSTEM == "Windows":
        threading.Thread(target=_load_start_apps, daemon=True).start()
    elif IS_MAC:
        threading.Thread(target=macos.installed_apps, daemon=True).start()


def launch_start_app(name):
    """Launch any Start-menu app (Windows) or installed app (Mac) by spoken name. Returns a message, or None."""
    if IS_MAC:
        apps = macos.installed_apps()
        matches = best_matches(name, list(apps), minimum=70, limit=1)
        if not matches:
            return None
        app_name = matches[0][1]
        return f"Launched {app_name}." if macos.open_app(apps[app_name]) else None
    if SYSTEM != "Windows":
        return None
    apps = _load_start_apps()
    matches = best_matches(name, list(apps), minimum=70, limit=1)
    if not matches:
        return None
    app_name = matches[0][1]
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{apps[app_name]}"])
    return f"Launched {app_name}."


# ================================================================================ WINDOWS
VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09, "f5": 0x74,
      "left": 0x25, "right": 0x27, "t": 0x54, "w": 0x57, "d": 0x44, "l": 0x4C}
for _n in range(10):
    VK[str(_n)] = 0x30 + _n

BROWSER_MARKERS = ("Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Brave", "Opera", "Vivaldi")
IGNORED_TITLES = {"Program Manager", "Windows Input Experience", "Microsoft Text Input Application",
                  "Settings", "NVIDIA GeForce Overlay", "J.O.E.L."}


def _require_windows():
    if SYSTEM not in ("Windows", "Darwin"):
        raise RuntimeError("Window control is only available on Windows and macOS in this version.")


def hotkey(*names):
    """Press a key combination, e.g. hotkey('ctrl', 'w'). On a Mac the names are taken literally
    (so use 'cmd' for Command shortcuts)."""
    _require_windows()
    if IS_MAC:
        macos.press(list(names))
        return
    user32 = ctypes.windll.user32
    codes = [VK[n] for n in names]
    for code in codes:
        user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.02)
    for code in reversed(codes):
        user32.keybd_event(code, 0, 2, 0)
        time.sleep(0.02)


def list_window_handles():
    """Visible top-level windows as (handle, title). On a Mac the handle is (pid, window title)
    and the title is 'Window title - App'."""
    _require_windows()
    if IS_MAC:
        return macos.list_windows()
    from ctypes import wintypes
    user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # skip owned popups
            return True
        cloaked = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:  # hidden background app windows
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if buffer.value and buffer.value not in IGNORED_TITLES:
                found.append((hwnd, buffer.value))
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return found


def _window_title(hwnd):
    if IS_MAC:
        return macos._front_window_title(hwnd[0])
    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def focus_window(hwnd):
    if IS_MAC:
        macos.focus(hwnd)
        return
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # Windows only lets the active app change focus; a tap of Alt lifts that restriction.
    user32.keybd_event(VK["alt"], 0, 0, 0)
    user32.keybd_event(VK["alt"], 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    time.sleep(0.25)


def find_window(name):
    matches = best_matches(name, list_window_handles(), key=lambda w: w[1], minimum=60, limit=1)
    return matches[0][1] if matches else None


def list_windows():
    try:
        titles = [title for _, title in list_window_handles()]
    except RuntimeError as error:
        return str(error)
    return "Open windows: " + "; ".join(titles[:20]) if titles else "No windows are open."


def switch_to_window(name):
    try:
        window = find_window(name)
    except RuntimeError as error:
        return str(error)
    if not window:
        return f"No open window matches '{name}'."
    focus_window(window[0])
    return f"Switched to {window[1]}."


def window_action(name, action):
    try:
        _require_windows()
    except RuntimeError as error:
        return str(error)
    if IS_MAC:
        return _mac_window_action(name, action)
    user32 = ctypes.windll.user32
    if action == "show_desktop":
        hotkey("win", "d")
        return "Showing the desktop."
    if name and name.lower().strip() not in ("this", "this window", "current", "current window", "it"):
        window = find_window(name)
        if not window:
            return f"No open window matches '{name}'."
        hwnd, title = window
    else:
        hwnd = user32.GetForegroundWindow()
        title = _window_title(hwnd)
        if title == "J.O.E.L.":
            return "Tell me which window you mean, for example 'minimise Chrome'."
    if action == "minimize":
        user32.ShowWindow(hwnd, 6)
    elif action == "maximize":
        user32.ShowWindow(hwnd, 3)
        focus_window(hwnd)
    elif action == "restore":
        user32.ShowWindow(hwnd, 9)
        focus_window(hwnd)
    elif action == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the app can still ask to save work
    else:
        return f"Unknown window action {action}."
    past = {"minimize": "Minimised", "maximize": "Maximised", "restore": "Restored", "close": "Closed"}[action]
    return f"{past} {title}."


def _mac_window_action(name, action):
    try:
        if action == "show_desktop":
            macos.hide_other_apps()
            return "Showing the desktop."
        if name and name.lower().strip() not in ("this", "this window", "current", "current window", "it"):
            window = find_window(name)
            if not window:
                return f"No open window matches '{name}'."
            handle, title = window
        else:
            handle, app = macos.user_window()
            if not handle:
                return "Tell me which window you mean, for example 'minimise Safari'."
            title = handle[1] or app
        if action not in ("minimize", "maximize", "restore", "close"):
            return f"Unknown window action {action}."
        macos.window_action(handle, action)
    except PermissionError as error:
        return str(error)
    except Exception as error:
        return f"macOS wouldn't let me do that ({str(error)[:120]})."
    past = {"minimize": "Minimised", "maximize": "Maximised", "restore": "Restored", "close": "Closed"}[action]
    return f"{past} {title}."


# =================================================================================== TABS
def _browser_window():
    windows = list_window_handles()
    foreground = ctypes.windll.user32.GetForegroundWindow()
    for hwnd, title in windows:  # prefer a browser that's already in front
        if hwnd == foreground and any(m in title for m in BROWSER_MARKERS):
            return hwnd, title
    for hwnd, title in windows:  # otherwise the most recently used browser window
        if any(m in title for m in BROWSER_MARKERS):
            return hwnd, title
    return None


MAC_TAB_KEYS = {
    "new": ("cmd", "t"), "close": ("cmd", "w"), "next": ("ctrl", "tab"), "previous": ("ctrl", "shift", "tab"),
    "reopen": ("cmd", "shift", "t"), "refresh": ("cmd", "r"), "back": ("cmd", "["), "forward": ("cmd", "]"),
}


def _mac_browser_tab(action, number=None, name=None):
    handle, app = macos.front_browser()
    if not handle:
        if action == "new":
            import webbrowser
            webbrowser.open("about:blank")
            return "Opened a new browser window."
        return "No browser window is open."
    macos.focus((handle[0], ""))
    if action == "find" and name:
        seen = set()
        for _ in range(40):
            title = macos._front_window_title(handle[0])
            if match_score(name, title) >= 60:
                return f"Switched to the tab: {title}."
            if title in seen:
                break
            seen.add(title)
            macos.press(["ctrl", "tab"])
            time.sleep(0.25)
        return f"I couldn't find a tab matching '{name}'."
    if action == "number":
        n = max(1, min(9, int(number or 1)))
        macos.press(["cmd", str(n)])
        return "Switched to the last tab." if n == 9 else f"Switched to tab {n}."
    if action not in MAC_TAB_KEYS:
        return f"Unknown tab action {action}."
    macos.press(list(MAC_TAB_KEYS[action]))
    words = {"new": "Opened a new tab", "close": "Closed the tab", "next": "Next tab",
             "previous": "Previous tab", "reopen": "Reopened the last closed tab",
             "refresh": "Refreshed the page", "back": "Went back", "forward": "Went forward"}
    return words[action] + f" in {app}."


def browser_tab(action, number=None, name=None):
    try:
        _require_windows()
    except RuntimeError as error:
        return str(error)
    if IS_MAC:
        try:
            return _mac_browser_tab(action, number, name)
        except PermissionError as error:
            return str(error)
        except Exception as error:
            return f"macOS wouldn't let me do that ({str(error)[:120]})."
    browser = _browser_window()
    if not browser:
        if action == "new":
            import webbrowser
            webbrowser.open("about:blank")
            return "Opened a new browser window."
        return "No browser window is open."
    hwnd, _ = browser
    focus_window(hwnd)
    if action == "find" and name:
        seen = set()
        for _ in range(40):
            title = _window_title(hwnd)
            if match_score(name, title) >= 60:
                return f"Switched to the tab: {title}."
            if title in seen:
                break  # gone all the way round
            seen.add(title)
            hotkey("ctrl", "tab")
            time.sleep(0.2)
        return f"I couldn't find a tab matching '{name}'."
    keys = {
        "new": ("ctrl", "t"), "close": ("ctrl", "w"), "next": ("ctrl", "tab"),
        "previous": ("ctrl", "shift", "tab"), "reopen": ("ctrl", "shift", "t"),
        "refresh": ("f5",), "back": ("alt", "left"), "forward": ("alt", "right"),
    }
    if action == "number":
        n = max(1, min(9, int(number or 1)))
        hotkey("ctrl", str(n))
        return "Switched to the last tab." if n == 9 else f"Switched to tab {n}."
    if action not in keys:
        return f"Unknown tab action {action}."
    hotkey(*keys[action])
    words = {"new": "Opened a new tab", "close": "Closed the tab", "next": "Next tab",
             "previous": "Previous tab", "reopen": "Reopened the last closed tab",
             "refresh": "Refreshed the page", "back": "Went back", "forward": "Went forward"}
    return words[action] + "."


def active_window_title():
    """Title of the window the user is working in (skipping JOEL's own HUD)."""
    if IS_MAC:
        try:
            handle, app = macos.user_window()
            return (f"{handle[1]} - {app}" if handle[1] else app) if handle else ""
        except Exception as _err:
            errlog.note('desktop.active_window_title', _err)
            return ""
    if SYSTEM != "Windows":
        return ""
    try:
        front = ctypes.windll.user32.GetForegroundWindow()
        title = _window_title(front)
        if title and title != "J.O.E.L.":
            return title
        for _, other in list_window_handles():  # next window down in the stack
            if other != "J.O.E.L.":
                return other
    except Exception as _err:
        errlog.note('desktop.active_window_title', _err)
    return ""


def active_window_handle():
    """(handle, title) of the window the user is working in, skipping JOEL's HUD."""
    if IS_MAC:
        try:
            handle, app = macos.user_window()
            return (handle, (f"{handle[1]} - {app}" if handle[1] else app)) if handle else (None, "")
        except Exception as _err:
            errlog.note('desktop.active_window_handle', _err)
            return None, ""
    if SYSTEM != "Windows":
        return None, ""
    front = ctypes.windll.user32.GetForegroundWindow()
    title = _window_title(front)
    if title and title != "J.O.E.L.":
        return front, title
    for hwnd, other in list_window_handles():
        if other != "J.O.E.L.":
            return hwnd, other
    return None, ""
