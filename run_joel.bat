@echo off
cd /d "%~dp0"
if not exist "venv\Scripts\pythonw.exe" (
    echo JOEL isn't installed yet. Double-click "Install JOEL.bat" first.
    pause
    exit /b 1
)
rem The supervisor starts JOEL without a console window, restarts him if he crashes,
rem and puts a JOEL icon in the system tray (right-click it to restart, open the log or quit).
rem Choose Quit there or say "Joel, shut down" to stop him. His log is in joel.log.
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0supervisor.py"
exit
