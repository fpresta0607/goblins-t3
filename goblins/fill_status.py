"""Fill status.html from one JSON file, without page scripts or raw HTML.

Only approved, non-sample snapshots use the signed-in GitHub account.
"""

import json
import os
import re
import stat
import sys
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from html import escape
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from types import ModuleType, SimpleNamespace
from xml.etree import ElementTree

TEMPLATE_PATH = Path(__file__).resolve().with_name("status.html")
TEMPLATE = TEMPLATE_PATH.read_text(encoding="utf-8")
BODY = TEMPLATE.split("<body>")[1].split("</body>")[0]
SECTIONS = ("usage", "github")
STATES = {
    "is-normal",
    "is-warning",
    "is-waiting",
    "is-failed",
    "is-match",
    "is-unknown",
}
UNKNOWN = "Not available"
CHECKS_UNKNOWN = "Not verified"
LIMITS_POINTER = "See T3 Usage for details."
LARGEST_NUMBER = 10**12
PullKey = tuple[str, str, int]
INCOMPLETE = "Incomplete. Some GitHub results could not be verified."
UNSAFE_TEXT = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufffe\uffff]"
)


class InputError(ValueError):
    """Describe invalid input by its location, without repeating private values."""


class CoverageError(Exception):
    """Give a safe reason why the full pull request list could not be verified."""


def is_verified(field: str, values: dict) -> bool:
    value = values.get(field, "")
    if field.endswith("_PERCENT"):
        return bool(
            re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?", value) and Decimal(value) <= 100
        )
    if field.endswith("_URL"):
        return value.startswith("https://github.com/")
    return bool(value)


def render(facts: dict, show: tuple[str, ...] = ()) -> str:
    """Fill the template body once, escaping every value."""

    def rows(block: str, values: dict) -> str:
        def value(match: re.Match) -> str:
            marker, name, content, field = match.groups()
            if marker == "when":
                return rows(content, values) if is_verified(name, values) else ""
            if marker == "repeat":
                return "".join(
                    rows(content, values | row) for row in values.get(name, [])
                )
            if field.endswith("_STATE_CLASS"):
                state = values.get(field)
                return state if state in STATES else "is-unknown"
            return escape(values.get(field, UNKNOWN))

        return re.sub(
            r"<!-- (repeat|when) (\w+): start -->(.*?)<!-- \1 \2: end -->"
            r"|\{\{([A-Z_]+)\}\}",
            value,
            block,
            flags=re.DOTALL,
        )

    markup = BODY
    while "<template" in markup:
        markup = re.sub(
            r'<template data-consent="([a-z ]+)">((?:(?!<template).)*?)</template>',
            lambda part: part[2] if set(part[1].split()) & set(show) else "",
            markup,
            flags=re.DOTALL,
        )
    return rows(markup, facts)


def plain_text(facts: dict, show: tuple[str, ...] = ()) -> str:
    """Write the visible facts as text, in page order."""
    line_tags = {"h1", "h2", "h3", "p", "tr", "summary", "small", "caption", "dt", "dd"}
    lines = []

    def walk(element: ElementTree.Element) -> None:
        if element.find("pre") is not None:
            return
        texts = [element.text, *(child.tail for child in element)]
        has_text = any(text and text.strip() for text in texts)
        is_line = element.tag in line_tags or element.get("class") in ("spread", "ask")
        is_line |= element.tag == "li" and element.get("class") == "tile"
        is_line |= element.find("span") is not None and element.find("b") is not None
        is_line |= element.find("a") is not None
        if element.tag != "header" and (has_text or is_line):
            parts = [" ".join(text.split()) for text in element.itertext()]
            line = (" " if has_text else " | ").join(filter(None, parts))
            lines.append(f"\n{line.upper()}" if element.tag == "h2" else line)
        else:
            for child in element:
                walk(child)

    snapshot = ElementTree.fromstring(render(facts, show))
    for parent in list(snapshot.iter()):
        for bar in parent.findall("svg"):
            parent.remove(bar)
    for link in snapshot.iter("a"):
        link.text = f"{link.text} {link.get('href')}"
    walk(snapshot)
    return "\n".join(lines)


def document(facts: dict, show: tuple[str, ...] = ()) -> str:
    """Return the complete page without template comments."""
    head, tail = TEMPLATE.split(BODY)
    head = re.sub(r"<!--.*?-->\n?", "", head, flags=re.DOTALL)
    summary = {"PLAIN_TEXT_SUMMARY": plain_text(facts, show)}
    return head + render(facts | summary, show) + tail


