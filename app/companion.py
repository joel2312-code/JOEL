"""
Phone companion: a web app on your home Wi-Fi so you can use JOEL from your phone - chat, today's weather and
reminders, focus mode, habit streaks and a remote for media and the laptop. The page itself is companion.html.

Off until you click "Show QR" in the HUD (or on by itself at home, see below). Every request needs the secret key in the address (scan the QR
code to pair), only devices on your own network are answered, and after 5 wrong keys a device is locked
out for 15 minutes (30 wrong keys from anywhere close the companion until JOEL restarts). Anything risky a
phone asks for still needs your approval on the computer.

The page is plain HTTP, so on a shared network (school, cafe, hotel) someone could read the key. To keep that
risk small:
- the companion switches itself off after COMPANION_IDLE_MINUTES with no phone using it (config.py, 0 = never);
- the key changes every COMPANION_KEY_DAYS days (re-scan the QR code), and
- the key changes as soon as you show the QR code on a different network than the one you paired on, so a key
  seen on someone else's Wi-Fi never works at home - and the HUD warns you that you're not on your usual network.

At home it can stay on by itself (COMPANION_AUTOSTART in config.py): when JOEL starts on the network your phone was
paired on, phone access turns on without Show QR and doesn't switch off when idle, so the JOEL phone app just
connects. If the computer then leaves that network, phone access switches off. On any other network nothing
starts on its own.
"""

import json
import re
import secrets
import socket
import ipaddress
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from pathlib import Path

import config
import errlog
import features

PAGE_FILE = Path(__file__).resolve().parent / "companion.html"   # the phone page (edit it like any web page)
ICON_FILE = Path(__file__).resolve().parent.parent / "data" / "joel.png"
PRESET_COLOURS = {"cosmos": "#8ea6ff", "orchid": "#ff3ea5", "ember": "#ff3b30", "copper": "#ff9447", "citrus": "#c4ee37", "moss": "#7ed48a",
                  "lagoon": "#2fdcc6", "arctic": "#d2ecff", "cobalt": "#6391ff", "plum": "#b698ff", "mono": "#f0f0f2",
                  "paper": "#d8371b", "sand": "#b3431b"}
VOICE_TEXT_LIMIT = 1500
WAIT_SECONDS = 20         # the phone app keeps one request open this long, answered the moment anything changes   # longest reply the phone app can ask to hear in JOEL's voice at once
# Buttons on the phone that don't go through the AI (all harmless; anything risky still asks on the laptop).
ACTIONS = {"talk", "stop", "mini", "desk", "focus", "mic", "voice", "camera", "habit_check", "cancel_reminder", "brain",
           "neural"}


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


_running = {"server": None, "url": None, "last_used": 0.0, "note": "", "stay_on": False, "network": None}
_running_lock = threading.Lock()
_last_action = None


def this_network(ip=None):
    """The local network this computer is on, e.g. '192.168.1.0/24' (None when offline)."""
    ip = ip or local_ip()
    if ip.startswith("127."):
        return None
    try:
        return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    except ValueError:
        return None


def pairing_code(network, now=None):
    """The secret key for the phone, and a note for the HUD. A new key is made when there is none yet, when
    the old one is older than COMPANION_KEY_DAYS, or when this is a different network from the paired one."""
    now = now or time.time()
    code = features.load_setting("companion_code")
    made = float(features.load_setting("companion_code_made", 0) or 0)
    paired_on = features.load_setting("companion_network")
    max_days = float(getattr(config, "COMPANION_KEY_DAYS", 30) or 0)
    note = ""
    if code and paired_on and network and paired_on != network:
        code = None
        note = ("You're on a different network from the one your phone was paired on, so I've made a new key - "
                "scan the QR code again. On a shared network (school, cafe, hotel) others on the Wi-Fi could "
                "see what the phone sends, so only use the companion there if you need to.")
    elif code and max_days and made and now - made > max_days * 86400:
        code = None
        note = "The phone key was more than {:g} days old, so I've made a new one - scan the QR code again.".format(
            max_days)
    if not code:
        code = secrets.token_urlsafe(9)
        features.save_setting("companion_code", code)
        features.save_setting("companion_code_made", now)
    elif not made:
        features.save_setting("companion_code_made", now)  # keys from older versions start their clock now
    if network:
        features.save_setting("companion_network", network)
    return code, note


def note():
    """A message for the HUD's phone window ('' when there's nothing to say)."""
    return _running["note"]


def running():
    return _running["server"] is not None


def stop(reason=""):
    with _running_lock:
        server, _running["server"], _running["url"] = _running["server"], None, None
    if server:
        server.shutdown()
        server.server_close()
        print(f"[companion] Phone access is off{' - ' + reason if reason else ''}.")


