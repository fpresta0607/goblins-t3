"""What a command prints: short IDs, nothing twice, and nothing in a text ever changed."""

import contextlib
import json
import re
import unittest
from unittest import mock

from test_shared_chat import ProgramCase
from test_shared_store import StoreCase

import store as store_module
from chat import Refusal, as_printed, the_one
from store import FOLDER, MEMBER

WHOLE = re.compile(r"[0-9a-f]{16,}")


class PrintedTest(unittest.TestCase):
    """The line itself, for the answers that a real project hardly ever gives."""

    def test_what_people_wrote_is_never_shortened_or_changed(self):
        whole = "0123456789abcdef" * 2
        for name in ("text", "title", "result", "handoff", "reason", "proof", "done_when", "issue", "out_of_use", "note"):
            with self.subTest(name):
                fields = {f"task:{whole}": {"id": whole, name: whole}}
                self.assertEqual({name: whole}, as_printed("read", {"state": "read", "fields": fields}, "Ada")["fields"]["task:01234567"])

    def test_two_ids_with_the_same_beginning_stay_whole_where_one_would_hide_the_other(self):
        one, two, other = "a" * 32, "a" * 31 + "b", "c" * 32
        answer = {"state": "read", "fields": {f"fact:{item}": {"id": item, "kind": "fact", "text": item} for item in (one, two, other)}}
        self.assertEqual([f"fact:{one}", f"fact:{two}", "fact:cccccccc"], list(as_printed("read", answer, "Ada")["fields"]))

    def test_a_beginning_that_fits_several_names_them_whole(self):
        one, two = "a" * 32, "a" * 31 + "b"
        self.assertEqual(one, the_one(one, [two, one]))
        self.assertIsNone(the_one("a" * 7, [one]))
        self.assertIsNone(the_one("b" * 8, [one, two]))
        with self.assertRaises(Refusal) as refused:
            the_one("a" * 8, [two, one])
        self.assertIn(f"{one}, {two}", str(refused.exception))

    def test_what_is_empty_is_left_out_but_no_number(self):
        answer = {"state": "read", "facts": 0, "open_tasks": [{"id": "a" * 32, "holder": None, "handoff_waits": False}], "hits": []}
        self.assertEqual({"state": "read", "facts": 0, "open_tasks": [{"id": "a" * 8}], "hits": []},
                         as_printed("read", answer, "Ada"))


class ShortCase(ProgramCase):
    def setUp(self):
        super().setUp()
        self.world.start()
        self.printed("read")
        self.printed("read", chat="chat-2")

    def printed(self, *arguments, **options):
        """The last line exactly as it stands there."""
        self.lines = self.command(*arguments, **options)[1].out.splitlines()
        return json.loads(self.lines[-1])


