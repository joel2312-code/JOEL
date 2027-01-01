"""
JOEL's safety layer.

  * ask()            - a native Windows/Mac dialog for anything risky. "Don't Allow" is the default
                       button and no answer within a minute counts as no. Every answer is logged
                       in data/approvals.jsonl (the Menu shows it).
  * check_tool()     - called before every tool runs (skills.run): decides whether it needs approval
                       or must be refused outright.
  * find_secret()    - spots passwords, card/account/ID numbers and API keys, which JOEL never
                       remembers or types.
  * Prompt-injection guard: once a request has read something private or from the web (an email,
                       the screen, a document, a web page), JOEL may only open web addresses or run
                       searches the user actually asked for - anything else needs approval. Text he
                       reads can't quietly send him somewhere.
"""

import datetime
import json
import platform
import re
import threading
from pathlib import Path

import errlog

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
LOG = BASE / "data" / "approvals.jsonl"
SYSTEM = platform.system()
TIMEOUT = 60
_dialog_lock = threading.Lock()
_session_ok = set()          # "ask once per session" permissions already granted
_turn = {"id": 0, "text": "", "tainted": False, "source": "voice"}

# ==================================================================================== DIALOGS
def clean(text, limit=300):
    """Dialog text can't be used to hide what's being approved: no control characters, no huge blocks."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]", "", str(text or ""))
    text = re.sub(r"[ \t]+", " ", text).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def log_approval(action, detail, answer, how):
    try:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": datetime.datetime.now().isoformat(timespec="seconds"), "action": action,
                                "detail": clean(detail, 500), "allowed": bool(answer), "how": how}) + "\n")
    except OSError:
        pass


def recent_approvals(limit=50):
    try:
        lines = LOG.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(line) for line in lines][::-1]
    except (OSError, ValueError):
        return []


def _windows_dialog(title, text):
    import ctypes
    flags = 0x4 | 0x30 | 0x100 | 0x40000 | 0x10000  # Yes/No, warning, "No" is default, topmost, foreground
    box = getattr(ctypes.windll.user32, "MessageBoxTimeoutW", None)
    if box is None:
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags) == 6
    return box(None, text, title, flags, 0, TIMEOUT * 1000) == 6  # 6 = Yes; 32000 = timed out


def _styled_dialog(title, detail):
    """JOEL-styled dialog (joel_confirm.py) in its own process. Returns True/False, or None if it
    couldn't be shown - then the caller falls back to the native box."""
    import subprocess
    import sys
    script = Path(__file__).resolve().parent / "joel_confirm.py"
    if not script.exists():
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run([sys.executable, str(script)], cwd=str(BASE), creationflags=flags,
                                input=json.dumps({"title": title, "detail": detail, "timeout": TIMEOUT}),
                                text=True, capture_output=True, timeout=TIMEOUT + 15)
    except subprocess.TimeoutExpired:
        return False  # the dialog got stuck: treat as no
    except Exception as error:
        print(f"[safety] styled dialog failed: {error}")
        return None
    if result.returncode in (0, 1):
        return result.returncode == 0
    print(f"[safety] styled dialog failed: {(result.stderr or '').strip()[-300:]}")
    return None


def _mac_dialog(title, text):
    import macos
    script = (f"display dialog {macos.quote(text)} with title {macos.quote(title)} "
              'buttons {"Don\'t Allow", "Allow"} default button "Don\'t Allow" cancel button "Don\'t Allow" '
              f"with icon caution giving up after {TIMEOUT}")
    try:
        out = macos.osa(script, timeout=TIMEOUT + 10)
    except Exception:
        return False  # "Don't Allow" (cancel) raises; so does any failure - both mean no
    return "button returned:Allow" in out and "gave up:true" not in out


def _linux_dialog(title, text):
    import shutil
    import subprocess
    if shutil.which("zenity"):
        result = subprocess.run(["zenity", "--question", "--title", title, "--text", text, "--ok-label", "Allow",
                                 "--cancel-label", "Don't Allow", "--default-cancel", f"--timeout={TIMEOUT}"])
        return result.returncode == 0
    return False


