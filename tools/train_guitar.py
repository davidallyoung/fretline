"""Train Fretline's guitar refiner locally from the verified extended dataset.

Run with python -m tools.train_guitar after preparing the extended manifest.
No benchmark excerpt or holdout song is used for gradient updates.
"""

import argparse
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf
import torch
from torch.nn import functional as F

from fretline.benchmark.datasets.real import acquire
from fretline.transcription import chords, guitar


def examples(root):
    manifest = json.loads((root / "extended.json").read_text(encoding="utf-8"))
    excluded = {case["performance"] for case in manifest["cases"]}
    held_out = {case["song"] for case in manifest["cases"] if case["split"] == "holdout"}
    with ZipFile(root / "audio_mono-mic.zip") as audio, ZipFile(root / "annotation.zip") as labels:
        for path in sorted(labels.namelist()):
            take = Path(path).stem
            player, chart, _ = take.split("_")
            # Exclude the held-out players and all versions of the held-out charts.
            song = chart.split("-")[0]
            if int(player) >= 4 or song.endswith("3") or "guitarset-" + song in held_out:
                continue
            if "guitarset-" + take in excluded:
                continue
            yield BytesIO(audio.read(take + "_mic.wav")), json.loads(labels.read(path)), 0

    # Development excerpts end at or before 8 s. Leave a two-second gap.
    for number in range(1, 10):
        take = f"egset12-{number:02d}"
        cases = [c for c in manifest["cases"] if c["performance"] == take]
        if not cases or take in held_out or any(c["split"] != "dev" or c["end"] > 8 for c in cases):
            raise ValueError(f"Training audio overlaps evaluation data for {take}")
        source = root / f"{number:02d}.wav"
        yield source, json.loads(source.with_suffix(".jams").read_bytes()), 10


def recording(source, annotations, offset):
    samples, rate = sf.read(source, dtype="float32", always_2d=True)
    mono = samples.mean(axis=1)
    mono *= .92 / np.max(np.abs(mono))
    audio = resample_poly(mono, chords.RATE, rate)[offset * chords.RATE:]
    notes = [(n["time"] - offset, round(n["value"]), n["duration"],
              int(track["annotation_metadata"]["data_source"]))
             for track in annotations["annotations"] if track["namespace"] == "note_midi"
             for n in track["data"] if n["time"] >= offset]
    return audio, notes


def exercises():
    """Augment real recordings with isolated tones and repeated chord shapes."""
    rng = np.random.default_rng(41)
    shapes = [(0,), (0, 7), (0, 7, 12), (0, 4, 7), (0, 3, 7), (0, 5, 9),
              (0, 4, 7, 12), (0, 5, 9, 14), (0, 7, 12, 15, 19)]
    for _ in range(12):
        audio = np.zeros(chords.RATE * 24, dtype="f")
        notes = []
        for bar in range(12):
            root = rng.integers(32, 68)
            shape = shapes[rng.integers(len(shapes))]
            gap = rng.uniform(.10, .45)
            for beat in range(rng.integers(1, 5)):
                spread = rng.uniform(0, .011)
                for string, interval in enumerate(shape):
                    pitch = root + interval
                    start = 2 * bar + .05 + beat * gap + string * spread
                    length = rng.uniform(.65, 1.) * gap
                    notes.append((start, pitch, length, None))
                    t = np.arange(round(length * chords.RATE)) / chords.RATE
                    phase = t * 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12)
                    wave = sum(np.sin(h * phase) * np.exp(-(h + 4) * t) / h
                               for h in range(1, rng.integers(4, 13)))
                    i = round(start * chords.RATE)
                    audio[i:i+len(t)] += rng.uniform(.2, 1) * wave
        audio = np.tanh(rng.uniform(.25, 2) * audio)
        yield audio * (.92 / max(abs(audio))), notes


