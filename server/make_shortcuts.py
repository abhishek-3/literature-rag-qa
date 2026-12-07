"""Creates the app icon (.ico) and Desktop + Start-menu shortcuts for Reference Tracker."""
import os
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ico = ROOT / "addin" / "app.ico"
Image.open(ROOT / "addin" / "icon-80.png").save(ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])

target = ROOT / ".venv" / "Scripts" / "pythonw.exe"
script = ROOT / "server" / "desktop.py"
desktop = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Environment]::GetFolderPath('Desktop')"],
                         capture_output=True).stdout.decode("utf-8").strip()
places = [Path(desktop),
          Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"]
import shutil
import tempfile

for folder in places:
    final = folder / "Reference Tracker.lnk"
    lnk = Path(tempfile.gettempdir()) / "ReferenceTracker.lnk"  # WScript can't write non-English paths; move after
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          f"$s.TargetPath='{target}';$s.Arguments='\"{script}\"';$s.WorkingDirectory='{ROOT}';"
          f"$s.IconLocation='{ico}';$s.Description='Reference Tracker: library, citations and reference finder';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    shutil.move(str(lnk), str(final))
    print("created", str(final).encode("ascii", "replace").decode())
