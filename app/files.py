"""
Local files: find, read, create, move, rename, copy and trash - only inside the folders you allow
(config.FILE_FOLDERS: Desktop, Documents and Downloads by default). Nothing is ever overwritten
(a copy gets "name (2).txt"), and every change can be undone ("Joel, undo that").
Also the watched-folder rules: approved once, they sort new files as they arrive.
"""

import datetime
import json
import os
import platform
import re
import shutil
import threading
import time
from pathlib import Path

import config

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
DATA = BASE / "data"
UNDO = DATA / "file_undo.json"
RULES = DATA / "watch_rules.json"
SYSTEM = platform.system()
_lock = threading.RLock()
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".log", ".py", ".html", ".css", ".js", ".xml", ".yml", ".yaml", ".ini"}


# =================================================================================== FOLDERS
def allowed_roots():
    import desktop
    named = {p.name.lower(): p for p in desktop.personal_folders()}
    roots = []
    for entry in getattr(config, "FILE_FOLDERS", ["Desktop", "Documents", "Downloads"]):
        path = Path(os.path.expanduser(str(entry)))
        if not path.is_absolute():
            path = named.get(str(entry).lower(), Path.home() / str(entry))
        if path.is_dir():
            roots.append(path.resolve())
    for p in desktop.personal_folders():  # OneDrive / iCloud copies of the same folders
        if p.name.lower() in {str(e).lower() for e in getattr(config, "FILE_FOLDERS", [])} and p.resolve() not in roots:
            roots.append(p.resolve())
    return roots


def inside_allowed(path):
    try:
        resolved = Path(path).expanduser().resolve()
    except OSError:
        return False
    return any(resolved == root or root in resolved.parents for root in allowed_roots())


def _folder(name):
    """'Documents', 'Desktop/Projects', a full path... -> an allowed folder Path, or None."""
    name = str(name or "Documents").strip().strip("/\\")
    candidate = Path(os.path.expanduser(name))
    if candidate.is_absolute():
        return candidate.resolve() if candidate.is_dir() and inside_allowed(candidate) else None
    first, _, rest = name.replace("\\", "/").partition("/")
    for root in allowed_roots():
        if root.name.lower() == first.lower():
            path = (root / rest).resolve() if rest else root
            return path if path.is_dir() and inside_allowed(path) else None
    import desktop
    best = None
    for entry in desktop._scan(allowed_roots(), want_folders=True, time_limit=3):
        score = desktop.match_score(name, entry.name)
        if score >= 75 and (best is None or score > best[0]):
            best = (score, entry.path)
    return Path(best[1]).resolve() if best else None


def find(name, kind=None, limit=5):
    """Best matching files in the allowed folders, as Paths (newest first among equal matches)."""
    import desktop
    candidate = Path(os.path.expanduser(str(name)))
    if candidate.is_absolute():
        return [candidate.resolve()] if candidate.is_file() and inside_allowed(candidate) else []
    extensions = desktop.KIND_EXTENSIONS.get(str(kind or "").lower().rstrip("s")) if kind else None
    scored = []
    for entry in desktop._scan(allowed_roots()):
        stem, ext = os.path.splitext(entry.name)
        if extensions and ext.lower() not in extensions:
            continue
        score = max(desktop.match_score(name, stem), desktop.match_score(name, entry.name))
        if score >= 60:
            scored.append((score, desktop._modified(entry.path), Path(entry.path)))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [s[2].resolve() for s in scored[:limit]]


def _one(name, kind=None):
    found = find(name, kind)
    if not found:
        raise FileNotFoundError(f"I couldn't find a file matching '{name}' in "
                                + ", ".join(r.name for r in allowed_roots()) + ".")
    return found[0]


def _unique(path):
    path = Path(path)
    if not path.exists():
        return path
    for n in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path)


def _clean_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(name)).strip(" .")
    if not name:
        raise ValueError("That isn't a usable file name.")
    return name[:150]


