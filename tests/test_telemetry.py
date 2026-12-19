"""Exercise the optional SDK without contacting a collector."""
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fretline import telemetry
from fretline.tracks import Track, standard
from fretline.web.app import app


class StandaloneTests(unittest.TestCase):
    def test_ambient_collector_does_not_enable_export(self):
        with patch.dict(os.environ, {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317"}, clear=True):
            telemetry.configure()
            with telemetry.stage("audio.tab"):
                self.assertIsNone(telemetry._signals)


    @unittest.skipUnless(find_spec("opentelemetry"), "requires the aspire group")
    def test_aspire_requires_local_collector(self):
        with patch.dict(os.environ, {"FRETLINE_ASPIRE": "1",
                                    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://example.org"}):
            with self.assertRaisesRegex(RuntimeError, "local Aspire"):
                telemetry.configure()


@unittest.skipUnless(find_spec("opentelemetry"), "requires the aspire group")
class TelemetryTests(unittest.TestCase):
    def setUp(self):
        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        self.spans = InMemorySpanExporter()
        self.logs = InMemoryLogRecordExporter()
        self.reader = InMemoryMetricReader()
        traces = TracerProvider()
        traces.add_span_processor(SimpleSpanProcessor(self.spans))
        logs = LoggerProvider()
        logs.add_log_record_processor(SimpleLogRecordProcessor(self.logs))
        metrics = MeterProvider(metric_readers=[self.reader])
        for provider in (traces, logs, metrics):
            self.addCleanup(provider.shutdown)
        self.enterContext(patch.object(telemetry, "_signals", telemetry.Signals(traces, logs, metrics)))

    def test_retuning_shows_cache_hit_and_correlated_timings(self):
        track = Track("test", Path("."))
        with patch("fretline.tracks.detect", return_value=[]):
            for capo in (0, 1):
                track.run("tab", "both", standard, capo)
        spans = self.spans.get_finished_spans()
        jobs = [s for s in spans if s.name == "audio.tab"]
        detect = [s for s in spans if s.name == "notes.detect"]
        self.assertEqual([s.attributes["cached"] for s in detect], [False, True])
        self.assertEqual([s.parent.span_id for s in detect], [s.context.span_id for s in jobs])
        self.assertEqual({s.context.span_id for s in spans},
                         {r.log_record.span_id for r in self.logs.get_finished_logs()})
        metrics = self.reader.get_metrics_data().resource_metrics[0].scope_metrics[0].metrics
        timing = next(m for m in metrics if m.name == "fretline.audio.duration")
        jobs = [p for p in timing.data.data_points if p.attributes["stage"] == "audio.tab"]
        self.assertEqual({p.attributes["cached"] for p in jobs}, {False, True})
        self.assertTrue(all(p.count == 1 and p.sum > 0 for p in jobs))
        self.assertEqual({p.attributes["detector"] for p in jobs}, {"chords"})

    def test_handled_failure_leaves_private_context_out_of_telemetry(self):
        with patch("fretline.tracks.separate", side_effect=ValueError("private song.wav")):
            with TemporaryDirectory() as directory:
                track = Track("test", Path(directory))
                track.run("split", "both", standard, 0)
        self.assertEqual(track.status["error"], "private song.wav")
        spans = self.spans.get_finished_spans()
        self.assertEqual([s.name for s in spans], ["stems.separate", "audio.split"])
        for span in spans:
            self.assertFalse(span.status.is_ok)
            self.assertEqual(span.attributes["error.type"], "ValueError")
            self.assertFalse(span.events)
            self.assertNotIn("private", span.to_json())
        for item in self.logs.get_finished_logs():
            self.assertNotIn("private", item.to_json())

    def test_playback_failure_requires_local_header(self):
        client = app.test_client()
        self.assertEqual(client.post("/playback-error").status_code, 403)
        result = client.post("/playback-error", headers={"X-Fretline": "local"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.logs.get_finished_logs()[0].log_record.body, "Playback failed")

    def points(self, name):
        metrics = self.reader.get_metrics_data().resource_metrics[0].scope_metrics[0].metrics
        return next(metric.data.data_points for metric in metrics if metric.name == "fretline." + name)

    def test_queue_and_client_timing_share_worker_trace(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from fretline.web.app import tracks

        track = Track("private-id", Path("."))
        track.info["mix"] = {"duration": 10}
        track.stems["keys"] = {}
        track.events["keys", "both", "chords"] = []
        track.ready()
        client = app.test_client()
        headers = {"X-Fretline": "local"}
        gate = Event()
        with ThreadPoolExecutor(max_workers=1) as worker, patch.dict(tracks, {track.key: track}), \
                patch("fretline.web.app.worker", worker):
            worker.submit(gate.wait, 5)
            response = client.post("/run/private-id", headers=headers, json={"mode": "tab", "part": "keys"})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(self.points("queue.depth")[0].value, 1)
            gate.set()
        headers["traceparent"] = response.headers["traceparent"]
        result = client.post("/ui-timing", headers=headers, json={"action": "tab", "ms": 420, "ok": True})
        self.assertEqual(result.status_code, 204)
        spans = {s.name: s for s in self.spans.get_finished_spans()}
        parent = spans["job.tab"]
        for child in ("ui.tab", "worker.queue", "audio.tab"):
            self.assertEqual(spans[child].parent.span_id, parent.context.span_id)
        self.assertLessEqual(spans["worker.queue"].end_time, spans["audio.tab"].start_time)
        self.assertGreater(parent.attributes["realtime_factor"], 0)
        self.assertIn("process.cpu.seconds", spans["audio.tab"].attributes)
        self.assertEqual(self.points("queue.depth")[0].value, 0)
        self.assertEqual(self.points("worker.active")[0].value, 0)
        self.assertAlmostEqual(self.points("ui.duration")[0].sum, .42)
        self.assertEqual(self.points("cache.lookups")[0].attributes["result"], "hit")
        self.assertGreater(self.points("process.memory")[0].value, 0)
        for span in spans.values():
            self.assertNotIn(track.key, span.to_json())

    def test_reject_unbounded_client_dimensions_and_durations(self):
        client = app.test_client()
        sample = dict(action="render", ms=9, ok=True)
        self.assertEqual(client.post("/ui-timing", json=sample).status_code, 403)
        for changes in (dict(action="private.wav"), dict(ms=-1), dict(ms=True), dict(ms=float("nan")),
                        dict(ms=3600001), dict(action=[]), dict(ok="yes")):
            result = client.post("/ui-timing", json={**sample, **changes}, headers={"X-Fretline": "local"})
            self.assertEqual(result.status_code, 400)
        self.assertFalse(self.spans.get_finished_spans())

    def test_rejected_import_links_ui_and_records_http_error(self):
        client = app.test_client()
        headers = {"X-Fretline": "local"}
        response = client.post("/load", headers=headers, json=[])
        self.assertEqual(response.status_code, 400)
        headers["traceparent"] = response.headers["traceparent"]
        client.post("/ui-timing", headers=headers, json={"action": "youtube", "ms": 12, "ok": False})
        server, ui = self.spans.get_finished_spans()
        self.assertEqual(ui.parent.span_id, server.context.span_id)
        self.assertFalse(ui.status.is_ok)
        self.assertEqual(self.points("http.duration")[0].attributes, {"endpoint": "load", "status": 400})
        self.assertEqual(self.points("ui.duration")[0].attributes["outcome"], "error")

    def test_job_peak_includes_allocations_released_before_collection(self):
        from concurrent.futures import ThreadPoolExecutor
        track = Track("demo", Path("."))
        track.events["keys", "both", "chords"] = []
        with patch("torch.cuda.is_initialized", return_value=True), \
                patch("torch.cuda.reset_peak_memory_stats") as reset, \
                patch("torch.cuda.max_memory_allocated", return_value=1234), \
                ThreadPoolExecutor(max_workers=1) as worker:
            telemetry.submit(worker, track, "tab", "both", standard, 0, part="keys")
        reset.assert_called_once()
        job = next(s for s in self.spans.get_finished_spans() if s.name == "job.tab")
        self.assertEqual(job.attributes["cuda.peak_bytes"], 1234)
        self.assertEqual(self.points("cuda.peak")[0].sum, 1234)

    def test_failed_analysis_has_error_job_and_no_speed_measurement(self):
        from concurrent.futures import ThreadPoolExecutor
        track = Track("test", Path("."))
        track.info["mix"] = {"duration": 10}
        with patch("fretline.tracks.detect", side_effect=ValueError("private.wav")), \
                ThreadPoolExecutor(max_workers=1) as worker:
            telemetry.submit(worker, track, "tab", "both", standard, 0)
        job = next(s for s in self.spans.get_finished_spans() if s.name == "job.tab")
        self.assertFalse(job.status.is_ok)
        self.assertNotIn("realtime_factor", job.attributes)
        self.assertEqual(self.points("job.duration")[0].attributes["outcome"], "error")
