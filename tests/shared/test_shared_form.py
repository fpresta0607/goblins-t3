"""The change of a database from form 1 to form 2, and the way back. Each old database is one of the real 0.9.0."""

import contextlib
import json
import shutil
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor

from shared_old import OldHome, rows, tables_of
from shared_world import World

import backup
import pack
from store import DATABASE_FORM

UNKNOWN = DATABASE_FORM + 1


class FormCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = OldHome()
        cls.addClassCleanup(cls.old.close)
        cls.before = rows(cls.old.main)

    def setUp(self):
        self.world = self.copy()
        self.main = self.world.data / "main.db"

    def copy(self):
        world = self.old.copy()
        self.addCleanup(world.close)
        return world

    def kept(self, world=None):
        """The backups that a change has made before it."""
        return sorted(((world or self.world).data / "backups").glob("*-form-1.db"))

    def refused(self, *arguments, world=None, **variables):
        result = (world or self.world).step(*arguments, is_checked=False, **variables)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def assert_changed(self, path, before=None):
        """Every row of before is there as it was, in its order, and what is new is empty, but for the mark of the change."""
        form, tables = rows(path)
        columns, notes = tables["notes"]
        tables["notes"] = columns, [note for note in notes if note[0] != "restored"]
        self.assertEqual(len(notes) - 1, len(tables["notes"][1]))
        self.assertEqual(DATABASE_FORM, form)
        before = (before or self.before)[1]
        self.assertEqual(before.keys(), tables.keys())
        for name, (columns, old) in before.items():
            now, new = tables[name]
            self.assertEqual((columns, old), (now[:len(columns)], [row[:len(columns)] for row in new]), name)
            self.assertEqual({""} if old and len(now) > len(columns) else set(),
                             {value for row in new for value in row[len(columns):]}, name)
        with contextlib.closing(sqlite3.connect(path)) as database:
            backup.check_whole(database)
            self.assertEqual([], database.execute("PRAGMA foreign_key_check").fetchall())


