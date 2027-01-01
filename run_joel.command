#!/usr/bin/env bash
# Double-click to start JOEL on a Mac. This Terminal window shows what he's doing, and a JOEL icon
# appears in the menu bar (restart, open log, start at login, quit). Choose Quit there or say
# "Joel, shut down" to stop him. Prefer no Terminal window? Use the JOEL app (make_mac_app.sh).
cd "$(dirname "$0")" || exit 1
if [ ! -x venv/bin/python ]; then
  echo "JOEL isn't installed yet. Double-click install_mac.command first."
  read -r -p "Press Return to close. " _
  exit 1
fi
exec ./venv/bin/python supervisor.py
