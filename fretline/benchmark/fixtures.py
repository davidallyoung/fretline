"""Original command for python -m fretline.benchmark prepare generated."""
import sys

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main(["prepare", "generated", "--output", ".benchmark/generated", *sys.argv[1:]]))
