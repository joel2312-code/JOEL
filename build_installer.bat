@echo off
rem Builds the JOEL setup wizard: dist\JOEL-Setup.exe
rem Needs Inno Setup 6.3 or newer - installed automatically with winget if it's missing.
setlocal
cd /d "%~dp0"
title Building JOEL-Setup.exe
call :findiscc
if defined ISCC goto build
echo Inno Setup isn't installed - installing it (free, from jrsoftware.org)...
winget install --exact --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements
call :findiscc
if defined ISCC goto build
echo.
echo Couldn't find Inno Setup. Install it from https://jrsoftware.org/isdl.php and run this again.
pause
exit /b 1

:build
echo Using %ISCC%
"%ISCC%" "installer\JOEL.iss"
if errorlevel 1 goto failed
echo.
echo Done: %~dp0dist\JOEL-Setup.exe
explorer /select,"%~dp0dist\JOEL-Setup.exe"
pause
exit /b 0

:failed
echo.
echo Building failed - see the error above.
pause
exit /b 1

:findiscc
set "ISCC="
for %%D in ("%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6" "%LOCALAPPDATA%\Programs\Inno Setup 7" "%ProgramFiles(x86)%\Inno Setup 7" "%ProgramFiles%\Inno Setup 7") do if not defined ISCC if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
exit /b 0
