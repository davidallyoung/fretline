import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fretline.web.server import StudioServer, own_session, studio_port


class ServerTests(unittest.TestCase):
    def test_port(self):
        with patch.dict(os.environ):
            os.environ.pop("FRETLINE_PORT", None)
            self.assertEqual(studio_port(), 7861)
            os.environ["FRETLINE_PORT"] = "17861"
            self.assertEqual(studio_port(), 17861)
            for value in ("", "http", "0", "-1", "65536"):
                os.environ["FRETLINE_PORT"] = value
                with self.assertRaisesRegex(SystemExit, "FRETLINE_PORT"):
                    studio_port()

    def test_same_session_cannot_be_opened_twice_even_on_different_ports(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with own_session(path):
                with self.assertRaisesRegex(SystemExit, "in use"), own_session(path):
                    self.fail("second session opened")
            with own_session(path):
                pass

    def test_listener_is_exclusive_and_released_on_close(self):
        with StudioServer("127.0.0.1", 0, None) as server:
            port = server.server_port
            with self.assertRaises(SystemExit):
                StudioServer("127.0.0.1", port, None)
        with StudioServer("127.0.0.1", port, None):
            pass
