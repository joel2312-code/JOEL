"""
The new J.O.E.L. HUD: a modern web interface (hud_web/index.html) shown in its own app window.

No extra packages needed. A tiny local web server (127.0.0.1 only, with a secret token) serves the page
and streams JOEL's events to it; the page is opened in Microsoft Edge / Chrome / Brave "app mode" - its own
window with no tabs or address bar. On a Mac without one of those it opens in your normal browser
(Safari) instead; elsewhere JOEL falls back to the classic HUD.

Same interface as hud.HUD: HUD(events, on_close, on_text, on_talk, on_stop), .run(), .close().
"""

import errlog
import json
import os
import platform
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
PAGE = BASE / "hud_web" / "index.html"
HUD_PORT = 47821  # fixed, so the HUD window's saved layout survives restarts
PROFILE = BASE / "data" / "hud_browser"  # separate browser profile, so it never touches your normal browser
SYSTEM = platform.system()
TITLE = "J.O.E.L."
FULL_SIZE = (1360, 840)
WIDGET_SIZES = {"square": (270, 300), "wide": (500, 200), "large": (340, 580)}  # width, height


APP_ID = "JOEL.Assistant"  # same ID JOEL's own process uses, so the taskbar treats them as one app


def _clear_icon_cache():
    """Edge keeps the page icon it saw first; drop that cache so a new logo shows up.
    Only JOEL's own HUD profile is touched, never your normal browser. Called while the HUD is closed."""
    for name in ("Favicons", "Favicons-journal"):
        try:
            (PROFILE / "Default" / name).unlink()
        except OSError:
            pass


def _com():
    """Tiny ctypes helpers for the Windows property store (no extra packages needed)."""
    import ctypes

    class GUID(ctypes.Structure):
        _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16),
                    ("d4", ctypes.c_ubyte * 8)]

    def guid(text):
        h = text.strip("{}").replace("-", "")
        g = GUID(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16))
        for i in range(8):
            g.d4[i] = int(h[16 + i * 2:18 + i * 2], 16)
        return g

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint32)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                    ("r3", ctypes.c_ushort), ("value", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]

    def method(obj, index, *argtypes):
        vtable = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])

    def set_props(store, values):
        """IPropertyStore::SetValue for each (pid, text) in PKEY_AppUserModel_*, then Commit."""
        fmtid = guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
        set_value = method(store, 6, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))
        for pid, text in values:
            key, var = PROPERTYKEY(fmtid, pid), PROPVARIANT(31, 0, 0, 0, text, None)  # VT_LPWSTR
            set_value(store, ctypes.byref(key), ctypes.byref(var))
        return method(store, 7)(store) == 0  # Commit

    def release(obj):
        method(obj, 2)(obj)

    return guid, method, set_props, release


def _relaunch_values(ico_path):
    import sys
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    return [  # the relaunch details first, then the ID
        (2, f'"{pythonw}" "{BASE / "supervisor.py"}"'),  # RelaunchCommand
        (4, "JOEL"),                                       # RelaunchDisplayNameResource
        (3, f"{ico_path},0"),                              # RelaunchIconResource
        (5, APP_ID),                                       # ID
    ]


def _brand_window(hwnd, ico_path):
    """Make JOEL's HUD window show JOEL's logo on the taskbar and group with a pinned JOEL icon,
    instead of appearing as an Edge window with the old cached logo (Windows only)."""
    import ctypes
    from ctypes import wintypes

    user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32

    # 1) The window's own icon (title bar / Alt+Tab / taskbar button).
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, ctypes.c_uint, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_uint]
    user32.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x80
    for which, size in ((0, 16), (1, 48)):  # ICON_SMALL, ICON_BIG
        icon = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if icon:
            user32.SendMessageW(hwnd, WM_SETICON, which, icon)

    # 2) Taskbar identity: AppUserModelID + what a pinned button relaunches and which icon it shows.
    guid, _method, set_props, release = _com()
    store = ctypes.c_void_p()
    iid = guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")  # IID_IPropertyStore
    shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)) != 0 or not store:
        return
    try:
        set_props(store, _relaunch_values(ico_path))
    finally:
        release(store)


