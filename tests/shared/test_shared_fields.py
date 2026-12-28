"""The requests of form 2, and what a task says beside its title."""

import json
import secrets
import unittest

from test_shared_store import StoreCase

import store as store_module
from chat import EMPTY
from store import FOLDER, MEMBER

LONG = "x" * 301


class FieldsCase(StoreCase):
    def send(self, sender, op, /, *, chat="chat-1", request_id=None, form=2, **fields):
        request_id = request_id or secrets.token_hex(16)
        more = {**({"rules": self.rules()} if "rules" in store_module.OPERATIONS[op][1] else {}),
                **(EMPTY.get(op, {}) if form == 2 else {})}
        body = json.dumps({"form": form, "request": request_id, "chat": chat, "op": op, **more, **fields}).encode()
        return self.store.handle(sender, self.ways[sender], request_id, body)

    def text(self, answer):
        """What this answer shows of its fact or its task."""
        shown, = answer["current"].values()
        return shown

    def fact(self, text="The pier is red", **fields):
        return self.saved(self.member, "add_fact", text=text, **fields)

    def change(self, old, text):
        return self.send(self.member, "change_fact", item=old["item"], version=old["version"], text=text)

    def retire(self, old):
        return self.send(self.member, "retire_fact", item=old["item"], version=old["version"], reason="It is gone")


class FormTest(FieldsCase):
    def test_a_request_of_form_1_counts_and_what_it_does_not_know_is_empty(self):
        old = self.saved(self.member, "add_fact", form=1, text="The pier is red")
        new = self.fact("The pier is wide")
        self.assertEqual({"id", "kind", "version", "text", "date"}, set(self.text(old)))
        self.assertEqual(set(self.text(old)), set(self.text(new)))
        self.assert_refused(self.send(self.member, "overview", form=1), "give it again")
        self.assert_refused(self.send(self.member, "finish", form=1, claim="x", result="x"), "give it again")
        self.saved(self.member, "retire_fact", form=1, item=old["item"], version=old["version"], reason="It is gone")
        self.saved(self.member, "add_task", form=1, title="Paint the pier")

    def test_each_form_has_exactly_its_own_fields(self):
        self.assert_refused(self.send(self.member, "add_task", form=1, title="x", issue="a/b#1"), "wrong fields")
        for op, empty in EMPTY.items():
            role, names = store_module.OPERATIONS[op]
            whole = {**{name: [] if name == "rules" else "x" for name in names}, **empty}
            for name in empty:
                with self.subTest(op=op, name=name):
                    request = secrets.token_hex(16)
                    body = {"form": 2, "request": request, "chat": "c", "op": op,
                            **{one: value for one, value in whole.items() if one != name}}
                    answer = self.store.handle(self.member, FOLDER, request, json.dumps(body).encode())
                    self.assert_refused(answer, "wrong fields")

    def test_a_value_of_another_kind_is_refused(self):
        for op, name, value in (
                ("overview", "known", {"a": 1}), ("overview", "known", ["a"]), ("overview", "since", True),
                ("overview", "since", None), ("overview", "all_tasks", 1), ("add_task", "issue", None),
                ("add_task", "done_when", 5), ("add_task", "none_of_these", "5"), ("add_task", "none_of_these", True),
                ("add_task", "shown_until", None), ("drop_task", "replaced_by", {})):
            with self.subTest(op=op, name=name, value=value):
                names = store_module.OPERATIONS[op][1] - {"rules"}
                answer = self.send(self.member, op, **{**dict.fromkeys(names, "x"), name: value})
                self.assert_refused(answer, f"wrong value for {name}")

    def test_what_a_line_holds_is_one_line_of_at_most_300_characters(self):
        for name in ("issue", "done_when"):
            for value, reason in (("a\nb", "one line"), ("a\n", "one line"), (LONG, "300 characters"), ("  ", "is empty")):
                with self.subTest(name=name, value=value[:5]):
                    self.assert_refused(self.send(self.member, "add_task", title="x", **{name: value}), reason)
            self.saved(self.member, "add_task", title="x", **{name: LONG[1:]})

    def test_a_repeat_of_form_2_gets_its_saved_answer(self):
        request = {"request_id": "a" * 32, "title": "Paint the pier", "done_when": "It is dry"}
        self.assertEqual(self.saved(self.member, "add_task", **request), self.send(self.member, "add_task", **request))


class TaskTest(FieldsCase):
    def test_a_task_says_its_issue_and_when_it_is_done(self):
        fields = {"issue": "pier/works#4", "done_when": "It is dry"}
        task = self.saved(self.member, "add_task", title="Paint", **fields)
        shown = self.text(task)
        self.assertEqual(fields, {name: shown[name] for name in fields})
        in_list, = self.send(self.member, "overview")["open_tasks"]
        self.assertEqual("pier/works#4", in_list["issue"])
        plain = self.saved(self.member, "add_task", title="Oil the crane")
        self.assertEqual({"id", "title", "state", "handoff", "result", "date", "claim"}, set(self.text(plain)))
        self.assertEqual({"id", "title", "date", "holder", "handoff_waits"},
                         set(self.send(self.member, "overview")["open_tasks"][0]))

    def test_one_issue_has_one_open_task(self):
        task = self.saved(self.member, "add_task", title="Paint", issue="pier/works#4")["task"]
        again = self.send(self.member, "add_task", title="Paint it", issue="pier/works#4")
        self.assert_refused(again, "this issue has an open task already")
        self.assertEqual(task, self.text(again)["id"])
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER}
        self.saved(other[MEMBER], "add_task", rules=[], title="Paint", issue="pier/works#4")
        self.saved(self.member, "finish", claim=self.claim(task), result="done")
        self.saved(self.member, "add_task", title="Paint again", issue="pier/works#4")

    def test_a_dropped_task_keeps_its_handoff_and_shows_its_reason_and_the_same_task(self):
        task, same = (self.saved(self.member, "add_task", title=title)["task"] for title in ("Paint", "Paint it"))
        self.saved(self.member, "release", claim=self.claim(task), handoff="Dana has the key")
        claim = self.claim(task)
        self.assert_refused(self.send(self.member, "drop_task", chat="chat-2", task=task, reason="twice"), "taken")
        self.assert_refused(self.send(self.member, "drop_task", task=task, reason="twice", replaced_by=task), "itself")
        self.assert_refused(self.send(self.member, "drop_task", task=task, reason="twice", replaced_by="a" * 32), "not exist")
        dropped = self.text(self.saved(self.member, "drop_task", task=task, reason="twice", replaced_by=same))
        self.assertEqual(("dropped", "Dana has the key", "twice", same, None),
                         tuple(dropped[name] for name in ("state", "handoff", "result", "replaced_by", "claim")))
        self.assert_refused(self.send(self.member, "renew", claim=claim), "this chat dropped the task itself")
        for op, fields in (("claim", {}), ("drop_task", {"reason": "twice"})):
            self.assert_refused(self.send(self.member, op, task=task, **fields), "this task was dropped")
        overview = self.send(self.member, "overview")
        self.assertEqual(([same], 0), ([one["id"] for one in overview["open_tasks"]], overview["finished_tasks"]))
        self.assertNotIn("finished_tasks", self.send(self.member, "search", text="twice"))


if __name__ == "__main__":
    unittest.main()
