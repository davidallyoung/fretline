"""Compare the tabs a player receives with performed events on the decoded timeline."""

from itertools import chain

import numpy as np
from scipy.optimize import linear_sum_assignment

# Fixed evaluation rules. Tuning the production search must not move the goalposts.
CHORD_WINDOW = .040
FRETS = 24
MAX_SPAN = 5
TOLERANCES = (10, 20, 50)


def match(expected, observed, tolerance_ms, *, pitch=False):
    """Return expected -> observed indices. Maximize pairs, then minimize total jitter."""
    if not expected or not observed:
        return {}
    ref = np.array([e["start"] for e in expected], dtype=float)
    obs = np.array([e["start"] for e in observed], dtype=float)
    cost = np.abs(ref[:, None] - obs) * 1000
    valid = cost <= tolerance_ms + 1e-8
    if pitch:
        keys = np.array([e["pitch"] for e in expected])
        valid &= keys[:, None] == [e["pitch"] for e in observed]
    # One invalid edge must cost more than every possible valid edge combined.
    cost[~valid] = (tolerance_ms + 1) * (min(cost.shape) + 1)
    rows, cols = linear_sum_assignment(cost)
    return {int(i): int(j) for i, j in zip(rows, cols) if valid[i, j]}


def _attacks(notes):
    """One stroke per strum. Never collapse a re-pick into the preceding stroke."""
    result = []
    pitches = set()
    for note in notes:
        if (not result or note["start"] > result[-1]["start"] + CHORD_WINDOW
                or note["pitch"] in pitches):
            result.append(note)
            pitches.clear()
        pitches.add(note["pitch"])
    return result


def _playable(notes, tuning, capo):
    if len({n["string"] for n in notes}) != len(notes):
        return False
    frets = [n["fret"] for n in notes if n["fret"]]
    if frets and max(frets) - min(frets) > MAX_SPAN:
        return False
    for n in notes:
        string, fret = n["string"], n["fret"]
        if (not isinstance(string, int) or not 1 <= string <= 6
                or not isinstance(fret, int) or not 0 <= fret <= FRETS - capo
                or tuning[6 - string] + capo + fret != n["pitch"]):
            return False
    return True


def _event(note):
    if note is not None:
        return {k: note[k] for k in ("start", "pitch") if k in note}


def _errors(view, expected, stages, pairs, extras, tightest):
    """Trace a final mismatch to the first stage that failed to match the reference."""
    raw, filtered, placed = stages
    stages_matched = {
        t: (match(expected, raw, t, pitch=view == "notes"),
            match(expected, filtered, t, pitch=view == "notes"))
        for t in {tightest, 50}
    }
    for i, ref in enumerate(expected):
        if i in pairs:
            observed = placed[pairs[i]]
            if abs(observed["start"] - ref["start"]) * 1000 <= tightest + 1e-8:
                continue
            kind = "shifted"
            tolerance = tightest
        else:
            kind = "missing"
            tolerance = 50
            # Nearest local context for replay, never counted as a match.
            observed = min((n for n in placed if abs(n["start"] - ref["start"]) <= .05 + 1e-10),
                           key=lambda n: abs(n["start"] - ref["start"]), default=None)
        raw_pairs, filtered_pairs = stages_matched[tolerance]
        stage = "fingering"
        if i not in raw_pairs:
            stage = "detection"
        elif i not in filtered_pairs:
            stage = "filtering"
        repeat = view == "notes" and i > 0 and ref["pitch"] == expected[i-1]["pitch"]
        yield dict(view=view, kind=kind, time=ref["start"], stage=stage, repeat=repeat,
                   expected=_event(ref), observed=_event(observed))
    for j in extras:
        note = placed[j]
        stage = next(name for name, events in zip(("detection", "filtering", "fingering"), stages)
                     if any(_event(n) == _event(note) for n in events))
        yield dict(view=view, kind="extra", time=note["start"], stage=stage,
                   expected=None, observed=_event(note))


