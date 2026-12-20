"""Check example quality and evaluate the rest of each song with a fixed assignment."""
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import soundfile as sf

from fretline.audio import SR
from .metrics import sdr


def correlations(gram):
    """Squared correlation with the first signal, excluding silent comparisons."""
    power = np.maximum(0, gram.diagonal())
    return [sdr(min(1, gram[0, i]**2 / (power[0] * power[i])))
            if min(power[0], power[i]) > 1e-10 else None for i in range(1, len(power))]


def outside(paths, excluded):
    """Center all retained samples together, preserving absolute timing across gaps."""
    gram = np.zeros((len(paths), len(paths)))
    sums = np.zeros(len(paths))
    count = 0
    with ExitStack() as stack:
        files = [stack.enter_context(sf.SoundFile(p)) for p in paths]
        for start in range(0, files[0].frames, SR * 5):
            block = np.stack([f.read(SR * 5, always_2d=True).mean(axis=1) for f in files])
            keep = np.ones(block.shape[1], dtype=bool)
            for left, right in excluded:
                if left < start + len(keep) and right > start:
                    keep[max(0, left - start):right - start] = False
            block = block[:, keep]
            count += block.shape[1]
            sums += block.sum(axis=1)
            gram += block @ block.T
    return count / SR, correlations(gram - np.outer(sums, sums) / max(1, count))


def audit(result, guides, baseline, digest):
    """References enter here only after selection, separation and assignment."""
    routes = result["routes"]
    excluded = [(round(q["start"] * SR) - SR // 4, round(q["end"] * SR) + SR // 4)
                for item in guides.values() for q in item["examples"]]
    files = {v["path"]: v for v in [result["mix"], *routes[baseline]["unused"]]}
    for row in routes[baseline]["rows"]:
        if row["output"]:
            files[row["output"]["path"]] = row["output"]
    fixed = {row["output"]["path"]: i for i, row in enumerate(routes[baseline]["rows"]) if row["output"]}
    review = []
    for path, item in guides.items():
        prior = str(item["prior"].resolve())
        source = str(item["source"].resolve())
        i = fixed.get(prior)
        record = dict(name=path.stem, reference=i, source=files[source], prior=files[prior],
                      guided=dict(path=str(path.resolve()), sha256=digest(path)),
                      swapped=dict(path=str(item["control"].resolve()), sha256=digest(item["control"])),
                      examples=item["examples"], applied=item.get("applied", bool(item["examples"])))
        review.append(record)
        controls = {"prior": prior, "guided": path, "swapped": item["control"]}
        if "neutral" in item:
            neutral = item["neutral"]
            record["neutral"] = dict(path=str(neutral.resolve()), sha256=digest(neutral))
            controls["neutral"] = neutral
        if i is None:
            continue
        target = Path(result["direct"][i]["audio"]["path"])
        for example in record["examples"]:
            left, right = (round(example[k] * SR) for k in ("start", "end"))
            clip = np.stack([sf.read(p, start=left, stop=right, always_2d=True)[0].mean(1)
                             for p in (target, source)])
            clip -= clip.mean(axis=1, keepdims=True)
            example["sdr"] = correlations(clip @ clip.T)[0]
        seconds, values = outside([target, *controls.values()], excluded)
        record["outside_seconds"] = seconds
        record["outside_db"] = dict(zip(controls, values))
    result["guidance"] = review
