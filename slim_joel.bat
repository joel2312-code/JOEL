@echo off
setlocal
cd /d "%~dp0"
title JOEL slim-down
echo.
echo  ================  J.O.E.L.  SLIM-DOWN  ================
echo.
echo  Close JOEL (and its HUD window) before continuing.
pause
if not exist "venv\Scripts\python.exe" (
    echo  JOEL's venv was not found - nothing to do.
    pause
    exit /b 1
)

echo.
echo  [1/4] Removing offline Whisper (about 160 MB)...
"venv\Scripts\python.exe" -m pip uninstall -y faster-whisper ctranslate2 av tokenizers

echo.
echo  [2/4] Making sure the wake word, voice ID and speech detector still work...
"venv\Scripts\python.exe" -m pip install -q onnxruntime huggingface_hub
"venv\Scripts\python.exe" -c "import onnxruntime, huggingface_hub, numpy, speech_detector; print('  All good.')"
if errorlevel 1 goto failed

echo.
echo  [3/4] Clearing caches (they are rebuilt automatically if needed)...
if exist "data\hud_browser" rmdir /s /q "data\hud_browser"
if exist "venv\Lib\site-packages\PyWin32.chm" del /q "venv\Lib\site-packages\PyWin32.chm"
"venv\Scripts\python.exe" -m pip cache purge >nul 2>nul

echo.
echo  [4/4] Removing the downloaded offline Whisper model (outside this folder, ~145 MB)...
set "HFM=%USERPROFILE%\.cache\huggingface\hub\models--Systran--faster-whisper-base.en"
if exist "%HFM%" rmdir /s /q "%HFM%"

echo.
echo  ================  DONE  ================
echo  Start JOEL with run_joel.bat as usual.
echo.
pause
exit /b 0

:failed
echo.
echo  Something didn't check out - take a screenshot of this window and open an issue on GitHub with it.
pause
exit /b 1