def _joel_shortcuts():
    """JOEL's own .lnk files: Desktop, Start menu and the taskbar pin (only ones that start supervisor.py)."""
    home, appdata = Path.home(), Path(os.environ.get("APPDATA", ""))
    folders = [home / "Desktop", appdata / "Microsoft/Windows/Start Menu/Programs",
               appdata / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"]
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(env):
            folders.append(Path(os.environ[env]) / "Desktop")
    marks = ("supervisor.py".encode("utf-16-le"), b"supervisor.py")
    found = []
    for folder in folders:
        try:
            for lnk in folder.glob("*.lnk"):
                data = lnk.read_bytes()
                if any(m in data for m in marks) and lnk not in found:
                    found.append(lnk)
        except OSError:
            pass
    return found


def stamp_shortcuts(ico_path):
    """Give JOEL's shortcuts (including a taskbar pin) the same AppUserModelID as his window, so the
    running JOEL opens inside the pinned button instead of as a second one."""
    import ctypes
    guid, method, set_props, release = _com()
    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    clsid = guid("{00021401-0000-0000-C000-000000000046}")      # CLSID_ShellLink
    iid_file = guid("{0000010b-0000-0000-C000-000000000046}")   # IID_IPersistFile
    iid_store = guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")  # IID_IPropertyStore
    changed = []
    for lnk in _joel_shortcuts():
        pfile, store = ctypes.c_void_p(), ctypes.c_void_p()
        try:
            if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid_file), ctypes.byref(pfile)):
                continue
            if method(pfile, 5, ctypes.c_wchar_p, ctypes.c_uint32)(pfile, str(lnk), 2):  # Load, read/write
                continue
            if method(pfile, 0, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
                    pfile, ctypes.byref(iid_store), ctypes.byref(store)):
                continue
            if set_props(store, [(5, APP_ID)]) and \
                    method(pfile, 6, ctypes.c_wchar_p, ctypes.c_int)(pfile, None, 1) == 0:  # Save
                changed.append(lnk.name)
        except Exception as _err:
            errlog.note('hud_web.stamp_shortcuts', _err)
        finally:
            if store:
                release(store)
            if pfile:
                release(pfile)
    return changed


def find_browser():
    """Path to a Chromium browser that supports --app windows (Edge ships with Windows)."""
    candidates = []
    if SYSTEM == "Windows":
        for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            root = os.environ.get(env)
            if root:
                candidates += [Path(root) / "Microsoft/Edge/Application/msedge.exe",
                               Path(root) / "Google/Chrome/Application/chrome.exe"]
    elif SYSTEM == "Darwin":
        for root in (Path("/Applications"), Path.home() / "Applications"):
            candidates += [root / "Google Chrome.app/Contents/MacOS/Google Chrome",
                           root / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                           root / "Brave Browser.app/Contents/MacOS/Brave Browser",
                           root / "Chromium.app/Contents/MacOS/Chromium",
                           root / "Vivaldi.app/Contents/MacOS/Vivaldi"]
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    for path in candidates:
        if path.exists():
            return str(path)
    return None


if not PAGE.exists():
    raise ImportError(f"{PAGE} is missing")
if not find_browser() and SYSTEM != "Darwin":  # a Mac can always use Safari
    raise ImportError("no Edge or Chrome found for the web HUD")


def qr_svg(text):
    """A QR code as SVG (needs the small 'qrcode' package; returns None without it)."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    code.add_data(text)
    code.make(fit=True)
    matrix = code.get_matrix()
    size = len(matrix)
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(matrix) for x, on in enumerate(row) if on)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def stays_in_tray():
    """Closing the window leaves JOEL running, if there's an icon to open or quit him from."""
    try:
        import config
        wanted = getattr(config, "KEEP_IN_TRAY", True)
    except Exception as error:
        errlog.note("hud_web.stays_in_tray", error)
        wanted = True
    return bool(wanted) and os.environ.get("JOEL_TRAY") == "1"


