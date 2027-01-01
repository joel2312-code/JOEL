"""Closing JOEL's window leaves him running in the tray."""
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]

import hud_web  # noqa: E402
import joel  # noqa: E402


class TrayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "data").mkdir()
        self.note = Path(folder.name) / "data" / "tray_note"
        self.quits, self.launches = [], 0
        self.hud = hud_web.HUD(queue.Queue(), on_close=lambda: (self.quits.append(1), self.hud.close()))
        self.addCleanup(self.hud.server.server_close)
        self.addCleanup(self.hud.close)
        for patch in (mock.patch.object(hud_web, "BASE", Path(folder.name)),
                      mock.patch.object(self.hud, "_launch", side_effect=self.launch)):
            patch.start()
            self.addCleanup(patch.stop)

    def launch(self):
        self.launches += 1
        self.hud.clients.append(queue.Queue())

    def start(self, tray):
        patch = mock.patch.dict(hud_web.os.environ, {"JOEL_TRAY": tray})
        patch.start()
        self.addCleanup(patch.stop)
        self.thread = threading.Thread(target=self.hud.run, daemon=True)
        self.thread.start()
        self.until(lambda: self.hud.clients)

    def close_window(self):
        self.hud.last_client_seen = time.time() - 5
        self.hud.clients.clear()

    def until(self, check):
        deadline = time.time() + 5
        while not check() and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(check())

    def test_stays_and_opens_again(self):
        self.start("1")
        self.hud.mini = True
        self.close_window()
        self.until(self.note.exists)
        self.assertTrue(self.thread.is_alive())
        self.assertEqual((self.quits, self.hud.mini), ([], False))
        self.hud.show()
        self.until(lambda: self.launches == 2)
        time.sleep(1.2)  # the new window counts as open, not as closed again
        self.assertEqual((self.launches, self.quits), (2, []))

    def test_quits_from_the_tray(self):
        self.start("1")
        self.close_window()
        self.until(self.note.exists)
        self.hud.close()
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_closing_quits_without_an_icon(self):
        self.start("0")
        self.close_window()
        self.thread.join(5)
        self.assertEqual((self.thread.is_alive(), self.quits), (False, [1]))

    def test_closing_quits_when_switched_off(self):
        import config
        with mock.patch.object(config, "KEEP_IN_TRAY", False, create=True):
            self.start("1")
            self.close_window()
            self.thread.join(5)
        self.assertEqual((self.thread.is_alive(), self.quits), (False, [1]))

    def test_the_shortcut_opens_the_window(self):
        shown = threading.Event()
        flag = hud_web.BASE / "data" / "control_show"
        flag.touch()
        with mock.patch.object(joel, "BASE", hud_web.BASE):
            threading.Thread(target=joel.watch_supervisor, args=(lambda: None, shown.set), daemon=True).start()
            self.assertTrue(shown.wait(5))
        self.assertFalse(flag.exists())


if __name__ == "__main__":
    unittest.main()
