# Separating two electric guitars before transcription

[All benchmarks](README.md)

Keep the combined electric stem. When two guitar phrases overlap at distinct
stereo positions, try a pair of estimates fitted to the passage and transcribe
each independently. The largest benefit in this experiment came when **both
guitars were on the same side**. The experiment is offline. It leaves the studio,
model downloads and saved sessions unchanged.

## Why the parts get mixed

[Mega](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/mega.py) has one output for electric guitar.
Returning two performances there is consistent with its training target.
[Left, Center and Right](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/spatial.py) are estimates from
that output using relative levels and phase. One phrase can span two estimates,
or two performers can occupy one. Each estimate is already duplicated across
both channels. Start from the original stereo electric stem.

[Detection](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/transcription/detection.py) converts the selected
sound to mono, normalizes it and finds notes. A filter can discard a weak note
from either player. By the time [fingering](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/tablature/fingering.py)
sees two simultaneous notes, both could legitimately belong to one chord.

## Listening test

In the [example at 1:25](https://www.youtube.com/watch?v=VyaHFwMj3_M&t=85s),
listen for a descending line, a brief flourish and a held note over a repeated
picked figure. The fresh import matched the cached decoded mix byte for byte.
The mix and saved Mega estimates have 7,297,992 frames each at 44.1 kHz stereo.
I used seconds 65–105 for context and compared the same excerpt across outputs.
For listening, I matched RMS on seconds 84–94. Measurements used original gains.

- Around 1:10–1:14 the picked figure is exposed. A retains it. B has faint,
  watery residue. B's RMS here is 25 dB below its own level at 1:25–1:30.
  This is a level comparison without isolated references.
- At 1:25–1:30 the combined part contains both phrases. Left retains some of
  the moving line. Center and Right each carry portions of that line. A favors
  the picked figure with some bleed. B follows the moving line through the hold.
  The acoustic estimate has separate rhythmic strumming.
- With Chords, Both, Balanced (0.5), standard tuning, no capo and the same
  electric-guitar fingering settings on every clip, 17 placed notes start
  during [85, 90) on combined, 21 on Left, 4 on Center, 6 on Right, 17 on A
  and 6 on B. B holds MIDI 63 from 86.94 to 90.01 seconds. A keeps repeated
  attacks under that sustain. B misses a possible attack near 86.35 that Right
  retains. Some attacks appear in both estimates. The studio takes and exact
  tab are unknown, so these counts describe behavior and cannot establish accuracy.

## Controlled test

The [existing duet](real.md#change-one-part-of-the-mix) scores one
target. This experiment scores **both**. Pair the first eight seconds of
[EGSet12](https://zenodo.org/records/11406378) development takes 02+03, 04+05,
06+07 and 08+09. See [credits and preparation](real.md). Each mix
adds the first take at 0.65, the second at 0.55 and the first take's drum
backing at 0.35. Multiply each stereo guitar by the channel gains below.
Run Mega once per mix, then evaluate the same electric estimate through both
splitters. These are artificial duets with independent performances, a shared
player and no attempt to align the songs musically.

| Layout | A gains (L, R) | B gains (L, R) | Combined F1 | Current selected F1 | Fitted pair F1 | Current → fitted median SI-SDR |
|---|---|---|---:|---:|---:|---:|
| Opposite sides | 1, .25 | .25, 1 | .498 | .907 | .910 | 16.98 → 15.18 dB |
| Both left | 1, .15 | 1, .55 | .501 | .684 | .915 | 6.90 → 15.15 dB |
| Left and slightly right | 1, .25 | .75, 1 | .497 | .857 | .905 | 14.48 → 15.48 dB |
| Both centered | 1, 1 | 1, 1 | .510 | .509 | No split | −0.01 dB → no split |

Each row has 322 reference notes across eight targets. Direct isolated takes
score .935. The current selection uses the isolated reference to choose the
highest mono SI-SDR from combined, Left, Center and Right for each target,
allowing reuse. This gives the current system information unavailable in the
app. It optimizes waveform similarity, which can disagree with note F1.
The fitted pair always maps A to the less rightward guitar. There is no
reference-based reassignment. A centered abstention leaves the combined
stem available. Never count abstentions as clean separations.

| Layout | Current misses | Fitted misses | Current extras | Fitted extras |
|---|---:|---:|---:|---:|
| Opposite sides | 28 | 30 | 32 | 28 |
| Both left | 45 | 31 | 211 | 23 |
| Left and slightly right | 35 | 31 | 61 | 30 |

The [note scorer](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/scoring/notes.py) matches placed notes one to
one by exact sounding MIDI pitch and onset within 50 ms. F1 pools matches,
misses and extras within each row. The benchmark uses Chords, Both, **All
detections**, standard tuning, no capo and electric-guitar fingering throughout.
SI-SDR compares mean-centered mono audio with the matching take. The same
performances recur in each layout. These development results do not measure
generalization to commercial mixes. The small opposite-side difference gives
little reason to replace the current outputs.

Two local Mega runs with the same checkpoint produced identical results
for all 120 per-target comparisons. Reapplying the overlap check to the
saved stems left every accepted waveform unchanged at float32 precision.

## Reproduce

Run in the project environment. For the preview, save the stereo **Electric
guitar** WAV as `.benchmark/electric.wav`. Choose a short passage with context.
Output time zero corresponds to the specified start. The two float WAVs sum
to the mono average of the input. Normalize listening copies separately.

```powershell
python -m fretline.benchmark duet preview .benchmark/electric.wav .benchmark/runs/duet/preview --start 65 --end 105
```

For the controlled run, prepare the [extended set](real.md) and use
an existing verified Mega checkpoint. Choose a fresh output directory. The
16 mixes, estimates and per-target `scores.json` stay local.

```powershell
python -m fretline.benchmark duet benchmark .benchmark/datasets/real .benchmark/runs/duet/baseline --weights .models/mega.ckpt
python -m unittest tests.benchmark.test_duet
```

[The probe](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar/duet.py) uses the studio's 4,096-sample window
and 1,024-sample hop. Smooth each channel's power over three frames. Fit two
amplitude-weighted median angles to the ratio of channel magnitudes in
half-degree bins. Interpolate between them with complementary squared weights.
These angles describe channel balance, without identifying people or roles.

The provisional gates require 15% of histogram weight per group, 12 degrees
between medians and simultaneous energy. For the last check, sum the smaller
masked power in each frame and require at least 5% of total input power.
Without this check a single guitar switching from (1, .25) to (.25, 1) at
four seconds split on all eight direct takes. With it, all eight changes and
all eight unchanged solo controls abstained. The gate can also reject a quiet
second guitar. Stereo effects, phase cancellation, double tracking, moving
parts and three or more guitars remain open problems.

## What to test next

1. **Offer a passage preview first.** Keep the original and existing positions
   available. Let a player audition A and B, then request a tab for one. Preserve
   absolute times and give each output its own detector cache key. The app's
   guitar refinement currently checks an explicit list of part names. Route
   new parts through the same guitar model. For longer songs, match overlapping
   windows by timbre and note continuity and count identity swaps across rests.
2. **Treat shared positions as a separate experiment.** [Avendano's stereo
   method](https://www.ee.columbia.edu/~dpwe/papers/Aven03-unmix.pdf) motivates
   time-frequency pan masks. [SpaIn-Net](https://arxiv.org/abs/2202.07523)
   tests conditioning on position with two guitars in simulated mixes. Neither
   supplies an independent spatial cue for coincident parts. Compare a local
   two-output model trained with either ordering of the reference tracks,
   with and without a note prediction objective. [GuitarDuets](https://arxiv.org/abs/2507.01172)
   reports a small gain with predicted notes on real classical duets and a
   regression on synthesized ones. Electric guitars need their own evaluation.
3. **Test real multitracks before enabling automatic splitting.** Preserve
   individual track IDs from [MoisesDB](https://archives.ismir.net/ismir2023/paper/000073.pdf)
   under its [dataset terms](https://github.com/moises-ai/moises-db). The
   [current importer](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/moises.py) sums guitar tracks.
   Review mic pairs, effects returns and doubles by ear. Hold out complete
   songs and players. Include one guitar with stereo effects, two rhythm
   parts, unisons, bends, conflicting rhythms and three-guitar passages.
   Match output identities once per song, then count note errors per player,
   spill during rests, false splits, missed parts and swaps. Listen for
   damaged attacks and sustain even when F1 rises.
4. **Use lead/rhythm as a comparison for role-specific passages.** [MVSep](https://mvsep.com/en/demo?algorithm_id=101)
   offers this task. Two simultaneous rhythm guitars can share that label.
   Fretline removed a previous local lead estimator in `bda14e5`. Its
   checkpoint terms were unconfirmed and subtraction put every residual
   sound into rhythm. No cloud separation or new checkpoint was used here.