def load_widget():
    """The saved widget: {"size": one of WIDGET_SIZES, "rect": [x, y, w, h] or None}."""
    try:
        import features
        saved = features.load_setting("widget") or {}
        size, rect = saved.get("size"), saved.get("rect")
        if not (isinstance(rect, list) and len(rect) == 4 and all(isinstance(v, int) for v in rect)
                and rect[2] >= 100 and rect[3] >= 100):
            rect = None
        return {"size": size if size in WIDGET_SIZES else "square", "rect": rect}
    except Exception as error:
        errlog.note("hud_web.load_widget", error)
        return {"size": "square", "rect": None}


class HUD:
    def __init__(self, events: queue.Queue, on_close, on_text=None, on_talk=None, on_stop=None):
        self.events = events
        self.on_close, self.on_text, self.on_talk, self.on_stop = on_close, on_text, on_talk, on_stop
        self.token = secrets.token_urlsafe(16)
        self.clients = []                 # one queue per open page (normally just one)
        self.clients_lock = threading.Lock()
        self.snapshot = {"log": []}       # latest state, so a reloaded page shows everything again
        try:  # the HUD's own look (your shortcuts, panel sizes), kept here so it survives anything
            import features
            saved_ui = features.load_setting("hud_ui")
            if isinstance(saved_ui, dict):
                self.snapshot["ui_prefs"] = saved_ui
        except Exception as error:
            print(f"[hud] couldn't load HUD layout: {error}")
        self.closing = threading.Event()
        self.show_asked = threading.Event()  # open the window again (tray icon or shortcut)
        self.last_client_seen = 0.0
        self.mini = False
        self.widget = load_widget()       # the widget's size and place
        self.process = None
        self.server = self._start_server()
        self.stats = None
        try:
            from features import SystemStats
            self.stats = SystemStats()
        except Exception as error:
            print(f"[hud] system stats unavailable: {error}")
        if SYSTEM == "Windows":
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JOEL.Assistant")
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # exact window sizes
            except Exception as _err:
                errlog.note('hud_web.HUD.__init__', _err)

    # ------------------------------------------------------------------------- web server
    def _start_server(self):
        hud = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _ok_token(self):
                return self.headers.get("X-Joel-Token") == hud.token or f"t={hud.token}" in self.path

            def _send(self, code, body=b"", kind="text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/", "/index.html"):
                    if not self._ok_token():
                        return self._send(403, b"forbidden")
                    return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if path == "/icon.png":
                    icon = BASE / "data" / "joel.png"
                    return self._send(200, icon.read_bytes(), "image/png") if icon.exists() else self._send(404)
                if path == "/events":
                    if not self._ok_token():
                        return self._send(403, b"forbidden")
                    return self._stream()
                self._send(404, b"not found")

            def do_POST(self):
                if not self._ok_token():  # stops other websites from sending commands to JOEL
                    return self._send(403, b"forbidden")
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    data = {}
                action = self.path.split("?")[0].rsplit("/", 1)[-1]
                try:
                    hud._action(action, data)
                except Exception as error:
                    print(f"[hud] {action}: {error}")
                try:
                    self._send(204)
                except OSError:  # the page was closed before it got its answer
                    pass

            def _stream(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                mine = queue.Queue()
                with hud.clients_lock:
                    mine.put(hud._snapshot_batch())
                    hud.clients.append(mine)
                try:
                    while not hud.closing.is_set():
                        try:
                            batch = mine.get(timeout=10)
                            payload = json.dumps(batch, default=str)
                        except queue.Empty:
                            payload = None
                        self.wfile.write(f"data: {payload}\n\n".encode() if payload else b": ping\n\n")
                        self.wfile.flush()
                        hud.last_client_seen = time.time()
                except (OSError, ValueError):
                    pass
                finally:
                    with hud.clients_lock:
                        if mine in hud.clients:
                            hud.clients.remove(mine)
                    hud.last_client_seen = time.time()

        class Server(ThreadingHTTPServer):
            # On Windows SO_REUSEADDR would let two programs share the port, so it stays off there. Elsewhere
            # it only lets JOEL rebind straight after a restart (old connections still closing).
            allow_reuse_address = os.name != "nt"
            allow_reuse_port = False

        # A fixed port keeps the page's address the same every launch, so the HUD window keeps what it
        # stores itself. (Those settings are also kept in data/settings.json, so a fallback port loses nothing.)
        server = None
        for attempt, port in enumerate([HUD_PORT] * 6 + [0]):
            try:
                server = Server(("127.0.0.1", port), Handler)
                break
            except OSError as error:
                if port == 0:
                    raise
                if attempt == 5:
                    print(f"[hud] port {port} unavailable ({error}); using a random one")
                else:
                    time.sleep(0.5)  # a restarting JOEL may still be letting go of it
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/?t={self.token}"

    # ------------------------------------------------------------------------- page -> JOEL
    def take_photo(self, timeout=20):
        """Ask the HUD page for ONE webcam photo. Returns a data: URL; raises RuntimeError if it can't."""
        with self.clients_lock:
            if not self.clients:
                raise RuntimeError("the HUD window isn't open")
        request_id = secrets.token_hex(6)
        waiter = {"event": threading.Event(), "result": None}
        self.photo_waiters = getattr(self, "photo_waiters", {})
        self.photo_waiters[request_id] = waiter
        try:
            self._broadcast([["camera", {"id": request_id}]])
            if not waiter["event"].wait(timeout):
                raise RuntimeError("the camera didn't answer in time")
            result = waiter["result"] or {}
        finally:
            self.photo_waiters.pop(request_id, None)
        image = str(result.get("image") or "")
        if not image.startswith("data:image/"):
            raise RuntimeError(str(result.get("error") or "no photo came back"))
        return image

    def _action(self, action, data):
        if action == "ui_prefs":  # your shortcuts and panel sizes, saved with JOEL's settings
            value = {k: data.get(k) for k in ("shortcuts", "layout") if isinstance(data.get(k), dict)}
            if value and len(json.dumps(value)) < 200_000:
                import features
                features.save_setting("hud_ui", value)
                self.snapshot["ui_prefs"] = value
                if getattr(self, "on_neural", None):
                    self.on_neural()
            return
        if action == "photo":  # the page's answer to take_photo()
            waiter = getattr(self, "photo_waiters", {}).get(str(data.get("id", "")))
            if waiter:
                waiter["result"] = data
                waiter["event"].set()
            return
        text = str(data.get("text", "")).strip()
        if action == "brain" and text and getattr(self, "on_brain", None):
            threading.Thread(target=self.on_brain, args=(text,), daemon=True).start()  # it tests first
            return
        if action.startswith("mem_"):
            self._memory_action(action, data)
            return
        if action == "newchat" and getattr(self, "on_new_chat", None):
            self.on_new_chat()
            return
        if action == "phone" and getattr(self, "on_phone", None):
            url = self.on_phone()
            import companion
            self._broadcast([["phone", {"url": url, "svg": qr_svg(companion.app_link(url)) if url else None,
                                        "note": companion.note() if url else ""}]])
            return
        if action == "do" and getattr(self, "on_action", None):
            name = str(data.get("name", ""))
            if re.fullmatch(r"[a-z_]{2,30}", name):
                threading.Thread(target=self.on_action, args=(name, {"text": data.get("value")}),
                                 daemon=True).start()
            return
        if action == "send" and self.on_text and str(data.get("text", "")).strip():
            self.on_text(str(data["text"]).strip())
        elif action == "talk" and self.on_talk:
            self.on_talk()
        elif action == "stop" and self.on_stop:
            self.on_stop()
        elif action == "mini":
            self.set_mini(not self.mini)
        elif action == "widget":
            self.set_widget_size(str(data.get("text", "")))
        elif action == "theme" and str(data.get("text", "")).strip():
            on_theme = getattr(self, "on_theme", None)  # colour picked in the HUD
            if on_theme:
                on_theme(str(data["text"]).strip())

    # ------------------------------------------------------------------------- JOEL -> page
    def _snapshot_batch(self):
        s = self.snapshot
        batch = [["reset", None], ["mini", self.mini], ["widget", self.widget["size"]]]
        for kind in ("ui_prefs", "theme", "info", "reminders", "news", "stats", "memory", "habits", "setup", "accounts", "mail", "agenda", "diary", "tasks", "clips", "workspaces", "laptop"):
            if kind in s:
                batch.append([kind, s[kind]])
        batch += [[kind, text, True] for kind, text in s["log"]]  # True = history, don't animate
        if "state" in s:
            batch.append(["state", s["state"]])
        return batch

    def _remember(self, kind, value):
        s = self.snapshot
        if kind in ("you", "joel", "sys"):
            s["log"] = (s["log"] + [(kind, value)])[-120:]
        elif kind == "reset":
            s["log"] = []
        elif kind == "info" and isinstance(value, dict):
            s.setdefault("info", {}).update(value)
        elif kind == "neural":  # changed on the phone
            s["ui_prefs"] = {**s.get("ui_prefs", {}), "neural": value}
        elif kind in ("state", "theme", "reminders", "news", "stats", "memory", "habits", "setup", "accounts", "mail", "agenda", "diary", "tasks", "clips", "workspaces", "laptop"):
            s[kind] = value

    def _broadcast(self, batch):
        with self.clients_lock:
            for client in self.clients:
                client.put(batch)

    def _memory_action(self, action, data):
        import memory
        value = data.get("text")
        try:
            if action == "mem_add":
                saved, message = memory.add(str(value or ""))
                self._broadcast([["sys", message]])
            elif action == "mem_edit":
                memory.edit(int(value["i"]), str(value["text"]))
            elif action == "mem_del":
                memory.delete(int(value))
            elif action in ("mem_accept", "mem_reject"):
                memory.resolve_suggestion(int(value), action == "mem_accept")
        except (TypeError, ValueError, KeyError):
            pass
        self._memory_changed()

    def _memory_changed(self):
        import memory
        state = {"facts": memory.facts(), "suggestions": memory.suggestions()}
        self._remember("memory", state)
        self._broadcast([["memory", state]])

    def _pump(self):
        """Move JOEL's events to the page ~25 times a second (mic levels merged into one)."""
        next_stats = 0
        memory_mtime = None
        while not self.closing.is_set():
            batch, level = [], None
            try:
                while True:
                    kind, value = self.events.get_nowait()
                    if kind == "quit":
                        print("[hud] JOEL was asked to shut down.")
                        self.close()
                        return
                    if kind == "level":
                        level = value if level is None else max(level, value)
                        continue
                    if kind == "mini":
                        self.set_mini(not self.mini if value == "toggle" else bool(value))
                        continue
                    self._remember(kind, value)
                    batch.append([kind, value])
            except queue.Empty:
                pass
            if level is not None:
                batch.append(["level", level])
            if self.stats and time.time() >= next_stats:
                next_stats = time.time() + 1
                self.stats.update()
                stats = {"cpu": self.stats.cpu, "memory": self.stats.memory,
                         "battery": self.stats.battery, "charging": self.stats.charging}
                self._remember("stats", stats)
                batch.append(["stats", stats])
                try:  # memory saved by voice (or suggested) shows up in the Memory panel
                    memory_files = BASE / "data" / "memory.json", BASE / "data" / "memory_suggestions.json"
                    stamp = tuple(f.stat().st_mtime if f.exists() else 0 for f in memory_files)
                except OSError:
                    stamp = memory_mtime
                if stamp != memory_mtime:
                    memory_mtime = stamp
                    import memory
                    state = {"facts": memory.facts(), "suggestions": memory.suggestions()}
                    self._remember("memory", state)
                    batch.append(["memory", state])
            if batch:
                self._broadcast(batch)
            time.sleep(0.04)

    # ------------------------------------------------------------------------- window
    PID_FILE = BASE / "data" / "hud_browser.pid"

    def _close_leftover_window(self):
        """If JOEL crashed, his old HUD window may still be open: close it so there's only ever one."""
        try:
            pid = int(self.PID_FILE.read_text())
        except (OSError, ValueError):
            return
        try:
            if SYSTEM == "Windows":
                out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                      f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
                                     capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout
            else:
                out = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
            # Only ever JOEL's own HUD browser (it alone uses this profile folder) - never your normal browser.
            if str(PROFILE).lower() in out.lower():
                if SYSTEM == "Windows":
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                                   creationflags=0x08000000)
                else:
                    os.kill(pid, 15)
                time.sleep(1)
        except Exception as _err:
            errlog.note('hud_web.HUD._close_leftover_window', _err)

    def _launch(self):
        PROFILE.mkdir(parents=True, exist_ok=True)
        self._close_leftover_window()
        w, h = FULL_SIZE
        browser = find_browser()
        if not browser:  # Mac without Chrome/Edge/Brave: a normal Safari window (close the tab to quit)
            self.process = subprocess.Popen(["open", self.url])
            return
        args = [browser, f"--app={self.url}", f"--user-data-dir={PROFILE}", f"--window-size={w},{h}",
                "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
                "--autoplay-policy=no-user-gesture-required", "--disable-component-update", "--disk-cache-size=1048576",
                "--disable-features=msEdgeSidebarV2,msHubApps,msEdgeTranslate,Translate,msUndersideButton"]
        if SYSTEM == "Darwin":
            args += ["--window-position=60,40", "--hide-crash-restore-bubble"]
        if SYSTEM == "Windows":
            _clear_icon_cache()
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if SYSTEM == "Windows":
            threading.Thread(target=self._brand_when_open, daemon=True).start()
        try:
            self.PID_FILE.write_text(str(self.process.pid))
        except OSError:
            pass

    def _find_window(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def check(hwnd, _):
            length = user32.GetWindowTextLengthW(hwnd)
            if length and user32.IsWindowVisible(hwnd):
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                if buffer.value.startswith(TITLE):
                    found.append(hwnd)
            return True

        user32.EnumWindows(check, 0)
        return found[0] if found else None

    def _brand_when_open(self):
        """Wait for the HUD window, then give it JOEL's logo and taskbar identity. Repeated a few
        times because Edge may put its own icon back once the page finishes loading."""
        ico = BASE / "data" / "joel.ico"
        if not ico.exists():
            return
        try:
            changed = stamp_shortcuts(ico)
            if changed:
                print(f"[hud] taskbar ID added to: {', '.join(changed)}")
        except Exception as _err:
            errlog.note('hud_web.HUD.stamp_shortcuts', _err)
        deadline, done = time.time() + 40, 0
        while time.time() < deadline and done < 3 and not self.closing.is_set():
            time.sleep(1.5)
            try:
                hwnd = self._find_window()
                if hwnd:
                    _brand_window(hwnd, ico)
                    done += 1
                    time.sleep(3)
            except Exception as _err:
                errlog.note('hud_web.HUD._brand_when_open', _err)
                return

    def show(self):
        """Open the window if it's closed, or bring it to the front."""
        with self.clients_lock:
            is_open = bool(self.clients)
        if not is_open:
            self.show_asked.set()
        elif SYSTEM == "Windows":
            import ctypes
            hwnd = self._find_window()
            if hwnd:
                if ctypes.windll.user32.IsIconic(hwnd):
                    ctypes.windll.user32.ShowWindow(hwnd, 9)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
        elif SYSTEM == "Darwin" and self.process is not None and self.process.poll() is None:
            import macos
            macos._system_events("set frontmost of (first application process whose unix id is "
                                 f"{self.process.pid}) to true")

    def _wait_in_tray(self):
        """The window is closed but JOEL carries on, until he's asked to open it again (True) or to quit (False)."""
        print("[hud] JOEL is still running. Open him again, or quit him, from his tray / menu-bar icon.")
        self.mini = False  # the next window opens full size
        try:
            (BASE / "data" / "tray_note").write_text("1")  # supervisor.py tells the user
        except OSError as _err:
            errlog.note('hud_web.HUD._wait_in_tray', _err)
        while not self.closing.is_set():
            if self.show_asked.wait(0.5):
                return not self.closing.is_set()
        return False

    def run(self):
        """Open the window and block until JOEL should quit (like tkinter's mainloop)."""
        threading.Thread(target=self._pump, daemon=True).start()
        self._launch()
        started = time.time()
        while not self.closing.is_set():
            time.sleep(0.5)
            with self.clients_lock:
                connected = bool(self.clients)
            process = self.process  # close() may clear it from another thread
            browser_gone = process is None or process.poll() is not None
            if connected:
                self.show_asked.clear()
                continue
            idle = time.time() - max(self.last_client_seen, started)
            # The window was closed: the page disconnected (allow a few seconds for a reload),
            # or the browser exited before the page ever connected.
            if not ((self.last_client_seen and idle > 4) or (browser_gone and idle > 20)):
                continue
            print("[hud] The window was closed." if self.last_client_seen else
                  "[hud] The window didn't open: its browser exited first.")
            if not stays_in_tray() or not self._wait_in_tray():
                break
            print("[hud] Opening the window again.")
            self.show_asked.clear()
            self._launch()
            self.last_client_seen, started = 0.0, time.time()
        if not self.closing.is_set():
            self.closing.set()
            if self.on_close:
                self.on_close()

    def close(self):
        if self.closing.is_set() and self.process is None:
            return
        self.closing.set()
        try:
            self._remember_widget_place()
        except Exception as _err:
            errlog.note('hud_web.HUD.close_widget', _err)
        process, self.process = self.process, None
        try:
            self.PID_FILE.unlink()
        except OSError:
            pass
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        try:
            self.server.shutdown()
        except Exception as _err:
            errlog.note('hud_web.HUD.close', _err)

    # ------------------------------------------------------------------------- widget (mini mode)
    def set_mini(self, mini):
        """The JOEL widget (right-click it to switch back): a small always-on-top window, which opens in the
        size and place you last left it."""
        was, self.mini = self.mini, bool(mini)
        if self.mini != was:
            if SYSTEM == "Darwin":
                self._mac_mini()
            elif SYSTEM == "Windows":
                try:
                    self._windows_widget(opening=self.mini)
                except Exception as error:
                    print(f"[hud] widget: {type(error).__name__}: {error}")
                    self.mini = False      # never leave the full-size window showing the small layout
        self._broadcast([["mini", self.mini], ["widget", self.widget["size"]]])

    def set_widget_size(self, size):
        """One of WIDGET_SIZES, picked with the buttons on the widget. Dragging its edges works too."""
        if size not in WIDGET_SIZES or not self.mini:
            return
        self.widget = {"size": size, "rect": None}
        self._save_widget()
        self._broadcast([["widget", size]])
        try:
            if SYSTEM == "Darwin":
                self._mac_mini(resize=True)
            elif SYSTEM == "Windows":
                self._windows_widget(resize=True)
        except Exception as error:
            print(f"[hud] widget: {error}")

    def _save_widget(self):
        try:
            import features
            features.save_setting("widget", self.widget)
        except Exception as error:
            errlog.note("hud_web.HUD._save_widget", error)

    def _remember_widget_place(self):
        """Windows: keep where the widget is now (and any size it was dragged to) for next time."""
        if SYSTEM != "Windows" or not self.mini:
            return
        hwnd = self._find_window()
        if hwnd:
            self.widget["rect"] = self._window_rect(hwnd)
            self._save_widget()

    @staticmethod
    def _window_rect(hwnd):
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]

    def _windows_widget(self, opening=False, resize=False):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        hwnd = self._find_window()
        if not hwnd:
            return
        scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
        topmost, not_topmost, show = wintypes.HWND(-1), wintypes.HWND(-2), 0x0040
        now = self._window_rect(hwnd)
        if not opening and not resize:  # back to the full HUD
            if now[0] > -30000:         # (a minimised window reports a place far off the screen)
                self.widget["rect"] = now
                self._save_widget()
            x, y, w, h = getattr(self, "_full_rect", None) or (100, 60, int(FULL_SIZE[0] * scale), int(FULL_SIZE[1] * scale))
            user32.SetWindowPos(hwnd, not_topmost, x, y, w, h, show)
            if getattr(self, "_was_maximised", False):
                user32.ShowWindow(hwnd, 3)
            return
        if opening:
            self._was_maximised = bool(user32.IsZoomed(hwnd))
            if self._was_maximised:
                user32.ShowWindow(hwnd, 9)  # a maximised window can't be made small until it's restored
            self._full_rect = self._window_rect(hwnd)
        w, h = (int(v * scale) for v in WIDGET_SIZES[self.widget["size"]])
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # screen minus taskbar
        x, y = work.right - w - int(20 * scale), work.top + int(20 * scale)
        if resize:  # keep the top-right corner where it is, but stay on the screen
            x, y = now[0] + now[2] - w, now[1]
            left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)  # all screens together
            right, bottom = left + user32.GetSystemMetrics(78), top + user32.GetSystemMetrics(79)
            x, y = max(left, min(x, right - w)), max(top, min(y, bottom - h))
        else:
            saved = self.widget.get("rect")
            if saved and user32.MonitorFromRect(ctypes.byref(wintypes.RECT(
                    saved[0], saved[1], saved[0] + saved[2], saved[1] + saved[3])), 0):  # 0 = that screen is gone
                x, y, w, h = saved
        user32.SetWindowPos(hwnd, topmost, x, y, w, h, show)

    def _mac_mini(self, resize=False):
        """Mac: shrink the HUD's own browser window to the top-right corner (and back again)."""
        process = self.process
        if not find_browser() or process is None or process.poll() is not None:
            return  # Safari fallback: it's an ordinary browser window, so leave it alone
        try:
            import macos
            target = f"(first application process whose unix id is {process.pid})"
            window = f"((first window whose name starts with {macos.quote(TITLE)}) of {target})"
            if self.mini and not resize:
                out = macos._system_events(f"set p to position of {window}\nset s to size of {window}\n"
                                           "return ((item 1 of p) as text) & \",\" & ((item 2 of p) as text) & \",\" & "
                                           "((item 1 of s) as text) & \",\" & ((item 2 of s) as text)", timeout=6)
                self._full_rect = [int(float(v)) for v in out.split(",")]
            if self.mini:
                left, top, right, _bottom = macos.screen_bounds()
                w, h = WIDGET_SIZES[self.widget["size"]]
                macos._system_events(f"set size of {window} to {{{w}, {h}}}\n"
                                     f"set position of {window} to {{{right - w - 20}, {top + 12}}}")
            else:
                x, y, w, h = getattr(self, "_full_rect", (60, 40, FULL_SIZE[0], FULL_SIZE[1]))
                macos._system_events(f"set position of {window} to {{{x}, {y}}}\n"
                                     f"set size of {window} to {{{w}, {h}}}")
        except Exception as error:
            print(f"[hud] mini mode: {error}")
