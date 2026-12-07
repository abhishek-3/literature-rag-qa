@echo off
REM Starts Reference Tracker (local server + library window). Keep this window open while you work.
cd /d "%~dp0"
start "Reference Tracker" /min ".venv\Scripts\python.exe" server\app.py
timeout /t 3 /nobreak >nul
start "" msedge --app=https://localhost:8765/library/
