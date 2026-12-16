#!/usr/bin/env bash
# Double-click to choose JOEL's AI provider and save its API key.
cd "$(dirname "$0")/.." || exit 1
if [ -x venv/bin/python ]; then ./venv/bin/python set_api_key.py; else python3 set_api_key.py; fi
read -r -p "Press Return to close. " _
