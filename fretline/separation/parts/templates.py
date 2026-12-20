"""Recover or suppress energy by matching each part to a clean excerpt from itself."""
import numpy as np
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, uniform_filter1d
from scipy.signal import oaconvolve, stft
from scipy.special import expit

import soundfile as sf

from fretline.audio import SR
from . import sections
from .sections import STEP


def frames(audio):
    return np.pad(audio, (0, -len(audio) % STEP)).reshape(-1, STEP)


def spectrum(audio):
    return abs(rfft(frames(audio) * np.hanning(STEP).astype("float32")))


def choose(parts, length=15):
    """Rank 1.5 second windows by prominence, sustained activity and typical tone."""
    energies = {name: np.mean(frames(x) ** 2, axis=1) for name, x in parts.items()}
    total = np.sum(list(energies.values()), axis=0)
    result = {}
    for name, energy in energies.items():
        if len(energy) < length or energy.max() < 1e-12:
            continue
        purity = np.minimum(1, energy / (total + 1e-12))
        relative = 10 * np.log10(energy / (energy.max() + 1e-15) + 1e-10)
        strength = np.clip((relative + 26) / 18, 0, 1)
        bands = np.split(spectrum(parts[name]), [10, 20, 40, 80, 160, 320, 640], axis=1)
        shape = np.stack([np.sum(b ** 2, axis=1) for b in bands], axis=1) ** .25
        shape /= np.linalg.norm(shape, axis=1, keepdims=True) + 1e-9
        typical = np.average(shape, weights=strength, axis=0)
        agreement = (shape @ typical) / (np.linalg.norm(typical) + 1e-9)
        # Discount lone bursts as well as timbres atypical of the part.
        support = uniform_filter1d((energy > energy.max() * .01).astype("float32"), 100, mode="constant")
        score = np.sqrt(purity) * strength * agreement ** 2 * support
        scores = np.convolve(score, np.ones(length) / length, "valid")
        first = int(np.argmax(scores))
        result[name] = dict(start=first / 10, end=min((first + length) / 10, len(parts[name]) / SR),
                            score=round(float(scores[first]), 5))
    return result


def template(audio, query):
    clip = audio[round(query["start"] * SR):round(query["end"] * SR)]
    z = stft(clip, nperseg=4096, noverlap=3072)[2]
    shape = np.mean(abs(z), axis=1)
    shape = gaussian_filter1d(shape / (shape.max() + 1e-12), 3)
    return shape / (shape.max() + 1e-9)


def affinity(audio, shape):
    profile = gaussian_filter1d(spectrum(audio), 2, axis=1)
    target = np.interp(np.arange(profile.shape[1]) * 10, np.arange(len(shape)) * SR / 4096, shape)
    similarity = (profile @ target) / (np.linalg.norm(profile, axis=1) * np.linalg.norm(target) + 1e-12)
    return interpolate(gaussian_filter1d(similarity, 10), len(audio))


def interpolate(values, n):
    clock = np.arange(len(values)) * STEP + STEP // 2
    return np.interp(np.arange(n), clock, values).astype("float32")


def support(power, n):
    """Damp isolated bursts only when there are sustained sections to follow."""
    relative = 10 * np.log10((power + 1e-15) / (np.percentile(power, 95) + 1e-15))
    active = relative > -17
    if np.sum(active) < 180:
        return 1
    density = uniform_filter1d(active.astype("float32"), 100, mode="constant")
    present = maximum_filter1d((density > .7).astype("float32"), 90)
    if not present.any():
        return 1
    return interpolate(.025 + .975 * gaussian_filter1d(present, 3), n)


def filter_residual(audio, mask):
    impulse = np.fft.fftshift(np.fft.irfft(mask)).astype("float32")
    impulse *= np.hanning(len(impulse)).astype("float32")
    first = len(impulse) // 2
    return oaconvolve(audio, impulse, mode="full")[first:first + len(audio)]


def refine(stereo, center, prior, high, narrow, shapes, *, control=None):
    """Restore attenuated notes and suppress bleed according to timbre similarity."""
    parts = {name: x.copy() for name, x in prior.items()}
    if control == "swapped":
        swapped = {}
        for name, shape in shapes.items():
            side, state = name.rsplit("-", 1)
            opposite = {"high": "low", "low": "high"}.get(state, state)
            swapped[name] = shapes.get(f"{side}-{opposite}", shape)
        shapes = swapped

    def evidence(name):
        return .5 if control == "neutral" else affinity(parts[name], shapes[name])

    for i, side in enumerate(("left", "right")):
        key = side + "-high"
        if key in shapes:
            soft = (stereo[:, i] - .08 * stereo[:, 1 - i] - .2 * center) * high * (1 - narrow)
            restore = .6 * expit((evidence(key) - .63) * 32)
            parts[key] += restore * (soft - parts[key])
        key = side + "-low"
        if key in shapes:
            parts[key] *= expit((evidence(key) - .42) * 25)

    if "center-low" in shapes:
        parts["center-low"] *= expit((evidence("center-low") - .53) * 25)
    if {"center-high", "left-high", "right-high"} <= shapes.keys():
        target = shapes["center-high"]
        other = (shapes["left-high"] + shapes["right-high"]) / 2
        mask = target / (target + other + .01)
        if control == "neutral":
            mask.fill(.5)
        residual = stereo.mean(axis=1) * high * (1 - narrow) - parts["center-high"]
        parts["center-high"] += .32 * filter_residual(residual, mask)

    for name in shapes:
        audio = parts[name]
        power = np.mean(frames(prior[name]) ** 2, axis=1)
        if name.endswith("-low"):
            audio *= support(power, len(audio))
        elif name.endswith("-high"):
            # Keep the original estimate at quiet section boundaries.
            relative = 10 * np.log10(power / (np.percentile(power, 95) + 1e-12) + 1e-12)
            loud = expit((relative + 18) * 1.5)
            active = interpolate(gaussian_filter1d(loud, 3), len(audio))
            strength = .5 if name == "center-high" else 1
            parts[name] = prior[name] + strength * active * (audio - prior[name])
    return parts


def outputs(stems, folder, guides, *, controls=True):
    """Use only the original electric stem and estimates derived from it."""
    routes = {"continuity": [], "guided": []}
    if not (stems / "electric-guitar.wav").exists():
        return routes
    stereo, positions = sections.load(stems)
    parts = dict(sections.estimates(stereo, positions, follow=True))
    if not parts:
        return routes
    high, narrow = sections.masks(stereo)
    if "center-backing" in parts:
        narrow = np.maximum(narrow, sections.continuity.lead_in(stereo, high, STEP))
    center = positions.get("center")
    if center is None:
        center = np.zeros_like(high)
    chosen = choose(parts)
    shapes = {name: template(parts[name], q) for name, q in chosen.items()}
    for route in (("continuity", "neutral", "swapped", "guided") if controls else routes):
        destination = folder / route
        destination.mkdir()
        audio = parts if route == "continuity" else refine(
            stereo, center, parts, high, narrow, shapes, control=route)
        for name, samples in audio.items():
            path = destination / f"{name}.wav"
            sf.write(path, samples, SR, subtype="FLOAT")
            if route in routes:
                routes[route].append(path)
            if route == "guided":
                prior = folder / "continuity" / path.name
                guides[path] = dict(source=prior, prior=prior, control=folder / "swapped" / path.name,
                                    neutral=folder / "neutral" / path.name,
                                    examples=[chosen[name]] if name in chosen else [],
                                    applied=not np.array_equal(samples, parts[name]))
    return routes
