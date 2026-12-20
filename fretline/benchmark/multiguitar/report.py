"""Offline comparison and synchronized review for the multi-guitar benchmark."""
from html import escape
from pathlib import Path
from statistics import mean, median

from .. import replay
from ..scoring.notes import match
from fretline.tracks import standard


def timecode(t):
    return f"{int(t)//60}:{int(t)%60:02d}"


def db(value):
    return "—" if value is None else f"{value:.1f}"


def percent(value):
    return "—" if value is None else f"{value:.1%}"


def verified(score):
    if not score:
        return "Unlabeled"
    positions = ""
    if score["matched_positions"]:
        positions = f' · positions {score["exact_positions"]}/{score["matched_positions"]}'
    return f'{score["hits"]}/{score["references"]}{positions}'


def tab(tabs, notes, duration, guitar):
    tabs.append(replay.preview(notes, 0, duration, guitar.get("tuning", standard), guitar.get("capo", 0)))
    return len(tabs) - 1


def playback(files, tabs, start, length=1.4):
    buttons = []
    cue = f'data-pos="{start}" data-length="{length}"'
    for name, file in files.items():
        if file:
            url = escape(Path(file["path"]).as_uri())
            buttons.append(f'<button data-audio="{url}" {cue}>{escape(name)}</button>')
    for name, index in tabs.items():
        if index is not None:
            buttons.append(f'<button data-tab="{index}" {cue}>{name}</button>')
    return " ".join(buttons)


def fingerings(notes, window):
    cells = []
    for n in sorted(notes, key=lambda n: n["start"]):
        if window["start"] <= n["start"] < window["end"]:
            cells.append(f'{n["start"]:.2f}s {n["string"]}/{n["fret"]}')
    return " · ".join(cells) or "—"


def duet_summary(songs):
    """Always show coverage so unassigned takes cannot silently raise the mean."""
    def change(value):
        return f"{value:+.2f} dB"

    lines = ['<h2>Separation without stereo cues</h2>',
             '<p>Change in SI-SDR compares each assigned output with its own reference '
             'against the original mixture. Positive values mean closer audio. '
             'Tab agreement uses the isolated recording as a proxy. '
             'The other guitar column checks for shared notes or bleed.</p>',
             '<section><table><thead><tr><th>Method</th><th>Assigned</th><th>Improved</th>'
             '<th>Mean change</th><th>Median change</th><th>Tab agreement</th>'
             '<th>Other guitar</th></tr></thead>']
    for method in songs[0]["routes"]:
        if method == "mixture":
            continue
        gains, intended, other = [], [], []
        for song in songs:
            for i, row in enumerate(song["routes"][method]["rows"]):
                if row["output"]:
                    gains.append(row["improvement_db"])
                intended.append(row["agreement"]["f1"])
                reference = song["direct"][1-i]["notes"]
                hits = len(match(reference, row["notes"], 50, pitch=True))
                total = len(reference) + len(row["notes"])
                other.append(2 * hits / total if total else None)
        lines.append(f'<tr><th>{method.title()}</th><td>{len(gains)}/{len(intended)}</td>'
                     f'<td>{sum(g > 0 for g in gains)}</td>'
                     f'<td>{change(mean(gains)) if gains else "—"}</td>'
                     f'<td>{change(median(gains)) if gains else "—"}</td>'
                     f'<td>{percent(mean(intended) if None not in intended else None)}</td>'
                     f'<td>{percent(mean(other) if None not in other else None)}</td></tr>')
    return "".join(lines) + "</table></section>"


def guidance_summary(songs):
    items = [item for song in songs for item in song.get("guidance", [])]
    if not items:
        return ""
    keys = ["prior", "guided", "swapped"]
    if any("neutral" in item for item in items):
        keys.append("neutral")
    scores = [item["outside_db"] for item in items
              if all(item.get("outside_db", {}).get(k) is not None for k in keys)]
    count = sum(len(s["direct"]) for s in songs)
    if not scores:
        return "<p>No comparable audio outside the examples.</p>"
    improved = sum(row["guided"] > row["prior"] for row in scores)
    headers = "".join(f"<th>{k.title()}</th>" for k in keys)
    values = "".join(f'<td>{mean(row[k] for row in scores):.2f} dB</td>' for k in keys)
    return ('<h2>Does the example help elsewhere?</h2>'
            f'<p>Mean SI-SDR for {len(scores)} of {count} takes with comparable audio. '
            'This keeps each original assignment and excludes every example plus a quarter second '
            'on either side. Missing or silent comparisons are omitted here. '
            'The song scores below include missing takes.</p>'
            f'<section><table><thead><tr>{headers}<th>Improved over prior</th></tr></thead>'
            f'<tr>{values}<td>{improved}/{len(scores)}</td></tr></table></section>')


