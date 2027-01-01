"""
Everyday settings you can change in the HUD (Menu > Settings) without opening config.py.

They're saved in data/settings.json and laid over config.py when JOEL starts, so config.py stays your
defaults and a fresh download never loses your choices.
"""

import json
import re
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
FILE = BASE / "data" / "settings.json"
_lock = threading.Lock()

FIELDS = [
    {"key": "ASSISTANT_NAME", "label": "Name", "type": "word"},
    {"key": "WAKE_WORD", "label": "Wake word (you say \u201cHey \u2026\u201d)", "type": "word"},
    {"key": "USER_TITLE", "label": "What JOEL calls you", "type": "text"},
    {"key": "CITY", "label": "Your city (weather)", "type": "text"},
    {"key": "TEMPERATURE_UNIT", "label": "Temperature", "type": "choice", "options": ["C", "F"]},
    {"key": "VOICE_ENGINE", "label": "Voice", "type": "choice", "options": ["neural", "system"]},
    {"key": "NEURAL_VOICE", "label": "Neural voice", "type": "choice",
     "options": ["en-GB-RyanNeural", "en-GB-ThomasNeural", "en-GB-SoniaNeural", "en-US-GuyNeural",
                 "en-US-AndrewNeural", "en-US-AriaNeural", "en-AU-WilliamNeural", "en-IN-PrabhatNeural"]},
    {"key": "FOLLOW_UP_SECONDS", "label": "Listen for follow-ups (seconds, 0 = off)", "type": "number",
     "min": 0, "max": 30},
    {"key": "SOUND_EFFECTS", "label": "Sound effects", "type": "bool"},
    {"key": "PROACTIVE_ALERTS", "label": "Proactive alerts (battery, meetings...)", "type": "bool"},
    {"key": "KEEP_IN_TRAY", "label": "Keep running when the window is closed", "type": "bool"},
    {"key": "NEWS_TICKER", "label": "News ticker", "type": "bool"},
    {"key": "DESK_CLOCK_MINUTES", "label": "Desk clock when idle (minutes, 0 = off)", "type": "number",
     "min": 0, "max": 120},
    {"key": "DIARY_HOUR", "label": "Write the diary in the evening at (hour, 0 = off)", "type": "number",
     "min": 0, "max": 23},
    {"key": "CAMERA_ENABLED", "label": "Camera: one photo only when you ask", "type": "bool"},
    {"key": "QUIET_HOURS", "label": "Quiet hours (from, to; empty = off)", "type": "hours"},
    {"key": "DAILY_TOKEN_BUDGET", "label": "Daily token limit (0 = none)", "type": "number", "min": 0,
     "max": 100_000_000},
    {"key": "TOKEN_LIMIT_ACTION", "label": "At the limit", "type": "choice", "options": ["ask", "warn", "stop"]},
    {"key": "COUNTRY_CODE", "label": "Phone country code", "type": "text"},
    {"key": "OBSIDIAN_VAULT", "label": "Obsidian vault folder (optional)", "type": "text"},
]
KEYS = {f["key"]: f for f in FIELDS}


def _all():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def overrides():
    return _all().get("config", {})


def _valid(field, value):
    kind = field["type"]
    if kind == "bool":
        return bool(value)
    if kind == "number":
        number = float(value)
        number = max(field.get("min", -1e12), min(field.get("max", 1e12), number))
        return int(number) if number.is_integer() else number
    if kind == "choice":
        if value not in field["options"]:
            raise ValueError(value)
        return value
    if kind == "hours":
        if value in (None, "", [], "off"):
            return None
        start, end = [int(v) % 24 for v in value]
        return [start, end]
    if kind == "word":  # the wake word: letters, spaces, ' and - only, e.g. "Friday", "Computer", "Mister Joel"
        word = re.sub(r"\s+", " ", str(value)).strip()
        word = re.sub(r"^(hey|hi|ok|okay)\s+", "", word, flags=re.I).strip()  # "Hey Friday" -> "Friday"
        if not (2 <= len(word) <= 30) or not re.fullmatch(r"[A-Za-z][A-Za-z' -]*", word):
            raise ValueError(value)
        return word
    return str(value).strip()[:200]


def apply(config):
    """Lay the saved settings over config.py's values."""
    for key, value in overrides().items():
        if key in KEYS:
            setattr(config, key, tuple(value) if KEYS[key]["type"] == "hours" and value else value)


def update(config, changes):
    """Save changes from the HUD and use them straight away. Returns the keys that changed."""
    changed = []
    with _lock:
        data = _all()
        saved = data.setdefault("config", {})
        for key, value in (changes or {}).items():
            field = KEYS.get(key)
            if not field:
                continue
            try:
                value = _valid(field, value)
            except (TypeError, ValueError):
                continue
            saved[key] = value
            setattr(config, key, tuple(value) if field["type"] == "hours" and value else value)
            changed.append(key)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return changed


def current(config):
    """The fields and their values now (for the Settings panel)."""
    values = {}
    for field in FIELDS:
        value = getattr(config, field["key"], None)
        values[field["key"]] = list(value) if isinstance(value, tuple) else value
    return {"fields": FIELDS, "values": values}
