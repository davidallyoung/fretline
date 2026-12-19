import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.web.app import app


class StudioTests(unittest.TestCase):
    def test_readiness_waits_for_successful_demo(self):
        client = app.test_client()
        for error in (None, "Model unavailable"):
            startup = Future()
            with patch("fretline.web.app.startup", startup):
                self.assertEqual(client.get("/ready").status_code, 503)
                startup.set_result(error)
                result = client.get("/ready")
                self.assertEqual(result.status_code, 503 if error else 200)
                self.assertEqual(result.json, {"error": error} if error else {"ready": True})

    def test_studio_and_static_assets(self):
        client = app.test_client()
        with client.get("/") as page:
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"<title>Fretline", page.data)
            for asset in ("/static/app.js", "/static/style.css", "/static/pick.svg", "/static/cover.svg"):
                with self.subTest(asset=asset), client.get(asset) as response:
                    self.assertIn(asset.encode(), page.data)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.data)

    def test_upload_playback_and_release(self):
        session = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("fretline.web.app.SESSION_DIR", session))
        client = app.test_client()
        headers = {"X-Fretline": "local"}
        source = BytesIO()
        sf.write(source, np.zeros(16000), 8000, format="WAV")
        source.seek(0)
        result = client.post("/load", data={"file": (source, "test.wav")}, headers=headers)
        self.assertEqual(result.status_code, 200, result.data)
        key = result.json["id"]
        try:
            self.assertEqual(result.json["mix"]["duration"], 2)
            with client.get(f"/audio/{key}/mix") as audio:
                self.assertEqual(audio.status_code, 200)
                info = sf.info(BytesIO(audio.data))
                self.assertEqual((info.samplerate, info.channels), (SR, 2))
        finally:
            # Wait for the queued cleanup before inspecting the session directory.
            with ThreadPoolExecutor(max_workers=1) as worker, patch("fretline.web.app.worker", worker):
                released = client.delete(f"/track/{key}", headers=headers)
        self.assertEqual(released.status_code, 200)
        self.assertEqual(client.get(f"/status/{key}").status_code, 404)
        self.assertEqual(list(session.iterdir()), [])
