"""Prepare Fretline recordings and benchmark tab quality or guitar separation."""
import argparse
import json
import os
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m fretline.benchmark", description=__doc__,
                                     epilog="See docs/benchmarks/README.md for examples and scoring rules.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Measure tab quality on passages")
    run.add_argument("manifest", type=Path)
    run.add_argument("out", type=Path, help="New local run directory")
    run.add_argument("--subset", choices=("quick", "dev", "holdout", "all"), default="quick")
    run.add_argument("--filter", type=float, choices=(0, .5, .6), help="Override note filter")
    run.add_argument("--mega", action="store_true", help="Separate paired mixes with MVSep Mega")
    run.add_argument("--weights", type=Path, help="Existing mega.ckpt in another checkout")
    run.add_argument("--clicks", action="store_true", help="Measure rendered clicks in Chrome")
    diff = commands.add_parser("compare", help="Compare paired passage runs")
    diff.add_argument("baseline", type=Path)
    diff.add_argument("candidate", type=Path)
    diff.add_argument("out", type=Path, help="New local report directory")
    diff.add_argument("--repeat", type=Path, action="append", default=[], help="Unchanged baseline rerun")
    prepare = commands.add_parser("prepare", help="Build or import a dataset")
    datasets = prepare.add_subparsers(dest="dataset", required=True)
    generated = datasets.add_parser("generated", help="Synthetic passages with known notes")
    generated.add_argument("--output", type=Path, default=Path(".benchmark/datasets/generated"))
    real = datasets.add_parser("real", help="Annotated guitar recordings")
    real.add_argument("--output", type=Path, default=Path(".benchmark/datasets/real"))
    real.add_argument("--download", action="store_true", help="Fetch missing public inputs")
    real.add_argument("--extended", action="store_true", help="All 46 passages (~820 MB)")
    real.add_argument("--variants", action="store_true", help="Vary the paired EGSet12 mix")
    moises = datasets.add_parser("moises", help="Combined guitar from a local MoisesDB song")
    moises.add_argument("song", type=Path, help="Folder containing data.json")
    moises.add_argument("output", type=Path)
    moises.add_argument("--start", type=float, default=0)
    moises.add_argument("--end", type=float, required=True)
    moises.add_argument("--labels", type=Path)
    album = datasets.add_parser("albumdb", help="Individual guitars from full rock songs")
    album.add_argument("root", nargs="?", type=Path)
    album.add_argument("--holdout", action="store_true", help="Prepare two separate validation songs")
    album.add_argument("--download", action="store_true", help="Fetch dev (~890 MB) or holdout (~835 MB)")
    classical = datasets.add_parser("guitarduets", help="Classical duets without stereo cues")
    classical.add_argument("root", nargs="?", type=Path, default=Path(".benchmark/datasets/guitarduets"))
    classical.add_argument("--download", action="store_true", help="Fetch only Real/test (~95 MB)")
    duet = commands.add_parser("duet", help="Preview a two-way split or score controlled duets")
    modes = duet.add_subparsers(dest="mode", required=True)
    preview = modes.add_parser("preview", help="Split a section of a stereo electric guitar stem")
    preview.add_argument("stem", type=Path)
    preview.add_argument("output", type=Path)
    preview.add_argument("--start", type=float, required=True)
    preview.add_argument("--end", type=float, required=True)
    bench = modes.add_parser("benchmark", help="Measure separation on paired electric guitar takes")
    bench.add_argument("real", type=Path)
    bench.add_argument("output", type=Path)
    bench.add_argument("--weights", type=Path)
    sections = commands.add_parser("sections", help="Experimentally split cached electric stems by tone and position")
    sections.add_argument("cached", type=Path, help="Fresh multi-guitar run with song/mega folders")
    sections.add_argument("out", type=Path, help="New folder for external estimates")
    sections.add_argument("--follow", action="store_true", help="Follow a sustained center part across a tone change")
    songs = commands.add_parser("multiguitar", help="Follow individual guitar parts through whole songs")
    songs.add_argument("manifest", type=Path)
    songs.add_argument("out", type=Path)
    source = songs.add_mutually_exclusive_group()
    source.add_argument("--weights", type=Path)
    source.add_argument("--cached", type=Path, help="Earlier run containing song/mega WAVs")
    source.add_argument("--external", type=Path, help="One folder per song with estimated guitar WAVs")
    source.add_argument("--mono-duet", action="store_true", help="Score a two-guitar mono mix without Mega")
    songs.add_argument("--filter", type=float, choices=[0, .5, .6], default=.5)
    songs.add_argument("--subset", choices=["dev", "holdout"], default="dev")
    songs.add_argument("--guided", action="store_true", help="Test automatically selected audio examples")
    args = parser.parse_args(argv)
    os.environ.setdefault("NUMBA_CACHE_DIR", str(Path(".benchmark/cache/numba").resolve()))
    if args.command == "prepare":
        print(prepare_dataset(args))
        return 0
    if args.command == "duet":
        run_duet(args, parser)
        return 0
    if args.out.exists():
        parser.error("Choose a new output directory. Existing runs are preserved.")
    if args.command == "sections":
        from fretline.separation.parts.sections import render

        render(args.cached, args.out, follow=args.follow)
        print(args.out)
        return 0
    if args.command == "multiguitar":
        run_songs(args, parser)
        return 0
    return run_passages(args, parser)


