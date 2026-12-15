"""Offline only. Provider input cannot certify its own delivery history."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import release
from hooks.manager_stop import stop_decision

PENDING = "[goblins:manager:pending:ready]"
STOP = {
    "hook_event_name": "Stop",
    "session_id": "fixture-manager",
    "stop_hook_active": False,
    "last_assistant_message": PENDING,
}
TURN_FIELDS = {"claude-code": "prompt_id", "codex": "turn_id"}


class ManagerStopTests(unittest.TestCase):
    def evaluate(self, provider, event, **overrides):
        evidence = {
            "provider": provider,
            "manager_session": "fixture-manager",
            "current_turn": "fixture-turn",
            "pending_reason": "ready",
            "send_attempts": [],
        }
        return stop_decision(event, **{**evidence, **overrides})

    def test_no_installed_hook_or_command_can_block_from_a_marker(self):
        self.assertFalse(any(path.startswith("hooks/") for path in release.FILES))
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(ROOT / "hooks/manager_stop.py"),
                "--manager-session",
                "fixture-manager",
            ],
            input='{"hook_event_name":"Stop","session_id":"fixture-manager",'
            '"stop_hook_active":false,"last_assistant_message":"' + PENDING + '"}',
            text=True,
            env={},
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_only_a_confirmed_unsent_report_can_prompt_once(self):
        reasons = set()
        for provider, field in TURN_FIELDS.items():
            for outcome in ("owner-action", "ready", "blocked"):
                with self.subTest(provider=provider, outcome=outcome):
                    event = {
                        **STOP,
                        field: "fixture-turn",
                        "last_assistant_message": f"Summary\r\n[goblins:manager:pending:{outcome}]\r\n",
                    }
                    result = self.evaluate(provider, event, pending_reason=outcome)
                    self.assertEqual(set(result), {"decision", "reason"})
                    self.assertEqual(result["decision"], "block")
                    self.assertIn("queued", result["reason"])
                    self.assertNotIn("fixture", result["reason"])
                    reasons.add(result["reason"])
                    self.assertEqual(
                        self.evaluate(
                            provider,
                            {**event, "stop_hook_active": True},
                            pending_reason=outcome,
                        ),
                        {},
                    )
        self.assertEqual(len(reasons), 1)

    def test_any_attempt_or_incomplete_history_overrides_a_stale_marker(self):
        for provider, field in TURN_FIELDS.items():
            event = {**STOP, field: "fixture-turn"}
            for delivery in (
                "started",
                "steered",
                "restarted",
                "queued",
                "failed",
                None,
            ):
                with self.subTest(provider=provider, delivery=delivery):
                    receipt = {"delivery": delivery, "threadId": "fixture-inbox"}
                    self.assertEqual(
                        self.evaluate(provider, event, send_attempts=[receipt]), {}
                    )
            for history in (None, [{}], False, "", {}):
                self.assertEqual(
                    self.evaluate(provider, event, send_attempts=history), {}
                )
            self.assertEqual(
                self.evaluate(provider, event, pending_reason="blocked"), {}
            )
            self.assertEqual(stop_decision({**event, "send_attempts": []}), {})

    def test_unverified_provider_turn_session_or_worker_never_blocks(self):
        for provider, field in TURN_FIELDS.items():
            event = {**STOP, field: "fixture-turn"}
            self.assertEqual(self.evaluate(provider, STOP), {})
            self.assertEqual(self.evaluate("other", event), {})
            for changes in (
                {"session_id": "fixture-worker"},
                {field: "previous-turn"},
                {"agent_id": "fixture-child"},
                {"agent_type": "worker"},
                {"hook_event_name": "SubagentStop"},
                {"hook_event_name": "StopFailure"},
                {"hook_event_name": "Interrupt"},
                {"stop_hook_active": 0},
                {"stop_hook_active": "false"},
            ):
                with self.subTest(provider=provider, changes=changes):
                    self.assertEqual(self.evaluate(provider, {**event, **changes}), {})
            for key in event:
                self.assertEqual(
                    self.evaluate(
                        provider, {k: v for k, v in event.items() if k != key}
                    ),
                    {},
                )
            for bad in (None, [], {}, "", 1):
                self.assertEqual(self.evaluate(provider, bad), {})

    def test_only_an_exact_pending_final_line_counts(self):
        for message in (
            None,
            [],
            "",
            "Manager blocked. Ready for owner action.",
            "[goblins:worker:pending:ready]",
            "[goblins:manager:pending:routine]",
            "[goblins:manager:delivered:ready]",
            "[goblins:manager:queued:blocked]",
            f"{PENDING}\n[goblins:manager:queued:ready]",
            f"Example {PENDING}",
            f"{PENDING} ",
            f"{PENDING}\nMore text",
        ):
            with self.subTest(message=message):
                event = {
                    **STOP,
                    "turn_id": "fixture-turn",
                    "last_assistant_message": message,
                }
                self.assertEqual(self.evaluate("codex", event), {})
