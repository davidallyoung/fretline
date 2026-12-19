"""Open the existing local studio, or start it in this console."""
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

URL = "http://127.0.0.1:7861/"


def running():
    try:
        with urllib.request.urlopen(URL, timeout=1) as result:
            if b"<title>Fretline" not in result.read(1024):
                raise RuntimeError("Port 7861 is already in use by another app.")
            return True
    except urllib.error.URLError:
        return False


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    if running():
        webbrowser.open(URL)
    else:
        server = subprocess.Popen([sys.executable, "app.py"])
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
