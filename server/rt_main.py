"""Entry point for ReferenceTracker.exe
   ReferenceTracker.exe             open the app window
   ReferenceTracker.exe --tray      start in the system tray (no window)
   ReferenceTracker.exe --launcher  tiny background launcher that starts the app when Word needs it"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    if "--launcher" in sys.argv:
        import launcher
        launcher.main()
    else:
        import desktop
        desktop.main()
