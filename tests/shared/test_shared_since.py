"""The second `read` of a chat and every later one: only what is new since the one before."""

import json
import unittest
from unittest import mock

from test_shared_read import ReadCase
from test_shared_store import StoreCase

import chat as chat_module
from chat import EMPTY


class SinceCase(ReadCase):
    def setUp(self):
        super().setUp()
        self.world.start()
        self.one("read", chat="chat-2")

    def add_tasks(self, *titles, chat="chat-2"):
        return [self.one("add-task", title, chat=chat)["task"] for title in titles]

    def finish(self, task, result, chat="chat-2"):
        claim = self.one("claim", task, chat=chat)["claim"]
        return self.one("finish", claim, "--rules", self.one("read", chat=chat)["rules"], "--result", result, chat=chat)

    def titles(self, tasks):
        return [task["title"] for task in tasks]

    def texts(self, shown):
        return [one["text"] for one in shown]

    def restore(self, backup):
        self.world.stopped(lambda: self.world.step("restore", backup))


class FirstReadTest(SinceCase):
    def test_it_shows_the_ten_newest_open_tasks_and_how_many_more_there_are(self):
        self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read", chat="chat-2")
        self.add_tasks(*(f"Task {number}" for number in range(12)))
        shown = self.one("read")
        self.assertEqual([f"Task {number}" for number in range(11, 1, -1)], self.titles(shown["open_tasks"]))
        self.assertEqual((2, 0, 0), tuple(shown[name] for name in ("more_open_tasks", "facts", "finished_tasks")))
        self.assertEqual(["Wear a helmet"], [rule["text"] for rule in shown["rule_texts"]])
        self.assertFalse({"since", "none_of_these", "own_tasks"} & shown.keys())

    def test_own_tasks_stand_whole_beside_the_others(self):
        oil, _ = self.add_tasks("Oil", "Paint")
        self.one("read")
        claim = self.one("claim", oil)["claim"]
        shown = self.one("read", "--again")
        self.assertEqual((["Oil"], ["Paint"]), (self.titles(shown["own_tasks"]), self.titles(shown["open_tasks"])))
        self.assertEqual((claim, "open"), tuple(shown["own_tasks"][0][name] for name in ("claim", "state")))

    def test_again_shows_everything_also_when_nothing_is_new_and_when_its_answer_is_lost(self):
        self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read", chat="chat-2")
        self.add_tasks("Paint")
        first = self.one("read")
        self.one("search", "pier")
        self.assertNotIn("open_tasks", self.one("read"))
        self.one("search", "pier")
        for words in (["read", "--again"], ["read"], ["read"]):
            self.assertEqual(first, self.one(*words))
        self.one("search", "pier")
        self.assertNotIn("open_tasks", self.one("read"))

    def test_read_names_only_one_thing_at_a_time(self):
        for words in (["--again", "--tasks"], ["--all", "--tasks"], ["0" * 8, "--again"], ["0" * 8, "--tasks"]):
            with self.subTest(words):
                self.assertIn("one of these", self.one("read", *words)["reason"])