def training_data(audio, notes, *, strings=False):
    frames, attacks = chords._activations(audio, lambda _: None)
    inputs = guitar.features(guitar.spectrum(audio), frames, attacks)
    if strings:
        inputs = guitar.string_features(inputs, guitar._windows(audio, guitar.PHASE_WINDOW))
    labels = np.zeros((*inputs.shape[:2], 8 if strings else 2), dtype="f")
    width = 1.65 if strings else 1.35
    for seconds, midi, duration, string in notes:
        pitch = midi - int(guitar.PITCHES[0])
        if not 0 <= pitch < labels.shape[1]:
            continue
        time = seconds / chords.FRAME_SECONDS
        start = round(time)
        stop = round(time + duration / chords.FRAME_SECONDS)
        labels[start:stop, pitch, 1] = 1
        # Soft onset labels tolerate a small amount of annotation jitter.
        span = np.arange(max(0, start - 5), min(len(frames), start + 6))
        curve = np.exp(-.5 * ((span - time) / width) ** 2)
        channels = (0, 2 + string) if strings else (0,)
        for channel in channels:
            labels[span, pitch, channel] = np.maximum(labels[span, pitch, channel], curve)
    return np.concatenate([inputs, labels], axis=2).astype("e")


def fit(dataset, *, strings=False):
    torch.manual_seed(106 if strings else 74)
    model = guitar.network(strings=strings).to("cuda", memory_format=torch.channels_last)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.003, fused=True)
    steps = 5400
    peak = .003 if strings else .004
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, peak, total_steps=steps, pct_start=.08)
    scale = torch.amp.GradScaler("cuda", init_scale=512)
    if strings:
        size, length, channels = 12, 128, 64
        positives = [2., 1.5] + [3.] * 6
        weights = torch.tensor([1., .4] + [.5] * 6, device="cuda").view(1, 8, 1, 1)
    else:
        size, length, channels = 16, 96, 48
        positives = [3., 1.5]
        weights = None
    pos_weight = torch.tensor(positives, device="cuda").view(1, -1, 1, 1)
    for step in range(steps):
        windows = torch.randint(len(dataset) - length, (size, 1)) + torch.arange(length)
        batch = dataset[windows].cuda().permute(0, 3, 1, 2)
        inputs, target = batch[:, :channels].float(), batch[:, channels:].float()
        # Vary spectral gain and harmonic balance across training examples.
        gain = 1 + (.12 if strings else .16) * torch.randn(size, 1, 1, 1, device="cuda")
        inputs[:, 8:43] *= gain
        inputs[:, 8:35] += (.03 if strings else .045) * torch.randn(size, 27, 1, 1, device="cuda")
        if strings:
            inputs[:, 58:63] *= gain
            inputs[:, 63:] += .11 * torch.randn(size, 1, 1, 1, device="cuda")
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.float16):
            loss = F.binary_cross_entropy_with_logits(model(inputs), target, weight=weights,
                                                      pos_weight=pos_weight)
        scale.scale(loss).backward()
        scale.step(optimizer)
        scale.update()
        schedule.step()
        if (step + 1) % 900 == 0:
            print(f"Step {step + 1}/{steps}, loss {loss.item():.4f}", flush=True)
    return model.cpu()


def dataset(root, *, strings=False):
    takes = [training_data(*recording(*example), strings=strings) for example in examples(root)]
    if len(takes) != 149:
        raise ValueError("Expected 140 acoustic performances and nine electric endings")
    # Sample the much smaller electric collection twice.
    takes.extend(takes[-9:])
    real_frames = sum(map(len, takes))
    if not strings:
        takes.extend(training_data(*example) for example in exercises())
    return torch.from_numpy(np.concatenate(takes)), real_frames


def train(root, destination):
    if not torch.cuda.is_available():
        raise RuntimeError("Training requires CUDA. Studio inference uses the CPU.")
    acquire(root, download=False, extended=True)
    data, real_frames = dataset(root)
    models = torch.nn.ModuleList([fit(data[:real_frames]), fit(data)])
    del data
    string_data, _ = dataset(root, strings=True)
    models.append(fit(string_data, strings=True))
    state = {key: value.numpy() for key, value in models.state_dict().items()}
    destination.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(destination, **state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    default_dataset = Path(".benchmark/datasets/real")
    if not default_dataset.exists() and Path(".benchmark/real").is_dir():
        default_dataset = Path(".benchmark/real")
    parser.add_argument("--dataset", type=Path, default=default_dataset)
    parser.add_argument("--output", type=Path, default=Path(".benchmark/training/guitar.npz"))
    args = parser.parse_args()
    train(args.dataset, args.output)
