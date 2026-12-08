"""Reference Tracker desktop app: native window + system-tray icon + background engine.
Closing the window hides it to the tray, so the Word panel keeps working. Use the tray menu to quit."""
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx

from config import ADDIN_DIR, DATA, SETTINGS

BASE = f"https://localhost:{SETTINGS['port']}"
URL = BASE + "/library/"
ICON = ADDIN_DIR / "icon-80.png"
CA = DATA / "certs" / "ca.crt"


def already_running() -> bool:
    """True if the app is already open (it is brought forward). If only the launcher holds the port,
    ask it to hand the port over and return False so this instance starts."""
    from launcher import port_busy
    # Windows retries a refused connection for about 2 s per address, and "localhost" has two (::1, 127.0.0.1):
    # asking over HTTPS when nothing runs cost 4 s of every start. A plain socket check answers at once.
    if not port_busy():
        return False  # nothing is running
    verify = str(CA) if CA.exists() else False
    # IPv4 only: the app and the launcher listen on 127.0.0.1, so trying ::1 first only adds the 2 s wait
    with httpx.Client(transport=httpx.HTTPTransport(local_address="0.0.0.0", verify=verify), timeout=3) as c:
        try:
            r = c.get(BASE + "/__yield")
        except Exception:
            return False
        if r.status_code == 200 and r.text == "ok":  # launcher released the port
            for _ in range(30):  # wait until it has let go of it
                if not port_busy():
                    break
                time.sleep(0.2)
            return False
        try:
            return c.post(BASE + "/api/show-window").status_code == 200
        except Exception:
            return False


class JsApi:
    """Native dialogs exposed to the page as window.pywebview.api.*"""

    def __init__(self):
        self._window = None  # underscore: pywebview must not expose/walk the native window object

    def pick_folder(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_files(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                           file_types=("PDF files (*.pdf)",))
        return list(r) if r else []

    def pick_bib(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                            file_types=("BibTeX or RIS (*.bib;*.ris;*.txt)", "All files (*.*)"))
        return r[0] if r else None

    def save_file(self, filename):
        import webview
        ext = filename.rsplit(".", 1)[-1]
        r = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=filename,
                                            file_types=(f"{ext.upper()} file (*.{ext})",))
        if not r:
            return None
        return r if isinstance(r, str) else r[0]

    def save_text(self, filename, text):
        """Ask where to save, then write the text there. Runs in the desktop window only."""
        path = self.save_file(filename)
        if path:
            Path(path).write_text(text, encoding="utf-8")
        return path

    def open_window(self, path, title="Reader"):
        """Open the PDF reader (or another app page) in its own window."""
        import webview
        if not path.startswith("/library/"):
            return
        webview.create_window(f"{title} · Reference Tracker", f"https://localhost:{SETTINGS['port']}{path}",
                              js_api=self, width=1300, height=900, text_select=True)

    def open_external(self, url):
        if url.startswith(("http://", "https://")):
            os.startfile(url)


def main():
    if already_running():
        return
    try:  # own taskbar identity: Windows uses our window icon instead of its cached copy of the old exe icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReferenceTracker.App")
    except Exception:
        pass
    import app as server_app  # start the engine first, so a waiting Word panel is answered sooner

    server = server_app.start_background()

    import webview
    import pystray
    from PIL import Image
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)

    api = JsApi()
    start_hidden = "--tray" in sys.argv  # launched at Windows sign-in: stay in the tray
    window = webview.create_window("Reference Tracker", URL, js_api=api, width=1280, height=820,
                                   min_size=(900, 600), text_select=True, hidden=start_hidden)
    api._window = window
    state = {"quitting": False}

    def show():
        window.show()
        window.restore()

    server_app.SHOW_WINDOW_HOOK = show

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()
        return False  # keep running in the tray so Word keeps working

    window.events.closing += on_closing

    def on_drop(e):
        """PDFs or folders dropped onto the window: the native side sees their full paths."""
        import json
        tot = {"added": 0, "duplicate": 0, "moved": 0}
        for f in (e.get("dataTransfer", {}) or {}).get("files", []):
            p = f.get("pywebviewFullPath")
            if not p or not (os.path.isdir(p) or p.lower().endswith(".pdf")):
                continue
            try:
                r = server_app.add_path({"path": p, "watch": True})
                for k in tot:
                    tot[k] += r.get(k, 0) or 0
            except Exception as ex:
                print("drop failed:", p, ex)
        window.evaluate_js(f"RT.addResult({json.dumps(tot)}, 'Dropped')")

    def bind_drop():
        try:
            from webview.dom import DOMEventHandler
            window.dom.document.events.drop += DOMEventHandler(on_drop, True, False)
        except Exception as ex:
            print("drag and drop unavailable:", ex)

    window.events.loaded += bind_drop

    def quit_app(icon, _item):
        # No confirmation needed: the small launcher restarts the app automatically when Word opens the panel.
        state["quitting"] = True
        server.should_exit = True
        try:
            icon.stop()
        finally:
            threading.Timer(3.0, lambda: os._exit(0)).start()  # never hang, even if the window refuses to close
            try:
                window.destroy()
            except Exception:
                os._exit(0)

    tray = pystray.Icon("ReferenceTracker", Image.open(ICON), "Reference Tracker",
                        menu=pystray.Menu(
                            pystray.MenuItem("Open Library", lambda i, _: show(), default=True),
                            pystray.MenuItem("Quit", quit_app)))
    tray.run_detached()
    logo = ADDIN_DIR / "rt-logo.ico"
    webview.start(private_mode=False, storage_path=str(DATA / "webview"), icon=str(logo) if logo.exists() else None)
    try:
        tray.stop()
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
