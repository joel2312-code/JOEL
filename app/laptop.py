"""
Looking after the laptop: check-up, screen time, battery guard, keep awake, power timer, break reminder and workspaces.

None of it uses the AI or the internet. Laptop.tick() runs every few seconds and returns anything JOEL should say.
"""

import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import errlog
import lifestyle

SYSTEM = platform.system()
WINDOWS, MAC = SYSTEM == "Windows", SYSTEM == "Darwin"
NAMES = {"msedge": "Edge", "chrome": "Chrome", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "olk": "Outlook", "outlook": "Outlook",
         "explorer": "File Explorer", "code": "VS Code", "ms-teams": "Teams", "teams": "Teams", "notepad": "Notepad", "acrobat": "Acrobat",
         "firefox": "Firefox", "whatsapp": "WhatsApp", "spotify": "Spotify", "applicationframehost": "Windows apps", "windowsterminal": "Terminal"}
IDLE = 120          # seconds without the mouse or keyboard before it stops counting as using the laptop


# ================================================================================ asking the computer
def battery():
    """(percent, plugged in), or (None, False) on a computer without one."""
    try:
        if WINDOWS:
            class Status(ctypes.Structure):
                _fields_ = [("line", ctypes.c_byte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_byte),
                            ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
            s = Status()
            ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
            return (None, False) if s.flag == 128 or s.percent > 100 else (int(s.percent), s.line == 1)
        if MAC:
            import macos
            percent, plugged = macos.battery()[:2]
            return (None if percent is None else int(percent), bool(plugged))
    except Exception as error:
        errlog.note("laptop.battery", error)
    return None, False


def idle_seconds():
    try:
        if WINDOWS:
            class Last(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint), ("when", ctypes.c_uint)]
            last = Last(ctypes.sizeof(Last))
            ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
            return ((ctypes.windll.kernel32.GetTickCount() - last.when) & 0xFFFFFFFF) / 1000
        if MAC:
            quartz = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            quartz.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
            return quartz.CGEventSourceSecondsSinceLastEventType(0, ctypes.c_uint32(0xFFFFFFFF))
    except Exception as error:
        errlog.note("laptop.idle_seconds", error)
    return 0


def front_app():
    """The name of the app in front ("Word"), or ""."""
    try:
        if MAC:
            import macos
            return str(macos.user_window()[1] or "")
        if not WINDOWS:
            return ""
        user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
        user.GetForegroundWindow.restype = kernel.OpenProcess.restype = ctypes.c_void_p
        window, title, pid = user.GetForegroundWindow(), ctypes.create_unicode_buffer(200), ctypes.c_ulong()
        if not window:
            return ""
        user.GetWindowTextW(ctypes.c_void_p(window), title, 200)
        if title.value.startswith("J.O.E.L."):
            return "JOEL"
        user.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
        handle = kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        path, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        ok = kernel.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, path, ctypes.byref(size))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return nice(Path(path.value).stem) if ok else ""
    except Exception as error:
        errlog.note("laptop.front_app", error)
        return ""


def nice(name):
    name = str(name or "").strip()
    return NAMES.get(name.lower()) or (name[:1].upper() + name[1:])


def stay_awake():
    """Tell Windows someone is still here. Call again every minute while it should stay awake."""
    if WINDOWS:
        ctypes.windll.kernel32.SetThreadExecutionState(0x1 | 0x2)
    elif MAC:
        subprocess.Popen(["caffeinate", "-d", "-i", "-t", "90"])


# ================================================================================ check-up
LOOK = r"""
$ErrorActionPreference='SilentlyContinue'
$apps = Get-Process | Group-Object ProcessName | ForEach-Object { [pscustomobject]@{ name=$_.Name; mb=[math]::Round((($_.Group | Measure-Object PrivateMemorySize64 -Sum).Sum)/1MB) } } | Sort-Object mb -Descending | Select-Object -First 8
$os = Get-CimInstance Win32_OperatingSystem
$start = @(Get-CimInstance Win32_StartupCommand | Select-Object -ExpandProperty Name -Unique)
$full = (Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity | Measure-Object FullChargedCapacity -Sum).Sum
$new = (Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData | Measure-Object DesignedCapacity -Sum).Sum
[pscustomobject]@{ apps=@($apps); start=$start; up=[math]::Round(((Get-Date)-$os.LastBootUpTime).TotalHours,1); memory=[math]::Round($os.TotalVisibleMemorySize/1MB,1); free=[math]::Round($os.FreePhysicalMemory/1MB,1); full=$full; new=$new } | ConvertTo-Json -Depth 4 -Compress
"""
SETTINGS = {"startup": "ms-settings:startupapps", "storage": "ms-settings:storagesense", "battery": "ms-settings:batterysaver"}


