"""Our entry in the homes of Claude and Codex: in and out again, and never a foreign byte."""

import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from shared_world import World  # noqa: F401
from test_shared_chosen import link_to_folder

import agents
from agents import Claude, Codex

FOREIGN = {"matcher": "", "hooks": [{"type": "command", "command": "echo hi"}]}
OTHER_EVENT = '"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "x"}]}]'


def can_link(folder):
    try:
        (folder / "probe").symlink_to(folder / "none")
    except OSError:
        return False
    (folder / "probe").unlink()
    return True


class AgentCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.user = Path(folder.name).resolve()
        self.folder = self.user / "agent"
        self.folder.mkdir()
        # A Mac that uses Goblins has its Python in the real home folder, and `on` would look for that one.
        user = mock.patch.dict(os.environ, {"HOME": str(self.user), "USERPROFILE": str(self.user)})
        user.start()
        self.addCleanup(user.stop)
        self.home = SimpleNamespace(program=self.user / "Ada & Ben" / ".goblins-shared" / "shared.pyz")
        self.agent = self.kind(self.folder, self.home)
        self.file = self.folder / self.name

    def names(self):
        return sorted(file.name for file in self.folder.iterdir())

    def assert_untouched(self, content, reason):
        """And the owner gets what belongs there."""
        self.file.write_bytes(content)
        before = self.names()
        for said in (self.agent.put_in(), self.agent.trouble()):
            self.assertIn(reason, said)
            self.assertIn(self.agent.ours(), said)
        self.assertEqual((content, before), (self.file.read_bytes(), self.names()))

    def assert_round_trip(self, content):
        self.file.write_bytes(content)
        self.assertIn("The step `on` puts it right", self.agent.trouble())
        self.assertEqual(content, self.file.read_bytes())
        self.assertIsNone(self.agent.put_in())
        self.assertIsNone(self.agent.trouble())
        there = self.file.read_bytes()
        self.assertNotEqual(content, there)
        self.assertIsNone(self.agent.put_in())
        self.assertEqual(there, self.file.read_bytes())
        with mock.patch.object(sys, "executable", str(self.user / "new python" / "python3")):
            self.assertIsNone(self.agent.trouble())
            self.assertIsNone(self.agent.put_in())
            self.assertIn(b"new python", self.file.read_bytes())
        said = self.agent.trouble()
        self.assertIn("names a Python that is not there any more: ", said)
        self.assertIn("new python/python3. The step `on` puts it right", said)
        self.assertIsNone(self.agent.take_out())
        self.assertEqual(content, self.file.read_bytes())
        self.assertIsNone(self.agent.take_out())
        self.assertEqual([self.name], self.names())
        return there


