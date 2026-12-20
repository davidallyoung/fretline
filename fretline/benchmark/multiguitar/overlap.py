"""Score tab agreement by simultaneous guitar count on fixed whole-song assignments.

Each candidate JSON maps song ID + "-" + guitar ID to notes with start (seconds)
and pitch (MIDI). Supply one list per assigned part, even when empty. References
are detector outputs on isolated stems. Sparse manual checks count separately.
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import ExitStack
from hashlib import file_digest
import json
import math
from pathlib import Path
from statistics import median

import numpy as np
import soundfile as sf

from fretline.audio import SR
from ..scoring.notes import match
from .metrics import sdr

BLOCKS_PER_SECOND = 10
BLOCK = SR // BLOCKS_PER_SECOND
SLICES = ("quiet", "solo", "two", "three_plus", "rest_solo", "rest_two", "rest_three_plus")


def _open_audio(stack, entry, duration):
    path = Path(entry["path"])
    if "sha256" in entry:
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                raise ValueError(f"Audio changed since the benchmark run: {path}")
    audio = stack.enter_context(sf.SoundFile(path))
    if audio.channels not in (1, 2) or audio.samplerate != SR or audio.frames != round(duration * SR):
        raise ValueError(f"Expected aligned mono or stereo 44.1 kHz audio in {path}")
    return audio


def _moments(source, estimate, duration):
    """Accumulate 100 ms stereo energy and mono sums for overlap SI-SDR."""
    with ExitStack() as stack:
        target = _open_audio(stack, source, duration)
        output = _open_audio(stack, estimate, duration) if estimate else None
        blocks = []
        for samples in target.blocks(blocksize=100 * BLOCK, always_2d=True):
            x = samples.mean(axis=1)
            y = output.read(len(x), always_2d=True).mean(axis=1) if output else np.zeros_like(x)
            if not np.isfinite(samples).all() or not np.isfinite(y).all():
                raise ValueError("Invalid audio samples")
            starts = np.arange(0, len(x), BLOCK)
            power = np.mean(samples ** 2, axis=1)
            columns = (power, np.ones_like(x), x, y, x * x, x * y, y * y)
            blocks.append(np.column_stack([np.add.reduceat(col, starts) for col in columns]))
    return np.vstack(blocks)


def _activity(moments, threshold):
    """Keep runs of at least two hot blocks and bridge single-block gaps."""
    power = moments[:, 0] / moments[:, 1]
    hot = (power > 0) & (power >= power.max() * 10 ** (threshold / 10))
    active = hot & (np.r_[hot[1:], False] | np.r_[False, hot[:-1]])
    active[1:-1] |= active[2:] & active[:-2]
    return active


def _isolation(blocks):
    if not len(blocks):
        return None
    _, n, x, y, xx, xy, yy = blocks.sum(axis=0)
    xx, yy, xy = xx - x*x/n, yy - y*y/n, xy - x*y/n
    if min(xx, yy) <= 0:
        return None
    return sdr(min(1., xy**2 / (xx * yy)))


def _index(notes):
    by_pitch = defaultdict(list)
    for event in notes:
        by_pitch[event["pitch"]].append(event["start"])
    for times in by_pitch.values():
        times.sort()
    return by_pitch


def _near(by_pitch, note, seconds):
    times = by_pitch.get(note["pitch"], [])
    i = bisect_left(times, note["start"] - seconds - 1e-10)
    return i < len(times) and times[i] <= note["start"] + seconds + 1e-10


def extras(refs, estimates, paired, other):
    """Yield unmatched notes and whether only a competing guitar supports each pitch."""
    used = set(paired.values())
    target, competing = _index(refs), _index(other)
    for j, note in enumerate(estimates):
        if j not in used:
            yield note, _near(competing, note, .05) and not _near(target, note, .10)


def _block(note):
    return int(note["start"] * BLOCKS_PER_SECOND)


def _score(refs, labels, estimates, states, other):
    """Match across boundaries, then bin pairs by reference and extras by prediction."""
    counts = {name: Counter() for name in SLICES}
    paired = match(refs, estimates, 50, pitch=True)
    for i, note in enumerate(refs):
        c = counts[states[_block(note)]]
        c["reference"] += 1
        if i in paired:
            c["hits"] += 1
            c["predicted"] += 1
    for note, other_only in extras(refs, estimates, paired, other):
        c = counts[states[_block(note)]]
        c["predicted"] += 1
        c["other_only"] += other_only
    checked = match(labels, estimates, 50, pitch=True)
    for i, note in enumerate(labels):
        c = counts[states[_block(note)]]
        c["manual"] += 1
        c["manual_hits"] += int(i in checked)
    counts["overlap"] = counts["two"] + counts["three_plus"]
    counts["rest_overlap"] = counts["rest_two"] + counts["rest_three_plus"]
    counts["rest"] = counts["rest_solo"] + counts["rest_overlap"]
    counts["all_tracks_two"] = counts["two"] + counts["rest_two"]
    counts["all_tracks_three_plus"] = counts["three_plus"] + counts["rest_three_plus"]
    counts["all_tracks_overlap"] = counts["overlap"] + counts["rest_overlap"]
    counts["whole"] = sum((counts[name] for name in SLICES), Counter())
    return counts


def _stats(count):
    r, h, p = count["reference"], count["hits"], count["predicted"]
    return dict(reference=r, hits=h, predicted=p, precision=h/p if p else None,
                recall=h/r if r else None, f1=2*h/(r+p) if r+p else None,
                other_only=count["other_only"], other_fraction=count["other_only"]/p if p else None,
                manual=count["manual"], manual_hits=count["manual_hits"])


def _notes(key, row, predictions, duration):
    if predictions is None:
        notes = row["notes"]
    elif not row["output"]:
        notes = predictions.get(key, [])
    elif key in predictions:
        notes = predictions[key]
    else:
        raise ValueError(f"Missing candidate for {key}")
    if notes and not row["output"]:
        raise ValueError(f"{key} has no assigned output")
    if not isinstance(notes, list) or any(
            not isinstance(n, dict) or type(n.get("start")) not in (float, int)
            or not 0 <= n["start"] < duration or type(n.get("pitch")) is not int
            or not 0 <= n["pitch"] <= 127 for n in notes):
        raise ValueError(f"Invalid notes for {key}")
    return notes


def _song(song, route, candidates, threshold, totals):
    duration, sid = song["duration"], song["song"]["id"]
    if route not in song["routes"]:
        raise ValueError(f"No route {route} in {sid}")
    parts = list(zip(song["song"]["guitars"], song["direct"], song["routes"][route]["rows"], strict=True))
    data = [_moments(d["audio"], row["output"], duration) for _, d, row in parts]
    masks = np.array([_activity(a, threshold) for a in data])
    n = masks.sum(axis=0)
    lengths = data[0][:, 1] / SR

    def seconds(mask):
        return round(float(lengths[mask].sum()), 6)

    clock = dict(duration=duration, overlap=seconds(n >= 2), solo=seconds(n == 1),
                 two=seconds(n == 2), three_plus=seconds(n >= 3))
    by_song = {m: defaultdict(Counter) for m in candidates}
    tracks = {}
    for i, (guitar, direct, row) in enumerate(parts):
        key = sid + "-" + guitar["id"]
        active = masks[i]
        concurrent = active & (n >= 2)
        states = np.select([active & (n == 1), active & (n == 2), active & (n >= 3),
                            n == 1, n == 2, n >= 3], SLICES[1:], default="quiet")
        labels = guitar.get("labels", {})
        manual = labels["notes"] if labels.get("verified") else []
        other = [note for j, (_, ref, _) in enumerate(parts) if i != j
                 for note in ref["notes"] if masks[j, _block(note)]]
        tracks[key] = dict(assigned=bool(row["output"]), active=seconds(active), overlap=seconds(concurrent),
                           overlap_si_sdr_db=_isolation(data[i][concurrent]), methods={})
        for method, predictions in candidates.items():
            notes = _notes(key, row, predictions, duration)
            counts = _score(direct["notes"], manual, notes, states, other)
            for name, values in counts.items():
                by_song[method][name].update(values)
                totals[method][name].update(values)
            tracks[key]["methods"][method] = {name: _stats(c) for name, c in counts.items()}
    methods = {m: {name: _stats(c) for name, c in slices.items()} for m, slices in by_song.items()}
    return dict(split=song["song"]["split"], clock=clock, tracks=tracks, methods=methods)


def evaluate(runs, route, candidates=(), threshold=-40):
    """Pool counts across unique songs, retaining each part and unweighted song means."""
    if not math.isfinite(threshold) or threshold > 0:
        raise ValueError("Expected a nonpositive threshold in dB relative to peak block RMS")
    methods = {"baseline": None}
    for path in candidates:
        if path.stem in methods:
            raise ValueError(f"Duplicate method {path.stem}")
        predictions = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(predictions, dict):
            raise ValueError(f"Expected a mapping from part keys to notes in {path}")
        methods[path.stem] = predictions
    totals = {m: defaultdict(Counter) for m in methods}
    details, coverage, isolation = {}, Counter(), []
    keys = set()
    for path in runs:
        for song in json.loads(path.read_text(encoding="utf-8-sig"))["songs"]:
            sid = song["song"]["id"]
            if sid in details:
                raise ValueError(f"Duplicate song {sid}")
            result = _song(song, route, methods, threshold, totals)
            if keys.intersection(result["tracks"]):
                raise ValueError(f"Ambiguous candidate keys in {sid}")
            keys.update(result["tracks"])
            details[sid] = result
            coverage.update(result["clock"])
            isolation.extend(t["overlap_si_sdr_db"] for t in result["tracks"].values()
                             if t["overlap_si_sdr_db"] is not None)
    if not details:
        raise ValueError("No songs to evaluate")
    scores = {}
    for method, slices in totals.items():
        scores[method] = {}
        for name, counts in slices.items():
            values = [s["methods"][method][name]["f1"] for s in details.values()]
            valid = [v for v in values if v is not None]
            scores[method][name] = dict(**_stats(counts), song_mean_f1=sum(valid)/len(valid) if valid else None,
                                        songs_with_events=len(valid))
    return dict(route=route, threshold_db=threshold, clock=coverage, methods=scores, songs=details,
                overlap_si_sdr_median_db=median(isolation) if isolation else None,
                overlap_si_sdr_parts=len(isolation))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", nargs="+", type=Path, metavar="RUN_JSON")
    parser.add_argument("--candidate", action="extend", nargs="+", type=Path, default=[], metavar="FILE")
    parser.add_argument("--threshold", type=float, default=-40, help="dB relative to each guitar's peak block RMS")
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.runs, args.route, args.candidate, args.threshold)
    except ValueError as error:
        parser.error(str(error))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
