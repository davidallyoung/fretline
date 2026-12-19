"""Track a pulse and estimate the prevailing meter from the full mix."""
import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d
from scipy.signal import correlate

FPS = 100
LEAD_FRAMES = 3  # Leave room for the first onset when smoothing the signal.


def _attacks(path):
    """Positive spectral changes in the bass and upper bands, every 10 ms."""
    size = 2048
    window = np.hanning(size).astype("float32")
    bands = []
    with sf.SoundFile(path) as audio:
        hop = audio.samplerate // FPS
        bass = round(150 * size / audio.samplerate)
        high = round(9000 * size / audio.samplerate)
        # Keep overlap across batches, including silence before the first attack.
        tail = np.zeros(size // 2 + (LEAD_FRAMES + 1) * hop, dtype="float32")
        for block in audio.blocks(blocksize=hop * 500, dtype="float32", always_2d=True):
            x = np.concatenate((tail, block.mean(axis=1)))
            if len(x) < size:
                break
            frames = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
            spectrum = np.abs(np.fft.rfft(frames * window))[:, :high]
            # Ignore tiny changes in the spectrum of a sustained tone.
            stable = np.abs(np.diff(spectrum, axis=0)).sum(axis=1) < .02 * spectrum[1:].sum(axis=1)
            flux = np.maximum(0, np.diff(np.log1p(spectrum), axis=0))
            flux[stable] = 0
            bands.append(np.column_stack((flux[:, :bass].sum(axis=1), flux[:, bass:].sum(axis=1))))
            tail = x[(len(frames)-1)*hop:]
    return np.vstack(bands)


def _period(pulse):
    """Reward repetition over several beats, with a soft preference for walking tempo."""
    centered = pulse - pulse.mean()
    corr = correlate(centered, centered, mode="full")[len(pulse)-1:]
    if corr[0] <= 0:
        return None
    corr /= corr[0]
    lags = np.arange(30, min(101, len(pulse) // 5))
    if not len(lags):
        return None
    scores = corr[lags] + .5 * corr[2*lags] + .25 * corr[3*lags]
    prior = np.exp(-.5 * (np.log2(lags / 47) / .8)**2)
    best = np.argmax(scores * prior)
    return int(lags[best]) if scores[best] > .23 else None


def _beats(pulse, period):
    """Follow local tempo variation while penalizing large changes in spacing."""
    gaps = np.arange(round(.7 * period), round(1.3 * period) + 1)
    penalty = 20 * np.log(gaps / period)**2
    score = np.zeros(len(pulse))
    previous = np.full(len(pulse), -1)
    for i, strength in enumerate(pulse):
        count = np.searchsorted(gaps, i, side="right")
        score[i] = strength
        if count:
            candidates = score[i - gaps[:count]] - penalty[:count]
            best = candidates.argmax()
            if candidates[best] > 0:
                score[i] += candidates[best]
                previous[i] = i - gaps[best]
    i = score.argmax()
    beats = []
    while i >= 0:
        beats.append(i)
        i = previous[i]
    return np.array(beats[::-1])


def _meter(accents):
    """Compare repeating accents. Even clicks reveal no meter."""
    variance = accents.var(axis=0).sum()
    if variance <= (.06 * accents.mean())**2:
        return None, 0
    best, meter, downbeat = .12, None, 0
    for n in (3, 4, 5, 7):
        if len(accents) < 3*n:
            continue
        profile = np.array([accents[i::n].mean(axis=0) for i in range(n)])
        # Adjust for the extra degrees of freedom in longer bars.
        residual = accents - profile[np.arange(len(accents)) % n]
        unexplained = residual.var(axis=0).sum() / variance
        explained = 1 - unexplained * (len(accents)-1) / (len(accents)-n)
        if explained > best:
            best, meter = explained, n
            # A loud snare backbeat can outweigh the kick in the upper band.
            downbeat = int(profile[:, 0].argmax() if profile[:, 0].std() > .06
                           else profile[:, 1].argmax())
    return meter, downbeat


def _timing(times):
    """Lock a steady recording to its pulse, leaving expressive timing intact."""
    # Measure across half the song. A stray attack or fading outro should not
    # change the tempo, and a one-frame rounding error should not accumulate.
    span = len(times) // 2
    period = np.median(times[span:] - times[:-span]) / span
    bpm = round(60 / period, 1)
    offsets = np.arange(len(times)) * (60 / bpm)
    grid = offsets + np.median(times - offsets)
    if np.percentile(abs(times - grid), 90) <= .018:
        return float(bpm), np.maximum(0, grid)
    return float(round(60 / np.mean(np.diff(times)), 1)), times


def analyze(path):
    bands = _attacks(path)
    if len(bands) < 3 * FPS or bands.max() < .01:
        return None
    bands = gaussian_filter1d(bands, 1.25, axis=0, mode="constant")
    # Don't amplify tiny changes in a sustained tone into a pulse.
    scale = np.maximum(np.percentile(bands, 97, axis=0), .25 * bands.max(axis=0))
    bands /= np.maximum(scale, .01)
    pulse = np.minimum(bands, 3).mean(axis=1)
    period = _period(pulse)
    if period is None:
        return None
    beats = _beats(pulse, period)
    if len(beats) < 6 or (pulse[beats] > .2).sum() < len(beats) * .5:
        return None
    meter, downbeat = _meter(bands[beats])
    bpm, times = _timing(np.maximum(0, beats - LEAD_FRAMES) / FPS)
    return dict(bpm=bpm, signature=f"{meter}/4" if meter else None,
                downbeat=downbeat, beats=times.tolist())