def ask(action, detail, once_key=None):
    """Ask the user to approve something. True only if they click Allow."""
    if once_key and once_key in _session_ok:
        return True
    title = "JOEL wants to " + clean(action, 60)
    text = clean(detail, 400) + "\n\nAllow this? (No answer in a minute means no.)"
    with _dialog_lock:  # one question at a time
        try:
            if SYSTEM == "Windows":
                answer = _styled_dialog(title, clean(detail, 400))
                if answer is None:
                    answer = _windows_dialog(title, text)
            elif SYSTEM == "Darwin":
                answer = _mac_dialog(title, text)
            else:
                answer = _linux_dialog(title, text)
        except Exception as error:
            print(f"[safety] approval dialog failed: {error}")
            answer = False
    log_approval(action, detail, answer, "dialog")
    if answer and once_key:
        _session_ok.add(once_key)
    return answer


# ==================================================================================== SECRETS
def _luhn(digits):
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


SECRET_PATTERNS = [
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|\bgsk_[A-Za-z0-9]{16,}|\bAIza[0-9A-Za-z_-]{30,}|"
                r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bnvapi-[A-Za-z0-9_-]{20,}|"
                r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "an API key or token"),
    (re.compile(r"\b(?:api[ _-]?key|secret|token|access key)\b\s*(?:is|:|=)\s*\S{8,}", re.I), "an API key or token"),
    (re.compile(r"\b(?:pass ?word|passcode|pin(?: code| number)?|login code|otp)\b\s*(?:is|:|=|was)\s*\S+", re.I),
     "a password or PIN"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b"), "a bank account number (IBAN)"),
    (re.compile(r"\b(?:account|acct|routing|sort code|swift|iban)\b[^.\n]{0,20}?\b\d[\d -]{5,}\d\b", re.I),
     "a bank account number"),
    (re.compile(r"\b784-?\d{4}-?\d{7}-?\d\b|\b\d{3}-\d{2}-\d{4}\b"), "an ID number"),
    (re.compile(r"\b(?:passport|national id|id card|emirates id|licen[cs]e|social security|ssn|nin)\b[^.\n]{0,25}?"
                r"\b[A-Z0-9]{0,3}\d[A-Z0-9-]{5,}\b", re.I), "an ID number"),
]


