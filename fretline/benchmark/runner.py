"""Capture fresh production outputs, with an absolute decoded-song time base."""

from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory

import soundfile as sf
import torch

from fretline.audio import SR
from fretline.audio.io import decode
from fretline.paths import ROOT
from fretline.separation import mega
from fretline.tracks import Track

FILTERS = (0, .5, .6)
FACETS = ("technique", "tone", "tempo", "subdivision")


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def environment():
    from fretline.transcription.guitar import WEIGHTS

    try:
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                      stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        rev = None
    files = [*(ROOT / "fretline").rglob("*.py"), ROOT / "static/metronome.js"]
    hashes = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
              for p in files}
    hashes[WEIGHTS.relative_to(ROOT).as_posix()] = sha256(WEIGHTS.read_bytes()).hexdigest()
    return dict(revision=rev, python=platform.python_version(),
                pipeline=fingerprint({k: v for k, v in hashes.items() if "/benchmark/" not in k}),
                scoring=fingerprint({k: v for k, v in hashes.items()
                                     if k.startswith("fretline/benchmark/") and
                                     k.endswith(("/notes.py", "/auxiliary.py", "/clicks.py"))}),
                dependencies={p: version(p) for p in ("numpy", "scipy", "torch", "bs-roformer",
                                                       "basic-pitch", "torchcrepe", "onnxruntime", "imageio-ffmpeg")},
                chords="icassp_2022/nmp.onnx + Fretline guitar refiner CPU",
                melody="torchcrepe full", mega=mega.SHA256,
                melody_and_separation_device=torch.cuda.get_device_name() if torch.cuda.is_available() else "cpu")


def select(manifest, subset):
    if manifest["version"] != 1:
        raise ValueError("Unsupported manifest version")
    ids, splits, selected = set(), {}, []
    for c in manifest["cases"]:
        if any(not isinstance(c.get(k), str) or not c[k].strip() for k in
               ("id", "song", "performance", "audio", "provenance", "target")):
            raise ValueError("Each case needs identifiers, audio, provenance and a target")
        split = c["split"]
        if split not in ("dev", "holdout") or c["id"] in ids:
            raise ValueError("Use unique IDs and dev or holdout splits")
        ids.add(c["id"])
        for key in ("performance", "song"):
            if splits.setdefault((key, c[key]), split) != split:
                raise ValueError(f"{key} crosses evaluation splits")
        start, end = c["start"], c["end"]
        if not 0 <= start < end <= 600 or any(
                not start <= a < b <= end for a, b in c.get("complete", [])):
            raise ValueError("Invalid excerpt or complete interval")
        if any(not start <= e["start"] < end for k in ("notes", "attacks") for e in c.get(k, [])):
            raise ValueError("Events must use absolute times inside the excerpt")
        if ("notes" in c or "attacks" in c) and not 0 < c.get("precision_ms", 0) <= 50:
            raise ValueError("Set precision_ms to a supported label precision up to 50 ms")
        if any(type(n.get("pitch")) is not int or not 0 <= n["pitch"] <= 127 for n in c.get("notes", [])):
            raise ValueError("Note labels require integer MIDI pitches")
        if (c["filter"] not in FILTERS or c["channel"] not in ("both", "0", "1")
                or not c["detectors"] or not set(c["detectors"]) <= {"melody", "chords"}
                or len(set(c["detectors"])) != len(c["detectors"])
                or c["stem"] not in mega.STEMS or len(c["tuning"]) != 6
                or any(type(n) is not int or not 28 <= n <= 75 for n in c["tuning"])
                or type(c["capo"]) is not int or not 0 <= c["capo"] <= 12):
            raise ValueError("Use supported studio settings")
        if subset in ("all", split) or (subset == "quick" and split == "dev" and c.get("quick")):
            selected.append(c)
    if not selected:
        raise ValueError("No cases selected")
    return selected


def excerpt(source, destination, case):
    if not source.is_file():
        raise FileNotFoundError(source)
    with TemporaryDirectory(dir=destination.parent) as work:
        wav = Path(work) / "decoded.wav"
        decode(source, wav)
        first, last = (round(case[k] * SR) for k in ("start", "end"))
        data, rate = sf.read(wav, start=first, stop=last, dtype="int16")
        if len(data) != last - first:
            raise ValueError("Excerpt exceeds decoded audio")
        sf.write(destination, data, rate)
        return sha256(data.tobytes()).hexdigest()


