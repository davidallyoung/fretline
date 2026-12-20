"""Compare short transcription trials or time serial and parallel studio jobs. Each call starts a new, isolated Codex session.

With audio=False only numerical queries against the local waveform are available.
Both conditions send data online. Results omit the input path, waveform and transcript.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from hashlib import file_digest, sha256
from itertools import accumulate
import json
from math import ceil
from pathlib import Path
from threading import Lock
from time import perf_counter

import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.scoring.notes import match
from fretline.transcription import codex
from .overlap import extras


def _request(samples, prompt, result):
    return codex.request(samples, prompt, model=result["requested_model"],
                         effort=result["requested_effort"], audio=result["audio"], stats=result)


def _record(model, effort, audio):
    return dict(requested_model=model, requested_effort=effort, audio=audio, model=None,
                effort=None, calls=0, failed_calls=0, tool_counts={}, usage=None, turn_elapsed=None)


def run(path, tuning, model, effort, audio=True):
    """Scoreable trial record with end-to-end wall seconds, including process startup."""
    started = perf_counter()
    result = _record(model, effort, audio)
    try:
        with sf.SoundFile(path) as source:
            duration = ceil(source.frames * 1000 / source.samplerate)
            if source.samplerate != SR or not 500 <= duration <= codex.MAX_MS:
                raise codex.PassageError("Expected a 44.1 kHz excerpt of 0.5 to 15 seconds.")
            window = (0, duration, 0, duration)
            groups, actual = codex.transcribe_section(source, "both", tuning, 0, window,
                                                      partial(_request, result=result), audio=audio)
            result["groups"] = groups
            if actual is None:
                result["skipped"] = "silence"
    except codex.PassageError as exc:
        result["error"] = str(exc)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        # Do not copy a private file path or model response into an error record.
        result["error"] = f"Trial failed ({type(exc).__name__})"
    result["elapsed"] = perf_counter() - started
    return result


def _inputs(manifest):
    references = json.loads(manifest.read_text(encoding="utf-8-sig"))
    clips = {}
    for key, reference in references.items():
        path = (manifest.parent / (key + ".wav")).resolve()
        if not key or path.parent != manifest.parent.resolve():
            raise ValueError("Clip names must identify WAVs beside the manifest.")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != reference["sha256"]:
                raise ValueError(f"Recording changed for {key}")
        tuning = reference["tuning"]
        if len(tuning) != 6 or any(type(p) is not int or not 28 <= p <= 75 for p in tuning):
            raise ValueError(f"Invalid tuning for {key}")
        for field in ("notes", "other"):
            notes = reference[field] if field == "notes" else reference.get(field, [])
            if not isinstance(notes, list) or not all(
                isinstance(n, dict) and type(n.get("pitch")) is int
                and type(n.get("start")) in (int, float) and 0 <= n["start"] < float("inf")
                for n in notes
            ):
                raise ValueError(f"Invalid {field} for {key}")
        clips[key] = (path, tuning)
    if not clips:
        raise ValueError("No recordings to compare.")
    return references, clips


def _score(reference, result):
    # Failed or silent trials still contribute every reference attack as a miss.
    notes = [n for group in result.get("groups", []) for n in group["notes"]]
    expected = reference["notes"]
    pairs = match(expected, notes, 50, pitch=True)
    total = len(expected) + len(notes)
    score = dict(hits=len(pairs), reference=len(expected), predicted=len(notes),
                 f1=2*len(pairs)/total if total else None)
    if expected and all("string" in n and "fret" in n for n in expected):
        score["position_hits"] = sum(all(expected[i][k] == notes[j][k] for k in ("string", "fret"))
                                     for i, j in pairs.items())
    if "other" in reference:
        score["other_only"] = sum(flag for _, flag in extras(expected, notes, pairs, reference["other"]))
    return score


def batch(manifest, model, effort, audio, workers):
    """Time independent section requests together, excluding manifest checks and scoring."""
    if type(workers) is not int or not 1 <= workers <= 3:
        raise ValueError("Choose one to three workers.")
    references, clips = _inputs(manifest)
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {key: pool.submit(run, path, tuning, model, effort, audio)
                for key, (path, tuning) in clips.items()}
        results = {key: job.result() for key, job in jobs.items()}
    elapsed = perf_counter() - started
    for key, result in results.items():
        result["score"] = _score(references[key], result)
        result["sha256"] = references[key]["sha256"]
    return dict(workers=workers, elapsed=elapsed, errors=sum("error" in r for r in results.values()),
                skipped=sum("skipped" in r for r in results.values()), clips=results)


def stem(path, tuning, model, effort, workers):
    """Time a complete studio job, observing the inputs before each Codex startup."""
    sections = []
    lock = Lock()

    def transcribe(samples, prompt):
        trial = _record(model, effort, True)
        trial.update(input_hash=sha256(samples.tobytes() + prompt.encode()).hexdigest(),
                     offset=perf_counter() - start)
        with lock:
            sections.append(trial)
        try:
            return _request(samples, prompt, trial)
        finally:
            trial["end"] = perf_counter() - start

    start = perf_counter()
    job = codex.StemJob(path, "both", tuning, 0, workers=workers, request=transcribe)
    job.run()
    elapsed = perf_counter() - start
    events = [(s["offset"], 1) for s in sections] + [(s["end"], -1) for s in sections]
    peak = max(accumulate(d for _, d in sorted(events)), default=0)
    return dict(workers=workers, elapsed=elapsed, timings=sections, peak=peak, **job.status)


def paired(manifest, model, effort, workers):
    """Alternate the order of serial and parallel runs across fixed recordings."""
    if workers not in (2, 3):
        raise ValueError("Pair one worker with two or three workers.")
    references, clips = _inputs(manifest)
    results = {}
    errors = 0
    start = perf_counter()
    for i, (key, (path, tuning)) in enumerate(clips.items()):
        pair = dict(sha256=references[key]["sha256"])
        for count in ((workers, 1) if i % 2 else (1, workers)):
            result = stem(path, tuning, model, effort, count)
            result["score"] = _score(references[key], result)
            errors += int("error" in result)
            pair[str(count)] = result

        def hashes(run):
            return sorted(s["input_hash"] for s in run["timings"])

        one, many = pair["1"], pair[str(workers)]
        pair["matched"] = hashes(one) == hashes(many)
        if pair["matched"] and one.get("ready") and many.get("ready") and many["peak"] == workers:
            pair["speedup"] = one["elapsed"] / many["elapsed"]
        results[key] = pair
    return dict(workers=workers, elapsed=perf_counter() - start, errors=errors, clips=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", required=True, choices=codex.EFFORTS)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--paired-sections", action="store_true",
                        help="Run each complete WAV twice, serially and with --workers active sections.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--send-audio", action="store_true")
    mode.add_argument("--measurements-only", action="store_true")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a fresh result file.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.paired_sections:
        if not args.send_audio or args.workers == 1:
            parser.error("Paired sections require --send-audio and --workers 2 or 3.")
        result = paired(args.manifest, args.model, args.effort, args.workers)
    else:
        result = batch(args.manifest, args.model, args.effort, args.send_audio, args.workers)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, allow_nan=False, indent=2)
    summary = f"{result['elapsed']:.2f} s, {result['errors']} failed"
    if args.paired_sections:
        completed = sum("speedup" in pair for pair in result["clips"].values())
        print(f"{summary}, {completed}/{len(result['clips'])} pairs comparable")
    else:
        print(f"{summary}, {result['skipped']} skipped")


if __name__ == "__main__":
    main()