def prepare_dataset(args):
    if args.dataset == "generated":
        from .datasets import fixtures

        return fixtures.generate(args.output)
    if args.dataset == "real":
        from .datasets import real

        args.output.mkdir(parents=True, exist_ok=True)
        real.acquire(args.output, args.download, args.extended)
        return real.prepare(args.output, args.extended, args.variants)
    if args.dataset == "moises":
        from .datasets import moises

        labels = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else None
        return moises.prepare(args.song, args.output, args.start, args.end, labels)
    if args.dataset == "guitarduets":
        from .datasets import guitarduets

        return guitarduets.prepare(args.root, args.download)
    from .datasets import albumdb

    directory = "albumdb-holdout" if args.holdout else "albumdb"
    root = args.root or Path(".benchmark/datasets") / directory
    return albumdb.prepare_album(root, args.download, holdout=args.holdout)


def run_duet(args, parser):
    import soundfile as sf
    from fretline.audio import SR
    from .multiguitar.duet import benchmark, render, report

    if args.output.exists():
        parser.error("Choose a new output directory")
    if args.mode == "preview":
        info = sf.info(args.stem)
        if info.samplerate != SR or info.channels != 2 or not 0 <= args.start < args.end <= info.duration:
            parser.error("Choose a valid interval in a stereo 44.1 kHz guitar stem")
        samples, _ = sf.read(args.stem, start=round(args.start * SR), stop=round(args.end * SR))
        print(render(samples, args.output) or "Insufficient stereo contrast")
    else:
        args.output.mkdir(parents=True)
        rows = list(benchmark(args.real, args.output, args.weights))
        (args.output / "scores.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
        report(rows)


def run_songs(args, parser):
    from fretline.separation import mega
    from .multiguitar.report import write
    from .multiguitar.runner import run

    if args.guided and not (args.mono_duet or args.cached):
        parser.error("Use --guided with --mono-duet or --cached")
    if args.weights:
        if not args.weights.is_file():
            parser.error("Specify an existing Mega checkpoint")
        mega.WEIGHTS = args.weights
    result = run(args.manifest, args.out, cached=args.cached, external=args.external,
                 threshold=args.filter, subset=args.subset, mono_duet=args.mono_duet, guided=args.guided)
    write(result, args.out)
    print(args.out / "index.html")


def run_passages(args, parser):
    if args.command == "compare":
        from .passages.report import write

        report = write([args.baseline, args.candidate, *args.repeat], args.out)
        print(f'{len(report["passages"])} comparisons, {len(report["coverage"])} excluded')
        print(args.out / "index.html")
        return 0

    from .passages import report as reports, runner

    if args.weights:
        if not args.mega or not args.weights.is_file():
            parser.error("Use --weights with --mega and an existing checkpoint")
        runner.mega.WEIGHTS = args.weights
    result = runner.run(args.manifest, args.out, args.subset, args.mega, args.filter, args.clicks)
    (args.out / "index.html").write_text(reports.single(result, args.out, args.out), encoding="utf-8")
    rows = [r for case in result["cases"] for r in case["rows"].values()]
    if args.clicks:
        rows.append(result["clicks"])
    failed = sum(r["status"] == "failed" for r in rows)
    skipped = sum(r["status"] == "skipped" for r in rows)
    print(f"{len(rows) - failed - skipped} successful, {failed} failed, {skipped} skipped")
    print(args.out / "index.html")
    print(args.out / "run.json")
    return int(bool(failed or any(r.get("reason") == "missing_dataset" for r in rows)))
