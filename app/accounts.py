"""
JOEL account skills: email (read, search, send) and calendars, across every account connected in the HUD's Accounts
panel (see connections.py), and Spotify (search).

Nothing is ever sent without JOEL reading it back and you confirming.
"""

import datetime
import email
import email.utils
import os
import platform
import re
import smtplib
import subprocess
import ssl
import urllib.parse
import webbrowser
from email.header import decode_header, make_header
from email.message import EmailMessage
from pathlib import Path

import connections
import errlog

SYSTEM = platform.system()
_last_list = []  # (account, message id) pairs from the most recent check_email, so "read the second one" works


# =================================================================================== MAIL
NOT_CONNECTED = "No mailbox is connected yet. Open Accounts in the menu to add Gmail, Outlook, iCloud or another one."


def has_mail():
    return bool(connections.accounts("mail"))


def has_calendar():
    return bool(connections.accounts("calendar"))


def _mailboxes(which=""):
    """The connected mailboxes, or just the one the user named ("work", "gmail", "anna@...")."""
    found = connections.accounts("mail")
    wanted = str(which or "").strip().lower()
    if wanted:
        found = [a for a in found if wanted in f"{a['label']} {a['address']} {a['provider']}".lower()] or found
    return found


def _quoted(text):
    """A search inside an IMAP command: one line, with quotes that can't end the string early."""
    return '"' + re.sub(r'[\r\n\x00]', " ", str(text)).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _imap_search(box, account, search, unread_only):
    if account["provider"] == "gmail":  # Gmail understands its own search words
        query = " ".join(x for x in [search.strip(), "is:unread" if unread_only else ""] if x)
        terms = ["X-GM-RAW", _quoted(query)] if query else ["ALL"]
    else:
        who = re.match(r"\s*from:(\S+)\s*(.*)", search or "", re.I)
        terms = ["UNSEEN"] if unread_only else ["ALL"]
        if who:
            terms += ["FROM", _quoted(who.group(1))]
            search = who.group(2)
        if (search or "").strip():
            terms += ["TEXT", _quoted(re.sub(r"\b(subject|is|in|newer_than|older_than):\S*", " ", search).strip() or search)]
    if all(t.isascii() for t in terms):
        status, data = box.uid("search", None, *terms)
    else:
        status, data = box.uid("search", "UTF-8", *[t.encode() for t in terms])
    return data[0].split() if status == "OK" and data and data[0] else []


def _list_imap(account, count, unread_only, search):
    box = connections.imap(account)
    try:
        box.select("INBOX", readonly=True)
        found = []
        for uid in _imap_search(box, account, search, unread_only)[-count:][::-1]:
            _s, parts = box.uid("fetch", uid, "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] BODY.PEEK[TEXT]<0.4000>)")
            header = next((p[1] for p in parts if isinstance(p, tuple) and b"HEADER" in p[0]), b"")
            body = next((p[1] for p in parts if isinstance(p, tuple) and b"TEXT" in p[0]), b"")
            flags = b" ".join(p[0] if isinstance(p, tuple) else p for p in parts if p)
            msg = email.message_from_bytes(header)
            sender = email.utils.parseaddr(_decode(msg.get("From")))
            preview = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>|=\r?\n|--\S+|Content-\S+:[^\n]*", " ", body.decode(errors="replace")))
            try:
                when = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp()
            except (TypeError, ValueError):
                when = 0
            found.append({"account": account["id"], "uid": uid.decode(), "from": sender[0] or sender[1], "time": when,
                          "when": _when(msg.get("Date")), "subject": _decode(msg.get("Subject")) or "(no subject)",
                          "preview": preview[:140].strip(), "unread": b"\\Seen" not in flags})
        return found
    finally:
        _close(box)


def _close(box):
    try:
        box.logout()
    except Exception as _err:
        errlog.note('accounts._close', _err)


