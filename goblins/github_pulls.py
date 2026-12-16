"""Read open PRs visible to the existing authenticated GitHub CLI session."""

import json
import re
import subprocess

LOGIN = r"(?=.{1,39}\Z)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*"
SCOPE = re.compile(rf"org:{LOGIN}|user:{LOGIN}" r"(?:_[A-Za-z0-9]{3,8})?")
REPOSITORY = re.compile(
    r"https://api\.github\.com/repos/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)"
)
PAGE_SIZE = 100


class PullCoverageError(Exception):
    """The requested inventory could not be verified."""


def _request(endpoint, *arguments):
    command = [
        "gh",
        "api",
        endpoint,
        "--hostname",
        "github.com",
        "--method",
        "GET",
        *arguments,
    ]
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

    return result.stdout


def signed_in_owner() -> str:
    """Resolve only the current github.com account, without prompting for access."""
    response = _request("user", "--jq", "[.login,.type]")
    try:
        identity = json.loads(response)
    except (ValueError, RecursionError):
        raise PullCoverageError("Invalid GitHub identity") from None
    match identity:
        case [str(login), "User"] if SCOPE.fullmatch(f"user:{login}"):
            return f"user:{login.lower()}"
    raise PullCoverageError("Invalid GitHub identity")


def _search(endpoint, query, page, size):
    arguments = [
        "--include",
        "-f",
        f"q={query}",
        "-f",
        f"per_page={size}",
        "-f",
        f"page={page}",
    ]
    if endpoint == "issues":
        arguments.extend(["-f", "sort=created", "-f", "order=asc"])
        fields = "{state,number,title,repository_url,html_url,pull_request:{html_url:.pull_request.html_url}}"
    else:
        fields = "{owner:(.owner | {login,type})}"
    projection = (
        "{total_count,incomplete_results,errors:(.errors | length),"
        "items:(.items | arrays | map(" + fields + "))}"
    )
    response = _request(f"search/{endpoint}", *arguments, "--jq", projection)
    headers, _, body = response.partition("\n\n")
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
    match data:
        case {
            "incomplete_results": False,
            "total_count": total,
            "items": list(items),
        } if type(total) is int and total >= 0 and not data.get("errors"):
            remaining = total - (page - 1) * size
            if len(items) != min(size, remaining) or (
                remaining <= size and 'rel="next"' in headers
            ):
                raise PullCoverageError("Inconsistent GitHub pagination")
            return total, items
        case _:
            raise PullCoverageError("Incomplete GitHub search")


def _pull_row(item, login):
    match item:
        case {
            "state": "open",
            "repository_url": str(repository),
            "number": number,
            "title": str(title),
            "html_url": str(url),
            "pull_request": {"html_url": pull_url},
        }:
            source = REPOSITORY.fullmatch(repository)
            if (
                source
                and source[1].lower() == login
                and source[2] not in (".", "..")
                and type(number) is int
                and number > 0
                and title.strip()
            ):
                project = f"{source[1]}/{source[2]}"
                if url == pull_url == f"https://github.com/{project}/pull/{number}":
                    return {
                        "project": project,
                        "title": title,
                        "number": number,
                        "url": url,
                    }
    raise PullCoverageError("Invalid GitHub pull request")


def collect_open_pulls(owners: list[str]) -> list[dict]:
    """Verify search totals within gh's access. GitHub can omit inaccessible repos."""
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
        count, sample = _search("repositories", f"{scope} fork:true", 1, 1)
        if count >= 4000:
            raise PullCoverageError("GitHub repository search limit reached")
        if not sample:
            raise PullCoverageError("An owner has no visible repositories to verify")
        match sample[0]:
            case {"owner": {"login": str(name), "type": account_type}}:
                expected = "User" if kind == "user" else "Organization"
                if name.lower() != login or account_type != expected:
                    raise PullCoverageError("GitHub owner mismatch")
            case _:
                raise PullCoverageError("Unknown GitHub owner")

        total = None
        page = 1
        seen = set()
        while True:
            current, items = _search(
                "issues", f"{scope} is:pr is:open", page, PAGE_SIZE
            )
            if current >= 1000:
                raise PullCoverageError("GitHub pull search limit reached")
            if total is not None and total != current:
                raise PullCoverageError("GitHub search total changed")
            total = current
            for item in items:
                row = _pull_row(item, login)
                key = row["project"].lower(), row["number"]
                seen.add(key)
                rows[key] = row
            if len(seen) != min(page * PAGE_SIZE, total):
                raise PullCoverageError("Duplicate GitHub search results")
            if len(seen) == total:
                break
            page += 1
        if len({project for project, _ in seen}) > count:
            raise PullCoverageError("Inconsistent GitHub repository count")
    return [rows[key] for key in sorted(rows)]
