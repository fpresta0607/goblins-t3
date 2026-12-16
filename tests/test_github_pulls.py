"""Offline checks for owner-scoped GitHub search."""

import json
import subprocess
import unittest
from unittest.mock import patch

from goblins import github_pulls
from goblins.github_pulls import PullCoverageError, collect_open_pulls

USER = "user:sample-owner"
ORG = "org:sample-team"
PROJECT = "Sample-Owner/demo"


def pull(number, project=PROJECT):
    url = f"https://github.com/{project}/pull/{number}"
    return {
        "repository_url": f"https://api.github.com/repos/{project}",
        "number": number,
        "title": f"Change {number} ✓",
        "state": "open",
        "html_url": url,
        "pull_request": {"html_url": url},
    }


def page(items, total=None, headers="HTTP/2.0 200 OK", **changes):
    data = {
        "total_count": len(items) if total is None else total,
        "incomplete_results": False,
        "items": items,
        **changes,
    }
    return subprocess.CompletedProcess([], 0, headers + "\n\n" + json.dumps(data), "")


def repositories(login="Sample-Owner", kind="User", total=1):
    return page([{"owner": {"login": login, "type": kind}}], total)


@patch("subprocess.run")
class GitHubPullTests(unittest.TestCase):
    def test_identity_uses_only_the_current_github_com_login_and_account_type(
        self, request
    ):
        request.return_value = subprocess.CompletedProcess(
            [], 0, '["Sample-Owner","User"]\n', ""
        )
        self.assertEqual(github_pulls.signed_in_owner(), USER)
        command = request.call_args.args[0]
        self.assertEqual(command[:3], ["gh", "api", "user"])
        self.assertEqual(command[command.index("--hostname") + 1], "github.com")
        self.assertEqual(command[command.index("--method") + 1], "GET")
        self.assertEqual(command[command.index("--jq") + 1], "[.login,.type]")
        self.assertEqual(request.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(request.call_args.kwargs["capture_output"])

    def test_failed_or_unverifiable_identity_never_exposes_the_response(self, request):
        for result in (
            FileNotFoundError("private"),
            subprocess.TimeoutExpired("private", 30),
            subprocess.CompletedProcess([], 1, "private", "private"),
            *(
                subprocess.CompletedProcess([], 0, body, "")
                for body in (
                    "private",
                    "null",
                    '["private","Organization"]',
                    '["private","Bot"]',
                    '["private extra","User"]',
                    '[null,"User"]',
                    '["private","User","unexpected"]',
                )
            ),
        ):
            request.side_effect = [result]
            with (
                self.subTest(result=type(result)),
                self.assertRaises(PullCoverageError) as caught,
            ):
                github_pulls.signed_in_owner()
            self.assertNotIn("private", str(caught.exception))

    def test_27_pulls_across_user_and_org_are_sorted_and_distinct(self, request):
        request.side_effect = [
            repositories("sample-team", "Organization"),
            page([pull(n, "sample-team/demo") for n in range(1, 15)]),
            repositories(),
            page([pull(n) for n in range(13, 0, -1)]),
        ]

        rows = collect_open_pulls([ORG, USER, "user:Sample-Owner"])

        self.assertEqual(
            rows,
            [
                {
                    "project": project,
                    "title": f"Change {n} ✓",
                    "number": n,
                    "url": f"https://github.com/{project}/pull/{n}",
                }
                for project, count in [(PROJECT, 13), ("sample-team/demo", 14)]
                for n in range(1, count + 1)
            ],
        )
        self.assertEqual(request.call_count, 4)
        for call, owner in zip(
            request.call_args_list, [ORG, ORG, USER, USER], strict=True
        ):
            command = call.args[0]
            self.assertEqual(command[:2], ["gh", "api"])
            self.assertEqual(command[command.index("--hostname") + 1], "github.com")
            self.assertEqual(command[command.index("--method") + 1], "GET")
            self.assertIn("--include", command)
            projection = command[command.index("--jq") + 1]
            self.assertIn("total_count", projection)
            self.assertIn("incomplete_results", projection)
            self.assertIn("errors", projection)
            self.assertFalse(call.kwargs.get("shell"))
            self.assertTrue(call.kwargs["capture_output"])
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertGreater(call.kwargs["timeout"], 0)
            if "search/repositories" in command:
                self.assertIn(f"q={owner} fork:true", command)
                self.assertIn("per_page=1", command)
                self.assertIn("login,type", projection)
            else:
                self.assertIn("search/issues", command)
                self.assertIn(f"q={owner} is:pr is:open", command)
                self.assertIn("per_page=100", command)
                self.assertIn("repository_url", projection)
                self.assertIn("pull_request", projection)
                self.assertNotIn("body", projection)

    def test_the_same_number_in_different_repositories_is_distinct(self, request):
        request.side_effect = [
            repositories(total=2),
            page([pull(1), pull(1, "Sample-Owner/.github")]),
        ]

        rows = collect_open_pulls([USER])

        self.assertEqual(
            [row["project"] for row in rows], ["Sample-Owner/.github", PROJECT]
        )

    def test_managed_user_search_keeps_the_enterprise_suffix(self, request):
        request.side_effect = [
            repositories("sample_team"),
            page([pull(1, "sample_team/demo")]),
        ]

        rows = collect_open_pulls(["user:sample_team"])

        self.assertEqual(rows[0]["project"], "sample_team/demo")
        self.assertIn("q=user:sample_team is:pr is:open", request.call_args.args[0])

    def test_pages_until_the_exact_total_including_full_final_pages(self, request):
        for total in (0, 100, 101, 200, 999):
            with self.subTest(total=total):
                items = [pull(n) for n in range(1, total + 1)]
                pages = [page(items[i : i + 100], total) for i in range(0, total, 100)]
                request.reset_mock()
                request.side_effect = [repositories(), *(pages or [page([])])]

                rows = collect_open_pulls([USER])

                self.assertEqual(
                    [row["number"] for row in rows], list(range(1, total + 1))
                )
                self.assertEqual(request.call_count, 1 + max(1, len(pages)))
                for index, call in enumerate(request.call_args_list[1:], 1):
                    self.assertIn(f"page={index}", call.args[0])

    def test_invalid_scope_rejects_the_whole_request_before_execution(self, request):
        for owners in (
            None,
            [],
            USER,
            [None],
            [""],
            ["sample-owner"],
            ["org:"],
            ["user:@me"],
            ["user:-first"],
            ["org:trailing-"],
            ["org:sample_team"],
            ["org:" + "x" * 40],
            [USER, "org:other is:closed"],
            ["org:sample-team\n"],
            ["repo:a/b"],
        ):
            with self.subTest(owners=owners), self.assertRaises(PullCoverageError):
                collect_open_pulls(owners)
        request.assert_not_called()

    def test_incomplete_search_never_returns_partial_rows(self, request):
        first = [pull(n) for n in range(1, 101)]
        for responses in (
            [repositories(total=4000)],
            [page([{}])],
            [page([]), page([pull(1)])],
            [repositories(kind="Organization")],
            [repositories(login="different")],
            [repositories(), page(first, 1000)],
            [repositories(), page(first, 1001)],
            [repositories(), page(first, 101), page([pull(101), pull(102)], 102)],
            [repositories(), page(first, 101), page([pull(1)], 101)],
            [repositories(), page(first, 101), page([], 101)],
            [repositories(), page([pull(1)], 2)],
            [repositories(), page([pull(1)], 0)],
            [repositories(), page([], incomplete_results=True)],
            [
                repositories(),
                page(first, 101),
                page([pull(101)], 101, incomplete_results=True),
            ],
        ):
            request.side_effect = responses
            with (
                self.subTest(responses=len(responses)),
                self.assertRaises(PullCoverageError),
            ):
                collect_open_pulls([USER])

    def test_owner_without_visible_repositories_is_never_a_verified_zero(self, request):
        first = [repositories(), page([pull(1)])]
        for owners, responses in (
            ([USER], [page([])]),
            ([ORG], [page([])]),
            ([USER, ORG], [*first, page([])]),
            ([USER, ORG], [repositories(), page([]), page([])]),
        ):
            # A trailing empty search would otherwise look like a verified zero.
            request.side_effect = [*responses, page([])]
            with (
                self.subTest(owners=owners),
                self.assertRaises(PullCoverageError) as caught,
            ):
                collect_open_pulls(owners)
            self.assertEqual(
                str(caught.exception), "An owner has no visible repositories to verify"
            )

    def test_owner_with_visible_repositories_and_no_pulls_is_zero(self, request):
        request.side_effect = [
            repositories(total=3),
            page([]),
            repositories("sample-team", "Organization"),
            page([]),
        ]

        self.assertEqual(collect_open_pulls([USER, ORG]), [])

    def test_invalid_responses_are_not_verified_empty_results(self, request):
        for body in (
            "sample-owner private payload",
            "null",
            "[]",
            "{}",
            '{"items":[],"total_count":0}',
            '{"incomplete_results":false,"items":[]}',
            '{"incomplete_results":false,"total_count":0}',
        ):
            response = subprocess.CompletedProcess([], 0, "HTTP/2 200\n\n" + body, "")
            request.side_effect = [repositories(), response]
            with (
                self.subTest(body=body),
                self.assertRaises(PullCoverageError) as caught,
            ):
                collect_open_pulls([USER])
            self.assertNotIn("sample-owner", str(caught.exception))
        for response in (
            page([], headers="HTTP/2 206"),
            page(
                [],
                headers="HTTP/2 200\nx-github-sso: partial-results; organizations=123",
            ),
            page(
                [],
                headers='HTTP/2 200\nLink: <https://api.github.com/search/issues?page=2>; rel="next"',
            ),
            page([], errors=[{"message": "private data"}]),
            page([], -1),
            page([], False),
            page([], "0"),
            page([], incomplete_results=0),
            page(None, 0),
            page([None]),
            page([{}]),
        ):
            request.side_effect = [repositories(), response]
            with self.subTest(response=response), self.assertRaises(PullCoverageError):
                collect_open_pulls([USER])

    def test_rejects_unverified_or_out_of_scope_pull_data(self, request):
        item = pull(1)
        for change in (
            {"number": True},
            {"number": 0},
            {"number": "1"},
            {"number": 2},
            {"title": None},
            {"title": " "},
            {"state": "closed"},
            {"pull_request": None},
            {"html_url": item["html_url"] + "?redirect=1"},
            {"repository_url": None},
            {"html_url": "https://example.org/Sample-Owner/demo/pull/1"},
            pull(1, "other/demo"),
            pull(1, "Sample-Owner/.."),
            pull(1, "Sample-Owner/x/y"),
        ):
            request.side_effect = [repositories(), page([item | change])]
            with self.subTest(change=change), self.assertRaises(PullCoverageError):
                collect_open_pulls([USER])

    def test_cli_failure_does_not_leak_output_or_return_the_first_owner(self, request):
        for failure in (
            FileNotFoundError("sample-team"),
            subprocess.TimeoutExpired(["gh", "sample-team"], 30),
            subprocess.CompletedProcess([], 1, "sample-team", "private data"),
            subprocess.CompletedProcess(
                [], 1, "", "rate limit exceeded for sample-team"
            ),
        ):
            request.side_effect = [repositories(), page([pull(1)]), failure]
            with (
                self.subTest(failure=failure),
                self.assertRaises(PullCoverageError) as caught,
            ):
                collect_open_pulls([USER, ORG])
            self.assertNotRegex(str(caught.exception), "sample|private")
            self.assertLess(len(str(caught.exception)), 80)
