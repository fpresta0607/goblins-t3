"""The folder of shared work: who can read it, what lies in it, and which names it takes."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared_world import World
from test_shared_chat import ProgramCase

import files
import private
from home import Home


class PrivateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "shared"
        (self.folder / "below").mkdir(parents=True)
        (self.folder / "below" / "old.txt").write_text("x", encoding="utf-8")

    @unittest.skipUnless(os.name == "nt", "only Windows has these lists")
    def test_one_rule_for_this_user_holds_for_everything_below_on_windows(self):
        old = self.folder / "below" / "old.txt"
        for file in (self.folder, old):
            subprocess.run(["icacls", str(file), "/grant", "*S-1-1-0:(F)"], capture_output=True, check=True)
        private.make_private(self.folder)
        (self.folder / "new.txt").write_text("x", encoding="utf-8")
        for file in (self.folder, old, self.folder / "new.txt"):
            shown = subprocess.run(["icacls", str(file)], capture_output=True, text=True, check=True).stdout
            self.assertEqual(1, shown.count(":("), shown)
            self.assertIn(f"\\{os.environ['USERNAME']}:(".casefold(), shown.casefold())
            self.assertEqual(file != self.folder, "(I)" in shown)

    @unittest.skipIf(os.name == "nt", "Windows has no modes")
    def test_the_folder_is_open_only_for_this_user(self):
        self.folder.chmod(0o755)
        private.make_private(self.folder)
        self.assertEqual(0o700, self.folder.stat().st_mode & 0o777)

    @unittest.skipUnless(sys.platform == "darwin", "only a Mac has rights beside the mode")
    def test_rights_that_a_mac_passes_on_from_the_folder_above_are_gone(self):
        """Who shares the folder above gives them to everything new in it."""
        def shown(file):
            return subprocess.run(["/bin/ls", "-lde", file], capture_output=True, text=True, check=True).stdout

        given = "everyone allow list,search,read,file_inherit,directory_inherit"
        subprocess.run(["/bin/chmod", "+a", given, self.folder], capture_output=True, check=True)
        ours = self.folder / "ours"
        ours.mkdir(mode=0o700)
        self.assertIn("everyone inherited allow", shown(ours))
        private.make_private(ours)
        (ours / "new.txt").write_text("x", encoding="utf-8")
        for file in (ours, ours / "new.txt"):
            self.assertNotIn("everyone", shown(file))

    @unittest.skipIf(os.name == "nt", "Windows has no modes")
    def test_a_mac_takes_them_off_only_when_there_are_some_and_refuses_a_folder_that_keeps_them(self):
        """With a stand-in for its two commands. A chat may look at the folder, but perhaps not change it."""
        itself = b"drwx------+ 3 ada staff 96 Dec 27 12:43 shared\n"
        with_right = itself + b" 0: group:everyone inherited allow list,search\n"
        look, take_off = ["/bin/ls", "-lde", self.folder], ["/bin/chmod", "-N", self.folder]
        for what, answers, asked in (("none there", [itself], [look]),
                                     ("taken off", [with_right, b"", itself], [look, take_off, look]),
                                     ("kept", [with_right, b"", with_right], [look, take_off, look]),
                                     ("no answer", [b"", b"", b""], [look, take_off, look])):
            with self.subTest(what), mock.patch.object(sys, "platform", "darwin"), mock.patch(
                    "subprocess.run", side_effect=[mock.Mock(stdout=answer) for answer in answers]) as run:
                if what in ("kept", "no answer"):
                    self.assertIn("cannot be made readable for this user only", self.refused(self.folder))
                else:
                    private.make_private(self.folder)
                self.assertEqual(asked, [call.args[0] for call in run.call_args_list])

    def refused(self, folder):
        with self.assertRaises(files.Refusal) as refusal:
            private.make_private(folder)
        return str(refusal.exception)

    def test_a_link_and_a_file_are_refused(self):
        link = self.folder.with_name("link")
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.folder)], capture_output=True, check=True)
        else:
            link.symlink_to(self.folder)
        self.assertIn("is a link or no folder", self.refused(link))
        self.assertIn("is a link or no folder", self.refused(self.folder / "below" / "old.txt"))

    def test_a_folder_of_somebody_else_is_refused(self):
        somebody_else = mock.patch.object(private, "look", lambda _: ("S-1-5-21-1", "")) if os.name == "nt" else (
            mock.patch("os.getuid", lambda: os.stat(self.folder).st_uid + 1))
        with somebody_else:
            self.assertIn("belongs to somebody else", self.refused(self.folder))

    def test_a_disk_that_does_not_keep_rights_is_refused(self):
        """A stick, or the folder of a Linux on this PC."""
        real = os.lstat
        takes_no_rights = mock.patch.object(private, "look", lambda _: (private.this_user(), "")) if os.name == "nt" else (
            mock.patch("os.lstat", lambda path: mock.Mock(st_mode=real(path).st_mode | 0o077, st_uid=os.getuid())))
        with takes_no_rights:
            self.assertIn("does not keep rights", self.refused(self.folder))


class LockTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Windows moves no folder in which a file is open")
    def test_a_lock_whose_file_was_moved_away_meanwhile_is_not_taken(self):
        """Two would hold it then: this one the old file, and the next one the new file."""
        with tempfile.TemporaryDirectory() as folder:
            home, moved = Path(folder) / "home", Path(folder) / "moved"
            home.mkdir()

            def move():
                if home.exists() and not moved.exists():
                    home.rename(moved)
                    home.mkdir()
                    first.__exit__(None, None, None)

            first = files.lock(home / "lock", 0)
            first.__enter__()
            with files.lock(home / "lock", 5, while_waiting=move), self.assertRaises(files.Busy):
                with files.lock(home / "lock", 0):
                    pass


class NameTest(unittest.TestCase):
    def test_a_name_that_cannot_be_a_file_everywhere_is_no_name(self):
        for text in ("", "Shop", "my shop", "my_shop", "../x", "x/y", "-x", "a.b", "caf\u00e9", "x" * 41, "con", "nul", "com1",
                     "lpt9"):
            with self.subTest(text), self.assertRaises(files.argparse.ArgumentTypeError):
                files.plain_name(text)
        for text in ("a", "my-shop", "2-shops", "com10", "console", "x" * 40):
            self.assertEqual(text, files.plain_name(text))


class FolderTest(ProgramCase):
    @unittest.skipUnless(os.name == "nt", "only Windows has these lists")
    def test_the_one_rule_of_the_folder_is_the_only_one_of_everything_in_it(self):
        self.world.backup()
        for file in self.world.root.rglob("*"):
            shown = subprocess.run(["icacls", str(file)], capture_output=True, text=True, check=True).stdout
            self.assertEqual((1, True), (shown.count(":("), "(I)" in shown), shown)

    def test_everything_of_one_key_lies_in_its_one_folder(self):
        self.world.start()
        self.command("read")
        self.command("add-fact", "One")
        self.assertEqual({"inbox", "answers", "chats"}, {one.name for one in Path(self.member["folder"]).iterdir()})
        outside = [one for one in self.world.root.rglob("*") if one.is_file() and self.world.data / "keys" not in one.parents]
        expected = {"shared.pyz", "settings.json", "chosen.json", "lock", "report.log", "main.db", "main.db-wal",
                    "main.db-shm", "harbor.json"}
        if sys.platform == "darwin":
            expected.add("flushed")
        self.assertEqual(expected, {one.name for one in outside})

    def test_a_key_whose_folder_is_gone_was_closed_and_its_folder_is_not_made_again(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        folder = Path(self.member["folder"])
        shutil.move(folder, self.world.folder / "closed")
        for step in (["read"], ["add-fact", "One"]):
            lines, result = self.command(*step)
            self.assertEqual(("refused", 3), (lines[0]["state"], result.returncode))
            self.assertEqual("this project is not open to this machine any more, and nothing was handed in",
                             lines[0]["reason"])
        self.assertFalse(folder.exists())

    def test_a_chat_of_a_project_that_is_not_switched_on_gets_nothing(self):
        self.world.start()
        lines, result = self.command("read", project="castle")
        self.assertEqual(1, len(lines))
        self.assertEqual("shared work is not switched on for castle on this PC", lines[0]["reason"])
        result = subprocess.run([sys.executable, str(self.world.root / "shared.pyz"), "read"], capture_output=True, text=True,
                                env=self.world.variables())
        self.assertIn("--project", result.stderr)
        page = self.world.step("page", "--project", "castle", is_checked=False)
        self.assertEqual((1, "", "shared work is not switched on for castle on this PC\n"),
                         (page.returncode, page.stdout, page.stderr))

    def test_a_chat_gets_nothing_of_another_project_in_any_way_to_ask(self):
        owner, castle = self.world.add_project("castle")
        self.world.start()
        there = self.world.chat(castle)
        there.read()
        fact = there.ask("add_fact", text="The secret door")["item"]
        self.command("read")
        for arguments in (["read"], ["read", fact], ["read", fact, "--history"], ["search", "secret door"],
                          ["search", "--all", "secret door"]):
            shown = self.command(*arguments)[1].out
            self.assertNotIn("The secret door", shown)
            if fact not in arguments:
                self.assertNotIn(fact, shown)

    def test_a_folder_too_deep_for_its_longest_name_is_refused_and_not_begun(self):
        if os.name != "nt":
            self.skipTest("only Windows counts the whole path")
        world = World()
        self.addCleanup(world.close)
        # The folder itself still fits, the longest name in it does not.
        world.user = world.folder / ("x" * (259 - 100 - len(str(world.folder))))
        world.user.mkdir()
        result = world.step("on", "--project", "harbor", "--person", "Ada", "--machine", "desk", is_checked=False)
        if self.allows_long_paths(world.user):
            self.assertEqual((0, ""), (result.returncode, result.stderr))
        else:
            self.assertIn("lies too deep", result.stderr)
            self.assertEqual([], list(world.user.iterdir()))

    @staticmethod
    def allows_long_paths(folder):
        """A setting of Windows: off on most computers, and on at GitHub."""
        try:
            (folder / ("x" * 200)).touch()
        except OSError:
            return False
        return True

    def test_the_longest_name_is_as_long_as_the_program_says(self):
        self.world.start()
        self.command("read")
        chat = self.world.chat(self.member)
        saved = chat.request("add_fact", text="One")
        path = chat.open / f"{saved['request']['request']}.json.part"
        self.assertEqual(Home.__init__.__globals__["LONGEST_NAME"], len(str(path.relative_to(self.world.root))))

    def test_no_key_stands_in_anything_that_is_printed_or_reported(self):
        """Also when something fails whose path holds the key."""
        self.world.start()
        inbox = Path(self.member["folder"]) / "inbox"
        printed = self.command("read")[1]
        shown = [printed.out, printed.errors, *(self.world.step(step).stdout for step in ("backup",))]
        self.world.kill()
        shutil.rmtree(self.owner["folder"])
        Path(self.owner["folder"]).write_text("in the way", encoding="utf-8")
        for file in inbox.parent.glob("chats/*/seen.json"):
            file.unlink()
            file.mkdir()
        self.world.start()
        self.world.wait_for(lambda: "is blocked" in self.world.report())
        failed = self.command("read")[1]
        self.world.kill()
        on = self.world.step("on", is_checked=False)
        self.assertNotEqual(0, on.returncode)
        shown += [failed.out, failed.errors, on.stdout, on.stderr, self.world.report(),
                  (self.world.folder / "output.log").read_text(encoding="utf-8")]
        for key in (self.owner["key"], self.member["key"]):
            self.assertNotIn(key, "".join(shown))
        self.assertIn("<ID>", failed.out)
        self.assertIn("<ID>", on.stderr)

    def test_an_id_that_is_none_never_becomes_part_of_a_path(self):
        file = self.world.root / "keys" / "harbor.json"
        for key in ("../../x", self.member["key"].upper(), 5, None):
            file.write_text(json.dumps({"key": key}), encoding="utf-8")
            with self.subTest(key):
                self.assertIn("not switched on", self.command("read")[0][0]["reason"])


if __name__ == "__main__":
    unittest.main()
