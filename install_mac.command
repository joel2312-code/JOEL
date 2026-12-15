#!/usr/bin/env bash
# Double-click me in Finder to install JOEL on a Mac.
cd "$(dirname "$0")" || exit 1
bash ./install_mac_linux.sh
echo
read -r -p " Press Return to close this window. " _
