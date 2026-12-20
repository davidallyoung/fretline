# Can we separate two guitars with no stereo cues?

[All benchmarks](README.md) · [Electric guitars in rock songs](multiguitar.md) · [Audio guidance](guidance.md)

Use the original classical guitar duets as a separate stress test. All eight
real test mixes contain two identical channels. A stereo splitter has no left
or right evidence to work with. Both references are active in 3,038 of 3,155
non-overlapping 100 ms blocks, counting a block within 40 dB of that
guitar's peak block RMS as active.

## Reproduce the experiment

From the repository root with the project environment active, run the
following commands. The downloader fetches only the 24 WAVs in `Real/test`
(about 95 MB compressed) and verifies [each hash](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/guitarduets.json).
If byte ranges are unavailable, copy the eight `demo*` folders from
`GuitarDuets/Real/test` into `.benchmark/datasets/guitarduets` and omit
`--download`. Keep the original mixes and their exact clocks.

```powershell
python -m fretline.benchmark prepare guitarduets --download
$duets = ".benchmark/datasets/guitarduets/multiguitar.json"
python -m fretline.benchmark multiguitar $duets .benchmark/runs/guitarduets/dev --mono-duet
python -m fretline.benchmark multiguitar $duets .benchmark/runs/guitarduets/holdout --mono-duet --subset holdout
Start-Process .benchmark/runs/guitarduets/holdout/index.html
```

The source is [GuitarDuets](https://zenodo.org/records/12802440), Glytsos,
Garoufis, Zlatintsi and Maragos, CC BY 4.0. The [paper](https://arxiv.org/abs/2507.01172)
describes seven bleed-free test tracks. We found eight numbered test folders
and cannot identify which seven were intended. Demos 1–4 were used for
development. We froze the harmonic settings before scoring demos 5–8.
This is a Fretline split within one release. All eight had already been
checked for stereo content. The real recordings have isolated audio but no
verified note or fingering labels. The synthetic duets include MIDI and
are outside this comparison.

## What the report measures

The mono experiment bypasses full-band separation. It compares a single
unsplit output, a soft 220 Hz crossover, and the [harmonic splitter](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar/harmonic.py).
The splitter estimates locally prominent pitches using up to six harmonics,
compensates for broad changes in tone and level, and smooths the mask in time.
The second output is the residual. Both pieces retain the original timing.
A player can move between foreground and background during a piece.

Use the same [one-to-one assignment](multiguitar.md#how-to-interpret-the-numbers)
for the whole performance. The change in SI-SDR compares each assigned
estimate to the original mix against the same guitar reference. Positive
values mean better isolation relative to that mix. The report shows coverage
and leaves missing measurements blank. Each row below includes eight assigned
parts, one run per method and group. The detector uses Chords, Both channels,
Balanced (0.5), standard tuning and no capo.

| Recordings | Method | Mean change | Median change | Tab F1 vs intended guitar | Tab F1 vs other guitar |
|---|---|---:|---:|---:|---:|
| Demos 1–4 | Crossover | −2.61 dB | −2.30 dB | 51.2% | 40.4% |
| Demos 1–4 | Harmonic | +1.59 dB | +1.75 dB | 65.5% | 55.3% |
| Demos 5–8 | Crossover | −1.84 dB | −1.22 dB | 53.2% | 39.8% |
| Demos 5–8 | Harmonic | +0.09 dB | −0.02 dB | 63.3% | 62.4% |

The harmonic method improved seven of eight development parts and only four
of eight held-back parts. Its estimated tab on demos 5–8 agrees nearly as
well with the opposite guitar as with the intended one. Both F1 scores use
the app's transcription of an isolated recording as a proxy. Shared pitches,
leakage and shared transcription errors can all raise agreement. Listen to
demo 8 at 0:07 for a passage where both estimates retain both lines.

## Other methods tried on demos 1–4

A local convolutional mask estimator trained on 12 separate real duets
outside `Real/test` used neighboring frames and harmonic frequency bins.
It gained 0.82 dB over the mix. A prototype that clustered
[SepTimbre](https://arxiv.org/abs/2509.12712) note embeddings and rebuilt
audio using harmonic masks lost 1.04 dB. These figures use the same assignment
and measure our prototypes. The [upstream model](https://github.com/madderscientist/timbreAMT/tree/main/septimbre)
targets note transcription. Neither model ships with Fretline. The commands
above reproduce only the mixture, crossover and harmonic comparisons.

A next test could condition a separator on a short passage selected by the
player, as in [audio-query separation](https://github.com/kwatcharasupat/query-bandit).
Swap the query between players and check that recovered notes follow it.
[AudioSep](https://arxiv.org/abs/2308.05037) accepts text descriptions.
An optional language model could help phrase a query, but any such test should
compare with plain user text, count extra attacks, and avoid using the model
to invent reference notes. This experiment sent no recordings to an API.
