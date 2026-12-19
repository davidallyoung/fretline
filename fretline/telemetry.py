"""Local Aspire diagnostics. Only fixed stage names and non-identifying attributes."""
from contextlib import contextmanager
import os
from time import perf_counter, time, time_ns
from urllib.parse import urlsplit

_signals = None
SECONDS = (.001, .005, .01, .05, .1, .25, .5, 1, 2, 5, 10, 30, 60, 300, 600)
UI_ACTIONS = frozenset({
    "open", "import", "youtube", "split", "tab", "render", "synthesize", "export",
    "play.mix", "play.tab", "play.stem", "switch", "cached_tab", "metronome",
})


def managed():
    return os.environ.get("FRETLINE_ASPIRE") == "1"


def configure():
    """Aspire supplies the resource, authenticated OTLP endpoint and headers."""
    global _signals
    if not managed() or _signals is not None:
        return

    from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    # Keep all three signals on the AppHost endpoint even with per-signal
    # OTEL_EXPORTER_OTLP_*_ENDPOINT settings in the developer's shell.
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    if urlsplit(endpoint).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Fretline requires a local Aspire OTLP endpoint.")
    resource = Resource.create()
    traces = TracerProvider(resource=resource)
    traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint), schedule_delay_millis=1000))
    logs = LoggerProvider(resource=resource)
    logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint), schedule_delay_millis=1000))
    reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=endpoint), export_interval_millis=5000)
    metrics = MeterProvider(resource=resource, metric_readers=[reader])
    _signals = Signals(traces, logs, metrics)


class Signals:
    def __init__(self, traces, logs, metrics):
        from fretline.resources import Resources

        self.tracer = traces.get_tracer("fretline.audio")
        self.logger = logs.get_logger("fretline.audio")
        meter = metrics.get_meter("fretline.audio")

        def timing(name):
            return meter.create_histogram("fretline." + name, unit="s",
                                          explicit_bucket_boundaries_advisory=SECONDS)

        self.resources = Resources(meter, timing("stage.cpu.time"))
        self.startup = timing("startup.duration")
        self.duration = timing("audio.duration")
        self.jobs = timing("job.duration")
        self.wait = timing("queue.duration")
        self.queued = meter.create_up_down_counter("fretline.queue.depth")
        self.active = meter.create_up_down_counter("fretline.worker.active")
        self.factor = meter.create_histogram("fretline.job.realtime_factor", unit="1",
            explicit_bucket_boundaries_advisory=(.001, .01, .05, .1, .25, .5, 1, 2, 5, 10, 30))
        self.cache = meter.create_counter("fretline.cache.lookups")
        self.results = meter.create_counter("fretline.analysis.outputs")
        self.requests = timing("http.duration")
        self.bytes = meter.create_counter("fretline.http.response.size", unit="By")
        self.ui = timing("ui.duration")
        self.playback_errors = meter.create_counter("fretline.playback.errors")

    def report(self, name, elapsed, error, span, before, attributes):
        from opentelemetry.logs import SeverityNumber

        labels = {"stage": name, "outcome": "error" if error else "ok"}
        for key in ("cached", "detector", "device", "demo", "weights_cached"):
            if key in attributes:
                labels[key] = attributes[key]
        self.resources.finish(span, before, labels)
        self.duration.record(elapsed, labels)
        severity = SeverityNumber.ERROR if error else SeverityNumber.INFO
        self.logger.emit(body=name, severity_number=severity, severity_text=severity.name,
                         attributes={**labels, "duration_ms": round(elapsed * 1000, 2),
                                     **({"error.type": error} if error else {})})


@contextmanager
def stage(name, **attributes):
    """Never export exception messages or stack traces, which may contain local paths."""
    if _signals is None:
        yield None
        return

    from opentelemetry.trace import StatusCode

    with _signals.tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        start = perf_counter()
        before = _signals.resources.snapshot()
        error = None
        try:
            yield span
        except Exception as exc:
            error = type(exc).__name__
            span.set_attribute("error.type", error)
            span.set_status(StatusCode.ERROR)
            raise
        finally:
            _signals.report(name, perf_counter() - start, error, span, before, attributes)


