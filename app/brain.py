"""
JOEL's AI brains: the provider list, API keys and key rotation, model choice, the system prompt, the
OpenAI-style and Anthropic brain classes, and helpers that tidy replies before they are spoken.

Moved out of joel.py so this code can be read and tested on its own. joel.py imports what it needs from here.
"""

import datetime
import json
import os
import platform
import re
import time
import urllib.error
import urllib.request
from pathlib import Path


import config
import errlog
import features
import safety
import skills

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
SYSTEM = platform.system()


# ======================================================================= GROQ MODELS
GROQ_CHAT_PREFERENCE = [
    "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "moonshotai/kimi-k2-instruct-0905",
    "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b", "openai/gpt-oss-20b",
    "meta-llama/llama-4-maverick-17b-128e-instruct", "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.1-8b-instant",
]
GROQ_SPEECH_PREFERENCE = ["whisper-large-v3-turbo", "whisper-large-v3"]
NOT_CHAT_MODELS = ("whisper", "guard", "tts", "playai", "orpheus", "compound", "prompt-guard", "distil")
NOT_CHAT_EXTRA = ("embed", "dall-e", "image", "audio", "realtime", "moderation", "transcribe", "search",
                  "rerank", "ocr", "veo", "imagen", "babbage", "davinci")


# ===================================================================== AI PROVIDERS
# Every provider below speaks the same "OpenAI-style" chat API, so one brain class drives them all.
# Pick one with BRAIN in config.py (or run scripts/set_api_key.bat). Anthropic/Claude has its own class further down.
#   name: (label, API address, key name in .env, default model, where to get a key)
PROVIDERS = {
    "groq":       ("Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "auto",
                   "https://console.groq.com/keys"),
    "openai":     ("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4.1-mini",
                   "https://platform.openai.com/api-keys"),
    "anthropic":  ("Anthropic Claude", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-sonnet-5-5",
                   "https://console.anthropic.com"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "openrouter/auto",
                   "https://openrouter.ai/keys"),
    "gemini":     ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
                   "gemini-3.5-flash-lite", "https://aistudio.google.com/apikey"),
    "mistral":    ("Mistral", "https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-small-latest",
                   "https://console.mistral.ai/api-keys"),
    "deepseek":   ("DeepSeek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat",
                   "https://platform.deepseek.com/api_keys"),
    "xai":        ("xAI Grok", "https://api.x.ai/v1", "XAI_API_KEY", "grok-3-mini", "https://console.x.ai"),
    "together":   ("Together AI", "https://api.together.xyz/v1", "TOGETHER_API_KEY",
                   "meta-llama/Llama-3.3-70B-Instruct-Turbo", "https://api.together.ai/settings/api-keys"),
    "cerebras":   ("Cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", "llama-3.3-70b",
                   "https://cloud.cerebras.ai"),
    "nvidia":     ("NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", "qwen/qwen4-35b-a3b",
                   "https://build.nvidia.com"),
    "moonshot":   ("Kimi", "https://api.moonshot.ai/v1", "MOONSHOT_API_KEY", "kimi-k3",
                   "https://platform.kimi.ai/console/api-keys"),
    "zai":        ("Z.ai GLM", "https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "glm-5.3",
                   "https://z.ai/manage-apikey/apikey-list"),
    "qwen":       ("Alibaba Qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY", "qwen4-max",
                   "https://modelstudio.console.alibabacloud.com/model/settings/api-key"),
    "minimax":    ("MiniMax", "https://api.minimax.io/v1", "MINIMAX_API_KEY", "MiniMax-M4", "https://platform.minimax.io"),
    "cohere":     ("Cohere", "https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY", "command-a-plus-05-2026",
                   "https://dashboard.cohere.com/api-keys"),
    "fireworks":  ("Fireworks AI", "https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY",
                   "accounts/fireworks/models/kimi-k3", "https://app.fireworks.ai/settings/users/api-keys"),
    "deepinfra":  ("DeepInfra", "https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY",
                   "deepseek-ai/DeepSeek-V4-Flash-0731", "https://deepinfra.com/dash/api_keys"),
    "sambanova":  ("SambaNova", "https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY", "gpt-oss-120b",
                   "https://cloud.sambanova.ai/apis"),
    "huggingface": ("Hugging Face", "https://router.huggingface.co/v1", "HF_TOKEN", "openai/gpt-oss-120b",
                    "https://huggingface.co/settings/tokens/new?ownUserPermissions=inference.serverless.write&tokenType=fineGrained"),
    "ollama":     ("Ollama (offline)", "http://localhost:11434/v1", "", "", "https://ollama.com"),
    "lmstudio":   ("LM Studio (offline)", "http://localhost:1234/v1", "", "", "https://lmstudio.ai"),
    "custom":     ("Custom", "", "CUSTOM_API_KEY", "", ""),
}


def brain_provider():
    name = str(getattr(config, "BRAIN", "groq")).strip().lower()
    return "anthropic" if name == "claude" else name


def provider_info(name=None):
    """(label, base URL, key name, default model, key page) for a provider."""
    name = name or brain_provider()
    label, url, key_env, default, page = PROVIDERS[name]
    if name == "custom":
        url = str(getattr(config, "CUSTOM_BASE_URL", "")).strip()
        default = str(getattr(config, "CUSTOM_MODEL", "") or "").strip()
    if name == "ollama":
        default = config.OLLAMA_MODEL
    if name == "anthropic":
        default = getattr(config, "MODEL", default)
    return label, url.rstrip("/"), key_env, default, page


def provider_keys(name):
    """Every key saved for a provider. In .env you can keep as many as you like:
    GEMINI_API_KEY=..., GEMINI_API_KEY_2=..., GEMINI_API_KEY_3=... (or several separated by commas)."""
    key_env = provider_info(name)[2]
    if not key_env:
        return []
    pattern = re.compile(rf"^{re.escape(key_env)}(?:_(\w+))?$")

    def order(var):
        suffix = pattern.match(var).group(1) or ""
        return (suffix != "", int(suffix) if suffix.isdigit() else 10**6, var)

    keys = []
    for var in sorted((v for v in os.environ if pattern.match(v)), key=order):
        for key in os.environ[var].split(","):
            key = key.strip().strip('"').strip("'").replace(" ", "")
            if key and key not in keys:
                keys.append(key)
    return keys


def provider_key(name=None):
    keys = provider_keys(name or brain_provider())
    return keys[0] if keys else ""


def rotation_providers():
    """Which providers JOEL may switch between, main BRAIN first (see BRAIN_ROTATION in config.py)."""
    main = brain_provider()
    if not getattr(config, "ROTATE_KEYS", True):
        return [main]
    wanted = getattr(config, "BRAIN_ROTATION", "auto")
    if isinstance(wanted, str):
        # "auto" = the main brain, then every other provider you've saved a key for.
        wanted = [name for name in PROVIDERS if name != "ollama" and (name != "custom" or custom_server())] \
            if wanted.strip().lower() == "auto" else [wanted]
    names = [main]
    for name in wanted:
        name = str(name).strip().lower()
        name = "anthropic" if name == "claude" else name
        if name in PROVIDERS and name not in names:
            names.append(name)
    return names


def custom_server():
    """The address of your own server, if you've added one."""
    return str(getattr(config, "CUSTOM_BASE_URL", "") or "").strip()


def can_think():
    """Is there any AI to use: a saved key, your own server, or an offline one that's running?"""
    return any(slot["key"] != "none" or slot["provider"] == "custom" or local_running(slot["provider"]) for slot in key_pool())


