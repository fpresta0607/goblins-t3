"""Replay usage-limit outages and read limits without contacting any provider."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback
from goblins.fallback import plan

NOW = datetime(2030, 1, 2, 4, 7, tzinfo=timezone.utc)
ALPHA = {"instance": "alpha", "model": "model-a", "driver": "claude", "home": None}
BRAVO = {"instance": "bravo", "model": "model-b", "driver": "codex", "home": None}
CHARLIE = {
    "instance": "charlie",
    "model": "model-a",
    "driver": "claude",
    "home": "~/charlie",
    "last_resort": True,
}
CHECKER = {"instance": "delta", "model": "model-a", "may_move": True}
APPROVED = {"entries": [ALPHA, BRAVO, CHARLIE], "checker": CHECKER}
EARLY = {**APPROVED, "move": "early"}
TITLE = "Usage limit reached"


def iso(hours=0, minutes=0):
    return (NOW + timedelta(hours=hours, minutes=minutes)).isoformat()


def failure(resets_at=iso(5), text="You've hit your usage limit.", title=TITLE):
    return {"title": title, "text": text, "resets_at": resets_at}


def run(instance="bravo", status="failed", number=1, **details):
    if status == "failed":
        details.setdefault("failure", failure())
    return {
        "id": f"run-{number}",
        "instance": instance,
        "status": status,
        "started_at": iso(),
        **details,
    }


def thread(*runs, role="manager", instance=None, name="thread", **details):
    runs = runs or (run(),)
    return {
        "id": name,
        "role": role,
        "instance": instance or runs[0]["instance"],
        "runs": list(runs),
        **details,
    }


def providers(**states):
    """Every listed instance is usable with unknown limits unless stated."""
    readings = {}
    for name in ("alpha", "bravo", "charlie"):
        status = states.get(name, "unknown")
        readings[name] = {"ready": status != "disabled"}
        readings[name]["status"] = "unknown" if status == "disabled" else status
    return readings


def decide(*threads, approved=APPROVED, role="checker", now=NOW, **details):
    details.setdefault("providers", providers())
    return plan(
        approved,
        {"now": now.isoformat(), "role": role, "threads": list(threads), **details},
    )


def action(*threads, **details):
    return decide(*threads, **details)["actions"][0]


class PlanTests(unittest.TestCase):
    def assert_action(self, result, name, target=None):
        self.assertEqual(result["action"], name, result["reason"])
        self.assertEqual(result.get("to", {}).get("instance"), target)

    def test_failed_thread_moves_once_then_only_continues(self):
        self.assert_action(action(thread()), "switch", "alpha")
        # A lost reply after the switch leaves the failed run as the latest one.
        switched = action(thread(instance="alpha"))
        self.assert_action(switched, "continue", "alpha")
        self.assertEqual(switched["request_id"], "fallback:run-1")
        started = thread(run("alpha", "running", 2), run())
        self.assert_action(action(started), "leave")

    def test_other_failures_never_switch(self):
        for name, details in (
            ("sign-in", failure(None, "Sign in again.", "Provider error")),
            ("crash", failure(iso(5), "Usage limit unknown.", "Provider error")),
            ("short limit", failure(iso(minutes=4))),
            ("request rate", failure(iso(2), "Claude API rate limit reached.")),
            ("no evidence", failure(None, "Try again later.")),
        ):
            with self.subTest(name=name):
                self.assert_action(action(thread(run(failure=details))), "leave")

    def test_unknown_reset_stays_out_until_a_reading_shows_room(self):
        limited = thread(run(failure=failure(None)))
        self.assert_action(action(limited), "switch", "alpha")
        available = providers(bravo="available")
        self.assert_action(action(limited, providers=available), "continue", "bravo")

    def test_known_reset_wins_over_a_reading_that_cannot_see_every_limit(self):
        available = providers(bravo="available")
        self.assert_action(action(thread(), providers=available), "switch", "alpha")

    def test_reset_resumes_on_the_same_provider(self):
        later = NOW + timedelta(hours=6)
        self.assert_action(action(thread(), now=later), "continue", "bravo")
        still_out = providers(bravo="out")
        self.assert_action(
            action(thread(), now=later, providers=still_out), "switch", "alpha"
        )

    def test_targets_must_be_listed_enabled_and_signed_in(self):
        for name, states in (
            ("disabled", providers(alpha="disabled")),
            ("not checked", {}),
        ):
            with self.subTest(name=name):
                held = decide(thread(), providers=states)
                self.assert_action(held["actions"][0], "hold")
                self.assertEqual(held["notices"][0]["kind"], "unverified")
        self.assert_action(action(thread(run("unlisted"))), "hold")
        self.assert_action(action(thread(instance="unlisted")), "hold")

    def test_no_approved_list_keeps_the_hold(self):
        for approved in ({}, {"entries": []}):
            with self.subTest(approved=approved):
                result = decide(thread(), approved=approved)
                self.assert_action(result["actions"][0], "hold")
                self.assertIsNone(result["start_on"])
                self.assertEqual([n["kind"] for n in result["notices"]], ["no-list"])

    def test_pins_and_owner_questions_are_kept(self):
        for field in ("pinned_provider", "needs_owner"):
            with self.subTest(field=field):
                self.assert_action(action(thread(**{field: True})), "hold")

    def test_idle_thread_stays_until_a_message_is_due(self):
        finished = run(status="completed", number=2)
        due = thread(finished, message_due=True)
        for name, evidence, approved, expected, target in (
            ("out", providers(bravo="out"), APPROVED, "switch", "alpha"),
            (
                "low",
                providers(bravo="low", alpha="available"),
                APPROVED,
                "send",
                "bravo",
            ),
            (
                "early",
                providers(bravo="low", alpha="available"),
                EARLY,
                "switch",
                "alpha",
            ),
            ("unknown", providers(), APPROVED, "send", "bravo"),
        ):
            with self.subTest(case=name):
                self.assert_action(
                    action(thread(finished), providers=evidence, approved=approved),
                    "leave",
                )
                self.assert_action(
                    action(due, providers=evidence, approved=approved), expected, target
                )

    def test_early_moves_never_guess_or_spend_the_last_resort(self):
        due = thread(run(status="completed"), message_due=True)
        for alpha in ("unknown", "low", "out", "disabled"):
            with self.subTest(alpha=alpha):
                states = providers(bravo="low", alpha=alpha, charlie="available")
                self.assert_action(
                    action(due, providers=states, approved=EARLY), "send", "bravo"
                )

    def test_last_resort_needs_every_earlier_entry_confirmed_out(self):
        for alpha, expected, target in (
            ("out", "switch", "charlie"),
            ("unknown", "switch", "alpha"),
            ("low", "switch", "alpha"),
            ("disabled", "hold", None),
        ):
            with self.subTest(alpha=alpha):
                states = providers(alpha=alpha, charlie="available")
                self.assert_action(action(thread(), providers=states), expected, target)

    def test_same_provider_type_has_separate_limits(self):
        limited = thread(run("alpha"))
        states = providers(bravo="out", charlie="available")
        self.assert_action(action(limited, providers=states), "switch", "charlie")

    def test_last_resort_is_left_once_an_earlier_entry_is_verified(self):
        resting = thread(run("charlie", "completed"), message_due=True)
        for alpha, expected, target in (
            ("available", "switch", "alpha"),
            ("unknown", "send", "charlie"),
            ("low", "send", "charlie"),
            ("out", "send", "charlie"),
        ):
            with self.subTest(alpha=alpha):
                self.assert_action(
                    action(resting, providers=providers(alpha=alpha)),
                    expected,
                    target,
                )
        working = thread(run("charlie", "running"))
        states = providers(alpha="available")
        self.assert_action(action(working, providers=states), "leave")
        # Moving between the regular entries is not undone.
        moved = thread(run("bravo", "completed"), message_due=True)
        self.assert_action(action(moved, providers=states), "send", "bravo")

    def test_new_work_starts_at_the_top_of_the_list(self):
        low = providers(alpha="low", bravo="available")
        self.assertEqual(
            decide(providers=low, approved=EARLY)["start_on"]["instance"], "bravo"
        )
        for states, expected in (
            (providers(), "alpha"),
            (low, "alpha"),
            (providers(alpha="out"), "bravo"),
            (providers(alpha="out", bravo="out"), "charlie"),
            (providers(alpha="out", bravo="disabled"), None),
            (providers(alpha="out", bravo="out", charlie="out"), None),
        ):
            with self.subTest(expected=expected, states=states):
                start = decide(providers=states)["start_on"]
                self.assertEqual(start and start["instance"], expected)

    def test_paused_turn_is_interrupted_before_the_switch(self):
        paused = {"resets_at": iso(3)}
        active = thread(run("alpha", "running", paused=paused))
        self.assert_action(action(active), "interrupt", "bravo")
        stopped = run("alpha", "interrupted", paused=paused, stopped_for_fallback=True)
        self.assert_action(action(thread(stopped)), "switch", "bravo")
        by_owner = run("alpha", "interrupted", paused=paused)
        self.assert_action(action(thread(by_owner)), "leave")
        short = thread(run("alpha", "running", paused={"resets_at": iso(minutes=5)}))
        self.assert_action(action(short), "leave")
        everything_out = providers(bravo="out", charlie="out")
        self.assert_action(action(active, providers=everything_out), "hold")

    def test_replaced_thread_is_settled_and_never_continued(self):
        self.assert_action(action(thread(replaced=True)), "settle")
        self.assert_action(action(thread(replaced=True, settled=True)), "leave")
        working = thread(run(status="running"), replaced=True)
        self.assert_action(action(working), "leave")

    def test_each_owner_moves_only_its_own_threads(self):
        roles = ("worker", "manager", "ceo", "checker")
        for owner, scope in (
            ("manager", {"worker"}),
            ("checker", {"manager", "ceo"}),
            ("ceo", {"manager"}),
        ):
            result = decide(
                *(thread(role=role, name=role) for role in roles), role=owner
            )
            moved = {a["thread"] for a in result["actions"] if a["action"] == "switch"}
            with self.subTest(owner=owner):
                self.assertEqual(moved, scope)

    def test_checker_only_reports_without_permission_to_move(self):
        idle = thread(run("alpha", "completed"), finished=True, name="idle")
        for checker in ({**CHECKER, "may_move": False}, {**CHECKER, "may_move": "yes"}):
            approved = {**APPROVED, "checker": checker}
            result = decide(thread(), idle, approved=approved)
            with self.subTest(checker=checker):
                self.assertEqual(
                    [a["action"] for a in result["actions"]], ["report"] * 2
                )
        awake = decide(thread(), approved=approved, role="ceo")
        self.assert_action(awake["actions"][0], "switch", "alpha")

    def test_idle_manager_gets_unattended_work_back_once(self):
        lead = thread(run("alpha", "completed"), name="lead")
        listed = [{"item": "Filters", "thread": "lead", "status": "Working"}]
        result = decide(lead, work_list=listed)
        self.assert_action(result["actions"][0], "return", "alpha")
        self.assertEqual(result["actions"][0]["work"], ["lead"])
        done = decide({**lead, "returned": True}, work_list=listed)
        self.assert_action(done["actions"][0], "leave")
        self.assertEqual(done["work_list"][0]["status"], "Waiting")
        moved = decide(lead, work_list=listed, providers=providers(alpha="out"))
        self.assert_action(moved["actions"][0], "return", "bravo")
        waiting = [{**listed[0], "status": "Waiting"}]
        self.assert_action(decide(lead, work_list=waiting)["actions"][0], "leave")
        helper = {"role": "worker", "name": "hand", "parent": "lead"}
        busy = thread(run("alpha", "running"), **helper)
        self.assert_action(decide(lead, busy, work_list=listed)["actions"][0], "leave")

    def test_stopped_worker_is_sent_back_through_its_idle_manager(self):
        for status, details in (
            ("failed", {}),
            ("running", {"paused": {"resets_at": iso(3)}}),
        ):
            stopped = run("bravo", status, **details)
            hand = thread(stopped, role="worker", name="hand", parent="lead")
            for lead, expected in (
                (thread(run("alpha", "completed"), name="lead"), "return"),
                (thread(run("alpha", "running"), name="lead"), "leave"),
                (thread(name="lead"), "switch"),
            ):
                with self.subTest(status=status, expected=expected):
                    lead_action, hand_action = decide(lead, hand)["actions"]
                    self.assertEqual(lead_action["action"], expected)
                    self.assert_action(hand_action, "leave")
                    if expected == "return":
                        self.assertEqual(lead_action["work"], ["hand"])

    def test_only_finished_unpinned_top_level_threads_settle(self):
        done = run("alpha", "completed")
        self.assert_action(action(thread(done, finished=True)), "settle")
        for name, subject, role in (
            ("not finished", thread(done), "checker"),
            ("pinned", thread(done, finished=True, pinned=True), "checker"),
            ("ceo", thread(done, finished=True, role="ceo"), "checker"),
            ("worker", thread(done, finished=True, role="worker"), "manager"),
            ("running", thread(run("alpha", "running"), finished=True), "checker"),
            (
                "failed",
                thread(
                    run(failure=failure(None, "x", "Provider error")), finished=True
                ),
                "checker",
            ),
        ):
            with self.subTest(name=name):
                self.assert_action(action(subject, role=role), "leave")
        # A failed thread is never finished. It is recovered unless replaced.
        self.assert_action(action(thread(finished=True)), "switch", "alpha")

    def test_checker_leaves_managers_to_an_awake_global_ceo(self):
        lead = thread(name="lead")
        for ceo, expected in (
            (run("alpha", "running"), "leave"),
            (run("alpha", "running", paused={"resets_at": iso(3)}), "switch"),
            (run("alpha", "completed"), "switch"),
            (run("bravo"), "switch"),
        ):
            with self.subTest(status=ceo["status"], expected=expected):
                threads = (lead, thread(ceo, role="ceo", name="ceo"))
                providers_ready = providers(charlie="available", bravo="out")
                self.assertEqual(
                    decide(*threads, providers=providers_ready)["actions"][0]["action"],
                    expected,
                )
                if expected == "leave":
                    awake = decide(*threads, role="ceo")["actions"][0]
                    self.assert_action(awake, "switch", "alpha")

    def test_global_ceo_reports_a_stopped_checker_without_moving_it(self):
        signed_out = failure(None, "Sign in again.", "Provider error")
        late = {"started_at": iso(-1)}
        done = run("delta", "completed")
        for name, subject, expected in (
            ("limit", thread(run("delta"), role="checker"), "report"),
            (
                "error",
                thread(run("delta", failure=signed_out), role="checker"),
                "report",
            ),
            ("off", thread(done, role="checker", enabled=False), "report"),
            ("silent", thread({**done, **late}, role="checker"), "report"),
            (
                "stuck",
                thread(run("delta", "running", **late), role="checker"),
                "report",
            ),
            ("fine", thread(done, role="checker"), "leave"),
        ):
            with self.subTest(case=name):
                result = decide(subject, role="ceo")
                self.assert_action(result["actions"][0], expected)
                kinds = [note["kind"] for note in result["notices"]]
                self.assertEqual(kinds, ["checker-down"] * (expected == "report"))
                again = decide(subject, role="ceo", reported=result["notices"])
                self.assertEqual(again["notices"], [])

    def test_missing_or_shared_checker_account_is_flagged_before_any_failure(self):
        ceo = thread(run("alpha", "completed"), role="ceo", name="ceo")
        for name, checker, kinds in (
            ("own account", CHECKER, []),
            ("last resort", {**CHECKER, "instance": "charlie"}, []),
            ("not chosen", None, ["uncovered"]),
            ("with managers", {**CHECKER, "instance": "bravo"}, ["uncovered"]),
            ("with ceo", {**CHECKER, "instance": "alpha"}, ["uncovered"]),
        ):
            with self.subTest(name=name):
                approved = {**APPROVED, "checker": checker}
                result = decide(ceo, approved=approved, role="ceo")
                self.assertEqual([n["kind"] for n in result["notices"]], kinds)
                again = decide(
                    ceo, approved=approved, role="ceo", reported=result["notices"]
                )
                self.assertEqual(again["notices"], [])

    def test_everything_out_is_reported_once_with_every_reset(self):
        states = {
            "alpha": {"ready": True, "status": "out", "resets_at": iso(2)},
            "bravo": {"ready": True, "status": "unknown"},
            "charlie": {"ready": True, "status": "out", "resets_at": None},
        }
        threads = [thread(name=f"lead-{n}") for n in range(3)]
        result = decide(*threads, providers=states)
        self.assertEqual({a["action"] for a in result["actions"]}, {"hold"})
        [notice] = result["notices"]
        self.assertEqual((notice["kind"], notice["until"]), ("out", iso(2)))
        self.assertEqual(
            [(e["instance"], e["state"], e["resets_at"]) for e in notice["entries"]],
            [
                ("alpha", "out", iso(2)),
                ("bravo", "out", iso(5)),
                ("charlie", "out", None),
            ],
        )
        reported = {"kind": "out", "until": notice["until"]}
        repeat = decide(*threads, providers=states, reported=[reported])
        self.assertEqual(repeat["notices"], [])
        reported["until"] = iso(minutes=-1)
        expired = decide(*threads, providers=states, reported=[reported])
        self.assertEqual(expired["notices"], [notice])

    def test_starting_the_last_resort_warns_while_someone_can_still_speak(self):
        states = providers(alpha="out", charlie="available")
        notices = decide(thread(), providers=states)["notices"]
        self.assertEqual(
            [(n["kind"], n["until"]) for n in notices],
            [("last-resort", iso(5)), ("moved:bravo", iso(5))],
        )

    def low(self, left, name="bravo", **states):
        readings = providers(**{name: "low", **states})
        readings[name].update(left_percent=left, resets_at=iso(9))
        return readings

    def test_low_account_tells_each_running_thread_once_per_threshold(self):
        working = thread(run(status="running"))
        for left, threshold in ((10, 10), (6, 10), (5, 5), (2, 5)):
            with self.subTest(left=left):
                states = self.low(left, alpha="available")
                result = decide(working, providers=states)
                warned = result["actions"][0]
                self.assert_action(warned, "save")
                self.assertEqual(
                    (warned["threshold"], warned["stop_early"]), (threshold, False)
                )
                self.assertEqual([n["kind"] for n in result["notices"]], ["low:bravo"])
                told = {"instance": "bravo", "threshold": threshold}
                self.assert_action(
                    action({**working, "told": told}, providers=states), "leave"
                )
        states = self.low(4, alpha="available")
        told = {"instance": "bravo", "threshold": 10}
        self.assert_action(action({**working, "told": told}, providers=states), "save")
        early = action(working, providers=states, approved=EARLY)
        self.assertTrue(early["stop_early"])
        self.assert_action(
            action(working, providers=self.low(11, alpha="available")), "leave"
        )

    def test_last_account_pauses_at_ten_percent_and_starts_nothing(self):
        states = self.low(10, alpha="out", charlie="out")
        working = thread(run(status="running"))
        told = {"instance": "bravo", "threshold": 10}
        result = decide({**working, "told": told}, providers=states)
        self.assert_action(result["actions"][0], "pause")
        self.assertIsNone(result["start_on"])
        self.assertIn("paused", [n["kind"] for n in result["notices"]])
        paused = {**working, "told": {**told, "pause": True}}
        self.assert_action(action(paused, providers=states), "leave")
        due = thread(run(status="completed"), message_due=True)
        self.assert_action(action(due, providers=states), "hold")
        self.assert_action(action(thread(run("alpha")), providers=states), "hold")
        for alpha in ("unknown", "available", "low"):
            with self.subTest(alpha=alpha):
                open_states = self.low(10, alpha=alpha, charlie="out")
                self.assert_action(action(working, providers=open_states), "save")

    def test_invalid_lists_and_states_stop_instead_of_guessing(self):
        for name, approved in (
            ("repeat", {"entries": [ALPHA, ALPHA]}),
            ("order", {"entries": [CHARLIE, ALPHA]}),
            ("no regular", {"entries": [CHARLIE]}),
            ("no model", {"entries": [{"instance": "alpha"}]}),
            ("type", {"entries": "alpha"}),
        ):
            with self.subTest(name=name), self.assertRaises(fallback.FallbackError):
                decide(thread(), approved=approved)
        for broken in (
            {"threads": [{"id": "thread"}]},
            {"role": "stranger"},
            {"now": "yesterday"},
            {"now": "2030-01-02T04:07:00"},
        ):
            with self.subTest(broken=broken), self.assertRaises(fallback.FallbackError):
                plan(
                    APPROVED,
                    {
                        "now": iso(),
                        "role": "checker",
                        "threads": [],
                        "providers": {},
                        **broken,
                    },
                )


class World:
    """Enough of T3 to replay an outage through fresh, memoryless checks."""

    def __init__(self, approved=APPROVED, readable=()):
        self.approved = approved
        self.readable = readable
        self.now = NOW
        self.out = {}
        self.threads = {}
        self.sends = []
        self.notices = []
        self.lose_replies = False
        self.left = {}
        self.work_list = []
        self.warnings = []
        self.returns = []

    def add(self, name, role, instance="bravo", status="running", parent=None):
        self.threads[name] = {
            "id": name,
            "role": role,
            "instance": instance,
            "parent": parent,
            "runs": [],
        }
        self.start(name, status)

    def start(self, name, status="running"):
        subject = self.threads[name]
        instance = subject["instance"]
        details = {}
        if instance in self.out:
            status = "failed"
            details["failure"] = failure(self.out[instance].isoformat())
        subject["runs"].insert(
            0,
            {
                "id": f"{name}:{len(subject['runs']) + 1}",
                "instance": instance,
                "status": status,
                "started_at": self.now.isoformat(),
                **details,
            },
        )
        return status

    def latest(self, name):
        return self.threads[name]["runs"][0]

    def exhaust(self, instance, hours):
        self.out[instance] = self.now + timedelta(hours=hours)
        for subject in self.threads.values():
            current = subject["runs"][0]
            if current["status"] == "running" and current["instance"] == instance:
                current["status"] = "failed"
                current["failure"] = failure(self.out[instance].isoformat())

    def pass_time(self, **duration):
        self.now += timedelta(**duration)
        self.out = {name: end for name, end in self.out.items() if end > self.now}

    def readings(self):
        states = {}
        for entry in self.approved.get("entries", []):
            name = entry["instance"]
            states[name] = {"ready": True, "status": "unknown"}
            if name in self.readable:
                end = self.out.get(name)
                states[name] = {
                    "ready": True,
                    "status": "out" if end else "available",
                    "resets_at": end and end.isoformat(),
                }
            if name in self.left and name not in self.out:
                states[name] = {
                    "ready": True,
                    "status": "low",
                    "left_percent": self.left[name],
                }
        return states

    def act(self, role, owner=None):
        visible = [
            subject
            for subject in self.threads.values()
            if role != "manager" or subject["parent"] == owner
        ]
        state = {
            "now": self.now.isoformat(),
            "role": role,
            "providers": self.readings(),
            "threads": visible,
            "reported": self.notices,
            "work_list": self.work_list,
        }
        seen = {name: self.latest(name)["id"] for name in self.threads}
        sent = len(self.notices)
        result = plan(self.approved, json.loads(json.dumps(state)))
        for step in result["actions"]:
            # The last read before a send shows whether someone else acted first.
            if self.latest(step["thread"])["id"] == seen[step["thread"]]:
                self.apply(step)
        names = {subject["id"] for subject in visible}
        updated = {item["thread"]: item for item in result["work_list"]}
        self.work_list = [
            updated.get(item["thread"], item) if item["thread"] in names else item
            for item in self.work_list
        ]
        if len(self.notices) == sent:
            self.notices.extend(result["notices"])
        return result

    def apply(self, step):
        name = step["thread"]
        subject = self.threads[name]
        if step["action"] == "settle":
            subject["settled"] = True
        elif step["action"] == "interrupt":
            current = subject["runs"][0]
            current.update(status="interrupted", stopped_for_fallback=True)
            self.act_for(step)
        elif step["action"] in {"save", "pause"}:
            is_pause = step["action"] == "pause"
            subject["told"] = {
                "instance": subject["instance"],
                "threshold": step["threshold"],
                "pause": is_pause,
            }
            self.warnings.append((name, step["action"], step["threshold"]))
            if is_pause or step["stop_early"]:
                subject["runs"][0]["status"] = "completed"
        elif step["action"] == "return":
            self.returns.append((name, step["to"]["instance"]))
            subject["instance"] = step["to"]["instance"]
            self.start(name)
            self.act("manager", name)
        elif step["action"] in {"switch", "continue"}:
            if subject["runs"][0]["status"] == "running":
                raise AssertionError("T3 refuses a provider change during a turn")
            subject["instance"] = step["to"]["instance"]
            if self.lose_replies and step["action"] == "switch":
                return
            self.sends.append((name, step.get("request_id"), subject["instance"]))
            if self.start(name) == "running" and subject["role"] == "manager":
                self.act("manager", name)

    def act_for(self, step):
        role = self.threads[step["thread"]]["role"]
        owner = "manager" if role == "worker" else "checker"
        self.act(owner, self.threads[step["thread"]]["parent"])

    def check(self):
        self.pass_time(minutes=15)
        if "checker" in self.threads and self.start("checker") == "running":
            self.act("checker")
            self.latest("checker")["status"] = "completed"

    def wake_ceo(self):
        if self.start("ceo") == "running":
            self.act("ceo")
            self.latest("ceo")["status"] = "completed"


class ReplayTests(unittest.TestCase):
    WORK = ("lead-1", "lead-2", "hand-1", "hand-2", "hand-3")

    def overnight(self, checker="delta", **details):
        world = World(**details)
        world.add("checker", "checker", checker, status="completed")
        world.add("ceo", "ceo", "alpha", status="completed")
        world.add("lead-1", "manager")
        world.add("lead-2", "manager")
        world.add("hand-1", "worker", parent="lead-1")
        world.add("hand-2", "worker", parent="lead-1")
        world.add("hand-3", "worker", parent="lead-2")
        return world

    def assert_working_on(self, world, instance):
        for name in self.WORK:
            with self.subTest(thread=name):
                self.assertEqual(world.latest(name)["status"], "running")
                self.assertEqual(world.latest(name)["instance"], instance)

    def sent(self, world):
        return sorted(name for name, _, _ in world.sends)

    def kinds(self, world):
        return [note["kind"] for note in world.notices]

    def test_everything_recovers_within_one_check_and_moves_once(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.check()
        self.assert_working_on(world, "alpha")
        self.assertEqual(self.sent(world), sorted(self.WORK))
        requests = [request for _, request, _ in world.sends]
        self.assertEqual(len(set(requests)), len(requests))
        before = list(world.sends)
        for _ in range(4):
            world.check()
        self.assertEqual(world.sends, before)
        self.assertEqual(self.kinds(world), ["moved:bravo"])

    def test_lost_reply_after_the_switch_does_not_send_twice(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.lose_replies = True
        world.check()
        self.assertEqual(world.threads["lead-1"]["instance"], "alpha")
        self.assertEqual(world.sends, [])
        world.lose_replies = False
        world.check()
        world.check()
        self.assert_working_on(world, "alpha")
        self.assertEqual(self.sent(world), sorted(self.WORK))

    def test_accepted_message_with_a_lost_reply_is_not_repeated(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.threads["lead-1"]["instance"] = "alpha"
        world.start("lead-1")
        world.check()
        self.assertNotIn("lead-1", self.sent(world))

    def test_global_ceo_and_the_checker_never_both_move_a_manager(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.start("ceo")
        world.check()
        self.assertEqual(world.sends, [])
        world.act("ceo")
        world.check()
        self.assert_working_on(world, "alpha")
        self.assertEqual(self.sent(world), sorted(self.WORK))

    def test_second_outage_holds_without_a_last_resort(self):
        approved = {"entries": [ALPHA, BRAVO], "checker": CHECKER}
        world = self.overnight(approved=approved)
        world.exhaust("bravo", 6)
        world.check()
        before = list(world.sends)
        world.exhaust("alpha", 3)
        world.check()
        world.check()
        self.assertEqual(world.sends, before)
        self.assertEqual({world.latest(n)["status"] for n in self.WORK}, {"failed"})
        self.assertEqual(self.kinds(world), ["moved:bravo", "out"])

    def test_separate_checker_survives_both_outages_and_reports_the_third(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.check()
        self.assert_working_on(world, "alpha")
        world.latest("ceo")["status"] = "running"
        world.exhaust("alpha", 4)
        world.check()
        self.assert_working_on(world, "charlie")
        self.assertEqual(world.latest("ceo")["instance"], "charlie")
        moves = [name for name, _, target in world.sends if target == "charlie"]
        self.assertCountEqual(moves, [*self.WORK, "ceo"])
        so_far = ["moved:bravo", "last-resort", "moved:alpha"]
        self.assertEqual(self.kinds(world), so_far)
        world.exhaust("charlie", 2)
        before = list(world.sends)
        for _ in range(3):
            world.check()
        self.assertEqual(world.sends, before)
        self.assertEqual(self.kinds(world), [*so_far, "out"])
        resets = {e["instance"]: e["resets_at"] for e in world.notices[-1]["entries"]}
        self.assertEqual(
            resets, {name: end.isoformat() for name, end in world.out.items()}
        )

    def test_checker_outage_disturbs_nothing_and_is_reported_once(self):
        world = self.overnight()
        world.exhaust("delta", 6)
        for _ in range(3):
            world.check()
            world.wake_ceo()
        self.assertEqual(world.sends, [])
        self.assert_working_on(world, "bravo")
        self.assertEqual(world.threads["checker"]["instance"], "delta")
        self.assertEqual(self.kinds(world), ["checker-down"])

    def test_checker_sharing_the_failing_account_is_flagged_first(self):
        shared = {**APPROVED, "checker": {**CHECKER, "instance": "bravo"}}
        world = self.overnight(checker="bravo", approved=shared)
        world.wake_ceo()
        self.assertEqual(self.kinds(world), ["uncovered"])
        world.exhaust("bravo", 6)
        world.check()
        self.assertEqual(world.sends, [])
        world.wake_ceo()
        self.assert_working_on(world, "alpha")
        self.assertEqual(self.sent(world), sorted(self.WORK))

    def test_last_resort_returns_once_without_bouncing(self):
        world = self.overnight(readable=("alpha", "bravo"))
        world.exhaust("bravo", 6)
        world.check()
        world.exhaust("alpha", 4)
        world.check()
        self.assert_working_on(world, "charlie")
        world.pass_time(hours=5)
        world.check()
        self.assert_working_on(world, "charlie")
        lead = world.threads["lead-1"]
        world.latest("lead-1")["status"] = "completed"
        world.check()
        self.assertEqual(lead["instance"], "charlie")
        lead["message_due"] = True
        world.act("ceo")
        lead["message_due"] = False
        self.assertEqual(world.latest("lead-1")["instance"], "alpha")
        world.latest("lead-1")["status"] = "completed"
        before = [entry for entry in world.sends if entry[0] == "lead-1"]
        for _ in range(4):
            world.check()
        self.assertEqual(
            [entry for entry in world.sends if entry[0] == "lead-1"], before
        )

    def listed(self, world):
        world.work_list = [
            {"item": name, "thread": name, "status": "Working"} for name in self.WORK
        ]

    def test_low_account_saves_then_moves_only_when_it_is_empty(self):
        world = self.overnight()
        self.listed(world)
        for left in (9, 8, 4, 3):
            world.left["bravo"] = left
            world.check()
        self.assertEqual(world.sends + world.returns, [])
        self.assertCountEqual(
            world.warnings,
            [(name, "save", limit) for name in self.WORK for limit in (10, 5)],
        )
        world.exhaust("bravo", 6)
        world.check()
        self.assert_working_on(world, "alpha")
        self.assertEqual(self.sent(world), sorted(self.WORK))
        self.assertEqual(self.kinds(world), ["low:bravo", "moved:bravo"])

    def test_early_setting_moves_at_the_next_safe_point(self):
        world = self.overnight(approved=EARLY, readable=("alpha", "bravo"))
        self.listed(world)
        world.left["bravo"] = 9
        world.check()
        self.assertEqual(world.latest("lead-1")["status"], "completed")
        world.check()
        self.assert_working_on(world, "alpha")
        self.assertCountEqual(world.returns, [(name, "alpha") for name in self.WORK])

    def test_last_account_pauses_cleanly_and_resumes_once_after_the_reset(self):
        approved = {
            "entries": [ALPHA, BRAVO],
            "checker": {**CHECKER, "instance": "alpha"},
        }
        world = self.overnight("alpha", approved=approved, readable=("alpha", "bravo"))
        self.listed(world)
        world.exhaust("bravo", 6)
        world.check()
        self.assert_working_on(world, "alpha")
        world.left["alpha"] = 10
        for _ in range(3):
            world.check()
        self.assertCountEqual(
            world.warnings, [(name, "pause", 10) for name in self.WORK]
        )
        self.assertEqual({i["status"] for i in world.work_list}, {"Waiting"})
        self.assertTrue(all(item["paused"] for item in world.work_list))
        self.assertEqual(world.returns, [])
        world.pass_time(hours=6)
        # T3 or the owner already woke one thread.
        world.threads["lead-2"]["instance"] = "bravo"
        world.start("lead-2")
        for _ in range(3):
            world.check()
        self.assertEqual(
            [name for name, _ in world.returns if name.startswith("lead")], ["lead-1"]
        )
        self.assertEqual(len(world.threads["lead-2"]["runs"]), 3)
        self.assertEqual(world.latest("hand-1")["status"], "running")
        self.assertNotIn("paused", world.work_list[0])
        self.assertIn("running-again", self.kinds(world))
        self.assertEqual(self.kinds(world).count("paused"), 1)

    def test_idle_managers_stay_and_only_the_messaged_one_moves(self):
        world = World(readable=("alpha", "bravo"))
        for number in range(4):
            world.add(f"idle-{number}", "manager", status="completed")
        world.exhaust("bravo", 6)
        world.act("checker")
        self.assertEqual(world.sends, [])
        world.threads["idle-2"]["message_due"] = True
        world.act("ceo")
        self.assertEqual(self.sent(world), ["idle-2"])
        self.assertEqual(world.latest("idle-2")["instance"], "alpha")
        for number in (0, 1, 3):
            self.assertEqual(world.threads[f"idle-{number}"]["instance"], "bravo")

    def test_replaced_worker_is_settled_so_the_reset_cannot_wake_it(self):
        world = self.overnight()
        world.exhaust("bravo", 6)
        world.threads["hand-1"]["replaced"] = True
        world.check()
        self.assertTrue(world.threads["hand-1"].get("settled"))
        self.assertNotIn("hand-1", self.sent(world))
        world.pass_time(hours=7)
        world.check()
        self.assertNotIn("hand-1", self.sent(world))

    def test_paused_claude_turns_are_stopped_switched_and_continued_once(self):
        world = World()
        world.add("lead-1", "manager", "alpha")
        world.add("hand-1", "worker", "alpha", parent="lead-1")
        world.out["alpha"] = world.now + timedelta(hours=3)
        for name in ("lead-1", "hand-1"):
            world.latest(name)["paused"] = {"resets_at": iso(3)}
        world.act("checker")
        for name in ("lead-1", "hand-1"):
            self.assertEqual(world.latest(name)["instance"], "bravo")
            self.assertEqual(world.latest(name)["status"], "running")
        self.assertEqual(self.sent(world), ["hand-1", "lead-1"])
        world.act("checker")
        self.assertEqual(self.sent(world), ["hand-1", "lead-1"])

    def test_no_list_holds_everything_as_before(self):
        world = self.overnight(approved={})
        world.exhaust("bravo", 6)
        world.check()
        world.check()
        self.assertEqual(world.sends, [])
        self.assertEqual({world.latest(n)["status"] for n in self.WORK}, {"failed"})
        self.assertEqual(self.kinds(world), ["no-list"])


class FixtureTests(unittest.TestCase):
    maxDiff = None

    """Read last night's T3 output the way an agent would, then replay it."""

    @classmethod
    def setUpClass(cls):
        cls.folder = ROOT / "tests/fixtures"
        cls.expected = cls.load("overnight-expected.json")

    @classmethod
    def load(cls, name):
        return json.loads((cls.folder / name).read_text(encoding="utf-8"))

    def evidence(self, night):
        threads = {}
        for row in night["t3_thread_list"]["threads"]:
            name = row["threadId"]
            read = night["t3_thread_read"][name]
            runs = [
                {
                    "id": item["runId"],
                    "instance": item["providerInstanceId"],
                    "status": item["status"],
                    "started_at": item["startedAt"],
                }
                for item in read["recentRuns"]
            ]
            for item in read["items"]:
                if item["type"] == "error":
                    reset = datetime.strptime(
                        re.search(r"at (.+)\.$", item["text"])[1],
                        "%b %dnd, %Y %I:%M %p",
                    )
                    runs[0]["failure"] = {
                        "title": item["title"],
                        "text": item["text"],
                        "resets_at": reset.replace(tzinfo=timezone.utc).isoformat(),
                    }
            role = name if name in {"ceo", "checker"} else "manager"
            threads[name] = {
                "id": name,
                "role": "worker" if row["parentThreadId"] else role,
                "parent": row["parentThreadId"],
                "instance": row["providerInstanceId"],
                "pinned": row["pinned"],
                "runs": runs,
                "finished": any("No open work" in i["text"] for i in read["items"]),
            }
        return threads

    def test_each_thread_gets_the_expected_action_from_one_owner(self):
        for name, expected in self.expected.items():
            night = self.load(name)
            threads = self.evidence(night)
            state = {
                "now": night["now"],
                "providers": night["providers"],
                "threads": list(threads.values()),
                "work_list": night["work_list"],
            }
            awake = threads["ceo"]["runs"][0]["status"] == "running"
            looker = "ceo" if awake else "checker"
            chosen = {subject: {"action": "leave"} for subject in threads}
            for role in (looker, "manager"):
                result = plan(night["approved_list"], {**state, "role": role})
                for step in result["actions"]:
                    if step["action"] == "leave":
                        continue
                    subject = step["thread"]
                    self.assertEqual(chosen[subject], {"action": "leave"})
                    chosen[subject] = {"action": step["action"]}
                    if "to" in step:
                        chosen[subject]["to"] = step["to"]["instance"]
                if role == looker:
                    self.assertEqual(result["work_list"], expected["work_list"])
                    self.assertEqual(
                        [n["kind"] for n in result["notices"]], expected["notices"]
                    )
            with self.subTest(fixture=name):
                self.assertEqual(chosen, expected["actions"])

    def test_one_check_leaves_every_thread_in_the_right_state(self):
        for name, expected in self.expected.items():
            night = self.load(name)
            world = World(
                night["approved_list"], readable=("alpha", "bravo", "charlie")
            )
            world.now = datetime.fromisoformat(night["now"].replace("Z", "+00:00"))
            world.out = {
                name: datetime.fromisoformat(reading["resets_at"])
                for name, reading in night["providers"].items()
                if reading["status"] == "out"
            }
            world.threads = self.evidence(night)
            if world.latest("ceo")["status"] == "running":
                world.act("ceo")
                world.latest("ceo")["status"] = "completed"
            for _ in range(3):
                world.check()
            wanted = expected["actions"]
            moved = [subject for subject in wanted if "to" in wanted[subject]]
            settled = {n for n in wanted if wanted[n]["action"] == "settle"}
            with self.subTest(fixture=name):
                self.assertCountEqual([n for n, _, _ in world.sends], moved)
                self.assertEqual(
                    {n for n, t in world.threads.items() if t.get("settled")}, settled
                )
                for subject in moved:
                    current = world.latest(subject)
                    self.assertEqual(current["instance"], wanted[subject]["to"])
                    self.assertEqual(current["status"], "running")
                self.assertEqual(len(world.threads["lead-legal"]["runs"]), 1)


