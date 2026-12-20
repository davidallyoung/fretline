"""Original command for python -m fretline.benchmark prepare albumdb."""
import sys

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main(["prepare", "albumdb", *sys.argv[1:]]))
