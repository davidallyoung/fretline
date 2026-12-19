# Guitar chord detection

Select a guitar stem and choose **Chords**. On imports, **Balanced** filters out weaker detections. Use **All detections** to hear more of a chord or pick out quickly repeated strokes. It can also include extra pitches and attacks. Compare the generated tab with the selected stem before practicing a difficult passage.

## What runs locally

Fretline runs Basic Pitch, then combines its note and attack estimates with the recording's spectrum. The guitar model measures the fundamental and its harmonics, changes in their energy, neighboring octaves and the number of active pitches. It averages two small convolutional networks that estimate attack and sustain about every 11.6 ms. Overlapping blocks give the model context on both sides of a boundary.

The decoder can keep a quiet pitch during a strong strum. For a quickly repeated chord, it checks the earlier voices for new transients even if some strings are still ringing. A much weaker octave that stays phase locked to a simultaneous lower string is likely an overtone. This check can suppress a very precisely tuned octave. The confidence filters use the individual voice scores. The same fingering search assigns the notes to strings for every filter.

The model runs on the CPU and uses the bundled [guitar.npz](../fretline/transcription/guitar.npz) arrays. It applies to guitar, acoustic guitar, electric guitar and the left, center and right electric guitar stems. Other stems keep the original Basic Pitch decoder. Single line uses its own detector.

## Training data and evaluation

The [training script](../tools/train_guitar.py) uses two collections with [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) recordings and annotations.

- [GuitarSet 1.1.0](https://zenodo.org/records/3371780) by Q. Xi, R. Bittner, J. Pauwels, X. Ye and J. P. Bello, ISMIR 2018. Training uses 140 microphone recordings from players 00–03 and charts 1 and 2, excluding every performance in the extended benchmark.
- [EGSet12](https://zenodo.org/records/11406378) by H. E. Pedroza, W. Abreu, R. Corey and I. R. Roman, DAFx 2024. Training uses the portions after 10 seconds of takes 01–09. These share songs and a player with the development excerpts. Those excerpts end by 8 seconds. Training samples the electric portions twice because the acoustic collection is much larger.

The script resamples audio, derives spectral features and turns MIDI annotations into onset and sustain targets. One network uses the recordings alone. The other also uses randomly generated exercises with single notes, chords and repeated strokes. Only the learned parameters and normalization statistics ship with Fretline. No user audio is involved.

Use the [benchmark](benchmark.md) with unchanged scoring and filter settings. Development results informed model and decoder choices. Report the holdout separately. It includes players 04–05 performing chart 3 in each style, plus electric takes 10–12. The electric takes share a player across splits. The full set combines development and holdout. Scores measure exact pitch and attack timing within 50 ms. They do not establish correct sustain, technique or a player's original fingering.

## Results on direct guitar

The extended benchmark has 1,571 fully labeled notes on 42 recordings. The table compares the original decoder at `2b8122f` with this model in Chords mode. Each true positive is a note that made it into the playable tab. Choose a filter based on whether you would rather correct missing or extra notes.

| Filter | Decoder | Found | Missed | Extra | Recall | Precision | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| All detections | Original | 1,303 | 268 | 340 | 82.9% | 79.3% | 81.1% |
| All detections | Guitar | 1,496 | 75 | 418 | 95.2% | 78.2% | 85.9% |
| Balanced | Original | 1,182 | 389 | 201 | 75.2% | 85.5% | 80.0% |
| Balanced | Guitar | 1,443 | 128 | 151 | 91.9% | 90.5% | 91.2% |
| Strong only | Original | 892 | 679 | 99 | 56.8% | 90.0% | 69.6% |
| Strong only | Guitar | 1,423 | 148 | 112 | 90.6% | 92.7% | 91.6% |

With All detections, development recall rose from 923 to 1,100 of 1,149 notes. On the 13 held-out recordings it rose from 380 to 396 of 422 notes (90.0% to 93.8%). Holdout precision rose from 70.9% to 73.9%. The additional false positives were concentrated in the development recordings. The full-set score does not predict the accuracy of a new song.

The guitar model left 11 detected notes unplaced across the 42 recordings with All detections, compared with two previously. Neither run produced a chord that violated the benchmark's string, pitch, fret or stretch checks. Balanced left no notes unplaced with the guitar model.

## After separation

On the 12 electric guitar and drum mixes, All detections found 373 of 399 notes after Mega separation, up from 299. Precision rose from 83.1% to 89.2% and recall from 74.9% to 93.5%. The backing tracks use arranged drum samples. Results on commercial full-band recordings may differ.

For example, at about 0.68 seconds in EGSet12 take 04, the earlier tab on the separated stem contained MIDI pitches 67 and 72. The new tab also places pitches 58 and 63, completing the repeated four-note chord.

## Repeatability and cost

Five alternating passes per decoder reproduced the All detections counts exactly. Each pass used a fresh track for each of the 46 decoded recordings. Median time for direct Chords detection, fingering and scoring on this machine rose from 4.07 s (3.96–4.25) to 7.37 s (7.05–11.47). The additional CPU inference runs on each guitar stem. Other tests were running concurrently, so treat these times as approximate. The two confidence filters were each checked once per decoder.

## Reproduce training

Prepare the [extended dataset](benchmark-real.md) locally and run the following from the repository root with the CUDA environment active.

```powershell
python -m fretline.benchmark.real --extended
python -m tools.train_guitar
```

The script verifies the inputs and trains each network for 5,400 updates. Allow about 12 GB of available system memory for feature preparation. It writes a new model to `.benchmark/training/guitar.npz`, leaving the bundled model in place. The first training run used a half-precision feature cache. The combined script computes both sets of features directly. Numerical precision and GPU operations can change learned values between runs. Test a replacement in a separate checkout with the same benchmark recordings and settings. The benchmark fingerprints the model bytes along with the production code.
