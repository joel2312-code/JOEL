"""
Choose which AI powers JOEL and save its API key.
Run it with scripts/set_api_key.bat (Windows), scripts/set_api_key.command (Mac) or:  python app/set_api_key.py
"""

import ast
import getpass
import json
import re
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)

try:  # python.org Python on a Mac has no root certificates until this is set
    import os as _os
    import certifi as _certifi
    _os.environ.setdefault("SSL_CERT_FILE", _certifi.where())
except ImportError:
    pass
ENV_FILE = BASE / ".env"
CONFIG_FILE = BASE / "config.py"
RUN_SCRIPT = {"Windows": "run_joel.bat", "Darwin": "the JOEL app or run_joel.command"}.get(
    __import__("platform").system(), "./run_joel.sh")


def load_providers():
    """Read the PROVIDERS table straight out of joel.py so the two never disagree."""
    tree = ast.parse((BASE / "app" / "joel.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PROVIDERS" for t in node.targets):
            providers = ast.literal_eval(node.value)
            break
    else:
        raise SystemExit("Couldn't find the provider list in joel.py.")
    if "anthropic" not in providers:  # older joel.py kept Claude separately
        items = list(providers.items())
        items.insert(2, ("anthropic", ("Anthropic Claude", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY",
                                       "claude-sonnet-5-5", "https://console.anthropic.com")))
        providers = dict(items)
    return providers


def read_env():
    if not ENV_FILE.exists():
        return []
    return ENV_FILE.read_text(encoding="utf-8").splitlines()


def save_env_value(name, value):
    lines = [line for line in read_env() if not line.strip().startswith(name + "=")]
    lines.append(f"{name}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def env_value(name):
    for line in read_env():
        if line.strip().startswith(name + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def key_names(name):
    """All .env names holding keys for one provider: GEMINI_API_KEY, GEMINI_API_KEY_2, ..."""
    pattern = re.compile(rf"^{re.escape(name)}(?:_\w+)?$")
    names = []
    for line in read_env():
        var = line.split("=", 1)[0].strip()
        if "=" in line and pattern.match(var) and line.split("=", 1)[1].strip().strip('"').strip("'"):
            names.append(var)
    return names


def saved_keys(name):
    keys = []
    for var in key_names(name):
        for key in env_value(var).split(","):
            if key.strip() and key.strip() not in keys:
                keys.append(key.strip())
    return keys


def add_key(name, key):
    """Save one more key for a provider under the next free name (GEMINI_API_KEY_2, _3...)."""
    if key in saved_keys(name):
        return None
    used = set(key_names(name))
    var = name
    number = 1
    while var in used:
        number += 1
        var = f"{name}_{number}"
    save_env_value(var, key)
    return var


def remove_keys(name):
    pattern = re.compile(rf"^{re.escape(name)}(?:_\w+)?\s*=")
    lines = [line for line in read_env() if not pattern.match(line.strip())]
    ENV_FILE.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def set_config(name, value):
    """Change a NAME = "..." line in config.py, keeping any comment after it."""
    text = CONFIG_FILE.read_text(encoding="utf-8")
    pattern = rf'(?m)^({name}\s*=\s*)"[^"\n]*"'
    if re.search(pattern, text):
        text = re.sub(pattern, lambda m: m.group(1) + json.dumps(value), text, count=1)
    else:
        text = text.rstrip("\n") + f"\n{name} = {json.dumps(value)}\n"
    CONFIG_FILE.write_text(text, encoding="utf-8")


def current_config(name, default=""):
    match = re.search(rf"(?m)^{name}\s*=\s*\"([^\"\n]*)\"", CONFIG_FILE.read_text(encoding="utf-8"))
    return match.group(1) if match else default


def test_key(name, url, key):
    """List the models the key can use. Returns a list, or None if the test failed."""
    headers = {"User-Agent": "JOEL-assistant/1.0"}
    if name == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = f"Bearer {key or 'none'}"
    try:
        request = urllib.request.Request(url.rstrip("/") + "/models", headers=headers)
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8")).get("data", [])
        return [m.get("id", "").replace("models/", "", 1) for m in data if m.get("id")]
    except Exception as error:
        print(f"  (Couldn't check it: {error})")
        return None


def main():
    providers = load_providers()
    names = list(providers)
    current = current_config("BRAIN", "groq")
    current = "anthropic" if current == "claude" else current
    print("\n  Which AI do you want to set up?")
    print("  (Save keys for as many as you like - JOEL switches to the next key when one hits its limit.)\n")
    for number, name in enumerate(names, 1):
        label, _url, key_env, _default, _page = providers[name]
        count = len(saved_keys(key_env)) if key_env else 0
        saved = f" - {count} key{'s' if count != 1 else ''} saved" if count else ""
        marker = "   <- main brain" if name == current else ""
        print(f"   {number:>2}. {label}{saved}{marker}")
    choice = input("\n  Type a number and press Enter: ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(names):
        print("  Nothing changed.")
        return
    name = names[int(choice) - 1]
    label, url, key_env, default, page = providers[name]

    if name == "custom":
        url = input(f"\n  Server address (e.g. http://localhost:1234/v1) [{current_config('CUSTOM_BASE_URL')}]: ").strip() \
            or current_config("CUSTOM_BASE_URL")
        if not url:
            print("  No address given - nothing changed.")
            return
        set_config("CUSTOM_BASE_URL", url)

    key = ""
    if key_env:
        existing = saved_keys(key_env)
        mode = "add"
        if existing:
            print(f"\n  You have {len(existing)} {label} key{'s' if len(existing) != 1 else ''} saved.")
            print("     A = add another key (a backup for when the others hit their limit)")
            print("     R = replace them all with a new key")
            print("     Enter = keep them as they are")
            mode = {"a": "add", "r": "replace"}.get(input("  Your choice: ").strip().lower()[:1], "keep")
        if mode == "keep":
            key = existing[0]
        else:
            if page:
                print(f"\n  Get a key at: {page}")
            optional = " (leave blank if it doesn't need one)" if name == "custom" else ""
            key = getpass.getpass(f"  Paste your {label} key{optional} - it won't show as you paste: ").strip()
            key = key.replace(" ", "")
            if not key and name != "custom":
                print("  No key entered - nothing changed.")
                return
            if key:
                print("\n  Checking...")
                models = test_key(name, url, key)
                if models is not None:
                    print(f"  Works! This key can use {len(models)} models.")
                    shown = [m for m in models if not any(w in m.lower() for w in
                                                           ("embed", "whisper", "tts", "image", "audio",
                                                            "moderation", "guard"))]
                    if shown:
                        print("  Some of them: " + ", ".join(shown[:12]) + (" ..." if len(shown) > 12 else ""))
                if mode == "replace":
                    remove_keys(key_env)
                saved_as = add_key(key_env, key)
                total = len(saved_keys(key_env))
                if saved_as:
                    print(f"  Saved as {saved_as}. {label} now has {total} key{'s' if total != 1 else ''}.")
                else:
                    print("  That key was already saved.")
    elif name != "ollama":
        key = ""

    if name != current:
        make_main = input(f"\n  Make {label} JOEL's main brain? (y = yes, Enter = keep it as a backup): ")
        if make_main.strip().lower()[:1] != "y":
            print(f"\n  Done. {label} is saved as a backup - JOEL will switch to it if his other keys hit their limits.")
            print(f"  Restart JOEL ({RUN_SCRIPT}) for it to take effect.")
            return

    default_text = default or "the first one available"
    model = input(f"\n  Which model? Type its name, or press Enter for auto ({default_text}): ").strip()
    set_config("BRAIN", name)
    set_config("BRAIN_MODEL", model or "auto")
    print(f"\n  Done. JOEL will now think with {label}" + (f" ({model})." if model else "."))
    print(f"  Restart JOEL ({RUN_SCRIPT}) for it to take effect.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Cancelled - nothing changed.")
