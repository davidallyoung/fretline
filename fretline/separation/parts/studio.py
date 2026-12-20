"""Prepare playable guitar parts and their listening cues for the studio."""
from collections import Counter
import re

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.audio.io import describe
from . import phrases, templates


PART = re.compile(r"(left|right|center)-(high|low)(-[12])?|center-(solo|backing)")


def render(folder):
    """Export the two studio choices without the benchmark's negative controls."""
    prepared = templates.prepare(folder)
    if prepared is None:
        return []
    original, _, guided = prepared
    masks = phrases.partitions(original)
    names = []
    for prefix, parts in (("guitar", original), ("guided", guided())):
        for key, samples in phrases.split(parts, masks):
            name = f"{prefix}-{key}"
            sf.write(folder / (name + ".wav"), samples, SR, subtype="FLOAT")
            names.append(name)
    return names


def role(audio):
    """Estimate a musical role from register, entrances and time spent playing."""
    power = np.mean(templates.frames(audio)**2, axis=1)
    active = power > .02 * power.max()
    on = np.flatnonzero(active)
    first, last = np.percentile(on, [5, 95]) / len(power)
    if active[:30].mean() > .4 and first < .12 and active.mean() < .5:
        return "Intro guitar"
    if first > .8:
        return "Outro guitar"
    # The strongest partial is a register hint, not a pitch transcription.
    peaks = 10 * (8 + np.argmax(templates.spectrum(audio)[active, 8:95], axis=1))
    register = np.median(peaks)
    if register >= 280 or (last - first < .28 and register >= 200):
        return "Lead guitar"
    if active.mean() >= .25:
        return "Rhythm guitar" if register < 200 else "Strummed guitar"
    return "Additional guitar"


def read_part(path, frames):
    with sf.SoundFile(path) as src:
        if src.samplerate != SR or src.frames != frames or not frames:
            return None
        audio = src.read(dtype="float32", always_2d=True).mean(axis=1)
    if np.isfinite(audio).all() and np.max(abs(audio)) > 1e-6:
        return audio


def catalog(folder):
    """Group alternate renders of each part. Never use isolated reference tracks."""
    stems = {}
    original = {}
    electric = folder / "electric-guitar.wav"
    if not electric.exists():
        return stems
    frames = sf.info(electric).frames
    for path in sorted(folder.glob("guitar-*.wav")):
        key = path.stem.removeprefix("guitar-")
        if not PART.fullmatch(key):
            continue
        audio = read_part(path, frames)
        if audio is not None:
            original[key] = audio
    if not original:
        return stems
    labels = Counter()
    for method in ("guitar", "guided"):
        parts = dict(original)
        if method == "guided":
            for key in original:
                path = folder / f"guided-{key}.wav"
                if path.exists():
                    audio = read_part(path, frames)
                    if audio is not None:
                        parts[key] = audio
        cues = templates.choose(parts, length=min(35, max(1, frames // templates.STEP)))
        for key, audio in parts.items():
            primary = "guitar-" + key
            name = method + "-" + key
            if method == "guided" and np.array_equal(audio, original[key]):
                continue
            if method == "guitar":
                label = role(audio) + " · " + key.split("-")[0].title()
                labels[label] += 1
                if labels[label] > 1:
                    label += f" {labels[label]}"
            else:
                label = stems[primary]["label"]
            info = describe(folder / (name + ".wav"))
            info["cue"] = max(0, round(cues.get(key, {}).get("start", 0) - .25, 2))
            stems[name] = dict(info, label=label, primary=primary)
    return stems
