"""Rules 5, 6 and 9."""

import hashlib
import json
import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import shared_world  # noqa: F401, it finds the program

import store as store_module
from files import Refusal
from store import FOLDER, MEMBER, OWNER, Store, Unreadable

MACHINE = "b" * 32
LAPTOP = f"ssh:{MACHINE}"


class StoreCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        store_module.create(self.folder / "main.db", "c" * 32, "d" * 32)
        self.store = Store(self.folder / "main.db", 60)
        self.machines = {"laptop": {"id": MACHINE, "ssh": "laptop", "keys": {}}}
        self.addCleanup(lambda: self.store.close())
        ids = self.store.add_project("harbor", "Ada", "desk")
        self.project, self.owner, self.member = ids["project"], ids[OWNER], ids[MEMBER]
        self.ways = {self.owner: FOLDER, self.member: FOLDER}

    def send(self, sender, op, /, *, chat="chat-1", request_id=None, **fields):
        request_id = request_id or secrets.token_hex(16)
        body = json.dumps({"form": 1, "request": request_id, "chat": chat, "op": op, **fields}).encode()
        return self.store.handle(sender, self.ways.get(sender, LAPTOP), request_id, body)

    def saved(self, *arguments, **fields):
        answer = self.send(*arguments, **fields)
        self.assertEqual("saved", answer["state"], answer)
        return answer

    def assert_refused(self, answer, reason):
        self.assertEqual("refused", answer["state"], answer)
        self.assertIn(reason, answer["reason"])

    def add_key(self, project="harbor"):
        key = self.machines["laptop"]["keys"][project] = secrets.token_hex(16)
        self.store.follow(self.machines)
        return key

    def take_back(self, project="harbor"):
        del self.machines["laptop"]["keys"][project]
        self.store.follow(self.machines)

    def rules(self):
        return [value["version"] for name, value in self.fields().items() if name.startswith("rule:")]

    def fields(self):
        return self.store.fields(self.project)

    def saved_fields(self):
        """As an entry has them, which does not say what is missing."""
        return {name: {part: value for part, value in field.items() if (part, value) != ("proof", None)}
                for name, field in self.fields().items()}

    def entries(self):
        return self.store.connection.execute(
            "SELECT * FROM entries WHERE project=? ORDER BY number", (self.project,)).fetchall()

    def a_task(self):
        return self.saved(self.member, "add_task", title="Paint the pier", rules=self.rules())["task"]

    def claim(self, task, key=None, chat="chat-1"):
        return self.saved(key or self.member, "claim", chat=chat, task=task, rules=self.rules())["claim"]


