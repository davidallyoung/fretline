"""Demucs six-instrument separation."""
import math
import os
from functools import lru_cache

import soundfile as sf
import torch

from fretline.audio import SR
from fretline.paths import MODELS_DIR

os.environ["TORCH_HOME"] = str(MODELS_DIR)


@lru_cache(maxsize=1)
def separator():
    from demucs.pretrained import get_model

    device = "cuda" if torch.cuda.is_available() else "cpu"
    return get_model("htdemucs_6s").to(device).eval(), device


def separate(source, dest, progress):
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
