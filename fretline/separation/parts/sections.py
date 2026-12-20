"""Experimental section routing for cached stereo electric stems."""
import numpy as np
from scipy.cluster.vq import kmeans2
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.special import expit
import soundfile as sf

from fretline.audio import SR
from . import continuity

STEP = SR // 10


def masks(stereo):
    """Find two recurring timbres and intervals dominated by a common signal."""
    n = len(stereo)
    if n < 10 * SR or stereo.shape != (n, 2):
        return None
    if not np.isfinite(stereo).all():
        raise ValueError("Invalid stereo samples")
    # Reject silent or effectively mono stems, including copies with unequal gain.
    gram = stereo.T @ stereo
    left, right = gram.diagonal()
    if min(left, right) <= n * 1e-10 or abs(gram[0, 1]) >= .999 * np.sqrt(left * right):
        return None

    # A 100 ms frame gives 10 Hz bins. Smooth octave-band energies before
    # grouping sections so individual notes are less likely to change tracks.
    frames = np.pad(stereo, ((0, -n % STEP), (0, 0))).reshape(-1, STEP, 2)
    window = np.hanning(STEP).astype("float32")[None, :, None]
    power = np.sum(abs(rfft(frames * window, axis=1)) ** 2, axis=2)
    bands = np.split(power, [10, 20, 40, 80, 160, 320, 640], axis=1)
    energy = gaussian_filter1d(np.array([b.sum(axis=1) for b in bands]).T, 4, axis=0)
    total = energy.sum(axis=1, keepdims=True)
    level = 10 * np.log10(total[:, 0] + 1e-12)
    profile = 10 * np.log10(energy / np.maximum(total, 1e-12) + .003)
    features = np.column_stack([profile, .6 * level])
    active = features[level > np.percentile(level, 95) - 23]
    if len(active) < 40:
        return None
    order = np.argsort(active[:, -1])
    seeds = active[order[[len(active) // 5, -len(active) // 5]]]
    if np.linalg.norm(seeds[1] - seeds[0]) < 1:
        return None
    means, labels = kmeans2(active, seeds, minit="matrix", iter=20)
    means = means[np.argsort(means[:, -1])]
    # Require two seconds per group and a spectral change independent of gain.
    if np.bincount(labels, minlength=2).min() < 20 or np.linalg.norm(means[1, :-1] - means[0, :-1]) < 6:
        return None
    distance = np.linalg.norm(features[:, None] - means[None], axis=2)
    high = expit((distance[:, 0] - distance[:, 1]) * 1.3)

    # When both channels carry the same sound for a sustained stretch,
    # route it once instead of transcribing two copies on the sides.
    full = uniform_filter1d(np.mean(frames ** 2, axis=(1, 2)), 17)
    side = uniform_filter1d(np.mean((frames[:, :, 0] - frames[:, :, 1]) ** 2, axis=1), 17)
    narrow = expit((.22 - side / (2 * full + 1e-12)) * 35)
    samples = np.arange(n)
    clock = np.arange(len(frames)) * STEP + STEP // 2
    return tuple(np.interp(samples, clock, weight).astype("float32") for weight in (high, narrow))


def estimates(stereo, positions, weights, *, follow=False):
    """Use only the stereo electric stem and its spatial estimates."""
    if weights is None:
        return
    high, narrow = weights
    common = stereo.mean(axis=1)
    center = positions.get("center")
    if center is None:
        center = np.zeros_like(common)
    minimum = .002 * np.sum(stereo ** 2)
    exposed = common * narrow
    if follow:
        parts = continuity.separate(stereo, common, high, narrow, STEP)
        if parts is not None:
            narrow, backing, exposed = parts
            yield "center-backing", backing
    low = 1 - high
    # The studio's sharper masks reduce false octave notes in louder sections.
    # In quieter sections use gentle cancellation to preserve weak attacks.
    for i, name in enumerate(("left", "right")):
        if name in positions:
            audio = positions[name] * (1 - narrow) * high
            if np.sum(audio ** 2) > minimum:
                yield f"{name}-high", audio
        side = stereo[:, i] - .08 * stereo[:, 1 - i] - .2 * center
        audio = side * (1 - narrow) * low
        if np.sum(audio ** 2) > minimum:
            yield f"{name}-low", audio
    if np.sum(exposed ** 2) > minimum:
        yield "center-solo", exposed
    for key, weight in (("high", high), ("low", low)):
        audio = center * (1 - narrow) * weight
        if np.sum(audio ** 2) > max(minimum, .12 * np.sum((common * weight) ** 2)):
            yield f"center-{key}", audio


def load(folder):
    path = folder / "electric-guitar.wav"
    if sf.info(path).duration > 600:
        raise ValueError("Expected a stem up to ten minutes long")
    stereo, rate = sf.read(path, dtype="float32")
    if rate != SR or stereo.ndim != 2 or stereo.shape[1] != 2:
        raise ValueError("Expected a stereo 44.1 kHz electric guitar stem")
    positions = {}
    for name in ("left", "center", "right"):
        path = folder / f"{name}.wav"
        if path.is_file():
            audio, rate = sf.read(path, dtype="float32", always_2d=True)
            if rate != SR or len(audio) != len(stereo) or not np.isfinite(audio).all():
                raise ValueError(f"Expected an aligned 44.1 kHz {name} estimate")
            positions[name] = audio[:, 0].copy()
    return stereo, positions


def render(cached, output, *, follow=False):
    """Render a fresh external-candidate directory, including empty folders on abstention."""
    folders = sorted(cached.glob("*/mega"))
    if not folders:
        raise ValueError("Expected a fresh multi-guitar run containing song/mega folders")
    output.mkdir(parents=True)
    for folder in folders:
        destination = output / folder.parent.name
        destination.mkdir()
        if (folder / "electric-guitar.wav").is_file():
            stereo, positions = load(folder)
            for name, audio in estimates(stereo, positions, masks(stereo), follow=follow):
                sf.write(destination / f"{name}.wav", np.repeat(audio[:, None], 2, axis=1),
                         SR, subtype="FLOAT")