def key_pool():
    """Every (provider, key) pair JOEL can think with, in the order he should try them."""
    pool = []
    for name in rotation_providers():
        keys = provider_keys(name)
        if not keys and ((name in LOCAL_PROVIDERS and name == brain_provider()) or (name == "custom" and custom_server())):
            keys = ["none"]  # local servers usually don't need a key
        for number, key in enumerate(keys, 1):
            pool.append({"provider": name, "key": key, "number": number, "count": len(keys)})
    if getattr(config, "ROTATE_KEYS", True):
        # Offline brains (Ollama, LM Studio) go last as a backup. They're skipped automatically
        # whenever they aren't installed or running (see local_running).
        for name in LOCAL_PROVIDERS:
            if not any(s["provider"] == name for s in pool):
                pool.append({"provider": name, "key": "none", "number": 1, "count": 1})
    return pool


LOCAL_PROVIDERS = ("ollama", "lmstudio")
_local_checked = {}


def local_running(name):
    """Is this offline brain (Ollama / LM Studio) installed, running and holding a model? Checked at most
    every 30 seconds, so JOEL notices quickly when you install, start, stop or delete one."""
    if name not in LOCAL_PROVIDERS:
        return True
    checked = _local_checked.get(name)
    if checked and time.time() - checked[0] < 30:
        return checked[1]
    ok = False
    try:
        if name == "ollama":
            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1) as response:
                ok = bool(json.loads(response.read()).get("models"))
        else:
            with urllib.request.urlopen("http://localhost:1234/v1/models", timeout=1) as response:
                ok = any("embed" not in str(m.get("id", "")).lower()
                         for m in json.loads(response.read()).get("data", []))
    except Exception as _err:
        errlog.note('brain.local_running', _err)
        ok = False
    was = checked[1] if checked else None
    _local_checked[name] = (time.time(), ok)
    if was is not None and was != ok:
        print(f"[brain] {PROVIDERS[name][0]} is {'running again' if ok else 'no longer running'}.")
    return ok


KEY_STATUS_FILE = BASE / "data" / "key_status.json"


def _key_id(provider, key):
    """A short fingerprint, so the status file never contains the key itself."""
    import hashlib
    return provider + ":" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _load_key_status():
    try:
        status = json.loads(KEY_STATUS_FILE.read_text(encoding="utf-8"))
        return {k: v for k, v in status.items() if isinstance(v, (int, float)) and v > time.time()}
    except Exception as _err:
        errlog.note('brain._load_key_status', _err)
        return {}


def _save_key_status(status):
    try:
        KEY_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        live = {k: v for k, v in status.items() if v > time.time()}
        KEY_STATUS_FILE.write_text(json.dumps(live, indent=1), encoding="utf-8")
    except Exception as error:
        print(f"[brain] Couldn't save key status ({error}).")


_model_cache = {}


