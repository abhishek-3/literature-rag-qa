"""Points Start-menu / Desktop shortcuts at the installed ReferenceTracker.exe, puts the small launcher in
the Startup folder, and registers the installed add-in manifest with Word."""
import os
import shutil
import subprocess
import tempfile
import winreg
from pathlib import Path

INST = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Reference Tracker"
EXE = INST / "ReferenceTracker.exe"
ICO = INST / "_internal" / "addin" / "rt-logo.ico"  # new name: Windows' icon cache still holds the old app.ico
MANIFEST = INST / "_internal" / "addin" / "manifest.xml"


def ps(cmd):
    return subprocess.run(["powershell", "-NoProfile", "-Command",
                           "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + cmd],
                          capture_output=True, check=True).stdout.decode("utf-8").strip()


def shortcut(dest: Path, args=""):
    tmp = Path(tempfile.gettempdir()) / "rt_tmp.lnk"  # WScript can't write non-English paths directly
    ps(f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{tmp}');$s.TargetPath='{EXE}';"
       f"$s.Arguments='{args}';$s.WorkingDirectory='{INST}';$s.IconLocation='{ICO}';"
       f"$s.Description='Reference Tracker: PDF library, reference finder and citations';$s.Save()")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(dest))
    print("shortcut:", str(dest).encode("ascii", "replace").decode(), args)


desktop = Path(ps("[Environment]::GetFolderPath('Desktop')"))
programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
shortcut(programs / "Reference Tracker.lnk")
shortcut(desktop / "Reference Tracker.lnk")
shortcut(programs / "Startup" / "Reference Tracker.lnk", "--launcher")

with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Office\16.0\WEF\Developer", 0,
                    winreg.KEY_SET_VALUE) as k:
    winreg.SetValueEx(k, "6d1f3a52-8c0e-4b7a-9f2e-3b5c7d9a1e44", 0, winreg.REG_SZ, str(MANIFEST))
print("Word add-in manifest ->", MANIFEST)
