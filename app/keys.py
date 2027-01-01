"""
The HUD's API keys page: every AI JOEL can think with, which ones have a key, and adding, removing or switching
between them. Keys are checked with the company first, saved in .env on this computer, and never sent back to the
window: it only ever sees the last four characters.
"""

import os
import re

import brain
import config
import set_api_key


class KeyProblem(RuntimeError):
    """Something the user can act on; the text is shown as it is."""


def _provider(name):
    name = str(name)
    if name not in brain.PROVIDERS:
        raise KeyProblem("Choose an AI from the list.")
    return name


def key_id(name, key):
    return brain._key_id(name, key)


def overview(thinking=None):
    """What the page shows. thinking = the running brain, if there is one."""
    resting = getattr(thinking, "_ready", None)
    shown = []
    for name, (label, _url, key_env, _default, page) in brain.PROVIDERS.items():
        keys = brain.provider_keys(name)
        entry = {"id": name, "label": label, "page": page, "local": name in brain.LOCAL_PROVIDERS, "needs_key": bool(key_env),
                 "keys": [{"id": key_id(name, k), "end": k[-4:] if len(k) >= 12 else ""} for k in keys],
                 "main": name == brain.brain_provider(), "in_use": name == getattr(thinking, "provider", None)}
        if entry["local"]:
            entry["ready"] = brain.local_running(name)
        elif name == "custom":
            entry.update(address=str(getattr(config, "CUSTOM_BASE_URL", "") or ""), model=str(getattr(config, "CUSTOM_MODEL", "") or ""))
            entry["ready"] = bool(entry["address"])
        else:
            entry["ready"] = bool(keys)
        if resting and keys:
            slots = [i for i, s in enumerate(thinking.pool) if s["provider"] == name]
            entry["resting"] = bool(slots) and not any(thinking._ready(i) for i in slots)
        shown.append(entry)
    return shown


def _clean(key):
    key = str(key or "").strip().strip('"').strip("'").strip()
    if re.search(r"[\s,]", key) or not key.isprintable():
        raise KeyProblem("That doesn't look like one key. Copy just the key and paste it again.")
    return key


def save(name, key, address="", model=""):
    """Check a key with the company that made it, then save it. Returns what to tell the user."""
    name, key = _provider(name), _clean(key)
    label, url, key_env, default, _page = brain.PROVIDERS[name]
    if name in brain.LOCAL_PROVIDERS:
        raise KeyProblem(f"{label} doesn't need a key.")
    if name == "custom":
        url = str(address or "").strip().rstrip("/").removesuffix("/chat/completions")
        default = str(model or "").strip()
        if not re.fullmatch(r"https?://[^\s/\"\\]+(/[^\s\"\\]*)?", url):
            raise KeyProblem("Type the server's address. It starts with http:// or https://.")
        if re.search(r"[\s\"\\]", default):
            raise KeyProblem("A model name has no spaces or quotes in it.")
    elif not key:
        raise KeyProblem("Paste the key first.")
    saved = brain.provider_keys(name)
    checked = key or (saved[0] if saved else "")
    _models, problem, note = set_api_key.check_key(name, url, checked, default)
    if problem:
        raise KeyProblem(problem)
    if name == "custom":
        for setting, value in (("CUSTOM_BASE_URL", url), ("CUSTOM_MODEL", default)):
            set_api_key.set_config(setting, value)
            setattr(config, setting, value)
    if key:
        already = key in saved
        var = set_api_key.add_key(key_env, key)
        if var:
            os.environ[var] = key
        if already:
            return f"You already had that {label} key."
    return f"{label} is ready." + (f" {note}" if note else "")


def remove(name, which):
    """Forget one saved key."""
    name = _provider(name)
    label, _url, key_env, _default, _page = brain.PROVIDERS[name]
    if name == "custom" and which == "server":
        set_api_key.remove_keys(key_env)
        for setting in ("CUSTOM_BASE_URL", "CUSTOM_MODEL"):
            set_api_key.set_config(setting, "")
            setattr(config, setting, "")
        kept = []
    else:
        keys = brain.provider_keys(name)
        kept = [k for k in keys if key_id(name, k) != which]
        if len(kept) == len(keys):
            raise KeyProblem("That key is already gone.")
        set_api_key.remove_keys(key_env)
    pattern = re.compile(rf"^{re.escape(key_env)}(?:_\w+)?$")
    for var in [v for v in os.environ if pattern.match(v)]:
        del os.environ[var]
    for key in kept:
        os.environ[set_api_key.add_key(key_env, key)] = key
    return f"Removed. {label} has {len(kept)} key{'s' if len(kept) != 1 else ''} left." if kept else f"Removed {label}."


def make_main(name):
    """The AI JOEL uses first. The others stay as backups."""
    name = _provider(name)
    label = brain.PROVIDERS[name][0]
    ready = next(p["ready"] for p in overview() if p["id"] == name)
    if not ready:
        raise KeyProblem(f"{label} isn't running on this computer. Start it first." if name in brain.LOCAL_PROVIDERS
                         else f"Add {label} first.")
    if name != brain.brain_provider():
        set_api_key.set_config("BRAIN_MODEL", "auto")  # a model name only fits the AI it was chosen for
        config.BRAIN_MODEL = "auto"
    set_api_key.set_config("BRAIN", name)
    config.BRAIN = name
    return f"{label} is JOEL's main brain now."
