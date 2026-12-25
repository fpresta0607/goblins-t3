"""List workflow runs that need attention, using a stand-in for T3's own command."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from itertools import permutations, product
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback

LAUNCHER = "t3.cmd" if os.name == "nt" else "t3"
STAND_IN = """import json, sys, time
from pathlib import Path

path = Path(__file__).with_name("runs.json")
saved = json.loads(path.read_text("utf-8"))


def stay(when):
    # At most half a minute, or until the test removes its folder.
    for _ in range(300 * (saved.get("stays") == when)):
        if not path.exists():
            break
        time.sleep(0.1)


stay("before its answer")
_, area, action, *rest = sys.argv
assert area == "workflow" and rest[-1] == "--json", sys.argv
if saved.get("broken"):
    sys.exit("private server text")
if action == "list":
    status = rest[rest.index("--status") + 1]
    print(json.dumps([run for run in saved["runs"] if run["status"] == status]))
    saved["lists"] = saved.get("lists", 0) + 1
    if saved["lists"] == saved.get("moves_after"):
        saved["runs"][0]["status"] = "waiting"
    path.write_text(json.dumps(saved), "utf-8")
elif action == "show":
    run = next(run for run in saved["runs"] if run["runId"] == rest[0])
    print(json.dumps({"run": run, "steps": saved["steps"].get(rest[0], [])}))
elif action == "questions":
    print(json.dumps(saved["questions"]))
else:
    sys.exit("changed something")
