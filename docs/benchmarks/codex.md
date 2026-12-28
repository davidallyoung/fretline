# What a reasoning model can hear in a guitar passage

[All benchmarks](README.md) · [Reasoning effort and parallel sections](effort.md) · [Simultaneous guitars](overlap.md) · [Studio instructions](../../README.md#transcribe-a-full-stem-with-codex)

**The strongest evidence is for choosing pitches and strings in an exposed riff.** Three independent Codex sessions each recovered 63 of the 64 written pitches in the Full Circle intro. On a second recording, the model chose the annotated string for 22 of 23 notes where the local detector and fingering search found only four positions. A different recording produced inconsistent results. We have no full-song, multi-guitar accuracy estimate for the language model.

## What the model did

We gave each session an anonymous mono WAV, six open pitches, the clip duration, and a request for timed MIDI pitches with string and fret. The agent could ask three questions about the original 44.1 kHz waveform. The model received a 16 kHz listening copy.

1. **Where do attacks occur?** Positive changes in the spectrum suggest pick times. A ringing string can stay loud across the next attack. The model can compare the spectrum before and after the attack to isolate what changed.
2. **What frequencies appeared?** The strongest peak can sit an octave or more above the played note. At about 0.45 s in the Full Circle intro, peaks near 139, 208 and 277 Hz fit harmonics two through four of a roughly 69 Hz fundamental. The low string can explain those peaks even when its fundamental is weak.
3. **Which harmonics support a proposed pitch?** The agent can inspect frequency and amplitude near multiples of a candidate fundamental. It can then compare repeated phrases and choose frets that leave room for ringing notes. A single pitch can have several playable positions.

The initial exploratory analyst also fitted the gradual sharpening of upper partials to investigate whether two attacks could have used the same string. The blind sessions had no dedicated fitting tool. These observations suggest useful strategies. The trial did not isolate the causal contribution of the audio input, the instructions or any individual tool.

## Blind test

We froze the reference manifest before running 15 sessions, three per clip. Each used the same model (`gpt-6.3-astra`) in a fresh ephemeral Codex app-server process, an empty working directory, isolated dynamic tools and no thread history. Each session made 4–14 measurement requests. The model had no workspace tools, search, prior tabs, song title, proposed pitches, other submissions or reference timestamps. The host selected the passages and later scored the original answers. Isolation concerns the inputs and tools. We cannot rule out recognition from model training.

The local comparison used Chords, both channels and Balanced (0.5) on the same normalized clips. Counts can differ from running the detector on the complete recording. Each timed hit requires one-to-one matching of the sounding pitch including octave within 50 ms. A position hit also requires the written string and fret. The second half of the intro uses longest common subsequence in order because its timing is uncertain.

| Passage | Reference notes | Studio pitch hits / predictions | Codex pitch hits / predictions, three trials | Studio → Codex position hits |
|---|---:|---:|---|---|
| Full Circle, 0–6.25 s | 32 | 22 / 34 | 32 / 32 each | 22 → 32 each |
| Full Circle, 6.25–12.28 s, order only | 32 | 19 / 52 | 31 / 31 each | 10 → 25 each |
| EGSet12 take 10, first 8 s | 23 | 22 / 23 | 22 / 23 each | 4 → 22 each |
| EGSet12 take 11, first 8 s | 10 | 3 / 9 | 0 / 6, 4 / 10, 4 / 10 | 3 → 0, 4, 4 |
| Extraordinary, rhythm excerpt | 5 | 5 / 5 | 5 / 5 each | Unverified |
| Karma, lead excerpt | 3 | 3 / 3 | 3 / 3 each | Unverified |

- **Full Circle** used a center guitar estimate in Drop D♭. The [community tab](https://tabs.ultimate-guitar.com/tab/movements/full-circle-tabs-2255451) supplies pitches and fingering. The first 32 times were interpolated from three anchors. Techniques, duration and articulation were ungraded. Agreement is not proof of the original player's fingering.
- **[EGSet12](https://zenodo.org/records/11406378)** used direct guitar audio and published per-string JAMS labels. Several lower pitches on take 11 appeared about two semitones above the annotation in local spectra. We retained the published labels. This case needs review before drawing conclusions about model quality.
- **[AlbumDB](https://zenodo.org/records/19683001)** used estimated parts and the first fully checked windows of two rock songs. Eight notes and a tie with the local detector give very little evidence about separation.
- **Post-hoc control** changed pitch and speed differently in the two halves of the first timed passage, keeping the stated tuning unchanged. All three new sessions tracked all 32 transformed pitches within 50 ms. One added three extras. The studio matched 22 of 32. This supports sensitivity to the recording. It does not establish generalization to unseen songs.

### Keep the experiments separate

The [whole-song overlap experiment](overlap.md) automated picking, strumming and repetition with local signal processing. Its results are **not LLM scores**. It used fixed separated WAVs and exposed substantial wrong-track leakage. The model cannot reliably identify which player owns a note from these results. A future comparison should freeze unseen passages before tuning, vary the number of active guitars, include target rests, and score wrong-track extras alongside recall. Compare audio-only sessions against measurement-assisted sessions and record cost, latency and failures.

## Repeating and auditing the test

Start with the same time bounds, stem, channel, tuning and capo for both methods. Freeze a separate answer key, record clip hashes, and keep titles, references and earlier answers out of the model inputs. Run independent sessions, include failures and report both missing and extra notes. A string mismatch on a correct pitch deserves its own count. Keep private recordings, raw model answers and individual logs outside Git. On the original machine the ignored `.benchmark/isolated/` directory holds the trial protocol, submissions and scoring scripts. Re-scoring saved answers requires no model calls.

The [studio adapter](../../src/codex/session.rs) uses a fresh session for each attempt at an audible section and the [three measurement tools](../../src/analysis/measurements.rs). Fretline requests `gpt-6.3-astra` with low effort by default and now processes up to six sections in parallel by default, with one retry for invalid notes. The published timings predate this change. The tested CLI reported `0.179.0-alpha.5.1`. Audio input and isolated tool support are experimental. The app prompt additionally covers capo-relative frets and physical limits. Model versions and answers may vary. The app checks each reply and uses estimated sustains of at most 350 ms. It does not feed the model the local transcription.

**Full-stem workflow.** A single action starts the whole selected stem, regardless of the current playback position. For tracks over 15 seconds the studio divides the clock into equal sections of at most 14 seconds with up to 500 ms of context on either side. It skips sections with a peak below 0.0001 in the selected channel or downmix. Each model sees only one window. Onsets return to the song clock. When both estimates place the same pitch within 50 ms across a boundary, the cut moves into a nearby gap. Repeated phrases can still receive different fingerings in different windows.

The studio keeps the existing tab intact until a complete transcription succeeds. It can resume the most recent interrupted job on matching settings. The blind clip results above predate this workflow. They do not quantify full-stem accuracy, identity continuity or errors at section boundaries.

Offline tests exercise clipping, validation, session messages, measurements and error handling with generated signals and simulated responses.

```powershell
python -m unittest tests.transcription.test_codex tests.web.test_codex
```
