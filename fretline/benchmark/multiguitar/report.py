"""Offline comparison and synchronized review for the multi-guitar benchmark."""
from html import escape
from pathlib import Path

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
                synth = {"Direct tab": originals[i], "Split tab": tab(tabs, row["notes"], song["duration"], guitar)
                         if output else None}
                details.append(f'<details><summary>{label} · {target}</summary>')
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
    body[2:2] = overview
    (out / "index.html").write_text(replay.page("Guitar parts across a song", body, tabs), encoding="utf-8")
