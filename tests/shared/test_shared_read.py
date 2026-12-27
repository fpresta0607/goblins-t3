"""What a chat reads: enough to work rightly, and no more at the start of a big project than of a small one."""

import json
import os
import re
import subprocess
import sys
import unittest
from datetime import datetime

from test_shared_chat import ProgramCase

from store import Store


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
                store._run("INSERT INTO tasks VALUES(?,?,?,'done','','painted')", f"{number:032x}", self.owner["project"],
                           f"Finished {number}")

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
            return re.sub(r'"(facts|finished_tasks|number)": \d+|"time": "[^"]+"', "", printed)

        self.assertEqual(without_numbers(empty), without_numbers(full))

    def test_it_shows_who_holds_a_task_and_whether_a_handoff_waits(self):
        self.world.start()
        self.one("read")
        self.one("read", chat="chat-2")
        free, waits, held = (self.one("add-task", title)["task"] for title in ("Paint", "Oil", "Sweep"))
        self.one("release", self.one("claim", waits)["claim"], "--handoff", "Dana has the key")
        self.one("claim", held, chat="chat-2")
        who = {"chat": "chat-2", "person": "Ada", "machine": "desk"}
        self.assertEqual([
            {"id": free, "title": "Paint", "holder": None, "handoff_waits": False},
            {"id": waits, "title": "Oil", "holder": None, "handoff_waits": True},
            {"id": held, "title": "Sweep", "holder": who, "handoff_waits": False}], self.one("read")["open_tasks"])

    def test_the_chat_that_holds_a_task_finds_its_claim_and_the_handoff(self):
        """Its memory may have been shortened since it took the task."""
        self.world.start()
        self.one("read")
        self.one("read", chat="chat-2")
        task = self.one("add-task", "Oil")["task"]
        self.one("release", self.one("claim", task)["claim"], "--handoff", "Dana has the key")
        claim = self.one("claim", task)["claim"]
        shown, = self.one("read")["open_tasks"]
        self.assertEqual((claim, "Dana has the key"), (shown["claim"]["id"], shown["handoff"]))
        self.assertEqual(shown, self.one("read", task)["fields"][f"task:{task}"])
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
            ["claim", task], ["read"], ["read", "--all"], ["read", task], ["read", "--task", task], ["search", "x", "--task", task],
            ["add-fact", "One", "--task", task], ["add-task", "Two", "--task", task],
            ["finish", claim, "--rules", rules, "--result", "x"], ["release", claim, "--handoff", "x"])]
        lines = [line for out in printed for line in out.splitlines() if claim in line]
        self.assertGreater(len(lines), 11)
        for line in lines:
            self.assertIn("Dana has the key", line)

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
                self.assertEqual(16, len(answer["rules"]))
                self.assertEqual(['{"op": "read", "state": "read", "rules": "'], [printed.split(answer["rules"])[0]])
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
                self.assertNotIn("changed_facts", self.one("read", chat="chat-2"))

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

    def test_when_the_new_text_does_not_come_nothing_counts_as_read(self):
        self.one("read", self.red["item"], chat="chat-2")
        self.change(self.red, "The pier is blue")
        lost = ("question = chat.Chat.question; chat.Chat.question = lambda self, op, **more: question(self, op, **more) "
                "if op != 'read' else {'state': 'unknown', 'reason': 'no answer yet'}")
        self.assertEqual("unknown", self.one("read", chat="chat-2", before=lost)["state"])
        self.assertEqual(1, len(self.one("read", chat="chat-2")["changed_facts"]))

    def test_a_fact_that_a_restore_has_taken_away_is_named_once_and_forgotten(self):
        backup = self.world.backup()
        late = self.one("add-fact", "The gate is new")
        self.world.kill()
        self.world.step("restore", backup)
        self.world.start()
        self.assertEqual([late["item"]], self.one("read")["gone_facts"])
        self.assertNotIn("gone_facts", self.one("read"))


class QuotesTest(ReadCase):
    TEXT = 'One bumper costs $45, "all in"'

    def test_a_price_in_single_quotes_as_on_the_page_arrives_whole(self):
        """In double quotes `$45` arrives as 5 from sh and as nothing from PowerShell."""
        self.world.start()
        self.one("read")
        command = [sys.executable, str(self.world.root / "shared.pyz"), "add-fact", "'{}'", "--project", "harbor"]
        # Windows PowerShell 5.1 drops every double quote inside a text, and then the answer shows that.
        ways = [(["powershell", "-NoProfile", "-Command"], "& ", self.TEXT.replace('"', ""))] if os.name == "nt" else [
            (["sh", "-c"], "", self.TEXT)]
        for shell, before, arrives in ways:
            line = before + " ".join(command).format(self.TEXT if os.name != "nt" else self.TEXT.replace('"', ""))
            done = subprocess.run([*shell, line], capture_output=True, encoding="utf-8",
                                  env=self.world.variables(T3CODE_THREAD_ID="chat-1"))
            answer = json.loads(done.stdout)
            self.assertEqual(arrives, answer["current"][f"fact:{answer['item']}"]["text"])


if __name__ == "__main__":
    unittest.main()
