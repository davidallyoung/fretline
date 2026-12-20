"""Original command for python -m fretline.benchmark duet."""
import sys

from fretline.benchmark.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["duet", *sys.argv[1:]]))