def startup_result(error):
    """Count imports and window creation that precede telemetry configuration."""
    if _signals is not None:
        elapsed = time() - _signals.resources.process.create_time()
        _signals.startup.record(max(0, elapsed), {"outcome": "error" if error else "ok"})


def cache_lookup(cache, hit):
    if _signals is not None:
        _signals.cache.add(1, {"cache": cache, "result": "hit" if hit else "miss"})


def outputs(**counts):
    if _signals is not None:
        from opentelemetry.trace import get_current_span
        for kind, count in counts.items():
            get_current_span().set_attribute("output." + kind, count)
            _signals.results.add(count, {"kind": kind})


def submit(worker, track, mode, *args, **kwargs):
    """Carry the calling trace onto the single audio worker, including time queued."""
    signals = _signals
    if signals is None:
        worker.submit(track.run, mode, *args, **kwargs)
        return

    from opentelemetry import trace

    labels = {"job": mode, "demo": track.key == "demo"}
    start = perf_counter()
    job = signals.tracer.start_span("job." + mode, attributes=labels)
    queue = signals.tracer.start_span("worker.queue", context=trace.set_span_in_context(job))
    signals.queued.add(1)

    def run():
        began = perf_counter()
        queue.end()
        signals.queued.add(-1)
        signals.wait.record(began - start, labels)
        signals.active.add(1)
        outcome = "error"
        try:
            with trace.use_span(job, record_exception=False, set_status_on_exception=False):
                signals.resources.begin_job()
                success = track.run(mode, *args, **kwargs)
                elapsed = perf_counter() - began
                signals.resources.finish_job(job, mode)
                duration = track.info.get("mix", {}).get("duration")
                if not success:
                    job.set_status(trace.StatusCode.ERROR)
                else:
                    outcome = "ok"
                    if duration:
                        job.set_attributes({"audio.seconds": duration, "realtime_factor": elapsed / duration})
                        signals.factor.record(elapsed / duration, labels)
        except Exception:
            job.set_status(trace.StatusCode.ERROR)
            raise
        finally:
            signals.active.add(-1)
            signals.jobs.record(perf_counter() - start, {**labels, "outcome": outcome})
            job.end()

    try:
        worker.submit(run)
    except RuntimeError:
        signals.queued.add(-1)
        queue.end()
        job.set_status(trace.StatusCode.ERROR)
        job.end()
        raise
    return job


def trace_headers(span=None):
    if _signals is None:
        return {}
    from opentelemetry import trace
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    headers = {}
    TraceContextTextMapPropagator().inject(headers, context=trace.set_span_in_context(span) if span else None)
    return headers


def http_result(endpoint, status, elapsed, size):
    if _signals is None:
        return
    labels = {"endpoint": endpoint, "status": status}
    _signals.requests.record(elapsed, labels)
    if size is not None:
        _signals.bytes.add(size, labels)


def ui_result(data, parent):
    """Accept bounded timings, never arbitrary client labels, exception details or baggage."""
    if _signals is None or not isinstance(data, dict):
        return False
    action, ms, ok = data.get("action"), data.get("ms"), data.get("ok")
    if (not isinstance(action, str) or action not in UI_ACTIONS or type(ok) is not bool
            or type(ms) not in (int, float) or not 0 <= ms <= 3_600_000):
        return False

    from opentelemetry.trace import StatusCode
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    _signals.ui.record(ms / 1000, {"action": action, "outcome": "ok" if ok else "error"})
    # Routine switches and play clicks need a distribution, not a trace per click.
    if parent or not ok or action in ("export", "synthesize", "open"):
        context = TraceContextTextMapPropagator().extract({"traceparent": parent} if parent else {})
        end = time_ns()
        span = _signals.tracer.start_span("ui." + action, context=context, start_time=end - int(ms * 1e6))
        if not ok:
            span.set_status(StatusCode.ERROR)
        span.end(end_time=end)
    return True


def playback_error():
    if _signals is not None:
        from opentelemetry.logs import SeverityNumber
        _signals.playback_errors.add(1)
        _signals.logger.emit(body="Playback failed", severity_number=SeverityNumber.ERROR,
                             severity_text="ERROR")
