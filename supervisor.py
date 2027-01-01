"""
JOEL's supervisor: starts JOEL, keeps him running, and puts an icon in the Windows tray / Mac menu bar.

  * If JOEL crashes he's restarted - up to 3 times in 10 minutes, then you get a message instead
    of an endless loop. Quitting ("Joel, shut down", or Quit in the icon menu) never restarts him.
  * Closing JOEL's window leaves him running. Open JOEL in the icon menu, or his shortcut, opens it again.
  * Once a day it backs up his data (see maintenance.py) and trims oversized logs.
  * The icon menu: Open, Restart, Open log, Open JOEL's folder, Start at login, Quit.

run_joel.bat / run_joel.command / the JOEL app all start JOEL through this file.
(scripts/run_joel_debug.bat still starts app/joel.py directly, with its log on screen.)
"""

import os
import sys
from pathlib import Path

# JOEL's code is in the app/ folder (config.py stays here). It goes first so a stray old copy of a code file
# left in this folder is never loaded instead of the real one.
sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
import errlog  # noqa: E402
import platform
import subprocess
import threading
import time

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
SYSTEM = platform.system()
QUIT_FLAG = DATA / "control_quit"         # JOEL watches for these and closes himself cleanly
RESTART_FLAG = DATA / "control_restart"
SHOW_FLAG = DATA / "control_show"         # open JOEL's window, or bring it to the front
TRAY_NOTE = DATA / "tray_note"            # JOEL's window was closed and he's still running
RESTART_CODE = 3                          # JOEL exits with this to ask for a restart (e.g. after setup)
CRASH_LIMIT, CRASH_WINDOW = 3, 600

os.chdir(BASE)
sys.path.insert(0, str(BASE))
ON_TERMINAL = bool(sys.stdout and hasattr(sys.stdout, "isatty") and sys.stdout.isatty())
if not ON_TERMINAL:  # pythonw / the Mac app: keep our own notes in supervisor.log
    sys.stdout = sys.stderr = open(BASE / "supervisor.log", "a", encoding="utf-8", buffering=1)


def log(text):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}")


def message(title, text):
    """A message box the user will actually see (no console needed)."""
    log(f"{title}: {text}")
    try:
        if SYSTEM == "Windows":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x40 | 0x40000)  # info icon, topmost
        elif SYSTEM == "Darwin":
            import macos
            macos.dialog(title, text)
    except Exception as _err:
        errlog.note('supervisor.message', _err)


