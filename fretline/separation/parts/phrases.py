"""Split a stereo pair again only when two sustained sounds share the same lanes."""
import numpy as np
from scipy.cluster.vq import kmeans2
from scipy.ndimage import gaussian_filter1d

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


def partitions(parts):
    """Choose cuts once, before guidance changes the gain of either side."""
    masks = {}
    for tone in ("high", "low"):
        left, right = f"left-{tone}", f"right-{tone}"
        if left not in parts or right not in parts:
            continue
        mask = transition(parts[left], parts[right])
        if mask is None:
            continue
        for name in (left, right):
            x = parts[name]
            if min(np.sum((x * m)**2) for m in (mask, 1-mask)) > .05 * np.sum(x**2):
                masks[name] = mask
    return masks


def split(parts, masks):
    """Keep unsplit outputs first so equal-scoring benchmark assignments are stable."""
    for name, x in parts.items():
        if name not in masks:
            yield name, x
    for name, mask in masks.items():
        yield name + "-1", parts[name] * (1-mask)
        yield name + "-2", parts[name] * mask
