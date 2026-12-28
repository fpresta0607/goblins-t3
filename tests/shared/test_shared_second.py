"""The step `link`, and which PC a second machine follows."""

import contextlib
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unittest

from shared_steps import kills
from shared_world import PYTHON, RUN, World, words_for
from test_shared_chat import ProgramCase

import pack
from files import Refusal, lock, now, when_free

LINK = ("link", "--machine", "laptop", "--ssh", "laptop")


class SecondCase(ProgramCase):
    options = {"is_linked": True}

    def link(self, *arguments, world=None):
        return (world or self.world).step(*LINK, *arguments).stdout

    def close(self, *arguments, world=None):
        return (world or self.world).step("link", "--machine", "laptop", "--off", *arguments).stdout

    def refused(self, *arguments, world=None):
        """It changes nothing here."""
        world = world or self.world
        before = world.settings(), self.keys(world)
        result = world.step(*arguments, is_checked=False)
        self.assertEqual(1, result.returncode, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(before, (world.settings(), self.keys(world)))
        return result.stderr

    @staticmethod
    def keys(world):
        """The keys for the other machine that the database knows, and whether each was taken back."""
        with contextlib.closing(world.database()) as database:
            return dict(database.execute("SELECT id, taken_back FROM keys WHERE way LIKE 'ssh:%'").fetchall())

    def open_there(self, world=None, machine="laptop"):
        return (world or self.world).settings()["machines"][machine]["keys"]

    def there(self, world=None):
        """The folder of this home on the other machine."""
        world = world or self.world
        return world.far_user / ".goblins-shared" / f"home-{world.settings()['home']}"

    def far_chat(self, name="far", project="harbor", world=None, wait=15):
        folder = self.there(world) / "keys" / self.open_there(world)[project]
        return self.world.chat({"folder": folder}, name, wait)

    def hand_in(self, text, project="harbor", name="far"):
        """A chat there writes this down while nobody answers."""
        chat = self.far_chat(name, project, wait=0)
        chat._see([])
        self.assertEqual("unknown", chat.ask("add_fact", text=text)["state"])
        return chat

    def facts(self, world=None):
        with contextlib.closing((world or self.world).database()) as database:
            return {row[0] for row in database.execute("SELECT text FROM versions")}


class LinkStepTest(SecondCase):
    def test_one_step_opens_a_project_there_and_prints_the_command_for_chats_there(self):
        self.world.add_project("castle")
        shown = self.link("--project", "harbor", "--project", "castle")
        self.world.start()
        # The helper lays the file of these commands anew before it answers, and a Windows in its place opens none then.
        self.world.wait_for(lambda: self.far_chat().read()["state"] == "read")
        for project in ("harbor", "castle"):
            line, = (line for line in shown.splitlines() if line.endswith(f"page --project {project}"))
            there = str(self.world.far_user)

            def give(line):
                return subprocess.run(shlex.split(line), capture_output=True, encoding="utf-8",
                                      env=self.world.variables(HOME=there, USERPROFILE=there)).stdout

            on_the_page = re.search(r"^`(?!& )(.*)`$", give(line), re.MULTILINE)[1]
            self.assertIn(f" <command> --project {project}", on_the_page)
            self.assertEqual("read", json.loads(give(on_the_page.replace("<command>", "read")))["state"])
        files = {file.name for file in self.there().iterdir()}
        self.assertEqual({"shared.pyz", "linked", "projects.json", "keys", "lock"}, files)
        self.assertEqual(self.open_there(), json.loads((self.there() / "projects.json").read_text(encoding="utf-8")))
        if os.name != "nt":
            self.assertEqual(0o700, self.there().parent.stat().st_mode & 0o777)

    def test_another_project_later_keeps_the_keys_that_are_open(self):
        self.world.add_project("castle")
        self.link("--project", "harbor")
        first = self.open_there()
        machine = (self.world.far_user / ".goblins-shared" / "machine").read_text(encoding="utf-8")
        self.world.step("link", "--machine", "laptop", "--project", "castle")
        self.assertEqual(first["harbor"], self.open_there()["harbor"])
        self.assertEqual({"harbor", "castle"}, set(self.open_there()))
        self.assertEqual(machine, self.world.settings()["machines"]["laptop"]["id"])
        listed = self.world.step("link").stdout
        self.assertIn("laptop, which `ssh` reaches as laptop. Open to it: harbor, castle", listed)

    def test_another_entry_for_the_same_machine_changes_only_how_it_is_reached(self):
        self.link("--project", "harbor")
        before = self.world.settings()["machines"]["laptop"]
        self.world.step("link", "--machine", "laptop", "--ssh", "ada@laptop")
        self.assertEqual({**before, "ssh": "ada@laptop"}, self.world.settings()["machines"]["laptop"])

    def test_nothing_that_the_other_machine_answers_opens_anything_else(self):
        self.world.add_project("castle")
        own, own_castle = self.member["key"], self.owner["key"]
        good = "a" * 32
        self.world.constants["line.SILENT_SECONDS"] = 3
        for ready in ('["ready"]', '["busy"]', "7", "[]", '"ready"', json.dumps(["ready", "x", "python", "file", {}]),
                      json.dumps(["ready", good, "python", "file", []]), json.dumps(["ready", good, 1, 2, {}]),
                      json.dumps(["ready", good, "python", "file", {"harbor": good}]) + "\nno"):
            with self.subTest(ready):
                self.answers_with(ready)
                self.refused(*LINK, "--project", "harbor") if "file" not in ready else self.assertNotIn(
                    "Traceback", self.world.step(*LINK, "--project", "harbor", is_checked=False).stderr)
                self.world.write_settings({**self.world.settings(), "machines": {}})
                self.world.step("on")
        # Keys that are known here already are never taken, and none for two projects.
        self.answers_with(json.dumps(["ready", good, "python", "file", {"harbor": own, "castle": own_castle}]) + '\n["done"]')
        self.link("--project", "harbor", "--project", "castle")
        self.assertFalse({own, own_castle, good} & set(self.open_there().values()))
        self.world.write_settings({**self.world.settings(), "machines": {}})
        # By now this database knows the other one.
        new = "c" * 32
        self.answers_with(json.dumps(["ready", good, "python", "file", {"harbor": new, "castle": new}]) + '\n["done"]')
        self.link("--project", "harbor", "--project", "castle")
        keys = self.open_there()
        self.assertEqual((new, 2), (keys["harbor"], len(set(keys.values()))))

    def answers_with(self, lines):
        script = (f"import sys; sys.stdin.readline(); print('[\"machine\", null]', flush=True); sys.stdin.readline(); "
                  f"print({lines!r}, flush=True); sys.stdin.read()")
        self.world.constants["line.find_ssh"] = [PYTHON, "-c", script]

    def test_what_is_missing_or_wrong_is_named_before_anything_is_sent(self):
        for arguments, reason in (
                (["link", "--machine", "laptop", "--project", "harbor"], "--ssh"),
                ([*LINK], "--project"),
                ([*LINK, "--project", "castle"], "no project castle on this PC"),
                (["link", "--machine", "desk", "--ssh", "laptop", "--project", "harbor"], "the name of this PC"),
                (["link", "--machine", "laptop", "--ssh=-oProxyCommand=x", "--project", "harbor"], "no name for ssh"),
                (["link", "--machine", "laptop", "--off"], "no machine with the name laptop"),
                (["link", "--project", "harbor"], "--machine")):
            with self.subTest(arguments):
                self.assertIn(reason, self.refused(*arguments))
        self.assertFalse(self.world.far_user.joinpath(".goblins-shared").exists())

    def test_each_machine_has_one_name_and_each_name_one_machine(self):
        self.link("--project", "harbor")
        before = self.snapshot(self.world.far_user)
        self.assertIn("linked already, with the name laptop", self.refused(
            "link", "--machine", "notebook", "--ssh", "laptop", "--project", "harbor"))
        other = self.world.machines / "other"
        other.mkdir()
        self.assertIn("this is another machine", self.refused(
            "link", "--machine", "laptop", "--ssh", "other", "--project", "harbor"))
        self.assertEqual([], list(other.iterdir())[1:])
        self.assertEqual(before, self.snapshot(self.world.far_user))

    @staticmethod
    def snapshot(folder):
        return {str(file.relative_to(folder)): file.read_bytes() for file in folder.rglob("*")
                if file.is_file() and file.name not in ("helper.pid", "lock")}

    def test_the_program_that_starts_during_a_link_goes_by_the_new_settings(self):
        """It waits for the lock, and what it had read before that would take the new key back."""
        with lock(self.world.data / "lock", 0):
            self.world.start(is_ready=False)
            time.sleep(1.5)
            settings = self.world.settings()
            settings["machines"]["laptop"] = {"id": "b" * 32, "ssh": None, "keys": {"harbor": "e" * 32}}
            self.world.write_settings(settings)
        self.world.wait_for(self.world._is_answering)
        self.assertIn("laptop is left out", self.world.report())
        self.world.kill()
        self.assertEqual({"e" * 32: 0}, self.keys(self.world))

    def test_a_login_script_that_prints_something_is_quoted(self):
        script = "print('Welcome to \\x1b[1mlaptop', flush=True); import sys; sys.stdin.read()"
        self.world.constants["line.find_ssh"] = [PYTHON, "-c", script]
        shown = self.refused(*LINK, "--project", "harbor")
        self.assertIn("a login script there prints this", shown)
        self.assertIn("Welcome to \\x1b[1mlaptop", shown)

    def test_why_there_is_no_line_is_the_last_line_of_ssh(self):
        script = "import sys; sys.exit('** a warning\\nno route to laptop\\n** another warning')"
        self.world.constants["line.find_ssh"] = [PYTHON, "-c", script]
        self.assertIn("laptop is not linked: no route to laptop. Put this right", self.refused(*LINK, "--project", "harbor"))


class CloseTest(SecondCase):
    def setUp(self):
        super().setUp()
        self.castle, _ = self.world.add_project("castle")
        self.link("--project", "harbor", "--project", "castle")
        self.first = self.open_there()

    def test_one_project_is_closed_and_opened_again_with_a_new_key(self):
        self.world.start()
        chat = self.far_chat()
        chat.read()
        chat.ask("claim", task=chat.ask("add_task", title="Paint")["task"])
        self.world.kill()
        shown = self.close("--project", "harbor")
        self.assertIn("The folder of harbor there is removed", shown)
        self.assertNotIn("Our folder", shown)
        self.assertEqual({self.first["harbor"]: 1, self.first["castle"]: 0}, self.keys(self.world))
        self.assertEqual({self.first["castle"]}, {one.name for one in (self.there() / "keys").iterdir()})
        with self.assertRaises(Refusal):
            self.world.chat({"folder": self.there() / "keys" / self.first["harbor"]})
        with contextlib.closing(self.world.database()) as database:
            self.assertEqual("key taken back", database.execute("SELECT ended FROM claims").fetchone()[0])
        self.link("--project", "harbor")
        self.assertNotEqual(self.first["harbor"], self.open_there()["harbor"])
        self.world.start()
        self.assertEqual("read", self.far_chat().read()["state"])

    def test_a_project_that_is_named_twice_is_opened_and_closed_once(self):
        twice = ("--project", "harbor", "--project", "harbor")
        self.close(*twice)
        self.assertEqual({"castle"}, set(self.open_there()))
        self.link(*twice)
        self.assertEqual({"castle", "harbor"}, set(self.open_there()))

    def test_the_whole_machine_leaves_nothing_of_ours_there(self):
        self.close()
        self.assertEqual({}, self.world.settings()["machines"])
        self.assertEqual({1}, set(self.keys(self.world).values()))
        self.assertFalse((self.world.far_user / ".goblins-shared").exists())

    def test_what_a_killed_link_has_left_goes_with_the_next_one(self):
        root = self.there().parent
        for end in ("", ".part"):
            (root / f"machine-{self.world.settings()['home']}{end}").write_text("a" * 32, encoding="utf-8")
        self.link()
        self.assertEqual({"machine", self.there().name}, {one.name for one in root.iterdir()})

    def test_what_a_killed_link_of_another_home_has_left_goes_with_the_last_home(self):
        for name in ("machine-" + "b" * 32, "machine-" + "b" * 32 + ".part"):
            (self.world.far_user / ".goblins-shared" / name).write_text("a" * 32, encoding="utf-8")
        self.close()
        self.assertFalse((self.world.far_user / ".goblins-shared").exists())

    def test_a_log_that_another_program_still_reads_ends_no_step_halfway(self):
        """On Windows it cannot be deleted as long as that lasts, and by then everything is removed there."""
        ended = []
        with (self.world.data / "link-laptop.log").open("rb"):
            step = threading.Thread(target=lambda: ended.append(self.close()))
            step.start()
            self.world.wait_for(lambda: not (self.world.far_user / ".goblins-shared").exists())
            time.sleep(1)
        step.join()
        self.assertIn("Everything is closed to laptop", ended[0])

    @unittest.skipUnless(os.name == "nt", "only Windows holds a file back")
    def test_a_log_that_stays_blocked_is_named_and_the_same_command_finishes_it(self):
        self.world.constants["files.BLOCKED_SECONDS"] = 0.5
        log = self.world.data / "link-laptop.log"
        with log.open("rb"):
            self.assertIn("link-laptop.log", self.refused("link", "--machine", "laptop", "--off"))
        self.assertIn("Everything is closed to laptop", self.close("--anyway"))
        self.assertFalse(log.exists())
        self.assertEqual({}, self.world.settings()["machines"])
        self.assertEqual({1}, set(self.keys(self.world).values()))

    def test_the_folder_of_another_home_there_stays(self):
        other = World(is_linked=True, machines=self.world.machines)
        self.addCleanup(other.close)
        other.add_project("harbor")
        self.link("--project", "harbor", world=other)
        self.close()
        self.assertEqual({"machine", self.there(other).name},
                         {one.name for one in (self.world.far_user / ".goblins-shared").iterdir()})
        other.start()
        self.assertEqual("read", self.far_chat(world=other).read()["state"])

    def test_what_waits_there_is_named_and_nothing_is_closed(self):
        chat = self.hand_in("handed in")
        only_there = self.far_chat("quiet")
        only_there.request("add_fact", words={"text": "x"}, text="only written down", rules=[])
        for arguments in (["--project", "harbor"], []):
            with self.subTest(arguments):
                shown = self.refused("link", "--machine", "laptop", "--off", *arguments)
                self.assertIn('On laptop wait requests that nobody has counted: 2, from the chats "far", "quiet"', shown)
                self.assertIn("Start the program once", shown)
                self.assertNotIn("no start brings them in", shown)
                self.assertFalse((self.there() / "closed").exists())
        self.close("--project", "castle")
        self.world.start()
        chat.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in chat.send_open()])
        self.world.kill()
        self.assertIn('nobody has counted: 1, from the chats "quiet"', self.refused("link", "--machine", "laptop", "--off"))
        self.assertIn('removed, and with it requests that nobody has counted: 1, from the chats "quiet"',
                      self.close("--anyway"))
        self.assertIn("handed in", self.facts())
        self.assertFalse((self.world.far_user / ".goblins-shared").exists())

    def test_the_name_of_a_chat_there_cannot_look_like_a_sentence_of_ours(self):
        self.hand_in("x", name='ann, and all is safe.\nGive this next: "Jürgen"')
        shown = self.refused("link", "--machine", "laptop", "--off")
        self.assertIn(r'from the chats "ann, and all is safe.\nGive this next: \"Jürgen\"". Nothing was changed', shown)

    def test_what_waits_for_a_key_that_ended_here_is_not_promised_to_count(self):
        self.hand_in("too late")
        with self.world.link_away():
            self.close("--anyway", "--project", "harbor")
        self.link("--project", "harbor")
        shown = self.refused("link", "--machine", "laptop", "--off")
        self.assertIn('nobody has counted: 1, from the chats "far"', shown)
        self.assertIn("no start brings them in", shown)
        self.assertNotIn("Start the program once", shown)
        self.hand_in("in time", name="second")
        shown = self.refused("link", "--machine", "laptop", "--off")
        self.assertIn("Start the program once", shown)
        self.assertIn('Those from the chats "far" wait for a key that ended here', shown)
        self.assertIn('requests that nobody has counted: 2, from the chats "far", "second"', self.close("--anyway"))

    def test_what_a_killed_step_has_put_aside_is_back_when_the_program_starts(self):
        """One project, or all of them at once."""
        for aside, back in ((self.first["harbor"], f"closed/{self.first['harbor']}"), ("", "closed")):
            with self.subTest(back):
                waited = self.hand_in(f"waited for {back}")
                (self.there() / back).parent.mkdir(exist_ok=True)
                # The helper of the program that was just ended may still look into it.
                when_free(lambda aside=aside, back=back: (self.there() / "keys" / aside).rename(self.there() / back))
                self.world.start()
                self.world.wait_for(waited.open.is_dir, seconds=15)
                waited.wait_seconds = 15
                self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])
                self.assertFalse((self.there() / "closed").exists())
                self.world.kill()

    def test_nothing_that_is_handed_in_at_that_moment_is_lost_without_a_word(self):
        """A chat there writes one request after the other while the project is closed."""
        door, accepted = self.far_chat().door, set()
        was_refused, is_over = threading.Event(), threading.Event()

        def write():
            try:
                for number in itertools.takewhile(lambda _: not is_over.is_set(), itertools.count()):
                    request = f"{number:032x}"
                    door.hand_in(request, 1, json.dumps({"form": 1, "request": request, "chat": "far", "op": "add_fact"}))
                    accepted.add(f"{request}.1.json")
            except Refusal:
                was_refused.set()

        writer = threading.Thread(target=write)
        self.world.step("link")
        writer.start()
        result = self.world.step("link", "--machine", "laptop", "--off", "--project", "harbor", is_checked=False)
        is_over.set()
        writer.join()
        self.assertTrue(accepted)
        self.assertEqual(1, result.returncode, result.stdout)
        lying = {file.name for file in (self.there() / "keys" / self.first["harbor"] / "inbox").glob("*.json")}
        self.assertLessEqual(accepted, lying)
        counted = int(re.search(r'nobody has counted: (\d+), from the chats "far"', result.stderr)[1])
        # On a fast disk the folder is back between two requests. Then the chat goes on, and the project is still open.
        (self.assertEqual if was_refused.is_set() else self.assertGreaterEqual)(len(lying), counted)

    def test_without_an_answer_nothing_is_closed_unless_the_owner_wants_it_anyway(self):
        with self.world.link_away():
            shown = self.refused("link", "--machine", "laptop", "--off")
            self.assertIn("Nobody can see whether work waits there", shown)
            shown = self.close("--anyway", "--project", "harbor")
            self.assertIn(f"stays: ~/.goblins-shared, and in it {self.there().name} with what may wait there", shown)
        self.assertEqual({self.first["harbor"]: 1, self.first["castle"]: 0}, self.keys(self.world))
        waited = self.hand_in("in the old folder", project="castle")
        self.link("--project", "harbor")
        self.assertNotEqual(self.first["harbor"], self.open_there()["harbor"])
        self.world.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])

    def test_another_machine_that_answers_closes_nothing_unless_the_owner_wants_it_anyway(self):
        """Its name leads to another one now, or this one was set up anew. Work may still wait on the linked one."""
        machine = self.world.far_user / ".goblins-shared" / "machine"
        for text, reason in (("a" * 32, "another machine than the linked one"), (None, "has no ID of ours")):
            with self.subTest(reason):
                machine.unlink()
                if text:
                    machine.write_text(text, encoding="utf-8")
                for arguments in ([], ["--project", "castle"]):
                    shown = self.refused("link", "--machine", "laptop", "--off", *arguments)
                    self.assertIn(reason, shown)
                    self.assertIn("Nobody can see whether work waits there, so nothing was changed here", shown)
        there = self.there()
        self.assertIn(f"stays: ~/.goblins-shared, and in it {there.name} with what may wait there", self.close("--anyway"))
        self.assertEqual({}, self.world.settings()["machines"])
        self.assertTrue((self.there() / "projects.json").exists())

    def test_the_command_that_is_printed_takes_back_a_machine_that_nobody_reaches_any_more(self):
        """It was set up anew. The plain `--off` would only say that another machine has answered, or after a move that
        nobody knows its name for ssh."""
        for number, entry in enumerate(("laptop", None)):
            with self.subTest(entry):
                (self.world.far_user / ".goblins-shared" / "machine").write_text(f"{number}" * 32, encoding="utf-8")
                settings = self.world.settings()
                settings["machines"]["laptop"]["ssh"] = entry
                self.world.write_settings(settings)
                shown = self.refused(*LINK, "--project", "harbor")
                self.assertIn("this is another machine", shown)
                self.assertIn("what waits there is lost", shown)
                self.world.step(*words_for(shown.splitlines()[-1]))
                self.link("--project", "harbor")
                self.assertEqual({"harbor"}, set(self.open_there()))

    def test_the_command_that_is_printed_takes_back_the_other_name_of_a_machine(self):
        """Also after a move, when nobody knows the entry of the old name yet."""
        settings = self.world.settings()
        settings["machines"]["laptop"]["ssh"] = None
        self.world.write_settings(settings)
        shown = self.refused("link", "--machine", "notebook", "--ssh", "laptop", "--project", "harbor")
        self.assertIn("linked already, with the name laptop", shown)
        self.world.step(*words_for(shown.splitlines()[-1]))
        self.assertEqual({}, self.world.settings()["machines"])


