"""Local Aspire diagnostics. Only fixed stage names and non-identifying attributes."""
from contextlib import contextmanager
import os
from time import perf_counter
from urllib.parse import urlsplit

_signals = None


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
        self.tracer = traces.get_tracer("fretline.audio")
        self.logger = logs.get_logger("fretline.audio")
        meter = metrics.get_meter("fretline.audio")
        self.duration = meter.create_histogram(
            "fretline.audio.duration", unit="s",
            explicit_bucket_boundaries_advisory=(.001, .01, .05, .1, .5, 1, 5, 10, 30, 60, 300, 600))
        self.memory = meter.create_gauge("fretline.cuda.allocated", unit="By")
        self.playback_errors = meter.create_counter("fretline.playback.errors")

    def report(self, name, elapsed, error):
        from opentelemetry.logs import SeverityNumber

        labels = {"stage": name, "outcome": "error" if error else "ok"}
        self.duration.record(elapsed, labels)
        severity = SeverityNumber.ERROR if error else SeverityNumber.INFO
        self.logger.emit(body=name, severity_number=severity, severity_text=severity.name,
                         attributes={**labels, "duration_ms": round(elapsed * 1000, 2),
                                     **({"error.type": error} if error else {})})


@contextmanager
def stage(name, **attributes):
    """Never export exception messages or stack traces, which may contain local paths."""
    if _signals is None:
        yield
        return

    from opentelemetry.trace import StatusCode

    with _signals.tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        start = perf_counter()
        error = None
        try:
            yield
        except Exception as exc:
            error = type(exc).__name__
            span.set_attribute("error.type", error)
            span.set_status(StatusCode.ERROR)
            raise
        finally:
            _signals.report(name, perf_counter() - start, error)


def cuda_memory():
    if _signals is not None:
        import torch
        if torch.cuda.is_initialized():
            _signals.memory.set(torch.cuda.memory_allocated())


def playback_error():
    if _signals is not None:
        from opentelemetry.logs import SeverityNumber
        _signals.playback_errors.add(1)
        _signals.logger.emit(body="Playback failed", severity_number=SeverityNumber.ERROR,
                             severity_text="ERROR")