def open_path(path):
    if SYSTEM == "Windows":
        os.startfile(str(path))  # noqa: E1101
    elif SYSTEM == "Darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class Supervisor:
    def __init__(self):
        self.child = None
        self.quitting = False
        self.crashes = []
        self.icon = None
        self.told = False  # the "still running" note was shown

    # ---------------------------------------------------------------- JOEL process
    def _python(self):
        exe = Path(sys.executable)
        if SYSTEM == "Windows" and exe.name.lower() == "python.exe" and not ON_TERMINAL:
            quiet = exe.with_name("pythonw.exe")  # no console window
            if quiet.exists():
                return str(quiet)
        return str(exe)

    def _start(self):
        for flag in (QUIT_FLAG, RESTART_FLAG, SHOW_FLAG, TRAY_NOTE):
            try:
                flag.unlink()
            except OSError:
                pass
        env = dict(os.environ, JOEL_SUPERVISED="1", JOEL_TRAY="1" if self.icon is not None else "0")
        kwargs = {}
        if not ON_TERMINAL:
            env["JOEL_WINDOWLESS"] = "1"  # JOEL writes joel.log himself and shows errors in message boxes
            kwargs.update(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if SYSTEM == "Windows":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        self.child = subprocess.Popen([self._python(), str(BASE / "app" / "joel.py")], cwd=BASE, env=env, **kwargs)
        log(f"Started JOEL (pid {self.child.pid}).")

    def loop(self):
        """Run JOEL until he quits on purpose (or keeps crashing)."""
        threading.Thread(target=self._housekeeping, daemon=True).start()
        while not self.quitting:
            self._start()
            code = self.child.wait()
            if self.quitting or code == 0:
                log("JOEL quit.")
                break
            if code == RESTART_CODE:
                log("JOEL asked for a restart.")
                continue
            now = time.time()
            self.crashes = [t for t in self.crashes if now - t < CRASH_WINDOW] + [now]
            log(f"JOEL stopped unexpectedly (exit code {code}).")
            if len(self.crashes) > CRASH_LIMIT:
                message("JOEL stopped", "JOEL crashed several times in a few minutes, so he hasn't been restarted. "
                        f"The details are in joel.log in {BASE}. Start him again when you're ready.")
                break
            time.sleep(2)
        self.quitting = True
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception as _err:
                errlog.note('supervisor.Supervisor.loop', _err)

    def _housekeeping(self):
        while not self.quitting:
            try:
                import maintenance
                maintenance.trim_logs()
                made = maintenance.daily_backup()
                if made:
                    log(f"Daily backup saved: {made}")
            except Exception as error:
                log(f"Housekeeping: {error}")
            for _ in range(3600):
                if self.quitting:
                    return
                self._tray_note()
                time.sleep(1)

    def _tray_note(self):
        """The first time the window is closed, say that JOEL is still running and how to quit him."""
        if not TRAY_NOTE.exists():
            return
        try:
            TRAY_NOTE.unlink()
            if self.icon is not None and not self.told:
                self.told = True
                self.icon.notify("JOEL is still running and can still hear you. Click his icon here to open him, "
                                 "or right-click it and choose Quit JOEL.", "JOEL")
        except Exception as _err:
            errlog.note('supervisor.Supervisor._tray_note', _err)

    # ---------------------------------------------------------------- menu actions
    def _ask_joel(self, flag, wait=8):
        """Ask JOEL to close cleanly (so his HUD window closes too); force it if he doesn't."""
        child = self.child
        if child is None or child.poll() is not None:
            return
        DATA.mkdir(exist_ok=True)
        flag.write_text("1")
        for _ in range(wait * 10):
            if child.poll() is not None:
                return
            time.sleep(0.1)
        child.terminate()

    def show(self, *_):
        ask_to_show()

    def restart(self, *_):
        threading.Thread(target=self._ask_joel, args=(RESTART_FLAG,), daemon=True).start()

    def quit(self, *_):
        self.quitting = True
        threading.Thread(target=lambda: (self._ask_joel(QUIT_FLAG), self.icon and self.icon.stop()),
                         daemon=True).start()

    def toggle_startup(self, *_):
        import startup
        try:
            message("JOEL", startup.disable() if startup.is_enabled() else startup.enable())
        except Exception as error:
            message("JOEL", f"Couldn't change that: {error}")

    # ---------------------------------------------------------------- tray / menu bar
    def run(self):
        try:
            import pystray
            from PIL import Image
        except Exception as error:  # no icon packages: just keep JOEL running
            log(f"No tray icon ({error}).")
            self.loop()
            return
        try:
            import features
            png, _ = features.icon_files()
            image = Image.open(png)
        except Exception as _err:
            errlog.note('supervisor.Supervisor.run', _err)
            image = Image.new("RGBA", (64, 64), (155, 138, 255, 255))
        import startup
        item = pystray.MenuItem
        menu = pystray.Menu(
            item("J.O.E.L.", None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Open JOEL", self.show, default=True),  # also what a click on the icon does
            item("Restart JOEL", self.restart),
            item("Open log", lambda *_: open_path(BASE / "joel.log")),
            item("Open JOEL's folder", lambda *_: open_path(BASE)),
            item("Start at login", self.toggle_startup, checked=lambda _: startup.is_enabled()),
            pystray.Menu.SEPARATOR,
            item("Quit JOEL", self.quit),
        )
        self.icon = pystray.Icon("JOEL", image, "J.O.E.L.", menu)

        self.loop_thread = None

        def setup(icon):
            icon.visible = True
            self.loop_thread = threading.Thread(target=self.loop, daemon=True)
            self.loop_thread.start()

        try:
            self.icon.run(setup=setup)  # macOS needs this on the main thread
        except Exception as error:
            log(f"Tray icon failed ({error}); running without it.")
            self.icon = None
        if self.loop_thread is None:
            self.loop()
        elif not self.quitting:
            self.loop_thread.join()  # the icon went away by itself: keep looking after JOEL
        if self.child is not None and self.child.poll() is None:
            self._ask_joel(QUIT_FLAG)


def ask_to_show():
    """Have the JOEL that's running open his window."""
    try:
        DATA.mkdir(exist_ok=True)
        SHOW_FLAG.write_text("1")
    except OSError as _err:
        errlog.note('supervisor.ask_to_show', _err)


def already_supervised():
    try:
        import macos
        if SYSTEM != "Windows":
            return macos.already_running(DATA / "supervisor.lock")
        import ctypes
        globals()["_mutex"] = ctypes.windll.kernel32.CreateMutexW(None, False, "JOEL_supervisor")
        return ctypes.windll.kernel32.GetLastError() == 183
    except Exception as _err:
        errlog.note('supervisor.already_supervised', _err)
        return False


if __name__ == "__main__":
    if already_supervised():
        log("JOEL is already running: opening his window.")
        ask_to_show()
        sys.exit(0)
    Supervisor().run()
