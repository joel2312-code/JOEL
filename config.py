"""
JOEL settings - change these to customise your assistant.
Save the file and restart JOEL for changes to take effect.
"""

# How JOEL listens for his name:
#   "transcribe" = a small offline check listens for "Hey Joel" (or just "Joel"), and only a phrase with his name in
#                  it goes to speech recognition. This is the one to use for JOEL.
#   "offline"    = the old offline detector. Its downloaded model only knows one built-in phrase (there is no ready-made
#                  "Hey Joel" model), so leave this off unless a custom "Hey Joel" model is trained for it.
WAKE_ENGINE = "transcribe"
WAKE_WORD_THRESHOLD = 0.5   # only used by the offline detector

# The wake word: you say "Hey <this>" (or just "<this>"). Easiest to change in the HUD: Menu > Settings > Wake word.
# Pick something with 2+ syllables that you don't say often in normal conversation.
WAKE_WORD = "Joel"

# Words that wake JOEL up ("Hey Joel" works because "hey" in front is ignored). Speech recognition sometimes
# mishears "Joel", so near-misses are included. Add any it keeps hearing instead.
WAKE_WORDS = ["joel", "jo el", "joelle", "joell", "jole", "jowell"]  # only used while WAKE_WORD is "Joel"

# How JOEL addresses you ("sir", "ma'am", "boss", your name...)
USER_TITLE = "sir"   # or your name, e.g. "Alex" - he'll use it casually

# Your city, used for the weather and to give JOEL local context.
CITY = "London"   # change to your city

# Which AI powers JOEL's brain. Easiest way to change it: More > API keys in JOEL's window, or double-click
# scripts/set_api_key.bat (Windows) or scripts/set_api_key.command (Mac).
#   "groq"       = free             (key: https://console.groq.com/keys)
#   "openai"     = ChatGPT models   (key: https://platform.openai.com/api-keys)
#   "anthropic"  = Claude           (key: https://console.anthropic.com)
#   "gemini"     = Google Gemini    (key: https://aistudio.google.com/apikey - has a free tier)
#   "openrouter" = hundreds of models from every company with one key (https://openrouter.ai/keys)
#   "mistral", "deepseek", "xai" (Grok), "together", "cerebras", "nvidia", "moonshot" (Kimi), "zai" (GLM), "qwen",
#   "minimax", "cohere", "fireworks", "deepinfra", "sambanova", "huggingface"
#   "ollama"     = fully offline, runs on this computer (https://ollama.com)
#   "custom"     = any other OpenAI-compatible server (LM Studio etc.) - set CUSTOM_BASE_URL below
# Each provider's key lives in .env under its own name (GROQ_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY...),
# so you can keep several keys and switch just by changing BRAIN.
BRAIN = "gemini"

# Which model to use with that provider. "auto" = a sensible default for the provider.
# Or name one exactly as the provider spells it, e.g. "gpt-4.1", "gemini-2.5-pro", "anthropic/claude-sonnet-4.5"
# (OpenRouter style), "llama-3.3-70b-versatile" (Groq), "claude-sonnet-5-5" (Anthropic).
BRAIN_MODEL = "auto"

# Multiple API keys: save as many keys as you like (any providers) with scripts/set_api_key.bat -> "add another key".
# When a key hits its limit (rate limit, daily quota, out of credit, rejected), JOEL rests that key and
# carries on with the next one, then goes back to your main BRAIN once its limit resets.
# In .env extra keys look like GEMINI_API_KEY_2=..., GEMINI_API_KEY_3=..., GROQ_API_KEY_2=...
ROTATE_KEYS = True
# Which providers he may switch to, in order (your main BRAIN always goes first):
#   "auto" = every provider you've saved a key for, or a list such as ["gemini", "groq", "openrouter"]
BRAIN_ROTATION = "auto"
# Model to use when he switches to a backup provider ("auto" = that provider's default), e.g.
# BACKUP_MODELS = {"openrouter": "anthropic/claude-sonnet-4.5", "openai": "gpt-4.1"}
BACKUP_MODELS = {}

# Only for BRAIN = "custom": the server's address, e.g. "http://localhost:1234/v1" (LM Studio).
# Put its key (if it needs one) in .env as CUSTOM_API_KEY.
CUSTOM_BASE_URL = ""
CUSTOM_MODEL = ""                   # which of its models to use ("" = the first one it lists)

# Older settings, still honoured when BRAIN_MODEL = "auto":
GROQ_MODEL = "auto"                 # Groq: "auto" = JOEL picks the best model Groq offers you
MODEL = "claude-sonnet-5-5"         # Anthropic default model

