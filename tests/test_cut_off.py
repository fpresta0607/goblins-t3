"""Cut a setup off at any step and bring it to an end, in invented homes."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
from secrets import token_hex
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import test_commands

CORE = ("--agent", "codex", "--bundle", "core")
SKILL = ".agents/skills/goblins/SKILL.md"
TOOK_BACK = "An earlier setup was cut off. Took it back first.\n"
STEPS = ("fsync", "link", "mkdir", "rename", "replace", "rmdir", "unlink")
# Kill the process itself before the given step, with nothing left to clean up.
KILL = """
import os, runpy, signal, sys
sys.path.insert(0, os.getcwd())
step, number = sys.argv[1], int(sys.argv[2])
own = getattr(os, step)

def die(*arguments, **options):
    global number
    number -= 1
    if not number:
        os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
    return own(*arguments, **options)

setattr(os, step, die)
del sys.argv[1:3]
sys.argv[0] = "install.py"
runpy.run_path("install.py", run_name="__main__")
"""


def read_home(home):
    """Every folder, file and second name below a home."""
    found = {}
    names = {}
    for path in sorted(home.rglob("*")):
        name = path.relative_to(home).as_posix()
        info = path.lstat()
        if path.is_dir():
            found[name] = None
        elif info.st_nlink > 1 and info.st_ino in names:
            found[name] = names[info.st_ino]
        else:
            names[info.st_ino] = name
            found[name] = path.read_bytes()
    return found


def write_home(home, state):
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir()
    for name, content in state.items():
        path = home / name
        if content is None:
            path.mkdir()
        elif isinstance(content, str):
            path.hardlink_to(home / content)
        else:
            path.write_bytes(content)


class CutOffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        cls.home = cls.base / "invented home"
        cls.older = cls.base / "older"
        skill = b"Release `0.7.0`.\n"
        # Few files, so that every step can be tried. The real package follows below.
        cls.packages = {
            ROOT: {
                "SKILL.md": (ROOT / "goblins/SKILL.md").read_bytes(),
                "review.md": b"New\n",
                "setup.md": b"Changed\n",
                "shared/store.py": b"new = True\n",
            },
            cls.older: {"SKILL.md": skill, "setup.md": b"Older and longer\n"},
        }
        # What somebody already had.
        cls.untouched = {
            ".agents": None,
            ".agents/skills": None,
            ".agents/skills/own": None,
            ".agents/skills/own/SKILL.md": b"My own skill\n",
        }
        write_home(cls.home, cls.untouched)
        cls.run_setup(*CORE, "--apply", root=cls.older)
        cls.installed_older = read_home(cls.home)
        cls.run_setup("update")
        cls.installed = read_home(cls.home)
        cls.commands = {
            "install": (cls.untouched, ("install", *CORE)),
            "update": (cls.installed_older, ("update",)),
            "rollback": (cls.installed, ("--rollback", str(cls.older), "--apply")),
            "removal": (cls.installed, ("--uninstall", "--apply")),
        }

    @classmethod
    def run_setup(cls, *arguments, root=ROOT, watch=None):
        """Return the output, and the message of a setup that stopped."""
        with ExitStack() as stack:
            for change in (
                patch.object(Path, "home", return_value=cls.home),
                patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "", "PATH": ""}),
                patch.object(sys, "argv", ["install.py", *arguments]),
                patch.object(install, "ROOT", root),
                patch.object(
                    install, "read_package", lambda root, **_: dict(cls.packages[root])
                ),
                patch.object(install, "ask", return_value="yes"),
                # Every run is a process of its own.
                patch.object(install, "STAGING", f".goblins-setup-{token_hex(8)}"),
            ):
                stack.enter_context(change)
            output = stack.enter_context(redirect_stdout(StringIO()))
            for step in STEPS if watch is not None else ():
                own = getattr(os, step)

                def record(*arguments, own=own, **options):
                    state = read_home(cls.home)
                    if not watch or watch[-1] != state:
                        watch.append(state)
                    return own(*arguments, **options)

                stack.enter_context(patch.object(os, step, record))
            try:
                install.main()
            except SystemExit as stop:
                return output.getvalue(), str(stop)
            return output.getvalue(), None

    def cut_off(self, name):
        """The home before each step of a command, and at its end."""
        before, arguments = self.commands[name]
        write_home(self.home, before)
        states = []
        _, stop = self.run_setup(*arguments, watch=states)
        self.assertIsNone(stop)
        return states, read_home(self.home)

    def finish(self, name, state, end):
        write_home(self.home, state)
        output, stop = self.run_setup(*self.commands[name][1])
        self.assertIsNone(stop)
        self.assertEqual(read_home(self.home), end)
        self.assertEqual(TOOK_BACK in output, install.NOTE in state)

    def cut_in_the_middle(self, name="update"):
        """A state with files of both kinds, and the first file that has changed."""
        states, end = self.cut_off(name)
        state = next(
            state
            for state in states
            if state.get(SKILL) != self.commands[name][0].get(SKILL)
            and not any(".goblins-setup-" in path for path in state)
        )
        return state, end

    def test_every_command_ends_well_after_a_kill_at_any_step(self):
        for name in self.commands:
            states, end = self.cut_off(name)
            for number, state in enumerate(states):
                with self.subTest(name=name, number=number):
                    self.finish(name, state, end)
                    if name != "removal" and number % 5 == 0:
                        self.assertIsNone(self.run_setup("--uninstall", "--apply")[1])
                        self.assertEqual(read_home(self.home), self.untouched)

    def test_a_file_that_was_written_in_half_is_no_change_of_somebody(self):
        for name in self.commands:
            states, end = self.cut_off(name)
            halves = {}
            for state in states:
                for path, content in state.items():
                    # A file gets its name, a second one on a Mac and Linux, when it is whole.
                    if (
                        isinstance(content, bytes)
                        and (".goblins-setup-" in path or path.endswith(".new"))
                        and path not in state.values()
                    ):
                        halves[path] = state | {path: content[: len(content) // 2]}
            self.assertTrue(halves)
            for path, state in halves.items():
                with self.subTest(name=name, path=path):
                    self.finish(name, state, end)

    def test_a_second_kill_while_it_is_taken_back(self):
        for name in self.commands:
            state, end = self.cut_in_the_middle(name)
            write_home(self.home, state)
            again = []
            self.run_setup(*self.commands[name][1], watch=again)
            for number, state in enumerate(again[::3]):
                with self.subTest(name=name, number=number):
                    self.finish(name, state, end)

    def test_another_command_can_follow_the_one_that_was_cut_off(self):
        state, _ = self.cut_in_the_middle()
        for name, end in (("removal", self.untouched), ("install", self.installed)):
            with self.subTest(name=name):
                write_home(self.home, state)
                output, stop = self.run_setup(*self.commands[name][1])
                self.assertIsNone(stop)
                self.assertTrue(output.startswith(TOOK_BACK))
                self.assertEqual(read_home(self.home), end)
        state, _ = self.cut_in_the_middle("removal")
        self.finish("rollback", state, self.installed_older)

    def test_a_file_changed_after_the_kill_stops_every_command_before_the_first_write(
        self,
    ):
        state, end = self.cut_in_the_middle()
        setup = ".agents/skills/goblins/setup.md"
        self.assertEqual(state[setup], self.installed_older[setup])
        for paths in ((SKILL,), (setup,), (SKILL, setup)):
            edited = state | dict.fromkeys(paths, b"My own words\n")
            for name, (_, arguments) in self.commands.items():
                with self.subTest(paths=paths, name=name):
                    write_home(self.home, edited)
                    output, stop = self.run_setup(*arguments)
                    named = ", ".join(str(self.home / path) for path in paths)
                    self.assertEqual(
                        stop,
                        f"Setup stopped: An earlier setup was cut off, and these files were changed after that: {named}. "
                        "Nothing was touched. Move them to another folder and run the command again.",
                    )
                    self.assertEqual(output, "")
                    self.assertEqual(read_home(self.home), edited)
            # The way out that the message names.
            for path in paths:
                (self.home / path).unlink()
            self.finish("update", read_home(self.home), end)

    def test_what_writes_nothing_only_says_what_goes_on(self):
        state, _ = self.cut_in_the_middle()
        write_home(self.home, state)
        for arguments, way in (
            (("install", "--preview"), "without the preview"),
            (("update", "--preview", "--details"), "without the preview"),
            ((*CORE, "--verify"), "with --apply"),
            (CORE, "with --apply"),
            (("--uninstall",), "with --apply"),
            (("--rollback", str(self.older)), "with --apply"),
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    self.run_setup(*arguments),
                    (
                        "",
                        "Setup stopped: An earlier setup was cut off, and nothing was changed now. "
                        f"Run the same command {way}. It takes that setup back first and then goes on.",
                    ),
                )
                self.assertEqual(read_home(self.home), state)

    @unittest.skipUnless(os.name == "posix", "Windows keeps no mode")
    def test_only_the_owner_can_read_the_note(self):
        write_home(self.home, self.installed_older)
        modes = []
        replace = os.replace

        def look(source, target):
            replace(source, target)
            if Path(target).name == install.NOTE:
                modes.append(Path(target).stat().st_mode & 0o777)

        before = os.umask(0)
        try:
            with patch.object(os, "replace", look):
                self.assertIsNone(self.run_setup("update")[1])
        finally:
            os.umask(before)
        self.assertEqual(modes, [0o600])

    def test_only_the_folders_of_the_setup_that_was_cut_off_go(self):
        state, end = self.cut_in_the_middle()
        foreign = {
            ".agents/skills/goblins/.goblins-setup-0123456789abcdef": None,
            ".agents/skills/goblins/.goblins-setup-0123456789abcdef/SKILL.md": b"Not known\n",
            ".agents/skills/goblins/tmpabcdefgh": None,
        }
        self.finish("update", state | foreign, end | foreign)

    def test_a_note_that_is_damaged_or_leads_elsewhere_changes_nothing(self):
        state, _ = self.cut_in_the_middle()
        note = json.loads(state[install.NOTE])
        entry = note["files"][SKILL]
        folders = note["folders"]
        for content in (
            b"",
            state[install.NOTE][:-1],
            b"[]",
            json.dumps(note | {"files": {"../outside": entry}}).encode(),
            json.dumps(note | {"files": {".agents/skills/../../x": entry}}).encode(),
            json.dumps(note | {"files": {".ssh/config": entry}}).encode(),
            json.dumps(note | {"files": {SKILL: entry | {"after": "x"}}}).encode(),
            json.dumps(note | {"files": {SKILL: entry | {"before": "?"}}}).encode(),
            json.dumps(note | {"folders": [*folders, "Documents"]}).encode(),
            json.dumps(note | {"staging": ["../skills"]}).encode(),
        ):
            with self.subTest(content=content[-80:]):
                damaged = state | {install.NOTE: content}
                write_home(self.home, damaged)
                _, stop = self.run_setup("update")
                self.assertEqual(
                    stop,
                    f"Setup stopped: An earlier setup was cut off, and its note {self.home / install.NOTE} is damaged. Review it manually.",
                )
                self.assertEqual(read_home(self.home), damaged)

    def test_local_edits_without_a_setup_that_was_cut_off_are_refused_as_before(self):
        edited = self.installed | {SKILL: self.installed[SKILL] + b"My own words\n"}
        for name in ("update", "rollback", "removal"):
            with self.subTest(name=name):
                write_home(self.home, edited)
                _, stop = self.run_setup(*self.commands[name][1])
                self.assertIn(f"Local edits in {self.home / SKILL}.", stop)
                self.assertEqual(read_home(self.home), edited)

    def test_a_removal_brings_shared_instructions_to_an_end_too(self):
        words = b"My own rules, and they are longer than nothing.\n"
        rule = test_commands.PREVIOUS_RULE + "\n"
        names = [".codex/AGENTS.md", ".claude/CLAUDE.md"]
        state = json.loads(self.installed[install.RECEIPT])
        for aliases in (names[:1], names):
            before = {
                **self.installed,
                ".claude": None,
                ".codex": None,
                names[0]: words + rule.encode() + b"More words\n",
            }
            untouched = {
                **self.untouched,
                ".claude": None,
                ".codex": None,
                names[0]: words + b"More words\n",
            }
            if len(aliases) > 1:
                before[names[1]] = untouched[names[1]] = names[0]
            state["files"][names[0]] = {
                "aliases": aliases,
                "rule": test_commands.PREVIOUS_RULE,
                "prior": None,
                "prefix": "",
                "suffix": "\n",
            }
            before[install.RECEIPT] = json.dumps(state).encode()
            self.commands["old rule"] = before, ("--uninstall", "--apply")
            try:
                states, end = self.cut_off("old rule")
                self.assertEqual(self.first_names(end), self.first_names(untouched))
                last = next(s for s in reversed(states) if install.NOTE in s)
                if len(aliases) > 1:
                    # Written in place, and the old end is still there.
                    new, old = untouched[names[0]], before[names[0]]
                    name = next(n for n in names if isinstance(last[n], bytes))
                    states.append(last | {name: new + old[len(new) :]})
                for number, state_there in enumerate(states):
                    with self.subTest(aliases=len(aliases), number=number):
                        self.finish("old rule", state_there, end)
            finally:
                del self.commands["old rule"]

    @staticmethod
    def first_names(state):
        """The same content, whichever name of a file comes first."""
        return {
            name: state[content] if isinstance(content, str) else content
            for name, content in state.items()
        }

    def test_a_real_kill_of_the_real_package(self):
        environment = {
            key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ
        }
        environment.update(HOME=str(self.home), USERPROFILE=str(self.home), PATH="")

        def run(*start):
            return subprocess.run(
                [sys.executable, "-B", *start, "install", *CORE],
                cwd=ROOT,
                env=environment,
                input="yes\n",
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )

        write_home(self.home, self.untouched)
        self.assertEqual(run("install.py").returncode, 0)
        end = read_home(self.home)
        # In the middle of the files, before the receipt and before the note goes.
        for step, number in (("mkdir", 20), ("fsync", 40), ("rmdir", 41)):
            with self.subTest(step=step):
                write_home(self.home, self.untouched)
                self.assertNotEqual(run("-c", KILL, step, str(number)).returncode, 0)
                self.assertIn(install.NOTE, read_home(self.home))
                self.assertNotEqual(read_home(self.home), end)
                result = run("install.py")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.startswith(TOOK_BACK))
                self.assertEqual(read_home(self.home), end)


if __name__ == "__main__":
    unittest.main(verbosity=2)
