@echo off
rem ======================================================================================
rem  Install JOEL.bat - the one-double-click installer for Windows.
rem
rem  Works two ways:
rem   * Inside the JOEL folder (e.g. after unzipping the download): installs JOEL right there.
rem   * On its own (just this file, e.g. from the GitHub Releases page): downloads JOEL into
rem     %LOCALAPPDATA%\JOEL first. Running it again later updates JOEL and keeps your settings.
rem
rem  It installs Python 3.12 for you if needed (just for your user - no admin rights),
rem  sets everything up, then starts JOEL. His setup guide asks for your API key, and he puts
rem  shortcuts on your Desktop and in the Start menu.
rem ======================================================================================
setlocal EnableExtensions
title Installing JOEL
color 0B
set "REPO=https://github.com/joel2312-code/JOEL"
set "LOG=%TEMP%\joel_install.log"
echo JOEL install %DATE% %TIME% > "%LOG%"

echo.
echo   ================  J.O.E.L.  INSTALLER  ================
echo.
echo   This takes about 3-5 minutes. You don't need to do anything
echo   until JOEL opens - just leave this window open.
echo.

rem ---------------------------------------------------------------- 1. JOEL's files
rem (JOEL's code is in app\ - older versions kept joel.py in this folder)
if exist "%~dp0app\joel.py" goto havehere
if not exist "%~dp0joel.py" goto download
:havehere
set "HERE=%~dp0"
goto havefiles

:download
set "HERE=%LOCALAPPDATA%\JOEL\"
echo   [1/4] Downloading JOEL...
set "ZIP=%TEMP%\joel_download.zip"
set "UNZ=%TEMP%\joel_download"
del /q "%ZIP%" >nul 2>nul
curl.exe -L --fail --silent --show-error -o "%ZIP%" "%REPO%/archive/refs/heads/main.zip" >>"%LOG%" 2>&1
if not exist "%ZIP%" powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing '%REPO%/archive/refs/heads/main.zip' -OutFile '%ZIP%'" >>"%LOG%" 2>&1
if not exist "%ZIP%" goto downloadfail
if exist "%UNZ%" rmdir /s /q "%UNZ%"
mkdir "%UNZ%"
tar -xf "%ZIP%" -C "%UNZ%" >>"%LOG%" 2>&1
if errorlevel 1 powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force '%ZIP%' '%UNZ%'" >>"%LOG%" 2>&1
set "SRC="
for /d %%D in ("%UNZ%\*") do set "SRC=%%D"
if not defined SRC goto downloadfail
if not exist "%SRC%\app\joel.py" if not exist "%SRC%\joel.py" goto downloadfail
rem Copy over any older install, but never touch your settings, memory, keys or the Python environment.
robocopy "%SRC%" "%HERE%." /E /XD venv data __pycache__ /XF .env /NFL /NDL /NJH /NJS /NP >>"%LOG%" 2>&1
if errorlevel 8 goto downloadfail
rem JOEL's code now lives in app\: remove the old copies of those same files from this folder
rem (only names that exist in app\ - nothing else of yours is touched).
if exist "%HERE%app\joel.py" for %%F in ("%HERE%app\*.py" "%HERE%app\*.html") do if exist "%HERE%%%~nxF" del /q "%HERE%%%~nxF"
rem data\ is skipped above, but the speech detector's model inside it is part of JOEL.
robocopy "%SRC%\data\models" "%HERE%data\models" /E /NFL /NDL /NJH /NJS /NP >>"%LOG%" 2>&1
if errorlevel 8 goto downloadfail
rmdir /s /q "%UNZ%" >nul 2>nul
del /q "%ZIP%" >nul 2>nul
echo         Saved to %HERE%
goto python

:havefiles
echo   [1/4] JOEL's files: %HERE%

rem ---------------------------------------------------------------- 2. Python 3.10-3.14
:python
cd /d "%HERE%"
echo   [2/4] Checking for Python...
call :findpython
if defined PYEXE goto havepython

echo         Python isn't installed - installing Python 3.12 (just for you, no admin needed)...
where winget >nul 2>nul
if errorlevel 1 goto pythondirect
winget install --exact --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements >>"%LOG%" 2>&1
call :findpython
if defined PYEXE goto havepython

:pythondirect
set "PYARCH=amd64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "PYARCH=arm64"
set "PYSETUP=%TEMP%\python-3.12.10-%PYARCH%.exe"
curl.exe -L --fail --silent --show-error -o "%PYSETUP%" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-%PYARCH%.exe" >>"%LOG%" 2>&1
if not exist "%PYSETUP%" goto pythonfail
"%PYSETUP%" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_doc=0 >>"%LOG%" 2>&1
del /q "%PYSETUP%" >nul 2>nul
call :findpython
if not defined PYEXE goto pythonfail

:havepython
echo         Using %PYEXE%

rem ---------------------------------------------------------------- 3. Virtual environment + packages
echo   [3/4] Installing JOEL's parts (the longest step)...
rem Reuse a working environment (fast updates). Rebuild one that's broken or was made with a Python
rem JOEL can't use (e.g. 3.15, which some of his parts don't support yet).
if not exist "venv\Scripts\python.exe" goto makevenv
"venv\Scripts\python.exe" -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>nul && goto havevenv
echo         Rebuilding JOEL's Python environment with %PYEXE%...
rmdir /s /q venv >nul 2>nul
if exist "venv\Scripts\python.exe" goto venvbusy
:makevenv
"%PYEXE%" -m venv venv >>"%LOG%" 2>&1
:havevenv
if not exist "venv\Scripts\python.exe" goto venvfail
"venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check --quiet >>"%LOG%" 2>&1
"venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check --progress-bar on
if errorlevel 1 goto pipfail

