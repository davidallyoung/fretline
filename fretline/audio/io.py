"""Decode imported tracks and summarize WAV audio for playback."""
import math
import subprocess

import imageio_ffmpeg
import numpy as np
import soundfile as sf

from fretline.audio import SR

MAX_SECONDS = 600


def decode(source, destination):
    result = subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y",
        "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,flac,mov,mp4,m4a,3gp,3g2,mj2,aac,ogg,aiff,matroska,webm",
        "-i", str(source), "-map", "0:a:0",
        "-ac", "2", "-ar", str(SR), "-t", str(MAX_SECONDS + 1), str(destination)
    ], capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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
