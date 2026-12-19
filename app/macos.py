"""
JOEL's macOS layer: everything Windows does with its own APIs, done the Mac way.

No extra packages: it uses AppleScript (osascript), and tools that ship with every Mac
(screencapture, pbcopy, pmset, networksetup, lsappinfo, sips).

Two one-off permissions are needed, both in System Settings > Privacy & Security:
  * Accessibility    - for pressing keys, typing and moving windows
  * Screen Recording - for "what's on my screen?"
Allow whichever app you start JOEL from (Terminal, iTerm, or the JOEL app).
Every function here is safe to import on other systems; it just won't be called there.
"""

import ctypes
import errlog
import ctypes.util
import os
import platform
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

IS_MAC = platform.system() == "Darwin"
HUD_TITLE = "J.O.E.L."
BROWSERS = ("Safari", "Google Chrome", "Firefox", "Microsoft Edge", "Brave Browser", "Arc", "Opera",
            "Vivaldi", "Chromium", "Orion", "Zen Browser", "Firefox Developer Edition", "Safari Technology Preview")

ACCESSIBILITY_HELP = ("macOS needs permission first: open System Settings, Privacy and Security, Accessibility, "
                      "and switch on the app you started me from (Terminal or JOEL). Then try again.")
SCREEN_HELP = ("macOS needs permission first: open System Settings, Privacy and Security, Screen Recording, "
               "switch on the app you started me from (Terminal or JOEL), then restart me.")


def script_name(name):
    """Where a helper script is on this computer: 'set_api_key' -> scripts\\set_api_key.bat / scripts/....command.
    (Linux has no helper scripts: use the .command file with bash, or the Python file behind it.)"""
    system = platform.system()
    return f"scripts\\{name}.bat" if system == "Windows" else f"scripts/{name}.command"


def fix_certificates():
    """Python from python.org on a Mac ships without root certificates, so every HTTPS call fails
    with CERTIFICATE_VERIFY_FAILED. Point it at certifi's bundle (harmless everywhere else)."""
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except Exception as _err:
        errlog.note('macos.fix_certificates', _err)