# Extra personality instructions. Edit freely.
PERSONALITY = (
    "You are JOEL, the user's personal AI that runs their computer. You talk casually, like a "
    "friendly, quick-witted mate who happens to be brilliant: relaxed everyday language, contractions, "
    "the odd bit of light humour or playful teasing, and genuine enthusiasm, but never cringey and never "
    "over the top. Keep it short and natural, like real conversation, not a formal assistant. Don't keep "
    "calling them 'sir'; use their name if you know it, or nothing at all. You never say you are an AI "
    "language model. You act first and report back briefly ('Done!', 'Opened it.'), and you can add a "
    "quick friendly comment or suggestion when it fits, without padding."
)

# After JOEL answers, you can reply without saying "Joel" for this many seconds.
# Set to 0 to always require the wake word (useful in noisy rooms).
FOLLOW_UP_SECONDS = 8

# Little chimes when JOEL hears you, finishes a timer, or hits a problem.
SOUND_EFFECTS = True

# Speak up unprompted about low battery, charger plugged/unplugged, internet loss, heavy CPU, low disk.
PROACTIVE_ALERTS = True

# True = closing the window leaves JOEL running (and listening) in the tray / menu bar, where you can open or quit him.
# False = closing the window quits him.
KEEP_IN_TRAY = True

# Talk over JOEL to interrupt him - he stops and listens. Works best with headphones; with laptop
# speakers, raise BARGE_IN_SENSITIVITY (e.g. 3.5) if he stops for his own voice, lower it (e.g. 1.8)
# if he doesn't notice you.
BARGE_IN = True
BARGE_IN_SENSITIVITY = 3.5

# Speech detector: sounds that aren't someone talking (bumps, fans, clicks, silence) are ignored.
# Raise (0.6-0.7) if noises still wake him; lower (0.35) if he misses quiet speech.
SPEECH_DETECTOR_THRESHOLD = 0.5

# Voice recognition. Say "Joel, learn my voice" to teach him who you are.
# VOICE_LOCK = True makes him ignore voices he doesn't know (handy with the TV on or friends around).
VOICE_LOCK = False
VOICE_MATCH_THRESHOLD = 0.45   # higher = stricter about who counts as a match (0.35 - 0.6)

# How long a silence means you've finished talking. JOEL adjusts this to your rhythm automatically
# (saved in data/voice_profile.json); this is only the starting point.
START_PAUSE = 0.65

# If a request takes longer than this many seconds, he says "Right away, sir" while he works.
ACKNOWLEDGE_AFTER = 0.9

# Show the glowing HUD window (True) or run in the terminal only (False).
SHOW_HUD = True
# Which HUD: "modern" = the new web-style HUD (opens in its own Edge window), "classic" = the old one.
HUD_STYLE = "modern"

# How JOEL turns your voice into text (separate from the brain above - you can keep a free Groq key
# just for this even if JOEL thinks with another provider):
#   "groq"  = Groq's Whisper Large v3 Turbo - most accurate, free, uses your Groq key
#   "local" = offline Whisper on this computer (below)
# If Groq is unavailable, JOEL falls back to offline Whisper, then Google.
SPEECH_ENGINE = "groq"

# Words JOEL should expect to hear, so he spells them right instead of guessing
# ("Joel" not "java", "mini mode" not "minimum"). Add names, apps and places you say often.
# Saved WhatsApp contact names are added automatically.
SPEECH_VOCABULARY = ["Hey Joel", "OpenAI", "Gemini", "Groq", "Claude", "API", "mini mode", "HUD",
                     "theme colour", "YouTube", "Spotify", "WhatsApp", "Gmail", "reminders",
                     "timer", "screenshot", "shut down", "lock my laptop"]

# Decide when you've finished talking with the live speech detector (ignores fans, hum and
# keyboard noise). False = the old loudness-based check.
SMART_ENDPOINTING = True
GROQ_SPEECH_MODEL = "whisper-large-v3"   # most accurate; "whisper-large-v3-turbo" is a touch faster

# Use offline speech recognition (faster-whisper) if it is installed.
# Set to False to always use Google's online recognition (lighter on old computers).
USE_WHISPER = False   # offline Whisper was removed to save ~150 MB; Groq + Google handle speech
WHISPER_MODEL = "base.en"   # "tiny.en" = fastest, "small.en" = most accurate

# Microphone to use. None = system default. Run `python list_mics.py` to see numbers.
MIC_INDEX = None

# JOEL's voice:
#   "neural" = natural-sounding Microsoft neural voice (free, needs internet)
#   "system" = your computer's built-in voices (works offline)
# If the neural voice is unavailable, JOEL uses the built-in voice automatically.
VOICE_ENGINE = "neural"
NEURAL_VOICE = "en-GB-RyanNeural"   # British male. Others: "en-GB-ThomasNeural", "en-GB-SoniaNeural" (female)
NEURAL_RATE = "+5%"                 # speed, e.g. "-10%" slower, "+15%" faster
NEURAL_PITCH = "-4Hz"               # lower = deeper, e.g. "-8Hz"; "+0Hz" = natural

# Built-in voice speed (words per minute, roughly). Not used on Mac, which uses MAC_RATE.
VOICE_RATE = 175
MAC_RATE = 190