class RequestTest(StoreCase):
    def test_a_repeat_gets_the_saved_answer_even_after_a_later_change(self):
        first = dict(request_id="a" * 32, text="The pier is red", rules=[])
        answer = self.saved(self.member, "add_fact", **first)
        self.assertEqual("The pier is red", answer["current"][f"fact:{answer['item']}"]["text"])
        self.assertEqual(answer, self.send(self.member, "add_fact", **first))
        self.saved(self.member, "change_fact", item=answer["item"], version=answer["version"], text="Blue", rules=[])
        number = self.store.last_entry(self.project)[0]

        now = {f"fact:{answer['item']}": self.fields()[f"fact:{answer['item']}"]}
        self.assertEqual("Blue", next(iter(now.values()))["text"])
        self.assertEqual({**answer, "current": now}, self.send(self.member, "add_fact", **first))
        self.assertEqual(number, self.store.last_entry(self.project)[0])

    def test_the_same_id_with_other_content_is_refused(self):
        self.saved(self.member, "add_fact", request_id="a" * 32, text="One", rules=[])
        self.assert_refused(self.send(self.member, "add_fact", request_id="a" * 32, text="Two", rules=[]), "other content")
        self.assert_refused(
            self.send(self.member, "add_fact", chat="chat-2", request_id="a" * 32, text="One", rules=[]), "other content")

    def test_a_refusal_stays_a_refusal_when_it_would_be_possible_later(self):
        task = self.a_task()
        claim = self.claim(task)
        late = dict(chat="chat-2", request_id="b" * 32, task=task, rules=[])
        self.assert_refused(self.send(self.member, "claim", **late), "taken")
        self.saved(self.member, "release", claim=claim, handoff="half done")
        again = self.send(self.member, "claim", **late)
        self.assert_refused(again, "taken")
        shown = again["current"][f"task:{task}"]
        self.assertEqual((None, "half done"), (shown["claim"], shown["handoff"]))

    def test_a_repeated_refusal_shows_the_texts_as_they_are_now(self):
        fact = self.saved(self.member, "add_fact", text="One", rules=[])
        rule = self.saved(self.owner, "add_rule", text="Wear a helmet")
        old = dict(item=fact["item"], version=fact["version"], text="late", rules=self.rules())
        second = self.saved(self.member, "change_fact", **{**old, "text": "Two"})
        late, no_rules = dict(request_id="a" * 32, **old), dict(request_id="b" * 32, text="late", rules=[])
        self.assert_refused(self.send(self.member, "change_fact", **late), "changed since")
        self.assert_refused(self.send(self.member, "add_fact", **no_rules), "rules changed")
        self.saved(self.member, "change_fact", **{**old, "version": second["version"], "text": "Three"})
        self.saved(self.owner, "change_rule", item=rule["item"], version=rule["version"], text="Wear a red helmet")
        self.saved(self.owner, "add_rule", text="Wear gloves")
        again = self.send(self.member, "change_fact", **late)
        self.assert_refused(again, "changed since")
        self.assertEqual(["Three"], [shown["text"] for shown in again["current"].values()])
        again = self.send(self.member, "add_fact", **no_rules)
        self.assert_refused(again, "rules changed")
        self.assertEqual({"Wear a red helmet", "Wear gloves"}, {shown["text"] for shown in again["current"].values()})

    def test_a_repeated_answer_says_that_the_chat_has_the_task_only_while_its_claim_is_open(self):
        task = self.a_task()
        first = dict(request_id="a" * 32, task=task, rules=[])
        claim = self.saved(self.member, "claim", **first)["claim"]
        requests = {
            "claim": ("claim", first), "renewal": ("renew", dict(request_id="b" * 32, claim=claim)),
            "second claim": ("claim", dict(request_id="c" * 32, task=task, rules=[]))}
        answers = {name: self.send(self.member, op, **fields) for name, (op, fields) in requests.items()}
        self.assertEqual(["saved", "saved", "refused"], [answer["state"] for answer in answers.values()])
        for name, (op, fields) in requests.items():
            self.assertEqual(answers[name], self.send(self.member, op, **fields), name)
        self.store.add_time(FOLDER, 60)
        self.claim(task, chat="chat-2")
        for name, (op, fields) in requests.items():
            with self.subTest(name):
                again = self.send(self.member, op, **fields)
                self.assert_refused(again, "this claim has ended: time")
                self.assertEqual({f"task:{task}": self.fields()[f"task:{task}"]}, again["current"])

    def test_a_claim_shows_the_whole_task_with_its_handoff(self):
        task = self.a_task()
        self.saved(self.member, "release", claim=self.claim(task), handoff="half done")
        answer = self.saved(self.member, "claim", task=task, rules=[])
        self.assertEqual({f"task:{task}": self.fields()[f"task:{task}"]}, answer["current"])
        self.assertEqual("half done", answer["current"][f"task:{task}"]["handoff"])

    def test_a_renewal_shows_the_task_with_its_handoff(self):
        task = self.a_task()
        self.saved(self.member, "release", claim=self.claim(task), handoff="Dana has the key")
        answer = self.saved(self.member, "renew", claim=self.claim(task))
        self.assertEqual({f"task:{task}": self.fields()[f"task:{task}"]}, answer["current"])
        self.assertEqual("Dana has the key", answer["current"][f"task:{task}"]["handoff"])

    def test_each_saved_answer_shows_what_stands_in_the_database(self):
        """A shell can change a text on the way, and only its chat can see that."""
        fact = self.saved(self.member, "add_fact", text="One bumper costs 5 crowns", rules=[])
        rule = self.saved(self.owner, "add_rule", text="Wear a helmet")
        task = self.a_task()
        claim = self.claim(task)
        for sender, op, name, fields in (
                (self.member, "change_fact", "fact", {"item": fact["item"], "version": fact["version"], "text": "Two"}),
                (self.owner, "change_rule", "rule", {"item": rule["item"], "version": rule["version"], "text": "Gloves"}),
                (self.member, "add_task", "task", {"title": "Oil the crane"}),
                (self.member, "release", "task", {"claim": claim, "handoff": "Dana has the key"}),
                (self.member, "finish", "task", {"result": "painted"})):
            with self.subTest(op):
                if op == "finish":
                    fields["claim"] = self.claim(task)
                if op in ("change_fact", "add_task", "finish"):
                    fields["rules"] = self.rules()
                answer = self.saved(sender, op, **fields)
                item = f"{name}:{answer['task' if name == 'task' else 'item']}"
                self.assertEqual({item: self.fields()[item]}, answer["current"])
                text = [fields[one] for one in ("text", "title", "handoff", "result") if one in fields]
                self.assertIn(*text, answer["current"][item].values())

    def test_a_chat_that_gave_the_task_back_itself_is_told_so(self):
        """Two answers in a row were lost. Otherwise it would take the task again that it has just given back."""
        for op, fields, reason in (("release", {"handoff": "half done"}, "this chat gave the task back itself"),
                                   ("finish", {"result": "done", "rules": []}, "this chat finished the task itself")):
            with self.subTest(op):
                claim = self.claim(self.a_task())
                renewal = dict(request_id=secrets.token_hex(16), claim=claim)
                self.saved(self.member, "renew", **renewal)
                self.saved(self.member, op, claim=claim, **fields)
                self.assert_refused(self.send(self.member, "renew", **renewal), reason)
                self.assert_refused(self.send(self.member, op, claim=claim, **fields), reason)
                other = self.send(self.member, op, chat="chat-2", claim=claim, **fields)
                self.assert_refused(other, f"this claim has ended: {op}")

    def test_only_the_chat_that_has_the_task_already_is_told_so(self):
        task = self.a_task()
        claim = self.claim(task)
        again = self.send(self.member, "claim", task=task, rules=[])
        self.assert_refused(again, "this chat has this task already")
        self.assertEqual(claim, again["current"][f"task:{task}"]["claim"]["id"])
        self.assert_refused(self.send(self.member, "claim", chat="chat-2", task=task, rules=[]), "taken")
        self.assert_refused(self.send(self.add_key(), "claim", task=task, rules=[]), "taken")

    def test_reading_and_searching_are_not_saved(self):
        self.saved(self.member, "add_fact", text="The crane lifts two tons", rules=[])
        question = dict(request_id="d" * 32, text="crane")
        self.assertEqual(1, len(self.send(self.member, "search", **question)["hits"]))
        self.saved(self.member, "add_fact", text="The crane is green", rules=[])
        self.assertEqual(2, len(self.send(self.member, "search", **question)["hits"]))
        saved = self.store.connection.execute("SELECT count(*) FROM requests").fetchone()[0]
        self.assertEqual(2, saved)

    def test_entries_have_no_gaps_and_each_checksum_covers_the_one_before(self):
        task = self.a_task()
        self.claim(task)
        previous = store_module.checksum(self.project)
        for number, entry in enumerate(self.entries(), 1):
            self.assertEqual(number, entry["number"])
            self.assertEqual(store_module.checksum(previous + entry["content"]), entry["checksum"])
            previous = entry["checksum"]

    def test_the_entries_together_are_the_context(self):
        task = self.a_task()
        claim = self.claim(task)
        fact = self.saved(self.member, "add_fact", text="One", rules=[])
        self.saved(self.member, "change_fact", item=fact["item"], version=fact["version"], text="Two", rules=[])
        self.saved(self.owner, "add_rule", text="Wear a helmet")
        self.saved(self.member, "finish", claim=claim, result="done", rules=self.rules())
        fields = {}
        for entry in self.entries():
            fields |= json.loads(entry["content"])["fields"]
        self.assertEqual(self.saved_fields(), fields)

    def test_nothing_of_a_request_is_saved_when_saving_breaks_off(self):
        before = "\n".join(self.store.connection.iterdump())
        real = self.store._run

        def broken(sql, *values):
            if sql.startswith("INSERT INTO requests"):
                raise sqlite3.OperationalError("disk I/O error")
            real(sql, *values)

        with mock.patch.object(self.store, "_run", broken), self.assertRaises(sqlite3.OperationalError):
            self.send(self.member, "add_fact", text="One", rules=[])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_a_request_of_a_newer_form_is_answered_with_unknown_and_not_saved(self):
        body = json.dumps({"form": 3, "request": "e" * 32, "chat": "c", "op": "later", "new": {}}).encode()
        before = "\n".join(self.store.connection.iterdump())
        answer = self.store.handle(self.member, FOLDER, "e" * 32, body)
        self.assertEqual("unknown", answer["state"])
        self.assertIn("the home of this project needs a newer program", answer["reason"])
        self.assertEqual(before, "\n".join(self.store.connection.iterdump()))

    def test_after_an_update_a_request_of_the_form_before_keeps_its_content_and_its_answer(self):
        old, older = "e" * 32, "f" * 32
        with mock.patch.object(store_module, "FORM", 1):
            first = self.send(self.member, "add_fact", request_id=old, text="One", rules=[])
        with mock.patch.object(store_module, "FORM", 2):
            self.assertEqual(first, self.send(self.member, "add_fact", request_id=old, text="One", rules=[]))
            self.assertEqual("saved", self.send(self.member, "add_fact", request_id=older, text="Two", rules=[])["state"])
        facts = [field["text"] for name, field in self.store.fields(self.project).items() if name.startswith("fact:")]
        self.assertEqual(["One", "Two"], facts)

    def test_what_is_no_request_is_not_saved(self):
        good = {"form": 1, "request": "e" * 32, "chat": "c", "op": "read", "ids": []}
        for body in (b"", b"{", b"[]", b"\xff\xfe", b"[" * 200_000, json.dumps({**good, "request": 5}).encode(),
                     *(json.dumps({**good, "form": form}).encode() for form in (0, "1", True, 1.5, None)),
                     json.dumps({**good, "request": "f" * 32}).encode(), b'{"request":"\\ud800"}',
                     json.dumps({**good, "chat": "\ud800"}).encode(), b"1" * 5000, b" " * 100_001):
            with self.subTest(body=body[:40]), self.assertRaises(Unreadable) as raised:
                self.store.handle(self.member, FOLDER, "e" * 32, body)
        self.assertIn("100,000 bytes", str(raised.exception))

    def test_a_text_without_a_sign_in_it_is_refused(self):
        """An empty handoff would replace the one before it."""
        fact, rule = self.saved(self.member, "add_fact", text="a", rules=[]), self.saved(self.owner, "add_rule", text="a")
        claim = self.claim(self.a_task())
        fact, rule = ({"item": one["item"], "version": one["version"]} for one in (fact, rule))
        steps = (
            ("text", (("add_fact", {}), ("change_fact", fact), ("add_rule", {}), ("change_rule", rule))),
            ("reason", (("retire_fact", fact), ("retire_rule", rule))), ("title", (("add_task", {}),)),
            ("handoff", (("release", {"claim": claim}),)), ("result", (("finish", {"claim": claim}),)))
        before = self.fields()
        for name, operations in steps:
            for op, fields in operations:
                role, names = store_module.OPERATIONS[op]
                fields = {**fields, **({"rules": self.rules()} if "rules" in names else {})}
                for empty in ("", " \n\t\u00a0"):
                    with self.subTest(op=op, empty=empty):
                        key = self.owner if role == OWNER else self.member
                        self.assert_refused(self.send(key, op, **fields, **{name: empty}), f"the {name} is empty")
        self.assertEqual(before, self.fields())

    def test_the_id_of_a_claim_stands_behind_the_handoff_also_in_an_answer_given_again(self):
        task = self.a_task()
        self.saved(self.member, "release", claim=self.claim(task), handoff="Dana has the key")
        request = {"request_id": "a" * 32, "task": task, "rules": []}
        first = self.saved(self.member, "claim", **request)
        renewal = {"request_id": "b" * 32, "claim": first["claim"]}
        for answer in (first, self.send(self.member, "claim", **request),
                       self.saved(self.member, "renew", **renewal), self.send(self.member, "renew", **renewal),
                       self.send(self.member, "claim", task=task, rules=[])):
            shown = json.dumps(answer)
            self.assertLess(shown.index("Dana has the key"), shown.index(first["claim"]))