class ChangeTest(FormCase):
    def test_on_brings_every_row_along_and_keeps_a_backup_from_before(self):
        shown = self.world.step("on").stdout
        self.assert_changed(self.main)
        kept, = self.kept()
        self.assertIn(f"As it was before, it lies in {kept}\n", shown)
        self.assertEqual(self.before, rows(kept))
        self.world.step("on")
        self.assertEqual([kept], self.kept())
        self.assert_changed(self.main)

    def test_the_tables_are_those_of_a_new_database(self):
        self.world.step("on")
        new = World()
        self.addCleanup(new.close)
        new.add_project("harbor")
        self.assertEqual(tables_of(new.data / "main.db"), tables_of(self.main))

    def test_the_search_still_finds_everything_and_chats_go_on(self):
        self.world.step("on")
        self.world.start()
        for words, item in (("pier", "The pier is red"), ("M\u00fcller", "M\u00fcller has the key of the gate"),
                            ("eight", "The ferry leaves at eight")):
            answer = self.say("search", words)[-1]
            self.assertEqual([item], [hit["text"].replace("u\u0308", "\u00fc") for hit in answer["hits"]])
        self.assertEqual("no dust any more", self.say("search", "sweep")[-1]["finished_tasks"][0]["result"])
        self.assertEqual("saved", self.say("read", "--all") and self.say("add-fact", "The buoy is green")[-1]["state"])
        self.world.kill()
        with contextlib.closing(sqlite3.connect(self.main)) as database:
            backup.check_whole(database)

    def say(self, *words, **variables):
        return OldHome.say(self.world, *words, **variables)

    def test_what_a_chat_had_open_before_the_update_counts_once_after_it(self):
        self.world.program = self.old.old_program
        self.world.start()
        self.say("read")
        self.world.kill()
        self.world.constants["chat.WAIT_SECONDS"] = 0.1
        self.assertEqual("unknown", self.say("add-fact", "The buoy is green")[-1]["state"])
        del self.world.constants["chat.WAIT_SECONDS"]
        self.world.program = self.old.program
        self.world.step("on")
        self.world.start()
        self.assertEqual("saved", self.say("add-fact", "The buoy is green")[0]["state"])
        self.world.kill()
        texts = [row[2] for row in rows(self.main)[1]["versions"][1]]
        self.assertEqual(1, texts.count("The buoy is green"))

    def test_a_command_of_the_release_that_waited_during_the_update_says_that_it_has_to_be_given_again(self):
        """Its look at the facts gets no answer that it knows, so it would finish without having looked."""
        self.world.program = self.old.old_program
        self.world.start()
        rules = self.say("read")[-1]["rules"]
        self.say("read", self.old.said["pier"])
        claim = self.say("claim", self.say("add-task", "Oil the winch")[-1]["task"])[-1]["claim"]
        self.world.kill()
        self.world.program = self.old.program
        self.world.step("on")
        self.world.start()
        self.world.program = self.old.old_program
        finish = "finish", claim, "--rules", rules, "--result", "It turns again"
        for words in (["read"], finish):
            answer = self.say(*words)[-1]
            self.assertEqual("refused", answer["state"])
            self.assertIn("give it again", answer["reason"])
        self.world.program = self.old.program
        self.assertEqual("saved", self.say(*finish)[-1]["state"])

    def test_a_finish_that_was_saved_before_the_update_still_gets_its_answer_after_it(self):
        self.world.program = self.old.old_program
        self.world.start()
        rules = self.say("read")[-1]["rules"]
        task = self.say("add-task", "Oil the winch")[-1]["task"]
        finish = "finish", self.say("claim", task)[-1]["claim"], "--rules", rules, "--result", "It turns again"
        self.world.kill()
        self.world.constants["chat.WAIT_SECONDS"] = 0.1
        self.assertEqual("unknown", self.say(*finish)[-1]["state"])
        del self.world.constants["chat.WAIT_SECONDS"]
        self.world.start()
        self.world.wait_for(lambda: self.say("read", task, chat="chat-2")[-1]["fields"][f"task:{task}"]["state"] == "done")
        self.world.kill()
        self.world.program = self.old.program
        self.world.step("on")
        self.world.start()
        self.world.program = self.old.old_program
        answer, = self.say(*finish)
        self.assertEqual(("saved", task), (answer["state"], answer["task"]))

    def test_an_on_that_is_refused_after_the_change_leaves_the_program_that_knows_the_new_form(self):
        self.assertIn("a project harbor already", self.refused("on", "--project", "harbor", "--person", "Ben", "--machine", "desk"))
        self.assert_changed(self.main)
        self.assertEqual(pack.HOME_PROGRAM, (self.world.root / "shared.pyz").read_bytes())

    def test_every_other_step_names_the_way_and_changes_nothing(self):
        self.world.step("on")
        shutil.copy2(self.old.main, self.main)
        for step in (["run"], ["off"]):
            with self.subTest(step):
                self.assertRegex(self.refused(*step), r"the form of an older version\. .*\n.* on\b")
                self.assertEqual(self.before, rows(self.main))

    def test_a_backup_of_the_old_form_is_made_as_it_is_and_names_what_waits(self):
        """A folder that came from another computer has no other way out."""
        settings = self.world.settings()
        self.world.write_settings({**settings, "computer": "another"})
        self.assertRegex(self.refused("on"), r"comes from another computer(.*\n)*.* backup\n")
        chat = self.world.chat({"folder": self.world.data / "keys" / dict(self.world.key_files("harbor"))["member"]}, "chat-2")
        chat.request("add_fact", words={"text": "only here"}, text="only here", rules=[])
        shown = self.world.step("backup").stdout
        self.assertIn("only here", shown)
        made, = (self.world.data / "backups").iterdir()
        self.assertEqual((self.before, self.before), (rows(made), rows(self.main)))
        self.world.step("restore", made)
        self.assertEqual(DATABASE_FORM, rows(self.main)[0])

    def test_a_form_that_nobody_knows_is_left_alone(self):
        self.world.step("on")
        for path in (self.main, self.world.folder / "newer.db"):
            shutil.copy2(self.old.main, path)
            with contextlib.closing(sqlite3.connect(path)) as database:
                database.execute(f"PRAGMA user_version={UNKNOWN}")
        for step in (["on"], ["run"], ["backup"], ["off"], ["restore", path]):
            with self.subTest(step):
                self.assertIn(f"has the format {UNKNOWN}, and this program knows only", self.refused(*step))
                self.assertEqual((UNKNOWN, self.before[1]), rows(self.main))

    def test_a_damaged_one_is_not_changed_and_the_way_back_is_named(self):
        good = self.world.backup()
        with contextlib.closing(sqlite3.connect(self.main)) as database:
            database.execute("UPDATE versions SET text='The pier is rad' WHERE text='The pier is red'")
            database.commit()
        before = rows(self.main)
        shown = self.refused("on")
        self.assertIn("the database is damaged", shown)
        self.assertIn(f"restore {good.as_posix()}", shown)
        self.assertEqual((before, []), (rows(self.main), self.kept()))

    def test_one_that_names_what_is_not_there_stays_in_the_old_form(self):
        """The change works without the look that SQLite usually takes at each row, so it takes one at its end."""
        with contextlib.closing(sqlite3.connect(self.main)) as database:
            database.execute("INSERT INTO claims(id, task, key, chat) VALUES('x', 'nowhere', 'nobody', 'chat-1')")
            database.commit()
        before = rows(self.main)
        self.assertIn("names what is not there", self.refused("on"))
        self.assertEqual(before, rows(self.main))


