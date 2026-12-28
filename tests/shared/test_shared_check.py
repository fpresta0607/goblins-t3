"""The steps `check` and `check --first-run`: what they say, and that nothing is different after them."""

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import shared_packages
from shared_launchd import Mac
from shared_world import SHARED, World
from test_shared_meaning import needs_packages
from test_shared_owner import FIRST

import check
from files import local_time
from home import Home


class CheckCase(unittest.TestCase):
    options = {}

    def setUp(self):
        self.world = World(**self.options)
        self.addCleanup(self.world.close)
        self.world.constants["check.WAIT_SECONDS"] = 5
        self.world.step(*FIRST)

    def check(self, *arguments):
        """The parts that work, those that need a look, and the exit code."""
        result = self.world.step("check", *arguments, is_checked=False, timeout=170)
        self.assertNotIn("Traceback", result.stderr)
        parts = {"works": "", "look ": ""}
        kind = "works"
        for line in result.stdout.splitlines():
            kind = line[:5] if line[:5] in parts else kind
            parts[kind] += line + "\n"
        self.assertEqual(1 if parts["look "] or result.stderr else 0, result.returncode, result.stdout + result.stderr)
        return parts["works"], parts["look "]


class CheckTest(CheckCase):
    def files(self):
        """Without those that the running program itself keeps at work."""
        return {file: file.read_bytes() for file in self.world.user.rglob("*") if file.is_file()
                and not file.name.startswith("main.db") and file.name not in ("lock", "for-new-chats.json")}

    def notes(self):
        with contextlib.closing(sqlite3.connect(self.world.data / "main.db")) as database:
            return list(database.iterdump())

    def test_when_all_of_it_works_it_says_so_and_changes_nothing(self):
        claude = self.world.user / ".claude"
        claude.mkdir()
        place = self.world.folder / "harbor"
        place.mkdir()
        self.world.step("on", "--project", "harbor", "--folder", place, "--claude", claude)
        self.world.start()
        self.world.backup()
        before = self.files(), self.notes()
        works, look = self.check()
        self.assertEqual("", look)
        for part in ("The program runs, in a window, and has answered in 0.", "A new Claude chat gets", f"harbor lies in {place}",
                     "The newest backup is from"):
            self.assertIn(part, works)
        self.assertEqual(before, (self.files(), self.notes()))

    def test_without_the_program_it_names_the_command_that_starts_it_and_leaves_no_question_behind(self):
        before = self.files()
        # Somebody has deleted it, and to look makes no new one.
        (self.world.data / "lock").unlink()
        works, look = self.check()
        self.assertFalse((self.world.data / "lock").exists())
        self.assertRegex(look, r"The program does not run\. This starts it in a window:\n.* run\n")
        self.assertRegex(look, r"There is no backup yet\. This makes one:\n.* backup\n")
        self.assertEqual(1, works.count("\n"), works)
        self.assertEqual(before, self.files())

    def test_before_on_there_is_nothing_to_check(self):
        other = World()
        self.addCleanup(other.close)
        result = other.step("check", is_checked=False)
        self.assertEqual(1, result.returncode)
        self.assertIn("never switched on", result.stderr)
        self.assertEqual([], list(other.user.iterdir()))

    def test_what_was_chosen_and_does_not_work_is_named(self):
        claude, place = self.world.user / ".claude", self.world.folder / "harbor"
        claude.mkdir()
        place.mkdir()
        self.world.add_project("castle")
        self.world.step("on", "--project", "harbor", "--folder", place, "--claude", claude)
        (claude / "settings.json").write_text("{}", encoding="utf-8")
        place.rmdir()
        self.world.start()
        look = self.check()[1]
        self.assertIn(str(claude), look)
        self.assertIn(f"harbor lies in a folder that is not there now, or a link has taken its place: {place}. Only a worktree "
                      f"that has it still counts.", look)
        self.assertRegex(look, r"New chats of castle hear nothing .*\n.* on --project castle --folder")
        self.assertEqual("{}", (claude / "settings.json").read_text(encoding="utf-8"))

    def test_a_folder_that_is_gone_is_named_and_needs_no_look_when_the_project_has_another_one(self):
        claude, *places = [self.world.folder / name for name in (".claude", "old", "new")]
        for folder in (claude, *places):
            folder.mkdir()
        self.world.step("on", "--project", "harbor", "--folder", places[0], "--folder", places[1], "--claude", claude)
        places[0].rmdir()
        works, look = self.check()
        self.assertIn(f"harbor lies in {places[1]}. Not there now, or a link has taken its place, so it only counts in a "
                      f"worktree that has it: {places[0]}\n", works)
        self.assertNotIn("harbor lies in", look)

    def test_a_list_of_choices_that_cannot_be_read_does_not_keep_the_other_parts_back(self):
        self.world.start()
        (self.world.root / "chosen.json").write_text("{", encoding="utf-8")
        works, look = self.check()
        self.assertIn("The program runs", works)
        self.assertIn("chosen.json cannot be read", look)
        self.assertNotIn("New chats", look)

    def test_the_chats_of_each_project_are_asked_for(self):
        self.world.add_project("river")
        self.world.start()
        river = self.world.root / "keys" / "river.json"
        key = json.loads(river.read_text(encoding="utf-8"))["key"]
        for damage in (lambda: river.write_text("{", encoding="utf-8"), river.unlink,
                       lambda: shutil.rmtree(self.world.data / "keys" / key)):
            damage()
            with self.subTest(river.exists() and river.read_text(encoding="utf-8")):
                works, look = self.check()
                self.assertIn("The program runs", works)
                self.assertRegex(look, r"The chats of river get no answer.*\n.* on\n")
                self.assertNotIn("The chats of harbor", look)
            self.world.kill()
            self.world.step("on")
            self.world.start()
            self.assertNotIn("get no answer", self.check()[1])

    @needs_packages
    def test_a_search_by_meaning_that_does_not_work_is_named(self):
        self.world.constants |= shared_packages.lay(self.world.folder / "sources")
        self.world.more_variables["LOADED"] = str(self.world.folder / "loaded.txt")
        self.world.step("meaning")
        (self.world.root / "meaning/model/onnx/model_quantized.onnx").write_bytes(b"x")
        self.world.start()
        self.world.wait_for(lambda: "the search by meaning does not work" in self.world.report())
        self.assertRegex(self.check()[1], r"the search by meaning does not work.*\n.* meaning\n")

    def test_a_database_that_is_damaged_is_named(self):
        self.world.backup()
        self.world.start()
        chat = self.world.chat({"folder": self.world.data / "keys" / dict(self.world.key_files("harbor"))["member"]})
        chat.read()
        self.assertEqual("saved", chat.ask("add_fact", text="NEEDLE" + "x" * 9000)["state"])
        self.world.kill()
        main = self.world.data / "main.db"
        with contextlib.closing(sqlite3.connect(main)) as database:
            database.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        content = bytearray(main.read_bytes())
        page = content.index(b"NEEDLE") // 4096 * 4096
        content[page:page + 4096] = b"\xff" * 4096
        main.write_bytes(content)
        self.world.constants["backup.DAILY_KEPT"] = 7
        self.world.start()
        self.world.wait_for(lambda: "-daily.db failed" in self.world.report())
        self.assertRegex(self.check()[1], r"backup \S+ failed: the database is damaged.*\n(.*\n)*.* restore ")

    def test_a_backup_that_failed_is_named_until_one_has_come_through(self):
        self.world.start()
        backups = self.world.data / "backups"
        shutil.rmtree(backups, ignore_errors=True)
        backups.write_bytes(b"")
        self.assertNotEqual(0, self.world.step("backup", is_checked=False).returncode)
        self.assertRegex(self.check()[1], r"The program has reported: backup \S+ failed")
        backups.unlink()
        self.world.backup()
        self.assertNotIn("has reported", self.check()[1])

    def test_a_text_for_new_chats_that_nobody_keeps_is_named(self):
        place = self.world.folder / "harbor"
        place.mkdir()
        self.world.step("on", "--project", "harbor", "--folder", place)
        self.world.start()
        file = self.world.root / "for-new-chats.json"
        self.assertNotIn("The text for new chats", self.check()[1])
        good = file.read_bytes()
        without_text = (json.dumps({**json.loads(good), "texts": texts}).encode() for texts in ({}, {"harbor": ""}, []))
        for content in (b"{", b"[" * 100_000, b"null", good.replace(b"harbor", b"castle"), *without_text):
            with self.subTest(content[:5]):
                file.write_bytes(content)
                self.assertIn("The text for new chats is old, damaged or missing", self.check()[1])
        file.write_bytes(good)
        self.assertNotIn("The text for new chats", self.check()[1])
        os.utime(file, (0, 0))
        self.assertIn("The text for new chats", self.check()[1])

    def test_slow_answers_are_counted_and_need_a_look_when_two_days_had_many(self):
        self.world.add_project("river")
        days = [local_time((datetime.now(timezone.utc) - timedelta(days=days)).isoformat())[:10] for days in range(9)]
        self.assertIn("waited longer than a second for an answer in the last seven days: 0\n", self.check()[0])

        def lay(project, *counts):
            """So many on each day, the last one first, and two lines that were cut."""
            lines = [f"{(datetime.now(timezone.utc) - timedelta(days=day)).isoformat(timespec='seconds')} {project} read 1.5\n"
                     for day, count in enumerate(counts) for _ in range(count)]
            key = dict(self.world.key_files(project))["member"]
            (self.world.data / "keys" / key / "slow.txt").write_text("".join(lines) + "2026-\n2026-12-27T10:00:00", encoding="utf-8")

        lay("harbor", 2, 10, 0, 0, 0, 0, 0, 0, 50)
        lay("river", 11, 0)
        works, look = self.check()
        self.assertIn(f"in the last seven days: 23, and most of them on {days[0]}: 13\n", works)
        self.assertNotIn("waited", look)
        lay("river", 11, 1)
        works, look = self.check()
        self.assertIn(f"in the last seven days: 24, and most of them on {days[0]}: 13\n", look)
        self.assertIn("slow.txt", look)
        self.assertNotIn("waited", works)

    def test_the_slowest_of_its_own_questions_is_named_with_its_project(self):
        self.world.add_project("river")
        self.world.add_project("castle")
        seconds = {"harbor": 0.25, "river": 0.75, "castle": None}
        with mock.patch.dict(os.environ, {"HOME": str(self.world.user), "USERPROFILE": str(self.world.user)}):
            home = Home()
        with mock.patch.object(home, "is_locked", lambda longest: True), mock.patch.object(
                home, "seconds_to_answer", lambda longest, project: seconds[project]):
            said = list(check.parts(home, home.look()))
        self.assertEqual((True, "The program runs, in a window, and has answered in 0.75 seconds, slowest in river."), said[0])
        self.assertTrue(any("The chats of castle get no answer" in text for _, text in said))

    def test_an_old_backup_needs_a_look(self):
        backup = self.world.backup()
        backup.rename(backup.with_name("20260101-000000-000000Z.db"))
        self.assertRegex(self.check()[1], r"The newest backup is from 202[56]-.*\nThis makes one:")