def transcribe(case, path, detector):
    from .notes import score

    part, channel = case["stem"], case["channel"]
    track = Track("benchmark", path.parent)
    track.directory = path.parent
    assert path == track.part_path(part)
    tab = track.make_tab(part, channel, case["tuning"], case["capo"], lambda *_: None,
                         case["filter"], detector)
    raw = track.events[part, channel, detector]
    filtered = [n for n in raw if n["confidence"] >= case["filter"]]
    for group in tab["groups"]:
        group["time"] += case["start"]
    placed = [n for group in tab["groups"] for n in group["notes"]]
    for note in raw + placed + tab["unplaced"]:
        note["start"] += case["start"]
        note["end"] += case["start"]
    return dict(raw=raw, filtered=filtered, tab=tab, **score(case, raw, filtered, tab))


def capture(case, base, folder, separate):
    from . import auxiliary

    folder.mkdir()
    rows = {}
    audio = folder / (case["stem"] + ".wav")
    mix = folder / "mix.wav" if case.get("mix") else audio
    hashes = {}

    def attempt(key, fn):
        try:
            rows[key] = dict(status="ok", **fn())
        except Exception as exc:
            # Keep exception details on this machine. Do not publish paths or annotations.
            rows[key] = dict(status="failed", reason=type(exc).__name__, detail=str(exc))

    def tabs(route, path, problem=None):
        for detector in case["detectors"]:
            key = route + "/" + detector
            if problem:
                rows[key] = problem
            else:
                attempt(key, lambda: transcribe(case, path, detector))

    def read(key, path):
        try:
            hashes[key] = excerpt(base / case[key], path, case)
        except FileNotFoundError:
            return dict(status="skipped", reason="missing_dataset")
        except Exception as exc:
            return dict(status="failed", reason="decode", detail=str(exc))

    direct_error = read("audio", audio)
    tabs("direct", audio, direct_error)
    mix_error = read("mix", mix) if mix != audio else direct_error
    if mix_error:
        rows["mix"] = mix_error
    else:
        attempt("mix", lambda: auxiliary.analyze(case, mix))
    if mix != audio:
        problem = mix_error or direct_error
        if not separate:
            problem = dict(status="skipped", reason="separation_disabled")
        target = folder / "mega" / audio.name
        if not problem:
            cached = mega.WEIGHTS.is_file()
            try:
                names = mega.separate(mix, target.parent, lambda _: None)
                stems = {name: target.parent / (name + ".wav") for name in names}
            except Exception as exc:
                problem = dict(status="failed", reason="separation", detail=str(exc))
            else:
                attempt("sources", lambda: auxiliary.sources(case, audio, mix, stems))
                if case["stem"] not in stems:
                    problem = dict(status="failed", reason="missing_target")
                    rows["sources"].update(problem)
        if "sources" not in rows:
            rows["sources"] = problem
        tabs("separated", target, problem)
        if separate and not (mix_error or direct_error):
            rows["sources"]["weights_cached"] = cached

    settings = {k: case[k] for k in ("channel", "filter", "tuning", "capo", "stem", "target")}
    reference = {k: v for k, v in case.items() if k not in ("audio", "mix", "filter", "detectors", "quick")}
    return dict(id=case["id"], song=case["song"], split=case["split"], start=case["start"], end=case["end"],
                tags={k: case[k] for k in FACETS if k in case}, provenance=case["provenance"],
                identity=fingerprint(reference), hashes=hashes, folder=folder.name,
                settings=settings, rows=rows)


def run(manifest, out, subset, separate, threshold=None, clicks=False):
    cases = select(json.loads(manifest.read_text(encoding="utf-8-sig")), subset)
    out.mkdir(parents=True, exist_ok=False)
    # The Python environment may be shared read-only across linked worktrees.
    os.environ.setdefault("NUMBA_CACHE_DIR", str((out.parent / ".numba").resolve()))
    result = dict(version=1, environment=environment(), subset=subset, output_cache=False, cases=[])
    for i, case in enumerate(cases):
        if threshold is not None:
            case["filter"] = threshold
        print(f"Passage {i + 1}/{len(cases)}", flush=True)
        result["cases"].append(capture(case, manifest.parent, out / str(i), separate))
    if clicks:
        from .clicks import measure
        try:
            result["clicks"] = dict(status="ok", **measure(out))
        except Exception as exc:
            result["clicks"] = dict(status="failed", reason=type(exc).__name__, detail=str(exc))
    (out / "run.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    return result
