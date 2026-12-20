"""Original command for python -m fretline.benchmark prepare moises."""
import sys

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main(["prepare", "moises", *sys.argv[1:]]))
