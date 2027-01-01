"""
Focus mode and habit streaks.

Focus mode: JOEL goes quiet and the HUD dims to a slow pulse. Timers, urgent reminders, a nearly flat
battery and meetings about to start still get through; everything else is held and read out when focus ends.

Habit streaks: "Joel, I drank water today" checks in a habit. JOEL counts consecutive days (miss a day and
it starts again), shows a ring per habit on the HUD, and makes a fuss at milestones.

Both are saved in data/ (focus.json, habits.json), so they survive a restart.
"""

import datetime
import json
import os
import random
import re
import threading
import time
import uuid
from pathlib import Path

import errlog
import config

DATA = Path(__file__).resolve().parent.parent / "data"
_lock = threading.RLock()


def _load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(name, value):
    DATA.mkdir(exist_ok=True)
    path = DATA / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _title():
    return str(getattr(config, "USER_TITLE", "sir") or "sir")


# ============================================================================== TO DO
def tasks():
    """The to-do list, oldest first. Things ticked off disappear the day after."""
    today = datetime.date.today().isoformat()
    items = _load("tasks.json", [])
    return [t for t in items if isinstance(t, dict) and t.get("text") and (not t.get("done") or t["done"] >= today)] if isinstance(items, list) else []


def task_add(text):
    text = " ".join(str(text or "").split())[:200]
    if not text:
        return "What should I add?"
    with _lock:
        items = tasks()
        if any(t["text"].lower() == text.lower() and not t.get("done") for t in items):
            return f"'{text}' is already on your list."
        _save("tasks.json", (items + [{"id": uuid.uuid4().hex[:8], "text": text}])[-300:])
    return f"Added '{text}' to your to-do list."


def _find_task(which, items):
    which = " ".join(str(which or "").lower().split())
    exact = [t for t in items if which in (t["id"], t["text"].lower())]
    return (exact or [t for t in items if which and which in t["text"].lower()] or [None])[0]


def task_done(which, done=True):
    with _lock:
        items = tasks()
        found = _find_task(which, [t for t in items if bool(t.get("done")) != bool(done)])
        if not found:
            return f"I can't find '{which}' on your to-do list."
        if done:
            found["done"] = datetime.date.today().isoformat()
        else:
            found.pop("done", None)
        _save("tasks.json", items)
    left = sum(not t.get("done") for t in items)
    return f"Ticked off '{found['text']}'. {left} left." if done else f"'{found['text']}' is back on your list."


def task_remove(which):
    with _lock:
        items = tasks()
        found = _find_task(which, items)
        if not found:
            return f"I can't find '{which}' on your to-do list."
        _save("tasks.json", [t for t in items if t is not found])
    return f"Removed '{found['text']}'."


def task_list():
    left = [t["text"] for t in tasks() if not t.get("done")]
    return "To do: " + "; ".join(left) if left else "Your to-do list is empty."


# ============================================================================== FOCUS MODE
def _focus():
    state = _load("focus.json", {})
    return state if isinstance(state, dict) else {}


def focus_status():
    """{"on": bool, "until": unix time or None, "held": n}. Ends focus by itself once its time is up."""
    with _lock:
        state = _focus()
        if state.get("on") and state.get("until") and time.time() >= state["until"]:
            state["on"], state["expired"] = False, True
            _save("focus.json", state)
        return {"on": bool(state.get("on")), "until": state.get("until") if state.get("on") else None,
                "held": len(state.get("held", []))}


def in_focus():
    return focus_status()["on"]


def focus_on(minutes=None):
    """Start focus mode, for a number of minutes or until switched off."""
    try:
        minutes = float(minutes) if minutes not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        minutes = None
    if minutes is not None:
        minutes = max(1.0, min(600.0, minutes))
    with _lock:
        state = _focus()
        held = state.get("held", []) if state.get("on") else []
        _save("focus.json", {"on": True, "until": time.time() + minutes * 60 if minutes else None,
                             "started": time.time(), "held": held})
    if minutes:
        return (f"Focus mode on for {minutes:g} minutes, {_title()}. I'll keep quiet and only interrupt for "
                "timers and anything urgent.")
    return f"Focus mode on, {_title()}. I'll keep quiet until you say otherwise - only urgent things get through."


