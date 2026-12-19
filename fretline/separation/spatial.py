"""Estimate guitar parts by stereo position, not by the role a guitarist plays."""
from contextlib import ExitStack
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from scipy.signal import istft, stft


PARTS = ("left", "center", "right")
WINDOW = 4096
HOP = WINDOW // 4
BLOCK = HOP * 256
MARGIN = WINDOW * 2


def _stereo_energy(source):
    """Reject silence, single-channel sound and duplicate tracks, even at unequal gain."""
    if source.channels != 2 or not source.frames:
        return 0
    gram = np.zeros((2, 2))
    for block in source.blocks(blocksize=BLOCK, dtype="float64"):
        gram += block.T @ block
    left, right = gram.diagonal()
    if min(left, right) <= max(source.frames * 1e-10, max(left, right) * 1e-5):
        return 0
    if abs(gram[0, 1]) >= .999 * np.sqrt(left * right):
        return 0
    return (left + right) / 2


def _power(spectrum):
    # Average three adjacent frames to discourage rapidly flickering assignments.
    return np.maximum(0, uniform_filter1d(np.abs(spectrum) ** 2, 3, axis=-1))


def _separate(block):
    """Use phase-sensitive similarity for the center and level differences for the sides."""
    options = dict(nperseg=WINDOW, noverlap=WINDOW - HOP)
    _, _, (left, right) = stft(block.T, **options)
    power_l, power_r = _power(left), _power(right)
    # Similar loudness alone cannot distinguish a centered note from two
    # different guitars. A center-panned source also has near-matching phase.
    difference = _power(left - right) / (power_l + power_r + 1e-15)
    # Half weight at an in-phase level difference of roughly 3.6 dB.
    center = 1 / (1 + (difference / .08) ** 2)
    # Squared-power ratios sharpen the soft pan mask without hard bin cuts.
    side = (1 - center) / (power_l**2 + power_r**2 + 1e-30)
    estimates = (left * (side * power_l**2),
                 (left + right) * (.5 * center),
                 right * (side * power_r**2))
    for spectrum in estimates:
        _, audio = istft(spectrum, **options)
        yield audio[MARGIN:-MARGIN]


def split_spatial(path, out_dir, progress):
    """Write synchronized stereo WAVs, returning the available positions in pan order.

    Each estimate plays through both speakers so downstream mono conversion is safe.
    Mono input and silence return no estimates. Parts sharing one position can overlap.
    """
    progress(0.)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with sf.SoundFile(path) as source, TemporaryDirectory(dir=out_dir) as work:
        energy = _stereo_energy(source)
        if not energy:
            progress(1.)
            return []
        paths = [Path(work) / f"{name}.wav" for name in PARTS]
        levels = np.zeros(len(PARTS))
        with ExitStack() as stack:
            files = [stack.enter_context(sf.SoundFile(p, "w", samplerate=source.samplerate,
                                                       channels=2, subtype="PCM_16")) for p in paths]
            for start in range(0, source.frames, BLOCK):
                # Keep the global STFT frame grid. Discard padded context from
                # each inverse transform so the chunk seams need no crossfade.
                count = min(BLOCK, source.frames - start)
                padded = ceil(count / HOP) * HOP + 2 * MARGIN
                block = np.zeros((padded, 2), np.float32)
                offset = max(0, MARGIN - start)
                source.seek(max(0, start - MARGIN))
                source.read(out=block[offset:])
                for i, part in enumerate(_separate(block)):
                    audio = part[:count]
                    levels[i] += np.sum(audio**2, dtype=np.float64)
                    files[i].write(np.repeat(audio[:, None], 2, axis=1))
                progress(.99 * (start + count) / source.frames)
        available = []
        for name, temp, level in zip(PARTS, paths, levels):
            # Ignore near-silent outputs that would amplify leakage on normalization.
            if level > energy * .0005:
                temp.replace(out_dir / temp.name)
                available.append(name)
    progress(1.)
    return available
