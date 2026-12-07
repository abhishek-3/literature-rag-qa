@echo off
REM One-time setup: creates a private Python environment and installs what the app needs.
REM Needs Python 3.12 or newer from python.org (tick "Add python.exe to PATH" when installing).
cd /d "%~dp0"
python --version >nul 2>&1 || (echo Python was not found. Install it from https://www.python.org/downloads/ and run this again. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv || goto :err
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :err
echo.
echo Setup finished. Double-click start.bat to run the app.
echo Next: open Settings and paste a free Gemini API key from https://aistudio.google.com/apikey
echo Optional: run "SETUP (double-click me).bat" to add the Word panel.
pause
exit /b 0
:err
echo Setup failed. See the messages above.
pause
exit /b 1