def _watch_idle(server):
    """Switch the companion off when no phone has used it for COMPANION_IDLE_MINUTES - or, when it was started
    automatically at home, when the computer leaves the home network."""
    while _running["server"] is server:
        if _running["stay_on"]:
            if this_network() != _running["network"]:
                stop("this computer left the network your phone was paired on")
                return
            time.sleep(30)
            continue
        minutes = float(getattr(config, "COMPANION_IDLE_MINUTES", 60) or 0)
        if minutes and time.time() - _running["last_used"] > minutes * 60:
            stop(f"no phone used it for {minutes:g} minutes (click Show QR in the HUD to turn it back on)")
            return
        time.sleep(30)


def start(joel, stay_on=False):
    """Start the phone companion (or keep the running one) and return its address for the QR code.
    stay_on: started automatically at home - keep running while the computer stays on this network."""
    with _running_lock:
        if _running["server"] is not None:
            _running["last_used"] = time.time()
            return _running["url"]
        ip = local_ip()
        network = this_network(ip)
        code, _running["note"] = pairing_code(network)
        server = _serve(joel, code)
        _running.update(server=server, last_used=time.time(), stay_on=bool(stay_on and network), network=network,
                        url=f"http://{ip}:{server.server_address[1]}/?code={code}")
    threading.Thread(target=_watch_idle, args=(server,), daemon=True).start()
    print(f"[companion] Phone access is on at http://{ip}:{server.server_address[1]} "
          "(scan the QR code in the HUD to pair).")
    if _running["note"]:
        print(f"[companion] {_running['note']}")
    return _running["url"]


def clean_neural(value):
    """The neural graph's look from the phone, with only the settings the HUD knows, in the ranges its sliders have."""
    if not isinstance(value, dict):
        return None

    def number(name, low, high):
        v = value.get(name, 1)
        return min(high, max(low, float(v))) if isinstance(v, (int, float)) and v == v else 1

    def names(items):
        return [str(n)[:10] for n in items if isinstance(n, str)][:40] if isinstance(items, list) else []

    look = {"layout": value.get("layout") if value.get("layout") in ("ring", "orbit", "web", "stars") else "ring",
            "colours": "spectrum" if value.get("colours") == "spectrum" else "accent",
            "ambient": number("ambient", 0, 3), "speed": number("speed", 0.3, 3), "size": number("size", 0.6, 2),
            "hidden": names(value.get("hidden")), "custom": [], "pos": {}}
    for name, normal in (("labels", True), ("links", True), ("dust", True), ("trails", False), ("cascade", False)):
        look[name] = bool(value.get(name, normal))
    custom = value.get("custom")
    for node in (custom if isinstance(custom, list) else [])[:12]:
        name = re.sub(r"[^A-Z0-9 _-]", "", str(node.get("name", "")).upper())[:10].strip() if isinstance(node, dict) else ""
        words = str(node.get("words", ""))[:80].strip() if name else ""
        if name and words:
            look["custom"].append({"name": name, "words": words})
    places = value.get("pos")
    for name, place in list(places.items() if isinstance(places, dict) else [])[:40]:
        if isinstance(place, list) and len(place) == 2 and all(isinstance(v, (int, float)) and abs(v) <= 2 for v in place):
            look["pos"][str(name)[:10]] = [round(v, 3) for v in place]
    return look


def neural_look():
    saved = features.load_setting("hud_ui")
    return saved.get("neural") if isinstance(saved, dict) else None


def save_neural(joel, value):
    """The phone changed the graph's look: keep it with the HUD's settings and show it in the HUD straight away."""
    look = clean_neural(value)
    if look is None:
        return
    saved = features.load_setting("hud_ui")
    features.save_setting("hud_ui", {**(saved if isinstance(saved, dict) else {}), "neural": look})
    joel.emit("neural", look)


def app_link(url):
    """The same address as a joel:// link for the QR code. The JOEL phone app opens those; a browser doesn't."""
    return "joel" + url[4:] if url and url.startswith("http://") else url


def voice_audio(text):
    """JOEL's own neural voice (config.NEURAL_VOICE, e.g. British male Ryan) as MP3 bytes, for the phone app to
    play, so the phone sounds like JOEL on the computer. Needs edge-tts and the internet; raises otherwise."""
    import asyncio
    import edge_tts
    voice = getattr(config, "NEURAL_VOICE", "en-GB-RyanNeural")
    pitch = getattr(config, "NEURAL_PITCH", "+0Hz")
    rate = getattr(config, "NEURAL_RATE", "+0%")

    async def run():
        audio = bytearray()
        async for chunk in edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    data = asyncio.run(run())
    if not data:
        raise RuntimeError("no audio came back")
    return data