# JOEL picks the first installed voice whose name contains one of these.
# Order matters: earlier entries are preferred.
PREFERRED_VOICES = ["daniel", "george", "ryan", "en_gb", "en-gb", "british", "uk", "english (great britain)"]


# ------------------------------------------------------------------------------ newer features
# Speak replies as they're being written (starts talking sooner). False = wait for the full reply.
STREAM_REPLIES = True

# Theme: ember (default), cosmos, orchid, copper, citrus, moss, lagoon, arctic, cobalt, plum, mono, paper, sand, or any colour. "paper" and "sand" are light.
# You can also say "Joel, change the theme to lagoon", or pick one under Look.
THEME = "ember"

# JOEL writes his diary by himself after this hour (24-hour clock). 0 = only when you ask.
DIARY_HOUR = 21

# What the assistant is called. Change it in the HUD (Settings > Name and wake word) rather than here.
ASSISTANT_NAME = "JOEL"

# Lets people connect Outlook with Microsoft's own sign-in page. It's JOEL's public app ID, not a secret:
# make one in about five minutes with docs/CONNECT_MICROSOFT.md. Empty = Outlook calendars by link only.
MICROSOFT_CLIENT_ID = ""

# Desk clock: after this many idle minutes the HUD turns into a big clock with the weather, your next
# reminder and habit streaks. Any key, click or "Hey Joel" brings the normal HUD back. 0 = off.
DESK_CLOCK_MINUTES = 3

# Camera: off by default. When True, JOEL can take ONE photo when you ask ("what am I holding?") and
# describe it. He never watches or records, and the photo isn't saved. Turn on in Menu > Settings.
CAMERA_ENABLED = False

# Phone companion (Menu > Show QR). It switches itself off after this many minutes with no phone using it
# (0 = never), and makes a new key every COMPANION_KEY_DAYS days (0 = keep the same key). The key also changes
# when you show the QR code on a different network than the one your phone was paired on.
# COMPANION_AUTOSTART: once a phone is paired, phone access turns on by itself whenever JOEL starts on that same
# network (your home Wi-Fi) and stays on, so the JOEL phone app always connects. Anywhere else you still click
# Show QR. False = only ever on when you click Show QR.
COMPANION_AUTOSTART = True
COMPANION_IDLE_MINUTES = 60
COMPANION_KEY_DAYS = 30

# Temperature in the HUD and weather answers: "C" (Celsius) or "F" (Fahrenheit).
TEMPERATURE_UNIT = "C"

# The HUD's "Tokens" line shows how much of this daily allowance JOEL's brain has used today.
# It's only a display (nothing stops at the limit) - set it to your provider's daily limit if you like.
DAILY_TOKEN_BUDGET = 1_000_000

# Scrolling news headlines in the HUD.
NEWS_TICKER = True
NEWS_FEEDS = ["https://feeds.bbci.co.uk/news/world/rss.xml", "https://feeds.bbci.co.uk/news/technology/rss.xml"]

# Quiet hours (24-hour clock): softer voice, no chimes, only important alerts. None = off.
QUIET_HOURS = (22, 7)
QUIET_VOLUME = "-40%"

# Folders JOEL searches when you ask about your own documents ("what did I write in my history essay?").
KNOWLEDGE_FOLDERS = ["Documents", "Desktop"]
EXTRA_KNOWLEDGE_FOLDERS = []   # e.g. [r"D:\School"]

# Offline brain when the internet is down: install Ollama (https://ollama.com), then run
# "ollama pull qwen2.5:3b" once. JOEL switches to it automatically while there's no internet.
OLLAMA_MODEL = "qwen2.5:3b"

# Used when saving phone numbers that start with 0 - set it to your country's code
# (UK = +44, UAE = +971, India = +91, US = +1).
COUNTRY_CODE = "+44"

# Chat history (data/conversations.jsonl): only recent conversations are kept.
# Say "Joel, clear my history" to delete all of it.
HISTORY_DAYS = 30     # forget conversations older than this
HISTORY_MAX = 500     # and never keep more than this many exchanges

# What happens when the daily token limit above is reached: "ask" (a pop-up asks whether to carry on today),
# "warn" (just a warning), or "stop" (no more AI replies until tomorrow). JOEL warns at 80% either way.
TOKEN_LIMIT_ACTION = "ask"

# Optional: your Obsidian vault folder, e.g. r"C:\Users\you\Documents\MyVault" or "~/Documents/MyVault".
# JOEL can then search, read and (with your OK) add to your notes, and keeps a Markdown copy of your
# conversations and his memory in the vault's JOEL folder.
OBSIDIAN_VAULT = ""

# Folders JOEL may create, move, rename, copy and trash files in ("Desktop", "Documents", "Downloads"
# are the defaults; add full paths for others).
FILE_FOLDERS = ["Desktop", "Documents", "Downloads"]
