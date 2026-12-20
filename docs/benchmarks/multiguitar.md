# Follow individual electric guitars through a song

[All benchmarks](README.md)

The benchmark asks whether a player could select one output at the start
and keep following the same recorded part. Each reference is an individual
studio take. Two doubles may play the same riff. They count as separate
recordings here, and the names do not identify band members.

## Reproduce the rock benchmark

Use Fretline's project Python from the repository root and keep runs under
the ignored `.benchmark/` directory. The optional download retrieves about
890 MB and expands to about 2 GB of source WAVs. Allow several more GB for
the mixes and Mega outputs. It requests only the 55 mixed stems in the two
songs. Preparation verifies [each WAV](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/albumdb.json)
by SHA-256. Rerun the first command to resume or omit `--download` to
prepare offline. If byte ranges are unavailable, extract the two directories
from `stems_mixed.zip` to `.benchmark/datasets/albumdb/stems_mixed/`.

```powershell
python -m fretline.benchmark prepare albumdb --download
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json .benchmark/runs/multiguitar/base --weights .models/mega.ckpt
Start-Process .benchmark/runs/multiguitar/base/index.html
```

Omit `--weights` to use the studio's usual model location and download
behavior. Choose a new run directory each time. For example, compare a
different confidence filter against the same separation with the following
command. The cached mix hash must match. This reuses Mega and its spatial
outputs and reruns the duet algorithm, detection, fingering and scoring.

```powershell
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json .benchmark/runs/multiguitar/strict --cached .benchmark/runs/multiguitar/base --filter 0.6
```

Open the report locally on the same machine. It links to the input WAVs
and estimates. Choose a method, expand a take, then play a labeled attack or
a five-second window. Expand a time for string/fret pairs (1 is high E in
standard tuning). Each replay starts on the same song clock. **Other** lets
you check a stronger match on a different output without changing the score.
The report synthesizes the direct and separated tabs using the studio player.
Keep recordings, absolute paths, labels for private material and reports local.

`run.json` contains the configuration, input and output hashes, dependency
versions, scores and placed notes. Each song also has a `results.json`.
Each method's `rows` and the `direct` array use the manifest's guitar order.
Compare the same song, references, filter, and code versions. Test new
separators against the same full-band WAV.

## What was measured

