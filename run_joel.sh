#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
if [ ! -f venv/bin/activate ]; then
  echo "JOEL isn't installed yet. Run: bash install_mac_linux.sh"
  exit 1
fi
source venv/bin/activate
python supervisor.py