sys.stdout.flush()
stay("after its answer")
"""


def run(key, status, **changes):
    return {
        "runId": key,
        "workflow": "ship",
        "title": "Private title",
        "detail": "Private detail",
        "status": status,
        "resumesAt": None,
        "parentRunId": None,
        "parentStep": None,
        "subject": {"address": {"threadId": f"thread-{key}"}},
        "updatedAt": "2030-01-02T04:07:00.000Z",
        **changes,
    }


def step(name, kind, status="running"):
    return {"name": name, "kind": kind, "status": status, "detail": "Private step"}


class WorkflowRunFolder(unittest.TestCase):
    """A home folder with a stand-in for T3's own command."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        # An empty PATH, as in a session that cannot find t3 by its bare name.
        environment = mock.patch.dict(
            os.environ,
            {
                "PATH": str(self.base),
                "HOME": str(self.base / "home"),
                "USERPROFILE": str(self.base / "home"),
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("T3CODE_HOME", "T3CODE_CLI_PATH"):
            os.environ.pop(name, None)

    def install(self, folder, **saved):
        """Put a stand-in for T3's launcher in folder and return its path."""
        folder.mkdir(parents=True)
        saved = {"runs": [], "steps": {}, "questions": [], **saved}
        (folder / "runs.json").write_text(json.dumps(saved), encoding="utf-8")
        program = folder / "stand_in.py"
        program.write_text(STAND_IN, encoding="utf-8")
        launcher = folder / LAUNCHER
        if os.name == "nt":
            text = f'@"{sys.executable}" "{program}" %*\r\n'
        else:
            text = f'#!/bin/sh\nexec "{sys.executable}" "{program}" "$@"\n'
        launcher.write_text(text, encoding="utf-8", newline="")
        launcher.chmod(0o700)
        return launcher


class WorkflowRunTests(WorkflowRunFolder):
    def attention(self, **saved):
        self.install(self.base / "home/.t3/bin", **saved)
        return fallback.workflow_runs()

    def test_command_is_found_without_path_in_t3s_own_places(self):
        with self.assertRaisesRegex(fallback.FallbackError, "t3 command was not found"):
            fallback.workflow_runs()
        places = {
            "local": self.base / "home/.local/bin",
            "default": self.base / "home/.t3/bin",
            "session": self.base / "app/bin",
            "custom": self.base / "custom home/bin",
        }
        launchers = {name: self.install(place) for name, place in places.items()}
        found = [fallback.t3_command()]
        os.environ["T3CODE_CLI_PATH"] = str(launchers["session"])
        found.append(fallback.t3_command())
        os.environ["T3CODE_HOME"] = str(self.base / "custom home")
        found.append(fallback.t3_command())

        expected = [launchers[name] for name in ("default", "session", "custom")]
        self.assertEqual([Path(path) for path in found], expected)
        # The found path also runs, although PATH does not lead to it.
        self.assertEqual(
            fallback.workflow_runs(),
            {"open_runs": 0, "attention": [], "running": []},
        )

    def test_command_on_path_is_the_last_resort(self):
        self.install(self.base / "home/bin")
        with mock.patch.dict(os.environ, {"PATH": str(self.base / "home/bin")}):
            self.assertEqual(fallback.workflow_runs()["open_runs"], 0)

    def test_a_paused_run_is_reported_with_its_failed_step_and_no_raw_output(self):
        result = self.attention(
            runs=[run("one", "paused", resumesAt="2030-01-02T05:00:00.000Z")],
            steps={
                "one": [
                    step("build", "step", "completed"),
                    step("test", "agent", "failed"),
                ]
            },
        )

        self.assertEqual(
            result,
            {
                "open_runs": 1,
                "attention": [
                    {
                        "run": "one",
                        "workflow": "ship",
                        "thread": "thread-one",
                        "why": ["paused", "failed step"],
                        "steps": ["test"],
                        "updated_at": "2030-01-02T04:07:00.000Z",
                        "resumes_at": "2030-01-02T05:00:00.000Z",
                    }
                ],
                "running": [],
            },
        )
        self.assertNotIn("Private", json.dumps(result))

    def test_a_failed_step_is_reported_while_the_run_goes_on(self):
        result = self.attention(
            runs=[run("one", "running", subject=None)],
            steps={"one": [step("test", "step", "failed"), step("next", "step")]},
        )

        self.assertEqual(result["attention"][0]["why"], ["failed step"])
        self.assertIsNone(result["attention"][0]["thread"])

    def test_waiting_counts_only_without_a_question_and_without_work_going_on(self):
        for kind, question, is_reported in (
            ("wait", False, True),
            ("ask", False, True),
            # T3 also calls a run waiting while an agent works or a timer runs.
            ("agent", False, False),
            ("sleep", False, False),
            ("queue", False, False),
        ):
            with self.subTest(kind=kind, question=question):
                saved = {
                    "runs": [run("one", "waiting")],
                    "steps": {"one": [step("approve", kind)]},
                    "questions": [{"runId": "one", "name": "approve"}] * question,
                }
                folder = self.base / f"home-{kind}-{question}"
                self.install(folder / "bin", **saved)
                os.environ["T3CODE_HOME"] = str(folder)

                found = fallback.workflow_runs()["attention"]

                expected = ["waiting without a question"] if is_reported else []
                self.assertEqual(
                    [why for item in found for why in item["why"]], expected
                )

    def test_an_open_question_is_reported_as_a_question_without_its_text(self):
        question = {"runId": "one", "name": "approve", "question": "Private question"}
        for status in ("waiting", "running"):
            with self.subTest(status=status):
                folder = self.base / f"home-{status}"
                self.install(
                    folder / "bin",
                    runs=[run("one", status), run("two", "running")],
                    steps={"one": [step("approve", "ask"), step("build", "agent")]},
                    questions=[question],
                )
                os.environ["T3CODE_HOME"] = str(folder)

                result = fallback.workflow_runs()

                self.assertEqual(
                    [(item["run"], item["why"]) for item in result["attention"]],
                    [("one", ["open question"])],
                )
                self.assertNotIn("Private", json.dumps(result))

    def test_a_run_that_starts_waiting_during_the_read_is_reported_once(self):
        for lists in (1, 2):
            with self.subTest(moves_after=lists):
                folder = self.base / f"home-{lists}"
                self.install(
                    folder / "bin",
                    runs=[run("one", "running")],
                    steps={"one": [step("approve", "ask")]},
                    questions=[{"runId": "one", "name": "approve"}],
                    moves_after=lists,
                )
                os.environ["T3CODE_HOME"] = str(folder)

                result = fallback.workflow_runs()

                self.assertEqual(result["open_runs"], 1)
                self.assertEqual(
                    [(item["run"], item["why"]) for item in result["attention"]],
                    [("one", ["open question"])],
                )

    def test_a_run_that_moves_either_way_during_the_read_is_never_missed(self):
        def answers(before, after, moves_after):
            lists = iter([before] * moves_after)

            def answer(_, action, *rest):
                if action != "list":
                    return {"steps": []} if action == "show" else []
                status = next(lists, after)
                return [run("one", status)] if rest[1] == status else []

            return answer

        moves = permutations(("running", "waiting", "paused"), 2)
        for (before, after), moves_after in product(moves, range(1, 5)):
            with (
                self.subTest(before=before, after=after, moves_after=moves_after),
                mock.patch.object(fallback, "t3_command"),
                mock.patch.object(
                    fallback, "_workflow", answers(before, after, moves_after)
                ),
            ):
                self.assertEqual(fallback.workflow_runs()["open_runs"], 1)

    def test_a_run_whose_workflow_version_is_gone_never_counts_as_running(self):
        found = self.attention(
            runs=[run("one", "running", retired=True), run("two", "running")],
            steps={key: [step("build", "agent")] for key in ("one", "two")},
        )

        self.assertEqual(
            [(item["run"], item["why"]) for item in found["attention"]],
            [("one", ["workflow version no longer loaded"])],
        )
        self.assertEqual([item["run"] for item in found["running"]], ["two"])

    def test_waiting_for_an_open_child_run_is_left_to_the_child(self):
        parent = run("parent", "waiting")
        child = run("child", "paused", parentRunId="parent", parentStep="review")
        steps = {"parent": [step("review", "wait")]}

        found = self.attention(runs=[parent, child], steps=steps)["attention"]

        self.assertEqual([item["run"] for item in found], ["child"])

    def test_a_failed_read_stops_with_one_line_and_never_reads_as_all_well(self):
        self.install(self.base / "home/.t3/bin", broken=True)
        shown = subprocess.run(
            [sys.executable, "-B", str(ROOT / "goblins/fallback.py"), "runs"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

        self.assertEqual((shown.returncode, shown.stdout), (1, ""))
        self.assertRegex(
            shown.stderr,
            r"\AWorkflow check stopped: T3 could not read its workflow runs\n\Z",
        )

    def test_an_answer_counts_although_t3s_command_does_not_exit(self):
        with mock.patch.object(fallback, "TIMEOUT", 10):
            result = self.attention(
                runs=[run("one", "paused")], stays="after its answer"
            )

        self.assertEqual(result["attention"][0]["why"], ["paused"])

    def test_a_command_that_never_answers_is_stopped(self):
        with (
            mock.patch.object(fallback, "TIMEOUT", 1),
            mock.patch.object(fallback, "EXIT_WAIT", 1),
            self.assertRaisesRegex(fallback.FallbackError, "T3 could not read"),
        ):
            self.attention(stays="before its answer")

    def test_an_odd_run_id_is_named_but_never_passed_on_and_hides_no_other_run(self):
        odd = ("one & calc", "--help", "a" * 200, 7, None)
        result = self.attention(
            runs=[*(run(key, "paused") for key in odd), run("two", "paused")]
        )

        *unread, last = result["attention"]
        self.assertEqual(result["open_runs"], 6)
        self.assertEqual((last["run"], last["why"]), ("two", ["paused"]))
        self.assertEqual(
            unread,
            [{"run": None, "why": ["unreadable run ID, so it was not checked"]}] * 5,
        )

    def test_no_home_folder_stops_with_one_line(self):
        gone = RuntimeError("Could not determine home directory.")
        with (
            mock.patch.object(Path, "home", side_effect=gone),
            self.assertRaisesRegex(
                SystemExit, r"\AWorkflow check stopped: Could not determine home"
            ),
        ):
            fallback.main(["runs"])

    def test_the_rules_run_the_helper_and_report_a_skipped_check(self):
        text = (ROOT / "goblins/schedules.md").read_text(encoding="utf-8")
        prompt = text.split("### Monitor prompt\n")[1]
        self.assertNotIn("t3 workflow", text)
        self.assertRegex(
            prompt,
            r"`fallback\.py overview`.*report every run under `attention`"
            r".*no signal when a run pauses.*`not_read`.*skipped",
        )


if __name__ == "__main__":
    unittest.main()