class ShortTest(ShortCase):
    def test_no_answer_prints_a_whole_id_and_each_stands_there_once(self):
        fact = self.printed("add-fact", "The pier is red")
        self.assertEqual({"op", "state", "number", "item", "version", "current"}, fact.keys())
        self.assertEqual({"kind", "text", "date"}, fact["current"].keys())
        task = self.printed("add-task", "Paint it")
        claim = self.printed("claim", task["task"])
        self.assertEqual({"title", "state", "date"}, claim["current"].keys())
        rules = self.printed("read")["rules"]
        for words in (["read"], ["read", "--all"], ["read", fact["item"]], ["read", task["task"]], ["read", fact["item"], "--history"],
                      ["search", "pier"], ["add-fact", "The pier is red, says Dana", "--task", task["task"]],
                      ["change-fact", fact["version"], "The pier is blue"], ["claim", task["task"]],
                      ["finish", claim["claim"], "--rules", rules, "--result", "It is blue"], ["claim", task["task"]]):
            with self.subTest(words):
                self.printed(*words)
                for line in self.lines:
                    self.assertIsNone(WHOLE.search(line), line)
                    found = re.findall(r'"(?:\w+:)?([0-9a-f]{8})"', line)
                    self.assertEqual(sorted(set(found)), sorted(found), line)

    def test_a_renewal_that_counts_prints_only_that(self):
        task = self.printed("add-task", "Paint it")["task"]
        self.printed("claim", task)
        for words in (["read"], ["search", "pier"]):
            self.printed(*words, "--task", task)
            self.assertEqual({"op": "renew", "state": "saved"}, json.loads(self.lines[0]))
        self.printed("read", "--task", task, chat="chat-2")
        self.assertIn("holds no claim", json.loads(self.lines[0])["reason"])

    def test_a_holder_is_one_line_and_only_the_task_itself_names_the_chat(self):
        task = self.printed("add-task", "Paint it")["task"]
        claim = self.printed("claim", task)["claim"]
        name = f"task:{task}"
        shown = [self.printed("read", chat="chat-3")["open_tasks"][0], self.printed("read", "--all", chat="chat-2")["fields"][name],
                 self.printed("claim", task, chat="chat-2")["current"][name]]
        for one in shown:
            self.assertEqual("Ada on desk", one["holder"])
            self.assertNotIn("claim", one)
        whole = self.printed("read", task, chat="chat-2")["fields"][name]
        self.assertEqual({"chat": "chat-1", "person": "Ada", "machine": "desk"}, whole["holder"])
        self.assertNotIn("claim", whole)
        self.assertEqual(claim, self.printed("read", task)["fields"][name]["claim"])

    def test_the_history_names_the_text_once_and_who_wrote_each_version(self):
        fact = self.printed("add-fact", "The pier is red")
        self.printed("change-fact", fact["version"], "The pier is blue")
        shown = self.printed("read", fact["item"], "--history")
        self.assertEqual((fact["item"], "fact"), (shown["id"], shown["kind"]))
        self.assertEqual(["The pier is red", "The pier is blue"], [version["text"] for version in shown["history"]])
        self.assertEqual("chat-1", shown["history"][0]["written_by"]["chat"])
        self.assertFalse({"id", "kind"} & shown["history"][0].keys())

    def test_an_answer_that_comes_late_shows_what_is_different_by_now(self):
        """On top stands what was saved then, and in "current" what holds now."""
        self.world.kill()
        self.printed("add-fact", "The pier is red", wait=0.1)
        self.world.start()
        ruler = self.world.chat(self.owner, "owner")
        self.world.wait_for(lambda: ruler.search("pier")["hits"])
        fact, = ruler.search("pier")["hits"]
        ruler.ask("change_fact", item=fact["id"], version=fact["version"], text="The pier is blue")
        late = self.printed("add-fact", "The pier is red")
        self.assertEqual((fact["version"][:8], "The pier is blue"), (late["version"], late["current"]["text"]))
        self.assertNotEqual(late["version"], late["current"]["version"])


