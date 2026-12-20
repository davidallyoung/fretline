# Guitar chord detection

Select a guitar stem and choose **Chords**. On imports, **Balanced** filters out weaker detections. Use **All detections** to hear more of a chord or pick out quickly repeated strokes. It can also include extra pitches and attacks. Compare the generated tab with the selected stem before practicing a difficult passage.

## What runs locally

Fretline runs Basic Pitch, then combines its note and attack estimates with the recording's spectrum. The guitar model measures the fundamental and its harmonics, changes in their energy, neighboring octaves and the number of active pitches. Two networks estimate attack and sustain about every 11.6 ms. A third network also measures how far the first five harmonics drift in phase from a steady tone. Overlapping blocks give the models context on both sides of a boundary.

The decoder can keep a quiet pitch during a strong strum. For a quickly repeated chord, it checks the earlier voices for new transients even if some strings are still ringing. It suppresses weak isolated guesses and checks for pitches an octave or a twelfth from a strong attack. A quiet doubled note with its own clear transient can survive in a chord. A much weaker octave that stays phase locked to a simultaneous lower string is likely an overtone. These checks can also suppress genuine doubled notes.

For confidence, the decoder averages the lower of the first two attack scores with the strongest third-model score within two frames. This allows the models to disagree slightly about timing without shifting the displayed note. Recovered re-picks retain low confidence. The same fingering search assigns the notes to strings for every filter.

The model runs on the CPU and uses the bundled [guitar.npz](../assets/guitar.npz) arrays. It applies to guitar, acoustic guitar, electric guitar and the left, center and right electric guitar stems. Other stems keep the original Basic Pitch decoder. Single line uses its own detector.

## Training data and evaluation

The [original training script](https://github.com/davidallyoung/fretline/blob/cd73a93/tools/train_guitar.py) uses two collections with [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) recordings and annotations.

- [GuitarSet 1.1.0](https://zenodo.org/records/3371780) by Q. Xi, R. Bittner, J. Pauwels, X. Ye and J. P. Bello, ISMIR 2018. Training uses 140 microphone recordings from players 00–03 and charts 1 and 2, excluding every performance in the extended benchmark.
- [EGSet12](https://zenodo.org/records/11406378) by H. E. Pedroza, W. Abreu, R. Corey and I. R. Roman, DAFx 2024. Training uses the portions after 10 seconds of takes 01–09. These share songs and a player with the development excerpts. Those excerpts end by 8 seconds. Training samples the electric portions twice because the acoustic collection is much larger.

The script resamples audio, derives spectral features and turns MIDI annotations into onset and sustain targets. The first network uses the recordings alone. The second also uses randomly generated exercises with single notes, chords and repeated strokes. The third learns from the recordings with six additional targets, one for attacks on each string. Its overall attack score helps verify pitches. The fingering search still chooses the strings. Only learned parameters and normalization statistics ship with Fretline. No user audio is involved.

Use the [benchmark](benchmarks/passages.md) with unchanged scoring and filter settings. Development results informed model and decoder choices. Report the holdout separately. It includes players 04–05 performing chart 3 in each style, plus electric takes 10–12. The electric takes share a player across splits. The full set combines development and holdout. Scores measure exact pitch and attack timing within 50 ms. They do not establish correct sustain, technique or a player's original fingering.

## Results on direct guitar

The extended benchmark has 1,571 fully labeled notes on 42 recordings. The table compares the recall checkpoint at `686b25d` with the three-model detector in Chords mode. Both runs use the same recordings, filters and scoring. Each match is a note that made it into the playable tab.

| Filter | Decoder | Found | Missed | Extra | Recall | Precision | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| All detections | Checkpoint | 1,496 | 75 | 418 | 95.2% | 78.2% | 85.9% |
| All detections | Current | 1,494 | 77 | 373 | 95.1% | 80.0% | 86.9% |
| Balanced | Checkpoint | 1,443 | 128 | 151 | 91.9% | 90.5% | 91.2% |
| Balanced | Current | 1,435 | 136 | 108 | 91.3% | 93.0% | 92.2% |
| Strong only | Checkpoint | 1,423 | 148 | 112 | 90.6% | 92.7% | 91.6% |
| Strong only | Current | 1,413 | 158 | 79 | 89.9% | 94.7% | 92.3% |

Balanced removed 43 extra notes at the cost of eight fewer matches. For example, at 5.35 seconds in GuitarSet `00_BN1-129-Eb_comp`, Balanced now keeps all four annotated pitches (51, 62, 67 and 70) and filters out an extra lower octave (58).

On the 29 development recordings, Balanced matched 1,047 of 1,149 notes with 77 extras, down from 1,054 matches with 110 extras. On the 13 held-out recordings, Balanced matched 388 of 422 with 31 extras, down from 389 matches with 41 extras. Holdout precision rose from 90.5% to 92.6% and recall fell from 92.2% to 91.9%. Strong only reached 93.9% precision on holdout. All detections reached 93.1% recall there. No filter achieved 95% precision and recall together.

All detections left nine notes unplaced, down from 11. Balanced and Strong only left none unplaced. Neither run produced a chord that violated the benchmark's string, pitch, fret or stretch checks.

## After separation

On the 12 electric guitar and drum mixes, All detections found 372 of 399 notes after Mega separation, down from 373. Precision rose from 89.2% to 89.9% and recall fell from 93.5% to 93.2%. The backing tracks use arranged drum samples. Results on commercial full-band recordings may differ.

On those same separated stems, the improvement was smaller for the two stricter filters. Balanced removed one extra note and lost one match (94.1% precision, 88.7% recall). Strong only removed one extra note and lost four matches (94.8% precision, 86.2% recall).

At about 0.68 seconds in EGSet12 take 04, both detectors retain the repeated four-note chord (58, 63, 67 and 72) on the separated stem with All detections.

## Repeatability and cost

Five alternating passes per detector reproduced the All detections counts exactly. Each pass used a fresh track for each of the 46 decoded recordings. Median time for direct Chords detection, fingering and scoring on this machine rose from 7.86 s (7.00–10.46) to 9.28 s (9.09–10.54). The third network adds a spectral analysis and CPU inference per guitar stem. Other tests ran concurrently and the timing ranges overlap. Treat these times as approximate. The two confidence filters were each checked once per detector in this series.

## Reproduce training

Prepare the [extended dataset](benchmarks/real.md) locally and run the following from the repository root with the CUDA environment active.

```powershell
git checkout cd73a93 # in a separate training checkout only
python -m fretline.benchmark prepare real --extended
python -m tools.train_guitar --dataset .benchmark/datasets/real
```

The script verifies the inputs and trains each network for 5,400 updates. It writes a new model to `.benchmark/training/guitar.npz`, leaving the bundled model in place. The first training run used a half-precision feature cache. The combined script computes features directly and releases the first dataset before building the larger string dataset. Numerical precision and GPU operations can change learned values between runs. Test a replacement in a separate checkout with the same benchmark recordings and settings. The benchmark fingerprints the model bytes along with the production code.
