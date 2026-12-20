# Do the tabs stay on the right guitar during overlap?

[All benchmarks](README.md) · [Rock recordings](multiguitar.md) · [GuitarDuets](guitarduets.md)

This experiment keeps the estimated WAVs and the whole-song assignment fixed.
The candidate changes the tab on each estimate. No recording, reference tab
or listening clip belongs in the repository.

## Reproduce

Follow [audio guidance](guidance.md) to create balanced (0.5) runs with
the partition route for rock and the harmonic route for mono duets.
Use the same Python environment and detector version to compare the two
passes. The commands below use the example output names from that guide.
Adjust the run paths to your local exports.

```powershell
$work = ".benchmark/runs"
$rock = @("$work/multiguitar/guided-dev/run.json", "$work/multiguitar/check-guided/run.json")
$duets = @("$work/guitarduets/guided-dev/run.json", "$work/guitarduets/guided-holdout/run.json")
python -m fretline.benchmark.multiguitar.overlap --route partition --out "$work/rock-overlap.json" $rock
python -m fretline.benchmark.multiguitar.overlap --route harmonic --out "$work/duet-overlap.json" $duets
```

Pass as many distinct song runs as needed. These commands score the stored
baseline. Append `--candidate path/to/predictions.json` to compare another
transcription. Additional candidate JSON files can follow the first.
Each maps the song ID, a hyphen and the reference take ID to a list of notes
with MIDI pitch and onset in seconds. A missing estimate gets an empty list.
The scorer takes the assignments from the original run and never reassigns
guitars to maximize candidate matches. Assignments were made with reference
audio in the benchmark. They do not establish that the app knows a player's name.

## Reading the report

The [scorer](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar/overlap.py) checks the WAV
hashes and clock. A take is active within 40 dB of its own peak 100 ms block
RMS. Require two consecutive blocks, then bridge single-block gaps. Use
`--threshold -30` and `--threshold -50` to check sensitivity. Tails and
double tracking count as audio activity. The number of active takes can
exceed the number of musicians.

- `methods.*.all_tracks_overlap` counts every track when at least two
  references are active, including incorrect notes assigned to resting parts.
  `all_tracks_two` and `all_tracks_three_plus` divide that time.
  `overlap` scores active targets alone.
- Use one-to-one matches at the original pitch within 50 ms. Matched pairs
  use the reference time for grouping. Unmatched predictions use their own.
  Pooled F1 is twice the hits divided by the sum of predictions and reference
  notes. See `song_mean_f1` to weight each recording equally.
- References are automatic transcriptions of each isolated take. A match
  measures agreement and cannot verify string choice or duration. Sparse
  manual checks measure recall. `other_only` flags extras that match a
  different active guitar within 50 ms with no corresponding pitch on the
  target within 100 ms. Chance matches and detector errors are possible.
- The median overlap SI-SDR uses the assigned audio over target-active
  overlap blocks. A tab edit cannot improve it. A missing output contributes
  missed notes and has no audio score.

## What we dropped

A local prototype used alternating pick attacks, recurring chord shapes
and repeated phrases to recover weak notes. Picking alone changed neither
dataset. The combined pass recovered more attacks but added 161 likely
wrong-guitar notes in rock overlap, with no gain on the hand-checked notes.
We kept the overlap scorer and retired the recovery code. The Recovery
columns below record that historical comparison.

## Development run

All four rock songs and eight real duets informed these experiments, including
previously designated holdouts. Use unseen songs before changing defaults.

| Scope | Duration | Studio F1 | Recovery F1 |
|---|---:|---:|---:|
| Rock, entire recordings | 675.5 s | 50.46% | 51.98% |
| Rock, two active | 282.0 s | 68.29% | 69.55% |
| Rock, three or more active | 319.5 s | 39.44% | 41.18% |
| Rock, all overlap | 601.5 s | 50.24% | 51.82% |
| GuitarDuets, entire recordings | 315.5 s | 64.51% | 64.62% |
| GuitarDuets, both active | 305.1 s | 64.57% | 64.72% |

Rock overlap matches rose from 3,286 to 3,498 of 6,982. Predictions rose
from 6,099 to 6,519. Other-only attacks rose from 2,312 to 2,473. Both
passes matched 74 of 89 checked rock overlap notes. One of 30 rock takes
had no assigned output. All 16 duet takes had an assignment. Duet overlap
matches rose from 1,754 to 1,755 of 2,136. The studio filter at 0.40 scored 50.71% on rock overlap
and 64.09% on duet overlap. The fixed audio scored a median of −2.40 dB
for rock and −0.12 dB for duets during target-active overlap.
