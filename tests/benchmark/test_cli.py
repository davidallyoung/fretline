"""Check dataset locations and preserve completed runs across entry points."""
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fretline.benchmark import cli


class BenchmarkCommands(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ))

    def test_generated_dataset_and_original_command_use_separate_defaults(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(["prepare", "generated"]), 0)
            with patch.object(sys, "argv", ["fixtures"]), self.assertRaises(SystemExit) as exit:
                runpy.run_module("fretline.benchmark.fixtures", run_name="__main__")
            self.assertEqual(exit.exception.code, 0)
        root = Path(".benchmark/datasets/generated")
        manifest = (root / "manifest.json").read_bytes()
        self.assertEqual(manifest, Path(".benchmark/generated/manifest.json").read_bytes())
        for case in json.loads(manifest)["cases"]:
            self.assertTrue((root / case["audio"]).is_file())
            self.assertTrue((root / case["mix"]).is_file())
        self.assertFalse(Path(".benchmark/runs").exists())

    def test_cannot_overwrite_a_run(self):
        run = Path(".benchmark/runs/existing")
        run.mkdir(parents=True)
        report = run / "run.json"
        report.write_text("completed")
        for command in (["run", "manifest.json"], ["compare", "a", "b"], ["sections", "cached"],
                        ["multiguitar", "multiguitar.json"], ["duet", "benchmark", "real"]):
            with self.subTest(command=command), redirect_stderr(StringIO()) as error:
                with self.assertRaises(SystemExit) as exit:
                    cli.main([*command, str(run)])
                self.assertEqual(exit.exception.code, 2)
                self.assertIn("new output directory", error.getvalue())
                self.assertEqual(report.read_text(), "completed")

    def test_rock_validation_download_has_its_own_destination(self):
        with patch("fretline.benchmark.datasets.albumdb.prepare_album") as prepare, redirect_stdout(StringIO()):
            cli.main(["prepare", "albumdb"])
            prepare.assert_called_once_with(Path(".benchmark/datasets/albumdb"), False, holdout=False)
            prepare.reset_mock()
            cli.main(["prepare", "albumdb", "--holdout", "--download"])
            prepare.assert_called_once_with(Path(".benchmark/datasets/albumdb-holdout"), True, holdout=True)

    def test_guided_requires_a_mono_mix_or_cached_stems(self):
        with redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit):
            cli.main(["multiguitar", "manifest.json", "run", "--guided"])
        self.assertIn("--mono-duet or --cached", error.getvalue())
        self.assertFalse(Path("run").exists())
