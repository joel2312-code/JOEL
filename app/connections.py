"""
The accounts JOEL is connected to: any number of mailboxes and calendars, added and removed in the HUD (Accounts).

  Mail       Gmail, iCloud, Yahoo or any IMAP mailbox, with an app password (never your normal password)
  Outlook    mail and calendars through Microsoft's own sign-in page; JOEL never sees your password
  Calendars  Google (its private link), iCloud and other CalDAV servers, or any .ics link

Everything is kept in data/accounts.json on this computer and is never part of a backup. On Windows the passwords and
tokens in it are encrypted for your Windows account (DPAPI); elsewhere only your user can read the file.
"""

import base64
import datetime
import hashlib
import html
import imaplib
import json
import os
import platform
import re
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import config
import errlog

BASE = Path(__file__).resolve().parent.parent
FILE = BASE / "data" / "accounts.json"
WINDOWS = platform.system() == "Windows"
MAX_BYTES = 20_000_000
_lock = threading.RLock()

MAIL = {  # imap host, smtp host, smtp port (465 = TLS from the start, 587 = STARTTLS)
    "gmail": ("Gmail", "imap.gmail.com", "smtp.gmail.com", 465),
    "icloud": ("iCloud Mail", "imap.mail.me.com", "smtp.mail.me.com", 587),
    "yahoo": ("Yahoo Mail", "imap.mail.yahoo.com", "smtp.mail.yahoo.com", 465),
    "imap": ("Mail", "", "", 465),
}
CALENDARS = {"google": "Google Calendar", "icloud": "iCloud Calendar", "outlook": "Outlook Calendar", "ics": "Calendar",
             "caldav": "Calendar"}
PAGES = {  # the only pages the HUD's "Open" buttons can open
    "gmail": "https://myaccount.google.com/apppasswords", "icloud": "https://account.apple.com/account/manage",
    "yahoo": "https://login.yahoo.com/account/security", "google": "https://calendar.google.com/calendar/u/0/r/settings",
    "outlook_ics": "https://outlook.live.com/calendar/0/options/calendar/SharedCalendars",
    "microsoft_app": "https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade",
}


class ConnectError(RuntimeError):
    """Something the user can act on; the text is shown as it is."""


# ------------------------------------------------------------------ keeping secrets
def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]
    buffer = ctypes.create_string_buffer(data, len(data))
    source, out = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    call = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):  # 1 = never show a prompt
        raise OSError("Windows couldn't protect the saved sign-in")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def _lock_up(text):
    return "dpapi:" + base64.b64encode(_dpapi(text.encode(), True)).decode() if WINDOWS else "plain:" + text


def secret(account):
    kind, _, value = str(account.get("secret", "")).partition(":")
    if kind != "dpapi":
        return value
    try:
        return _dpapi(base64.b64decode(value), False).decode()
    except (OSError, ValueError):
        raise ConnectError(f"The saved sign-in for {account.get('address') or account.get('label')} can't be opened on "
                           "this computer. Remove it in Accounts and connect it again.")


def _read():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = FILE.with_suffix(".tmp")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    temporary.replace(FILE)


def _bring_in_old(data):
    """Accounts set up the old way (connect_accounts, in .env) move into the list, once per change."""
    seen, changed = data.setdefault("from_env", {}), False
    address, password = os.environ.get("GMAIL_ADDRESS", "").strip(), os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    link = os.environ.get("OUTLOOK_CALENDAR_ICS", "").strip()
    for key, value, entry in (
            ("gmail", address and password and address + password,
             {"type": "mail", "provider": "gmail", "label": "Gmail", "address": address}),
            ("calendar", link, {"type": "ics", "provider": "outlook", "label": "Outlook Calendar", "address": ""})):
        mark = hashlib.sha256(value.encode()).hexdigest()[:16] if value else ""
        if not mark or seen.get(key) == mark:
            continue
        seen[key] = mark
        items = data.setdefault("accounts", [])
        items[:] = [a for a in items if a.get("env") != key and not (address and key == "gmail" and a.get("address") == address)]
        items.append(dict(entry, id=secrets.token_hex(4), env=key, secret=_lock_up(password if key == "gmail" else link)))
        changed = True
    return changed


