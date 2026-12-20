"""Prepare full songs from the mixed stems of AlbumDB (CC BY 4.0)."""
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from fretline.audio import SR
from .archive import acquire

URL = "https://zenodo.org/records/19683001/files/stems_mixed.zip"
INDEX = Path(__file__).with_name("albumdb.json")


def prepare(root, songs, download=False, labels=None, *, split="dev"):
    manifest = []
    for song in songs:
        directory = root / "stems_mixed" / song["directory"]
        targets = []
        mix = None
        for name, entry in song["files"].items():
            path = directory / name
            acquire(path, entry, URL, download)
            data, rate = sf.read(path, always_2d=True)
            if mix is None:
                mix = np.zeros_like(data)
            if rate != SR or data.shape != mix.shape or data.shape[1] != 2:
                raise ValueError(f"Unaligned stem {name}")
            mix += data
            if name.startswith("guitar_electric_"):
                part = path.stem.removeprefix("guitar_electric_")
                target = dict(id=part, audio=path.relative_to(root).as_posix())
                if labels is not None:
                    annotation = labels[song["id"]][part]
                    target["labels"] = dict(verified=True, precision_ms=50,
                                            provenance="Fretline manual spectral and listening checks",
                                            notes=[dict(start=t, pitch=p) for t, p in annotation["notes"]],
                                            complete=annotation.get("complete", []))
                targets.append(target)
        scale = .98 / np.max(np.abs(mix))
        output = root / (song["id"] + ".wav")
        sf.write(output, mix * scale, SR, subtype="PCM_24")
        manifest.append(dict(id=song["id"], title=song["directory"][3:], split=split,
                             provenance="Tom McKenzie, Eloi Moliner and Alec Wright, AlbumDB "
                                        "19683001, CC BY 4.0, sum of mixed stems",
                             mix=output.name, gain=float(scale), guitars=targets))
    path = root / "multiguitar.json"
    path.write_text(json.dumps(dict(version=1, songs=manifest), indent=2), encoding="utf-8")
    return path


def prepare_album(root, download=False, *, holdout=False):
    if holdout:
        songs = json.loads(INDEX.with_name("albumdb_holdout.json").read_text(encoding="utf-8"))
        return prepare(root, songs, download, split="holdout")
    songs = json.loads(INDEX.read_text(encoding="utf-8"))
    labels = json.loads(INDEX.with_name("albumdb_notes.json").read_text(encoding="utf-8"))
    return prepare(root, songs, download, labels)
