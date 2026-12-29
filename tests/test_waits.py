"""Replay work that waits only for an account's usage, with sample names only."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback

CORE = ROOT / "goblins"
CASE = json.loads(
    (ROOT / "tests/fixtures/waited-for-usage.json").read_text(encoding="utf-8")
)
WAITED = "Waited only for an account's usage, and that account has room"
IDLE = "Working, idle, or waiting on the owner or a date"
FINISHED = "Finished and reported"


def read(name):
    return (CORE / name).read_text(encoding="utf-8")


def look_action(*facts):
    """Take the first matching row of the published look table."""
    table = read("fallback.md").split("Apply the first matching row per thread.\n")[1]
    rules = re.findall(r"^\| ([^|\n]+) \| (\w+) \|", table, re.MULTILINE)
    return next(action for event, action in rules if event in facts)


def reading(status, left=0):
    return {"status": status, "left_percent": left}


OUT, LOW = reading("out"), reading("low", 10)
ROOM, UNKNOWN = reading("available", 76), {"status": "unknown", "reason": "No reply"}


class RecordCase(unittest.TestCase):
    """Run the real commands on a private record in a temporary folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.record = Path(folder.name) / "waits.json"
        self.approved = Path(folder.name) / "list.json"
        self.approved.write_text(json.dumps(CASE["approved_list"]), encoding="utf-8")

    def run_command(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main([str(argument) for argument in arguments])
        return json.loads(output.getvalue())

    def wait(self, thread="lead-store", entry="bravo", work="Merge filters", *more):
        return self.run_command(
            *("wait", self.record, "--thread", thread),
            *("--entry", entry, "--work", work, *more),
        )

    def ready(self, **limits):
        limits = {"alpha": ROOM, "bravo": OUT, "charlie": ROOM, **limits}
        with mock.patch.object(fallback, "read_limits", lambda *_: limits):
            return self.run_command("ready", self.record, self.approved)

    def told(self, key):
        return self.run_command("told", self.record, key)


class WaitTests(RecordCase):
    def names(self, result):
        return (
            [wait["thread"] for wait in result["waits"]],
            [account["entry"] for account in result["accounts"]],
        )

    def test_reset_releases_a_completed_then_settled_manager_exactly_once(self):
        for facts in ((WAITED, IDLE), (WAITED, FINISHED, IDLE)):
            with self.subTest(facts=facts):
                self.assertEqual(look_action(*facts), "Tell")
        parked = self.wait()
        self.assertEqual(self.names(self.ready(bravo=OUT)), ([], []))

        first = self.ready(bravo=ROOM)
        self.assertEqual(self.names(first), (["lead-store"], ["bravo"]))
        self.assertEqual(first["waits"][0]["id"], parked["id"])
        self.assertEqual(first["waits"][0]["work"], "Merge filters")
        self.assertEqual(first["limits"]["bravo"], ROOM)
        for item in (*first["waits"], *first["accounts"]):
            self.assertTrue(self.told(item["id"])["found"])

        self.assertEqual(self.names(self.ready(bravo=ROOM)), ([], []))

    def test_fixture_record_releases_its_settled_manager(self):
        self.record.write_text(json.dumps(CASE["waits_record"]), encoding="utf-8")
        result = self.ready(**CASE["limits"])
        self.assertEqual(self.names(result), (["lead-store"], ["bravo"]))
        manager = CASE["t3_thread_read"]["lead-store"]["thread"]
        self.assertEqual((manager["status"], manager["settled"]), ("completed", True))

    def test_id_in_the_managers_own_wait_command_never_counts_as_told(self):
        section = read("fallback.md").split("### Waiting only for usage\n")[1]
        rule = re.search(
            r"only a received message with a line that starts with `([^`]+)`, "
            r"`([^`]+)`, `([^`]+)` or `([^`]+)`",
            section,
        )
        self.assertIsNotNone(rule)
        starts = [start.replace("<ID>", "one") for start in rule.groups()]
        self.assertEqual(
            starts, ["Wait one:", "Back one:", "Pause one:", "Resume one:"]
        )

        key = CASE["waits_record"]["waits"][0]["id"]
        items = CASE["t3_thread_read"]["lead-store"]["items"]
        self.assertIn(key, json.dumps(items))

        def is_told(items):
            return any(
                line.startswith(rule[1].replace("<ID>", key))
                for item in items
                if item["type"] == "user_message"
                for line in item["text"].splitlines()
            )

        self.assertFalse(is_told(items))
        message = section.split("```text\n")[2].split("\n```")[0]
        sent = {"type": "user_message", "text": message.replace("<ID>", key)}
        self.assertTrue(is_told([*items, sent]))

    def test_only_room_releases_never_an_unknown_or_low_reading(self):
        self.wait()
        self.ready(bravo=OUT)
        for limit in (UNKNOWN, LOW, UNKNOWN):
            with self.subTest(limit=limit):
                self.assertEqual(self.names(self.ready(bravo=limit)), ([], []))
        self.assertEqual(
            self.names(self.ready(bravo=ROOM)), (["lead-store"], ["bravo"])
        )

    def test_early_reset_and_days_without_a_look_still_release(self):
        self.wait()
        saved = json.loads(self.record.read_text(encoding="utf-8"))
        days_ago = datetime.now(timezone.utc) - timedelta(days=9)
        saved["waits"][0]["recorded_at"] = days_ago.isoformat()
        self.record.write_text(json.dumps(saved), encoding="utf-8")
        # No look ever saw the account out, and its predicted reset plays no part.
        early = {**ROOM, "resets_at": "2099-01-01T00:00:00+00:00"}
        self.assertEqual(self.names(self.ready(bravo=early)), (["lead-store"], []))

    def test_two_waits_on_two_accounts_are_released_separately(self):
        self.wait("lead-store", "bravo")
        self.wait("lead-pay", "alpha", "Refund form", "--machine", "server")
        only_alpha = self.ready(alpha=ROOM, bravo=OUT)
        self.assertEqual(self.names(only_alpha)[0], ["lead-pay"])
        self.assertEqual(only_alpha["waits"][0]["machine"], "server")
        self.told(only_alpha["waits"][0]["id"])
        self.assertEqual(self.names(self.ready(bravo=ROOM))[0], ["lead-store"])

    def test_crash_between_send_and_told_repeats_the_same_ids(self):
        self.wait()
        self.ready(bravo=OUT)
        first, repeat = self.ready(bravo=ROOM), self.ready(bravo=ROOM)
        self.assertEqual(first["waits"], repeat["waits"])
        self.assertEqual(first["accounts"], repeat["accounts"])
        self.assertTrue(self.told(first["waits"][0]["id"])["found"])
        self.assertTrue(self.told(first["waits"][0]["id"])["found"])

    def test_wait_nobody_recorded_is_noticed_through_its_account_once(self):
        for limit in (OUT, LOW):
            with self.subTest(limit=limit):
                self.ready(bravo=limit)
                self.ready(bravo=UNKNOWN)
                back = self.ready(bravo=ROOM)
                self.assertEqual(self.names(back), ([], ["bravo"]))
                self.told(back["accounts"][0]["id"])
                self.assertEqual(self.names(self.ready(bravo=ROOM)), ([], []))

    def test_same_wait_is_kept_once_until_told_and_can_be_parked_again(self):
        first = self.wait()
        self.assertEqual(self.wait(), first)
        self.assertNotEqual(self.wait(work="Release notes")["id"], first["id"])
        self.told(first["id"])
        again = self.wait()
        self.assertNotEqual(again["id"], first["id"])
        self.assertEqual(
            [wait["id"] for wait in self.ready(bravo=ROOM)["waits"]][-1], again["id"]
        )
        saved = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["waits"]), 2)

    def test_open_waits_of_one_thread_are_listed_without_changing_the_record(self):
        def listed(thread):
            return self.run_command("waits", self.record, "--thread", thread)["waits"]

        self.assertEqual(listed("lead-store"), [])
        self.assertFalse(self.record.exists())
        first = self.wait()
        self.wait("lead-pay")
        self.told(first["id"])
        before = self.record.read_bytes()

        # A wait stays open until it is picked up, also after it was told.
        self.assertEqual([wait["id"] for wait in listed("lead-store")], [first["id"]])
        self.assertEqual(self.record.read_bytes(), before)
        self.run_command("clear", self.record, first["id"])
        self.assertEqual(listed("lead-store"), [])

    def test_cleared_wait_is_gone_and_a_repeat_says_so(self):
        parked = self.wait()
        self.assertTrue(self.run_command("clear", self.record, parked["id"])["found"])
        self.assertFalse(self.run_command("clear", self.record, parked["id"])["found"])
        self.assertFalse(self.told("unknown")["found"])
        self.assertEqual(self.names(self.ready(bravo=ROOM)), ([], []))

    def test_wait_for_an_account_off_the_list_is_named_instead_of_lost(self):
        parked = self.wait(entry="old-account")
        result = self.ready()
        self.assertEqual(self.names(result), ([], []))
        self.assertEqual([w["id"] for w in result["unlisted"]], [parked["id"]])

    def test_the_look_names_when_work_may_move_and_which_projects_never_do(self):
        self.assertEqual(self.ready()["moves"], {"move": "empty", "never_move_to": {}})
        approved = CASE["approved_list"]
        driver = approved["entries"][0]["driver"]
        rules = {"move": "urgent", "never_move_to": {driver: ["project-1"]}}
        self.approved.write_text(json.dumps({**approved, **rules}), encoding="utf-8")

        self.assertEqual(self.ready()["moves"], rules)

    def test_broken_record_stops_every_command_and_stays_as_it_was(self):
        for content in (
            b"",
            b'{"waits": [',
            b"[]",
            b'{"waits": []}',
            b'{"waits": {}, "short": {}, "pause": null}',
            b'{"waits": [{"id": "one"}], "short": {}, "pause": null}',
        ):
            self.record.write_bytes(content)
            for command in (
                self.wait,
                self.ready,
                lambda: self.told("one"),
                lambda: self.run_command("clear", self.record, "one"),
            ):
                with (
                    self.subTest(content=content),
                    self.assertRaisesRegex(SystemExit, "waits record"),
                ):
                    command()
                self.assertEqual(self.record.read_bytes(), content)

    def test_incomplete_waits_are_refused(self):
        for arguments in (
            ["wait", self.record],
            ["wait", self.record, "--thread", "a", "--entry", "b"],
            ["wait", self.record, "--thread", "a", "--entry", "b", "--work", " "],
            ["wait", self.record, "--thread", "a", "--entry", "b", "--work"],
            ["wait", self.record, "--thread", "a", "--entry", "b", "--plan", "c"],
            ["ready", self.record],
            ["waits", self.record],
            ["waits", self.record, "--entry", "a"],
        ):
            with (
                self.subTest(arguments=arguments),
                self.assertRaisesRegex(SystemExit, "Usage|needs"),
            ):
                self.run_command(*arguments)
        self.assertFalse(self.record.exists())

    def test_an_option_instead_of_the_record_is_refused_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            for command, *more in (
                ["wait", "--thread", "a", "--entry", "b", "--work", "c"],
                ["waits", "--thread", "a"],
                ["ready", str(self.approved)],
                ["told", "one"],
                ["clear", "one"],
                ["pause"],
                ["pause", "--schedule", "a"],
                ["paused"],
                ["resume"],
            ):
                program = [sys.executable, "-B", str(CORE / "fallback.py")]
                ended = subprocess.run(
                    [*program, command, "--help", *more],
                    capture_output=True,
                    cwd=folder,
                    text=True,
                )
                with self.subTest(command=command, more=more):
                    self.assertEqual(ended.returncode, 1)
                    self.assertIn("Usage: fallback.py", ended.stderr)
                    self.assertEqual(os.listdir(folder), [])

    def test_commands_at_the_same_time_lose_nothing(self):
        def park(number):
            command = [sys.executable, "-B", str(CORE / "fallback.py"), "wait"]
            command += [str(self.record), "--thread", f"thread-{number}"]
            command += ["--entry", "bravo", "--work", "Sample"]
            return subprocess.run(command, capture_output=True, check=True)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(park, range(8)))
        saved = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual(
            {wait["thread"] for wait in saved["waits"]},
            {f"thread-{number}" for number in range(8)},
        )

    def test_failed_save_keeps_the_earlier_record(self):
        self.wait()
        before = self.record.read_bytes()
        with (
            mock.patch.object(os, "replace", side_effect=PermissionError("private")),
            self.assertRaisesRegex(SystemExit, "waits record .*cannot be saved$"),
        ):
            self.wait("lead-pay")
        self.assertEqual(self.record.read_bytes(), before)


