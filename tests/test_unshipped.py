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

PULL_REQUESTS = fallback._pull_requests
REMOTE_ADDRESS = fallback._remote_address
FEATURE = "export function openingHours() { return 'Mon to Sat'; }\n"
APP = "export const appName = 'Example app';\n"
LIST = "first line of the list\nsecond line of the list\n"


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
        (self.repo / "app.ts").write_text(APP, encoding="utf-8", newline="\n")
        (self.repo / "list.ts").write_text(LIST, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "start")
        # The remote is a local folder that the address check calls GitHub.
        git(self.repo, "remote", "add", "origin", str(origin))
        address = mock.patch.object(
            fallback,
            "_remote_address",
            side_effect=lambda repo, remote: (
                "https://github.com/example/app.git"
                if remote == "origin"
                else REMOTE_ADDRESS(repo, remote)
            ),
        )
        address.start()
        self.addCleanup(address.stop)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")
        pulls = mock.patch.object(
            fallback, "_pull_requests", return_value={"open": [], "merged": []}
        )
        self.pulls = pulls.start()
        self.addCleanup(pulls.stop)

    def branch(self, name, files=None, *, date=None, change=None):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        for path, text in (files or {}).items():
            target = self.repo / path
            if isinstance(text, bytes):
                target.write_bytes(text)
            else:
                target.write_text(text, encoding="utf-8", newline="\n")
        if change:
            change()
        git(self.repo, "add", "-A")
        environment = dict(os.environ)
        if date:
            environment.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        git(self.repo, "commit", "-q", "-m", f"work on {name}", environment=environment)
        git(self.repo, "checkout", "-q", "main")
        return git(self.repo, "rev-parse", name)

    def on_main(self, files, message="main moves on"):
        for path, text in files.items():
            (self.repo / path).write_text(text, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        git(self.repo, "push", "-q", "origin", "main")

    def listed(self, result):
        return {branch["branch"]: branch for branch in result["branches"]}

    def state(self, name):
        branch = self.listed(fallback.unshipped(self.repo)).get(name)
        return (branch["state"], branch["reason"]) if branch else ("live", None)

    def test_unpushed_and_pushed_work_not_in_main_is_listed(self):
        self.branch(
            "feature/opening-hours", {"hours.ts": FEATURE}, date="2026-01-01T12:00:00"
        )
        self.branch(
            "feature/pushed", {"pushed.ts": "export const pushedFeature = 'ready';\n"}
        )
        git(self.repo, "push", "-q", "origin", "feature/pushed")

        branches = self.listed(fallback.unshipped(self.repo))

        self.assertEqual(set(branches), {"feature/opening-hours", "feature/pushed"})
        hours, pushed = branches["feature/opening-hours"], branches["feature/pushed"]
        self.assertEqual(
            (hours["state"], hours["reason"]), ("not live", "only on this machine")
        )
        self.assertEqual(
            (pushed["state"], pushed["reason"]), ("not live", "pushed, on no train")
        )
        self.assertTrue(hours["only_here"])
        self.assertFalse(pushed["only_here"])
        self.assertGreater(hours["age_days"], 300)

    def test_every_kind_of_change_that_merges_cleanly_is_not_live(self):
        def delete():
            (self.repo / "app.ts").unlink()

        def rename():
            (self.repo / "app.ts").rename(self.repo / "renamed.ts")

        def mode():
            # Linux reads the file's own mode when staging, Windows the index's.
            app = self.repo / "app.ts"
            app.chmod(app.stat().st_mode | 0o111)
            git(self.repo, "add", "--chmod=+x", "app.ts")

        moved = "second line of the list\nfirst line of the list\n"
        cases = {
            "delete-only": ({}, delete),
            "lock-in-a-name": ({"Block.tsx": "export const block = 1;\n"}, None),
            "lock-in-a-name-too": ({"clock.py": "tick = 1\n"}, None),
            "rename": ({}, rename),
            "moved-lines": ({"list.ts": moved}, None),
            "re-indent": (
                {"list.ts": "  first line of the list\nsecond line of the list\n"},
                None,
            ),
            "line-endings": ({"app.ts": APP.replace("\n", "\r\n").encode()}, None),
            "binary": ({"logo.bin": bytes(range(256))}, None),
            "mode": ({}, mode),
            "short-lines": ({"x.ts": "a=1\n"}, None),
            "lines-elsewhere": ({"copy.ts": APP}, None),
        }
        for name, (files, change) in cases.items():
            self.branch("case/" + name, files, change=change)

        branches = self.listed(fallback.unshipped(self.repo))

        for name in cases:
            with self.subTest(case=name):
                self.assertEqual(branches["case/" + name]["state"], "not live")

    def test_work_already_in_main_counts_as_live(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.on_main({"hours.ts": FEATURE}, "squashed opening hours")

        self.assertEqual(self.state("feature/opening-hours"), ("live", None))

    def test_a_conflicting_branch_without_a_pull_request_is_unclear(self):
        self.branch(
            "feature/rename-app", {"app.ts": "export const appName = 'Renamed';\n"}
        )
        self.on_main({"app.ts": "export const appName = 'Other name';\n"})

        self.assertEqual(
            self.state("feature/rename-app"),
            ("unclear", "conflicts with the default branch"),
        )

    def squash_merge_then_change_main(self):
        tip = self.branch(
            "feature/squashed", {"app.ts": "export const appName = 'Squashed';\n"}
        )
        self.on_main({"app.ts": "export const appName = 'Squashed';\n"}, "Squash PR #4")
        self.on_main({"app.ts": "export const appName = 'Changed again';\n"})
        merged = {
            "headRefName": "feature/squashed",
            "headRefOid": tip,
            "mergeCommit": {"oid": "0" * 40},
            "baseRefName": "main",
        }
        self.pulls.return_value = {"open": [], "merged": [merged]}
        return tip

    def test_a_squash_merged_branch_is_live_through_its_pull_request(self):
        self.squash_merge_then_change_main()

        self.assertEqual(self.state("feature/squashed"), ("live", None))

    def test_a_commit_after_the_merged_head_makes_it_unclear(self):
        self.squash_merge_then_change_main()
        git(self.repo, "checkout", "-q", "feature/squashed")
        (self.repo / "later.ts").write_text(
            "export const later = 1;\n", encoding="utf-8"
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "after the merge")
        git(self.repo, "checkout", "-q", "main")

        self.assertEqual(
            self.state("feature/squashed"),
            ("unclear", "commits after its merged pull request"),
        )

    def test_an_open_pull_request_counts_only_by_its_head_commit(self):
        tip = self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.pulls.return_value = {
            "open": [
                {
                    "number": 7,
                    "headRefName": "feature/opening-hours",
                    "headRefOid": tip,
                    "baseRefName": "main",
                }
            ],
            "merged": [],
        }
        self.assertEqual(self.state("feature/opening-hours"), ("live", None))

        git(self.repo, "checkout", "-q", "feature/opening-hours")
        (self.repo / "more.ts").write_text("export const more = 1;\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "not pushed to the pull request")
        git(self.repo, "checkout", "-q", "main")

        self.assertEqual(self.state("feature/opening-hours")[0], "not live")

    def test_a_pull_request_with_the_same_branch_name_hides_nothing(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.pulls.return_value = {
            "open": [
                {
                    "number": 9,
                    "headRefName": "feature/opening-hours",
                    "headRefOid": "1" * 40,
                    "baseRefName": "main",
                }
            ],
            "merged": [
                {
                    "headRefName": "feature/opening-hours",
                    "headRefOid": "2" * 40,
                    "baseRefName": "main",
                }
            ],
        }

        self.assertEqual(self.state("feature/opening-hours")[0], "not live")

    def test_a_pull_request_into_another_branch_counts_for_nothing(self):
        tip = self.branch("feature/top", {"top.ts": FEATURE})
        stacked = {
            "number": 12,
            "headRefName": "feature/top",
            "headRefOid": tip,
            "baseRefName": "feature/base",
            "mergeCommit": {"oid": "3" * 40},
        }
        for pulls in (
            {"open": [], "merged": [stacked]},
            {"open": [stacked], "merged": []},
        ):
            with self.subTest(pulls=pulls):
                self.pulls.return_value = pulls

                self.assertEqual(
                    self.state("feature/top"), ("not live", "only on this machine")
                )

    def test_pull_requests_are_read_with_their_base_branch(self):
        calls = []

        def gh(arguments, **options):
            calls.append(arguments)
            return subprocess.CompletedProcess(arguments, 0, "[]", "")

        with (
            mock.patch.object(fallback.shutil, "which", return_value="gh"),
            mock.patch.object(fallback.subprocess, "run", gh),
        ):
            found = PULL_REQUESTS(self.repo)

        self.assertEqual(found, {"open": [], "merged": []})
        self.assertEqual(len(calls), 2)
        for arguments in calls:
            self.assertIn("baseRefName", arguments[arguments.index("--json") + 1])

    def test_without_gh_pull_requests_are_not_checked_and_said_so(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        self.pulls.return_value = None

        result = fallback.unshipped(self.repo)

        self.assertEqual(
            result["pull_requests"],
            "not checked, so nothing counts as in a pull request",
        )
        self.assertIn("feature/opening-hours", self.listed(result))

    def test_without_merge_tree_every_unproven_branch_is_unclear(self):
        self.branch("feature/opening-hours", {"hours.ts": FEATURE})
        run = fallback._git

        def old_git(folder, *arguments, **options):
            if arguments[:1] == ("merge-tree",):
                return subprocess.CompletedProcess(arguments, 129, "", "unknown option")
            return run(folder, *arguments, **options)

        with mock.patch.object(fallback, "_git", old_git):
            self.assertEqual(
                self.state("feature/opening-hours"), ("unclear", "could not be checked")
            )

    def test_a_mark_for_the_exact_tip_takes_an_unclear_branch_off_the_list(self):
        self.branch(
            "feature/rename-app", {"app.ts": "export const appName = 'Renamed';\n"}
        )
        self.on_main({"app.ts": "export const appName = 'Other name';\n"})
        tip = git(self.repo, "rev-parse", "feature/rename-app")
        main = git(self.repo, "rev-parse", "main")

        fallback.mark(self.repo, tip, f"landed as {main}")

        result = fallback.unshipped(self.repo)
        self.assertNotIn("feature/rename-app", self.listed(result))
        self.assertEqual(
            result["marked"],
            [{"branch": "feature/rename-app", "mark": f"landed as {main}"}],
        )
        git(self.repo, "checkout", "-q", "feature/rename-app")
        (self.repo / "later.ts").write_text(
            "export const later = 1;\n", encoding="utf-8"
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "moved on")
        git(self.repo, "checkout", "-q", "main")
        self.assertEqual(self.state("feature/rename-app")[0], "unclear")
        for bad in (
            ("main", "landed as x"),
            (tip, "done"),
            (tip[:12], f"landed as {main}"),
        ):
            with self.subTest(bad=bad), self.assertRaises(fallback.FallbackError):
                fallback.mark(self.repo, *bad)

    def test_a_landed_as_commit_must_exist_and_be_in_the_default_branch(self):
        tip = self.branch(
            "feature/rename-app", {"app.ts": "export const appName = 'Renamed';\n"}
        )
        elsewhere = self.branch("feature/other", {"other.ts": FEATURE})
        (self.repo / "local.ts").write_text("export const local = 1;\n", "utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "not pushed")
        unpushed = git(self.repo, "rev-parse", "HEAD")

        for landed in ("0" * 40, elsewhere, unpushed):
            with self.subTest(landed=landed), self.assertRaises(fallback.FallbackError):
                fallback.mark(self.repo, tip, f"landed as {landed}")

        self.assertEqual(fallback._marks(self.repo), {})

    def test_stashes_and_tags_not_on_github_are_listed(self):
        tip = self.branch("feature/tagged", {"tagged.ts": "export const tagged = 1;\n"})
        git(self.repo, "tag", "local-only", tip)
        git(self.repo, "tag", "on-github", "main")
        (self.repo / "app.ts").write_text("stashed edit\n", encoding="utf-8")
        git(self.repo, "stash", "push", "-q", "-m", "half done")

        result = fallback.unshipped(self.repo)

        self.assertEqual([tag["tag"] for tag in result["tags"]], ["local-only"])
        self.assertEqual(len(result["stashes"]), 1)

    def test_only_github_counts_for_only_here(self):
        mirror = self.base / "mirror.git"
        git(self.base, "init", "-q", "--bare", str(mirror))
        git(self.repo, "remote", "add", "mirror", str(mirror))
        self.branch("feature/mirrored", {"mirrored.ts": "export const mirrored = 1;\n"})
        git(self.repo, "push", "-q", "mirror", "feature/mirrored")

        branch = self.listed(fallback.unshipped(self.repo))["feature/mirrored"]

        self.assertTrue(branch["only_here"])
        self.assertEqual(branch["reason"], "only on this machine")

    def test_an_address_rewritten_away_from_github_is_not_github(self):
        github = "https://github.com/example/app.git"
        git(self.repo, "remote", "set-url", "origin", github)
        local = (self.base / "origin.git").as_posix()
        git(self.repo, "config", f"url.{local}.insteadOf", github)
        self.branch("feature/pushed", {"pushed.ts": FEATURE})
        git(self.repo, "push", "-q", "origin", "feature/pushed")

        with mock.patch.object(fallback, "_remote_address", REMOTE_ADDRESS):
            branch = self.listed(fallback.unshipped(self.repo))["feature/pushed"]

        self.assertTrue(branch["only_here"])
        self.assertEqual(branch["reason"], "only on this machine")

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

    def test_pushed_branches_on_no_train_are_listed_and_riders_are_not(self):
        self.branch(
            "feature/pushed", {"pushed.ts": "export const pushedFeature = 'ready';\n"}
        )
        self.branch(
            "feature/rider", {"rider.ts": "export const riderFeature = 'riding';\n"}
        )
        self.branch(
            "feature/local", {"local.ts": "export const localFeature = 'here';\n"}
        )
        git(self.repo, "push", "-q", "origin", "feature/pushed", "feature/rider")
        git(self.repo, "checkout", "-q", "-b", "ceo/train-20261217-1200", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-edit", "feature/rider")
        train = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        self.pulls.return_value = {
            "open": [
                {
                    "headRefName": "ceo/train-20261217-1200",
                    "headRefOid": train,
                    "baseRefName": "main",
                }
            ],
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

    def test_the_check_names_what_it_writes_and_what_it_cannot_mark(self):
        built = self.read("cleanup.md").split("### Built, not live")[1]
        built = built.split("\n### ")[0]
        self.assertNotIn("changes nothing", built)
        self.assertRegex(
            built,
            r"changes no branch, file or setting.*temporary git objects that nothing"
            r" points to",
        )
        self.assertRegex(built, r"SHA-256.*cannot be marked.*stay listed")
        self.assertRegex(built, r"[Oo]nly pull requests into the default branch count")
        self.assertRegex(
            built,
            r"landed as.*commit must be on this machine and in the default branch",
        )

    def test_reports_releases_waiting_and_briefing_follow_the_rules(self):
        skill = self.read("SKILL.md")
        self.assertRegex(skill, r"“built, not live”.*never “done”")
        self.assertRegex(
            self.read("github.md"), r"(?s)Before a release.*chosen, but not in it"
        )
        self.assertRegex(skill, r"same day.*and every day, named with the date, until the owner decides\.")
        schedules = self.read("schedules.md")
        self.assertRegex(
            schedules, r"(?s)fallback\.py unshipped.*one line per project.*oldest"
        )
        self.assertRegex(schedules, r"(?s)built, not live.*none, no line")

    def test_work_branches_are_pushed_only_after_a_yes_and_land_by_train(self):
        setup = self.read("setup.md")
        self.assertRegex(
            setup,
            r"helpers may push their work branches.*`push_work_branches`.*off until the owner says yes",
        )
        self.assertRegex(
            setup, r"`cleanup`, `update_watch`, `push_work_branches` and `read_pull_requests` choices"
        )
        self.assertRegex(
            setup,
            r"helpers may push their work branches.*the manager may create the "
            r"project's list of picks as one GitHub issue",
        )
        skill = self.read("SKILL.md")
        self.assertNotIn("Stop local-only work before external writes.", skill)
        self.assertRegex(
            skill,
            r"Push work branches and write the picks list only if the owner said yes",
        )
        self.assertRegex(
            skill, r"Never override protections, force-push \(except.*train branch"
        )
        answer = skill.split("## One merge answer\n")[1].split("\n## ")[0]
        self.assertRegex(answer, r"`merge`.*`~/\.goblins-ship\.json`.*stored answer")
        self.assertRegex(answer, r"`\"allowed\"` merges the reviewed commit once its")
        self.assertRegex(answer, r"Anything else, or no entry, asks for each commit")
        self.assertRegex(
            answer,
            r"Releases, spending, client approval, keys and messages to outsiders "
            r"always ask, and so does a deployment these settings do not name",
        )
        self.assertRegex(
            skill, r"setup yes counts as that permission for work branches only"
        )
        rules = self.read("github.md")
        train = rules.split("## Keep a release focused")[0]
        self.assertNotIn("end of the day", train)
        self.assertNotRegex(train, r"(?i)\brebase each")
        for rule in (
            r"helper pushes its own work branch `work/<topic>`",
            r"every commit and message in `origin/<default>\.\.HEAD`",
            r"keys, credentials and private notes",
            r"client names and private paths",
            r"never force-push a work branch",
            r"push nothing until they are out, rewriting only commits not yet pushed",
            r"already pushed, stop and tell the owner to rotate it",
            (
                r"`on: push` trigger with no `branches`, `branches-ignore`, `tags` or"
                r" `tags-ignore` filter.*"
                r"`branches-ignore: \['work/\*\*', 'ceo/train-\*\*'\]` together with"
                r" `tags: \['\*\*'\]`, so tag pushes keep running,.*blocker"
            ),
            (
                r"`on: push` trigger whose branch filter still matches `work/\*\*` or"
                r" `ceo/train-\*\*`.*`branches: \['\*\*'\]`.*blocker"
            ),
            r"head or base moved, rebuild the train and test again",
            r"only allowed use of a force option",
            r"no pull request and start no CI",
            r"`git\.deploymentEnabled`.*`work/\*`.*`ceo/train-\*`",
            r"never push to a branch that deploys",
            r"GitHub issue.*the manager creates after the owner's yes",
            r"setup yes covers.*comments",
            r"only the manager edits the list",
            r"tips as they are.*onto the tip of the default branch.*`ceo/train-<date>-<time>`",
            r"never rebase, cherry-pick, copy or squash",
            r"left off.*merges the default branch into its work branch",
            r"Only when several reviewed branches must land together.*one merge train",
            r"once.*halve",
            r"Every landing, each green half included, follows the \[one merge answer\]",
            r"`--match-head-commit`",
            r"default branch is deploying",
            r"hold keeps the train's pull request open",
            r"close.*with the reason",
            r"`git push --force-with-lease=refs/heads/<train>:<recorded head> origin --delete <train>`",
            r"never `gh pr close --delete-branch`",
            r"landed as <commit>",
            r"`git fetch --prune`.*`git branch -a --no-merged origin/<default>`",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(train, rule)

    def test_the_guide_asks_before_writing_the_picks_list(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        self.assertRegex(
            guide,
            r"work branches are pushed and the picks list written only if you said"
            r" yes at setup",
        )

    def test_the_guide_says_what_the_check_writes(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        built = guide.split("### Work built but not live\n")[1].split("\n### ")[0]
        self.assertNotIn("changes nothing", built)
        self.assertRegex(built, r"changes no branch, file or setting")
        self.assertRegex(built, r"into the default branch")

    def test_the_guide_explains_work_branches_and_trains(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        section = guide.split("### Work branches and the merge train\n")[1].split(
            "\n### "
        )[0]
        for text in (
            r"only if you say yes at setup",
            r"`work/<topic>`",
            r"every commit",
            r"never force-pushed",
            r"GitHub issue",
            r"merged as they are.*merge commits",
            r"every landing.*\[who may merge\]\(#who-may-merge\)",
            r"Several reviewed branches that must land together",
            r"deploying",
            r"(?s)pushes nothing until they are out.*already pushed.*rotate",
            (
                r"`on: push` with no `branches`, `branches-ignore`, `tags` or"
                r" `tags-ignore` filter.*`branches-ignore`.*together with"
                r" `tags: \['\*\*'\]`, so tag pushes keep running,.*blocker"
            ),
            (
                r"branch filter still matches work or train branches.*"
                r"`branches: \['\*\*'\]`.*blocker"
            ),
        ):
            with self.subTest(text=text):
                self.assertRegex(section, text)


if __name__ == "__main__":
    unittest.main()