[AlbumDB](https://zenodo.org/records/19683001) by Thomas McKenzie, Eloi Moliner
and Alec Wright, 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The [dataset description](https://research.aalto.fi/en/datasets/albumdb-a-multitrack-dataset-of-a-ten-song-album-with-stereo-and-/)
describes Tom McKenzie's indie rock/folk album *Extraordinary*. We sum the
human-mixed stereo stems, including effects, at unity from frame zero and
apply one common gain to peak at 0.98. This reconstructs a full band mix
before final mastering. Every `guitar_electric_*` WAV is a reference. The
other instruments, including acoustic guitars, remain in the mix.

These two songs are development material from one album. The
[audio guidance experiment](guidance.md) adds two separate validation songs.
The following local baseline used Chords, Both, Balanced
(0.5), standard tuning and no capo. The last two are playback assumptions.
All routes use electric-guitar refinement and the same fingering settings.

| Song | Method | Assigned | Reviewed hits | Mean tab agreement F1 |
|---|---|---:|---:|---:|
| Extraordinary · 1:54 | Combined | 1/8 | 6/55 | 3.2% |
| | Spatial | 3/8 | 19/55 | 14.6% |
| | Duet | 2/8 | 6/55 | 3.8% |
| Karma · 3:19 | Combined | 1/4 | 11/41 | 10.6% |
| | Spatial | 2/4 | 22/41 | 35.1% |
| | Duet | 2/4 | 17/41 | 24.4% |

**Combined** offers one Mega electric output. **Spatial** offers the studio's
Left, Center and Right. **Duet** fits [two pan positions](duet.md)
once to the complete electric estimate. It can decline a split. Assignment
capacity is deliberately part of this test. A single output cannot satisfy
every target by being reused. A low aggregate score can indicate a shortage
of outputs as well as contamination or missing notes.

On *Extraordinary*, listen to Left around 1:05. The earlier rhythm take gives
way to a different take in the same position. Most of the later take's
reviewed notes survive, but that output generates 208 attacks in windows
where the later take rests. On *Karma*, inspect the two rhythm parts around
0:52. Neither has a dedicated spatial output under the song-wide assignment.

### How to interpret the numbers

- **Assignment** maximizes the sum of squared correlations between centered
  mono references and estimates over the full song, using a one-to-one
  assignment. A pair needs at least 0.01 squared correlation to count.
  This permissive floor rejects largely unrelated outputs and does not certify
  clean isolation. Within a method, nearly identical outputs (squared
  correlation at least 0.99999, including inverted or scaled copies) count
  only once. Unused estimates are listed. Missing parts receive an empty tab.
- **SI-SDR** is the ratio of power projected onto the reference to residual
  power in dB, capped at ±100. Higher is better. We use the mono signal
  heard by the detector. Alignment must be sample accurate. A delayed copy
  or phase shift can heavily penalize this metric.
- **Activity** uses non-overlapping five-second windows including the final
  fraction. A reference is active within 40 dB of its loudest window. Overlap
  means at least two active takes in the window, which can include successive
  phrases. Median overlap SI-SDR includes silent estimates at −100 dB.
  Rest notes count placed attacks while the reference is inactive. Rest
  energy is the fraction of output energy in those same windows.
- **Continuity** flags a change in the strongest reference in consecutive
  windows if each winner explains at least 10% of the estimate's variance
  and twice as much as the runner-up. A gap or ambiguous window breaks
  the comparison. Check the number of windows dominated by the assigned
  take. Zero switches can also mean that no guitar clearly dominated.
  These thresholds are diagnostics. Doubled parts and shared effects can
  confuse them.
- **Reviewed hits** use the [manual spot checks](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/albumdb_notes.json)
  against isolated recordings. We listened for attacks, inspected short
  energy rises and checked fundamentals and harmonics. Match placed notes
  one to one by exact sounding MIDI pitch within 50 ms, across window
  boundaries. These 96 selected attacks include clear entries and repetitions.
  They are not a random sample or artist-supplied tabs. Direct tabs matched
  all 96, yet also added notes. Count extras and calculate verified F1 only
  inside the eight exhaustively labeled intervals (23 notes across 11.47
  seconds of individual tracks). Echoes are not new picks.
  On *Karma* at 187.60–189.30, the isolated mixed right lead generated
  nine tab attacks. Listening to the corresponding raw lead and checking
  its transients confirmed just three picks near 187.72, 188.28 and 188.82.
- **Tab agreement** uses the same matcher on every placed note throughout
  the recording against the app's own isolated-take tab. This measures
  consistency under separation. Shared detector errors can inflate agreement.
  Mean and lowest F1 include missing estimates at zero for nonempty direct
  tabs. Neither score verifies actual strings, sustain or bends.

## Experiment with section changes

On *Extraordinary*, two successive rhythm pairs occupy the same left and
right positions. Try giving each pair its own outputs. Start from a **fresh**
multi-guitar run containing the original `<song>/mega/` folders. A run made
with `--cached` points back to these files. Supply that original directory.

```powershell
python -m fretline.benchmark sections .benchmark/runs/multiguitar/base .benchmark/estimates/sections
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json .benchmark/runs/multiguitar/sections --external .benchmark/estimates/sections
Start-Process .benchmark/runs/multiguitar/sections/index.html
```

The [experiment](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/parts/sections.py) reads
only the electric stem and its spatial estimates. It groups 100 ms frames
by smoothed frequency balance and level. A returning section can reuse the
same outputs. Louder sections use the studio's spatial masks to limit bleed.
Quieter sections use gentler cancellation to retain attacks. Sustained
centered passages go to one output. Each WAV retains the original clock.
An empty song folder means the method declined to split, for example on a
mono recording or a volume change with no change in tone.

### First development comparison

One evaluation per method used the same cached Mega outputs, Chords detector,
Both channels and Balanced filter. We used the two songs to choose the masks.
The results describe development data and need testing on other albums.

| Method | Assigned takes | Reviewed hits | Hits in complete intervals | Extra attacks there | F1 there | Mean tab agreement | Attacks during rests |
|---|---:|---:|---:|---:|---:|---:|---:|
| Studio spatial | 5/12 | 41/96 | 17/23 | 1 | 82.9% | 21.4% | 538 |
| Pan masks with section grouping | 11/12 | 78/96 | 19/23 | 5 | 80.9% | 55.7% | 196 |
| Gentle cancellation throughout | 11/12 | 81/96 | 19/23 | 9 | 74.5% | 56.4% | 209 |
| Studio spatial masks throughout with section grouping | 11/12 | 63/96 | 18/23 | 1 | 85.7% | 45.3% | 115 |
| Spatial masks on louder sections, gentle cancellation on quieter ones | 11/12 | 78/96 | 19/23 | 2 | 86.4% | 54.2% | 192 |

The last row is the `sections` command. Compared with gentle cancellation
throughout, the stricter mask removed seven
extra attacks from *Karma*'s leads in the complete intervals, at a cost of
three reviewed hits elsewhere. Mean tab agreement weights each take equally.
The matched take dominated 109 of 143 overlapping five-second windows,
up from 62. Rest attacks fell from 509 to 150 on *Extraordinary* but rose
from 29 to 42 on *Karma*. Inspect *Karma* at 0:52 and 1:23 and
*Extraordinary* at 1:05 in the two reports.

A guitarist changing tone can be split across outputs. Simultaneous parts in
one position can remain mixed. On *Extraordinary*, `rhythm_2` still lacks
an output and `rhythm_3` has a weak match near −19 dB SI-SDR. Keep the
studio's original electric stem available.

### Follow a guitar into a louder section

The optional [continuity experiment](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/separation/parts/continuity.py)
looks for a centered phrase before a change in tone. It finds a persistent
fundamental and octave, separates their harmonics from changing chord tones,
and uses the phrase's frequency balance to follow centered energy under the
louder guitars. The other center output retains the residual. Without a
qualifying phrase the original section estimates remain in place.

```powershell
python -m fretline.benchmark sections .benchmark/runs/multiguitar/base .benchmark/estimates/continuity --follow
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json .benchmark/runs/multiguitar/continuity --external .benchmark/estimates/continuity
```

One full run on the same two development songs gave the following results.
The detector, filter, reference recordings and scoring rules stayed fixed.

| Method | Assigned | Reviewed hits | Complete hits | Extras | Complete F1 | Mean tab agreement | Dominant overlap windows |
|---|---:|---:|---:|---:|---:|---:|---:|
| Sections | 11/12 | 78/96 | 19/23 | 2 | 86.4% | 54.2% | 109/143 |
| Initial transition and side blend | 12/12 | 84/96 | 23/23 | 16 | 74.2% | 58.2% | 110/143 |
| Sections with `--follow` | 12/12 | 81/96 | 22/23 | 2 | 93.6% | 55.5% | 111/143 |

The initial version added ten incorrect attacks to the newly assigned part
and four more to *Karma*'s leads. The final version retains the original
side masks. Listen to *Extraordinary*, `rhythm_2`, at 1:03.6–1:05.65.
The repeating line now has three of four labeled notes and no extras
there, with a thin, ringing attack. Isolation is still weak at −11.9 dB
SI-SDR for the song. This take dominates only one of eight overlap windows.
*Karma*'s results were unchanged. The development comparison does not
establish that the method generalizes to other arrangements.

### A separate test without stereo cues

The [GuitarDuets archive](https://zenodo.org/records/12802440) includes
classical duets with separate references. In all eight `Real/test/demo*`
folders we checked, both channels of each mix were identical sample for
sample. Both references were active in 3,038 of 3,155 non-overlapping
100 ms blocks, using a threshold 40 dB below each part's peak block RMS.
The spatial, duet and section methods all declined these mixes.

Run the [GuitarDuets benchmark](guitarduets.md) separately to compare a
pitch crossover with a harmonic mask on these mixes. Neither method needs
stereo cues.

## Add a song or a separator

Supply a version 1 JSON manifest. The example shows a partial reference and
an unlabeled part. Replace the sample values with your own reviewed data.
Use a distinct song ID and keep alternate mixes and related performances in
the same split. Pass `--subset holdout` to run held-out material separately.

```json
{
  "version": 1,
  "songs": [{
    "id": "band-01", "split": "holdout", "mix": "mix.wav",
    "provenance": "Original full-band multitrack session",
    "guitars": [
      {"id": "g1", "audio": "take-1.wav", "tuning": [40,45,50,55,59,64], "capo": 0,
       "labels": {"verified": true, "precision_ms": 50, "provenance": "Player review",
                  "notes": [{"start": 12.4, "pitch": 64, "string": 1, "fret": 0}],
                  "complete": []}},
      {"id": "g2", "audio": "take-2.wav"}
    ]
  }]
}
```

Use a stereo 44.1 kHz mix up to ten minutes long and aligned mono or stereo
references on that exact clock, including initial and trailing silence.
Combine multiple microphones on one take before evaluation. Use absolute
seconds, integer MIDI pitches, and half-open `complete` intervals containing
all played notes. Optional string and fret must agree with tuning and capo.
The report counts exact placements among matched notes with positions.
Omit `labels` entirely if no independent annotations exist.

To test another separator, put only its full-length guitar WAVs in one
directory per song, for example `.benchmark/estimates/extraordinary/` and
`.benchmark/estimates/karma/`. Filenames can be arbitrary. An empty song
directory means no detections. Missing directories and misaligned files fail.

```powershell
python -m fretline.benchmark multiguitar .benchmark/datasets/albumdb/multiguitar.json .benchmark/runs/multiguitar/candidate --external .benchmark/estimates
```