class WaitRuleTests(unittest.TestCase):
    """Keep the published rules on the path that lost a wait."""

    def test_the_wait_row_comes_after_stops_and_before_settling(self):
        stopped = "Stopped by a limit with unfinished work"
        self.assertEqual(look_action(stopped, WAITED), "Switch")
        self.assertEqual(look_action(WAITED, FINISHED), "Tell")
        self.assertEqual(look_action(IDLE), "Leave")

    def test_waits_are_told_once_without_may_move_and_while_ceo_works(self):
        look = read("fallback.md")
        section = look.split("### Waiting only for usage\n")[1].split("\n### ")[0]
        for rule in (
            r"records it in the same step as writing it on the project's list",
            r"fallback\.py\" wait ~/\.goblins-waits\.json --thread .*--entry .*--work",
            r"--machine <environment ID>",
            r"fallback\.py waits ~/\.goblins-waits\.json --thread <ID>",
            r"Record each item once.*again only when it was picked up and stopped again",
            r"never an unknown reading",
            r"First look whether it was sent.*`messages` view or the thread's queue",
            r"never the ID in the thread's own commands or replies",
            r"send the message below.*Then run `fallback\.py told",
            r"with a line that starts `Back <ID>:`",
            r"needs no `may_move`",
            r"own account is out, switch and send together where you may, otherwise",
            r"compare the projects' lists for waits nobody recorded",
            r"never delete or reset",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rf"(?s){rule}")
        self.assertRegex(look, r"tells waiting managers also while Global CEO works")
        self.assertRegex(look, r"`ready` names, settled or not")
        self.assertRegex(look, r"held thread as \*\*Waiting\*\*.*record its \[wait\]")
        message = section.split("```text\n")[2].split("\n```")[0]
        self.assertTrue(message.startswith("Load Goblins now by reading"))
        self.assertIn(
            "only this work, if it is still approved and not on hold", message
        )
        self.assertIn("Ignore this if you already received Wait <ID>.", message)
        self.assertNotIn("clientRequestId", look + read("inbox.md"))
        manager = read("SKILL.md").split("## Report from a project manager\n")[1]
        self.assertRegex(
            manager.split("\n| Situation |")[0],
            r"With an approved list, record work that waits only for an account's usage",
        )

    def test_monitor_checks_waits_first_and_is_quiet_only_after_every_step(self):
        prompt = read("schedules.md").split("### Monitor prompt\n")[1]
        positions = [
            prompt.index(step)
            for step in (
                "every step on every run, also while Global CEO is working",
                "First run the bundled `fallback.py ready`",
                "Read all pages",
                "`t3_environment_read`",
                "`issue_projects`",
                "`pull_request_read`",
                "`t3_queue`",
                "quiet only after every step ran",
            )
        ]
        self.assertEqual(positions, sorted(positions))
        self.assertRegex(prompt, r"name any step you skipped")
        self.assertIn("A check whose list is missing counts as done.", prompt)
        self.assertNotIn("Skip a check", prompt)
        self.assertRegex(prompt, r"write their own waits record.*edit no files")
        self.assertRegex(prompt, r"telling waiting managers.*need no `may_move`")

    def test_setup_and_guide_leave_a_saved_prompt_to_the_owner(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        for text in (read("setup.md"), guide):
            self.assertRegex(
                text, r"(?s)waits only for usage.*existing checker.*approve"
            )
        self.assertRegex(guide, r"With an approved list, work that waited for an acc")
        self.assertRegex(
            guide, r"back to 0\.3\.0 or older, .*checker's earlier prompt.*`ready`"
        )
        self.assertRegex(
            guide, r"back to 0\.3\.1 or older, .*checker.*pause.*`fallback.py runs`"
        )


class SignInTests(unittest.TestCase):
    """Replay a sign-in change, then a limit, with a message held behind each stop."""

    CASE = json.loads(
        (ROOT / "tests/fixtures/sign-in-works-again.json").read_text(encoding="utf-8")
    )
    STOPPED = (
        "Stopped by a service or sign-in failure with unfinished work or an "
        "unanswered owner message"
    )

    def replay(self, thread, *facts, limits=None):
        """Take the row for a thread's newest failure and its account's reading."""
        seen = self.CASE["t3_thread_read"][thread]
        limits = limits or self.CASE["limits"]
        if seen["items"][-1]["title"] == "Usage limit reached":
            return look_action("Stopped by a limit with unfinished work")
        self.assertIn("sign-in is changing", seen["items"][-1]["text"])
        action = look_action(self.STOPPED)
        self.assertEqual(action, "Continue")
        section = read("recovery.md").split("### Stopped by a service failure\n")[1]
        rows = re.findall(r"^\| ([^|\n]+) \| (\w+) \|", section, re.MULTILINE)
        reading = limits[seen["thread"]["providerInstanceId"]]["status"]
        works = "works again" if reading != "unknown" else "not shown to work again"
        facts = {*facts, f"Service or sign-in {works}"}
        return next(action for event, action in rows if event in facts)

    def test_work_continues_once_its_own_sign_in_works_again(self):
        self.assertTrue(self.CASE["t3_queue"]["lead-store"]["items"])
        self.assertEqual(self.replay("lead-store"), "Continue")
        broken = {**self.CASE["limits"], "bravo": UNKNOWN}
        self.assertEqual(self.replay("lead-store", limits=broken), "Wait")
        same = "Failed the same way on its continued run"
        self.assertEqual(self.replay("lead-store", same), "Report")

    def test_limit_after_a_sign_in_change_is_a_new_stop(self):
        self.assertEqual(self.replay("lead-pay"), "Switch")

    def test_rules_need_proof_for_that_account_and_ignore_held_messages(self):
        section = read("recovery.md").split("### Stopped by a service failure\n")[1]
        for rule in (
            r"sign-in needs proof for that same account from after the failure",
            r"stop for another reason is a new stop with its own row",
            r"held message is not a newer run, also when an agent sent it, and does not",
            r"never retry and look again next time",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rule)
        self.assertRegex(read("schedules.md"), r"> .*once a failed sign-in works again")


if __name__ == "__main__":
    unittest.main()
