"""Experimental Windows window around the local studio."""
from contextlib import contextmanager
import ctypes
import logging
import sys
from threading import Event, Thread

from flask import g, request

from fretline.paths import SESSION_DIR
from fretline.web.server import StudioServer, own_session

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
    with StudioServer("127.0.0.1", 0, studio.app) as server:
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

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window("Fretline", html=LOADING, width=1280, height=900,
                                   min_size=(720, 540), background_color="#101113")
    closed = Event()
    pending = set()
    studio = None

    def can_close():
        if studio is None or pending or busy(studio.tracks):
            notify("Fretline is still preparing audio. Wait for it to finish, then close again.")
            return False

    def start():
        nonlocal studio
        if webview.renderer != "edgechromium":
            notify("Install the Microsoft Edge WebView2 Runtime or use Fretline.cmd.")
            window.events.closing -= can_close
            window.destroy()
            return
        try:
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
        except Exception:
            logging.exception("Desktop startup or shutdown failed")
            if not closed.is_set():
                notify("Check .session/desktop.log for details. You can also use Fretline.cmd.")
                window.events.closing -= can_close
                window.destroy()

    thread = Thread(target=start)
    window.events.closing += can_close
    window.events.shown += thread.start
    try:
        webview.start(gui="edgechromium")
    finally:
        closed.set()
        if thread.ident is not None:
            thread.join()


def main():
    try:
        with own_session(SESSION_DIR):
            if sys.stderr is None:
                sys.stdout = sys.stderr = (SESSION_DIR / "desktop.log").open("w", encoding="utf-8", buffering=1)
            run()
    except SystemExit as exc:
        notify(str(exc))
    except Exception:
        logging.exception("Cannot open Fretline")
        notify("Could not open Fretline. Check the desktop dependencies and WebView2 runtime.")


if __name__ == "__main__":
    main()