class RightsTest(StoreCase):
    def test_a_person_project_or_role_in_the_text_is_refused(self):
        other = self.store.add_project("secret", "Ada", "desk")
        for name, value in (("person", "Ben"), ("project", other["project"]), ("role", OWNER), ("key", self.owner)):
            with self.subTest(name):
                self.assert_refused(self.send(self.member, "add_fact", text="x", rules=[], **{name: value}), "wrong fields")

    def test_only_the_owner_may_do_the_owners_steps(self):
        rule = self.saved(self.owner, "add_rule", text="Wear a helmet")
        steps = {
            "add_rule": {"text": "x"}, "change_rule": {"item": rule["item"], "version": rule["version"], "text": "x"},
            "retire_rule": {"item": rule["item"], "version": rule["version"], "reason": "x"}, "end_claim": {"claim": "x"}}
        self.assertEqual(steps.keys(), {op for op, (role, _) in store_module.OPERATIONS.items() if role == OWNER})
        for op, fields in steps.items():
            with self.subTest(op):
                self.assert_refused(self.send(self.member, op, **fields), "only the project's owner")

    def test_ids_of_another_project_do_not_exist_here(self):
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER, other[OWNER]: FOLDER}
        task = self.saved(other[MEMBER], "add_task", title="Hidden plan", rules=[])["task"]
        fact = self.saved(other[MEMBER], "add_fact", text="Hidden fact", rules=[])
        claim = self.saved(other[MEMBER], "claim", task=task, rules=[])["claim"]
        for key, op, fields in (
                (self.member, "claim", {"task": task, "rules": []}),
                (self.member, "change_fact", {"item": fact["item"], "version": fact["version"], "text": "x", "rules": []}),
                (self.member, "retire_fact", {"item": fact["item"], "version": fact["version"], "reason": "x", "rules": []}),
                (self.member, "history", {"item": fact["item"]}),
                (self.member, "finish", {"claim": claim, "result": "x", "rules": []}),
                (self.member, "release", {"claim": claim, "handoff": "x"}), (self.member, "renew", {"claim": claim}),
                (self.owner, "end_claim", {"claim": claim})):
            with self.subTest(op):
                answer = self.send(key, op, **fields)
                self.assertEqual("refused", answer["state"])
                self.assertNotIn("Hidden", json.dumps(answer))
        self.assertEqual([], self.send(self.member, "search", text="hidden fact")["hits"])
        for op, fields in (("read_all", {}), ("overview", {}), ("read", {"ids": [task, fact["item"], other["project"]]})):
            answer = self.send(self.member, op, **fields)
            self.assertEqual("read", answer["state"])
            self.assertEqual(fields.get("ids", []), answer.pop("not_found", []))
            for hidden in ("Hidden", "secret", task, fact["item"], fact["version"], claim):
                self.assertNotIn(hidden, json.dumps(answer))

    def test_a_key_works_only_on_its_own_way(self):
        far = self.add_key()
        self.assertEqual("read", self.send(far, "read", ids=[])["state"])
        self.ways[far] = FOLDER
        self.assert_refused(self.send(far, "read", ids=[]), "not valid")

    def test_a_key_that_is_taken_back_ends_its_claims_and_gets_nothing_more(self):
        far = self.add_key()
        task = self.a_task()
        first = dict(request_id="a" * 32, task=task, rules=[])
        self.saved(far, "claim", **first)
        self.take_back()
        self.assertIsNone(self.fields()[f"task:{task}"]["claim"])
        self.assert_refused(self.send(far, "claim", **first), "not valid")
        self.assert_refused(self.send(far, "read", ids=[]), "not valid")