def accounts(kind=None):
    """Every connected account, or only those that have "mail" or a "calendar"."""
    with _lock:
        data = _read()
        if _bring_in_old(data):
            _write(data)
    items = data.get("accounts", [])
    if kind == "mail":
        return [a for a in items if a["type"] in ("mail", "microsoft")]
    if kind == "calendar":
        return [a for a in items if a["type"] in ("ics", "caldav", "microsoft")]
    return items


def public():
    """The list for the HUD: never any passwords, links or tokens."""
    return {"accounts": [{"id": a["id"], "type": a["type"], "provider": a["provider"], "label": a["label"],
                          "address": a.get("address", ""), "problem": _problems.get(a["id"], ""),
                          "calendars": [c["name"] for c in a.get("calendars", [])]} for a in accounts()],
            "microsoft": bool(client_id())}


def _add(entry, value):
    entry = dict(entry, id=secrets.token_hex(4), secret=_lock_up(value))
    with _lock:
        data = _read()
        items = data.setdefault("accounts", [])
        # connecting the same account again replaces it
        items[:] = [a for a in items if not (a["type"] == entry["type"] and a.get("address", "").lower() == entry["address"].lower()
                                             and (entry["address"] or a.get("label") == entry["label"]))]
        items.append(entry)
        _write(data)
    _cache.clear()
    return entry


def _update(account_id, **changes):
    with _lock:
        data = _read()
        for a in data.get("accounts", []):
            if a["id"] == account_id:
                a.update(changes)
        _write(data)


def remove(account_id):
    with _lock:
        data = _read()
        data["accounts"] = [a for a in data.get("accounts", []) if a["id"] != account_id]
        _write(data)
    _cache.clear()
    _problems.pop(account_id, None)
    _tokens.pop(account_id, None)


_cache, _problems, _tokens = {}, {}, {}


def note_problem(account, error=None):
    """Remember what's wrong with an account (shown beside it in the HUD), or that it works again."""
    if error is None:
        _problems.pop(account["id"], None)
    else:
        _problems[account["id"]] = str(error)[:200]


# ------------------------------------------------------------------ mail with an app password (IMAP)
def imap(account, password=None):
    """An open, signed-in IMAP connection."""
    password = secret(account) if password is None else password
    box = imaplib.IMAP4_SSL(account["imap"] if account["provider"] == "imap" else MAIL[account["provider"]][1], 993,
                            ssl_context=ssl.create_default_context(), timeout=20)
    names = [account["address"]] + ([account["address"].split("@")[0]] if account["provider"] == "icloud" else [])
    for name in names:
        try:
            box.login(name, password)
            return box
        except imaplib.IMAP4.error:
            continue
        except UnicodeEncodeError:
            break
    try:
        box.logout()
    except Exception as _err:
        errlog.note("connections.imap", _err)
    raise ConnectError(f"{MAIL[account['provider']][0]} didn't accept that sign-in. Check the address and the app password.")