def _measure(result, prefix, timing, expected, extra, covered, covered_hits):
    hits = len(timing)
    observed = covered_hits + extra
    absolute = np.abs(timing)
    fields = dict(
        matched=hits, expected=expected, observed=observed, missing=expected-hits, extra=extra,
        covered=covered, covered_hits=covered_hits,
        precision=covered_hits / observed if observed else None,
        recall=hits / expected if expected else None,
        f1=2 * covered_hits / (covered + observed) if covered + observed else None,
        bias_ms=float(np.mean(timing)) if hits else None,
        median_ms=float(np.median(absolute)) if hits else None,
        p95_ms=float(np.percentile(absolute, 95)) if hits else None,
    )
    result["metrics"].update({f"{prefix}_{name}": value for name, value in fields.items()})
    result["timing"][prefix] = timing


def _score_view(result, view, expected, ignored, stages, case):
    windows = case.get("complete", [])
    covered = {i for i, n in enumerate(expected) if any(a <= n["start"] < b for a, b in windows)}
    tolerances = [t for t in TOLERANCES if t >= case["precision_ms"]]
    placed = stages[-1]
    for tolerance in tolerances:
        pairs = match(expected, placed, tolerance, pitch=view == "notes")
        timing = [(placed[j]["start"] - expected[i]["start"]) * 1000 for i, j in pairs.items()]
        unmatched = set(range(len(placed))) - set(pairs.values())
        extras = [j for j in sorted(unmatched)
                  if any(a <= placed[j]["start"] < b for a, b in windows)
                  and not any(abs(placed[j]["start"] - n["start"]) <= .05 + 1e-10 for n in ignored)]
        _measure(result, f"{view}_{tolerance}ms", timing, len(expected), len(extras),
                 len(covered), len(covered.intersection(pairs)))
        if tolerance == 50:
            result["errors"].extend(_errors(view, expected, stages, pairs, extras, min(tolerances)))


def score(case, raw, filtered, tab):
    """All inputs use absolute seconds. Missing annotation keys disable a view."""
    notes = case.get("notes", [])
    excluded = [n for n in notes if n.get("uncertain")]
    metrics = dict(unplaced=tab["dropped"], unplayable=0, excluded=len(excluded))
    result = dict(metrics=metrics, errors=[], timing={}, complete=bool(case.get("complete")))
    placed = []
    for group in tab["groups"]:
        chord = group["notes"]
        if chord and not _playable(chord, case["tuning"], case["capo"]):
            metrics["unplayable"] += 1
            result["errors"].append(dict(view="notes", kind="unplayable", stage="fingering",
                                         time=min(n["start"] for n in chord), expected=None,
                                         observed=[_event(n) for n in chord]))
        placed.extend(chord)

    def ordered(events):
        return sorted(events, key=lambda n: n["start"])

    stages = [ordered(events) for events in (raw, filtered, placed)]
    known = ordered(n for n in notes if not n.get("uncertain"))
    if "notes" in case:
        _score_view(result, "notes", known, excluded, stages, case)
    if "attacks" in case or "notes" in case:
        ignored = excluded + [n for n in known if n.get("legato")]
        if "attacks" in case:
            uncertain = [a for a in case["attacks"] if a.get("uncertain")]
            metrics["excluded"] += len(uncertain)
            ignored.extend(uncertain)
            attacks = ordered(a for a in case["attacks"] if not a.get("uncertain"))
        else:
            attacks = _attacks([n for n in known if not n.get("legato")])
        _score_view(result, "attacks", attacks, ignored, list(map(_attacks, stages)), case)
    result["errors"].sort(key=lambda error: error["time"])
    return result


def pool(scores):
    """Micro-average from counts and individual matched offsets, including nested pools."""
    metrics = {k: sum(s["metrics"][k] for s in scores) for k in ("unplaced", "unplayable", "excluded")}
    result = dict(metrics=metrics, timing={}, errors=[], complete=any(s["complete"] for s in scores))
    for prefix in sorted({p for s in scores for p in s["timing"]}):
        eligible = [s for s in scores if prefix in s["timing"]]
        _measure(result, prefix, list(chain.from_iterable(s["timing"][prefix] for s in eligible)),
                 sum(s["metrics"][prefix + "_expected"] for s in eligible),
                 sum(s["metrics"][prefix + "_extra"] for s in eligible),
                 sum(s["metrics"][prefix + "_covered"] for s in eligible),
                 sum(s["metrics"][prefix + "_covered_hits"] for s in eligible))
    return result
