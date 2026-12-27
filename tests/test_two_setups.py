"""Two setups at the same moment, as processes of their own in invented homes."""

import errno
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
from test_cut_off import CORE, TOOK_BACK, read_home, write_home

WAITING = "Another setup is running in this home. Waiting for it.\n"
STOPPED = (
    "Setup stopped: Another setup is still running in this home, and nothing was changed now. "
    "It may be waiting for an answer. End it and run the same command again.\n"
)
# Take a small package from the first word. The second is the longest wait, the third a step to stand still at.
RUN = """
import os, sys, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
import install

def read_package(root, **options):
    files = (path for path in Path(root).rglob("*") if path.is_file())
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in files}

install.read_package = read_package
install.ROOT = Path(sys.argv[1])
install.LONGEST_WAIT = float(sys.argv[2])
still, step = int(sys.argv[3]), 0
own = os.fsync

def fsync(descriptor):
    global step
    step += 1
    if step == still:
        print("STANDS STILL", flush=True)
        sys.stdin.readline()
    time.sleep(0.01)
    return own(descriptor)

os.fsync = fsync
sys.argv = ["install.py", *sys.argv[4:]]
install.main()
"""


class TwoSetupsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        cls.new, cls.old = cls.base / "new", cls.base / "old"
        skill = (ROOT / "goblins/SKILL.md").read_bytes()
        for folder, files in (
            (cls.old, {"SKILL.md": b"Release `0.7.0`.\n", "cleanup.md": b"Same\n"}),
            (
                cls.new,
                {"SKILL.md": skill, "cleanup.md": b"Same\n", "review.md": b"N\n"},
            ),
        ):
            folder.mkdir()
            for name, content in files.items():
                (folder / name).write_bytes(content)
        home = cls.base / "first home"
        home.mkdir()
        cls.finish(cls.start(home, *CORE, "--apply", root=cls.old))
        cls.before = read_home(home)
        cls.finish(cls.start(home, "update"))
        cls.after = read_home(home)

    @classmethod
    def start(cls, home, *arguments, root=None, wait=60, still=0):
        environment = {
            key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ
        }
        environment.update(HOME=str(home), USERPROFILE=str(home), PATH="")
        return subprocess.Popen(
            [sys.executable, "-B", "-c", RUN, str(root or cls.new)]
            + [str(wait), str(still), *arguments],
            cwd=ROOT,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    @staticmethod
    def finish(process):
        output, error = process.communicate("\n", timeout=60)
        if process.returncode:
            raise AssertionError(output + error)
        return output

    def stand_still(self):
        """An update that has written its note and some files and goes no further."""
        home = Path(tempfile.mkdtemp(dir=self.base))
        write_home(home, self.before)
        holder = self.start(home, "update", still=4)
        self.addCleanup(holder.communicate)
        self.addCleanup(holder.kill)
        for line in holder.stdout:
            if line == "STANDS STILL\n":
                break
        self.assertIn(install.NOTE, read_home(home))
        return home, holder

    def test_the_second_one_waits_and_finds_everything_up_to_date(self):
        home, holder = self.stand_still()
        second = self.start(home, "update")
        self.assertEqual(second.stdout.readline(), WAITING)
        self.finish(holder)
        self.assertRegex(self.finish(second), r"^Goblins .* is already up to date\.\n$")
        self.assertEqual(read_home(home), self.after)

    def test_a_setup_that_stands_still_is_named_and_nothing_changes(self):
        home, _ = self.stand_still()
        there = read_home(home)
        others = [
            self.start(home, *arguments, wait=0.3)
            for arguments in (
                ("update",),
                ("install", "--preview"),
                (*CORE, "--verify"),
                ("--uninstall", "--apply"),
            )
        ]
        for other in others:
            with self.subTest(arguments=other.args[7:]):
                self.assertEqual(other.communicate(timeout=60), (WAITING, STOPPED))
                self.assertEqual(other.returncode, 1)
        self.assertEqual(read_home(home), there)

    def test_a_kill_frees_the_home_at_once(self):
        home, holder = self.stand_still()
        second = self.start(home, "update")
        self.assertEqual(second.stdout.readline(), WAITING)
        holder.kill()
        self.assertTrue(self.finish(second).startswith(TOOK_BACK))
        self.assertEqual(read_home(home), self.after)
        home, holder = self.stand_still()
        holder.kill()
        holder.wait()
        self.assertTrue(self.finish(self.start(home, "update")).startswith(TOOK_BACK))
        self.assertEqual(read_home(home), self.after)

    def test_two_updates_at_any_distance_never_mix(self):
        def pair(gap):
            home = Path(tempfile.mkdtemp(dir=self.base))
            write_home(home, self.before)
            first = self.start(home, "update")
            time.sleep(gap)
            second = self.start(home, "update")
            self.finish(first)
            self.finish(second)
            return read_home(home)

        gaps = (0, 0, 0.02, 0.05, 0.1, 0.2, 0.4, 0.6)
        with ThreadPoolExecutor(4) as pool:
            for gap, state in zip(gaps, pool.map(pair, gaps), strict=True):
                with self.subTest(gap=gap):
                    self.assertEqual(state, self.after)

    @unittest.skipUnless(os.name == "posix", "Windows locks no folder")
    def test_a_home_that_knows_no_lock_works_as_before(self):
        import fcntl

        for number in (errno.EBADF, errno.ENOLCK, errno.EOPNOTSUPP):
            with (
                self.subTest(number=number),
                patch.object(fcntl, "flock", side_effect=OSError(number, "Played")),
                redirect_stdout(StringIO()) as output,
                install.only_setup(self.base),
            ):
                self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