def _look():
    try:
        if WINDOWS:
            import extras
            return json.loads(extras._powershell(LOOK, timeout=45).stdout or "{}")
        out = subprocess.run(["ps", "-axo", "rss=,comm="], capture_output=True, text=True, timeout=10).stdout
        apps = {}
        for line in out.splitlines():
            kb, _, name = line.strip().partition(" ")
            if kb.isdigit():
                name = Path(name.strip()).name
                apps[name] = apps.get(name, 0) + int(kb) / 1024
        return {"apps": [{"name": n, "mb": round(m)} for n, m in sorted(apps.items(), key=lambda a: -a[1])[:8]]}
    except Exception as error:
        errlog.note("laptop._look", error)
        return {}


def _temp_size(limit=40_000, seconds=6):
    total, seen, until = 0, 0, time.time() + seconds
    for here, _, names in os.walk(tempfile.gettempdir()):
        for name in names:
            seen += 1
            if seen > limit or time.time() > until:
                return total
            try:
                total += os.lstat(os.path.join(here, name)).st_size
            except OSError:
                pass
    return total


def checkup():
    """What's taking up this laptop, each with whether it needs a look."""
    found, rows = _look(), []
    disk = shutil.disk_usage(Path.home())
    free = disk.free / disk.total
    rows.append({"name": "Free space", "value": f"{disk.free / 1e9:,.0f} of {disk.total / 1e9:,.0f} GB", "bad": free < 0.12 or disk.free < 15e9,
                 "line": "Windows slows down when the disk is nearly full." if free < 0.12 or disk.free < 15e9 else "Plenty of room.", "open": "storage"})
    if found.get("memory"):
        used = 1 - float(found.get("free") or 0) / float(found["memory"])
        rows.append({"name": "Memory", "value": f"{used:.0%} of {float(found['memory']):,.0f} GB in use", "bad": used > 0.85,
                     "line": "Close an app from the list below to free some." if used > 0.85 else "Fine.", "open": ""})
    if found.get("up"):
        days = float(found["up"]) / 24
        rows.append({"name": "Last restart", "value": "today" if days < 1 else f"{days:,.0f} day{'s' if days >= 1.5 else ''} ago", "bad": days > 7,
                     "line": "A restart clears things that build up." if days > 7 else "Fine.", "open": ""})
    start = [str(s) for s in found.get("start") or []] if isinstance(found.get("start"), list) else []
    if start:
        rows.append({"name": "Start with Windows", "value": f"{len(start)} apps", "bad": len(start) > 8,
                     "line": ", ".join(start[:8]) + ("…" if len(start) > 8 else ""), "open": "startup"})
    percent, plugged = battery()
    if found.get("full") and found.get("new"):
        health = min(1, float(found["full"]) / float(found["new"]))
        rows.append({"name": "Battery health", "value": f"{health:.0%} of when it was new", "bad": health < 0.7,
                     "line": "It runs down much faster than it used to. A new battery would help." if health < 0.7 else "Good." if health > 0.85 else "Some wear, which is normal.", "open": "battery"})
    elif percent is not None:
        rows.append({"name": "Battery", "value": f"{percent}%" + (", plugged in" if plugged else ""), "bad": percent < 15 and not plugged, "line": "", "open": "battery"})
    temp = _temp_size()
    rows.append({"name": "Temporary files", "value": f"{temp / 1e9:,.1f} GB", "bad": temp > 5e9, "line": "Storage settings can clear these safely.", "open": "storage"})
    apps = [{"name": nice(a.get("name")), "mb": int(a.get("mb") or 0)} for a in found.get("apps") or [] if isinstance(a, dict)]
    return {"rows": rows, "apps": [a for a in apps if a["mb"] > 0][:6], "windows": WINDOWS}


def checkup_line():
    look = checkup()
    bad = [f"{r['name'].lower()} ({r['value']})" for r in look["rows"] if r["bad"]]
    top = look["apps"][0] if look["apps"] else None
    return ("Worth a look: " + ", ".join(bad) + "." if bad else "Your laptop looks healthy.") + (f" {top['name']} is using the most memory, {top['mb'] / 1024:,.1f} GB." if top else "")


def open_settings(which):
    """Only these three pages of Windows Settings, never anything else."""
    if WINDOWS and which in SETTINGS:
        os.startfile(SETTINGS[which])


