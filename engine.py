"""Audio jobs run sequentially to keep GPU memory bounded."""
import math
import os
from pathlib import Path
import subprocess
from functools import lru_cache

import imageio_ffmpeg
import numpy as np
import soundfile as sf

from demo import SR
from transcription import transcribe
import tonality

os.environ["TORCH_HOME"] = str(Path(__file__).parent.resolve() / ".models")
MAX_SECONDS = 600


def decode(source, destination):
    result = subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y",
        "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,mov,mp4,m4a,3gp,3g2,mj2,aac,ogg,aiff,matroska,webm",
        "-i", str(source), "-map", "0:a:0",
        "-ac", "2", "-ar", str(SR), "-t", str(MAX_SECONDS + 1), str(destination)
    ], capture_output=True, timeout=120)
    if result.returncode or not destination.exists():
        raise ValueError("Could not read that song. Try a WAV, MP3, FLAC or M4A file.")
    duration = sf.info(destination).duration
    if not 1 <= duration <= MAX_SECONDS:
        raise ValueError("Choose a song between 1 second and 10 minutes long.")


def describe(path):
    with sf.SoundFile(path) as f:
        duration = f.frames / f.samplerate
        peaks = []
        energy = 0.
        for b in f.blocks(blocksize=math.ceil(f.frames / 1200), dtype="float32"):
            peaks.append(float(np.max(np.abs(b))))
            energy += float(np.sum(b**2, dtype=np.float64))
        level = round(10 * math.log10(max(1.e-12, energy / (f.frames * f.channels))), 1)
    maximum = max(max(peaks), .001)
    return dict(duration=duration, wave=[round(x / maximum, 3) for x in peaks], level=level)


@lru_cache(maxsize=1)
def separator():
    import torch
    from demucs.pretrained import get_model
    device = "cuda" if torch.cuda.is_available() else "cpu"
    return get_model("htdemucs_6s").to(device).eval(), device


def separate(source, dest, progress):
    import torch
    from demucs.apply import apply_model

    model, device = separator()
    samples, _ = sf.read(source, dtype="float32", always_2d=True)
    mix = torch.from_numpy(samples.T.copy())
    ref = mix.mean(0)
    scale = ref.std().clamp_min(1e-6)
    mix = (mix - ref.mean()) / scale
    count = math.ceil(mix.shape[-1] / (float(model.models[0].segment) * SR * .75))
    done = 0

    def tick(*_):
        nonlocal done
        done += 1
        progress(min(.98, done / count))

    handle = model.models[0].register_forward_hook(tick)
    try:
        with torch.inference_mode():
            stems = apply_model(model, mix[None], device=device, shifts=0, overlap=.25)
            for name, output in zip(model.sources, stems[0]):
                path = dest if name == "guitar" else dest.with_name(name + ".wav")
                output = output * scale
                output /= max(1., float(output.abs().max()) / .98)
                sf.write(path, output.numpy().T, SR)
    finally:
        handle.remove()
    progress(1)


def describe_mix(path):
    return dict(describe(path), tonality=tonality.analyze(path))


def detect(path, channel, progress, detector="chords"):
    samples, _ = sf.read(path, dtype="float32", always_2d=True)
    mono = samples.mean(axis=1) if channel == "both" else samples[:, int(channel)]
    peak = np.max(abs(mono))
    if peak < .0001:
        return []
    if detector == "melody":
        from riff import detect as analyze
    else:
        analyze = transcribe
    return analyze(mono * (.92 / peak), SR, progress)
