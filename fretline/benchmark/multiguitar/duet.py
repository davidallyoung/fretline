"""Offline two-guitar experiment. See docs/benchmarks/duet.md."""

import json

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from scipy.signal import istft, stft

from fretline.audio import SR
from fretline.separation import spatial


def _positions(angle, amplitude):
    """Fit two weighted medians to half-degree bins, ignoring weak or close pairs."""
    weights, edges = np.histogram(angle, bins=180, range=(0, np.pi / 2), weights=amplitude)
    bins = (edges[:-1] + edges[1:]) / 2
    if not weights.sum():
        return None
    cut = np.average(bins, weights=weights)
    for _ in range(12):
        positions = []
        for side in (bins < cut, bins >= cut):
            cumulative = np.cumsum(weights * side)
            if cumulative[-1] < .15 * weights.sum():
                return None
            positions.append(bins[np.searchsorted(cumulative, cumulative[-1] / 2)])
        midpoint = sum(positions) / 2
        if cut == midpoint:
            break
        cut = midpoint
    if positions[1] - positions[0] < np.deg2rad(12):
        return None
    return positions


def split(stereo):
    """Estimate two mono parts in pan order, or abstain for weak stereo contrast."""
    if stereo.ndim != 2 or stereo.shape[1] != 2 or len(stereo) < spatial.WINDOW:
        return None
    if not np.isfinite(stereo).all():
        raise ValueError("Invalid samples in guitar stem")
    options = dict(nperseg=spatial.WINDOW, noverlap=spatial.WINDOW - spatial.HOP)
    left, right = stft(stereo.T, **options)[2]

    def power(z):
        return np.maximum(0, uniform_filter1d(abs(z)**2, 3, axis=-1))

    a, b = power(left), power(right)
    angle = np.arctan2(np.sqrt(b), np.sqrt(a))
    positions = _positions(angle, np.sqrt(a + b))
    if positions is None:
        return None
    low, high = positions
    p = np.clip((angle - low) / (high - low), 0, 1)
    mask = p**2 / ((1 - p)**2 + p**2)
    # A pan change can create two peaks for a single take. Require overlap in time.
    first = ((a + b) * (1 - mask)**2).sum(axis=0)
    second = ((a + b) * mask**2).sum(axis=0)
    if np.minimum(first, second).sum() < .05 * (a + b).sum():
        return None
    mid = (left + right) / 2
    return [istft(mid * weight, **options)[1][:len(stereo)] for weight in (1 - mask, mask)]


def render(stereo, folder):
    parts = split(stereo)
    if parts is None:
        return []
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / name for name in ("a.wav", "b.wav")]
    for path, audio in zip(paths, parts):
        sf.write(path, audio, SR, subtype="FLOAT")
    return paths


LAYOUTS = {
    "wide": ([1, .25], [.25, 1]),
    "left": ([1, .15], [1, .55]),
    "center": ([1, 1], [1, 1]),
    "offset": ([1, .25], [.75, 1]),
}


def duets(real):
    manifest = json.loads((real / "extended.json").read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in manifest["cases"]}
    for i in range(2, 10, 2):
        pair = [cases[f"egset12-{j:02d}"] for j in (i, i + 1)]
        if any(case["split"] != "dev" for case in pair):
            raise ValueError("Expected development excerpts")
        x, y = [sf.read(real / case["audio"])[0] for case in pair]
        drums = sf.read(real / f"egset12-{i:02d}-drums.wav")[0]
        for layout, (p, q) in LAYOUTS.items():
            mix = .65 * x * p + .55 * y * q + .35 * drums
            if np.max(abs(mix)) >= 1:
                raise ValueError("Mix exceeds PCM headroom")
            yield f"{i}-{layout}", mix, pair


def _tab(path):
    from fretline.tablature.fingering import assign
    from fretline.transcription.detection import detect

    notes = detect(path, "both", lambda _: None, "chords", part="electric-guitar")
    tab = assign(notes, [40, 45, 50, 55, 59, 64], timed=True, lead=True)
    return notes, tab


def _mono(path):
    samples, rate = sf.read(path, always_2d=True)
    if rate != SR:
        raise ValueError("Expected 44.1 kHz audio")
    return samples.mean(axis=1)


def score(real, folder, pair):
    from ..scoring.auxiliary import _quality
    from ..scoring.notes import score as score_tab

    electric = folder / "electric-guitar.wav"
    parts = render(sf.read(electric)[0], folder)
    current = [electric] + [folder / f"{name}.wav" for name in spatial.PARTS
                            if (folder / f"{name}.wav").exists()]
    direct = [real / case["audio"] for case in pair]
    paths = current + parts + direct
    tabs = {path: _tab(path) for path in paths}
    waves = {path: _mono(path) for path in paths}
    for index, case in enumerate(pair):
        reference = waves[direct[index]]
        reference = reference - reference.mean()
        sdr = {path: _quality(reference, waves[path].copy(), None)[0] for path in current + parts}
        choices = dict(direct=direct[index], combined=electric, best=max(current, key=sdr.get))
        if parts:
            choices["adaptive"] = parts[index]
        for method, path in choices.items():
            notes, tab = tabs[path]
            metrics = score_tab(case, notes, notes, tab)["metrics"]
            yield dict(mix=folder.name, target=case["id"], method=method, file=path.name,
                       matched=metrics["notes_50ms_matched"], missed=metrics["notes_50ms_missing"],
                       extra=metrics["notes_50ms_extra"], sdr=sdr.get(path))


def benchmark(real, output, weights):
    from fretline.separation import mega, pipeline

    if weights:
        mega.WEIGHTS = weights
    if not mega.WEIGHTS.is_file():
        raise ValueError("Supply an existing Mega checkpoint via --weights")
    for name, mix, pair in duets(real):
        folder = output / name
        folder.mkdir()
        path = folder / "mix.wav"
        sf.write(path, mix, SR, subtype="FLOAT")
        pipeline.separate(path, folder, lambda *_: None)
        yield from score(real, folder, pair)


def report(rows):
    print("layout method targets matched missed extra F1 median_SI-SDR_dB")
    for layout in LAYOUTS:
        for method in ("direct", "combined", "best", "adaptive"):
            group = [r for r in rows if r["mix"].endswith("-" + layout) and r["method"] == method]
            if not group:
                print(layout, method, 0, "-", "-", "-", "-", "-")
                continue
            hits, misses, extra = [sum(r[k] for r in group) for k in ("matched", "missed", "extra")]
            f1 = 2 * hits / (2 * hits + misses + extra)
            db = np.median([r["sdr"] for r in group]) if method != "direct" else None
            print(layout, method, len(group), hits, misses, extra, round(f1, 3),
                  round(float(db), 2) if db is not None else "-")
