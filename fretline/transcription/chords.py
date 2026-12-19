"""Polyphonic guitar note events from Spotify Basic Pitch's bundled ONNX model."""

from functools import lru_cache
from importlib.metadata import distribution
from math import ceil

import numpy as np
import onnxruntime as ort
from scipy.ndimage import binary_closing
from scipy.signal import find_peaks, resample_poly

from fretline.telemetry import stage


# The icassp_2022 model uses 172 output frames per 43,844-sample input.
RATE = 22_050
HOP = 256
WINDOW = 43_844
MARGIN = 15
STEP = 172 - 2 * MARGIN
FRAME_SECONDS = HOP / RATE
MIN_FRAMES = 6  # 70 ms, short enough for quick picked runs


@lru_cache(maxsize=1)
@stage("chords.load")
def _model():
    # Read the asset without importing Basic Pitch's optional Python ML stack.
    path = distribution("basic-pitch").locate_file(
        "basic_pitch/saved_models/icassp_2022/nmp.onnx"
    )
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


def _activations(samples, progress):
    model = _model()
    size = ceil(len(samples) / HOP)
    frames = np.empty((size, 88), dtype=np.float32)
    onsets = np.empty_like(frames)
    samples = np.pad(samples, (MARGIN * HOP, WINDOW))
    # Keep only each window's center. Advancing in *whole frames* prevents
    # gradual timing drift, including on tracks several minutes long.
    for i in range(0, size, STEP):
        window = samples[i * HOP : i * HOP + WINDOW]
        notes, attacks = model.run(
            ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
            {model.get_inputs()[0].name: window[None, :, None]},
        )
        stop = min(i + STEP, size)
        center = slice(MARGIN, MARGIN + stop - i)
        frames[i:stop] = notes[0, center]
        onsets[i:stop] = attacks[0, center]
        progress(0.95 * stop / size)
    return frames, onsets


def _events(frames, onsets, duration):
    events = []
    strengths = {}
    # Piano key 0 is A0. Include down-tuned guitars through high solo notes.
    for pitch in range(28, 94):
        activity = frames[:, pitch - 21]
        attacks = onsets[:, pitch - 21]
        # Bridge brief dropouts in the sustain, but split repeated attacks.
        active = binary_closing(np.pad(activity >= 0.3, 4), np.ones(5))[4:-4]
        edges = np.diff(active.astype(np.int8), prepend=0, append=0)
        peaks, _ = find_peaks(attacks, height=0.55, prominence=0.2, distance=MIN_FRAMES)
        for left, right in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            if right - left < MIN_FRAMES:
                continue
            first = peaks.searchsorted(left - 4)
            last = peaks.searchsorted(right - MIN_FRAMES + 1)
            starts = peaks[first:last].tolist()
            if not starts or starts[0] - left >= MIN_FRAMES:
                starts.insert(0, int(left))
            # A second transient on a still-rising note (e.g. slapback delay)
            # can masquerade as a re-pick. Keep rapid runs, and keep pairs
            # where the pitch clearly decays before the second attack.
            if len(starts) == 2 and starts[1] - starts[0] <= 13:
                between = activity[max(left, starts[0]):starts[1]]
                if between.max() - between[-3:].min() < 0.05:
                    starts.pop()
            for start, stop in zip(starts, starts[1:] + [int(right)]):
                sustain = activity[max(left, start):stop]
                strength = float(sustain.mean())
                # Weak partials can have strong transients. Require audible
                # sustain too, or a strong sustained pitch for legato notes.
                if strength < 0.4 or (attacks[start] < 0.5 and sustain.max() < 0.58):
                    continue
                # A strong fundamental can trigger an extra weak octave.
                # Only suppress it if they start together, so independent
                # melody notes and full-voiced power chords survive.
                if strength < 0.46 and any(
                    strengths.get((pitch - 12, i), 0.0) > strength + 0.2
                    for i in range(start - 3, start + 4)
                ):
                    continue
                strengths[pitch, start] = strength
                events.append({
                    "start": start * FRAME_SECONDS,
                    "end": min(duration, stop * FRAME_SECONDS),
                    "pitch": pitch,
                    "confidence": strength,
                })
    return sorted(events, key=lambda event: event["start"])


def transcribe(audio, sr, progress, *, refine=False):
    """Return time-ordered notes from mono audio, reporting progress in [0, 1]."""
    progress(0.0)
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim != 1 or sr <= 0:
        raise ValueError("Expected mono samples and a positive sample rate.")
    if not samples.size or np.max(np.abs(samples)) < 1e-6:
        progress(1.0)
        return []
    duration = len(samples) / sr
    if sr != RATE:
        with stage("notes.resample"):
            samples = resample_poly(samples, RATE, sr)
    with stage("chords.inference"):
        frames, onsets = _activations(samples, (lambda p: progress(.6 * p)) if refine else progress)
    if refine:
        from . import guitar
        with stage("chords.guitar"):
            prediction = guitar.predict(samples, frames, onsets, lambda p: progress(.6 + .39 * p))
        with stage("chords.events"):
            notes = guitar.events(prediction, frames, onsets, duration, samples)
    else:
        with stage("chords.events"):
            notes = _events(frames, onsets, duration)
    progress(1.0)
    return notes