def _list_outlook(account, count, unread_only, search):
    fields = "$select=id,subject,from,receivedDateTime,bodyPreview,isRead"
    if search.strip():
        text = re.sub(r'["\\]', " ", search).strip()
        data = connections.graph(account, f"/me/messages?{fields}&$top={count * 3}&$search=" + urllib.parse.quote(f'"{text}"'))
        items = [m for m in data.get("value", []) if not (unread_only and m.get("isRead"))][:count]
    else:
        where = "receivedDateTime ge 2000-01-01T00:00:00Z" + (" and isRead eq false" if unread_only else "")
        data = connections.graph(account, f"/me/mailFolders/inbox/messages?{fields}&$top={count}&$filter=" + urllib.parse.quote(where)
                                 + "&$orderby=" + urllib.parse.quote("receivedDateTime desc"))
        items = data.get("value", [])
    found = []
    for m in items:
        sent = datetime.datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00"))
        sender = (m.get("from") or {}).get("emailAddress", {})
        found.append({"account": account["id"], "uid": m["id"], "from": sender.get("name") or sender.get("address", ""),
                      "time": sent.timestamp(), "when": _when(email.utils.format_datetime(sent)), "subject": m.get("subject") or "(no subject)",
                      "preview": re.sub(r"\s+", " ", m.get("bodyPreview", ""))[:140].strip(), "unread": not m.get("isRead")})
    return found


def list_mail(count=5, unread_only=True, search="", account=""):
    """(messages, problems) from every mailbox, newest first. One broken mailbox never hides the others."""
    found, problems = [], []
    for box in _mailboxes(account):
        try:
            found += (_list_outlook if box["type"] == "microsoft" else _list_imap)(box, count, unread_only, search or "")
            connections.note_problem(box)
        except Exception as error:
            connections.note_problem(box, error)
            problems.append(f"{box['address']}: {error}")
    return sorted(found, key=lambda m: -m["time"])[:count], problems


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


def check_email(count=5, unread_only=True, search="", account=""):
    """Latest emails from every connected mailbox, newest first. `search` can use Gmail's words, e.g. 'from:mum'."""
    global _last_list
    if not has_mail():
        return NOT_CONNECTED
    found, problems = list_mail(max(1, min(10, int(count))), unread_only, search, account)
    trouble = (" Couldn't check " + "; ".join(problems)) if problems else ""
    if not found:
        return ("No unread emails." if unread_only and not search else "No emails match that.") + trouble if not problems or len(
            problems) < len(_mailboxes(account)) else "Couldn't check email." + trouble
    _last_list = [(m["account"], m["uid"]) for m in found]
    several = len(connections.accounts("mail")) > 1
    names = {a["id"]: a["address"] for a in connections.accounts("mail")}
    lines = [f"{n}. From {m['from']} ({m['when']}{', to ' + names[m['account']] if several else ''}): '{m['subject']}' - {m['preview']}"
             for n, m in enumerate(found, 1)]
    return f"Latest {len(found)} {'unread ' if unread_only else ''}email(s):\n" + "\n".join(lines) + trouble


def open_mail(account_id, uid):
    """One whole message: {"from", "address", "subject", "when", "text"}."""
    account = next((a for a in connections.accounts("mail") if a["id"] == account_id), None)
    if account is None:
        raise connections.ConnectError("That mailbox isn't connected any more.")
    if account["type"] == "microsoft":
        m = connections.graph(account, f"/me/messages/{urllib.parse.quote(uid)}?$select=subject,from,receivedDateTime,body",
                              prefer='outlook.body-content-type="text"')
        sender = (m.get("from") or {}).get("emailAddress", {})
        sent = datetime.datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00"))
        return {"from": sender.get("name", ""), "address": sender.get("address", ""), "subject": m.get("subject") or "(no subject)",
                "when": _when(email.utils.format_datetime(sent)), "text": re.sub(r"\s+", " ", (m.get("body") or {}).get("content", "")).strip()[:3000]}
    if not re.fullmatch(r"\d+", str(uid)):
        raise connections.ConnectError("I can't find that email any more.")
    box = connections.imap(account)
    try:
        box.select("INBOX", readonly=True)
        _s, parts = box.uid("fetch", str(uid), "(BODY.PEEK[])")
        msg = email.message_from_bytes(next((p[1] for p in parts if isinstance(p, tuple)), b""))
        sender = email.utils.parseaddr(_decode(msg.get("From")))
        return {"from": sender[0] or sender[1], "address": sender[1], "subject": _decode(msg.get("Subject")) or "(no subject)",
                "when": _when(msg.get("Date")), "text": _text_of(msg)}
    finally:
        _close(box)