class LaterReadTest(SinceCase):
    def setUp(self):
        super().setUp()
        self.paint, self.oil, self.sweep = self.add_tasks("Paint", "Oil", "Sweep")
        self.first = self.one("read")
        self.one("search", "pier")

    def test_when_nothing_is_new_it_says_since_when_and_little_else(self):
        shown = self.one("read")
        self.assertEqual({"op", "state", "rules", "since", "facts", "finished_tasks", "number", "time"}, shown.keys())
        self.assertEqual((self.first["time"], self.first["rules"]), (shown["since"], shown["rules"]))

    def test_it_shows_the_open_tasks_that_others_added_took_or_gave_back(self):
        self.one("claim", self.oil, chat="chat-2")
        claim = self.one("claim", self.sweep, chat="chat-2")["claim"]
        self.one("release", claim, "--handoff", "The broom is in the shed", chat="chat-2")
        self.add_tasks("Tar")
        self.one("add-task", "My own")
        shown = self.one("read")["changed_tasks"]
        self.assertEqual({"Tar": {}, "Sweep": {"handoff_waits": True}, "Oil": {"holder": "Ada on desk"}}, {
            task["title"]: {name: task[name] for name in ("holder", "handoff_waits") if name in task} for task in shown})
        self.assertEqual(["Tar", "Sweep", "Oil"], self.titles(shown))
        self.one("search", "pier")
        self.assertNotIn("changed_tasks", self.one("read"))

    def test_a_claim_that_the_time_has_ended_is_a_change_too(self):
        self.one("claim", self.oil, chat="chat-2")
        self.one("read")
        self.one("search", "pier")
        rows = self.world.chat(self.owner, "owner").read_all()["fields"]
        claim, = (field["claim"]["id"] for field in rows.values() if field.get("claim"))
        self.ruler.ask("end_claim", claim=claim)
        shown, = self.one("read")["changed_tasks"]
        self.assertEqual(("Oil", False), (shown["title"], "holder" in shown))

    def test_it_shows_what_others_have_finished_and_only_the_start_of_a_long_result(self):
        self.finish(self.paint, "ü" * 201)
        self.finish(self.oil, "Oiled")
        self.finish(self.sweep, "Swept by me", chat="chat-1")
        shown = self.one("read")
        # The own command `read` before `finish` was a plain one, and what it showed counts since then.
        self.assertNotIn("results", shown)
        self.finish(self.add_tasks("Tar")[0], "ü" * 201)
        result, = self.one("read")["results"]
        self.assertEqual(("Tar", "ü" * 200), (result["title"], result["result"]))
        self.assertIn("201 characters", result["cut"])
        self.assertEqual({"id", "title", "state", "date", "result", "cut"}, result.keys())

    def test_it_shows_what_others_have_dropped_with_the_reason_and_the_task_that_stays(self):
        self.one("drop-task", self.sweep, "The wind has done it")
        self.assertNotIn("results", self.one("read"))
        self.one("drop-task", self.oil, "Twice", "--replaced-by", self.paint, chat="chat-2")
        shown = self.one("read")
        result, = shown["results"]
        self.assertEqual({"title": "Oil", "state": "dropped", "result": "Twice", "replaced_by": self.paint},
                         {name: result[name] for name in ("title", "state", "result", "replaced_by")})
        self.assertNotIn("changed_tasks", shown)

    def test_of_both_it_shows_the_ten_newest_and_counts_the_rest(self):
        for number in range(11):
            self.finish(self.add_tasks(f"Task {number}")[0], f"Done {number}")
        self.add_tasks(*(f"New {number}" for number in range(12)))
        shown = self.one("read")
        self.assertEqual([f"New {number}" for number in range(11, 1, -1)], self.titles(shown["changed_tasks"]))
        self.assertEqual([f"Done {number}" for number in range(10, 0, -1)], [task["result"] for task in shown["results"]])
        self.assertEqual((2, 1), (shown["more_changed_tasks"], shown["more_results"]))

    def test_own_tasks_are_shown_whole_each_time_and_never_as_changed(self):
        self.one("claim", self.oil, chat="chat-2")
        self.one("claim", self.paint)
        for _ in range(2):
            shown = self.one("read")
            self.assertEqual((["Paint"], ["Oil"]), (self.titles(shown["own_tasks"]), self.titles(shown["changed_tasks"])))
        self.one("search", "pier")
        self.assertEqual(["Paint"], self.titles(self.one("read")["own_tasks"]))

    def test_the_rules_come_again_only_when_they_changed(self):
        self.assertNotIn("rule_texts", self.one("read"))
        rule = self.ruler.ask("add_rule", text="Wear a helmet")
        for _ in range(2):
            shown = self.one("read")
            self.assertEqual(["Wear a helmet"], [one["text"] for one in shown["rule_texts"]])
        self.assertEqual("saved", self.one("add-fact", "The pier is red")["state"])
        self.assertEqual((shown["rules"], False), (self.one("read")["rules"], "rule_texts" in self.one("read")))
        self.ruler.ask("retire_rule", item=rule["item"], version=rule["version"], reason="No work")
        self.one("search", "pier")
        self.assertEqual((self.first["rules"], []), tuple(self.one("read")[name] for name in ("rules", "rule_texts")))

    def test_when_the_answer_was_lost_the_next_one_shows_the_same_again(self):
        self.finish(self.paint, "Painted")
        self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read", chat="chat-2")
        self.add_tasks("Tar")
        lost = self.one("read")
        for name in ("rule_texts", "changed_tasks", "results"):
            self.assertEqual(1, len(lost[name]))
        for words in (["read"], ["read", "--all"], ["read", "--tasks"]):
            self.one(*words)
            self.assertEqual(lost, self.one("read"))
        self.one("search", "pier")
        self.assertFalse({"rule_texts", "changed_tasks", "results"} & self.one("read").keys())

    def test_after_a_restore_that_does_not_know_the_last_read_everything_is_shown(self):
        self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read", chat="chat-2")
        backup = self.world.backup()
        self.add_tasks("Tar")
        self.one("read")
        self.one("search", "pier")
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        # As many entries as before, and they are others.
        self.one("read", chat="chat-2")
        self.add_tasks("Caulk", "Varnish")
        shown = self.one("read")
        self.assertEqual(["Varnish", "Caulk", "Sweep", "Oil", "Paint"], self.titles(shown["open_tasks"]))
        self.assertEqual(["Wear a helmet"], [rule["text"] for rule in shown["rule_texts"]])
        self.assertNotIn("since", shown)

    def test_after_a_restore_that_knows_the_last_read_everything_is_shown_too_until_a_read_counts(self):
        """No entry says that the drop is undone, and an answer can get lost."""
        backup = self.world.backup()
        self.one("drop-task", self.oil, "Nobody needs it", chat="chat-2")
        self.assertEqual(["Oil"], self.titles(self.one("read")["results"]))
        self.restore(backup)
        for _ in range(2):
            shown = self.one("read")
            self.assertEqual(["Sweep", "Oil", "Paint"], self.titles(shown["open_tasks"]))
            self.assertNotIn("since", shown)
        self.one("search", "pier")
        self.assertIn("since", self.one("read"))

    def test_rules_that_hold_again_are_shown_until_a_read_counts(self):
        """The chat was shown others meanwhile."""
        helmet = self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read")
        self.one("search", "pier")

        def one_came_and_went():
            hat = self.ruler.ask("add_rule", text="Wear a hat")
            self.assertEqual({"Wear a hat", "Wear a helmet"}, set(self.texts(self.one("read")["rule_texts"])))
            self.ruler.ask("retire_rule", item=hat["item"], version=hat["version"], reason="Too warm")

        def a_restore():
            backup = self.world.backup()
            self.ruler.ask("change_rule", item=helmet["item"], version=helmet["version"], text="Wear a hat")
            self.assertEqual(["Wear a hat"], self.texts(self.one("read")["rule_texts"]))
            self.restore(backup)

        for happens in (one_came_and_went, a_restore):
            with self.subTest(happens.__name__):
                happens()
                for _ in range(2):
                    self.assertEqual(["Wear a helmet"], self.texts(self.one("read").get("rule_texts", ())))
                self.one("search", "pier")
                self.assertNotIn("rule_texts", self.one("read"))
                self.one("search", "pier")

    def test_a_fact_that_holds_again_is_shown_until_a_read_counts(self):
        red = self.one("add-fact", "The pier is red", chat="chat-2")
        self.one("read", red["item"])
        self.one("search", "crane")
        backup = self.world.backup()
        self.one("change-fact", red["version"], "The pier is blue", chat="chat-2")
        self.assertEqual(["The pier is blue"], self.texts(self.one("read")["changed_facts"]))
        self.restore(backup)
        for _ in range(2):
            self.assertEqual(["The pier is red"], self.texts(self.one("read").get("changed_facts", ())))
        self.one("search", "crane")
        self.assertNotIn("changed_facts", self.one("read"))

    def test_a_version_that_is_not_the_newest_shown_says_that_the_newest_was_not_seen(self):
        red = self.one("add-fact", "The pier is red", chat="chat-2")
        self.one("read", red["item"])
        self.one("search", "crane")
        blue = self.one("change-fact", red["version"], "The pier is blue", chat="chat-2")
        self.one("read")
        self.one("change-fact", blue["version"], "The pier is green", chat="chat-2")
        self.one("read")
        for old in (blue, red):
            self.assertEqual("refused", self.one("change-fact", old["version"], "The pier is old")["state"])
            self.assertEqual(["The pier is green"], self.texts(self.one("read").get("changed_facts", ())))


