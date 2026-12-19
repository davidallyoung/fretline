"""Local second pass on an isolated guitar stem, predicting lead and residual rhythm."""
from functools import lru_cache
import hashlib
from pathlib import Path
import re

import numpy as np
import soundfile as sf
import torch

from demo import SR

# Dry Paint Dealer Undr's single-target Lead/Rhythm Mel-Band RoFormer (epoch 72).
URL = "https://huggingface.co/listra92/MyModels/resolve/aae55d81e0bce315bcb17bcf46c40f23cce41f5b/misc/model_mel_band_roformer_ep_72_sdr_3.2232.ckpt"
HASH = "b3c47bca33609ca1ba0bb2d2076410bfd1eb941b051b72afc1f3e24d12b17eef"
WEIGHTS = Path(__file__).resolve().parent / ".models" / "lead.ckpt"
WINDOW = 3 * SR


@lru_cache(maxsize=1)
def load_model():
    from bs_roformer.mel_band_roformer import MelBandRoformer, MaskEstimator

    WEIGHTS.parent.mkdir(exist_ok=True)
    if not WEIGHTS.exists():
        torch.hub.download_url_to_file(URL, str(WEIGHTS), hash_prefix=HASH)
    with WEIGHTS.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != HASH:
            raise ValueError("Unexpected lead model checksum.")
    # Match the training config. The PyPI implementation reserves sublayer 0
    # for optional linear attention, absent in the training implementation.
    model = MelBandRoformer(dim=384, depth=4, stereo=True, num_bands=60,
                            time_transformer_depth=1, freq_transformer_depth=1,
                            linear_transformer_depth=0, stft_hop_length=441,
                            flash_attn=True, match_input_audio_length=True)
    model.mask_estimators[0] = MaskEstimator(dim=384, dim_inputs=model.band_split.dim_inputs,
                                             depth=2, mlp_expansion_factor=2)
    state = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
    def key(name):
        return re.sub(r"^(layers\.\d+\.)([01])\.", lambda m: m[1]+str(int(m[2])+1)+".", name)
    model.load_state_dict({key(k): v for k, v in state.items()}, strict=True)
    return model.eval().to("cuda" if torch.cuda.is_available() else "cpu")


@torch.inference_mode()
def split_roles(path, out_dir, progress):
    """Crossfade three-second windows. Preserve exact timing through padding and trimming."""
    model = load_model()
    device = next(model.parameters()).device
    samples, sr = sf.read(path, dtype="float32", always_2d=True)
    assert sr == SR and samples.shape[1] == 2
    hop = WINDOW // 2
    audio = torch.from_numpy(samples.T.copy())
    padded = torch.nn.functional.pad(audio, (hop, WINDOW))
    windows = padded.unfold(1, WINDOW, hop).transpose(0, 1)
    predicted = torch.zeros_like(padded)
    weight = torch.hann_window(WINDOW)
    batch = 4 if device.type == "cuda" else 1
    for i in range(0, len(windows), batch):
        chunk = windows[i:i+batch].contiguous().to(device)
        result = model(chunk).float().cpu()
        for j, segment in enumerate(result):
            start = (i+j)*hop
            predicted[:, start:start+WINDOW] += segment * weight
        progress(min(i+batch, len(windows))/len(windows))
    lead = predicted[:, hop:hop+len(samples)].numpy().T
    if not np.isfinite(lead).all():
        raise ValueError("Invalid audio from guitar model.")
    rhythm = samples - lead
    gain = .96 / max(.96, np.max(abs(lead)), np.max(abs(rhythm)))
    for name, data in (("lead", lead), ("rhythm", rhythm)):
        sf.write(out_dir / f"{name}.wav", data * gain, sr)
    return ["lead", "rhythm"]
