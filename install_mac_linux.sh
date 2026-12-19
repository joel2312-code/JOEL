#!/usr/bin/env bash
# JOEL installer for macOS and Linux.
#   Mac:   double-click install_mac.command  (or run:  bash install_mac_linux.sh)
#   Linux: bash install_mac_linux.sh
cd "$(dirname "$0")" || exit 1
echo
echo " ================  J.O.E.L.  INSTALLER  ================"
echo

IS_MAC=0
[[ "$(uname)" == "Darwin" ]] && IS_MAC=1

# --- find Python 3.10-3.14 (macOS's own 3.9 is too old; 3.15 doesn't have all of JOEL's parts yet) ---
PY=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3.10 python3 \
                 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
                 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' 2>/dev/null; then
    PY="$candidate"; break
  fi
done
if [[ -z "$PY" && $IS_MAC == 1 ]] && command -v brew >/dev/null 2>&1; then
  echo " Python 3.10-3.14 wasn't found - installing Python 3.12 with Homebrew..."
  brew install python@3.12 && PY="$(brew --prefix)/bin/python3.12"
fi
if [[ -z "$PY" ]]; then
  echo " JOEL needs Python 3.10 to 3.14."
  echo " Install it from https://www.python.org/downloads/ (the macOS installer), then run this again."
  exit 1
fi
echo " Using $("$PY" --version 2>&1) ($PY)"

echo " [1/5] System audio libraries..."
if [[ $IS_MAC == 1 ]]; then
  # The Python packages bring their own audio engine on a Mac, so Homebrew is optional.
  if command -v brew >/dev/null 2>&1; then
    brew list portaudio >/dev/null 2>&1 || brew install portaudio
  else
    echo "   (Homebrew not found - that's fine, skipping.)"
  fi
elif command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y portaudio19-dev python3-venv python3-tk python3-dev espeak-ng libespeak1 alsa-utils mpg123
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y portaudio-devel python3-tkinter python3-devel espeak-ng mpg123
else
  echo " Unknown Linux distribution - please install portaudio, tkinter and espeak yourself."
fi

echo " [2/5] Creating virtual environment..."
if [[ -d venv && ! -x venv/bin/python ]]; then rm -rf venv; fi
# rebuild an environment made with a Python JOEL can't use (e.g. 3.15)
if [[ -x venv/bin/python ]] && ! venv/bin/python -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)' 2>/dev/null; then
  echo " Rebuilding JOEL's Python environment with $PY..."; rm -rf venv
fi
"$PY" -m venv venv || { echo " Could not create the virtual environment."; exit 1; }
source venv/bin/activate

echo " [3/5] Installing JOEL's parts (this takes a few minutes)..."
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements.txt || { echo " Installing failed - see the error above."; exit 1; }

echo " [4/5] Making the scripts double-clickable..."
chmod +x ./*.sh ./*.command ./scripts/*.sh ./scripts/*.command 2>/dev/null
if [[ $IS_MAC == 1 ]]; then
  # Files from a downloaded zip are "quarantined" and macOS refuses to open them by double-click.
  xattr -dr com.apple.quarantine . 2>/dev/null
fi

echo " [5/5] API key"
if ! grep -q "_API_KEY=." .env 2>/dev/null; then
  python app/set_api_key.py
fi

if [[ $IS_MAC == 1 ]]; then
  echo
  read -r -p " Add a JOEL app to your Applications folder (so you can start him from Launchpad/Spotlight)? [Y/n] " answer
  if [[ ! "$answer" =~ ^[Nn] ]]; then
    bash ./scripts/make_mac_app.sh
  fi
fi

echo
echo " ================  INSTALL COMPLETE  ================"
if [[ $IS_MAC == 1 ]]; then
  echo " Start JOEL: open 'JOEL' from Launchpad/Spotlight, or double-click run_joel.command"
  echo
  echo " The first time, macOS will ask a few questions - please click Allow / OK:"
  echo "   * Microphone        - so JOEL can hear you"
  echo "   * Accessibility     - so he can press keys, type and move windows"
  echo "                          (System Settings > Privacy & Security > Accessibility)"
  echo "   * Screen Recording  - so he can answer 'what's on my screen?'"
  echo "                          (System Settings > Privacy & Security > Screen Recording)"
  echo "   * Automation        - when he first controls Finder, Music, Spotify or System Events"
  echo " For the best-looking HUD, install Google Chrome, Microsoft Edge or Brave (Safari works too)."
else
  echo " Start JOEL with:  ./run_joel.sh"
fi
echo