# ================================================================================ workspaces
def workspaces():
    items = lifestyle._load("workspaces.json", [])
    return [w for w in items if isinstance(w, dict) and w.get("name") and isinstance(w.get("items"), list)] if isinstance(items, list) else []


def workspace_save(name, items):
    name = " ".join(str(name or "").split())[:40]
    clean = list(dict.fromkeys(" ".join(str(i).split())[:300] for i in items or [] if str(i).strip()))[:15]
    if not name:
        return "Give it a name, like Work."
    if not clean:
        return "Add at least one app, website or file."
    with lifestyle._lock:
        rest = [w for w in workspaces() if w["name"].lower() != name.lower()]
        lifestyle._save("workspaces.json", (rest + [{"name": name, "items": clean}])[-30:])
    return f"Saved {name}. Say “open my {name.lower()} workspace” any time."


def workspace_remove(name):
    with lifestyle._lock:
        lifestyle._save("workspaces.json", [w for w in workspaces() if w["name"] != name])


def kind_of(item):
    if re.match(r"https?://", item, re.I) or re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", item) and not re.search(r"\.(docx?|xlsx?|pptx?|pdf|txt|csv|png|jpe?g|exe|zip|mp4|dwg)$", item, re.I):
        return "site"
    return "file" if re.search(r"\.\w{2,5}$", item) else "app"


def workspace_open(name):
    import desktop
    import skills
    want = str(name or "").lower().replace("workspace", "").replace("my ", "").strip()
    found = next((w for w in workspaces() if w["name"].lower() == want), None) or next((w for w in workspaces() if want and want in w["name"].lower()), None)
    if not found:
        have = ", ".join(w["name"] for w in workspaces())
        return f"I don't have a workspace called {name}." + (f" You have {have}." if have else " Make one on the Tools page.")
    missed = []
    for item in found["items"]:
        try:
            reply = {"site": skills.open_website, "file": desktop.open_file, "app": skills.open_app}[kind_of(item)](item)
            if re.search(r"couldn't|could not|can't|no file|not find", str(reply), re.I):
                missed.append(item)
        except Exception as error:
            errlog.note("laptop.workspace_open", error)
            missed.append(item)
        time.sleep(0.4)
    return f"Opened {found['name']}." + (f" I couldn't open {', '.join(missed)}." if missed else "")


