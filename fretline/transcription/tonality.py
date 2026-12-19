"""Estimate a single concert key independently of any stem or tab."""
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

# Tonic, third and fifth carry the most weight. Allow a raised seventh in minor.
PROFILES = np.array([[6, 0, 2, 0, 4, 3, 0, 5, 0, 2, 0, 1.5],
                     [6, 0, 2, 4, 0, 3, 0, 5, 2, 0, 2, 1]])
KEYS = np.array([np.roll(p, i) for p in PROFILES for i in range(12)])
KEYS -= KEYS.mean(axis=1, keepdims=True)
KEYS /= np.linalg.norm(KEYS, axis=1, keepdims=True)


def chroma(samples, rate):
    """Accumulate normalized spectral peaks. Equal time weight for loud and soft passages."""
    sr, size, hop = 11025, 4096, 1102
    x = resample_poly(samples, sr, rate)
    if len(x) < size:
        return np.zeros((0, 12))
    windows = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
    window = np.hanning(size).astype(np.float32)
    floor = max(.00001, np.max(abs(x)) * .003)
    rows = []
    for i in range(0, len(windows), 128):
        batch = windows[i:i+128]
        batch = batch[np.mean(batch ** 2, axis=1) > floor ** 2]
        if not len(batch):
            continue
        # Interpolate isolated peaks, including bass notes between FFT bins.
        spectrum = np.abs(np.fft.rfft(batch * window))[:, :800]
        mid = spectrum[:, 1:-1]
        frame, k = np.where((mid > spectrum[:, :-2]) & (mid >= spectrum[:, 2:])
                            & (mid > mid.max(axis=1, keepdims=True) * .06))
        k += 1
        left, center, right = [np.log(spectrum[frame, k+d] + 1e-10) for d in (-1, 0, 1)]
        bin_pos = k + .5 * (left-right) / np.minimum(left-2*center+right, -1e-6)
        hz = bin_pos * sr / size
        midi = 69 + 12 * np.log2(hz / 440)
        nearest = np.rint(midi)
        weight = np.sqrt(spectrum[frame, k]) * np.exp(-6 * (midi-nearest)**2)
        weight[hz < 42] = 0
        hist = np.zeros((len(batch), 12))
        np.add.at(hist, (frame, nearest.astype(int) % 12), weight)
        rows.append(hist / np.maximum(hist.sum(axis=1, keepdims=True), 1e-8))
    return np.vstack(rows) if rows else np.zeros((0, 12))


def estimate(hist):
    # IDs 0..11 are major keys from C, 12..23 are minor keys from C.
    if len(hist) < 8:
        return None
    profile = hist.mean(axis=0)
    if (profile > .06).sum() < 3 or profile.std() < .014:
        return None
    profile -= profile.mean()
    scores = KEYS @ (profile / np.linalg.norm(profile))
    best, second = scores.argsort()[:-3:-1]
    if scores[best] < .55:
        return None
    return dict(key=int(best), alternate=int(second),
                tentative=bool(scores[best] - scores[second] < .08 or scores[best] < .75))


def analyze(path):
    with sf.SoundFile(path) as audio:
        hist = [chroma(chunk.mean(axis=1), audio.samplerate)
                for chunk in audio.blocks(blocksize=audio.samplerate * 30,
                                          dtype="float32", always_2d=True)]
    return estimate(np.vstack(hist)) if hist else None