def read_object(
    value: object, path: str, required: set[str], optional: set[str]
) -> dict:
    if not isinstance(value, dict):
        raise InputError(f"{path}: expected an object")
    if missing := required - value.keys():
        raise InputError(f"{path}: missing {', '.join(sorted(missing))}")
    if value.keys() - required - optional:
        raise InputError(f"{path}: has an unknown key")
    return value


def read_list(value: object, path: str) -> list | None:
    if value is not None and not isinstance(value, list):
        raise InputError(f"{path}: expected a list or null")
    return value


def read_text(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{path}: expected text")
    line = " ".join(value.split())
    if UNSAFE_TEXT.search(line):
        raise InputError(f"{path}: has a control character")
    return line


def read_number(value: object, path: str, high: int = LARGEST_NUMBER) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise InputError(f"{path}: expected a number")
    if not 0 <= value <= high:
        raise InputError(f"{path}: is out of range")
    return Decimal(value)


def read_count(value: object, path: str) -> int:
    if not isinstance(value, int):
        raise InputError(f"{path}: expected a whole number")
    return int(read_number(value, path))


def read_amount(value: object, path: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]+)?", value):
        return Decimal(value)
    raise InputError(f"{path}: expected a decimal amount as text, or null")


def read_moment(value: object, path: str) -> datetime | None:
    """Read an ISO time with an offset, or return None for other text."""
    line = read_text(value, path)
    if not re.match(r"[0-9]{4}-?[0-9]{2}", line):
        return None
    try:
        moment = datetime.fromisoformat(
            line.removesuffix("Z") + "+00:00" if line.endswith("Z") else line
        )
    except ValueError:
        raise InputError(f"{path}: is not a valid ISO time") from None
    if moment.utcoffset() is None:
        raise InputError(f"{path}: needs a UTC offset")
    return moment


def format_clock(moment: datetime) -> str:
    zone = "" if moment.utcoffset() else " UTC"
    return f"{moment.hour % 12 or 12}:{moment:%M %p}{zone}"


def read_time(value: object, path: str, is_snapshot: bool = False) -> str:
    """Show an ISO time at its own offset, or keep text that is already formatted."""
    moment = read_moment(value, path)
    if moment is None:
        return read_text(value, path)
    day = f"{moment:%b} {moment.day}"
    if not is_snapshot:
        return f"{day}, {format_clock(moment)}"
    offset = moment.strftime("%z")
    zone = f" UTC{offset[:3]}:{offset[3:5]}" if moment.utcoffset() else ""
    return f"{day}, {moment.year}, {format_clock(moment)}{zone}"


def read_away_time(value: object, snapshot_time: object) -> str:
    """Show when the owner left, with the date unless it is the snapshot's own day."""
    moment = read_moment(value, "away_since")
    if moment is None:
        raise InputError("away_since: expected an ISO time with a UTC offset")
    snapshot = read_moment(snapshot_time, "snapshot_time")
    if snapshot and moment > snapshot:
        raise InputError("away_since: is later than the snapshot")
    if snapshot and moment.date() == snapshot.date():
        return format_clock(moment)
    return f"{moment:%b} {moment.day}, {format_clock(moment)}"


def format_number(value: Decimal) -> str:
    return f"{value:,.1f}".removesuffix(".0")


def format_percent(part: Decimal, whole: Decimal = Decimal(100)) -> str:
    return f"{part / whole * 100:.1f}".removesuffix(".0")


def need_facts(value: object) -> dict:
    needs = read_list(value, "needs")
    if not needs:
        return {
            "DECISION_COUNT": UNKNOWN if needs is None else "0",
            "ACTION_EMPTY": UNKNOWN if needs is None else "Nothing needs you.",
        }
    rows = []
    projects = set()
    for index, need in enumerate(needs):
        path = f"needs[{index}]"
        need = read_object(need, path, {"project", "text"}, set())
        project = read_text(need["project"], f"{path}.project")
        if project.casefold() in projects:
            raise InputError(f"{path}: supply one action per project")
        projects.add(project.casefold())
        rows.append(
            {
                "ACTION_PROJECT": project,
                "ACTION_TITLE": read_text(need["text"], f"{path}.text"),
            }
        )
    return {"action": rows, "DECISION_COUNT": str(len(rows))}


