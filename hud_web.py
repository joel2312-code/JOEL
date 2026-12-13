"""
The new J.O.E.L. HUD: a modern web interface (hud_web/index.html) shown in its own app window.

No extra packages needed. A tiny local web server (127.0.0.1 only, with a secret token) serves the page
and streams JOEL's events to it; the page is opened in Microsoft Edge (or Chrome) "app mode" - its own
window with no tabs or address bar. If no such browser is found, JOEL falls back to the classic HUD.

Same interface as hud.HUD: HUD(events, on_close, on_text, on_talk, on_stop), .run(), .close().
"""

import json
import os
import platform
import queue
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
PAGE = BASE / "hud_web" / "index.html"
PROFILE = BASE / "data" / "hud_browser"  # separate browser profile, so it never touches your normal browser
SYSTEM = platform.system()
TITLE = "J.O.E.L."
FULL_SIZE = (1360, 840)
MINI_SIZE = (270, 300)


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
        candidates += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                       Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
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
if not find_browser():
    raise ImportError("no Edge or Chrome found for the web HUD")


class HUD:
    def __init__(self, events: queue.Queue, on_close, on_text=None, on_talk=None, on_stop=None):
        self.events = events
        self.on_close, self.on_text, self.on_talk, self.on_stop = on_close, on_text, on_talk, on_stop
        self.token = secrets.token_urlsafe(16)
        self.clients = []                 # one queue per open page (normally just one)
        self.clients_lock = threading.Lock()
        self.snapshot = {"log": []}       # latest state, so a reloaded page shows everything again
        self.closing = threading.Event()
        self.last_client_seen = 0.0
        self.mini = False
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
            except Exception:
                pass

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
                self._send(204)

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

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/?t={self.token}"

    # ------------------------------------------------------------------------- page -> JOEL
    def _action(self, action, data):
        if action == "send" and self.on_text and str(data.get("text", "")).strip():
            self.on_text(str(data["text"]).strip())
        elif action == "talk" and self.on_talk:
            self.on_talk()
        elif action == "stop" and self.on_stop:
            self.on_stop()
        elif action == "mini":
            self.set_mini(not self.mini)
        elif action == "theme" and str(data.get("text", "")).strip():
            on_theme = getattr(self, "on_theme", None)  # colour picked in the HUD
            if on_theme:
                on_theme(str(data["text"]).strip())

    # ------------------------------------------------------------------------- JOEL -> page
    def _snapshot_batch(self):
        s = self.snapshot
        batch = [["reset", None], ["mini", self.mini]]
        for kind in ("theme", "info", "reminders", "news", "stats"):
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
        elif kind == "info" and isinstance(value, dict):
            s.setdefault("info", {}).update(value)
        elif kind in ("state", "theme", "reminders", "news", "stats"):
            s[kind] = value

    def _broadcast(self, batch):
        with self.clients_lock:
            for client in self.clients:
                client.put(batch)

    def _pump(self):
        """Move JOEL's events to the page ~25 times a second (mic levels merged into one)."""
        next_stats = 0
        while not self.closing.is_set():
            batch, level = [], None
            try:
                while True:
                    kind, value = self.events.get_nowait()
                    if kind == "quit":
                        self.close()
                        return
                    if kind == "level":
                        level = value if level is None else max(level, value)
                        continue
                    if kind == "mini":
                        self.set_mini(bool(value))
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
            if batch:
                self._broadcast(batch)
            time.sleep(0.04)

    # ------------------------------------------------------------------------- window
    def _launch(self):
        PROFILE.mkdir(parents=True, exist_ok=True)
        w, h = FULL_SIZE
        args = [find_browser(), f"--app={self.url}", f"--user-data-dir={PROFILE}", f"--window-size={w},{h}",
                "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
                "--autoplay-policy=no-user-gesture-required", "--disable-component-update", "--disk-cache-size=1048576",
                "--disable-features=msEdgeSidebarV2,msHubApps,msEdgeTranslate,Translate,msUndersideButton"]
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run(self):
        """Open the window and block until it's closed (like tkinter's mainloop)."""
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
                continue
            idle = time.time() - max(self.last_client_seen, started)
            # The window was closed: the page disconnected (allow a few seconds for a reload),
            # or the browser exited before the page ever connected.
            if (self.last_client_seen and idle > 4) or (browser_gone and idle > 20):
                break
        if not self.closing.is_set():
            self.closing.set()
            if self.on_close:
                self.on_close()

    def close(self):
        if self.closing.is_set() and self.process is None:
            return
        self.closing.set()
        process, self.process = self.process, None
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        try:
            self.server.shutdown()
        except Exception:
            pass

    # ------------------------------------------------------------------------- mini mode
    def set_mini(self, mini):
        """Small always-on-top reactor in the top-right corner (right-click the reactor to switch back)."""
        self.mini = bool(mini)
        self._broadcast([["mini", self.mini]])
        if SYSTEM != "Windows":
            return
        try:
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
            if not found:
                return
            hwnd = found[0]
            scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
            topmost, not_topmost, show = wintypes.HWND(-1), wintypes.HWND(-2), 0x0040
            if self.mini:
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                self._full_rect = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
                w, h = int(MINI_SIZE[0] * scale), int(MINI_SIZE[1] * scale)
                work = wintypes.RECT()
                user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # screen minus taskbar
                user32.SetWindowPos(hwnd, topmost, work.right - w - int(20 * scale), work.top + int(20 * scale),
                                    w, h, show)
            else:
                x, y, w, h = getattr(self, "_full_rect", (100, 60, int(FULL_SIZE[0] * scale), int(FULL_SIZE[1] * scale)))
                user32.SetWindowPos(hwnd, not_topmost, x, y, w, h, show)
        except Exception as error:
            print(f"[hud] mini mode: {error}")
