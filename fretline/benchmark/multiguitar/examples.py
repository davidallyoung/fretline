"""Find prominent note examples and match their harmonic profiles across a duet."""
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, uniform_filter1d
from scipy.special import expit


def condition(spectrum, frequencies, mask, sr, *, swap=False):
    """Retrieve matching partial stacks elsewhere, excluding each query's own neighborhood."""
    stop = np.searchsorted(frequencies, 1200)
    bins = np.arange(stop)
    mag = abs(spectrum[:stop * 8 + 2])
    peaks = maximum_filter1d(mag, 3, axis=0)
    frames = np.arange(mag.shape[1])[None, :]
    # Approximate a sub-bin fundamental and measure eight partials around it.
    delta = (mag[bins + 1] - mag[np.maximum(bins - 1, 0)]) / (2 * mag[bins] + 1e-10)
    f0 = bins[:, None] + np.clip(delta, -.5, .5)
    harmonic = np.stack([peaks[np.clip(np.rint(f0 * m).astype(int), 0, len(peaks)-1), frames]
                         for m in range(1, 9)])
    held = max(1, round(.08 * sr / 1024))

    def average(x):
        return uniform_filter1d(x, 2 * held + 1, axis=-1)

    profile = np.sqrt(np.maximum(0, average(harmonic**2)))
    base = profile[0] + 1e-9
    total = np.sqrt(np.maximum(0, average((mag**2).sum(axis=0)))) + 1e-9
    pure = np.sqrt((np.minimum(profile, base)**2).sum(0)) / total
    stable = average(mag[:stop] / (peaks[:stop] + 1e-10))
    quality = pure * stable**3 * (base / (base + .02 * np.max(base)))
    loud = base / np.quantile(base.max(axis=0), .85)
    reliability = (average(mask[:stop]) - .65) + .2 * np.log(loud + .1)
    quality[frequencies[:stop] < 70] = 0
    quality[:, :held] = quality[:, -held:] = 0
    anchors, selected = [], [[], []]
    for index, sign in enumerate((1, -1)):
        score = quality * expit(sign * reliability * 9)
        for _ in range(6):
            b, t = np.unravel_index(np.argmax(score), score.shape)
            strength = float(score[b, t])
            if strength < .03:
                break
            selected[index].append((b, t))
            anchors.append(dict(start=float((t-held)*1024/sr), end=float((t+held)*1024/sr),
                                score=strength, source="foreground" if sign == 1 else "background",
                                pitch_hz=float(f0[b, t] * frequencies[1])))
            score[:, max(0, t-3*held):t+3*held] = 0
            score[max(0, b-1):b+2] *= .3
    if not all(selected):
        return mask, []

    # Compare normalized overtone profiles, independent of a query's absolute gain.
    register = (np.log(np.maximum(5, f0) / 20) * 1.2)[None]
    timbre = np.log(np.clip(profile[1:] / base, .02, 2)) * .5
    features = np.concatenate([timbre, register]).astype("float32")
    weights = []
    exclude = round(.30 * sr / 1024)
    for group in selected:
        weights_for_group = np.zeros_like(base)
        for b, t in group:
            d2 = ((features - features[:, b, t, None, None])**2).sum(axis=0)
            similarity = np.exp(-.5 * d2 / .25**2)
            similarity[:, max(0, t-exclude):t+exclude+1] = 0
            weights_for_group += similarity / len(group)
        weights.append(weights_for_group)
    if swap:
        weights.reverse()
    vote = (weights[0] - weights[1]) / (weights[0] + weights[1] + .02)
    vote = gaussian_filter1d(vote, .08 * sr / 1024, axis=-1)

    # Smoothly propagate a match to audible harmonics and adjust the original mask.
    out = np.zeros_like(mask)
    strength = np.full_like(mask, 1e-9)
    for m in range(1, 7):
        root = np.rint(np.arange(len(mask)) / m).astype(int)
        keep = root < stop
        power = base[root[keep]]**2 / m**2
        out[keep] += vote[root[keep]] * power
        strength[keep] += power
    p = np.clip(mask, .01, .99)
    return expit(np.log(p / (1-p)) + 3.5 * out / strength), anchors