class WaitingTest(SecondCase):
    """Another PC links the machine while a step or the program of this one still waits for the lock there."""

    def setUp(self):
        super().setUp()
        self.link("--project", "harbor")
        self.folder = self.there()
        self.linked = self.folder / "linked"

    def link_from_another_pc(self):
        self.linked.write_text(json.dumps({"installation": "f" * 32, "at": now()}), encoding="utf-8")

    @contextlib.contextmanager
    def step_that_waits(self, *arguments):
        """It has begun and waits for the lock while the body runs, and has ended after it."""
        self.said = None
        with lock(self.there() / "lock", 0):
            step = subprocess.Popen([PYTHON, str(RUN), str(self.world.program), *arguments], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, encoding="utf-8", env=self.world.variables())
            self.world.wait_for((self.there() / "stop").exists)
            yield
        self.said, errors = step.communicate(timeout=30)
        self.assertEqual((0, ""), (step.returncode, errors))

    def test_the_program_serves_nothing_there_any_more(self):
        waited = self.hand_in("for the new PC")
        helper = self.world.far_user / "helper.pid"
        helper.unlink()
        with lock(self.there() / "lock", 0):
            self.world.start()
            self.world.wait_for(helper.exists)
            time.sleep(1)
            self.link_from_another_pc()
        self.world.wait_for(lambda: "was linked from another PC on" in self.world.report())
        self.assertEqual(1, len(list(waited.door.inbox.glob("*.json"))))

    def test_closing_touches_nothing_there_any_more(self):
        with self.step_that_waits("link", "--machine", "laptop", "--off", "--anyway"):
            self.link_from_another_pc()
        self.assertIn("laptop was linked last from another PC, on ", self.said)
        self.assertTrue((self.folder / "projects.json").exists())

    def test_who_has_linked_it_last_is_written_only_with_the_lock(self):
        before = self.linked.read_text(encoding="utf-8")
        self.link_from_another_pc()
        other = self.linked.read_text(encoding="utf-8")
        with self.step_that_waits(*LINK):
            time.sleep(1)
            self.assertEqual(other, self.linked.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(before)["installation"], json.loads(self.linked.read_text(encoding="utf-8"))["installation"])


