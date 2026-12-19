"""
JOEL account skills: Gmail (read, search, send), Outlook Calendar (read-only, via its private
ICS link) and Spotify (search). Set the accounts up with scripts/connect_accounts.bat (Windows) or scripts/connect_accounts.command (Mac).

Gmail uses an "app password" (Google Account > Security > 2-Step Verification > App passwords),
not your normal password. Nothing is ever sent without JOEL reading it back and you confirming.
"""

import datetime
import email
import email.utils
import imaplib
import os
import platform
import re
import smtplib
import subprocess
import ssl
import time
import urllib.parse
import urllib.request
import webbrowser
from email.header import decode_header, make_header
from email.message import EmailMessage
from pathlib import Path

import errlog
from macos import script_name

SYSTEM = platform.system()
_last_list = []  # message ids from the most recent check_email, so "read the second one" works
_calendar_cache = {"time": 0, "data": None}


# ================================================================================== GMAIL
def _gmail_login():
    address = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not address or not password:
        raise RuntimeError(f"Gmail isn't connected yet. Double-click {script_name('connect_accounts')} in the JOEL folder.")
    return address, password


def _imap():
    address, password = _gmail_login()
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ssl.create_default_context(), timeout=20)
    try:
        box.login(address, password)
    except imaplib.IMAP4.error:
        raise RuntimeError(f"Gmail rejected the login. Check the app password with {script_name('connect_accounts')}.")
    return box


def _decode(value):
    try:
        return str(make_header(decode_header(value or "")))
    except Exception as _err:
        errlog.note('accounts._decode', _err)
        return value or ""


def _text_of(message, limit=3000):
    body = None
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                body = part.get_payload(decode=True)
                break
        if body is None:
            for part in message.walk():
                if part.get_content_type() == "text/html":
                    body = part.get_payload(decode=True)
                    break
    else:
        body = message.get_payload(decode=True)
    if body is None:
        return ""
    text = body.decode(errors="replace")
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"(?m)^>.*$", "", text)  # quoted replies
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _when(date_header):
    try:
        sent = email.utils.parsedate_to_datetime(date_header).astimezone()
    except Exception as _err:
        errlog.note('accounts._when', _err)
        return ""
    today = datetime.date.today()
    clock = sent.strftime("%I:%M %p").lstrip("0")
    if sent.date() == today:
        return f"today {clock}"
    if sent.date() == today - datetime.timedelta(days=1):
        return f"yesterday {clock}"
    return sent.strftime("%a %d %b")


def check_email(count=5, unread_only=True, search=""):
    """Latest emails (newest first). `search` uses Gmail search syntax, e.g. 'from:mum' or 'homework'."""
    global _last_list
    count = max(1, min(10, int(count)))
    try:
        box = _imap()
    except RuntimeError as error:
        return str(error)
    try:
        box.select("INBOX", readonly=True)
        query = " ".join(x for x in [search.strip(), "is:unread" if unread_only else ""] if x)
        if query:
            status, data = box.uid("search", None, "X-GM-RAW", f'"{query}"')
        else:
            status, data = box.uid("search", None, "ALL")
        uids = data[0].split()[-count:][::-1] if status == "OK" and data and data[0] else []
        if not uids:
            return "No unread emails." if unread_only and not search else "No emails match that."
        lines = []
        for number, uid in enumerate(uids, 1):
            _s, parts = box.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] BODY.PEEK[TEXT]<0.4000>)")
            header = next((p[1] for p in parts if isinstance(p, tuple) and b"HEADER" in p[0]), b"")
            body = next((p[1] for p in parts if isinstance(p, tuple) and b"TEXT" in p[0]), b"")
            msg = email.message_from_bytes(header)
            sender = email.utils.parseaddr(_decode(msg.get("From")))
            preview = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>|=\r?\n|--\S+|Content-\S+:[^\n]*", " ",
                                                   body.decode(errors="replace")))[:140]
            lines.append(f"{number}. From {sender[0] or sender[1]} ({_when(msg.get('Date'))}): "
                         f"'{_decode(msg.get('Subject')) or '(no subject)'}' - {preview.strip()}")
        _last_list = uids
        kind = "unread " if unread_only else ""
        return f"Latest {len(uids)} {kind}email(s):\n" + "\n".join(lines)
    except Exception as error:
        return f"Couldn't check email: {error}"
    finally:
        try:
            box.logout()
        except Exception as _err:
            errlog.note('accounts.check_email', _err)