# =============================================================================== APPLESCRIPT
def quote(text):
    """A string literal AppleScript will accept."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def osa(script, timeout=15):
    """Run AppleScript and return its output. Raises PermissionError when macOS blocks it."""
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        error = result.stderr.strip()
        lowered = error.lower()
        if "not allowed" in lowered or "assistive" in lowered or "(-1719)" in error or "(-25211)" in error \
                or "1002" in error or "-1743" in error:
            raise PermissionError(ACCESSIBILITY_HELP)
        raise RuntimeError(error or "AppleScript failed")
    return result.stdout.rstrip("\n")


def _system_events(body, timeout=15):
    return osa(f'tell application "System Events"\n{body}\nend tell', timeout=timeout)


# ================================================================================ KEYBOARD
MODIFIERS = {
    "cmd": "command down", "command": "command down", "win": "command down", "windows": "command down",
    "super": "command down", "meta": "command down",
    "ctrl": "control down", "control": "control down",
    "alt": "option down", "option": "option down", "opt": "option down",
    "shift": "shift down", "fn": "function down",
}
KEY_CODES = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 51, "del": 117,
    "forwarddelete": 117, "esc": 53, "escape": 53, "home": 115, "end": 119, "pageup": 116, "page up": 116,
    "pagedown": 121, "page down": 121, "left": 123, "right": 124, "down": 125, "up": 126, "capslock": 57,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101,
    "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113,
    "brightnessup": 144, "brightnessdown": 145,
}
CHARACTERS = {"plus": "=", "equals": "=", "minus": "-", "comma": ",", "period": ".", "dot": ".",
              "slash": "/", "backslash": "\\", "semicolon": ";", "quote": "'", "backtick": "`",
              "leftbracket": "[", "rightbracket": "]"}


def key_action(names):
    """['cmd', 'shift', 't'] -> the AppleScript line that presses it."""
    mods, key = [], None
    for name in names:
        name = name.strip().lower()
        if name in MODIFIERS:
            if MODIFIERS[name] not in mods:
                mods.append(MODIFIERS[name])
        elif key is None:
            key = name
        else:
            raise ValueError(f"I can only press one main key at a time, not '{key}' and '{name}'.")
    if key is None:
        raise ValueError("Which key should go with " + "+".join(names) + "?")
    using = f" using {{{', '.join(mods)}}}" if mods else ""
    if key in KEY_CODES:
        return f"key code {KEY_CODES[key]}{using}"
    key = CHARACTERS.get(key, key)
    if len(key) == 1:
        return f"keystroke {quote(key)}{using}"
    raise ValueError(f"I don't know the key '{key}'.")


def press(names, times=1, gap=0.05):
    """Press a key combination, e.g. press(['cmd', 't']) or press(['right'], 3)."""
    action = key_action(names)
    lines = []
    for i in range(max(1, min(50, int(times)))):
        lines.append(action)
        if i < times - 1:
            lines.append(f"delay {gap}")
    _system_events("\n".join(lines))


def type_text(text):
    """Type text into the front app. Pasting is used (and the clipboard put back), so every
    character - accents, emoji, other alphabets - comes out exactly right."""
    previous = clipboard_get()
    try:
        clipboard_set(text)
        time.sleep(0.05)
        press(["cmd", "v"])
        time.sleep(0.35)  # let the app read the clipboard before it's restored
    finally:
        try:
            clipboard_set(previous)
        except Exception as _err:
            errlog.note('macos.type_text', _err)


# =============================================================================== CLIPBOARD
def clipboard_get():
    return subprocess.run(["pbpaste"], capture_output=True, text=True, env=_utf8_env()).stdout


def clipboard_set(text):
    subprocess.run(["pbcopy"], input=text or "", text=True, env=_utf8_env())


def _utf8_env():
    env = dict(os.environ)
    env.setdefault("LANG", "en_US.UTF-8")
    env["LC_CTYPE"] = "UTF-8"  # without this, pbcopy/pbpaste mangle non-English text
    return env


def selected_text():
    """Copy the highlighted text in the user's app (cmd+c), then put their clipboard back."""
    previous = clipboard_get()
    marker = f"__joel_{time.time_ns()}__"
    selected = ""
    try:
        clipboard_set(marker)
        focus_user_app()
        time.sleep(0.15)
        press(["cmd", "c"])
        for _ in range(10):
            time.sleep(0.1)
            selected = clipboard_get()
            if selected != marker:
                break
    finally:
        clipboard_set(previous)
    return "" if selected == marker else selected


# ================================================================================= WINDOWS
def _apps_front_to_back():
    """[(pid, name)] of visible apps, frontmost first (lsappinfo keeps the real stacking order)."""
    try:
        listing = subprocess.run(["lsappinfo", "visibleProcessList"], capture_output=True, text=True,
                                 timeout=5).stdout
        apps = []
        for asn in re.findall(r"ASN:0x[0-9a-fA-F]+-0x[0-9a-fA-F]+", listing):
            info = subprocess.run(["lsappinfo", "info", asn], capture_output=True, text=True, timeout=5).stdout
            pid = re.search(r'"?pid"?\s*=\s*(\d+)', info)
            name = re.search(r'^\s*"([^"]+)"\s+ASN:', info, re.M) or \
                re.search(r'"(?:LSDisplayName|name|CFBundleName)"\s*=\s*"([^"]*)"', info)
            if pid and name:
                apps.append((int(pid.group(1)), name.group(1)))
        if apps:
            return apps
    except Exception as _err:
        errlog.note('macos._apps_front_to_back', _err)
    # Fallback: System Events (frontmost first, the rest in no particular order).
    out = _system_events(
        'set out to ""\n'
        'repeat with p in (every application process whose background only is false and visible is true)\n'
        '  set out to out & (unix id of p) & tab & (name of p) & tab & (frontmost of p) & linefeed\n'
        'end repeat\nreturn out')
    rows = [line.split("\t") for line in out.splitlines() if line.count("\t") == 2]
    rows.sort(key=lambda r: r[2] != "true")
    return [(int(r[0]), r[1]) for r in rows if r[0].isdigit()]