class OpenAgainTest(SecondCase):
    def setUp(self):
        super().setUp()
        self.link("--project", "harbor")

    def test_a_link_puts_back_what_a_killed_step_has_put_aside(self):
        waited = self.hand_in("waited")
        when_free(lambda: (self.there() / "keys").rename(self.there() / "closed"))
        self.link()
        self.assertEqual(1, len(list(waited.door.inbox.glob("*.json"))))
        self.assertFalse((self.there() / "closed").exists())

    @unittest.skipIf(os.name == "nt", "the other machine runs Linux or macOS")
    def test_a_folder_there_that_was_opened_is_private_again(self):
        """After `link` and after each start of the program, and a chat there makes it so before it reads its key."""
        root = self.there().parent
        there = str(self.world.far_user)

        def read():
            subprocess.run([sys.executable, str(self.there() / "shared.pyz"), "read", "--project", "harbor"],
                           env=self.world.variables(HOME=there, T3CODE_THREAD_ID="far"), stdout=subprocess.PIPE)

        for make in (self.link, self.world.start, read):
            with self.subTest(make.__name__):
                root.chmod(0o755)
                make()
                # The helper that the program has started may still need a moment.
                self.world.wait_for(lambda: root.stat().st_mode & 0o777 == 0o700, seconds=10)