def _record(op, **details):
    with _lock:
        try:
            steps = json.loads(UNDO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            steps = []
        steps.append(dict(details, op=op, time=time.time()))
        DATA.mkdir(exist_ok=True)
        UNDO.write_text(json.dumps(steps[-50:], indent=1), encoding="utf-8")


# ===================================================================================== TOOLS
def find_files(name, kind=None):
    try:
        found = find(name, kind, 8)
    except Exception as error:
        return f"Search failed: {error}"
    if not found:
        return f"No files matching '{name}'."
    import desktop
    return "Found: " + "; ".join(f"{p.name} (in {desktop._where(p)})" for p in found)


def read_file(name):
    try:
        path = _one(name)
    except FileNotFoundError as error:
        return str(error)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import office
        return office.excel_read(str(path))
    if path.suffix.lower() in TEXT_TYPES:
        text = path.read_text(encoding="utf-8", errors="replace")
    else:
        import extras
        text = extras.read_text(path) or ""
    if not text.strip():
        return f"{path.name} has no readable text."
    return f"{path.name}:\n" + (text if len(text) <= 8000 else text[:8000] + "\n... (cut off)")


def create_file(name, text="", folder="Documents"):
    try:
        target_folder = _folder(folder)
        if target_folder is None:
            return f"I can only create files in: {', '.join(r.name for r in allowed_roots())}."
        name = _clean_name(name)
        if not Path(name).suffix:
            name += ".txt"
        if Path(name).suffix.lower() == ".docx":
            import office
            return office.word_create(name, text, str(target_folder))
        path = _unique(target_folder / name)
        path.write_text(str(text or ""), encoding="utf-8")
    except (OSError, ValueError) as error:
        return f"Couldn't create it: {error}"
    _record("create", path=str(path))
    return f"Created {path.name} in {target_folder.name}."


def move_file(name, to_folder):
    try:
        source = _one(name)
        destination = _folder(to_folder)
        if destination is None:
            return f"I can only move files within: {', '.join(r.name for r in allowed_roots())}."
        target = _unique(destination / source.name)
        shutil.move(str(source), str(target))
    except (OSError, FileNotFoundError) as error:
        return f"Couldn't move it: {error}"
    _record("move", src=str(source), dst=str(target))
    return f"Moved {source.name} to {destination.name}" + (f" as {target.name}" if target.name != source.name else "") + "."


def rename_file(name, new_name):
    try:
        source = _one(name)
        new_name = _clean_name(new_name)
        if not Path(new_name).suffix:
            new_name += source.suffix
        target = _unique(source.with_name(new_name))
        source.rename(target)
    except (OSError, ValueError, FileNotFoundError) as error:
        return f"Couldn't rename it: {error}"
    _record("move", src=str(source), dst=str(target))
    return f"Renamed {source.name} to {target.name}."


def copy_file(name, to_folder=None):
    try:
        source = _one(name)
        destination = _folder(to_folder) if to_folder else source.parent
        if destination is None:
            return f"I can only copy files within: {', '.join(r.name for r in allowed_roots())}."
        target = _unique(destination / source.name)
        shutil.copy2(str(source), str(target))
    except (OSError, FileNotFoundError) as error:
        return f"Couldn't copy it: {error}"
    _record("create", path=str(target))
    return f"Copied {source.name} to {destination.name}" + (f" as {target.name}" if target.name != source.name else "") + "."


def trash_file(name):
    """Move a file to the Recycle Bin / Trash (never deleted outright)."""
    try:
        path = _one(name)
        _send_to_trash(path)
    except (OSError, FileNotFoundError, RuntimeError) as error:
        return f"Couldn't move it to the {'Recycle Bin' if SYSTEM == 'Windows' else 'Trash'}: {error}"
    _record("trash", path=str(path))
    return f"Moved {path.name} to the {'Recycle Bin' if SYSTEM == 'Windows' else 'Trash'}. Say 'undo' to bring it back."


def _send_to_trash(path):
    path = Path(path)
    if SYSTEM == "Windows":
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

        op = SHFILEOPSTRUCTW(None, 3, str(path) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400, False, None, None)
        if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) != 0 or path.exists():
            raise RuntimeError("Windows refused")
    elif SYSTEM == "Darwin":
        import macos
        macos.osa(f'tell application "Finder" to delete (POSIX file {macos.quote(str(path))} as alias)', timeout=20)
    else:
        trash = Path.home() / ".local/share/Trash/files"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(_unique(trash / path.name)))


def _windows_recycled(original):
    """($R file, $I file) in the Recycle Bin that came from `original`, newest first."""
    found = []
    for info in (Path(original.anchor) / "$Recycle.Bin").glob("*/$I*"):  # $I files hold the original path
        try:
            data = info.read_bytes()
            if int.from_bytes(data[:8], "little") == 2:
                length = int.from_bytes(data[24:28], "little")
                where = data[28:28 + length * 2].decode("utf-16-le").rstrip("\0")
            else:
                where = data[24:24 + 520].decode("utf-16-le").split("\0")[0]
            content = info.with_name("$R" + info.name[2:])
            if Path(where) == original and content.exists():
                found.append((info.stat().st_mtime, content, info))
        except OSError:
            continue
    return [(c, i) for _, c, i in sorted(found, reverse=True)]


