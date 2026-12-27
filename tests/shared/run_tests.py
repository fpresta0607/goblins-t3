"""The whole suite, in small groups of which several run at the same time. Names as arguments run only those."""

import argparse
import io
import itertools
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# Leave room for the programs that each test starts.
AT_ONCE, IN_A_GROUP = min(8, max(2, (os.cpu_count() or 1) - 1)), 4
WINDOWS_ONLY = {
    "only Windows has these lists", "only Windows counts the whole path", "only Windows holds a file back",
    "only Windows keeps a file that somebody reads", "only Windows does that", "elsewhere an open file can be removed",
    "this needs a network path of Windows", "this is about Windows and a Python without a space in its path",
}
UNIX_ONLY = {
    "Windows has no modes", "Windows moves no folder in which a file is open", "Windows has other rights",
    "the other machine runs Linux or macOS", "there is no SSH server here",
}


def names(suite):
    for test in suite:
        yield from names(test) if isinstance(test, unittest.TestSuite) else [test.id()]


def run_group(suite, strict):
    output = io.StringIO()
    result = unittest.TextTestRunner(stream=output).run(suite)
    if not result.wasSuccessful():
        print(output.getvalue())
    has_failed = not result.wasSuccessful() or not result.testsRun
    for test, reason in result.skipped:
        print(f"SKIP {test.id()}: {reason}")
        if sys.version_info < (3, 11) and reason == "the step needs Python 3.11 or newer, with pip":
            continue
        if sys.platform != "darwin" and reason == "only a Mac has rights beside the mode":
            continue
        if test.id().startswith("test_shared_meaning.RealModelTest.") and "SHARED_REAL_MODEL" not in os.environ:
            continue
        if test.id().startswith("test_shared_sign_in.RealLaunchctlTest.") and os.getenv("SHARED_REAL_LAUNCHD") != "1":
            continue
        if strict and reason not in (UNIX_ONLY if os.name == "nt" else WINDOWS_ONLY):
            print(f"Unexpected skip on {sys.platform}: {test.id()}")
            has_failed = True
    return has_failed


def run(group, strict):
    started = time.monotonic()
    arguments = ["--strict"] if strict else []
    done = subprocess.run([sys.executable, "-B", __file__, "--group", *arguments, *group], cwd=TESTS, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", check=False)
    skipped = [line for line in done.stdout.splitlines() if line.startswith("SKIP ")]
    if done.returncode:
        print(done.stdout, flush=True)
    else:
        if len(skipped) < len(group):
            print(f"ok {len(group) - len(skipped)} in {time.monotonic() - started:.0f} s: {group[0]}", flush=True)
        if skipped:
            print(*skipped, sep="\n", flush=True)
    return done.returncode, len(skipped)


if __name__ == "__main__":
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="fail on unexpected skips")
    parser.add_argument("--group", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("tests", nargs="*")
    options = parser.parse_args()
    loader = unittest.defaultTestLoader
    suite = loader.loadTestsFromNames(options.tests) if options.tests else loader.discover(str(TESTS))
    if options.group:
        sys.exit(run_group(suite, options.strict))
    found = list(names(suite))
    if not found:
        sys.exit("No tests found")
    groups = []
    for _, tests in itertools.groupby(found, lambda name: name.rsplit(".", 1)[0]):
        tests = list(tests)
        groups += [tests[start:start + IN_A_GROUP] for start in range(0, len(tests), IN_A_GROUP)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        codes, left_out = zip(*pool.map(run, groups, itertools.repeat(options.strict)))
    print(f"{'FAILED' if any(codes) else 'OK'}: {len(found)} tests in {time.monotonic() - started:.0f} seconds, "
          f"{sum(left_out)} of them were left out")
    sys.exit(any(codes))
