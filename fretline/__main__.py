"""Open the existing local studio, or start it in this console."""
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from fretline.web.server import studio_port

URL = f"http://127.0.0.1:{studio_port()}/"


def running():
    try:
        with urllib.request.urlopen(URL, timeout=1) as result:
            if b"<title>Fretline" not in result.read(1024):
                raise RuntimeError(f"{URL} is already in use by another app.")
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


if __name__ == "__main__":
    if running():
        webbrowser.open(URL)
    else:
        server = subprocess.Popen([sys.executable, "-m", "fretline.web.app"])
        try:
            for _ in range(90):
                if server.poll() is not None:
                    sys.exit(server.returncode)
                if running():
                    webbrowser.open(URL)
                    break
                time.sleep(.5)
            server.wait()
        except KeyboardInterrupt:
            if server.poll() is None:
                server.terminate()
