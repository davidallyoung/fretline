"""Render Fretline's original, deterministic guitar benchmark v1."""
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from fretline.audio import SR


def _pluck(track, start, pitch, duration, *, muted=False, drive=1, glide=0):
    offset = round(start * SR)
    t = np.arange(round(duration * SR)) / SR
    midi = pitch + glide * np.clip((t - .05) / .18, 0, 1)
    phase = np.cumsum(2 * np.pi * 440 / SR * 2 ** ((midi - 69) / 12))
    tone = sum(np.sin(h * phase) * np.exp(-(h + 3) * t) / h for h in range(1, 10))
    env = np.clip(np.minimum(t * 1000, (duration - t) * 60), 0, 1)
    if muted:
        env *= np.exp(-28 * t)
    track[offset:offset+len(t)] += env * np.tanh(drive * tone)


def _take(song, beats, meter):
    size = round((beats[-1] + .6) * SR)
    guitar, drums, second = np.zeros((3, size))
    rng = np.random.default_rng(810)
    notes = []
    for index, beat in enumerate(beats):
        bar, step = divmod(index, meter)
        t = np.arange(SR // 5) / SR
        hit = .12 * rng.normal(size=len(t)) * np.exp(-36 * t)
        if step == 0:
            hit += np.sin(350*t - 9*np.exp(-44*t)) * np.exp(-15*t)
        start = round(beat * SR)
        drums[start:start+len(hit)] = hit

        if song == "repicks":
            pitch = (52, 55, 59, 52)[bar]
            # Pick four sixteenths, let a note ring, leave one beat silent.
            events = [(beat + .125*j, pitch) for j in range(4)] if step == 0 else []
            if step in (1, 3):
                events.append((beat, pitch + (7 if step == 1 else 0)))
        elif song == "changes":
            chord = ((48, 52, 55), (53, 57, 60), (55, 59, 62), (48, 52, 55))[bar]
            events = [(beat + .009*j, pitch) for j, pitch in enumerate(chord)]
            _pluck(second, beat + .08, chord[0] + 12, .31)
        else:
            events = [(beat, 64)] if step != 2 else []
        for time, pitch in events:
            glide = (2, -5, 0, 0)[bar] if song == "glides" and step == 1 else 0
            muted = song == "repicks" and step == 0
            _pluck(guitar, time, pitch, .11 if muted else .35, muted=muted,
                   drive=4 if song == "glides" else 1, glide=glide)
            # A gliding note has one picked attack and no new attack on arrival.
            notes.append(dict(start=round(time * SR) / SR, pitch=pitch))
    return notes, {"guitar": guitar, "drums": drums, "second": second}


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    cases = []
    for song, key, meter, technique, tone, subdivision in [
        ("repicks", 16, 4, "palm mute", "clean", "sixteenth"),
        ("changes", 0, 3, "strum", "clean", "quarter"),
        ("glides", None, 4, "bend and slide", "distorted", "quarter"),
    ]:
        intervals = np.full(meter * 4, .5)
        if song == "changes":
            intervals[6:] = .6
        beats = np.round(.25 + np.cumsum(intervals) - intervals, 5).tolist()
        notes, tracks = _take(song, beats, meter)
        paths = {}
        for name, samples in tracks.items():
            if np.any(samples):
                paths[name] = f"{song}-{name}.wav"
                samples /= 1.01 * np.max(abs(samples))
                sf.write(folder / paths[name], np.column_stack((samples, samples)), SR, "PCM_24")
        # Keep a harder mix of the same take inside its original split.
        for dense in ([False, True] if song == "changes" else [False]):
            recipe = {"guitar": dict(gain=.18 if dense else .5, pan=0),
                      "drums": dict(gain=.45 if dense else .28, pan=0)}
            if dense:
                recipe["second"] = dict(gain=.32, pan=.65)
            case_id = song + ("-dense" if dense else "")
            mix = sum(tracks[name][:, None] * level["gain"] *
                      np.clip([1 - level["pan"], 1 + level["pan"]], 0, 1)
                      for name, level in recipe.items())
            sf.write(folder / f"{case_id}.wav", mix, SR, "PCM_24")
            cases.append(dict(
                id=case_id, song=song, performance=song,
                split="holdout" if song == "glides" else "dev", quick=song == "repicks",
                start=0, end=len(mix) / SR, audio=paths["guitar"], mix=f"{case_id}.wav",
                isolated={name: paths[name] for name in recipe}, recipe=recipe,
                stem="electric-guitar", target="one", instruments=["electric-guitar", "drums"],
                tuning=[40, 45, 50, 55, 59, 64], capo=2 if song == "changes" else 0,
                channel="both", filter=0, detectors=["melody", "chords"],
                notes=notes, complete=[[0, len(mix) / SR]], precision_ms=1,
                beats=beats, downbeats=beats[::meter], signature=f"{meter}/4", key=key,
                bpm=round(60 * (len(beats)-1) / (beats[-1] - beats[0]), 1),
                technique=technique, tone=tone, tempo="120 to 100" if song == "changes" else 120,
                subdivision=subdivision, provenance="Fretline synthetic v1 (MIT), sample-clock labels",
            ))
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps(dict(version=1, cases=cases), indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(generate(Path(".benchmark/generated")))
