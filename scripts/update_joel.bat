@echo off
cd /d "%~dp0.."
title JOEL updater
if not exist venv\Scripts\python.exe (
    echo JOEL isn't installed yet. Run install_windows.bat first.
    pause
    exit /b 1
)
echo Installing JOEL updates...
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo  Update complete. Start JOEL with run_joel.bat in the JOEL folder
pause
exit /b 0
:failed
echo.
echo  Update failed - take a screenshot of this window and open an issue on GitHub with it.
pause
exit /b 1