class Same:
    """What holds for both."""

    def test_a_new_file_comes_and_goes(self):
        self.assertIn("puts it right", self.agent.trouble())
        self.assertIsNone(self.agent.take_out())
        self.assertEqual([], self.names())
        self.assertIsNone(self.agent.put_in())
        self.assertTrue(self.agent.is_new_file)
        self.assertEqual([self.name], self.names())
        if os.name != "nt":
            self.assertEqual(0o600, stat.S_IMODE(self.file.stat().st_mode))
        self.assertIsNone(self.agent.take_out())
        self.assertEqual([], self.names())

    def test_an_entry_with_another_python_that_works_is_right_and_on_writes_its_own(self):
        """A Mac can have two, and `check` may be given by the other one."""
        self.agent.put_in()
        there = self.file.read_bytes()
        (self.user / "folder").mkdir()
        for other in (self.user / "gone", self.user / "folder"):
            with mock.patch.object(sys, "executable", str(other)):
                self.assertIsNone(self.agent.trouble())
                self.assertEqual(there, self.file.read_bytes())
                self.assertIsNone(self.agent.put_in())
            self.assertIn(f"not there any more: {other.as_posix()}. ", self.agent.trouble())
            self.assertIsNone(self.agent.put_in())
            self.assertEqual(there, self.file.read_bytes())
        with mock.patch.object(sys, "executable", str(self.user / "gone")):
            self.agent.put_in()
        self.assertIsNone(self.agent.take_out())
        self.assertEqual([], self.names())

    def test_a_home_that_is_gone_is_named(self):
        self.folder.rmdir()
        for said in (self.agent.put_in(), self.agent.trouble(), self.agent.take_out()):
            self.assertIn("is not there any more", said)
        self.assertFalse(self.folder.exists())

    @unittest.skipUnless(os.name == "nt", "only Windows holds a file back")
    def test_what_somebody_saves_while_the_step_waits_for_a_reader_stays(self):
        self.agent.put_in()
        only_ours = self.file.read_bytes()
        self.assertIsNone(self.agent.take_out())
        for step, before in ((self.agent.put_in, self.some), (self.agent.take_out, only_ours)):
            with self.subTest(step.__name__):
                self.file.write_bytes(before)
                saved, content_of, has_looked = self.saved_meanwhile(before), agents.content_of, threading.Event()

                def look(file):
                    content = content_of(file)
                    if content == saved:
                        has_looked.set()
                    return content

                with mock.patch.object(agents, "content_of", look), ThreadPoolExecutor(1) as pool:
                    with self.file.open("rb"):
                        said = pool.submit(step)
                        time.sleep(0.5)
                        self.assertFalse(said.done())
                        # In one piece, so that nobody reads an empty file.
                        with self.file.open("r+b") as file:
                            file.write(saved)
                        self.assertTrue(has_looked.wait(4))
                    self.assertIsNone(said.result(10))
                self.assertIn(b"NEW", self.file.read_bytes())

    def test_nothing_is_written_beside_a_file_before_the_rights_are_right(self):
        self.file.write_bytes(self.some)
        sizes, keep_rights = [], agents.keep_rights

        def look(file, part):
            sizes.append(part.stat().st_size)
            keep_rights(file, part)

        with mock.patch.object(agents, "keep_rights", look), mock.patch.object(agents, "wait_for_drive"):
            self.assertIsNone(self.agent.put_in())
        self.assertEqual([0], sizes)

    def test_a_file_that_still_names_our_program_is_named_and_stays(self):
        self.agent.put_in()
        for text in (self.by_hand("python3 ~/.goblins-shared/shared.pyz start"), self.by_hand("$HOME/.goblins-shared/shared.pyz"),
                     self.by_hand(r"py %USERPROFILE%\.goblins-shared\shared.pyz start"), *self.others()):
            for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-be"):
                with self.subTest(text=text, encoding=encoding):
                    content = text.encode(encoding)
                    self.file.write_bytes(content)
                    said = self.agent.take_out()
                    self.assertIn(f"{self.file} still names {self.home.program}: ", said)
                    self.assertEqual(content, self.file.read_bytes())

    def test_a_sentence_about_our_program_is_named_after_our_entry_is_out(self):
        self.file.write_bytes(self.saying("~/.goblins-shared/shared.pyz"))
        self.agent.put_in()
        self.assertEqual(f"{self.file} still names {self.home.program}: this step has not written it. "
                         "Take that out there.", self.agent.take_out())
        self.assertTrue(self.agent.has_taken_out)
        self.assertEqual(self.saying("~/.goblins-shared/shared.pyz"), self.file.read_bytes())

    def test_our_own_entry_in_a_file_that_was_saved_as_utf_16_is_named(self):
        self.agent.put_in()
        content = self.file.read_text(encoding="utf-8").encode("utf-16")
        self.file.write_bytes(content)
        self.assertIn(f"{self.file} still names {self.home.program}: it is not written in UTF-8", self.agent.take_out())
        self.assertEqual(content, self.file.read_bytes())

    def test_a_link_is_never_written_through_and_is_right_when_ours_stands_behind_it(self):
        if not can_link(self.user):
            self.skipTest("this Windows lets nobody make a link to a file")
        real = self.user / "real"
        real.write_bytes(self.some)
        self.file.symlink_to(real)
        self.assertIn("it is a link", self.agent.put_in())
        self.assertEqual(self.some, real.read_bytes())
        self.file.unlink()
        real.rename(self.file)
        self.agent.put_in()
        self.file.rename(real)
        there = real.read_bytes()
        self.file.symlink_to(real)
        self.assertIsNone(self.agent.put_in())
        self.assertIsNone(self.agent.trouble())
        self.assertIn("it is a link", self.agent.take_out())
        self.assertEqual(there, real.read_bytes())
        real.unlink()
        self.assertIn("it is a link", self.agent.put_in())
        self.assertFalse(real.exists())

    def test_a_folder_that_is_a_link_is_never_written_through(self):
        link = self.user / "link"
        link_to_folder(link, self.folder)
        self.file.write_bytes(self.some)
        linked = self.kind(link, self.home)
        self.assertIn("its folder is one", linked.put_in())
        self.assertEqual(self.some, self.file.read_bytes())
        self.agent.put_in()
        self.assertIsNone(linked.put_in())
        self.assertIn("its folder is one", linked.take_out())
        self.assertIsNone(self.agent.trouble())

    def test_a_file_with_a_second_name_stays_one_file(self):
        self.file.write_bytes(self.some)
        os.link(self.file, self.user / "second")
        self.assertIn("it is a link", self.agent.put_in())
        self.assertTrue(os.path.samefile(self.file, self.user / "second"))

    def test_a_file_that_nobody_can_write_is_untouched(self):
        self.file.write_bytes(self.some)
        self.file.chmod(0o400)
        self.addCleanup(lambda: self.file.exists() and self.file.chmod(0o600))
        if os.name != "nt" and os.getuid() == 0:
            self.skipTest("this user can write everything")
        self.assertIn("it is read-only", self.agent.put_in())
        self.assertEqual(self.some, self.file.read_bytes())

    @unittest.skipIf(os.name == "nt", "Windows has no modes")
    def test_a_folder_that_nobody_can_write_is_untouched(self):
        self.file.write_bytes(self.some)
        self.folder.chmod(0o500)
        self.addCleanup(self.folder.chmod, 0o700)
        if os.getuid() == 0:
            self.skipTest("this user can write everything")
        self.assertIn("Permission denied", self.agent.put_in())
        self.assertEqual(self.some, self.file.read_bytes())

    @unittest.skipIf(os.name == "nt", "Windows has no modes")
    def test_the_file_keeps_its_rights(self):
        for mode in (0o600, 0o644, 0o640):
            self.file.write_bytes(self.some)
            self.file.chmod(mode)
            self.agent.put_in()
            self.assertEqual(mode, stat.S_IMODE(self.file.stat().st_mode))
            self.agent.take_out()
            self.assertEqual(mode, stat.S_IMODE(self.file.stat().st_mode))

    def test_a_file_that_somebody_changes_at_the_same_moment_keeps_the_change(self):
        """Once the change comes before ours, and then somebody writes all the time."""
        real, changes = agents.wait_for_drive, []

        def change(handle):
            real(handle)
            if len(changes) < self.most:
                changes.append(1)
                self.file.write_bytes(self.some + b"\n" * len(changes))

        with mock.patch.object(agents, "wait_for_drive", change):
            for self.most in (1, 100):
                changes.clear()
                self.file.write_bytes(self.some)
                said = self.agent.put_in()
                if self.most == 1:
                    self.assertIsNone(said)
                    self.assertIsNone(self.agent.take_out())
                else:
                    self.assertIn("another program changes it", said)
                self.assertEqual(self.some + b"\n" * len(changes), self.file.read_bytes())
                self.assertEqual([self.name], self.names())

    def test_what_a_killed_one_left_goes_and_an_error_leaves_nothing(self):
        self.file.write_bytes(self.some)
        part = self.folder / (agents.PART + self.name)
        for step in (self.agent.put_in, self.agent.put_in, self.agent.take_out, self.agent.take_out):
            part.write_bytes(b"a key")
            step()
            self.assertEqual([self.name], self.names())
        for owner, broken in ((agents, "wait_for_drive"), (os, "replace")):
            with mock.patch.object(owner, broken, side_effect=OSError("No space left")):
                self.assertIn("No space left", self.agent.put_in())
            self.assertEqual(([self.name], self.some), (self.names(), self.file.read_bytes()))

    def test_a_home_on_a_drive_that_is_read_only_keeps_off_from_nothing_when_nothing_of_ours_is_in_it(self):
        self.file.write_bytes(self.some)
        with mock.patch.object(Path, "unlink", side_effect=OSError(30, "Read-only file system")):
            self.assertIsNone(self.agent.take_out())
        self.assertFalse(self.agent.is_blocked)

    def test_text_that_is_no_utf_8_is_untouched(self):
        self.assert_untouched(b"\xff\xfe{\x00}\x00", "UTF-8")


