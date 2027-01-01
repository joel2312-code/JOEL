"""Restarting JOEL must never end in him just closing."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]

import joel  # noqa: E402


class RestartTests(unittest.TestCase):
    """Closing the window also ends main(), which often reaches the exit before the code that asked for the restart."""

    def setUp(self):
        self.codes = []

        def leave(code):
            self.codes.append(code)
            raise SystemExit  # the real exit never returns either

        for patch in (mock.patch.dict(joel.leaving, {"code": 0}), mock.patch.object(joel, "SUPERVISED", True),
                      mock.patch.object(joel.os, "_exit", side_effect=leave)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_restart_wins_when_the_window_closes_first(self):
        with self.assertRaises(SystemExit):
            joel.restart_joel(close_ui=joel.leave)
        self.assertEqual(self.codes, [joel.RESTART_CODE])

    def test_restart_from_the_tray_menu(self):
        self.assertEqual(self.first_exit("control_restart"), joel.RESTART_CODE)

    def test_quit_from_the_tray_menu(self):
        self.assertEqual(self.first_exit("control_quit"), 0)

    def test_closing_the_window_is_a_quit(self):
        with self.assertRaises(SystemExit):
            joel.leave()
        self.assertEqual(self.codes, [0])

    def first_exit(self, flag):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(joel, "BASE", Path(folder)):
            (Path(folder) / "data").mkdir()
            (Path(folder) / "data" / flag).touch()
            done = threading.Event()

            def close_ui():  # main() notices first
                try:
                    joel.leave()
                finally:
                    done.set()

            threading.Thread(target=joel.watch_supervisor, args=(close_ui,), daemon=True).start()
            self.assertTrue(done.wait(5))
        return self.codes[0]


if __name__ == "__main__":
    unittest.main()