def read_email(number=1, search="", account=""):
    """Read a full email: by its number from the last check_email list, or the newest matching `search`."""
    if not has_mail():
        return NOT_CONNECTED
    try:
        if search:
            found, problems = list_mail(1, False, search, account)
            if not found:
                return f"No email matches '{search}'." + (" " + "; ".join(problems) if problems else "")
            which = (found[0]["account"], found[0]["uid"])
        else:
            if not _last_list:
                return "Check the inbox first so I know which email you mean."
            index = max(1, int(number)) - 1
            if index >= len(_last_list):
                return f"There were only {len(_last_list)} emails in the list."
            which = _last_list[index]
        m = open_mail(*which)
        return f"From {m['from']} <{m['address']}>, {m['when']}. Subject: {m['subject']}. Message: {m['text'] or '(no text)'}"
    except Exception as error:
        return f"Couldn't read that email: {error}"


def find_email_address(name):
    """Find someone's email address from recent mail to or from them."""
    if not has_mail():
        return NOT_CONNECTED
    found, problems = {}, []
    for account in connections.accounts("mail"):
        try:
            pairs = []
            if account["type"] == "microsoft":
                text = re.sub(r'["\\]', " ", name).strip()
                data = connections.graph(account, "/me/messages?$select=from,toRecipients&$top=25&$search=" + urllib.parse.quote(f'"{text}"'))
                for m in data.get("value", []):
                    for person in [m.get("from") or {}] + (m.get("toRecipients") or []):
                        who = person.get("emailAddress", {})
                        pairs.append((who.get("name", ""), who.get("address", "")))
            else:
                box = connections.imap(account)
                try:
                    if account["provider"] == "gmail":
                        box.select('"[Gmail]/All Mail"', readonly=True)
                        uids = _imap_search(box, account, f"from:{name} OR to:{name}", False)
                    else:
                        box.select("INBOX", readonly=True)
                        uids = _imap_search(box, account, str(name), False)
                    for uid in uids[-20:]:
                        _s, parts = box.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM TO)])")
                        msg = email.message_from_bytes(next((p[1] for p in parts if isinstance(p, tuple)), b""))
                        pairs += email.utils.getaddresses([_decode(msg.get("From", "")), _decode(msg.get("To", ""))])
                finally:
                    _close(box)
            for display, addr in pairs:
                if addr and (name.lower() in display.lower() or name.lower() in addr.lower()):
                    found[addr.lower()] = display or addr
        except Exception as error:
            problems.append(f"{account['address']}: {error}")
    if not found:
        return f"I couldn't find an email address for {name} in your recent mail." + (" " + "; ".join(problems) if problems else "")
    return "Matching addresses: " + "; ".join(f"{d} <{a}>" for a, d in list(found.items())[:5])


_draft = {}  # the last draft shown to the user, and which request it was made in


def _clean_text(text):
    """AI models sometimes send line breaks as the literal characters \\n: turn them back into real ones."""
    text = (text or "").replace("\r\n", "\n").replace("\\r\\n", "\n")
    text = text.replace("\\n", "\n").replace("\\t", "\t")
    return text.strip()


