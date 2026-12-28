"""The way in from another machine of the owner, with a folder on this PC as that machine."""

import json
import os
import secrets
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from shared_world import PYTHON, World
from test_shared_chat import ProgramCase

from line import LONGEST_LINE
from link_way import LinkWay
from files import Refusal
from store import MEMBER, OWNER, Store, create

MACHINE = "b" * 32
LAPTOP = f"ssh:{MACHINE}"


class LinkTest(ProgramCase):
    options = {"is_linked": True, "claim_minutes": 0.05}

    def setUp(self):
        super().setUp()
        self.world.start()
        self.far_key = self.world.add_key(self.owner)
        self.here = self.world.chat(self.member, "here")
        self.far = self.world.chat(self.far_key, "far")
        self.here.read()
        self.far.read()

    def task(self, task):
        return self.here.read([task])["fields"][f"task:{task}"]

    def test_chats_on_both_machines_work_on_the_same_tasks(self):
        fact = self.far.ask("add_fact", text="The pier is red \u2713 \u65e5\u672c")["item"]
        self.assertEqual("The pier is red \u2713 \u65e5\u672c", self.here.read([fact])["fields"][f"fact:{fact}"]["text"])
        task = self.here.ask("add_task", title="Paint the pier")["task"]
        claim = self.far.ask("claim", task=task)
        self.assertEqual("saved", claim["state"])
        self.assertIn("taken", self.here.ask("claim", task=task)["reason"])
        self.assertEqual("saved", self.far.ask("finish", claim=claim["claim"], result="painted")["state"])
        self.assertEqual(("done", "painted"), (self.task(task)["state"], self.task(task)["result"]))
        self.assertEqual("The pier is red \u2713 \u65e5\u672c", self.far.search("pier")["hits"][0]["text"])

    def test_a_finish_made_while_the_link_is_away_counts_by_itself_and_no_claim_time_runs(self):
        task = self.here.ask("add_task", title="Paint the pier")["task"]
        claim = self.far.ask("claim", task=task)["claim"]
        with self.world.link_away():
            impatient = self.world.chat(self.far_key, "far", wait=0.2)
            self.assertEqual("unknown", impatient.ask("finish", claim=claim, result="painted")["state"])
            time.sleep(5)
            self.assertIn("taken", self.here.ask("claim", task=task)["reason"])
        self.world.wait_for(lambda: self.task(task)["state"] == "done")
        self.assertEqual("painted", self.task(task)["result"])

    def test_a_line_that_stands_still_is_given_up_and_nothing_is_lost(self):
        self.world.kill()
        self.world.constants["line.SILENT_SECONDS"] = 2
        self.world.start()
        self.far.read()
        self.world.link.set("silent")
        impatient = self.world.chat(self.far_key, "far", wait=0.2)
        self.assertEqual("unknown", impatient.ask("add_fact", text="While it stood still")["state"])
        self.world.wait_for(lambda: "trouble with the link to laptop" in self.world.report())
        self.world.link.frozen = None
        (_, answer), = self.far.send_open()
        self.assertEqual("saved", answer["state"])
        texts = [field.get("text") for field in self.here.read_all()["fields"].values()]
        self.assertEqual(1, texts.count("While it stood still"))

    def test_the_time_of_a_claim_there_runs_while_the_link_works(self):
        task = self.here.ask("add_task", title="Paint the pier")["task"]
        claim = self.far.ask("claim", task=task)["claim"]
        self.world.wait_for(lambda: self.task(task)["claim"] is None)
        self.assertIn("has ended: time", self.far.ask("finish", claim=claim, result="too late")["reason"])

    def test_the_helper_ends_with_the_program(self):
        helper = self.world.link.helper()
        self.assertTrue(self.world.is_alive(helper))
        self.world.kill()
        self.world.wait_for(lambda: not self.world.is_alive(helper))

    def test_two_home_pcs_with_the_same_machine_do_not_touch_each_other(self):
        other = World(is_linked=True, machines=self.world.machines)
        self.addCleanup(other.close)
        owner, _ = other.add_project("castle")
        other.start()
        far = other.chat(other.add_key(owner), "far")
        far.read()
        for number in range(3):
            self.assertEqual("saved", self.far.ask("add_fact", text=f"Harbor {number}")["state"])
            self.assertEqual("saved", far.ask("add_fact", text=f"Castle {number}")["state"])
        self.assertEqual(2, len(list(self.world.far_user.glob(".goblins-shared/home-*"))))
        self.assertNotIn("set aside", self.world.report() + other.report())

    def test_a_second_helper_of_the_same_home_waits_until_the_first_one_has_ended(self):
        first = self.world.link.helper()
        found = mock.patch("line.find_ssh", lambda: self.world.constants["line.find_ssh"])
        found.start()
        self.addCleanup(found.stop)
        second = LinkWay("laptop", self.world.settings(), mock.Mock(), None, self.world.folder, None, None)
        self.addCleanup(second.stop)
        start = threading.Thread(target=second._start)
        start.start()
        start.join(2)
        self.assertTrue(start.is_alive())
        self.assertEqual("read", self.far.read()["state"])
        (self.world.far_user / "away").touch()
        os.kill(first, signal.SIGTERM)
        start.join(10)
        self.assertFalse(start.is_alive())

    def test_the_program_and_the_chats_here_work_on_without_the_other_machine(self):
        with self.world.link_away():
            self.assertEqual("saved", self.here.ask("add_fact", text="Alone")["state"])
        self.world.wait_for(lambda: self.far.read()["state"] == "read")
        report = self.world.report()
        self.assertEqual(1, report.count("trouble with the link to laptop"), report)
        self.assertIn("the link to laptop works again", report)

    def test_a_sign_in_that_fails_is_not_tried_again_every_second(self):
        """After a few failed ones in a row an SSH server refuses this whole PC for minutes."""
        tries = self.world.folder / "tries.txt"
        fails = f"import time; open({str(tries)!r}, 'a').write(f'{{time.time()}}\\n'); raise SystemExit(255)"
        self.world.kill()
        self.world.constants["line.find_ssh"] = [sys.executable, "-c", fails]
        self.world.start()
        self.world.wait_for(lambda: tries.exists() and tries.read_text().count("\n") > 2)
        first, second, third = map(float, tries.read_text().split()[:3])
        self.assertGreater(third - second, 1.8)

    def test_a_project_that_is_closed_is_gone_for_the_other_machine(self):
        self.world.close_project("harbor")
        with self.assertRaisesRegex(Refusal, "not open to this machine any more"):
            self.world.chat(self.far_key, "far")
        with self.assertRaisesRegex(Refusal, "nothing was handed in"):
            self.far.door.hand_in("a" * 32, 1, "{}")
        self.assertEqual("read", self.here.read()["state"])

    def test_what_is_no_request_there_is_set_aside_there_and_reported_here(self):
        inbox = Path(self.far_key["folder"]) / "inbox"
        (inbox / "\u2713\x07.txt").write_bytes(b"\xff\x00") if os.name != "nt" else (inbox / "\u2713.txt").write_bytes(b"\xff\x00")
        (inbox / f"{'a' * 32}.1.json").write_bytes(b"\xff\x00 no request")
        self.world.wait_for(lambda: len(list(self.world.far_user.glob(".goblins-shared/home-*/set-aside/*"))) == 2)
        self.world.wait_for(lambda: self.world.report().count("was set aside") == 2)
        self.assertTrue(self.world.report().isascii())
        self.assertEqual("read", self.far.read()["state"])

    def test_a_chat_there_finds_the_key_of_its_project_and_of_no_other(self):
        """Each command names its project, and only the names of those that are open stand there."""
        self.world.add_project_while_running("castle")
        # The helper lays this file anew before it answers, and a Windows in its place opens none at that moment.
        self.world.wait_for(lambda: self.far.read()["state"] == "read")
        there = self.world.far_file("shared.pyz")

        def give(step, project):
            return subprocess.run([sys.executable, str(there), step, "--project", project], capture_output=True,
                                  encoding="utf-8", env={**self.world.variables(), "HOME": str(self.world.far_user),
                                                         "USERPROFILE": str(self.world.far_user)})

        def read(project):
            return json.loads(give("read", project).stdout.splitlines()[-1])

        self.assertEqual("read", read("harbor")["state"])
        self.assertEqual({"harbor": self.far_key["key"]}, json.loads(
            self.world.far_file("projects.json").read_text(encoding="utf-8")))
        self.assertIn("castle is not open to this machine", read("castle")["reason"])
        page = give("page", "castle")
        self.assertEqual((1, ""), (page.returncode, page.stdout))
        self.assertIn("castle is not open to this machine", page.stderr)

    def assert_reported_once_and_stops_nobody_else(self, *projects):
        self.world.wait_for(lambda: all(f"the folder of {name} is blocked" in self.world.report() for name in projects))
        helper = self.world.link.helper()
        for number in range(3):
            self.assertEqual("saved", self.far.ask("add_fact", text=f"The pier is red {number}")["state"])
            time.sleep(1)
        self.assertEqual(helper, self.world.link.helper())
        for name in projects:
            self.assertEqual(1, self.world.report().count(f"the folder of {name} is blocked"), self.world.report())

    def test_a_key_folder_that_is_gone_there_stops_nobody_else_and_comes_back_with_link(self):
        """The helper never makes one, because a project that was closed has none."""
        owner, _ = self.world.add_project_while_running("castle")
        key = self.world.add_key(owner)
        folder = Path(key["folder"])
        shutil.rmtree(folder)
        self.assert_reported_once_and_stops_nobody_else("castle")
        self.assertFalse(folder.exists())
        self.assertEqual(key["key"], self.world.add_key(owner)["key"])

    @unittest.skipIf(os.name == "nt", "Windows has other rights")
    def test_a_key_folder_there_that_nobody_may_read_stops_nobody_else(self):
        key = self.world.add_key(self.world.add_project_while_running("castle")[0])
        folder = Path(key["folder"])
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        self.assert_reported_once_and_stops_nobody_else("castle")
        folder.chmod(0o700)
        self.assertEqual("read", self.world.chat(key, "far").read()["state"])


