from concurrent.futures import Future
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from fretline.tracks import Track, standard
from fretline.transcription import codex
from fretline.web.app import app, tracks


class CodexRouteTests(TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.track = Track("test", Path("test"))
        self.track.stems = {"guitar-left-high": {"primary": "guitar-left-high"}, "drums": {}}
        self.track.ready()
        self.enterContext(patch.dict(tracks, test=self.track))
        self.worker = self.enterContext(patch("fretline.web.app.worker"))
        self.future = self.worker.submit.return_value = Future()
        self.addCleanup(self.future.cancel)
        self.data = dict(part="guitar-left-high", channel="both",
                         tuning=standard, capo=0, sendStem=True)

    def post(self, **overrides):
        return self.client.post("/codex/test", json=self.data | overrides, headers={"X-Fretline": "local"})

    def test_confirmation_and_guitar_required(self):
        self.assertEqual(self.client.post("/codex/test", json=self.data).status_code, 403)
        for change in [dict(sendStem=False), dict(sendStem=1), dict(part="drums"), dict(part="mix"),
                       dict(tuning=[40]), dict(capo=-1), dict(startMs=0), dict(sendClip=True, sendStem=False), dict(channel="left")]:
            self.assertEqual(self.post(**change).status_code, 400)
        self.worker.submit.assert_not_called()

    def test_stem_job_is_exclusive_and_can_be_stopped(self):
        response = self.post()
        self.assertEqual(response.status_code, 202)
        url = "/codex/test/" + response.json["job"]
        job = self.track.codex_job
        self.assertEqual(job.settings, (self.track.part_path("guitar-left-high"), "both", standard, 0))
        self.assertEqual(self.client.get(url).json, {"stage": "Queued"})
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(self.client.delete(url, headers={"X-Fretline": "local"}).status_code, 200)
        self.assertTrue(job.stop.is_set())
        self.assertEqual(self.client.get(url + "wrong").status_code, 404)
        self.future.set_result(None)

    def test_error_preserves_local_result_and_releases_session(self):
        before = self.track.status
        self.post()
        job = self.track.codex_job
        with patch.object(job, "_transcribe", side_effect=codex.PassageError("No clear notes")):
            job.run()
        self.future.set_result(None)
        status = self.client.get("/codex/test/" + job.id).json
        self.assertEqual(status["error"], "No clear notes")
        self.assertIs(self.track.status, before)
        self.assertEqual(self.post().status_code, 202)