def connect_mail(provider, address, password, imap_host="", smtp_host=""):
    address = str(address or "").strip()
    password = str(password or "").strip()
    if provider not in MAIL:
        raise ConnectError("I don't know that mail service.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
        raise ConnectError("That doesn't look like a full email address.")
    if re.search(r"@(outlook|hotmail|live|msn)\.", address, re.I):
        raise ConnectError("Microsoft no longer lets apps use a password for Outlook. Choose Outlook and sign in there.")
    if provider != "imap":
        password = password.replace(" ", "")  # app passwords are shown in groups of four
    if not password:
        raise ConnectError("Paste the app password too.")
    entry = {"type": "mail", "provider": provider, "label": MAIL[provider][0], "address": address}
    if provider == "imap":
        for host in (imap_host, smtp_host):
            if not re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", str(host or "").strip()):
                raise ConnectError("Fill in both server names, like imap.example.com and smtp.example.com.")
        entry.update(imap=imap_host.strip(), smtp=smtp_host.strip(), label=address.split("@")[1])
    try:
        imap(entry, password).logout()
    except OSError as error:
        raise ConnectError(f"Couldn't reach the mail server ({error}).")
    return _add(entry, password)


# ------------------------------------------------------------------ the web, carefully
def _same_site(a, b):
    a, b = a.split("."), b.split(".")
    size = 3 if len(a) > 2 and a[-2] in ("co", "com", "org", "net", "gov", "ac", "edu") else 2  # example.co.uk
    return a == b or a[-size:] == b[-size:]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_plain_opener = urllib.request.build_opener(_NoRedirect)


def _web(url, method="GET", body=None, headers=None, login=None):
    """One HTTPS request. A sign-in is only ever sent on to the same site it was meant for."""
    first = urllib.parse.urlsplit(url).hostname or ""
    for _ in range(6):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" and not (parts.hostname == "127.0.0.1" and os.environ.get("JOEL_TEST")):
            raise ConnectError("That address isn't secure. It has to start with https://")
        request = urllib.request.Request(url, data=body, method=method, headers=dict({"User-Agent": "JOEL-assistant"}, **(headers or {})))
        if login and _same_site(parts.hostname or "", first):
            request.add_header("Authorization", "Basic " + base64.b64encode(":".join(login).encode()).decode())
        try:
            with _plain_opener.open(request, timeout=30) as response:
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ConnectError("That calendar is too big for me to read.")
                return data, url
        except urllib.error.HTTPError as error:
            if error.code in (301, 302, 307, 308) and error.headers.get("Location"):
                url = urllib.parse.urljoin(url, error.headers["Location"])
                continue
            raise
    raise ConnectError("That address keeps sending me somewhere else.")


# ------------------------------------------------------------------ calendars by link (.ics)
def _ical():
    try:
        import icalendar
        import recurring_ical_events
        return icalendar, recurring_ical_events
    except ImportError:
        raise ConnectError("Calendar support is missing. Run the JOEL installer again to add it.")


def _ics(account, link=None):
    key = ("ics", account.get("id"))
    if link is None and key in _cache and time.time() - _cache[key][0] < 600:
        return _cache[key][1]
    icalendar, _ = _ical()
    url = re.sub(r"^webcals?://", "https://", link or secret(account), flags=re.I)
    try:
        data = icalendar.Calendar.from_ical(_web(url)[0])
    except urllib.error.HTTPError as error:
        raise ConnectError(f"That calendar link didn't work (error {error.code}). Copy it again.")
    except OSError as error:
        raise ConnectError(f"Couldn't reach the calendar ({getattr(error, 'reason', error)}).")
    except ValueError:
        raise ConnectError("That link opens a web page, not a calendar. Copy the one that ends in .ics")
    if link is None:
        _cache[key] = (time.time(), data)
    return data


def connect_ics(provider, name, link):
    link = str(link or "").strip()
    if not re.match(r"(https|webcals?)://", link, re.I):
        raise ConnectError("Paste the whole calendar link. It starts with https:// or webcal://")
    if provider not in CALENDARS:
        provider = "ics"
    data = _ics({}, link)
    label = str(name or "").strip()[:40] or str(data.get("X-WR-CALNAME", "") or "")[:40] or CALENDARS[provider]
    return _add({"type": "ics", "provider": provider, "label": label, "address": ""}, link)


# ------------------------------------------------------------------ calendars by sign-in (CalDAV: iCloud, Fastmail, Nextcloud...)
DAV, CAL = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"


def _dav(url, method, body, login, depth="0"):
    try:
        data, url = _web(url, method, ('<?xml version="1.0" encoding="utf-8"?>' + body).encode(),
                         {"Content-Type": "application/xml; charset=utf-8", "Depth": depth}, login)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise ConnectError("The calendar server didn't accept that sign-in. Check the address and the app password.")
        raise ConnectError(f"The calendar server answered with error {error.code}.")
    except OSError as error:
        raise ConnectError(f"Couldn't reach the calendar server ({getattr(error, 'reason', error)}).")
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
        raise ConnectError("That address isn't a calendar server.")
    try:
        return ET.fromstring(data), url
    except ET.ParseError:
        raise ConnectError("That address isn't a calendar server.")


def _href(root, url, path):
    node = root.find(f".//{path}/{DAV}href")
    return urllib.parse.urljoin(url, node.text.strip()) if node is not None and node.text else None


def _find_calendars(server, login):
    find = '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>%s</d:prop></d:propfind>'
    root, url = _dav(server, "PROPFIND", find % "<d:current-user-principal/>", login)
    principal = _href(root, url, f"{DAV}current-user-principal") or url
    root, url = _dav(principal, "PROPFIND", find % "<c:calendar-home-set/>", login)
    home = _href(root, url, f"{CAL}calendar-home-set") or principal
    root, url = _dav(home, "PROPFIND", find % "<d:resourcetype/><d:displayname/><c:supported-calendar-component-set/>", login, "1")
    found = []
    for item in root.iter(f"{DAV}response"):
        kinds = [c.get("name") for c in item.iter(f"{CAL}comp")]
        if item.find(f".//{DAV}resourcetype/{CAL}calendar") is None or (kinds and "VEVENT" not in kinds):
            continue
        address = urllib.parse.urljoin(url, (item.findtext(f"{DAV}href") or "").strip())
        found.append({"url": address, "name": (item.findtext(f".//{DAV}displayname") or "Calendar")[:60]})
    return found


def connect_caldav(provider, address, password, server=""):
    address, password = str(address or "").strip(), str(password or "").strip()
    if provider == "icloud":
        server, password = "https://caldav.icloud.com/", password.replace(" ", "")
    elif not re.match(r"https://", str(server or "").strip()):
        raise ConnectError("Paste the calendar server's address. It starts with https://")
    if not address or not password:
        raise ConnectError("Fill in both the user name and the password.")
    found = _find_calendars(server.strip(), (address, password))
    if not found:
        raise ConnectError("I signed in, but there are no calendars there.")
    return _add({"type": "caldav", "provider": "icloud" if provider == "icloud" else "caldav",
                 "label": CALENDARS.get(provider, "Calendar"), "address": address, "calendars": found}, password)


def _caldav_events(account, start, end):
    icalendar, recurring = _ical()
    key = ("caldav", account["id"], start, end)
    if key in _cache and time.time() - _cache[key][0] < 600:
        return _cache[key][1]
    login, found = (account["address"], secret(account)), []
    span = [(d if isinstance(d, datetime.datetime) else datetime.datetime.combine(d, datetime.time())).astimezone(
        datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") for d in (start, end)]
    body = ('<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><c:calendar-data/></d:prop>'
            '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
            f'<c:time-range start="{span[0]}" end="{span[1]}"/></c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')
    for calendar in account.get("calendars", []):
        root, _ = _dav(calendar["url"], "REPORT", body, login, "1")
        for node in root.iter(f"{CAL}calendar-data"):
            try:
                found += [(e, calendar["name"]) for e in recurring.of(icalendar.Calendar.from_ical(node.text or "")).between(start, end)]
            except ValueError as _err:
                errlog.note("connections._caldav_events", _err)
    _cache[key] = (time.time(), found)
    return found


# ------------------------------------------------------------------ Outlook / Microsoft 365
LOGIN = "https://login.microsoftonline.com/common/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = "offline_access User.Read Mail.Read Mail.Send Calendars.Read"


def client_id():
    """JOEL's public app ID at Microsoft. It isn't a secret; see docs/CONNECT_MICROSOFT.md for how to make one."""
    value = str(os.environ.get("MICROSOFT_CLIENT_ID") or getattr(config, "MICROSOFT_CLIENT_ID", "") or "").strip()
    return value if re.fullmatch(r"[0-9a-fA-F-]{36}", value) else ""


def _token_request(fields):
    request = urllib.request.Request(LOGIN + "/token", data=urllib.parse.urlencode(dict(fields, client_id=client_id())).encode())
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            reason = json.loads(error.read()).get("error", "")
        except ValueError:
            reason = ""
        if reason in ("invalid_grant", "interaction_required"):
            raise ConnectError("Microsoft wants you to sign in again. Remove Outlook in Accounts and connect it again.")
        raise ConnectError(f"Microsoft turned the sign-in down ({reason or error.code}).")
    except OSError as error:
        raise ConnectError(f"Couldn't reach Microsoft ({getattr(error, 'reason', error)}).")


_signing_in = threading.Lock()


def connect_microsoft(timeout=300):
    """Opens Microsoft's sign-in page in the normal browser and waits for the answer on this computer."""
    if not client_id():
        raise ConnectError("Outlook sign-in isn't switched on in this copy yet. You can still add an Outlook calendar by its link.")
    if not _signing_in.acquire(blocking=False):
        raise ConnectError("A Microsoft sign-in is already open in your browser.")
    try:
        verifier, state, answer = secrets.token_urlsafe(64), secrets.token_urlsafe(24), {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                mine = secrets.compare_digest(query.get("state", ""), state)
                if mine:
                    answer.update(query)
                good = mine and "code" in query
                text = "Outlook is connected. You can close this tab." if good else "That didn't work. Close this tab and try again."
                page = (f"<!doctype html><meta charset=utf-8><title>{html.escape(config_name())}</title><body style='background:#0e0e12;color:#eee;"
                        f"font:18px system-ui;display:grid;place-items:center;height:95vh'><p>{text}</p>").encode()
                self.send_response(200 if good else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            redirect = f"http://localhost:{server.server_address[1]}"
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            webbrowser.open(LOGIN + "/authorize?" + urllib.parse.urlencode({
                "client_id": client_id(), "response_type": "code", "redirect_uri": redirect, "response_mode": "query", "scope": SCOPES,
                "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"}))
            server.timeout, finish = 1, time.time() + timeout
            while not answer and time.time() < finish:
                server.handle_request()
        if "code" not in answer:
            raise ConnectError("You cancelled the sign-in." if answer else "The sign-in took too long. Try again.")
        token = _token_request({"grant_type": "authorization_code", "code": answer["code"], "redirect_uri": redirect,
                                "code_verifier": verifier, "scope": SCOPES})
        me = graph(None, "/me?$select=mail,userPrincipalName", token=token["access_token"])
        entry = _add({"type": "microsoft", "provider": "outlook", "label": "Outlook",
                      "address": me.get("mail") or me.get("userPrincipalName") or "Outlook"}, token["refresh_token"])
        _tokens[entry["id"]] = (time.time() + int(token.get("expires_in", 3600)) - 120, token["access_token"])
        return entry
    finally:
        _signing_in.release()


def config_name():
    return str(getattr(config, "ASSISTANT_NAME", "") or "JOEL")


def _access(account):
    with _lock:
        expires, token = _tokens.get(account["id"], (0, ""))
        if time.time() < expires:
            return token
        fresh = _token_request({"grant_type": "refresh_token", "refresh_token": secret(account), "scope": SCOPES})
        if fresh.get("refresh_token"):  # Microsoft hands out a new one each time
            account["secret"] = _lock_up(fresh["refresh_token"])
            _update(account["id"], secret=account["secret"])
        _tokens[account["id"]] = (time.time() + int(fresh.get("expires_in", 3600)) - 120, fresh["access_token"])
        return fresh["access_token"]


def graph(account, path, body=None, prefer="", token=None):
    """One Microsoft Graph call. `path` may be a full address only when Graph itself gave it (next pages)."""
    url = path if path.startswith(GRAPH + "/") else GRAPH + path
    headers = {"Authorization": "Bearer " + (token or _access(account)), "Accept": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as response:
            raw = response.read(MAX_BYTES)
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raise ConnectError(f"Outlook answered with error {error.code}.")
    except OSError as error:
        raise ConnectError(f"Couldn't reach Outlook ({getattr(error, 'reason', error)}).")


def _graph_events(account, start, end):
    key = ("graph", account["id"], start, end)
    if key in _cache and time.time() - _cache[key][0] < 300:
        return _cache[key][1]
    span = [(d if isinstance(d, datetime.datetime) else datetime.datetime.combine(d, datetime.time())).astimezone(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for d in (start, end)]
    query = urllib.parse.urlencode({"startDateTime": span[0], "endDateTime": span[1], "$top": 100,
                                    "$select": "id,subject,start,end,isAllDay,location,isCancelled"})
    found = []
    for calendar in graph(account, "/me/calendars?$select=id,name&$top=50").get("value", []):
        page = f"/me/calendars/{urllib.parse.quote(calendar['id'])}/calendarView?{query}"
        for _ in range(5):
            data = graph(account, page, prefer='outlook.timezone="UTC"')
            found += [(e, calendar.get("name", "")) for e in data.get("value", []) if not e.get("isCancelled")]
            page = data.get("@odata.nextLink", "")
            if not page:
                break
    _cache[key] = (time.time(), found)
    return found


# ------------------------------------------------------------------ every calendar at once
def _from_ical(event, name):
    here = datetime.datetime.now().astimezone().tzinfo
    begin = event.get("DTSTART").dt
    finish = event.get("DTEND").dt if event.get("DTEND") else begin
    all_day = not isinstance(begin, datetime.datetime)
    if not all_day:
        begin, finish = [d.astimezone() if d.tzinfo else d.replace(tzinfo=here) for d in
                         (begin, finish if isinstance(finish, datetime.datetime) else begin)]
    return {"title": str(event.get("SUMMARY", "(no title)")), "start": begin, "end": finish, "all_day": all_day,
            "where": str(event.get("LOCATION", "") or ""), "id": str(event.get("UID", "")) + str(begin), "calendar": name}


def _from_graph(event, name):
    def moment(part):
        return datetime.datetime.fromisoformat(part["dateTime"][:19]).replace(tzinfo=datetime.timezone.utc)
    all_day = bool(event.get("isAllDay"))
    begin, finish = moment(event["start"]), moment(event["end"])
    begin, finish = (begin.date(), finish.date()) if all_day else (begin.astimezone(), finish.astimezone())
    return {"title": event.get("subject") or "(no title)", "start": begin, "end": finish, "all_day": all_day,
            "where": (event.get("location") or {}).get("displayName", ""), "id": event["id"] + str(begin), "calendar": name}


def events(start, end):
    """(events, problems) from every connected calendar, soonest first. One broken calendar never hides the others."""
    found, problems, seen = [], [], set()
    for account in accounts("calendar"):
        try:
            if account["type"] == "ics":
                _, recurring = _ical()
                batch = [_from_ical(e, account["label"]) for e in recurring.of(_ics(account)).between(start, end)]
            elif account["type"] == "caldav":
                batch = [_from_ical(e, name) for e, name in _caldav_events(account, start, end)]
            else:
                batch = [_from_graph(e, name) for e, name in _graph_events(account, start, end)]
            note_problem(account)
        except Exception as error:
            note_problem(account, error)
            problems.append(f"{account['label']}: {error}")
            continue
        for event in batch:
            key = (event["title"], str(event["start"]), str(event["end"]))  # the same meeting in two calendars counts once
            if key not in seen:
                seen.add(key)
                found.append(event)
    found.sort(key=lambda e: datetime.datetime.combine(e["start"], datetime.time()).astimezone() if e["all_day"] else e["start"])
    return found, problems
