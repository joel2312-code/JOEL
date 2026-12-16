"""
Quiet error notes.

Lots of JOEL's code is "best effort": if a battery reading, a window title or a sound fails, he carries on.
Those errors used to vanish completely, which made bugs impossible to track down. Now each one is written to
the log (joel.log when he runs without a console) - but only the first few times, so an error inside a loop
that runs every second can't fill the log.
"""

import threading
import traceback

MAX_REPEATS = 3   # how many times the same error from the same place is written before going quiet

_seen = {}
_lock = threading.Lock()


def note(where, error):
    """Write an ignored error to the log. `where` is a short label such as "features.check"."""
    try:
        key = (where, type(error).__name__, str(error)[:200])
        with _lock:
            count = _seen.get(key, 0) + 1
            _seen[key] = count
        if count > MAX_REPEATS:
            return
        last = " (further repeats hidden)" if count == MAX_REPEATS else ""
        frame = traceback.extract_tb(error.__traceback__)[-1:] if error.__traceback__ else []
        place = f" at line {frame[0].lineno}" if frame else ""
        print(f"[ignored] {where}{place}: {type(error).__name__}: {error}{last}", flush=True)
    except Exception:  # logging must never break the caller
        pass


def reset():
    """Forget which errors were already written (used by the tests)."""
    with _lock:
        _seen.clear()
