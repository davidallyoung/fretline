"""Whole-song matching and time-local diagnostics for individual guitar takes."""
from contextlib import ExitStack

import numpy as np
from scipy.optimize import linear_sum_assignment
import soundfile as sf

from fretline.audio import SR
from ..scoring.notes import match

SECONDS = 5


def similarities(paths, frames, count):
    """Accumulate centered inner products without holding all songs in memory."""
    with ExitStack() as stack:
        files = [stack.enter_context(sf.SoundFile(path)) for path in paths]
        for f in files:
            if f.frames != frames or f.samplerate != SR or f.channels not in (1, 2):
                raise ValueError(f"Expected aligned mono or stereo 44.1 kHz audio in {f.name}")
        products = []
        sizes = []
        sums = []
        for start in range(0, frames, SR * SECONDS):
            block = np.stack([f.read(SR * SECONDS, always_2d=True).mean(axis=1) for f in files])
            if not np.isfinite(block).all():
                raise ValueError("Invalid audio samples")
            products.append(block @ block.T)
            sums.append(block.sum(axis=1))
            sizes.append(block.shape[1])
    total = np.sum(sums, axis=0)
    whole = np.sum(products, axis=0) - np.outer(total, total) / frames
    local = np.array([g - np.outer(s, s) / n for g, s, n in zip(products, sums, sizes)])

    def similarity(gram, targets):
        power = np.maximum(0, gram.diagonal(axis1=-1, axis2=-2))
        denom = power[..., targets, None] * power[..., None, count:]
        dot = gram[..., targets, count:]
        return np.clip(np.divide(dot**2, denom, out=np.zeros_like(dot), where=denom > 0), 0, 1)

    power = np.maximum(0, local.diagonal(axis1=1, axis2=2)) / np.array(sizes)[:, None]
    if np.any(power[:, :count].max(axis=0) < 1e-10):
        raise ValueError("Silent guitar reference")
    targets = slice(0, count)
    return similarity(whole, targets), similarity(local, targets), power, similarity(whole, slice(count, None))


def distinct_columns(columns, correlations):
    """Copies with different gains or polarity still represent a single output."""
    distinct = []
    for j in columns:
        if not any(correlations[j, k] >= 1 - 1e-5 for k in distinct):
            distinct.append(j)
    return distinct


def assign_outputs(scores):
    """Keep a single assignment for the song, with no reward for weak matches."""
    valid = np.where(scores >= .01, scores, 0)
    rows, columns = linear_sum_assignment(valid, maximize=True)
    return {int(i): int(j) for i, j in zip(rows, columns) if valid[i, j]}


def sdr(similarity):
    ratio = similarity / max(1 - similarity, 1e-10)
    return float(10 * np.log10(max(ratio, 1e-10)))


def compare_notes(expected, observed, duration, complete):
    """Match globally so an attack just across a window boundary still counts."""
    paired = match(expected, observed, 50, pitch=True)
    used = set(paired.values())
    windows = [dict(hits=0, missed=0, extra=0) for _ in range(int(np.ceil(duration / SECONDS)))]
    for i, n in enumerate(expected):
        windows[int(n["start"] // SECONDS)]["hits" if i in paired else "missed"] += 1
    for i, n in enumerate(observed):
        if i not in used and any(a <= n["start"] < b for a, b in complete):
            windows[int(n["start"] // SECONDS)]["extra"] += 1
    covered = [i for i, n in enumerate(expected) if any(a <= n["start"] < b for a, b in complete)]
    hits = sum(i in paired for i in covered)
    extra = sum(w["extra"] for w in windows)
    positions = [i for i in paired if "string" in expected[i]]
    exact = sum(all(expected[i][key] == observed[paired[i]][key] for key in ("string", "fret"))
                for i in positions)
    return dict(references=len(expected), hits=len(paired), missed=len(expected) - len(paired),
                covered=len(covered), covered_hits=hits, extra=extra if complete else None,
                f1=2 * hits / (len(covered) + hits + extra) if len(covered) + hits + extra else None,
                matched_positions=len(positions), exact_positions=exact, windows=windows)


def summarize(rows):
    agreement = [r["agreement"]["f1"] for r in rows if r["agreement"]["references"]]
    verified = [r["verified"] for r in rows if r["verified"]]
    return dict(targets=len(rows), assigned=sum(bool(r["output"]) for r in rows),
                verified_notes=sum(v["references"] for v in verified),
                verified_hits=sum(v["hits"] for v in verified),
                mean_agreement=sum(agreement)/len(agreement) if agreement else None,
                lowest_agreement=min(agreement, default=None))


def diagnose(i, j, scores, local, power, duration, observed, columns=()):
    count = scores.shape[0]
    levels = power[:, :count]
    active = levels >= levels.max(axis=0) * 1e-4
    windows = []
    rest_attacks = 0
    rest_energy = total_energy = 0.
    switches = 0
    previous = None
    for k, on in enumerate(active):
        start = k * SECONDS
        end = min(duration, start + SECONDS)
        db = None
        best = None
        alternative = None
        if on[i] and columns:
            winner = max(columns, key=lambda c: local[k, i, c])
            if winner != j and local[k, i, winner] >= .1:
                alternative = winner
        if j is not None:
            energy = float(power[k, count + j]) * (end - start)
            total_energy += energy
            if on[i]:
                db = sdr(local[k, i, j])
            else:
                rest_energy += energy
                rest_attacks += sum(start <= n["start"] < end for n in observed)
            candidates = np.where(on, local[k, :, j], 0)
            order = np.argsort(candidates)
            strongest, runner_up = order[-1], order[-2]
            if candidates[strongest] >= .1 and candidates[strongest] >= 2 * candidates[runner_up]:
                best = int(strongest)
        switch = previous is not None and best is not None and previous != best
        previous = best
        switches += int(switch)
        windows.append(dict(start=start, end=end, active=bool(on[i]), simultaneous=int(on.sum()),
                            sdr=db, dominant=best, switch=switch, alternative=alternative))
    overlap = [w for w in windows if w["active"] and w["simultaneous"] > 1]
    values = [w["sdr"] for w in overlap if w["sdr"] is not None]
    audible = sum(bool(w["active"] and w["simultaneous"] > 1 and power[k, count+j] > 0)
                  for k, w in enumerate(windows)) if j is not None else 0
    return dict(sdr=sdr(scores[i, j]) if j is not None else None, windows=windows,
                dominant_windows=sum(w["dominant"] == i for w in windows),
                active_windows=sum(w["active"] for w in windows),
                rest_energy_fraction=rest_energy / total_energy if total_energy else None,
                rest_attacks=rest_attacks if j is not None else None, switches=switches,
                overlap_windows=len(overlap), audible_overlap_windows=audible,
                overlap_median_db=float(np.median(values)) if values else None)
