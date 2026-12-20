"""Estimate foreground and background guitar from mono via harmonic salience."""
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.signal import istft, stft
import soundfile as sf

from fretline.audio import SR
from . import examples


def split(mono, sr, *, queries=None, swap=False):
    """Return two mono estimates that sum to the input, on the input clock."""
    mono = np.asarray(mono, dtype=np.float32)
    if mono.ndim != 1 or sr < 8000 or not np.isfinite(mono).all():
        raise ValueError("Expected finite mono samples and at least 8 kHz")
    if len(mono) < 4096 or not np.any(mono):
        return mono.copy(), np.zeros_like(mono)
    options = dict(nperseg=4096, noverlap=3072, fs=sr)
    frequencies, _, spectrum = stft(mono, **options)
    count = np.searchsorted(frequencies, 2400)
    magnitude = gaussian_filter1d(np.abs(spectrum[:count]), 1, axis=1)
    peaks = maximum_filter1d(magnitude, 3, axis=0)
    held = maximum_filter1d(peaks, int(.06 * sr / 1024) + 1, axis=1)
    # Each overtone supports its fundamental up to the loudness of the fundamental.
    energy = held**2
    for harmonic in range(2, 7):
        n = count // harmonic
        energy[:n] += np.minimum(held[:n*harmonic:harmonic], held[:n])**2
    scale = np.maximum(frequencies[:count, None], 100) / 220
    salience = np.sqrt(energy) * scale**.3
    # Correct for the instrument's spectral envelope and broad dynamics.
    level = np.quantile(salience.max(axis=0), .8)
    bands = gaussian_filter1d(np.quantile(salience, .9, axis=1), 4)[:, None]
    level = level * (.25 + bands / (np.quantile(bands, .97) + 1e-9))
    local = gaussian_filter1d(salience.max(axis=0), 10)
    level = level * np.sqrt(.25 + local / (np.median(level) + 1e-9))
    odds = (salience / (.35 * level + 1e-9))**1.6
    confidence = odds / (1 + odds)
    # A weak partial can follow a simultaneous stronger fundamental.
    mask = confidence.copy()
    for harmonic in range(2, 7):
        roots = np.rint(np.arange(count) / harmonic).astype(int)
        support = np.minimum(1, peaks[roots] / (peaks + .1 * level + 1e-9))
        mask = np.maximum(mask, confidence + .5 * (confidence[roots] - confidence) * support)
    mask = gaussian_filter1d(mask, .04 * sr / 1024, axis=1)
    if queries is not None:
        mask, anchors = examples.condition(spectrum, frequencies, mask, sr, swap=swap)
        for anchor in anchors:
            anchor["end"] = min(anchor["end"], len(mono) / sr)
        queries.extend(anchors)
    spectrum[:count] *= .048 + .92 * mask
    spectrum[count:] *= .7
    foreground = istft(spectrum, **options)[1][:len(mono)]
    return foreground, mono - foreground


def outputs(mix, folder, *, guides=None):
    """Benchmark a two-guitar mixture directly, without full-band separation."""
    audio, sr = sf.read(mix, dtype="float32", always_2d=True)
    if sr != SR or not np.array_equal(audio[:, 0], audio[:, -1]):
        raise ValueError("Expected an identical signal in both channels at 44.1 kHz")
    mono = audio[:, 0]
    if len(mono) < 4096:
        raise ValueError("Expected at least 4096 samples for a duet")
    # A fixed crossover controls for separating high and low notes by register alone.
    options = dict(nperseg=4096, noverlap=3072, fs=sr)
    frequencies, _, spectrum = stft(mono, **options)
    low = istft(spectrum / (1 + (frequencies[:, None] / 220)**8), **options)[1][:len(mono)]
    routes = {"mixture": [mix], "crossover": [], "harmonic": []}
    for method, sounds in (("crossover", (low, mono - low)), ("harmonic", split(mono, sr))):
        for i, samples in enumerate(sounds, 1):
            path = folder / f"{method}-{i}.wav"
            sf.write(path, samples, sr, subtype="FLOAT")
            routes[method].append(path)
    if guides is not None:
        queries = []
        actual = split(mono, sr, queries=queries)
        swapped = split(mono, sr, queries=[], swap=True)
        routes["guided"] = []
        for i, role in enumerate(("foreground", "background")):
            path = folder / f"{role}.wav"
            control = folder / f"swapped-{role}.wav"
            sf.write(path, actual[i], sr, subtype="FLOAT")
            sf.write(control, swapped[i], sr, subtype="FLOAT")
            routes["guided"].append(path)
            guides[path] = dict(source=mix, prior=routes["harmonic"][i], control=control,
                                examples=[q for q in queries if q["source"] == role])
    return routes
