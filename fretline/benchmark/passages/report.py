"""Local review page with timestamped replay and a separate aggregate export."""
from html import escape
import json
import os
from pathlib import Path
from urllib.parse import quote

from ..replay import filter_name, page, preview as tab_preview
from .compare import compare, index


def filters(run):
    return ", ".join(filter_name(v) for v in sorted({c["settings"]["filter"] for c in run["cases"]}))


def comparison_context(first, second):
    a, b = first["environment"], second["environment"]
    if a["pipeline"] != b["pipeline"]:
        return "Code comparison", "The production code differs between runs.", ("Baseline", "Candidate")
    if a != b:
        return "Run comparison", "The production code matches. The recorded environments differ.", ("Run 1", "Run 2")
    left, right = index(first), index(second)
    same_inputs = left.keys() == right.keys() and all(
        left[k]["identity"] == right[k]["identity"] and left[k]["hashes"] == right[k]["hashes"]
        and left[k]["rows"].keys() == right[k]["rows"].keys()
        and all((left[k]["rows"][r].get("reason") == "separation_disabled") ==
                (right[k]["rows"][r].get("reason") == "separation_disabled") for r in left[k]["rows"])
        for k in left)
    if not same_inputs:
        return "Run comparison", "Same app code. The inputs or coverage differ.", ("Run 1", "Run 2")
    if any(left[k]["settings"] != right[k]["settings"] for k in left):
        names = filters(first), filters(second)
        if names[0] != names[1] and not any("," in name for name in names):
            return "Note filter experiment", "Same app and recordings. Only the note filter changed.", names
        return "Note filter experiment", "Same app. Filter settings vary by passage.", ("Run 1", "Run 2")
    return "Repeatability check", "Same app, recordings and settings. Differences show run-to-run variation.", ("Run 1", "Run 2")


def route_name(route):
    return {"direct/chords": "Chords · Direct guitar", "direct/melody": "Single line · Direct guitar",
            "separated/chords": "Chords · Extracted guitar", "separated/melody": "Single line · Extracted guitar",
            "mix": "Tempo and key", "sources": "Stem quality", "clicks": "Click playback"}[route]


def fmt(value):
    if value is None:
        return "–"
    if 0 < abs(value) < .0001:
        return f"{value:.2g}"
    return f"{value:.4f}".rstrip("0").rstrip(".")


def table(metrics, columns, *, repeat=False):
    rows = []
    for key, m in metrics.items():
        verdict = m["verdict"] or ""
        if repeat and verdict in ("improved", "regressed"):
            verdict = "outside range"
        band = " – ".join(map(fmt, m.get("range", [])))
        description = {"improved": "better", "regressed": "worse"}.get(verdict, verdict)
        rows.append(f'<tr class="{verdict}"><th>{escape(key)}</th><td>{m["n"]}</td>'
                    f'<td>{fmt(m["before"])}</td><td>{fmt(m["after"])}</td>'
                    f'<td>{fmt(m["delta"])}</td><td>{band}</td><td>{description}</td></tr>')
    if not rows:
        return "<p>No labels for this analysis.</p>"
    return (f'<table><tr><th>Measure</th><th>Clips</th><th>{columns[0]}</th><th>{columns[1]}</th>'
            '<th>Difference</th><th>Reference range</th><th>Review</th></tr>' + "".join(rows) + "</table>")


def player(path, case, route, time, out, tab_index, labels):
    folder = path / case["folder"]
    file = case["settings"]["stem"] + ".wav"
    pos = max(0, time - case["start"] - .35)
    tracks = [("Direct", folder / file)]
    if route.startswith("separated/"):
        tracks += [("Mix", folder / "mix.wav"), ("Extracted", folder / "mega" / file)]
    buttons = []
    for name, wav in tracks:
        try:
            src = quote(Path(os.path.relpath(wav, out)).as_posix())
        except ValueError:  # Different Windows drives.
            src = wav.resolve().as_uri()
        buttons.append(f'<button data-audio="{src}" data-pos="{pos}">{name}</button>')
    for i, label in enumerate(labels):
        buttons.append(f'<button data-tab="{tab_index+i}" data-pos="{pos}">{label}</button>')
    return " ".join(buttons)


