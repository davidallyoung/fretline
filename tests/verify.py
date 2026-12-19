"""Run the real browser workflow on the staged commit or current working tree."""
import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread


def verify(models, output):
    # A shared project environment can be read-only in a separate worktree.
    os.environ.setdefault("NUMBA_CACHE_DIR", str(output / "numba"))
    from fretline import paths

    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    output /= datetime.now().strftime("verify-%Y%m%d-%H%M%S-%f")
    output.mkdir()
    print("Evidence:", output, flush=True)
    with TemporaryDirectory(dir=output) as session:
        # Set the paths before the app imports them. Only model weights are shared.
        paths.MODELS_DIR = models
        paths.SESSION_DIR = Path(session)
        run_browser(output)


def run_browser(output):
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server
    from fretline.web import app
    from tests import smoke

    with make_server("127.0.0.1", 0, app.app, threaded=True) as server:
        app.tracks.update(app.prepare_tracks(app.SESSION_DIR, app.worker))
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with sync_playwright() as pw:
                smoke.exercise(pw, f"http://127.0.0.1:{server.server_port}",
                               app.SESSION_DIR / "demo/mix.wav", output)
        finally:
            server.shutdown()
            thread.join()
            app.worker.shutdown()
            for track in app.tracks.values():
                if track.folder:
                    track.folder.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--working-tree", action="store_true", help="include unstaged changes")
    parser.add_argument("--models", type=Path, default=Path(".models"), help="model cache directory")
    parser.add_argument("--output", type=Path, default=Path(".session"), help="local evidence directory")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without Python optimization so assertions are enabled.")
    output = args.output.resolve()
    output.mkdir(exist_ok=True)
    if args.working_tree:
        verify(args.models.resolve(), output)
        print("Browser test passed")
        return

    # Import the app and test from the index. Keep artifacts in the caller's .session.
    index = ["git", "ls-files", "--stage", "-z"]
    before = subprocess.check_output(index)
    with TemporaryDirectory(dir=output) as checkout:
        subprocess.run(["git", "checkout-index", "--all", f"--prefix={Path(checkout).as_posix()}/"], check=True)
        result = subprocess.run(
            [sys.executable, "-m", "tests.verify", "--working-tree",
             "--models", str(args.models.resolve()), "--output", str(output)],
            cwd=checkout,
        )
        if result.returncode:
            sys.exit(result.returncode)
    if subprocess.check_output(index) != before:
        sys.exit("Staged files changed during verification. Run again.")
    print("Staged browser test passed")


if __name__ == "__main__":
    main()
