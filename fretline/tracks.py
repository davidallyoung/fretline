"""Manage per-track stems, note caches and analysis jobs."""
from collections import Counter
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

import torch

from fretline.telemetry import cache_lookup, outputs, stage, submit
from fretline.audio.demo import synthesize
from fretline.audio.io import describe
from fretline.separation.pipeline import STEMS, separate
from fretline.separation.parts import studio
from fretline.tablature.fingering import FRETS, assign
from fretline.transcription import codex, rhythm, tonality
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
        self.stems = {}
        self.directory = path / "mega"
        self.events = {}
        self.codex_job = None
        self.status = {"stage": "Queued", "progress": 0}

    def part_path(self, part):
        return self.directory / (part + ".wav")

    @stage("stems.waveforms")
    def collect(self):
        self.stems = {name: describe(self.part_path(name))
                      for name in STEMS if self.part_path(name).is_file()}
        self.stems.update(studio.catalog(self.directory))
        for name, info in self.stems.items():
            if info.get("primary") or name in {"guitar", "electric-guitar", "acoustic-guitar", "left", "center", "right"}:
                info["codexSessions"] = codex.section_count(info["duration"] * 1000)

    def ready(self, tab=None):
        versions = {"mega": self.stems} if self.stems else {}
        self.status = dict(ready=True, versions=versions, tab=tab)

    @stage("stems.separate")
    def split(self, update):
        self.directory.mkdir(exist_ok=True)
        update("Loading separation model", 0)
        with TemporaryDirectory(dir=self.path) as staging:
            work = Path(staging)
            separate(self.mix, work, update)
            parts = []
            if self.key != "demo" and (work / "electric-guitar.wav").exists():
                update("Finding individual guitars", 1)
                parts = studio.render(work)
            for name in (*STEMS, *parts):
                wav = work / (name + ".wav")
                if wav.exists():
                    wav.replace(self.part_path(name))
        update("Building waveforms", 1)
        self.collect()
        outputs(stems=len(self.stems))

    def make_tab(self, part, channel, tuning, capo, update, threshold, detector="chords", positions=()):
        key = (part, channel, detector)
        instrument = "electric-guitar" if self.stems.get(part, {}).get("primary") else part
        cache_lookup("notes", key in self.events)
        with stage("notes.detect", detector=detector, cached=key in self.events, channel=channel):
            if key not in self.events:
                self.events[key] = detect(
                    self.part_path(part), channel, lambda f: update("Detecting notes", f),
                    detector, part=instrument)
        update("Finding fingerings", 1)
        notes = [n for n in self.events[key] if n["confidence"] >= threshold]
        lead = instrument == "electric-guitar" or detector == "melody"
        with stage("tab.fingering", notes=len(notes)):
            tab = assign(notes, tuning, capo, timed=True, lead=lead, positions=positions)
        tab["unplaced"] = _unplaced(notes, tab["groups"]) if tab["dropped"] else []
        tab["frets"] = FRETS
        low = [n["pitch"] for n in notes if n["pitch"] < min(tuning) + capo]
        tab["below"] = len(low)
        tab["lowest"] = min(low, default=None)
        tab["filtered"] = len(self.events[key]) - len(notes)
        outputs(placed=len(notes) - tab["dropped"], unplaced=tab["dropped"], filtered=tab["filtered"])
        tab["settings"] = [tuning, capo, channel, part, threshold, "mega", detector, positions]
        return tab

    def run(self, mode, channel, tuning, capo, part="guitar", threshold=0, detector="chords",
            positions=()):
        def update(message, value):
            self.status = {"stage": message, "progress": round(100 * value)}

        try:
            labels = {"demo": self.key == "demo"}
            if mode in ("tab", "demo"):
                labels.update(detector=detector, cached=(part, channel, detector) in self.events)
            with stage("audio." + mode, **labels):
                if mode in ("split", "demo"):
                    self.split(update)
                tab = None
                if mode in ("tab", "demo"):
                    tab = self.make_tab(part, channel, tuning, capo, update, threshold, detector, positions)
                self.ready(tab)
            return True
        except torch.cuda.OutOfMemoryError:
            self.status = {"error": "GPU memory is full. Close other GPU apps and try again."}
        except ValueError as exc:
            self.status = {"error": str(exc)}
        except Exception:
            logger.exception("Audio processing failed")
            self.status = {"error": "Processing failed. Check the MVSep Mega download and try again."}
        return False


def describe_mix(path):
    with stage("mix.waveform"):
        mix = describe(path)
    with stage("mix.key"):
        mix["tonality"] = tonality.analyze(path)
    with stage("mix.rhythm"):
        mix["rhythm"] = rhythm.analyze(path)
    return mix


def prepare_tracks(cache, worker):
    """Restore the saved track and queue demo analysis on the same worker as uploads."""
    tracks = {}
    saved = cache / "current"
    if (saved / "mix.wav").exists():
        current = Track("current", saved)
        with stage("studio.restore"):
            current.info["mix"] = describe_mix(current.mix)
            current.collect()
        tracks[current.key] = current
        current.ready()
    folder = cache / "demo"
    folder.mkdir(exist_ok=True)
    demo = Track("demo", folder)
    tracks["demo"] = demo
    if not demo.mix.exists():
        with stage("demo.synthesize"):
            synthesize(demo.mix)
    demo.info["mix"] = describe_mix(demo.mix)
    demo.collect()
    # Mega identifies the synthesized riff in Night Drive as keys.
    ready = "keys" in demo.stems
    cache_lookup("demo.stems", ready)
    submit(worker, demo, "tab" if ready else "demo", "both", standard, 0, part="keys")
    return tracks
