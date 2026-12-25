"""Offline checks for owner-scoped GitHub search."""

import json
import subprocess
import unittest
from unittest.mock import patch

from goblins import github_pulls
from goblins.github_pulls import PullCoverageError, collect_open_pulls

USER = "user:sample-owner"
ORG = "org:sample-team"


def pull(number, repository="demo", owner="Sample-Owner"):
    return {
        "repository": {"name": repository, "owner": {"login": owner}},
        "number": number,
        "title": f"Change {number} ✓",
        "state": "OPEN",
    }


def response(data, headers="HTTP/2.0 200 OK"):
    return subprocess.CompletedProcess([], 0, headers + "\n\n" + json.dumps(data), "")


def coverage(total, item=None, headers="HTTP/2 200", **changes):
    items = [item or {"state": "open"}] if total else []
    return response(
        {"total_count": total, "incomplete_results": False, "items": items, **changes},
        headers,
    )


def repositories(login="Sample-Owner", kind="User", total=1):
    return coverage(total, {"owner": {"login": login, "type": kind}})


def page(nodes, total=None, next_cursor=None, **changes):
    return response(
        {
            "data": {
                "search": {
                    "nodes": nodes,
                    "issueCount": len(nodes) if total is None else total,
                    "pageInfo": {
                        "hasNextPage": next_cursor is not None,
                        "endCursor": next_cursor,
                    },
                    **changes,
                }
            }
        }
    )