def check_facts(pull: dict, path: str) -> dict:
    counts = {
        name: read_count(pull[name], f"{path}.{name}")
        for name in ("passed", "failed", "running")
        if pull.get(name) is not None
    }
    if not counts:
        return {"PR_STATE": CHECKS_UNKNOWN}
    if len(counts) < 3:
        raise InputError(f"{path}: give passed, failed and running together")
    total = sum(counts.values())
    if not total:
        return {"PR_STATE": "No checks"}
    if counts["failed"]:
        state, state_class = "Failing", "is-failed"
    elif counts["running"]:
        state, state_class = "Running", "is-waiting"
    else:
        state, state_class = "Passed", "is-match"
    return {
        "PR_STATE": state,
        "PR_STATE_CLASS": state_class,
        "PR_CHECKS": ", ".join(
            f"{amount} {name}" for name, amount in counts.items() if amount
        ),
        "PR_PASSED_PERCENT": format_percent(Decimal(counts["passed"]), Decimal(total)),
    }


def count_of(amount: int, noun: str) -> str:
    return f"{amount:,} {noun}" + ("" if amount == 1 else "s")


def pull_key(pull: dict) -> PullKey | None:
    owner, repository, number = map(pull.get, ("owner", "repository", "number"))
    if (
        isinstance(owner, str)
        and re.fullmatch(
            r"(?=.{1,39}\Z)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?:_[A-Za-z0-9]{3,8})?", owner
        )
        and isinstance(repository, str)
        and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repository)
        and repository not in (".", "..")
        and type(number) is int
        and 0 < number <= 2**31 - 1
    ):
        return owner.lower(), repository.lower(), number
    return None


def pull_link(pull: dict) -> str:
    return "https://github.com/{owner}/{repository}/pull/{number}".format_map(pull)


def collect_pulls(
    owners: list[str], source: ModuleType | SimpleNamespace | None
) -> dict[PullKey, dict]:
    """Return every open pull request in scope, or raise CoverageError."""
    if source is None:
        try:
            source = import_module("github_pulls")
        except ModuleNotFoundError as error:
            if error.name != "github_pulls":
                raise
            raise CoverageError("Unavailable. GitHub reader missing.") from None
    if not all(
        isinstance(owner, str) and source.SCOPE.fullmatch(owner) for owner in owners
    ):
        raise InputError("github_owners: expected user:NAME or org:NAME entries")
    try:
        account = source.signed_in_owner()
    except source.PullCoverageError:
        raise CoverageError("Unavailable. Could not verify GitHub sign-in.") from None
    scopes = {account: account}
    for owner in owners:
        scopes.setdefault(owner.lower(), owner)
    try:
        pulls = source.collect_open_pulls(list(scopes.values()))
    except source.PullCoverageError:
        raise CoverageError(INCOMPLETE) from None
    logins = {scope.split(":")[1] for scope in scopes}
    verified = {}
    if not isinstance(pulls, list):
        raise CoverageError(INCOMPLETE)
    for pull in pulls:
        key = pull_key(pull) if isinstance(pull, dict) else None
        if not key or key[0] not in logins or key in verified:
            raise CoverageError(INCOMPLETE)
        url = pull_link(pull)
        title = pull.get("title")
        if (
            not isinstance(title, str)
            or not title.strip()
            or pull.get("url", url) != url
        ):
            raise CoverageError(INCOMPLETE)
        verified[key] = {
            "PR_PROJECT": f"{pull['owner']}/{pull['repository']}",
            "PR_NUMBER": str(key[2]),
            "PR_URL": url,
            "PR_TITLE": " ".join(UNSAFE_TEXT.sub(" ", title).split()) or "Untitled",
        }
    return verified


