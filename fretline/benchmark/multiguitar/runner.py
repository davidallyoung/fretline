"""Score whole-song electric guitar separation and placed tabs on a shared clock."""
from hashlib import file_digest
import json
from pathlib import Path

import soundfile as sf

from fretline.audio import SR
from fretline.separation import mega, pipeline, spatial
from fretline.tablature.fingering import assign
from fretline.tracks import standard
from fretline.transcription.detection import detect
from fretline.separation.parts import continuity, phrases, sections, templates
from . import duet, examples, guidance, harmonic, metrics
from ..environment import environment


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def validate(song, duration):
    if not song.get("provenance") or not 0 < duration <= 600:
        raise ValueError("Specify provenance and a recording up to ten minutes long")
    guitars = song["guitars"]
    if len(guitars) < 2 or len({g["id"] for g in guitars}) != len(guitars):
        raise ValueError("Supply at least two separately named guitar references")
    if len({g["audio"] for g in guitars}) != len(guitars):
        raise ValueError("Use a distinct recording for each guitar")
    for guitar in guitars:
        tuning, capo = guitar.get("tuning", standard), guitar.get("capo", 0)
        if (len(tuning) != 6 or any(type(p) is not int or not 28 <= p <= 75 for p in tuning)
                or type(capo) is not int or not 0 <= capo <= 12):
            raise ValueError("Invalid guitar tuning or capo")
        if "labels" not in guitar:
            continue
        labels = guitar["labels"]
        if (labels.get("verified") is not True or not labels.get("provenance")
                or labels.get("precision_ms") not in (10, 20, 50)):
            raise ValueError("Use verified labels with provenance and precision up to 50 ms")
        if any(not 0 <= start < end <= duration for start, end in labels.get("complete", [])):
            raise ValueError("Invalid complete interval")
        if not labels["notes"] and not labels.get("complete"):
            raise ValueError("Specify notes or a fully labeled interval")
        for n in labels["notes"]:
            if (not 0 <= n["start"] < duration or type(n["pitch"]) is not int
                    or not 0 <= n["pitch"] <= 127):
                raise ValueError("Invalid reference note")
            if "string" in n or "fret" in n:
                if (type(n.get("string")) is not int or not 1 <= n["string"] <= 6
                        or type(n.get("fret")) is not int or not 0 <= n["fret"] <= 24 - capo
                        or tuning[6 - n["string"]] + capo + n["fret"] != n["pitch"]):
                    raise ValueError("Inconsistent reference fingering")


def outputs(mix, folder, cached, external):
    if external is not None:
        if not external.is_dir():
            raise FileNotFoundError(external)
        return {"external": sorted(external.glob("*.wav"))}
    stems = cached or (folder / "mega")
    if cached is None:
        stems.mkdir()
        pipeline.separate(mix, stems, lambda *_: None)
        (stems / "mix.sha256").write_text(digest(mix), encoding="ascii")
    elif (stems / "mix.sha256").read_text(encoding="ascii").strip() != digest(mix):
        raise ValueError("Cached separation belongs to a different mix")
    electric = stems / "electric-guitar.wav"
    positions = [stems / f"{part}.wav" for part in spatial.PARTS]
    routes = {"combined": [], "spatial": [], "duet": []}
    if electric.exists():
        routes["combined"] = [electric]
        routes["spatial"] = [p for p in positions if p.exists()]
        routes["duet"] = duet.render(sf.read(electric, dtype="float32")[0], folder / "duet")
    return routes