def read_email(number=1, search=""):
    """Read a full email: by its number from the last check_email list, or the newest matching `search`."""
    try:
        box = _imap()
    except RuntimeError as error:
        return str(error)
    try:
        box.select("INBOX", readonly=True)
        if search:
            _s, data = box.uid("search", None, "X-GM-RAW", f'"{search}"')
            uids = data[0].split() if data and data[0] else []
            if not uids:
                return f"No email matches '{search}'."
            uid = uids[-1]
        else:
            if not _last_list:
                return "Check the inbox first so I know which email you mean."
            index = max(1, int(number)) - 1
            if index >= len(_last_list):
                return f"There were only {len(_last_list)} emails in the list."
            uid = _last_list[index]
        _s, parts = box.uid("fetch", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), b"")
        msg = email.message_from_bytes(raw)
        sender = email.utils.parseaddr(_decode(msg.get("From")))
        return (f"From {sender[0]} <{sender[1]}>, {_when(msg.get('Date'))}. Subject: {_decode(msg.get('Subject'))}. "
                f"Message: {_text_of(msg) or '(no text)'}")
    except Exception as error:
        return f"Couldn't read that email: {error}"
    finally:
        try:
            box.logout()
        except Exception as _err:
            errlog.note('accounts.read_email', _err)


def find_email_address(name):
    """Find someone's email address from recent mail to or from them."""
    try:
        box = _imap()
    except RuntimeError as error:
        return str(error)
    try:
        box.select('"[Gmail]/All Mail"', readonly=True)
        _s, data = box.uid("search", None, "X-GM-RAW", f'"from:{name} OR to:{name}"')
        uids = (data[0].split() if data and data[0] else [])[-20:]
        found = {}
        for uid in uids:
            _s, parts = box.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM TO)])")
            header = next((p[1] for p in parts if isinstance(p, tuple)), b"")
            msg = email.message_from_bytes(header)
            for field in ("From", "To"):
                for display, addr in email.utils.getaddresses([_decode(msg.get(field, ""))]):
                    if addr and (name.lower() in display.lower() or name.lower() in addr.lower()):
                        found[addr.lower()] = display or addr
        if not found:
            return f"I couldn't find an email address for {name} in your recent mail."
        return "Matching addresses: " + "; ".join(f"{d} <{a}>" for a, d in list(found.items())[:5])
    except Exception as error:
        return f"Couldn't search for that address: {error}"
    finally:
        try:
            box.logout()
        except Exception as _err:
            errlog.note('accounts.find_email_address', _err)


_draft = {}  # the last draft shown to the user, and which request it was made in


def _clean_text(text):
    """AI models sometimes send line breaks as the literal characters \\n: turn them back into real ones."""
    text = (text or "").replace("\r\n", "\n").replace("\\r\\n", "\n")
    text = text.replace("\\n", "\n").replace("\\t", "\t")
    return text.strip()


