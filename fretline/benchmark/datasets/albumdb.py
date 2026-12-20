"""Prepare full songs from the mixed stems of AlbumDB (CC BY 4.0)."""
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import Request, urlopen
import zlib

import numpy as np
import soundfile as sf

from fretline.audio import SR

URL = "https://zenodo.org/records/19683001/files/stems_mixed.zip"
INDEX = Path(__file__).with_name("albumdb.json")


def acquire(path, entry, download):
    if not path.exists() and download:
        start, length = entry["offset"], entry["length"]
        request = Request(URL, headers={"Range": f"bytes={start}-{start+length-1}"})
        with urlopen(request, timeout=120) as response:
            if response.status != 206:
                raise ValueError("Byte ranges unavailable, supply extracted AlbumDB stems locally")
            compressed = response.read(length)
        audio = zlib.decompressobj(-15).decompress(compressed, entry["size"] + 1)
        if sha256(audio).hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio)
    if sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {path.name}")


def prepare(root, songs, download=False, labels=None):
    manifest = []
    for song in songs:
        directory = root / "stems_mixed" / song["directory"]
        targets = []
        mix = None
        for name, entry in song["files"].items():
            path = directory / name
            acquire(path, entry, download)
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
        manifest.append(dict(id=song["id"], title=song["directory"][3:], split="dev",
                             provenance="Tom McKenzie, Eloi Moliner and Alec Wright, AlbumDB "
                                        "19683001, CC BY 4.0, sum of mixed stems",
                             mix=output.name, gain=float(scale), guitars=targets))
    path = root / "multiguitar.json"
    path.write_text(json.dumps(dict(version=1, songs=manifest), indent=2), encoding="utf-8")
    return path


def prepare_album(root, download=False):
    songs = json.loads(INDEX.read_text(encoding="utf-8"))
    labels = json.loads(INDEX.with_name("albumdb_notes.json").read_text(encoding="utf-8"))
    return prepare(root, songs, download, labels)