def provider_models(name=None, refresh=False, key=None):
    """Ask a provider which models this key can use right now (cached)."""
    name = name or brain_provider()
    if name in _model_cache and not refresh:
        return _model_cache[name]
    label, url, _key_env, _default, _page = provider_info(name)
    key = key or provider_key(name) or "none"
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "JOEL-assistant/1.0"}
    if name == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    request = urllib.request.Request(url + "/models", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8")).get("data", [])
        models = [m["id"] for m in data if m.get("active", True)]
        if name == "gemini":
            models = [m.split("/", 1)[1] if m.startswith("models/") else m for m in models]
    except Exception as error:
        print(f"[{name}] Could not list models ({error}).")
        models = []
    _model_cache[name] = models
    return models


def groq_models(refresh=False):
    """Groq's models (still used for speech recognition, web search and screen vision)."""
    return provider_models("groq", refresh)


def is_chat_model(model):
    lowered = model.lower()
    return not any(w in lowered for w in NOT_CHAT_MODELS + NOT_CHAT_EXTRA)


def pick_groq_model(configured, preference, is_candidate, avoid=()):
    available = [m for m in groq_models() if m not in avoid]
    if configured not in ("", "auto") and (configured in available or not available):
        if configured not in avoid:
            return configured
    for model in preference:
        if model in available:
            return model
    candidates = [m for m in available if is_candidate(m)]
    return candidates[0] if candidates else (preference[0] if not available else None)


def configured_model(provider=None):
    """BRAIN_MODEL from config.py ("auto" = the provider's default). BRAIN_MODEL only applies to the
    main BRAIN; backup providers JOEL switches to use their own default (or BACKUP_MODELS)."""
    provider = provider or brain_provider()
    if provider != brain_provider():
        return str((getattr(config, "BACKUP_MODELS", {}) or {}).get(provider, "auto") or "auto").strip()
    model = str(getattr(config, "BRAIN_MODEL", "auto") or "auto").strip()
    if model == "auto" and provider == "groq":
        model = str(getattr(config, "GROQ_MODEL", "auto") or "auto").strip()  # older setting
    return model


def pick_chat_model(avoid=(), provider=None):
    provider = provider or brain_provider()
    if provider == "groq":
        return pick_groq_model(configured_model(provider), GROQ_CHAT_PREFERENCE, is_chat_model, avoid)
    model = configured_model(provider)
    if model in ("", "auto"):
        model = provider_info(provider)[3]
    if model and model not in avoid:
        return model
    # The chosen model doesn't work (or none was set): use the first chat model the provider offers.
    candidates = [m for m in provider_models(provider) if m not in avoid and is_chat_model(m)]
    if provider == "gemini":
        # Prefer real Gemini Flash models; Gemma models are often overloaded and leak their "thoughts".
        candidates.sort(key=lambda m: (not m.startswith("gemini"), "flash" not in m, "preview" in m or "exp" in m))
    return candidates[0] if candidates else None


def pick_speech_model(avoid=()):
    return pick_groq_model(config.GROQ_SPEECH_MODEL, GROQ_SPEECH_PREFERENCE,
                           lambda m: "whisper" in m.lower(), avoid)


# =============================================================================== BRAIN
class BrainError(Exception):
    """An error JOEL can explain out loud."""


def _personality():
    """PERSONALITY from config.py, with the name the user chose in Settings."""
    from audio import assistant_name, renamed
    text = renamed(config.PERSONALITY)
    name = assistant_name()
    return text if name.upper() == "JOEL" else f"{text} Your name is {name}."


def system_prompt():
    now = datetime.datetime.now()
    return (
        f"{_personality()} You address the user as '{config.USER_TITLE}'. "
        f"The current date and time is {now.strftime('%A %d %B %Y, %I:%M %p').replace(' 0', ' ')}. "
        f"The user lives in {config.CITY}. You are running on their "
        f"{'Mac (macOS - Command is the shortcut key, apps live in Applications, files in Finder)' if SYSTEM == 'Darwin' else SYSTEM} computer "
        "and can use tools to act on it. Only use a tool when the request needs it. "
        "Your replies are spoken aloud by a speech synthesiser, so keep them to one to three "
        "short sentences unless asked for more, and never use lists, markdown, emojis, URLs "
        "or symbols that sound odd when read. Say times in 12-hour style (3:30 PM). "
        "After using a tool, confirm briefly what you did, once. "
        "Give a single answer: never repeat or restate a sentence, and don't repeat earlier answers "
        "unless asked. "
        "The user's words come from speech recognition and may contain mistakes; guess "
        "sensibly what they meant. If asked what you can do, give a short, fun overview: opening apps, files, "
        "folders, windows and tabs; weather; live web answers; reminders and timers; remembering things; "
        "music and volume control; screenshots; typing text; seeing the screen; email; calendar; and chatting. "
        "Use look_at_screen whenever the user asks about something on their screen or says 'this'. "
        "Use search_conversations when they ask about something you talked about before."
        + memory_prompt() + screen_prompt() + speaker_prompt()
    )


CURRENT_SPEAKER = {"name": None, "known_voices": [], "typed": False}


def speaker_prompt():
    if CURRENT_SPEAKER["typed"] or not CURRENT_SPEAKER["known_voices"]:
        return ""
    name = CURRENT_SPEAKER["name"]
    if name:
        return (f" By voice, the person talking right now is {name}. Use their name now and then, "
                "and apply remembered facts that relate to them.")
    return (" You don't recognise the voice speaking right now (known voices: "
            + ", ".join(CURRENT_SPEAKER["known_voices"]) + "). It may be someone else.")


def screen_prompt():
    import desktop
    title = desktop.active_window_title()
    return (f" The window the user is currently looking at is titled: '{title}'. Use this when they say "
            "'this', 'here' or ask what they're looking at.") if title else ""


def memory_prompt():
    import memory
    facts = memory.for_prompt(safety.request_text())  # the relevant ones once there are many
    if not facts:
        return ""
    return (" Things the user has asked you to remember (use them naturally when relevant): "
            + "; ".join(facts[-40:]) + ".")


REPEAT_STOPWORDS = {"that", "this", "with", "about", "still", "there", "your", "sir", "and", "the",
                    "is", "it", "its", "it's", "now", "today", "currently", "around", "roughly", "near",
                    "expect", "expected", "will", "be", "a", "an", "of", "in", "at", "to", "for"}


def _facts(sentence):
    words = re.findall(r"[a-z0-9']+", sentence.lower())
    numbers = {w for w in words if any(ch.isdigit() for ch in w)}
    content = {w for w in words if w not in REPEAT_STOPWORDS and len(w) > 2 and w not in numbers}
    return numbers, content


THEMES_AVAILABLE = ["cosmos", "orchid", "ember", "copper", "citrus", "moss", "lagoon", "arctic", "cobalt", "plum", "mono", "paper", "sand"]
OLD_THEMES = {"iron": "ember", "violet": "plum", "arc": "cobalt", "frost": "arctic", "matrix": "moss", "stealth": "mono"}
# Any of these (or a #hex code) can be JOEL's colour too: "change your colour to hot pink".
COLOUR_NAMES = {
    "aliceblue": "#f0f8ff", "amber": "#ffbf00", "antiquewhite": "#faebd7", "aqua": "#00ffff",
    "aquamarine": "#7fffd4", "azure": "#f0ffff", "baby blue": "#89cff0", "baby pink": "#f4c2c2",
    "beige": "#f5f5dc", "bisque": "#ffe4c4", "black": "#000000", "blanchedalmond": "#ffebcd",
    "blood red": "#c00000", "blue": "#0000ff", "blueviolet": "#8a2be2", "bright blue": "#1e90ff",
    "bright green": "#66ff00", "bright red": "#ff2a2a", "bronze": "#cd7f32", "brown": "#a52a2a",
    "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00", "cherry red": "#d2042d",
    "chocolate": "#d2691e", "copper": "#b87333", "coral": "#ff7f50", "cornflowerblue": "#6495ed",
    "cornsilk": "#fff8dc", "crimson": "#dc143c", "cyan": "#00ffff", "cyan blue": "#00b7eb",
    "dark purple": "#7b2cbf", "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9", "darkgreen": "#006400", "darkgrey": "#a9a9a9", "darkkhaki": "#bdb76b",
    "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f", "darkorange": "#ff8c00", "darkorchid": "#9932cc",
    "darkred": "#8b0000", "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f", "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1", "darkviolet": "#9400d3",
    "deeppink": "#ff1493", "deepskyblue": "#00bfff", "dimgray": "#696969", "dimgrey": "#696969",
    "dodgerblue": "#1e90ff", "electric blue": "#7df9ff", "emerald": "#50c878", "firebrick": "#b22222",
    "floralwhite": "#fffaf0", "forestgreen": "#228b22", "fuchsia": "#ff00ff", "gainsboro": "#dcdcdc",
    "ghostwhite": "#f8f8ff", "gold": "#ffd700", "goldenrod": "#daa520", "gray": "#808080", "green": "#008000",
    "greenyellow": "#adff2f", "grey": "#808080", "honeydew": "#f0fff0", "hotpink": "#ff69b4",
    "indianred": "#cd5c5c", "indigo": "#4b0082", "iron man red": "#ff5a45", "ivory": "#fffff0",
    "joel blue": "#38c6ff", "khaki": "#f0e68c", "lavender": "#b57edc", "lavenderblush": "#fff0f5",
    "lawngreen": "#7cfc00", "lemonchiffon": "#fffacd", "light purple": "#cbc3e3", "lightblue": "#add8e6",
    "lightcoral": "#f08080", "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3",
    "lightgreen": "#90ee90", "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa", "lightslategray": "#778899",
    "lightslategrey": "#778899", "lightsteelblue": "#b0c4de", "lightyellow": "#ffffe0", "lilac": "#c8a2c8",
    "lime": "#00ff00", "limegreen": "#32cd32", "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000",
    "mediumaquamarine": "#66cdaa", "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db",
    "mediumseagreen": "#3cb371", "mediumslateblue": "#7b68ee", "mediumspringgreen": "#00fa9a",
    "mediumturquoise": "#48d1cc", "mediumvioletred": "#c71585", "midnightblue": "#191970", "mint": "#3eb489",
    "mint green": "#98ff98", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead", "navy": "#000080", "neon blue": "#1f51ff", "neon green": "#39ff14",
    "neon orange": "#ff5f1f", "neon pink": "#ff10f0", "neon purple": "#bc13fe", "neon red": "#ff3131",
    "neon yellow": "#ffff33", "oldlace": "#fdf5e6", "olive": "#808000", "olivedrab": "#6b8e23",
    "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6", "palegoldenrod": "#eee8aa",
    "palegreen": "#98fb98", "paleturquoise": "#afeeee", "palevioletred": "#db7093", "papayawhip": "#ffefd5",
    "peachpuff": "#ffdab9", "peru": "#cd853f", "pink": "#ffc0cb", "plum": "#dda0dd", "powderblue": "#b0e0e6",
    "purple": "#800080", "rebeccapurple": "#663399", "red": "#ff0000", "rose": "#ff007f", "rose gold": "#b76e79",
    "rosybrown": "#bc8f8f", "royalblue": "#4169e1", "ruby": "#e0115f", "saddlebrown": "#8b4513",
    "salmon": "#fa8072", "sandybrown": "#f4a460", "sapphire": "#0f52ba", "seagreen": "#2e8b57",
    "seashell": "#fff5ee", "sienna": "#a0522d", "silver": "#c0c0c0", "sky blue": "#87ceeb", "skyblue": "#87ceeb",
    "slateblue": "#6a5acd", "slategray": "#708090", "slategrey": "#708090", "snow": "#fffafa",
    "springgreen": "#00ff7f", "steelblue": "#4682b4", "tan": "#d2b48c", "teal": "#008080", "thistle": "#d8bfd8",
    "tomato": "#ff6347", "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3", "white": "#ffffff",
    "whitesmoke": "#f5f5f5", "yellow": "#ffff00", "yellowgreen": "#9acd32",
}


def parse_colour(text):
    """A preset theme name, or '#rrggbb' for a colour name / hex code / 'rgb(1,2,3)'. None if not a colour."""
    t = re.sub(r"[^\w\s#(),]", " ", str(text or "").lower())
    t = re.sub(r"\b(the|a|an|colou?r|theme|please|shade of|one|mode)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = OLD_THEMES.get(t, t)
    if t in THEMES_AVAILABLE:
        return t
    m = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", t.replace(" ", ""))
    if m:
        h = m.group(1)
        return "#" + (h if len(h) == 6 else "".join(c * 2 for c in h))
    m = re.fullmatch(r"rgb ?\( ?(\d+) ?, ?(\d+) ?, ?(\d+) ?\)", t)
    if m and all(int(x) <= 255 for x in m.groups()):
        return "#" + "".join(f"{int(x):02x}" for x in m.groups())
    for name in (t, t.replace(" ", ""), t.replace("grey", "gray"), t.replace(" ", "").replace("grey", "gray")):
        if name in COLOUR_NAMES:
            return COLOUR_NAMES[name]
    return None


def is_repeat(sentence, earlier):
    """True if a streamed sentence just repeats one already spoken."""
    return remove_repeats(" ".join(list(earlier) + [sentence])) == remove_repeats(" ".join(earlier)) if earlier else False


def remove_repeats(reply):
    """Drop sentences that restate something already said in the same reply."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s*(?=[A-Z])", reply.strip()) if x.strip()]
    kept, seen = [], []
    seen_plain = set()
    for sentence in sentences:
        plain = re.sub(r"[^a-z0-9]", "", sentence.lower())
        if plain in seen_plain:
            continue  # exact repeat
        seen_plain.add(plain)
        numbers, content = _facts(sentence)
        repeat = False
        for old_numbers, old_content in seen:
            same_numbers = len(numbers) >= 2 and numbers <= old_numbers
            shared = len(content & old_content) / max(1, len(content))
            if same_numbers or (len(content) >= 3 and shared >= 0.5):
                repeat = True
                break
        if not repeat:
            kept.append(sentence)
            seen.append((numbers, content))
    return " ".join(kept)


def trim_history(history, limit=30):
    """Keep recent messages, starting from a plain user message."""
    messages = history[-limit:]
    while messages and not (messages[0]["role"] == "user" and isinstance(messages[0]["content"], str)):
        messages = messages[1:]
    return messages


def fit_tool_history(messages, provider, skip_all=False):
    """Make past tool calls acceptable to the provider we're about to send them to.

    Gemini returns a "thought signature" with each tool call (in extra_content) and rejects the
    next request with error 400 if a past tool call comes back without one. Other providers
    don't use that field. So: for other providers, drop it; for Gemini, keep real signatures, and
    give unsigned calls (made by another provider, or whose signature got lost) Google's official
    "skip the check" signature.
    """
    out = []
    for msg in messages:
        calls = msg.get("tool_calls") if msg.get("role") == "assistant" else None
        if calls:
            if provider != "gemini":
                msg = dict(msg, tool_calls=[{k: v for k, v in c.items() if k != "extra_content"} for c in calls])
            elif skip_all or not gemini_signature(calls[0]):  # Gemini signs only the first of parallel calls
                first = dict(calls[0], extra_content={"google": {"thought_signature": SKIP_SIGNATURE}})
                msg = dict(msg, tool_calls=[first] + list(calls[1:]))
        out.append(msg)
    return out


SKIP_SIGNATURE = "skip_thought_signature_validator"  # Google's documented fallback


def gemini_signature(part):
    extra = part.get("extra_content") if isinstance(part, dict) else None
    return ((extra or {}).get("google") or {}).get("thought_signature") if isinstance(extra, dict) else None


TOOL_GROUPS = {
    "always": ["web_answer", "get_weather", "open_app", "open_website", "search_web", "open_file", "open_folder",
               "set_reminder", "set_timer", "remember", "look_at_screen", "search_conversations", "daily_briefing"],
    r"volume|louder|quieter|mute|music|song|track|pause|play|skip|spotify|youtube|listen": [
        "set_volume", "change_volume", "media_control", "play_on_youtube", "play_on_spotify"],
    r"window|tab|switch|minimi|maximi|close|desktop|chrome|edge|browser|this|that|it\b": [
        "list_windows", "switch_to_window", "window_action", "browser_tab"],
    r"file|folder|document|essay|pdf|download|photo|picture|video|latest|newest|word|excel|powerpoint": [
        "open_file", "open_folder", "open_latest_file"],
    r"voice|who am i|recogni|who('s| is) (talking|speaking)": ["learn_voice", "forget_voice", "list_voices",
                                                              "who_is_speaking"],
    r"remember|forget|memory|memories|know about me|my (wife|husband|son|daughter|family|mum|mom|dad|sister|"
    r"brother|friend|birthday|favou?rite)|do you know": ["remember", "forget", "list_memories", "recall_memory"],
    r"remind|reminder|timer|alarm|cancel|focus|study|pomodoro|stopwatch|break": [
        "set_reminder", "list_reminders", "cancel_reminder", "set_timer", "start_focus", "stopwatch"],
    r"battery|lock|sleep|bright|dim|diagnos|status|screenshot|cpu|memory|disk|computer|laptop|pc\b": [
        "system_status", "lock_computer", "sleep_computer", "set_brightness", "run_diagnostics", "take_screenshot"],
    r"cop(y|ied)|clipboard|select|highlight|paste|type|summari|translate|this|explain|fix|proofread": [
        "read_clipboard", "copy_to_clipboard", "get_selected_text", "type_text"],
    r"coin|dice|die\b|random|pick|choose|decide": ["random_choice"],
    r"e-?mail|mail|inbox|gmail|send|reply|message|wrote|from\b": [
        "check_email", "read_email", "send_email", "find_email_address"],
    r"calendar|schedule|event|meeting|class|lesson|appointment|today|tomorrow|week|busy|free|plans": [
        "calendar_events"],
    r"screen|see|look|showing|error|chart|picture|image|page|this|what am i": ["look_at_screen"],
    r"morning|briefing|today|what's up|whats up": ["daily_briefing", "calendar_events", "news_headlines"],
    r"my (notes|document|essay|coursework|homework|file|module|assignment|work)|in my |according to|"
    r"what did i write|my notes|evidence": ["search_documents"],
    r"routine|mode\b": ["run_routine", "create_routine", "delete_routine", "list_routines"],
    r"bold|italic|underline|undo|redo|save|slide|presentation|shortcut|press|key|zoom|refresh|full ?screen": [
        "press_keys"],
    r"tidy|clean ?up|organi[sz]e|sort": ["tidy_downloads", "undo_tidy"],
    r"shut ?down|restart|reboot|sign out|log ?off|turn off the (computer|laptop|pc)": ["power_action"],
    r"wi-?fi|bluetooth|internet off|airplane": ["set_radio"],
    r"disturb|notification|silence|dnd": ["do_not_disturb", "focus_mode"],
    r"focus|concentrat|quiet|distract|interrupt|deep work|leave me|shh|hush|study": ["focus_mode", "start_focus"],
    r"habit|streak|check.?in|\blog\b|\bi(?:'ve| have)? (?:\w+ed|did|drank|went|ran|read|swam|ate|slept|wrote|took|"
    r"had|rode|done)\b|did my": ["habit_check_in", "habit_status", "habit_undo", "habit_remove"],
    r"camera|webcam|holding|in my hand|showing you|show you|look at this|what is this|what's this|whats this|"
    r"can you see|identify|what kind of|photo of|take a (photo|picture)|selfie": ["look_through_camera",
                                                                              "set_camera_access"],
    r"add|put|schedule|book|calendar|event": ["add_calendar_event", "calendar_events"],
    r"whatsapp|text |message|number|contact": ["send_whatsapp", "save_contact", "list_contacts"],
    r"news|headline|happening": ["news_headlines"],
    r"back ?up|restore": ["backup_joel", "restore_joel"],
    r"wrong with you|slow|broken|not working|self.?check|diagnos|problem|bug|error": ["diagnose_myself"],
    r"theme|your name|call yourself|rename|colou?r|red|gold|green|white|purple|look": ["change_theme", "hud_mode", "rename_assistant"],
    r"mini|small|smaller|bigger|full size|hud": ["hud_mode"],
    r"awake|sleep|shut ?down|turn off|in (an|\d+|half)": ["keep_awake", "power_timer"],
    r"battery|charg|plug|break|screen ?time|how long have i|check.?up|slow|workspace|set ?up": [
        "battery_guard", "break_reminder", "screen_time", "laptop_checkup", "open_workspace"],
    r"tool|catch me up|missed|plan my|prep|to.?dos? (from|in)|clipboard|copied|organi[sz]e|rename|tidy|duplicate|copies|space|big files|find (that|the|my|a)|"
    r"weekly|review|copy .*screen|error|slow|wrong with": ["open_tool"],
    r"to.?do|task|my list|tick off|what should i do": ["add_task", "complete_task", "remove_task", "list_tasks"],
    r"diary|journal|mood|feel(ing)?|my day|our day": ["write_diary", "read_diary", "log_mood"],
    r"translat|interpret|arabic|hindi|malayalam|french|spanish|urdu|tamil|german|chinese|language": [
        "start_translation"],
    r"file|folder|document|move|rename|copy|trash|delete|bin\b|create|undo|txt|desktop|downloads|read (the|my|this)": [
        "find_files", "read_file", "create_file", "move_file", "rename_file", "copy_file", "trash_file",
        "undo_file_action"],
    r"excel|spreadsheet|sheet|xlsx|cell|row|column|word doc|docx|report|table|quote|invoice|budget|undo": [
        "excel_read", "excel_create", "excel_edit", "word_read", "word_create", "word_edit", "undo_file_action"],
    r"web ?page|website|article|link|url|https?:|\.com|\.org|\.ae|blog|page": ["read_webpage", "browser_open",
                                                                               "browser_read"],
    r"browser|form|fill|sign ?up|order|buy|book|log ?in|checkout|click|page|site": [
        "browser_open", "browser_read", "browser_click", "browser_type", "browser_back", "browser_close"],
    r"click|button|menu|app\b|field|tab\b|in (this|the) (app|window)|look at|export|toolbar": [
        "app_look", "app_click", "app_menu", "type_text", "press_keys"],
    r"dark mode|light mode|night mode|appearance": ["dark_mode"],
    r"obsidian|vault|my notes|\bnotes?\b|journal|zettel": ["vault_search", "vault_read", "vault_list", "vault_save",
                                                       "apple_note", "notes_read"],
    r"watch|whenever|automatically|as they arrive|keep (my|the) .* (tidy|sorted)|rule": [
        "watch_folder", "list_watch_rules", "remove_watch_rule"],
    r"\bswarm\b": ["tell_swarm"],
    r"apple|reminders? app|text\b|imessage|sms|message": ["apple_reminder", "send_text", "apple_note"],
}


def tools_for(text, previous=()):
    """Pick the tools relevant to a request (plus core ones and those used just before)."""
    lowered = text.lower()
    names = set(TOOL_GROUPS["always"]) | set(previous)
    for pattern, group in TOOL_GROUPS.items():
        if pattern != "always" and re.search(pattern, lowered):
            names.update(group)
    return [t for t in skills.TOOLS if t["name"] in names]


class TemperatureRefused(Exception):
    """Some models only run at their own temperature."""


class OpenAIStyleBrain:
    """AI brain for any provider with an OpenAI-style chat API: Groq, OpenAI, OpenRouter, Gemini,
    Mistral, DeepSeek, xAI, Together, Cerebras, Ollama or your own server (see PROVIDERS)."""

    def __init__(self):
        self.history = features.recent_conversation()
        self.pool = key_pool()
        if not self.pool:
            raise BrainError("I don't have any API keys. Add one under More, then API keys.")
        self.cooldowns = _load_key_status()
        self.models = {}       # provider -> model in use
        self.bad_models = {}   # provider -> models that didn't work
        self.fixed_temperature = set()  # models that refuse to have their temperature set
        self.slot = -1
        main = brain_provider()
        if main in LOCAL_PROVIDERS and not local_running(main):
            print(f"[brain] {provider_info(main)[0]} isn't running on this computer - using another brain instead.")
        self._use(self._first_ready() or 0)
        usable = [s for s in self.pool if local_running(s["provider"])]
        if len(usable) > 1:
            summary = ", ".join(f"{provider_info(p)[0]} x{sum(1 for s in usable if s['provider'] == p)}"
                                for p in dict.fromkeys(s["provider"] for s in usable))
            print(f"[brain] {len(usable)} API keys ready to swap between: {summary}")
        self.tools = [
            {"type": "function",
             "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
            for t in skills.TOOLS
        ]

    # ------------------------------------------------------------------ key rotation
    def _slot_name(self, index=None):
        slot = self.pool[self.slot if index is None else index]
        label = provider_info(slot["provider"])[0]
        return f"{label} key {slot['number']}" if slot["count"] > 1 else label

    def _ready(self, index):
        slot = self.pool[index]
        if not local_running(slot["provider"]):
            return False  # Ollama / LM Studio isn't installed or running: skip it
        return self.cooldowns.get(_key_id(slot["provider"], slot["key"]), 0) <= time.time()

    def reload_keys(self, fresh=None):
        """Keys were added, removed or reordered in the HUD: use them straight away, without a restart."""
        pool = key_pool()
        if not pool:
            return
        if fresh:  # this provider's keys changed: forget what we knew about it
            _model_cache.pop(fresh, None)
            self.models.pop(fresh, None)
            self.bad_models.pop(fresh, None)
            for slot in pool:
                if slot["provider"] == fresh:
                    self.cooldowns.pop(_key_id(fresh, slot["key"]), None)
            _save_key_status(self.cooldowns)
        self.pool, self.slot = pool, -1
        if getattr(self, "pinned", None) not in {s["provider"] for s in pool}:
            self.pinned = None
        pinned = [i for i, s in enumerate(pool) if s["provider"] == self.pinned and self._ready(i)]
        self._use(pinned[0] if pinned else self._first_ready() or 0)

    def _first_ready(self):
        return next((i for i in range(len(self.pool)) if self._ready(i)), None)

    def _use(self, index):
        """Switch to a (provider, key) from the pool."""
        if index == self.slot:
            return
        self.slot = index
        slot = self.pool[index]
        self.provider = slot["provider"]
        self.label, base_url, _key_env, _default, self.key_page = provider_info(self.provider)
        self.URL = base_url + "/chat/completions"
        self.key = slot["key"] or "none"
        if self.provider not in self.models:
            self.models[self.provider] = pick_chat_model(self.bad_models.get(self.provider, ()), self.provider)
        self.model = self.models[self.provider]
        print(f"[brain] Using {self._slot_name()} - model: {self.model}")
        self._changed()

    def _changed(self):
        """Tell the HUD (if it's listening) which API and model are in use now."""
        callback = getattr(self, "on_change", None)
        if callback:
            try:
                callback()
            except Exception as error:
                print(f"[brain] Couldn't update the HUD ({error}).")

    def _prefer_main(self):
        """Go back to the earliest key in the list once its limit has reset."""
        pinned = getattr(self, "pinned", None)
        if pinned:  # the user chose a provider: stay on it (or return to it once its limit resets)
            if self.provider != pinned:
                index = next((i for i, s in enumerate(self.pool) if s["provider"] == pinned and self._ready(i)), None)
                if index is not None:
                    print(f"[brain] {self._slot_name(index)} is available again.")
                    self._use(index)
            return
        index = self._first_ready()
        if index is not None and index < self.slot:
            print(f"[brain] {self._slot_name(index)} is available again.")
            self._use(index)

    # ------------------------------------------------------------------ switching by voice
    def switch_provider(self, name):
        """The user asked for a provider ("switch to Groq"). Stay on it until told otherwise."""
        label = provider_info(name)[0]
        slots = [i for i, s in enumerate(self.pool) if s["provider"] == name]
        if not slots and name in ("ollama", "lmstudio", "custom") and name in PROVIDERS:
            # Local servers (Ollama etc.) don't need a key - add one on the fly so "switch to Ollama" works.
            self.pool.append({"provider": name, "key": "none", "number": 1, "count": 1})
            slots = [len(self.pool) - 1]
        if not slots:
            return f"I don't have a {label} key saved. Add one under More, then API keys, and ask me again."
        if name in LOCAL_PROVIDERS and not local_running(name):
            _local_checked.pop(name, None)  # check again right now, in case it was just started
            if not local_running(name):
                return (f"{label} isn't running on this computer, so I'll stay on {self._slot_name()}. "
                        f"Start it (or install it from {PROVIDERS[name][4]}) and ask me again.")
        ready = [i for i in slots if self._ready(i)]
        self.pinned = name
        self._use(ready[0] if ready else slots[0])
        if not ready:
            return f"Switched to {label}, but it's resting after hitting a limit, so I'll use another one until it's free."
        return f"Switched to {label}. I'm using {self.model} now."

    def unpin_provider(self):
        """Back to the normal order from config.py."""
        self.pinned = None
        index = self._first_ready()
        self._use(index if index is not None else 0)
        return f"Back to normal. I'm on {self._slot_name()} again."

    def test_provider(self, provider=None, model=None):
        """Send a tiny request to one provider (without switching to it). {"ok", "seconds", "model", "error"}."""
        provider = provider or self.provider
        slots = [s for s in self.pool if s["provider"] == provider]
        if not slots:
            return {"ok": False, "error": "No key saved for it", "model": ""}
        _label, base_url, _env, _default, _page = provider_info(provider)
        model = model or self.models.get(provider) or pick_chat_model(self.bad_models.get(provider, ()), provider)
        payload = {"model": model, "max_tokens": 5, "temperature": 0,
                   "messages": [{"role": "user", "content": "Reply with just: OK"}]}
        headers = {"Authorization": f"Bearer {slots[0]['key'] or 'none'}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0"}
        if provider == "anthropic":
            headers.update({"x-api-key": slots[0]["key"], "anthropic-version": "2023-06-01"})
        started = time.time()
        try:
            request = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode(),
                                             headers=headers)
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.loads(response.read().decode("utf-8"))
            ok = bool(data.get("choices"))
            return {"ok": ok, "seconds": round(time.time() - started, 2), "model": str(model),
                    "error": "" if ok else "Empty answer"}
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="ignore")[:200]
            return {"ok": False, "model": str(model), "error": f"Error {error.code}: {body}"}
        except Exception as error:
            return {"ok": False, "model": str(model), "error": f"{type(error).__name__}: {error}"[:200]}

    def provider_status(self):
        others = [provider_info(p)[0] for p in dict.fromkeys(s["provider"] for s in self.pool)
                  if p != self.provider and local_running(p)]
        text = f"I'm using {self.label}, model {self.model}."
        if others:
            text += " I can also switch to " + ", ".join(others[:-1]) + (" or " if len(others) > 1 else "") + others[-1] + "."
        return text

    def _switch_key(self, limit):
        """The current key hit a limit: rest it and move on to the next one that's free."""
        slot = self.pool[self.slot]
        self.cooldowns[_key_id(slot["provider"], slot["key"])] = time.time() + limit.wait
        _save_key_status(self.cooldowns)
        print(f"[brain] {self._slot_name()} {limit.reason} - resting it for {_how_long(limit.wait)}.")
        for step in range(1, len(self.pool)):
            index = (self.slot + step) % len(self.pool)
            if self._ready(index):
                print(f"[brain] Switching to {self._slot_name(index)}.")
                self._use(index)
                return
        waits = [self.cooldowns.get(_key_id(s["provider"], s["key"]), 0) for s in self.pool
                 if local_running(s["provider"])]
        soonest = (min(waits) if waits else time.time() + 60) - time.time()
        if len(self.pool) == 1:
            raise BrainError(f"My {self.label} key {limit.reason}. Add another one under More, then API keys, "
                             "and I'll switch to it automatically next time.")
        raise BrainError(f"All of my API keys have hit their limits. "
                         f"One should be free again in about {_how_long(max(soonest, 1))}.")

    def _endpoint(self):
        """The chosen provider normally; a local Ollama model while the internet is down (if installed)."""
        if time.time() < getattr(self, "offline_until", 0):
            url, model = getattr(self, "offline", (OLLAMA_URL, config.OLLAMA_MODEL))
            return url, model, "local"
        return self.URL, self.model, self.key

    def _request(self, payload):
        url, model, key = self._endpoint()
        payload = dict(payload, model=model)
        payload.pop("reasoning_effort", None)
        if model in self.fixed_temperature:
            payload.pop("temperature", None)
        if key != "local" and self.provider == "groq" and str(model).startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"  # faster replies
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                   "User-Agent": "JOEL-assistant/1.0", "X-Title": "JOEL"}
        if key != "local" and self.provider == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        return urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)

    def write(self, instructions, material, limit=900):
        """One plain piece of writing (the diary, the Tools page): no tools, and nothing added to the conversation."""
        self._prefer_main()
        payload = {"max_tokens": limit, "temperature": 0.6, "messages": [{"role": "system", "content": instructions},
                                                                       {"role": "user", "content": material}]}
        with urllib.request.urlopen(self._request(payload), timeout=60) as response:
            data = json.loads(response.read().decode("utf-8"))
        features.add_tokens((data.get("usage") or {}).get("total_tokens") or (len(instructions) + len(material)) // 4)
        return data["choices"][0]["message"].get("content") or ""

    def _http_error(self, error):
        body = error.read().decode("utf-8", errors="ignore")
        lowered = body.lower()
        print(f"[brain] error {error.code}: {body[:500]}")
        if time.time() < getattr(self, "offline_until", 0):
            raise BrainError(f"My offline brain isn't ready: run 'ollama pull {config.OLLAMA_MODEL}' once.")
        if (error.code in (401, 403) and "model" not in lowered) or "api key not valid" in lowered \
                or "invalid api key" in lowered or "invalid_api_key" in lowered:
            raise KeyLimited("was rejected", 7 * 24 * 3600)  # until you replace the key
        if error.code == 402 or "insufficient_quota" in body or "credit" in lowered or "billing" in lowered:
            raise KeyLimited("is out of credit", 24 * 3600)
        if error.code == 429 or "rate_limit" in lowered or "resource_exhausted" in lowered:
            daily = any(w in lowered for w in ("per day", "perday", "daily", "tokens per day", "rpd", "tpd"))
            raise KeyLimited("hit its daily limit" if daily else "hit its rate limit",
                             _retry_after(error, body) or (3600 if daily else 60))
        if error.code in (500, 502, 503, 504, 529) or "overloaded" in lowered:
            raise KeyLimited("is overloaded", 30)
        if error.code == 400 and ("tool_use_failed" in body or "tool call validation" in lowered):
            raise ToolCallFailed()
        if error.code == 400 and "temperature" in lowered and self.model not in self.fixed_temperature:
            self.fixed_temperature.add(self.model)
            raise TemperatureRefused()
        if error.code == 400 and "thought_signature" in lowered:
            raise SignatureRejected()
        if error.code in (403, 404) or "model_not_found" in body or "decommissioned" in body \
                or "does not exist" in body or "not a valid model" in body:
            raise ModelUnavailable()
        raise BrainError(f"My servers returned an error, code {error.code}.")

    def _open(self, payload):
        """Send a request, moving through the key pool whenever a key hits its limit."""
        network_failures = 0
        while True:
            try:
                return urllib.request.urlopen(self._request(payload), timeout=25)
            except urllib.error.HTTPError as error:
                try:
                    self._http_error(error)
                except TemperatureRefused:
                    continue  # the next request leaves it out
                except KeyLimited as limit:
                    self._switch_key(limit)  # raises BrainError once every key is used up
            except TimeoutError:
                # The internet is fine but this model has stalled: try the next key instead of waiting.
                if len(self.pool) > 1 and internet_ok():
                    self._switch_key(KeyLimited("is stuck right now", 120))
                    continue
                network_failures += 1
                if network_failures >= 2 or not self._go_offline():
                    raise BrainError("I can't reach my servers. Please check the internet connection.")
            except (urllib.error.URLError, ConnectionError):
                if self.provider in LOCAL_PROVIDERS and time.time() >= getattr(self, "offline_until", 0):
                    self._go_offline()  # switches to the next brain, or explains what's wrong
                    continue
                network_failures += 1
                if network_failures >= 2 or not self._go_offline():
                    raise BrainError("I can't reach my servers. Please check the internet connection.")

    def _go_offline(self):
        if self.provider in LOCAL_PROVIDERS:
            _local_checked[self.provider] = (time.time(), False)
            if self.pinned_to_local():
                self.pinned = None  # the brain you picked has gone: fall back to the normal order
            if any(self._ready(i) for i in range(len(self.pool)) if i != self.slot):
                self._switch_key(KeyLimited("isn't running", 30))
                return True
            raise BrainError("My offline brain isn't running, and I don't have another brain to switch to. "
                             "Start Ollama or LM Studio, or add an API key under More, then API keys.")
        if time.time() >= getattr(self, "offline_until", 0):
            backup = offline_backup()
            if backup:
                print(f"[brain] No internet - using the offline model {backup[1]} for a while.")
                self.offline = backup
                self.offline_until = time.time() + 120
                return True
        return False

    def pinned_to_local(self):
        return getattr(self, "pinned", None) in LOCAL_PROVIDERS

    def _post(self, payload):
        with self._open(payload) as response:
            return json.loads(response.read().decode("utf-8"))

    def _post_stream(self, payload, on_text):
        """Stream the reply, passing text to on_text as it arrives. Returns the assembled message."""
        payload = dict(payload, stream=True)
        response = self._open(payload)
        content, calls, signature = [], {}, None
        self.first_token_at = None
        with response:
            for raw in response:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
                if usage:
                    self.last_usage = usage
                if self.first_token_at is None and chunk.get("choices"):
                    self.first_token_at = time.time()
                if chunk.get("error"):
                    problem = str(chunk["error"]).lower()
                    if "tool call validation" in problem or "tool_use_failed" in problem:
                        raise ToolCallFailed()  # the model fumbled an action - ask it again
                    raise BrainError(f"My servers had a problem: {str(chunk['error'])[:120]}")
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if gemini_signature(delta) and not signature:
                        signature = delta["extra_content"]  # Gemini sometimes signs the message, not the call
                    if delta.get("content"):
                        content.append(delta["content"])
                        on_text(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        index = tc.get("index")
                        if index is None:  # some providers (e.g. Gemini) leave the index out
                            known = next((i for i, c in calls.items() if tc.get("id") and c["id"] == tc.get("id")), None)
                            index = known if known is not None else (
                                len(calls) if tc.get("id") else max(calls, default=0))
                        slot = calls.setdefault(index, {"id": "", "type": "function",
                                                                     "function": {"name": "", "arguments": ""}})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["function"]["name"] += fn.get("name") or ""
                        slot["function"]["arguments"] += fn.get("arguments") or ""
                        # Gemini attaches a "thought signature" here and requires it back on the next request.
                        if tc.get("extra_content"):
                            slot["extra_content"] = tc["extra_content"]
        message = {"role": "assistant", "content": "".join(content)}
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls) if calls[i]["function"]["name"]]
            first = message["tool_calls"][0] if message["tool_calls"] else None
            if first is not None and signature and not gemini_signature(first):
                first["extra_content"] = signature
            if not message["tool_calls"]:
                del message["tool_calls"]
        return message

    def _complete(self, use_tools, on_text=None):
        for _attempt in range(3):
            if not self.model:
                raise BrainError(f"{self.label} has no chat models available for this key right now. "
                                 "Set BRAIN_MODEL in config.py to a model name.")
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": system_prompt()}]
                            + fit_tool_history(trim_history(self.history), self.provider,
                                               skip_all=getattr(self, "skip_signatures", False)),
                "max_tokens": 1024,
                "temperature": 0.6,
            }
            if use_tools:
                payload["tools"] = self.tools
                payload["tool_choice"] = "auto"
            started = time.time()
            self.last_usage, self.first_token_at = None, None
            try:
                if on_text and config.STREAM_REPLIES:
                    message = self._post_stream(payload, on_text)
                    self._account(payload, message, started)
                    return message
                data = self._post(payload)
                self.last_usage = data.get("usage")
                message = data["choices"][0]["message"]
                message.pop("reasoning", None)
                calls = message.get("tool_calls")
                if calls and gemini_signature(message) and not gemini_signature(calls[0]):
                    calls[0]["extra_content"] = message.pop("extra_content")
                self._account(payload, message, started)
                return message
            except SignatureRejected:
                if getattr(self, "skip_signatures", False):
                    raise BrainError("Google Gemini rejected my last action. Try asking again.")
                print("[brain] Gemini rejected a thought signature - retrying with the official fallback.")
                self.skip_signatures = True
                continue
            except ModelUnavailable:
                bad = self.bad_models.setdefault(self.provider, set())
                bad.add(self.model)
                print(f"[brain] {self.label} model {self.model} unavailable.")
                provider_models(self.provider, refresh=True, key=self.key)
                self.model = self.models[self.provider] = pick_chat_model(bad, self.provider)
                print(f"[brain] Switching to: {self.model}")
                self._changed()
        raise BrainError(f"I couldn't find a working {self.label} model. Check BRAIN_MODEL in config.py.")

    def ask(self, text, on_sentence=None):
        check_token_limit()
        self._prefer_main()
        self.skip_signatures = False
        skills.TURN += 1
        safety.new_turn(text)
        self.history.append({"role": "user", "content": text})
        splitter = SentenceSplitter(on_sentence) if on_sentence else None
        chosen = tools_for(text, getattr(self, "last_tools", ()))
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["input_schema"]}} for t in chosen]
        self.last_tools = [t["name"] for t in chosen]
        for _ in range(8):  # allow several tool calls in a row (multi-step tasks)
            try:
                message = self._complete(use_tools=True, on_text=splitter.feed if splitter else None)
            except ToolCallFailed:
                print("[brain] The model fumbled an action - asking again.")
                try:
                    message = self._complete(use_tools=True, on_text=splitter.feed if splitter else None)
                except ToolCallFailed:
                    message = self._complete(use_tools=False, on_text=splitter.feed if splitter else None)
            if splitter:
                splitter.flush()
            calls = message.get("tool_calls") or []
            entry = {"role": "assistant", "content": strip_thoughts(message.get("content") or "").strip()}
            if calls:
                entry["tool_calls"] = calls
            self.history.append(entry)
            if not calls:
                return strip_thoughts(message.get("content") or "").strip() or "Done."
            for call in calls:
                name = call["function"]["name"]
                try:
                    arguments = json.loads(call["function"].get("arguments") or "{}") or {}
                except json.JSONDecodeError:
                    arguments = {}
                print(f"[tool] {name}({arguments})")
                result = skills.run(name, arguments)
                print(f"[tool] -> {str(result)[:160]}")
                self.history.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        return "I seem to have got myself in a loop there. Could you ask again?"


