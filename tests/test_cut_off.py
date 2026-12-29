"""Cut a setup off at any step and bring it to an end, in invented homes."""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release
import test_commands

CORE = ("--agent", "codex", "--bundle", "core")
SKILL = ".agents/skills/goblins/SKILL.md"
INSTRUCTIONS = [".codex/AGENTS.md", ".claude/CLAUDE.md"]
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
                "cleanup.md": b"The same in both\n",
                "review.md": b"New\n",
                "setup.md": b"Changed\n",
                "shared/store.py": b"new = True\n",
            },
            cls.older: {
                "SKILL.md": skill,
                "cleanup.md": b"The same in both\n",
                "setup.md": b"Older and longer\n",
            },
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
            ((*CORE, "--verify"), "with --apply instead of --verify"),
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
                    f"Setup stopped: An earlier setup was cut off, and its note {self.home / install.NOTE} is damaged. Nothing was touched. Move it to another folder and run the command again.",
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

    def old_rule(self, aliases):
        """Instructions with the rule of an older installer, and what a removal leaves."""
        words = b"My own rules, and they are longer than nothing.\n"
        rule = test_commands.PREVIOUS_RULE + "\n"
        shared = dict.fromkeys(aliases[1:], aliases[0])
        folders = {".claude": None, ".codex": None}
        before = {
            **self.installed,
            **folders,
            aliases[0]: words + rule.encode() + b"More words\n",
            **shared,
        }
        untouched = {
            **self.untouched,
            **folders,
            aliases[0]: words + b"More words\n",
            **shared,
        }
        state = json.loads(self.installed[install.RECEIPT])
        state["files"][aliases[0]] = {
            "aliases": aliases,
            "rule": test_commands.PREVIOUS_RULE,
            "prior": None,
            "prefix": "",
            "suffix": "\n",
        }
        before[install.RECEIPT] = json.dumps(state).encode()
        self.commands["old rule"] = before, ("--uninstall", "--apply")
        self.addCleanup(self.commands.pop, "old rule", None)
        return before, untouched

    def test_a_removal_brings_shared_instructions_to_an_end_too(self):
        for aliases in (INSTRUCTIONS[:1], INSTRUCTIONS):
            before, untouched = self.old_rule(aliases)
            states, end = self.cut_off("old rule")
            self.assertEqual(self.first_names(end), self.first_names(untouched))
            last = next(s for s in reversed(states) if install.NOTE in s)
            if len(aliases) > 1:
                # Written in place, and the old end is still there.
                new, old = untouched[aliases[0]], before[aliases[0]]
                name = next(n for n in aliases if isinstance(last[n], bytes))
                states.append(last | {name: new + old[len(new) :]})
            for number, state in enumerate(states):
                with self.subTest(aliases=len(aliases), number=number):
                    self.finish("old rule", state, end)

    def test_shared_instructions_that_are_no_longer_one_file_stay_as_they_are(self):
        codex, claude = INSTRUCTIONS
        _, untouched = self.old_rule(INSTRUCTIONS)
        states, _ = self.cut_off("old rule")
        cut = next(s for s in reversed(states) if install.NOTE in s)
        words = untouched[codex]
        for mine in (
            {codex: words + b"One more\n", claude: words},
            {codex: words},
            {claude: words},
            {},
        ):
            rest = {k: v for k, v in cut.items() if k not in INSTRUCTIONS}
            for command in (("--uninstall", "--apply"), ("install", *CORE)):
                with self.subTest(mine=list(mine), command=command[0]):
                    write_home(self.home, rest | mine)
                    output, stop = self.run_setup(*command)
                    self.assertIsNone(stop)
                    names = " and ".join(str(self.home / name) for name in mine)
                    kept = f"Kept {names} as they are, because they were changed after that.\n"
                    self.assertTrue(
                        output.startswith(TOOK_BACK + (kept if mine else ""))
                    )
                    self.assertEqual("Kept " in output, bool(mine))
                    found = read_home(self.home)
                    self.assertEqual(
                        {k: v for k, v in found.items() if k in INSTRUCTIONS}, mine
                    )
                    self.assertNotIn(install.NOTE, found)
                    self.assertEqual(install.RECEIPT in found, command[0] == "install")

    def test_shared_instructions_edited_in_place_name_a_way_out_that_works(self):
        codex, claude = INSTRUCTIONS
        self.old_rule(INSTRUCTIONS)
        states, _ = self.cut_off("old rule")
        cut = next(s for s in reversed(states) if install.NOTE in s)
        first = next(name for name in INSTRUCTIONS if isinstance(cut[name], bytes))
        write_home(self.home, cut | {first: b"All new\n"})
        _, stop = self.run_setup("--uninstall", "--apply")
        self.assertIn(f"changed after that: {self.home / codex}. Nothing", stop)
        (self.home / "elsewhere").mkdir()
        (self.home / codex).rename(self.home / "elsewhere/AGENTS.md")
        output, stop = self.run_setup("--uninstall", "--apply")
        self.assertIsNone(stop)
        self.assertIn(f"Kept {self.home / claude} as they are", output)
        self.assertEqual((self.home / claude).read_bytes(), b"All new\n")

    def test_whatever_stands_in_the_way_is_named_with_a_way_out_that_works(self):
        state, end = self.cut_in_the_middle()
        shared = ".agents/skills/goblins/shared"
        without_shared = {
            name: content
            for name, content in state.items()
            if name != shared and not name.startswith(shared + "/")
        }
        for name, blocked in (
            ("second name", state | {"own.md": SKILL}),
            ("folder", {k: v for k, v in state.items() if k != SKILL} | {SKILL: None}),
            ("file", without_shared | {shared: b"Not a folder\n"}),
            ("note", state | {install.NOTE: b"Not a note\n"}),
        ):
            with self.subTest(name=name):
                write_home(self.home, blocked)
                there = {"file": shared, "note": install.NOTE}.get(name, SKILL)
                for _, arguments in self.commands.values():
                    before = read_home(self.home)
                    _, stop = self.run_setup(*arguments)
                    self.assertIn("An earlier setup was cut off", stop)
                    self.assertIn(str(self.home / there), stop)
                    self.assertIn("to another folder and run the command again.", stop)
                    self.assertEqual(read_home(self.home), before)
                if name == "note":
                    continue
                (self.home / there).rename(self.base / "elsewhere")
                _, stop = self.run_setup("update")
                self.assertIsNone(stop)
                found = read_home(self.home)
                found.pop("own.md", None)
                self.assertEqual(found, end)
                moved = self.base / "elsewhere"
                moved.rmdir() if moved.is_dir() else moved.unlink()

    def clear(self, *names):
        for name in names:
            path = self.home / name
            shutil.rmtree(path) if path.is_dir() else path.unlink()

    def test_an_old_state_that_is_not_whole_never_comes_back_in_part(self):
        core = ".agents/skills/goblins"
        for state in (self.cut_off("update")[0][5], self.cut_in_the_middle()[0]):
            self.assertIn(install.NOTE, state)
            for name, end in (("install", self.installed), ("removal", self.untouched)):
                with self.subTest(name=name, started="anew"):
                    write_home(self.home, state)
                    self.clear(core, install.RECEIPT)
                    output, stop = self.run_setup(*self.commands[name][1])
                    self.assertIsNone(stop)
                    self.assertTrue(
                        output.startswith(
                            "An earlier setup was cut off, and its files were deleted after that. Forgot it.\n"
                        )
                    )
                    self.assertEqual(read_home(self.home), end)
            for name in ("install", "update", "rollback"):
                with self.subTest(name=name, started="with the record"):
                    write_home(self.home, state)
                    self.clear(core)
                    before = read_home(self.home)
                    _, stop = self.run_setup(*self.commands[name][1])
                    words, command = stop.rsplit("\n", 1)
                    self.assertEqual(
                        words,
                        f"Setup stopped: An earlier setup was cut off, and {self.home / core / 'cleanup.md'} was deleted after that. Nothing was changed.\n"
                        "A new start leaves the other skills that Goblins has installed as they are, and it no longer updates or removes them.\n"
                        "To start anew, move Goblins and its record away with these commands, then run the command again:",
                    )
                    self.assertIn(str(self.home / install.RECEIPT), command)
                    self.assertIn(str(self.home / "goblins-old-install.json"), command)
                    self.assertEqual(read_home(self.home), before)
            with self.subTest(name="removal", started="with the record"):
                write_home(self.home, state)
                self.clear(core)
                self.assertIsNone(self.run_setup("--uninstall", "--apply")[1])
                self.assertEqual(read_home(self.home), self.untouched)

    def test_a_missing_file_without_a_cut_has_a_way_out_too(self):
        core = ".agents/skills/goblins"
        self.away = self.base / "away"
        for name in ("install", "update", "rollback", "removal"):
            with self.subTest(name=name):
                write_home(self.home, self.installed)
                (self.home / core / "cleanup.md").unlink()
                (self.home / "goblins-old-agents").mkdir()
                _, stop = self.run_setup(*self.commands[name][1])
                if name == "removal":
                    self.assertIsNone(stop)
                    self.assertEqual(
                        read_home(self.home),
                        self.untouched | {"goblins-old-agents": None},
                    )
                    continue
                self.assertIn(
                    f"Missing managed file at {self.home / core / 'cleanup.md'}. Nothing was changed.\n",
                    stop,
                )
                self.do_what_it_says(stop, 0)
                self.assertFalse((self.home / core).exists())
                self.assertFalse((self.home / install.RECEIPT).exists())
                self.assertTrue((self.home / "goblins-old-2-agents/SKILL.md").is_file())
                self.assertIsNone(self.run_setup("install", *CORE)[1])

    def test_a_removal_gives_back_the_files_from_before_that_are_gone(self):
        core = ".agents/skills/goblins"
        files = self.packages[self.older].items()
        by_hand = self.untouched | {core: None}
        by_hand |= {f"{core}/{name}": content for name, content in files}
        write_home(self.home, by_hand)
        upgrade = ("install", *CORE, "--previous", str(self.older))
        self.assertIsNone(self.run_setup(*upgrade)[1])
        upgraded = read_home(self.home)
        self.away = self.base / "moved"
        self.away.mkdir()
        self.addCleanup(shutil.rmtree, self.away)
        (self.home / core / "setup.md").write_bytes(b"My own words\n")
        _, stop = self.run_setup("--uninstall", "--apply")
        self.assertIn(f"Local edits in {self.home / core / 'setup.md'}.", stop)
        self.do_what_it_says(stop, 0)
        self.assertIsNone(self.run_setup("--uninstall", "--apply")[1])
        self.assertEqual(read_home(self.home), by_hand)
        # The receipt holds only what the upgrade has changed. The rest lies where the folder went.
        moved = {
            key: content
            for key, content in upgraded.items()
            if key != core and not key.startswith(core + "/")
        }
        end = {k: v for k, v in by_hand.items() if k != f"{core}/cleanup.md"}
        removal = (moved, ("--uninstall", "--apply"))
        with patch.dict(self.commands, {"removal without the folder": removal}):
            states, last = self.cut_off("removal without the folder")
            self.assertEqual(last, end)
            for number, state in enumerate(states):
                with self.subTest(number=number):
                    self.finish("removal without the folder", state, end)
                    if install.NOTE in state:
                        write_home(self.home, state)
                        _, stop = self.run_setup("update")
                        self.assertIn("Missing Goblins for codex.", stop)
                        self.assertEqual(read_home(self.home), moved)

    def run_on_a_mac(self, before, arguments, number, *failing):
        """The full question fails with this error each time, or only the named times."""
        try:
            import fcntl
        except ImportError:
            fcntl = SimpleNamespace()
        asked = []

        def ask_drive(*_):
            asked.append(number)
            if not failing or len(asked) in failing:
                raise OSError(number, os.strerror(number))

        write_home(self.home, before)
        with (
            patch.dict(sys.modules, {"fcntl": fcntl}),
            patch.object(fcntl, "F_FULLFSYNC", 51, create=True),
            patch.object(fcntl, "fcntl", ask_drive, create=True),
            patch.object(sys, "platform", "darwin"),
        ):
            _, stop = self.run_setup(*arguments)
        return stop, len(asked)

    def test_a_drive_that_reports_an_error_on_a_mac_ends_no_setup(self):
        arguments = (*CORE, "--apply")
        write_home(self.home, self.untouched)
        self.assertIsNone(self.run_setup(*arguments)[1])
        installed = read_home(self.home)
        run_on_a_mac = partial(self.run_on_a_mac, self.untouched, arguments)
        # A drive that does not know the question gets the usual one.
        stop, last = run_on_a_mac(errno.EINVAL)
        self.assertIsNone(stop)
        self.assertEqual(read_home(self.home), installed)
        words = f"Setup stopped: The drive reported an error ({os.strerror(errno.EIO)}). "
        stop, _ = run_on_a_mac(errno.EIO, 1)
        self.assertEqual(
            stop,
            words + "Nothing is left half done. Check the drive and run the command again.",
        )
        self.assertEqual(read_home(self.home), self.untouched)
        stop, _ = run_on_a_mac(errno.EIO, last)
        self.assertEqual(
            stop,
            words + "The files may not be stored yet. Check the drive and run the command again. "
            "It takes this setup back first and then goes on.",
        )
        self.assertIn(install.NOTE, read_home(self.home))
        output, stop = self.run_setup(*arguments)
        self.assertIsNone(stop)
        self.assertTrue(output.startswith(TOOK_BACK))
        self.assertEqual(read_home(self.home), installed)

    def test_an_old_rule_goes_also_after_an_error_of_the_drive(self):
        before, untouched = self.old_rule(INSTRUCTIONS[:1])
        _, removal = self.commands["old rule"]
        _, last = self.run_on_a_mac(before, removal, errno.EINVAL)
        self.assertGreater(last, 2)
        for number in range(1, last + 1):
            with self.subTest(number):
                stop, _ = self.run_on_a_mac(before, removal, errno.EIO, number)
                self.assertIn("The drive reported an error", stop)
                self.assertIsNone(self.run_setup(*removal)[1])
                self.assertEqual(read_home(self.home), untouched)

    def do_what_it_says(self, stop, number):
        """Follow the way out of a message, word for word."""
        if stop.endswith(" Use the install command to install it."):
            for step in range(5):
                _, stop = self.run_setup("install", *CORE)
                if not stop:
                    return
                self.do_what_it_says(stop, f"{number}-{step}")
            self.fail(stop)
        words, _, commands = stop.partition(", then run the command again:\n")
        if commands:
            for command in commands.splitlines():
                subprocess.run(
                    command,
                    shell=True,
                    check=True,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=20,
                )
            return
        self.assertRegex(
            stop, r"Move .* to another folder and run the command again\.$"
        )
        named = [path for path in self.home.rglob("*") if str(path) in words]
        named = [p for p in named if not any(p in other.parents for other in named)]
        self.assertTrue(named, stop)
        for index, path in enumerate(named):
            path.rename(self.away / f"{number}-{index}")

    def follow_every_stop(self, cut):
        """After a cut and a mishap, every command goes through once its messages are followed."""
        core = ".agents/skills/goblins"
        kept = f"{core}/cleanup.md"
        setup = f"{core}/setup.md"

        def without(state, *names):
            left = {
                key: content
                for key, content in state.items()
                if not any(key == name or key.startswith(name + "/") for name in names)
            }
            # A second name keeps the content.
            for key, content in left.items():
                if isinstance(content, str) and content not in left:
                    left[key] = state[content]
            return left

        mishaps = {
            "folder deleted": lambda s: without(s, core),
            "receipt deleted": lambda s: without(s, install.RECEIPT),
            "both deleted": lambda s: without(s, core, install.RECEIPT),
            "one file deleted": lambda s: without(s, kept),
            "note deleted": lambda s: without(s, install.NOTE),
            "note damaged": lambda s: s | {install.NOTE: b"{"},
            "one file edited": lambda s: s | {kept: b"My own words\n"},
            "two files edited": lambda s: s | {setup: b"Mine\n", SKILL: b"Mine\n"},
            "receipt edited": lambda s: s | {install.RECEIPT: b"{}"},
            "a folder in the way": lambda s: without(s, setup) | {setup: None},
            "a file in the way": lambda s: without(s, core) | {core: b"Mine\n"},
        }
        self.away = self.base / "away"
        self.addCleanup(shutil.rmtree, self.away, True)
        states, _ = self.cut_off(cut)
        noted = [
            state
            for state in states
            if install.NOTE in state
            and state.keys() >= {core, kept, setup, install.RECEIPT}
        ]
        # A new installation writes its receipt last.
        noted = noted or [state for state in states if state.keys() >= {core, kept}]
        self.assertTrue(noted)
        for point, state in enumerate((noted[0], noted[-1])):
            for mishap, change in mishaps.items():
                for name, (_, arguments) in self.commands.items():
                    with self.subTest(point=point, mishap=mishap, name=name):
                        shutil.rmtree(self.away, True)
                        self.away.mkdir()
                        write_home(self.home, change(state))
                        for number in range(5):
                            _, stop = self.run_setup(*arguments)
                            if not stop:
                                break
                            self.do_what_it_says(stop, number)
                        self.assertIsNone(stop)
                        self.assertNotIn(install.NOTE, read_home(self.home))

    def test_every_stop_after_a_cut_installation_says_what_helps(self):
        self.follow_every_stop("install")

    def test_every_stop_after_a_cut_update_says_what_helps(self):
        self.follow_every_stop("update")

    def test_every_stop_after_a_cut_rollback_says_what_helps(self):
        self.follow_every_stop("rollback")

    def test_every_stop_after_a_cut_removal_says_what_helps(self):
        self.follow_every_stop("removal")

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

    def test_a_real_kill_while_afk_becomes_autopilot(self):
        with ZipFile(release.build(self.base)) as archive:
            archive.extractall(self.base)
        package = self.base / release.NAME
        previous = shutil.copytree(package, self.base / "previous")
        test_commands.restore_afk(previous)
        environment = {
            key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ
        }
        environment.update(HOME=str(self.home), USERPROFILE=str(self.home), PATH="")

        def run(*start, source=package):
            return subprocess.run(
                [sys.executable, "-B", *start],
                cwd=source,
                env=environment,
                input="yes\n",
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )

        flags = ("--agent", "codex", "--bundle", "essentials")
        write_home(self.home, {})
        run("install.py", *flags, "--apply", source=previous).check_returncode()
        old = read_home(self.home)
        run("install.py", "update").check_returncode()
        end = read_home(self.home)
        afk, autopilot = (
            f".agents/skills/{name}/SKILL.md" for name in ("afk", "autopilot")
        )
        self.assertEqual((afk in old, autopilot in old), (True, False))
        self.assertEqual((afk in end, autopilot in end), (False, True))
        halves = set()
        for step in ("mkdir", "fsync", "unlink", "rmdir"):
            number = 0
            while True:
                number += 1
                write_home(self.home, old)
                if run("-c", KILL, step, str(number), "update").returncode == 0:
                    break
                with self.subTest(step=step, number=number):
                    cut = read_home(self.home)
                    if install.NOTE in cut:
                        halves.add((afk in cut, autopilot in cut))
                    result = run("install.py", "update")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        result.stdout.startswith(TOOK_BACK), install.NOTE in cut
                    )
                    self.assertEqual(read_home(self.home), end)
            self.assertGreater(number, 1)
        # At least one kill came while neither or both of them were there.
        self.assertTrue(halves & {(True, True), (False, False)}, halves)


if __name__ == "__main__":
    unittest.main(verbosity=2)