USAGE = """You are currently using your subscription to power your Claude Code usage

Current session: {session}% used · resets 9:30am (Etc/UTC)
Current week (all models): {week}% used · day 1 of 7 · resets Jan 7, 2pm (Etc/UTC)
Current week (Sonnet): {scoped}% used · resets Jan 5, 1pm (Etc/UTC)

What's contributing to your usage?
  99%  Current session: not a limit line
"""


def usage(session=10, week=20, scoped=30, **changes):
    text = USAGE.format(session=session, week=week, scoped=scoped)
    return json.dumps({"num_turns": 0, "is_error": False, "result": text, **changes})


class FakeServer:
    """A Codex app server that answers the one read it is asked for."""

    def __init__(self, reply):
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None
        self.stdout = io.StringIO(reply)
        self.killed = False

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


def codex_reply(primary=10, secondary=20, **changes):
    limits = {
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
        "planType": "example",
        **changes,
    }
    lines = [
        {"id": 1, "result": {}},
        {"method": "account/updated", "params": {}},
        {"id": 2, "result": {"rateLimits": limits}},
    ]
    return "not json\n" + "".join(json.dumps(line) + "\n" for line in lines)


class LimitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        patches = (
            mock.patch.object(fallback.shutil, "which", lambda name, path=None: name),
            mock.patch.object(fallback.subprocess, "run", self.claude),
            mock.patch.object(fallback.subprocess, "Popen", self.codex),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.calls = []
        self.usage = usage()
        self.server = FakeServer(codex_reply())

    def claude(self, command, **options):
        self.calls.append((command, options))
        if isinstance(self.usage, Exception):
            raise self.usage
        return subprocess.CompletedProcess(command, 0, self.usage, "private detail")

    def codex(self, command, **options):
        self.calls.append((command, options))
        if isinstance(self.server, Exception):
            raise self.server
        return self.server

    def read(self, *entries):
        return fallback.read_limits({"entries": list(entries)}, NOW)

    def test_claude_usage_is_read_without_a_turn_or_a_shell(self):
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
        self.assertEqual(command[1:], ["-p", "/usage", "--output-format", "json"])
        self.assertFalse(options.get("shell"))

    def test_claude_thresholds_and_model_limits(self):
        for figures, model, status, resets_at in (
            ({"session": 95}, "model-a", "low", iso(5, 23)),
            ({"session": 100}, "model-a", "out", iso(5, 23)),
            (
                {"session": 100, "week": 100},
                "model-a",
                "out",
                "2030-01-07T14:00:00+00:00",
            ),
            ({"scoped": 100}, "model-a", "available", "2030-01-07T14:00:00+00:00"),
            ({"scoped": 100}, "a-sonnet-1", "out", "2030-01-05T13:00:00+00:00"),
        ):
            with self.subTest(figures=figures, model=model):
                self.usage = usage(**figures)
                reading = self.read({**ALPHA, "model": model})["alpha"]
                self.assertEqual(
                    (reading["status"], reading["resets_at"]), (status, resets_at)
                )

    def test_forecast_uses_the_faster_pace_and_survives_a_reset(self):
        # Two of five hours remain, so the average pace ends after the reset.
        calm = self.read(BRAVO)["bravo"]
        self.assertEqual((calm["left_percent"], calm["runs_out_at"]), (80, None))
        self.server = FakeServer(codex_reply(primary=90))
        average = self.read(BRAVO)["bravo"]
        self.assertEqual(average["runs_out_at"], iso(minutes=20))
        earlier = {
            "window": "300 minutes",
            "used_percent": 60,
            "read_at": iso(minutes=-30),
        }
        for used, expected in ((60, iso(minutes=10)), (95, iso(minutes=20))):
            with self.subTest(earlier=used):
                self.server = FakeServer(codex_reply(primary=90))
                history = {"bravo": [{**earlier, "used_percent": used}]}
                reading = fallback.read_limits({"entries": [BRAVO]}, NOW, history)
                self.assertEqual(reading["bravo"]["runs_out_at"], expected)

    def test_pace_baseline_stays_for_an_hour_or_until_a_reset(self):
        def remember(history, used, minutes):
            window = {"window": "session", "used_percent": used}
            now = NOW + timedelta(minutes=minutes)
            readings = {"alpha": {"windows": [window]}, "bravo": {"status": "unknown"}}
            return fallback._remember(history, readings, now)

        first = remember({}, 10, 0)
        self.assertEqual(first["alpha"][0]["read_at"], iso())
        self.assertEqual(remember(first, 12, 45), first)
        self.assertEqual(remember(first, 12, 60)["alpha"][0]["used_percent"], 12)
        self.assertEqual(remember(first, 1, 5)["alpha"][0]["used_percent"], 1)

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
        for name, entries in (
            ("not recorded", [unstated]),
            ("missing folder", [{**ALPHA, "home": str(self.home / "absent")}]),
            ("relative folder", [{**ALPHA, "home": "profile"}]),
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
            ("new format", json.dumps({"num_turns": 0, "result": "subscription"})),
            ("not json", "Sign in as private@example.test"),
            ("list", "[]"),
            ("timeout", subprocess.TimeoutExpired("claude", 60)),
            ("missing", OSError("private path")),
        ):
            with self.subTest(name=name):
                self.usage = output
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
        ):
            with self.subTest(figures=figures):
                self.server = FakeServer(codex_reply(**figures))
                reading = self.read(BRAVO)["bravo"]
                self.assertEqual(
                    (reading["status"], reading["resets_at"]), (status, resets_at)
                )
                self.assertTrue(self.server.killed)
        sent = [json.loads(line) for line in self.server.stdin.getvalue().splitlines()]
        self.assertEqual(
            [line["method"] for line in sent],
            ["initialize", "initialized", "account/rateLimits/read"],
        )
        self.assertNotIn("planType", json.dumps(reading))

    def test_codex_failures_are_unknown(self):
        refused = json.dumps({"id": 2, "error": {"message": "private detail"}}) + "\n"
        for name, server in (
            ("refused", FakeServer(refused)),
            ("closed", FakeServer("")),
            ("empty", FakeServer('{"id": 2, "result": {}}\n')),
            ("missing", OSError("private path")),
        ):
            with self.subTest(name=name):
                self.server = server
                reading = self.read(BRAVO)["bravo"]
                self.assertEqual(reading["status"], "unknown")
                self.assertNotIn("private", json.dumps(reading))

    def test_silent_codex_server_times_out(self):
        reader, writer = os.pipe()
        self.server = FakeServer("")
        self.server.stdout = os.fdopen(reader, encoding="utf-8")
        self.addCleanup(self.server.stdout.close)
        try:
            with mock.patch.object(fallback, "TIMEOUT", 0.05):
                self.assertEqual(self.read(BRAVO)["bravo"]["status"], "unknown")
        finally:
            os.close(writer)
        self.assertTrue(self.server.killed)

    def test_command_line_plans_from_files_and_hides_a_missing_list(self):
        state = {
            "now": iso(),
            "role": "checker",
            "threads": [thread()],
            "providers": providers(),
        }
        (self.home / "state.json").write_text(json.dumps(state), encoding="utf-8")
        approved = self.home / "list.json"
        for content, expected in ((None, "hold"), (APPROVED, "switch")):
            if content:
                approved.write_text(json.dumps(content), encoding="utf-8")
            output = io.StringIO()
            with self.subTest(expected=expected), redirect_stdout(output):
                fallback.main(["plan", str(approved), str(self.home / "state.json")])
            result = json.loads(output.getvalue())
            self.assertEqual(result["actions"][0]["action"], expected)
        output = io.StringIO()
        with redirect_stdout(output):
            fallback.main(["limits", str(approved)])
        self.assertEqual(
            set(json.loads(output.getvalue())), {"alpha", "bravo", "charlie"}
        )
        saved = self.home / "readings.json"
        with redirect_stdout(io.StringIO()):
            fallback.main(["limits", str(approved), str(saved)])
        self.assertNotIn("reason", saved.read_text(encoding="utf-8"))
        self.assertEqual(
            {w["window"] for w in json.loads(saved.read_text())["alpha"]},
            {"session", "week (all models)"},
        )
        for arguments in ([], ["plan"], ["send", "a", "b"], ["limits", str(self.home)]):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                fallback.main(arguments)


if __name__ == "__main__":
    unittest.main()
