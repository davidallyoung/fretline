"""Follow a centered, repeating guitar note into a louder arrangement."""
import numpy as np
from scipy.fft import rfft
from scipy.ndimage import find_objects, gaussian_filter1d, label, maximum_filter1d, uniform_filter1d
from scipy.signal import istft, stft
from scipy.special import expit

from fretline.audio import SR


def persistent(phrase):
    """Choose a fundamental supported by its octave throughout the phrase."""
    params = dict(fs=SR, nperseg=8192, noverlap=7168)
    hz, _, spectrum = stft(phrase, **params)
    level = abs(spectrum)
    bins = np.flatnonzero((hz >= 70) & (hz <= 1200))
    octave = maximum_filter1d(level, 3, axis=0)[2 * bins]
    pair = np.sqrt(level[bins] * octave)
    presence = np.sum(pair > .1 * pair.max(), axis=1)
    peak = np.argmax(presence)
    if presence[peak] < .3 * len(phrase) / 1024:
        return None
    fundamental = hz[bins[peak]]
    harmonic = np.rint(hz / fundamental)
    detune = abs(hz - harmonic * fundamental)
    width = np.maximum(2 * hz[1], .02 * hz)
    weight = (harmonic >= 1) / (1 + (detune / width) ** 4)
    # Keep the high-frequency attack, which need not fall on a harmonic.
    weight = np.maximum(weight, hz ** 6 / (hz ** 6 + (2.4 * fundamental) ** 6))
    audio = istft(spectrum * weight[:, None], **params)[1]
    return audio[:len(phrase)]


def lead_in(stereo, high, step):
    """Find a short coherent phrase before a switch to the louder timbre."""
    frames = np.pad(stereo, ((0, -len(stereo) % step), (0, 0))).reshape(-1, step, 2)
    full = uniform_filter1d(np.mean(frames ** 2, axis=(1, 2)), 7)
    side = uniform_filter1d(np.mean((frames[:, :, 0] - frames[:, :, 1]) ** 2, axis=1), 7)
    coherent = side / (2 * full + 1e-12) < .1
    groups, _ = label(coherent & (full > np.percentile(full, 95) * .002))
    transition = np.zeros(len(frames), dtype="float32")
    for (region,) in find_objects(groups):
        start, stop = region.start, region.stop
        # Require at least 1.2 seconds and look ahead 1.5 seconds.
        if start and stop - start >= 12 and high[::step][stop-1:stop+14].max() > .8:
            transition[region] = 1
    clock = np.arange(len(frames)) * step + step // 2
    return np.interp(np.arange(len(stereo)), clock, gaussian_filter1d(transition, 1)).astype("float32")


def follow(stereo, high, phrase):
    # Estimate a broad spectral envelope from the exposed portion.
    size, block, margin = 4096, 1024 * 512, 65536
    frames = phrase[:len(phrase) // size * size].reshape(-1, size)
    power = np.sum(abs(rfft(frames * np.hanning(size).astype("float32"))) ** 2, axis=0)
    smooth = gaussian_filter1d(power, 4)
    envelope = (smooth / (smooth.max() + 1e-12)) ** .08
    sustained = np.zeros_like(phrase)
    options = dict(nperseg=size, noverlap=3072)
    for start in range(0, len(phrase), block):
        left = max(0, start - margin)
        right = min(len(phrase), start + block + margin)
        if high[left:right].max() < .1:
            continue
        x = stft(stereo[left:right].T, **options)[2]
        mid = x.mean(axis=0)
        side = .5 * (x[0] - x[1])
        signal = gaussian_filter1d(abs(mid) ** 2, 4, axis=1)
        noise = gaussian_filter1d(abs(side) ** 2, 4, axis=1)
        estimate = mid * (signal / (signal + 5 * noise + 1e-12)) * envelope[:, None]
        audio = istft(estimate, **options)[1]
        count = min(len(phrase) - start, block)
        offset = start - left
        sustained[start:start + count] = audio[offset:offset + count]
    return sustained


def separate(stereo, mid, high, solo, step):
    """Keep changing chord tones out of the sustained voice."""
    transition = lead_in(stereo, high, step)
    if transition.max() <= .5:
        return None
    isolated = np.zeros_like(mid)
    # Analyze disjoint phrases separately and keep the transforms bounded.
    for (region,) in find_objects(label(transition > 0)[0]):
        if region.stop - region.start > 30 * SR:
            transition[region] = 0
            continue
        part = persistent(mid[region] * transition[region])
        if part is None:
            transition[region] = 0
        else:
            isolated[region] = part
    if not np.any(isolated):
        return None
    narrow = np.maximum(solo, transition)
    sustained = follow(stereo, high, isolated)
    rms = np.sqrt(np.sum(isolated ** 2) / np.sum(transition ** 2))
    expected = uniform_filter1d(sustained ** 2, SR)
    gain = np.minimum(1, .7 * rms / np.sqrt(np.maximum(expected, 1e-10)))
    # Suppress tails as the sound collapses back to one stereo position.
    side = uniform_filter1d((stereo[:, 0] - stereo[:, 1]) ** 2, step)
    total = uniform_filter1d(np.sum(stereo ** 2, axis=1), step)
    centered = expit((.1 - side / (total + 1e-12)) * 70)
    backing = isolated + sustained * gain * high * (1 - narrow) * (1 - transition) * (1 - centered)
    return narrow, backing, mid * narrow - isolated