class LinkTest(CheckCase):
    options = {"is_linked": True}

    def test_it_says_how_the_running_program_reaches_the_other_machine(self):
        link = "link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor"
        self.world.step(*link)
        self.assertIn("laptop: only the program can say", self.check()[1])
        self.world.start()
        self.world.wait_for(lambda: "the link to laptop is open" in self.world.report())
        self.assertIn("laptop is linked, and the program reaches it", self.check()[0])
        with self.world.link_away():
            self.world.wait_for(lambda: "trying again: no way to this machine" in self.world.report())
            look = self.check()[1]
            self.assertIn("laptop: trying again: no way to this machine", look)
            self.assertIn("~/.ssh/config", look)
        self.world.wait_for(lambda: "the link to laptop works again" in self.world.report())
        self.assertIn("laptop is linked, and the program reaches it", self.check()[0])


class MacTest(CheckCase):
    def setUp(self):
        super().setUp()
        self.mac = Mac(self.world)
        self.addCleanup(self.mac.close)
        self.world.step("on", "--at-sign-in")

    def test_it_says_who_has_started_the_program(self):
        works, _ = self.check()
        self.assertIn("The program runs, this Mac has started it, and", works)
        self.assertIn("This Mac starts it at each sign-in", works)
        self.mac.give("bootout", "gui/501/goblins-shared")
        self.world.wait_for(lambda: self.mac.program() is None)
        look = self.check()[1]
        self.assertRegex(look, r"The program does not run\. Its start has said:\n(.*\n)*This starts it again:\n.* on\n")
        self.assertIn("System Settings", look)
        self.world.start()
        self.world.wait_for(lambda: self.mac.give("bootstrap", "gui/501", str(self.mac.start_file)) == 0)
        works, look = self.check()
        self.assertIn("The program runs, in a window, and", works)
        self.assertIn("one runs in a window. End that one with Ctrl+C", look)

    def test_a_start_file_that_is_gone_or_changed_needs_a_look(self):
        content = self.mac.start_file.read_bytes()
        self.mac.start_file.write_bytes(content.replace(b"Interactive", b"Standard"))
        self.assertIn("somebody has changed the start file", self.check()[1])
        self.mac.start_file.unlink()
        self.assertIn("is missing", self.check()[1])

    def test_the_first_check_leaves_the_program_of_the_real_home_alone(self):
        before = self.mac.program(), self.mac.starts()
        self.world.constants["first_run.CHATS"] = 2
        works, look = self.check("--first-run")
        self.assertEqual("", look)
        self.assertEqual(before, (self.mac.program(), self.mac.starts()))


