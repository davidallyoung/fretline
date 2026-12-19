"""Compare short annotated passages, or exercise Fretline with a generated phrase."""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
from scipy.optimize import linear_sum_assignment


def compare(reference, observed, tolerance_ms):
    """Maximize one-to-one exact pitch matches, then minimize total onset error."""
    if not math.isfinite(tolerance_ms) or tolerance_ms <= 0:
        raise ValueError("Use a positive, finite tolerance.")
    if not reference:
        raise ValueError("Provide at least one independently labeled note.")
    for onset, pitch in [*reference, *observed]:
        if not math.isfinite(onset) or onset < 0 or type(pitch) is not int or not 0 <= pitch <= 127:
            raise ValueError("Expected nonnegative seconds and an integer MIDI pitch.")
    missing = set(range(len(reference)))
    extra = set(range(len(observed)))
    errors = []
    for pitch in {p for _, p in reference}:
        left = [i for i, (_, p) in enumerate(reference) if p == pitch]
        right = [j for j, (_, p) in enumerate(observed) if p == pitch]
        if not right:
            continue
        delta = np.array([observed[j][0] for j in right])[None, :] - np.array(
            [reference[i][0] for i in left])[:, None]
        ms = np.round(delta * 1000, 6)
        valid = abs(ms) <= tolerance_ms
        penalty = min(ms.shape) + 1
        cost = np.where(valid, abs(ms) / tolerance_ms, penalty)
        for i, j in zip(*linear_sum_assignment(cost)):
            if valid[i, j]:
                missing.remove(left[i])
                extra.remove(right[j])
                errors.append(float(ms[i, j]))
    return {
        "tolerance_ms": tolerance_ms,
        "matches": len(errors),
        "precision": len(errors) / len(observed) if observed else None,
        "recall": len(errors) / len(reference),
        "median_signed_ms": statistics.median(errors) if errors else None,
        "max_absolute_ms": max(map(abs, errors), default=None),
        "missing": [reference[i] for i in sorted(missing)],
        "extra": [observed[j] for j in sorted(extra)],
    }


def generated():
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    from fretline.tablature.fingering import assign
    from fretline.transcription.detection import detect

    rate = 44100
    pitches = [36, 43, 45, 48, 50, 45, 43, 40, 62, 64, 67, 69] * 2
    reference = [(i / 4, p) for i, p in enumerate(pitches, 1)]
    t = np.arange(rate // 4) / rate
    audio = np.zeros((len(pitches) + 2) * len(t))
    for onset, pitch in reference:
        start = round(onset * rate)
        phase = 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t
        audio[start:start+len(t)] = sum(np.sin(k*phase) for k in (2, 3, 4, 5)) * np.exp(-t) / 4
    with TemporaryDirectory() as folder:
        path = Path(folder) / "phrase.wav"
        sf.write(path, np.column_stack((audio, audio)), rate)
        events = detect(path, "both", lambda _: None, "melody")
    tuning = [36, 43, 48, 53, 57, 62]
    tab = assign([e for e in events if e["confidence"] >= .5], tuning, timed=True)
    observed = [(n["start"], tuning[6-n["string"]] + n["fret"])
                for group in tab["groups"] for n in group["notes"]]
    return reference, observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("passage", nargs="?", type=Path)
    parser.add_argument("--tolerance-ms", type=float, default=50)
    args = parser.parse_args()
    if args.passage:
        data = json.loads(args.passage.read_text(encoding="utf-8-sig"))
        reference, observed = data["reference"], data["observed"]
    else:
        reference, observed = generated()
    result = compare(reference, observed, args.tolerance_ms)
    print(json.dumps(result, indent=2, allow_nan=False))
    if result["missing"] or result["extra"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
