"""Build a paired holdout from a local, extracted MoisesDB song."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from fretline.audio import SR


def prepare(song, output, start, end, labels=None):
    """Keep the original time base. Trim only the tail past the requested end."""
    if not 0 <= start < end <= 600 or end < 1:
        raise ValueError("Choose an excerpt within a 1–600 second decoded song")
    if labels is not None and (labels.get("verified") is not True or
                               labels.get("precision_ms") not in (10, 20, 50)):
        raise ValueError("Verify labels against the guitar stem and set precision_ms first")

    metadata = (song / "data.json").read_bytes()
    name = "moises-" + sha256(metadata).hexdigest()[:16]
    frames = round(end * SR)
    direct = np.zeros((frames, 2), dtype="float32")
    mix = np.zeros_like(direct)
    for stem in json.loads(metadata)["stems"]:
        for track in stem["tracks"]:
            path = song / stem["stemName"] / f"{track['id']}.{track['extension']}"
            if not path.resolve().is_relative_to(song.resolve()):
                raise ValueError("Track outside MoisesDB song")
            data, rate = sf.read(path, frames=frames, dtype="float32", always_2d=True)
            if (rate != SR or data.shape[1] not in (1, 2) or len(data) < frames
                    or not np.isfinite(data).all()):
                raise ValueError("Choose a common excerpt in mono or stereo 44.1 kHz tracks")
            mix += data
            if stem["stemName"] == "guitar":
                direct += data

    section = slice(round(start * SR), frames)
    if not np.any(direct[section]) or np.array_equal(mix[section], direct[section]):
        raise ValueError("Choose an excerpt with both guitar and backing")
    scale = float(.98 / max(np.abs(mix).max(), np.abs(direct).max()))
    case = dict(
        id=name, song=name, performance=name, split="holdout", quick=False,
        audio="direct.wav", mix="mix.wav", target="all", stem="guitar",
        recipe=dict(guitar=dict(gain=1, pan=0), common_gain=scale),
        start=start, end=end, tuning=[40, 45, 50, 55, 59, 64], capo=0,
        channel="both", filter=0, detectors=["melody", "chords"],
        provenance="MoisesDB local, sum of original guitar tracks and full band",
    )
    if labels is not None:
        for key in ("notes", "attacks", "complete", "precision_ms", "tuning", "capo"):
            if key in labels:
                case[key] = labels[key]
        case["provenance"] += ", locally verified against isolated guitar"
    output.mkdir(parents=True, exist_ok=False)
    for key, data in (("audio", direct), ("mix", mix)):
        sf.write(output / case[key], data * scale, SR, subtype="FLOAT")
    manifest = output / "manifest.json"
    manifest.write_text(json.dumps(dict(version=1, cases=[case]), indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("song", type=Path, help="Folder containing data.json")
    parser.add_argument("output", type=Path, help="New directory under .benchmark")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float, required=True)
    parser.add_argument("--labels", type=Path, help="Verified local JSON annotations")
    args = parser.parse_args()
    labels = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else None
    print(prepare(args.song, args.output, args.start, args.end, labels))
