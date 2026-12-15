"""
Phone companion: a tiny web page on your home Wi-Fi so you can send JOEL commands from your phone.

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

import config
import features

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>J.O.E.L.</title>
<style>
body{margin:0;background:#03070d;color:#bfeaff;font-family:Consolas,Menlo,monospace;display:flex;flex-direction:column;height:100vh}
header{padding:14px 16px;border-bottom:1px solid #1fb6ff55;color:#1fb6ff;letter-spacing:4px;font-weight:bold}
#log{flex:1;overflow-y:auto;padding:12px 16px}
.you{color:#7fa8c4;margin:10px 0 2px}.joel{color:#bfeaff;margin:2px 0 10px}
.label{font-size:11px;color:#1fb6ff;letter-spacing:1px}
form{display:flex;gap:8px;padding:12px;border-top:1px solid #1fb6ff55}
input{flex:1;background:#06111c;border:1px solid #1fb6ff88;color:#bfeaff;padding:12px;font:inherit;border-radius:6px}
button{background:#1fb6ff;color:#03070d;border:0;padding:0 18px;font:inherit;font-weight:bold;border-radius:6px}
.chips{display:flex;gap:6px;flex-wrap:wrap;padding:0 12px 10px}
.chips button{background:#06111c;color:#1fb6ff;border:1px solid #1fb6ff55;padding:8px 10px;font-size:13px}
</style></head><body>
<header>J.O.E.L. &middot; <span id="state">online</span></header>
<div id="log"></div>
<div class="chips">
<button onclick="send('pause')">&#9208; Pause</button><button onclick="send('next song')">&#9197; Next</button>
<button onclick="send('turn it up')">&#128266; Up</button><button onclick="send('turn it down')">&#128265; Down</button>
<button onclick="send('lock my laptop')">&#128274; Lock</button><button onclick="send('good morning')">&#9728; Briefing</button>
</div>
<form onsubmit="event.preventDefault();send(document.getElementById('t').value);document.getElementById('t').value=''">
<input id="t" placeholder="Tell JOEL something..." autocomplete="off"><button>Send</button></form>
<script>
const code=new URLSearchParams(location.search).get('code');
async function send(text){if(!text.trim())return;await fetch('/api/command?code='+code,{method:'POST',body:JSON.stringify({text})});setTimeout(refresh,300)}
async function refresh(){try{const r=await fetch('/api/log?code='+code);const d=await r.json();
document.getElementById('state').textContent=d.state||'online';
const log=document.getElementById('log');const atEnd=log.scrollTop+log.clientHeight>=log.scrollHeight-20;
log.innerHTML=d.lines.map(l=>`<div class="${l[0]}"><div class="label">${l[0]=='you'?'YOU':'JOEL'}</div>${l[1].replace(/</g,'&lt;')}</div>`).join('');
if(atEnd)log.scrollTop=log.scrollHeight}catch(e){document.getElementById('state').textContent='offline'}}
refresh();setInterval(refresh,1500);
</script></body></html>"""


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

        def _authorised(self):
            ip = self.client_address[0]
            try:
                address = ipaddress.ip_address(ip)
                local = address.is_private or address.is_loopback or address.is_link_local
            except ValueError:
                local = False
            if not local:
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
            if not self._authorised():
                return
            path = urlparse(self.path).path
            if path == "/api/log":
                self._send(json.dumps({"state": joel.state, "lines": list(joel.recent)[-30:]}))
            else:
                self._send(PAGE, "text/html")

        def do_POST(self):
            if not self._authorised() or urlparse(self.path).path != "/api/command":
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
                text = str(json.loads(self.rfile.read(length) or b"{}").get("text", ""))[:500]
            except ValueError:
                text = ""
            if text.strip():
                print(f"[companion] Phone: {text[:120]}")
                joel.type_command(text)
            self._send(json.dumps({"ok": True}))

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{local_ip()}:{PORT}/?code={code}"
    print(f"[companion] Phone access is on at http://{local_ip()}:{PORT} (scan the QR code in the HUD to pair).")
    return url
