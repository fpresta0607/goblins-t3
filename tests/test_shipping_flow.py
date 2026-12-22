"""Play the shared shipping flow against scripted agents. Nothing real starts."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
OLDEST_NODE = (22, 13)


def find_problem():
    if NODE is None:
        return "Node is not installed, so the shipping flow was not tested"
    version = subprocess.run(
        [NODE, "--version"], capture_output=True, text=True, timeout=30, check=True
    ).stdout.strip()
    if tuple(map(int, re.findall(r"\d+", version)[:2])) < OLDEST_NODE:
        return f"Node {version} is older than 22.13, so the shipping flow was not tested"
    return None


PROBLEM = find_problem()


class ShippingFlowTests(unittest.TestCase):
    @unittest.skipIf(PROBLEM, PROBLEM)
    def test_flow_passes_its_scripted_runs(self):
        result = subprocess.run(
            [NODE, "--test", "--test-reporter=tap", "tests/shipping_flow.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-8000:] + result.stderr)
        self.assertRegex(result.stdout, r"(?m)^# pass [1-9]\d*$")
        self.assertRegex(result.stdout, r"(?m)^# skipped 0$")


if __name__ == "__main__":
    unittest.main()