def find_secret(text):
    """What kind of secret the text contains (e.g. 'a card number'), or None."""
    text = str(text or "")
    for match in re.finditer(r"(?:\d[ -]?){13,19}", text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            return "a card number"
    for pattern, kind in SECRET_PATTERNS:
        if pattern.search(text):
            return kind
    return None


# ============================================================================ BLOCKED APPS
BLOCKED_APPS = [
    "system settings", "system preferences", "keychain", "1password", "bitwarden", "lastpass", "dashlane",
    "keepass", "enpass", "nordpass", "proton pass", "terminal", "iterm", "warp", "powershell",
    "command prompt", "windows terminal", "cmd.exe", "visual studio", "vs code", "vscode", "xcode", "pycharm",
    "intellij", "sublime text", "cursor", "credential manager", "registry editor", "regedit", "settings",
    "group policy", "task scheduler", "local security policy", "windows security", "passwords",
]


def blocked_app(title):
    """True for apps JOEL must never type into or click in (passwords, settings, terminals, code editors)."""
    lowered = str(title or "").lower()
    if not lowered:
        return False
    if lowered.strip() in ("settings", "passwords"):
        return True
    return any(name in lowered for name in BLOCKED_APPS if name not in ("settings", "passwords")) \
        or bool(re.search(r"(^|[-–—|] ?)(settings|passwords)$", lowered.strip()))


def front_app_title():
    try:
        import desktop
        return desktop.active_window_title()
    except Exception as _err:
        errlog.note('safety.front_app_title', _err)
        return ""


# ==================================================================================== TURNS
def new_turn(text, source="voice"):
    """A new request from the user: remember its words and start with nothing read yet."""
    _turn.update(id=_turn["id"] + 1, text=str(text or ""), tainted=False, source=source)


def request_text():
    return _turn["text"]


READS_CONTENT = {  # tools whose results can contain other people's text (and hidden instructions)
    "read_email", "check_email", "look_at_screen", "search_documents", "read_clipboard", "get_selected_text",
    "web_answer", "read_webpage", "browser_read", "browser_open", "vault_read", "vault_search", "app_look",
    "read_file", "excel_read", "word_read", "news_headlines", "calendar_events", "search_conversations",
    "notes_read", "messages_read", "daily_briefing", "read_diary", "tell_swarm",
}
GOES_ONLINE = {"open_website", "search_web", "play_on_youtube", "browser_open", "read_webpage", "web_answer",
               "play_on_spotify"}
SAFE_KEYS = {
    "cmd+c", "ctrl+c", "cmd+a", "ctrl+a", "cmd+z", "ctrl+z", "cmd+shift+z", "ctrl+y", "cmd+b", "ctrl+b",
    "cmd+i", "ctrl+i", "cmd+u", "ctrl+u", "cmd+f", "ctrl+f", "cmd+s", "ctrl+s", "cmd+t", "ctrl+t", "cmd+plus",
    "ctrl+plus", "cmd+minus", "ctrl+minus", "cmd+0", "ctrl+0", "up", "down", "left", "right", "pageup",
    "pagedown", "page up", "page down", "home", "end", "tab", "shift+tab", "esc", "escape", "space", "f5", "f11",
    "cmd+shift+return", "shift+f5", "cmd+tab", "alt+tab", "cmd+r", "ctrl+r", "cmd+[", "cmd+]", "alt+left",
    "alt+right", "cmd+left", "cmd+right", "ctrl+tab", "ctrl+shift+tab", "cmd+l", "ctrl+l",
}
RISKY_BUTTONS = re.compile(r"\b(send|delete|remove|erase|buy|purchase|order|pay|checkout|submit|post|publish|"
                           r"confirm|transfer|sign|accept|agree|install|uninstall|reset|empty|format|unsubscribe|"
                           r"share|invite|book|reply|forward)\b", re.I)
PRIVATE_APPS = re.compile(r"\b(messages|mail|outlook|notes|whatsapp|telegram|signal|slack|teams|discord|"
                          r"contacts|photos|calendar|reminders)\b", re.I)
REMEMBER_WORDS = re.compile(r"\b(remember|don'?t forget|keep in mind|note that|make a note|save (that|this)|"
                            r"memori[sz]e|store that)\b", re.I)


def _mentioned(value):
    """Did the user's own words ask for this address or search?"""
    said = _turn["text"].lower()
    value = str(value or "").lower().strip()
    if not value or not said:
        return False
    domain = re.sub(r"^https?://(www\.)?", "", value).split("/")[0]
    if domain and (domain in said or domain.split(".")[0] in said):
        return True
    words = [w for w in re.findall(r"[a-z0-9]{3,}", value) if w not in ("www", "com", "http", "https", "the")]
    return bool(words) and sum(w in said for w in words) >= max(1, (len(words) + 1) // 2)


def check_tool(name, args):
    """Before a tool runs. Returns None to go ahead, or a refusal message for the AI."""
    args = args or {}
    verdict = _check(name, args)
    if name in READS_CONTENT:
        _turn["tainted"] = True
    return verdict


def _check(name, args):
    # Never remember or type secrets.
    if name == "remember":
        kind = find_secret(args.get("fact"))
        if kind:
            return f"Refused: that looks like {kind}, and I never store those. Tell the user so."
        if not REMEMBER_WORDS.search(_turn["text"]) and not ask(
                "remember something", f"Save to my long-term memory: \"{args.get('fact')}\""):
            return "Not saved - the user didn't approve. Only remember things they ask you to remember."
        return None
    if name in ("type_text", "app_type", "browser_type"):
        text = args.get("text", "")
        kind = find_secret(text)
        if kind:
            return f"Refused: that looks like {kind}. I never type passwords, card or account numbers."
        if name != "browser_type" and blocked_app(front_app_title()):
            return "Refused: I don't type into password managers, settings, terminals or code editors."
        if name != "browser_type" and ("\n" in text or "\r" in text) and not ask(
                "type text with line breaks", f"Type into {front_app_title() or 'the current app'}:\n{text}"):
            return "Not typed - the user didn't approve the line breaks (they can act like pressing Return)."
        if _turn["tainted"] and name != "browser_type" and not ask(
                "type text", f"Type into {front_app_title() or 'the current app'}:\n{text}"):
            return "Not typed - the user didn't approve."
        return None
    if name in ("press_keys", "app_key"):
        keys = re.sub(r"\s+", "", str(args.get("keys", "")).lower())
        if blocked_app(front_app_title()):
            return "Refused: I don't press keys in password managers, settings, terminals or code editors."
        if keys not in SAFE_KEYS and not ask("press keys", f"Press {keys} in {front_app_title() or 'the current app'}"):
            return f"Not pressed - the user didn't approve {keys}."
        return None
    if name in ("app_click", "app_menu"):
        target = args.get("name") or args.get("path") or ""
        if blocked_app(front_app_title()):
            return "Refused: I don't control password managers, settings, terminals or code editors."
        if RISKY_BUTTONS.search(str(target)) and not ask(
                "click a button", f"Click \"{target}\" in {front_app_title() or 'the current app'}"):
            return f"Not clicked - the user didn't approve \"{target}\"."
        return None
    if name == "app_look":
        app = front_app_title()
        if blocked_app(app):
            return "Refused: I don't read password managers, settings, terminals or code editors."
        match = PRIVATE_APPS.search(app)
        if match and not ask("read a private app", f"Read what's in {app}?", once_key="read:" + match.group(1).lower()):
            return "Not read - the user didn't approve reading that app."
        return None
    # Text that JOEL read can't send him to new places.
    if name in GOES_ONLINE and _turn["tainted"]:
        target = args.get("url") or args.get("query") or args.get("question") or ""
        if not _mentioned(target) and not ask(
                "go online", f"After reading private or web content, open or search for: {target}"):
            return "Not done - the user didn't ask for that address or search, and didn't approve it."
        return None
    # Messages, money, power, deleting.
    if name == "send_email" and args.get("confirmed"):
        return None if ask("send an email", f"To: {args.get('to')}\nSubject: {args.get('subject')}\n\n"
                           f"{args.get('body')}") else "Not sent - the user clicked Don't Allow."
    if name == "send_whatsapp" and args.get("confirmed"):
        return None if ask("send a WhatsApp message", f"To: {args.get('to')}\n\n{args.get('message')}") \
            else "Not sent - the user clicked Don't Allow."
    if name == "send_text":
        return None if ask("send a text message", f"To: {args.get('to')}\n\n{args.get('message')}") \
            else "Not sent - the user clicked Don't Allow."
    if name in ("power_action", "sleep_computer") and args.get("confirmed") and args.get("action") != "cancel":
        what = args.get("action", "sleep")
        return None if ask(f"{what} the computer", f"{what.title()} this computer now?") \
            else "Cancelled - the user clicked Don't Allow."
    if name == "power_timer" and args.get("kind") == "shutdown" and args.get("minutes"):
        return None if ask("shut down the computer later", f"Shut down in {args['minutes']} minutes?") else "Cancelled - the user clicked Don't Allow."
    if name in ("tidy_downloads", "restore_joel") and args.get("confirmed"):
        return None if ask(name.replace("_", " "), "Go ahead?") else "Cancelled - the user clicked Don't Allow."
    if name in ("clear_history",) or (name == "forget" and str(args.get("what", "")).lower() in
                                       ("everything", "all", "all of it")):
        return None if ask("delete memories", "Delete " + ("all chat history" if name == "clear_history"
                                                            else "everything I remember") + "?") \
            else "Cancelled - the user clicked Don't Allow."
    if name in ("trash_file", "vault_save", "create_routine", "watch_folder", "word_edit", "excel_edit") \
            and getattr(check_tool, "needs_ok", {}).get(name, True):
        detail = "; ".join(f"{k}: {v}" for k, v in args.items() if k != "confirmed")
        return None if ask(name.replace("_", " "), detail) else "Cancelled - the user clicked Don't Allow."
    if name == "browser_click" and RISKY_BUTTONS.search(str(args.get("text", ""))):
        return None if ask("click on a web page", f"Click \"{args.get('text')}\" on {args.get('page', 'the page')}") \
            else "Not clicked - the user clicked Don't Allow."
    return None


check_tool.needs_ok = {"word_edit": False, "excel_edit": False}  # these keep a backup and can be undone

