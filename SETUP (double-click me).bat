@echo off
REM One-time setup for the Reference Finder Word add-in. Double-click this file.
REM Windows will ask whether to trust "Reference Tracker Local CA" - click YES.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_word_addin.ps1"
echo.
pause
