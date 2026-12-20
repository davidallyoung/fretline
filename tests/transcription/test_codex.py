import base64
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.transcription import codex
from fretline.transcription.measurements import measure
from fretline.tracks import standard


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", FRETLINE_CODEX_WORKERS=""))
        self.samples = np.sin(2 * np.pi * 440 * np.arange(SR) / SR)

    def test_measurements_are_bounded_and_closed(self):
        rows = measure(self.samples, "spectrum", {"centers_ms": [300], "peaks": 1})
        self.assertIn("440.0/", rows)
        self.assertIn("440.0/", measure(self.samples, "partials", {"hz": [220], "centers_ms": [300]}))
        self.assertIn("strength", measure(self.samples, "energy_changes", {}))
        for name, args in [("read", {}), ("spectrum", {"path": "file"}),
                           ("spectrum", {"centers_ms": [0]*161}), ("partials", {"hz": ["440"]})]:
            with self.assertRaises(ValueError):
                measure(self.samples, name, args)

    def stem(self, samples):
        folder = self.enterContext(TemporaryDirectory())
        path = Path(folder) / "private-title.wav"
        sf.write(path, samples, SR)
        return path

    def test_channel_capo_and_song_time(self):
        x = np.zeros((SR, 2))
        x[:, 1] = self.samples
        path = self.stem(x)
        answer = "[[10,42,6,0],[25,47,5,0],[210,44,6,2],[950,43,6,1]]"
        with patch.object(codex, "_request", return_value=(answer, "model")) as request:
            silent = codex.StemJob(path, "0", standard, 2)
            silent.run()
            self.assertIn("error", silent.status)
            request.assert_not_called()
            job = codex.StemJob(path, "1", standard, 2)
            job.run()
        audio, prompt = request.call_args.args
        self.assertEqual(len(audio), SR)
        self.assertNotIn("private-title", prompt)
        self.assertIn("[42, 47, 52, 57, 61, 66]", prompt)
        groups = job.status["groups"]
        self.assertEqual([g["time"] for g in groups], [.01, .21, .95])
        self.assertEqual(len(groups[0]["notes"]), 2)
        self.assertEqual(groups[0]["notes"][0]["end"], .21)
        self.assertEqual(groups[-1]["notes"][0]["end"], 1)

    def test_reject_invalid_answers_without_partial_replacement(self):
        for answer in ["not JSON", "[[999,40,6,0],[1,41,6,1]]", "[[1000,40,6,0]]",
                       "[[1,40,6,0],[3,41,6,1]]", "[[1,41,6,0]]", "[[0,40,0,0]]",
                       "[[5,40,6,false]]", "[[5,65,6,25]]", "[[-1,40,6,0]]"]:
            with self.subTest(answer=answer), self.assertRaises(codex.PassageError):
                codex._groups(answer, 0, 1000, standard, 0)

    def test_full_stem_keeps_clock_over_silence_and_final_section(self):
        audio = np.zeros(42 * SR)
        audio[:SR] = audio[-SR:] = self.samples
        path = self.stem(audio)
        with patch.object(codex, "_request", side_effect=[
                ("[[0,40,6,0]]", "model"), ("[[14400,47,5,2]]", "model")]) as request:
            job = codex.StemJob(path, "both", standard, 0)
            job.run()
        self.assertEqual(request.call_count, 2)
        self.assertEqual([g["time"] for g in job.status["groups"]], [0, 41.9])
        self.assertEqual(job.status["groups"][-1]["notes"][0]["end"], 42)

    def test_window_coverage_and_context(self):
        for duration in (500, 15000, 15001, 28001, 204707, 600000):
            windows = list(codex._windows(duration))
            cursor = 0
            for left, right, start, end in windows:
                self.assertEqual(left, cursor)
                self.assertLessEqual(end-start, codex.MAX_MS)
                self.assertEqual(start, max(0, left-500))
                self.assertEqual(end, min(duration, right+500))
                cursor = right
            self.assertEqual(cursor, duration)

    def test_reconcile_seam_jitter_in_both_directions(self):
        path = self.stem(np.tile(self.samples, 28))
        for delta in (10, -10):
            with patch.object(codex, "_request", side_effect=[
                    (f"[[100,40,6,0],[{14000+delta},45,5,0]]", "model"),
                    (f"[[{500-delta},45,5,0],[780,46,5,1]]", "model")]):
                job = codex.StemJob(path, "both", standard, 0)
                job.run()
            notes = [n for g in job.status["groups"] for n in g["notes"]]
            self.assertEqual([n["pitch"] for n in notes], [40, 45, 46])
            self.assertEqual(notes[1]["end"], notes[2]["start"])
            self.assertEqual(notes[2]["start"], 14.28)

    def test_stop_and_resume_only_with_matching_settings(self):
        path = self.stem(np.tile(self.samples, 28))
        job = codex.StemJob(path, "both", standard, 0)

        def stop(*_):
            job.stop.set()
            return "[[200,40,6,0]]", "model"

        with patch.object(codex, "_request", side_effect=stop):
            job.run()
        self.assertEqual(job.status, {"stopped": True, "resumable": True})
        self.assertFalse(codex.StemJob(path, "both", standard, 1, job).sections)
        resumed = codex.StemJob(path, "both", standard, 0, job)
        with patch.object(codex, "_request", return_value=("[]", "model")) as request:
            resumed.run()
        request.assert_called_once()
        self.assertEqual(resumed.status["groups"][0]["time"], .2)
        self.assertTrue(resumed.status["ready"])

    def test_parallelism_is_explicit_and_bounded(self):
        for setting, expected in [("", 1), ("1", 1), ("2", 2), ("3", 3), ("4", 1), ("many", 1)]:
            with patch.dict("os.environ", FRETLINE_CODEX_WORKERS=setting):
                self.assertEqual(codex.StemJob("test", "both", standard, 0).workers, expected)
        for invalid in [0, -1, 4, True, 1.5]:
            with self.assertRaises(ValueError):
                codex.StemJob("test", "both", standard, 0, workers=invalid)

    def marked_stem(self, count):
        # Put one impulse at a different offset in each 14-second section.
        audio = np.zeros(count * 14 * SR, dtype=np.float32)
        for i in range(count):
            audio[(14*i + i + 1) * SR] = .5
        return self.stem(audio)

    @staticmethod
    def impulse_reply(samples, prompt):
        ms = round(int(np.argmax(samples)) * 1000 / SR)
        return json.dumps([[ms, 40, 6, 0]]), "model"

    def test_parallel_results_match_serial_when_first_finishes_last(self):
        path = self.marked_stem(3)
        serial = codex.StemJob(path, "both", standard, 0)
        with patch.object(codex, "_request", self.impulse_reply):
            serial.run()
        parallel = codex.StemJob(path, "both", standard, 0, workers=2)
        third_started = Event()
        progress = []

        def reply(samples, prompt):
            if samples[SR]:
                self.assertTrue(third_started.wait(5))
            elif samples[round(3.5 * SR)]:
                progress.append(parallel.status)
                third_started.set()
            return self.impulse_reply(samples, prompt)

        with patch.object(codex, "_request", reply):
            parallel.run()
        self.assertEqual(progress[0]["completed"], 1)
        self.assertEqual(progress[0]["total"], 3)
        self.assertEqual(parallel.status, serial.status)
        self.assertEqual([g["time"] for g in parallel.status["groups"]], [1., 16., 31.])

    def test_parallel_failure_preserves_later_success_and_resumes_only_gaps(self):
        path = self.marked_stem(3)
        job = codex.StemJob(path, "both", standard, 0, workers=2)
        started = Barrier(2, timeout=5)

        def fail_first(samples, prompt):
            started.wait()
            if samples[SR]:
                raise codex.PassageError("Section failed")
            self.assertTrue(job.stop.wait(5))
            return self.impulse_reply(samples, prompt)

        with patch.object(codex, "_request", side_effect=fail_first) as requests:
            job.run()
        self.assertEqual(requests.call_count, 2)
        self.assertEqual(job.status, {"error": "Section failed", "resumable": True})
        self.assertEqual(set(job.sections), {1})
        resumed = codex.StemJob(path, "both", standard, 0, job, workers=1)
        with patch.object(codex, "_request", side_effect=self.impulse_reply) as requests:
            resumed.run()
        self.assertEqual(requests.call_count, 2)
        self.assertEqual([g["time"] for g in resumed.status["groups"]], [1., 16., 31.])

    def test_stop_drains_active_workers_without_sending_more_audio(self):
        path = self.marked_stem(4)
        job = codex.StemJob(path, "both", standard, 0, workers=3)
        started = Barrier(3, action=job.stop.set, timeout=5)

        def stop(samples, prompt):
            started.wait()
            return self.impulse_reply(samples, prompt)

        with patch.object(codex, "_request", side_effect=stop) as requests:
            job.run()
        self.assertEqual(requests.call_count, 3)
        self.assertEqual(set(job.sections), {0, 1, 2})
        self.assertEqual(job.status, {"stopped": True, "resumable": True})

    def test_timeout_identifies_the_section_limit(self):
        with patch.object(codex.shutil, "which", return_value="codex"), \
             patch.object(codex.subprocess, "Popen") as start, patch.object(codex, "Timer") as timer:
            def expire():
                timer.call_args.args[1]()

            timer.return_value.start.side_effect = expire
            with self.assertRaisesRegex(codex.PassageError, "timed out after 300 seconds"):
                with codex._server():
                    raise codex.PassageError("No transcription from Codex.")
            start.return_value.__enter__.return_value.kill.assert_called_once()

    def test_session_exposes_only_measurements_and_audio(self):
        def run(tool, effort=None):
            items = [
                dict(id=1, result={}),
                dict(id=2, result=dict(thread=dict(id="test"), model="audio-model", reasoningEffort="low")),
                dict(method="item/tool/call", id=5, params=dict(tool=tool, arguments={})),
                dict(method="item/completed", params=dict(item=dict(type="agentMessage", text="[]"))),
                dict(method="turn/completed", params=dict(turn=dict(status="completed"))),
            ]
            proc = SimpleNamespace(stdin=StringIO(), stdout=map(json.dumps, items))
            result = codex._session(proc, "empty", self.samples, "transcribe", effort=effort)
            self.assertEqual(result, ("[]", "audio-model"))
            return [json.loads(line) for line in proc.stdin.getvalue().splitlines()]

        messages = run("energy_changes")
        session = messages[2]["params"]
        self.assertNotIn("config", session)
        self.assertEqual(run("energy_changes", "low")[2]["params"]["config"]["model_reasoning_effort"], "low")
        with self.assertRaises(codex.PassageError):
            run("energy_changes", "high")
        self.assertTrue(session["isolatedDynamicTools"])
        self.assertTrue(session["ephemeral"])
        self.assertEqual(session["environments"], [])
        self.assertEqual({t["name"] for t in session["dynamicTools"]},
                         {"energy_changes", "spectrum", "partials"})
        turn = messages[3]["params"]
        self.assertEqual(turn["environments"], [])
        sample = base64.b64decode(turn["input"][1]["url"].split(",")[1])
        self.assertEqual(sf.info(BytesIO(sample)).samplerate, 16000)
        self.assertTrue(messages[-1]["result"]["success"])
        with self.assertRaises(codex.PassageError):
            run("shell")