def examples(song):
    """Let reviewers audition the actual prompts and compare on the remaining audio."""
    rows = []
    columns = {"prior": "Before", "guided": "Guided", "swapped": "Swapped"}
    note = ""
    if any("neutral" in x for x in song["guidance"]):
        columns["neutral"] = "Neutral"
        note = " Neutral keeps the activity filter and uses a constant similarity of 0.5."
    for item in song["guidance"]:
        i = item["reference"]
        ref = song["direct"][i]["audio"] if i is not None else None
        name = escape(song["song"]["guitars"][i]["id"]) if ref else "Unassigned"
        label = escape(item["name"])
        clips = item["examples"]
        scores = item.get("outside_db", {})
        cells = "".join(f'<td>{db(scores.get(key))}</td>' for key in columns)
        details = []
        for q in clips:
            start, end = q["start"], q["end"]
            pitch = f' · {q["pitch_hz"]:.0f} Hz' if "pitch_hz" in q else ""
            files = {"Example": item["source"], "Reference": ref, "Guided": item["guided"]}
            details.append(f'<p>{start:.2f}–{end:.2f}s{pitch} · rank score {q["score"]:.2f} · '
                           f'example SI-SDR {db(q.get("sdr"))} dB<br>'
                           + playback(files, {}, start, end - start) + '</p>')
        status = f'{len(clips)} selected' if item.get("applied", bool(clips)) else "Unchanged"
        rows.append(f'<tr><th><details><summary>{label} · {status}</summary>{"".join(details)}</details>'
                    f'</th><td>{name}</td>{cells}</tr>')
    seconds = next((x["outside_seconds"] for x in song["guidance"] if "outside_seconds" in x), 0)
    return ('<h3>Automatically selected examples</h3>'
            '<p>Expand an output to listen. The rank score is a selection heuristic. '
            'Example SI-SDR checks how closely the clip matches the isolated take. '
            f'The columns compare SI-SDR in dB on the other {seconds:.1f} seconds, excluding all examples '
            'and 0.25 seconds on either side. Each output keeps its original assignment. '
            f'Swapped uses the competing example where available.{note}</p>'
            '<section><table><thead><tr><th>Output</th><th>Original take</th>'
            + "".join(f'<th>{label}</th>' for label in columns.values())
            + '</tr></thead>' + "".join(rows) + '</table></section>')


