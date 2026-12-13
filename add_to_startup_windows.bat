@echo off
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
> "%STARTUP%\JOEL.bat" echo @start "" /min "%~dp0run_joel.bat"
echo JOEL will now start when you log in to Windows.
echo To undo this, delete JOEL.bat from: %STARTUP%
pause
