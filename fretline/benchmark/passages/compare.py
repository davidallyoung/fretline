"""Paired comparisons. A missing or changed observation never becomes a zero."""
from collections import Counter, defaultdict
from statistics import mean

from ..scoring import auxiliary, notes


def direction(name):
    if name in ("unplaced", "unplayable"):
        return "lower"
    if name.endswith(("_precision", "_recall")):
        return "higher"
    return auxiliary.direction(name)


def delta(name, before, after, repeats):
    result = dict(before=before, after=after, delta=None, verdict=None)
    if before is None or after is None:
        return result
    result["delta"] = after - before
    if not repeats or None in repeats:
        return result
    rule = direction(name)
    if not rule:
        return result
    transform = abs if rule == "zero" else lambda v: v
    band = list(map(transform, [before, *repeats]))
    result["range"] = [min(band), max(band)]
    value = transform(after)
    if min(band) <= value <= max(band):
        result["verdict"] = "within range"
    elif (value > max(band)) == (rule == "higher"):
        result["verdict"] = "improved"
    else:
        result["verdict"] = "regressed"
    return result


def summarize(group):
    # Transpose a list of paired observations into one list per run.
    sides = list(zip(*group))
    if "timing" in sides[0][0]:
        metrics = [notes.pool(side)["metrics"] for side in sides]
        counts = Counter()
        for row in sides[0]:
            for k in row["metrics"]:
                if k.endswith(("_precision", "_f1")):
                    if not row["complete"]:
                        continue
                counts[k] += 1
    else:
        # For non-tab means use identical support even if a system abstained.
        metrics = [dict() for _ in sides]
        counts = Counter()
        for key in {k for rows in group for row in rows for k in row["metrics"]}:
            values = [[row["metrics"].get(key) for row in rows] for rows in group]
            pairs = [v for v in values if None not in v]
            counts[key] = len(pairs)
            for i, output in enumerate(metrics):
                if len(group) == 1:
                    output[key] = values[0][i]
                else:
                    output[key] = mean(v[i] for v in pairs) if pairs else None
    changes = {key: dict(n=counts[key], **delta(key, metrics[0].get(key), metrics[1].get(key),
                                                [m.get(key) for m in metrics[2:]]))
               for key in sorted(set().union(*metrics))}
    return dict(cases=len(group), metrics=changes)


def error_id(error):
    return (error["view"], error["kind"], error["time"], str(error["expected"] or error["observed"]))


def traces(before, after):
    previous = {error_id(e) for e in before["errors"]}
    current = {error_id(e) for e in after["errors"]}
    return [dict(e, change="persistent" if error_id(e) in previous else "new")
            for e in after["errors"]] + [
                dict(e, change="resolved") for e in before["errors"] if error_id(e) not in current]


def diagnostics(case):
    rows = case["rows"]
    result = dict(detector_disagreement=[], separation={})
    for route in ("direct", "separated"):
        melody, chords = [rows.get(f"{route}/{name}", {}) for name in ("melody", "chords")]
        if "errors" in melody and "errors" in chords:
            def repeats(row):
                return {(e["time"], e["expected"]["pitch"]) for e in row["errors"]
                        if e.get("repeat") and e["kind"] == "missing"}
            a, b = repeats(melody), repeats(chords)
            for t, pitch in sorted(a ^ b):
                result["detector_disagreement"].append(dict(
                    route=route, time=t, pitch=pitch, missed_by="melody" if (t, pitch) in a else "chords"))
    for detector in ("melody", "chords"):
        direct, separated = [rows.get(f"{route}/{detector}", {}) for route in ("direct", "separated")]
        if "errors" in direct and "errors" in separated:
            result["separation"][detector] = dict(
                **summarize([(direct, separated)]), errors=traces(direct, separated))
    return result


def index(run):
    cases = {case["id"]: case for case in run["cases"]}
    if "clicks" in run:
        cases[None] = dict(rows={"clicks": run["clicks"]}, identity="clicks-v1", hashes={},
                           settings={}, song="click test", tags={}, split="dev")
    return cases


def largest_regressions(passages):
    worst = {}
    for row in passages:
        for k, v in row["metrics"].items():
            if v["verdict"] == "regressed":
                size = abs(v["delta"])
                if direction(k) == "zero":
                    size = abs(v["after"]) - abs(v["before"])
                if k not in worst or size > worst[k]["size"]:
                    worst[k] = dict(size=size, id=row["id"], route=row["route"], **v)
    return worst


def compare(before, after, repeats):
    runs = [before, after, *repeats]
    if any(r["version"] != 1 or r["environment"]["scoring"] != before["environment"]["scoring"]
           for r in runs):
        raise ValueError("Scorer changed. Capture both sides with the same benchmark.")
    if any(r["environment"] != before["environment"] for r in repeats):
        raise ValueError("Variation requires unchanged baseline code, dependencies and device")
    indices = list(map(index, runs))
    groups = defaultdict(list)
    coverage, details, issues = [], [], Counter()
    for key in sorted(set().union(*indices), key=str):
        cases = [i.get(key) for i in indices]
        first = cases[0]
        routes = sorted({route for c in cases if c for route in c["rows"]})
        same = all(c and c["identity"] == first["identity"] and c["hashes"] == first["hashes"]
                   for c in cases)
        for route in routes:
            rows = [c["rows"].get(route) if c else None for c in cases]
            states = [r["status"] if r else "absent" for r in rows]
            reasons = [r.get("reason") if r else None for r in rows]
            if not same or any(s != "ok" for s in states):
                why = "coverage" if not all(cases) else "changed input" if not same else "unavailable"
                coverage.append(dict(id=key, route=route, reason=why, states=states, reasons=reasons))
                for i, state in enumerate(states):
                    if state != "ok":
                        side = ("baseline", "candidate")[i] if i < 2 else f"repeat-{i-1}"
                        issues[f"{side}/{route}/{state}/{reasons[i]}"] += 1
                continue
            if any(c["settings"] != first["settings"] for c in cases[2:]):
                raise ValueError("Baseline repeat settings changed")
            detail = dict(id=key, route=route, settings=[c["settings"] for c in cases[:2]],
                          **summarize([rows]))
            if "errors" in rows[0]:
                detail["errors"] = traces(*rows[:2])
            details.append(detail)
            groups["overall", "", route].append(rows)
            if key is not None:
                for axis, value in dict(song=first["song"], split=first["split"], **first["tags"]).items():
                    groups[axis, str(value), route].append(rows)
    totals = {route: summarize(rows) for (axis, _, route), rows in groups.items() if axis == "overall"}
    breakdown = [dict(axis=axis, label=label, route=route, **summarize(rows))
                 for (axis, label, route), rows in groups.items() if axis != "overall"]
    return dict(version=1, environments=[r["environment"] for r in runs], repeats=len(repeats),
                largest_regressions=largest_regressions(details), excluded=len(coverage),
                coverage=coverage, issues=dict(issues), overall=totals, breakdown=breakdown,
                passages=details, diagnostics=[{c["id"]: diagnostics(c) for c in r["cases"]}
                                               for r in runs[:2]])
