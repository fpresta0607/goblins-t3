"""Find work that was built but never went live, without changing anything."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback

FEATURE = "export function openingHours() { return 'Mon to Sat'; }\n"


def git(folder, *arguments, environment=None):
    return subprocess.run(
        ["git", "-C", str(folder), *arguments],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        env=environment,
    ).stdout.strip()


class UnshippedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(os.path.realpath(temporary.name))
        config = self.base / "gitconfig"
        config.write_text("", encoding="utf-8")
        environment = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_GLOBAL": str(config),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        origin = self.base / "origin.git"
        git(self.base, "init", "-q", "--bare", str(origin))
        self.repo = self.base / "main"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "checkout", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(
            "node_modules/\n.next/\n", encoding="utf-8"
        )
        (self.repo / "app.ts").write_text(
            "export const appName = 'Example app';\n", encoding="utf-8"
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "start")
        git(self.repo, "remote", "add", "origin", "https://github.com/example/app.git")
        git(
            self.repo,
            "config",
            f"url.{origin.as_posix()}.insteadOf",
            "https://github.com/example/app.git",
        )
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")
        pulls = mock.patch.object(
            fallback, "_pull_requests", return_value={"open": [], "merged": []}
        )
        self.pulls = pulls.start()
        self.addCleanup(pulls.stop)

    def branch(self, name, files, *, date=None):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        for path, text in files.items():
            (self.repo / path).write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        environment = dict(os.environ)
        if date:
            environment.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        git(self.repo, "commit", "-q", "-m", f"work on {name}", environment=environment)
        git(self.repo, "checkout", "-q", "main")

    def listed(self, result):
        return {branch["branch"]: branch for branch in result["branches"]}

    def test_unpushed_and_pushed_work_not_in_main_is_listed(self):
        self.branch(
            "feature/opening-hours", {"hours.ts": FEATURE}, date="2026-01-01T12:00:00"
        )
        self.branch(
            "feature/pushed",
            {"pushed.ts": "export const pushedFeature = 'ready to ship';\n"},
        )
        git(self.repo, "push", "-q", "origin", "feature/pushed")

        branches = self.listed(fallback.unshipped(self.repo))

        self.assertEqual(set(branches), {"feature/opening-hours", "feature/pushed"})
        self.assertTrue(branches["feature/opening-hours"]["only_here"])
        self.assertFalse(branches["feature/pushed"]["only_here"])
        self.assertGreater(branches["feature/opening-hours"]["age_days"], 300)
        self.assertEqual(branches["feature/opening-hours"]["live_percent"], 0)

    def test_squashed_or_rebuilt_work_counts_as_live(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        git(self.repo, "checkout", "-q", "main")
        (self.repo / "hours.ts").write_text(FEATURE, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "squashed opening hours")
        git(self.repo, "push", "-q", "origin", "main")

        self.assertEqual(fallback.unshipped(self.repo)["branches"], [])

    def test_work_in_an_open_pull_request_is_not_listed(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.pulls.return_value = {
            "open": [{"number": 7, "headRefName": "feature/opening-hours"}],
            "merged": [],
        }

        result = fallback.unshipped(self.repo)

        self.assertEqual(result["pull_requests"], "checked")
        self.assertEqual(result["branches"], [])

    def test_without_gh_pull_requests_are_not_checked_and_said_so(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.pulls.return_value = None

        result = fallback.unshipped(self.repo)

        self.assertEqual(
            result["pull_requests"],
            "not checked, so nothing counts as in a pull request",
        )
        self.assertIn("feature/opening-hours", self.listed(result))

    def test_uncommitted_and_untracked_files_in_work_copies_are_listed(self):
        copy = self.base / "copies/one"
        git(self.repo, "worktree", "add", "-q", "--detach", str(copy), "main")
        (copy / "app.ts").write_text("edited\n", encoding="utf-8")
        (copy / "notes.md").write_text("new\n", encoding="utf-8")
        (copy / ".next").mkdir()
        (copy / ".next/build.js").write_text("x\n", encoding="utf-8")
        (copy / "next-env.d.ts").write_text("x\n", encoding="utf-8")
        clean = self.base / "copies/clean"
        git(self.repo, "worktree", "add", "-q", "--detach", str(clean), "main")

        copies = fallback.unshipped(self.repo)["work_copies"]

        self.assertEqual(len(copies), 1)
        self.assertEqual(os.path.realpath(copies[0]["path"]), os.path.realpath(copy))
        self.assertEqual(sorted(copies[0]["uncommitted"]), ["app.ts", "notes.md"])

    def test_a_commit_on_no_branch_in_a_work_copy_is_listed(self):
        copy = self.base / "copies/detached"
        git(self.repo, "worktree", "add", "-q", "--detach", str(copy), "main")
        (copy / "extra.ts").write_text(
            "export const detachedWork = true;\n", encoding="utf-8"
        )
        git(copy, "add", "-A")
        git(copy, "commit", "-q", "-m", "detached work")

        copies = fallback.unshipped(self.repo)["work_copies"]

        self.assertEqual(copies[0]["loose_commits"], 1)

    def test_the_check_changes_nothing(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        refs = git(self.repo, "for-each-ref")
        status = git(self.repo, "status", "--porcelain")

        fallback.unshipped(self.repo)

        self.assertEqual(git(self.repo, "for-each-ref"), refs)
        self.assertEqual(git(self.repo, "status", "--porcelain"), status)

    def test_a_merged_pull_request_counts_when_its_merge_commit_is_on_main(self):
        self.branch("feature/rebuilt", {"rebuilt.ts": FEATURE})
        tip = git(self.repo, "rev-parse", "feature/rebuilt")
        (self.repo / "rebuilt.ts").write_text(
            "export const reworded = 'rebuilt';\n", encoding="utf-8"
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "Merge pull request #3 as rebuilt")
        git(self.repo, "push", "-q", "origin", "main")
        merge = git(self.repo, "rev-parse", "main")
        merged = {
            "headRefName": "feature/rebuilt",
            "headRefOid": tip,
            "mergeCommit": {"oid": merge},
        }
        self.pulls.return_value = {"open": [], "merged": [merged]}

        self.assertEqual(fallback.unshipped(self.repo)["branches"], [])

    def test_a_merged_pull_request_whose_merge_commit_is_not_on_main_is_listed(self):
        self.branch("feature/elsewhere", {"elsewhere.ts": FEATURE})
        tip = git(self.repo, "rev-parse", "feature/elsewhere")
        self.branch(
            "release/old", {"old.ts": "export const oldRelease = 'not main';\n"}
        )
        other = git(self.repo, "rev-parse", "release/old")
        merged = {
            "headRefName": "feature/elsewhere",
            "headRefOid": tip,
            "mergeCommit": {"oid": other},
        }
        self.pulls.return_value = {"open": [], "merged": [merged]}

        branches = self.listed(fallback.unshipped(self.repo))

        self.assertEqual(
            branches["feature/elsewhere"]["reason"],
            "its merged pull request is not on the default branch",
        )

    def test_pushed_branches_on_no_train_are_listed_and_riders_are_not(self):
        self.branch(
            "feature/pushed",
            {"pushed.ts": "export const pushedFeature = 'ready to ship';\n"},
        )
        self.branch(
            "feature/rider",
            {"rider.ts": "export const riderFeature = 'on the train';\n"},
        )
        self.branch(
            "feature/local", {"local.ts": "export const localFeature = 'only here';\n"}
        )
        git(self.repo, "push", "-q", "origin", "feature/pushed", "feature/rider")
        git(self.repo, "checkout", "-q", "-b", "ceo/train-20261217-1200", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-edit", "feature/rider")
        train = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        self.pulls.return_value = {
            "open": [{"headRefName": "ceo/train-20261217-1200", "headRefOid": train}],
            "merged": [],
        }

        branches = self.listed(fallback.unshipped(self.repo))

        self.assertEqual(branches["feature/pushed"]["reason"], "pushed, on no train")
        self.assertEqual(branches["feature/local"]["reason"], "only on this machine")
        self.assertNotIn("feature/rider", branches)
        self.assertNotIn("ceo/train-20261217-1200", branches)


class UnshippedPolicyTests(unittest.TestCase):
    def read(self, name):
        return (ROOT / "goblins" / name).read_text(encoding="utf-8")

    def test_reports_releases_waiting_and_briefing_follow_the_rules(self):
        skill = self.read("SKILL.md")
        self.assertRegex(skill, r"“built, not live”.*never “done”")
        self.assertRegex(skill, r"(?s)Before a release.*chosen, but not in it")
        self.assertRegex(skill, r"(?s)same day.*every day until.*never final")
        schedules = self.read("schedules.md")
        self.assertRegex(
            schedules, r"(?s)fallback\.py unshipped.*one line per project.*oldest"
        )
        self.assertRegex(schedules, r"(?s)built, not live.*none, no line")

    def test_work_branches_are_pushed_only_after_a_yes_and_land_by_train(self):
        setup = self.read("setup.md")
        self.assertRegex(setup, r"`push_work_branches`.*off until the owner says yes")
        skill = self.read("SKILL.md")
        self.assertNotIn("Stop local-only work before external writes.", skill)
        self.assertRegex(skill, r"Push work branches only if the owner said yes")
        self.assertRegex(skill, r"Merging, releases and deployments always ask")
        train = skill.split("## Work branches and the merge train")[1].split("\n## ")[0]
        for rule in (
            r"keys, credentials and private notes",
            r"client names and private paths",
            r"no pull request and start no CI",
            r"`git\.deploymentEnabled`",
            r"never push to a branch that deploys",
            r"`ceo/train-<date>-<time>`",
            r"never cherry-pick, copy or squash",
            r"one pull request",
            r"once.*halve",
            r"`--match-head-commit`",
            r"hold keeps the train's pull request open",
            r"close.*with the reason",
            r"remote head still matches",
            r"landed as <commit>",
            r"`git branch --no-merged origin/main`",
            r"only the manager edits the list",
        ):
            self.assertRegex(train, rule)


if __name__ == "__main__":
    unittest.main()