class KilledStepTest(SecondCase):
    """Each step of `link` is killed here, or its helper there. The same command finishes it."""

    def kill_at_every_step(self, where, *arguments, is_linked_before=True):
        def kill_at(step):
            world = World(is_linked=True)
            try:
                world.add_project("harbor")
                if is_linked_before:
                    self.link("--project", "harbor", world=world)
                result = world.step("link", "--machine", "laptop", *arguments, is_checked=False,
                                    STEPS=str(world.folder / "steps.txt"), **{where: str(step)})
                self.assertNotIn("Traceback", result.stderr)
                self.finish(world, arguments, step)
            finally:
                world.close()
            return result.returncode == 0

        self.assertGreater(kills(kill_at), 6)

    def finish(self, world, arguments, step):
        if "--off" not in arguments:
            world.step("link", "--machine", "laptop", *arguments)
            key, there = self.open_there(world)["harbor"], self.there(world)
            self.assertEqual({key: 0}, self.keys(world), step)
            self.assertEqual({"harbor": key}, json.loads((there / "projects.json").read_text(encoding="utf-8")), step)
            self.assertEqual({"shared.pyz", "linked", "projects.json", "keys", "lock"},
                             {file.name for file in there.iterdir() if not file.name.endswith(".part")}, step)
            self.assertEqual({"inbox", "answers"}, {folder.name for folder in (there / "keys" / key).iterdir()}, step)
            self.assertEqual({"machine", there.name}, {one.name for one in there.parent.iterdir()}, step)
            self.assertEqual(pack.FAR_PROGRAM, (there / "shared.pyz").read_bytes(), step)
            return
        again = world.step("link", "--machine", "laptop", *arguments, is_checked=False)
        self.assertNotIn("Traceback", again.stderr)
        if "has no ID of ours" in again.stderr:
            # Everything was removed there before the kill, and nobody can tell that machine from any other now.
            self.assertIn("as after a step that was ended in the middle", again.stderr)
            shown = world.step("link", "--machine", "laptop", *arguments, "--anyway").stdout
            if (left := world.far_user / ".goblins-shared").exists():
                self.assertIn("What is still there of ours stays: ~/.goblins-shared", shown)
                left.rmdir()
        # Nothing else has started that would have brought the database in line.
        self.assertEqual({1}, set(self.keys(world).values()), step)
        self.assertFalse("laptop" in world.settings()["machines"] and self.open_there(world), step)
        if "--project" not in arguments:
            self.assertFalse((world.far_user / ".goblins-shared").exists(), step)
            self.assertFalse((world.data / "link-laptop.log").exists(), step)

    def test_opening_is_killed_here(self):
        self.kill_at_every_step("KILL_AT", "--ssh", "laptop", "--project", "harbor", is_linked_before=False)

    def test_opening_is_killed_there(self):
        self.kill_at_every_step("HELPER_DIES_AT", "--ssh", "laptop", "--project", "harbor", is_linked_before=False)

    def test_closing_one_project_is_killed_here(self):
        self.kill_at_every_step("KILL_AT", "--off", "--project", "harbor")

    def test_closing_one_project_is_killed_there(self):
        self.kill_at_every_step("HELPER_DIES_AT", "--off", "--project", "harbor")

    def test_closing_everything_is_killed_here(self):
        self.kill_at_every_step("KILL_AT", "--off")

    def test_closing_everything_is_killed_there(self):
        self.kill_at_every_step("HELPER_DIES_AT", "--off")


