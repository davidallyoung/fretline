"""Split a stereo pair again only when two sustained sounds share the same lanes."""
import numpy as np
from scipy.cluster.vq import kmeans2
from scipy.ndimage import gaussian_filter1d
import soundfile as sf

from fretline.audio import SR
from . import templates


def sustained(on):
    edges = np.flatnonzero(np.diff(np.r_[False, on, False])).reshape(-1, 2)
    return any(end - start >= 100 for start, end in edges)


def transition(left, right):
    """Find two ten-second runs with distinct spectral envelopes, independent of gain."""
    power = np.mean(templates.frames(left)**2 + templates.frames(right)**2, axis=1)
    power = gaussian_filter1d(power, 4)
    active = power > max(1e-12, np.percentile(power, 95) * 10**(-16/10))
    if active.sum() < 200:
        return None
    energy = templates.spectrum(left)**2 + templates.spectrum(right)**2
    bands = np.split(energy, [10, 20, 40, 80, 160, 320, 640], axis=1)
    envelope = gaussian_filter1d(np.stack([b.sum(1) for b in bands], axis=1), 12, axis=0)
    profile = 10 * np.log10(.001 + envelope / (envelope.sum(axis=1, keepdims=True) + 1e-12))
    points = profile[active]
    typical = np.median(points, axis=0)
    rank = np.argsort(np.linalg.norm(points - typical, axis=1))
    alternative = points[rank[int(.95 * len(points))]]
    if np.linalg.norm(alternative - typical) < 8:
        return None
    means, _ = kmeans2(points, np.stack([typical, alternative]), minit="matrix", iter=30)
    if np.linalg.norm(means[0] - means[1]) < 8:
        return None
    labels = np.linalg.norm(profile[:, None] - means[None], axis=2).argmin(1)
    if not all(sustained(active & (labels == i)) for i in (0, 1)):
        return None
    return templates.interpolate(gaussian_filter1d(labels.astype("float32"), 2), len(left))


def split(paths, folder, guides):
    """Apply the same partition to the original and guided signals for comparison."""
    output = {path.stem: path for path in paths}
    baseline = {p.stem: guides[p]["prior"] for p in paths}
    for tone in ("high", "low"):
        pair = [f"{side}-{tone}" for side in ("left", "right")]
        if not all(name in output for name in pair):
            continue
        # Compute the partition before any gain changes caused by matching.
        prior = [sf.read(baseline[name], dtype="float32")[0] for name in pair]
        mask = transition(*prior)
        if mask is None:
            continue
        for name, original in zip(pair, prior):
            parts = (original * (1-mask), original * mask)
            if min(np.sum(p**2) for p in parts) <= .05 * np.sum(original**2):
                continue
            sound = sf.read(output[name], dtype="float32")[0]
            for files, directory, sounds in (
                    (output, folder, (sound * (1-mask), sound * mask)),
                    (baseline, folder / "prior", parts)):
                directory.mkdir(exist_ok=True)
                del files[name]
                for i, part in enumerate(sounds, 1):
                    key = f"{name}-{i}"
                    files[key] = directory / f"{key}.wav"
                    sf.write(files[key], part, SR, subtype="FLOAT")
    return {"partition": list(baseline.values()), "phrases": list(output.values())}
