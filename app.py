"""Fretline local server. One inference worker keeps GPU usage predictable."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
from uuid import uuid4

from flask import Flask, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException
import torch

import engine
import lead
import mega
import spatial
import sw
import youtube
from demo import synthesize
from fingering import assign

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".session"
CACHE.mkdir(exist_ok=True)
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
worker = ThreadPoolExecutor(max_workers=1)
tracks = {}
standard = [40, 45, 50, 55, 59, 64]
PARTS = ("guitar", "lead", "rhythm", "left", "center", "right",
         "vocals", "bass", "drums", "piano", "other")
MODELS = {"sw": PARTS, "mega": (*mega.STEMS, "left", "center", "right"), "demucs": PARTS}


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
        outputs = {name: engine.describe(self.part_path(name, model))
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
            guitar = work / "guitar.wav"
            if model == "mega":
                names = mega.separate(self.mix, work, lambda f: update("Analyzing 53 instrument categories", f))
                if not names:
                    raise ValueError("No active instruments found. Try another separator.")
                if "electric-guitar" in names:
                    spatial.split_spatial(work / "electric-guitar.wav", work,
                                          lambda f: update("Isolating electric guitar positions", f))
            elif model == "sw":
                sw.separate(self.mix, work, lambda f: update("Separating six stems with BS-RoFormer", f))
            else:
                engine.separate(self.mix, guitar, lambda f: update("Separating six stems with Demucs", f))
            if model != "mega":
                # The six primary stems are useful even if the optional guitar pass fails.
                try:
                    update("Loading guitar model", 0)
                    lead.split_roles(guitar, work, lambda f: update("Estimating lead and rhythm", f))
                    spatial.split_spatial(guitar, work, lambda f: update("Isolating stereo positions", f))
                except Exception:
                    app.logger.exception("Guitar estimates unavailable")
                    self.warning = "Some guitar estimates failed. The main instrument tracks are available."
            for name in MODELS[model]:
                wav = work / (name + ".wav")
                if wav.exists():
                    wav.replace(self.part_path(name, model))
        update("Building waveforms", 1)
        self.collect(model)

    def make_tab(self, part, channel, tuning, capo, update, threshold, model, detector="chords"):
        key = (model, part, channel, detector)
        if key not in self.events:
            self.events[key] = engine.detect(
                self.part_path(part, model), channel, lambda f: update("Detecting notes", f), detector)
        update("Finding fingerings", 1)
        notes = [n for n in self.events[key] if n["confidence"] >= threshold]
        tab = assign(notes, tuning, capo, timed=True)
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
            app.logger.exception("Audio processing failed")
            self.status = {"error": "Processing failed. Check the model download or try another separator."}


def get_track(key):
    return tracks.get(key) or abort(404, "Track expired. Load the song again.")


@app.before_request
def local_only():
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method != "GET" and request.headers.get("X-Fretline") != "local":
        abort(403)


@app.errorhandler(HTTPException)
def http_error(exc):
    return jsonify(error=exc.description), exc.code


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/demo")
def demo():
    track = get_track("demo")
    return dict(id="demo", mix=track.info["mix"], device="CUDA" if torch.cuda.is_available() else "CPU")


@app.get("/resume")
def resume():
    track = tracks.get("current")
    if not track:
        return demo()
    return dict(id=track.key, title="Saved song", mix=track.info["mix"],
                device="CUDA" if torch.cuda.is_available() else "CPU")


@app.post("/load")
def load():
    data = request.get_json() if request.is_json else None
    if request.is_json and not isinstance(data, dict):
        abort(400, youtube.INVALID)
    if data is None and "file" not in request.files:
        abort(400, "Select an audio file first.")
    folder = TemporaryDirectory(dir=CACHE)
    key = uuid4().hex
    track = Track(key, Path(folder.name))
    track.folder = folder
    title = None
    try:
        with TemporaryDirectory(dir=track.path) as staging:
            source = Path(staging) / "source"
            if data is not None:
                title = youtube.fetch_audio(data.get("url"), source, engine.MAX_SECONDS)
            else:
                request.files["file"].save(source)
            engine.decode(source, track.mix)
        track.info["mix"] = engine.describe_mix(track.mix)
    except ValueError as exc:
        folder.cleanup()
        abort(400, str(exc))
    track.status = {"ready": True}
    tracks[key] = track
    return dict(id=key, mix=track.info["mix"], title=title)


@app.delete("/track/<key>")
def release(key):
    if key not in ("demo", "current"):
        track = tracks.pop(key, None)
        if track is not None:
            # Wait for any queued analysis of the previous song to finish.
            worker.submit(cleanup, track.folder)
    return {}, 200


def cleanup(folder, attempt=0):
    """Windows can hold WAV files open briefly after switching audio sources."""
    try:
        folder.cleanup()
    except PermissionError:
        if attempt >= 6:
            app.logger.warning("Temporary audio is still locked in %s", folder.name)
            return
        retry = Timer(0.5 * 2**attempt, cleanup, args=(folder, attempt + 1))
        retry.daemon = True
        retry.start()


@app.get("/audio/<key>/<kind>", defaults={"model": "demucs"})
@app.get("/audio/<key>/<model>/<kind>")
def audio(key, model, kind):
    track = get_track(key)
    if kind == "mix":
        return send_file(track.mix, mimetype="audio/wav", conditional=True)
    if kind not in track.versions.get(model, {}):
        abort(404)
    return send_file(track.part_path(kind, model), mimetype="audio/wav", conditional=True)


@app.post("/run/<key>")
def run(key):
    track = get_track(key)
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    model = data.get("model", "sw")
    if not isinstance(model, str) or model not in MODELS:
        abort(400, "Choose a supported separator.")
    mode = data.get("mode")
    channel = data.get("channel", "both")
    part = data.get("part", "guitar")
    threshold = data.get("threshold", 0)
    detector = data.get("detector", "chords")
    if detector not in ("chords", "melody"):
        abort(400, "Choose a note detection mode.")
    if threshold not in (0, .5, .6):
        abort(400, "Choose an available note filter.")
    tuning = data.get("tuning", standard)
    capo = data.get("capo", 0)
    if mode not in ("split", "tab") or channel not in ("both", "0", "1"):
        abort(400)
    if mode == "tab" and (part not in MODELS[model] or part not in track.versions.get(model, {})):
        abort(400, "Choose a separated track first.")
    if mode == "split" and model in track.versions:
        abort(409, "These stems are already available. Reload to refresh the list.")
    if (not isinstance(tuning, list) or len(tuning) != 6 or
            any(type(p) is not int or not 28 <= p <= 75 for p in tuning)
            or type(capo) is not int or not 0 <= capo <= 12):
        abort(400, "Invalid tuning or capo.")
    if not (track.status.get("ready") or track.status.get("error")):
        abort(409, "This track is already processing.")
    track.status = dict(stage="Queued", progress=0)
    worker.submit(track.run, mode, channel, tuning, capo, part, threshold, model, detector)
    return {}, 202


@app.get("/status/<key>")
def status(key):
    return get_track(key).status


def prepare():
    saved = CACHE / "current"
    if (saved / "mix.wav").exists():
        current = Track("current", saved)
        current.info["mix"] = engine.describe_mix(current.mix)
        for model in MODELS:
            current.collect(model)
        for name in PARTS:
            notes = saved / (name + ".json")
            if notes.is_file() and name in current.versions.get("demucs", {}):
                current.events["demucs", name, "both", "chords"] = json.loads(notes.read_text())
        tracks[current.key] = current
        current.status = dict(ready=True, versions=current.versions)
    folder = CACHE / "demo"
    folder.mkdir(exist_ok=True)
    demo = Track("demo", folder)
    tracks["demo"] = demo
    if not demo.mix.exists():
        synthesize(demo.mix)
    demo.info["mix"] = engine.describe_mix(demo.mix)
    for model in MODELS:
        demo.collect(model)
    ready = "demucs" in demo.versions
    worker.submit(demo.run, "tab" if ready else "demo", "both", standard, 0, model="demucs")


if __name__ == "__main__":
    prepare()
    app.run(host="127.0.0.1", port=7861, threaded=True)