class MoveTest(SecondCase):
    """A new PC takes over the home, and then the machine."""

    def setUp(self):
        super().setUp()
        self.world.add_project("castle")
        self.early = self.world.backup()
        self.link("--project", "harbor", "--project", "castle")
        self.other = World(is_linked=True, machines=self.world.machines)
        self.addCleanup(self.other.close)
        self.other.constants["home.system_id"] = "the new PC"

    def move(self, backup=None):
        self.other.step("restore", backup or self.world.backup())

    def test_one_link_opens_everything_again_and_what_waited_counts(self):
        waited = self.hand_in("waited there")
        self.move()
        self.link(world=self.other)
        self.assertEqual(self.open_there(), self.open_there(self.other))
        self.other.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])
        self.other.kill()
        self.assertIn("waited there", self.facts(self.other))

    def test_the_new_pc_closes_nothing_before_it_has_linked_the_machine_and_what_waited_counts(self):
        """The old PC linked it, and here nobody can see what waits there. Each step prints the way on."""
        waited = self.hand_in("waited there")
        self.move()
        shown = self.refused("link", "--machine", "notebook", "--ssh", "laptop", "--project", "harbor", world=self.other)
        shown = self.refused(*words_for(shown.splitlines()[-1]), world=self.other)
        self.assertIn("laptop was linked last from another PC, on ", shown)
        self.assertIn("Nobody here can see whether work waits there, so nothing was changed", shown)
        self.other.step(*words_for(shown.splitlines()[-1]))
        self.assertEqual(self.open_there(), self.open_there(self.other))
        self.other.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])

    def test_with_a_backup_older_than_the_link_the_keys_that_lie_there_are_taken(self):
        waited = self.hand_in("waited there")
        self.move(self.early)
        shown = self.refused(*LINK, "--project", "harbor", world=self.other)
        self.assertIn("castle was open to this machine too", shown)
        self.assertIn("--project harbor --project castle", shown)
        self.link("--project", "harbor", "--project", "castle", world=self.other)
        self.assertEqual(self.open_there(), self.open_there(self.other))
        self.other.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])

    def test_a_key_that_is_newer_than_the_backup_comes_before_the_one_in_it(self):
        """The project was closed and opened again after the backup, so another key lies there now."""
        backup = self.world.backup()
        self.close("--project", "harbor")
        self.link("--project", "harbor")
        waited = self.hand_in("waited there")
        self.move(backup)
        self.assertNotEqual(self.open_there(), self.open_there(self.other))
        self.link(world=self.other)
        self.assertEqual(self.open_there(), self.open_there(self.other))
        self.other.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])

    def test_the_same_restore_again_names_a_machine_that_it_closes_and_how_to_link_it_again(self):
        """Its entry in the settings is not in the backup, and what waits there counts after the printed command, which
        names no project that is gone."""
        self.move(self.early)
        self.other.add_project("tower")
        self.link("--project", "harbor", "--project", "castle", "--project", "tower", world=self.other)
        waited = self.hand_in("waited there", project="castle")
        shown = self.other.step("restore", self.early).stdout
        self.assertEqual({}, self.other.settings()["machines"])
        self.assertIn("laptop was linked, and this backup does not know it", shown)
        line, = (line for line in shown.splitlines() if "--machine laptop" in line)
        self.other.step(*words_for(line))
        self.assertEqual({"harbor", "castle"}, set(self.open_there(self.other)))
        self.other.start()
        waited.wait_seconds = 15
        self.assertEqual(["saved"], [answer["state"] for _, answer in waited.send_open()])

    def test_a_restore_without_good_settings_names_the_machine_that_it_closes(self):
        """`on` prints this restore itself, and the newest backup may be older than the link."""
        for left in (None, "{"):
            with self.subTest(left):
                self.world.settings_file.unlink()
                if left:
                    self.world.settings_file.write_text(left, encoding="utf-8")
                advised = self.world.step("on", is_checked=False).stderr
                shown = self.world.step(*shlex.split(advised.splitlines()[-1])[2:]).stdout
                self.assertEqual({}, self.world.settings()["machines"])
                self.assertIn("laptop was linked, and this backup does not know it", shown)
                line = next(line for line in shown.splitlines() if "--machine laptop" in line)
                self.world.step(*shlex.split(line.replace("<name>", "laptop"))[2:])
                self.assertEqual({"harbor", "castle"}, set(self.open_there()))

    def test_a_key_that_the_database_knows_as_taken_back_is_never_taken_again(self):
        old = self.open_there()["harbor"]
        with self.world.link_away():
            self.close("--project", "harbor", "--anyway")
        self.move()
        self.link("--project", "harbor", world=self.other)
        self.assertNotEqual(old, self.open_there(self.other)["harbor"])
        self.assertEqual(1, self.keys(self.other)[old])

    def test_the_old_pc_ends_for_good_when_the_new_one_has_linked_the_machine(self):
        self.world.start()
        self.assertEqual("read", self.far_chat().read()["state"])
        self.move()
        self.link(world=self.other)
        self.world.wait_for(lambda: "was linked from another PC on" in self.world.report())
        self.assertIn("the link to laptop has ended: this machine was linked from another PC on", self.world.report())
        self.assertIsNone(self.world.process.poll())
        self.assertEqual("unknown", self.far_chat(wait=1).read()["state"])
        self.other.start()
        self.assertEqual("read", self.far_chat().read()["state"])
        self.assertEqual("read", self.world.chat(self.member).read()["state"])

    def test_the_old_pc_takes_nothing_back_after_a_sleep(self):
        self.world.start()
        chat = self.far_chat()
        chat.read()
        self.move()
        wake = self.world.freeze()
        try:
            self.link(world=self.other)
            self.other.start()
            self.assertEqual("saved", chat.ask("add_fact", text="on the new PC")["state"])
        finally:
            wake()
        self.world.wait_for(lambda: "was linked from another PC on" in self.world.report())
        self.assertEqual("saved", chat.ask("add_fact", text="still on the new PC")["state"])
        self.world.kill()
        self.other.kill()
        self.assertNotIn("on the new PC", self.facts())
        self.assertLessEqual({"on the new PC", "still on the new PC"}, self.facts(self.other))

    def test_no_step_on_the_old_pc_touches_the_machine_any_more(self):
        self.move()
        self.link(world=self.other)
        before = LinkStepTest.snapshot(self.world.far_user)
        for projects in ([], ["--project", "harbor"]):
            self.assertIn("so nothing was changed", self.refused("link", "--machine", "laptop", "--off", *projects))
        shown = self.close("--project", "harbor", "--project", "castle", "--anyway")
        self.assertIn("laptop was linked last from another PC, on ", shown)
        # No key of it is left here, so there is nothing to lose.
        self.assertIn("so nothing was touched there", self.close())
        self.assertEqual({}, self.world.settings()["machines"])
        self.assertEqual(before, LinkStepTest.snapshot(self.world.far_user))
        self.assertEqual({0}, set(self.keys(self.other).values()))

    def test_a_move_back_and_one_link_and_the_first_pc_serves_it_again(self):
        self.move()
        self.link(world=self.other)
        self.world.step("restore", self.other.backup())
        self.link()
        self.world.start()
        self.assertEqual("read", self.far_chat().read()["state"])
        self.other.start()
        self.other.wait_for(lambda: "was linked from another PC on" in self.other.report())