class OldEntriesTest(FormCase):
    def test_what_the_entries_of_the_old_form_do_not_say_is_damage_too(self):
        with contextlib.closing(sqlite3.connect(self.main)) as database:
            backup.check_whole(database)
            for sql in ("UPDATE versions SET text='x' WHERE text='The pier is red'", "UPDATE versions SET out_of_use=NULL",
                        "UPDATE tasks SET result=''", "DELETE FROM tasks WHERE state='done'",
                        "UPDATE entries SET content=replace(content, 'red', 'rad')"):
                with self.subTest(sql):
                    self.assertGreater(database.execute(sql).rowcount, 0)
                    self.assertRaises(sqlite3.DatabaseError, backup.check_whole, database)
                    database.rollback()


class StoppedCase(FormCase):
    """Whatever stops the change, the old form is whole, and the same command finishes it."""

    def steps(self):
        """The names of all steps of `on`, by their numbers. Every one of the change itself counts, of the others some."""
        world = self.copy()
        self.assertTrue(world.step_killed_at(10**6, "on"))
        names = (world.folder / "steps.txt").read_text(encoding="utf-8").splitlines()
        first, last = (next(place for place, name in enumerate(names) if part in name) for part in ("BEGIN", "after COMMIT"))
        return [place + 1 for place in range(len(names)) if first <= place <= last + 1 or place % 6 == 0]

    def assert_old_or_new(self, world, step):
        """Never anything between them."""
        if rows(world.data / "main.db")[0] == 1:
            self.assertEqual(self.before, rows(world.data / "main.db"), step)
        else:
            self.assert_changed(world.data / "main.db")

    def each(self, work):
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(work, self.steps()))


class KilledTest(StoppedCase):
    def test_a_kill_at_any_moment_leaves_a_whole_form_and_the_same_command_finishes_it(self):
        def kill_at(step):
            world = self.copy()
            self.assertFalse(world.step_killed_at(step, "on"))
            form = rows(world.data / "main.db")[0]
            self.assert_old_or_new(world, step)
            world.step("on")
            self.assert_changed(world.data / "main.db")
            for one in self.kept(world):
                self.assertEqual(self.before, rows(one), step)
            self.assertEqual(self.kept(world), sorted((world.data / "backups").iterdir()), step)
            world.close()
            return form

        self.assertEqual({1, DATABASE_FORM}, set(self.each(kill_at)))


class FullDiskTest(StoppedCase):
    def test_a_full_disk_leaves_a_whole_form_and_the_same_command_goes_on_later(self):
        def full_at(step):
            world = self.copy()
            result = world.step_full_at(step, "on")
            self.assertNotIn("Traceback", result.stderr)
            self.assert_old_or_new(world, step)
            world.step("on")
            self.assert_changed(world.data / "main.db")
            world.close()
            return result.returncode

        self.assertIn(1, self.each(full_at))


