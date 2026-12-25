"""One live overview: every source is read or named as not read, never an all-clear."""

import json
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "goblins"), str(ROOT / "tests")]

import github_pulls
from test_workflow_runs import WorkflowRunFolder, run, step

from goblins import fallback

USER = "user:sample-owner"
ORG = "org:sample-team"


def row(number, owner="Sample-Owner", checks="passed"):
    return {
        "owner": owner,
        "repository": "demo",
        "number": number,
        "title": f"Change {number}",
        "checks": checks,
    }


class OverviewTests(WorkflowRunFolder):
    def overview(self, pulls, owners=(), signed_in=USER, **saved):
        """Read the overview with GitHub's answer per owner, or the error it raises."""

        def collect(scopes, with_checks):
            self.assertTrue(with_checks)
            found = pulls[scopes[0]]
            if isinstance(found, Exception):
                raise found
            return found

        if saved:
            self.install(self.base / "home/.t3/bin", **saved)
        with (
            mock.patch.object(github_pulls, "signed_in_owner", side_effect=[signed_in]),
            mock.patch.object(github_pulls, "collect_open_pulls", side_effect=collect),
        ):
            return fallback.overview(list(owners))

    def test_question_running_work_and_pull_requests_are_all_listed(self):
        result = self.overview(
            {USER: [row(1), row(2, checks="failed")]},
            runs=[run("one", "waiting"), run("two", "running")],
            steps={"one": [step("approve", "ask")], "two": [step("build", "agent")]},
            questions=[{"runId": "one", "name": "approve", "question": "Private"}],
        )

        self.assertEqual(result["runs"]["attention"][0]["why"], ["open question"])
        self.assertEqual(result["runs"]["attention"][0]["thread"], "thread-one")
        self.assertEqual([item["run"] for item in result["runs"]["running"]], ["two"])
        self.assertEqual(
            [(pull["url"], pull["checks"]) for pull in result["pulls"]],
            [
                ("https://github.com/Sample-Owner/demo/pull/1", "passed"),
                ("https://github.com/Sample-Owner/demo/pull/2", "failed"),
            ],
        )
        self.assertEqual(result["pull_owners"], [USER])
        self.assertEqual(result["not_read"], [])
        self.assertNotIn("Private", json.dumps(result))

    def test_an_unreadable_source_is_named_and_hides_no_other_source(self):
        failed = github_pulls.PullCoverageError("GitHub request failed")
        cases = {
            "workflow runs": ({USER: [row(1)]}, {"broken": True}),
            f"open pull requests of {USER}": ({USER: failed}, {"runs": []}),
        }
        for number, (source, (pulls, saved)) in enumerate(cases.items()):
            with self.subTest(source=source):
                folder = self.base / f"home-{number}"
                self.install(folder / "bin", **saved)
                with mock.patch.dict("os.environ", {"T3CODE_HOME": str(folder)}):
                    result = self.overview(pulls)

                self.assertEqual([gap["source"] for gap in result["not_read"]], [source])
                self.assertTrue(result["not_read"][0]["why"])
                # An unread source is null, so it never looks checked and empty.
                self.assertEqual(result["runs"] is None, source == "workflow runs")
                self.assertEqual(result["pulls"] is None, source != "workflow runs")

    def test_one_failed_owner_keeps_the_others_pull_requests(self):
        failed = github_pulls.PullCoverageError("GitHub owner mismatch")

        result = self.overview({USER: [row(1)], ORG: failed}, owners=[ORG], runs=[])

        self.assertEqual(len(result["pulls"]), 1)
        self.assertEqual(result["pull_owners"], [USER])
        self.assertEqual(
            result["not_read"],
            [
                {
                    "source": f"open pull requests of {ORG}",
                    "why": "GitHub owner mismatch",
                }
            ],
        )

    def test_a_failed_sign_in_still_reads_the_selected_owners(self):
        failed = github_pulls.PullCoverageError("GitHub CLI unavailable")

        result = self.overview(
            {ORG: [row(3, "sample-team")]}, owners=[ORG], signed_in=failed, runs=[]
        )

        self.assertEqual([pull["number"] for pull in result["pulls"]], [3])
        self.assertEqual(
            [gap["source"] for gap in result["not_read"]],
            ["open pull requests of the signed-in account"],
        )

    def test_the_signed_in_account_is_read_once_when_also_selected(self):
        result = self.overview({USER: [row(1)]}, owners=["user:Sample-Owner"], runs=[])

        self.assertEqual(len(result["pulls"]), 1)

    def test_the_output_says_that_chats_are_still_to_read(self):
        result = self.overview({USER: []}, runs=[])

        self.assertRegex(result["still_to_read"], r"chats.*Live overview.*fallback\.md")


class OverviewRuleTests(WorkflowRunFolder):
    def read(self, name):
        return (ROOT / "goblins" / name).read_text(encoding="utf-8")

    def test_one_section_covers_every_source_and_names_the_gaps(self):
        section = self.read("fallback.md").split("### Live overview\n")[1]
        section = section.split("\n### ")[0]
        for rule in (
            r'fallback\.py" overview',
            r"`allProjects` and `includeSubagents: true`.*`settled: false`.*`settled: true`",
            r"`t3_environment_links`",
            r"`waitingForInput` true.*`t3_pending_request`.*empty list.*permission prompt",
            r"never answer",
            r"\*\*Questions\*\*.*\*\*Permission prompts\*\*.*\*\*Running\*\*"
            r".*\*\*Stopped\*\*.*\*\*Pull requests\*\*.*\*\*Not read\*\*",
            r"never.*all clear",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rf"(?s){rule}")

    def test_every_reader_uses_that_one_section(self):
        entry, schedules = self.read("SKILL.md"), self.read("schedules.md")
        briefing, prompt = schedules.split("### Monitor prompt\n")
        self.assertRegex(entry, r"\]\(fallback\.md\).*What needs me\?")
        for name, text in (
            ("briefing", briefing.split("### ")[0]),
            ("monitor", prompt),
            ("status", self.read("status.md")),
        ):
            with self.subTest(name=name):
                self.assertIn("Live overview", text)
