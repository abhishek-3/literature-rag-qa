"""Tiny always-on launcher (started at Windows sign-in, ~10 MB).

While Reference Tracker is NOT running, it holds the local port. When Word opens the Reference Finder panel,
it answers with a "Starting…" page, hands the port over and starts the app in the tray. The page reloads
itself as soon as the app is ready. When you quit the app, the launcher takes the port back."""
import ctypes
import socket
import ssl
import subprocess
import threading
import time

from config import CERT_DIR, SETTINGS, launch_command

PORT = SETTINGS["port"]
STARTING_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Reference Finder</title>
<style>body{font-family:'Segoe UI',sans-serif;background:#24272c;color:#f4f3ef;display:flex;align-items:center;
justify-content:center;height:100vh;margin:0;text-align:center}.s{width:28px;height:28px;border:3px solid #3c4046;
border-top-color:#d97757;border-radius:50%;animation:r .8s linear infinite;margin:0 auto 14px}
@keyframes r{to{transform:rotate(360deg)}}p{color:#a3a29c;font-size:13px}</style></head><body><div>
<div class="s"></div><b>Starting Reference Tracker…</b><p>This takes a few seconds.</p></div>
<script>setInterval(()=>fetch('/api/styles',{cache:'no-store'}).then(r=>{if(r.ok)location.reload()}).catch(()=>{}),1500)</script>
</body></html>"""


def port_busy() -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def start_app():
    subprocess.Popen(launch_command("--tray"), creationflags=0x08000000 | 0x00000008)  # no window, detached


def _respond(conn, status, ctype, body: bytes):
    head = (f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode()
    conn.sendall(head + body)


def serve_once(ctx) -> None:
    """Hold the port until the first real request (or a hand-over request), then release it."""
    srv = socket.socket()
    try:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    except (AttributeError, OSError):
        pass
    srv.bind(("127.0.0.1", PORT))
    srv.listen(16)
    srv.settimeout(1.0)
    release = threading.Event()
    try:
        while not release.is_set():
            try:
                raw, _ = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=_handle, args=(raw, ctx, release), daemon=True).start()
            release.wait(0.3)
    finally:
        srv.close()


def _handle(raw, ctx, release):
    try:
        raw.settimeout(5)
        conn = ctx.wrap_socket(raw, server_side=True)
        req = conn.recv(4096).decode("latin-1", "replace")
        path = req.split(" ")[1] if req.count(" ") >= 2 else "/"
        if path.startswith("/__yield"):  # the app is starting by itself and wants the port
            _respond(conn, "200 OK", "text/plain", b"ok")
            release.set()
        elif path.startswith("/api/"):
            _respond(conn, "503 Service Unavailable", "application/json", b'{"starting":true}')
            if not release.is_set():
                release.set()
                start_app()
        else:
            _respond(conn, "200 OK", "text/html; charset=utf-8", STARTING_PAGE.encode())
            if not release.is_set():
                release.set()
                start_app()
        conn.close()
    except Exception:
        try:
            raw.close()
        except Exception:
            pass


def main():
    # only one launcher at a time
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ReferenceTrackerLauncher")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return
    while not (CERT_DIR / "server.crt").exists():
        time.sleep(5)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(CERT_DIR / "server.crt"), str(CERT_DIR / "server.key"))
    while True:
        if port_busy():          # the app is running: just watch
            time.sleep(3)
            continue
        try:
            serve_once(ctx)      # returns once the app has been started / asked for the port
        except OSError:
            time.sleep(3)
            continue
        for _ in range(120):     # give the app up to a minute to come up
            if port_busy():
                break
            time.sleep(0.5)
