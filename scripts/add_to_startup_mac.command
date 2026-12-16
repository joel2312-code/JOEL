#!/usr/bin/env bash
# Double-click to start JOEL automatically when you log in to your Mac.
# To undo: System Settings > General > Login Items, select JOEL and click the minus button
# (or double-click scripts/remove_from_startup_mac.command).
cd "$(dirname "$0")/.." || exit 1
APP="$HOME/Applications/JOEL.app"
if [ ! -d "$APP" ]; then
  echo "Making the JOEL app first..."
  bash ./scripts/make_mac_app.sh || exit 1
fi
osascript -e "tell application \"System Events\" to make login item at end with properties {path:\"$APP\", hidden:false}" \
  >/dev/null && echo "JOEL will now start when you log in." \
  || echo "macOS didn't allow it - add $APP in System Settings > General > Login Items instead."
read -r -p "Press Return to close. " _
