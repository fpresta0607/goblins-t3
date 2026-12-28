"""The start at sign-in on a Mac: who starts the program, who ends it, and what is left of it."""

import contextlib
import json
import os
import plistlib
import random
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from shared_launchd import Mac
from shared_steps import kills
from shared_world import PYTHON, RUN, SHARED, World, words_for
from test_shared_owner import FIRST

import files
import pack
import service
from files import Refusal
from home import AtWork, Home

RUNS = "The program runs, and this Mac starts it at each sign-in."


class MacCase(unittest.TestCase):
    options = {}

    def setUp(self):
        self.world = World(**self.options)
        self.addCleanup(self.world.close)
        self.mac = Mac(self.world)
        self.addCleanup(self.mac.close)

    def switch_on(self):
        return self.world.step(*FIRST, "--at-sign-in")

    def refused(self, *arguments):
        result = self.world.step(*arguments, is_checked=False)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def assert_runs(self):
        self.world.wait_for(self.mac.program)
        self.world.wait_for(self.world.answers)

    def assert_nothing_is_left(self):
        self.assertFalse(self.mac.is_loaded())
        self.assertFalse(self.mac.start_file.exists())
        self.assertIsNone(self.mac.program())
        self.assertEqual([], list(self.world.data.glob("start.log*")))


class ChoiceTest(MacCase):
    def test_one_word_of_on_and_the_mac_starts_the_program(self):
        self.world.more_variables = {"T3CODE_AGENT_SCOPE_UNIT": "x", "T3CODE_THREAD_ID": "y"}
        self.assertIn(RUNS, self.switch_on().stdout)
        self.assert_runs()
        self.assertTrue(json.loads((self.world.root / "chosen.json").read_text(encoding="utf-8"))["at_sign_in"])
        self.assertIn("this Mac has started it", self.world.report())
        self.assertNotIn("T3CODE", (self.mac.folder / "variables.json").read_text(encoding="utf-8"))

    def test_the_start_file_says_what_it_has_to_and_nobody_else_can_write_it(self):
        self.switch_on()
        log = str(self.world.data / "start.log")
        self.assertEqual({
            "Label": "goblins-shared", "ProgramArguments": [
                PYTHON, "-I", str(self.world.root / "shared.pyz"), "run", "--at-sign-in"],
            "KeepAlive": {"SuccessfulExit": False}, "ProcessType": "Interactive", "StandardOutPath": log,
            "StandardErrorPath": log, "EnvironmentVariables": self.world.constants["service.VARIABLES"],
        }, plistlib.loads(self.mac.start_file.read_bytes()))
        if os.name != "nt":
            self.assertEqual(0, self.mac.start_file.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH))
        self.assertNotIn("EnvironmentVariables", service.content(Home(), sys.executable))

    def test_the_command_in_the_start_file_works_as_it_stands(self):
        self.mac.set(constants=None)
        self.assertIn(RUNS, self.switch_on().stdout)
        self.assert_runs()

    def test_elsewhere_it_is_refused_and_nothing_is_written(self):
        self.world.constants["service.IS_MAC"] = False
        self.assertIn("only a Mac", self.refused(*FIRST, "--at-sign-in"))
        self.assertEqual([], list(self.world.user.iterdir()))

    def test_without_the_choice_a_mac_starts_nothing_and_names_both_ways(self):
        shown = self.world.step(*FIRST).stdout
        self.assertIn("in a window of its own", shown)
        self.assertIn("on --at-sign-in", shown)
        self.assertFalse(self.mac.is_loaded() or self.mac.start_file.exists())

    def test_an_update_switches_nothing_on_and_the_choice_stays(self):
        self.world.step(*FIRST)
        self.world.step("on")
        self.assertFalse(self.mac.is_loaded())
        self.world.step("on", "--at-sign-in")
        first = self.mac.program()
        (self.world.root / "shared.pyz").write_bytes(b"an older one")
        self.assertIn(RUNS, self.world.step("on").stdout)
        self.assert_runs()
        self.assertNotEqual(first, self.mac.program())
        self.assertEqual(pack.HOME_PROGRAM, (self.world.root / "shared.pyz").read_bytes())

    def test_on_names_the_python_that_gives_it_and_other_steps_leave_it(self):
        self.switch_on()
        entry = plistlib.loads(self.mac.start_file.read_bytes())
        entry["ProgramArguments"][0] = "/gone/python3"
        self.mac.start_file.write_bytes(plistlib.dumps(entry))
        self.assertEqual("/gone/python3", self.trouble_names())
        self.world.step("on")
        self.assertEqual(PYTHON, plistlib.loads(self.mac.start_file.read_bytes())["ProgramArguments"][0])
        self.assert_runs()

    def trouble_names(self):
        with mock.patch.object(service, "start_file", lambda: self.mac.start_file), mock.patch.object(
                service, "VARIABLES", self.world.constants["service.VARIABLES"]), mock.patch.object(
                Path, "home", lambda: self.world.user):
            self.assertIn("names a Python that is not there", service.trouble(Home()))
            return service.python_in_file(Home())


