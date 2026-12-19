@echo off
cd /d "%~dp0.."
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" app\set_api_key.py
) else (
    python app\set_api_key.py
)
if /i not "%~1"=="nopause" pause
