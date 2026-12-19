"""Refine Basic Pitch activations for guitar with local harmonic and strum context."""

from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import find_peaks
import torch
from torch import nn
from torch.nn import functional as F

from .chords import FRAME_SECONDS, HOP, MIN_FRAMES, RATE

WEIGHTS = Path(__file__).with_name("guitar.npz")
PITCHES = np.arange(28, 94)
WINDOW = 2048
PHASE_WINDOW = 1536
FFT = 4096
BLOCK = 512
# Local polyphony uses 60 frames on either side. The widest network adds 28.
MARGIN = 96


def _windows(samples, size):
    padded = np.pad(samples, (size // 2, size // 2 - 1))
    return np.lib.stride_tricks.sliding_window_view(padded, size)[::HOP]


def spectrum(samples):
    """Sample the log spectrum at three bins per semitone on Basic Pitch's clock."""
    centers = 440 * 2 ** ((np.arange(16, 134, 1/3) - 69) / 12)
    bins = (centers * FFT / RATE).clip(0, FFT // 2 - 1)
    left = bins.astype(int)
    fraction = (bins - left).astype("f")
    window = np.hanning(WINDOW).astype("f")
    frames = _windows(samples, WINDOW)
    result = np.empty((len(frames), len(bins)), dtype="f")
    for start in range(0, len(frames), BLOCK):
        power = abs(rfft(frames[start:start + BLOCK] * window, FFT))
        level = power[:, left] * (1 - fraction) + power[:, left + 1] * fraction
        result[start:start + BLOCK] = np.log1p(10 * level)
    return result


def _rise(values, delay):
    past = np.maximum(0, np.arange(len(values)) - delay)
    return values - values[past]


def features(spectral, frames, attacks):
    """One vector per time and pitch. Share weights across the fretboard."""
    partials = np.array([.5, 1, 2, 3, 4, 5, 6, 7, 8])
    centers = np.rint(3 * (PITCHES[:, None] - 16 + 12 * np.log2(partials))).astype(int)
    bins = (centers[:, :, None] + np.arange(-1, 2)).reshape(len(PITCHES), -1)
    bands = spectral[:, bins] / 4
    keys = PITCHES - 21
    activity = frames[:, keys]
    onset = attacks[:, keys]
    energy = spectral.mean(axis=1, keepdims=True)
    polyphony = np.maximum(frames - .28, 0).sum(axis=1, keepdims=True)

    def stack(*values):
        return np.stack(np.broadcast_arrays(*values), axis=-1)

    context = stack(
        energy / 3, _rise(energy, 2), polyphony, uniform_filter1d(polyphony, 120, axis=0),
        uniform_filter1d(activity, 60, axis=0),
        frames[:, (keys - 12).clip(0)], frames[:, keys + 12], _rise(activity, 3),
    )
    evidence = stack(
        2 * activity, 2 * onset, activity.max(axis=1, keepdims=True),
        onset.max(axis=1, keepdims=True), 5 * activity.mean(axis=1, keepdims=True),
    )
    # Use the center bin of each harmonic to distinguish re-picks from sustain.
    return np.concatenate((context, bands, _rise(bands[:, :, 4::3], 3), evidence), axis=-1)


def string_features(values, windows):
    """Measure phase drift and energy at the first five harmonics of each pitch."""
    frequencies = 440 * 2 ** ((PITCHES[:, None] - 69) / 12) * np.arange(1, 6)
    bins = np.rint(frequencies * FFT / RATE).astype(int)
    window = np.hanning(windows.shape[1]).astype("f")
    peaks = np.empty((*values.shape[:2], 5), dtype="complex64")
    for start in range(0, len(windows), BLOCK):
        peaks[start:start + BLOCK] = rfft(windows[start:start + BLOCK] * window, FFT)[:, bins]
    # Subtract the expected phase advance of an exactly tuned, steady tone.
    rotation = np.exp(-2j * np.pi * HOP / RATE * frequencies).astype("complex64")
    drift = np.zeros(peaks.shape, dtype="f")
    drift[1:] = np.angle(peaks[1:] * rotation * peaks[:-1].conj())
    pitch = np.broadcast_to((PITCHES - 56) / 30, values.shape[:2]).astype("f")
    return np.concatenate((values, drift / np.pi, np.minimum(abs(_rise(drift, 1)), 1),
                           np.log1p(10 * abs(peaks)) / 4, pitch[:, :, None]), axis=-1)


class _Block(nn.Module):
    def __init__(self, dilation):
        super().__init__()
        self.layer = nn.Sequential(
            nn.Conv2d(48, 48, 3, padding=dilation, dilation=dilation, bias=False),
            nn.BatchNorm2d(48), nn.SiLU(), nn.Conv2d(48, 48, 1, bias=False), nn.BatchNorm2d(48),
        )

    def forward(self, x):
        return F.silu(x + self.layer(x))


def network(*, strings=False):
    # Wider pitch intervals let the model see thirds, fifths and octaves.
    dilations = [(1, 1), (2, 3), (4, 7), (6, 12), (3, 4), (1, 1)]
    if strings:
        dilations = [(1, 1), (2, 3), (4, 7), (8, 12), (8, 5), (3, 4), (1, 1)]
    return nn.Sequential(
        nn.Conv2d(64 if strings else 48, 48, 3, padding=1, bias=False),
        nn.BatchNorm2d(48), nn.SiLU(), *(_Block(d) for d in dilations),
        nn.Conv2d(48, 8 if strings else 2, 1),
    )


@lru_cache(maxsize=1)
def _model():
    model = nn.ModuleList([network(), network(), network(strings=True)])
    with np.load(WEIGHTS, allow_pickle=False) as weights:
        model.load_state_dict({key: torch.from_numpy(weights[key]) for key in weights})
    return model.to(memory_format=torch.channels_last).eval()


@torch.inference_mode()
def predict(samples, frames, attacks, progress):
    """Return mean onset and sustain, shared onset evidence and a string model onset."""
    net = _model()
    spectral = spectrum(samples)
    # Pad the waveform once for the overlapping blocks.
    windows = _windows(samples, PHASE_WINDOW)
    output = np.empty((4, len(frames), len(PITCHES)), dtype="f")
    for start in range(0, len(frames), BLOCK):
        stop = min(len(frames), start + BLOCK)
        left = max(0, start - MARGIN)
        section = slice(left, stop + MARGIN)
        values = features(spectral[section], frames[section], attacks[section])
        x = torch.from_numpy(values).permute(2, 0, 1).unsqueeze(0)
        first = net[0](x).sigmoid()[0]
        second = net[1](x).sigmoid()[0]
        extra = string_features(values, windows[section])
        check = net[2](torch.from_numpy(extra).permute(2, 0, 1).unsqueeze(0))[0, 0].sigmoid()
        keep = slice(start - left, stop - left)
        output[:2, start:stop] = ((first + second) * .5)[:, keep]
        output[2, start:stop] = torch.minimum(first[0], second[0])[keep]
        output[3, start:stop] = check[keep]
        progress(stop / len(frames))
    return output


def _supported(onsets, transient):
    """Lower the bar for a quiet voice when other strings sound together."""
    # Ignore the candidate itself when estimating how strong the strum is.
    nearby = np.maximum(0, maximum_filter1d(onsets, 7, axis=0) - .45)
    other = np.minimum(2, 1.8 * (nearby.sum(axis=1, keepdims=True) - nearby))
    # Repeated pitches and a transient in the original model provide additional
    # evidence. Bound the boost so a strum alone cannot invent another voice.
    # Look for the same pitch within roughly two seconds on either side.
    repeated = maximum_filter1d(onsets, 321, axis=0)
    boost = other * (.1 + repeated) + transient - .5
    return onsets / (onsets + (1 - onsets) * np.exp(-boost))


def _prune(starts, confidence, transient):
    """Remove weak isolated guesses and likely octave or twelfth confusions."""
    strong = maximum_filter1d(starts, 7, axis=0) >= .5
    voices = strong.sum(axis=1, keepdims=True)
    starts[(voices == 0) & (confidence < .2)] = 0
    related = np.zeros_like(strong)
    for interval in (12, 19):
        related[:, interval:] |= strong[:, :-interval]
        related[:, :-interval] |= strong[:, interval:]
    # In a strum, keep a quiet doubled note with its own clear transient.
    strummed = (voices >= 2) & (transient >= .6)
    starts[related & (starts < .5) & (confidence < .5) & ~strummed] = 0


def _repicks(starts, frames, attacks):
    """Look for a masked voice in a quickly repeated chord."""
    strong = maximum_filter1d(starts, 7, axis=0) >= .5
    chords = strong.sum(axis=1) >= 3
    for t in np.flatnonzero(starts.max(axis=1) >= .5):
        # Require a second attack of at least one of the earlier voices.
        left = max(0, t - round(.21 / FRAME_SECONDS))
        right = t - MIN_FRAMES
        if right <= left:
            continue
        earlier = strong[left:right]
        shared = (earlier & (starts[t] >= .5)).any(axis=1)
        candidates = np.flatnonzero(chords[left:right] & shared)
        if not len(candidates):
            continue
        previous = earlier[candidates[-1]]
        occupied = starts[t-MIN_FRAMES+1:t+MIN_FRAMES].any(axis=0)
        for k in np.flatnonzero(previous & ~occupied):
            key = PITCHES[k] - 21
            peak = attacks[t-3:t+4, key].max()
            if peak >= .4 and frames[t:t+6, key].max() >= .15:
                starts[t, k] = min(.4, peak / 2)


def _harmonics(starts, samples):
    """Reject a weak octave that stays phase locked to the lower string."""
    # An independent octave usually drifts in phase, even for well-tuned strings.
    # Only test simultaneous attacks and require 150 ms of evidence.
    together = maximum_filter1d(starts[:, :-12], 7, axis=0) >= .5
    window = np.hanning(6 * HOP)
    for t, k in zip(*np.nonzero(together & (starts[:, 12:] > 0))):
        offset = t * HOP + round(.01 * RATE)
        wave = samples[offset:offset + round(.15 * RATE)]
        if len(wave) < round(.15 * RATE):
            continue
        frequency = 440 * 2 ** ((PITCHES[k] - 69) / 12)
        carrier = np.exp(-2j * np.pi * frequency * np.arange(len(wave)) / RATE)

        def amplitude(signal):
            frames = np.lib.stride_tricks.sliding_window_view(signal, len(window))
            return frames[::HOP] @ window

        lower = amplitude(wave * carrier)
        upper = amplitude(wave * carrier**2)
        if np.all(abs(upper) < .5 * abs(lower)):
            phase = np.unwrap(np.angle(upper * lower.conj()**2))
            if np.ptp(phase) < .15:
                starts[t, k+12] = 0


def events(prediction, frames, attacks, duration, samples):
    """Keep the individual string times and end each note by its next pick."""
    onsets, sustain, shared, check = prediction
    transient = maximum_filter1d(attacks[:, PITCHES - 21], 5, axis=0)
    supported = np.maximum(_supported(onsets, transient), .5 * check)
    # A pick may peak a frame or two later in the phase-aware model. Use that
    # evidence for filtering without moving the time of the original attack.
    confidence = .5 * (shared + maximum_filter1d(check, 5, axis=0))
    starts = np.zeros_like(onsets)
    for k, evidence in enumerate(supported.T):
        peaks, _ = find_peaks(np.pad(evidence, 1), height=.25, distance=MIN_FRAMES)
        peaks -= 1
        starts[peaks, k] = onsets[peaks, k]
    _prune(starts, confidence, transient)
    detected = starts > 0
    _repicks(starts, frames, attacks)
    _harmonics(starts, samples)
    # Recovered re-picks retain their low confidence.
    confirmed = detected & (starts > 0)
    starts[confirmed] = confidence[confirmed]
    result = []
    for k, pitch in enumerate(PITCHES):
        times = np.flatnonzero(starts[:, k])
        for start, limit in zip(times, [*times[1:], len(frames)]):
            # Allow the string to settle, then end at a sustained drop in activity.
            end = min(start + MIN_FRAMES, limit)
            while end < limit and sustain[end:min(end+3, limit), k].max() >= .35:
                end += 1
            result.append(dict(pitch=int(pitch), confidence=float(starts[start, k]),
                               start=int(start) * FRAME_SECONDS,
                               end=min(duration, int(end) * FRAME_SECONDS)))
    return sorted(result, key=lambda note: note["start"])