def pull_facts(
    value: object, owners: list[str] | None, source: ModuleType | SimpleNamespace | None
) -> dict:
    listed = read_list(value, "pulls")
    warnings = []
    hints = {}
    conflicts = set()
    optional = {"owner", "repository", "number", "url", "passed", "failed", "running"}
    for index, pull in enumerate(listed or []):
        path = f"pulls[{index}]"
        pull = read_object(pull, path, {"project", "title"}, optional)
        key = pull_key(pull)
        label = read_text(pull["project"], f"{path}.project")
        if re.search(r"[/\\@]", label):
            label = "/".join(key[:2]) if key else UNKNOWN
        row = {
            "PR_PROJECT": label,
            "PR_TITLE": read_text(pull["title"], f"{path}.title"),
            "PR_STATE": CHECKS_UNKNOWN,
        }
        checks = check_facts(pull, path)
        if pull.get("url") is not None:
            if key and pull["url"] == (url := pull_link(pull)):
                row.update(PR_URL=url, PR_NUMBER=str(key[2]))
            else:
                warnings.append(f"{path}.url: not verified, link left out")
                if key:
                    conflicts.add(key)
        if not key or key not in hints:
            hints[key or index] = index, row, checks
            continue
        _, previous, results = hints[key]
        if checks != results:
            conflicts.add(key)
        if label != previous["PR_PROJECT"]:
            previous["PR_PROJECT"] = "/".join(key[:2])

    note = "Unavailable. GitHub lookup is off."
    verified = None
    if owners is not None:
        try:
            verified = collect_pulls(owners, source)
        except CoverageError as error:
            note = str(error)
            status = "incomplete" if note == INCOMPLETE else "unavailable"
            warnings.append(f"pulls: GitHub list {status}, no total shown")

    active = {}
    for key, (index, row, checks) in hints.items():
        if verified is None:
            if key in conflicts:
                row.pop("PR_URL", None)
            active[key] = row
        elif key in verified:
            current = verified[key] | {"PR_PROJECT": row["PR_PROJECT"]}
            active[key] = current | (
                {"PR_STATE": CHECKS_UNKNOWN} if key in conflicts else checks
            )
        else:
            warnings.append(f"pulls[{index}]: not open in the chosen scope, left out")
    labels = {
        (key[:2], row["PR_PROJECT"].casefold())
        for key, row in active.items()
        if isinstance(key, tuple)
    }
    uses = Counter(label for _, label in labels)
    for key, row in active.items():
        if isinstance(key, tuple) and uses[row["PR_PROJECT"].casefold()] > 1:
            row["PR_PROJECT"] = "/".join(key[:2])
    if conflicts:
        warnings.append(
            "pulls: conflicting identity or check results, affected checks withheld"
        )
    if verified is not None:
        facts = scope_facts(active, verified, warnings)
        if len(active) != len(hints):
            facts["PR_SCOPE"] += " Unmatched hints (Not verified) were left out."
        return facts
    facts = {
        "pull": list(active.values()),
        "OPEN_PR_COUNT": "-",
        "OPEN_PR_NOTE": note,
        "PR_HEADING": "Active work (unverified)" if listed else "Open pull requests",
        "warnings": warnings,
    }
    if not listed:
        facts["PR_EMPTY"] = UNKNOWN if listed is None else "No pull requests listed."
    return facts


def scope_facts(
    active: dict, verified: dict[PullKey, dict], warnings: list[str]
) -> dict:
    """Put active work first, then every other open pull request by project."""
    names = {}
    groups = {}
    for key, row in verified.items():
        if key in active:
            names.setdefault(key[:2], active[key]["PR_PROJECT"])
        else:
            groups.setdefault(key[:2], []).append(row)
    remaining = len(verified) - len(active)
    projects = {key[:2] for key in verified}
    coverage = count_of(len(projects), "visible project")
    scope = "Counts only repositories the connected GitHub account can see."
    note = f"In {coverage}" if verified else ""
    if active:
        scope = f"{coverage}. {scope}"
        note = f"{len(active):,} active"
        failing = sum(row["PR_STATE"] == "Failing" for row in active.values())
        if failing:
            note += f", {failing:,} failing"
        if remaining:
            note += f" · {remaining:,} older"
    facts = {
        "pull": list(active.values()),
        "PR_HEADING": "Open pull requests",
        "OPEN_PR_COUNT": f"{len(verified):,}",
        "OPEN_PR_NOTE": note,
        "oldergroup": [
            {
                "PR_GROUP": names.get(project, rows[0]["PR_PROJECT"]),
                "older": rows,
            }
            for project, rows in groups.items()
        ],
        "PR_SCOPE": scope,
        "warnings": warnings,
    }
    if not verified:
        return facts | {"PR_EMPTY": "No open pull requests found."}
    if remaining:
        kind = "older" if active else "open"
        facts["PR_OLDER"] = (
            f"{remaining:,} {kind}, in {count_of(len(groups), 'project')}"
        )
    return facts


