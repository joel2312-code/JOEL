"""
Start JOEL when you log in - off until you switch it on (tray/menu-bar icon, Settings, or the
add_to_startup scripts).

Windows: a small JOEL.bat in your Startup folder.  Mac: a Login Item for the JOEL app
(or, if you haven't made the app, a LaunchAgent).
"""

import os
import platform
import subprocess
from pathlib import Path

import errlog

BASE = Path(__file__).resolve().parent.parent  # the JOEL folder (the code itself is in its app/ folder)
SYSTEM = platform.system()
MAC_APP = Path.home() / "Applications" / "JOEL.app"
LAUNCH_AGENT = Path.home() / "Library" / "LaunchAgents" / "io.github.joel.assistant.plist"


def _windows_file():
    return Path(os.environ.get("APPDATA", Path.home())) / "Microsoft/Windows/Start Menu/Programs/Startup/JOEL.bat"


def is_enabled():
    if SYSTEM == "Windows":
        return _windows_file().exists()
    if SYSTEM == "Darwin":
        if LAUNCH_AGENT.exists():
            return True
        try:
            out = subprocess.run(["osascript", "-e", 'tell application "System Events" to get the name of '
                                  'every login item'], capture_output=True, text=True, timeout=10).stdout
            return "JOEL" in [n.strip() for n in out.split(",")]
        except Exception as _err:
            errlog.note('startup.is_enabled', _err)
            return False
    return (Path.home() / ".config/autostart/joel.desktop").exists()


def enable():
    if SYSTEM == "Windows":
        path = _windows_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'@start "" /min "{BASE / "run_joel.bat"}"\r\n', encoding="utf-8")
        return "JOEL will start when you log in to Windows."
    if SYSTEM == "Darwin":
        if MAC_APP.exists():
            script = ('tell application "System Events" to make login item at end with properties '
                      f'{{path:"{MAC_APP}", hidden:false}}')
            if subprocess.run(["osascript", "-e", script], capture_output=True).returncode == 0:
                return "JOEL will start when you log in to your Mac."
        LAUNCH_AGENT.parent.mkdir(parents=True, exist_ok=True)
        python = BASE / "venv" / "bin" / "python"
        LAUNCH_AGENT.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.github.joel.assistant</string>
  <key>ProgramArguments</key><array><string>{python}</string><string>{BASE / "supervisor.py"}</string></array>
  <key>WorkingDirectory</key><string>{BASE}</string>
  <key>RunAtLoad</key><true/>
</dict></plist>
""", encoding="utf-8")
        return "JOEL will start when you log in to your Mac."
    autostart = Path.home() / ".config/autostart/joel.desktop"
    autostart.parent.mkdir(parents=True, exist_ok=True)
    autostart.write_text(f"[Desktop Entry]\nType=Application\nName=JOEL\nExec={BASE / 'run_joel.sh'}\n")
    return "JOEL will start when you log in."


def disable():
    if SYSTEM == "Windows":
        try:
            _windows_file().unlink()
        except OSError:
            pass
    elif SYSTEM == "Darwin":
        subprocess.run(["osascript", "-e", 'tell application "System Events" to delete '
                        '(every login item whose name is "JOEL")'], capture_output=True)
        try:
            LAUNCH_AGENT.unlink()
        except OSError:
            pass
    else:
        try:
            (Path.home() / ".config/autostart/joel.desktop").unlink()
        except OSError:
            pass
    return "JOEL won't start at login any more."
