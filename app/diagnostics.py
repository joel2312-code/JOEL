"""
The HUD's Diagnostics panel: every check JOEL can run on himself, each with how to fix it.

checks(joel) returns a list of {"name", "ok": True/False/None (None = not applicable or unknown),
"detail", "fix", "action"}. "action" names a button the HUD can show (e.g. open the right
macOS permission page).
"""

import ctypes
import errlog
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
SYSTEM = platform.system()


def _item(name, ok, detail, fix="", action=None):
    return {"name": name, "ok": ok, "detail": detail, "fix": fix if not ok else "", "action": action if not ok else None}


# ======================================================================== macOS permissions
def mac_accessibility():
    try:
        lib = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception as _err:
        errlog.note('diagnostics.mac_accessibility', _err)
        return None


def mac_screen_recording():
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception as _err:
        errlog.note('diagnostics.mac_screen_recording', _err)
        return None


def mac_microphone():
    """AVCaptureDevice authorizationStatusForMediaType:'soun' -> 3 = allowed, 0 = not asked yet."""
    try:
        ctypes.CDLL("/System/Library/Frameworks/AVFoundation.framework/AVFoundation")
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.sel_registerName.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        send = objc.objc_msgSend
        send.restype = ctypes.c_long
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        audio = cf.CFStringCreateWithCString(None, b"soun", 0x08000100)
        status = send(objc.objc_getClass(b"AVCaptureDevice"), objc.sel_registerName(b"authorizationStatusForMediaType:"),
                      audio)
        return {3: True, 0: None}.get(status, False)
    except Exception as _err:
        errlog.note('diagnostics.mac_microphone', _err)
        return None


def allow(action):
    """Buttons in the Diagnostics panel."""
    if action == "mac_accessibility":
        try:
            lib = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            key = ctypes.c_void_p.in_dll(lib, "kAXTrustedCheckOptionPrompt")
            true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
            cf.CFDictionaryCreate.restype = ctypes.c_void_p
            cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                              ctypes.POINTER(ctypes.c_void_p), ctypes.c_long, ctypes.c_void_p,
                                              ctypes.c_void_p]
            keys, values = (ctypes.c_void_p * 1)(key.value), (ctypes.c_void_p * 1)(true.value)
            options = cf.CFDictionaryCreate(None, keys, values, 1, None, None)
            lib.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
            lib.AXIsProcessTrustedWithOptions(options)  # shows macOS's own "allow" prompt
        except Exception as _err:
            errlog.note('diagnostics.allow', _err)
        import macos
        macos.open_settings("accessibility")
    elif action == "mac_screen":
        import macos
        macos.screen_recording_allowed(ask=True)
        macos.open_settings("screen")
    elif action == "mac_microphone":
        import macos
        macos.open_settings("microphone")
    elif action == "win_microphone":
        os.startfile("ms-settings:privacy-microphone")  # noqa: E1101
    elif action == "api_key":
        return "setup"
    elif action == "backup":
        import maintenance
        maintenance.daily_backup(force=True)
    return None


def windows_microphone():
    try:
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value, _ = winreg.QueryValueEx(key, "Value")
        return value != "Deny"
    except Exception as _err:
        errlog.note('diagnostics.windows_microphone', _err)
        return None


# ==================================================================================== CHECKS
def checks(joel=None, test_model=True, key_pool=None):
    import config
    import features
    import maintenance
    results = []
    brain = getattr(joel, "brain", None)

    try:
        pool = [slot for slot in key_pool() if slot["key"] != "none"] if key_pool else []
    except Exception as _err:
        errlog.note('diagnostics.checks', _err)
        pool = []
    results.append(_item("API key", bool(pool), f"{len(pool)} key(s) saved" if pool else "No API key saved",
                         "Run the setup guide and paste a key.", "api_key"))

    start = time.time()
    online = features.internet_ok()
    results.append(_item("Internet", online, f"Connected ({int((time.time() - start) * 1000)} ms)" if online
                         else "No connection", "Check Wi-Fi or your network cable."))

    if brain is not None and test_model and hasattr(brain, "test_provider"):
        result = brain.test_provider(getattr(brain, "provider", None))
        results.append(_item("AI model", result.get("ok"), f"{result.get('model', '?')} answered in "
                             f"{result.get('seconds', 0):.1f}s" if result.get("ok") else result.get("error", "No answer"),
                             "Pick another model in Systems > Brain, or check the key."))
    elif brain is not None:
        results.append(_item("AI model", True, str(getattr(brain, "model", "?"))))
    else:
        results.append(_item("AI model", False, "Not started", "Look in joel.log for the start-up error."))

    ears = getattr(joel, "ears", None)
    heard = time.time() - getattr(joel, "last_sound", 0) < 120 if joel else False
    results.append(_item("Microphone", ears is not None, ("Working" + (", hearing sound" if heard else ""))
                         if ears is not None else "Not available",
                         "Plug in or allow a microphone, then restart JOEL.",
                         "mac_microphone" if SYSTEM == "Darwin" else "win_microphone" if SYSTEM == "Windows" else None))
    if getattr(joel, "mic_off", False):
        results[-1]["detail"] += " (switched off in the Menu)"

    if SYSTEM == "Darwin":
        for name, value, fix, action in (
                ("Microphone permission", mac_microphone(), "Allow JOEL under Privacy & Security > Microphone.",
                 "mac_microphone"),
                ("Accessibility permission", mac_accessibility(),
                 "Needed to press keys, type, and control windows and apps.", "mac_accessibility"),
                ("Screen Recording permission", mac_screen_recording(),
                 "Needed for 'what's on my screen?'. Restart JOEL after allowing it.", "mac_screen")):
            results.append(_item(name, value, {True: "Allowed", False: "Not allowed", None: "Not asked yet"}[value],
                                 fix, action))
    elif SYSTEM == "Windows":
        allowed = windows_microphone()
        results.append(_item("Microphone privacy", allowed, {True: "Allowed", False: "Blocked by Windows",
                                                             None: "Unknown"}[allowed],
                             "Settings > Privacy & security > Microphone: let desktop apps use it.", "win_microphone"))

    vault = str(getattr(config, "OBSIDIAN_VAULT", "") or "")
    if vault:
        exists = Path(os.path.expanduser(vault)).is_dir()
        results.append(_item("Obsidian vault", exists, vault if exists else f"Not found: {vault}",
                             "Fix the folder in Settings."))

    try:
        free = shutil.disk_usage(str(BASE)).free / 1e9
        results.append(_item("Disk space", free > 2, f"{free:.0f} GB free", "Free up some space."))
    except OSError:
        pass

    last = maintenance.last_backup()
    results.append(_item("Backup", bool(last.get("last")), f"Last daily backup: {last.get('last', 'never')}",
                         "Back up now (and keep JOEL running through the supervisor).", "backup"))

    used = features.tokens_today()
    budget = int(getattr(config, "DAILY_TOKEN_BUDGET", 0) or 0)
    results.append(_item("Tokens today", not budget or used < budget,
                         f"{used:,} used" + (f" of {budget:,}" if budget else ""),
                         "Raise the daily limit in Settings, or wait until tomorrow."))
    return results


def os_version():
    if SYSTEM == "Darwin":
        return "macOS " + subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip()
    return f"{SYSTEM} {platform.release()}"