class HeldTest(FormCase):
    def test_a_database_that_somebody_holds_stays_as_it_is(self):
        with contextlib.closing(sqlite3.connect(self.main, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            self.assertIn("database is locked", self.refused("on"))
            other.execute("ROLLBACK")
        self.assertEqual(self.before, rows(self.main))
        self.world.step("on")
        self.assert_changed(self.main)


class RestoreOldTest(FormCase):
    def test_a_backup_of_the_old_form_comes_back_in_the_new_one(self):
        """Over the new form, over the old one, and on another computer."""
        made = self.world.backup()
        self.world.step("on")
        empty = World()
        self.addCleanup(empty.close)
        empty.constants["home.system_id"] = "the new PC"
        for world in (self.world, self.copy(), empty):
            shown = world.step("restore", made).stdout
            self.assertIn("Restored: ", shown)
            form, tables = rows(world.data / "main.db")
            self.assertEqual(DATABASE_FORM, form)
            self.assertEqual(self.before[1]["versions"][1], tables["versions"][1])
            self.assertEqual([], [claim for claim in tables["claims"][1] if claim[-1] is None])
            self.assertEqual(self.before, rows(made))
            world.start()
            self.assertIn("The pier is red", json.dumps(OldHome.say(world, "read", "--all")))
            world.kill()


class RestoreKilledTest(FormCase):
    def test_a_kill_at_any_moment_of_it_leaves_one_of_the_two(self):
        made = self.world.backup()

        def kill_at(step):
            world = self.copy()
            is_through = world.step_killed_at(step, "restore", made)
            self.assertIn(rows(world.data / "main.db")[0], (1, DATABASE_FORM), step)
            world.step("on")
            world.step("restore", made)
            self.assertEqual(DATABASE_FORM, rows(world.data / "main.db")[0], step)
            world.close()
            return is_through

        with ThreadPoolExecutor(4) as pool:
            is_through = list(pool.map(kill_at, range(1, 190, 9)))
        self.assertGreater(is_through.count(False), 10)


class ChangedTest(FormCase):
    def test_one_that_was_changed_is_refused_before_anything_in_it_runs(self):
        for change in ("CREATE TRIGGER later AFTER INSERT ON texts BEGIN DELETE FROM entries; END",
                       "UPDATE projects SET name='../../calendar'"):
            with self.subTest(change):
                changed = self.world.folder / "changed.db"
                shutil.copy2(self.old.main, changed)
                with contextlib.closing(sqlite3.connect(changed)) as database:
                    database.execute(change)
                    database.commit()
                self.assertIn("was changed", self.refused("restore", changed))
                self.assertEqual(self.before, rows(self.main))


class WayBackTest(FormCase):
    def test_the_released_program_brings_the_backup_from_before_back(self):
        """Over a database of the new form in which chats have worked since."""
        self.world.step("on")
        kept, = self.kept()
        self.world.start()
        OldHome.say(self.world, "read")
        self.assertEqual("saved", OldHome.say(self.world, "add-fact", "Only in the new one")[-1]["state"])
        self.world.kill()
        self.world.program = self.old.old_program
        self.assertIn("knows only the format 1", self.refused("on"))
        shown = self.world.step("restore", kept).stdout
        self.assertIn("Entries of harbor that this backup does not hold: 1\n", shown)
        form, tables = rows(self.main)
        self.assertEqual(1, form)
        for name in ("texts", "versions", "tasks", "requests", "found", "aside", "keys"):
            self.assertEqual(self.before[1][name], tables[name], name)
        self.assertEqual(self.before[1]["entries"][1], tables["entries"][1][:len(self.before[1]["entries"][1])])
        self.world.start()
        self.assertEqual("saved", OldHome.say(self.world, "read") and OldHome.say(self.world, "add-fact", "Back")[-1]["state"])

    def test_after_the_way_back_and_the_next_update_a_chat_starts_again(self):
        """Its last `read` stands in the old database too, and nothing there says what was undone."""
        self.world.step("on")
        kept, = self.kept()
        self.world.start()
        for words in (["read"], ["search", "pier"]):
            OldHome.say(self.world, *words)
        self.assertIn("since", OldHome.say(self.world, "read")[-1])
        self.world.kill()
        self.world.program = self.old.old_program
        self.world.step("restore", kept)
        self.world.program = self.old.program
        self.world.step("on")
        self.world.start()
        self.assertNotIn("since", OldHome.say(self.world, "read")[-1])


if __name__ == "__main__":
    unittest.main()
