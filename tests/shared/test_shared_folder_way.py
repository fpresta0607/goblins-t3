"""The way in through folders, with a test clock."""

import ctypes
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import shared_world  # noqa: F401, it finds the program

import folder_way
from folder_way import FolderWay
from store import MEMBER, OWNER, Store, create


def block(path):
    """Nobody may read this file until the function that comes back is called, as with a virus scanner."""
    if os.name != "nt":
        path.chmod(0)
        return lambda: path.chmod(0o600)
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(ctypes.c_wchar_p(str(path)), 0x80000000, 0, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise PermissionError(path)
    return lambda: ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.time = 1000.0
        self.reports = []
        create(self.folder / "main.db", "c" * 32, "d" * 32)
        self.open_store()
        self.addCleanup(lambda: self.store.close())
        ids = self.store.add_project("harbor", "Ada", "desk")
        self.project, self.owner, self.member = ids["project"], ids[OWNER], ids[MEMBER]
        self.store.close()
        self.open_store()

    def open_store(self):
        self.store = Store(self.folder / "main.db", 60)
        for key in self.store.open_keys():
            (self.folder / "keys" / key["id"]).mkdir(parents=True, exist_ok=True)
        self.way = FolderWay(
            self.store, self.folder / "keys", self.folder / "aside", lambda: self.time, self.reports.append)

    def put(self, op, number=1, key=None, chat="chat-1", request_id=None, **fields):
        request_id = request_id or secrets.token_hex(16)
        body = json.dumps({"form": 2 if op == "finish" else 1, "request": request_id, "chat": chat, "op": op, **fields})
        path = self.folder / "keys" / (key or self.member) / "inbox" / f"{request_id}.{number}.json"
        path.write_text(body, encoding="utf-8")
        return path

    def answer(self, path):
        file = path.parent.parent / "answers" / path.name
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else None

    def do(self, op, **fields):
        path = self.put(op, **fields)
        self.way.turn()
        self.assertEqual("saved", self.answer(path)["state"], self.answer(path))
        return self.answer(path)

    def pass_time(self, seconds, step=1.0):
        for _ in range(int(seconds / step)):
            self.time += step
            self.way.turn()

    def a_claim(self):
        task = self.do("add_task", title="Paint", rules=[])["task"]
        return task, self.do("claim", task=task, rules=[])["claim"]

    def holds(self, task):
        return self.store.fields(self.project)[f"task:{task}"]["claim"] is not None


class TurnTest(FolderCase):
    def test_a_request_is_answered_with_its_try_number_and_only_then_removed(self):
        path = self.put("add_fact", number=7, text="One", rules=[])
        self.way.turn()
        self.assertEqual("saved", self.answer(path)["state"])
        self.assertFalse(path.exists())

    def test_the_same_file_again_gets_the_same_answer_and_counts_once(self):
        first = dict(request_id="a" * 32, text="One", rules=[])
        answer = self.do("add_fact", **first)
        self.assertEqual(answer, self.do("add_fact", **first))
        self.assertEqual(answer, self.do("add_fact", number=2, **first))
        self.assertEqual(2, self.store.last_entry(self.project)[0])

    def test_what_is_no_request_is_refused_and_set_aside_and_holds_up_nobody(self):
        inbox = self.folder / "keys" / self.member / "inbox"
        broken = inbox / f"{'b' * 32}.1.json"
        broken.write_bytes(b"{")
        (inbox / "hello.txt").write_text("hello", encoding="utf-8")
        good = self.put("add_fact", text="One", rules=[])
        self.way.turn()
        self.assertEqual("refused", self.answer(broken)["state"])
        self.assertEqual("saved", self.answer(good)["state"])
        self.assertEqual([], list(inbox.iterdir()))
        self.assertEqual(2, len(list((self.folder / "aside").iterdir())))

    def test_the_name_of_a_file_that_is_no_request_cannot_look_like_a_line_of_ours(self):
        (self.folder / "keys" / self.member / "inbox" / "x\u2028all is safe").write_text("x", encoding="utf-8")
        self.way.turn()
        self.assertEqual([r'"x\u2028all is safe" is no request and was set aside: the file name is no request'], self.reports)

    def test_a_file_that_is_still_being_written_is_left_alone(self):
        part = self.folder / "keys" / self.member / "inbox" / f"{'b' * 32}.1.json.part"
        part.write_bytes(b"{")
        self.way.turn()
        self.assertTrue(part.exists())

    def test_a_folder_of_a_key_that_is_not_open_here_is_left_alone(self):
        """After a backup that is older than its project, what waits there is still worth something."""
        unknown = "f" * 32
        for name in ("inbox", "answers"):
            (self.folder / "keys" / unknown / name).mkdir(parents=True)
        path = self.put("add_fact", key=unknown, text="One", rules=[])
        self.way.turn()
        self.assertTrue(path.exists())
        self.assertIsNone(self.answer(path))

    def test_a_folder_whose_name_is_no_id_is_left_alone(self):
        """Such a name can be one that no text can hold, and the database would refuse even the question for it."""
        # The disk of a Mac takes no such name.
        for name in ("notes", *(["\udcff"] if sys.platform != "darwin" else [])):
            (self.folder / "keys" / name / "inbox").mkdir(parents=True)
            self.put("read", key=name, ids=[])
        self.do("add_fact", text="One", rules=[])
        self.assertEqual([], self.reports)

    def test_answers_nobody_fetched_are_removed_after_an_hour(self):
        old, new = self.put("read", ids=[]), self.put("read", ids=[])
        self.way.turn()
        old_answer = old.parent.parent / "answers" / old.name
        long_ago = time.time() - folder_way.ANSWER_SECONDS - 10
        os.utime(old_answer, (long_ago, long_ago))
        self.pass_time(folder_way.ANSWER_SECONDS + 1, step=folder_way.ANSWER_SECONDS + 1)
        self.assertIsNone(self.answer(old))
        self.assertIsNotNone(self.answer(new))


class ClaimTimeTest(FolderCase):
    def test_a_claim_ends_after_its_time(self):
        task, _ = self.a_claim()
        self.pass_time(58)
        self.assertTrue(self.holds(task))
        self.pass_time(4)
        self.assertFalse(self.holds(task))

    def test_a_long_pause_counts_five_seconds_and_what_waits_is_handled_first(self):
        kinds = {"renew": {}, "release": {"handoff": "h"}, "finish": {"result": "r", "rules": []}}
        claims = {op: self.a_claim()[1] for op in kinds}
        self.pass_time(50)
        waiting = [self.put(op, claim=claims[op], **fields) for op, fields in kinds.items()]
        self.time += 8 * 3600
        self.way.turn()
        self.assertEqual(["saved"] * 3, [self.answer(path)["state"] for path in waiting])

    def test_the_clock_of_the_pc_does_not_matter(self):
        """The files carry times from a clock that jumped forward or back."""
        for jump in (8 * 3600, -8 * 3600):
            with self.subTest(jump):
                _, claim = self.a_claim()
                path = self.put("finish", claim=claim, result="r", rules=[])
                os.utime(path, (time.time() + jump, time.time() + jump))
                self.way.turn()
                self.assertEqual("saved", self.answer(path)["state"])

    def test_a_claim_ends_although_the_program_starts_again_every_20_seconds(self):
        task, _ = self.a_claim()
        for _ in range(4):
            self.pass_time(20)
            self.store.close()
            self.open_store()
            self.time += 500
        self.assertFalse(self.holds(task))

    def test_the_sum_is_saved_about_once_a_second(self):
        self.a_claim()
        before = self.store.connection.total_changes
        self.pass_time(10, step=0.02)
        self.assertLessEqual(self.store.connection.total_changes - before, 11)


class BlockedFileTest(FolderCase):
    def test_a_blocked_file_holds_up_the_time_for_one_minute_and_no_request(self):
        task, _ = self.a_claim()
        blocked = self.put("add_fact", text="One", rules=[])
        release = block(blocked)
        try:
            self.pass_time(59)
            other = self.put("add_fact", text="Two", rules=[])
            self.way.turn()
            self.assertEqual("saved", self.answer(other)["state"])
            self.assertTrue(self.holds(task))
            self.pass_time(70)
            self.assertFalse(self.holds(task))
            self.assertIsNone(self.answer(blocked))
            self.assertEqual(1, len(self.reports))
        finally:
            release()
        self.way.turn()
        self.assertEqual("saved", self.answer(blocked)["state"])

    def test_an_inbox_folder_that_cannot_be_read_is_reported_once_and_stops_nobody_else(self):
        task, _ = self.a_claim()
        locked = self.folder / "keys" / self.owner / "inbox"
        waiting = self.put("add_rule", key=self.owner, text="One rule")
        scandir = os.scandir

        def deny(path):
            if Path(path) == locked:
                raise PermissionError(13, "denied", str(path))
            return scandir(path)

        with mock.patch.object(os, "scandir", deny):
            self.do("add_fact", text="One", rules=[])
            self.pass_time(59)
            self.assertTrue(self.holds(task))
            self.pass_time(70)
            self.assertFalse(self.holds(task))
        self.assertEqual(1, len(self.reports))
        self.way.turn()
        self.assertEqual("saved", self.answer(waiting)["state"])

    def test_a_blocked_file_with_the_name_of_a_key_is_reported_as_a_file(self):
        (self.folder / "keys" / self.member / "inbox" / ("f" * 32)).write_text("{}", encoding="utf-8")
        with mock.patch("os.replace", side_effect=PermissionError("blocked")):
            self.pass_time(2)
        self.assertEqual(["a request of harbor is blocked and is tried again: blocked"], self.reports)

    def test_a_file_that_nobody_can_read_as_json_waits_for_nothing(self):
        """`backup`, `off` and `link --off` look at everything that anybody has laid there."""
        self.put("add_fact", text="One", rules=[]).write_text("[" * 200_000, encoding="utf-8")
        folder = self.folder / "keys" / self.member
        (folder / "chats" / "one" / "open").mkdir(parents=True)
        (folder / "chats" / "one" / "open" / f"{'f' * 32}.json").write_text("[" * 200_000, encoding="utf-8")
        self.assertEqual([None], [chat for _, chat, _ in folder_way.waiting_in(folder)])

    def test_a_key_folder_that_is_none_is_reported_once_stops_nobody_else_and_works_later(self):
        task, _ = self.a_claim()
        in_the_way = self.folder / "keys" / self.owner
        shutil.rmtree(in_the_way)
        in_the_way.write_text("a file", encoding="utf-8")
        self.pass_time(1)
        self.do("add_fact", text="One", rules=[])
        self.pass_time(59)
        self.assertTrue(self.holds(task))
        self.pass_time(70)
        self.assertFalse(self.holds(task))
        self.assertEqual(1, len(self.reports), self.reports)
        self.assertIn("the folder of harbor is blocked", self.reports[0])
        in_the_way.unlink()
        in_the_way.mkdir()
        self.pass_time(2)
        self.do("add_rule", key=self.owner, text="One rule")

    @unittest.skipUnless(os.name == "nt", "elsewhere an open file can be removed")
    def test_a_file_that_cannot_be_removed_yet_is_handled_once(self):
        path = self.put("add_fact", text="One", rules=[])
        with open(path, encoding="utf-8"):
            self.pass_time(3)
            self.assertEqual("saved", self.answer(path)["state"])
            self.assertTrue(path.exists())
        self.way.turn()
        self.assertFalse(path.exists())
        self.assertEqual(2, self.store.last_entry(self.project)[0])


if __name__ == "__main__":
    unittest.main()
