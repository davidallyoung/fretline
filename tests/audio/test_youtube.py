"""Offline coverage for the YouTube import boundary."""
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fretline.audio.youtube import fetch_audio, video_url


class YouTubeTests(unittest.TestCase):
    def test_only_one_video_is_sent(self):
        for link in [
            "https://www.youtube.com/watch?v=abc_123-XYZ&list=PLexample&t=32",
            "youtu.be/abc_123-XYZ?si=example",
            "https://music.youtube.com/watch?v=abc_123-XYZ",
            "http://m.youtube.com/shorts/abc_123-XYZ",
            "https://www.youtube.com/embed/abc_123-XYZ",
        ]:
            with self.subTest(link=link):
                self.assertEqual(video_url(link), "https://www.youtube.com/watch?v=abc_123-XYZ")

    def test_reject_unrelated_or_incomplete_links_before_download(self):
        for link in [None, [], "", "https://www.youtube.com/playlist?list=PLexample",
                     "https://example.org/watch?v=abc_123-XYZ",
                     "https://youtube.com.example.org/watch?v=abc_123-XYZ",
                     "https://youtu.be/wrong-length", "ftp://youtu.be/abc_123-XYZ"]:
            with self.subTest(link=link), patch("fretline.audio.youtube.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    fetch_audio(link, Path("source"), 600)
                run.assert_not_called()

    def test_unavailable_or_filtered_track(self):
        with TemporaryDirectory() as folder, patch("fretline.audio.youtube.subprocess.run") as run:
            source = Path(folder) / "audio"
            for code, stderr, message in [(0, "", "10 minutes"), (1, "Private video", "sign-in"),
                                          (1, "video unavailable", "another public video")]:
                with self.subTest(message=message):
                    run.return_value = subprocess.CompletedProcess([], code, "", stderr)
                    with self.assertRaisesRegex(ValueError, message):
                        fetch_audio("youtu.be/abc_123-XYZ", source, 600)
            run.side_effect = subprocess.TimeoutExpired([], 180)
            with self.assertRaisesRegex(ValueError, "timed out"):
                fetch_audio("youtu.be/abc_123-XYZ", source, 600)