class VersionTest(StoreCase):
    def test_a_change_of_an_outdated_version_gets_the_new_text(self):
        fact = self.saved(self.member, "add_fact", text="One", rules=[])
        change = dict(item=fact["item"], version=fact["version"], rules=[])
        self.saved(self.member, "change_fact", text="Two", **change)
        answer = self.send(self.member, "change_fact", text="Three", **change)
        self.assert_refused(answer, "changed since")
        self.assertEqual("Two", answer["current"][f"fact:{fact['item']}"]["text"])

    def test_work_under_an_old_rule_is_refused_with_the_new_rule(self):
        rule = self.saved(self.owner, "add_rule", text="Wear a helmet")
        old = self.rules()
        task = self.a_task()
        claim = self.claim(task)
        self.saved(self.owner, "change_rule", item=rule["item"], version=rule["version"], text="Wear a red helmet")
        for op, fields in (("finish", {"claim": claim, "result": "x"}), ("claim", {"task": task}),
                           ("add_fact", {"text": "x"}), ("add_task", {"title": "x"})):
            with self.subTest(op):
                answer = self.send(self.member, op, rules=old, **fields)
                self.assert_refused(answer, "rules changed")
                self.assertEqual("Wear a red helmet", answer["current"][f"rule:{rule['item']}"]["text"])
        self.saved(self.member, "finish", claim=claim, result="x", rules=self.rules())