def send_email(to, subject, body, confirmed=False):
    """Send an email from Gmail. Always confirm with the user first."""
    to = (to or "").strip()
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
        return f"'{to}' isn't a full email address. Use find_email_address or ask the user for it."
    subject = " ".join(_clean_text(subject).split())  # a subject is one line
    body = _clean_text(body)
    import skills
    turn = getattr(skills, "TURN", 0)
    if confirmed and not (_draft.get("to", "").lower() == to.lower() and _draft.get("turn", turn) < turn):
        confirmed = False  # the user hasn't answered the draft yet: never send in the same breath
    if not confirmed:
        _draft.update(to=to, turn=turn)
        return (f"DRAFT, NOT SENT. To: {to}. Subject: {subject}. Message: {body} -- Read this draft back to the "
                "user and ask if they want it sent. Only call send_email again with confirmed=true after "
                "they clearly say yes.")
    try:
        address, password = _gmail_login()
    except RuntimeError as error:
        return str(error)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = address, to, subject
    message.set_content(body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as smtp:
            smtp.login(address, password)
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        return f"Gmail rejected the login. Check the app password with {script_name('connect_accounts')}."
    except Exception as error:
        print(f"[email] {type(error).__name__}: {error}")
        return f"Couldn't send the email: {error}"
    _draft.clear()
    return f"Email sent to {to}."


# ================================================================================ CALENDAR
def _calendar_events(start, end):
    url = os.environ.get("OUTLOOK_CALENDAR_ICS", "").strip()
    if not url:
        raise RuntimeError(f"Your calendar isn't connected yet. Double-click {script_name('connect_accounts')} in the JOEL folder.")
    try:
        import icalendar
        import recurring_ical_events
    except ImportError:
        raise RuntimeError(f"Calendar support needs an update: double-click {script_name('update_joel')}.")
    if time.time() - _calendar_cache["time"] > 600 or _calendar_cache["data"] is None:
        url = url.replace("webcal://", "https://")
        request = urllib.request.Request(url, headers={"User-Agent": "JOEL-assistant"})
        with urllib.request.urlopen(request, timeout=30) as response:
            _calendar_cache["data"] = icalendar.Calendar.from_ical(response.read())
            _calendar_cache["time"] = time.time()
    events = []
    for event in recurring_ical_events.of(_calendar_cache["data"]).between(start, end):
        begin = event.get("DTSTART").dt
        finish = event.get("DTEND").dt if event.get("DTEND") else begin
        all_day = not isinstance(begin, datetime.datetime)
        if not all_day:
            begin = begin.astimezone() if begin.tzinfo else begin.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
            finish = finish.astimezone() if getattr(finish, "tzinfo", None) else begin
        events.append({"title": str(event.get("SUMMARY", "(no title)")), "start": begin, "end": finish,
                       "all_day": all_day, "where": str(event.get("LOCATION", "") or ""),
                       "id": str(event.get("UID", "")) + str(begin)})
    events.sort(key=lambda e: (e["start"] if not e["all_day"] else
                               datetime.datetime.combine(e["start"], datetime.time()).astimezone()))
    return events


def _day_range(when):
    text = (when or "today").lower().strip()
    today = datetime.date.today()
    if "tomorrow" in text:
        day = today + datetime.timedelta(days=1)
        return day, day + datetime.timedelta(days=1), "tomorrow"
    if "week" in text:
        return today, today + datetime.timedelta(days=7), "over the next 7 days"
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for i, name in enumerate(names):
        if name in text:
            ahead = (i - today.weekday()) % 7 or (7 if "next" in text else 0)
            day = today + datetime.timedelta(days=ahead)
            return day, day + datetime.timedelta(days=1), f"on {name.title()}"
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        day = datetime.date.fromisoformat(match.group())
        return day, day + datetime.timedelta(days=1), day.strftime("on %A %d %B")
    return today, today + datetime.timedelta(days=1), "today"


def calendar_events(when="today"):
    first, last, label = _day_range(when)
    try:
        events = _calendar_events(first, last)
    except Exception as error:
        return f"Couldn't read the calendar: {error}"
    if label == "today":  # only what's still to come today
        now = datetime.datetime.now().astimezone()
        events = [e for e in events if e["all_day"] or e["end"] > now]
    if not events:
        return f"Nothing in your calendar {label}."
    lines = []
    for e in events:
        if e["all_day"]:
            when_text = "all day" if label in ("today", "tomorrow") else e["start"].strftime("%a %d %b, all day")
        else:
            clock = e["start"].strftime("%I:%M %p").lstrip("0")
            when_text = clock if label in ("today", "tomorrow") else e["start"].strftime("%a %d %b ") + clock
        lines.append(f"{when_text}: {e['title']}" + (f" ({e['where']})" if e["where"] else ""))
    return f"Calendar {label}: " + "; ".join(lines) + "."


def upcoming_event_alerts(minutes=10):
    """Events starting within the next `minutes` (for proactive heads-ups)."""
    if not os.environ.get("OUTLOOK_CALENDAR_ICS", "").strip():
        return []
    now = datetime.datetime.now().astimezone()
    try:
        events = _calendar_events(now.date(), now.date() + datetime.timedelta(days=1))
    except Exception as error:
        print(f"[calendar] {error}")
        return []
    return [e for e in events if not e["all_day"]
            and now <= e["start"] <= now + datetime.timedelta(minutes=minutes)]


# ================================================================================= SPOTIFY
def play_on_spotify(query):
    """Spotify Free: opens a Spotify search for the song/artist/playlist (Spotify doesn't allow
    apps to start specific songs on Free accounts)."""
    query = query.strip()
    if SYSTEM == "Windows":
        try:
            os.startfile("spotify:search:" + urllib.parse.quote(query))  # noqa: E1101
            return (f"Opened Spotify search for '{query}'. On a free account I can't press play on a specific "
                    "song, but pause, skip and volume work.")
        except OSError:
            pass
    if SYSTEM == "Darwin" and Path("/Applications/Spotify.app").exists():
        subprocess.Popen(["open", "spotify:search:" + urllib.parse.quote(query)])
        return (f"Opened Spotify search for '{query}'. On a free account I can't press play on a specific "
                "song, but pause, skip and volume work.")
    webbrowser.open("https://open.spotify.com/search/" + urllib.parse.quote(query))
    return f"Opened Spotify web search for '{query}'."