class NoneOfTheseTest(SinceCase):
    """The number that says: this chat has been shown every open task of the others."""

    def number(self, name="chat-1"):
        return (self.world.chat(self.member, name).seen() or {}).get("none_of_these")

    def test_it_comes_with_every_answer_that_shows_all_open_tasks(self):
        self.add_tasks("Paint", "Oil")
        shown = self.one("read")
        self.assertEqual(shown["number"], shown["none_of_these"])
        self.assertEqual(shown["number"], self.number())

    def test_with_more_than_ten_it_comes_only_from_read_with_tasks(self):
        self.add_tasks(*(f"Task {number}" for number in range(12)))
        self.assertNotIn("none_of_these", self.one("read"))
        self.assertIsNone(self.number())
        own = self.one("claim", self.one("read")["open_tasks"][0]["id"])["task"]
        shown = self.one("read", "--tasks")
        self.assertEqual({"op", "state", "own_tasks", "open_tasks", "none_of_these", "number", "time"}, shown.keys())
        self.assertEqual(([own], 11), ([task["id"] for task in shown["own_tasks"]], len(shown["open_tasks"])))
        self.assertEqual((shown["number"], shown["number"]), (shown["none_of_these"], self.number()))

    def test_a_later_read_that_shows_only_what_changed_leaves_the_number_as_it_was(self):
        self.add_tasks("Paint", "Oil")
        before = self.one("read")["none_of_these"]
        self.one("search", "pier")
        self.add_tasks("Tar")
        self.assertNotIn("none_of_these", self.one("read"))
        self.assertEqual(before, self.number())

    def test_again_forgets_it_first_also_without_an_answer(self):
        self.add_tasks(*(f"Task {number}" for number in range(12)))
        self.one("read")
        self.one("read", "--tasks")
        self.world.kill()
        self.assertEqual("unknown", self.one("read", "--again", wait=0.1)["state"])
        self.assertIsNone(self.number())
        self.world.start()
        self.assertIn("open_tasks", self.one("read"))

    def test_after_a_restore_the_number_of_the_lost_entries_does_not_count(self):
        backup = self.world.backup()
        self.add_tasks("Paint")
        self.one("read")
        self.one("search", "pier")
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        self.one("read", chat="chat-2")
        self.add_tasks(*(f"Task {number}" for number in range(11)))
        self.one("read")
        self.assertIsNone(self.number())

    def test_after_a_restore_each_answer_with_the_open_tasks_takes_back_a_higher_number(self):
        """Also when no other command has followed the answer that showed it."""
        backup = self.world.backup()
        for words in (["read"], ["read", "--tasks"], ["add-task", "Sweep the hall"]):
            with self.subTest(words):
                self.add_tasks("Paint", "Oil", "Tar")
                lost = self.one("read", "--again")["none_of_these"]
                self.restore(backup)
                self.one("read", chat="chat-2")
                self.add_tasks("Paint")
                shown = self.one(*words)["none_of_these"]
                self.assertLess(shown, lost)
                self.assertIn("was not shown", self.one("add-task", "Count boats", "--none-of-these", str(lost))["reason"])


