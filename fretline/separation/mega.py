"""MVSep Mega 53. Decode a few output masks at a time on a 12 GB card."""
from contextlib import ExitStack
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
import torch

from fretline.audio import SR
from fretline.paths import MODELS_DIR
from fretline.telemetry import cache_lookup, stage

URL = "https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/download/v1.0.21/mvsep_mega_model_bs_roformer_53_stems_v1.ckpt"
SHA256 = "c62820893bbf86d4e734f966bd142d9157cfc8bb8e79e9d8f9ea553f3ff3519f"
WEIGHTS = MODELS_DIR / "mega.ckpt"
# Order from the official v1.0.21 YAML.
STEMS = tuple("""accordion acoustic-guitar back-vocal banjo bass bassoon bells bowed_strings
brass cello clarinet congas digital-piano dobro double-bass drums electric-guitar flute
french-horn glockenspiel guitar harmonica harp harpsichord hh keys kick lead-vocal mandolin
marimba oboe organ percussion piano saxophone sitar snare strings synth tambourine timpani
toms triangle trombone trumpet tuba ukulele viola violin vocals wind wind-chimes woodwind""".split())
WINDOW = 862 * 512
HOP = WINDOW // 2


@stage("mega.build")
def build_model():
    from bs_roformer.bs_roformer import BSRoformer, MaskEstimator
    model = BSRoformer(dim=256, depth=12, stereo=True, num_stems=0,
                       time_transformer_depth=1, freq_transformer_depth=1)
    # Large decoder weights can be assigned straight from the FP16 checkpoint.
    with torch.device("meta"):
        for _ in STEMS:
            model.mask_estimators.append(MaskEstimator(dim=256, dim_inputs=model.band_split.dim_inputs,
                                                       depth=2, mlp_expansion_factor=2))
    return model


def load_model(device):
    WEIGHTS.parent.mkdir(exist_ok=True)
    if not WEIGHTS.exists():
        with stage("mega.download"):
            torch.hub.download_url_to_file(URL, str(WEIGHTS), hash_prefix=SHA256)
    with stage("mega.verify"), WEIGHTS.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("Invalid MVSep checkpoint.")
    model = build_model()
    with stage("mega.checkpoint"):
        state = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
        model.load_state_dict(state, strict=True, assign=True)
        model.layers.float()
        model.final_norm.float()
        model.band_split.float()
        if device == "cpu":
            model.float()
    with stage("mega.to_device", device=device):
        return model.eval().to(device)


def estimates(model, stereo):
    """Run the shared encoder once, then invert four stereo spectrograms per batch."""
    window = model.stft_window_fn(device=stereo.device)
    spectrum = torch.stft(stereo, **model.stft_kwargs, window=window, return_complex=True)
    frames = spectrum.shape[-1]
    features = torch.view_as_real(spectrum.permute(2, 1, 0)).reshape(1, frames, -1)
    x = model.band_split(features)[0]
    for time_layer, band_layer in model.layers:
        x = time_layer(x.transpose(0, 1)).transpose(0, 1)
        x = band_layer(x)
    x = model.final_norm(x).to(next(model.mask_estimators.parameters()).dtype)
    for offset in range(0, len(STEMS), 4):
        masks = torch.stack([fn(x) for fn in model.mask_estimators[offset:offset+4]])
        masks = torch.view_as_complex(masks.float().reshape(len(masks), frames, -1, 2, 2))
        estimates = masks.permute(0, 3, 2, 1) * spectrum
        audio = torch.istft(estimates.flatten(0, 1), **model.stft_kwargs, window=window,
                            length=stereo.shape[-1])
        yield offset, audio.reshape(-1, 2, stereo.shape[-1]).cpu().numpy()


@torch.inference_mode()
def separate(path, out_dir, progress):
    """Stream overlap-add to disk. Omit nearly empty model outputs."""
    out_dir = Path(out_dir)
    out_dir.mkdir(exist_ok=True, parents=True)
    info = sf.info(path)
    if info.samplerate != SR or info.channels != 2:
        raise ValueError("Expected a stereo 44.1 kHz track.")
    if shutil.disk_usage(out_dir).free < 8 * info.frames * (len(STEMS)+1) + 512 * 1024**2:
        raise ValueError("Insufficient workspace space for the 53-instrument pass.")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    cached = WEIGHTS.exists()
    cache_lookup("mega.weights", cached)
    with stage("mega.load", device=device, weights_cached=cached):
        model = load_model(device)
    fade = np.sin(np.arange(HOP) * np.pi / WINDOW).astype("float32")**2
    tail = np.zeros((len(STEMS), 2, HOP), np.float32)
    energy = np.zeros(len(STEMS))
    loudest = np.zeros(len(STEMS))
    peaks = np.zeros(len(STEMS))
    total = 0.
    with TemporaryDirectory(dir=out_dir) as work:
        with stage("mega.inference", device=device), ExitStack() as stack:
            source = stack.enter_context(sf.SoundFile(path))
            outputs = [stack.enter_context(sf.SoundFile(Path(work)/(name+".wav"), "w",
                       samplerate=SR, channels=2, subtype="FLOAT")) for name in STEMS]
            for start in range(-HOP, info.frames, HOP):
                samples = np.zeros((WINDOW, 2), np.float32)
                source.seek(max(start, 0))
                source.read(out=samples[max(0, -start):])
                count = min(HOP, info.frames-start)
                total += np.sum(samples[:count]**2, dtype=np.float64) if start >= 0 else 0
                for offset, batch in estimates(model, torch.from_numpy(samples.T.copy()).to(device)):
                    for j, audio in enumerate(batch, offset):
                        if start >= 0:
                            data = (tail[j] + audio[:, :HOP] * fade)[:, :count]
                            power = float(np.sum(data**2, dtype=np.float64))
                            if not np.isfinite(power):
                                raise ValueError("Invalid output from MVSep.")
                            energy[j] += power
                            peaks[j] = max(peaks[j], np.max(np.abs(data)))
                            loudest[j] = max(loudest[j], power / HOP)
                            outputs[j].write(data.T)
                        tail[j] = audio[:, HOP:] * (1 - fade)
                progress(.94 * min(1., (start + 2*HOP) / (info.frames + HOP)))
        with stage("mega.write"):
            kept = []
            for j, name in enumerate(STEMS):
                temp = Path(work)/(name+".wav")
                if total > 0 and (energy[j] > total * 0.000063 or loudest[j] > total/info.frames * .001):
                    # Outputs are overlapping estimates. Protect each independent stem from clipping.
                    gain = min(1., .98 / peaks[j])
                    with sf.SoundFile(out_dir/(name+".wav"), "w", SR, 2, subtype="PCM_24") as dest:
                        for data in sf.blocks(temp, blocksize=SR*4, dtype="float32"):
                            dest.write(data * gain)
                    kept.append(name)
                temp.unlink()
                progress(.94+.06*(j+1)/len(STEMS))
            return kept
