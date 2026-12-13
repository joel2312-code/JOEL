#!/usr/bin/env bash
# JOEL installer for macOS and Linux.  Run:  bash install_mac_linux.sh
cd "$(dirname "$0")" || exit 1
echo
echo " ================  J.O.E.L.  INSTALLER  ================"
echo

PY=python3
if ! command -v "$PY" >/dev/null 2>&1; then
  echo " Python 3 was not found. Install Python 3.10 or newer from https://www.python.org/downloads/ and run this again."
  exit 1
fi

if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo " JOEL needs Python 3.10 or newer (found: $("$PY" --version 2>&1))."
  exit 1
fi

echo " [1/4] Installing system audio libraries..."
if [[ "$(uname)" == "Darwin" ]]; then
  if ! command -v brew >/dev/null 2>&1; then
    echo " Homebrew is needed for microphone support."
    echo " Install it by following the instructions at https://brew.sh then run this script again."
    exit 1
  fi
  brew list portaudio >/dev/null 2>&1 || brew install portaudio
  export CFLAGS="-I$(brew --prefix)/include"
  export LDFLAGS="-L$(brew --prefix)/lib"
elif command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y portaudio19-dev python3-venv python3-tk python3-dev espeak-ng libespeak1 alsa-utils
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y portaudio-devel python3-tkinter python3-devel espeak-ng
else
  echo " Unknown Linux distribution - please install portaudio, tkinter and espeak yourself."
fi

echo " [2/4] Creating virtual environment..."
"$PY" -m venv venv || { echo " Could not create the virtual environment."; exit 1; }
source venv/bin/activate

echo " [3/4] Installing JOEL's core parts..."
pip install --upgrade pip >/dev/null
pip install -r requirements.txt || { echo " Installing failed - see the error above."; exit 1; }

echo " [4/4] API key"
if ! grep -q "_API_KEY=." .env 2>/dev/null; then
  python set_api_key.py
fi
chmod +x run_joel.sh

echo
echo " ================  INSTALL COMPLETE  ================"
echo " Start JOEL with:  ./run_joel.sh"
if [[ "$(uname)" == "Darwin" ]]; then
  echo " The first time, macOS will ask to let Terminal use the microphone - click Allow."
fi
echo
