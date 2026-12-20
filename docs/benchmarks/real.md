# Real guitar references

[All benchmarks](README.md)

Run from the project root with Fretline's Python environment active. All recordings,
annotation files, mixes and outputs belong in the ignored `.benchmark/` directory.
Use new output folders for each run. Keep restricted material and reports containing
private references local.

```powershell
python -m fretline.benchmark prepare real --download
python -m fretline.benchmark run .benchmark/datasets/real/manifest.json .benchmark/runs/passages/paired --mega
python -m fretline.benchmark prepare real --download --extended
python -m fretline.benchmark run .benchmark/datasets/real/extended.json .benchmark/runs/passages/extended --subset all --mega
```

The first command fetches about 9 MB. The extended set adds about 820 MB, including
GuitarSet's microphone and annotation archives. Mega weights are separate.
Omit `--download` to rebuild offline. Both modes
check every input against the SHA-256 values in [real.py](https://github.com/davidallyoung/fretline/blob/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets/real.py).
If byte ranges are unavailable, extract the named files below into `.benchmark/datasets/real/`
without their parent folders. Existing inputs with a checksum mismatch fail preparation.
Once a manifest exists, the runner reports absent clips as missing datasets.

## Paired development passage

[EGSet12, Zenodo 11406378](https://zenodo.org/records/11406378) is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit H. E. Pedroza,
W. Abreu, R. Corey and I. R. Roman, *Leveraging Real Electric Guitar Tones and Effects
to Improve Robustness in Guitar Tablature Transcription Modeling*, DAFx 2024.
Use `01.wav` and `01.jams`. This is an isolated microphone recording of an amplifier.
Here “direct” means the recording before mixing and separation.

The script takes seconds [0, 5.95), resamples 48 kHz to 44.1 kHz and keeps both
channels. The mix contains this exact take at linear gain 0.7 plus drums at 0.35,
with unchanged stereo balance. The drum track alternates individual peak-normalized
bass and snare recordings every 0.75 s from time zero, including the natural tails.
The isolated files are `direct.wav` and `drums.wav`. The drum samples come from
[Versilian Community Sample Library, c1ea7bcc](https://github.com/sgossner/VCSL/tree/c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e)
under CC0. For offline import rename `BDrumNew_hit_v3_rr1_Sum.wav` to `bass.wav` and
`Snare2_HitSN_v3_rr1_Mid.wav` to `snare.wav`.

All 19 pitches use JAMS `note_midi` onsets. Their 13 attack groups are suitable
for a coarse check. The source does not document sample-accurate onset validation.
Inspection of 10 ms RMS windows on the isolated recording showed the first strum
around 0.37 s (label 0.364), a single note around 1.12 s (1.132), quiet decay
then the repeated F2 around 1.50 s (1.507), and the next strum around 1.87 s
(1.881). Keep these timings at 50 ms precision. Do not infer individual string
offsets from simultaneous chord labels or substitute score-grid positions.
Standard tuning and no capo are playback assumptions throughout this set.

### Change one part of the mix

After acquiring EGSet12, generate three more mixes of the exact same take.

```powershell
python -m fretline.benchmark prepare real --variants
python -m fretline.benchmark run .benchmark/datasets/real/manifest-variants.json .benchmark/runs/passages/mixes --subset dev --mega
```

The original mix and each variation stay in the same split. The quiet
version reduces the guitar gain to 0.25. The offbeat version delays only
the drums by one sixteenth at 80 BPM (8,269 samples). The duet adds a
second guitar part from 24 s into the same recording at gain 0.5, panned
0.65 right. The original player remains the only target. For the duet,
spill includes the added guitar as well as the drums. Inspect the four
cases separately. The direct reference is repeated across them.

One local pass at revision `57f96d0` produced the following results with
the filter off. The direct Chords note F1 was 0.927 in every case.

| Mix | Target SI-SDR (dB) | Extracted Chords note F1 at 50 ms |
|---|---:|---:|
| Original | 23.24 | 0.927 |
| Quieter target | 19.67 | 0.927 |
| Offbeat drums | 24.10 | 0.905 |
| Second guitar | 5.52 | 0.760 |

This is a single performance with artificial backing arrangements. In
particular, Mega estimates an instrument category that can include both
guitars. The duet measures the cost of asking for just one of them.

The [two-guitar experiment](duet.md) scores both performances
across four stereo layouts and includes a local preview tool.

## Extended set

Use `--subset all` for all 46 recordings. The quick selection includes two
electric and two acoustic passages. All selections use both detectors and
50 ms matching. The standalone report counts fully labeled intervals for
note precision and recall, with separate results by instrument. Partial
reference notes can establish a miss but cannot identify every extra.

| Source | Recordings | What contributes to the headline scores |
|---|---:|---|
| EGSet12 | 12 | 399 electric guitar notes and derived attacks, direct and after separation |
| GuitarSet | 30 | 1,172 acoustic guitar notes and derived attacks, direct only |
| IDMT-SMT-Guitar | 2 | 18 labeled rhythm attacks, no pitch labels |
| Guitar-TECHS | 2 | Partial labels used only in detailed note checks |

The 42 pitch-labeled recordings contribute 1,571 reference notes. These
counts pool individual notes. Passages with dense chords carry more weight.
For a direct versus extracted comparison, expand **Note scores by instrument**
and compare the electric rows. Only the electric takes have paired mixes.

* **EGSet12** uses the original excerpt above and the opening eight seconds
  of takes 02–12. The recorded drum hits follow each JAMS tempo. Takes
  10–12 are held out by song. All twelve feature the same guitarist.
  Fetch matching numbered WAV and JAMS files from the record above.
* [GuitarSet 1.1.0](https://zenodo.org/records/3371780), CC BY 4.0.
  Credit Q. Xi, R. Bittner, J. Pauwels, X. Ye and J. P. Bello,
  *GuitarSet: A Dataset for Guitar Transcription*, ISMIR 2018. Place
  `audio_mono-mic.zip` and `annotation.zip` in `.benchmark/datasets/real/` for
  offline use. The selection takes the first eight seconds of one performance
  per chart and tempo combination. Each of six players contributes one
  recording in each of five styles. There are 15 solos and 15 accompaniments.
  The third chart in each style and players 04 and 05 stay in the holdout.
  The selection avoids the [duplicate note](https://github.com/marl/GuitarSet/issues/4)
  and [timing errors](https://github.com/marl/GuitarSet/issues/5) reported upstream.

Both collections use per-string JAMS `note_midi` times. Round fractional MIDI
values to the nearest semitone and count coincident identical pitches once,
including the doubled E4 in EGSet12 06. Distinct onset times remain separate.
These labels are dataset references with finite timing precision. A check
against spectral changes in 10 ms audio windows supported coarse alignment.
No timing offset correction was applied. The scores measure sounding pitches
and attacks, without requiring the same fret or string as the recording.

### Additional rhythm and partial references

* [IDMT-SMT-Guitar 1.0.0, record 7544110](https://zenodo.org/records/7544110)
  is [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
  Use locally for noncommercial evaluation and keep derivatives private.
  The ZIP `IDMT-SMT-GUITAR_V2.zip` has MD5 `06796e08731bccffaed6ae59361486e4`.
  Under `dataset4/Ibanez 2820/{slow,fast}/country_folk`, take the matching
  `audio/country_1_{110,150}BPM.wav` and `annotation/onsets/*.csv`.
  These are two performances of one holdout song. The excerpts skip the count-in.
  The CSV points within 40 ms of the first point in a strum count as one stroke.
  Both excerpts have nine rhythm labels each, scored at 50 ms. No pitches are assumed.
* [Guitar-TECHS](https://guitar-techs.github.io/) by Pedroza et al., ICASSP 2025,
  [record 14963133](https://zenodo.org/records/14963133), CC BY 4.0.
  In `P3_music.zip` (MD5 `071ba80aecf00f4a31fbd167b3f22198`), use
  `audio/directinput/directinput_01.wav` and `audio/micamp/micamp_01.wav`.
  These are paired development views of one performance. Four partial labels
  come from inspecting 10 ms transient windows and 100 ms spectra on both
  recordings. The B3 near 246 Hz returns at 0.81 and 3.34 s. The F♯2 near
  92 Hz at 1.63 s and G2 near 97 Hz at 2.46 s follow short gaps. The moving
  pitch at 4.11 s is marked uncertain. Only recall and matched timing are
  meaningful for these sparse labels. The MIDI file is not used.

## Local full-band multitracks

The [AlbumDB benchmark](multiguitar.md) preserves each electric
take separately, follows it through the song and scores the placed notes.
The MoisesDB importer below evaluates the combined guitar stem.

Obtain [MoisesDB](https://github.com/moises-ai/moises-db#download-the-data)
through the research portal under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Verify the archive with `Get-FileHash -Algorithm SHA256` against the published
`4cde33ce416ac7c868cffcb60eb31f5c741ab7ae5601cbb9d99ed498b72c48c1`.
Extract locally and select a song directory containing `data.json`.

```powershell
python -m fretline.benchmark prepare moises .benchmark/library/song .benchmark/datasets/band --start 10 --end 16
python -m fretline.benchmark run .benchmark/datasets/band/manifest.json .benchmark/runs/passages/band --subset holdout --mega
```

The importer sums all guitar tracks for the reference and all tracks for the mix,
at unity with a common peak scale. Mono tracks feed both channels. Use a region
present in all 44.1 kHz sources. Listen for bleed on the original guitars before
labeling. The generated files retain song time zero. By default this checks source
quality and produces tabs for listening without reference-event scores. To add
timing scores, verify attacks on the isolated guitar sum, then repeat the import
to a new folder with `--labels .benchmark/verified.json`. A minimal illustrative
label file follows. Times are absolute seconds from song start.

```json
{"verified": true, "precision_ms": 50, "attacks": [{"start": 12.57}], "complete": []}
```

## Optional local additions

These need a local manifest and reviewed labels. Record file hashes with
`Get-FileHash -Algorithm SHA256` alongside the local manifest.

* [GOAT, record 15690894](https://zenodo.org/records/15690894), CC BY-NC 4.0,
  requires an access request. Keep approved files under `.benchmark/datasets/goat/`.
  Public metadata omits restricted file hashes. Save the hash of the received
  version and group all tone renders of one take together.