class ClaimTest(StoreCase):
    def test_a_task_has_one_open_claim(self):
        task = self.a_task()
        self.claim(task)
        self.assert_refused(self.send(self.add_key(), "claim", chat="chat-2", task=task, rules=[]), "taken")

    def test_renew_release_and_finish_need_the_open_claim_the_same_key_and_the_same_chat(self):
        far = self.add_key()
        for op, fields in (("renew", {}), ("release", {"handoff": "h"}), ("finish", {"result": "r", "rules": []})):
            with self.subTest(op):
                claim = self.claim(self.a_task())
                self.assert_refused(self.send(self.member, op, chat="chat-2", claim=claim, **fields), "another chat")
                self.assert_refused(self.send(far, op, claim=claim, **fields), "another chat")
                self.assert_refused(self.send(self.member, op, claim="0" * 32, **fields), "does not exist")
                self.saved(self.member, op, claim=claim, **fields)
                if op != "renew":
                    self.assert_refused(self.send(self.member, op, claim=claim, **fields), "has ended")

    def test_late_work_is_kept_as_evidence_and_does_not_count(self):
        task = self.a_task()
        claim = self.claim(task)
        self.saved(self.owner, "end_claim", claim=claim)
        self.assert_refused(self.send(self.member, "finish", claim=claim, result="late work", rules=[]), "has ended")
        self.assertEqual("open", self.fields()[f"task:{task}"]["state"])
        evidence = self.store.connection.execute("SELECT evidence FROM requests WHERE evidence NOT NULL").fetchall()
        self.assertEqual(["late work"], [json.loads(row[0])["result"] for row in evidence])

    def test_a_fact_or_a_task_for_a_task_needs_the_open_claim_and_renews_it(self):
        fact = self.saved(self.member, "add_fact", text="One", rules=[])
        steps = (("add_fact", {"text": "late"}), ("add_task", {"title": "late"}),
                 ("change_fact", {"item": fact["item"], "version": fact["version"], "text": "later"}))
        for number, (op, fields) in enumerate(steps, 1):
            with self.subTest(op):
                task = self.a_task()
                claim = self.claim(task)
                self.store.add_time(FOLDER, 40)
                before = len(self.fields())
                self.saved(self.owner, "end_claim", claim=claim)
                self.assert_refused(self.send(self.member, op, claim=claim, rules=[], **fields), "has ended")
                self.assertEqual(before, len(self.fields()))
                kept = self.store.connection.execute("SELECT count(*) FROM requests WHERE evidence NOT NULL").fetchone()[0]
                self.assertEqual(2 * number - 1, kept)
                claim = self.claim(task)
                stolen = self.send(self.member, op, chat="chat-2", claim=claim, rules=[], **fields)
                self.assert_refused(stolen, "another chat")
                self.store.add_time(FOLDER, 40)
                self.saved(self.member, op, claim=claim, rules=[], **fields)
                self.store.add_time(FOLDER, 40)
                self.assertIsNotNone(self.fields()[f"task:{task}"]["claim"])
        self.assert_refused(self.send(self.member, "add_rule", claim="x", text="x"), "wrong fields")

    def test_the_time_of_each_way_runs_on_its_own(self):
        far = self.add_key()
        here, there = self.a_task(), self.a_task()
        self.claim(here)
        self.claim(there, key=far)
        self.store.add_time(FOLDER, 59)
        self.assertIsNotNone(self.fields()[f"task:{here}"]["claim"])
        self.store.add_time(FOLDER, 1)
        self.assertIsNone(self.fields()[f"task:{here}"]["claim"])
        self.assertIsNotNone(self.fields()[f"task:{there}"]["claim"])
        self.store.add_time(LAPTOP, 60)
        self.assertIsNone(self.fields()[f"task:{there}"]["claim"])

    def test_the_sum_survives_a_start_and_a_renewal_sets_it_to_zero(self):
        task = self.a_task()
        claim = self.claim(task)
        self.store.add_time(FOLDER, 40)
        self.store.close()
        self.store = Store(self.folder / "main.db", 60)
        self.saved(self.member, "renew", claim=claim)
        self.store.add_time(FOLDER, 40)
        self.assertIsNotNone(self.fields()[f"task:{task}"]["claim"])
        self.store.add_time(FOLDER, 20)
        self.assert_refused(self.send(self.member, "finish", claim=claim, result="x", rules=[]), "has ended: time")

    def test_every_end_of_a_claim_is_an_entry(self):
        far = self.add_key()

        def by_time(claim):
            self.store.add_time(LAPTOP, 60)

        def by_hand(claim):
            self.saved(self.owner, "end_claim", claim=claim)

        def by_restore(claim):
            self.store.prepare_restored("d" * 32)

        def by_key(claim):
            self.take_back()

        for end in (by_time, by_hand, by_restore, by_key):
            with self.subTest(end.__name__):
                task = self.a_task()
                claim = self.claim(task, key=far)
                before = self.store.last_entry(self.project)[0]
                end(claim)
                changed = {}
                for entry in self.entries()[before:]:
                    changed |= json.loads(entry["content"])["fields"]
                self.assertIsNone(changed[f"task:{task}"]["claim"])

    def test_nothing_is_written_while_no_claim_is_open(self):
        before = self.store.connection.total_changes
        self.store.add_time(FOLDER, 5)
        self.assertEqual(before, self.store.connection.total_changes)


