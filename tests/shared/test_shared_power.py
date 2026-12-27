"""What is called saved lies on the drive itself, so a power loss takes nothing of it away."""

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from shared_world import World

import files
import steps
from home import Home

FULL = 51


class FileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "settings.json"
        self.done = []

    @contextlib.contextmanager
    def watched(self, platform, full=None):
        """Writes down what is asked of the drive, and when the file gets its name."""
        def ask(name, work):
            def asked(*arguments):
                self.done.append(name)
                return work(*arguments)
            return asked

        control = mock.Mock(F_FULLFSYNC=FULL, fcntl=ask("full", full or (lambda file, wish: self.assertEqual(FULL, wish))))
        with mock.patch.object(files.sys, "platform", platform), mock.patch.object(files, "fcntl", control, create=True), \
                mock.patch.object(files.os, "fsync", ask("sync", lambda file: None)), \
                mock.patch.object(files.os, "replace", ask("replace", os.replace)):
            yield

    def expected(self, way):
        """Where the name of a file belongs to its folder, the folder is asked too."""
        return [*way, "replace", *([] if os.name == "nt" else way)]

    def test_on_a_mac_the_drive_is_asked_and_not_only_its_memory(self):
        with self.watched("darwin"):
            files.write_file(self.file, b"{}")
        self.assertEqual(self.expected(["full"]), self.done)
        self.assertEqual(b"{}", self.file.read_bytes())

    def test_a_drive_on_a_mac_that_does_not_know_this_gets_the_usual_question(self):
        def unknown(*_):
            raise OSError(45, "Operation not supported")

        with self.watched("darwin", unknown):
            files.write_file(self.file, b"{}")
        self.assertEqual(self.expected(["full", "sync"]), self.done)

    def test_everywhere_else_the_usual_question_is_enough(self):
        with self.watched("linux"):
            files.write_file(self.file, b"{}")
        self.assertEqual(self.expected(["sync"]), self.done)


class Watched(sqlite3.Connection):
    """Says at its end with which settings it wrote."""

    ended = []

    def __init__(self, path, *arguments, **options):
        super().__init__(path, *arguments, **options)
        self.name = str(path)

    def close(self):
        try:
            if "mode=ro" not in self.name and self.name != ":memory:":
                row = [self.execute(f"PRAGMA {setting}").fetchone()[0] for setting in ("synchronous", "fullfsync")]
                self.ended.append((Path(self.name).name, *row))
        finally:
            super().close()


class DatabaseTest(unittest.TestCase):
    def test_every_database_that_a_step_writes_is_written_with_both_settings(self):
        world = World()
        self.addCleanup(world.close)
        connect, Watched.ended = sqlite3.connect, []
        variables = {"HOME": str(world.user), "USERPROFILE": str(world.user)}
        with mock.patch.dict(os.environ, variables), contextlib.redirect_stdout(io.StringIO()), mock.patch.object(
                sqlite3, "connect", lambda *arguments, **options: connect(*arguments, factory=Watched, **options)):
            home = Home()
            self.assertEqual(world.root, home.root)
            steps.on(home, Namespace(project="harbor", person="Ada", machine="desk"))
            steps.back_up(home, None)
            backup = home.newest_backup()
            for is_damaged in (False, True):
                if is_damaged:
                    home.main.write_bytes(b"no database at all " * 1000)
                steps.restore(home, Namespace(backup=backup))
        names = {name for name, *_ in Watched.ended}
        self.assertEqual({"main.db", f"{backup.name}.part", "restore-prepared.db"}, names)
        self.assertEqual({(2, 1)}, {tuple(row) for _, *row in Watched.ended})


if __name__ == "__main__":
    unittest.main()
