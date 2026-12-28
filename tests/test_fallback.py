"""Read limits without contacting any provider and check the replay fixtures."""

import errno
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import nullcontext, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback

FIXTURES = ROOT / "tests/fixtures"
NOW = datetime(2030, 1, 2, 4, 7, tzinfo=timezone.utc)
ALPHA = {"instance": "alpha", "model": "opus-1", "driver": "claude", "home": None}
BRAVO = {"instance": "bravo", "model": "model-b", "driver": "codex", "home": None}
USAGE = """You are currently using your subscription to power your Claude Code usage

Current session: {session}% used · resets 9:30am (Etc/UTC)
Current week (all models): {week}% used · day 1 of 7 · resets Jan 7, 2pm (Etc/UTC)
Current week ({scope}): {scoped}% used · resets Jan 5, 1pm (Etc/UTC)

What's contributing to your usage?
  99%  Current session: not a limit line
"""


def iso(hours=0, minutes=0):
    return (NOW + timedelta(hours=hours, minutes=minutes)).isoformat()


def usage(session=10, week=20, scoped=30, scope="Sonnet only", **changes):
    text = USAGE.format(session=session, week=week, scoped=scoped, scope=scope)
    return json.dumps({"num_turns": 0, "is_error": False, "result": text, **changes})


def bucket(primary, secondary):
    return {
        "primary": {
            "usedPercent": primary,
            "windowDurationMins": 300,
            "resetsAt": int((NOW + timedelta(hours=2)).timestamp()),
        },
        "secondary": {
            "usedPercent": secondary,
            "windowDurationMins": 10080,
            "resetsAt": int((NOW + timedelta(hours=50)).timestamp()),
        },
    }


def codex_reply(primary=10, secondary=20, separate=None, **changes):
    limits = {**bucket(primary, secondary), "planType": "example", **changes}
    result = {"rateLimits": limits}
    if separate:
        result["rateLimitsByLimitId"] = {"codex": limits, "other": separate}
    lines = [
        {"id": 1, "result": {}},
        {"method": "account/updated", "params": {}},
        {"id": 2, "result": result},
    ]
    return "not json\n" + "".join(json.dumps(line) + "\n" for line in lines)


class FakeProcess:
    """A provider that prints one reply and ends when its input closes."""

    pid = 0

    def __init__(self, reply):
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None
        self.stdout = io.StringIO(reply)

    def wait(self, timeout=None):
        return 0


class LimitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        for patch in (
            mock.patch.object(fallback.shutil, "which", lambda name: name),
            mock.patch.object(fallback.subprocess, "Popen", self.start),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.calls = []
        self.replies = {"claude": usage(), "codex": codex_reply()}

    def start(self, command, **options):
        self.calls.append((command, options))
        reply = self.replies[command[0]]
        if isinstance(reply, Exception):
            raise reply
        self.process = FakeProcess(reply)
        return self.process

    def read(self, *entries, now=NOW):
        return fallback.read_limits({"entries": list(entries)}, now)

    def test_claude_usage_is_read_without_a_turn_hooks_or_a_saved_session(self):
        reading = self.read(ALPHA)["alpha"]
        self.assertEqual(reading["status"], "available")
        self.assertEqual(
            reading["windows"],
            [
                {"window": "session", "used_percent": 10, "resets_at": iso(5, 23)},
                {
                    "window": "week (all models)",
                    "used_percent": 20,
                    "resets_at": "2030-01-07T14:00:00+00:00",
                },
            ],
        )
        command, options = self.calls[0]
        self.assertEqual(
            command[1:],
            [
                *("-p", "/usage", "--output-format", "json"),
                *("--safe-mode", "--no-session-persistence"),
            ],
        )
        self.assertFalse(options.get("shell"))

    def test_claude_thresholds_and_model_limits(self):
        week, scoped = "2030-01-07T14:00:00+00:00", "2030-01-05T13:00:00+00:00"
        for figures, model, status, resets_at in (
            ({"session": 89}, "opus-1", "available", week),
            ({"session": 90}, "opus-1", "low", iso(5, 23)),
            ({"session": 100}, "opus-1", "out", iso(5, 23)),
            ({"session": 100, "week": 100}, "opus-1", "out", week),
            ({"scoped": 100}, "opus-1", "available", week),
            ({"scoped": 100}, "sonnet-1", "out", scoped),
            ({"scoped": 100, "scope": "Sonnet"}, "sonnet-1", "out", scoped),
        ):
            with self.subTest(figures=figures, model=model):
                self.replies["claude"] = usage(**figures)
                reading = self.read({**ALPHA, "model": model})["alpha"]
                self.assertEqual(
                    (reading["status"], reading["resets_at"]), (status, resets_at)
                )

    def test_unrecognised_claude_limits_are_unknown_instead_of_skipped(self):
        for name, report in (
            ("new scope", usage(scope="Team pool")),
            ("new wording", usage().replace("week (all models):", "month:")),
            ("unreadable figure", usage(week="many")),
            ("unreadable reset", usage().replace("Jan 7, 2pm", "next Monday")),
            ("reset without a time", usage().replace("Jan 7, 2pm", "Jan 7 at")),
            (
                "extra limit",
                usage().replace("\\n\\nWhat's", "\\nPool: 100%\\n\\nWhat's"),
            ),
        ):
            with self.subTest(name=name):
                self.assertNotEqual(report, usage())
                self.replies["claude"] = report
                self.assertEqual(self.read(ALPHA)["alpha"]["status"], "unknown")

    def test_a_day_and_its_time_may_be_joined_by_at(self):
        # The wording follows the date formats of the system, and 2.1.358 writes this.
        self.replies["claude"] = (
            usage().replace("Jan 7, 2pm", "Jan 7 at 2pm").replace("Jan 5, 1pm", "Jan 5 at 1:30pm")
        )
        reading = self.read({**ALPHA, "model": "sonnet-1"})["alpha"]
        self.assertEqual(reading["status"], "available")
        self.assertEqual(
            [window["resets_at"] for window in reading["windows"]],
            [iso(5, 23), "2030-01-07T14:00:00+00:00", "2030-01-05T13:30:00+00:00"],
        )

    def test_reset_times_without_a_year_stay_close_to_now(self):
        for now, text, expected in (
            ("2030-01-02T04:07", "Jan 7, 2pm", "2030-01-07T14:00"),
            ("2030-12-30T04:07", "Jan 3, 9am", "2031-01-03T09:00"),
            ("2030-12-30T04:07", "Jan 3 at 9am", "2031-01-03T09:00"),
            ("2030-12-30T04:07", "Jan 3, 2031, 9am", "2031-01-03T09:00"),
            ("2030-12-30T04:07", "Jan 3, 2031 at 9:30am", "2031-01-03T09:30"),
            ("2030-01-02T14:00:30", "Jan 2, 2pm", "2030-01-02T14:00"),
            ("2030-01-01T00:00:30", "Dec 31, 11:59pm", "2029-12-31T23:59"),
            ("2030-01-02T14:00:30", "2pm", "2030-01-02T14:00"),
            ("2030-01-02T22:00", "1:30am", "2030-01-03T01:30"),
        ):
            with self.subTest(now=now, text=text):
                moment = datetime.fromisoformat(now + "+00:00")
                self.assertEqual(
                    fallback._claude_reset(text, "Etc/UTC", moment),
                    datetime.fromisoformat(expected + "+00:00"),
                )

    def test_reading_from_before_a_reset_is_unknown(self):
        now = datetime(2030, 1, 7, 14, 0, 30, tzinfo=timezone.utc)
        self.replies["claude"] = usage(week=100).replace("9:30am", "6pm")
        self.assertEqual(self.read(ALPHA, now=now)["alpha"]["status"], "unknown")

    def test_forecast_uses_the_average_pace_of_the_window(self):
        for used, runs_out_at in ((20, None), (90, iso(minutes=20)), (100, None)):
            with self.subTest(used=used):
                # Three of the five hours have passed.
                self.replies["codex"] = codex_reply(primary=used)
                reading = self.read(BRAVO)["bravo"]
                self.assertEqual(reading["runs_out_at"], runs_out_at)

    def test_claude_reads_the_sign_in_of_each_instance(self):
        inherited = {
            "CLAUDE_CONFIG_DIR": str(self.home),
            "ANTHROPIC_API_KEY": "example",
            "CLAUDE_CODE_OAUTH_TOKEN": "example",
            "CLAUDE_CODE_GIT_BASH_PATH": "bash",
        }
        other = {**ALPHA, "instance": "charlie", "home": str(self.home)}
        with mock.patch.dict(os.environ, inherited):
            readings = self.read(ALPHA, other)
        self.assertEqual({r["status"] for r in readings.values()}, {"available"})
        default, custom = (options["env"] for _, options in self.calls)
        self.assertNotIn("CLAUDE_CONFIG_DIR", default)
        self.assertEqual(custom["CLAUDE_CONFIG_DIR"], str(self.home))
        for environment in (default, custom):
            self.assertNotIn("ANTHROPIC_API_KEY", environment)
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", environment)
            self.assertIn("CLAUDE_CODE_GIT_BASH_PATH", environment)

    def test_unclear_sign_in_is_unknown_without_a_read(self):
        unstated = {key: value for key, value in ALPHA.items() if key != "home"}
        twin = {**ALPHA, "instance": "twin"}
        resolve = Path.expanduser

        def expand(path):
            if str(path).startswith("~nobody"):
                raise RuntimeError("private path")
            return resolve(path)

        patch = mock.patch.object(fallback.Path, "expanduser", expand)
        patch.start()
        self.addCleanup(patch.stop)
        for name, entries in (
            ("not recorded", [unstated]),
            ("missing folder", [{**ALPHA, "home": str(self.home / "absent")}]),
            ("relative folder", [{**ALPHA, "home": "profile"}]),
            ("unresolvable folder", [{**ALPHA, "home": "~nobody/profile"}]),
            ("same folder", [ALPHA, twin]),
            ("other provider", [{**ALPHA, "driver": "antigravity"}]),
        ):
            with self.subTest(name=name):
                readings = self.read(*entries)
                self.assertEqual({r["status"] for r in readings.values()}, {"unknown"})
                self.assertEqual(self.calls, [])

    def test_claude_failures_are_unknown_and_private(self):
        for name, output in (
            ("model turn", usage(num_turns=1)),
            ("error", usage(is_error=True)),
            ("api key", usage().replace("subscription", "API key")),
            ("no limits", json.dumps({"num_turns": 0, "result": "subscription"})),
            ("not json", "Sign in as private@example.test"),
            ("list", "[]"),
            ("missing", OSError("private path")),
        ):
            with self.subTest(name=name):
                self.replies["claude"] = output
                reading = self.read(ALPHA)["alpha"]
                self.assertEqual(reading["status"], "unknown")
                self.assertNotIn("private", json.dumps(reading))

    def test_codex_limits_are_read_without_a_model_call(self):
        for figures, status, resets_at in (
            ({}, "available", iso(50)),
            ({"primary": 92}, "low", iso(2)),
            ({"primary": 100}, "out", iso(2)),
            ({"primary": 100, "secondary": 100}, "out", iso(50)),
            ({"rateLimitReachedType": "example"}, "out", None),
            ({"spendControlReached": True}, "out", None),
            ({"credits": {"hasCredits": True}, "primary": 100}, "out", iso(2)),
            ({"primary": 92, "separate": bucket(0, 50)}, "low", iso(2)),
            ({"primary": 100, "separate": bucket(0, 100)}, "out", iso(2)),
            ({"separate": {"primary": None, "secondary": None}}, "available", iso(50)),
        ):
            with self.subTest(figures=figures):
                self.replies["codex"] = codex_reply(**figures)
                reading = self.read(BRAVO)["bravo"]
                self.assertEqual(
                    (reading["status"], reading["resets_at"]), (status, resets_at)
                )
        sent = self.process.stdin.getvalue().splitlines()
        self.assertEqual(
            [json.loads(line)["method"] for line in sent],
            ["initialize", "initialized", "account/rateLimits/read"],
        )
        self.assertNotIn("planType", json.dumps(reading))

    def test_codex_failures_are_unknown(self):
        refused = json.dumps({"id": 2, "error": {"message": "private detail"}}) + "\n"
        for name, reply in (
            ("refused", refused),
            ("closed", ""),
            ("empty", '{"id": 2, "result": {}}\n'),
            ("no figure", codex_reply(primary=None)),
            ("separate limit", codex_reply(separate=bucket(0, 95))),
            ("missing", OSError("private path")),
        ):
            with self.subTest(name=name):
                self.replies["codex"] = reply
                reading = self.read(BRAVO)["bravo"]
                self.assertEqual(reading["status"], "unknown")
                self.assertNotIn("private", json.dumps(reading))

    def test_command_line_reads_one_list_and_explains_bad_input(self):
        approved = self.home / "list.json"
        approved.write_text(json.dumps({"entries": [ALPHA, BRAVO]}), encoding="utf-8")
        output = io.StringIO()
        with (
            redirect_stdout(output),
            mock.patch.object(fallback, "read_limits", lambda *_: {"alpha": {}}),
        ):
            fallback.main(["limits", str(approved)])
        self.assertEqual(
            json.loads(output.getvalue()),
            {
                "limits": {"alpha": {}},
                "moves": {"move": "empty", "never_move_to": {}},
            },
        )
        for arguments in ([], ["limits"], ["plan", str(approved)]):
            with (
                self.subTest(arguments=arguments),
                self.assertRaisesRegex(SystemExit, "Usage"),
            ):
                fallback.main(arguments)

    def test_limits_name_when_work_may_move_and_which_projects_never_do(self):
        rules = {"move": "urgent", "never_move_to": {"codex": ["project-1"]}}
        path = self.home / "list.json"
        path.write_text(json.dumps({"entries": [ALPHA, BRAVO], **rules}), "utf-8")
        output = io.StringIO()
        with (
            redirect_stdout(output),
            mock.patch.object(fallback, "_claude_limits", return_value={}),
            mock.patch.object(fallback, "_codex_limits", return_value={}),
        ):
            fallback.main(["limits", str(path)])
        self.assertEqual(json.loads(output.getvalue())["moves"], rules)

    def test_unreadable_lists_say_what_is_wrong_without_their_contents(self):
        path = self.home / "private-list.json"
        for name, content, message in (
            ("missing", None, "is missing"),
            (
                "invalid",
                b'{\n"move": "empty",\n"private"\n}',
                r"not valid JSON.*line 4",
            ),
            ("huge number", b"[" + b"1" * 5000 + b"]", "not valid JSON"),
            ("endless nesting", b"[" * 100_000, "not valid JSON"),
            ("other encoding", "{}".encode("utf-16"), "not UTF-8"),
            ("array", b'["private"]', "must be a JSON object"),
        ):
            with self.subTest(name=name):
                if content is not None:
                    path.write_bytes(content)
                with self.assertRaisesRegex(SystemExit, message) as stopped:
                    fallback.main(["limits", str(path)])
                self.assertNotIn("private", str(stopped.exception))
        with self.assertRaisesRegex(SystemExit, "cannot be opened"):
            fallback.main(["limits", str(self.home)])

    def test_list_saved_with_a_byte_order_mark_is_read(self):
        path = self.home / "list.json"
        path.write_text(json.dumps({"entries": [ALPHA]}), encoding="utf-8-sig")
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main(["limits", str(path)])
        self.assertEqual(list(json.loads(output.getvalue())["limits"]), ["alpha"])

    def test_full_list_and_providers_without_a_reader_are_accepted(self):
        options = {"effort": "high"}
        others = [
            {"instance": driver, "model": "model-c", "driver": driver, "home": None}
            for driver in ("antigravity", "cursor", "opencode", "pi", "cortex", "cloud")
        ]
        approved = {
            "approvedOn": "2030-01-01",
            "move": "empty",
            "entries": [
                {**ALPHA, "options": options, "last_resort": False},
                *others,
                {**BRAVO, "options": options, "last_resort": True},
            ],
            "checker": {
                "instance": "delta",
                "model": "model-a",
                "options": options,
                "may_move": True,
            },
        }
        readings = fallback.read_limits(approved, NOW)
        self.assertEqual(readings["alpha"]["status"], "available")
        self.assertEqual(readings["bravo"]["status"], "available")
        for other in others:
            self.assertEqual(readings[other["instance"]]["status"], "unknown")

    def test_urgent_only_moves_and_projects_kept_off_a_provider_are_accepted(self):
        for move in ("empty", "early", "urgent"):
            for more in (
                {},
                {"never_move_to": {}},
                {"never_move_to": {"codex": ["p"]}},
            ):
                with self.subTest(move=move, more=more):
                    approved = {"entries": [ALPHA, BRAVO], "move": move, **more}
                    fallback.check_list(approved)

    def test_documented_example_is_accepted(self):
        setup = (ROOT / "goblins/setup.md").read_text("utf-8")
        example = next(
            json.loads(block.split("```")[0])
            for block in setup.split("```json\n")[1:]
            if '"entries"' in block.split("```")[0]
        )
        fallback.check_list(example)
        self.assertFalse(example["checker"]["may_move"])

    def test_invalid_lists_stop_instead_of_guessing(self):
        last = {**BRAVO, "last_resort": True}
        checker = {"instance": "delta", "model": "model-a"}

        def without(account, key):
            return {name: value for name, value in account.items() if name != key}

        for approved, message in (
            ([], "The approved list must be a JSON object"),
            ({}, "entries"),
            ({"entries": []}, "entries"),
            ({"entries": {"alpha": ALPHA}}, "entries"),
            ({"entries": ["alpha"]}, "Entry 1 must be a JSON object"),
            ({"entries": [ALPHA], "mvoe": "early"}, "approved list.*'mvoe'"),
            ({"entries": [ALPHA], "move": "soon"}, "move"),
            ({"entries": [ALPHA], "move": None}, "move"),
            ({"entries": [ALPHA], "never_move_to": ["p"]}, "never_move_to.*object"),
            *(
                ({"entries": [ALPHA, BRAVO], "never_move_to": broken}, message)
                for broken, message in (
                    ({"codex": "p"}, "never_move_to.*project IDs"),
                    ({"codex": []}, "never_move_to.*project IDs"),
                    ({"codex": ["p", " "]}, "never_move_to.*project IDs"),
                    ({"codex": [1]}, "never_move_to.*project IDs"),
                    # A name no account uses would protect nothing.
                    ({"Codex": ["p"]}, "'Codex'.*no account"),
                )
            ),
            ({"entries": [ALPHA, {**BRAVO, "last": True}]}, "Entry 2.*'last'"),
            ({"entries": [without(ALPHA, "instance")]}, "Entry 1.*instance"),
            ({"entries": [without(ALPHA, "model")]}, "Entry 1.*model"),
            ({"entries": [{**ALPHA, "model": " "}]}, "Entry 1.*model"),
            ({"entries": [without(ALPHA, "driver")]}, "Entry 1.*driver"),
            ({"entries": [{**ALPHA, "driver": "claudeAgent"}]}, "Entry 1.*'claude'"),
            ({"entries": [{**ALPHA, "driver": "Claude"}]}, "Entry 1.*'claude'"),
            ({"entries": [{**BRAVO, "driver": "Codex CLI"}]}, "Entry 1.*'codex'"),
            ({"entries": [{**ALPHA, "home": 1}]}, "Entry 1.*home"),
            ({"entries": [{**ALPHA, "home": " "}]}, "Entry 1.*home"),
            ({"entries": [{**ALPHA, "options": "high"}]}, "Entry 1.*options"),
            ({"entries": [ALPHA, {**last, "last_resort": "no"}]}, "last_resort"),
            ({"entries": [ALPHA, ALPHA]}, "once"),
            ({"entries": [last]}, "last-resort"),
            ({"entries": [last, ALPHA]}, "last-resort"),
            ({"entries": [ALPHA], "checker": None}, "checker must be a JSON object"),
            *(
                ({"entries": [ALPHA], "checker": broken}, f"checker.*{word}")
                for broken, word in (
                    (without(checker, "instance"), "instance"),
                    (without(checker, "model"), "model"),
                    ({**checker, "may_move": "false"}, "may_move"),
                    ({**checker, "driver": "codex"}, "'driver'"),
                )
            ),
        ):
            with (
                self.subTest(approved=approved),
                self.assertRaisesRegex(fallback.FallbackError, message),
            ):
                fallback.read_limits(approved, NOW)
        self.assertEqual(self.calls, [])


class ProcessTests(unittest.TestCase):
    """Run real programs through a launcher, as npm installs do."""

    def read(self, entry, program):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            (folder / "program.py").write_text(program, encoding="utf-8")
            mark = folder / "pid"
            if os.name == "nt":
                launcher = folder / "provider.cmd"
                text = f'@"{sys.executable}" "{folder / "program.py"}" "{mark}"\r\n'
            else:
                launcher = folder / "provider"
                text = (
                    f'#!/bin/sh\n"{sys.executable}" "{folder / "program.py"}" "{mark}"\n'
                    "exit 0\n"
                )
            launcher.write_text(text, encoding="utf-8")
            launcher.chmod(0o755)
            started = time.monotonic()
            with (
                mock.patch.object(fallback.shutil, "which", lambda _: str(launcher)),
                mock.patch.object(fallback, "TIMEOUT", 3),
                mock.patch.object(fallback, "EXIT_WAIT", 2),
            ):
                reading = fallback.read_limits({"entries": [entry]}, NOW)
            spent = time.monotonic() - started
            return reading[entry["instance"]], spent, int(mark.read_text())

    def assert_gone(self, pid):
        for _ in range(50):
            if os.name == "nt":
                command = ["tasklist", "/FI", f"PID eq {pid}", "/NH"]
                listed = subprocess.run(
                    command, capture_output=True, check=False, text=True
                )
                alive = str(pid) in listed.stdout
            else:
                try:
                    os.kill(pid, 0)
                    alive = True
                except ProcessLookupError:
                    alive = False
            if not alive:
                return
            time.sleep(0.1)
        self.fail("The provider is still running")

    def test_hanging_providers_stop_on_time_and_leave_nothing_running(self):
        note = "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\n"
        silent = "time.sleep(60)\n"
        endless = "while True:\n    print('{}', flush=True)\n"
        for entry, body in ((ALPHA, silent), (BRAVO, silent), (ALPHA, endless)):
            with self.subTest(driver=entry["driver"], body=body):
                reading, spent, pid = self.read(entry, note + body)
                self.assertEqual(reading["status"], "unknown")
                self.assertLess(spent, 45)
                self.assert_gone(pid)

    def test_provider_that_answers_but_never_ends_still_counts(self):
        program = (
            "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\n"
            f"sys.stdout.buffer.write({(usage() + chr(10)).encode()!r})\n"
            "sys.stdout.flush()\ntime.sleep(60)\n"
        )
        reading, spent, pid = self.read(ALPHA, program)
        self.assertEqual(reading["status"], "available")
        self.assertLess(spent, 45)
        self.assert_gone(pid)


class FixtureTests(unittest.TestCase):
    """Keep the cases that fresh agents replay complete and separate from answers."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {
            path.name: json.loads(path.read_text(encoding="utf-8"))
            for path in FIXTURES.glob("*.json")
        }
        cls.expected = cls.cases.pop("expected.json")

    def test_every_case_has_one_answer_per_thread(self):
        self.assertEqual(set(self.expected), set(self.cases))
        for name, case in self.cases.items():
            with self.subTest(case=name):
                answer = self.expected[name]
                listed = {t["threadId"] for t in case["t3_thread_list"]["threads"]}
                self.assertEqual(set(answer["actions"]), listed)
                self.assertEqual(set(case["t3_thread_read"]), listed)
                self.assertEqual(case["callingThreadId"], answer["caller"])
                self.assertEqual(
                    {item["item"] for item in case["work_list"]},
                    set(answer["work_list"]),
                )
                fallback.check_list(case["approved_list"])
                approved = {e["instance"] for e in case["approved_list"]["entries"]}
                self.assertEqual(set(case["limits"]), approved)
                for action in answer["actions"].values():
                    self.assertIn(action.get("to", "alpha"), approved)
                    self.assertIn(action.get("by", answer["caller"]), listed)

    def test_cases_hold_tool_output_without_hints(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                self.assertNotRegex(json.dumps(case), r'"(expected|must_not|action)"')
                for reading in case["limits"].values():
                    keys = {"status", "reason"}
                    if reading["status"] != "unknown":
                        keys = {"status", "left_percent", "resets_at", "runs_out_at"}
                    self.assertEqual(set(reading), keys)


def compact_line(record):
    return json.dumps(record, separators=(",", ":")) + "\n"


def claude_turn(fresh, written, read, text="private words"):
    usage = {
        "input_tokens": fresh,
        "cache_creation_input_tokens": written,
        "cache_read_input_tokens": read,
        "output_tokens": 7,
    }
    message = {"content": [{"type": "text", "text": text}], "usage": usage}
    return compact_line({"type": "assistant", "message": message})


def codex_turn(tokens, window=258400):
    last = {
        "input_tokens": tokens,
        "cached_input_tokens": tokens - 9,
        "output_tokens": 4,
    }
    info = {
        "total_token_usage": {"input_tokens": tokens * 3, "output_tokens": 12},
        "last_token_usage": last,
        "model_context_window": window,
    }
    return compact_line({"payload": {"type": "token_count", "info": info}})


def user_turn(text):
    return compact_line({"type": "user", "message": {"content": text}})


class SessionSizeTests(unittest.TestCase):
    """Read how full each session is from its token numbers alone."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, relative, *lines, age_hours=0):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes("".join(lines).encode())
        moment = time.time() - age_hours * 3600
        os.utime(path, (moment, moment))
        return path

    def sizes(self, *folders, hours=3):
        return fallback.session_sizes([str(f) for f in folders or [self.root]], hours)

    def test_lists_only_sessions_above_the_limit_newest_request_first(self):
        self.write(
            "projects/project-a/big.jsonl",
            claude_turn(1, 2, 100_000),
            user_turn("a later question"),
            claude_turn(5, 5_000, 445_000),
        )
        self.write("projects/project-a/middle.jsonl", claude_turn(2, 3, 160_000))
        self.write("projects/project-b/small.jsonl", claude_turn(2, 3, 90_000))
        self.write("sessions/2030/01/02/rollout-one.jsonl", codex_turn(170_000))
        result = self.sizes()
        self.assertEqual(
            [
                (row["tokens"], row["session"], row["folder"])
                for row in result["sessions"]
            ],
            [
                (450_005, "big", "project-a"),
                (170_000, "rollout-one", "02"),
                (160_005, "middle", "project-a"),
            ],
        )
        self.assertEqual(
            [row["window"] for row in result["sessions"]], [None, 258400, None]
        )
        self.assertEqual(
            (result["checked"], result["over_150000"], result["over_400000"]),
            (4, 3, 1),
        )
        self.assertRegex(result["sessions"][0]["last_used"], r"^\d{4}-\d\d-\d\dT")

    def test_message_text_is_never_read_as_a_number_or_returned(self):
        fake = '"usage":{"input_tokens":999999,"cache_creation_input_tokens":1,"cache_read_input_tokens":1'
        self.write(
            "projects/project-a/quoted.jsonl",
            claude_turn(1, 1, 200_000, text="secret-marker " + fake),
            user_turn(
                "secret-marker " + fake + ' "last_token_usage":{"input_tokens":888888}'
            ),
        )
        result = self.sizes()
        self.assertEqual([row["tokens"] for row in result["sessions"]], [200_002])
        self.assertNotIn("secret-marker", json.dumps(result))
        self.assertNotIn("999999", json.dumps(result))

    def test_finds_the_newest_numbers_far_from_the_end_of_the_file(self):
        filler = user_turn("x" * 5_000) * 40
        self.write(
            "projects/project-a/long.jsonl",
            claude_turn(1, 1, 150_000),
            claude_turn(1, 1, 300_000),
            filler,
        )
        with mock.patch.object(fallback, "SIZE_BLOCK", 4096):
            result = self.sizes()
        self.assertEqual([row["tokens"] for row in result["sessions"]], [300_002])

    def test_numbers_split_across_blocks_are_still_read(self):
        line = claude_turn(1, 1, 250_000)
        for offset in range(1, len(line), 7):
            with self.subTest(offset=offset):
                tail = "y" * (4096 - offset) + "\n"
                self.write("projects/project-a/split.jsonl", line, tail)
                with mock.patch.object(fallback, "SIZE_BLOCK", 4096):
                    result = self.sizes()
                self.assertEqual(
                    [row["tokens"] for row in result["sessions"]], [250_002]
                )

    def test_malformed_empty_and_old_files_are_counted_never_guessed(self):
        self.write("projects/p/empty.jsonl")
        self.write("projects/p/binary.jsonl", "\x00\xff garbage {{{ \n")
        self.write(
            "projects/p/cut.jsonl",
            claude_turn(1, 1, 180_000),
            '{"message":{"usage":{"input_tokens":5,"cache_creat\n',
            '{"message":{"usage":{"input_tokens":1,"cache_creation_input_tokens":1,'
            '"cache_read_input_tokens":19',
        )
        self.write("projects/p/words.jsonl", user_turn("no numbers here"))
        self.write("projects/p/old.jsonl", claude_turn(1, 1, 500_000), age_hours=5)
        (self.root / "projects/p/folder.jsonl").mkdir()
        result = self.sizes()
        self.assertEqual([row["session"] for row in result["sessions"]], ["cut"])
        self.assertEqual(result["checked"], 4)
        self.assertEqual(result["without_numbers"], 3)
        self.assertEqual(result["unreadable"], 0)

    def test_missing_folders_and_vanished_or_locked_files_are_reported(self):
        self.write("projects/p/gone.jsonl", claude_turn(1, 1, 200_000))
        self.write("projects/p/locked.jsonl", claude_turn(1, 1, 200_000))
        real_open = open

        def refuse(path, *arguments, **options):
            name = Path(path).name
            if name == "gone.jsonl":
                raise FileNotFoundError(path)
            if name == "locked.jsonl":
                raise PermissionError(path)
            return real_open(path, *arguments, **options)

        with mock.patch("builtins.open", refuse):
            result = self.sizes(self.root, self.root / "missing")
        self.assertEqual(result["sessions"], [])
        self.assertEqual(result["unreadable"], 2)
        self.assertEqual(result["missing"], [str(self.root / "missing")])

    def test_unreadable_folders_are_counted_instead_of_skipped(self):
        self.write("projects/open/seen.jsonl", claude_turn(1, 1, 200_000))
        self.write("projects/closed/hidden.jsonl", claude_turn(1, 1, 300_000))
        real_scandir = os.scandir

        def refuse(path=".", *arguments, **options):
            if Path(path).name == "closed":
                raise PermissionError(path)
            return real_scandir(path, *arguments, **options)

        with mock.patch.object(os, "scandir", refuse):
            result = self.sizes()
        self.assertEqual([row["session"] for row in result["sessions"]], ["seen"])
        self.assertEqual(result["unreadable"], 1)

    def test_only_nonzero_numbers_of_the_session_itself_count(self):
        nested = compact_line(
            {
                "type": "user",
                "toolUseResult": {
                    "usage": {
                        "input_tokens": 3,
                        "cache_creation_input_tokens": 4,
                        "cache_read_input_tokens": 5,
                    }
                },
            }
        )
        usage = json.loads(claude_turn(1, 1, 190_000))["message"]["usage"]
        # Claude Code writes the line's type after the message.
        type_last = compact_line(
            {"message": {"usage": usage}, "requestId": "r", "type": "assistant"}
        )
        cases = {
            "type after the numbers": (type_last, nested),
            "zero Claude request": (claude_turn(1, 1, 190_000), claude_turn(0, 0, 0)),
            "helper numbers in a tool result": (claude_turn(1, 1, 190_000), nested),
            "zero Codex request": (codex_turn(190_002), codex_turn(0)),
        }
        for name, lines in cases.items():
            with self.subTest(case=name):
                self.write("projects/p/case.jsonl", *lines)
                result = self.sizes()
                self.assertEqual(
                    [row["tokens"] for row in result["sessions"]], [190_002]
                )

    def test_a_type_first_line_longer_than_a_block_is_still_read(self):
        cases = [(4096, 5_000 + extra) for extra in range(0, 4096, 509)]
        cases.append((fallback.SIZE_BLOCK, fallback.SIZE_BLOCK + 3_000))
        for block, length in cases:
            with self.subTest(block=block, length=length):
                self.write(
                    "projects/p/long-type-first.jsonl",
                    claude_turn(1, 1, 100_000),
                    claude_turn(1, 1, 170_000, text="x" * length),
                )
                with mock.patch.object(fallback, "SIZE_BLOCK", block):
                    result = self.sizes()
                self.assertEqual(
                    [row["tokens"] for row in result["sessions"]], [170_002]
                )
                self.assertEqual(result["without_numbers"], 0)

    def test_numbers_inside_a_tool_result_never_count_even_beside_a_type(self):
        usage = json.loads(claude_turn(1, 1, 900_000))["message"]["usage"]
        inner = {"type": "assistant", "message": {"usage": usage}}
        cases = {
            "result before the numbers": {"type": "user", "toolUseResult": inner},
            "result after the numbers": {
                "message": {"usage": usage},
                "type": "assistant",
                "toolUseResult": {"stdout": "done"},
            },
        }
        for name, record in cases.items():
            for block in (4096, fallback.SIZE_BLOCK):
                with self.subTest(case=name, block=block):
                    self.write(
                        "projects/p/tool-result.jsonl",
                        claude_turn(1, 1, 160_000),
                        compact_line(record),
                    )
                    with mock.patch.object(fallback, "SIZE_BLOCK", block):
                        result = self.sizes()
                    self.assertEqual(
                        [row["tokens"] for row in result["sessions"]], [160_002]
                    )

    def test_numbers_quoted_inside_the_requests_own_line_never_count(self):
        usage = json.loads(claude_turn(1, 1, 900_000))["message"]["usage"]
        quoted = {"type": "assistant", "message": {"usage": usage}}
        codex = json.loads(codex_turn(900_000))
        call = {"type": "tool_use", "name": "Write", "input": quoted}
        after = json.loads(claude_turn(1, 1, 160_000))
        after["message"]["content"] = after["message"].pop("content") + [call]
        before = json.loads(claude_turn(1, 1, 160_000))
        before["message"]["content"].append(call)
        beside = {**json.loads(claude_turn(1, 1, 160_000)), "extra": [quoted]}
        only = {"type": "assistant", "message": {"content": [call]}}
        tool = {"type": "mcp_tool_call_end", "arguments": codex}
        cases = {
            "tool input after the numbers": (after,),
            "tool input before the numbers": (before,),
            "beside the message": (beside,),
            "tool input without own numbers": (before, only),
            "Codex tool arguments": (
                json.loads(codex_turn(160_002)),
                {"type": "event_msg", "payload": tool},
            ),
        }
        for name, records in cases.items():
            for block in (512, fallback.SIZE_BLOCK):
                with self.subTest(case=name, block=block):
                    self.write("projects/p/quoted.jsonl", *map(compact_line, records))
                    with mock.patch.object(fallback, "SIZE_BLOCK", block):
                        result = self.sizes()
                    self.assertEqual(
                        [row["tokens"] for row in result["sessions"]], [160_002]
                    )

    def test_command_line_prints_numbers_only_and_explains_bad_input(self):
        self.write(
            "projects/p/one.jsonl", claude_turn(1, 1, 400_000, text="secret-marker")
        )
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main(["sizes", "--hours", "1", str(self.root)])
        printed = json.loads(output.getvalue())
        self.assertEqual(printed["sessions"][0]["tokens"], 400_002)
        self.assertNotIn("secret-marker", output.getvalue())
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main(["sizes", str(self.root)])
        self.assertEqual(json.loads(output.getvalue())["checked"], 1)
        for arguments in (
            ["sizes"],
            ["sizes", "--hours", "soon", str(self.root)],
            ["sizes", "--hours", "-1", str(self.root)],
            ["sizes", "--hours", "1"],
        ):
            with (
                self.subTest(arguments=arguments),
                self.assertRaisesRegex(SystemExit, "Usage|hours"),
            ):
                fallback.main(arguments)


class HandoffPageTests(unittest.TestCase):
    """Save one page, replace it whole and never let it grow."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.draft = self.folder / "draft.md"
        self.page = self.folder / "handoff.md"

    def save(self):
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main(["handoff", str(self.draft), str(self.page)])
        return json.loads(output.getvalue())

    def test_a_page_at_the_limit_replaces_the_old_one_whole(self):
        self.page.write_text("old page\n", encoding="utf-8")
        self.draft.write_text("ü" * 10_000, encoding="utf-8")

        result = self.save()

        self.assertEqual(result["characters"], 10_000)
        self.assertEqual(self.page.read_text(encoding="utf-8"), "ü" * 10_000)
        self.assertEqual(
            {path.name for path in self.folder.iterdir()}, {"draft.md", "handoff.md"}
        )

    def test_a_first_page_is_created(self):
        self.draft.write_text("Open: the title.\n", encoding="utf-8")
        self.save()
        self.assertEqual(self.page.read_bytes(), b"Open: the title.\n")

    def test_a_longer_empty_unreadable_or_missing_page_changes_nothing(self):
        for name, content, message in (
            ("longer", b"a" * 10_001, "10,001 characters.*shorten it"),
            ("empty", b" \n", "is empty"),
            ("not text", b"\xff\xfe\x00", "not UTF-8"),
            ("missing", None, "The new page cannot be opened: No such file"),
        ):
            with self.subTest(page=name):
                self.page.write_text("old page\n", encoding="utf-8")
                self.draft.unlink(missing_ok=True)
                if content is not None:
                    self.draft.write_bytes(content)
                with self.assertRaisesRegex(SystemExit, message):
                    self.save()
                self.assertEqual(self.page.read_bytes().split(), [b"old", b"page"])

    def test_a_long_old_page_is_never_overwritten(self):
        self.page.write_text("a" * 10_001, encoding="utf-8")
        self.draft.write_text("new page\n", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "move it aside first"):
            self.save()
        self.assertEqual(len(self.page.read_text(encoding="utf-8")), 10_001)

    def test_a_file_left_by_a_crash_is_kept_and_blocks_nothing(self):
        waiting = self.folder / "handoff.md.new"
        waiting.write_text("half a page", encoding="utf-8")
        self.draft.write_text("new page\n", encoding="utf-8")
        self.save()
        self.assertEqual(self.page.read_text(encoding="utf-8"), "new page\n")
        self.assertEqual(waiting.read_text(encoding="utf-8"), "half a page")

    def test_swapped_files_destroy_neither(self):
        self.draft.write_text("new page\n", encoding="utf-8")
        for name in ("handoff.md", "Manager-Handoff.md"):
            page = self.folder / name
            page.write_text("old page\n", encoding="utf-8")
            with self.subTest(page=name):
                with self.assertRaisesRegex(SystemExit, "Give the new page first"):
                    fallback.main(["handoff", str(page), str(self.draft)])
                self.assertEqual(page.read_text(encoding="utf-8"), "old page\n")
                self.assertEqual(self.draft.read_text(encoding="utf-8"), "new page\n")

    def test_two_pages_never_replace_each_other(self):
        other = self.folder / "copy" / "handoff.md"
        other.parent.mkdir()
        other.write_text("other page\n", encoding="utf-8")
        self.page.write_text("old page\n", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "under another name"):
            fallback.main(["handoff", str(other), str(self.page)])
        self.assertEqual(self.page.read_text(encoding="utf-8"), "old page\n")

    def test_each_failed_save_names_its_own_cause_and_leaves_nothing_behind(self):
        self.page.write_text("old page\n", encoding="utf-8")
        self.draft.write_text("new page\n", encoding="utf-8")
        full = OSError(errno.ENOSPC, "No space left on device")
        locked = PermissionError(errno.EACCES, "Permission denied")
        for target, error, message in (
            ((Path, "write_text"), full, "cannot be written there: No space left"),
            ((fallback.os, "replace"), locked, "close any program.*Permission denied"),
        ):
            with (
                self.subTest(message=message),
                mock.patch.object(*target, side_effect=error),
                self.assertRaisesRegex(SystemExit, message),
            ):
                self.save()
            self.assertEqual(self.page.read_bytes().split(), [b"old", b"page"])
            self.assertEqual(
                {path.name for path in self.folder.iterdir()},
                {"draft.md", "handoff.md"},
            )

    def test_a_read_only_page_is_named_as_the_cause_and_stays_whole(self):
        self.page.write_text("old page\n", encoding="utf-8")
        self.draft.write_text("new page\n", encoding="utf-8")
        self.page.chmod(0o444)
        # Only Windows refuses to replace a read-only file by itself.
        locked = PermissionError(errno.EACCES, "Permission denied")
        refusal = (
            nullcontext()
            if os.name == "nt"
            else mock.patch.object(fallback.os, "replace", side_effect=locked)
        )
        with (
            refusal,
            self.assertRaisesRegex(SystemExit, "read-only, so make it writable"),
        ):
            self.save()
        self.assertEqual(self.page.read_bytes().split(), [b"old", b"page"])
        self.assertEqual(
            {path.name for path in self.folder.iterdir()}, {"draft.md", "handoff.md"}
        )

    def test_a_missing_folder_is_named_as_the_cause(self):
        self.draft.write_text("new page\n", encoding="utf-8")
        self.page = self.folder / "missing" / "handoff.md"
        with self.assertRaisesRegex(SystemExit, "written there: No such file"):
            self.save()


class SmallSessionRuleTests(unittest.TestCase):
    """Keep sessions small with five ordered questions at the end of each step."""

    @classmethod
    def setUpClass(cls):
        package = ROOT / "goblins"
        look = (package / "fallback.md").read_text(encoding="utf-8")
        cls.rule = look.split("### Keep sessions small\n")[1].split("\n### ")[0]
        cls.look = look
        cls.setup = (package / "setup.md").read_text(encoding="utf-8")
        cls.skill = (package / "SKILL.md").read_text(encoding="utf-8")
        cls.guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")

    def test_five_questions_run_in_order_and_the_first_yes_wins(self):
        questions = re.findall(r"(?m)^\d\. \*\*(\w[\w ]*)\?\*\*", self.rule)
        self.assertEqual(
            questions, ["Continue", "Start fresh", "Hand off", "Subagent", "Compact"]
        )
        for rule in (
            r"end of each step.*never in the middle of a change",
            r"first yes wins",
            r"expected to finish below about 150,000 tokens.*exact conversation",
            r"In the middle of a step.*continue or give the rest to helpers",
            r"Planning through tickets counts as one step",
            r"Only if none of the above fits.*sentence about what must survive",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(self.rule, rf"(?s){rule}")
        self.assertNotIn("Compact at a safe point", self.look)
        self.assertNotIn("Never use `freshContext`", self.look)

    def test_a_fresh_start_saves_everything_first_and_is_checked_after(self):
        for rule in (
            r"First push the branch, where allowed, and update the list",
            r"writes the next step on the list before using `freshContext`",
            r"`freshContext: true`",
            r"refuses it while helpers or commands run.*later turn",
            r"three lines.*open.*compares that with the list",
            r"branch and pull request.*exist as described",
            r"old conversation stays readable in T3",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(self.rule, rf"(?s){rule}")

    def test_the_guide_orders_no_push_that_nobody_allowed(self):
        self.assertIn(
            "First the branch is pushed, where allowed, and the list updated", self.guide
        )

    def test_automatic_fresh_starts_stay_private(self):
        for name, text in (("rule", self.rule), ("guide", self.guide)):
            with self.subTest(source=name):
                fresh = text.split("**Start fresh", 1)[1].split("**Hand off", 1)[0]
                self.assertRegex(fresh, r"privately .*three lines")
                self.assertRegex(
                    fresh, r"(?i)never shows?, counts? or numbers? automatic fresh starts"
                )

    def test_handoffs_and_helpers_use_the_companions_within_the_project(self):
        for rule in (
            r"`handoff`.*goal, state, evidence, blockers.*next action",
            r"never a transcript",
            r"rule itself is the permission for a handoff within the same project",
            r"`ask-matt`",
            r"new task gets a new helper with a handoff, so",
            r"reason behind each decision",
            r"never a temporary folder, so",
            r"permission for a handoff within the same project, so",
            r"briefed with the same parts.*reports back",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(self.rule, rf"(?s){rule}")
        self.assertRegex(
            self.skill,
            r"end of each step.*\[Live threads\]|\[Live threads\].*end of each step",
        )

    def test_side_tasks_go_to_helpers_so_handoffs_stay_for_work_leaving(self):
        small = self.guide.split("## Keep sessions small\n")[1].split("\n## ")[0]
        reason = (
            r"side task goes to a helper under question 4, so handoffs stay for "
            r"work leaving the account, machine or project"
        )
        for name, text in (("rule", self.rule), ("GUIDE", small)):
            with self.subTest(text=name):
                self.assertRegex(text, reason)

    def test_helpers_belong_to_the_subagent_question_alone(self):
        questions = dict(re.findall(r"(?m)^\d\. \*\*(\w[\w ]*)\?\*\* (.*)$", self.rule))
        self.assertEqual(
            questions["Hand off"],
            "The work goes to another account, machine or project.",
        )
        self.assertNotIn("helper", questions["Hand off"])

    def test_handoff_companion_dates_points_and_suggests(self):
        handoff = (ROOT / "companions/pocock/handoff/SKILL.md").read_text(
            encoding="utf-8"
        )
        for rule in (
            r"date and time",
            r"reason behind each decision",
            r"(?i)link.*specifications, plans, issues.*commits.*instead of repeating",
            r"(?i)skills.*next session",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(handoff, rf"(?s){rule}")

    def test_upstream_links_use_the_companions_pin(self):
        pins = set()
        for path in (ROOT / "GUIDE.md", *(ROOT / "companions").rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            pins.update(re.findall(r"mattpocock/skills/(?:tree|blob)/(\w+)", text))
        self.assertEqual(pins, {"665a2d04a818b88e57e5f535f958794134857c25"})

    def test_the_size_check_runs_at_the_end_of_a_step_and_reads_numbers_only(self):
        self.assertRegex(self.rule, r'fallback\.py" sizes')
        self.assertRegex(self.rule, r"(?s)token numbers.*never.*message text")
        self.assertRegex(self.rule, r"(?s)above 150,000")

    def test_setup_offers_the_safety_net_and_hook_only_with_a_yes(self):
        net = self.setup.split("### Keep sessions small\n")[1].split("\n### ")[0]
        for rule in (
            r"`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`",
            r"\*\*Auto-compact after\*\*",
            r"read the size.*before and after|measure",
            r"Codex",
            r"`SessionStart`.*`compact`",
            r"(?i)never install the hook silently",
            r"only for a 1,000,000-token window.*smaller window, offer nothing",
            r"last resort for sessions the five questions missed, not the defence",
            r"defence is ending steps below about 150,000 tokens",
            r"`\.claude/settings\.local\.json`.*each project.*own list",
            r"If Git does not ignore it.*`\.git/info/exclude`.*owner's yes.*otherwise",
            r"otherwise do not install the hook",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(net, rf"(?s){rule}")
        self.assertNotRegex(net, r"103,000|258,400")
        self.assertRegex(self.setup, r"\[sessions small\]\(#keep-sessions-small\)")

    def test_guide_explains_small_sessions_in_the_release_notes(self):
        notes = self.guide.split("## Release notes\n")[1].split("**0.2.6**")[0]
        self.assertRegex(notes, r"(?s)\(#keep-sessions-small\).*five questions")
        self.assertIn("## Keep sessions small\n", self.guide)
        small = self.guide.split("## Keep sessions small\n")[1].split("\n## ")[0]
        for rule in (
            r"next step is expected to finish below about 150,000 tokens",
            r"In the middle of a step.*continue or give the rest to helpers",
            r"branch and pull request.*exist",
            r"Hand off\*\* to another account, machine or project",
            r"dictionary-of-ai-coding/blob/8a56b8a\w*/dictionary/Clearing\.md",
            r"Use a helper\*\*.*briefed like a handoff.*reports back to the manager",
            r"earlier.*only for a 1,000,000-token window.*last resort",
            r"smaller window.*nothing",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(small, rf"(?s){rule}")


if __name__ == "__main__":
    unittest.main()