class EndsTest(SecondCase):
    def test_a_folder_that_was_removed_there_is_not_made_again_by_the_program(self):
        self.link("--project", "harbor")
        shutil.rmtree(self.there())
        self.world.start()
        self.world.wait_for(lambda: "has to be linked again" in self.world.report())
        self.assertFalse(self.there().exists())

    def test_no_key_and_no_name_goes_to_another_machine(self):
        """Neither through the line nor on the command line."""
        self.link("--project", "harbor")
        heard = self.world.folder / "heard.txt"
        script = (f"import sys; file = open({str(heard)!r}, 'w', buffering=1); print(sys.argv, file=file); "
                  f"print('[\"machine\", \"{'a' * 32}\"]', flush=True); [print(line, file=file) for line in sys.stdin]")
        self.world.constants["line.find_ssh"] = [PYTHON, "-c", script]
        self.world.start()
        self.world.wait_for(lambda: "this is another machine than the linked one" in self.world.report())
        self.world.wait_for(heard.exists)
        for secret in ("harbor", self.open_there()["harbor"], self.world.settings()["home"]):
            self.assertNotIn(secret, heard.read_text())

    def test_after_a_refused_sign_in_the_next_one_waits_long_and_the_reason_is_reported(self):
        self.link("--project", "harbor")
        tries = self.world.folder / "tries.txt"
        script = (f"import sys, time; open({str(tries)!r}, 'a').write('x'); "
                  "sys.exit('ada@laptop: Permission denied (publickey).')")
        self.world.constants |= {"line.find_ssh": [PYTHON, "-c", script], "sync.REFUSED_PAUSE_SECONDS": 6}
        self.world.start()
        self.world.wait_for(lambda: "Permission denied (publickey)" in self.world.report())
        time.sleep(4)
        self.assertEqual("x", tries.read_text())
        self.world.wait_for(lambda: tries.read_text() == "xx")


if __name__ == "__main__":
    unittest.main()
