@echo off
setlocal
cd /d "%~dp0"
rem "cleanup_joel.bat auto" = hands-free: closes JOEL itself and writes the result to cleanup_result.txt
if /i "%~1"=="auto" (
    call "%~f0" run > "%~dp0cleanup_result.txt" 2>&1
    exit /b
)
if /i "%~1"=="run" set "AUTO=1"
title JOEL clean-up
set "SP=venv\Lib\site-packages"
set "PY=venv\Scripts\python.exe"
echo.
echo  ================  J.O.E.L.  CLEAN-UP  ================
echo.
echo  This removes files JOEL doesn't need. Your settings, memory,
echo  reminders, voices, API keys and conversations are NOT touched.
echo.
if defined AUTO (
    echo  Closing JOEL...
    taskkill /f /im msedge.exe /fi "WINDOWTITLE eq J.O.E.L.*" >nul 2>nul
    ping -n 9 127.0.0.1 >nul
) else (
    echo  Close JOEL ^(and its HUD window^) first, then press a key.
    pause >nul
)

if not exist "%PY%" (
    echo  JOEL's venv was not found - run install_windows.bat first.
    if not defined AUTO pause
    exit /b 1
)

call :size BEFORE
echo  Folder size before: %BEFORE% MB
echo.

echo  [1/7] Old backup copies of the code...
for %%f in (joel_backup.py joel_before_hud.py joel_before_keypool.py joel_before_providers.py joel_before_shortcut_fix.py config_backup.py config_before_hud.py config_before_keypool.py config_before_providers.py set_api_key_before_keypool.py wakeword_backup.py) do (
    if exist "%%f" del /q "%%f"
)
if exist "backups_before_colours" rmdir /s /q "backups_before_colours"

echo  [2/7] HUD browser cache (rebuilt automatically next start)...
if exist "data\hud_browser" rmdir /s /q "data\hud_browser"

echo  [3/7] numpy's built-in test suites (never used by JOEL)...
for /d /r "%SP%\numpy" %%d in (tests) do if exist "%%d" rmdir /s /q "%%d"

echo  [4/7] onnxruntime's model-conversion tools (the wake word only needs the core)...
for %%d in (transformers quantization tools datasets) do (
    if exist "%SP%\onnxruntime\%%d" rmdir /s /q "%SP%\onnxruntime\%%d"
)

echo  [5/7] pywin32's code editor, demos and tests...
if exist "%SP%\pythonwin" rmdir /s /q "%SP%\pythonwin"
if exist "%SP%\win32\Demos" rmdir /s /q "%SP%\win32\Demos"
if exist "%SP%\win32\test" rmdir /s /q "%SP%\win32\test"
if exist "%SP%\win32com\demos" rmdir /s /q "%SP%\win32com\demos"
if exist "%SP%\win32com\test" rmdir /s /q "%SP%\win32com\test"
if exist "%SP%\PyWin32.chm" del /q "%SP%\PyWin32.chm"

echo  [6/7] Libraries JOEL no longer uses (Anthropic SDK and its helpers, download accelerator)...
"%PY%" -m pip uninstall -y -q anthropic pydantic pydantic-core annotated-types typing-inspection jiter docstring-parser opentelemetry-api hf-xet >nul 2>nul

echo  [7/7] Compiled-code caches (Python rebuilds the ones it actually uses)...
for /d /r "%SP%" %%d in (__pycache__) do if exist "%%d" rmdir /s /q "%%d"
for /d /r "venv\Scripts" %%d in (__pycache__) do if exist "%%d" rmdir /s /q "%%d"
"%PY%" -m pip cache purge >nul 2>nul

echo.
echo  Checking JOEL still has everything it needs...
"%PY%" -c "import numpy, onnxruntime, sounddevice, speech_recognition, edge_tts, pyttsx3, pypdf, icalendar, recurring_ical_events, huggingface_hub; onnxruntime.InferenceSession; numpy.zeros(3).sum(); import speech_detector, wakeword, voiceid; from huggingface_hub import hf_hub_download; hf_hub_download(voiceid.MODEL_REPO, voiceid.MODEL_FILE); import py_compile; [py_compile.compile(f, doraise=True) for f in ('joel.py','hud_web.py','skills.py','features.py','extras.py','desktop.py','config.py')]; print('  All good.')"
if errorlevel 1 goto repair

call :size AFTER
echo.
echo  ================  DONE  ================
echo  Before: %BEFORE% MB    After: %AFTER% MB
echo  Start JOEL with run_joel.bat as usual.
echo.
if not defined AUTO pause
exit /b 0

:repair
echo.
echo  Something was missing - reinstalling the trimmed libraries to put it back...
"%PY%" -m pip install --force-reinstall --no-deps -q numpy onnxruntime pywin32 hf-xet
echo  Repaired. If JOEL still won't start, run update_joel.bat and open an issue on GitHub with a screenshot.
if not defined AUTO pause
exit /b 1

:size
for /f %%s in ('powershell -NoProfile -Command "[math]::Round((Get-ChildItem -LiteralPath '.' -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum/1MB)"') do set "%1=%%s"
exit /b 0