def write(run, out):
    tabs = []
    body = [f'<p>{run["subset"]} · {run["source"]} · Chords · Both · {replay.filter_name(run["filter"])}</p>',
            '<p>Verified counts are placed notes matched to reviewed pitch and onset labels within 50 ms. '
            'Agreement compares with the app’s own tab from the isolated recording. It can reproduce '
            'transcription mistakes. A dash indicates no measurement.</p>']
    overview = ['<section><table><thead><tr><th>Song</th><th>Method</th><th>Assigned</th>'
                '<th>Verified hits</th><th>Mean agreement</th><th>Lowest agreement</th></tr></thead>']
    body.append('<p>One output per take for the whole song. An assignment can still have poor isolation. '
                'Higher SI-SDR indicates closer audio. Overlap uses the median across five-second windows '
                'with multiple active takes. Switch flags mark changes in the dominant take. '
                'Expand a take for synced replay and frets.</p>')
    for song_index, song in enumerate(run["songs"]):
        guitars = song["song"]["guitars"]
        title = escape(song["song"].get("title", song["song"]["id"]))
        body.append(f'<h2>{title} · {timecode(song["duration"])} · {len(guitars)} takes</h2>')
        body.append(f'<p>{escape(song["song"]["provenance"])}</p>')
        if song.get("guidance"):
            body.append(examples(song))
        direct = song["direct"]
        originals = [tab(tabs, d["notes"], song["duration"], g) for g, d in zip(guitars, direct)]
        for route_index, (name, route) in enumerate(song["routes"].items()):
            rows = route["rows"]
            summary = route["summary"]
            anchor = f"song-{song_index}-{route_index}"
            hits = (f'{summary["verified_hits"]}/{summary["verified_notes"]}'
                    if summary["verified_notes"] else "Unlabeled")
            overview.append(f'<tr><th>{title}</th><td><a href="#{anchor}">{escape(name.title())}</a></td>'
                            f'<td>{summary["assigned"]}/{len(rows)}</td><td>{hits}</td>'
                            f'<td>{percent(summary["mean_agreement"])}</td>'
                            f'<td>{percent(summary["lowest_agreement"])}</td></tr>')
            body.append(f'<h3 id="{anchor}">{escape(name.title())} · {summary["assigned"]}/{len(rows)} assigned · '
                        f'{len(route["unused"])} unused outputs</h3>')
            if name in ("partition", "phrases"):
                source = "continuity" if name == "partition" else "guided"
                body.append('<p>Split parts only where two distinct tones each persist for ten seconds. '
                            f'Compare each new part with its {source} estimate using Unsplit. '
                            'An unchanged output keeps its original name.</p>')
            body.append(f'<p>Verified hits {hits} · '
                        f'Tab agreement F1 · mean {percent(summary["mean_agreement"])} · '
                        f'lowest {percent(summary["lowest_agreement"])}</p>')
            body.append('<section><table><thead><tr><th>Take</th><th>Output</th><th>SI-SDR dB</th>'
                        '<th>Overlap dB</th><th>Rest notes</th><th>Switch flags</th>'
                        '<th>Verified direct</th><th>Verified split</th><th>Agreement F1</th></tr></thead>')
            details = []
            for i, (guitar, row) in enumerate(zip(guitars, rows)):
                ref = direct[i]
                label = escape(guitar["id"])
                output = row["output"]
                target = escape(Path(output["path"]).stem) if output else "Missing"
                body.append(f'<tr><th>{label}</th><td>{target}</td><td>{db(row["sdr"])}</td>'
                            f'<td>{db(row["overlap_median_db"])}</td>'
                            f'<td>{row["rest_attacks"] if output else "—"}</td>'
                            f'<td>{row["switches"] if output else "—"}</td>'
                            f'<td>{verified(ref["verified"])}</td><td>{verified(row["verified"])}</td>'
                            f'<td>{percent(row["agreement"]["f1"])}</td></tr>')
                files = {"Mix": song["mix"], "Direct": ref["audio"], "Estimate": output}
                if name == "guided" and output:
                    guide = next(x for x in song["guidance"] if x["guided"]["path"] == output["path"])
                    files["Before"] = guide["prior"]
                    files["Swapped"] = guide["swapped"]
                    files["Neutral"] = guide.get("neutral")
                if name in ("partition", "phrases") and output:
                    for guide in song["guidance"]:
                        if target in (guide["name"] + "-1", guide["name"] + "-2"):
                            files["Unsplit"] = guide["prior" if name == "partition" else "guided"]
                synth = {"Direct tab": originals[i], "Split tab": tab(tabs, row["notes"], song["duration"], guitar)
                         if output else None}
                details.append(f'<details><summary>{label} · {target}</summary>')
                if "mix_sdr" in row:
                    details.append(f'<p>Original mix SI-SDR {db(row["mix_sdr"])} dB · '
                                   f'Change after separation {db(row["improvement_db"])} dB</p>')
                details.append(f'<p>Output energy during rests {percent(row["rest_energy_fraction"])} · '
                               f'Non-silent overlap windows {row["audible_overlap_windows"]}/{row["overlap_windows"]} · '
                               f'Dominant during {row["dominant_windows"]}/{row["active_windows"]} active windows · '
                               f'Tuning {escape(str(guitar.get("tuning", standard)))} · Capo {guitar.get("capo", 0)}</p>')
                if row["verified"]:
                    v = row["verified"]
                    details.append(f'<p>Complete intervals only · {v["covered"]} labeled · '
                                   f'{v["extra"] if v["extra"] is not None else "—"} extra · F1 {percent(v["f1"])}</p>')
                    points = guitar["labels"]["notes"]
                    pairs = match(points, row["notes"], 50, pitch=True)
                    for point_index, point in enumerate(points):
                        t = point["start"]
                        hit = point_index in pairs
                        details.append(f'<div>{t:.2f}s · MIDI {point["pitch"]} · {"Hit" if hit else "Miss"} '
                                       + playback(files, synth, max(0, t - .35)) + '</div>')
                details.append('<p>Open a time for string/fret pairs in attack order. Other outputs '
                               'are listening clues only and never replace the assigned estimate.</p>')
                details.append('<table><thead><tr><th>Song time</th><th>Active takes</th><th>SI-SDR</th>'
                               '<th>Dominant take</th><th>Verified</th><th>Agreement F1</th><th>Replay</th></tr></thead>')
                for k, w in enumerate(row["windows"]):
                    best = w["dominant"]
                    other = escape(guitars[best]["id"]) if best is not None else "—"
                    hits = "—"
                    if row["verified"]:
                        v = row["verified"]["windows"][k]
                        if v["hits"] + v["missed"]:
                            hits = f'{v["hits"]}/{v["hits"] + v["missed"]}'
                    status = "" if w["active"] else " · rest"
                    style = ' class="regressed"' if w["switch"] else ""
                    a = row["agreement"]["windows"][k]
                    total = 2*a["hits"] + a["missed"] + a["extra"]
                    agreement = percent(2*a["hits"]/total if total else None)
                    clips = files.copy()
                    if w["alternative"]:
                        alt = w["alternative"]
                        key = Path(alt["audio"]["path"]).stem
                        clips[f'Other · {key} ({db(alt["sdr"])} dB)'] = alt["audio"]
                    buttons = playback(clips, synth, w["start"], w["end"] - w["start"])
                    details.append(f'<tr{style}><th><details><summary>{timecode(w["start"])}{status}</summary>'
                                   f'<p>Direct · {fingerings(ref["notes"], w)}</p>'
                                   f'<p>Split · {fingerings(row["notes"], w)}</p></details></th>'
                                   f'<td>{w["simultaneous"]}</td><td>{db(w["sdr"])}</td><td>{other}</td>'
                                   f'<td>{hits}</td><td>{agreement}</td><td>{buttons}</td></tr>')
                details.append('</table></details>')
            body.append('</table></section>')
            body.extend(details)
    overview.append('</table></section>')
    overview.insert(0, guidance_summary(run["songs"]))
    if run["source"] == "mono duet":
        overview.insert(0, duet_summary(run["songs"]))
    body[2:2] = overview
    (out / "index.html").write_text(replay.page("Guitar parts across a song", body, tabs), encoding="utf-8")
