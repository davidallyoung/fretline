"""Fretline local server. One inference worker keeps GPU usage predictable."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Timer
from time import perf_counter
from uuid import uuid4

from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.exceptions import HTTPException
import torch

from fretline import telemetry
from fretline.audio import youtube
from fretline.audio.io import MAX_SECONDS, decode
from fretline.paths import ROOT, SESSION_DIR
from fretline.tablature.fingering import FRETS
from fretline.tracks import Track, describe_mix, prepare_tracks, standard
from fretline.transcription import codex
from fretline.web.server import StudioServer, own_session, studio_port

app = Flask(__name__, static_folder=ROOT / "static")
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
worker = ThreadPoolExecutor(max_workers=1)
codex_session = Lock()
tracks = {}
startup = None


def get_track(key):
    return tracks.get(key) or abort(404, "Track expired. Load the song again.")


@app.before_request
def local_only():
    if request.endpoint not in ("static", "ready", "ui_timing"):
        g.started = perf_counter()
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method != "GET" and request.headers.get("X-Fretline") != "local":
        abort(403)


@app.after_request
def measure_response(response):
    if "trace_headers" in g:
        response.headers.update(g.trace_headers)
    if "started" in g:
        telemetry.http_result(request.endpoint or "unknown", response.status_code,
                              perf_counter() - g.started, response.content_length)
    return response


@app.errorhandler(HTTPException)
def http_error(exc):
    return jsonify(error=exc.description), exc.code


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/demo")
def demo():
    track = get_track("demo")
    return dict(id="demo", mix=track.info["mix"], diagnostics=telemetry.managed(),
                device="CUDA" if torch.cuda.is_available() else "CPU")


@app.get("/resume")
def resume():
    track = tracks.get("current")
    if not track:
        return demo()
    return dict(id=track.key, title="Saved song", mix=track.info["mix"], diagnostics=telemetry.managed(),
                device="CUDA" if torch.cuda.is_available() else "CPU")


@app.post("/playback-error")
def playback_error():
    telemetry.playback_error()
    return {}


@app.post("/ui-timing")
def ui_timing():
    if request.content_length is None or request.content_length > 256:
        abort(400)
    if not telemetry.ui_result(request.get_json(silent=True), request.headers.get("traceparent")):
        abort(400)
    return "", 204


@app.post("/load")
@telemetry.stage("audio.import")
def load():
    g.trace_headers = telemetry.trace_headers()
    data = request.get_json() if request.is_json else None
    if request.is_json and not isinstance(data, dict):
        abort(400, youtube.INVALID)
    if data is None and "file" not in request.files:
        abort(400, "Select an audio file first.")
    folder = TemporaryDirectory(dir=SESSION_DIR)
    key = uuid4().hex
    track = Track(key, Path(folder.name))
    track.folder = folder
    title = None
    try:
        with TemporaryDirectory(dir=track.path) as staging:
            source = Path(staging) / "source"
            if data is not None:
                with telemetry.stage("youtube.fetch"):
                    title = youtube.fetch_audio(data.get("url"), source, MAX_SECONDS)
            else:
                with telemetry.stage("upload.save"):
                    request.files["file"].save(source)
            with telemetry.stage("ffmpeg.decode"):
                decode(source, track.mix)
        track.info["mix"] = describe_mix(track.mix)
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
            if track.codex_job:
                track.codex_job.stop.set()
            # Wait for any queued analysis of the previous song to finish.
            worker.submit(cleanup, track.folder)
    return {}, 200


def cleanup(folder, attempt=0):
    """Windows can hold WAV files open briefly after switching audio sources."""
    try:
        with telemetry.stage("track.cleanup", attempt=attempt):
            folder.cleanup()
    except PermissionError:
        if attempt >= 6:
            app.logger.warning("Temporary audio is still locked in %s", folder.name)
            return
        retry = Timer(0.5 * 2**attempt, cleanup, args=(folder, attempt + 1))
        retry.daemon = True
        retry.start()


@app.get("/audio/<key>/mix")
def mix_audio(key):
    return send_file(get_track(key).mix, mimetype="audio/wav", conditional=True)


@app.get("/audio/<key>/mega/<kind>")
def audio(key, kind):
    track = get_track(key)
    if kind not in track.stems:
        abort(404)
    return send_file(track.part_path(kind), mimetype="audio/wav", conditional=True)


def tab_tuning(data):
    tuning = data.get("tuning", standard)
    capo = data.get("capo", 0)
    if (not isinstance(tuning, list) or len(tuning) != 6 or
            any(type(p) is not int or not 28 <= p <= 75 for p in tuning)
            or type(capo) is not int or not 0 <= capo <= 12):
        abort(400, "Invalid tuning or capo.")
    return tuning, capo


@app.post("/codex/<key>")
def codex_stem(key):
    track = get_track(key)
    data = request.get_json()
    if not isinstance(data, dict) or data.get("sendStem") is not True or "startMs" in data or "endMs" in data:
        abort(400, "Confirm sending the full guitar stem to Codex.")
    part = data.get("part")
    if not isinstance(part, str) or part not in track.stems or not (
            part in {"guitar", "electric-guitar", "acoustic-guitar", "left", "center", "right"}
            or track.stems[part].get("primary")):
        abort(400, "Select a guitar stem.")
    channel = data.get("channel")
    if channel not in ("both", "0", "1"):
        abort(400, "Choose a channel.")
    tuning, capo = tab_tuning(data)
    if not codex_session.acquire(blocking=False):
        abort(409, "Codex is already transcribing a stem.")
    try:
        job = codex.StemJob(track.part_path(part), channel, tuning, capo, track.codex_job)
        track.codex_job = job
        future = worker.submit(job.run)
    except Exception:
        codex_session.release()
        raise
    future.add_done_callback(lambda _: codex_session.release())
    return {"job": job.id}, 202


@app.route("/codex/<key>/<job_id>", methods=["GET", "DELETE"])
def codex_status(key, job_id):
    job = get_track(key).codex_job
    if job is None or job.id != job_id:
        abort(404, "This Codex session is no longer available.")
    if request.method == "DELETE":
        job.stop.set()
    return job.status


@app.post("/run/<key>")
def run(key):
    track = get_track(key)
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    if data.get("model", "mega") != "mega":
        abort(400, "Only MVSep Mega is supported.")
    mode = data.get("mode")
    channel = data.get("channel", "both")
    part = data.get("part", "guitar")
    threshold = data.get("threshold", 0)
    detector = data.get("detector", "chords")
    if detector not in ("chords", "melody"):
        abort(400, "Choose a note detection mode.")
    if threshold not in (0, .5, .6):
        abort(400, "Choose an available note filter.")
    tuning, capo = tab_tuning(data)
    if mode not in ("split", "tab") or channel not in ("both", "0", "1"):
        abort(400)
    if mode == "tab" and (not isinstance(part, str) or part not in track.stems):
        abort(400, "Choose a separated track first.")
    if mode == "split" and track.stems:
        abort(409, "These stems are already available. Reload to refresh the list.")
    positions = data.get("positions", [])
    if not isinstance(positions, list):
        abort(400, "Expected a list of neck position changes.")
    previous = -1
    for change in positions:
        if not isinstance(change, list) or len(change) != 2:
            abort(400, "Each neck position needs a time and a fret.")
        time, fret = change
        if (type(time) not in (int, float) or not 0 <= time <= MAX_SECONDS or time <= previous
                or fret is not None and (type(fret) is not int or not 0 <= fret <= FRETS - capo - 3)):
            abort(400, "Choose valid fret ranges in time order.")
        previous = time
    if not (track.status.get("ready") or track.status.get("error")):
        abort(409, "This track is already processing.")
    track.status = dict(stage="Queued", progress=0)
    job = telemetry.submit(worker, track, mode, channel, tuning, capo, part, threshold, detector, positions)
    g.trace_headers = telemetry.trace_headers(job)
    return {}, 202


@app.get("/status/<key>")
def status(key):
    return get_track(key).status


@app.get("/ready")
def ready():
    if startup is None or not startup.done():
        return {"stage": "Preparing Night Drive"}, 503
    if error := startup.result():
        return {"error": error}, 503
    return {"ready": True}


def check_demo(demo):
    # Queued immediately after demo analysis. Later tab requests don't affect startup.
    telemetry.startup_result(demo.status.get("error"))
    if error := demo.status.get("error"):
        app.logger.error("Night Drive preparation failed: %s", error)
        return error
    print("Studio ready. Night Drive analysis complete.", flush=True)


def prepare():
    global startup
    telemetry.configure()
    with telemetry.stage("studio.prepare"):
        tracks.update(prepare_tracks(SESSION_DIR, worker))
    startup = worker.submit(check_demo, tracks["demo"])


def main():
    port = studio_port()
    with own_session(SESSION_DIR), StudioServer("127.0.0.1", port, app) as server:
        print(f"Preparing Night Drive at http://127.0.0.1:{port} (first run downloads MVSep Mega).",
              flush=True)
        prepare()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            worker.shutdown()


if __name__ == "__main__":
    main()
