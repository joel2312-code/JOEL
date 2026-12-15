@echo off
cd /d "%~dp0"
title Install JOEL's browser
if not exist venv\Scripts\python.exe (
    echo JOEL isn't installed yet. Run install_windows.bat first.
    pause
    exit /b 1
)
echo Installing JOEL's own browser for web tasks (about 150 MB)...
venv\Scripts\python.exe -m pip install playwright
if errorlevel 1 goto failed
venv\Scripts\python.exe -m playwright install chromium
if errorlevel 1 goto failed
echo.
echo  Done. Restart JOEL and ask him to do something on a website.
pause
exit /b 0
:failed
echo.
echo  Installing failed - see the error above.
pause
exit /b 1
