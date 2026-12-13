@echo off
cd /d "%~dp0"
if not exist "venv\Scripts\pythonw.exe" (
    echo JOEL isn't installed yet. Run install_windows.bat first.
    pause
    exit /b 1
)
rem pythonw runs JOEL without a console window - only the HUD appears.
rem Close the HUD or say "Joel, shut down" to stop him. His log is in joel.log.
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0joel.py"
exit
