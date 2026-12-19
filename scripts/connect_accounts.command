#!/usr/bin/env bash
# Double-click to connect JOEL to Gmail and your calendar.
cd "$(dirname "$0")/.." || exit 1
if [ ! -x venv/bin/python ]; then
  echo "JOEL isn't installed yet. Double-click install_mac.command first."
  read -r -p "Press Return to close. " _
  exit 1
fi
./venv/bin/python app/connect_accounts.py
read -r -p "Press Return to close. " _
