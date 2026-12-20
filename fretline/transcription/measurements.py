"""The only tools exposed to a passage transcription session. All times are in ms."""
from math import isfinite

import numpy as np
from scipy.signal import find_peaks, stft

from fretline.audio import SR


def _tool(name, description, *fields):
    properties = {key: (dict(type="array", items=dict(type="number"), maxItems=160)
                        if key in ("centers_ms", "hz") else dict(type="number"))
                  for key in fields}
    return dict(type="function", name=name, description=description,
                inputSchema=dict(type="object", properties=properties, additionalProperties=False))


TOOLS = [
    _tool("energy_changes", "Candidate attacks as ms,strength. Optional frequency band, min_gap_ms "
          "(70), prominence (0.075), window_ms (32). Changes can include false peaks.",
          "low_hz", "high_hz", "min_gap_ms", "prominence", "window_ms"),
    _tool("spectrum", "Hann peak Hz/amplitude pairs by center time in ms. Supply centers_ms or "
          "a grid (default every 100 ms). Optional earlier_ms subtracts a preceding spectrum "
          "to find new notes. Default window 115 ms, 40–3000 Hz, 9 peaks.",
          "centers_ms", "start_ms", "stop_ms", "step_ms", "window_ms", "low_hz", "high_hz",
          "peaks", "earlier_ms"),
    _tool("partials", "Measure frequency/amplitude near harmonics of up to 12 candidate fundamentals "
          "in hz at centers_ms. Default 8 harmonics, 130 ms window and 6 Hz radius.",
          "centers_ms", "hz", "count", "window_ms", "width_hz"),
]


def _attacks(samples, args):
    size = int(SR * np.clip(args.get("window_ms", 32), 8, 180) / 1000)
    hop = round(.003 * SR)
    f, t, z = stft(samples, SR, nperseg=size, noverlap=size - hop)
    band = (f >= args.get("low_hz", 0)) & (f <= args.get("high_hz", 9000))
    energy = np.sqrt(abs(z[band]))
    flux = np.maximum(0, energy[:, 4:] - energy[:, :-4]).sum(0)
    flux /= max(1e-10, np.max(flux))
    distance = max(1, args.get("min_gap_ms", 70) * .001 * SR / hop)
    peaks = find_peaks(flux, distance=distance, prominence=args.get("prominence", .075))[0]
    return "ms, strength\n" + " ".join(f"{t[i+2]*1000:.1f},{flux[i]:.2f}" for i in peaks[:400])


FFT = 32768
RESOLUTION = SR / FFT


def _spectrum(samples, ms, window):
    mid, half = int(ms * SR / 1000), round(window * SR / 2000)
    data = samples[max(0, mid - half):max(0, mid + half)]
    if len(data) < 2:
        return np.zeros(FFT // 2 + 1)
    return abs(np.fft.rfft(data * np.hanning(len(data)), FFT)) * 40000 / len(data)


def _peak(z, i):
    left, center, right = z[i - 1:i + 2]
    delta = .5 * (left - right) / min(-1e-12, left + right - 2 * center)
    return f"{(i + np.clip(delta, -1, 1)) * RESOLUTION:.1f}/{center:.1f}"


def _frequencies(samples, args, partials):
    duration = 1000 * len(samples) / SR
    window = np.clip(args.get("window_ms", 130 if partials else 115), 12, 450)
    centers = args.get("centers_ms") or np.arange(
        np.clip(args.get("start_ms", 50), 0, duration),
        np.clip(args.get("stop_ms", duration), 0, duration), max(5, args.get("step_ms", 100)))
    for ms in centers[:160]:
        if not 0 <= ms <= duration:
            continue
        z = _spectrum(samples, ms, window)
        if partials:
            width = max(1, round(np.clip(args.get("width_hz", 6), 1, 36) / RESOLUTION))
            for hz in args["hz"][:12]:
                amps = []
                for n in range(1, int(np.clip(args.get("count", 8), 1, 30)) + 1):
                    i = round(hz * n / RESOLUTION)
                    if i - width < 1 or i + width >= len(z) - 1:
                        break
                    amps.append(_peak(z, i - width + np.argmax(z[i-width:i+width+1])))
                yield f"{ms:.1f} {hz:.2f} " + " ".join(amps)
        else:
            earlier = args.get("earlier_ms", 0)
            if earlier > 0:
                z = np.maximum(0, z - _spectrum(samples, ms - earlier, window))
            ids = find_peaks(z, distance=max(2, 1000 / window / RESOLUTION))[0]
            choices = [i for i in ids if args.get("low_hz", 40) <= i * RESOLUTION
                       <= args.get("high_hz", 3000) and z[i] > .05]
            top = sorted(choices, key=lambda i: -z[i])[:int(np.clip(args.get("peaks", 9), 1, 30))]
            yield f"{ms:.1f} " + " ".join(_peak(z, i) for i in top)


def measure(samples, name, args):
    from itertools import islice

    schemas = {t["name"]: t["inputSchema"]["properties"] for t in TOOLS}
    if name not in schemas or not isinstance(args, dict):
        raise ValueError("Invalid measurement")
    for field, value in args.items():
        kind = schemas[name].get(field, {}).get("type")
        values = value if kind == "array" else [value]
        if not kind or not isinstance(values, list) or len(values) > 160 or any(
                type(v) not in (int, float) or not -1e6 <= v <= 1e6 or not isfinite(v) for v in values):
            raise ValueError("Invalid parameter")
    if name == "energy_changes":
        return _attacks(samples, args)
    return "\n".join(islice(_frequencies(samples, args, name == "partials"), 160))[:21000]