def preview(case, route):
    settings = case["settings"]
    groups = case["rows"][route]["tab"]["groups"]
    return tab_preview((n for group in groups for n in group["notes"]), case["start"], case["end"],
                       settings["tuning"], settings["capo"])


def event(note):
    if isinstance(note, list):
        return ", ".join(map(event, note))
    if not note:
        return "–"
    return f'{note.get("pitch", "attack")} @ {note["start"]:.3f}s'


def counts(cases, view):
    """Count only fully labeled intervals so hits, misses and extras cover the same music."""
    rows = []
    prefix = view + "_50ms_"
    for route in ("direct/chords", "direct/melody", "separated/chords", "separated/melody"):
        entries = [c["rows"].get(route, {}) for c in cases]
        metrics = [r["metrics"] for r in entries if r.get("complete") and prefix + "covered" in r["metrics"]]
        if not metrics:
            continue
        expected, hits, extra = (sum(m[prefix + k] for m in metrics)
                                 for k in ("covered", "covered_hits", "extra"))
        precision = f"{hits / (hits + extra):.1%}" if hits + extra else "–"
        recall = f"{hits / expected:.1%}" if expected else "–"
        rows.append(f'<tr><th>{route_name(route)}</th><td>{len(metrics)}</td><td>{hits} of {expected}</td>'
                    f'<td>{expected - hits}</td><td>{extra}</td><td>{precision}</td><td>{recall}</td></tr>')
    if not rows:
        return "<p>No fully labeled intervals for this measure.</p>"
    return ("<section><table><thead><tr><th>Mode and audio</th><th>Clips</th><th>Found</th>"
            "<th>Missed</th><th>Extra</th><th>Precision</th><th>Recall</th></tr></thead>" + "".join(rows) + "</table></section>")


def note_coverage(cases):
    """Explain each recording's eligibility once, regardless of detector count."""
    groups = {}
    for case in cases:
        row = next((r for k, r in case["rows"].items() if k.startswith("direct/") and r["status"] == "ok"), None)
        if not row:
            label = "unavailable"
        elif "notes_50ms_expected" in row["metrics"]:
            label = "with fully labeled intervals" if row["complete"] else "with partial pitch labels"
        elif "attacks_50ms_expected" in row["metrics"]:
            label = "with rhythm labels only"
        else:
            label = "for listening only"
        groups[label] = groups.get(label, 0) + 1
    return " · ".join(f"{n} {label}" for label, n in groups.items())


