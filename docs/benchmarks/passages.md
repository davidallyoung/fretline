# Measure transcription quality

[All benchmarks](README.md)

A guitarist can lose part of a chord even when attack timing improves. Compare
the played pitches, attacks, fingering, metronome, key and separation individually.
Start with the passages below, then add a clip where you hear a problem.

For whole rock songs, [score individual electric guitar takes](multiguitar.md)
against the original multitracks and replay the tab at any section.

## Check the current app

Follow [setup](../../README.md#fresh-installation), include `--group smoke` for
the optional Chrome test, then run these PowerShell commands from the repo root.
The generated suite needs no recordings or separation weights.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m fretline.benchmark prepare generated
$clips = ".benchmark/datasets/generated/manifest.json"
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/quick/base
Start-Process .benchmark/runs/passages/quick/base/index.html
```

Each `run` writes a standalone **Tab quality** report. It counts the notes and
attacks found, missed and added against the reference. The tables use fully
labeled intervals. Expand a passage to inspect partial labels and play the
recording alongside the generated tab. You only need one run for this.

## Optional experiment with the note filter

These commands use the same app and recordings. They compare **All detections**
with **Strong only** (0.6). The second unfiltered run measures ordinary
variation. Each filter has its own results page linked from the comparison.

```powershell
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/quick/repeat
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/quick/strict --filter 0.6
& $python -m fretline.benchmark compare .benchmark/runs/passages/quick/base .benchmark/runs/passages/quick/strict .benchmark/runs/passages/quick/review --repeat .benchmark/runs/passages/quick/repeat
Start-Process .benchmark/runs/passages/quick/review/index.html
```

The default `quick` subset runs both Single line (`melody`) and Chords on
development clips marked quick. Select `--subset dev` for all development
cases. Reserve `--subset holdout` for evaluation after tuning and run
`--subset all` for the broader check. An ID identifies a single excerpt
and render. All tones, excerpts and mixes of a performance or song must
share its split. The runner checks this across the input manifest before
selecting cases. Keep related takes together across manifests too.

## Real recording and full pipeline

Read the [recording sources, licenses and acquisition notes](real.md)
before downloading. The extended set scores pitches on 12 electric and 30
acoustic recordings. It also includes four rhythm-only or partially labeled
recordings. MVSep Mega runs on paired mixes of the 12 electric takes.
Review [model terms](../../THIRD_PARTY.md#models)
before using `--mega`. The app downloads weights on first use. To reuse another
checkout's checkpoint, append `--weights C:\path\to\mega.ckpt` to each run.
The production loader verifies the SHA-256. Omit `--clicks` on machines
without Chrome and Playwright.

```powershell
& $python -m fretline.benchmark prepare real --download --extended
$clips = ".benchmark/datasets/real/extended.json"
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/full/base --subset all --mega --clicks
Start-Process .benchmark/runs/passages/full/base/index.html
```

To repeat the optional filter experiment on these recordings, run

```powershell
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/full/repeat --subset all --mega --clicks
& $python -m fretline.benchmark run $clips .benchmark/runs/passages/full/candidate --subset all --mega --clicks --filter 0.6
& $python -m fretline.benchmark compare .benchmark/runs/passages/full/base .benchmark/runs/passages/full/candidate .benchmark/runs/passages/full/results --repeat .benchmark/runs/passages/full/repeat
```

For a code change, **omit the filter override**. Capture the baseline and
reruns before editing. Run the candidate command from the other revision
with the same benchmark, environment, settings, device, absolute manifest path
and a new output directory. Pass absolute run directories to compare across
worktrees. A code revision and a filter change together confound the result.
The report records both revisions, production source fingerprints including
uncommitted edits, dependencies, model identifiers, device and settings.
Changing the scorer requires recapturing both sides. Check the dependency
and device metadata before attributing any difference to the code.

Each capture uses a fresh output directory, decodes to the studio's stereo
44.1 kHz PCM, crops on the sample clock and runs the production analyzers.
`Track.make_tab` starts with an empty event cache for each route and detector.
Every requested separation runs again, including the 53-category model pass.
The benchmark measures the named Mega stem before optional spatial subdivision.
Model weights may be reused. `weights_cached` records checkpoint availability.
The saved WAVs are the actual inputs and outputs for replay.

## Read the results

1. Check coverage first. A missing dataset is skipped. A missing requested
   stem fails extraction and both dependent tab jobs even when another guitar
   category exists. Count `sources` failures once per mix. The runner saves
   results and exits nonzero on failures or missing data. Disabled separation
   is an intentional skip. Direct scores remain inspectable. Synthetic guitar
   may be classified as a different instrument.
2. Open `index.html` in Chrome and expand a passage. Click **Direct**, **Mix**,
   **Extracted** or **Generated tab** to play the same short window.
   Comparisons label each tab by filter, run or code version. The tab buttons use
   Fretline's synthesizer. Check raw confidence, filtering and final positions
   in each local `run.json`. A failure appearing only on the extracted audio
   warrants listening to the stem before blaming the detector.
3. Read the [event, playability and coverage rules](notes.md) and
   [generated cases, full-mix and source metrics](auxiliary.md).
   Tab summaries pool matched offsets and event counts. Other metrics use
   per-clip means over paired available samples. Song, split, technique,
   tone, tempo and subdivision breakdowns are available for labeled clips.
   Each render contributes separately. Avoid treating them as independent songs.
4. `comparison.json` records before, after, candidate minus baseline, counts,
   per-passage errors, direct-to-separated changes, repeated-pick disagreements
   and exclusions. IDs, decoded sample hashes and reference fingerprints
   must agree. Only successful observations common to all runs enter the
   paired scores. If coverage shrinks, inspect every failure before deciding.
5. Supply one or more independent `--repeat DIR` arguments. The range includes
   the baseline and all reruns. A directional metric outside that range gets
   a review flag. Without repeats the report only shows deltas. A small
   sample can underestimate variation, especially in browser timing.
   Repeat borderline results and inspect counts and holdout examples.

Keep run folders, private manifests and the HTML and detailed JSON under
ignored `.benchmark/`. The report references local audio files. Only
`aggregate.json` is intended for sharing. It omits paths, individual errors,
annotations, clip IDs, provenance and breakdowns. Review even aggregated
results for disclosure before sharing.

### Example from the original five-passage run

At revision `57f96d0` on an RTX 3080 Ti, raising the confidence threshold
from 0 to 0.6 changed the following results. All five real excerpts used
50 ms labels. Only EGSet12 had complete pitches. IDMT added two complete
attack references. Guitar-TECHS contributed partial recall and timing.

| Measure | Filter off | 0.6 |
|---|---:|---:|
| Chords note F1 on EGSet12 direct | 0.927 | 0.882 |
| Chords note F1 on the same take after Mega | 0.927 | 0.882 |
| Single line note F1 on EGSet12 direct | 0.788 | 0.750 |
| Chords attack F1 on three complete direct excerpts | 0.912 | 0.952 |

Five baseline captures reproduced the tab scores. At 0.364 s in EGSet12,
Chords found MIDI 56, 60 and 65 at 0.360 s. The filter removed the latter
two at confidences 0.570 and 0.548 on the direct take. The same pitches
disappeared after filtering the separated take, whose guitar SI-SDR was
23.24 dB. This is evidence about that passage. The higher aggregate attack
score alone would miss the lost chord tones.

## Add a problem passage

Save a local file such as `.benchmark/datasets/mine/manifest.json` with the recording
next to it. This example describes a short excerpt on the original decoded
clock. File names resolve relative to the manifest.

```json
{
  "version": 1,
  "cases": [{
    "id": "take-a-bar-4", "song": "song-a", "performance": "take-a",
    "split": "dev", "quick": true, "audio": "isolated.wav",
    "start": 12, "end": 15, "stem": "electric-guitar", "target": "one",
    "tuning": [40, 45, 50, 55, 59, 64], "capo": 0,
    "channel": "both", "filter": 0, "detectors": ["melody", "chords"],
    "precision_ms": 20, "complete": [[12, 12.5]],
    "notes": [{"start": 12.137, "pitch": 64}, {"start": 12.263, "pitch": 64}],
    "description": "The second pick disappears after the rest.",
    "provenance": "Local take v1, checked against isolated audio"
  }]
}
```

Use channel `"0"` or `"1"` for one side. Filters are 0, 0.5 and 0.6.
Use `"target": "all"` when labeling all guitars. Add `"mix": "mix.wav"`
for a paired test with identical time origin, and describe the levels,
panning and expected instruments as in the generated manifest. For partial
labels set `complete` only where every event is known. For a listening
example omit both `notes` and `attacks`. Keep uncertain, score-grid and
performed onset times separate. Use the isolated audio to check repeats,
rests and strums before enabling tight tolerances.

Run `python -m unittest discover` in the project environment to exercise
known degradations, coverage, privacy, stage traces and report generation.
