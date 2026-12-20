"""Original dual-mono classical duets with two real performance references."""
import json
from pathlib import Path

from .archive import acquire

URL = "https://zenodo.org/records/12802440/files/GuitarDuets.zip"
INDEX = Path(__file__).with_suffix(".json")


def prepare(root, download=False):
    files = json.loads(INDEX.read_text(encoding="utf-8"))
    songs = []
    for i in range(1, 9):
        key = f"demo{i}"
        for name in ("mix", "guitar1", "guitar2"):
            relative = f"{key}/{name}.wav"
            acquire(root / relative, files[relative], URL, download)
        songs.append(dict(
            id=key, title=f"GuitarDuets {key}", split="dev" if i <= 4 else "holdout",
            provenance="Glytsos, Garoufis, Zlatintsi and Maragos, GuitarDuets, "
                       "Zenodo 12802440, CC BY 4.0, Real/test, original mix",
            mix=f"{key}/mix.wav",
            guitars=[dict(id=name, audio=f"{key}/{name}.wav") for name in ("guitar1", "guitar2")],
        ))
    path = root / "multiguitar.json"
    path.write_text(json.dumps(dict(version=1, songs=songs), indent=2), encoding="utf-8")
    return path