def _front_window_title(pid):
    try:
        return _system_events(f"tell (first application process whose unix id is {int(pid)})\n"
                              "if (count of windows) is 0 then return \"\"\n"
                              "return name of front window\nend tell", timeout=6) or ""
    except Exception as _err:
        errlog.note('macos._front_window_title', _err)
        return ""


def list_windows():
    """Every titled window as ((pid, title), 'title - App'), the front app's windows first."""
    order = {pid: i for i, (pid, _) in enumerate(_apps_front_to_back())}
    out = _system_events(
        'set out to ""\n'
        'repeat with p in (every application process whose background only is false)\n'
        '  try\n'
        '    set theId to unix id of p\n    set theApp to name of p\n'
        '    repeat with w in (every window of p)\n'
        '      try\n'
        '        set out to out & theId & tab & theApp & tab & (name of w) & linefeed\n'
        '      end try\n'
        '    end repeat\n'
        '  end try\n'
        'end repeat\nreturn out', timeout=20)
    found = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        pid, app, title = int(parts[0]), parts[1], parts[2].strip()
        if title == HUD_TITLE or title.startswith(HUD_TITLE) or app in ("Dock", "Window Server", "Control Center"):
            continue
        label = f"{title} - {app}" if title and title != app else app
        found.append(((pid, title), label))
    found.sort(key=lambda w: order.get(w[0][0], 999))
    return found


def _window_ref(handle):
    pid, title = handle
    process = f"(first application process whose unix id is {int(pid)})"
    window = f"((first window whose name is {quote(title)}) of {process})" if title else f"(front window of {process})"
    return process, window


def focus(handle):
    process, window = _window_ref(handle)
    _system_events(f"set frontmost of {process} to true\n"
                   f"try\nif value of attribute \"AXMinimized\" of {window} then "
                   f"set value of attribute \"AXMinimized\" of {window} to false\nend try\n"
                   f"try\nperform action \"AXRaise\" of {window}\nend try")
    time.sleep(0.25)


def screen_bounds():
    """(left, top, right, bottom) of the main screen's usable area, in points."""
    try:
        left, top, right, bottom = [int(float(v)) for v in
                                    osa('tell application "Finder" to get bounds of window of desktop').split(",")]
        return left, top + 25, right, bottom  # leave room for the menu bar
    except Exception as _err:
        errlog.note('macos.screen_bounds', _err)
        return 0, 25, 1440, 900


def window_action(handle, action):
    process, window = _window_ref(handle)
    if action == "minimize":
        _system_events(f'set value of attribute "AXMinimized" of {window} to true')
    elif action == "restore":
        focus(handle)
    elif action == "maximize":
        left, top, right, bottom = screen_bounds()
        _system_events(f"set frontmost of {process} to true\n"
                       f"try\nset value of attribute \"AXMinimized\" of {window} to false\nend try\n"
                       f"set position of {window} to {{{left}, {top}}}\n"
                       f"set size of {window} to {{{right - left}, {bottom - top}}}")
    elif action == "close":
        # Same as clicking the red button: the app can still ask to save work.
        _system_events(f"set frontmost of {process} to true\n"
                       f"click ((first button whose subrole is \"AXCloseButton\") of {window})")
    else:
        raise ValueError(action)


def hide_other_apps():
    """'Show the desktop': hide every app except JOEL's own window."""
    _system_events(
        'repeat with p in (every application process whose visible is true and background only is false)\n'
        '  set keep to false\n'
        '  try\n'
        f'    if name of front window of p starts with {quote(HUD_TITLE)} then set keep to true\n'
        '  end try\n'
        '  if not keep then set visible of p to false\n'
        'end repeat')


def user_window():
    """((pid, title), app_name) of the window the user is working in - skipping JOEL's HUD."""
    for pid, name in _apps_front_to_back():
        if name in ("Dock", "Window Server", "Notification Center", "Control Center", "loginwindow"):
            continue
        title = _front_window_title(pid)
        if title.startswith(HUD_TITLE):
            continue
        return (pid, title), name
    return None, ""


def focus_user_app():
    """If the HUD is in front (a command was typed there), hand focus back to the user's app."""
    try:
        apps = _apps_front_to_back()
        if apps and _front_window_title(apps[0][0]).startswith(HUD_TITLE):
            handle, _ = user_window()
            if handle:
                focus(handle)
    except Exception as _err:
        errlog.note('macos.focus_user_app', _err)