class QuestionsTest(unittest.TestCase):
    """What may come from there, and what the program does with everything else."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        create(Path(folder.name) / "main.db", "c" * 32, "d" * 32)
        self.store = Store(Path(folder.name) / "main.db", 60)
        self.addCleanup(self.store.close)
        self.ids = self.store.add_project("harbor", "Ada", "desk")
        self.reports = []
        self.time = 1000.0

    def link(self, script):
        """Something else than the helper answers there. It says who it is and that it serves, as the helper does."""
        start = (f"import sys; sys.stdin.readline(); print('[\"machine\", \"{MACHINE}\"]', flush=True); "
                 "sys.stdin.readline(); print('[\"serving\"]', flush=True)")
        return self.way_to(f"{start}; {script} #")

    def way_to(self, script):
        settings = {"home": "c" * 32, "installation": "d" * 32,
                    "machines": {"laptop": {"id": MACHINE, "ssh": "laptop", "keys": {}}}}
        way = LinkWay("laptop", settings, self.store, lambda work, *values: work(*values), Path(self.store_folder()),
                      lambda: self.time, self.reports.append)
        started = mock.patch("line.find_ssh", lambda: [PYTHON, "-c", script])
        started.start()
        self.addCleanup(started.stop)
        self.addCleanup(way.stop)
        return way

    def store_folder(self):
        return self.store._one("PRAGMA database_list")["file"].rsplit(os.sep, 1)[0]

    def said(self, question):
        """What the program answers to this one line."""
        file = Path(self.store_folder()) / "said.txt"
        way = self.link(f"print({json.dumps(question)!r}, flush=True); open({str(file)!r}, 'w').write(sys.stdin.readline())")
        way.turn()
        way.line.process.wait(10)
        return json.loads(file.read_text(encoding="utf-8"))

    def request(self, op, key, **fields):
        body = json.dumps({"form": 1, "request": "a" * 32, "chat": "far", "op": op, **fields})
        return self.said(["handle", key, "a" * 32, body])

    def test_a_link_opens_only_the_keys_of_its_own_machine(self):
        self.assertEqual({"is": []}, self.said(["keys"]))
        for key in (self.ids[MEMBER], self.ids[OWNER]):
            self.assertIn("not valid", self.request("read", key, ids=[])["is"]["reason"])

    def test_only_the_open_keys_of_its_machine_are_named(self):
        key = self.key_there()
        self.assertEqual({"is": [[key, "harbor"]]}, self.said(["keys"]))
        self.store.follow({})
        self.assertEqual({"is": []}, self.said(["keys"]))

    def test_anything_else_ends_the_link_and_changes_nothing(self):
        before = self.store.last_entry(self.ids["project"])
        for line in ('["close_project"]', '["turn"]', '["stop"]', '["_setattr__", "command", ["x"]]', '["__class__"]',
                     '["keys", 1]', '["handle", [], {}, 3]', '["add_time", 5]', '["round", 5]', '[["keys"]]',
                     '["report"]', "7", "[]", "{}", "no question", ""):
            self.assert_ends_the_link(repr(line))
        self.assert_ends_the_link(f"'x' * {LONGEST_LINE + 10}")
        self.assert_ends_the_link(f"'[' * {LONGEST_LINE - 10}")
        self.assertEqual(before, self.store.last_entry(self.ids["project"]))

    def assert_ends_the_link(self, line):
        with self.subTest(line=line):
            way = self.link(f"print({line}, flush=True); sys.stdin.read()")
            before = vars(way) | {"last_round": None, "uncounted": 0}
            with self.assertRaises(Exception):
                way.turn()
            self.assertIsNone(way.line)
            self.assertEqual(before, vars(way))

    def test_a_link_that_ends_before_its_answer_is_gone_at_once(self):
        way = self.link("print('[\"keys\"]', flush=True)")
        way.answers["keys"] = lambda: way.line.process.wait()
        with self.assertRaises(ConnectionError):
            way.turn()
        self.assertIsNone(way.line)

    def test_the_helper_is_the_one_of_the_running_program_and_not_of_an_update_on_disk(self):
        arrived = Path(self.store_folder()) / "arrived.txt"
        way = self.way_to(f"import sys; open({str(arrived)!r}, 'w').write(sys.stdin.readline()) #")
        with mock.patch.object(Path, "read_text", lambda *_, **__: "an update"), \
                mock.patch.object(Path, "read_bytes", lambda *_: b"an update"), self.assertRaises(ConnectionError):
            way.turn()
        self.assertNotIn("an update", arrived.read_text())
        self.assertIn("class FarFolderWay", arrived.read_text())

    def test_a_dead_line_is_ended_after_a_while(self):
        takes_nothing = f"import sys, time; print('[\"machine\", \"{MACHINE}\"]', flush=True); time.sleep(60) #"
        for way in (lambda: self.link("sys.stdin.read()"), lambda: self.way_to(takes_nothing)):
            way = way()
            with mock.patch("line.SILENT_SECONDS", 1), self.assertRaises(ConnectionError):
                way.turn()
            self.assertIsNone(way.line)

    def test_a_report_from_there_is_one_short_line_of_plain_signs(self):
        for text in ("\x1b[2J\n2026-12-26 forged line \u2713" + "x" * 5000, ["\n\u2713" * 100] * 9):
            self.reports.clear()
            self.said(["report", text])
            self.assertEqual(1, len(self.reports))
            self.assertTrue(self.reports[0].isascii() and self.reports[0].isprintable())
            self.assertLess(len(self.reports[0]), 500)

    def here(self, op, **fields):
        """The owner asks this on this PC."""
        request = secrets.token_hex(16)
        return self.store.handle(self.ids[OWNER], "folder", request, json.dumps(
            {"form": 1, "request": request, "chat": "owner", "op": op, **fields}).encode())

    def key_there(self):
        self.store.follow({"laptop": {"id": MACHINE, "ssh": "laptop", "keys": {"harbor": "e" * 32}}})
        return "e" * 32

    def claimed_there(self):
        """A key for the laptop, and a claim that a chat there holds."""
        key = self.key_there()
        task = self.here("add_task", title="Paint", rules=[])["task"]
        return key, self.request("claim", key, task=task, rules=[])["is"]["claim"]

    def test_the_clock_here_says_how_long_a_round_took_and_five_seconds_are_the_most(self):
        self.claimed_there()
        way = self.link("[print('[\"round\"]', flush=True) for _ in range(9)]; sys.stdin.read()")
        for passed, used in ((0, 0), (0, 0), (2, 0), (0, 2), (3600, 2), (0, 7)):
            self.time += passed
            way.turn()
            self.assertEqual(used, self.store._one("SELECT used FROM claims")["used"])

    def test_a_finish_that_came_in_during_a_long_round_counts_before_the_time_of_this_round(self):
        key, claim = self.claimed_there()
        self.store.claim_seconds = 4
        body = json.dumps({"form": 1, "request": "d" * 32, "chat": "far", "op": "finish", "claim": claim,
                           "result": "painted", "rules": []})
        questions = "\n".join(map(json.dumps, (["round"], ["round"], ["handle", key, "d" * 32, body], ["round"])))
        way = self.link(f"print({questions!r}, flush=True); sys.stdin.read()")
        for passed in (0, 5, 0, 0):
            self.time += passed
            way.turn()
        self.assertEqual("done", self.store._one("SELECT state FROM tasks")["state"])


if __name__ == "__main__":
    unittest.main()
