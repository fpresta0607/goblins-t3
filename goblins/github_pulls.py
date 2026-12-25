"""Read open PRs visible to the existing authenticated GitHub CLI session."""

import json
import re
import subprocess

LOGIN = r"(?=.{1,39}\Z)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*"
SCOPE = re.compile(rf"org:{LOGIN}|user:{LOGIN}" r"(?:_[A-Za-z0-9]{3,8})?")
PULL_QUERY = """query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: 100, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest { number title state repository { name owner { login } } } }
  }
}"""
CHECKS_FIELD = "commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }"
CHECKS = {
    "SUCCESS": "passed",
    "FAILURE": "failed",
    "ERROR": "failed",
    "PENDING": "running",
    "EXPECTED": "running",
}


class PullCoverageError(Exception):
    """The requested inventory could not be verified."""


def _request(endpoint, *arguments):
    method = "POST" if endpoint == "graphql" else "GET"
    command = ["gh", "api", endpoint, "--hostname", "github.com"]
    command.extend(["--method", method, "--include", *arguments])
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
    except FileNotFoundError:
        raise PullCoverageError("GitHub CLI unavailable") from None
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise PullCoverageError("GitHub request failed") from None
    if result.returncode:
        if "rate limit" in result.stderr.lower() or "HTTP 429" in result.stderr:
            raise PullCoverageError("GitHub rate limit reached")
        raise PullCoverageError("GitHub request failed")

    headers, _, body = result.stdout.partition("\n\n")
    headers = headers.lower()
    if (
        not re.match(r"http/\d+(?:\.\d+)? 200\b", headers)
        or "\nx-github-sso:" in headers
    ):
        raise PullCoverageError("Incomplete GitHub response")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise PullCoverageError("Invalid GitHub response") from None
    if isinstance(data, dict) and data.get("errors"):
        raise PullCoverageError("Incomplete GitHub response")
    return data, headers


def signed_in_owner() -> str:
    """Resolve only the current github.com account, without prompting for access."""
    identity, _ = _request("user", "--jq", "[.login,.type]")
    match identity:
        case [str(login), "User"] if SCOPE.fullmatch(f"user:{login}"):
            return f"user:{login.lower()}"
    raise PullCoverageError("Invalid GitHub identity")


def _coverage(endpoint, query):
    """REST exposes incomplete_results, which GraphQL search lacks."""
    fields = "{state}" if endpoint == "issues" else "{owner:(.owner | {login,type})}"
    data, headers = _request(
        f"search/{endpoint}",
        "-f",
        f"q={query}",
        "-f",
        "per_page=1",
        "--jq",
        "{total_count,incomplete_results,errors:(.errors | length),"
        "items:(.items | arrays | map(" + fields + "))}",
    )
    match data:
        case {
            "incomplete_results": False,
            "total_count": total,
            "items": list(items),
        } if type(total) is int and total >= 0:
            if len(items) == min(1, total) and (
                total > 1 or 'rel="next"' not in headers
            ):
                return total, items[0] if items else None
    raise PullCoverageError("Incomplete GitHub search")


def _open_pulls(query, total, with_checks):
    asked = PULL_QUERY
    if with_checks:
        asked = asked.replace("title state", f"title state {CHECKS_FIELD}")
    fields = ("-f", f"query={asked}", "-f", f"q={query} sort:created-asc")
    cursors = set()
    after = []
    for start in range(0, total or 1, 100):
        data, _ = _request("graphql", *fields, *after)
        match data:
            case {
                "data": {
                    "search": {
                        "issueCount": count,
                        "nodes": list(nodes),
                        "pageInfo": {"hasNextPage": more, "endCursor": cursor},
                    }
                }
            } if type(count) is int and count == total:
                remaining = total - start
                if len(nodes) != min(100, remaining) or more is not (remaining > 100):
                    raise PullCoverageError("Inconsistent GitHub pagination")
                if more:
                    if not isinstance(cursor, str) or not cursor or cursor in cursors:
                        raise PullCoverageError("Invalid GitHub cursor")
                    cursors.add(cursor)
                    after = ["-f", f"after={cursor}"]
                yield from nodes
            case _:
                raise PullCoverageError("Incomplete GitHub search")


def _check_state(item):
    match item:
        case {"commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}}:
            return "none"
        case {
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": str(state)}}}]}
        }:
            return CHECKS.get(state, "unknown")
    raise PullCoverageError("Invalid GitHub check state")


def _pull_row(item, login):
    match item:
        case {
            "state": "OPEN",
            "repository": {"name": str(repository), "owner": {"login": str(owner)}},
            "number": number,
            "title": str(title),
        } if (
            owner.lower() == login
            and owner.isascii()
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repository)
            and repository not in (".", "..")
            and type(number) is int
            and 0 < number <= 2**31 - 1
            and title.strip()
        ):
            return {
                "owner": owner,
                "repository": repository,
                "number": number,
                "title": title,
            }
    raise PullCoverageError("Invalid GitHub pull request")


def collect_open_pulls(owners: list[str], with_checks: bool = False) -> list[dict]:
    """Verify search totals within gh's access. GitHub can omit inaccessible repos.

    Reading the checks at each head needs more access, so only on request.
    """
    if (
        not isinstance(owners, list)
        or not owners
        or any(
            not isinstance(owner, str) or not SCOPE.fullmatch(owner) for owner in owners
        )
    ):
        raise PullCoverageError("Invalid GitHub owner scope")

    rows = {}
    for scope in dict.fromkeys(owner.lower() for owner in owners):
        kind, login = scope.split(":")
        # Search only considers up to 4,000 repositories, even for a small PR result.
        count, sample = _coverage("repositories", f"{scope} fork:true")
        if count >= 4000:
            raise PullCoverageError("GitHub repository search limit reached")
        expected = "User" if kind == "user" else "Organization"
        match sample:
            case None:
                raise PullCoverageError(
                    "An owner has no visible repositories to verify"
                )
            case {"owner": {"login": str(name), "type": account_type}} if (
                name.isascii()
            ):
                if name.lower() != login or account_type != expected:
                    raise PullCoverageError("GitHub owner mismatch")
            case _:
                raise PullCoverageError("Unknown GitHub owner")

        query = f"{scope} is:pr is:open"
        total, sample = _coverage("issues", query)
        if total >= 1000:
            raise PullCoverageError("GitHub pull search limit reached")
        if total and sample != {"state": "open"}:
            raise PullCoverageError("Invalid GitHub pull sample")
        repositories = set()
        for item in _open_pulls(query, total, with_checks):
            row = _pull_row(item, login)
            if with_checks:
                row["checks"] = _check_state(item)
            repository = row["repository"].lower()
            key = login, repository, row["number"]
            if key in rows:
                raise PullCoverageError("Duplicate GitHub search results")
            rows[key] = row
            repositories.add(repository)
        if len(repositories) > count:
            raise PullCoverageError("Inconsistent GitHub repository count")
    return [rows[key] for key in sorted(rows)]