def _note(self, command, reply):
    """Record an instantly-handled command so follow-up questions still make sense."""
    self.history += [{"role": "user", "content": command}, {"role": "assistant", "content": reply}]


THOUGHT_BLOCK = re.compile(r"<(thought|thinking|think)>.*?</\1>\s*", re.S | re.I)
THOUGHT_OPEN = re.compile(r"<(thought|thinking|think)>(?!.*</\1>)", re.S | re.I)


def clean_spoken(sentence):
    """Last safety net before JOEL says something: no private notes or stray thought tags."""
    sentence = strip_thoughts(sentence or "")
    if re.match(r"\s*<(thought|thinking|think)>", sentence, re.I):
        return ""  # an unclosed note
    return re.sub(r"</?(thought|thinking|think)>", "", sentence, flags=re.I).strip()


def strip_thoughts(text, partial=False):
    """Remove the model's private <thought>...</thought> notes so they're never spoken."""
    text = THOUGHT_BLOCK.sub("", text or "")
    if not partial:
        text = re.sub(r"<(thought|thinking|think)>.*", "", text, flags=re.S | re.I)
    return text


class SentenceSplitter:
    """Turns streamed text into whole sentences, so JOEL can start speaking the first one early."""

    def __init__(self, on_sentence):
        self.on_sentence = on_sentence
        self.buffer = ""

    ABBREVIATIONS = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Prof|vs|etc|e\.g|i\.e|approx|No)|\b[A-Z])\.$")

    def feed(self, text):
        self.buffer = strip_thoughts(self.buffer + text, partial=True)
        if THOUGHT_OPEN.search(self.buffer):
            return  # inside an unfinished <thought> block - wait for it to close
        while True:
            cut = None
            for match in re.finditer(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(])", self.buffer):
                if match.start() >= 12 and not self.ABBREVIATIONS.search(self.buffer[:match.start()]):
                    cut = match
                    break
            if not cut:
                break
            sentence, self.buffer = self.buffer[:cut.start()], self.buffer[cut.end():]
            self.on_sentence(sentence.strip())

    def flush(self):
        text = strip_thoughts(self.buffer)
        if text.strip():
            self.on_sentence(text.strip())
        self.buffer = ""


