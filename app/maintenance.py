"""
Housekeeping that keeps JOEL healthy over months of use: trimming logs and a daily backup.

Daily backups go to iCloud Drive (Mac) or OneDrive (Windows) when you have them, otherwise to
Documents. The newest 14 are kept. API keys (.env), browser cookies, downloaded models and caches are
never included, so a backup is safe to keep in the cloud.
"""

import datetime
import json
import os
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
DATA = BASE / "data"
LOGS = [BASE / "joel.log", BASE / "joel.old.log", BASE / "supervisor.log"]
LOG_LIMIT = 5 * 1024 * 1024        # trim a log once it passes 5 MB...
LOG_KEEP = 1024 * 1024             # ...keeping the newest 1 MB
KEEP_BACKUPS = 14
# Never backed up: browser profiles (cookies), models, caches and anything big or secret.
SKIP_PARTS = {"hud_browser", "browser", "models", "tts_cache", "sounds", "wakeword", "__pycache__", "backups_tmp"}
SKIP_NAMES = {"accounts.json"}  # mailbox passwords and sign-ins
SKIP_SUFFIXES = {".tmp", ".lock", ".onnx", ".log"}


def trim_logs():
    for path in LOGS:
        try:
            if path.exists() and path.stat().st_size > LOG_LIMIT:
                with path.open("rb") as f:
                    f.seek(-LOG_KEEP, os.SEEK_END)
                    tail = f.read()
                cut = tail.find(b"\n")
                path.write_bytes(b"[... older lines trimmed ...]\n" + tail[cut + 1:])
        except OSError:
            pass


def backup_folder():
    """Somewhere that syncs to the cloud if possible."""
    home = Path.home()
    candidates = [home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"]  # iCloud Drive
    for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]))
    candidates += sorted(home.glob("OneDrive*")) + [home / "Documents", home]
    for base in candidates:
        if base.is_dir():
            folder = base / "JOEL Backups"
            try:
                folder.mkdir(parents=True, exist_ok=True)
                return folder
            except OSError:
                continue
    raise OSError("no folder to back up to")


def _files_to_back_up():
    files = [BASE / "config.py", BASE / "notes.txt"]
    if DATA.exists():
        files += [p for p in DATA.rglob("*") if p.is_file()]
    for path in files:
        if not path.exists():
            continue
        relative = path.relative_to(BASE)
        if set(relative.parts) & SKIP_PARTS or path.suffix in SKIP_SUFFIXES or path.name in SKIP_NAMES:
            continue
        if path.stat().st_size > 50 * 1024 * 1024:
            continue
        yield path, relative


def make_backup(name):
    folder = backup_folder()
    target = folder / name
    temporary = target.with_suffix(".partial")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as z:
        for path, relative in _files_to_back_up():
            try:
                z.write(path, relative.as_posix())
            except OSError:
                pass
    temporary.replace(target)
    return target


def daily_backup(force=False):
    """Back up once a day. Returns the backup's path, or None if today's is already done."""
    state_file = DATA / "backup_state.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    today = datetime.date.today().isoformat()
    if state.get("last") == today and not force:
        return None
    target = make_backup(f"JOEL daily {today}.zip")
    old = sorted(target.parent.glob("JOEL daily *.zip"))
    for stale in old[:-KEEP_BACKUPS]:
        try:
            stale.unlink()
        except OSError:
            pass
    DATA.mkdir(exist_ok=True)
    state_file.write_text(json.dumps({"last": today, "path": str(target)}), encoding="utf-8")
    return target


def last_backup():
    try:
        return json.loads((DATA / "backup_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