def focus_off():
    """End focus mode. Returns (what to say, held messages)."""
    with _lock:
        state = _focus()
        was_on = state.get("on") or state.pop("expired", False)
        held = state.get("held", [])
        _save("focus.json", {"on": False, "until": None, "held": []})
    return ("Focus mode off." if was_on else "Focus mode wasn't on."), held


def take_expired():
    """True once after focus mode ran out of time by itself (so JOEL can say so and read what was held)."""
    with _lock:
        state = _focus()
        if state.get("expired"):
            state.pop("expired")
            _save("focus.json", state)
            return True
    return False


def hold(message):
    """Keep a message for later instead of interrupting focus."""
    with _lock:
        state = _focus()
        held = state.setdefault("held", [])
        if message not in held:
            held.append(str(message))
        state["held"] = held[-20:]
        _save("focus.json", state)


def held_summary(held):
    if not held:
        return ""
    if len(held) == 1:
        return "While you were focusing: " + held[0]
    return f"While you were focusing, {len(held)} things came up. " + " ".join(held)


URGENT_WORDS = re.compile(r"\b(urgent|urgently|important|asap|emergency|critical|don'?t miss|must)\b", re.I)


def is_urgent_reminder(item):
    """Timers, focus timers and reminders marked urgent break through focus mode."""
    return item.get("kind") in ("timer", "focus") or bool(item.get("urgent")) or \
        bool(URGENT_WORDS.search(str(item.get("text", ""))))


URGENT_ALERTS = re.compile(r"running on fumes|down to \d percent|down to 10 percent|starts in \d+ minute", re.I)


def is_urgent_alert(message):
    """Proactive alerts that still get through: a nearly flat battery, a meeting about to start."""
    return bool(URGENT_ALERTS.search(str(message)))


def focus_mode(action="on", minutes=None):
    """The AI tool: turn focus mode on or off, or say whether it's on."""
    action = str(action or "on").lower()
    if action in ("off", "stop", "end"):
        said, held = focus_off()
        return said + (" " + held_summary(held) if held else " Nothing came up while you were focusing.")
    if action in ("status", "check"):
        s = focus_status()
        if not s["on"]:
            return "Focus mode is off."
        if s["until"]:
            left = max(1, round((s["until"] - time.time()) / 60))
            return f"Focus mode is on, {left} minute{'s' if left != 1 else ''} to go. {s['held']} thing(s) waiting."
        return f"Focus mode is on until you switch it off. {s['held']} thing(s) waiting."
    return focus_on(minutes)


# ============================================================================== HABITS
MILESTONES = [3, 7, 14, 21, 30, 50, 75, 100, 150, 200, 250, 300, 365, 500, 730, 1000]
IRREGULAR = {"drank": "drink", "drunk": "drink", "ran": "run", "went": "go", "gone": "go", "did": "do",
             "done": "do", "slept": "sleep", "ate": "eat", "eaten": "eat", "wrote": "write", "written": "write",
             "took": "take", "taken": "take", "swam": "swim", "rode": "ride", "made": "make", "spoke": "speak",
             "practiced": "practise", "practice": "practise", "practised": "practise", "studied": "study",
             "meditated": "meditate", "stretched": "stretch", "walked": "walk", "jogged": "jog",
             "exercised": "exercise", "worked": "work", "journaled": "journal", "journalled": "journal",
             "flossed": "floss", "cooked": "cook", "learned": "learn", "learnt": "learn", "prayed": "pray",
             "cycled": "cycle", "lifted": "lift", "trained": "train", "read": "read", "brushed": "brush"}
FILLER = {"i", "i've", "ive", "i'm", "im", "have", "has", "had", "today", "tonight", "this", "morning", "evening",
          "my", "the", "a", "an", "some", "just", "already", "did", "do", "done", "went", "go", "for", "to", "of",
          "habit", "streak", "joel", "hey", "please", "log", "check", "in", "mark", "finished", "completed",
          "yes", "again", "it", "and", "got", "get", "at", "least", "all"}


