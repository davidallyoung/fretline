# Fretline benchmarks

Choose the question first. The three workflows measure different things and
produce different reports.

| Question | Guide | Inputs | Output |
|---|---|---|---|
| Did a change improve pitch, timing or fingering? | [Passages](passages.md) | Generated phrases or [annotated recordings](real.md) | `run.json` and a replay page. Compare two captures with `compare`. |
| Can a splitter recover both takes when their stereo positions change? | [Controlled duets](duet.md) | Pairs of EGSet12 takes with drums, four stereo layouts | `scores.json` and a console summary |
| Does one output follow the same guitar for an entire song? | [Multi-guitar songs](multiguitar.md) | AlbumDB or aligned local multitracks | `run.json`, per-song results and synchronized replay |

**Start with passages** for a quick check without recording downloads. The
[scoring guide](notes.md) explains note matching and incomplete labels.
[Other measures](auxiliary.md) cover rhythm, key, click timing and stem quality.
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
  runs/
    passages/        one folder per capture or comparison
    duet/            controlled scores and preview WAVs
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

Under [fretline/benchmark](../../fretline/benchmark), `cli.py` defines the commands.
The [datasets](../../fretline/benchmark/datasets) package prepares inputs and
keeps the AlbumDB checksums and note labels together. [Scoring](../../fretline/benchmark/scoring)
contains note matching, mix measures and the click probe.
[Passages](../../fretline/benchmark/passages) contains the passage runner, comparison
and report. [Multi-guitar](../../fretline/benchmark/multiguitar) contains the duet
experiment, whole-song runner, identity metrics and report. Both workflows
use `environment.py` for fingerprints and `replay.py` for browser playback.

Run the [benchmark tests](../../tests/benchmark) with
`python -m unittest discover -s tests/benchmark`. The full repository test
suite also discovers them.