class BeginningTest(ShortCase):
    def whole(self, table, short):
        """The whole ID that begins like this."""
        def look():
            with contextlib.closing(self.world.database()) as database:
                return database.execute(f"SELECT id FROM {table} WHERE id LIKE ?||'%'", (short,)).fetchone()[0]

        return self.world.stopped(look)

    def test_every_command_takes_the_short_one_the_whole_one_and_what_lies_between(self):
        for length in (8, 19, 32):
            with self.subTest(length):
                fact, task = self.printed("add-fact", f"The pier has {length} posts"), self.printed("add-task", "Paint it")["task"]
                self.assertEqual(8, len(task))
                whole_task = self.whole("tasks", task)[:length]
                version = self.whole("versions", fact["version"])[:length]
                self.assertEqual([f"task:{task}"], list(self.printed("read", whole_task)["fields"]))
                claim = self.printed("claim", whole_task)["claim"]
                self.printed("read", "--task", whole_task)
                self.assertEqual("saved", json.loads(self.lines[0])["state"])
                self.assertEqual("saved", self.printed("change-fact", version, f"It has {length} posts", "--task", whole_task)["state"])
                self.assertIn("history", self.printed("read", self.whole("texts", fact["item"])[:length], "--history"))
                self.assertEqual("saved", self.printed("release", self.whole("claims", claim)[:length], "--handoff", "x")["state"])

    def test_both_tasks_when_one_replaces_the_other(self):
        stays, twice = (self.printed("add-task", title)["task"] for title in ("Paint it", "Paint it red"))
        self.assertIn("not exist", self.printed("drop-task", twice, "Twice", "--replaced-by", stays[:7])["reason"])
        self.assertIn("itself", self.printed("drop-task", twice, "Twice", "--replaced-by", twice)["reason"])
        dropped = self.printed("drop-task", twice, "Twice", "--replaced-by", stays)
        self.assertEqual(("saved", stays), (dropped["state"], dropped["current"]["replaced_by"]))
        saved, = self.world.chat(self.member).read([twice])["fields"].values()
        self.assertEqual(self.whole("tasks", stays), saved["replaced_by"])

    def test_less_than_eight_signs_are_no_id(self):
        fact, task = self.printed("add-fact", "The pier is red"), self.printed("add-task", "Paint it")["task"]
        self.assertEqual([fact["item"][:7]], self.printed("read", fact["item"][:7])["not_found"])
        self.assertIn("not exist", self.printed("claim", task[:7])["reason"])
        self.assertIn("not the version", self.printed("change-fact", fact["version"][:7], "x")["reason"])
        self.assertIn("no fact", self.printed("read", fact["item"][:7], "--history")["reason"])

    def test_a_claim_that_has_ended_is_never_taken_for_one_that_begins_alike(self):
        tasks = [self.printed("add-task", title)["task"] for title in ("Paint it", "Oil it")]
        whole = [self.whole("tasks", task) for task in tasks]
        first, _ = (self.printed("claim", task)["claim"] for task in tasks)
        self.printed("release", first, "--handoff", "x")
        ended, held = ("ab" * 4 + end * 24 for end in "12")

        def make_alike():
            with contextlib.closing(self.world.database()) as database, database:
                database.executemany("UPDATE claims SET id=? WHERE task=?", zip((ended, held), whole))

        self.world.stopped(make_alike)
        self.world.chat(self.member)._hold(whole[1], held)
        rules = self.printed("read")["rules"]
        for words in (["release", "ab" * 4, "--handoff", "x"], ["finish", "ab" * 4, "--rules", rules, "--result", "x"]):
            self.assertIn(f"{ended}, {held}", self.printed(*words)["reason"])
        self.assertEqual("saved", self.printed("release", held[:9], "--handoff", "x")["state"])

    def test_the_rules_too(self):
        task = self.printed("add-task", "Paint it")["task"]
        claim = self.printed("claim", task)["claim"]
        rules = self.printed("read")["rules"]
        for wrong in (rules[:7], "0" * 8):
            self.assertIn("not the rules", self.printed("finish", claim, "--rules", wrong, "--result", "x")["reason"])
        self.assertEqual("saved", self.printed("finish", claim, "--rules", rules, "--result", "x")["state"])

    def test_an_old_version_still_shows_that_the_chat_has_not_seen_the_new_one(self):
        """The order is that of a lost answer: what the short version names was replaced by what nobody has seen."""
        fact = self.printed("add-fact", "The pier is red")
        self.printed("read", fact["item"], chat="chat-2")
        self.printed("change-fact", fact["version"], "The pier is blue")
        self.printed("read", fact["item"], chat="chat-2")
        self.assertEqual("refused", self.printed("change-fact", fact["version"], "The pier is green", chat="chat-2")["state"])
        self.assertEqual(["The pier is blue"], [one["text"] for one in self.printed("read", chat="chat-2")["changed_facts"]])