def single(run, path, out):
    """Review one saved capture directly against its reference labels."""
    env = run["environment"]
    cases = run["cases"]
    parts = [f'<p>One run · {len(cases)} passages · Note filter <b>{filters(run)}</b></p>',
             f'<p>{note_coverage(cases)}</p>',
             '<h2>Did we get the notes right?</h2>',
             '<p>A match needs the correct pitch and octave within 50 ms of the labeled note. '
             'Precision measures how many written notes were correct. Recall measures how many reference notes we found.</p>',
             counts(cases, "notes")]
    stems = sorted({c["settings"]["stem"] for c in cases})
    if len(stems) > 1:
        parts.append('<details><summary>Note scores by instrument</summary>')
        for stem in stems:
            parts.append(f'<h3>{escape(stem.replace("-", " ").capitalize())}</h3>')
            parts.append(counts([c for c in cases if c["settings"]["stem"] == stem], "notes"))
        parts.append('</details>')
    for role, name in (("solo", "Solos"), ("comp", "Accompaniment")):
        selected = [c for c in cases if c["tags"].get("technique") == role
                    and any(r.get("complete") and "notes_50ms_covered" in r["metrics"]
                            for r in c["rows"].values())]
        if selected:
            unit = "passage" if len(selected) == 1 else "passages"
            parts.append(f'<details><summary>{name} · {len(selected)} {unit}</summary>'
                         + counts(selected, "notes") + '</details>')
    parts.extend(['<h2>Did we get the rhythm right?</h2>',
             '<p>Each strum counts as one attack, regardless of pitch. The same 50 ms window applies.</p>',
             counts(cases, "attacks"),
             '<p>These tables count only fully labeled intervals. Partial labels appear below. '
             'Direct guitar uses the original recording. Extracted guitar uses the stem separated from the mix.</p>'])
    tabs, issues, passages, other = [], [], [], []
    for key, case in index(run).items():
        for route, row in case["rows"].items():
            name = route_name(route)
            if key is not None:
                name = escape(key) + " · " + name
            if row["status"] != "ok":
                issues.append(f'<p>{name} · {row["status"]} · {escape(row["reason"].replace("_", " "))}</p>')
                continue
            metrics = row["metrics"]
            if not metrics:
                continue
            values = "".join(f'<tr><th>{escape(k.replace("_", " "))}</th><td>{fmt(v)}</td></tr>'
                             for k, v in sorted(metrics.items()))
            if "tab" not in row:
                other.append(f'<details><summary>{name}</summary><table>{values}</table></details>')
                continue
            tab_index = len(tabs)
            tabs.append(preview(case, route))
            def replay(t):
                return player(path, case, route, t, out, tab_index, ["Generated tab"])
            view = next((v for v in ("notes", "attacks") if v + "_50ms_expected" in metrics), None)
            summary = "Listening only"
            if view:
                prefix = view + "_50ms_"
                summary = f'{metrics[prefix+"matched"]} of {metrics[prefix+"expected"]} labeled {view} found'
                if not row["complete"]:
                    summary += " · Partial labels"
            passages.append(f'<details><summary>{name} · {summary}</summary>'
                            f'<p>{filter_name(case["settings"]["filter"])} · {metrics["unplaced"]} unplaced notes · '
                            f'{metrics["unplayable"]} unplayable shapes</p>{replay(case["start"])}')
            for e in row["errors"]:
                passages.append(f'<p>{e["time"]:.3f}s · {e["kind"]} {e["view"]} · {e["stage"]} · '
                                f'expected {escape(event(e["expected"]))} · observed {escape(event(e["observed"]))} '
                                f'{replay(e["time"])}</p>')
            passages.append(f'<details><summary>All measures</summary><table>{values}</table></details></details>')
    if issues:
        parts.append(f'<details open><summary>Failed or skipped checks ({len(issues)})</summary>'
                     + "".join(issues) + "</details>")
    if passages:
        parts.extend(["<h2>Listen to each passage</h2>", *passages])
    if other:
        parts.extend(["<h2>Other checks</h2>", *other])
    parts.append(f'<p>Revision {escape(str(env["revision"])[:10])} · {escape(env["melody_and_separation_device"])}</p>')
    return page("Tab quality", parts, tabs)


