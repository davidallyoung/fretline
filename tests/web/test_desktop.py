from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from urllib.parse import urlsplit
from urllib.request import urlopen

from flask import Flask

from fretline.desktop import busy, serve


class DesktopTests(unittest.TestCase):
    def test_wait_for_active_work_but_allow_close_after_failure(self):
        song = SimpleNamespace(status={"stage": "Separating"})
        tracks = {"demo": SimpleNamespace(status={"ready": True}), "song": song}
        self.assertTrue(busy(tracks))
        song.status = {"error": "Model unavailable"}
        self.assertFalse(busy(tracks))

    def test_window_failure_releases_port_and_temporary_import(self):
        app = Flask(__name__)
        app.add_url_rule("/", "test", lambda: "local")
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        worker = self.enterContext(ThreadPoolExecutor(max_workers=1))
        studio = SimpleNamespace(app=app, worker=worker, prepare=lambda: None,
                                 tracks={"song": SimpleNamespace(folder=folder)},
                                 cleanup=lambda f: f.cleanup())
        with self.assertRaisesRegex(RuntimeError, "window closed"):
            with serve(studio) as url:
                address = urlsplit(url)
                self.assertEqual(address.hostname, "127.0.0.1")
                with urlopen(url, timeout=3) as response:
                    self.assertEqual(response.read(), b"local")
                raise RuntimeError("window closed")
        self.assertFalse(Path(folder.name).exists())
        with socket.socket() as listener:
            listener.bind((address.hostname, address.port))
