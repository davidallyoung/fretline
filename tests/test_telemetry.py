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
        jobs = next(p for p in timing.data.data_points if p.attributes["stage"] == "audio.tab")
        self.assertEqual(jobs.count, 2)
        self.assertGreater(jobs.sum, 0)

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
