"""Score full-mix predictions, rendered clicks and MVSep outputs."""

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.transcription import rhythm, tonality
from .notes import match


def direction(metric_name):
    if metric_name.endswith("_bias_ms"):
        return "zero"
    if metric_name.endswith(("_f1", "_accuracy", "_si_sdr_db")):
        return "higher"
    if metric_name.endswith(("_missing", "_extra", "_median_ms", "_p95_ms", "_bleed_pct")):
        return "lower"
    if metric_name in ("half_tempo", "double_tempo", "bpm_error", "rhythm_abstained",
                       "relative_key_error", "confident_key_error", "spurious_stems",
                       "missing_stems", "target_missing"):
        return "lower"


def timing(name, expected, observed):
    pairs = match([dict(start=t) for t in expected], [dict(start=t) for t in observed], 50)
    delta = np.array([(observed[j] - expected[i]) * 1000 for i, j in pairs.items()])
    n = len(pairs)
    total = len(expected) + len(observed)
    values = dict(matched=n, missing=len(expected)-n, extra=len(observed)-n,
                  f1=2*n/total if total else None,
                  bias_ms=float(np.mean(delta)) if n else None,
                  median_ms=float(np.median(abs(delta))) if n else None,
                  p95_ms=float(np.percentile(abs(delta), 95)) if n else None)
    return {f"{name}_{key}": value for key, value in values.items()}


def mix_metrics(case, pulse, estimate):
    metrics = {}
    if "key" in case:
        key = case["key"]
        actual = estimate["key"] if estimate else None
        if key is not None and key not in range(24):
            raise ValueError("Use a key ID from 0 to 23, or null for ambiguous")
        relative = None
        if key is not None:
            relative = (key+9) % 12 + 12 if key < 12 else (key+3) % 12
        metrics.update(key_accuracy=int(key == actual), key_abstained=int(estimate is None),
                       relative_key_error=int(relative is not None and actual == relative),
                       confident_key_error=int(estimate is not None and key != actual
                                               and not estimate["tentative"]))
    if any(k in case for k in ("bpm", "signature", "beats", "downbeats")):
        metrics["rhythm_abstained"] = int(pulse is None)
    if "bpm" in case:
        bpm = case["bpm"]
        metrics.update(bpm_error=abs(bpm-pulse["bpm"]) if pulse else None,
                       half_tempo=int(bool(pulse and abs(pulse["bpm"]/(bpm/2)-1) <= .05)),
                       double_tempo=int(bool(pulse and abs(pulse["bpm"]/(2*bpm)-1) <= .05)))
    signature = pulse["signature"] if pulse else None
    if "signature" in case:
        metrics["meter_accuracy"] = int(case["signature"] == signature)
    beats = [case["start"] + b for b in pulse["beats"]] if pulse else []
    if "beats" in case:
        metrics.update(timing("beats", case["beats"], beats))
    if "downbeats" in case:
        meter = int(signature.split("/")[0]) if signature else None
        downbeats = beats[pulse["downbeat"]::meter] if meter else []
        metrics.update(timing("downbeats", case["downbeats"], downbeats))
    return metrics


def analyze(case, path):
    pulse = rhythm.analyze(path)
    estimate = tonality.analyze(path)
    return dict(metrics=mix_metrics(case, pulse, estimate), rhythm=pulse, key=estimate)


# Larger outputs overlap their components. Keep alternatives separate rather
# than summing differently scaled estimates and double-counting a source.
_CHILDREN = {
    "guitar": {"electric-guitar", "acoustic-guitar"},
    "vocals": {"lead-vocal", "back-vocal"},
    "drums": {"hh", "kick", "snare", "toms", "cymbals"},
    "keys": {"piano", "digital-piano", "organ"},
    "strings": {"violin", "viola", "cello", "bowed_strings"},
    "brass": {"trumpet", "trombone", "french-horn", "tuba"},
    "woodwind": {"flute", "clarinet", "oboe", "bassoon"},
}


def _overlap(a, b):
    return a == b or a in _CHILDREN.get(b, ()) or b in _CHILDREN.get(a, ())


def _audio(path):
    samples, rate = sf.read(path, always_2d=True)
    if rate != SR or samples.shape[1] != 2 or not np.isfinite(samples).all():
        raise ValueError("Expected finite stereo samples at 44.1 kHz")
    return samples


def _energy(x):
    return np.sum(x*x)


def _projection(x, reference):
    return reference * (np.sum(x * reference) / _energy(reference))


def _quality(reference, estimate, backing):
    if estimate.shape != reference.shape:
        raise ValueError("Stem length differs from original")
    estimate -= estimate.mean()
    if not _energy(reference) or not _energy(estimate):
        raise ValueError("Silent reference or estimate")
    signal = _projection(estimate, reference)
    noise = estimate - signal
    ratio = _energy(signal) / max(_energy(noise), 1e-30)
    sdr = 10 * np.log10(np.clip(ratio, 1e-10, 1e10))
    bleed = None
    if backing is not None:
        independent = backing - _projection(backing, reference)
        # Ignore quantization noise from separately encoded tracks.
        if _energy(independent) > 1e-7 * _energy(reference):
            bleed = float(100 * _energy(_projection(noise, independent)) / _energy(estimate))
    return float(sdr), bleed


def sources(case, direct, mix, stems):
    target = case["stem"]
    metrics = dict(target_missing=int(target not in stems))
    result = dict(metrics=metrics, outputs=sorted(stems))
    if "instruments" in case:
        expected = set(case["instruments"])
        missing = sorted(s for s in expected if s not in stems)
        spurious = sorted(s for s in stems if not any(_overlap(s, e) for e in expected))
        result.update(missing=missing, spurious=spurious)
        metrics.update(missing_stems=len(missing), spurious_stems=len(spurious))

    reference = _audio(direct)
    backing = None
    if "recipe" in case:
        level = case["recipe"]["guitar"]
        pan = level["pan"]
        reference *= level["gain"] * np.clip([1-pan, 1+pan], 0, 1)
        mixture = _audio(mix)
        if mixture.shape != reference.shape:
            raise ValueError("Mix and direct reference must be aligned")
        backing = mixture - reference
    reference -= reference.mean()
    if backing is not None:
        backing -= backing.mean()
    for name, path in stems.items():
        if _overlap(target, name):
            sdr, bleed = _quality(reference, _audio(path), backing)
            prefix = "target" if name == target else name
        elif set(case.get("recipe", {})) == {"guitar", name}:
            # The only other instrument is itself an isolated reference.
            sdr, bleed = _quality(backing, _audio(path), reference)
            prefix = name
        else:
            continue
        metrics[f"{prefix}_si_sdr_db"] = sdr
        metrics[f"{prefix}_bleed_pct"] = bleed
    return result
