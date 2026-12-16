#!/usr/bin/env bash
# Double-click to install JOEL's latest Python packages (after updating his files).
cd "$(dirname "$0")/.." || exit 1
if [ ! -x venv/bin/python ]; then
  echo "JOEL isn't installed yet. Double-click install_mac.command first."
  read -r -p "Press Return to close. " _
  exit 1
fi
echo "Installing JOEL updates..."
if ./venv/bin/python -m pip install -r requirements.txt; then
  chmod +x ./*.sh ./*.command ./scripts/*.sh ./scripts/*.command 2>/dev/null
  echo
  echo " Update complete. Start JOEL with run_joel.command or the JOEL app."
else
  echo
  echo " Update failed - take a screenshot of this window and open an issue on GitHub with it."
fi
read -r -p "Press Return to close. " _
