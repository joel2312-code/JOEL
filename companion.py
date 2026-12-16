"""
Phone companion: a web app on your home Wi-Fi so you can use JOEL from your phone - chat, today's weather and
reminders, focus mode, habit streaks and a remote for media and the laptop. The page itself is companion.html.

Off until you click "Show QR" in the HUD. Every request needs the secret key in the address (scan the QR
code to pair), only devices on your own network are answered, and after 5 wrong keys a device is locked
out for 15 minutes (30 wrong keys from anywhere close the companion until JOEL restarts). Anything risky a
phone asks for still needs your approval on the computer.
"""

import json
import secrets
import socket
import ipaddress
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from pathlib import Path

import config
import features

PAGE_FILE = Path(__file__).resolve().parent / "companion.html"   # the phone page (edit it like any web page)
ICON_FILE = Path(__file__).resolve().parent / "data" / "joel.png"
PRESET_COLOURS = {"violet": "#9b8aff", "arc": "#38c6ff", "iron": "#ff5a45", "frost": "#cfe9ff", "matrix": "#2bff88",
                  "stealth": "#a48bff"}
# Buttons on the phone that don't go through the AI (all harmless; anything risky still asks on the laptop).
ACTIONS = {"talk", "stop", "mini", "desk", "focus", "mic", "voice", "camera", "habit_check", "cancel_reminder"}


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def start(joel):
    PORT = getattr(config, "COMPANION_PORT", 8765)
    code = features.load_setting("companion_code")
    if not code:
        code = secrets.token_urlsafe(9)
        features.save_setting("companion_code", code)

    failures, locked, total = {}, {}, [0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _deny(self, code_, text):
            self.send_response(code_)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())
            return False

        def _local(self):
            try:
                address = ipaddress.ip_address(self.client_address[0])
                return address.is_private or address.is_loopback or address.is_link_local
            except ValueError:
                return False

        def _authorised(self):
            ip = self.client_address[0]
            if not self._local():
                return self._deny(403, "Only devices on your own network can use JOEL.")
            if locked.get(ip, 0) > time.time() or total[0] >= 30:
                return self._deny(429, "Too many wrong keys - try again later.")
            given = parse_qs(urlparse(self.path).query).get("code", [""])[0][:100]
            if not secrets.compare_digest(given.encode(), code.encode()):
                failures[ip] = failures.get(ip, 0) + 1
                total[0] += 1
                if failures[ip] >= 5:
                    locked[ip], failures[ip] = time.time() + 900, 0
                    print(f"[companion] Locked out {ip} for 15 minutes after 5 wrong keys.")
                if total[0] >= 30:
                    print("[companion] Too many wrong keys - phone access is closed until JOEL restarts.")
                return self._deny(403, "Wrong or missing key. Scan the QR code in JOEL's HUD.")
            failures.pop(ip, None)
            return True

        def _send(self, body, kind="application/json"):
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if urlparse(self.path).path == "/icon.png" and self._local():  # home-screen icon (no secrets in it)
                try:
                    data = ICON_FILE.read_bytes()
                except OSError:
                    return self._deny(404, "No icon.")
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if not self._authorised():
                return
            path = urlparse(self.path).path
            if path == "/api/state":
                self._send(json.dumps(state(), default=str))
            elif path == "/api/log":  # older pages
                self._send(json.dumps({"state": joel.state, "lines": list(joel.recent)[-30:]}))
            elif path == "/manifest.json":
                self._send(json.dumps({"name": "JOEL", "short_name": "JOEL", "display": "standalone",
                                       "background_color": "#0b0a17", "theme_color": "#0b0a17",
                                       "start_url": f"/?code={code}",
                                       "icons": [{"src": "/icon.png", "sizes": "192x192", "type": "image/png"}]}),
                           "application/manifest+json")
            else:
                self._send(PAGE_FILE.read_text(encoding="utf-8"), "text/html")

        def do_POST(self):
            path = urlparse(self.path).path
            if not self._authorised() or path not in ("/api/command", "/api/action"):
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = 0
            if length > 4000:
                self._deny(413, "Too long.")
                return
            length = max(0, length)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                body = body if isinstance(body, dict) else {}
            except ValueError:
                body = {}
            if path == "/api/action":
                name = str(body.get("name", ""))
                if name in ACTIONS:
                    print(f"[companion] Phone button: {name}")
                    threading.Thread(target=action, args=(name, body.get("value")), daemon=True).start()
                self._send(json.dumps({"ok": name in ACTIONS}))
                return
            text = str(body.get("text", ""))[:500]
            if text.strip():
                print(f"[companion] Phone: {text[:120]}")
                joel.type_command(text)
            self._send(json.dumps({"ok": True}))

    stats_box = {"stats": None, "at": 0, "data": {}}

    def state():
        """Everything the phone page shows, in one small reply."""
        import lifestyle
        now = time.time()
        if now - stats_box["at"] > 4:
            stats_box["at"] = now
            try:
                stats_box["stats"] = stats_box["stats"] or features.SystemStats()
                s = stats_box["stats"]
                s.update()
                stats_box["data"] = {"cpu": s.cpu, "battery": s.battery, "charging": s.charging}
            except Exception:
                stats_box["data"] = {}
        info = dict(getattr(joel, "last_info", {}) or {})
        theme = str(features.load_setting("theme", getattr(config, "THEME", "violet")))
        return {"state": joel.state, "lines": list(joel.recent)[-40:],
                "reminders": features.upcoming()[:8], "habits": lifestyle.habits_overview(),
                "focus": lifestyle.focus_status(), "stats": stats_box["data"],
                "info": {"weather": info.get("weather"), "city": info.get("city") or getattr(config, "CITY", ""),
                         "mic": not getattr(joel, "mic_off", False),
                         "voice": not getattr(getattr(joel, "voice", None), "muted", False),
                         "camera": bool(getattr(config, "CAMERA_ENABLED", False))},
                "accent": PRESET_COLOURS.get(theme, theme)}

    def action(name, value):
        try:
            if name == "talk":
                joel.wake()
            elif name == "stop":
                joel.interrupt()
            elif name == "mini":
                joel.emit("mini", "toggle")  # the HUD flips between full and mini
            elif name == "desk":
                joel.emit("desk", True)
            elif name == "camera":
                joel.set_camera_access(bool(value))
            elif name == "cancel_reminder":
                features.cancel_reminder(str(value or "")[:200])
            elif name in ("focus", "mic", "voice"):
                joel.hud_action(name, {"text": value})
            elif name == "habit_check":
                joel.hud_action("habit_check", {"text": str(value or "")[:80]})
        except Exception as error:
            print(f"[companion] {name}: {error}")

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{local_ip()}:{PORT}/?code={code}"
    print(f"[companion] Phone access is on at http://{local_ip()}:{PORT} (scan the QR code in the HUD to pair).")
    return url