def _restore_from_trash(original):
    original = Path(original)
    if SYSTEM == "Windows":
        recycled = _windows_recycled(original)
        if not recycled:
            return False
        content, info = recycled[0]
        shutil.move(str(content), str(_unique(original)))
        try:
            info.unlink()
        except OSError:
            pass
        return True
    trash = Path.home() / (".Trash" if SYSTEM == "Darwin" else ".local/share/Trash/files")
    candidates = sorted(trash.glob(f"{original.stem}*{original.suffix}"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return False
    shutil.move(str(candidates[0]), str(_unique(original)))
    return True


def undo_file_action():
    with _lock:
        try:
            steps = json.loads(UNDO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            steps = []
        if not steps:
            return "There's no file change to undo."
        step = steps.pop()
        UNDO.write_text(json.dumps(steps, indent=1), encoding="utf-8")
    try:
        if step["op"] == "move":
            if not Path(step["dst"]).exists():
                return "The file isn't where I put it any more, so I can't move it back."
            target = _unique(step["src"])
            shutil.move(step["dst"], str(target))
            return f"Undone: {Path(target).name} is back in {Path(target).parent.name}."
        if step["op"] == "create":
            path = Path(step["path"])
            if path.exists():
                _send_to_trash(path)
            return f"Undone: {path.name} moved to the {'Recycle Bin' if SYSTEM == 'Windows' else 'Trash'}."
        if step["op"] == "trash":
            return (f"Undone: {Path(step['path']).name} is back." if _restore_from_trash(step["path"])
                    else "I couldn't find it in the Trash - it may have been emptied.")
        if step["op"] == "office":
            import office
            return office.restore_backup(step)
    except Exception as error:
        return f"Couldn't undo that: {error}"
    return "Nothing to undo."


# ============================================================================ WATCHED FOLDERS
def _rules():
    try:
        return json.loads(RULES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def watch_folder(folder, destination, kinds=""):
    """Add a rule (asked for approval once by the safety layer): new files of these kinds that arrive
    in `folder` are moved to `destination`."""
    source, target = _folder(folder), _folder(destination)
    if source is None or target is None:
        return "Both folders need to be inside " + ", ".join(r.name for r in allowed_roots()) + " and exist."
    import desktop
    extensions = set()
    for kind in re.split(r"[,\s]+", str(kinds or "").lower()):
        if not kind:
            continue
        extensions |= desktop.KIND_EXTENSIONS.get(kind.rstrip("s"), set()) or {("." + kind.lstrip("."))}
    rules = _rules()
    rules.append({"folder": str(source), "destination": str(target), "extensions": sorted(extensions),
                  "since": time.time(), "created": datetime.datetime.now().isoformat(timespec="minutes")})
    DATA.mkdir(exist_ok=True)
    RULES.write_text(json.dumps(rules, indent=1), encoding="utf-8")
    what = ", ".join(sorted(extensions)) if extensions else "all new files"
    return f"Done: {what} arriving in {source.name} will be moved to {target.name}."


def list_watch_rules():
    rules = _rules()
    if not rules:
        return "No watched folders."
    return "Watched folders: " + "; ".join(
        f"{i + 1}. {Path(r['folder']).name} -> {Path(r['destination']).name} "
        f"({', '.join(r['extensions']) or 'all files'})" for i, r in enumerate(rules))


def remove_watch_rule(number):
    rules = _rules()
    try:
        rule = rules.pop(int(number) - 1)
    except (ValueError, IndexError):
        return "There's no rule with that number. " + list_watch_rules()
    RULES.write_text(json.dumps(rules, indent=1), encoding="utf-8")
    return f"Stopped watching {Path(rule['folder']).name}."


def run_watcher(stop_event=None, every=20):
    """Background thread: apply the rules to files that arrived since each rule was made."""
    while not (stop_event and stop_event.is_set()):
        for rule in _rules():
            try:
                folder, destination = Path(rule["folder"]), Path(rule["destination"])
                if not (inside_allowed(folder) and inside_allowed(destination)) or folder == destination:
                    continue
                for entry in os.scandir(folder):
                    if not entry.is_file() or entry.name.startswith((".", "~$")):
                        continue
                    if entry.name.lower().endswith((".crdownload", ".part", ".tmp", ".download")):
                        continue
                    if rule["extensions"] and os.path.splitext(entry.name)[1].lower() not in rule["extensions"]:
                        continue
                    stat = entry.stat()
                    if stat.st_mtime < rule.get("since", 0) or time.time() - stat.st_mtime < 10:
                        continue  # older than the rule, or still being written
                    target = _unique(destination / entry.name)
                    shutil.move(entry.path, str(target))
                    _record("move", src=entry.path, dst=str(target))
                    print(f"[watch] {entry.name} -> {destination.name}")
            except OSError as error:
                print(f"[watch] {error}")
        for _ in range(every):
            if stop_event and stop_event.is_set():
                return
            time.sleep(1)

