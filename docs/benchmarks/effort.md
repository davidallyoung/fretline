# Codex transcription speed and accuracy

[All benchmarks](README.md) · [Blind transcription](codex.md) · [Studio settings](../../README.md#transcribe-a-full-stem-with-codex)

## Six-clip pilot

**Astra low is the first setting to try for a fast draft.** It finished in 88 seconds across two batches, 4.7 times faster than high on these inputs. It matched all 32 opening pitches and positions in Full Circle. In the chorus it matched 35 of 42 pitches and only 14 written positions, with 38 extra attacks. The local detector matched 29 of 42 pitches with 15 extras. More reasoning did not reliably remove the second guitar.

| Model and input | Effort | Mean F1 | Distinct overlap | Wall time | Invalid or timed out | Full Circle position hits |
|---|---|---:|---:|---:|---:|---:|
| Local Chords | — | 64.8% | **59.7%** | — | 0 | 29/74 |
| Astra + audio | low | **66.5%** | 55.5% | 87.8 s | 0 | 46/74 |
| Astra + audio | medium | 63.9% | 51.5% | 164.5 s | 0 | 46/74 |
| Astra + audio | high | 65.3% | 50.7% | 414.7 s | 0 | 46/74 |
| Astra + audio | xhigh | 52.4% | 31.3% | 595.7 s | 2 | 32/74 |
| Astra + audio | max | 27.6% | 16.3% | 600.1 s | 4 | 32/74 |
| Astra measurements only | medium | 62.7% | 49.7% | 245.6 s | 0 | 42/74 |
| Sol measurements only | medium | 57.6% | 45.1% | 257.1 s | 1 | 53/74 |
| Luna measurements only | medium | 0.0% | 0.0% | 32.0 s | 5 | 0/74 |

The distinct overlap column is an exploratory average of four clips, excluding the exposed intro and doubled Karma lead. Three of those four use automatic references. Low produced 44 possible competing-guitar attacks across both duets and the two rock passages, medium 52, high 59 and local Chords 31. In the first duet, low and high each recovered 17 of 18 target attacks. Low added 11 extras and high added 29. Ten and 26 of those extras respectively matched the other player.

| Model and input | Intro | Chorus | Duet 1 | Duet 5 | Karma | Extraordinary |
|---|---:|---:|---:|---:|---:|---:|
| Local Chords | 68.7% | 67.4% | 83.7% | 64.0% | 81.5% | 23.5% |
| Astra audio low | 100% | 60.9% | 73.9% | 58.8% | 77.4% | 28.2% |
| Astra audio medium | 100% | 57.9% | 61.8% | 62.7% | 77.4% | 23.5% |
| Astra audio high | 100% | 60.7% | 53.1% | 65.3% | 88.9% | 23.5% |
| Astra audio xhigh | 100% | Timeout | 60.0% | 65.3% | 88.9% | Timeout |
| Astra audio max | 100% | Timeout | Timeout | 65.3% | Timeout | Timeout |
| Astra measurements | 100% | 51.2% | 61.8% | 62.7% | 77.4% | 23.0% |
| Sol measurements | 100% | 56.9% | 60.7% | 62.7% | 65.1% | Invalid |
| Luna measurements | Empty | Invalid | Invalid | Invalid | Invalid | Invalid |

Sol matched more written positions in the Full Circle chorus than any other setting. It took longer than Astra at matched medium effort and failed studio validation on Extraordinary. Luna returned five invalid replies and one empty tab. We used the same playability checks for all conditions. Neither smaller model is a reliable substitute on this sample.

## Adjacent sections in the studio

**Two workers are worth trying as an opt-in setting.** Neither parallel setting passed the reliability check. Each worker count completed four of five recordings and failed validation on a different one. These results are one run each and cannot establish a causal effect of concurrency on model accuracy.

| Input | Serial time / F1 | Two workers | Three workers |
|---|---:|---:|---:|
| Full Circle, center 0–36.28 s | 190.8 s / 91.1% | 98.2 s / 91.4% | 47.8 s / 88.5% |
| Duet 1, guitar 1 0–34.5 s | 157.0 s / 65.6% | 116.5 s / invalid | 74.1 s / 66.7% |
| Karma, left lead 146–180.5 s | 81.8 s / 73.9% | 42.7 s / 76.0% | 44.4 s / invalid |
| Duet 5, guitar 1 0–41.5 s | 178.0 s / 72.3% | 119.1 s / 70.6% | 72.6 s / 71.0% |
| Extraordinary, lead 63.6–98.1 s | 147.9 s / invalid | 96.6 s / 34.3% | 49.5 s / 14.5% |
| Mean F1 including failed jobs | 60.6% | 54.4% | 48.1% |

- **Two workers** gave a median 1.91× speedup (range 1.49–1.94×) and mean F1 of 79.1% → 79.3% on Full Circle, Karma and Duet 5.
- **Three workers** gave a median 2.45× speedup (range 2.12–3.99×) and mean F1 of 76.3% → 75.4% on Full Circle and both duets.
- **Only Full Circle and Duet 5** completed with all worker counts. On these two, mean F1 was 81.7%, 81.0% and 79.8% respectively. Even though parallelism reduced wall time, each run still made three requests per recording.

Across 192 written Full Circle attacks the serial, two-worker and three-worker jobs recovered 175, 175 and 170 pitches in order. Written string and fret matches fell from 92 to 86 to 83. All three matched the first 32 timed pitches and only eight of their written fingerings. The shorter standalone clip matched all 32 fingerings. The additional audio context, section length and independent sampling all changed between these experiments. Repeat with fixed section lengths before choosing a production default.

**Test design.** Each input has three adjacent audible sections. Run Astra low with audio, alternating serial-first and parallel-first across recordings. The studio uses up to 15 seconds per request with 500 ms of context at each internal edge. A later two-worker check ran the recordings in reverse order and reused the original serial control. Service load and model variation can affect every run. An apparent speedup greater than the number of workers means individual requests ran faster too.

The initial target was a median wall-time reduction of at least 20%. Flag any new failed job, a drop above one F1 percentage point on average or above three points on any paired job. These practical thresholds have no statistical confidence bounds. Count a failed job as zero for the all-recording average. Exclude incomplete jobs from paired times and paired accuracy. All comparisons use the same fixed normalized audio and prompt hashes.

For Full Circle, count the longest common pitch subsequence in each of four passages, including both halves of the intro and two verse cycles. Measure written positions separately and also check the opening 32 notes at 50 ms. The other recordings use timed pitch F1 throughout. The longer Extraordinary and Full Circle excerpts use different guitar parts from the six-clip rhythm tests.

The offline scheduling check replayed fixed synthetic answers across 52 stems on 13 recordings. All three worker counts had identical normalized inputs and identical assembled notes. This verifies ordering, silence handling and stitching with deterministic replies. It makes no claim about full-corpus model accuracy.

## What the scores measure

We held the separated recording fixed for every model. Each trial used a fresh ephemeral Codex CLI session, tuning, the standard studio prompt and three local measurement tools. The audio condition also received a 16 kHz mono WAV. The tools analyzed the original 44.1 kHz signal. No artist, song title, other submissions, tab or reference timing went into the prompt. The model can still recognize music from training.

The CLI on this machine reported `gpt-6.3-astra` with high effort by default. Of the models tested, only Astra offered native audio input. To compare `gpt-6-luna` and `gpt-6.2-sol` with Astra, all three also ran at medium effort with only numerical measurements available. The harness checks the resolved model and effort before submitting the turn. Measurements still go online. These comparisons say nothing about how the smaller models would perform with direct audio.

| Recording | Interval | Separated input | Reference attacks |
|---|---:|---|---:|
| Full Circle | 0–6.25 s | Center solo, Drop D♭ | 32 |
| Full Circle | 63.25–69.25 s | Right rhythm, Drop D♭ | 42 |
| GuitarDuets demo1 | 3–9 s | Harmonic separation, first guitar | 18 |
| GuitarDuets demo5 | 33–39 s | Harmonic separation, first guitar | 16 |
| Karma | 164–170 s | Stereo partition, left lead | 15 |
| Extraordinary | 63.6–69.6 s | Stereo partition, second rhythm take | 50 |

Each trial gets one-to-one matches for exactly the right MIDI pitch within 50 ms. F1 is twice the matches divided by reference plus predicted notes. A position match also requires the written string and fret. Invalid replies, empty predictions against nonempty references and timeouts earn zero. The studio caps each session at 300 seconds and 24 measurement requests. No retries. We averaged the six F1 scores equally. Wall time sums two batches of three concurrent requests, each containing one clip per source. One sample per combination gives no estimate of repeatability. Cached input can account for much of reported token usage.

Full Circle uses the [community tab](https://tabs.ultimate-guitar.com/tab/movements/full-circle-tabs-2255451) and inferred timing, including a 162 BPM grid in the chorus. GuitarDuets and the rock multitracks use automatic note estimates from the corresponding **isolated guitar** cropped on the same clock. These estimates share a detector with the local Chords baseline, which can favor local scores. Only seven rock notes have separate manual labels here.

An extra note counts as a possible wrong guitar when another take has that pitch within 50 ms and the intended take has none within 100 ms. A silent prediction avoids these extras and misses every reference note. Karma doubles its line so this test cannot distinguish the players there. Extraordinary includes 5.4 seconds with at least three active guitars. The pilot measures transcription of selected estimates, with no changes to separation.

## Rerun with private recordings

Use the project environment and a signed-in Codex CLI. Every audible section starts an online session, so check the number of clips and expected usage first. Keep recordings, references and replies under the ignored `.benchmark` directory. In a JSON manifest, map each clip name to a record with these fields.

| Field | Contents |
|---|---|
| `sha256` | Hex SHA-256 of `<name>.wav` beside the manifest, 44.1 kHz |
| `tuning` | Six open-string MIDI pitches from low to high, no capo |
| `notes` | List of objects with clip-relative `start` in seconds and `pitch` in MIDI. Optionally include `string` and `fret` on all notes. |
| `other` | Optional list of competing notes on the same clock |

For a short batch use 0.5–15 second clips and a fresh result path. Run each level with the same manifest. Use `--measurements-only` in place of `--send-audio` for the matched tools comparison. For the paired test use a separate manifest of longer recordings with enough audible sections to saturate the workers.

```powershell
python -m fretline.benchmark.multiguitar.effort .benchmark/clips.json .benchmark/low.json --model gpt-6.3-astra --effort low --workers 3 --send-audio
python -m fretline.benchmark.multiguitar.effort .benchmark/stems.json .benchmark/paired.json --model gpt-6.3-astra --effort low --workers 3 --send-audio --paired-sections
python -m unittest tests.benchmark.test_effort tests.transcription.test_codex tests.web.test_codex
```

The paired command runs each WAV twice through the studio job, alternating which worker count runs first. It includes startup, all requests, validation and assembly in the measured time. It stores per-section timings and hashes of normalized audio plus prompt. It reports a ratio only for complete runs with identical input hashes and measured concurrency reaching the requested worker count. The reusable scorer assumes timed references. The longer Full Circle check in this pilot uses a separate pitch-order comparison because most of the written tab lacks exact times.
