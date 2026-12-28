"""What is called saved lies on the drive itself, so a power loss takes nothing of it away."""

import contextlib
import errno
import io
import json
import os
import sqlite3
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from shared_world import World
from test_shared_folder_way import FolderCase

import files
import steps
from chat import EMPTY, FOLDER, Chat
from home import Home
from store import Store, create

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

    def test_a_real_error_of_the_drive_on_a_mac_is_none_that_the_usual_question_hides(self):
        def broken(*_):
            raise OSError(errno.EIO, "Input/output error")

        with self.watched("darwin", broken), self.assertRaisesRegex(OSError, "Input/output error"):
            files.write_file(self.file, b"{}")
        self.assertEqual(["full"], self.done)
        self.assertFalse(self.file.exists())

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
            steps.on(home, Namespace(project="harbor", person="Ada", machine="desk", folder=[], claude=[], codex=[],
                                     at_sign_in=False))
            steps.back_up(home, None)
            backup = home.newest_backup()
            for is_damaged in (False, True):
                if is_damaged:
                    home.main.write_bytes(b"no database at all " * 1000)
                steps.restore(home, Namespace(backup=backup))
        names = {name for name, *_ in Watched.ended}
        self.assertEqual({"main.db", f"{backup.name}.part", "restore-prepared.db"}, names)
        self.assertEqual({(2, 1)}, {tuple(row) for _, *row in Watched.ended})


class CommitTest(unittest.TestCase):
    """Apple's own SQLite may leave a commit in the memory of the drive."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.done = done = []

        class Told(sqlite3.Connection):
            def execute(self, sql, *values):
                result = super().execute(sql, *values)
                if sql == "COMMIT":
                    done.append("commit")
                return result

        connect = sqlite3.connect
        create(self.folder / "main.db", "a" * 32, "b" * 32)
        with mock.patch.object(sqlite3, "connect", lambda *arguments, **options: connect(
                *arguments, factory=Told, **options)):
            self.store = Store(self.folder / "main.db")
        self.addCleanup(self.store.close)
        self.key = self.store.add_project("harbor", "Ada", "desk")["member"]
        done.clear()

    def asked(self, file, wish):
        """Something of ours was just written, and it is not the database: to close that would end SQLite's locks."""
        written, = (one for one in self.folder.iterdir() if os.path.samestat(os.fstat(file), one.stat()))
        self.assertFalse(written.name.startswith("main.db"))
        self.assertEqual(FULL, wish)
        self.assertGreater(os.fstat(file).st_size, 0)
        self.done.append("wait")

    def answer(self, platform, number, op, way=FOLDER, **fields):
        self.done.clear()
        request = f"{number:032x}"
        body = json.dumps({"form": 1, "request": request, "chat": "chat-1", "op": op, **fields}).encode()
        with mock.patch.object(files.sys, "platform", platform), mock.patch.object(
                files, "fcntl", mock.Mock(F_FULLFSYNC=FULL, fcntl=self.asked), create=True):
            state = self.store.handle(self.key, way, request, body)["state"]
        return [*self.done, state]

    def test_on_a_mac_an_answer_waits_for_the_drive_after_its_commit_and_a_question_for_nothing(self):
        fact = {"text": "The pier is red", "rules": []}
        self.assertEqual(["commit", "wait", "saved"], self.answer("darwin", 1, "add_fact", **fact))
        self.assertEqual(["commit", "wait", "refused"], self.answer("darwin", 2, "claim", task="none", rules=[]))
        for op, more in (("read", {"ids": []}), ("overview", {"form": 2, **EMPTY["overview"]}), ("search", {"text": "pier"})):
            self.assertEqual(["read"], self.answer("darwin", 3, op, **more))
        # The program may have ended between the commit and the wait.
        self.assertEqual(["wait", "saved"], self.answer("darwin", 1, "add_fact", **fact))

    def test_everywhere_else_it_waits_for_nothing_more(self):
        for number, platform in enumerate(("win32", "linux")):
            self.assertEqual(["commit", "saved"], self.answer(platform, number, "add_fact", text=platform, rules=[]))
        self.assertEqual([], [file.name for file in self.folder.iterdir() if not file.name.startswith("main.db")])


class BrokenDriveTest(FolderCase):
    def test_a_note_that_a_mac_could_not_store_is_not_called_saved_and_counts_once_when_it_can(self):
        def turn(*_):
            control = mock.Mock(F_FULLFSYNC=FULL, fcntl=mock.Mock(side_effect=self.error))
            with mock.patch.object(files.sys, "platform", "darwin"), mock.patch.object(
                    files, "fcntl", control, create=True), mock.patch.object(files.os, "fsync"):
                self.way.turn()

        folder, self.error = self.folder / "keys" / self.member, None
        chat = Chat(folder, "chat-1", 0.3)
        with mock.patch("time.sleep", turn):
            chat.read()
            self.error = OSError(errno.EIO, "Input/output error")
            self.assertEqual("unknown", chat.ask("add_fact", text="The pier is red")["state"])
            (_, answer), = chat.send_open()
            self.assertEqual("unknown", answer["state"])
            self.assertEqual(1, len({file.name[:32] for file in (folder / "inbox").iterdir()}))
            self.assertIn("a request of harbor is blocked and is tried again: [Errno 5]", self.reports[0])
            self.error = None
            (_, answer), = chat.send_open()
        self.assertEqual("saved", answer["state"])
        self.assertEqual(1, len(self.store._all("SELECT * FROM versions")))


if __name__ == "__main__":
    unittest.main()
