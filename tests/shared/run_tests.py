"""The whole suite, in small groups of which several run at the same time. Names as arguments run only those."""

import itertools
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# Some tests measure seconds, so this many at once leave half of a PC with 16 cores free.
AT_ONCE, IN_A_GROUP = 8, 4


def names(suite):
    for test in suite:
        yield from names(test) if isinstance(test, unittest.TestSuite) else [test.id()]


def run(group):
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", *group], cwd=TESTS, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    print(done.stdout if done.returncode else f"ok {len(group)} in {time.monotonic() - started:.0f} s: {group[0]}", flush=True)
    left_out = re.search(r"skipped=(\d+)", done.stdout)
    return done.returncode, int(left_out[1]) if left_out else 0


if __name__ == "__main__":
    started = time.monotonic()
    sys.path.insert(0, str(TESTS))
    loader = unittest.defaultTestLoader
    found = list(names(loader.loadTestsFromNames(sys.argv[1:]) if sys.argv[1:] else loader.discover(str(TESTS))))
    groups = []
    for _, tests in itertools.groupby(found, lambda name: name.rsplit(".", 1)[0]):
        tests = list(tests)
        groups += [tests[start:start + IN_A_GROUP] for start in range(0, len(tests), IN_A_GROUP)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        codes, left_out = zip(*pool.map(run, groups))
    print(f"{'FAILED' if any(codes) else 'OK'}: {len(found)} tests in {time.monotonic() - started:.0f} seconds, "
          f"{sum(left_out)} of them were left out")
    sys.exit(any(codes))
