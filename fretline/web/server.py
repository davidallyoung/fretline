"""One loopback listener and one writer per local studio."""
from contextlib import contextmanager
import os
import socket

from werkzeug.serving import ThreadedWSGIServer


def studio_port():
    try:
        port = int(os.environ.get("FRETLINE_PORT", "7861"))
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    raise SystemExit("FRETLINE_PORT must be an integer from 1 to 65535.")


class StudioServer(ThreadedWSGIServer):
    # Werkzeug's SO_REUSEADDR allows two listeners on the same port on Windows.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


@contextmanager
def own_session(directory):
    directory.mkdir(exist_ok=True)
    # The OS releases the lock even if Aspire terminates the process.
    with (directory / "studio.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit("This .session is in use. Stop the other Fretline server first.") from exc
        yield