# ================================================================================ the watcher
class Laptop:
    """Screen time, battery guard, keep awake, power timer and break reminder."""

    def __init__(self, load=None, save=None):
        self._load, self._store, self._lock = load or (lambda k, d: d), save or (lambda k, v: None), threading.RLock()
        kept = self._load("laptop", {})
        kept = kept if isinstance(kept, dict) else {}
        self.set = {"screen": False, "guard": False, "high": 80, "low": 20, "breaks": 0, **{k: kept[k] for k in ("screen", "guard", "high", "low", "breaks") if k in kept}}
        self.awake_until = self.power_at = 0
        self.power_kind, self.warned, self.fired = "sleep", False, 0
        self.told_high = self.told_low = False
        self.busy, self.last, self.last_awake, self.unsaved, self.time = 0, None, 0, 0, None

    def change(self, **values):
        with self._lock:
            for k, v in values.items():
                if k in ("screen", "guard"):
                    self.set[k] = bool(v)
                elif k in ("high", "low", "breaks"):
                    try:
                        self.set[k] = min(max(int(v), {"high": 50, "low": 5, "breaks": 0}[k]), {"high": 100, "low": 45, "breaks": 180}[k])
                    except (TypeError, ValueError):
                        continue
            self.told_high = self.told_low = False
            self.busy = 0
            self._store("laptop", dict(self.set))

    # ---- screen time, kept on this computer for 30 days
    def _days(self):
        if self.time is None:
            found = lifestyle._load("screen_time.json", {})
            self.time = found if isinstance(found, dict) else {}
        return self.time

    def _count(self, app, seconds):
        days = self._days()
        today = days.setdefault(date.today().isoformat(), {})
        today[app] = today.get(app, 0) + seconds
        for old in sorted(days)[:-30]:
            del days[old]
        self.unsaved += seconds
        if self.unsaved >= 60:
            self.save_time()

    def save_time(self):
        if self.time is not None and self.unsaved:
            lifestyle._save("screen_time.json", {d: {a: round(s) for a, s in apps.items()} for d, apps in self.time.items()})
            self.unsaved = 0

    def forget_time(self):
        with self._lock:
            self.time, self.unsaved = {}, 0
            lifestyle._save("screen_time.json", {})

    def screen_line(self):
        if not self.set["screen"]:
            return "Screen time is off. You can turn it on, on the Tools page."
        apps = self._days().get(date.today().isoformat(), {})
        if not apps:
            return "Nothing counted yet today."
        top = sorted(apps.items(), key=lambda a: -a[1])[:3]
        return f"{spoken(sum(apps.values()))} today. Most of it in " + ", ".join(f"{a} ({spoken(s)})" for a, s in top) + "."

    # ---- every few seconds
    def tick(self, now=None, battery=battery, idle=idle_seconds, front=front_app, awake=stay_awake, power=None):
        """Returns what JOEL should say now."""
        now, say = now or time.time(), []
        with self._lock:
            gap = min(15, max(0, now - self.last)) if self.last else 0
            asleep = self.last and now - self.last > 180
            self.last = now
            here = idle() < IDLE
            if self.set["screen"] and here and gap:
                app = front()
                if app:
                    self._count(app, gap)
            if self.set["breaks"]:
                self.busy = 0 if asleep or idle() > 180 else self.busy + gap
                if self.busy >= self.set["breaks"] * 60:
                    self.busy = 0
                    say.append("Time for a break. Look at something far away and stretch for a minute.")
            if self.set["guard"]:
                percent, plugged = battery()
                if percent is not None:
                    if plugged and percent >= self.set["high"] and not self.told_high:
                        self.told_high = True
                        say.append(f"The battery is at {percent} percent. You can unplug it to help it last.")
                    if not plugged and percent <= self.set["low"] and not self.told_low:
                        self.told_low = True
                        say.append(f"The battery is down to {percent} percent. Time to plug in.")
                    if not plugged or percent < self.set["high"] - 3:
                        self.told_high = False
                    if plugged or percent > self.set["low"] + 3:
                        self.told_low = False
            if self.awake_until:
                if now >= self.awake_until:
                    self.awake_until = 0
                elif now - self.last_awake > 45:
                    self.last_awake = now
                    awake()
            if self.power_at:
                left = self.power_at - now
                if asleep and left < -60:
                    self.power_at = 0          # the laptop was asleep when it came up: too late now
                elif left <= 0:
                    kind, self.power_at = self.power_kind, 0
                    self.fired = now if kind == "shutdown" else 0
                    self.save_time()
                    (power or do_power)(kind)
                elif left <= 60 and not self.warned:
                    self.warned = True
                    say.append(f"{'Going to sleep' if self.power_kind == 'sleep' else 'Shutting down'} in one minute. Say cancel the power timer to stop it.")
        return say

    def keep_awake(self, hours):
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            hours = 1
        self.awake_until, self.last_awake = (time.time() + min(24, hours) * 3600, 0) if hours > 0 else (0, 0)
        return f"The laptop stays awake for {spoken(min(24, hours) * 3600)}." if hours > 0 else "Back to normal. It can sleep again."

    def power_timer(self, minutes, kind="sleep"):
        try:
            minutes = float(minutes)
        except (TypeError, ValueError):
            return "In how many minutes?"
        if minutes <= 0:
            had, self.power_at = self.power_at, 0
            if not had and time.time() - self.fired < 120:      # Windows is already counting down its last minute
                import extras
                return extras.power_action("cancel")
            return "Cancelled. It stays on." if had else "There was no power timer."
        self.power_kind = "shutdown" if "shut" in str(kind).lower() else "sleep"
        self.power_at, self.warned = time.time() + max(2, min(720, minutes)) * 60, False
        return f"{'Shutting down' if self.power_kind == 'shutdown' else 'Going to sleep'} in {spoken(max(2, min(720, minutes)) * 60)}. I'll warn you a minute before."

    def view(self):
        percent, plugged = battery()
        days, today = self._days() if self.set["screen"] else {}, date.today()
        week = [(today - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
        return dict(self.set, awake=self.awake_until, power=self.power_at, kind=self.power_kind, percent=percent, plugged=plugged, windows=WINDOWS,
                    today=sorted(([a, round(s)] for a, s in days.get(today.isoformat(), {}).items()), key=lambda a: -a[1])[:12],
                    week=[[d, round(sum(days.get(d, {}).values()))] for d in week])


def do_power(kind):
    import extras
    import features
    if kind == "shutdown":
        extras.power_action("shutdown", True)     # Windows itself waits another minute and can still be cancelled
    else:
        features.sleep_computer(True)


def spoken(seconds):
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []
    if minutes or not hours:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " and ".join(parts)
