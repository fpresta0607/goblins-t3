"""Each command that a step prints is typed as it stands into the shells that people have."""

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from shared_world import SHARED, World
from test_shared_owner import FIRST

CMD = "cmd", "/d", "/q", "/k", "prompt $S"
POWERSHELL = "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"
SH = ("sh",)
if os.name == "nt":
    # Many agents on Windows work in the shell that comes with Git. Another bash there belongs to a Linux.
    SH = next((str(folder / "bin" / "bash.exe"), "--noprofile", "--norc") for folder in Path(shutil.which("git")).parents
              if (folder / "bin" / "bash.exe").exists() and (folder / "cmd").exists())


def end_with_children(shell):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(shell.pid)], capture_output=True)
    else:
        os.killpg(shell.pid, signal.SIGKILL)


class PrintedTest(unittest.TestCase):
    seconds = 60

    def setUp(self):
        self.world = World(user="Ada & Ben's (home)")
        self.addCleanup(self.world.close)
        self.folder = self.world.folder / "My Goblins" / "shared"
        shutil.copytree(SHARED, self.folder, ignore=shutil.ignore_patterns("__pycache__"))

    def new_folder(self, name):
        folder = self.world.folder / name
        folder.mkdir()
        return folder.as_posix()

    def step(self, *arguments, program=None):
        """The program itself, without anything of these tests around it."""
        result = subprocess.run([sys.executable, "-B", str(program or self.folder), *map(str, arguments)],
                                capture_output=True, encoding="utf-8", env=self.world.variables())
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def typed(self, shell, line):
        typed = subprocess.Popen(shell, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 encoding="utf-8", errors="replace", env=self.world.variables(), cwd=self.world.folder,
                                 start_new_session=True)
        # A `run` that does not end by itself would keep the test waiting, and go on after it.
        limit = threading.Timer(self.seconds, end_with_children, [typed])
        limit.start()
        try:
            return typed.communicate(f"{line}\nexit\n")[0]
        finally:
            limit.cancel()

    def shells(self, shown):
        """Each printed command with the shell that it is for."""
        lines = [line for line in shown.splitlines() if Path(sys.executable).as_posix() in line]
        self.assertTrue(lines, shown)
        if os.name != "nt":
            return [(SH, line) for line in lines]
        own = [line for line in lines if line.startswith("& ")]
        others = [line for line in lines if line not in own]
        # Without a space there is one line for all three.
        return [*((shell, line) for line in others for shell in (CMD, SH)), *((POWERSHELL, line) for line in own or others)]

    def assert_works(self, shown, expected):
        shells = self.shells(shown)
        self.assertGreaterEqual(len({shell for shell, _ in shells}), 3 if os.name == "nt" else 1)
        for shell, line in shells:
            with self.subTest(shell=shell[0], line=line):
                self.assertIn(expected, self.typed(shell, line))

    def test_each_command_of_the_owner_works_as_it_is_printed(self):
        first = self.step("on")
        self.assert_works(first.replace("<name>", "harbor").replace("<you>", "Ada").replace("<this PC>", "desk"),
                          "Shared work is switched on")
        chosen = "--folder", self.new_folder("my shop"), "--claude", self.new_folder("claude")
        start, page = self.step(*FIRST, *chosen).split("A chat on this PC starts with this command. It says how to work there:\n")
        self.assert_works(page, "# Working on a shared project")
        self.assertIn("page --project castle", self.step(*FIRST[:2], "castle", *FIRST[3:]))
        self.assertNotIn("A chat on this PC", self.step("on"))
        restore = self.step("backup")
        self.assertTrue(re.search(r"Saved: .*Ada & Ben's \(home\)", restore))
        self.assert_works(restore, "Restored:")
        elsewhere = re.search(r"in the Goblins folder there:\npython (-B shared restore) <the file>\n", restore)[1]
        done = subprocess.run([sys.executable, *elsewhere.split(), str(self.world.backup())], cwd=self.folder.parent,
                              capture_output=True, encoding="utf-8", env=self.world.variables())
        self.assertIn("Restored:", done.stdout)
        settings = self.world.settings()
        self.world.write_settings({**settings, "is_restoring": True})
        # `run` is reached, and here it ends at once by itself.
        self.assert_works(start, "a restore has not come to its end")
        self.assert_works(self.step("run"), "Restored:")
        self.step("off")
        self.assert_works(self.step("run", program=self.folder), "Shared work is switched on")

    def test_the_command_on_the_page_works_as_it_is_printed(self):
        self.step(*FIRST)
        self.world.start()
        page = self.step("page", "--project", "harbor", program=self.world.root / "shared.pyz")
        for line in ("\nor in PowerShell:\n", "\nIn cmd, put each text in double quotes"):
            self.assertEqual(os.name == "nt", line in page)
        self.assert_works(page.replace("`", "").replace("<command>", "read"), '"state": "read"')

    def test_a_refusal_names_a_path_with_other_letters_as_the_answers_do(self):
        """An agent reads both through a pipe, and Windows has another encoding for that than this program."""
        world = World(user="Jürgen Łukasz")
        self.addCleanup(world.close)
        world.step(*FIRST)
        backup = world.backup()
        world.settings_file.unlink()
        given = {name: value for name, value in world.variables().items()
                 if name not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        refused = subprocess.run([sys.executable, "-B", str(SHARED), "on"], capture_output=True, env=given)
        self.assertEqual(1, refused.returncode)
        self.assertIn(backup.as_posix(), refused.stderr.decode("utf-8"))

    def test_the_command_that_links_a_machine_again_after_a_move_works_as_it_is_printed(self):
        self.step(*FIRST)
        machine = {"id": "b" * 32, "ssh": "laptop", "keys": {"harbor": "e" * 32}}
        self.world.write_settings({**self.world.settings(), "machines": {"laptop": machine}})
        self.step("on")
        backup = self.world.backup()
        self.world.settings_file.unlink()
        shown = "\n".join(line for line in self.step("restore", backup).splitlines() if "--machine" in line)
        self.world.write_settings({**self.world.settings(), "is_restoring": True})
        # Here too it ends by itself as soon as it is reached, so no line to anywhere is tried.
        self.assert_works(shown.replace("<name>", "laptop"), "a restore has not come to its end")

    def test_the_commands_for_what_new_chats_miss_work_as_they_are_printed(self):
        blanks = {"<its folder>": "my shop", "<such as ~/.claude>": "claude", "<such as ~/.codex>": "codex"}
        blanks = {blank: self.new_folder(name) for blank, name in blanks.items()}

        def filled(shown):
            lines = [line for line in shown.splitlines() if "--claude" in line and "hear nothing" not in line]
            return re.sub("|".join(blanks), lambda blank: blanks[blank[0]], "\n".join(lines))

        self.step(*FIRST)
        self.assert_works(filled(self.step(*FIRST[:3], "--folder", blanks["<its folder>"])), "A new Codex chat is asked")
        self.step("off")
        self.step("on")
        self.assert_works(filled(self.step("check")), "A new chat in this folder belongs to harbor")
        shown = self.step("check")
        self.assertIn("works  A new Claude chat gets", shown)
        self.assertIn("works  A new Codex chat is asked", shown)
        self.assertIn("works  harbor lies in ", shown)
        self.assertNotIn("New chats", shown)

    def test_the_command_that_repairs_the_search_by_meaning_works_as_it_is_printed(self):
        self.step(*FIRST)
        self.world.write_settings({**self.world.settings(), "meaning": True})
        self.world.program = self.folder
        self.world.start()
        output = self.world.folder / "output.log"
        self.world.wait_for(lambda: "this repairs it" in output.read_text(encoding="utf-8"))
        # It is reached, and while the program runs it loads nothing.
        self.assert_works(output.read_text(encoding="utf-8"), "the program is running")

    def test_without_a_space_in_the_path_one_line_is_enough(self):
        if " " in sys.executable or os.name != "nt":
            self.skipTest("this is about Windows and a Python without a space in its path")
        world = World()
        self.addCleanup(world.close)
        self.world = world
        self.folder = SHARED
        shown = self.step(*FIRST, "--folder", self.new_folder("shop"), "--claude", self.new_folder("claude"))
        # One starts the program, and one is for the chats.
        self.assertEqual(2, sum(Path(sys.executable).as_posix() in line for line in shown.splitlines()), shown)
        self.assert_works(self.step("backup"), "Restored:")

    def test_a_command_that_does_not_end_is_ended_with_its_program(self):
        """This is about the tests themselves: nothing that they start may go on after them."""
        self.seconds = 5
        run = next(line for line in self.step(*FIRST).splitlines() if line.rstrip().endswith(" run"))
        shell = next(shell for shell, line in self.shells(run) if line == run)
        self.typed(shell, run)
        # While a program runs, this is refused.
        self.world.step("on")


if __name__ == "__main__":
    unittest.main()