def internet_ok():
    """Quick check that the internet works at all (so a slow AI isn't mistaken for no connection)."""
    import socket
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=2).close()
        return True
    except OSError:
        return False


OLLAMA_URL = "http://localhost:11434/v1/chat/completions"
_ollama_checked = {"time": 0, "ok": False}


def ollama_available():
    """Is the free offline AI (Ollama, https://ollama.com) installed and running?"""
    if time.time() - _ollama_checked["time"] < 60:
        return _ollama_checked["ok"]
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as response:
            models = [m.get("name", "") for m in json.loads(response.read()).get("models", [])]
        ok = any(m.split(":")[0] == config.OLLAMA_MODEL.split(":")[0] for m in models)
    except Exception as _err:
        errlog.note('brain.ollama_available', _err)
        ok = False
    _ollama_checked.update(time=time.time(), ok=ok)
    return ok


LMSTUDIO_URL = "http://localhost:1234/v1"


def offline_backup():
    """(chat URL, model) of a local AI that's running: Ollama first, then LM Studio. None if neither."""
    if ollama_available():
        return OLLAMA_URL, config.OLLAMA_MODEL
    try:
        with urllib.request.urlopen(LMSTUDIO_URL + "/models", timeout=1.5) as response:
            models = [m.get("id") for m in json.loads(response.read()).get("data", []) if m.get("id")]
        chat = [m for m in models if "embed" not in m.lower()]
        if chat:
            return LMSTUDIO_URL + "/chat/completions", chat[0]
    except Exception as _err:
        errlog.note('joel.offline_backup', _err)
    return None


