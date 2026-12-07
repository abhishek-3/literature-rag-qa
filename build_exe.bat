@echo off
REM Rebuilds ReferenceTracker.exe after code changes and installs it (your library data is not touched).
cd /d "%~dp0"
taskkill /im ReferenceTracker.exe /f >nul 2>&1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name ReferenceTracker ^
  --icon "%~dp0addin\app.ico" --add-data "%~dp0web;web" --add-data "%~dp0addin;addin" --paths server ^
  --collect-all webview --collect-submodules uvicorn --hidden-import pystray._win32 ^
  --distpath build_out\dist --workpath build_out\work --specpath build_out server\rt_main.py || goto :err
robocopy "build_out\dist\ReferenceTracker" "%LOCALAPPDATA%\Programs\Reference Tracker" /MIR /NFL /NDL /NJH /NJS /NP
.venv\Scripts\python.exe server\install_shortcuts.py
start "" "%LOCALAPPDATA%\Programs\Reference Tracker\ReferenceTracker.exe" --launcher
echo Done.
pause
exit /b 0
:err
echo Build failed.
pause
