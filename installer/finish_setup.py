"""
The last step of the setup wizard. It runs once with JOEL's own Python, after the files are copied.

    python finish_setup.py --base DIR [--names FILE] [--old-config FILE] [--startup on|off] [--extras a,b]

It keeps the choices an update would otherwise lose, saves the names typed in the wizard, and checks
that JOEL's parts load on this computer. It never prints or changes API keys.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

KEPT = ("BRAIN", "BRAIN_MODEL", "CUSTOM_BASE_URL")  # set_api_key.py saves these inside config.py
PARTS = ("tkinter", "numpy", "onnxruntime", "sounddevice", "speech_recognition", "edge_tts", "pyttsx3", "pypdf", "icalendar",
         "recurring_ical_events", "huggingface_hub", "sherpa_onnx", "miniaudio", "tokenizers", "openpyxl", "docx",
         "qrcode", "PIL", "pystray", "uiautomation", "win32api", "win32com.client")
EXTRAS = {"playwright", "anthropic"}  # optional parts JOEL's docs tell people to add


def keep_brain(base, old_config):
    old, new = old_config.read_text(encoding="utf-8", errors="replace"), base / "config.py"
    text = new.read_text(encoding="utf-8")
    for name in KEPT:
        line = rf'(?m)^({name}\s*=\s*)("[^"\n]*")'
        was = re.search(line, old)
        if was:
            text = re.sub(line, lambda m: m.group(1) + was.group(2), text, count=1)
    new.write_text(text, encoding="utf-8")
    (base / "data").mkdir(exist_ok=True)
    (base / "data" / "config_before_update.py").write_text(old, encoding="utf-8")


def save_names(names_file):
    import config
    import prefs
    lines = (names_file.read_text(encoding="utf-8-sig").splitlines() + ["", ""])[:2]
    his = lines[1].strip()
    if his.lower() == "joel":  # the name he already has
        his = ""
    wanted = {"USER_TITLE": lines[0].strip(), "ASSISTANT_NAME": his, "WAKE_WORD": his}
    changed = prefs.update(config, {k: v for k, v in wanted.items() if v})
    print("Saved:", ", ".join(changed) or "nothing")


def check_parts():
    import importlib
    failed = []
    for name in PARTS:
        print("Loading", name)  # if a part takes Python down with it, the log ends with its name
        try:
            importlib.import_module(name)
        except Exception as error:
            failed.append(name)
            print(f"PROBLEM {name}: {type(error).__name__}: {error}")
    print("All parts load." if not failed else f"{len(failed)} parts didn't load.")
    return not failed


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--base", type=Path, required=True)
    args.add_argument("--names", type=Path)
    args.add_argument("--old-config", type=Path)
    args.add_argument("--startup", choices=("on", "off"))
    args.add_argument("--extras", default="")
    args = args.parse_args()
    sys.path[:0] = [str(args.base / "app"), str(args.base)]
    if args.old_config and args.old_config.exists():
        keep_brain(args.base, args.old_config)
    if args.names and args.names.exists():
        save_names(args.names)
    if args.startup:
        import startup
        print(startup.enable() if args.startup == "on" else startup.disable())
    for extra in EXTRAS & set(args.extras.split(",")):  # needs the internet; JOEL works without them
        done = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", extra]).returncode == 0
        print(f"{extra}: {'put back' if done else 'could not be put back'}")
    return 0 if check_parts() else 1


if __name__ == "__main__":
    log = Path(sys.argv[sys.argv.index("--base") + 1]) / "setup.log"
    sys.stdout = sys.stderr = open(log, "w", encoding="utf-8", buffering=1)
    sys.exit(main())
