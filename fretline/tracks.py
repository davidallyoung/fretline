"""Manage per-track stems, note caches and analysis jobs."""
from collections import Counter
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

import torch

from fretline.audio.demo import synthesize
from fretline.audio.io import describe
from fretline.separation.pipeline import MODELS, PARTS, separate
from fretline.tablature.fingering import FRETS, assign
from fretline.transcription import rhythm, tonality
from fretline.transcription.detection import detect

logger = logging.getLogger(__name__)
standard = [40, 45, 50, 55, 59, 64]


def _unplaced(notes, groups):
    """Match one detection per placement, including repeats within a strum."""
    def event(n):
        return n["pitch"], n["start"], n["end"]

    remaining = Counter(map(event, notes))
    remaining.subtract(event(n) for group in groups for n in group["notes"])
    return [dict(pitch=pitch, start=start, end=end)
            for pitch, start, end in remaining.elements()]


class Track:
    def __init__(self, key, path):
        self.key = key
        self.path = path
        self.folder = None
        self.mix = path / "mix.wav"
        self.info = {}
        self.versions = {}
        self.events = {}
        self.warning = None
        self.status = {"stage": "Queued", "progress": 0}

    def directory(self, model):
        return self.path if model == "demucs" else self.path / model

    def part_path(self, part, model):
        return self.directory(model) / (part + ".wav")

    def collect(self, model):
        outputs = {name: describe(self.part_path(name, model))
                   for name in MODELS[model] if self.part_path(name, model).is_file()}
        if outputs:
            self.versions[model] = outputs

    def split(self, model, update):
        self.warning = None
        target = self.directory(model)
        target.mkdir(exist_ok=True)
        update("Loading separation model", 0)
        with TemporaryDirectory(dir=self.path) as staging:
            work = Path(staging)
            self.warning = separate(self.mix, work, model, update)
            for name in MODELS[model]:
                wav = work / (name + ".wav")
                if wav.exists():
                    wav.replace(self.part_path(name, model))
        update("Building waveforms", 1)
        self.collect(model)

    def make_tab(self, part, channel, tuning, capo, update, threshold, model, detector="chords"):
        key = (model, part, channel, detector)
        if key not in self.events:
            self.events[key] = detect(
                self.part_path(part, model), channel, lambda f: update("Detecting notes", f), detector)
        update("Finding fingerings", 1)
        notes = [n for n in self.events[key] if n["confidence"] >= threshold]
        tab = assign(notes, tuning, capo, timed=True)
        tab["unplaced"] = _unplaced(notes, tab["groups"]) if tab["dropped"] else []
        tab["frets"] = FRETS
        low = [n["pitch"] for n in notes if n["pitch"] < min(tuning) + capo]
        tab["below"] = len(low)
        tab["lowest"] = min(low, default=None)
        tab["filtered"] = len(self.events[key]) - len(notes)
        tab["settings"] = [tuning, capo, channel, part, threshold, model, detector]
        return tab

    def run(self, mode, channel, tuning, capo, part="guitar", threshold=0, model="sw", detector="chords"):
        def update(stage, value):
            self.status = {"stage": stage, "progress": round(100 * value)}

        try:
            if mode in ("split", "demo"):
                self.split(model, update)
            tab = None
            if mode in ("tab", "demo"):
                tab = self.make_tab(part, channel, tuning, capo, update, threshold, model, detector)
            self.status = dict(ready=True, versions=self.versions, tab=tab, warning=self.warning)
        except torch.cuda.OutOfMemoryError:
            self.status = {"error": "GPU memory is full. Close other GPU apps or choose Demucs."}
        except ValueError as exc:
            self.status = {"error": str(exc)}
        except Exception:
            logger.exception("Audio processing failed")
            self.status = {"error": "Processing failed. Check the model download or try another separator."}


def describe_mix(path):
    return dict(describe(path), tonality=tonality.analyze(path), rhythm=rhythm.analyze(path))


def prepare_tracks(cache, worker):
    """Restore the saved track and queue demo analysis on the same worker as uploads."""
    tracks = {}
    saved = cache / "current"
    if (saved / "mix.wav").exists():
        current = Track("current", saved)
        current.info["mix"] = describe_mix(current.mix)
        for model in MODELS:
            current.collect(model)
        for name in PARTS:
            notes = saved / (name + ".json")
            if notes.is_file() and name in current.versions.get("demucs", {}):
                current.events["demucs", name, "both", "chords"] = json.loads(notes.read_text())
        tracks[current.key] = current
        current.status = dict(ready=True, versions=current.versions)
    folder = cache / "demo"
    folder.mkdir(exist_ok=True)
    demo = Track("demo", folder)
    tracks["demo"] = demo
    if not demo.mix.exists():
        synthesize(demo.mix)
    demo.info["mix"] = describe_mix(demo.mix)
    for model in MODELS:
        demo.collect(model)
    ready = "demucs" in demo.versions
    worker.submit(demo.run, "tab" if ready else "demo", "both", standard, 0, model="demucs")
    return tracks
