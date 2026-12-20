# Can the splitter follow a guitar from an exposed phrase?

[All benchmarks](README.md) · [Rock protocol](multiguitar.md) · [GuitarDuets protocol](guitarduets.md)

The `--guided` experiment selects examples from a recording, then checks
whether those examples help elsewhere in the song. In the studio,
**Tone and timing** uses Partition, while **Audio-guided** uses Phrases.
The benchmark also runs controls that are omitted from the studio.
It assumes no knowledge of the
number of electric takes on rock songs. The mono test explicitly assumes
two guitars.

## Run the comparison

Use the project Python from the repository root. Prepare the two development
songs and run Mega once as described in the [rock guide](multiguitar.md).
Pass the same cached directory to each experiment. The runner checks each
mix against the saved hash. Use new output directories on each run.

```powershell
$rock = ".benchmark/runs/multiguitar"
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json "$rock/guided-dev" --cached "$rock/base" --guided
```

Two further [AlbumDB](https://zenodo.org/records/19683001) songs by Thomas
McKenzie, Eloi Moliner and Alec Wright (CC BY 4.0) use a separate manifest.
The [index](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/albumdb_holdout.json) covers
52 WAVs, about 835 MB compressed. Preparation sums all mixed stems and
keeps the 18 electric takes separate for scoring. Omit `--download` if the
files are already extracted. These songs have no hand-labeled notes.

```powershell
python -m fretline.benchmark prepare albumdb --holdout --download
$check = ".benchmark/datasets/albumdb-holdout/multiguitar.json"
python -m fretline.benchmark multiguitar $check "$rock/check-base" --subset holdout --weights .models/mega.ckpt
python -m fretline.benchmark multiguitar $check "$rock/check-guided" --subset holdout --cached "$rock/check-base" --guided
```

The eight real [GuitarDuets](guitarduets.md) mixes have identical left and
right channels. Run directly on the original files without Mega.

```powershell
python -m fretline.benchmark prepare guitarduets --download
$duets = ".benchmark/datasets/guitarduets/multiguitar.json"
python -m fretline.benchmark multiguitar $duets .benchmark/runs/guitarduets/guided-dev --mono-duet --guided
python -m fretline.benchmark multiguitar $duets .benchmark/runs/guitarduets/guided-holdout --mono-duet --guided --subset holdout
```

Open each local `index.html`. Expand an example to hear the audio used
for selection alongside the reference and the result. In a guided take,
play the same five seconds with **Before**, **Estimate**, **Swapped** and
the isolated **Direct** track. Compare **Direct tab** and **Split tab**.
Keep the run and the source WAVs on the same machine.

## What the experiment measures

- **Rock** starts with the existing continuity estimates. The
  [selector](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/parts/templates.py) ranks
  1.5-second excerpts by relative energy, similarity to the part's usual
  frequency balance and sustained activity. It uses a matching spectrum
  to restore weak notes in loud sections or suppress bleed in quieter
  sections. The two exposed center outputs pass through unchanged.
  A separate activity filter discounts isolated bursts in long parts.
- **Partition** tests whether the same stereo position carries successive
  guitar sounds. It groups smoothed octave-band profiles of each left/right
  pair without using absolute level as a timbre feature. Both tones must
  persist for at least ten consecutive active seconds. A side splits only
  when each tone retains over 5% of its original energy. The two outputs
  sum to that side on the original clock. A single player changing tone
  can still trigger a split.
- **Phrases** applies that same partition to the guided estimates.
  Compare Partition with Continuity for the effect of finding extra parts,
  then Phrases with Partition for the effect of adding the examples and
  activity filter. **Unsplit** plays the preceding estimate at the same
  timestamp. On a song without additional sustained changes these two
  methods reuse the original WAVs.
- **Mono** starts with the harmonic foreground and background estimates.
  The [selector](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar/examples.py) looks
  for up to six stable notes per role, about 140 ms each. It compares pitch
  and eight partials and blocks each note from voting within 300 ms of its
  own center. If either bank is empty the harmonic estimate stands.
  Foreground and background still sum to the original signal.
- **Controls** swap the example banks in mono or exchange high and low
  examples at the same stereo position where both exist. The additional
  rock control, **Neutral**, sets similarity and the center mask to 0.5,
  retaining the activity filter. It measures how much the example adds
  beyond generic filtering.
- **Outside the examples** keeps the original output-to-take assignment.
  The [audit](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar/guidance.py) excludes
  the union of all selected clips plus 250 ms on either side and scores
  the remaining samples together. Higher SI-SDR means closer audio.
  The mean includes only takes with an assignment and non-silent audio
  across the compared methods. This tests transfer within a song. The
  selector saw the whole recording.
- **Whole songs** use the standard one-to-one assignment per method.
  Missing takes count against tab agreement. This F1 compares placed
  pitch and onset with Fretline's transcription of each isolated take.
  Only reviewed notes support claims about actual note accuracy. Rest
  attacks count placed notes in inactive five-second windows of assigned
  takes, so check coverage alongside them.

## First results

The two rock development songs have 96 reviewed attacks across 12 takes.
Guidance improved recall from 81 to 83 hits, both additions on
*Extraordinary*. Listen to the lead at 1:05 and the left rhythm at 1:25.
The 11.47 seconds with complete labels retained 22 of 23 hits and went
from two extra attacks to one. Identity switches stayed at nine. The
intended take dominated 110 of 143 overlapping windows, down from 111.

Only six of twelve selected rock clips exceeded 0 dB against their target.
Averaging three separated excerpts instead of one gained 0.02 dB on
development audio outside all candidate clips. Five did slightly worse.
We kept one example per part. Disabling restoration on the two sides
lost a reviewed note and left the number of attacks during rests unchanged.

### Additional rock songs

The example selector and activity filter were frozen before running
*An Evening To Myself*. The first result missed three takes and produced
more false attacks. We used this finding to develop the additional
[partition](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/parts/phrases.py), then froze
that rule before scoring *Let The Light In*. Only the latter was unseen
for this step. All four songs come from the same album.

| Songs | Method | Assigned | Tab agreement | Rest attacks | Target dominant in overlap | Switch flags |
|---|---|---:|---:|---:|---:|---:|
| Development pair | Continuity or Partition | 12/12 | 55.45% | 191 | 111/143 | 9 |
| | Guided or Phrases | 12/12 | 60.47% | 82 | 110/143 | 9 |
| An Evening To Myself | Continuity | 7/10 | 27.37% | 700 | 45/109 | 5 |
| | Guided | 7/10 | 26.00% | 931 | 44/109 | 4 |
| | Partition | 9/10 | 38.35% | 497 | 74/109 | 4 |
| | Phrases | 9/10 | 40.57% | 533 | 70/109 | 4 |
| Let The Light In | Continuity | 6/8 | 28.24% | 947 | 62/126 | 7 |
| | Guided | 6/8 | 27.96% | 1,091 | 63/126 | 6 |
| | Partition | 8/8 | 44.96% | 737 | 71/126 | 4 |
| | Phrases | 8/8 | 41.73% | 878 | 71/126 | 3 |

| Mean SI-SDR outside clips | Assigned | Continuity | Guided | Neutral | Swapped |
|---|---:|---:|---:|---:|---:|
| Development pair | 12/12 | −4.41 | −3.15 | −3.61 | −4.12 |
| An Evening To Myself | 7/10 | −5.00 | −4.06 | −4.17 | −4.12 |
| Let The Light In | 6/8 | −6.14 | −6.44 | −6.76 | −6.86 |

The second table measures the original parts in dB before any additional
partition. The correct examples beat swapped and neutral examples on
average in each group. On the fresh song the initial continuity estimate
still beat all three. Use Partition as the next rock baseline. Keep
example matching experimental until it improves both isolation and tabs
on more recordings.

At 1:25 in *An Evening To Myself*, the earlier left output contains a
riff while the heavy guitar rests. Compare `left-high-2` with **Unsplit**,
then listen again at 1:55. The extra split recovers the right heavy
take and separates the earlier left guitar. The low intro remains missing.
In *Let The Light In*, listen to both solo sides at 2:05. Under Phrases
the left and right sides reach 81.6% and 75.3% tab agreement, but the strummed and
harmony parts each score below 5%. Matching all eight takes does not
guarantee usable tabs.

A follow-up tried selecting a new example separately for each resulting
side after partitioning. Across the four newly separated parts per song,
mean SI-SDR outside both sets of clips rose by 0.06 dB and 0.27 dB
respectively. Whole-song tab agreement changed by less than 0.05
percentage points on each song, and the strummed part gained 22 false
attacks during rests. The benchmark keeps the original selection order.

### GuitarDuets

| Demos | Mean SI-SDR gain over mix, harmonic → guided | Tab agreement | Outside clips, harmonic → guided | Swapped outside |
|---|---:|---:|---:|---:|
| 1–4 development | +1.59 → +1.97 dB | 65.48% → 65.03% | +1.49 → +1.81 dB | −0.34 dB |
| 5–8 held back | +0.09 → +0.21 dB | 63.34% → 62.68% | +0.02 → −0.08 dB | −1.56 dB |

All eight takes per split were assigned. The outside columns give absolute
SI-SDR. On demos 5–8, 16 of 24 foreground examples exceeded 0 dB against
the intended guitar, compared with 7 of 24 background examples. The correct
bank beat the swapped bank, yet the gain over the harmonic method disappeared
away from the selected excerpts. The weaker guitar remains hard to identify.

A development diagnostic supplied the first two active seconds of **isolated**
guitars as examples. It reached +2.22 dB over the mix. This uses information
unavailable in ordinary songs and is excluded from the benchmark results.
