"""Original whole-song benchmark command."""
import sys

from ..cli import main


if __name__ == "__main__":
    raise SystemExit(main(["multiguitar", *sys.argv[1:]]))