class ToolCallFailed(Exception):
    pass


class SignatureRejected(Exception):
    """Gemini didn't accept a past action's thought signature."""


class ModelUnavailable(Exception):
    pass


class KeyLimited(Exception):
    """This API key can't be used for a while (rate limit, daily quota, no credit, rejected)."""

    def __init__(self, reason, wait):
        super().__init__(reason)
        self.reason, self.wait = reason, max(5, float(wait))


def _retry_after(error, body):
    """How long the provider asked us to wait, in seconds (None if it didn't say)."""
    header = error.headers.get("Retry-After") if error.headers else None
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    match = re.search(r'"retryDelay"\s*:\s*"([\d.]+)s"', body)  # Gemini
    if match:
        return float(match.group(1))
    match = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", body)  # Groq, OpenAI
    if match:
        return int(match.group(1) or 0) * 3600 + int(match.group(2) or 0) * 60 + float(match.group(3))
    return None


def _how_long(seconds):
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"


_token_state = {"warned": "", "allowed": ""}


def check_token_limit():
    """Before each AI request: warn at 80% of the daily limit; at 100% ask, warn or stop (Settings)."""
    budget = int(getattr(config, "DAILY_TOKEN_BUDGET", 0) or 0)
    if budget <= 0:
        return
    used, today = features.tokens_today(), datetime.date.today().isoformat()
    action = str(getattr(config, "TOKEN_LIMIT_ACTION", "ask")).lower()
    if used < budget:
        return
    if action == "warn" or _token_state["allowed"] == today or features.load_setting("tokens_allowed") == today:
        return
    if action == "ask" and safety.ask("keep using the AI today",
                                      f"JOEL has used {used:,} of today's {budget:,} tokens. Carry on for the rest "
                                      "of today?"):
        _token_state["allowed"] = today
        features.save_setting("tokens_allowed", today)
        return
    raise BrainError("I've reached today's token limit, so I'm pausing my AI until tomorrow. "
                     "You can raise the limit in Settings.")