def _norm_word(word):
    word = IRREGULAR.get(word, word)
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            base = word[:-len(suffix)]
            if suffix == "es" and not base.endswith(("s", "x", "z", "ch", "sh")):
                base = word[:-1]  # pages -> page, but boxes -> box
            if suffix == "s" and word.endswith("ss"):
                return word  # glass, class
            if suffix == "ing" and len(base) >= 2 and base[-1] == base[-2]:
                base = base[:-1]  # running -> run
            return IRREGULAR.get(base, base)
    return word


def habit_key(text):
    words = [w for w in re.findall(r"[a-z0-9']+", str(text).lower()) if w not in FILLER]
    words = [_norm_word(w) for w in words]
    words = [w for w in words if w not in FILLER]  # "did" -> "do" etc.
    return " ".join(words).strip()


def _pretty(text):
    text = re.sub(r"\s+", " ", str(text)).strip(" .!?")
    return text[:1].upper() + text[1:60] if text else "Habit"


def _habits():
    data = _load("habits.json", {})
    habits = data.get("habits", {}) if isinstance(data, dict) else {}
    return habits if isinstance(habits, dict) else {}


def _find(habits, text):
    """The saved habit that best matches what was said, or None."""
    key = habit_key(text)
    if not key:
        return None
    if key in habits:
        return key
    words = set(key.split())
    best, best_score = None, 0.0
    for existing, item in habits.items():
        names = {existing, habit_key(item.get("name", ""))}
        for name in names:
            other = set(name.split())
            if not other:
                continue
            score = len(words & other) / len(words | other)
            if words <= other or other <= words:
                score = max(score, 0.75)
            if score > best_score:
                best, best_score = existing, score
    return best if best_score >= 0.5 else None


def _today(now=None):
    return (now or datetime.date.today())


def streak_of(days, today=None):
    """Consecutive days ending today - or yesterday, if today's check-in hasn't happened yet."""
    today = _today(today)
    done = {datetime.date.fromisoformat(d) for d in days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d))}
    day = today if today in done else today - datetime.timedelta(days=1)
    count = 0
    while day in done:
        count += 1
        day -= datetime.timedelta(days=1)
    return count


def best_of(days):
    done = sorted({datetime.date.fromisoformat(d) for d in days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d))})
    best = run = 0
    previous = None
    for day in done:
        run = run + 1 if previous and (day - previous).days == 1 else 1
        best, previous = max(best, run), day
    return best


