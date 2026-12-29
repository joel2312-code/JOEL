"""
JOEL's long-term memory: facts about you, recalled by meaning.

  * Facts live in data/memory.json (a plain list, so older JOELs can still read it).
  * Recall by meaning uses a small sentence-embedding model (all-MiniLM-L6-v2, about 23 MB, downloaded
    once in the background). Until it's ready - or if it can't be downloaded - JOEL matches by words.
  * Near-duplicates are skipped ("I live in London" vs "I'm living in London").
  * JOEL notices facts you mention in passing ("my sister is called Maya") and lists them as
    Suggestions in the HUD's Memory panel. They are only saved when you accept them - nothing is
    remembered without you asking.
  * Passwords, card, account and ID numbers and API keys are never stored (see safety.find_secret).
"""

import json
import errlog
import math
import re
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
DATA = BASE / "data"
FACTS = DATA / "memory.json"
VECTORS = DATA / "memory_vectors.json"
SUGGESTIONS = DATA / "memory_suggestions.json"
MAX_FACTS = 500
MODEL_REPO = "Xenova/all-MiniLM-L6-v2"
_lock = threading.RLock()
_model = {"state": "idle", "session": None, "tokenizer": None}


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path, value):
    DATA.mkdir(exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    if path == FACTS:
        try:
            import vault
            vault.mirror_memory(value)  # JOEL/Memory.md in the Obsidian vault, if one is set up
        except Exception as _err:
            errlog.note('memory._save', _err)


# ================================================================================ EMBEDDINGS
def _load_model():
    try:
        import numpy  # noqa: F401
        import onnxruntime
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        model_path = hf_hub_download(MODEL_REPO, "onnx/model_quantized.onnx")
        tokenizer = Tokenizer.from_file(hf_hub_download(MODEL_REPO, "tokenizer.json"))
        tokenizer.enable_truncation(max_length=128)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        _model.update(session=onnxruntime.InferenceSession(model_path, options, providers=["CPUExecutionProvider"]),
                      tokenizer=tokenizer, state="ready")
        print("[memory] Meaning-based recall ready.")
    except Exception as error:
        _model["state"] = "failed"
        print(f"[memory] Meaning-based recall unavailable ({type(error).__name__}: {error}) - matching by words.")


def warm_up():
    """Start loading the model in the background (call once at start-up)."""
    if _model["state"] == "idle":
        _model["state"] = "loading"
        threading.Thread(target=_load_model, daemon=True).start()


def embed(texts):
    """Unit vectors for each text, or None while the model isn't available."""
    if _model["state"] != "ready" or not texts:
        return None
    import numpy as np
    encodings = _model["tokenizer"].encode_batch(list(texts))
    length = max(len(e.ids) for e in encodings)
    ids = np.zeros((len(texts), length), dtype=np.int64)
    mask = np.zeros_like(ids)
    for row, e in enumerate(encodings):
        ids[row, :len(e.ids)] = e.ids
        mask[row, :len(e.ids)] = e.attention_mask
    feeds = {"input_ids": ids, "attention_mask": mask}
    if any(i.name == "token_type_ids" for i in _model["session"].get_inputs()):
        feeds["token_type_ids"] = np.zeros_like(ids)
    hidden = _model["session"].run(None, feeds)[0]
    summed = (hidden * mask[:, :, None]).sum(axis=1) / np.maximum(mask.sum(axis=1, keepdims=True), 1)
    return summed / np.maximum(np.linalg.norm(summed, axis=1, keepdims=True), 1e-9)


STOP = {"the", "a", "an", "is", "are", "my", "i", "me", "to", "of", "and", "in", "on", "for", "it", "that", "this",
        "what", "do", "you", "know", "about", "was", "be", "am", "i'm", "im", "with", "at", "have", "has"}


# Used only until the meaning model is ready: rough word stems plus a few topic links, so
# "what food can't I eat?" still finds "allergic to peanuts".
TOPICS = {
    "family": "wife husband partner son daughter sister brother mum mom mother dad father family kid child "
              "children parent cousin aunt uncle grandma grandpa",
    "food": "food eat eating allergic allergy vegetarian vegan dish meal drink diet halal kosher favourite",
    "work": "work job office company boss manager colleague career engineer works",
    "home": "live lives living home city from house address country",
    "birthday": "birthday born age anniversary",
}
_TOPIC_OF = {}
for _topic, _words_list in TOPICS.items():
    for _w in _words_list.split():
        _TOPIC_OF.setdefault(_w, set()).add(_topic)


def _stem(word):
    for suffix in ("ing", "ies", "ed", "es", "ly", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[:-len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def _words(text):
    raw = [w for w in re.findall(r"[a-z0-9']+", str(text).lower()) if w not in STOP and len(w) > 1]
    found = {_stem(w) for w in raw}
    for w in raw:
        found |= {"#" + t for t in _TOPIC_OF.get(w, ())}
    return found


def _word_similarity(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / math.sqrt(len(wa) * len(wb))


def _vectors_for(facts):
    """Cached vectors for these facts (computing any that are missing)."""
    cache = _load(VECTORS, {})
    missing = [f for f in facts if f not in cache]
    if missing:
        fresh = embed(missing)
        if fresh is None:
            return None
        for fact, vector in zip(missing, fresh):
            cache[fact] = [round(float(x), 5) for x in vector]
        _save(VECTORS, {f: cache[f] for f in facts if f in cache})
    return [cache[f] for f in facts]


def similarities(query, facts):
    if not facts:
        return []
    query_vector, vectors = embed([query]), None
    if query_vector is not None:
        vectors = _vectors_for(facts)
    if vectors is None:
        return [_word_similarity(query, f) for f in facts]
    import numpy as np
    return list(np.asarray(vectors) @ query_vector[0])


# ===================================================================================== FACTS
def facts():
    return [f for f in _load(FACTS, []) if isinstance(f, str)]


def duplicate_of(fact, existing=None):
    existing = facts() if existing is None else existing
    lowered = fact.lower().strip(" .")
    for f in existing:
        if f.lower().strip(" .") == lowered:
            return f
    scores = similarities(fact, existing)
    threshold = 0.9 if _model["state"] == "ready" else 0.85
    best = max(range(len(scores)), key=lambda i: scores[i], default=None)
    return existing[best] if best is not None and scores[best] >= threshold else None


def add(fact):
    """Save a fact. Returns (saved: bool, message)."""
    import safety
    fact = re.sub(r"\s+", " ", str(fact or "")).strip().rstrip(".")
    if not fact:
        return False, "Nothing to remember."
    kind = safety.find_secret(fact)
    if kind:
        return False, f"That looks like {kind}, and I never store those - they're safer in a password manager."
    with _lock:
        existing = facts()
        same = duplicate_of(fact, existing)
        if same:
            return False, f"I already know that ({same})."
        existing.append(fact)
        _save(FACTS, existing[-MAX_FACTS:])
    return True, f"I'll remember that {fact}."


def edit(index, text):
    import safety
    text = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".")
    if not text or safety.find_secret(text):
        return False
    with _lock:
        existing = facts()
        if 0 <= index < len(existing):
            existing[index] = text
            _save(FACTS, existing)
            return True
    return False


def delete(index):
    with _lock:
        existing = facts()
        if 0 <= index < len(existing):
            del existing[index]
            _save(FACTS, existing)
            return True
    return False


def recall(query, limit=8, minimum=0.3):
    """The facts most related to a question, best first."""
    existing = facts()
    scored = sorted(zip(similarities(query, existing), existing), key=lambda p: p[0], reverse=True)
    floor = minimum if _model["state"] == "ready" else 0.15
    return [f for score, f in scored[:limit] if score >= floor]


def for_prompt(request, always_recent=5, limit=15):
    """Which facts to give the AI for this request: all of them while there are few, otherwise the
    relevant ones plus the newest few."""
    existing = facts()
    if len(existing) <= 40:
        return existing
    chosen = recall(request, limit) if request else []
    for f in existing[-always_recent:]:
        if f not in chosen:
            chosen.append(f)
    return chosen


# =============================================================================== SUGGESTIONS
PASSING_FACTS = [
    re.compile(r"\bmy (?:(?:wife|husband|partner|son|daughter|sister|brother|mum|mom|mother|dad|father|boss|"
               r"manager|best friend|dog|cat)(?:'s name)? is|name is) [A-Z][\w'-]+(?: [A-Z][\w'-]+)?", re.I),
    re.compile(r"\b(?:i live in|i'm from|i am from|i work (?:at|for|as)|i'm (?:a|an) [a-z]+ (?:at|by)|"
               r"my birthday is|i'm allergic to|i am allergic to|i'm vegetarian|i'm vegan|i don't eat|"
               r"my favou?rite [a-z ]{2,20} is|call me)\b[^.!?\n]{2,60}", re.I),
]


def notice(user_text):
    """Spot facts mentioned in passing and keep them as suggestions (never saved automatically)."""
    import safety
    text = str(user_text or "")
    if safety.REMEMBER_WORDS.search(text) or safety.find_secret(text):
        return []
    found = []
    for pattern in PASSING_FACTS:
        for match in pattern.finditer(text):
            fact = match.group(0).strip().rstrip(".,")
            fact = re.sub(r"^my\b", "User's", fact, flags=re.I)
            fact = re.sub(r"^(i'm|i am)\b", "User is", fact, flags=re.I)
            fact = re.sub(r"^i work\b", "User works", fact, flags=re.I)
            fact = re.sub(r"^i live\b", "User lives", fact, flags=re.I)
            fact = re.sub(r"^i don't\b", "User doesn't", fact, flags=re.I)
            fact = re.sub(r"^i\b", "User", fact, flags=re.I)
            fact = re.sub(r"^call me\b", "User likes to be called", fact, flags=re.I)
            found.append(fact[0].upper() + fact[1:])
    if not found:
        return []
    with _lock:
        pending = _load(SUGGESTIONS, [])
        known = facts()
        for fact in found:
            if fact not in pending and not duplicate_of(fact, known):
                pending.append(fact)
        _save(SUGGESTIONS, pending[-20:])
    return found


def suggestions():
    return _load(SUGGESTIONS, [])


def resolve_suggestion(index, accept):
    with _lock:
        pending = suggestions()
        if not 0 <= index < len(pending):
            return False
        fact = pending.pop(index)
        _save(SUGGESTIONS, pending)
    if accept:
        add(fact)
    return True