class FirstRunTest(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.addCleanup(self.world.close)
        self.temp = self.world.folder / "temp"
        self.temp.mkdir()

    def first_run(self, program):
        return subprocess.run([sys.executable, "-B", str(program), "check", "--first-run"], capture_output=True, timeout=170,
                              encoding="utf-8", env=self.world.variables(
                                  **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(self.temp)), T3CODE_THREAD_ID="x"))

    def assert_nothing_is_left(self):
        self.assertEqual([], list(self.temp.iterdir()))
        self.assertEqual([], list(self.world.user.iterdir()))

    def test_it_comes_through_before_anything_is_switched_on(self):
        # The whole suite keeps this computer busy, so here the time does not count.
        done = self.first_run(self.changed("first_run.py", "SLOWEST_SECONDS = 5", "SLOWEST_SECONDS = 100"))
        self.assertEqual((0, ""), (done.returncode, done.stderr), done.stdout)
        lines = [line for line in done.stdout.splitlines() if line.startswith("works")]
        self.assertEqual(4 if sys.platform == "darwin" else 3, len(lines), done.stdout)
        self.assert_nothing_is_left()

    def changed(self, name, old, new):
        copy = self.world.folder / "goblins"
        shutil.copytree(SHARED, copy, ignore=shutil.ignore_patterns("__pycache__"))
        text = (copy / name).read_text(encoding="utf-8")
        self.assertEqual(1, text.count(old))
        (copy / name).write_text(text.replace(old, new), encoding="utf-8")
        return copy

    def test_a_part_that_does_not_come_through_is_named_and_nothing_is_left(self):
        done = self.first_run(self.changed("first_run.py", "SLOWEST_SECONDS = 5", "SLOWEST_SECONDS = 0"))
        self.assertEqual(1, done.returncode)
        self.assertIn("look   15 chats at once saved everything, but the slowest", done.stdout)
        self.assertIn("Put no real notes in", done.stderr)
        self.assert_nothing_is_left()

    def test_a_disk_that_is_full_before_the_first_part_is_named_and_nothing_is_left(self):
        full = 'if home.mkdir() or home.name == "second": raise OSError(28, "No space left on device")'
        done = self.first_run(self.changed("first_run.py", "home.mkdir()", full))
        self.assertEqual(1, done.returncode)
        self.assertIn("No space left on device", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assert_nothing_is_left()

    def test_a_program_that_does_not_start_is_named_and_nothing_is_left(self):
        done = self.first_run(self.changed("sync.py", 'self.report("started")', 'raise OSError("no room")'))
        self.assertEqual(1, done.returncode)
        self.assertIn("The program did not start: ", done.stdout)
        self.assert_nothing_is_left()


if __name__ == "__main__":
    unittest.main()
