@echo off
cd /d "%~dp0"
title JOEL (debug - shows the log)
if not exist venv\Scripts\python.exe (
    echo JOEL isn't installed yet. Run install_windows.bat first.
    pause
    exit /b 1
)
venv\Scripts\python.exe joel.py
pause
