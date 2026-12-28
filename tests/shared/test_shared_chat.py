"""The real program and the real command."""

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from shared_world import SHARED, World, filled

import far_program
import program
import sync
from chat import EMPTY, FORM, add_steps, run
from files import write_json


class ProgramCase(unittest.TestCase):
    def setUp(self):
        self.world = World(**getattr(self, "options", {}))
        self.addCleanup(self.world.close)
        self.owner, self.member = self.world.add_project("harbor")
        self.inbox = Path(self.member["folder"]) / "inbox"

    def begin(self, *arguments, chat="chat-1", project="harbor", wait=15, before=""):
        """The real command in a process of its own. `before` is run in it first."""
        script = (f"import sys; sys.path.insert(0, {str(SHARED)!r}); import chat, program; chat.WAIT_SECONDS = {wait}; "
                  f"{before}\nprogram.main()")
        return subprocess.Popen(
            [sys.executable, "-c", script, *arguments, "--project", project], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding="utf-8", env=self.world.variables(**{"T3CODE_THREAD_ID": chat} if chat else {}))

    def end(self, process):
        process.out, process.errors = process.communicate(timeout=60)
        self.assertNotIn("Traceback", process.errors)
        return [filled(line) for line in process.out.splitlines()], process

    def command(self, *arguments, **options):
        return self.end(self.begin(*arguments, **options))