class SeveralTest(StoreCase):
    """In the home, also with IDs that begin alike."""

    def test_read_shows_all_of_them_and_every_other_question_names_them_whole(self):
        tasks = ["ab" * 4 + end * 24 for end in "12"]
        for task in tasks:
            self.store._run("INSERT INTO tasks(id, project, title, date) VALUES(?,?,'Paint','2026-01-02T03:04:05+00:00')", task, self.project)
        self.assertEqual([f"task:{task}" for task in tasks], list(self.send(self.member, "read", ids=["ab" * 4])["fields"]))
        self.assert_refused(self.send(self.member, "claim", task="ab" * 4, rules=[]), ", ".join(tasks))
        self.saved(self.member, "claim", task="ab" * 4 + "1", rules=[])

    def test_a_new_id_begins_like_no_other_of_its_kind(self):
        """Otherwise a chat that names a short one from before a change could change something else."""
        first, alike, other, entry = "ab" * 16, "ab" * 4 + "cd" * 12, "ef" * 16, "0" * 32

        def saved(ids, op, **fields):
            with mock.patch.object(store_module, "new_id", side_effect=[*ids, entry]):
                return self.saved(self.member, op, rules=[], **fields)

        saved([first, first], "add_fact", text="The pier is red")
        fact = saved([alike, other, alike, other], "add_fact", text="The crane is tall")
        self.assertEqual((other, other), (fact["item"], fact["version"]))
        saved([first], "add_task", title="Paint")
        self.assertEqual(other, saved([alike, other], "add_task", title="Oil")["task"])
        saved([first], "claim", task=first)
        self.assertEqual(other, saved([alike, other], "claim", task=other)["claim"])

    def test_an_entry_and_the_answer_name_the_whole_id(self):
        fact, task = self.saved(self.member, "add_fact", text="The pier is red", rules=[])["item"], self.a_task()
        claim = self.saved(self.member, "claim", task=task[:8], rules=[])
        self.assertEqual(task, claim["task"])
        self.assertEqual(claim["claim"], self.saved(self.member, "renew", claim=claim["claim"][:8])["claim"])
        done = self.saved(self.member, "finish", claim=claim["claim"][:8], result="x", rules=[])
        self.assertEqual((task, claim["claim"]), (done["task"], done["claim"]))
        self.assertEqual(fact, self.send(self.member, "history", item=fact[:8])["history"][0]["id"])
        for entry in self.entries()[2:]:
            content = json.loads(entry["content"])
            self.assertIn(content["task"], [name.split(":")[1] for name in content["fields"]] or [task])

    def test_a_refusal_by_a_beginning_shows_the_task_as_it_stands(self):
        """Also of one that is finished or taken, and of a claim that has ended."""
        task = self.a_task()
        claim = self.saved(self.member, "claim", task=task, rules=[])["claim"]
        name = f"task:{task}"
        taken = self.send(self.member, "claim", task=task[:8], rules=[], chat="chat-2")
        other = self.send(self.member, "release", claim=claim[:8], handoff="x", chat="chat-2")
        self.saved(self.member, "finish", claim=claim, result="x", rules=[])
        ended = self.send(self.member, "release", claim=claim[:8], handoff="x")
        done = self.send(self.member, "claim", task=task[:8], rules=[])
        for answer, reason, state in ((taken, "taken", "open"), (other, "another chat", "open"), (ended, "has ended", "done"),
                                      (done, "is finished", "done")):
            with self.subTest(reason):
                self.assert_refused(answer, reason)
                self.assertEqual((task, state), (answer["current"][name]["id"], answer["current"][name]["state"]))

    def test_a_beginning_never_reaches_into_another_project(self):
        other = self.store.add_project("castle", "Ada", "desk")[MEMBER]
        self.ways[other] = FOLDER
        task = self.a_task()
        self.assertEqual([task[:8]], self.send(other, "read", ids=[task[:8]])["not_found"])
        claim = self.saved(self.member, "claim", task=task, rules=[])["claim"]
        self.assert_refused(self.send(other, "renew", claim=claim[:8]), "does not exist in this project")


if __name__ == "__main__":
    unittest.main()