class FollowTest(StoreCase):
    """The settings say which machine has which key."""

    def test_a_key_that_the_database_does_not_know_is_entered_with_its_id(self):
        far = self.add_key()
        self.assertEqual("read", self.send(far, "read", ids=[])["state"])
        key, = (key for key in self.store.open_keys() if key["id"] == far)
        self.assertEqual(("Ada", "laptop", MEMBER, LAPTOP), (key["person"], key["machine"], key["role"], key["way"]))

    def test_a_key_that_the_settings_do_not_name_is_taken_back_and_no_key_here(self):
        far = self.add_key()
        self.store.follow({})
        self.assert_refused(self.send(far, "read", ids=[]), "not valid")
        self.assertEqual("read", self.send(self.member, "read", ids=[])["state"])

    def test_nothing_is_written_when_both_agree(self):
        self.add_key()
        before = self.store.connection.total_changes
        self.store.follow(self.machines)
        self.assertEqual(before, self.store.connection.total_changes)

    def test_a_key_that_was_taken_back_or_belongs_elsewhere_cannot_hold_here(self):
        far, other = self.add_key(), self.store.add_project("secret", "Ada", "desk")
        self.assertEqual([], self.store.not_here(self.machines))
        for keys in ({"unknown": "e" * 32}, {"secret": far}, {"harbor": other[MEMBER]}):
            with self.subTest(keys):
                self.assertEqual([("laptop", *keys)], self.store.not_here({"laptop": {"id": MACHINE, "keys": keys}}))
        self.assertEqual([("tablet", "harbor")], self.store.not_here({"tablet": {"id": "f" * 32, "keys": {"harbor": far}}}))
        self.store.follow({})
        self.assertEqual([("laptop", "harbor")], self.store.not_here(self.machines))

    def test_settings_made_from_the_database_hold_what_is_open_in_it(self):
        self.store.add_project("secret", "Ada", "desk")
        far, secret = self.add_key(), self.add_key("secret")
        self.assertEqual({"laptop": {"id": MACHINE, "ssh": None, "keys": {"harbor": far, "secret": secret}}},
                         self.store.machines())
        self.take_back("secret")
        self.assertEqual({"harbor": far}, self.store.machines()["laptop"]["keys"])