class ManyFactsTest(ReadCase):
    def test_more_than_a_thousand_known_facts_go_in_several_requests(self):
        self.world.start()
        chat = self.world.chat(self.member)
        chat.read()
        fact = chat.ask("add_fact", text="The pier is red")
        late = chat.ask("add_fact", text="The crane is tall")
        others = {f"{number:032x}": "0" * 32 for number in range(4)}
        chat._see([{"id": item, "kind": "fact", "version": version} for item, version in others.items()])
        chat._see([{"id": item, "kind": "fact", "version": "1" * 32} for item in (fact["item"], late["item"])])
        asked, question = [], chat.question
        with mock.patch.object(chat_module, "MOST_KNOWN", 2), mock.patch.object(
                chat, "question", lambda op, **fields: asked.append(len(fields["known"])) or question(op, **fields)):
            answer = chat.read()
        self.assertEqual([2, 2, 2], asked)
        self.assertEqual({fact["item"], late["item"]}, {one["id"] for one in answer["changed_facts"]})
        self.assertEqual(set(others), set(answer["gone_facts"]))


class HomeTest(StoreCase):
    def overview(self, **fields):
        request = {"form": 2, "request": "e" * 32, "chat": "chat-1", "op": "overview", **EMPTY["overview"], **fields}
        return self.store.handle(self.member, "folder", "e" * 32, json.dumps(request).encode())

    def test_a_fact_of_another_project_is_gone_and_not_shown(self):
        other = self.store.add_project("castle", "Ada", "desk")["member"]
        self.ways[other] = "folder"
        fact = self.saved(other, "add_fact", text="A secret of the castle", rules=[])
        shown = self.overview(known={fact["item"]: "0" * 32})
        self.assertEqual([fact["item"]], shown["gone_facts"])
        self.assertNotIn("secret", json.dumps(shown))

    def test_the_number_alone_is_not_enough(self):
        self.a_task()
        last = self.overview()
        self.assertIn("since", self.overview(since=last["number"], checksum=last["checksum"]))
        self.assertNotIn("since", self.overview(since=last["number"], checksum="0" * 64))


if __name__ == "__main__":
    unittest.main()
