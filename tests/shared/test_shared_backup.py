"""The steps `backup` and `restore`, and moving to another PC."""

import contextlib
import json
import os
import shutil
import sqlite3
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest import mock

from shared_steps import kills
from shared_world import World
from test_shared_chat import ProgramCase
from test_shared_owner import FIRST, everything

import backup
from backup import new_name
from files import lock
from home import Home
from store import DATABASE_FORM, Store, create

SECRET = "0" * 32


class NameTest(unittest.TestCase):
    def test_a_later_backup_has_a_later_name_also_when_the_clocks_go_back(self):
        """The night in which summer time ends: 1:50, and twenty minutes later it is 1:10."""
        class Clock(datetime):
            @classmethod
            def now(cls, zone=None):
                return cls.moment.astimezone(zone or cls.local).replace(tzinfo=zone)

        names = []
        for hours, utc in ((-5, "2026-11-01T06:50:00+00:00"), (-6, "2026-11-01T07:10:00+00:00")):
            Clock.moment, Clock.local = datetime.fromisoformat(utc), timezone(timedelta(hours=hours))
            with mock.patch("backup.datetime", Clock):
                names.append(new_name())
        self.assertEqual(sorted(names), names)
        self.assertTrue(all(name.endswith("Z") for name in names), names)


class BackupTest(ProgramCase):
    def test_one_that_cannot_be_written_says_so_and_is_tried_once(self):
        backups = self.world.data / "backups"
        backups.write_text("in the way", encoding="utf-8")
        self.assertNotEqual(0, self.world.step("backup", is_checked=False).returncode)
        self.world.start()
        result = self.world.step("backup", is_checked=False)
        self.assertIn("failed", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        time.sleep(0.5)
        self.assertEqual(1, self.world.report().count("failed"))
        backups.unlink()
        self.assertTrue(self.world.backup().exists())

    def test_beside_another_step_it_ends_with_that_one_and_leaves_no_request_behind(self):
        """Nobody would answer it, and the next start of the program would make a backup that nobody waits for."""
        wanted = self.world.data / "backup-wanted"
        for seconds, reason in ((60, "Give the same command again"), (1, "did not make the backup")):
            with self.subTest(reason):
                self.world.constants["backup.ANSWER_SECONDS"] = seconds
                with ThreadPoolExecutor(1) as pool:
                    with lock(self.world.data / "lock", 0):
                        step = pool.submit(self.world.step, "backup", is_checked=False)
                        self.world.wait_for(wanted.exists)
                        if seconds == 1:
                            step.result()
                    result = step.result()
                self.assertEqual(1, result.returncode)
                self.assertIn(reason, result.stderr)
                self.assertFalse(wanted.exists())

    def test_without_the_program_it_names_each_request_that_waits(self):
        self.world.start()
        self.command("read")
        self.command("add-fact", "counted")
        self.assertNotIn("Waits", self.world.step("backup").stdout)
        self.world.kill()
        self.command("add-fact", "handed in", wait=0)
        # What the program has handled already and the chat has not read yet does not wait.
        self.command("read", chat="chat-3", wait=0)
        second = self.world.chat(self.member, "chat-2")
        second.request("add_fact", words={"text": "only here"}, text="only here", rules=[])
        shown = [line for line in self.world.step("backup").stdout.splitlines() if "Waits" in line]
        self.assertEqual(2, len(shown), shown)
        self.assertIn("from the chat chat-1: start the program once, and it counts", shown[0])
        self.assertIn("the chat chat-2 has not handed it in", shown[1])
        self.assertIn("only here", shown[1])
        self.world.start()
        self.world.wait_for(lambda: not list(self.inbox.iterdir()))
        self.world.kill()
        self.assertEqual(1, self.world.step("backup").stdout.count("Waits"))


class RestoreCase(ProgramCase):
    def filled(self, count=100):
        """A backup with this many facts, one of them added after it. The program has ended."""
        self.world.start()
        chat = self.world.chat(self.member)
        chat.read()
        requests = [chat.request("add_fact", text=f"Fact {number} " + "x" * 2000) for number in range(count)]
        self.assertEqual(count, sum(answer["state"] == "saved" for _, answer in chat.send(requests)))
        backup = self.world.backup()
        self.assertEqual("saved", chat.ask("add_fact", text="after the backup")["state"])
        self.world.kill()
        return backup

    def facts(self, world=None):
        with contextlib.closing((world or self.world).database()) as database:
            return database.execute("SELECT count(*) FROM texts").fetchone()[0]


class WholeTest(RestoreCase):
    """A damaged page goes along into every copy, and without a look nobody would see it before the day of a restore."""

    def setUp(self):
        super().setUp()
        self.backups = self.world.data / "backups"

    def damage(self):
        """One page with a fact. The program starts and works all the same."""
        self.facts()
        main = self.world.data / "main.db"
        content = bytearray(main.read_bytes())
        start = content.index(b"Fact 50 ") // 4096 * 4096
        content[start:start + 100] = b"\x5a" * 100
        main.write_bytes(content)

    def test_a_copy_that_is_not_whole_is_not_kept_and_the_way_back_is_named(self):
        good = self.filled()
        self.damage()
        for is_running in (False, True):
            with self.subTest(is_running=is_running):
                if is_running:
                    self.world.start()
                result = self.world.step("backup", is_checked=False)
                self.assertEqual(1, result.returncode, result.stdout)
                self.assertNotIn("Traceback", result.stderr)
                shown = [result.stderr, *([self.world.report()] if is_running else [])]
                for text in shown:
                    for part in ("the database is damaged, so this backup was not kept", "are all still there",
                                 f"restore {good.as_posix()}"):
                        self.assertIn(part, text)
                self.assertEqual([good], list(self.backups.iterdir()))
        self.world.kill()
        self.world.step("restore", good)
        self.assertEqual(100, self.facts())
        self.assertTrue(self.world.backup().is_file())

    def test_the_first_backup_of_a_damaged_database_names_no_older_one(self):
        self.filled().unlink()
        self.damage()
        shown = self.world.step("backup", is_checked=False).stderr
        self.assertIn("the database is damaged, so this backup was not kept. There is no older one", shown)
        self.assertEqual([], list(self.backups.iterdir()))

    def test_a_full_disk_or_a_lock_is_no_damage(self):
        good = self.world.backup()
        with Store(self.world.data / "main.db") as store, mock.patch(
                "backup.look_into", side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "is full"):
                backup.save(store, self.home(), "another.db")
            with self.assertRaisesRegex(sqlite3.OperationalError, "is full"):
                backup.copy_whole(good, self.world.folder / "copy.db")
        self.assertEqual([good], list(self.backups.iterdir()))

    def home(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.world.user), "USERPROFILE": str(self.world.user)}):
            return Home()

    def test_what_a_killed_one_has_left_goes_with_the_next_one(self):
        self.backups.mkdir()
        for name in ("killed.db.part", "killed.db.part-journal", "gone.db.part-wal", "my.part.db", "my-notes.txt"):
            (self.backups / name).write_bytes(b"x")
        made = self.world.backup()
        self.assertEqual({made.name, "my.part.db", "my-notes.txt"}, {file.name for file in self.backups.iterdir()})

    def test_a_kill_at_any_step_leaves_only_whole_backups_and_the_next_one_clears_up(self):
        def kill_at(step):
            world = World()
            try:
                shutil.copytree(self.world.root, world.root)
                is_through = world.step_killed_at(step, "backup")
                backups = list((world.data / "backups").glob("*.db"))
                backups.append(world.backup())
                self.assertEqual(set(backups), set((world.data / "backups").iterdir()), step)
                for one in backups:
                    with contextlib.closing(sqlite3.connect(one)) as database:
                        self.assertEqual("ok", database.execute("PRAGMA integrity_check").fetchone()[0], step)
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at, every=3), 5)