def share_facts(field: str, left: Decimal, total_value: object, path: str) -> dict:
    if total_value is None:
        return {field: f"{format_number(left)} left"}
    total = read_number(total_value, path)
    if total == 0 or left > total:
        raise InputError(f"{path}: is zero or smaller than the amount left")
    is_low = left * 4 <= total
    return {
        field: f"{format_number(left)} of {format_number(total)} left"
        + (" (low)" if is_low else ""),
        f"{field}_PERCENT": format_percent(left, total),
        f"{field}_STATE_CLASS": "is-warning" if is_low else "is-normal",
    }


def account_facts(value: object) -> dict:
    accounts = read_list(value, "accounts")
    if not accounts:
        return {
            "ACCOUNT_NOTE": f"Limits are not available. {LIMITS_POINTER}"
            if accounts is None
            else "No connected accounts."
        }
    rows, gaps = [], []
    for index, account in enumerate(accounts):
        path = f"accounts[{index}]"
        account = read_object(account, path, {"name"}, {"approved", "limits"})
        if account.get("approved") is not True:
            continue
        name = read_text(account["name"], f"{path}.name")
        windows = read_list(account.get("limits"), f"{path}.limits")
        if not windows:
            gaps.append(name)
            continue
        limits = []
        for position, limit in enumerate(windows):
            place = f"{path}.limits[{position}]"
            limit = read_object(limit, place, {"window"}, {"left_percent", "resets"})
            window = read_text(limit["window"], f"{place}.window")
            if limit.get("left_percent") is None:
                gaps.append(f"{name} ({window})")
                continue
            left = read_number(limit["left_percent"], f"{place}.left_percent", 100)
            is_low = left <= 25
            row = {
                "LIMIT_WINDOW": window,
                "LIMIT_LEFT": f"{format_number(left)}% left"
                + (" (low)" if is_low else ""),
                "LIMIT_LEFT_PERCENT": format_percent(left),
                "LIMIT_STATE_CLASS": "is-warning" if is_low else "is-normal",
            }
            if limit.get("resets") is not None:
                row["LIMIT_RESET"] = read_time(limit["resets"], f"{place}.resets")
            limits.append(row)
        if limits:
            rows.append({"ACCOUNT_NAME": name, "limit": limits})
    facts = {
        "account": rows,
        "ACCOUNTS": "Verified" if rows else "",
        "ACCOUNT_NOTE": LIMITS_POINTER,
    }
    if gaps:
        facts["ACCOUNT_NOTE"] = (
            f"Limits not available for {', '.join(gaps)}. {LIMITS_POINTER}"
        )
    return facts


def format_amount(amount: Decimal | None, currency: str) -> str:
    if amount is None:
        return UNKNOWN
    prefix = "$" if currency == "USD" else f"{currency} "
    return f"{'-' if amount < 0 else ''}{prefix}{abs(amount):,.2f}"


def month_facts(months: list[tuple[date, Decimal | None]], currency: str) -> dict:
    """Compare reported monthly nets, oldest first and the current month last."""
    if all(net is None for _, net in months[:-1]):
        return {
            "COST_MONTHS_NOTE": "Monthly chart not available. "
            "No earlier month has verified coverage."
        }
    peak = max(net for _, net in months if net is not None)
    rows = []
    for month, net in months:
        row = {"MONTH_LABEL": f"{month:%b}"}
        if net is not None:
            share = format_percent(max(net, Decimal(0)), peak) if peak > 0 else "0"
            row |= {"MONTH_NET": format_amount(net, currency), "MONTH_PERCENT": share}
        rows.append(row)
    rows[-1]["MONTH_LABEL"] += " MTD"
    first, last = months[0][0], months[-1][0]
    start = f"{first:%b}" if first.year == last.year else f"{first:%b %Y}"
    return {"month": rows, "COST_MONTHS_RANGE": f"{start} to {last:%b %Y}"}


def read_months(value: object, path: str) -> list[tuple[date, Decimal | None]]:
    months = []
    for index, entry in enumerate(read_list(value, path) or []):
        place = f"{path}[{index}]"
        entry = read_object(entry, place, {"month", "net"}, set())
        label = re.fullmatch(
            r"([1-9][0-9]{3})-(0[1-9]|1[0-2])",
            read_text(entry["month"], f"{place}.month"),
        )
        if not label:
            raise InputError(f"{place}.month: expected YYYY-MM")
        month = date(int(label[1]), int(label[2]), 1)
        months.append((month, read_amount(entry["net"], f"{place}.net")))
    positions = [month.year * 12 + month.month for month, _ in months]
    if not 4 <= len(months) <= 6 or any(
        later - earlier != 1 for earlier, later in pairwise(positions)
    ):
        raise InputError(f"{path}: expected 4 to 6 consecutive months")
    return months