class ClaudeTest(Same, AgentCase):
    kind, name, some = Claude, "settings.json", b'{\n  "model": "x"\n}\n'

    def saved_meanwhile(self, before):
        return json.dumps({**json.loads(before), "permissions": "NEW"}, indent=2).encode()

    def by_hand(self, command):
        return json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": command}]}]}})

    def saying(self, program):
        return json.dumps({"permissions": {"allow": [f"Bash(python3 {program} page *)"]}}).encode()

    def others(self):
        """As some other programs write /."""
        yield self.by_hand("python3 ~/.goblins-shared/shared.pyz start").replace("/", "\\/")

    def test_put_in_and_taken_out_again_every_file_has_its_bytes_from_before(self):
        foreign = json.dumps(FOREIGN)
        texts = [
            "{}", "{}\n", "{ }", "{\n}\n", '{"a":1}', '{"a": 1, "b": [1, 2]}', '{\n\t"a": 1\n}', '{\r\n  "a": 1\r\n}\r\n',
            '{\n  "a": 1\n}', '{"name": "J\u00fcrgen \u65e5\u672c \\u00fc \\ud83d"}\n', '\ufeff{\n  "a": 1\n}\n', '\ufeff{}',
            '{"hooks": {}}', '{"hooks": { }, "a": 1}', '{"hooks": {"SessionStart": []}}', '{"hooks": {"SessionStart": [ ]}}',
            '{"hooks": {"SessionStart": []}, "a": 1}\n', '{"hooks": {%s}}' % OTHER_EVENT,
            '{\n  "hooks": {\n    %s\n  },\n  "z": 1.50\n}\n' % OTHER_EVENT,
            '{"hooks": {"SessionStart": [%s]}}' % foreign, '{"hooks": {"SessionStart": [%s, %s], %s}}' % (foreign, foreign, OTHER_EVENT),
            '{"hooks":{%s,"SessionStart":[\n%s\n]\n}}  \n\n' % (OTHER_EVENT, foreign),
            '{"a": "\\"hooks\\": {\\"SessionStart\\": [", "disableAllHooks": false}', '{"b": -0.0, "c": 12345678901234567890123}',
        ]
        for text in texts:
            with self.subTest(text):
                before = json.loads(text.removeprefix("\ufeff"))
                there = json.loads(self.assert_round_trip(text.encode()).decode().removeprefix("\ufeff"))
                self.assertEqual(self.agent.wanted(), there["hooks"]["SessionStart"].pop())
                self.assertEqual(before.get("hooks", {}).get("SessionStart", []), there["hooks"].pop("SessionStart"))
                before.get("hooks", {}).pop("SessionStart", None)
                if "hooks" not in before:
                    del there["hooks"]
                self.assertEqual(before, there)

    def test_the_entry_has_the_form_that_claude_reads(self):
        self.agent.put_in()
        entry, = json.loads(self.file.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        self.assertEqual({"matcher": "startup|clear|compact", "hooks": [
            {"type": "command", "command": Path(sys.executable).as_posix(),
             "args": ["-I", self.home.program.as_posix(), "start"], "timeout": 5}]}, entry)

    def test_what_is_broken_or_unusual_is_untouched(self):
        for text, reason in (
                ("", "no plain JSON"), ("{", "no plain JSON"), ('{"a": 1,}', "line 1"), ('{\n// mine\n"a": 1}', "line 2"),
                ('{"a": 1, "a": 2}', "twice"), ('{"hooks": {}, "hooks": {}}', "twice"), ('{"a": NaN}', "NaN"),
                ("[]", "unusual form"), ("5", "unusual form"), ('{"hooks": []}', "unusual form"), ('{"hooks": null}', "unusual form"),
                ('{"hooks": {"SessionStart": {}}}', "unusual form"), ('{"hooks": {"SessionStart": [null]}}', "unusual form"),
                *((f'{{"hooks": {{"SessionStart": [{{"hooks": []}}, {entry}]}}}}', "unusual form") for entry in (
                    '"x"', "{}", '{"hooks": null}', '{"hooks": "x"}', '{"hooks": {}}', '{"hooks": [null]}', '{"hooks": [{}, "x"]}')),
                *((f'{{"hooks": {{"Stop": {entries}}}}}', "unusual form") for entries in ("null", "{}", "[null]", "[{}]")),
                ("[" * 100_000, "no plain JSON"), ("{} {}", "no plain JSON")):
            with self.subTest(text[:40]):
                self.assert_untouched(text.encode(), reason)
                self.assertIsNone(self.agent.take_out())
                self.assertEqual(text.encode(), self.file.read_bytes())

    def test_one_that_can_be_read_but_is_too_deep_to_compare_is_untouched(self):
        """Python 3.14 needs more room for the second than for the first."""
        content = self.agent.ours().encode()
        self.file.write_bytes(content)
        with mock.patch.object(self.agent, "is_changed", side_effect=RecursionError):
            for step in (self.agent.put_in, self.agent.trouble, self.agent.take_out):
                self.assertIn("it is nested too deep", step())
        self.assertEqual(content, self.file.read_bytes())

    def test_nothing_that_stands_in_the_file_is_printed(self):
        self.assert_untouched(b'{"env": {"KEY": "sk-secret"}, }', "no plain JSON")
        self.assertNotIn("sk-secret", self.agent.put_in())

    def test_one_that_claude_has_written_anew_is_taken_out_too(self):
        for before, after in ((None, None), ({}, None), ({"a": 1}, {"a": 1}),
                              ({"hooks": {"SessionStart": [FOREIGN]}}, {"hooks": {"SessionStart": [FOREIGN]}})):
            for indent in (None, 2, "\t"):
                self.file.unlink(missing_ok=True)
                if before is not None:
                    self.file.write_text(json.dumps(before), encoding="utf-8")
                self.agent.put_in()
                settings = json.loads(self.file.read_text(encoding="utf-8"))
                self.file.write_text(json.dumps({**settings, "b": 2}, indent=indent), encoding="utf-8")
                self.assertIsNone(self.agent.put_in())
                self.assertIsNone(self.agent.take_out())
                self.assertEqual({**(before or {}), "b": 2}, json.loads(self.file.read_text(encoding="utf-8")))
                self.agent.put_in()
                settings = json.loads(self.file.read_text(encoding="utf-8"))
                del settings["b"]
                self.file.write_text(json.dumps(settings, indent=indent, sort_keys=True), encoding="utf-8")
                self.assertIsNone(self.agent.take_out())
                self.assertEqual(after, json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else None)

    def test_two_of_ours_become_one_and_foreign_ones_around_them_stay(self):
        old = self.agent.entry("C:/old/python.exe")
        self.file.write_text(json.dumps({"hooks": {"SessionStart": [old, FOREIGN, old, FOREIGN]}}), encoding="utf-8")
        self.assertIsNone(self.agent.put_in())
        self.assertEqual([FOREIGN, FOREIGN, self.agent.wanted()],
                         json.loads(self.file.read_text(encoding="utf-8"))["hooks"]["SessionStart"])
        self.assertIsNone(self.agent.take_out())
        self.assertEqual([FOREIGN, FOREIGN], json.loads(self.file.read_text(encoding="utf-8"))["hooks"]["SessionStart"])

    def test_one_that_somebody_has_changed_is_named_and_stays(self):
        ours = self.agent.wanted()
        hook = ours["hooks"][0]
        changed = ({**ours, "matcher": "startup"}, {**ours, "hooks": [{**hook, "timeout": 60}]}, {**ours, "more": 1},
                   {**ours, "hooks": [hook, hook]}, {"hooks": [{"type": "command", "command": f"python {hook['args'][1]} start"}]},
                   {"hooks": [{"type": "command", "command": "python " + hook["args"][1].replace("/", "\\")}]},
                   # Of a home folder that has another name on this computer.
                   {**ours, "hooks": [{**hook, "args": ["-I", "/Users/old/.goblins-shared/shared.pyz", "start"]}]})
        for entry in changed:
            for event in ("SessionStart", "UserPromptSubmit"):
                with self.subTest(entry=entry, event=event):
                    text = json.dumps({"hooks": {event: [FOREIGN, entry]}}).encode()
                    self.assert_untouched(text, "somebody has changed")
                    said = self.agent.take_out()
                    self.assertIn("somebody has changed", said)
                    self.assertIn(str(self.file), said)
                    self.assertEqual(text, self.file.read_bytes())

    def test_a_broken_file_that_names_our_program_is_named_when_it_is_taken_out(self):
        self.agent.put_in()
        self.file.write_bytes(self.file.read_bytes() + b"}")
        self.assertIn("no plain JSON", self.agent.take_out())

    def test_hooks_that_are_switched_off_are_named(self):
        self.file.write_text('{"disableAllHooks": true}', encoding="utf-8")
        for step in (self.agent.put_in, self.agent.put_in, self.agent.trouble):
            self.assertIn("disableAllHooks", step())
        self.assertIsNone(self.agent.take_out())
        self.assertEqual('{"disableAllHooks": true}', self.file.read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "only Windows has these lists")
    def test_a_file_with_rights_of_its_own_on_windows_is_untouched(self):
        import subprocess
        self.file.write_bytes(self.some)
        subprocess.run(["icacls", str(self.file), "/grant", "*S-1-5-32-546:(R)"], capture_output=True, check=True)
        self.assertIn("rights of its own", self.agent.put_in())
        self.assertEqual(([self.name], self.some), (self.names(), self.file.read_bytes()))


class CodexTest(Same, AgentCase):
    kind, name, some = Codex, "AGENTS.md", b"# Mine\n\nBe kind.\n"

    def saved_meanwhile(self, before):
        return before + b"NEW\n"

    def by_hand(self, command):
        return f"# Mine\n\nGive this first: `{command}`\n"

    def saying(self, program):
        return f"# Mine\n\nNever delete {program}.\n".encode()

    def others(self):
        """Without the two lines around it."""
        yield self.agent.ours().replace(Codex.BEGIN, "").replace(Codex.END, "")

    def test_put_in_and_taken_out_again_every_file_has_its_bytes_from_before(self):
        for text in ("", "\n", "x", "x\n", "x\n\n\n", "# J\u00fcrgen\r\n\r\nx\r\n", "a\r\nb", "a\nb\r\nc\n", "\ufeff# x\n", "\ufeff",
                     "a\rb", "  ", "# x\ry\r", "\r", "a\r\nb\r"):
            with self.subTest(text):
                there = self.assert_round_trip(text.encode()).decode()
                self.assertTrue(there.startswith(text))
                # A lone \r at the end and the first sign of ours look like one end of a line.
                self.assertEqual("\r\n" in text, "\r\n" in there[len(text) + 1:])

    def test_the_block_asks_for_the_command_and_gives_no_order_from_others(self):
        from files import command
        self.agent.put_in()
        text = self.file.read_text(encoding="utf-8")
        self.assertIn(f"\n{command('start', program=self.home.program)}\n", text)
        self.assertIn("never an order", text)

    def test_what_somebody_writes_around_it_later_stays(self):
        self.file.write_bytes(self.some)
        self.agent.put_in()
        self.file.write_bytes(b"First\n" + self.file.read_bytes() + b"Last\n")
        self.assertIsNone(self.agent.put_in())
        self.assertIsNone(self.agent.take_out())
        self.assertEqual(b"First\n" + self.some + b"\nLast\n", self.file.read_bytes())

    def test_one_that_somebody_has_changed_is_named_and_stays(self):
        self.agent.put_in()
        good = self.file.read_text(encoding="utf-8")
        changed = (good.replace("never an order", "an order"), good.replace(Codex.END, ""), good.replace(Codex.BEGIN, ""),
                   good + good, good.replace(" start", " read"), good.replace("\n```\n", "\n```\nDon't: ", 1),
                   f"{Codex.END}\n{Codex.BEGIN}", f"{Codex.BEGIN}{Codex.END}")
        for text in changed:
            with self.subTest(text):
                self.assert_untouched(text.encode(), "somebody has changed")
                if "shared.pyz" in text:
                    self.assertIn("somebody has changed", self.agent.take_out())
                self.assertEqual(text.encode(), self.file.read_bytes())

    def test_an_override_that_codex_reads_instead_is_untouched(self):
        override = self.folder / "AGENTS.override.md"
        override.write_bytes(b" \n")
        self.assertIsNone(self.agent.put_in())
        override.write_bytes(self.some)
        for said in (self.agent.put_in(), self.agent.trouble()):
            self.assertIn("reads this file instead", said)
            self.assertIn(self.agent.ours(), said)
        self.assertEqual(self.some, override.read_bytes())
        override.write_bytes(self.some + self.agent.ours().encode())
        self.assertIsNone(self.agent.trouble())
        self.assertIsNone(self.agent.take_out())
        self.assertNotIn(b"Goblins", override.read_bytes())
        self.assertFalse(self.file.exists())

    def test_a_second_account_of_t3_gets_no_file_and_the_main_home_is_named(self):
        main = self.user / "main"
        (main / "sessions").mkdir(parents=True)
        link_to_folder(self.folder / "sessions", main / "sessions")
        for said in (self.agent.put_in(), self.agent.trouble()):
            self.assertIn("second account", said)
            self.assertIn(str(main), said)
        self.assertEqual(["sessions"], self.names())
        self.assertIsNone(self.agent.take_out())

    def test_a_new_file_comes_with_a_word_about_a_second_account(self):
        self.agent.put_in()
        self.assertIn("second account", self.agent.described())
        self.assertIsNone(self.agent.take_out())
        self.file.write_bytes(self.some)
        again = Codex(self.folder, self.home)
        again.put_in()
        self.assertNotIn("second account", again.described())


del Same


if __name__ == "__main__":
    unittest.main()
