"""Capture or compare local Fretline quality runs."""
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Capture fresh production results")
    run.add_argument("manifest", type=Path)
    run.add_argument("out", type=Path, help="New local run directory")
    run.add_argument("--subset", choices=("quick", "dev", "holdout", "all"), default="quick")
    run.add_argument("--filter", type=float, choices=(0, .5, .6), help="Override note filter")
    run.add_argument("--mega", action="store_true", help="Separate paired mixes with MVSep Mega")
    run.add_argument("--weights", type=Path, help="Existing mega.ckpt in another checkout")
    run.add_argument("--clicks", action="store_true", help="Measure rendered clicks in Chrome")
    diff = commands.add_parser("compare", help="Compare captures on the common cases")
    diff.add_argument("baseline", type=Path)
    diff.add_argument("candidate", type=Path)
    diff.add_argument("out", type=Path, help="New local report directory")
    diff.add_argument("--repeat", type=Path, action="append", default=[], help="Unchanged baseline rerun")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output directory. Existing runs are preserved.")
    if args.command == "compare":
        from .report import write

        report = write([args.baseline, args.candidate, *args.repeat], args.out)
        print(f'{len(report["passages"])} comparisons, {len(report["coverage"])} excluded')
        print(args.out / "index.html")
        return 0

    from . import report as reports, runner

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


if __name__ == "__main__":
    raise SystemExit(main())
