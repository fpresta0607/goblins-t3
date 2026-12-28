"""What a chat reads: enough to work rightly, and no more at the start of a big project than of a small one."""

import argparse
import contextlib
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
import unittest
from datetime import datetime

from shared_world import filled
from test_shared_chat import ProgramCase
from test_shared_store import StoreCase

from chat import Chat, Refusal, add_steps, run
from files import local_time, now
from store import FOLDER, MEMBER, Store


def answers_only_about(item):
    """In front of a command: each known fact goes in a request of its own, and only that with this one gets an answer."""
    return ("chat.MOST_KNOWN = 1; question = chat.Chat.question; "
            f"chat.Chat.question = lambda self, op, known, **more: question(self, op, known=known, **more) "
            f"if {item!r} in str(known) else {{'state': 'unknown', 'reason': 'no answer yet'}}")


class ReadCase(ProgramCase):
    def setUp(self):
        super().setUp()
        self.ruler = self.world.chat(self.owner, "owner")

    def one(self, *arguments, **options):
        """The answer to this command alone."""
        (answer,), _ = self.command(*arguments, **options)
        return answer


class OverviewTest(ReadCase):
    def fill(self, facts, tasks):
        with Store(self.world.data / "main.db") as store:
            rules = [rule["version"] for rule in store.fields(self.owner["project"]).values() if rule.get("kind") == "rule"]
            for number in range(facts):
                store.handle(self.member["key"], "folder", f"{number:032x}", json.dumps({
                    "form": 1, "request": f"{number:032x}", "chat": "maker", "op": "add_fact", "rules": rules,
                    "text": f"Fact {number} of the harbor"}).encode())
            for number in range(tasks):
                store._run("INSERT INTO tasks(id, project, title, state, result, date) VALUES(?,?,?,'done','painted',?)", f"{number:032x}", self.owner["project"],
                           f"Finished {number}", now())

    def test_a_start_prints_no_more_with_500_facts_and_200_finished_tasks_than_with_none(self):
        self.world.start()
        self.ruler.ask("add_rule", text="Wear a helmet")
        self.ruler.ask("add_task", title="Paint the pier")
        empty = self.command("read")[1].out
        self.world.kill()
        self.fill(500, 200)
        self.world.start()
        full = self.command("read")[1].out
        self.assertEqual((500, 200), tuple(json.loads(full)[name] for name in ("facts", "finished_tasks")))

        def without_numbers(printed):
            return re.sub(r'"(facts|finished_tasks|none_of_these|number)":\d+|"(time|date)":"[^"]+"', "", printed)

        self.assertEqual(without_numbers(empty), without_numbers(full))

    def test_it_shows_who_holds_a_task_and_whether_a_handoff_waits(self):
        self.world.start()
        self.one("read")
        self.one("read", chat="chat-2")
        free, waits, held = (self.one("add-task", title)["task"] for title in ("Paint", "Oil", "Sweep"))
        self.one("release", self.one("claim", waits)["claim"], "--handoff", "Dana has the key")
        self.one("claim", held, chat="chat-2")
        shown = sorted(self.one("read", "--tasks")["open_tasks"], key=lambda task: [free, waits, held].index(task["id"]))
        self.assertTrue(all(task.pop("date") for task in shown))
        self.assertEqual([
            {"id": free, "title": "Paint"}, {"id": waits, "title": "Oil", "handoff_waits": True},
            {"id": held, "title": "Sweep", "holder": "Ada on desk"}], shown)

    def test_the_chat_that_holds_a_task_finds_its_claim_and_the_handoff(self):
        """Its memory may have been shortened since it took the task."""
        self.world.start()
        self.one("read")
        self.one("read", chat="chat-2")
        task = self.one("add-task", "Oil")["task"]
        self.one("release", self.one("claim", task)["claim"], "--handoff", "Dana has the key")
        claim = self.one("claim", task)["claim"]
        shown, = self.one("read")["own_tasks"]
        self.assertEqual((claim, "Dana has the key"), (shown["claim"], shown["handoff"]))
        self.assertEqual({**shown, "result": ""}, self.one("read", task)["fields"][f"task:{task}"])
        self.assertNotIn(claim, self.command("read", chat="chat-2")[1].out)

    def test_a_claim_never_stands_anywhere_without_the_handoff_of_its_task(self):
        """Otherwise its chat could replace a handoff that it has not looked at."""
        self.world.start()
        rules = self.one("read")["rules"]
        self.one("read", chat="chat-2")
        task = self.one("add-task", "Oil")["task"]
        self.one("release", self.one("claim", task)["claim"], "--handoff", "Dana has the key")
        claim = self.one("claim", task)["claim"]
        printed = [self.command(*arguments, chat=chat)[1].out for chat in ("chat-2", "chat-1") for arguments in (
            ["claim", task], ["read"], ["read", "--tasks"], ["read", "--all"], ["read", task], ["read", "--task", task], ["search", "x", "--task", task],
            ["add-fact", "One", "--task", task], ["add-task", "Two", "--task", task],
            ["finish", claim, "--rules", rules, "--result", "x"], ["release", claim, "--handoff", "x"])]
        lines = [line for out in printed for line in out.splitlines() if claim in line]
        self.assertGreater(len(lines), 4)
        for line in lines:
            # A tool may cut a long answer, and then the ID has to be missing together with the handoff.
            self.assertLess(line.index("Dana has the key"), line.index(claim))

    def test_a_task_that_this_chat_does_not_hold_is_named_and_the_question_is_answered(self):
        """Who gives the ID of the claim there would otherwise lose the task after an hour without a word."""
        self.world.start()
        self.one("read")
        task = self.one("add-task", "Oil")["task"]
        claim = self.one("claim", task)["claim"]
        for words in (["read"], ["read", task], ["search", "oil"]):
            for wrong in (claim, "x"):
                with self.subTest(words=words, task=wrong):
                    (renewal, answer), result = self.command(*words, "--task", wrong)
                    self.assertEqual(("renew", "refused", "this chat holds no claim on this task"),
                                     (renewal["op"], renewal["state"], renewal["reason"]))
                    self.assertEqual(("read", 3), (answer["state"], result.returncode))
        self.assertEqual(["saved", "read"], [line["state"] for line in self.command("read", "--task", task)[0]])

    def test_each_id_that_is_not_there_is_named(self):
        self.world.start()
        self.one("read")
        fact, task = self.one("add-fact", "The pier is red")["item"], self.one("add-task", "Oil")["task"]
        answer = self.one("read", fact, fact[:-1], task, "0" * 32)
        self.assertEqual([fact[:-1], "0" * 32], answer["not_found"])
        self.assertEqual([f"fact:{fact}", f"task:{task}"], list(answer["fields"]))
        self.assertNotIn("not_found", self.one("read", fact))

    def test_nothing_stands_between_the_id_of_the_rules_and_the_last_rule(self):
        """A tool may cut a long answer. Then a rule is missing only together with everything behind it."""
        self.world.start()
        self.one("read")
        for number in range(3):
            self.assertEqual("saved", self.ruler.ask("add_rule", text=f"Rule {number}")["state"])
        for title in ("A fact", "Another fact"):
            self.ruler.ask("add_fact", text=title)
        self.ruler.ask("add_task", title="A task")
        self.one("search", "fact")
        fact = self.ruler.read_all()["fields"]
        fact, = (field for field in fact.values() if field.get("text") == "A fact")
        self.ruler.ask("change_fact", item=fact["id"], version=fact["version"], text="A new fact")
        for arguments in (["read"], ["read", "--all"]):
            with self.subTest(arguments):
                printed = self.command(*arguments)[1].out
                answer = json.loads(printed)
                self.assertEqual(8, len(answer["rules"]))
                self.assertEqual(['{"op":"read","state":"read","rules":"'], [printed.split(answer["rules"])[0]])
                last_rule = max(printed.index(f"Rule {number}") for number in range(3))
                between = printed[printed.index(answer["rules"]):last_rule]
                self.assertEqual(2, between.count("Rule "))
                for other in ("fact:", "task", "harbor", "number", "time"):
                    self.assertNotIn(other, between)
                self.assertGreater(printed.index("A new fact"), last_rule)

    def test_every_time_is_the_one_of_this_machine_with_its_offset(self):
        """A chat took a wrong day from the time of Greenwich."""
        self.world.start()
        for arguments in (["read"], ["read", "--all"], ["read", "0" * 32]):
            shown = datetime.strptime(self.one(*arguments)["time"], "%Y-%m-%d %H:%M:%S %z")
            now = datetime.now().astimezone()
            self.assertEqual(now.utcoffset(), shown.utcoffset())
            self.assertLess(abs((now - shown).total_seconds()), 60)
        self.assertRegex(self.world.report().splitlines()[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} started$")

    def test_each_text_and_each_task_shows_when_it_was_changed_last(self):
        """In every answer, and in the time of this machine like every other time."""
        self.world.start()
        self.one("read")
        rule = self.ruler.ask("add_rule", text="Wear a helmet")
        self.one("read")
        fact, task, taken = (self.one(*words) for words in (
            ["add-fact", "The pier is red"], ["add-task", "Paint it"], ["add-task", "Oil it"]))
        dates = {rule["item"]: "2026-01-02T03:04:05+00:00", fact["item"]: "2026-02-03T04:05:06+00:00",
                 task["task"]: "2026-03-04T05:06:07+00:00", taken["task"]: "2026-04-05T06:07:08+00:00"}
        self.world.kill()
        with contextlib.closing(self.world.database()) as database, database:
            for item, date in dates.items():
                database.execute("UPDATE versions SET date=? WHERE item LIKE ?||'%'", (date, item))
                database.execute("UPDATE tasks SET date=? WHERE id LIKE ?||'%'", (date, item))
        self.world.start()
        dates = {item[:8]: local_time(date) for item, date in dates.items()}
        claimed = self.one("claim", taken["task"])
        read = self.one("read", "--again")
        in_full = self.one("read", "--all")["fields"].values()
        for shown in ([*claimed["current"].values(), *read["rule_texts"], *read["own_tasks"], *read["open_tasks"]],
                      [field for field in in_full if "id" in field], self.one("search", "pier")["hits"],
                      self.one("read", fact["item"])["fields"].values()):
            self.assertTrue(shown)
            self.assertEqual({one["id"]: dates[one["id"]] for one in shown}, {one["id"]: one["date"] for one in shown})
        newer = self.one("change-fact", fact["version"], "The pier is blue")["current"][f"fact:{fact['item']}"]
        ended = self.one("release", claimed["claim"], "--handoff", "x")["current"][f"task:{taken['task']}"]
        again = self.one("claim", taken["task"])["claim"]
        rules = self.one("read")["rules"]
        finished = self.one("finish", again, "--rules", rules, "--result", "x")["current"][f"task:{taken['task']}"]
        for one in (newer, ended, finished):
            changed = datetime.strptime(one["date"], "%Y-%m-%d %H:%M:%S %z")
            self.assertLess(abs((datetime.now().astimezone() - changed).total_seconds()), 60)


class ChangedFactTest(ReadCase):
    def setUp(self):
        super().setUp()
        self.world.start()
        self.one("read")
        self.one("read", chat="chat-2")
        self.red, self.tall = (self.one("add-fact", text) for text in ("The pier is red", "The crane is tall"))

    def change(self, fact, text):
        self.one("read", fact["item"], chat="chat-2")
        return self.one("change-fact", self.one("read", fact["item"])["fields"][f"fact:{fact['item']}"]["version"], text)

    def test_a_fact_that_this_chat_has_read_and_that_changed_since_is_shown_in_full(self):
        for way in (["read", self.red["item"]], ["search", "pier"], ["read", "--all"]):
            with self.subTest(way):
                self.one(*way, chat="chat-2")
                self.assertNotIn("changed_facts", self.one("read", chat="chat-2"))
                new = self.change(self.red, f"The pier is blue, seen with {way[0]}")
                shown, = self.one("read", chat="chat-2")["changed_facts"]
                self.assertEqual((self.red["item"], new["version"], f"The pier is blue, seen with {way[0]}"),
                                 (shown["id"], shown["version"], shown["text"]))
                self.one("search", "crane", chat="chat-2")

    def test_when_the_answer_to_read_was_lost_the_next_one_shows_the_same_changes(self):
        """A tool cut it off, or a helper with the ID of this chat got it. Any other command says that it arrived."""
        self.one("read", self.red["item"], chat="chat-3")
        version = self.red["version"]
        for way, command in ((["search", "pier"], ["search", "crane"]), (["read", "--all"], ["read", self.tall["item"]]),
                             (["read", self.red["item"]], ["add-task", "Paint"])):
            with self.subTest(way):
                # Nothing stands between the command that showed the fact and the `read` that is lost.
                self.one(*way, chat="chat-2")
                version = self.one("change-fact", version, f"The pier is blue, {way[0]}", chat="chat-3")["version"]
                for _ in range(3):
                    shown = self.one("read", chat="chat-2")["changed_facts"]
                    self.assertEqual([version], [fact["version"] for fact in shown])
                self.one(*command, chat="chat-2")
                self.assertNotIn("changed_facts", self.one("read", chat="chat-2"))

    def test_two_changes_with_a_lost_answer_between_them_are_shown_as_the_newest_text(self):
        self.one("read", self.red["item"], chat="chat-2")
        blue = self.change(self.red, "The pier is blue")
        self.one("read", chat="chat-2")
        self.one("change-fact", blue["version"], "The pier is green")
        for _ in range(2):
            self.assertEqual(["The pier is green"], [fact["text"] for fact in self.one("read", chat="chat-2")["changed_facts"]])

    def test_an_own_change_is_shown_once_more_until_another_command(self):
        """When the answer to it was lost, that is what the chat needs."""
        self.one("search", "pier")
        new = self.one("change-fact", self.red["version"], "The pier is blue")
        for _ in range(2):
            self.assertEqual([new["version"]], [fact["version"] for fact in self.one("read")["changed_facts"]])
        self.assertEqual("saved", self.one("change-fact", new["version"], "The pier is green")["state"])
        self.one("search", "crane")
        self.assertNotIn("changed_facts", self.one("read"))

    def test_what_only_the_answer_to_something_open_shows_does_not_count_yet(self):
        """The chat gives its command before it has seen that answer."""
        self.one("read", self.red["item"], chat="chat-2")
        self.one("search", "crane", chat="chat-2")
        self.world.kill()
        self.assertEqual("unknown", self.one("change-fact", self.red["version"], "x", chat="chat-2", wait=0)["state"])
        self.world.start()
        # Whichever comes first: the change of this chat, and its own version is as new to it as one of another chat.
        changed, = self.world.chat(self.owner, "owner").read([self.red["item"]])["fields"].values()
        (_, answer), _ = self.command("change-fact", changed["version"], "y", chat="chat-2")
        self.assertIn("not the version that this chat read last", answer["reason"])
        self.assertEqual("saved", self.one("change-fact", changed["version"], "y", chat="chat-2")["state"])

    def test_a_fact_that_this_chat_has_never_read_is_only_counted(self):
        self.change(self.red, "The pier is blue")
        self.assertNotIn("changed_facts", self.one("read", chat="chat-3"))
        self.assertEqual("refused", self.one("change-fact", self.tall["version"], "x", chat="chat-3")["state"])
        self.assertEqual(2, self.one("read", chat="chat-3")["facts"])

    def test_it_counts_as_read_only_after_it_was_printed(self):
        self.one("read", self.red["item"], chat="chat-2")
        new = self.change(self.red, "The pier is blue")
        self.command("read", chat="chat-2", before="chat.print = lambda *_, **__: sys.exit(1)")
        self.assertIn("not the version", self.one("change-fact", new["version"], "x", chat="chat-2")["reason"])
        self.assertEqual(1, len(self.one("read", chat="chat-2")["changed_facts"]))
        self.assertEqual("saved", self.one("change-fact", new["version"], "The pier is green", chat="chat-2")["state"])

    def test_when_one_of_several_answers_does_not_come_nothing_counts_as_read(self):
        self.one("read", self.red["item"], self.tall["item"], chat="chat-2")
        self.change(self.red, "The pier is blue")
        self.assertEqual("unknown", self.one("read", chat="chat-2", before=answers_only_about(self.red["item"]))["state"])
        self.assertEqual(1, len(self.one("read", chat="chat-2")["changed_facts"]))

    def test_a_fact_that_a_restore_has_taken_away_is_named_and_forgotten(self):
        backup = self.world.backup()
        late = self.one("add-fact", "The gate is new")
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        for _ in range(2):
            self.assertEqual([late["item"]], self.one("read")["gone_facts"])
        self.one("search", "gate")
        self.assertNotIn("gone_facts", self.one("read"))

    def test_a_fact_that_a_second_restore_brings_back_is_watched_again_once_the_chat_has_read_it(self):
        before = self.world.backup()
        late = self.one("add-fact", "The gate is new")
        after = self.world.backup()
        for backup, *command in ((before, "read"), (after, "search", "gate")):
            self.world.kill()
            self.world.step("restore", backup)
            self.world.start()
            self.one(*command)
        self.one("read", late["item"], chat="chat-2")
        self.one("change-fact", late["version"], "The gate is old", chat="chat-2")
        self.assertEqual(["The gate is old"], [fact["text"] for fact in self.one("read").get("changed_facts", ())])


class FinishTest(ReadCase):
    """`finish` looks once more whether the facts that this chat has read still hold."""

    def setUp(self):
        super().setUp()
        self.world.start()
        self.one("read")
        self.berth = self.one("add-fact", "One berth costs 45 crowns")
        self.rules = self.one("read", chat="chat-2")["rules"]
        self.one("read", self.berth["item"], chat="chat-2")
        self.task = self.one("add-task", "Write the bill", chat="chat-2")["task"]
        self.claim()

    def claim(self):
        self.claimed = self.one("claim", self.task, chat="chat-2")["claim"]

    def finish(self, **options):
        return self.one("finish", self.claimed, "--rules", self.rules, "--result", "45 crowns", chat="chat-2", **options)

    def assert_refused_until_a_read(self, shown):
        """Not only once: the first refusal may be lost like every answer."""
        for _ in range(2):
            answer = self.finish()
            self.assertEqual("refused", answer["state"], answer)
            self.assertIn("Give read", answer["reason"])
            self.assertEqual({}, answer["current"])
            self.assertEqual([], self.world.chat(self.member, "chat-2").open_requests())
        self.assertEqual("open", self.one("read", self.task)["fields"][f"task:{self.task}"]["state"])
        self.assertIn(shown, self.one("read", chat="chat-2"))
        self.assertEqual("saved", self.finish()["state"])

    def test_after_a_change_it_is_refused_until_the_chat_has_given_read(self):
        self.one("change-fact", self.berth["version"], "One berth costs 60 crowns")
        self.assert_refused_until_a_read("changed_facts")

    def test_after_a_fact_went_out_of_use_too(self):
        self.one("retire-fact", self.berth["version"], "The harbor is closed")
        self.assert_refused_until_a_read("changed_facts")

    def test_after_a_restore_took_a_fact_away_too(self):
        backup = self.world.backup()
        late = self.one("add-fact", "One mooring costs 20 crowns")
        self.one("read", late["item"], chat="chat-2")
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        self.claim()
        self.assert_refused_until_a_read("gone_facts")

    def test_a_change_counts_also_when_the_answer_about_the_next_facts_does_not_come(self):
        other = self.one("add-fact", "The sea is deep")
        self.one("read", other["item"], chat="chat-2")
        self.one("change-fact", self.berth["version"], "One berth costs 60 crowns")
        self.assertIn("Give read", self.finish(before=answers_only_about(self.berth["item"]))["reason"])

    def test_when_only_a_part_of_the_check_gets_an_answer_nothing_is_saved(self):
        other = self.one("add-fact", "The sea is deep")
        self.one("read", other["item"], chat="chat-2")
        only_the_berth = answers_only_about(self.berth["item"])
        self.assertIn("Give read", self.finish(before=only_the_berth)["reason"])
        self.one("change-fact", other["version"], "The sea is shallow")
        self.assertIn("Give read", self.finish(before=only_the_berth)["reason"])
        self.assert_refused_until_a_read("changed_facts")

    def test_when_the_answer_to_read_was_lost_the_next_read_shows_the_text_that_holds(self):
        self.one("change-fact", self.berth["version"], "One berth costs 60 crowns")
        self.assertEqual("refused", self.finish()["state"])
        for _ in range(2):
            fact, = self.one("read", chat="chat-2")["changed_facts"]
            self.assertEqual("One berth costs 60 crowns", fact["text"])

    def test_a_fact_that_the_chat_never_read_and_its_own_change_stop_nobody(self):
        other = self.one("add-fact", "The sea is deep")
        self.one("change-fact", other["version"], "The sea is very deep")
        self.one("change-fact", self.berth["version"], "One berth costs 45 crowns a day", chat="chat-2")
        self.assertEqual("saved", self.finish()["state"])

    def test_without_an_answer_it_is_handed_in_and_the_same_command_again_looks_at_nothing(self):
        self.one("change-fact", self.berth["version"], "One berth costs 60 crowns")
        self.world.kill()
        self.assertEqual("unknown", self.finish(wait=0.2)["state"])
        self.world.start()
        self.assertEqual("saved", self.finish()["state"])


class StoreDoor:
    """The store itself answers, at once."""
    pause = 0

    def __init__(self, store, key):
        self.store, self.key, self.answers = store, key, {}

    def hand_in(self, request_id, number, body):
        self.answers[request_id] = json.dumps(self.store.handle(self.key, FOLDER, request_id, body.encode()))

    def answer(self, request_id, number):
        return json.loads(self.answers[request_id])

    def forget(self, request_id):
        del self.answers[request_id]


class LostAnswerTest(StoreCase):
    """A tool may cut off any answer that shows a fact. The page asks for plain `read` then, and in these orders the same
    command again does it too. A result counts only when the chat has been shown what holds now, and it does count then."""
    first, later = "One berth costs 45 crowns", "One berth costs 60 crowns"

    def begin(self, name):
        self.key = self.store.add_project(name, "Ada", "desk")[MEMBER]
        self.ways[self.key] = FOLDER
        folder = self.folder / name
        folder.mkdir()
        self.chat = Chat(folder, "chat-1", show=lambda op, answer: self.printed.append(answer))
        self.chat.door = StoreDoor(self.store, self.key)
        self.parser = argparse.ArgumentParser()
        add_steps(self.parser.add_subparsers(dest="step"))
        # What the chat has really been shown, by the ID of the fact.
        self.mind = {}
        self.rules = self.give("read")["rules"]
        self.claim = self.give("claim", self.give("add-task", "Write the bill")["task"])["claim"]
        self.fact = self.saved(self.key, "add_fact", chat="chat-2", text=self.first, rules=[])

    def look(self, part):
        if isinstance(part, dict):
            if part.get("kind") == "fact" and "text" in part and "outdated" not in part:
                self.mind[part["id"]] = part["version"]
            part = list(part.values())
        for one in part if isinstance(part, list) else ():
            self.look(one)

    def give(self, *words, is_lost=False):
        self.printed = []
        try:
            run(self.chat, self.parser.parse_args([words[0], "--project", "x", *words[1:]]))
        except Refusal as refusal:
            self.printed.append({"state": "refused", "reason": str(refusal)})
        if not is_lost:
            self.look(self.printed)
        return self.printed[-1]

    def change(self, way):
        """By another chat."""
        what = {"text": self.later} if way == "change_fact" else {"reason": "Sold"}
        self.saved(self.key, way, chat="chat-2", item=self.fact["item"], version=self.fact["version"], rules=[], **what)

    def assert_that_a_result_needs_what_holds_now(self):
        """The rules did not change, so the chat may name their ID without another look."""
        if self.give("finish", self.claim, "--rules", self.rules, "--result", "The bill")["state"] == "refused":
            self.give("read")
            self.assertEqual("saved", self.give(
                "finish", self.claim, "--rules", self.rules, "--result", "The bill")["state"])
        version, = self.store.connection.execute(
            "SELECT version FROM texts WHERE id=?", (self.fact["item"],)).fetchone()
        self.assertEqual(version, self.mind.get(self.fact["item"], version))

    def ways_to_be_shown(self):
        item, version = self.fact["item"], self.fact["version"]
        return {"read": ["read"], "one": ["read", item], "all": ["read", "--all"], "history": ["read", item, "--history"],
                "search": ["search", "berth"], "search all": ["search", "berth", "--all"],
                "similar": ["add-fact", "One berth costs 50 crowns"],
                "change": ["change-fact", version, "One berth costs 46 crowns"], "retire": ["retire-fact", version, "Torn"]}

    def test_whichever_answer_was_lost(self):
        self.begin("names")
        ways = list(self.ways_to_be_shown())
        for number, (lost, before, change, is_same_again) in enumerate(itertools.product(
                ways, ("just now", "earlier"), ("change_fact", "retire_fact", None), (True, False))):
            with self.subTest(lost, seen=before, then=change, is_same_again=is_same_again):
                self.begin(f"project-{number}")
                self.give("read", self.fact["item"])
                if before == "earlier":
                    self.give("search", "crane")
                if change:
                    self.change(change)
                command = self.ways_to_be_shown()[lost]
                self.give(*command, is_lost=True)
                self.give(*(command if is_same_again else ["read"]))
                self.assert_that_a_result_needs_what_holds_now()

    def test_when_the_first_answer_of_all_that_shows_the_fact_was_lost(self):
        self.begin("names")
        ways = [way for way in self.ways_to_be_shown() if way not in ("read", "change", "retire")]
        for number, (lost, change, is_same_again) in enumerate(itertools.product(
                ways, ("change_fact", "retire_fact"), (True, False))):
            with self.subTest(lost, then=change, is_same_again=is_same_again):
                self.begin(f"project-{number}")
                command = self.ways_to_be_shown()[lost]
                self.give(*command, is_lost=True)
                self.change(change)
                self.give(*(command if is_same_again else ["read"]))
                self.assert_that_a_result_needs_what_holds_now()


class QuotesTest(ReadCase):
    TEXT = 'One bumper costs $45, "all in"'

    def test_a_price_in_single_quotes_as_on_the_page_arrives_whole(self):
        """In double quotes `$45` arrives as 5 from sh and as nothing from PowerShell."""
        self.world.start()
        self.one("read")
        python = sys.executable if os.name == "nt" else shlex.quote(sys.executable)
        command = [python, str(self.world.root / "shared.pyz"), "add-fact", "'{}'", "--project", "harbor"]
        # Windows PowerShell 5.1 drops every double quote inside a text, and then the answer shows that.
        ways = [(["powershell", "-NoProfile", "-Command"], "& ", self.TEXT.replace('"', ""))] if os.name == "nt" else [
            (["sh", "-c"], "", self.TEXT)]
        for shell, before, arrives in ways:
            line = before + " ".join(command).format(self.TEXT if os.name != "nt" else self.TEXT.replace('"', ""))
            done = subprocess.run([*shell, line], capture_output=True, encoding="utf-8",
                                  env=self.world.variables(T3CODE_THREAD_ID="chat-1"))
            answer = filled(done.stdout)
            self.assertEqual(arrives, answer["current"][f"fact:{answer['item']}"]["text"])


if __name__ == "__main__":
    unittest.main()
