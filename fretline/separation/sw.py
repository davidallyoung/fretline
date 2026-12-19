"""BS-RoFormer SW-Fixed six-instrument inference on 44.1 kHz stereo mixes."""
from contextlib import ExitStack
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
import torch

from fretline.audio import SR
from fretline.paths import MODELS_DIR

WEIGHTS = MODELS_DIR / "sw.ckpt"
URL = ("https://huggingface.co/Blakus/bs_roformer_sw_6stem/resolve/"
       "main/BS-Rofo-SW-Fixed.ckpt")
SHA256 = "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e"
# Match the output order in BS-Rofo-SW-Fixed.yaml, not the Demucs order.
STEMS = ("bass", "drums", "other", "vocals", "guitar", "piano")
WINDOW = 588800
HOP = WINDOW // 2


def load_model():
    from bs_roformer.bs_roformer import BSRoformer

    WEIGHTS.parent.mkdir(exist_ok=True)
    if not WEIGHTS.exists():
        torch.hub.download_url_to_file(URL, str(WEIGHTS), hash_prefix=SHA256)
    with WEIGHTS.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("BS-RoFormer SW checksum mismatch. Replace .models/sw.ckpt.")
    model = BSRoformer(dim=256, depth=12, stereo=True, num_stems=len(STEMS),
                       time_transformer_depth=1, freq_transformer_depth=1,
                       stft_hop_length=512, mask_estimator_depth=2, flash_attn=True)
    state = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True, assign=True)
    return model.eval().to("cuda" if torch.cuda.is_available() else "cpu")


def _export(paths, out_dir, peak, progress):
    # Separated signals can exceed full scale even if the mix does not.
    # Keep the balance between tracks and never amplify quiet recordings.
    gain = min(1., .99 / max(peak, 1e-9))
    for index, path in enumerate(paths):
        converted = path.with_suffix(".pcm.wav")
        with sf.SoundFile(path) as source, sf.SoundFile(
            converted, "w", SR, 2, subtype="PCM_24"
        ) as dest:
            for block in source.blocks(blocksize=SR * 4, dtype="float32"):
                dest.write(block * gain)
        path.unlink()
        converted.replace(out_dir / path.name)
        progress(.96 + .04 * (index + 1) / len(paths))


@torch.inference_mode()
def separate(path, out_dir, progress):
    """Write synchronized WAVs with bounded memory and 50% Hann crossfades."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress(0.)
    with sf.SoundFile(path) as source, TemporaryDirectory(dir=out_dir) as tmp:
        if source.channels != 2 or source.samplerate != SR or not source.frames:
            raise ValueError("BS-RoFormer needs nonempty 44.1 kHz stereo audio.")
        model = load_model()
        device = next(model.parameters()).device
        weights = torch.hann_window(WINDOW).numpy()[:, None]
        paths = [Path(tmp) / (name + ".wav") for name in STEMS]
        with ExitStack() as stack:
            outputs = [stack.enter_context(sf.SoundFile(p, "w", SR, 2, subtype="FLOAT"))
                       for p in paths]
            tail = None
            peak = 0.
            for offset in range(-HOP, source.frames, HOP):
                # Reflect the boundaries so all retained samples get full context.
                source.seek(max(0, offset))
                block = source.read(WINDOW + min(0, offset), dtype="float32")
                left = max(0, -offset)
                block = np.pad(block, ((left, WINDOW - len(block) - left), (0, 0)),
                               mode="reflect")
                x = torch.from_numpy(block.T.copy()).unsqueeze(0).to(device)
                chunk = model(x)[0].cpu().transpose(1, 2).numpy()
                if not np.isfinite(chunk).all():
                    raise ValueError("BS-RoFormer returned invalid samples.")
                if tail is not None:
                    count = min(HOP, source.frames - offset)
                    mixed = tail[:, :count] + chunk[:, :count] * weights[:count]
                    peak = max(peak, float(np.abs(mixed).max()))
                    for file, samples in zip(outputs, mixed):
                        file.write(samples)
                    progress(.96 * (offset + count) / source.frames)
                tail = chunk[:, HOP:] * weights[HOP:]
        _export(paths, out_dir, peak, progress)
    return list(STEMS)
