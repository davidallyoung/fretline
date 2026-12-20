"""Offline protocol tests. These trials never start the CLI or use a model."""
from contextlib import nullcontext
from io import StringIO
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.multiguitar import effort


class EffortTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.wav = folder / "private-song.wav"
        sf.write(self.wav, np.sin(2 * np.pi * 110 * np.arange(SR) / SR), SR)
        self.tuning = [40, 45, 50, 55, 59, 64]
        self.request = self.enterContext(patch.object(effort.codex, "_server", side_effect=self.fake_server))
        self.model = "requested"
        self.level = "low"
        self.answer = "[[100,45,5,0]]"
        self.stdin = StringIO()

    def fake_server(self):
        messages = [
            dict(id=1, result={}),
            dict(id=2, result=dict(thread=dict(id="test"), model=self.model, reasoningEffort=self.level)),
            dict(id=3, result={}),
            dict(method="thread/tokenUsage/updated", params=dict(tokenUsage=dict(total=dict(totalTokens=4)))),
            dict(method="item/tool/call", id=5, params=dict(tool="energy_changes", arguments={})),
            dict(method="item/tool/call", id=6, params=dict(tool="partials", arguments={"hz": ["bad"]})),
            dict(method="item/completed", params=dict(item=dict(type="agentMessage", text=self.answer))),
            dict(method="thread/tokenUsage/updated", params=dict(tokenUsage=dict(total=dict(
                inputTokens=17, outputTokens=12, reasoningOutputTokens=8, totalTokens=29)))),
            dict(method="turn/completed", params=dict(turn=dict(status="completed"))),
        ]
        proc = SimpleNamespace(stdin=self.stdin, stdout=map(json.dumps, messages))
        return nullcontext((proc, "empty"))

    def trial(self, audio=True):
        record = effort.run(self.wav, self.tuning, "requested", "low", audio)
        sent = [json.loads(line) for line in self.stdin.getvalue().splitlines()]
        return record, sent

    def test_audio_trial_preserves_isolation_and_counts_cumulative_usage_once(self):
        result, sent = self.trial()
        self.assertNotIn("error", result)
        session = sent[2]["params"]
        self.assertTrue(session["isolatedDynamicTools"])
        self.assertTrue(session["ephemeral"])
        self.assertEqual(session["environments"], [])
        self.assertEqual(session["model"], "requested")
        self.assertEqual(session["config"]["model_reasoning_effort"], "low")
        self.assertEqual([item["type"] for item in sent[3]["params"]["input"]], ["text", "audio"])
        self.assertEqual(result["model"], "requested")
        self.assertEqual(result["effort"], "low")
        self.assertEqual(result["usage"]["totalTokens"], 29)
        self.assertEqual(result["usage"]["reasoningOutputTokens"], 8)
        self.assertEqual(result["calls"], 2)
        self.assertEqual(result["failed_calls"], 1)
        self.assertEqual(result["tool_counts"], {"energy_changes": 1, "partials": 1})
        self.assertGreaterEqual(result["elapsed"], result["turn_elapsed"])
        self.assertEqual(result["groups"][0]["notes"][0]["pitch"], 45)

    def test_measurements_only_omits_waveform_and_private_title(self):
        with patch.object(effort.codex, "_audio_input") as encode:
            result, sent = self.trial(audio=False)
        encode.assert_not_called()
        self.assertNotIn("error", result)
        items = sent[3]["params"]["input"]
        self.assertEqual([item["type"] for item in items], ["text"])
        self.assertNotIn("attached audio", items[0]["text"])
        self.assertNotIn("data:audio/", self.stdin.getvalue())
        self.assertNotIn("private-song", self.stdin.getvalue())
        self.assertNotIn("private-song", json.dumps(result))
        self.assertTrue(sent[4]["result"]["success"])

    def test_effort_mismatch_sends_no_turn(self):
        self.level = "high"
        result, sent = self.trial()
        self.assertIn("different effort", result["error"])
        self.assertEqual(result["effort"], "high")
        self.assertEqual(result["requested_effort"], "low")
        self.assertFalse(any(m.get("method") == "turn/start" for m in sent))

    def test_model_mismatch_sends_no_turn(self):
        self.model = "other"
        result, sent = self.trial()
        self.assertIn("different model", result["error"])
        self.assertEqual(result["model"], "other")
        self.assertFalse(any(m.get("method") == "turn/start" for m in sent))

    def test_bad_fingering_retains_error_usage_and_timing(self):
        self.answer = "[[100,45,5,12]]"
        result, _ = self.trial()
        self.assertIn("error", result)
        self.assertNotIn("groups", result)
        self.assertEqual(result["usage"]["totalTokens"], 29)
        self.assertGreater(result["elapsed"], 0)

    def test_silence_and_wrong_rate_never_submit(self):
        sf.write(self.wav, np.zeros(SR), SR)
        result, _ = self.trial()
        self.assertEqual(result["skipped"], "silence")
        self.assertEqual(result["groups"], [])
        sf.write(self.wav, np.ones(SR), 16000)
        result, _ = self.trial()
        self.assertIn("error", result)
        self.request.assert_not_called()

    def test_paired_sections_measure_real_overlap_and_match_identical_requests(self):
        samples = np.zeros(28 * SR)
        samples[SR] = samples[15 * SR] = .5
        sf.write(self.wav, samples, SR)
        ref = dict(tuning=self.tuning, sha256=hashlib.sha256(self.wav.read_bytes()).hexdigest(),
                   notes=[dict(start=s, pitch=40) for s in (1, 15)])
        manifest = self.wav.with_suffix(".json")
        manifest.write_text(json.dumps({self.wav.stem: ref}))
        both_active = Barrier(2, timeout=5)

        def answer(samples, prompt, result):
            if request.call_count > 2:
                both_active.wait()
            ms = round(int(np.argmax(samples)) * 1000 / SR)
            return json.dumps([[ms, 40, 6, 0]]), "requested"

        request = self.enterContext(patch.object(effort, "_request", side_effect=answer))
        output = manifest.with_name("paired.json")
        with patch("sys.argv", ["effort", str(manifest), str(output), "--model", "requested",
                                "--effort", "low", "--send-audio", "--paired-sections", "--workers", "2"]), \
                patch("sys.stdout", new_callable=StringIO) as log:
            effort.main()
        self.assertIn("1/1 pairs comparable", log.getvalue())
        pair = json.loads(output.read_text())["clips"][self.wav.stem]
        self.assertEqual(request.call_count, 4)
        self.assertTrue(pair["matched"])
        self.assertEqual(pair["1"]["peak"], 1)
        self.assertEqual(pair["2"]["peak"], 2)
        self.assertEqual(pair["2"]["groups"], pair["1"]["groups"])
        self.assertEqual(pair["2"]["score"]["f1"], 1)
        self.assertEqual(pair["speedup"], pair["1"]["elapsed"] / pair["2"]["elapsed"])

    def test_a_single_active_section_cannot_demonstrate_a_speedup(self):
        ref = dict(tuning=self.tuning, sha256=hashlib.sha256(self.wav.read_bytes()).hexdigest(),
                   notes=[dict(start=.1, pitch=45)])
        manifest = self.wav.with_suffix(".json")
        manifest.write_text(json.dumps({self.wav.stem: ref}))
        pair = effort.paired(manifest, "requested", "low", 3)["clips"][self.wav.stem]
        self.assertTrue(pair["matched"])
        self.assertEqual(pair["3"]["peak"], 1)
        self.assertNotIn("speedup", pair)

    def test_batch_keeps_failed_trials_and_scores_wrong_track_notes(self):
        ref = dict(tuning=self.tuning, sha256=hashlib.sha256(self.wav.read_bytes()).hexdigest(),
                   notes=[dict(start=.1, pitch=45, string=5, fret=0)],
                   other=[dict(start=.3, pitch=47)])
        manifest = self.wav.with_suffix(".json")
        manifest.write_text(json.dumps({self.wav.stem: ref}))
        self.answer = "[[110,45,5,0],[300,47,5,2]]"
        def evaluate():
            return effort.batch(manifest, "requested", "low", True, workers=3)
        result = evaluate()
        score = result["clips"][self.wav.stem]["score"]
        self.assertEqual(score["position_hits"], 1)
        self.assertEqual(score["other_only"], 1)
        self.assertEqual(score["f1"], 2/3)
        self.level = "high"
        failed = evaluate()
        self.assertEqual(failed["errors"], 1)
        self.assertEqual(failed["clips"][self.wav.stem]["score"]["f1"], 0)
        self.wav.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Recording changed"):
            evaluate()
        self.assertEqual(self.request.call_count, 2)