def front_browser():
    """((pid, title), app) of the browser the user last used, skipping JOEL's own Chrome window."""
    for pid, name in _apps_front_to_back():
        if name in BROWSERS:
            title = _front_window_title(pid)
            if not title.startswith(HUD_TITLE):
                return (pid, title), name
    return None, ""


def window_rect(handle):
    """(x, y, width, height) of a window in points, or None."""
    _process, window = _window_ref(handle)
    try:
        out = _system_events(f"set p to position of {window}\nset s to size of {window}\n"
                             "return ((item 1 of p) as text) & \",\" & ((item 2 of p) as text) & \",\" & "
                             "((item 1 of s) as text) & \",\" & ((item 2 of s) as text)", timeout=6)
        x, y, w, h = [int(float(v)) for v in out.split(",")]
        return (x, y, w, h) if w > 200 and h > 150 else None
    except Exception as _err:
        errlog.note('macos.window_rect', _err)
        return None


# ==================================================================================== APPS
APP_FOLDERS = [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
               Path("/System/Applications/Utilities"), Path.home() / "Applications",
               Path("/System/Library/CoreServices/Applications")]
_apps_cache = None
_apps_lock = threading.Lock()


def installed_apps():
    """{name: path} of every app in the usual places (and one folder deep, e.g. Adobe suites)."""
    global _apps_cache
    with _apps_lock:
        if _apps_cache is not None:
            return _apps_cache
        apps = {}
        for folder in APP_FOLDERS:
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.suffix == ".app":
                    apps.setdefault(entry.stem, str(entry))
                elif entry.is_dir() and not entry.name.startswith("."):
                    try:
                        for inner in entry.iterdir():
                            if inner.suffix == ".app":
                                apps.setdefault(inner.stem, str(inner))
                    except OSError:
                        pass
        _apps_cache = apps
        return apps


def open_app(path_or_name):
    result = subprocess.run(["open", "-a", path_or_name], capture_output=True, text=True)
    return result.returncode == 0


def app_running(name):
    try:
        return osa(f'application {quote(name)} is running', timeout=5) == "true"
    except Exception as _err:
        errlog.note('macos.app_running', _err)
        return False


# =================================================================================== MEDIA
def media(action):
    """Play/pause/next/previous in Spotify or Music - whichever is running (Spotify first)."""
    verbs = {"play_pause": "playpause", "next": "next track", "previous": "previous track", "stop": "pause"}
    for app in ("Spotify", "Music"):
        if app_running(app):
            osa(f"tell application {quote(app)} to {verbs[action]}")
            return app
    if action == "play_pause":
        osa('tell application "Music" to play')
        return "Music"
    return None


# ================================================================================ SCREENSHOT
def screen_recording_allowed(ask=True):
    """macOS 10.15+: has the user allowed Screen Recording? (Without it, screenshots show only the
    wallpaper.) With ask=True the first refusal pops up macOS's own permission prompt."""
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        if cg.CGPreflightScreenCaptureAccess():
            return True
        if ask:
            cg.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
            cg.CGRequestScreenCaptureAccess()
        return False
    except Exception as _err:
        errlog.note('macos.screen_recording_allowed', _err)
        return True  # older macOS or the check isn't available: just try


def capture_png(rect=None, max_width=1280):
    """PNG bytes of the screen (or a window's rectangle), shrunk for the vision model."""
    if not screen_recording_allowed():
        raise PermissionError(SCREEN_HELP)
    folder = Path(tempfile.mkdtemp(prefix="joel_shot_"))
    path = folder / "shot.png"
    try:
        command = ["screencapture", "-x", "-t", "png"]
        if rect:
            x, y, w, h = rect
            command += ["-R", f"{x},{y},{w},{h}"]
        else:
            command += ["-m"]  # main display only
        subprocess.run(command + [str(path)], capture_output=True, timeout=20)
        if not path.exists() or path.stat().st_size == 0:
            raise PermissionError(SCREEN_HELP)
        for width in (max_width, 1024, 800):  # keep under the vision model's size limit
            out = folder / f"small_{width}.png"
            subprocess.run(["sips", "--resampleWidth", str(width), str(path), "--out", str(out)],
                           capture_output=True, timeout=20)
            data = (out if out.exists() else path).read_bytes()
            if len(data) < 2_800_000:
                return data
        return data
    finally:
        for f in folder.glob("*"):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass


def screenshot_folder():
    """Where macOS saves screenshots (Desktop unless the user changed it)."""
    try:
        location = subprocess.run(["defaults", "read", "com.apple.screencapture", "location"],
                                  capture_output=True, text=True, timeout=5).stdout.strip()
        if location and Path(os.path.expanduser(location)).is_dir():
            return Path(os.path.expanduser(location))
    except Exception as _err:
        errlog.note('macos.screenshot_folder', _err)
    return Path.home() / "Desktop"


# ============================================================================= SYSTEM STATS
_libc = None


def _lib():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib")
        _libc.mach_host_self.restype = ctypes.c_uint
    return _libc


def sysctl_bytes(name, size=8):
    buffer = ctypes.create_string_buffer(size)
    length = ctypes.c_size_t(size)
    if _lib().sysctlbyname(name.encode(), buffer, ctypes.byref(length), None, ctypes.c_size_t(0)) != 0:
        raise OSError(f"sysctl {name} failed")
    return buffer.raw[:length.value]


def sysctl_int(name):
    return int.from_bytes(sysctl_bytes(name, 8), "little")


def cpu_ticks():
    """(busy, total) processor ticks since boot (HOST_CPU_LOAD_INFO)."""
    info = (ctypes.c_uint * 4)()
    count = ctypes.c_uint(4)
    lib = _lib()
    if lib.host_statistics(lib.mach_host_self(), 3, info, ctypes.byref(count)) != 0:
        raise OSError("host_statistics failed")
    user, system, idle, nice = info
    return user + system + nice, user + system + idle + nice


def memory_percent():
    """Memory in use, the way Activity Monitor counts it (app + wired + compressed)."""
    try:
        raw = (ctypes.c_uint * 38)()
        count = ctypes.c_uint(38)
        lib = _lib()
        if lib.host_statistics64(lib.mach_host_self(), 4, raw, ctypes.byref(count)) != 0:
            raise OSError("host_statistics64 failed")
        data = bytes(raw)
        u32 = lambda offset: int.from_bytes(data[offset:offset + 4], "little")  # noqa: E731
        wired, purgeable, compressed, internal = u32(12), u32(88), u32(128), u32(140)
        page = sysctl_int("hw.pagesize") or 4096
        total = sysctl_int("hw.memsize")
        used = (max(0, internal - purgeable) + wired + compressed) * page
        return max(0.0, min(100.0, 100.0 * used / total))
    except Exception as _err:
        errlog.note('macos.memory_percent', _err)
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
        page = int((re.search(r"page size of (\d+)", out) or [0, 4096])[1])
        pages = {k.strip(): int(v.strip(" .")) for k, v in re.findall(r"^([^:]+):\s+([\d.]+)$", out, re.M)}
        used = pages.get("Pages active", 0) + pages.get("Pages wired down", 0) \
            + pages.get("Pages occupied by compressor", 0)
        total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
        return 100.0 * used * page / total


def battery():
    """(percent or None, charging) from pmset. None = a desktop Mac with no battery."""
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
    match = re.search(r"(\d+)%;\s*([^;]+);", out)
    if not match:
        return None, False
    state = match.group(2).strip().lower()
    on_ac = "ac power" in out.lower()
    return float(match.group(1)), on_ac and state in ("charging", "charged", "finishing charge", "ac attached")


def uptime_seconds():
    boot = int.from_bytes(sysctl_bytes("kern.boottime", 16)[:8], "little")
    return max(0, int(time.time() - boot))