def project_facts(
    value: object, path: str, net: Decimal | None, prior: Decimal | None, currency: str
) -> dict | None:
    """Return the breakdown, or None if it does not add up to the reported net."""
    rows, nets, priors = [], [], []
    for index, project in enumerate(read_list(value, path) or []):
        place = f"{path}[{index}]"
        project = read_object(project, place, {"name", "net"}, {"prior"})
        row = {"COST_PROJECT": read_text(project["name"], f"{place}.name")}
        for key, field, figures in (
            ("net", "COST_PROJECT_NET", nets),
            ("prior", "COST_PROJECT_PRIOR", priors),
        ):
            figure = read_amount(project.get(key), f"{place}.{key}")
            figures.append(figure)
            if figure is not None:
                row[field] = format_amount(figure, currency)
        rows.append(row)
    if not rows:
        return {}
    if None in nets or sum(nets) != net:
        return None
    if any(amount is not None for amount in priors) and (
        None in priors or sum(priors) != prior
    ):
        return None
    return {"project": rows, "COST_PROJECTS": "Verified"}


def payer_facts(value: object, path: str, snapshot_date: date | None) -> dict:
    notes = {
        "comparison": "COST_COMPARISON",
        "estimate": "COST_RANGE",
        "savings": "COST_SAVINGS",
        "warning": "COST_WARNING",
    }
    optional = {
        "minutes_left",
        "minutes_total",
        "projects",
        "coverage",
        "verified_days",
        *notes,
    }
    payer = read_object(value, path, {"name", "currency", "months"}, optional)
    currency = read_text(payer["currency"], f"{path}.currency")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise InputError(f"{path}.currency: expected a three letter code")
    months = read_months(payer["months"], f"{path}.months")
    (prior_month, prior), (current_month, net) = months[-2:]
    scope = read_text(payer["name"], f"{path}.name")
    if snapshot_date is None or current_month != snapshot_date.replace(day=1):
        return {
            "COST_SCOPE": scope,
            "COST_NET": UNKNOWN,
            "COST_MONTHS_NOTE": "Billing data does not end in the snapshot's UTC month."
            if snapshot_date
            else "The snapshot's UTC month could not be verified.",
        }
    facts = {
        "COST_SCOPE": scope,
        "COST_MONTH": f"{current_month:%b %Y}",
        "COST_PRIOR_MONTH": f"{prior_month:%b %Y}",
        "COST_NET": format_amount(net, currency),
        "COST_PRIOR": format_amount(prior, currency),
        **month_facts(months, currency),
    }
    verified_days = payer.get("verified_days")
    if verified_days is not None:
        verified_days = read_count(verified_days, f"{path}.verified_days")
    projects = project_facts(
        payer.get("projects"), f"{path}.projects", net, prior, currency
    )
    coverage = ""
    if payer.get("coverage") is not None:
        coverage = read_text(payer["coverage"], f"{path}.coverage")
    if projects is None:
        facts["COST_COVERAGE"] = (
            f"{coverage} The project breakdown could not be reconciled with "
            "GitHub's reported monthly net."
        ).strip()
    elif coverage:
        facts["COST_COVERAGE"] = coverage
    elif verified_days is not None and verified_days != snapshot_date.day - 1:
        facts["COST_COVERAGE"] = (
            "Daily usage through yesterday UTC could not be verified."
        )
    elif net is not None:
        facts |= projects
        if verified_days is not None:
            if verified_days:
                facts["COST_COVERAGE"] = (
                    f"Complete through {current_month:%b} {verified_days} UTC."
                )
            if verified_days < 7:
                del notes["estimate"]
            if not verified_days or prior is None:
                del notes["comparison"]
            for key, field in notes.items():
                if payer.get(key) is not None:
                    facts[field] = read_text(payer[key], f"{path}.{key}")
    if payer.get("minutes_left") is not None:
        facts |= share_facts(
            "COST_ALLOWANCE",
            read_number(payer["minutes_left"], f"{path}.minutes_left"),
            payer.get("minutes_total"),
            f"{path}.minutes_total",
        )
    if facts.keys() & {"COST_COMPARISON", "COST_RANGE", "COST_SAVINGS"}:
        facts["COST_NOTES"] = "Verified"
    if "COST_PROJECTS" in facts or "COST_NOTES" in facts:
        facts["COST_DETAILS"] = "GitHub details"
    return facts


