#!/usr/bin/env bash
# Double-click to install JOEL's own browser for web tasks (about 150 MB).
cd "$(dirname "$0")/.." || exit 1
if [ ! -x venv/bin/python ]; then
  echo "JOEL isn't installed yet. Double-click install_mac.command first."
  read -r -p "Press Return to close. " _
  exit 1
fi
./venv/bin/python -m pip install playwright && ./venv/bin/python -m playwright install chromium \
  && echo && echo " Done. Restart JOEL and ask him to do something on a website."
read -r -p "Press Return to close. " _
