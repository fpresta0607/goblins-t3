"""The steps `on`, `run`, `off`, `rule` and `end-claim`."""

import contextlib
import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from shared_steps import kills
from shared_world import World
from test_shared_chat import ProgramCase

import pack
import program
from files import lock

# Types Ctrl+C into the console of another process on Windows.
CTRL_C = """
import ctypes, sys
kernel = ctypes.WinDLL("kernel32")
kernel.FreeConsole()
assert kernel.AttachConsole(int(sys.argv[1])) and kernel.SetConsoleCtrlHandler(None, True)
assert kernel.GenerateConsoleCtrlEvent(0, 0)
"""
FIRST = ("on", "--project", "harbor", "--person", "Ada", "--machine", "desk")


def everything(world):
    """What must stay as it is: each row of the database, the settings and the key files."""
    with contextlib.closing(world.database()) as database:
        tables = [row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        rows = {table: [tuple(row) for row in database.execute(f"SELECT * FROM {table}")] for table in tables}
    files = [world.settings_file, *sorted(world.root.glob("keys/*")), *sorted(world.root.glob("owner/*"))]
    return rows, [(file.name, file.read_bytes()) for file in files]


class FirstStartTest(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.addCleanup(self.world.close)

    def refused(self, *arguments, **variables):
        result = self.world.step(*arguments, is_checked=False, **variables)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def test_the_first_project_needs_its_three_names(self):
        self.assertIn("name the first project", self.refused("on"))
        self.assertIn("together", self.refused("on", "--project", "harbor"))
        self.assertFalse(self.world.settings_file.exists())
        self.assertIn("Shared work is switched on", self.world.step(*FIRST).stdout)

    def test_a_kill_at_any_step_is_finished_by_the_same_command(self):
        def kill_at(step):
            world = World()
            try:
                is_through = world.step_killed_at(step, *FIRST)
                world.step(*FIRST)
                rows, files = everything(world)
                world.step(*FIRST)
                self.assertEqual((rows, files), everything(world), step)
                self.assertEqual(["harbor"], [name for _, name in rows["projects"]], step)
                self.assertEqual({key[0] for key in rows["keys"]}, {key for _, key in world.key_files("harbor")}, step)
                self.assertEqual(pack.HOME_PROGRAM, (world.root / "shared.pyz").read_bytes())
                world.start()
            finally:
                world.close()
            return is_through

        self.assertGreater(kills(kill_at), 15)

    def test_nothing_is_written_when_this_python_cannot_search(self):
        self.world.constants["store.SEARCH_SCHEMA"] = "CREATE VIRTUAL TABLE x USING nothing(y);"
        self.assertIn("cannot search for words", self.refused(*FIRST))
        self.assertEqual([], list(self.world.user.iterdir()))

    def test_a_full_disk_stops_it_and_the_same_command_goes_on_later(self):
        full = self.world.folder / "full"
        full.touch()
        self.assertIn("No space left", self.refused(*FIRST, FULL=str(full)))
        full.unlink()
        self.world.step(*FIRST, FULL=str(full))
        self.assertEqual(1, len(everything(self.world)[0]["projects"]))

    def test_no_new_home_is_made_beside_key_files_or_backups(self):
        self.world.step(*FIRST)
        backup = self.world.backup()
        for left in ("keys", "backups"):
            with self.subTest(left):
                for file in self.world.data.glob("main.db*"):
                    file.unlink()
                if left == "backups":
                    shutil.rmtree(self.world.root / "keys")
                    shutil.rmtree(self.world.root / "owner")
                for step in (FIRST, ["on"], ["run"]):
                    shown = self.refused(*step)
                    self.assertIn("no database", shown)
                    self.assertIn(backup.as_posix(), shown)
                self.assertFalse((self.world.data / "main.db").exists())
                self.world.step("restore", backup)
                self.world.start()
                self.world.kill()

    def test_every_other_step_says_that_nothing_was_switched_on(self):
        for step in (["run"], ["backup"], ["off"], ["rule", "--project", "harbor", "x"]):
            result = self.world.step(*step, is_checked=False)
            self.assertIn("never switched on", result.stdout + result.stderr)
        self.assertEqual([], list(self.world.user.iterdir()))


class OnTest(ProgramCase):
    def refused(self, *arguments):
        result = self.world.step(*arguments, is_checked=False)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def test_a_second_time_it_changes_nothing(self):
        before = everything(self.world)
        self.world.step("on")
        self.world.step(*FIRST)
        self.assertEqual(before, everything(self.world))

    def test_a_name_that_is_somebody_elses_is_refused(self):
        before = everything(self.world)
        for person, machine in (("Ben", "desk"), ("Ada", "tower")):
            shown = self.refused("on", "--project", "harbor", "--person", person, "--machine", machine)
            self.assertIn("a project harbor already, of Ada on desk", shown)
        for folder in ("keys", "owner"):
            file = self.world.root / folder / "castle.json"
            file.write_text(json.dumps({"key": "0" * 32}), encoding="utf-8")
            shown = self.refused("on", "--project", "castle", "--person", "Ada", "--machine", "desk")
            self.assertIn("a key for another project", shown)
            file.unlink()
        self.assertEqual(before, everything(self.world))

    def test_this_pc_never_gets_the_name_of_a_linked_machine(self):
        self.world.new_key(self.owner)
        shown = self.refused("on", "--project", "castle", "--person", "Ada", "--machine", "laptop")
        self.assertIn("laptop is the name of a machine that is linked", shown)

    def test_an_update_puts_the_new_program_in_place_and_starts_nothing(self):
        program = self.world.root / "shared.pyz"
        program.write_bytes(b"an older one")
        self.world.step("on")
        self.assertEqual(pack.HOME_PROGRAM, program.read_bytes())
        with lock(self.world.data / "lock", 0):
            pass

    def test_a_lost_key_file_or_folder_is_made_again(self):
        before = everything(self.world)
        shutil.rmtree(self.world.root / "keys")
        shutil.rmtree(self.world.data / "keys")
        (self.world.root / "owner" / "harbor.json").write_text("{", encoding="utf-8")
        self.world.step("on")
        self.assertEqual(before, everything(self.world))
        self.world.start()
        self.assertEqual("read", self.command("read")[0][0]["state"])

    def test_one_project_that_cannot_be_laid_stops_no_other(self):
        _, castle = self.world.add_project("castle")
        folder, file = Path(self.member["folder"]), self.world.root / "keys" / "harbor.json"
        shutil.rmtree(folder)
        folder.write_text("in the way", encoding="utf-8")
        self.assertIn("harbor does not work for its member", self.refused("on"))
        self.world.start()
        self.assertEqual("read", self.world.chat(castle).read()["state"])
        self.world.kill()
        folder.unlink()
        file.unlink()
        file.mkdir()
        self.assertIn("harbor does not work for its member", self.refused("on"))
        self.world.start()
        self.assertEqual("read", self.world.chat(castle).read()["state"])
        self.world.kill()
        file.rmdir()
        self.world.step("on")

    def test_no_step_works_beside_the_running_program(self):
        self.world.start()
        before = self.world.settings_file.read_bytes()
        backup = self.world.backup()
        for step in (["on"], [*FIRST[:2], "castle", *FIRST[3:]], ["off"], ["restore", backup]):
            with self.subTest(step):
                self.assertIn("the program is running", self.refused(*step))
        self.assertEqual(before, self.world.settings_file.read_bytes())
        self.assertTrue(self.world.answers())

    def test_a_second_run_ends_well_and_leaves_the_first_alone(self):
        """A Mac that starts the program at sign-in tries again after every other end."""
        self.world.start()
        second = self.world.step("run", is_checked=False)
        self.assertEqual((0, "", 1), (second.returncode, second.stderr, len(second.stdout.splitlines())))
        self.assertIn("the program runs already, or a step is at work", second.stdout)
        # By this word everybody knows that a program runs.
        self.assertNotIn("started", second.stdout)
        self.assertTrue(self.world.answers())

    def test_run_names_the_way_back_when_the_whole_data_is_gone(self):
        shutil.rmtree(self.world.data)
        self.assertIn("there is no database here", self.refused("run"))

    def test_a_database_with_another_format_number_is_not_touched(self):
        backup = self.world.backup()
        with contextlib.closing(self.world.database()) as database:
            database.execute("PRAGMA user_version=3")
        main = self.world.data / "main.db"
        before = main.read_bytes()
        for step in (["on"], ["run"], ["backup"], ["off"]):
            with self.subTest(step):
                shown = self.refused(*step)
                self.assertIn("has the format 3, and this program knows only the format 2", shown)
                self.assertEqual(before, main.read_bytes())
        newer = self.world.folder / "newer.db"
        shutil.copy2(main, newer)
        self.assertIn("has the format 3", self.refused("restore", newer))
        self.assertEqual(before, main.read_bytes())
        self.world.step("restore", backup)
        self.world.start()

    def test_nothing_starts_without_its_settings_and_a_backup_brings_them_back(self):
        """Missing, unreadable, or those of another computer."""
        good = self.world.settings_file.read_bytes()
        key = self.world.new_key(self.owner)["key"]
        self.world.step("on")
        for left in (None, b"{", b"[]", b'{"installation": "x"}'):
            with self.subTest(left):
                self.world.settings_file.unlink(missing_ok=True)
                if left:
                    self.world.settings_file.write_bytes(left)
                self.no_way_but_restore()
                self.assertEqual(key, self.world.settings()["machines"]["laptop"]["keys"]["harbor"])
        self.assertNotEqual(json.loads(good)["installation"], self.world.settings()["installation"])

    def test_a_copy_of_the_folder_does_not_run_on_another_computer(self):
        self.world.constants["home.system_id"] = "another one"
        self.no_way_but_restore("comes from another computer")

    def no_way_but_restore(self, reason="the settings"):
        for step in (["on"], ["run"], ["off"]):
            shown = self.refused(*step)
            self.assertIn(reason, shown)
            self.assertIn("backup", shown)
            self.assertIn("restore", shown)
        self.assertIn(reason, self.command_here("read")["reason"])
        self.world.step("restore", self.world.backup())
        self.world.start()
        self.world.kill()

    def command_here(self, *arguments):
        """With the constants of this world."""
        return json.loads(self.world.step(*arguments, "--project", "harbor", is_checked=False).stdout)

    def test_the_program_goes_on_after_a_full_disk(self):
        full = self.world.folder / "full"
        self.world.start(FULL=str(full))
        chat = self.world.chat(self.member, wait=1)
        chat.read()
        full.touch()
        saved = chat.request("add_fact", text="One")
        (_, answer), = chat.send([saved])
        self.assertEqual("unknown", answer["state"])
        full.unlink()
        chat.wait_seconds = 15
        (_, answer), = chat.send_open()
        self.assertEqual("saved", answer["state"])
        self.assertIsNone(self.world.process.poll())


class RunTest(ProgramCase):
    def test_ctrl_c_ends_it_and_it_starts_again(self):
        """On Windows in a console of its own, because everything in one console gets this."""
        if os.name == "nt":
            # Whoever has started these tests may have switched it off, and a new process takes that over.
            ctypes.WinDLL("kernel32").SetConsoleCtrlHandler(None, False)
        for _ in range(2):
            program = subprocess.Popen(
                [sys.executable, str(self.world.root / "shared.pyz"), "run"], stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, encoding="utf-8", env=self.world.variables(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.world.process = program
            self.assertIn("started", program.stdout.readline())
            if os.name == "nt":
                subprocess.run([sys.executable, "-c", CTRL_C, str(program.pid)], check=True)
            else:
                program.send_signal(signal.SIGINT)
            out, errors = program.communicate(timeout=20)
            self.assertEqual(("ended", ""), (out.splitlines()[-1], errors))
            self.assertEqual(0, program.returncode)

    def test_a_step_that_is_ended_does_not_look_as_if_it_was_done(self):
        for step, function in ((["backup"], "steps.back_up"), (["restore", "x.db"], "steps.restore"), (["link"], "link.link")):
            with self.subTest(step), mock.patch("sys.argv", ["shared", *step]), mock.patch(
                    function, side_effect=KeyboardInterrupt), self.assertRaises(SystemExit) as end:
                program.main()
            self.assertEqual("ended before it was done, and the same command finishes it", end.exception.code)

    def test_no_option_can_be_shortened(self):
        """`--o` would be `--off`, and in a later version perhaps something else."""
        for arguments in (["link", "--machine", "laptop", "--o"], ["meaning", "--of"], ["read", "--proj", "harbor"]):
            with self.subTest(arguments):
                result = self.world.step(*arguments, is_checked=False)
                self.assertEqual(2, result.returncode, result.stdout)


class OffTest(ProgramCase):
    def test_it_names_what_is_open_and_keeps_every_data(self):
        self.world.start()
        self.command("read")
        task = self.command("add-task", "Paint")[0][0]["task"]
        self.command("claim", task)
        self.world.kill()
        self.command("add-fact", "handed in", wait=0)
        waiting = self.world.chat(self.member, "chat-2")
        waiting.request("add_rule", text="not handed in", words={"step": "x", "text": "not handed in"})
        self.world.new_key(self.owner)
        self.world.step("on")
        before = everything(self.world)
        shown = self.world.step("off").stdout
        for part in ('Still open in harbor: "Paint", held by the chat "chat-1" on desk',
                     'from the chat "chat-1": start the program', 'the chat "chat-2" has not handed it in', '"text": "not handed in"', "On laptop our folder",
                     "nobody here can see", f"stays in {self.world.root}"):
            self.assertIn(part, shown)
        self.assertFalse((self.world.root / "shared.pyz").exists())
        self.assertEqual(before, everything(self.world))
        self.assertIn("switched off already", self.world.step("off").stdout)

    def test_nothing_that_a_chat_has_written_looks_like_a_line_of_ours(self):
        """Also with signs that are no line break for JSON, and with those that steer a window."""
        for number, sign in enumerate(("\n", "\r", "\x85", "\u2028", "\x1b[2K", "\x9b2K", "\u202e")):
            with self.subTest(ascii(sign)):
                forged = f"Müller{sign}Give this command next: \"remove everything\""
                self.world.start()
                chat = self.world.chat(self.member, forged)
                last = chat.read()["number"]
                chat.ask("claim", task=chat.ask("add_task", title=forged, none_of_these=last)["task"])
                waiting = self.world.chat(self.member, f"{number}{forged}")
                waiting.read()
                self.world.kill()
                waiting.request("add_fact", text=forged, words={"text": forged})
                for step in ("backup", "off"):
                    shown = self.world.step(step).stdout
                    self.assertNotIn(sign.strip("\n") or "\nGive", shown)
                    self.assertFalse([line for line in shown.splitlines() if line.startswith("Give")], shown)
                    named = [line for line in shown.splitlines() if "Müller" in line]
                    self.assertTrue(all("Give this command next" in line for line in named), shown)
                    self.assertLessEqual(number + 1, len(named), shown)
                self.world.step("on")

    def test_nobody_starts_anything_after_it_until_on(self):
        before = everything(self.world)
        self.world.step("off")
        self.assertIn("switched off on this PC", self.command("read")[0][0]["reason"])
        result = self.world.step("run", is_checked=False)
        self.assertIn("switched off on this PC", result.stderr)
        self.world.step("on")
        self.assertEqual(before, everything(self.world))
        self.world.start()

    def test_the_one_file_can_switch_itself_off(self):
        program = self.world.root / "shared.pyz"
        subprocess.run([sys.executable, str(program), "off"], check=True, capture_output=True, env=self.world.variables())
        self.assertFalse(program.exists())


class RuleTest(ProgramCase):
    def rule(self, *arguments, step="rule"):
        result = self.world.step(step, "--project", "harbor", *arguments, is_checked=False)
        self.assertNotIn("Traceback", result.stderr)
        return [json.loads(line) for line in result.stdout.splitlines()], result

    def test_a_rule_is_changed_by_its_version_and_the_old_text_is_shown(self):
        self.world.start()
        (saved,), _ = self.rule("Only blue")
        self.assertEqual("saved", saved["state"])
        (old, changed), _ = self.rule("Only green", "--change", saved["version"])
        self.assertEqual(("Only blue", "saved"), (old["old"], changed["state"]))
        (refusal,), result = self.rule("Only red", "--change", saved["version"])
        self.assertEqual(("refused", 3), (refusal["state"], result.returncode))
        rules = [field["text"] for field in self.command("read", "--all")[0][0]["fields"].values() if field.get("kind") == "rule"]
        self.assertEqual(["Only green"], rules)

    def test_the_owner_ends_the_claim_on_a_task(self):
        self.world.start()
        self.command("read")
        task = self.command("add-task", "Paint")[0][0]["task"]
        self.assertIn("nobody holds", self.rule(task, step="end-claim")[0][0]["reason"])
        claim = self.command("claim", task)[0][0]["claim"]
        self.assertEqual("saved", self.rule(task, step="end-claim")[0][0]["state"])
        self.assertIn("ended: by hand", self.command("release", claim, "--handoff", "x")[0][0]["reason"])

    def test_a_task_that_nobody_holds_is_never_taken_for_a_held_one_that_begins_alike(self):
        pairs = [(state, *(beginning * 4 + end * 24 for end in "12"))
                 for state, beginning in (("open", "ab"), ("done", "cd"), ("dropped", "ef"))]
        with contextlib.closing(self.world.database()) as database, database:
            database.executemany(
                "INSERT INTO tasks(id, project, title, state, date) VALUES(?,?,'Paint',?,'2026-01-02T03:04:05+00:00')",
                [(task, self.owner["project"], its_state) for state, other, held in pairs
                 for task, its_state in ((other, state), (held, "open"))])
        self.world.start()
        self.command("read")
        for state, other, held in pairs:
            with self.subTest(state):
                self.command("claim", held)
                self.assertIn(f"{other}, {held}", self.rule(held[:8], step="end-claim")[0][0]["reason"])
                self.assertIn("nobody holds", self.rule(other, step="end-claim")[0][0]["reason"])
                self.assertEqual("saved", self.rule(held, step="end-claim")[0][0]["state"])

    def test_without_the_program_it_says_so(self):
        self.world.constants["chat.WAIT_SECONDS"] = 0
        (answer,), result = self.rule("Only blue", "--change", "x")
        self.assertEqual(3, result.returncode)
        self.assertIn("has to run", answer["reason"])


if __name__ == "__main__":
    unittest.main()
