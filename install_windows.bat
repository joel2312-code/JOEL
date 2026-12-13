@echo off
setlocal
cd /d "%~dp0"
title JOEL installer
echo.
echo  ================  J.O.E.L.  INSTALLER  ================
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if defined PY goto havepython
python --version >nul 2>nul && set "PY=python"
if defined PY goto havepython
echo  Python was not found.
echo  Install Python from https://www.python.org/downloads/
echo  and TICK "Add Python to PATH" on the first installer screen.
echo  Then run this installer again.
goto fail

:havepython
echo  Using:
%PY% --version
echo.
echo  [1/4] Creating virtual environment...
if exist venv rmdir /s /q venv
%PY% -m venv venv
if errorlevel 1 goto venvfail
call venv\Scripts\activate.bat

echo  [2/4] Installing JOEL's core parts...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 goto pipfail

echo.
echo  [3/4] Installing offline speech recognition - optional, can take a few minutes...
echo  Skipped - offline Whisper is no longer used (Groq and Google handle speech).

echo.
echo  [4/4] API key
findstr /r /c:"_API_KEY=." .env >nul 2>nul && goto keydone
call "%~dp0set_api_key.bat" nopause
:keydone

echo.
echo  ================  INSTALL COMPLETE  ================
echo  Double-click run_joel.bat to start JOEL.
echo.
pause
exit /b 0

:venvfail
echo  Could not create the virtual environment.
goto fail

:pipfail
echo.
echo  Installing failed - see the error above.
goto fail

:fail
echo.
echo  Take a screenshot of this window and open an issue on GitHub with it.
pause
exit /b 1
