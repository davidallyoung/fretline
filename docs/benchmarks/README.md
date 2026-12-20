# Fretline benchmarks

See [Python, .NET and Rust](backends.md) for the current end-to-end comparison. The research commands below use the historical checkout at `cd73a93`. Use that revision in a separate worktree for training, dataset preparation and replay.

Choose the question first. The workflows measure different things and
produce different reports.

| Question | Guide | Inputs | Output |
|---|---|---|---|
| Did a change improve pitch, timing or fingering? | [Passages](passages.md) | Generated phrases or [annotated recordings](real.md) | `run.json` and a replay page. Compare two captures with `compare`. |
| Can a splitter recover both takes when their stereo positions change? | [Controlled duets](duet.md) | Pairs of EGSet12 takes with drums, four stereo layouts | `scores.json` and a console summary |
| Can two players be distinguished without panning? | [GuitarDuets](guitarduets.md) | Classical duet mixes with separate audio references | Isolation change, cross-part tab agreement and replay |
| Does one output follow the same guitar for an entire song? | [Multi-guitar songs](multiguitar.md) | AlbumDB or aligned local multitracks | `run.json`, per-song results and synchronized replay |
| Can exposed phrases guide separation elsewhere? | [Audio guidance](guidance.md) | AlbumDB and GuitarDuets | Chosen clips, isolation outside the clips, controls and tab comparisons |
| Do tabs stay on the right guitar during overlap? | [Simultaneous guitars](overlap.md) | Existing AlbumDB and GuitarDuets runs | Tab recovery, two versus three or more active takes, and wrong-track notes |
| Can a reasoning model transcribe a passage from audio and tuning? | [Blind Codex trials](codex.md) | Anonymous guitar clips and three measurement tools | Timed pitch, string choice, repeatability and a transformed-audio control |
| How much faster can Codex transcribe a stem at comparable accuracy? | [Reasoning effort and parallel sections](effort.md) | Full Circle, GuitarDuets and rock multitracks | Matched wall time, pitch F1, string choice, competing notes and failures |

**Start with passages** for a quick check without recording downloads. The
[scoring guide](notes.md) explains note matching and incomplete labels.
[Other measures](auxiliary.md) cover rhythm, key, click timing and stem quality.
Try the [section splitter](multiguitar.md#experiment-with-section-changes)
when different guitar takes occupy the same stereo position in successive sections.
For separation work, check the duet and song results together. Short passages
do not reveal a change in guitar identity across sections.

## First run

From the repository root with the [project environment](../../README.md#fresh-installation)
active, run the following commands. Use a new output directory on each run.

```powershell
python -m fretline.benchmark prepare generated
python -m fretline.benchmark run .benchmark/datasets/generated/manifest.json .benchmark/runs/passages/first
Start-Process .benchmark/runs/passages/first/index.html
```

Run `python -m fretline.benchmark --help` to list workflows or append
`--help` to a command such as `prepare`, `duet` or `multiguitar`.
Only the passage workflow accepts `compare`. Whole songs use a manifest with
`songs` and passages use one with `cases`.

## Local files

Keep recordings and results in the ignored `.benchmark/` directory.
Preparation commands default to the dataset paths below. Choose run paths
when invoking a benchmark.

```text
.benchmark/
  datasets/
    generated/       synthesized phrases and manifest
    real/            annotated takes, mixes and extended manifest
    albumdb/         multitrack recordings and song manifest
    guitarduets/     classical mixes and paired references
  runs/
    passages/        one folder per capture or comparison
    duet/            controlled scores and preview WAVs
    guitarduets/     development and held-back mono duets
    multiguitar/     one folder per whole-song evaluation
  estimates/         optional external separator outputs by song ID
  cache/             reusable local computation caches
```

Existing recordings and reports can stay where they are. Pass the old manifest
path to `run` or `multiguitar`. Use `prepare real --output .benchmark/real`
or `prepare albumdb .benchmark/album` to reuse earlier data. Keep files
referenced by a replay page in place. An earlier fresh multi-guitar run
can supply the `--cached` directory for a new evaluation.

The original module commands still work. In particular,
`python -m fretline.benchmark.fixtures` and `python -m fretline.benchmark.real`
keep their original output defaults. The new `prepare` commands use
`.benchmark/datasets/`.

## Development

Under [fretline/benchmark](https://github.com/davidallyoung/fretline/tree/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark), `cli.py` defines the commands.
The [datasets](https://github.com/davidallyoung/fretline/tree/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/datasets) package prepares inputs and
keeps the AlbumDB checksums and note labels together. [Scoring](https://github.com/davidallyoung/fretline/tree/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/scoring)
contains note matching, mix measures and the click probe.
[Passages](https://github.com/davidallyoung/fretline/tree/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/passages) contains the passage runner, comparison
and report. [Multi-guitar](https://github.com/davidallyoung/fretline/tree/cd73a93703c3ea616c90f1bfcb5f73bdf545f4b4/fretline/benchmark/multiguitar) contains the duet
experiment, whole-song runner, identity metrics and report. Both workflows
use `environment.py` for fingerprints and `replay.py` for browser playback.

Run the [benchmark tests](../../tests/benchmark) with
`python -m unittest discover -s tests/benchmark`. The full repository test
suite also discovers them.