rem ---------------------------------------------------------------- 4. Start JOEL
echo   [4/4] Starting JOEL...
if not exist "venv\Scripts\pythonw.exe" goto venvfail
start "" "%HERE%venv\Scripts\pythonw.exe" "%HERE%supervisor.py"

echo.
echo   ================  INSTALL COMPLETE  ================
echo.
echo   JOEL is starting. The first time, his setup guide asks
echo   for an AI key (a free Groq key is enough).
echo.
echo   Next time, open JOEL from the Desktop or the Start menu.
echo.
echo   This window closes in 20 seconds.
timeout /t 20 >nul
exit /b 0

rem ====================================================================== helpers
:findpython
rem Sets PYEXE to a Python 3.10-3.14 (3.15 and newer don't have all of JOEL's parts yet).
set "PYEXE="
for %%V in (3.14 3.13 3.12 3.11 3.10) do if not defined PYEXE call :trypy py -%%V
if not defined PYEXE call :trypy python
for %%V in (314 313 312 311 310) do if not defined PYEXE call :trypy "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
exit /b 0

:trypy
del /q "%TEMP%\joel_py.txt" >nul 2>nul
%* -c "import sys; ok = (3, 10) <= sys.version_info[:2] <= (3, 14); ok and open(r'%TEMP%\joel_py.txt', 'w').write(sys.executable)" >nul 2>nul
if exist "%TEMP%\joel_py.txt" set /p PYEXE=<"%TEMP%\joel_py.txt"
del /q "%TEMP%\joel_py.txt" >nul 2>nul
exit /b 0

rem ====================================================================== errors
:downloadfail
echo.
echo   Couldn't download JOEL. Check your internet connection and try again,
echo   or download the ZIP from %REPO% , unzip it and double-click
echo   "Install JOEL.bat" inside the folder.
goto fail

:pythonfail
echo.
echo   Couldn't install Python automatically.
echo   Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo   then double-click this installer again.
goto fail

:venvbusy
echo.
echo   JOEL's Python environment is in use, so it can't be rebuilt.
echo   Quit JOEL (right-click his tray icon, then Quit) and double-click this installer again.
goto fail

:venvfail
echo.
echo   Couldn't set up JOEL's Python environment.
goto fail

:pipfail
echo.
echo   Installing JOEL's parts failed - see the error above.
echo   Often it's a dropped connection: just double-click the installer again.
goto fail

:fail
echo.
echo   Details are in: %LOG%
echo   If it keeps failing, open an issue at %REPO%/issues with a screenshot of this window.
echo.
pause
exit /b 1
