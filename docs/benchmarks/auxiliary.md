# Generated passages, full-mix timing, key and separation

[All benchmarks](README.md)

Run `python -m fretline.benchmark prepare generated` in the project environment. This rebuilds
`.benchmark/datasets/generated/manifest.json` and the aligned stereo WAV files next to it.
Version 1 uses original additive synthesis, seeded percussion and sample-clock
attack labels under the project's MIT license. No third-party recordings are needed.

| Case | What to listen for | Labels and split |
| --- | --- | --- |
| `repicks` | Four palm-muted sixteenths on the same pitch, a sustained note, a beat of silence and a return | E minor, 120 BPM, 4/4, quick development case |
| `changes` | Three-note strums, 9 ms between strings, capo 2 | C major, 120 to 100 BPM, 3/4, development |
| `changes-dense` | Same take, quieter lead, louder drums and a second guitar panned right | Same labels and split as `changes`. Score the first player only |
| `glides` | Distortion, an upward bend and a descending slide. Score the picked pitch at onset | Ambiguous key, 120 BPM, 4/4, holdout |

Each case records sounding notes, tuning, capo, beats, downbeats, isolated
tracks and a mix recipe. These are controlled probes. The holdout is a separate
synthetic phrase and cannot establish generalization to real players.

## Full mix

The runner calls the studio rhythm and tonality analyzers on the decoded
excerpt. Their raw predictions are retained locally. Omit unknown reference
fields to leave their metrics unscored. Use absolute seconds for the complete
lists of `beats` and `downbeats` inside an excerpt.

* **Tempo and meter.** `bpm_error` is absolute error in BPM. The changing-tempo
  reference uses 60 divided by the mean beat interval. Half and double errors
  flag estimates within 5% of the corresponding wrong tempo. An absent pulse
  increments `rhythm_abstained`, leaves BPM error undefined and misses all
  labeled beats. Meter accuracy compares the exact `signature` string.
* **Beat, downbeat and click alignment.** Each stream uses [one-to-one matching](notes.md)
  within 50 ms. Higher F1 is better. Extra and missing events count separately.
  Positive mean bias is late, negative is early. Aim for zero bias and lower
  median and 95th-percentile absolute errors. These timing statistics use
  matched events only. Review counts alongside errors, especially for
  large shifts where every event can miss. The optional browser probe compares
  rendered Web Audio clicks with rendered audio markers before and after a
  seek and a switch to half speed.
* **Key.** Use `key` IDs 0–11 for major and 12–23 for minor, starting at C
  and going up by semitones in each mode. `null` marks an ambiguous passage
  where abstaining is correct. Accuracy requires the exact tonic and mode,
  or the expected abstention. Relative-major/minor mistakes and incorrect
  non-tentative estimates are separate error flags and can overlap. Fewer
  errors and higher accuracy are better. Interpret the abstention count in
  light of the ambiguous examples.

## Source quality

Use `instruments` to list the MVSep labels expected in the mix. Missing
counts require exact labels. The requested `stem` is mandatory for the
separated tab. A broad guitar output alone cannot substitute for a missing
electric guitar. Spurious counts exempt known parent/component overlaps
such as guitar and electric guitar, or drums and kick. The category map
in `auxiliary.py` covers common families only. Review the saved list of
outputs for ambiguous categories. Lower counts are better.

* **SI-SDR in dB** compares an estimate with the direct guitar on the same
  sample clock. Remove the mean, project the estimate onto the reference,
  and take 10 log10 of projected energy divided by residual energy. Higher
  is better. Results saturate at ±100 dB. Each overlapping estimate gets
  its own projection, so independent output levels are allowed.
* **Bleed percentage** estimates how much output energy projects onto
  the backing after removing its component parallel to the guitar. Lower
  is better. This detects coherent spill from a known backing. Effects,
  phase shifts and unrelated distortion can lower SI-SDR without raising
  measured bleed. For multiple backing sources, bleed uses their sum.
* For linear mixes, `recipe.guitar.gain` scales both channels and
  `recipe.guitar.pan` attenuates the opposite channel linearly from center
  (0) to hard left (−1) or right (+1). Subtract that signal from the mix to
  recover the backing. With just guitar and drums, the drummer also gets
  an independent score against the residual. Omit the recipe if the mix
  cannot be reconstructed this way. Guitar SI-SDR still applies, but bleed
  is unavailable. It is also unavailable when independent backing energy
  is at least 70 dB below reference energy.

Run `python -m unittest tests.benchmark.test_auxiliary` for controlled
failures including a 35 ms click delay, a wrong relative key, an absent
target and a full mix passed off as an isolated guitar.