def next_milestone(streak):
    for m in MILESTONES:
        if streak < m:
            return m
    return (streak // 365 + 1) * 365


def _celebrate(name, streak):
    habit = name.lower()
    title = _title()
    weeks = streak // 7
    span = ("a full week" if streak == 7 else f"{weeks} weeks" if streak % 7 == 0 and streak < 60
            else f"{streak} days")
    lines = [
        f"Splendid, {title}. {span.capitalize()} of {habit} without a single miss. I'm rather proud of you.",
        f"If I may say so, {title}, {streak} days of {habit} in a row is quite the achievement. Well done indeed.",
        f"A milestone, {title}: {streak} consecutive days of {habit}. One does like to see standards maintained.",
        f"Bravo, {title}. That's {span} of {habit}. I've taken the liberty of being impressed.",
    ]
    if streak >= 100:
        lines = [f"{streak} days of {habit}, {title}. Remarkable. Truly. I may have to polish the silverware "
                 "in your honour.",
                 f"Allow me to mark the occasion, {title}: {streak} days of {habit} without fail. Exemplary."]
    return random.choice(lines)


def habit_check_in(habit, day="today"):
    """Log a habit as done today (or yesterday). Creates the habit the first time."""
    if not str(habit or "").strip():
        return "Which habit should I log?"
    today = datetime.date.today()
    when = today - datetime.timedelta(days=1) if str(day).lower().startswith("yester") else today
    with _lock:
        habits = _habits()
        key = _find(habits, habit) or habit_key(habit) or str(habit).lower().strip()
        is_new = key not in habits
        item = habits.setdefault(key, {"name": _pretty(key if is_new and key else habit), "days": [],
                                       "created": today.isoformat()})
        stamp = when.isoformat()
        if stamp in item["days"]:
            streak = streak_of(item["days"])
            return (f"Already logged {item['name'].lower()} for {'today' if when == today else 'yesterday'}, "
                    f"{_title()}. The streak stands at {streak} day{'s' if streak != 1 else ''}.")
        before = streak_of(item["days"])
        item["days"] = sorted(set(item["days"]) | {stamp})[-1500:]
        streak = streak_of(item["days"])
        item["best"] = max(int(item.get("best", 0)), best_of(item["days"]))
        _save("habits.json", {"habits": habits})
    name = item["name"].lower()
    if streak in MILESTONES or (streak > 365 and streak % 365 == 0):
        try:
            import features
            features.play_sound("milestone")
        except Exception as _err:
            errlog.note('lifestyle.habit_check_in', _err)
        return _celebrate(item["name"], streak)
    if is_new:
        return (f"New habit started: {name}. Day one, {_title()}. Check in each day to build the streak.")
    if streak == 1 and before == 0 and len(item["days"]) > 1:
        return f"Logged {name}. The old streak had lapsed, so we begin afresh: day one."
    to_go = next_milestone(streak) - streak
    return (f"Logged {name}. That's {streak} day{'s' if streak != 1 else ''} in a row, {_title()} - "
            f"{to_go} more to reach {next_milestone(streak)}.")


def habit_undo(habit, day="today"):
    """Remove today's (or yesterday's) check-in, e.g. logged by mistake."""
    today = datetime.date.today()
    when = today - datetime.timedelta(days=1) if str(day).lower().startswith("yester") else today
    with _lock:
        habits = _habits()
        key = _find(habits, habit)
        if not key:
            return f"I don't have a habit called '{habit}'."
        item = habits[key]
        if when.isoformat() not in item["days"]:
            return f"{item['name']} wasn't logged for {'today' if when == today else 'yesterday'}."
        item["days"].remove(when.isoformat())
        _save("habits.json", {"habits": habits})
    return f"Removed that check-in. {item['name']} is on {streak_of(item['days'])} day(s) now."


def habit_remove(habit):
    with _lock:
        habits = _habits()
        key = _find(habits, habit)
        if not key:
            return f"I don't have a habit called '{habit}'."
        name = habits.pop(key)["name"]
        _save("habits.json", {"habits": habits})
    return f"Stopped tracking {name.lower()}."


def habits_overview():
    """For the HUD: one entry per habit."""
    today = datetime.date.today().isoformat()
    out = []
    for key, item in _habits().items():
        streak = streak_of(item.get("days", []))
        out.append({"key": key, "name": item.get("name", key), "streak": streak,
                    "done_today": today in item.get("days", []),
                    "best": max(int(item.get("best", 0)), best_of(item.get("days", []))),
                    "next": next_milestone(streak),
                    "prev": max([0] + [m for m in MILESTONES if m <= streak])})
    return sorted(out, key=lambda h: (-h["streak"], h["name"]))


def habit_status(habit=""):
    habits = habits_overview()
    if not habits:
        return "You're not tracking any habits yet. Just tell me when you've done one, like 'I drank water today'."
    if str(habit or "").strip():
        key = _find(_habits(), habit)
        habits = [h for h in habits if h["key"] == key]
        if not habits:
            return f"I don't have a habit called '{habit}'."
    parts = []
    for h in habits:
        state = "done today" if h["done_today"] else ("not yet today" if h["streak"] else "streak lapsed")
        parts.append(f"{h['name']}: {h['streak']} day{'s' if h['streak'] != 1 else ''} ({state}, best {h['best']})")
    return "; ".join(parts) + "."
