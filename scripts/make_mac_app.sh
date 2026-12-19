#!/usr/bin/env bash
# Builds ~/Applications/JOEL.app: start JOEL from Launchpad, Spotlight or the Dock with no Terminal window.
# His log goes to joel.log in the JOEL folder. Re-run this if you move the JOEL folder.
cd "$(dirname "$0")/.." || exit 1
if [[ "$(uname)" != "Darwin" ]]; then echo "This is for macOS only."; exit 1; fi
if [ ! -x venv/bin/python ]; then echo "Install JOEL first (install_mac.command)."; exit 1; fi
HERE="$(pwd)"
APP="$HOME/Applications/JOEL.app"
mkdir -p "$HOME/Applications"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# The app starts JOEL through a tiny compiled launcher that stays his parent process. (If the app's main
# program were a shell script, macOS would file the microphone and other permissions under /bin/bash and
# might never ask.) Needs Apple's command line tools; macOS offers to install them if they're missing.
cat > "$APP/Contents/Resources/launcher.c" <<'CSRC'
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include <fcntl.h>
extern char **environ;
int main(void) {
    const char *dir = JOEL_DIR;
    char python[4096], script[4096], logfile[4096];
    snprintf(python, sizeof python, "%s/venv/bin/python", dir);
    snprintf(script, sizeof script, "%s/supervisor.py", dir);
    snprintf(logfile, sizeof logfile, "%s/supervisor.log", dir);
    if (chdir(dir) != 0) return 1;
    posix_spawn_file_actions_t files;
    posix_spawn_file_actions_init(&files);
    posix_spawn_file_actions_addopen(&files, 1, logfile, O_WRONLY | O_CREAT | O_APPEND, 0644);
    posix_spawn_file_actions_adddup2(&files, 1, 2);
    char *args[] = {python, script, NULL};
    pid_t child;
    if (posix_spawn(&child, python, &files, NULL, args, environ) != 0) return 1;
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
CSRC
ESCAPED_DIR=$(printf '%s' "$HERE" | sed 's/\\/\\\\/g; s/"/\\"/g')
if command -v clang >/dev/null 2>&1 && clang -O2 -DJOEL_DIR="\"$ESCAPED_DIR\"" \
     -o "$APP/Contents/MacOS/JOEL" "$APP/Contents/Resources/launcher.c" 2>/dev/null; then
  echo " Built JOEL's launcher."
else
  echo " Couldn't compile the launcher (run 'xcode-select --install' once, then this script again)."
  echo " Using a simple script for now - macOS may ask for permissions for 'bash' instead of JOEL."
  cat > "$APP/Contents/MacOS/JOEL" <<SCRIPT
#!/bin/bash
cd "$HERE" || exit 1
exec ./venv/bin/python supervisor.py >> supervisor.log 2>&1
SCRIPT
  chmod +x "$APP/Contents/MacOS/JOEL"
fi

# The usage descriptions are required: without them macOS refuses the microphone outright.
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>JOEL</string>
  <key>CFBundleDisplayName</key><string>JOEL</string>
  <key>CFBundleIdentifier</key><string>io.github.joel.assistant</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>JOEL</string>
  <key>CFBundleIconFile</key><string>JOEL</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSUIElement</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>JOEL listens for "Hey Joel" and your commands.</string>
  <key>NSAppleEventsUsageDescription</key><string>JOEL controls apps, windows, music and the keyboard when you ask him to.</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# App icon from JOEL's own logo.
PNG="assets/joel_logo.png"
[ -f "$PNG" ] || PNG="$(./venv/bin/python -c 'import features; print(features.icon_files()[0])' 2>/dev/null)"
if [ -f "$PNG" ]; then
  sips -s format icns "$PNG" --out "$APP/Contents/Resources/JOEL.icns" >/dev/null 2>&1
fi

codesign --force --deep -s - "$APP" >/dev/null 2>&1   # ad-hoc signature so macOS remembers permissions
touch "$APP"
echo " Made $APP - find JOEL in Launchpad or Spotlight. Drag it to the Dock to keep it handy."
echo " Note: rebuilding the app (running this again) makes macOS forget its permissions, because it identifies"
echo " self-signed apps by their exact contents - you'll be asked for the microphone etc. once more."