def autostart(joel):
    """At start-up: turn phone access on by itself, but only on the network the phone was paired on (home), with
    the key the phone already has. Returns the address, or None when it stays off (see COMPANION_AUTOSTART)."""
    if not getattr(config, "COMPANION_AUTOSTART", True):
        return None
    paired_on = features.load_setting("companion_network")
    if not (paired_on and features.load_setting("companion_code") and this_network() == paired_on):
        return None
    return start(joel, stay_on=True)


def _serve(joel, code):
    PORT = getattr(config, "COMPANION_PORT", 8765)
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
            _running["last_used"] = time.time()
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
                wait = parse_qs(urlparse(self.path).query).get("wait", [""])[0]
                changed = getattr(joel, "phone_changed", None)
                if wait and changed is not None:  # the app already has this version: answer when there's news
                    with changed:
                        changed.wait_for(lambda: str(getattr(joel, "phone_version", 0)) != wait, timeout=WAIT_SECONDS)
                self._send(json.dumps(state(), default=str))
            elif path == "/api/log":  # older pages
                self._send(json.dumps({"state": joel.state, "lines": list(joel.recent)[-30:]}))
            elif path == "/manifest.json":
                self._send(json.dumps({"name": "JOEL", "short_name": "JOEL", "display": "standalone",
                                       "background_color": "#0b0a17", "theme_color": "#0b0a17",
                                       "start_url": f"/?code={code}",
                                       "icons": [{"src": "/icon.png", "sizes": "256x256", "type": "image/png"}]}),
                           "application/manifest+json")
            else:
                self._send(PAGE_FILE.read_text(encoding="utf-8"), "text/html")

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                length = max(0, int(self.headers.get("Content-Length", 0)))
            except ValueError:
                length = 0
            if length > 4000:
                self._deny(413, "Too long.")
                return
            try:  # read it all before any refusal: closing early makes Windows drop the answer on its way to the phone
                self.connection.settimeout(10)
                raw = self.rfile.read(length)
                self.connection.settimeout(None)
            except OSError:
                self.close_connection = True
                return
            if not self._authorised() or path not in ("/api/command", "/api/action", "/api/voice"):
                return
            try:
                body = json.loads(raw or b"{}")
                body = body if isinstance(body, dict) else {}
            except ValueError:
                body = {}
            if path == "/api/voice":  # the phone app wants a reply read in JOEL's voice
                text = " ".join(str(body.get("text", "")).split())[:VOICE_TEXT_LIMIT]
                if not text:
                    self._deny(400, "No text.")
                    return
                try:
                    audio = voice_audio(text)
                except Exception as error:
                    errlog.note("companion.voice", error)
                    self._deny(503, "JOEL's voice isn't available right now.")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(audio)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(audio)
                return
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
            except Exception as _err:
                errlog.note('companion._serve.state', _err)
                stats_box["data"] = {}
        info = dict(getattr(joel, "last_info", {}) or {})
        brain = {}
        try:  # which AI JOEL is using, and the ones the phone may switch to (providers with a saved key)
            full = joel.brain_info() if hasattr(joel, "brain_info") else {}
            brain = {k: full.get(k) for k in ("brain", "brains", "brain_id", "brain_pinned")}
        except Exception as error:
            errlog.note("companion.brain", error)
        theme = str(features.load_setting("theme", getattr(config, "THEME", "ember")))
        return {"version": getattr(joel, "phone_version", 0), "state": joel.state, "lines": list(joel.recent)[-40:],
                "reminders": features.upcoming()[:8], "habits": lifestyle.habits_overview(),
                "focus": lifestyle.focus_status(), "stats": stats_box["data"],
                "info": {"weather": info.get("weather"), "city": info.get("city") or getattr(config, "CITY", ""),
                         "mic": not getattr(joel, "mic_off", False),
                         "voice": not getattr(getattr(joel, "voice", None), "muted", False),
                         "camera": bool(getattr(config, "CAMERA_ENABLED", False))},
                "accent": PRESET_COLOURS.get(theme, theme), "brain": brain,
                "tools": [[round(t, 1), name] for t, name in list(getattr(joel, "phone_tools", []))],
                "neural": neural_look(),
                "notes": [[round(t, 1), text] for t, text in list(getattr(joel, "phone_notes", []))[-5:]]}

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
            elif name == "neural":
                save_neural(joel, value)
            elif name == "brain":  # only a provider JOEL already has a key for; tested before switching
                wanted = str(value or "")
                allowed = {b.get("id") for b in (joel.brain_info().get("brains") or [])} | {"auto"}
                if wanted in allowed:
                    joel.switch_after_test(wanted)
        except Exception as error:
            print(f"[companion] {name}: {error}")

    global _last_action
    _last_action = action   # for the tests

    class Server(ThreadingHTTPServer):
        allow_reuse_address = True  # so it can start again straight after switching off
        daemon_threads = True

    server = Server(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
