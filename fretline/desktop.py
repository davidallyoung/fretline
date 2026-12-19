"""Experimental Windows window around the local studio."""
from contextlib import contextmanager
import ctypes
import logging
import sys
from threading import Event, Thread

from flask import g, request

from fretline import telemetry
from fretline.paths import ROOT, SESSION_DIR
from fretline.web.server import StudioServer, own_session, studio_port

LOADING = """
<body style="background:#101113;color:white;font:18px Segoe UI;display:grid;place-items:center">
<main><h1 style="color:#ff8054">Fretline</h1>
<p>Opening your practice studio…</p></main>
</body>
"""


def notify(message):
    ctypes.windll.user32.MessageBoxW(None, message, "Fretline", 0x40)


@contextmanager
def serve(studio):
    port = studio_port() if telemetry.managed() else 0
    with StudioServer("127.0.0.1", port, studio.app) as server:
        studio.prepare()
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()
            studio.worker.shutdown()
            for track in studio.tracks.values():
                if track.folder:
                    studio.cleanup(track.folder)


def busy(tracks):
    for track in list(tracks.values()):
        status = track.status
        if not (status.get("ready") or status.get("error")):
            return True
    return False


def run():
    import webview

    # Give the window its own taskbar group instead of the Python executable's.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Fretline.Studio")
    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window("Fretline", html=LOADING, width=1280, height=900,
                                   min_size=(720, 540), background_color="#101113")
    closed = Event()
    failed = Event()
    pending = set()
    studio = None

    def can_close():
        if studio is None or pending or busy(studio.tracks):
            notify("Fretline is still preparing audio. Wait for it to finish, then close again.")
            return False

    def start():
        nonlocal studio
        try:
            if webview.renderer != "edgechromium":
                raise RuntimeError("Install the Microsoft Edge WebView2 Runtime or use Fretline.cmd.")
            # Show the window before loading PyTorch and the audio models.
            from fretline.web import app

            # Imports can spend time in FFmpeg before a Track exists.
            @app.app.before_request
            def begin_import():
                if request.endpoint == "load":
                    g.import_id = object()
                    pending.add(g.import_id)

            @app.app.teardown_request
            def end_import(error):
                pending.discard(g.get("import_id"))

            with serve(app) as url:
                studio = app
                window.load_url(url)
                closed.wait()
        except (Exception, SystemExit):
            failed.set()
            logging.exception("Desktop startup or shutdown failed")
            if not closed.is_set():
                if not telemetry.managed():
                    notify("Check .session/desktop.log for details. You can also use Fretline.cmd.")
                window.events.closing -= can_close
                window.destroy()

    thread = Thread(target=start)
    window.events.closing += can_close
    window.events.shown += thread.start
    try:
        webview.start(gui="edgechromium", icon=str(ROOT / "static" / "fretline.ico"))
    finally:
        closed.set()
        if thread.ident is not None:
            thread.join()
    if failed.is_set() and telemetry.managed():
        raise SystemExit("Desktop startup or shutdown failed. See the studio console logs.")


def main():
    try:
        with own_session(SESSION_DIR):
            if sys.stderr is None:
                sys.stdout = sys.stderr = (SESSION_DIR / "desktop.log").open("w", encoding="utf-8", buffering=1)
            run()
    except SystemExit as exc:
        if telemetry.managed():
            raise
        notify(str(exc))
    except Exception:
        if telemetry.managed():
            raise
        logging.exception("Cannot open Fretline")
        notify("Could not open Fretline. Check the desktop dependencies and WebView2 runtime.")


if __name__ == "__main__":
    main()
