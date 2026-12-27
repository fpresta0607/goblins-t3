"""Check the jobs' exit status through the same command as the suite."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from run_tests import run_group


class RunnerTest(unittest.TestCase):
    def test_the_launchctl_skip_is_allowed_only_outside_the_mac_trial(self):
        name = "test_shared_sign_in.RealLaunchctlTest.test_start"
        for is_enabled in (False, True):
            with self.subTest(enabled=is_enabled), mock.patch.dict(os.environ):
                if is_enabled:
                    os.environ["SHARED_REAL_LAUNCHD"] = "1"
                else:
                    os.environ.pop("SHARED_REAL_LAUNCHD", None)
                case = unittest.FunctionTestCase(lambda: self.skipTest("needs launchctl"))
                with mock.patch.object(case, "id", return_value=name), contextlib.redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(is_enabled, run_group(unittest.TestSuite([case]), strict=True))
                self.assertIn(f"SKIP {name}: needs launchctl", log.getvalue())

    def test_the_real_launchctl_is_tried_only_with_a_one(self):
        runner = Path(__file__).with_name("run_tests.py")
        test = "test_shared_sign_in.RealLaunchctlTest.test_it_starts_comes_back_and_leaves_nothing"
        result = subprocess.run([sys.executable, "-B", runner, test], env={**os.environ, "SHARED_REAL_LAUNCHD": "0"},
                                check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertIn(f"SKIP {test}: SHARED_REAL_LAUNCHD=1", result.stdout)

    def test_the_model_skip_is_named_and_allowed_outside_its_own_job(self):
        runner = Path(__file__).with_name("run_tests.py")
        test = "test_shared_meaning.RealModelTest.test_other_words_are_found_with_the_real_model"
        without_model = {name: value for name, value in os.environ.items() if name != "SHARED_REAL_MODEL"}
        result = subprocess.run([sys.executable, "-B", runner, "--strict", test], env=without_model, check=False,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn(f"SKIP {test}: loads 1.2 GB", result.stdout)
        self.assertIn("1 of them were left out", result.stdout)

    def test_a_skip_for_a_missing_program_fails_only_in_strict_mode(self):
        runner = Path(__file__).with_name("run_tests.py")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "sample.py").write_text(
            "import unittest\nclass Sample(unittest.TestCase):\n"
            "    def test_one(self): self.skipTest('missing program')\n", encoding="utf-8")
        test = "sample.Sample.test_one"
        for options, expected in (([], 0), (["--strict"], 1)):
            with self.subTest(options=options):
                result = subprocess.run([sys.executable, "-B", runner, *options, test],
                                        env={**os.environ, "PYTHONPATH": folder.name}, check=False,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
                self.assertEqual(expected, result.returncode, result.stdout)
                self.assertIn(f"SKIP {test}: missing program", result.stdout)