def github_facts(value: object, snapshot_time: object) -> dict:
    payers = read_list(value, "github")
    if not payers:
        return {
            "GITHUB_EMPTY": "GitHub costs are not available."
            if payers is None
            else "No GitHub payers."
        }
    snapshot = read_moment(snapshot_time, "snapshot_time")
    snapshot_date = None
    if snapshot:
        try:
            snapshot_date = snapshot.astimezone(timezone.utc).date()
        except OverflowError:
            raise InputError("snapshot_time: UTC date is out of range") from None
    return {
        "payer": [
            payer_facts(payer, f"github[{index}]", snapshot_date)
            for index, payer in enumerate(payers)
        ]
    }


def build(
    data: object, source: ModuleType | SimpleNamespace | None = None
) -> tuple[dict, tuple[str, ...]]:
    """Validate the input and return template facts with the opted-in sections.

    Pass an offline source to replace the github_pulls module in tests.
    """
    optional = {
        "is_sample",
        "away_since",
        "show",
        "needs",
        "pulls",
        "github_owners",
        "github_pulls_approved",
        "accounts",
        "github",
        "note",
    }
    data = read_object(data, "input", {"snapshot_time"}, optional)
    show = read_list(data.get("show"), "show") or []
    if any(section not in SECTIONS for section in show):
        raise InputError("show: accepts only usage and github")
    facts = {
        "SNAPSHOT_TIME_WITH_ZONE": read_time(
            data["snapshot_time"], "snapshot_time", is_snapshot=True
        ),
        **need_facts(data.get("needs")),
    }
    if data.get("away_since") is not None:
        facts["AWAY_SINCE"] = read_away_time(data["away_since"], data["snapshot_time"])
    if "usage" in show:
        facts |= account_facts(data.get("accounts"))
    if "github" in show:
        facts |= github_facts(data.get("github"), data["snapshot_time"])
    if data.get("note") is not None:
        facts["COVERAGE_NOTE"] = read_text(data["note"], "note")
    for key in ("is_sample", "github_pulls_approved"):
        if not isinstance(data.get(key, False), bool):
            raise InputError(f"{key}: expected true or false")
    owners = None
    if data.get("is_sample"):
        facts["SAMPLE"] = "Sample data"
    elif data.get("github_pulls_approved"):
        owners = read_list(data.get("github_owners"), "github_owners") or []
    facts |= pull_facts(data.get("pulls"), owners, source)
    return facts, tuple(show)


def reject_constant(_: str) -> None:
    raise InputError("input: has a number that is not valid JSON")


def read_unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InputError("input: repeats a key in one object")
    return result


def main(arguments: list[str]) -> int:
    if len(arguments) != 2:
        print("Usage: python -B fill_status.py input.json output.html", file=sys.stderr)
        return 2
    source, target = map(Path, arguments)
    try:
        previous = target.lstat() if target.exists() else None
        if target.suffix.lower() != ".html" or (
            previous
            and (
                not stat.S_ISREG(previous.st_mode)
                or previous.st_nlink != 1
                or target.samefile(TEMPLATE_PATH)
                or target.samefile(source)
            )
        ):
            raise InputError("output: choose a separate .html file")
        data = json.loads(
            source.read_text(encoding="utf-8-sig"),
            parse_float=Decimal,
            parse_constant=reject_constant,
            object_pairs_hook=read_unique_keys,
        )
        facts, show = build(data)
        content = document(facts, show).encode("utf-8")
        # A lookup can take time. Check the open file before changing any bytes.
        with target.open("r+b" if previous else "xb") as output:
            current = os.fstat(output.fileno())
            if current.st_nlink != 1 or (
                previous and not os.path.samestat(previous, current)
            ):
                raise InputError("output: choose a separate .html file")
            output.write(content)
            output.truncate()
    except json.JSONDecodeError as error:
        print(f"input: invalid JSON on line {error.lineno}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        print("input: save the JSON as UTF-8", file=sys.stderr)
        return 1
    except InputError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError as error:
        print(f"file: {error.strerror}", file=sys.stderr)
        return 1
    for warning in facts.get("warnings", []):
        print(warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