def send_email(to, subject, body, confirmed=False, account=""):
    """Send an email from a connected mailbox. Always confirm with the user first."""
    to = (to or "").strip()
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
        return f"'{to}' isn't a full email address. Use find_email_address or ask the user for it."
    boxes = _mailboxes(account)
    if not boxes:
        return NOT_CONNECTED
    sender = boxes[0]
    subject = " ".join(_clean_text(subject).split())  # a subject is one line
    body = _clean_text(body)
    import skills
    turn = getattr(skills, "TURN", 0)
    if confirmed and not (_draft.get("to", "").lower() == to.lower() and _draft.get("from") == sender["id"]
                          and _draft.get("turn", turn) < turn):
        confirmed = False  # the user hasn't answered the draft yet: never send in the same breath
    if not confirmed:
        _draft.update({"to": to, "turn": turn, "from": sender["id"]})
        return (f"DRAFT, NOT SENT. From: {sender['address']}. To: {to}. Subject: {subject}. Message: {body} -- Read this draft back to the "
                "user and ask if they want it sent. Only call send_email again with confirmed=true after "
                "they clearly say yes.")
    try:
        if sender["type"] == "microsoft":
            connections.graph(sender, "/me/sendMail", {"message": {"subject": subject, "body": {"contentType": "Text", "content": body},
                                                                   "toRecipients": [{"emailAddress": {"address": to}}]}})
        else:
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = sender["address"], to, subject
            message.set_content(body)
            _name, _imap, host, port = connections.MAIL[sender["provider"]]
            host, tls = sender.get("smtp") or host, ssl.create_default_context()
            with (smtplib.SMTP_SSL(host, 465, context=tls, timeout=30) if port == 465 else smtplib.SMTP(host, port, timeout=30)) as smtp:
                if port != 465:
                    smtp.starttls(context=tls)
                smtp.login(sender["address"], connections.secret(sender))
                smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        return f"{sender['label']} didn't accept the sign-in. Remove it in Accounts and connect it again."
    except Exception as error:
        print(f"[email] {type(error).__name__}: {error}")
        return f"Couldn't send the email: {error}"
    _draft.clear()
    return f"Email sent to {to} from {sender['address']}."


# ================================================================================ CALENDAR
def _calendar_events(start, end):
    if not has_calendar():
        raise RuntimeError("no calendar is connected yet. Open Accounts in the menu to add Google, Outlook, Apple or another one")
    events, problems = connections.events(start, end)
    if problems and len(problems) == len(connections.accounts("calendar")):
        raise RuntimeError("; ".join(problems))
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
    if not has_calendar():
        return []
    now = datetime.datetime.now().astimezone()
    try:
        events = _calendar_events(now.date(), now.date() + datetime.timedelta(days=1))
    except Exception as error:
        print(f"[calendar] {error}")
        return []
    return [e for e in events if not e["all_day"]
            and now <= e["start"] <= now + datetime.timedelta(minutes=minutes)]


def overview():
    """What the HUD shows in Mail and Calendar."""
    today = datetime.date.today()
    mail, mail_problems = list_mail(20, False) if has_mail() else ([], [])
    events, event_problems = connections.events(today, today + datetime.timedelta(days=14)) if has_calendar() else ([], [])

    def stamp(d):
        return (d if isinstance(d, datetime.datetime) else datetime.datetime.combine(d, datetime.time()).astimezone()).timestamp()
    return ({"connected": has_mail(), "items": mail, "problems": mail_problems},
            {"connected": has_calendar(), "problems": event_problems,
             "events": [{"title": e["title"], "start": stamp(e["start"]), "end": stamp(e["end"]), "all_day": e["all_day"],
                         "where": e["where"], "calendar": e["calendar"]} for e in events[:200]]})


def remember_mail(account_id, uid):
    """The email opened in the HUD becomes number 1, so "read email 1" means that one."""
    global _last_list
    _last_list = [(str(account_id), str(uid))]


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
