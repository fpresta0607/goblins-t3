"""Read limits without contacting any provider and check the replay fixtures."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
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
            (
                "extra limit",
                usage().replace("\\n\\nWhat's", "\\nPool: 100%\\n\\nWhat's"),
            ),
        ):
            with self.subTest(name=name):
                self.assertNotEqual(report, usage())
                self.replies["claude"] = report
                self.assertEqual(self.read(ALPHA)["alpha"]["status"], "unknown")

    def test_reset_times_without_a_year_stay_close_to_now(self):
        for now, text, expected in (
            ("2030-01-02T04:07", "Jan 7, 2pm", "2030-01-07T14:00"),
            ("2030-12-30T04:07", "Jan 3, 9am", "2031-01-03T09:00"),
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
        self.assertEqual(json.loads(output.getvalue()), {"alpha": {}})
        for arguments in ([], ["limits"], ["plan", str(approved)]):
            with (
                self.subTest(arguments=arguments),
                self.assertRaisesRegex(SystemExit, "Usage"),
            ):
                fallback.main(arguments)

    def test_unreadable_lists_say_what_is_wrong_without_their_contents(self):
        path = self.home / "private-list.json"
        for name, content, message in (
            ("missing", None, "is missing"),
            (
                "invalid",
                b'{\n"move": "empty",\n"private"\n}',
                r"not valid JSON.*line 4",
            ),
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
        self.assertEqual(list(json.loads(output.getvalue())), ["alpha"])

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

    def test_documented_example_is_accepted(self):
        setup = (ROOT / "goblins/setup.md").read_text("utf-8")
        example = json.loads(setup.split("```json\n")[1].split("```")[0])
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


if __name__ == "__main__":
    unittest.main()
