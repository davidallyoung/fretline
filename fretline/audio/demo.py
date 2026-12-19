"""Original 16-second rock loop for checking note recognition and separation."""
import numpy as np
import soundfile as sf

from fretline.audio import SR

RIFF = [
    [52, 59, 64, 67, 66, 64, 59, 55],
    [48, 55, 60, 64, 67, 64, 60, 55],
    [43, 50, 55, 59, 62, 59, 55, 50],
    [50, 57, 62, 66, 69, 66, 64, 62],
]


def synthesize(path):
    rng = np.random.default_rng(41)
    guitar, band = np.zeros((2, SR * 16))
    for bar, pitches in enumerate(RIFF * 2):
        for step, midi in enumerate(pitches):
            i = (bar * 8 + step) * SR // 4
            t = np.arange(SR // 4) / SR
            phase = 2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * t
            tone = sum(np.sin(phase * h + .15 * h) * np.sin(.64 * h)
                       * np.exp(-t * (3 + h)) / h for h in range(1, 18))
            env = np.clip(np.minimum(t * 600, (.25 - t) * 60), 0, 1)
            guitar[i:i+len(t)] = .58 * np.tanh(2.5 * tone) * env
            noise = rng.normal(size=t.size)
            drums = .038 * np.diff(noise, prepend=0) * np.exp(-45 * t)
            if step % 4 == 0:
                drums += .47 * np.sin(300 * t - 13 * np.exp(-50 * t)) * np.exp(-17 * t)
            if step % 4 == 2:
                drums += .2 * noise * np.exp(-21 * t)
            band[i:i+len(t)] += drums
            if step % 2 == 0:
                b = np.arange(SR // 2) / SR
                bass = 2 * np.pi * 440 * 2 ** ((pitches[0] - 81) / 12) * b
                band[i:i+len(b)] += .27 * np.sin(bass) * np.exp(-4 * b) * np.minimum(1, b * 90)
    echo = np.zeros_like(guitar)
    echo[3800:] = guitar[:-3800] * .07
    stereo = np.stack([guitar + band + echo, .82 * guitar + band + echo * 1.6], axis=1)
    sf.write(path, stereo / np.max(abs(stereo)) * .94, SR)