def review(report, paths, runs, out):
    title, explanation, labels = comparison_context(*runs)
    repeat = title == "Repeatability check"
    parts = [f"<p>{explanation}</p>"]
    tabs = []
    add = parts.append
    tab_labels = [label + " tab" for label in labels]
    add('<nav>View one run &nbsp; ' + ' &nbsp; · &nbsp; '.join(
        f'<a href="run-{i}.html">{label}</a>' for i, label in enumerate(labels, 1)) + '</nav>')
    add('<details><summary>Run details</summary>')
    for name, run in zip(labels, runs):
        env = run["environment"]
        add(f'<p>{name} · revision {escape(str(env["revision"])[:10])} · code {env["pipeline"][:10]} · '
            f'{escape(env["melody_and_separation_device"])} · {filters(run)}</p>')
    add(f'<p>Additional reference runs · {report["repeats"]}. Flags identify values outside the observed range. '
        'No significance test. Bias uses absolute magnitude for review.</p></details>')
    if report["coverage"]:
        add(f'<h2>Coverage · {len(report["coverage"])} excluded comparisons</h2>')
    for skip in report["coverage"]:
        status = " · ".join(f'{side} {r or s}' for side, r, s in zip(
            [*labels, *(f"repeat {i+1}" for i in range(report["repeats"]))],
            skip["reasons"], skip["states"]))
        add(f'<p>{escape(str(skip["id"]))} · {skip["route"]} · {skip["reason"]} · {escape(status)}</p>')
    add("<h2>Tab scores</h2>")
    add(f"<p>Notes require the correct pitch and octave within 50 ms. Attacks check rhythm alone. "
        f"F1 balances missed and extra events. Higher is better. Differences show {labels[1]} minus {labels[0]}.</p>")
    def paired(metrics):
        return table(metrics, labels, repeat=repeat)
    add("<section>" + paired({f'{route_name(r)} · {k.split("_")[0]} F1': v for r, group in report["overall"].items()
                             for k, v in group["metrics"].items() if k in ("notes_50ms_f1", "attacks_50ms_f1")})
        + "</section>")
    if not repeat:
        add(f"<h2>Where {labels[1]} scored worse</h2>")
        worst = report["largest_regressions"]
        for key, m in worst.items():
            add(f'<div>{escape(key)} · {escape(str(m["id"] or "Playback"))} · {route_name(m["route"])} · '
                f'{fmt(m["before"])} → {fmt(m["after"])}</div>')
        if not worst:
            add("<p>No flags.</p>" if report["repeats"] else "<p>Add a reference rerun to flag changes.</p>")
    add("<h2>Matched passages</h2>")
    for route, group in report["overall"].items():
        add(f'<details><summary>{route_name(route)} · {group["cases"]} clips</summary>{paired(group["metrics"])}</details>')
    add("<h2>Review passages</h2>")
    lookup = list(map(index, runs))
    for row in sorted(report["passages"], key=lambda r: r["metrics"].get("notes_50ms_f1", {}).get("delta") or 0):
        key, route = row["id"], row["route"]
        names = [filter_name(s["filter"]) for s in row["settings"] if "filter" in s]
        label = f' · {" → ".join(dict.fromkeys(names))}' if "/" in route else ""
        add(f'<details><summary>{escape(str(key or "Playback"))} · {route_name(route)}{label}</summary>')
        tab_index = len(tabs)
        if "errors" in row:
            tabs.extend(preview(side[key], route) for side in lookup)
            add(player(paths[1], lookup[1][key], route, lookup[1][key]["start"], out, tab_index, tab_labels))
        for e in sorted(row.get("errors", []), key=lambda e: e["change"] != "new"):
            side = int(e["change"] != "resolved")
            buttons = player(paths[side], lookup[side][key], route, e["time"], out, tab_index, tab_labels)
            where = "Both runs" if e["change"] == "persistent" else labels[side]
            add(f'<p>{e["time"]:.3f}s · {where} · {e["view"]} {e["kind"]} · {e["stage"]} · '
                f'expected {escape(event(e["expected"]))} · observed {escape(event(e["observed"]))} {buttons}</p>')
        add(paired(row["metrics"]) + "</details>")
    add("<h2>Separation cost and repeated picks</h2>")
    for side, cases in zip(labels, report["diagnostics"]):
        for key, case in cases.items():
            for e in case["detector_disagreement"]:
                add(f'<p>{side} · {escape(key)} · {e["route"]} · {e["time"]:.3f}s · '
                    f'repeat MIDI {e["pitch"]} missed by {e["missed_by"]}</p>')
            for det, group in case["separation"].items():
                add(f'<details><summary>{side} · {escape(key)} · {det}</summary>')
                for error in group["errors"]:
                    if error["change"] == "new":
                        add(f'<p>Only after separation · {error["time"]:.3f}s · {error["stage"]} · '
                            f'{error["view"]} {error["kind"]} · expected {escape(event(error["expected"]))} · '
                            f'observed {escape(event(error["observed"]))}</p>')
                add(table(group["metrics"], ("Direct", "Separated")) + "</details>")
    add("<h2>By song, split and playing conditions</h2>")
    for row in report["breakdown"]:
        add(f'<details><summary>{row["axis"]} · {escape(row["label"])} · {row["route"]}</summary>'
            + paired(row["metrics"]) + "</details>")
    return page(title, parts, tabs)


def write(paths, out):
    if len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Use independent captures for baseline, candidate and repeats")
    runs = [json.loads((p / "run.json").read_text(encoding="utf-8")) for p in paths]
    report = compare(runs[0], runs[1], runs[2:])
    page = review(report, paths[:2], runs[:2], out)
    out.mkdir(parents=True, exist_ok=False)
    (out / "index.html").write_text(page, encoding="utf-8")
    for i, (run, path) in enumerate(zip(runs[:2], paths), 1):
        (out / f"run-{i}.html").write_text(single(run, path, out), encoding="utf-8")
    for name, data in (("comparison", report), ("aggregate", {
            k: report[k] for k in ("version", "overall", "issues", "excluded", "repeats")})):
        (out / (name + ".json")).write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    return report
