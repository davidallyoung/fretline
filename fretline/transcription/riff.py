"""Follow one pitched line on an isolated stem, including down-tuned guitars."""

import numpy as np
from scipy.fft import rfft
from scipy.signal import find_peaks, resample_poly
import torch

from fretline.telemetry import stage


RATE = 16_000
HOP = 160  # 10 ms between frame centers
NOTES = np.arange(28, 94)
WINDOW = 1920
FFT = 2048
BAND = slice(6, 201)  # 47–1562 Hz
MIN_FRAMES = 7


def _harmonics():
    """Score how much energy falls near integer multiples of each candidate."""
    fundamentals = 440 * 2 ** ((NOTES - 69) / 12)
    bins = np.fft.rfftfreq(FFT, 1 / RATE)[BAND, None]
    partial = np.maximum(1, np.rint(bins / fundamentals))
    width = 8 + .006 * bins
    error = (bins - partial * fundamentals) / width
    # Subtract the expected match for a flat spectrum. Otherwise the denser
    # combs at low pitches pick up more energy just by chance.
    baseline = np.minimum(.75, 2.5 * width / fundamentals)
    return ((np.exp(-.5 * error**2) - baseline) * partial**-.15).astype("f")


@torch.inference_mode()
def _scores(samples, progress):
    import torchcrepe

    device = "cuda" if torch.cuda.is_available() else "cpu"
    batch = 512 if device == "cuda" else 128
    inputs = torchcrepe.preprocess(torch.from_numpy(samples)[None], RATE, HOP, batch, device)
    # CREPE's bins start at 1997.379 cents above 10 Hz and have 20-cent
    # spacing. Pool the five bins per semitone without random pitch dither.
    first = 69 + 12 * np.log2(10 / 440) + 19.97379
    indices = np.rint((NOTES - first) * 5).astype(int)[:, None] + np.arange(-2, 3)
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(samples, WINDOW // 2), WINDOW)[::HOP]
    window = np.hanning(WINDOW).astype("f")
    weights = _harmonics()
    scores = np.empty((len(windows), len(NOTES)), dtype="f")
    for i, frames in enumerate(inputs):
        start = i * batch
        stop = start + len(frames)
        pred = torchcrepe.infer(frames, "full", device).cpu().numpy()
        strength = pred[:, indices].max(axis=2)
        # A distorted note with a weak fundamental can be recognized as its
        # second, third or fourth harmonic. Let the spectrum break the tie.
        support = strength.copy()
        for interval, gain in ((12, .72), (19, .5), (24, .4)):
            support[:, :-interval] = np.maximum(support[:, :-interval], gain * strength[:, interval:])
        spectrum = abs(rfft(windows[start:stop] * window, FFT)[:, BAND])
        match = spectrum @ weights / (spectrum.sum(axis=1, keepdims=True) + 1e-8)
        scores[start:stop] = .4 * support + .6 * np.clip(match / .35, 0, 1)
        progress(.9 * stop / len(scores))

    # CREPE normalizes frames, so a near-silent bleed can look like a strong
    # note. Gate weak frames with the original 30 ms RMS envelope.
    middle = WINDOW // 2
    energy = np.sqrt(np.mean(windows[:, middle-240:middle+240] ** 2, axis=1))
    reference = max(np.percentile(energy, 99), .2 * energy.max())
    scores *= np.minimum(1, energy / (.16 * reference + 1e-8))[:, None]
    return scores, energy


def _path(scores):
    """Best continuous path with a rest state and a penalty for brief jumps."""
    count = len(NOTES) + 1
    jumps = np.abs(np.arange(count)[:, None] - np.arange(count))
    cost = 1.8 + np.minimum(jumps * .14, 1.8)
    cost[-1, :] = cost[:, -1] = 1.8
    np.fill_diagonal(cost, 0)
    previous = np.empty((len(scores), count), dtype=np.int8)
    best = np.zeros(count)
    for i, row in enumerate(scores):
        choices = best[None, :] - cost
        previous[i] = choices.argmax(axis=1)
        best = choices.max(axis=1)
        best[:-1] += row
        best[-1] += .8 if row.max() < .05 else .24
    state = best.argmax()
    path = np.empty(len(scores), dtype=np.int8)
    for i in reversed(range(len(path))):
        path[i] = state
        state = previous[i, state]
    return path


def _events(scores, energy, duration):
    path = _path(scores)
    edges = np.r_[0, np.flatnonzero(np.diff(path)) + 1, len(path)]
    # Separate re-picks when a sustained note rises sharply out of a dip.
    envelope = np.convolve(np.pad(energy, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    rises = np.log((envelope[5:] + 1e-8) / (envelope[:-5] + 1e-8))
    attacks = find_peaks(rises, height=np.log(2.5), distance=MIN_FRAMES)[0] + 3
    # Demand a 5 dB increase over the previous peak to reject periodic dips
    # caused by tremolo or beating between strings.
    attacks = np.array([t for t in attacks
                        if envelope[t:t+7].max() > 10**(5/20) * envelope[max(0, t-14):t-1].max()],
                       dtype=int)
    events = []
    for left, right in zip(edges, edges[1:]):
        note = path[left]
        if note == len(NOTES) or right - left < MIN_FRAMES:
            continue
        splits = attacks[(attacks >= left + MIN_FRAMES) & (attacks <= right - MIN_FRAMES)]
        points = np.r_[left, splits, right]
        for start, stop in zip(points, points[1:]):
            confidence = float(scores[start:stop, note].mean())
            if confidence >= .35:
                events.append(dict(start=float(start * HOP / RATE),
                                   end=min(duration, float(stop * HOP / RATE)),
                                   pitch=int(NOTES[note]), confidence=confidence))
    return events


def detect(audio, rate, progress):
    """Time-ordered single-note estimates for mono audio at a known rate."""
    progress(0.)
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim != 1 or rate <= 0:
        raise ValueError("Expected mono samples and a positive sample rate.")
    duration = len(samples) / rate
    if duration < MIN_FRAMES * HOP / RATE or np.max(np.abs(samples)) < 1e-6:
        progress(1.)
        return []
    if rate != RATE:
        with stage("notes.resample"):
            samples = resample_poly(samples, RATE, rate)
    with stage("melody.inference"):
        scores, energy = _scores(samples, progress)
    with stage("melody.events"):
        events = _events(scores, energy, duration)
    progress(1.)
    return events