def evaluate(song, base, routes, threshold):
    mix = base / song["mix"]
    info = sf.info(mix)
    if info.channels != 2 or info.samplerate != SR or not 0 < info.duration <= 600:
        raise ValueError("Expected a stereo 44.1 kHz mix up to ten minutes long")
    validate(song, info.duration)
    guitars = song["guitars"]
    references = [base / g["audio"] for g in guitars]
    candidates = list(dict.fromkeys(path for paths in routes.values() for path in paths))
    scores, local, power, correlations = metrics.similarities(references + candidates, info.frames, len(guitars))
    paths = [mix] + references + candidates
    files = {p: dict(path=str(p.resolve()), sha256=digest(p)) for p in paths}
    if len({files[p]["sha256"] for p in references}) < len(references):
        raise ValueError("Duplicate guitar references")
    events = {}

    def tab(path, guitar):
        if path is None:
            return []
        if path not in events:
            events[path] = detect(path, "both", lambda _: None, "chords", part="electric-guitar")
        notes = [n for n in events[path] if n["confidence"] >= threshold]
        result = assign(notes, guitar.get("tuning", standard), guitar.get("capo", 0),
                        timed=True, lead=True)
        return [n for group in result["groups"] for n in group["notes"]]

    def verified(guitar, observed):
        if "labels" in guitar:
            labels = guitar["labels"]
            return metrics.compare_notes(labels["notes"], observed, info.duration, labels.get("complete", []))

    direct = []
    for path, guitar in zip(references, guitars):
        placed = tab(path, guitar)
        direct.append(dict(audio=files[path], notes=placed, verified=verified(guitar, placed)))
    results = {}
    for name, paths in routes.items():
        columns = metrics.distinct_columns([candidates.index(p) for p in paths], correlations)
        mapping = metrics.assign_outputs(scores[:, columns])
        rows = []
        for i, guitar in enumerate(guitars):
            j = columns[mapping[i]] if i in mapping else None
            path = candidates[j] if j is not None else None
            observed = tab(path, guitar)
            comparison = metrics.compare_notes(direct[i]["notes"], observed, info.duration, [[0, info.duration]])
            diagnostics = metrics.diagnose(i, j, scores, local, power, info.duration, observed, columns)
            for k, window in enumerate(diagnostics["windows"]):
                other = window["alternative"]
                if other is not None:
                    window["alternative"] = dict(audio=files[candidates[other]],
                                                 sdr=metrics.sdr(local[k, i, other]))
            rows.append(dict(output=files.get(path), notes=observed, agreement=comparison,
                             verified=verified(guitar, observed), **diagnostics))
        used = {candidates[columns[k]] for k in mapping.values()}
        unused = [files[p] for p in paths if p not in used]
        results[name] = dict(rows=rows, unused=unused, summary=metrics.summarize(rows))
    if "mixture" in routes:
        # The mix is an individual baseline for each reference even though
        # the assignment can allocate it to only one guitar.
        for route in results.values():
            for i, row in enumerate(route["rows"]):
                row["mix_sdr"] = metrics.sdr(scores[i, candidates.index(mix)])
                row["improvement_db"] = row["sdr"] - row["mix_sdr"] if row["output"] else None
    return dict(song=song, duration=info.duration, mix=files[mix], direct=direct, routes=results)


def run(manifest, out, *, cached=None, external=None, threshold=.5, subset="dev", mono_duet=False,
        guided=False):
    if guided and not (cached or mono_duet):
        raise ValueError("Audio guidance needs a cached separation or a mono duet")
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    songs = data["songs"]
    if data["version"] != 1 or len({s["id"] for s in songs}) != len(songs):
        raise ValueError("Expected version 1 with unique song IDs")
    if not any(s["split"] == subset for s in songs):
        raise ValueError("No songs in selected split")
    out.mkdir(parents=True)
    run = dict(environment=environment(), manifest_sha256=digest(manifest), filter=threshold,
               subset=subset, source="external" if external else "cached" if cached else "fresh",
               songs=[])
    run["benchmark_sha256"] = {p.name: digest(p) for p in (
        Path(__file__), Path(metrics.__file__), Path(duet.__file__))}
    if mono_duet:
        run["source"] = "mono duet"
        run["benchmark_sha256"]["harmonic.py"] = digest(Path(harmonic.__file__))
    if guided:
        modules = (examples, guidance) if mono_duet else (guidance, sections, continuity, templates, phrases)
        for module in modules:
            run["benchmark_sha256"][Path(module.__file__).name] = digest(Path(module.__file__))
    for song in songs:
        key = song["id"]
        if not key or not all(c.isalnum() or c in "-_" for c in key):
            raise ValueError("Invalid song ID")
        if song["split"] != subset:
            continue
        print(f"Scoring {key}", flush=True)
        folder = out / key
        folder.mkdir()
        mix = manifest.parent / song["mix"]
        info = sf.info(mix)
        if info.channels != 2 or info.samplerate != SR:
            raise ValueError("Expected a stereo 44.1 kHz mix")
        validate(song, info.duration)
        guides = {} if guided else None
        if mono_duet:
            if len(song["guitars"]) != 2:
                raise ValueError("Mono duets require two reference takes")
            routes = harmonic.outputs(mix, folder, guides=guides)
        elif guided:
            stems = cached / key / "mega"
            if (stems / "mix.sha256").read_text(encoding="ascii").strip() != digest(mix):
                raise ValueError("Cached separation belongs to a different mix")
            routes = templates.outputs(stems, folder, guides)
            routes.update(phrases.split(routes["guided"], folder / "phrases", guides))
            run["source"] = "guided from cached Mega"
        else:
            routes = outputs(mix, folder, cached / key / "mega" if cached else None,
                             external / key if external else None)
        result = evaluate(song, manifest.parent, routes, threshold)
        if guided:
            guidance.audit(result, guides, "harmonic" if mono_duet else "continuity", digest)
        run["songs"].append(result)
        (folder / "results.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    (out / "run.json").write_text(json.dumps(run, allow_nan=False), encoding="utf-8")
    return run
