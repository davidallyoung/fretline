"""Select a channel and normalize it for either note detector."""
import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.telemetry import stage
from fretline.transcription.chords import transcribe


def detect(path, channel, progress, detector="chords"):
    with stage("notes.read"):
        samples, _ = sf.read(path, dtype="float32", always_2d=True)
        mono = samples.mean(axis=1) if channel == "both" else samples[:, int(channel)]
        peak = np.max(abs(mono))
    if peak < .0001:
        return []
    if detector == "melody":
        from fretline.transcription.riff import detect as analyze
    else:
        analyze = transcribe
    return analyze(mono * (.92 / peak), SR, progress)