class CommandTest(ProgramCase):
    def test_two_chats_claim_change_hand_over_search_and_finish(self):
        self.world.start()
        first_read = self.command("read")[0][0]
        self.assertEqual("read", first_read["state"])
        task = self.command("add-task", "Paint the pier")[0][0]["task"]
        fact = self.command("add-fact", "The pier is red")[0][0]
        first = self.command("claim", task)[0][0]
        self.assertEqual("saved", first["state"])
        self.command("read", "--all", chat="chat-2")
        self.assertIn("taken", self.command("claim", task, chat="chat-2")[0][0]["reason"])

        renewed, read = self.command("read", "--task", task)[0]
        self.assertEqual(("renew", "saved", "read"), (renewed["op"], renewed["state"], read["state"]))
        self.assertEqual("saved", self.command("change-fact", fact["version"], "The pier is blue")[0][0]["state"])
        refused = self.command("change-fact", fact["version"], "The pier is green", chat="chat-2")[0][0]
        blue = refused["current"][f"fact:{fact['item']}"]
        self.assertEqual("The pier is blue", blue["text"])
        green = self.command("change-fact", blue["version"], "The pier is green", chat="chat-2")[0][0]
        self.assertEqual("saved", green["state"])

        self.world.restart()
        self.assertEqual("saved", self.command("release", first["claim"], "--handoff", "half done")[0][0]["state"])
        claimed = self.command("claim", task, chat="chat-2")[0][0]
        self.assertEqual("saved", claimed["state"])
        shown = claimed["current"][f"task:{task}"]
        self.assertEqual(("half done", claimed["claim"]), (shown["handoff"], shown["claim"]))
        self.assertEqual("The pier is green", self.command("search", "pier colour")[0][0]["hits"][0]["text"])
        done = self.command(
            "finish", claimed["claim"], "--rules", first_read["rules"], "--result", "painted", chat="chat-2")[0][0]
        self.assertEqual("saved", done["state"])

    def test_every_step_of_a_chat_names_its_project(self):
        """Also when there is only one, or a chat of another client would land in it."""
        steps = (["page"], ["read"], ["search", "x"], ["add-fact", "x"], ["add-decision", "x", "--proof", "x"],
                 ["change-fact", "x", "x"],
                 ["retire-fact", "x", "x"], ["add-task", "x"], ["claim", "x"],
                 ["release", "x", "--handoff", "x"], ["finish", "x", "--rules", "x", "--result", "x"])
        for parser in (program.make_parser(), far_program.make_parser()):
            for step in steps:
                with self.subTest(step), contextlib.redirect_stderr(io.StringIO()) as said:
                    parser.parse_args([*step, "--project", "harbor"])
                    with self.assertRaises(SystemExit):
                        parser.parse_args(step)
                    self.assertIn("required: --project", said.getvalue())

    def test_no_command_of_a_chat_loads_what_only_the_owner_needs(self):
        """From one file Python compiles every part again each time, and with 15 chats at once each one waits for that."""
        self.world.start()
        script = ("import runpy, sys; sys.argv = sys.argv[1:]\n"
                  "try: runpy.run_path(sys.argv[0], run_name='__main__')\n"
                  "except SystemExit: print(*sys.modules)")
        done = subprocess.run(
            [sys.executable, "-I", "-c", script, str(self.world.root / "shared.pyz"), "read", "--project", "harbor"],
            capture_output=True, encoding="utf-8", env=self.world.variables(T3CODE_THREAD_ID="chat-1"))
        answer, loaded = done.stdout.splitlines()
        self.assertEqual("read", json.loads(answer)["state"], done.stderr)
        self.assertEqual({"chat", "files", "home", "page", "private", "program"},
                         {path.stem for path in SHARED.glob("*.py")} & set(loaded.split()) - {"__main__"})

    def test_in_a_normal_window_everybody_can_read_and_search_and_only_a_chat_does_more(self):
        self.world.start()
        for arguments in (["read"], ["search", "pier"]):
            self.assertEqual("read", self.command(*arguments, chat=None)[0][0]["state"])
        for arguments in (["add-fact", "x"], ["add-decision", "x", "--proof", "x"], ["change-fact", "x", "x"],
                          ["retire-fact", "x", "x"], ["add-task", "x"], ["claim", "x"],
                          ["release", "x", "--handoff", "x"], ["finish", "x", "--rules", "x", "--result", "x"]):
            with self.subTest(arguments):
                (answer,), result = self.command(*arguments, chat=None)
                self.assertEqual(("refused", 3), (answer["state"], result.returncode))
                self.assertIn("only a chat may do this", answer["reason"])

    def test_without_an_answer_the_state_is_unknown_and_the_next_use_asks_again(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        lines, result = self.command("add-fact", "One", wait=0.3)
        self.assertEqual(("unknown", 4), (lines[0]["state"], result.returncode))
        self.assertEqual("unknown", self.command("read", wait=0.3)[0][-1]["state"])
        self.world.start()
        lines, _ = self.command("read")
        self.assertEqual([("add_fact", "saved"), ("read", "read")], [(line["op"], line["state"]) for line in lines])
        self.assertEqual(1, lines[1]["facts"])
        self.assertEqual(["read"], [line["op"] for line in self.command("read")[0]])

    def test_a_text_in_any_script_is_printed(self):
        self.world.start()
        self.command("read")
        text = "Größe \u2713 \u65e5\u672c"
        self.assertEqual("saved", self.command("add-fact", text)[0][0]["state"])
        self.assertIn(text, [field.get("text") for field in self.command("read", "--all")[0][0]["fields"].values()])

    def test_a_file_name_in_any_script_stops_nobody(self):
        self.world.start()
        (self.inbox / "\u2713 \u65e5\u672c.txt").write_text("no request", encoding="utf-8")
        self.world.wait_for(lambda: list((self.world.data / "set-aside").glob("*.txt")))
        self.assertEqual("read", self.command("read")[0][0]["state"])
        self.assertIsNone(self.world.process.poll())

    def test_a_chat_never_hands_in_the_requests_of_another_chat(self):
        self.world.start()
        self.command("read")
        self.command("read", chat="chat-2")
        self.world.kill()
        self.command("add-fact", "One", wait=0.1)
        self.world.start()
        self.assertEqual(["read"], [line["op"] for line in self.command("read", chat="chat-2")[0]])

    def test_what_is_open_is_handed_in_before_the_new_request_is_made(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        self.command("add-task", "Paint", wait=0.1)
        self.world.start()
        self.assertEqual([("add_task", "saved"), ("add_fact", "saved")], self.states("add-fact", "The pier is red"))

    def states(self, *arguments):
        return [(line["op"], line["state"]) for line in self.command(*arguments)[0]]

    def lose(self, *arguments):
        """This command gets no answer, and its request never arrives."""
        self.world.kill()
        self.command(*arguments, wait=0.1)
        for file in self.inbox.iterdir():
            file.unlink()
        self.world.start()

    def change_by_another_chat(self, fact):
        self.command("read", "--all", chat="chat-2")
        return self.command("change-fact", fact["version"], "20 euros, by contract", chat="chat-2")[0][0]["version"]

    def test_a_text_that_only_this_command_showed_is_not_replaced(self):
        self.world.start()
        self.command("read")
        fact = self.command("add-fact", "15 euros")[0][0]
        self.lose("change-fact", fact["version"], "16 euros")
        newest = self.change_by_another_chat(fact)
        lines, _ = self.command("change-fact", fact["version"], "16.50 euros")
        self.assertEqual(["refused", "refused"], [line["state"] for line in lines])
        self.assertEqual("20 euros, by contract", lines[0]["current"][f"fact:{fact['item']}"]["text"])
        self.assertEqual([("change_fact", "saved")], self.states("change-fact", newest, "16.50 euros"))

    def test_a_chat_replaces_only_the_version_that_it_names(self):
        """Also when another command has shown it a newer one in the meantime, as when it gives two at once."""
        self.world.start()
        self.command("read")
        fact = self.command("add-fact", "15 euros")[0][0]
        newest = self.change_by_another_chat(fact)
        self.assertEqual("20 euros, by contract", self.command("read", fact["item"])[0][0]["fields"][
            f"fact:{fact['item']}"]["text"])
        for named in (fact["version"], fact["item"]):
            self.assertEqual([("change_fact", "refused")], self.states("change-fact", named, "16 euros"))
        self.assertEqual([("change_fact", "saved")], self.states("change-fact", newest, "16 euros"))

    def test_a_rule_that_only_this_command_showed_does_not_count_as_read(self):
        self.world.start()
        self.command("read")
        self.lose("add-fact", "One")
        self.world.chat(self.owner).ask("add_rule", text="Name your source")
        self.assertEqual([("add_fact", "refused")] * 2, self.states("add-fact", "Two"))
        self.assertEqual([("add_fact", "saved")], self.states("add-fact", "Two"))

    def test_a_result_names_the_rules_that_its_chat_has_read(self):
        """Also when another command has shown it a new one in the meantime, as when it gives two at once."""
        self.world.start()
        old = self.command("read")[0][0]["rules"]
        task = self.command("add-task", "Paint")[0][0]["task"]
        claim = self.command("claim", task)[0][0]["claim"]
        self.world.chat(self.owner).ask("add_rule", text="Name your source")
        new = self.command("read")[0][0]["rules"]
        self.assertEqual([("finish", "refused")], self.states("finish", claim, "--rules", old, "--result", "done"))
        self.assertEqual([("finish", "saved")], self.states("finish", claim, "--rules", new, "--result", "done"))

    def test_a_handoff_that_only_this_command_showed_is_not_replaced(self):
        self.world.start()
        self.command("read")
        self.command("read", chat="chat-2")
        task = self.command("add-task", "Paint")[0][0]["task"]
        claim = self.command("claim", task, chat="chat-2")[0][0]["claim"]
        self.command("release", claim, "--handoff", "Dana has the key", chat="chat-2")
        self.lose("claim", task)
        lines, _ = self.command("release", task, "--handoff", "not started")
        self.assertEqual([("claim", "saved"), ("release", "refused")], [(line["op"], line["state"]) for line in lines])
        self.assertEqual("Dana has the key", lines[0]["current"][f"task:{task}"]["handoff"])
        self.assertEqual([("release", "saved")], self.states("release", lines[0]["claim"], "--handoff", "Dana has the key"))

    def test_the_same_command_again_after_unknown_is_the_same_request(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        for _ in range(2):
            self.assertEqual(1, len(self.command("add-fact", "One", wait=0.1)[0]))
        self.world.start()
        self.assertEqual(["saved"], [line["state"] for line in self.command("add-fact", "One")[0]])
        self.assertEqual(2, len(self.command("read", "--all")[0][0]["fields"]))
        self.assertEqual(["saved"], [line["state"] for line in self.command("add-fact", "One")[0]])
        self.assertEqual(3, len(self.command("read", "--all")[0][0]["fields"]))

    def test_the_options_for_subjects(self):
        self.world.start()
        self.assertNotIn("subjects", self.command("read")[0][0])
        first = self.command("add-fact", "One", "--new-subject", "login,reports")[0][0]
        self.assertEqual("login, reports", self.command("read")[0][0]["subjects"])
        self.assertIn("On it are: login, reports.", self.command("add-fact", "Two", "--about", "log-in")[0][0]["reason"])
        both = self.command("add-fact", "Two", "--about", "login", "--about", "reports", "--new-subject", "billing")[0][0]
        self.assertEqual("billing, login, reports", both["current"][f"fact:{both['item']}"]["about"])
        versions = [first["version"]]
        for words, about in (((), "login, reports"), (("--about", "login"), "login"), (("--new-subject", "tax"), "tax"),
                             (("--about", ""), None)):
            with self.subTest(words):
                changed = self.command("change-fact", versions[-1], "One", *words)[0][0]
                self.assertEqual(about, changed["current"][f"fact:{first['item']}"].get("about"))
                versions.append(changed["version"])
        task = self.command("add-task", "Paint", "--about", "tax")[0][0]
        self.assertEqual("tax", task["current"][f"task:{task['task']}"]["about"])

    def test_the_same_words_with_subjects_are_the_same_request_after_unknown(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        words = "add-fact", "One", "--new-subject", "login"
        self.command(*words, wait=0.1)
        self.world.start()
        self.assertEqual(1, len(self.command(*words)[0]))
        self.assertEqual(1, self.command("read")[0][0]["facts"])

    def test_a_decision_and_its_proofs(self):
        self.world.start()
        self.command("read")
        _, missing = self.begin("add-decision", "Dogs may come aboard").communicate()
        self.assertIn("required: --proof", missing)
        first = self.command("add-decision", "Dogs may come aboard", "--proof", "chat of Ada, 3 May")[0][0]
        name = f"decision:{first['item']}"
        self.assertEqual(("add_decision", "chat of Ada, 3 May"), (first["op"], first["current"][name]["proof"]))
        refused = self.command("change-fact", first["version"], "Dogs stay ashore")[0][0]
        self.assertIn("a decision needs a proof each time", refused["reason"])
        self.assertIn("--proof", refused["reason"])
        second = self.command("change-fact", first["version"], "Dogs stay ashore", "--proof", "chat of Ada, 4 May")[0][0]
        self.assertIn("a decision needs a proof", self.command("retire-fact", second["version"], "Sold")[0][0]["reason"])
        gone = self.command("retire-fact", second["version"], "Sold", "--proof", "chat of Ada, 5 May")[0][0]
        self.assertEqual("chat of Ada, 5 May", gone["current"][name]["proof"])
        fact = self.command("add-fact", "The pier is red", "--proof", "the photo of 3 May")[0][0]
        self.assertEqual("the photo of 3 May", fact["current"][f"fact:{fact['item']}"]["proof"])

    def test_the_options_for_links(self):
        self.world.start()
        rule = self.world.chat(self.owner).ask("add_rule", text="Paint in May")
        self.command("read")
        cheap = self.command("add-fact", "The paint is cheap")[0][0]
        named = {one["item"][:8]: one["version"][:8] for one in (rule, cheap)}
        fact = self.command("add-fact", "Paint now", "--because", rule["item"], "--because", cheap["item"])[0][0]
        name = f"fact:{fact['item']}"
        self.assertEqual(named, fact["current"][name]["because"])
        self.command("read", chat="chat-2")
        for words in (("add-fact", "Paint it", "--because", cheap["item"]), ("add-fact", "Paint it", "--because", "x")):
            self.assertIn("has not read", self.command(*words, chat="chat-2")[0][0]["reason"])
        self.command("read", cheap["item"], chat="chat-2")
        dear = self.command("change-fact", cheap["version"], "The paint is dear")[0][0]
        self.assertEqual([fact["item"]], [one["id"] for one in dear["builds_on_it"]])
        late = self.command("add-fact", "Paint it", "--because", cheap["item"], chat="chat-2")[0][0]
        self.assertEqual("The paint is dear", late["current"][f"fact:{cheap['item']}"]["text"])
        kept = self.command("change-fact", fact["version"], "Paint soon")[0][0]
        self.assertEqual((named, [cheap["item"]]), tuple(kept["current"][name][part] for part in ("because", "reason_changed")))
        settled = self.command("change-fact", kept["version"], "Paint soon", "--because", cheap["item"])[0][0]
        self.assertEqual({cheap["item"]: dear["version"]}, settled["current"][name]["because"])
        gone = self.command("retire-fact", settled["version"], "It is painted", "--replaced-by", cheap["item"])[0][0]
        self.assertEqual({cheap["item"]: dear["version"]}, gone["current"][name]["replaced_by"])

    def test_a_reason_that_went_out_of_use_can_be_settled_also_when_it_is_a_rule(self):
        self.world.start()
        owner = self.world.chat(self.owner)
        rule = owner.ask("add_rule", text="Paint in May")
        self.command("read")
        fact = self.command("add-fact", "Paint now", "--because", rule["item"])[0][0]
        gone = owner.ask("retire_rule", item=rule["item"], version=rule["version"], reason="No paint")
        self.command("read")
        words = "change-fact", fact["version"], "Paint now", "--because", rule["item"]
        self.assertIn("has not read", self.command(*words)[0][0]["reason"])
        self.command("read", rule["item"])
        settled = self.command(*words)[0][0]["current"][f"fact:{fact['item']}"]
        self.assertEqual(({rule["item"][:8]: gone["version"][:8]}, False), (settled["because"], "reason_changed" in settled))
        self.assertNotIn("gone_facts", self.command("read")[0][0])

    def test_a_request_of_a_newer_form_stays_open_until_the_home_knows_it(self):
        self.world.start()
        self.command("read")
        lines, result = self.command("add-fact", "One", before="chat.FORM = 3")
        self.assertEqual(("unknown", 4), (lines[0]["state"], result.returncode))
        self.assertIn("newer program", lines[0]["reason"])
        self.assertEqual(["add_fact", "read"], [line["op"] for line in self.command("read")[0]])

    def test_what_was_written_before_an_update_counts_after_it(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        self.command("add-fact", "One", wait=0.1, before="chat.FORM, chat.EMPTY = 1, {}")
        self.world.start()
        new_program = """
add_step = chat.add_step
chat.add_step = lambda *arguments, **options: add_step(*arguments, **options, later={"help": "comes with the update"})"""
        lines, _ = self.command("add-fact", "One", before=new_program)
        self.assertEqual(["saved"], [line["state"] for line in lines])
        fields = self.command("read", "--all")[0][0]["fields"]
        self.assertEqual(1, len([name for name in fields if name.startswith("fact:")]))

    def test_a_request_carries_every_field_of_its_operation_also_the_empty_ones(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        self.command("add-fact", "One", wait=0.1)
        saved, = self.world.chat(self.member).open_requests()
        self.assertEqual({"form": FORM, "chat": "chat-1", "op": "add_fact", "text": "One", "rules": [], **EMPTY["add_fact"]},
                         {name: value for name, value in saved["request"].items() if name != "request"})

    def test_a_chat_that_has_read_a_decision_hears_of_its_change(self):
        self.world.start()
        ada, ben = (self.world.chat(self.member, name) for name in ("Ada", "Ben"))
        ada.read()
        made = ada.ask("add_decision", text="Dogs may come aboard", proof="chat of Ada, 3 May")
        ben.read((made["item"],))
        ada.ask("change_fact", item=made["item"], version=made["version"], text="Dogs stay ashore", proof="chat of Ada, 4 May")
        self.assertEqual(["Dogs stay ashore"], [text["text"] for text in ben.read()["changed_facts"]])

    def test_a_command_that_waited_too_long_is_noted_once_beside_the_key(self):
        """Also when no answer came. `check` counts these."""
        noted = self.inbox.with_name("slow.txt")
        self.world.start()
        self.command("read", before="chat.SLOW_SECONDS = 100")
        self.assertFalse(noted.exists())
        self.world.kill()
        self.command("add-fact", "One", wait=1.2)
        line, = noted.read_text(encoding="utf-8").splitlines()
        self.assertRegex(line, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00 harbor add-fact \d+\.\d$")
        self.assertGreaterEqual(float(line.split()[-1]), 1.2)
        self.world.start()
        # What was open and the question itself are two answers, and one command.
        self.command("read", before="chat.SLOW_SECONDS = 0")
        self.assertEqual(["add-fact", "read"], [line.split()[2] for line in noted.read_text(encoding="utf-8").splitlines()])

    def test_a_note_that_cannot_be_written_stops_no_command(self):
        self.inbox.with_name("slow.txt").mkdir()
        self.world.start()
        lines, result = self.command("read", before="chat.SLOW_SECONDS = 0")
        self.assertEqual((["read"], 0), ([line["state"] for line in lines], result.returncode))

    def test_open_requests_keep_their_order_when_the_clock_jumps_back(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        for number in range(3):
            self.command("add-fact", str(number), wait=0.05,
                         before=f"import time; now = time.time_ns(); time.time_ns = lambda: now - {number} * 10**12")
        chat = self.world.chat(self.member)
        self.assertEqual(["0", "1", "2"], [saved["request"]["text"] for saved in chat.open_requests()])

    def test_a_folder_of_a_key_that_is_not_whole_is_named_at_once(self):
        """Without the folder for answers nobody could ever hear one, and the program makes it again."""
        self.world.start()
        self.command("read")
        self.world.kill()
        for name in ("answers", "inbox"):
            with self.subTest(name):
                shutil.rmtree(self.inbox.with_name(name))
                started = time.monotonic()
                (answer,), _ = self.command("add-fact", f"Without {name}", wait=30)
                self.assertLess(time.monotonic() - started, 15)
                self.assertEqual("unknown", answer["state"])
                self.assertIn("a part of the folder of this project is missing", answer["reason"])
                self.world.start()
                self.assertEqual("saved", self.command("add-fact", f"Without {name}")[0][0]["state"])
                self.world.kill()

    def test_commands_of_one_chat_at_the_same_time_lose_nothing(self):
        self.world.start()
        self.command("read")
        tasks = [self.command("add-task", str(number))[0][0]["task"] for number in range(4)]
        for lines, _ in map(self.end, [self.begin("claim", task) for task in tasks]):
            self.assertEqual(["saved"], [line["state"] for line in lines])
        self.assertEqual(set(tasks), {task[:8] for task in self.world.chat(self.member).claims()})

    def test_a_command_that_waits_too_long_for_another_one_has_saved_nothing(self):
        self.world.start()
        self.command("read")
        self.world.kill()
        first = self.begin("add-fact", "One", wait=6)
        # Only its name, because on Windows nobody can replace a file while somebody reads it.
        self.world.wait_for(lambda: list(self.world.chat(self.member).open.glob("*.json")))
        lines, result = self.command("add-fact", "Two", wait=0.1)
        self.assertEqual(("unknown", 4), (lines[0]["state"], result.returncode))
        self.end(first)
        self.assertEqual(["One"], [saved["request"]["text"] for saved in self.world.chat(self.member).open_requests()])

    def test_names_that_windows_takes_for_one_are_two_chats(self):
        folders = {self.world.chat(self.member, name).folder.name.casefold()
                   for name in ("ship", "ship.", "Ship", "ship ", "../ship")}
        self.assertEqual(5, len(folders))

    def test_what_stops_a_command_before_its_request_is_a_refusal_with_a_code_of_its_own(self):
        self.world.start()
        for arguments, reason in ((("add-fact", "One"), "read the context first"),
                                  (("change-fact", "x", "One"), "read the text"),
                                  (("add-fact", "One", "--task", "x"), "no claim"),
                                  (("finish", "x", "--rules", "x", "--result", ""), "read the context first")):
            with self.subTest(arguments):
                lines, result = self.command(*arguments)
                self.assertEqual(("refused", 3), (lines[0]["state"], result.returncode))
                self.assertIn(reason, lines[0]["reason"])

    def test_work_for_a_task_counts_only_under_its_open_claim(self):
        self.world.start()
        self.command("read")
        task = self.command("add-task", "Paint")[0][0]["task"]
        claim = self.command("claim", task)[0][0]["claim"]
        self.assertEqual(["saved"], [line["state"] for line in self.command("add-fact", "One", "--task", task)[0]])
        owner = self.world.chat(self.owner, "owner")
        self.assertEqual("saved", owner.ask("end_claim", claim=claim)["state"])
        lines, _ = self.command("add-fact", "Two", "--task", task)
        self.assertEqual([("add_fact", "refused")], [(line["op"], line["state"]) for line in lines])
        self.assertIn("ended: by hand", lines[0]["reason"])
        self.assertIn("no claim", self.command("add-fact", "Two", "--task", task)[0][0]["reason"])

    def test_what_was_read_counts_as_seen_only_after_it_was_printed(self):
        self.world.start()
        broken = "chat.print = lambda *_, **__: sys.exit(1)"
        self.command("read", before=broken)
        self.assertIsNone(self.world.chat(self.member).seen())
        self.command("read")
        other = self.world.chat(self.member, "other")
        other.read()
        item = other.ask("add_fact", text="The pier is red")["item"]
        self.command("search", "pier", before=broken)
        self.assertNotIn(item, self.world.chat(self.member).seen()["told"])
        self.command("search", "pier")
        self.assertIn(item, self.world.chat(self.member).seen()["told"])


@unittest.skipUnless(os.name == "nt", "only Windows keeps a file that somebody reads")
class ReadByAnotherProgramTest(ProgramCase):
    """A virus scanner or a backup opens the files of a chat, and meanwhile nobody can delete or replace them."""

    def setUp(self):
        super().setUp()
        self.world.start()
        self.chat = self.world.chat(self.member)
        self.chat.read()

    def read_for(self, seconds, paths):
        for path in paths:
            threading.Timer(seconds, open(path, "rb").close).start()

    def facts(self):
        return [field["text"] for name, field in self.chat.read()["fields"].items() if name.startswith("fact:")]

    def test_a_command_waits_until_each_file_is_free(self):
        write_text = Path.write_text

        def write_and_read(path, *arguments, **more):
            write_text(path, *arguments, **more)
            self.read_for(0.3, [path])

        saved = self.chat.request("add_fact", text="The pier is red")
        self.read_for(0.3, self.chat.open.iterdir())
        self.chat.show = lambda *_: self.read_for(0.3, self.chat.folder.rglob("*.json"))
        with mock.patch.object(Path, "write_text", write_and_read):
            (_, answer), = self.chat.settle([saved])
        self.assertEqual("saved", answer["state"])
        self.assertEqual([], self.chat.open_requests())

    def test_an_answer_that_nobody_can_note_comes_once_more_and_stops_nothing(self):
        """First the file of the request stays blocked, and then the one that says that its answer was shown."""
        write_json(self.chat.shown, [])
        shown = []

        def show(op, answer):
            shown.append((op, answer["state"]))
            if len(shown) == 1:
                self.read_for(1, [*self.chat.open.iterdir(), self.chat.shown])

        self.chat.show = show
        with mock.patch("files.BLOCKED_SECONDS", 0.1):
            self.chat.ask("add_fact", text="The pier is red")
        time.sleep(1)
        self.chat.settle(self.chat.open_requests())
        self.assertEqual([("add_fact", "saved")] * 2, shown)
        self.assertEqual([], self.chat.open_requests())
        self.assertEqual(1, self.chat.read()["facts"])

    def test_a_shown_request_whose_file_stays_blocked_is_not_the_next_command(self):
        """The same words again are the open request, but only as long as nobody has seen its answer."""
        parser = argparse.ArgumentParser()
        add_steps(parser.add_subparsers(dest="step"))
        same = parser.parse_args(["add-fact", "The pier is red", "--project", "harbor"])
        with mock.patch("files.BLOCKED_SECONDS", 0.1):
            for _ in range(2):
                self.chat.show = lambda *_: self.read_for(1, self.chat.open.iterdir())
                run(self.chat, same)
                self.assertEqual([], self.chat.open_requests())
        time.sleep(1)
        self.assertEqual([], self.chat.open_requests() + list(self.chat.open.iterdir()))
        self.world.kill()
        with contextlib.closing(self.world.database()) as database:
            saved, = database.execute("SELECT count(*) FROM requests").fetchone()
        self.assertEqual(2, saved)


class LockTest(ProgramCase):
    def test_one_of_two_programs_runs_and_a_new_one_gets_the_lock_after_a_kill(self):
        self.world.start()
        first = self.world.process
        second = self.world.start(is_ready=False)
        time.sleep(1)
        self.assertIsNone(second.poll())
        first.kill()
        first.wait()
        killed = time.monotonic()
        self.world.wait_for(self.world._is_answering, 12)
        self.assertLess(time.monotonic() - killed, 10)
        with self.assertRaises(RuntimeError) as stopped:
            self.world.start()
        self.assertIn("the program runs already, or a step is at work", str(stopped.exception))
        self.world.process = second


class ReportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "report.log"
        self.report = sync.Report(self.file)

    def test_a_line_that_cannot_be_written_waits_until_the_file_is_free(self):
        self.file.mkdir()
        self.report("One")
        self.report("Two")
        self.file.rmdir()
        self.report.write()
        self.assertEqual(["One", "Two"], [line.split(" ", 3)[3] for line in self.file.read_text(encoding="utf-8").splitlines()])

    def test_an_error_nobody_expected_is_reported_once_and_the_part_goes_on(self):
        steps = [ZeroDivisionError("secret"), ZeroDivisionError("secret"), KeyError("x"), None, sync.Ended("a reason")]

        def turn():
            if step := steps.pop(0):
                raise step

        sync.keep_running("the part", turn, self.report, pause=0)
        lines = [line.split(" ", 3)[3] for line in self.file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(["trouble with the part, trying again: ZeroDivisionError",
                          "trouble with the part, trying again: KeyError", "the part works again",
                          "the part has ended: a reason"], lines)

    def pauses(self, **options):
        """Those after seven errors in a row, and the one after a good turn and one more error."""
        steps = [KeyError("x")] * 7 + [None, KeyError("x"), sync.Ended("a reason")]

        def turn():
            if step := steps.pop(0):
                raise step

        with mock.patch.object(sync.time, "sleep") as sleep:
            sync.keep_running("the part", turn, self.report, **options)
        return [call.args[0] for call in sleep.call_args_list]

    def test_the_pauses_of_a_part_grow_up_to_its_longest_one_until_it_works_again(self):
        self.assertEqual([1, 2, 4, 8, 10, 10, 10, 1], self.pauses(pause=1, longest_pause=10))

    def test_without_a_longest_pause_every_pause_is_the_same(self):
        self.assertEqual([3] * 8, self.pauses(pause=3))


if __name__ == "__main__":
    unittest.main()