class SettingsTest(unittest.TestCase):
    def test_the_start_stops_when_a_setting_of_sqlite_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, wrong in (("journal_mode", "DELETE"), ("synchronous", "NORMAL"), ("fullfsync", "OFF")):
                with self.subTest(name):
                    connection = store_module.open_to_write(Path(folder) / f"{name}.db")
                    connection.execute("PRAGMA journal_mode=WAL")
                    store_module.check_settings(connection)
                    connection.execute(f"PRAGMA {name}={wrong}")
                    with self.assertRaises(RuntimeError):
                        store_module.check_settings(connection)
                    connection.close()

    def test_a_database_of_another_form_is_not_opened_and_not_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "main.db"
            for form in (store_module.DATABASE_FORM - 1, store_module.DATABASE_FORM + 1):
                with self.subTest(form):
                    connection = sqlite3.connect(path, isolation_level=None)
                    connection.execute("CREATE TABLE IF NOT EXISTS other(x)")
                    connection.execute(f"PRAGMA user_version={form}")
                    connection.close()
                    before = path.read_bytes()
                    with self.assertRaisesRegex(Refusal, f"format {form}, .* only the format {store_module.DATABASE_FORM}"):
                        Store(path, 60)
                    self.assertEqual(before, path.read_bytes())
            with self.assertRaises(sqlite3.OperationalError):
                Store(Path(folder) / "nothing.db", 60)
            self.assertFalse((Path(folder) / "nothing.db").exists())

    def test_other_tables_have_another_form_number(self):
        """Without it a program works with the tables of another one. Whoever changes them changes both values here."""
        tables = hashlib.sha256((store_module.SCHEMA + store_module.SEARCH_SCHEMA).encode()).hexdigest()
        self.assertEqual((2, "f17b5fbbf9e3c08426f8659f414194256559e52f49f08ab93f19f6446bb70bee"), (store_module.DATABASE_FORM, tables))

    def test_a_onedrive_folder_is_refused(self):
        with self.assertRaises(Refusal):
            store_module.connect(Path("C:/Users/x/OneDrive - Y/main.db"))


if __name__ == "__main__":
    unittest.main()
