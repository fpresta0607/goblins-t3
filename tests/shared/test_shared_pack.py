"""One file is the whole program, on both machines."""

import ast
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from shared_world import SHARED, World
from test_shared_chat import ProgramCase

import pack


class PackTest(ProgramCase):
    options = {"is_linked": True}

    def setUp(self):
        super().setUp()
        self.file = self.world.root / "shared.pyz"

    def test_the_file_holds_every_part_of_the_program(self):
        self.assertEqual({file.name for file in SHARED.iterdir() if file.is_file()}, set(pack.FOR_HOME))
        self.assertEqual(pack.HOME_PROGRAM, self.file.read_bytes())

    def test_another_python_makes_the_same_file_of_the_same_sources(self):
        """Each has its own zlib, and one that packs in another way must not make another version of it."""
        with mock.patch("zlib.compressobj", side_effect=AssertionError("not the same everywhere")):
            self.assertEqual(self.file.read_bytes(), pack.pack(pack.SOURCES))

    def test_a_program_whose_files_are_replaced_while_it_runs_goes_on_with_its_own(self):
        """Also the file and the helper that it sends to the other machine."""
        self.world.program = self.file
        self.world.start()
        far = self.world.chat(self.world.add_key(self.owner), "far")
        self.file.write_bytes(b"another version")
        with self.world.link_away():
            self.world.far_file("shared.pyz").unlink()
        self.world.wait_for(lambda: self.world.far_file("shared.pyz"))
        self.assertEqual("read", far.read()["state"])
        self.assertEqual("saved", far.ask("add_fact", text="The pier is red")["state"])
        self.world.program = SHARED
        self.assertTrue(self.world.backup().is_file())
        self.assertEqual(pack.FAR_PROGRAM, self.world.far_file("shared.pyz").read_bytes())

    def run_file(self, file, *arguments):
        there = str(self.world.far_user)
        return subprocess.run([sys.executable, str(file), *arguments], capture_output=True, encoding="utf-8",
                              env={**self.world.variables(), "HOME": there, "USERPROFILE": there})

    def test_a_chat_on_the_other_machine_needs_only_the_one_file_there(self):
        self.world.start()
        self.world.add_key(self.owner)
        there = self.world.far_file("shared.pyz")
        read = self.run_file(there, "read", "--project", "harbor")
        self.assertEqual((0, ""), (read.returncode, read.stderr))
        self.assertIn('"state": "read"', read.stdout)
        for step in ("on", "run", "backup", "restore", "link", "meaning", "off", "rule", "end-claim"):
            self.assertIn("invalid choice", self.run_file(there, step).stderr)

    def test_steps_from_the_folder_of_goblins_leave_nothing_behind_there(self):
        copy = self.world.folder / "goblins"
        shutil.copytree(SHARED, copy, ignore=shutil.ignore_patterns("__pycache__"))
        before = sorted(copy.rglob("*"))
        other = World(program=copy)
        self.addCleanup(other.close)
        variables = {name: value for name, value in other.variables().items() if name != "PYTHONDONTWRITEBYTECODE"}
        for arguments in (["on", "--project", "p", "--person", "Ada", "--machine", "desk"], ["backup"], ["read"]):
            subprocess.run([sys.executable, str(copy), *arguments], capture_output=True, env=variables)
        self.assertTrue((other.root / "shared.pyz").exists())
        self.assertEqual(1, len(list((other.data / "backups").iterdir())))
        self.assertEqual(before, sorted(copy.rglob("*")))


class OldPythonTest(unittest.TestCase):
    def test_an_old_python_is_named_before_anything_else_happens(self):
        script = f"import runpy, sys; sys.version_info = (3, 9, 1); runpy.run_path({str(SHARED)!r}, run_name='__main__')"
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=os.environ)
        self.assertEqual("shared work needs Python 3.10 or newer, and this is Python 3.9", done.stderr.strip())
        ast.parse((SHARED / "__main__.py").read_text(encoding="utf-8"), feature_version=(3, 5))


if __name__ == "__main__":
    unittest.main()