class StartTest(MacCase):
    def test_it_comes_back_after_a_hard_kill(self):
        self.switch_on()
        first = self.mac.program()
        os.kill(first, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.world.wait_for(lambda: self.mac.program() not in (None, first))
        self.assert_runs()

    def test_the_stand_in_ends_also_when_the_entry_is_gone_before_it_was_up(self):
        """This is about the tests themselves: otherwise everything that waits for its end waits a minute and fails."""
        self.switch_on()
        for step in ("bootout", "bootstrap", "bootout"):
            words = ["gui/501", str(self.mac.start_file)] if step == "bootstrap" else ["gui/501/goblins-shared"]
            self.assertEqual(0, self.mac.give(step, *words))
            if step == "bootout":
                self.world.wait_for(lambda: not (self.mac.folder / "is_serving").exists(), 20)

    def test_beside_a_window_it_waits_and_takes_over_when_that_one_is_gone(self):
        self.switch_on()
        self.assertEqual(0, self.mac.give("bootout", "gui/501/goblins-shared"))
        self.world.wait_for(lambda: self.mac.program() is None)
        self.world.start()
        # The next sign-in.
        self.world.wait_for(lambda: self.mac.give("bootstrap", "gui/501", str(self.mac.start_file)) == 0)
        self.world.wait_for(self.mac.program)
        self.assertIn("the program is running", self.refused("on"))
        self.assertIsNone(self.world.process.poll())
        self.world.kill()
        self.assert_runs()

    def test_an_old_program_that_waited_never_serves_after_an_update(self):
        self.switch_on()
        self.assertEqual(0, self.mac.give("bootout", "gui/501/goblins-shared"))
        self.world.wait_for(lambda: self.mac.program() is None)
        with files.lock(self.world.data / "lock", 5):
            self.world.wait_for(lambda: self.mac.give("bootstrap", "gui/501", str(self.mac.start_file)) == 0)
            self.world.wait_for(lambda: self.log().count("starts the program") == 2)
            old, starts = self.mac.program(), self.mac.starts()
            (self.world.root / "shared.pyz").write_bytes(
                pack.pack({**pack.SOURCES, "page.md": b"Another version\n" + pack.SOURCES["page.md"]}))
        self.world.wait_for(lambda: self.mac.starts() > starts)
        self.assertNotEqual(old, self.mac.program())
        self.assertIn("another version of the program was put in its place", self.log())
        self.assert_runs()
        self.assertEqual(2, self.world.report().count("this Mac has started it"))

    def test_after_a_refusal_it_comes_back_by_itself_as_soon_as_the_reason_is_gone(self):
        self.refuse_for(1)
        good = self.world.settings_file.read_bytes()
        self.world.settings_file.write_text("{", encoding="utf-8")
        starts = self.mac.starts()
        os.kill(self.mac.program(), signal.SIGTERM)
        self.world.wait_for(lambda: self.mac.starts() > starts + 1)
        self.assertIn("settings cannot be read", self.log())
        self.world.settings_file.write_bytes(good)
        self.assert_runs()

    def test_a_refusal_while_a_step_is_at_work_does_not_keep_it_off_afterwards(self):
        self.refuse_for(8)
        backup = self.world.backup()
        self.world.settings_file.write_text("{", encoding="utf-8")
        os.kill(self.mac.program(), signal.SIGTERM)
        self.world.wait_for(lambda: "settings cannot be read" in self.log())
        # While it refuses it holds no lock, so the step that settles it goes through.
        self.assertIn(RUNS, self.world.step("restore", backup).stdout)
        self.assert_runs()

    def refuse_for(self, seconds):
        self.mac.set(constants={**self.world.constants, "service.REFUSED_SECONDS": seconds})
        self.switch_on()

    def log(self):
        with contextlib.suppress(FileNotFoundError):
            return (self.world.data / "start.log").read_text(encoding="utf-8")
        return ""

    def test_an_end_that_takes_its_time_and_a_start_that_is_refused_at_first_are_waited_for(self):
        self.switch_on()
        self.mac.set(slow_end=1.5)
        (self.mac.folder / "refusals").write_text("3", encoding="utf-8")
        entry = plistlib.loads(self.mac.start_file.read_bytes())
        entry["ProgramArguments"][0] = "/gone/python3"
        self.mac.start_file.write_bytes(plistlib.dumps(entry))
        self.assertIn(RUNS, self.world.step("on").stdout)
        self.assert_runs()

    def test_without_anybody_at_the_screen_it_says_that_the_next_sign_in_starts_it(self):
        (self.mac.folder / "is_away").touch()
        self.world.constants["service.AGAIN_SECONDS"] = 1
        shown = self.refused(*FIRST, "--at-sign-in")
        self.assertIn("nobody is signed in at its screen", shown)
        self.assertIn("Shared work is switched on", shown)
        self.assertTrue(self.mac.start_file.exists())

    def test_a_start_that_fails_shows_its_last_words_and_names_the_check(self):
        self.world.constants["service.START_SECONDS"] = 5
        self.mac.set(constants={**self.world.constants, "home.system_id": "another computer"})
        shown = self.refused(*FIRST, "--at-sign-in")
        self.assertIn("comes from another computer", shown)
        self.assertRegex(shown, r"This looks at every part:\n.* check")

    def test_what_the_start_says_does_not_grow_without_end(self):
        self.switch_on()
        self.assertNotIn("backup saved", self.said_after_a_backup())
        log = self.world.data / "start.log"
        self.mac.set(pause=0, constants={**self.world.constants, "service.LONGEST_LOG": 2000, "sync.IDLE_SECONDS": "no number"})
        os.kill(self.mac.program(), signal.SIGTERM)
        longest = 0

        def has_failed_often():
            nonlocal longest
            longest = max(longest, log.stat().st_size)
            return self.mac.starts() > 12

        self.world.wait_for(has_failed_often)
        self.assertGreater(longest, 500)
        self.assertLess(longest, 4000)

    def said_after_a_backup(self):
        self.world.backup()
        self.assertIn("backup saved", self.world.report())
        return (self.world.data / "start.log").read_text(encoding="utf-8")


    def test_a_backup_that_takes_long_does_not_keep_the_program_off(self):
        self.switch_on()
        self.assertEqual(0, self.mac.give("bootout", "gui/501/goblins-shared"))
        self.world.wait_for(lambda: self.mac.program() is None)
        script = (f"import sys, time; sys.path.insert(0, {str(SHARED)!r}); import backup, program\nsave = backup.save\n"
                  "def slowly(*given):\n    print('begins', flush=True)\n    time.sleep(12)\n    return save(*given)\n"
                  "backup.save = slowly\nprogram.main()")
        with subprocess.Popen([PYTHON, "-c", script, "backup"], stdout=subprocess.PIPE, encoding="utf-8",
                              env=self.world.variables()) as slow:
            self.assertEqual("begins", slow.stdout.readline().strip())
            self.world.wait_for(lambda: self.mac.give("bootstrap", "gui/501", str(self.mac.start_file)) == 0)
            self.assertIn("Saved:", slow.stdout.read())
        self.assertEqual(0, slow.returncode)
        self.assert_runs()


class StepsTest(MacCase):
    options = {"is_linked": True}

    def test_each_step_that_needs_it_stopped_ends_it_and_starts_it_again(self):
        self.switch_on()
        backup = self.world.backup()
        self.world.link.set("open")
        for step in (["on"], [*FIRST[:2], "castle", *FIRST[3:]], ["meaning", "--off"], ["restore", backup],
                     ["link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor"],
                     ["link", "--machine", "laptop", "--off"]):
            with self.subTest(step):
                before = self.mac.program()
                self.assertIn(RUNS, self.world.step(*step).stdout)
                self.assertNotEqual(before, self.mac.program())
                self.assert_runs()

    def test_each_step_brings_back_a_start_file_that_somebody_has_deleted(self):
        self.switch_on()
        backup = self.world.backup()
        self.world.link.set("open")
        for step in (["meaning", "--off"], ["restore", backup],
                     ["link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor"]):
            for has_entry in (True, False):
                with self.subTest(step, has_entry=has_entry):
                    self.mac.start_file.unlink()
                    if not has_entry:
                        self.mac.close()
                    self.assertIn(RUNS, self.world.step(*step).stdout)
                    self.assertTrue(self.mac.start_file.exists())
                    self.assert_runs()

    def test_after_a_step_that_fails_it_runs_too(self):
        self.switch_on()
        broken = self.world.folder / "broken.db"
        broken.write_bytes(self.world.backup().read_bytes()[:-5000])
        self.world.link.folder.mkdir(parents=True, exist_ok=True)
        self.world.link.set("cut")
        for step in (["on", "--project", "harbor", "--person", "Ben", "--machine", "desk"], ["restore", broken],
                     ["link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor"]):
            with self.subTest(step):
                self.refused(*step)
                self.assert_runs()

    def test_on_finishes_a_step_after_which_the_program_did_not_start(self):
        """The same step again would set aside what the chats have saved in between, or find nothing left to do."""
        self.switch_on()
        self.world.link.set("open")
        self.world.step("link", "--machine", "laptop", "--ssh", "laptop", "--project", "harbor")
        self.world.constants["service.AGAIN_SECONDS"] = 1
        backup = self.world.backup()
        chat = self.world.chat({"folder": self.world.data / "keys" / dict(self.world.key_files("harbor"))["member"]})
        chat.read_all()
        for step in ["restore", backup], ["meaning", "--off"], ["link", "--machine", "laptop", "--off"]:
            with self.subTest(step):
                self.mac.give("bootout", "gui/501/goblins-shared")
                self.world.wait_for(lambda: not self.mac.program() and not (self.mac.folder / "is_serving").exists())
                (self.mac.folder / "is_away").touch()
                last = self.refused(*step).splitlines()[-1]
                (self.mac.folder / "is_away").unlink()
                self.world.step("on")
                fact = chat.ask("add_fact", text=f"Saved after {step[0]}")["item"]
                self.assertIn(RUNS, self.world.step(*words_for(last)).stdout)
                self.assertIn(f"fact:{fact}", chat.read_all()["fields"])

    def test_after_a_move_of_the_whole_home_restore_says_that_the_choices_came_along(self):
        """Apple's assistant for a new Mac brings all of it."""
        comes_along = "has come along"
        claude = self.world.user / ".claude"
        claude.mkdir()
        self.world.step(*FIRST, "--at-sign-in", "--claude", claude)
        backup = self.world.backup()
        self.assertNotIn(comes_along, self.world.step("restore", backup).stdout)
        self.mac.close()
        self.world.constants["home.system_id"] = "the new Mac"
        self.mac.set(constants=self.world.constants)
        shown = self.world.step("restore", backup).stdout
        self.assertRegex(shown, rf"(?s){comes_along}.*\n.* on\n.*\n.* off\n.*{RUNS}")
        # Now they are those of this computer, and the backup is still from the other one.
        self.assertNotIn(comes_along, self.world.step("restore", backup).stdout)
        for text in ("{", json.dumps({"folders": {}, "claude": [], "codex": [], "at_sign_in": False})):
            (self.world.root / "chosen.json").write_text(text, encoding="utf-8")
            self.world.constants["home.system_id"] += " again"
            self.assertNotIn(comes_along, self.world.step("restore", backup).stdout)

    def test_a_program_in_a_window_is_never_ended(self):
        self.world.step(*FIRST)
        self.world.start()
        backup = self.world.backup()
        for step in (["on", "--at-sign-in"], ["restore", backup], ["meaning", "--off"], ["off"]):
            with self.subTest(step):
                self.assertIn("the program is running", self.refused(*step))
                self.assertIsNone(self.world.process.poll())
        self.assertFalse(self.mac.is_loaded())

    def test_the_steps_that_need_it_running_leave_it_alone(self):
        self.switch_on()
        before = self.mac.program()
        for step in (["backup"], ["link"], ["rule", "--project", "harbor", "Only blue"]):
            self.world.step(*step)
        self.assertEqual(before, self.mac.program())

    def test_another_home_of_the_same_user_never_touches_it(self):
        """Such as the invented one of `check --first-run`: the entry has the same name for both."""
        self.switch_on()
        before = self.mac.program()
        other = World()
        self.addCleanup(other.close)
        other.constants = self.world.constants
        for step in (FIRST, ["on"], ["meaning", "--off"], ["off"]):
            other.step(*step)
        self.assertEqual(before, self.mac.program())
        self.assertTrue(self.mac.start_file.exists())


class OffTest(MacCase):
    def test_nothing_of_it_is_left_and_the_notes_stay(self):
        self.switch_on()
        shown = self.world.step("off").stdout
        self.assertNotIn(RUNS, shown)
        self.assert_nothing_is_left()
        self.assertFalse((self.world.root / "chosen.json").exists())
        self.assertTrue((self.world.data / "main.db").exists())
        self.world.step("on")
        self.assert_nothing_is_left()

    def test_damaged_settings_do_not_keep_it(self):
        self.switch_on()
        self.world.settings_file.write_text("{", encoding="utf-8")
        self.assertIn("settings cannot be read", self.refused("off"))
        self.assertFalse(self.mac.start_file.exists() or self.mac.is_loaded())

    def test_it_goes_also_when_somebody_has_deleted_the_program_or_the_whole_folder(self):
        for is_all in (False, True):
            with self.subTest(is_all=is_all):
                self.switch_on()
                # Windows deletes nothing that a program has open.
                self.mac.give("kill", "SIGKILL", "gui/501/goblins-shared")
                self.world.wait_for(lambda: self.delete(is_all))
                self.assertIn("This Mac does not start the program any more", self.world.step("off").stdout)
                self.assert_nothing_is_left()

    def delete(self, is_all):
        if is_all:
            shutil.rmtree(self.world.root, ignore_errors=True)
            return not self.world.root.exists()
        (self.world.root / "shared.pyz").unlink(missing_ok=True)
        return True

    def test_a_start_file_that_was_never_finished_goes_too(self):
        """The disk was full while it was written."""
        folder = self.mac.start_file.parent
        folder.mkdir(parents=True)
        (folder / "another.plist").write_bytes(b"x")
        chosen = self.world.root / "chosen.json"
        for spoil in (lambda: None, lambda: chosen.unlink(missing_ok=True), lambda: chosen.write_bytes(b"{"),
                      lambda: shutil.rmtree(self.world.root)):
            self.world.step(*FIRST, "--claude", self.world.user)
            # It asks the Mac first, and in this process that must not be the real one.
            with mock.patch.dict(os.environ, self.world.variables()), mock.patch.multiple(
                    service, LAUNCHCTL=self.world.constants["service.LAUNCHCTL"], domain=lambda: "gui/501"), mock.patch.object(
                    files, "wait_for_drive", side_effect=OSError(28, "No space left")), self.assertRaisesRegex(
                    Refusal, "could not be written: .*No space left"):
                service.lay_file(Home())
            self.assertEqual(2, len(list(folder.iterdir())))
            spoil()
            self.world.step("off")
            self.assertEqual([folder / "another.plist"], list(folder.iterdir()))

    @contextlib.contextmanager
    def as_a_mac(self, **meanwhile):
        """In this process, which must not reach the real one."""
        constants = {name.removeprefix("service."): value for name, value in self.world.constants.items()
                     if name.startswith("service.")}
        with mock.patch.dict(os.environ, self.world.variables()), mock.patch.multiple(
                service, **{**constants, "domain": lambda: "gui/501", "START_SECONDS": 1, **meanwhile}):
            yield

    def test_after_a_whole_off_an_on_that_has_read_the_choice_before_writes_nothing(self):
        """Not even for a moment, because a kill in that moment would leave it for good."""
        self.switch_on()
        self.world.step("off")
        with self.as_a_mac(write_file=mock.Mock()):
            self.assertIn("`off` at the same moment", service.start(Home(), False))
            service.write_file.assert_not_called()
        self.assert_nothing_is_left()

    def test_an_off_waits_until_an_on_has_given_the_mac_its_entry(self):
        self.switch_on()
        load = service.load
        for is_deleted in (False, True):
            with self.subTest(is_deleted=is_deleted):
                self.mac.close()
                if is_deleted:
                    self.mac.start_file.unlink()

                def load_beside_off():
                    self.off = subprocess.Popen([PYTHON, str(RUN), str(self.world.program), "off"], env=self.world.variables(),
                                                stdout=subprocess.DEVNULL)
                    with self.assertRaises(subprocess.TimeoutExpired):
                        self.off.wait(2)
                    self.assertTrue(self.mac.start_file.exists())
                    return load()

                with self.as_a_mac(load=load_beside_off):
                    service.start(Home(), False)
                self.assertEqual(0, self.off.wait(60))
                self.assert_nothing_is_left()
                self.world.step("on", "--at-sign-in")

    def test_a_program_that_another_step_starts_after_two_kills_is_killed_too(self):
        """Such as an `off` beside an `on`: the first kills find no program, and then it is faster than the step."""
        self.switch_on()
        ask, kills = service.ask_mac, []

        def ask_too_early(*words):
            if words[0] == "kill":
                kills.append(words)
            return ask(*words) if words[0] != "kill" or len(kills) > 2 else None

        with self.as_a_mac(ask_mac=ask_too_early), service.taken(Home()):
            self.assertEqual(3, len(kills))
        self.assert_runs()

    def test_an_off_that_waits_in_vain_for_another_step_has_taken_nothing_out(self):
        self.world.step(*FIRST, "--at-sign-in", "--claude", self.world.user)
        files_of_ours = [self.mac.start_file, self.world.user / "settings.json",
                         *(self.world.root / name for name in ("chosen.json", "for-new-chats.json", "shared.pyz"))]
        files_of_ours = {file: file.read_bytes() for file in files_of_ours if file.exists()}
        self.assertGreater(len(files_of_ours), 3)
        self.mac.give("kill", "SIGKILL", "gui/501/goblins-shared")
        with files.lock(self.world.data / "lock", 5):
            self.assertIn("another step is", self.refused("off"))
        self.assertEqual(files_of_ours, {file: file.read_bytes() for file in files_of_ours})
        self.assertTrue(self.mac.is_loaded())
        self.assert_runs()

    def test_an_entry_that_the_mac_has_taken_after_the_first_look_of_off_goes_too(self):
        """An `on` may be killed while the Mac still works on what it asked for."""
        look, load = service.python_in_file, service.load

        def given_after_the_first_look(home):
            self.assertIsNone(load())
            return look(home)

        self.switch_on()
        self.mac.close()
        with self.as_a_mac(python_in_file=given_after_the_first_look):
            self.assertIn("any more", service.remove(Home()))
        self.assertFalse(self.mac.is_loaded() or self.mac.start_file.exists())

    def test_a_start_file_that_somebody_has_changed_is_named_and_stays(self):
        self.switch_on()
        entry = {**plistlib.loads(self.mac.start_file.read_bytes()), "Nice": 5}
        for changed in (plistlib.dumps(entry), b"<plist><dict>", b"", plistlib.dumps([1]),
                        b"<plist><date>x</date></plist>"):
            with self.subTest(changed[-60:]):
                self.mac.start_file.write_bytes(changed)
                # The Mac takes the first one. The broken ones it never takes, however long the step tries.
                if b"Nice" not in changed:
                    self.world.constants["service.AGAIN_SECONDS"] = 1
                self.assertIn(f"has changed the start file {self.mac.start_file}", self.refused("on"))
                self.world.constants.pop("service.AGAIN_SECONDS", None)
                self.assertIn(f"{self.mac.start_file} stays, because", self.world.step("off").stdout)
                self.assertEqual(changed, self.mac.start_file.read_bytes())
                self.assertFalse(self.mac.is_loaded())
                self.mac.start_file.unlink()
                self.world.step("on", "--at-sign-in")

    def test_a_start_file_that_cannot_be_written_is_named_and_the_one_before_runs(self):
        self.switch_on()
        # The same Python under another name.
        before = os.path.join(os.path.dirname(PYTHON), ".", os.path.basename(PYTHON))
        enter_python(self.mac, before)
        blocked = self.mac.start_file.with_name("goblins-shared.plist.part")
        blocked.mkdir()
        shown = self.refused("on")
        self.assertEqual(1, shown.count(f"the start file {self.mac.start_file} could not be written"), shown)
        self.assertIn("this does what is left", shown)
        self.assertEqual(before, plistlib.loads(self.mac.start_file.read_bytes())["ProgramArguments"][0])
        self.assert_runs()
        self.mac.start_file.unlink()
        self.assertEqual(1, self.refused("on").count("could not be written"))
        blocked.rmdir()
        self.assertIn(RUNS, self.world.step("on").stdout)

    def test_a_start_file_that_somebody_has_changed_still_runs_after_a_step(self):
        self.switch_on()
        entry = {**plistlib.loads(self.mac.start_file.read_bytes()), "Nice": 5}
        self.mac.start_file.write_bytes(plistlib.dumps(entry))
        self.refused("on")
        self.assert_runs()


def enter_python(mac, python):
    """The Mac has an entry with this one, and it stands in the start file too."""
    assert mac.give("bootout", "gui/501/goblins-shared") == 0
    mac.world.wait_for(lambda: not (mac.folder / "is_serving").exists())
    entry = plistlib.loads(mac.start_file.read_bytes())
    entry["ProgramArguments"][0] = python
    mac.start_file.write_bytes(plistlib.dumps(entry))
    assert mac.give("bootstrap", "gui/501", str(mac.start_file)) == 0


class KilledTest(unittest.TestCase):
    def kill(self, *step, before, after):
        def kill_at(number):
            world = World()
            mac = Mac(world)
            try:
                for one in before:
                    world.step(*one)
                is_through = world.step_killed_at(number, *step)
                world.step(*step)
                after(world, mac)
            finally:
                mac.close()
                world.close()
            return is_through

        return kills(kill_at, every=2)

    def test_the_same_command_finishes_a_choice_that_was_killed(self):
        def runs(world, mac):
            self.assertTrue(mac.program())
            self.assertTrue(world.answers())

        self.assertGreater(self.kill(*FIRST, "--at-sign-in", before=(), after=runs), 10)

    def test_after_a_kill_the_same_command_brings_another_python_into_the_mac_too(self):
        """The one before is gone, as after an update of Python by hand, and the Mac still has the entry with it."""
        def kill_at(number):
            world = World()
            mac = Mac(world)
            try:
                world.step(*FIRST, "--at-sign-in")
                enter_python(mac, "/gone/python3")
                is_through = world.step_killed_at(number, "on")
                done = world.step("on", is_checked=False)
                last = (world.folder / "steps.txt").read_text(encoding="utf-8").splitlines()[-1]
                self.assertEqual(0, done.returncode, f"{last}\n{done.stdout}{done.stderr}")
                for entry in (plistlib.loads(mac.start_file.read_bytes()),
                              json.loads((mac.folder / "loaded.json").read_text(encoding="utf-8"))):
                    self.assertEqual(PYTHON, entry["ProgramArguments"][0], last)
                self.assertTrue(mac.program() and world.answers(), last)
            finally:
                mac.close()
                world.close()
            return is_through

        self.assertGreater(kills(kill_at), 10)

    def test_the_same_command_finishes_an_off_that_was_killed(self):
        def is_gone(world, mac):
            self.assertFalse(mac.is_loaded() or mac.start_file.exists() or mac.program())
            self.assertFalse((world.root / "chosen.json").exists() or (world.root / "shared.pyz").exists())

        self.assertGreaterEqual(self.kill("off", before=((*FIRST, "--at-sign-in"),), after=is_gone), 2)

    def test_a_step_that_is_killed_hard_lets_the_program_go_on(self):
        """Nothing after the kill has to run for it: the system frees the lock."""
        def goes_on(number):
            world = World()
            mac = Mac(world)
            try:
                world.step(*FIRST, "--at-sign-in")
                backup = world.backup()
                is_through = world.step_killed_at(number, *(["on"] if number % 2 else ["restore", backup]))
                if world.settings().get("is_restoring"):
                    world.step("restore", backup)
                world.wait_for(mac.program)
                world.wait_for(world.answers)
            finally:
                mac.close()
                world.close()
            return is_through and number % 2 == 0

        self.assertGreater(kills(goes_on, every=3), 3)

    def test_when_the_next_program_was_faster_it_is_killed_once_more(self):
        home, said = Home(), []
        locked = mock.Mock(side_effect=[AtWork("busy"), contextlib.nullcontext()])
        with mock.patch.multiple(service, is_set_up=lambda _: True, ask_mac=lambda *words: said.append(words[:2]),
                                 domain=lambda: "gui/501"), mock.patch.object(home, "locked", locked):
            with service.taken(home):
                self.assertEqual([("kill", "SIGKILL")] * 2, said)

    def test_a_mac_that_does_not_let_the_program_go_stops_the_step(self):
        refused = subprocess.CompletedProcess([], 1, "", "Not permitted")
        with mock.patch.multiple(service, is_loaded=lambda: True, ask_mac=lambda *_: refused, AGAIN_SECONDS=0,
                                 domain=lambda: "gui/501"):
            with self.assertRaisesRegex(Refusal, "does not let the program go: Not permitted"):
                service.take_out()


class OtherWorldsTest(unittest.TestCase):
    def test_a_world_without_a_mac_never_asks_the_real_one(self):
        """`off` gives a kill when it cannot read what was chosen."""
        world = World()
        self.addCleanup(world.close)
        # Most people on a Mac are number 501, and this has to harm nobody even when the real one is asked.
        world.constants |= {"service.IS_MAC": True, "service.domain": "gui/99501"}
        world.step(*FIRST)
        (world.root / "chosen.json").write_text("{", encoding="utf-8")
        world.step("off")


class ManyTest(unittest.TestCase):
    def test_two_never_work_on_the_notes_at_the_same_time(self):
        """The program of the Mac, one in a window and a step beside each other, each started and killed at any moment.
        shared_run.py writes down who has the database open, and whether somebody else has it too."""
        world = World()
        self.addCleanup(world.close)
        watched = world.folder / "watched.txt"
        world.constants["watched"] = str(watched)
        mac = Mac(world)
        self.addCleanup(mac.close)
        world.step(*FIRST, "--at-sign-in")
        member = {"folder": str(world.data / "keys" / dict(world.key_files("harbor"))["member"])}
        begun = time.monotonic()
        chance = random.Random(9)

        def has_everybody_worked():
            seconds = time.monotonic() - begun
            opened = watched.read_text(encoding="utf-8").splitlines()
            return seconds > 70 or seconds > 15 and min(map(opened.count, ("mac", "window", "on"))) > 2

        def windows():
            while not has_everybody_worked():
                window = subprocess.Popen([PYTHON, str(RUN), str(world.program), "run"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, env=world.variables())
                time.sleep(chance.uniform(0.5, 4))
                window.kill()
                window.wait()
                time.sleep(chance.uniform(0, 3))

        def steps():
            while not has_everybody_worked():
                step = subprocess.Popen([PYTHON, str(RUN), str(world.program), "on"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, env=world.variables())
                with contextlib.suppress(subprocess.TimeoutExpired):
                    step.wait(chance.uniform(0.3, 3))
                step.kill()
                step.wait()

        def kills_of_the_mac():
            while not has_everybody_worked():
                time.sleep(chance.uniform(0.5, 3))
                mac.give("kill", "SIGKILL", "gui/501/goblins-shared")

        def notes():
            chat, saved = world.chat(member, wait=40), []
            chat.read()
            while not has_everybody_worked():
                text = f"note {len(saved)}"
                self.assertEqual("saved", chat.ask("add_fact", text=text)["state"])
                saved.append(text)
            return saved

        with ThreadPoolExecutor(4) as pool:
            saved = pool.submit(notes)
            for work in [pool.submit(work) for work in (windows, steps, kills_of_the_mac)]:
                work.result()
            saved = saved.result()
        # Nobody else is there any more, so the one of the Mac goes on by itself.
        world.wait_for(world.answers)
        lines = watched.read_text(encoding="utf-8").splitlines()
        self.assertEqual([], [line for line in lines if line.startswith("both")])
        for who in ("mac", "window", "on"):
            self.assertGreater(lines.count(who), 1, (who, lines))
        world.step("off")
        with contextlib.closing(world.database()) as database:
            texts = [text for text, in database.execute("SELECT text FROM versions") if text.startswith("note ")]
        self.assertEqual(sorted(saved), sorted(texts))
        self.assertGreater(len(saved), 5)

    def test_fifteen_runs_at_once_leave_one_and_the_others_end_well(self):
        world = World()
        self.addCleanup(world.close)
        world.step(*FIRST)
        runs = [subprocess.Popen([PYTHON, str(RUN), str(world.program), "run"], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, encoding="utf-8", env=world.variables()) for _ in range(15)]
        try:
            world.wait_for(lambda: sum(run.poll() is None for run in runs) == 1)
            self.assertTrue(world.answers())
            for run in runs:
                if run.poll() is not None:
                    self.assertEqual(0, run.returncode)
                    self.assertIn("runs already", run.stdout.read())
        finally:
            for run in runs:
                run.kill()
                run.communicate()


@unittest.skipUnless(os.getenv("SHARED_REAL_LAUNCHD") == "1", "SHARED_REAL_LAUNCHD=1 tries the real launchctl of a Mac")
class RealLaunchctlTest(unittest.TestCase):
    """In an invented home and with an entry of its own, which goes again whatever happens."""

    def setUp(self):
        self.assertEqual("darwin", sys.platform)
        self.label = f"goblins-shared-test-{secrets.token_hex(4)}"
        self.world = World()
        self.addCleanup(self.world.close)
        self.world.program = self.world.folder / "shared.pyz"
        self.world.program.write_bytes(pack.HOME_PROGRAM)
        self.world.constants |= {"service.LAUNCHCTL": service.LAUNCHCTL, "service.LABEL": self.label,
                                 "service.VARIABLES": {"HOME": str(self.world.user)}}
        self.start_file = self.world.user / "Library" / "LaunchAgents" / f"{self.label}.plist"
        self.addCleanup(self.launchctl, "bootout", f"{service.domain()}/{self.label}")

    def launchctl(self, *words):
        return subprocess.run(["/bin/launchctl", *words], capture_output=True, encoding="utf-8")

    def programs(self):
        """The ID of each program that runs with this home, and that of its parent."""
        shown = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, encoding="utf-8").stdout
        return [tuple(map(int, line.split()[:2])) for line in shown.splitlines()
                if line.endswith(f"{self.world.root / 'shared.pyz'} run --at-sign-in")]

    def one_program(self):
        self.world.wait_for(self.world.answers)
        (program, parent), = self.programs()
        self.assertEqual(1, parent)
        return program

    def test_it_starts_comes_back_and_leaves_nothing(self):
        self.assertIn(RUNS, self.world.step(*FIRST, "--at-sign-in", timeout=120).stdout)
        first = self.one_program()
        self.assertIn("this Mac has started it", self.world.report())

        os.kill(first, signal.SIGKILL)
        self.world.wait_for(lambda: self.programs() and self.programs()[0][0] != first)
        second = self.one_program()

        backup = self.world.backup()
        for step in (["on"], ["restore", backup], ["meaning", "--off"]):
            self.assertIn(RUNS, self.world.step(*step, timeout=120).stdout)
            self.assertNotEqual(second, second := self.one_program())
        self.assertNotEqual(0, self.world.step("restore", self.world.settings_file, is_checked=False).returncode)
        second = self.one_program()

        # A step that is killed hard while it holds the lock.
        self.assertFalse(self.world.step_killed_at(5, "on", "--project", "castle", "--person", "Ada", "--machine", "desk"))
        self.world.wait_for(lambda: self.programs() and self.programs()[0][0] != second)
        self.one_program()

        before = self.one_program()
        with ThreadPoolExecutor(15) as pool:
            list(pool.map(lambda _: self.launchctl("kickstart", f"{service.domain()}/{self.label}"), range(15)))
            for shown in pool.map(lambda _: self.world.step("run").stdout, range(15)):
                self.assertIn("This `run` has ended", shown)
        self.assertEqual(before, self.one_program())

        self.world.step("off", timeout=120)
        self.assertEqual([], self.programs())
        self.assertFalse(self.start_file.exists())
        self.assertNotEqual(0, self.launchctl("print", f"{service.domain()}/{self.label}").returncode)


if __name__ == "__main__":
    unittest.main()
