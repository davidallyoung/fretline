"""Resource samples for the optional local Aspire session."""
from contextlib import suppress
import os
import shutil
from time import process_time

import psutil
from opentelemetry.metrics import Observation
import torch

from fretline.paths import SESSION_DIR


class Resources:
    def __init__(self, meter, cpu_time):
        self.process = psutil.Process()
        self.process.cpu_percent()
        psutil.cpu_percent()
        self.cores = os.cpu_count() or 1
        self.cpu = cpu_time
        self.io = getattr(self.process, "io_counters", None)
        self.peak = meter.create_histogram("fretline.cuda.peak", unit="By",
            explicit_bucket_boundaries_advisory=tuple(2**i for i in range(26, 36)))

        def gauge(name, unit, sample):
            def observe(options):
                # Optional counters can be unavailable during shutdown or on CPU-only builds.
                with suppress(psutil.Error, OSError, RuntimeError):
                    value = sample()
                    if value is not None:
                        yield Observation(value)
            meter.create_observable_gauge("fretline." + name, callbacks=[observe], unit=unit)

        gauge("process.cpu", "%", lambda: self.process.cpu_percent() / self.cores)
        gauge("system.cpu", "%", psutil.cpu_percent)
        gauge("process.memory", "By", lambda: self.process.memory_info().rss)
        gauge("system.memory.available", "By", lambda: psutil.virtual_memory().available)
        gauge("workspace.free", "By", lambda: shutil.disk_usage(SESSION_DIR).free)
        gauge("cuda.allocated", "By", lambda: torch.cuda.memory_allocated() if torch.cuda.is_initialized() else None)
        gauge("cuda.reserved", "By", lambda: torch.cuda.memory_reserved() if torch.cuda.is_initialized() else None)
        if self.io:
            meter.create_observable_counter("fretline.process.io", callbacks=[self.observe_io], unit="By")

    def observe_io(self, options):
        with suppress(psutil.Error, OSError):
            io = self.io()
            yield Observation(io.read_bytes, {"direction": "read"})
            yield Observation(io.write_bytes, {"direction": "write"})

    def snapshot(self):
        with suppress(psutil.Error, OSError):
            values = {"process.cpu.seconds": process_time(), "process.rss.delta": self.process.memory_info().rss}
            if self.io:
                io = self.io()
                values.update({"process.io.read_bytes": io.read_bytes, "process.io.write_bytes": io.write_bytes})
            return values

    def finish(self, span, before, attributes):
        after = self.snapshot()
        if before and after:
            deltas = {key: after[key] - value for key, value in before.items()}
            span.set_attributes(deltas)
            self.cpu.record(deltas["process.cpu.seconds"], attributes)

    def begin_job(self):
        # One worker owns CUDA inference. Never initialize CUDA just to measure it.
        if torch.cuda.is_initialized():
            with suppress(RuntimeError):
                torch.cuda.reset_peak_memory_stats()

    def finish_job(self, span, mode):
        if torch.cuda.is_initialized():
            with suppress(RuntimeError):
                peak = torch.cuda.max_memory_allocated()
                span.set_attribute("cuda.peak_bytes", peak)
                self.peak.record(peak, {"job": mode})
