"""Original command for python -m fretline.benchmark prepare real."""
import sys

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main(["prepare", "real", "--output", ".benchmark/real", *sys.argv[1:]]))