def _account(self, payload, message, started):
    """After each reply: remember how fast it was and add its tokens to today's count (for the HUD)."""
    try:
        self.latency = round((self.first_token_at or time.time()) - started, 2)
        usage = getattr(self, "last_usage", None) or {}
        tokens = usage.get("total_tokens") or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
        if not tokens:  # the provider didn't say: estimate (about 4 characters per token)
            sent = sum(len(json.dumps(m.get("content") or "")) for m in payload.get("messages", []))
            sent += len(json.dumps(payload.get("tools") or [])) if payload.get("tools") else 0
            got = len(message.get("content") or "") + len(json.dumps(message.get("tool_calls") or ""))
            tokens = (sent + got) // 4
        used = features.add_tokens(tokens)
        budget = int(getattr(config, "DAILY_TOKEN_BUDGET", 0) or 0)
        today = datetime.date.today().isoformat()
        if budget and used >= budget * 0.8 and _token_state["warned"] != today:
            _token_state["warned"] = today
            callback = getattr(self, "on_warning", None)
            if callback:
                callback(f"Heads up: {used * 100 // budget}% of today's token limit is used.")
        self._changed()
    except Exception as error:
        print(f"[brain] usage: {error}")


OpenAIStyleBrain._account = _account


class AnthropicBrain:
    """Paid brain using Anthropic's Claude API (console.anthropic.com)."""

    def __init__(self):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.history = features.recent_conversation()

    @property
    def model(self):
        chosen = str(getattr(config, "BRAIN_MODEL", "auto") or "auto").strip()
        return config.MODEL if chosen == "auto" else chosen

    def write(self, instructions, material, limit=900):
        """One plain piece of writing (the diary, the Tools page): no tools, and nothing added to the conversation."""
        response = self.client.messages.create(model=self.model, max_tokens=limit, system=instructions,
                                               messages=[{"role": "user", "content": material}])
        return " ".join(b.text for b in response.content if b.type == "text")

    def ask(self, text, on_sentence=None):
        skills.TURN += 1
        safety.new_turn(text)
        reply = self._ask(text)
        if on_sentence:
            on_sentence(reply)
        return reply

    def _ask(self, text):
        a = self.anthropic
        self.history.append({"role": "user", "content": text})
        try:
            for _ in range(6):
                response = self.client.messages.create(
                    model=self.model, max_tokens=500, system=system_prompt(),
                    tools=skills.TOOLS, messages=trim_history(self.history),
                )
                self.history.append({"role": "assistant", "content": response.content})
                if response.stop_reason != "tool_use":
                    reply = " ".join(b.text for b in response.content if b.type == "text").strip()
                    return reply or "Done."
                results = []
                for block in response.content:
                    if block.type == "tool_use":
                        print(f"[tool] {block.name}({block.input})")
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": skills.run(block.name, block.input)})
                self.history.append({"role": "user", "content": results})
        except a.AuthenticationError:
            raise BrainError("My Anthropic API key was rejected.")
        except a.APIConnectionError:
            raise BrainError("I can't reach my servers. Please check the internet connection.")
        except a.APIStatusError as error:
            message = str(getattr(error, "message", error)).lower()
            if "credit" in message or "billing" in message:
                raise BrainError("My Anthropic account is out of credit.")
            raise BrainError(f"My servers returned an error, code {error.status_code}.")
        return "I seem to have got myself in a loop there. Could you ask again?"


GroqBrain = OpenAIStyleBrain  # old name, kept so nothing else breaks
OpenAIStyleBrain.note = _note
AnthropicBrain.note = _note


def make_brain():
    # Claude now runs through the same brain as everyone else (Anthropic's OpenAI-compatible API), so it
    # can share the key pool. The old Claude-only brain is used only if key rotation is switched off.
    # (The separate Anthropic SDK is no longer installed, so Claude always uses this route.)
    return OpenAIStyleBrain()
