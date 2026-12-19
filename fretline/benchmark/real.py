"""Prepare a paired real guitar excerpt in a local benchmark directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZipFile
import zlib

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

from fretline.audio import SR

EGSET = "https://zenodo.org/records/11406378/files/"
VCSL = ("https://raw.githubusercontent.com/sgossner/VCSL/"
        "c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e/Membranophones/Struck%20Membranophones/")
FILES = {
    "01.wav": (EGSET + "01.wav", "f7d5bd85dfaf4e5262599cc5b07ff40ced6516690698021f16e1ce23a80d791d"),
    "01.jams": (EGSET + "01.jams", "a8d8741567cf5247b878800dc78ad9a6f5add784d01f2c1a7328e59d650f5ee1"),
    "bass.wav": (VCSL + "Bass%20Drum%201/BDrumNew_hit_v3_rr1_Sum.wav",
                 "a2d8829e8b2b59e8afb12fa396b01758827059339c2a84ad066d17b36c82d1ff"),
    "snare.wav": (VCSL + "Snare%20Drum,%20Modern%201/Snare2_HitSN_v3_rr1_Mid.wav",
                  "3d71765aa0d1e13260abeb003720aef0841432df601883177bf70e97d9af6c99"),
}
END = 5.95
EXCERPT = 8
GUITARSET = "https://zenodo.org/records/3371780/files/"
ELECTRIC = {
    "02.jams": "a50fb3a0c43b689da17c665c2c88639693357136dabc4c305274f0c214898bbd",
    "02.wav": "1f58d1b81669f559aeb1d6d53a3f83ebfd93627f4c1cc525884827d789ff428a",
    "03.jams": "d880a33c0ca549516396008e8e0743a17f71d8c6815c4ed3fe1f81bcca6407e3",
    "03.wav": "5853a7816cdb2780e674b51a9b61f5e70bd4d3b748037e712da9eaafb520ed97",
    "04.jams": "68d5c24779002f9e9c30cde71d88f1cd772031382f9ae3ce75f99f6e5470dd8d",
    "04.wav": "a5985aea3379e4a0fbe8cb7126c96e0f88517367823e3f6eaed84a7db438af2b",
    "05.jams": "bd9437c0ce51175aeb75c5671ffba31f5778999689c02872e80de3f966ac9f3c",
    "05.wav": "8b53f0648c1a71d5f63031d56d6c792f3be3accadbf50300463982dae453dae6",
    "06.jams": "ac52f065eac573fc6557c47cfd57d75d1e3ed4e8f04fdb6d23b11e44a9c330cc",
    "06.wav": "b892b6d70bb631b16cb33023bbdf3fe15174b76ecf373eb53ec7d3b664f8da4d",
    "07.jams": "8790d6e6fa8054a195bedf8797d86093be425a0790d68d337ce99069d9fdc40c",
    "07.wav": "db1585f1b4d6c2328d86df3d846bb9cbce01f8717cfd3a8cda17ff10ee84f884",
    "08.jams": "2fcbee4456d8aa97f27c7633ab60029e37a9365efa91d00296c2e4c152a2b0a5",
    "08.wav": "dcfb753349cb0a2bd6bba1baad0b4753b2b3ce81977633494b6186ccf8144020",
    "09.jams": "3cd5b0e35999bfcffee396e717c8ddc0057700aaa63c4db93ab04dbad455f24a",
    "09.wav": "2ec581885346b8180b9f58898fc923a45f742072b96eb0a14b7faaa8bd752309",
    "10.jams": "2ea2e1fe0ff0613d257e6c422903ac86497265d8486ca0afb90f3f2668d84dff",
    "10.wav": "d862abfa41f94a8875de82eea3fc7b65194fdc3c87e99b15975a796de2310c0f",
    "11.jams": "330f44c21c1c60a8bf2e395f0b0182cff05d9ef204d3caf2e9f9344779e57df5",
    "11.wav": "a8f2f28bc077ce15974827150286f76738ecc9dfd982e26abe34e1bb20381acb",
    "12.jams": "8d6aeffdd11ea957908ca486e6b3e9472b68adccae63ab676a550a7decec90fb",
    "12.wav": "ab5e061e449ba1ec2ab04c9e1bff0ab0f14aa7623ccef45b035553ac33976d3c",
}

# Raw DEFLATE member offsets and lengths from these immutable Zenodo ZIPs.
# Fetch only the selected excerpts' source files, avoiding a 1.3 GB download.
IDMT = "https://zenodo.org/records/7544110/files/IDMT-SMT-GUITAR_V2.zip"
TECHS = "https://zenodo.org/records/14963133/files/P3_music.zip"
MEMBERS = {
    "country_1_110BPM.csv": (IDMT, 1238210835, 446,
                             "bf89e5d9c10255a4d9ff2806488a18d3869d317cba53a03f596af5d24126da28"),
    "country_1_110BPM.wav": (IDMT, 1238244325, 1598422,
                             "f23bd15b5914bfea304d424bbd318915dc0455cac2f37f33e25e8cc01681057a"),
    "country_1_150BPM.csv": (IDMT, 1140430326, 466,
                             "343769f50c5b9845eed49907a059523a8674070f78071a9804802c5ac6a294c1"),
    "country_1_150BPM.wav": (IDMT, 1140464148, 1126501,
                             "4111a298b65a739ab85be6f93eb270c5c4db4b3fb362b5baf0dd27c170b2a48e"),
    "micamp_01.wav": (TECHS, 51059633, 6728549,
                      "41bf28b085781abdad7f27893a205fec769497eadc59b79db008fb37c081b66d"),
    "directinput_01.wav": (TECHS, 101421833, 9369892,
                           "b985af2acea79809f572c869a007bd4b5257d4684b0636f26bd09f6482f9d0eb"),
}


def _member(url, start, size):
    request = Request(url, headers={"Range": f"bytes={start}-{start+size-1}"})
    with urlopen(request, timeout=60) as response:
        if response.status != 206:
            raise ValueError("Byte ranges unavailable, supply extracted files locally")
        return zlib.decompressobj(-15).decompress(response.read(size), 21_000_000)


def acquire(root, download, extended=False):
    files = FILES | (MEMBERS if extended else {})
    if extended:
        files.update({name: (EGSET + name, digest) for name, digest in ELECTRIC.items()})
        files["annotation.zip"] = (GUITARSET + "annotation.zip",
                                   "8daa02e6417ccca1685feb44b135e95928ad7037e5032ecb326b5791856fda99")
        files["audio_mono-mic.zip"] = (GUITARSET + "audio_mono-mic.zip",
                                       "237cdc58353d25c3c9683f4565a0f1cf2db30a9051abca545a919f8f1296dc28")
    with TemporaryDirectory(dir=root) as work:
        for name, (url, *bounds, expected) in files.items():
            path = root / name
            source = path
            if not path.exists():
                if not download:
                    raise FileNotFoundError(f"Missing {name}. Supply it locally or use --download.")
                source = Path(work) / name
                if bounds:
                    source.write_bytes(_member(url, *bounds))
                else:
                    with urlopen(url, timeout=180) as response, source.open("wb") as dest:
                        shutil.copyfileobj(response, dest)
            with source.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise ValueError(f"Unexpected SHA-256 for {name}")
            if source != path:
                source.rename(path)


def additional_cases(root):
    defaults = dict(channel="both", filter=0, detectors=["melody", "chords"], quick=False,
                    target="one", stem="electric-guitar", tuning=[40, 45, 50, 55, 59, 64],
                    capo=0, precision_ms=50)
    for tempo, start, end in [(110, 6.45, 9.7), (150, 4.7, 7.06)]:
        name = f"country_1_{tempo}BPM"
        attacks = []
        for line in (root / f"{name}.csv").read_text().splitlines():
            time = float(line.split(",")[0])
            # IDMT labels individual strings in some strums, without pitches.
            if start <= time < end and (not attacks or time > attacks[-1]["start"] + .040):
                attacks.append({"start": time})
        yield dict(defaults, id=name, song="idmt-country-1", performance=name, split="holdout",
                   audio=f"{name}.wav", start=start, end=end, attacks=attacks, complete=[[start, end]],
                   tempo=tempo, technique="strum", subdivision="eighth",
                   provenance="IDMT-SMT-Guitar 7544110 subset 4 Ibanez 2820 onset CSV")
    for tone in ("directinput", "micamp"):
        # Partial transcription by inspecting the two recordings together (see docs).
        yield dict(defaults, id=f"techs-{tone}", song="techs-01", performance="techs-p3-01",
                   split="dev", audio=f"{tone}_01.wav", start=0, end=4.8, tone=tone,
                   notes=[dict(start=.81, pitch=59), dict(start=1.63, pitch=42),
                          dict(start=2.46, pitch=43), dict(start=3.34, pitch=59),
                          dict(start=4.11, pitch=44, uncertain=True)],
                   complete=[], provenance="Guitar-TECHS 14963133 P3 music 01, spectral spot checks")


def variations(root, case, guitar, drums):
    """Vary one factor at a time, leaving the target take and clock untouched."""
    # The last two bars reprise the opening phrase at the same tempo.
    second, rate = sf.read(root / "01.wav", start=24 * 48000, frames=round(END * 48000))
    second = resample_poly(second, SR, rate)
    sf.write(root / "second.wav", second, SR, subtype="FLOAT")
    for variant in ("quiet", "offbeat", "duet"):
        gain = .25 if variant == "quiet" else .7
        delay = round(SR * .1875) if variant == "offbeat" else 0
        backing = np.pad(drums, ((delay, 0), (0, 0)))[:len(guitar)]
        mix = gain * guitar + .35 * backing
        recipe = dict(guitar=dict(gain=gain, pan=0), drums=dict(gain=.35, pan=0, delay_frames=delay))
        if variant == "duet":
            recipe["second"] = dict(gain=.5, pan=.65, source_start=24)
            mix += .5 * second * [.35, 1]
        name = f"mix-{variant}.wav"
        if np.max(abs(mix)) >= 1:
            raise ValueError("Mix exceeds PCM headroom")
        sf.write(root / name, mix, SR, subtype="FLOAT")
        yield dict(case, id=case["id"] + "-" + variant, quick=False, mix=name, recipe=recipe)


def note_labels(annotations, end):
    # Simultaneous unisons on two strings (EGSet12 06) are one sounding
    # pitch. Preserve every distinct onset, including rapid re-picks.
    events = {(n["time"], round(n["value"]))
              for a in annotations if a["namespace"] == "note_midi"
              for n in a["data"] if 0 <= n["time"] < end}
    if not events:
        raise ValueError("No note_midi labels in the selected excerpt")
    return [dict(start=t, pitch=p) for t, p in sorted(events)]


def acoustic_cases(root):
    with ZipFile(root / "annotation.zip") as labels, ZipFile(root / "audio_mono-mic.zip") as audio:
        # Each style has three charts in two keys/tempos. Rotate the six
        # performers across those versions, alternating accompaniment and solo.
        charts = sorted(n[3:-10] for n in labels.namelist() if n.startswith("00_") and n.endswith("_solo.jams"))
        if len(charts) != 30:
            raise ValueError("Expected the 30 GuitarSet 1.1.0 chart versions")
        for index, chart in enumerate(charts):
            style, player = divmod(index, 6)
            role = "solo" if (player + style) % 2 else "comp"
            take = f"{player:02d}_{chart}_{role}"
            song, tempo, _ = chart.split("-")
            key = "guitarset-" + take
            annotations = json.loads(labels.read(take + ".jams"))["annotations"]
            notes = note_labels(annotations, EXCERPT)
            wav = key + ".wav"
            (root / wav).write_bytes(audio.read(take + "_mic.wav"))
            yield dict(id=key, song="guitarset-" + song, performance=key,
                       split="holdout" if song.endswith("3") else "dev", quick=index < 2,
                       audio=wav, target="one", stem="acoustic-guitar",
                       start=0, end=EXCERPT, complete=[[0, EXCERPT]], precision_ms=50,
                       notes=notes, channel="both", filter=0, detectors=["melody", "chords"],
                       tuning=[40, 45, 50, 55, 59, 64], capo=0, tone="acoustic",
                       tempo=int(tempo), technique=role,
                       provenance=f"GuitarSet 1.1.0 3371780 {take} mic, per-string note_midi")


def electric_case(root, number):
    take = f"{number:02d}"
    annotations = json.loads((root / f"{take}.jams").read_bytes())["annotations"]
    end = END if number == 1 else EXCERPT
    tempo = next(a["data"][0]["value"] for a in annotations if a["namespace"] == "tempo")
    guitar, rate = sf.read(root / f"{take}.wav", frames=round(end * 48000))
    guitar = resample_poly(guitar, SR, rate)
    drums = np.zeros_like(guitar)
    for offset, name in enumerate(("bass.wav", "snare.wav")):
        hit, rate = sf.read(root / name)
        hit /= np.max(abs(hit))
        for beat in range(offset, int(np.ceil(end * tempo / 60)), 2):
            start = round(beat * 60 / tempo * SR)
            section = drums[start:start + len(hit)]
            section += hit[:len(section)]
    prefix = "" if number == 1 else f"egset12-{take}-"
    mix = .7*guitar + .35*drums
    if np.max(abs(mix)) >= 1:
        raise ValueError(f"Mix exceeds PCM headroom for EGSet12 {take}")
    for name, audio in (("direct", guitar), ("drums", drums), ("mix", mix)):
        sf.write(root / f"{prefix}{name}.wav", audio, SR, subtype="FLOAT")
    key = f"egset12-{take}"
    case = {
        "id": key, "song": key, "performance": key,
        "split": "holdout" if number > 9 else "dev", "quick": number <= 2,
        "audio": prefix + "direct.wav", "mix": prefix + "mix.wav",
        "target": "one", "stem": "electric-guitar", "instruments": ["electric-guitar", "drums"],
        "recipe": {"guitar": {"gain": .7, "pan": 0}, "drums": {"gain": .35, "pan": 0}},
        "start": 0, "end": end, "notes": note_labels(annotations, end), "complete": [[0, end]], "precision_ms": 50,
        "tuning": [40, 45, 50, 55, 59, 64], "capo": 0, "channel": "both",
        "filter": 0, "detectors": ["melody", "chords"], "tempo": tempo, "tone": "amp",
        "technique": "mixed",
        "provenance": f"EGSet12 11406378 {take} note_midi, VCSL c1ea7bcc bass and snare",
    }
    if number == 1:
        case["subdivision"] = "eighth"
    return case, guitar, drums


def prepare(root, extended=False, variants=False):
    case, guitar, drums = electric_case(root, 1)
    cases = [case]
    if extended:
        cases.extend(electric_case(root, n)[0] for n in range(2, 13))
        cases.extend(acoustic_cases(root))
        cases.extend(additional_cases(root))
    if variants:
        cases.extend(variations(root, case, guitar, drums))
    name = "extended" if extended else "manifest"
    manifest = root / (name + ("-variants" if variants else "") + ".json")
    manifest.write_text(json.dumps({"version": 1, "cases": cases}, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing public inputs")
    parser.add_argument("--extended", action="store_true",
                        help="All EGSet12 takes, 30 GuitarSet performances, IDMT and Guitar-TECHS (~820 MB)")
    parser.add_argument("--variants", action="store_true", help="Vary the paired EGSet12 mix")
    args = parser.parse_args()
    root = Path(".benchmark/real")
    root.mkdir(parents=True, exist_ok=True)
    acquire(root, args.download, args.extended)
    print(prepare(root, args.extended, args.variants))