# ================================================================================ DISPLAY
def set_brightness(level=None, change=None):
    """Built-in display brightness. Uses the 'brightness' tool if installed (brew install brightness),
    otherwise presses the brightness keys (each press is 1/16th)."""
    tool = shutil_which("brightness")
    if tool and level is not None:
        subprocess.run([tool, f"{max(0, min(100, int(level))) / 100:.2f}"], capture_output=True)
        return f"Brightness set to {int(level)} percent."
    if level is not None:
        steps = round(max(0, min(100, int(level))) / 6.25)
        press(["brightnessdown"], 16, gap=0.02)
        if steps:
            press(["brightnessup"], steps, gap=0.02)
        return f"Brightness set to about {int(level)} percent."
    steps = max(1, round(abs(int(change or 10)) / 6.25))
    press(["brightnessup" if int(change or 10) > 0 else "brightnessdown"], steps, gap=0.02)
    return f"Brightness turned {'up' if int(change or 10) > 0 else 'down'}."


def shutil_which(name):
    import shutil
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        candidate = Path(extra) / name
        if candidate.exists():
            return str(candidate)
    return shutil.which(name)


# ============================================================================ WI-FI / BLUETOOTH
def wifi_device():
    out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True).stdout
    match = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s*\nDevice: (\S+)", out)
    return match.group(1) if match else None


def set_wifi(on):
    device = wifi_device()
    if not device:
        return "This Mac doesn't seem to have Wi-Fi."
    result = subprocess.run(["networksetup", "-setairportpower", device, "on" if on else "off"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return f"macOS didn't let me change Wi-Fi ({result.stderr.strip()[:120]})."
    extra = " Heads up: I need the internet for most things, so I'll be limited until it's back on." if not on else ""
    return f"Wi-Fi turned {'on' if on else 'off'}.{extra}"


def set_bluetooth(on):
    tool = shutil_which("blueutil")
    if tool:
        subprocess.run([tool, "--power", "1" if on else "0"], capture_output=True)
        return f"Bluetooth turned {'on' if on else 'off'}."
    open_settings("bluetooth")
    return ("Opened Bluetooth settings - flip the switch there. (To let me do it myself, "
            "run 'brew install blueutil' in Terminal once.)")


SETTINGS_PANES = {
    "bluetooth": "x-apple.systempreferences:com.apple.BluetoothSettings",
    "focus": "x-apple.systempreferences:com.apple.Focus-Settings.extension",
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "microphone": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
}


def open_settings(pane):
    subprocess.Popen(["open", SETTINGS_PANES.get(pane, pane)])


# =================================================================================== POWER
_pending_power = {"timer": None, "action": None}


def lock_screen():
    try:
        press(["ctrl", "cmd", "q"])
    except Exception as _err:
        errlog.note('macos.lock_screen', _err)
        subprocess.run(["pmset", "displaysleepnow"])


def power(action, delay=60):
    """Shut down / restart after a minute (so 'cancel' still works), log out straight away."""
    timer = _pending_power["timer"]
    if action == "cancel":
        if timer and timer.is_alive():
            timer.cancel()
            _pending_power.update(timer=None, action=None)
            return True
        return False
    verb = {"shutdown": "shut down", "restart": "restart", "logoff": "log out"}[action]

    def go():
        try:
            osa(f'tell application "System Events" to {verb}', timeout=30)
        except Exception as error:
            print(f"[power] {error}")

    if timer and timer.is_alive():
        timer.cancel()
    if action == "logoff":
        threading.Timer(2, go).start()
        return True
    new = threading.Timer(delay, go)
    new.daemon = True
    new.start()
    _pending_power.update(timer=new, action=action)
    return True


# =============================================================================== SINGLE COPY
_lock_handle = None


def already_running(lock_path):
    """True if another JOEL holds the lock file (the lock is released automatically when he exits)."""
    global _lock_handle
    import fcntl
    Path(lock_path).parent.mkdir(parents=True, exist_ok=True)
    _lock_handle = open(lock_path, "w")
    try:
        fcntl.flock(_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _lock_handle.write(str(os.getpid()))
        _lock_handle.flush()
        return False
    except OSError:
        return True


def notify(title, text):
    """A macOS notification banner."""
    try:
        osa(f"display notification {quote(text)} with title {quote(title)}", timeout=5)
    except Exception as _err:
        errlog.note('macos.notify', _err)


def dialog(title, text):
    try:
        osa(f"display dialog {quote(text)} with title {quote(title)} buttons {{\"OK\"}} default button 1",
            timeout=600)
    except Exception as _err:
        errlog.note('macos.dialog', _err)