class RestoreTest(RestoreCase):
    def test_it_ends_every_claim_and_says_how_much_newer_the_kept_database_is(self):
        self.world.start()
        chat = self.world.chat(self.member)
        chat.read()
        task = chat.ask("add_task", title="Paint")["task"]
        claim = chat.ask("claim", task=task)["claim"]
        backup = self.world.backup()
        late = chat.ask("add_fact", text="after the backup")
        self.world.kill()
        self.world.add_project("castle")
        shown = self.world.step("restore", backup).stdout
        self.assertIn("Entries of harbor that this backup does not hold: 1\n", shown)
        self.assertIn("The project castle is not in this backup at all", shown)
        self.assertIn(f"lies in {self.world.data / 'replaced'}", shown)
        self.assertFalse((self.world.root / "keys" / "castle.json").exists())
        self.world.start()

        answer = chat.ask("finish", claim=claim, result="late")
        self.assertIn("ended: restore", answer["reason"])
        self.assertIsNone(answer["current"][f"task:{task}"]["claim"])
        answer = chat.ask("change_fact", item=late["item"], version=late["version"], text="x")
        self.assertIn("does not exist", answer["reason"])
        self.assertEqual("saved", chat.ask("claim", task=task)["state"])

    def test_what_came_in_after_a_mistaken_restore_is_named_when_the_kept_database_comes_back(self):
        """Which of the two has more entries does not matter."""
        for in_kept, only_here in ((3, 1), (2, 2), (1, 3)):
            with self.subTest(in_kept=in_kept, only_here=only_here):
                early = self.world.backup()
                self.add_facts(in_kept)
                self.world.step("restore", early)
                self.add_facts(only_here)
                kept = max((self.world.data / "replaced").glob("*/main.db"))
                self.assertIn(f"Entries of harbor that this backup does not hold: {only_here}\n",
                              self.world.step("restore", kept).stdout)

    def add_facts(self, count):
        self.world.start()
        chat = self.world.chat(self.member)
        chat.read()
        for number in range(count):
            self.assertEqual("saved", chat.ask("add_fact", text=f"Fact {number}")["state"])
        self.world.kill()

    def test_a_saved_from_before_it_that_nobody_saw_is_not_shown(self):
        self.world.start()
        chat = self.world.chat(self.member)
        chat.read()
        fact = chat.ask("add_fact", text="One")
        backup = self.world.backup()
        second = chat.ask("change_fact", item=fact["item"], version=fact["version"], text="Two")
        saved = chat.request("change_fact", item=fact["item"], version=second["version"], text="Three")
        saved["try"] = 1
        chat._keep(saved)
        chat.door.hand_in(saved["request"]["request"], 1, json.dumps(saved["request"]))
        self.world.wait_for(lambda: chat.door.answer(saved["request"]["request"], 1))
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        (_, answer), = chat.send_open()
        self.assertEqual("refused", answer["state"])
        self.assertEqual("One", answer["current"][f"fact:{fact['item']}"]["text"])

    def test_a_restore_that_is_killed_has_named_before_what_the_backup_lacks(self):
        """The same command cannot see it any more once the backup is in its place."""
        backup = self.world.backup()
        self.world.add_project("castle")
        kept = self.world.data / "replaced"

        def kill_at(step):
            world = World()
            try:
                shutil.copytree(self.world.root, world.root)
                result = world.step("restore", backup, is_checked=False, KILL_AT=str(step),
                                    STEPS=str(world.folder / "steps.txt"))
                with contextlib.closing(world.database()) as database:
                    is_gone = database.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
                if is_gone:
                    self.assertIn("The project castle is not in this backup at all", result.stdout, step)
                    (folder,) = (world.data / "replaced").iterdir()
                    self.assertIn(f"The database that was here lies in {folder}", result.stdout, step)
            finally:
                world.close()
            return result.returncode == 0

        self.assertFalse(kept.exists())
        self.assertGreater(kills(kill_at), 50)

    def test_a_backup_that_is_not_whole_or_not_ours_is_refused_and_changes_nothing(self):
        whole = self.filled().read_bytes()
        older, newer = (whole[:60] + form.to_bytes(4, "big") + whole[64:] for form in (DATABASE_FORM - 1, DATABASE_FORM + 1))
        bad = self.world.folder / "bad.db"
        before = everything(self.world)
        for name, content in (("empty", b""), ("cut", whole[:len(whole) // 2]), ("no database", b"x" * 9000),
                              ("holes", whole[:40960] + bytes(81920) + whole[122880:]),
                              ("older form", older), ("newer form", newer)):
            with self.subTest(name):
                bad.write_bytes(content)
                result = self.world.step("restore", bad, is_checked=False)
                self.assertNotEqual(0, result.returncode)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(before, everything(self.world))
        nobody = bad.with_name("nobody.db")
        create(nobody, SECRET, SECRET)
        self.assertIn("no project", self.world.step("restore", nobody, is_checked=False).stderr)
        self.assertIn("there is no file", self.world.step("restore", "nowhere.db", is_checked=False).stderr)
        self.assertEqual(before, everything(self.world))

    def test_a_backup_whose_ids_or_names_were_changed_is_refused_and_nothing_happens(self):
        """They become paths, here and on the second machine. With the first of these a file of the user's own was
        overwritten."""
        self.world.new_key(self.owner)
        self.world.step("on")
        self.world.close_project("harbor")
        self.world.new_key(self.owner)
        self.world.step("on")
        good = self.world.backup()
        there = World()
        self.addCleanup(there.close)
        own = there.user / "calendar.json"
        own.write_text("my own", encoding="utf-8")
        for change in ("UPDATE projects SET name='../../calendar'", "UPDATE projects SET name='con'",
                       "UPDATE projects SET name=CAST('harbor' AS BLOB)",
                       "UPDATE keys SET id='../../../elsewhere' WHERE role='member' AND way='folder'",
                       "UPDATE keys SET id='../../../elsewhere' WHERE taken_back",
                       "UPDATE keys SET way='ssh:../elsewhere' WHERE way!='folder' AND NOT taken_back",
                       "UPDATE keys SET machine='../elsewhere' WHERE way!='folder' AND NOT taken_back",
                       "UPDATE notes SET value='../elsewhere' WHERE name='home'",
                       "UPDATE notes SET value='../elsewhere' WHERE name='installation'",
                       "DELETE FROM notes WHERE name='home'",
                       "CREATE TRIGGER later AFTER UPDATE ON notes BEGIN UPDATE projects SET name='../../calendar'; END"):
            with self.subTest(change):
                changed = shutil.copy2(good, self.world.folder / "changed.db")
                with contextlib.closing(sqlite3.connect(changed)) as database:
                    self.assertNotEqual(0, database.execute(change).rowcount)
                    database.commit()
                result = there.step("restore", changed, is_checked=False)
                self.assertEqual(1, result.returncode, result.stdout)
                self.assertIn("was changed", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual("my own", own.read_text(encoding="utf-8"))
                self.assertEqual({".goblins-shared", "calendar.json", "data", "lock"},
                                 {file.name for file in there.user.rglob("*")})
        there.step("restore", good)

    def test_a_good_backup_replaces_a_damaged_database_whose_files_are_kept(self):
        backup = self.filled()
        self.facts()
        main = self.world.data / "main.db"
        good = main.read_bytes()
        for number, content in enumerate((b"\x5a" * 4096 + good[4096:], good[:40960] + b"\x5a" * 40960 + good[81920:],
                                          good[:len(good) // 3], b""), 1):
            with self.subTest(number):
                main.write_bytes(content)
                if number == 1:
                    for step in (["on"], ["run"], ["backup"], ["off"]):
                        result = self.world.step(*step, is_checked=False)
                        self.assertIn("damaged", result.stderr)
                        self.assertIn(backup.as_posix(), result.stderr)
                self.world.step("restore", backup)
                self.assertEqual(100, self.facts())
                kept = list((self.world.data / "replaced").glob("*/main.db"))
                self.assertEqual(number, len(kept))
                self.assertIn(content, [file.read_bytes() for file in kept])

    @unittest.skipUnless(os.name == "nt" and os.path.isdir(r"\\localhost\C$"), "this needs a network path of Windows")
    def test_a_backup_on_a_network_path_comes_back_too(self):
        backup = str(self.filled(1))
        drive, path = backup.split(":")
        self.world.step("restore", rf"\\localhost\{drive}${path}")
        self.assertEqual(1, self.facts())

    def test_a_database_that_was_kept_comes_back_too(self):
        backup = self.filled(1)
        self.world.step("restore", backup)
        kept, = (self.world.data / "replaced").glob("*/main.db")
        self.world.step("restore", kept)
        self.assertEqual(2, self.facts())

    def test_the_settings_count_and_no_old_backup_opens_or_closes_anything(self):
        """One project was opened to the other machine after the backup, and one was closed."""
        castle, _ = self.world.add_project("castle")
        closed = self.world.new_key(self.owner)
        self.world.step("on")
        backup = self.world.backup()
        self.world.close_project("harbor")
        opened = self.world.new_key(castle)
        self.world.step("on")
        settings = self.world.settings()
        self.assertNotIn("laptop", self.world.step("restore", backup).stdout)
        self.assertEqual(settings, self.world.settings())
        with contextlib.closing(self.world.database()) as database:
            keys = dict(database.execute("SELECT id, taken_back FROM keys WHERE way LIKE 'ssh:%'").fetchall())
        self.assertEqual({closed["key"]: 1, opened["key"]: 0}, keys)

    def keys_of_laptop(self):
        with contextlib.closing(self.world.database()) as database:
            return dict(database.execute("SELECT id, taken_back FROM keys WHERE way LIKE 'ssh:%'").fetchall())

    def test_each_step_brings_the_database_in_line_before_it_does_anything_else(self):
        """A step that was killed between the settings and the database has left this behind."""
        for step in (["backup"], ["link", "--machine", "laptop", "--off", "--project", "harbor"], ["off"]):
            with self.subTest(step):
                key = self.world.new_key(self.owner)["key"]
                self.world.step("on")
                self.assertEqual(0, self.keys_of_laptop()[key])
                self.world.close_project("harbor")
                self.world.step(*step, is_checked=False)
                self.assertEqual(1, self.keys_of_laptop()[key])

    def test_a_backup_is_made_whatever_the_settings_are_and_only_good_ones_count(self):
        self.world.new_key(self.owner)
        self.world.step("on")
        keys, good = self.keys_of_laptop(), {**self.world.settings(), "machines": {}}
        for text in (None, "{", "{}", json.dumps({**good, "computer": "another"}), json.dumps({**good, "is_restoring": True})):
            with self.subTest(text):
                self.world.settings_file.unlink(missing_ok=True)
                if text:
                    self.world.settings_file.write_text(text, encoding="utf-8")
                self.assertTrue(self.world.backup().is_file())
                self.assertEqual(keys, self.keys_of_laptop())

    def test_a_project_of_the_settings_that_the_backup_lacks_is_named_and_taken_out(self):
        backup = self.world.backup()
        castle, _ = self.world.add_project("castle")
        self.world.new_key(castle)
        self.world.step("on")
        shown = self.world.step("restore", backup).stdout
        self.assertIn("castle is not open to laptop any more", shown)
        self.assertEqual({}, self.world.settings()["machines"]["laptop"]["keys"])
        self.world.start()

    def test_a_kill_at_any_step_loses_nothing_and_the_same_command_finishes_it(self):
        backup = self.filled(3)
        self.world.new_key(self.owner)
        self.world.step("on")
        settings = self.world.settings()

        def kill_at(step):
            world = World()
            try:
                shutil.copytree(self.world.root, world.root)
                is_through = world.step_killed_at(step, "restore", backup)
                self.assertIn(self.facts(world), (3, 4), step)
                world.step("on")
                world.step("restore", backup)
                self.assertEqual((3, settings), (self.facts(world), world.settings()), step)
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at, every=3), 10)


class MoveTest(RestoreCase):
    def setUp(self):
        super().setUp()
        self.far = self.world.new_key(self.owner)
        self.world.step("on")
        self.other = World()
        self.addCleanup(self.other.close)
        # Each World is a PC of its own.
        self.other.constants["home.system_id"] = "the new PC"

    def test_one_file_brings_everything_to_an_empty_home(self):
        backup = self.filled(2)
        shown = self.other.step("restore", backup).stdout
        old, new = self.world.settings(), self.other.settings()
        self.assertEqual(old["home"], new["home"])
        self.assertNotEqual(old["installation"], new["installation"])
        self.assertNotEqual(old["computer"], new["computer"])
        there = {**old["machines"]["laptop"], "ssh": None}
        self.assertEqual({"laptop": there}, new["machines"])
        self.assertIn("link --machine laptop --ssh", shown)
        self.other.start()
        folder = self.other.data / "keys" / self.member["key"]
        fields = self.other.chat({"folder": folder}).read_all()["fields"]
        self.assertEqual(2, sum(field.get("kind") == "fact" for field in fields.values()))

    def test_a_move_back_does_not_use_the_settings_that_lie_there(self):
        self.other.step("restore", self.world.backup())
        self.other.write_settings({**self.other.settings(), "machines": {}})
        self.other.step("on")
        old = self.world.settings()
        self.world.step("restore", self.other.backup())
        self.assertEqual({}, self.world.settings()["machines"])
        self.assertNotIn(self.world.settings()["installation"], (old["installation"], self.other.settings()["installation"]))

    def test_a_home_that_is_not_empty_takes_no_backup_of_another_one(self):
        self.other.step(*FIRST)
        for file in (None, "settings.json", "data/main.db"):
            if file:
                (self.other.root / file).unlink()
            before = [one.read_bytes() for one in sorted(self.other.root.rglob("*")) if one.is_file()]
            result = self.other.step("restore", self.world.backup(), is_checked=False)
            self.assertIn("belongs to another home", result.stderr)
            self.assertIn("move that folder away, and give the same command again", result.stderr)
            self.assertEqual(before, [one.read_bytes() for one in sorted(self.other.root.rglob("*")) if one.is_file()])

    def test_a_folder_that_was_copied_by_hand_becomes_a_new_installation(self):
        shutil.rmtree(self.other.root, ignore_errors=True)
        shutil.copytree(self.world.root, self.other.root)
        self.assertIn("another computer", self.other.step("run", is_checked=False).stderr)
        self.other.step("restore", self.other.backup())
        self.assertNotEqual(self.world.settings()["installation"], self.other.settings()["installation"])
        self.assertIsNone(self.other.settings()["machines"]["laptop"]["ssh"])
        self.other.start()

    def test_a_kill_at_any_step_closes_no_machine_and_the_same_command_finishes_it(self):
        backup = self.world.backup()
        keys = self.world.settings()["machines"]["laptop"]["keys"]

        def kill_at(step):
            world = World()
            world.constants["home.system_id"] = "the new PC"
            try:
                is_through = world.step_killed_at(step, "restore", backup)
                # What is half done does not start, and what starts has closed nothing.
                if world.step("on", is_checked=False).returncode:
                    world.step("restore", backup)
                self.assertEqual(keys, world.settings()["machines"]["laptop"]["keys"], step)
                with contextlib.closing(world.database()) as database:
                    taken_back = database.execute("SELECT count(*) FROM keys WHERE taken_back").fetchone()[0]
                self.assertEqual(0, taken_back, step)
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at, every=3), 10)


class LostTest(unittest.TestCase):
    def test_a_backup_of_a_database_whose_log_is_beside_it_can_be_read(self):
        """The files that `restore` kept are such ones."""
        world = World()
        self.addCleanup(world.close)
        world.step(*FIRST)
        with contextlib.closing(sqlite3.connect(world.data / "main.db")) as database:
            database.execute("PRAGMA wal_autocheckpoint=0")
            database.execute("UPDATE projects SET name='castle'")
            database.commit()
            kept = world.folder / "kept"
            kept.mkdir()
            for file in world.data.glob("main.db*"):
                shutil.copy2(file, kept)
        world.step("restore", kept / "main.db")
        with contextlib.closing(world.database()) as database:
            self.assertEqual("castle", database.execute("SELECT name FROM projects").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
