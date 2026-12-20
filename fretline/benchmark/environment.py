"""Record the production pipeline, model and scoring versions for a capture."""
from hashlib import sha256
from importlib.metadata import version
import json
import platform
import subprocess

import torch

from fretline.paths import ROOT
from fretline.separation import mega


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
    # Preserve the original scorer keys for comparisons with pre-reorganization runs.
    scorers = {f"fretline/benchmark/{name}": hashes[f"fretline/benchmark/scoring/{name}"]
               for name in ("notes.py", "auxiliary.py", "clicks.py")}
    return dict(revision=rev, python=platform.python_version(),
                pipeline=fingerprint({k: v for k, v in hashes.items() if "/benchmark/" not in k}),
                scoring=fingerprint(scorers),
                dependencies={p: version(p) for p in ("numpy", "scipy", "torch", "bs-roformer",
                                                       "basic-pitch", "torchcrepe", "onnxruntime", "imageio-ffmpeg")},
                chords="icassp_2022/nmp.onnx + Fretline guitar refiner CPU",
                melody="torchcrepe full", mega=mega.SHA256,
                melody_and_separation_device=torch.cuda.get_device_name() if torch.cuda.is_available() else "cpu")
