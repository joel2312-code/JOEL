#!/usr/bin/env bash
# Double-click to stop JOEL starting when you log in.
osascript -e 'tell application "System Events" to delete (every login item whose name is "JOEL")' >/dev/null 2>&1
echo "JOEL won't start at login any more."
read -r -p "Press Return to close. " _