@patch("subprocess.run")
class GitHubPullTests(unittest.TestCase):
    def test_identity_uses_only_the_current_github_com_login_and_account_type(
        self, request
    ):
        request.return_value = response(["Sample-Owner", "User"])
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
                subprocess.CompletedProcess([], 0, "HTTP/2 200\n\n" + body, "")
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

    def test_checks_are_read_only_on_request_and_never_guessed(self, request):
        for state, expected in (
            ("SUCCESS", "passed"),
            ("FAILURE", "failed"),
            ("ERROR", "failed"),
            ("PENDING", "running"),
            ("EXPECTED", "running"),
            (None, "none"),
            ("NEW_STATE", "unknown"),
            (7, None),
        ):
            rollup = state and {"state": state}
            head = {"nodes": [{"commit": {"statusCheckRollup": rollup}}]}
            answers = [repositories(), coverage(1), page([{**pull(1), "commits": head}])]
            with self.subTest(state=state):
                request.side_effect = answers
                if expected:
                    rows = collect_open_pulls([USER], with_checks=True)
                    self.assertEqual(rows[0]["checks"], expected)
                    self.assertIn("statusCheckRollup", str(request.call_args))
                else:
                    with self.assertRaisesRegex(PullCoverageError, "check state"):
                        collect_open_pulls([USER], with_checks=True)
                request.side_effect = answers
                self.assertNotIn("checks", collect_open_pulls([USER])[0])
                self.assertNotIn("statusCheckRollup", str(request.call_args))

    def test_rest_confirms_scope_and_graphql_supplies_each_identity(self, request):
        request.side_effect = [
            repositories("sample-team", "Organization"),
            coverage(1),
            page([pull(1, owner="sample-team")]),
            repositories(total=2),
            coverage(2),
            page([pull(1), pull(1, ".github")]),
        ]

        rows = collect_open_pulls([ORG, USER, "user:Sample-Owner"])

        self.assertEqual(
            rows,
            [
                {
                    "owner": owner,
                    "repository": repository,
                    "title": "Change 1 ✓",
                    "number": 1,
                }
                for owner, repository in (
                    ("Sample-Owner", ".github"),
                    ("Sample-Owner", "demo"),
                    ("sample-team", "demo"),
                )
            ],
        )
        for call, owner in zip(
            request.call_args_list, [ORG] * 3 + [USER] * 3, strict=True
        ):
            command = call.args[0]
            self.assertEqual(command[:2], ["gh", "api"])
            self.assertEqual(command[command.index("--hostname") + 1], "github.com")
            self.assertIn("--include", command)
            self.assertFalse(call.kwargs.get("shell"))
            self.assertTrue(call.kwargs["capture_output"])
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertGreater(call.kwargs["timeout"], 0)
            method = command[command.index("--method") + 1]
            if command[2] == "graphql":
                self.assertEqual(method, "POST")
                query = next(part for part in command if part.startswith("query="))
                self.assertIn("... on PullRequest", query)
                self.assertIn("repository { name owner { login } }", query)
                self.assertNotRegex(query, "mutation|body|url")
                self.assertIn(f"q={owner} is:pr is:open sort:created-asc", command)
            else:
                self.assertEqual(method, "GET")
                self.assertIn("per_page=1", command)
                projection = command[command.index("--jq") + 1]
                for field in ("total_count", "incomplete_results", "errors"):
                    self.assertIn(field, projection)
                self.assertNotRegex(projection, "url|body|title")
                suffix = (
                    "fork:true"
                    if command[2] == "search/repositories"
                    else "is:pr is:open"
                )
                self.assertIn(f"q={owner} {suffix}", command)

    def test_managed_user_search_keeps_the_enterprise_suffix(self, request):
        request.side_effect = [
            repositories("sample_team"),
            coverage(1),
            page([pull(1, owner="sample_team")]),
        ]
        self.assertEqual(
            collect_open_pulls(["user:sample_team"])[0]["owner"], "sample_team"
        )

    def test_pages_until_the_exact_total_including_full_final_pages(self, request):
        for total in (0, 100, 101, 200, 999):
            with self.subTest(total=total):
                items = [pull(n) for n in range(1, total + 1)]
                pages = [
                    page(
                        items[i : i + 100],
                        total,
                        str(i + 100) if i + 100 < total else None,
                    )
                    for i in range(0, total, 100)
                ]
                request.reset_mock()
                request.side_effect = [
                    repositories(),
                    coverage(total),
                    *(pages or [page([])]),
                ]

                rows = collect_open_pulls([USER])

                self.assertEqual(
                    [row["number"] for row in rows], list(range(1, total + 1))
                )
                self.assertEqual(request.call_count, 2 + max(1, len(pages)))
                for index, call in enumerate(request.call_args_list[3:], 1):
                    self.assertIn(f"after={index * 100}", call.args[0])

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

    def test_unverified_coverage_never_becomes_a_count(self, request):
        for result in (
            repositories(total=4000),
            repositories(kind="Organization"),
            repositories(login="different"),
            coverage(0),
            coverage(1, items=[{}]),
        ):
            request.side_effect = [result, coverage(0), page([])]
            with self.subTest(owner=result), self.assertRaises(PullCoverageError):
                collect_open_pulls([USER])
        for result in (
            coverage(1000),
            coverage(0, incomplete_results=True),
            coverage(0, errors=1),
            coverage(0, headers="HTTP/2 206"),
            coverage(0, headers='HTTP/2 200\nLink: <next>; rel="next"'),
            coverage(0, headers="HTTP/2 200\nX-GitHub-SSO: partial-results"),
            coverage(0, items=[{}]),
            coverage(1, items=[]),
            coverage(1, item={"state": "closed"}),
            coverage(False),
            coverage(-1),
            coverage("0"),
            coverage(0, incomplete_results=0),
            response({}),
            response(None),
            response({"total_count": 0, "items": []}),
        ):
            request.side_effect = [repositories(), result, page([])]
            with self.subTest(search=result), self.assertRaises(PullCoverageError):
                collect_open_pulls([USER])

    def test_partial_graphql_or_inconsistent_pages_discard_all_results(self, request):
        first = [pull(n) for n in range(1, 101)]
        start = page(first, 101, "next")
        good = {
            "data": {
                "search": {
                    "nodes": [],
                    "issueCount": 0,
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        }
        for total, *pages in (
            (0, response(good | {"errors": [{"message": "private"}]})),
            (0, response(good, "HTTP/2 200\nx-github-sso: partial-results")),
            (0, response(None)),
            (0, response({"data": None})),
            (0, page([], False)),
            (0, page([], next_cursor="more")),
            (0, page([], pageInfo={})),
            (1, page([], 1)),
            (1, page([pull(1)], 2)),
            (1, page([None])),
            (2, page([pull(1), pull(1, "Demo")])),
            (2, page([pull(1), pull(1, "second")])),
            (101, page(first, 101)),
            (101, page(first, 101, "")),
            (101, start, page([], 101)),
            (101, start, page([pull(1)], 101)),
            (101, start, page([pull(101)], 102)),
            (101, start, page([pull(101)], 101, "extra")),
            (
                201,
                page(first, 201, "next"),
                page([pull(i) for i in range(101, 201)], 201, "next"),
            ),
        ):
            request.side_effect = [repositories(), coverage(total), *pages]
            with (
                self.subTest(total=total),
                self.assertRaises(PullCoverageError) as caught,
            ):
                collect_open_pulls([USER])
            self.assertNotIn("private", str(caught.exception))

    def test_owner_without_visible_repositories_is_never_a_verified_zero(self, request):
        for owners, first in (
            ([USER], []),
            ([ORG], []),
            ([USER, ORG], [repositories(), coverage(1), page([pull(1)])]),
        ):
            request.side_effect = [*first, coverage(0), coverage(0), page([])]
            with (
                self.subTest(owners=owners),
                self.assertRaisesRegex(PullCoverageError, "no visible repositories"),
            ):
                collect_open_pulls(owners)

    def test_rejects_unverified_or_out_of_scope_pull_data(self, request):
        for change in (
            {"number": True},
            {"number": 0},
            {"number": "1"},
            {"title": None},
            {"title": " "},
            {"state": "CLOSED"},
            {"repository": None},
            {"repository": {"name": "demo"}},
            pull(1, owner="other"),
            pull(1, ".."),
            pull(1, "x/y"),
        ):
            request.side_effect = [
                repositories(),
                coverage(1),
                page([pull(1) | change]),
            ]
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
            request.side_effect = [
                repositories(),
                coverage(1),
                page([pull(1)]),
                failure,
            ]
            with (
                self.subTest(failure=failure),
                self.assertRaises(PullCoverageError) as caught,
            ):
                collect_open_pulls([USER, ORG])
            self.assertNotRegex(str(caught.exception), "sample|private")
            self.assertLess(len(str(caught.exception)), 80)
