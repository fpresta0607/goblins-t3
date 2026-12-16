"""Exercise the snapshot filler, template and inbox rules with synthetic evidence only."""

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from base64 import b64decode
from datetime import date, timedelta
from decimal import Decimal
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree

PACKAGE = Path(__file__).resolve().parents[1] / "goblins"
SCRIPT = PACKAGE / "fill_status.py"

sys.path.insert(0, str(SCRIPT.parent))
writes_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
import fill_status
import github_pulls

sys.dont_write_bytecode = writes_bytecode
sys.path.remove(str(SCRIPT.parent))

INBOX = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
COSTS = INBOX.partition("### Optional GitHub costs")[2].split("\n### ")[0]
SCHEDULES = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
SNAPSHOT = {"snapshot_time": "Dec 15, 2:20 PM"}


def sample_data() -> dict:
    """Return invented input with healthy, failing and missing evidence."""
    return {
        "snapshot_time": "2031-12-15T14:20:00-06:00",
        "show": ["usage", "github"],
        "needs": [
            {
                "project": "Online store",
                "text": "Sign in to the package registry so the release can publish.",
            },
            {"project": "Booking site", "text": "Keep guest checkout?"},
            {"project": "Mobile app", "text": "Review the new welcome screen."},
        ],
        "pulls": [
            {
                "project": "Booking site",
                "title": "Fix time zones in reminders",
                "number": 31,
                "url": "https://github.com/example/booking-site/pull/31",
                "passed": 9,
                "failed": 2,
                "running": 1,
            },
            {
                "project": "Online store",
                "title": "Show saved addresses at checkout and let shoppers edit them",
                "number": 42,
                "url": "https://github.com/example/online-store/pull/42",
                "passed": 4,
                "failed": 0,
                "running": 8,
            },
            {
                "project": "Online store",
                "title": "Add catalog filters",
                "number": 44,
                "url": "https://github.com/example/online-store/pull/44",
                "passed": 12,
                "failed": 0,
                "running": 0,
            },
            {"project": "Mobile app", "title": "Update the release notes"},
        ],
        "accounts": [
            {
                "name": "Work account",
                "approved": True,
                "limits": [
                    {
                        "window": "5 hours",
                        "left_percent": 64,
                        "resets": "2031-12-15T17:00:00-06:00",
                    },
                    {
                        "window": "Weekly",
                        "left_percent": 41,
                        "resets": "2031-12-18T09:00:00-06:00",
                    },
                ],
            },
            {
                "name": "Design account",
                "approved": True,
                "limits": [
                    {
                        "window": "5 hours",
                        "left_percent": 87,
                        "resets": "2031-12-15T16:10:00-06:00",
                    },
                    {
                        "window": "Weekly",
                        "left_percent": 18,
                        "resets": "2031-12-17T22:00:00-06:00",
                    },
                ],
            },
            {"name": "Secondary account", "approved": True, "limits": None},
            {"name": "Other account", "approved": True},
        ],
        "github": [
            {
                "name": "Payer A",
                "currency": "USD",
                "months": [
                    {"month": "2031-07", "net": None},
                    {"month": "2031-08", "net": "6.35"},
                    {"month": "2031-09", "net": "11.02"},
                    {"month": "2031-10", "net": "8.47"},
                    {"month": "2031-11", "net": "14.80"},
                    {"month": "2031-12", "net": "9.40"},
                ],
            }
        ],
    }


class PullCoverageError(Exception):
    """Stand in for the error that github_pulls raises."""


def open_pulls(total: int = 27, projects: int = 9) -> list[dict]:
    """Return invented open pull requests that include the linked sample ones."""
    repositories = ["booking-site", "online-store", "mobile-app"] + [
        f"project-{number}" for number in range(4, projects + 1)
    ]
    pulls = [
        {
            "project": f"example/{pull['url'].split('/')[4]}",
            "title": pull["title"],
            "number": pull["number"],
            "url": pull["url"],
        }
        for pull in scoped_data()["pulls"]
    ]
    for number in range(100, 100 + total - len(pulls)):
        repository = repositories[number % projects]
        pulls.append(
            {
                "project": f"example/{repository}",
                "title": f"Older change {number}",
                "number": number,
                "url": f"https://github.com/example/{repository}/pull/{number}",
            }
        )
    return pulls


def github(pulls: object = None, error: str | None = None) -> SimpleNamespace:
    """Return an offline replacement for github_pulls."""
    return SimpleNamespace(
        SCOPE=github_pulls.SCOPE,
        PullCoverageError=PullCoverageError,
        signed_in_owner=mock.Mock(return_value="user:example"),
        collect_open_pulls=mock.Mock(
            return_value=pulls, side_effect=error and PullCoverageError(error)
        ),
    )


def scoped_data() -> dict:
    """Return the sample with a chosen scope and a link for every active entry."""
    data = sample_data() | {
        "github_pulls_approved": True,
        "github_owners": ["user:example"],
    }
    data["pulls"][3] |= {
        "number": 12,
        "url": "https://github.com/example/mobile-app/pull/12",
    }
    return data


def github_cli(
    scopes: dict[str, list[dict]],
    failures: dict[tuple[str, int], object] | None = None,
    quiet_repositories: int = 0,
) -> mock.Mock:
    """Answer the GitHub CLI searches of the real collector from invented pages.

    Each owner also has quiet_repositories that are visible without open pull requests.
    """

    def respond(command: list[str], **_: object) -> subprocess.CompletedProcess:
        assert command[:2] == ["gh", "api"], command
        if command[2] == "user":
            return subprocess.CompletedProcess(command, 0, '["Example","User"]', "")
        values = dict(part.split("=", 1) for part in command if "=" in part)
        scope = values["q"].split()[0]
        kind, login = scope.split(":")
        number, size = int(values["page"]), int(values["per_page"])
        pulls = scopes[scope]
        if command[2] == "search/repositories":
            account = {
                "login": login,
                "type": {"user": "User"}.get(kind, "Organization"),
            }
            found = [{"owner": account}] * (
                len({pull["project"] for pull in pulls}) + quiet_repositories
            )
        else:
            failure = (failures or {}).get((scope, number))
            if isinstance(failure, Exception):
                raise failure
            if isinstance(failure, subprocess.CompletedProcess):
                return failure
            found = [
                {
                    "repository_url": f"https://api.github.com/repos/{pull['project']}",
                    "number": pull["number"],
                    "title": pull["title"],
                    "state": "open",
                    "html_url": pull["url"],
                    "pull_request": {"html_url": pull["url"]},
                }
                for pull in pulls
            ]
        body = {
            "total_count": len(found),
            "incomplete_results": False,
            "items": found[(number - 1) * size : number * size],
        }
        if command[2] == "search/issues" and failures:
            body |= failures.get((scope, number), {})
        return subprocess.CompletedProcess(
            command, 0, "HTTP/2.0 200 OK\n\n" + json.dumps(body), ""
        )

    return mock.Mock(side_effect=respond)


def page(data: dict, source: SimpleNamespace | None = None) -> str:
    """Build a page from data that has been through JSON, like the script does."""
    parsed = json.loads(json.dumps(data), parse_float=Decimal)
    return fill_status.document(*fill_status.build(parsed, source))


def fill(data: dict, source: SimpleNamespace | None = None) -> ElementTree.Element:
    body = page(data, source).split("<body>")[1].split("</body>")[0]
    return ElementTree.fromstring(body)


def payer(nets: tuple[str | None, ...], **details: object) -> dict:
    """Return one payer whose last month is December 2031."""
    first = 13 - len(nets)
    return {
        "name": "Payer A",
        "currency": "USD",
        "months": [
            {"month": f"2031-{number:02}", "net": net}
            for number, net in enumerate(nets, first)
        ],
        **details,
    }


def fill_costs(
    *payers: dict, snapshot_time: str = "2031-12-15T14:20:00-06:00"
) -> ElementTree.Element:
    return fill(
        {"snapshot_time": snapshot_time, "show": ["github"], "github": list(payers)}
    )


def cost_facts(snapshot: ElementTree.Element) -> dict:
    facts = snapshot.find(".//dl")
    if facts is None:
        return {}
    return {
        key.text: value.text
        for key, value in zip(facts.findall("dt"), facts.findall("dd"), strict=True)
    }


def section(snapshot: ElementTree.Element, label: str) -> ElementTree.Element | None:
    return snapshot.find(f".//*[@aria-label='{label}']")


def words(element: ElementTree.Element) -> str:
    return " ".join("".join(element.itertext()).split())


class ScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "input.json"
        self.target = Path(folder.name) / "output.html"

    def run_script(self, *arguments):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *map(str, arguments)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_script_writes_the_sample_page(self):
        before = fill_status.TEMPLATE_PATH.read_bytes()
        for encoding in ("utf-8", "utf-8-sig"):
            with self.subTest(encoding=encoding):
                self.source.write_text(json.dumps(sample_data()), encoding=encoding)
                result = self.run_script(self.source, self.target)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(
                    self.target.read_text(encoding="utf-8"), page(sample_data())
                )
        self.assertEqual(fill_status.TEMPLATE_PATH.read_bytes(), before)

    def test_installed_script_finds_its_template_from_another_directory(self):
        installed = self.source.parent / "installed skill"
        installed.mkdir()
        for name in ("fill_status.py", "status.html", "github_pulls.py"):
            shutil.copyfile(PACKAGE / name, installed / name)
        self.source.write_text(json.dumps(sample_data()), encoding="utf-8")

        result = subprocess.run(
            [sys.executable, "-B", installed / SCRIPT.name, self.source, self.target],
            cwd=self.source.parent,
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.target.read_text(encoding="utf-8"), page(sample_data()))
        self.assertFalse((installed / "__pycache__").exists())

    def test_invalid_input_explains_itself_without_writing_or_leaking(self):
        secret = "Private client name"
        for content, message in (
            ("{", "invalid JSON on line 1"),
            ("[]", "expected an object"),
            ("{}", "missing snapshot_time"),
            ('{"snapshot_time": "Now", "snapshot_time": "Now"}', "repeats a key"),
            ('{"snapshot_time": NaN}', "not valid JSON"),
            (json.dumps(SNAPSHOT | {secret: 1}), "unknown key"),
            (json.dumps(SNAPSHOT | {"needs": secret}), "needs: expected a list"),
            (
                json.dumps(
                    sample_data() | {"snapshot_time": "9999-12-31T23:30:00-01:00"}
                ),
                "snapshot_time: UTC date is out of range",
            ),
        ):
            with self.subTest(content=content):
                self.source.write_text(content, encoding="utf-8")
                result = self.run_script(self.source, self.target)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn(secret, result.stderr)
                self.assertFalse(self.target.exists())

    def test_script_never_replaces_the_template_or_its_input(self):
        before = fill_status.TEMPLATE_PATH.read_bytes()
        self.source.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
        for target in (fill_status.TEMPLATE_PATH, self.source):
            with self.subTest(target=target.name):
                result = self.run_script(self.source, target)
                self.assertEqual(result.returncode, 1)
                self.assertIn("choose a separate .html file", result.stderr)
        self.assertEqual(fill_status.TEMPLATE_PATH.read_bytes(), before)
        self.assertEqual(self.run_script(self.source).returncode, 2)
        missing = self.run_script(self.source.with_name("none.json"), self.target)
        self.assertEqual(missing.returncode, 1)
        self.assertNotIn("Traceback", missing.stderr)

    def test_hardlinked_output_cannot_replace_the_input_or_installed_template(self):
        installed = self.source.parent / SCRIPT.name
        template = self.source.parent / "status.html"
        shutil.copyfile(SCRIPT, installed)
        for original in (self.source, template):
            with self.subTest(original=original.name):
                shutil.copyfile(fill_status.TEMPLATE_PATH, template)
                self.source.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
                before = original.read_bytes()
                output = original.with_suffix(".copy.html")
                output.hardlink_to(original)
                result = subprocess.run(
                    [sys.executable, "-B", installed, self.source, output],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("choose a separate .html file", result.stderr)
                self.assertEqual(original.read_bytes(), before)
                self.assertTrue(output.samefile(original))

    def test_regenerating_a_snapshot_preserves_other_hardlinked_copies(self):
        self.source.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
        self.assertEqual(self.run_script(self.source, self.target).returncode, 0)
        earlier = self.target.with_name("earlier.html")
        earlier.hardlink_to(self.target)
        before = earlier.read_bytes()

        self.source.write_text(json.dumps(sample_data()), encoding="utf-8")
        result = self.run_script(self.source, self.target)

        self.assertEqual(result.returncode, 1)
        self.assertIn("choose a separate .html file", result.stderr)
        self.assertEqual(earlier.read_bytes(), before)
        self.assertTrue(earlier.samefile(self.target))
        self.target.unlink()
        self.assertEqual(self.run_script(self.source, self.target).returncode, 0)
        self.assertEqual(self.target.read_text(encoding="utf-8"), page(sample_data()))
        self.assertEqual(earlier.read_bytes(), before)

    def test_output_linked_during_github_lookup_is_not_truncated(self):
        self.source.write_text(json.dumps(scoped_data()), encoding="utf-8")
        self.target.write_bytes(b"Previous snapshot")
        earlier = self.target.with_name("earlier.html")
        reader = github()

        def collect(scopes):
            earlier.hardlink_to(self.target)
            return open_pulls(4)

        reader.collect_open_pulls.side_effect = collect
        with (
            mock.patch.dict(sys.modules, {"github_pulls": reader}),
            mock.patch("sys.stderr", new_callable=io.StringIO) as errors,
        ):
            result = fill_status.main([str(self.source), str(self.target)])
        self.assertEqual(result, 1)
        self.assertIn("choose a separate .html file", errors.getvalue())
        self.assertTrue(earlier.samefile(self.target))
        self.assertEqual(earlier.read_bytes(), b"Previous snapshot")

    def test_script_loads_the_github_reader_only_for_a_chosen_scope(self):
        self.source.write_text(json.dumps(scoped_data()), encoding="utf-8")
        for source, count, warning in (
            (github(open_pulls()[1:]), "26", "pulls[0]: not open in the chosen scope"),
            (github(error="Timed out."), "-", "GitHub list incomplete"),
        ):
            with (
                self.subTest(count=count),
                mock.patch.dict(sys.modules, {"github_pulls": source}),
                mock.patch("sys.stderr", new_callable=io.StringIO) as errors,
            ):
                arguments = [str(self.source), str(self.target)]
                self.assertEqual(fill_status.main(arguments), 0)
                self.assertIn(
                    f'<strong class="value">{count}</strong>',
                    self.target.read_text(encoding="utf-8"),
                )
                self.assertIn(warning, errors.getvalue())
                source.collect_open_pulls.assert_called_once_with(["user:example"])

    def test_script_reports_a_link_it_left_out(self):
        pull = {"project": "Online store", "title": "Filters", "number": 1}
        pull["url"] = "https://example.test/private"
        self.source.write_text(
            json.dumps(SNAPSHOT | {"pulls": [pull]}), encoding="utf-8"
        )
        result = self.run_script(self.source, self.target)
        self.assertEqual(result.returncode, 0)
        self.assertIn("pulls[0].url: not verified", result.stderr)
        self.assertNotIn("example.test", result.stderr + self.target.read_text("utf-8"))

    def test_script_uses_only_the_standard_library_and_no_network(self):
        modules = re.findall(
            r"^(?:import|from) (\w+)", SCRIPT.read_text(encoding="utf-8"), re.MULTILINE
        )
        self.assertLessEqual(set(modules), sys.stdlib_module_names)
        self.assertFalse(
            set(modules) & {"http", "socket", "subprocess", "urllib", "webbrowser"}
        )


class CollectorIntegrationTests(unittest.TestCase):
    """Run the real collector, filler and template. Only the GitHub CLI is replaced."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "input.json"
        self.target = Path(folder.name) / "output.html"
        self.scopes = {
            "user:example": open_pulls(131, 9),
            "org:example-team": [
                {
                    "project": f"example-team/service-{number % 4}",
                    "title": f"Team change {number}",
                    "number": number,
                    "url": f"https://github.com/example-team/service-{number % 4}"
                    f"/pull/{number}",
                }
                for number in range(1, 147)
            ],
        }
        self.data = scoped_data() | {"github_owners": list(self.scopes)}
        self.data["pulls"].insert(
            1,
            {
                "project": "Team service",
                "title": "Stale title",
                "number": 120,
                "url": "https://github.com/example-team/service-0/pull/120",
            },
        )

    def run_fill(self, cli):
        self.source.write_text(json.dumps(self.data), encoding="utf-8")
        with (
            mock.patch("subprocess.run", cli),
            mock.patch("sys.stderr", new_callable=io.StringIO) as errors,
        ):
            status = fill_status.main([str(self.source), str(self.target)])
        self.assertEqual(status, 0)
        result = self.target.read_text(encoding="utf-8")
        body = result.split("<body>")[1].split("</body>")[0]
        return ElementTree.fromstring(body), errors.getvalue()

    def test_default_account_and_only_explicit_additions_are_collected_once(self):
        extra = {"user:another": []}
        for selected, expected in (
            (None, 131),
            ([], 131),
            (
                [
                    "org:example-team",
                    "user:EXAMPLE",
                    "org:Example-Team",
                    "user:another",
                ],
                277,
            ),
        ):
            with self.subTest(selected=selected):
                self.data.pop("github_owners", None)
                if selected is not None:
                    self.data["github_owners"] = selected
                cli = github_cli(self.scopes | extra, quiet_repositories=1)
                snapshot, _ = self.run_fill(cli)
                self.assertEqual(
                    section(snapshot, "Summary")[1].findtext("strong"), str(expected)
                )
                endpoints = [call.args[0][2] for call in cli.call_args_list]
                self.assertEqual(endpoints[0], "user")
                self.assertEqual(endpoints.count("user"), 1)
                self.assertEqual(
                    endpoints.count("search/repositories"), 3 if selected else 1
                )

    def test_unapproved_and_synthetic_snapshots_never_access_github(self):
        for change in (
            {"github_pulls_approved": False},
            {"is_sample": True},
            {"is_sample": True, "github_owners": []},
        ):
            with self.subTest(change=change):
                self.data = scoped_data() | change
                cli = mock.Mock(
                    side_effect=AssertionError("No GitHub requests allowed")
                )
                snapshot, _ = self.run_fill(cli)
                cli.assert_not_called()
                tile = section(snapshot, "Summary")[1]
                self.assertEqual(tile.findtext("strong"), "-")
                self.assertIn("Unavailable", tile.findtext("small"))
                self.assertNotIn("Choose owners", words(snapshot))
        self.data = scoped_data()
        del self.data["github_pulls_approved"]
        self.run_fill(cli)
        cli.assert_not_called()

    def test_unavailable_identity_stops_before_any_owner_search(self):
        for failure in (
            FileNotFoundError(),
            subprocess.CompletedProcess([], 1, "private", "private"),
            subprocess.CompletedProcess([], 0, "{}", ""),
        ):
            with self.subTest(failure=type(failure)):
                self.data["pulls"] = []
                cli = mock.Mock(side_effect=[failure])
                snapshot, errors = self.run_fill(cli)
                self.assertEqual(cli.call_count, 1)
                self.assertEqual(cli.call_args.args[0][2], "user")
                tile = section(snapshot, "Summary")[1]
                self.assertEqual(tile.findtext("strong"), "-")
                self.assertIn("Unavailable", tile.findtext("small"))
                self.assertNotRegex(
                    words(snapshot) + errors,
                    "private|example-team|Choose owners|Incomplete",
                )
                self.assertNotIn(
                    "Open PRs | 0", snapshot.findtext("footer/details/pre")
                )

    def test_a_url_alone_cannot_attach_checks_to_another_pull_request(self):
        current = {
            "project": "example/shop",
            "title": "Current title",
            "number": 8,
            "url": "https://github.com/example/shop/pull/8",
        }
        hint = scoped_data()["pulls"][2] | {"url": current["url"]}
        self.data = SNAPSHOT | {"github_pulls_approved": True}
        for number in (7, None):
            with self.subTest(number=number):
                self.data["pulls"] = [hint | {"number": number}]
                snapshot, errors = self.run_fill(
                    github_cli({"user:example": [current]})
                )

                panel = section(snapshot, "Open pull requests")
                text = snapshot.findtext("footer/details/pre")
                self.assertIn("Open PRs | 1 | In 1 visible project", text.splitlines())
                self.assertIn(f"Current title {current['url']} | PR 8", text)
                self.assertNotRegex(
                    words(snapshot), "Passed|12 passed|Add catalog filters"
                )
                self.assertIsNone(panel.find(".//svg"))
                self.assertIn("checks withheld", errors)
                self.assertNotRegex(errors, "example|shop|Online store|catalog")

    def test_conflicting_hints_withhold_only_affected_checks_in_either_order(self):
        failing, _, passed, _ = scoped_data()["pulls"]
        pulls = open_pulls(4)
        self.data = SNAPSHOT | {"github_pulls_approved": True}
        for change in ({"failed": 1}, {"passed": 11}, {"number": 7}):
            other = passed | change
            other["url"] = passed["url"].replace("example", "Example")
            for hints in ([passed, other, passed], [other, passed, passed]):
                with self.subTest(change=change, is_first=hints[0] is other):
                    self.data["pulls"] = [failing, *hints]
                    snapshot, errors = self.run_fill(
                        github_cli({"user:example": pulls})
                    )

                    panel = section(snapshot, "Open pull requests")
                    text = snapshot.findtext("footer/details/pre")
                    self.assertIn("Open PRs | 4 | 2 active, 1 failing · 2 older", text)
                    self.assertCountEqual(
                        [link.get("href") for link in panel.iter("a")],
                        [pull["url"] for pull in pulls],
                    )
                    self.assertIn("9 passed, 2 failed, 1 running", words(panel[0]))
                    self.assertEqual(panel[1].findtext("div/span"), "Online store")
                    self.assertIn(
                        "Online store", [heading.text for heading in panel.iter("h3")]
                    )
                    self.assertIsNone(panel[1].find(".//svg"))
                    self.assertIn("Checks not available", words(panel[1]))
                    self.assertIn("Checks not available", text)
                    self.assertNotRegex(words(snapshot), "Passed|1[12] passed|1 failed")
                    self.assertEqual(
                        errors,
                        "pulls: conflicting identity or check results, affected checks withheld\n",
                    )

    def test_unverified_hints_withhold_conflicts_in_either_order(self):
        passed = scoped_data()["pulls"][2] | {
            "url": "https://github.com/example/shop/pull/8",
            "number": 8,
        }
        running = scoped_data()["pulls"][1] | {
            "url": "https://github.com/example/store/pull/8",
            "number": 8,
        }
        changes = (
            {"failed": 2},
            {"number": 7},
            {"number": None, "url": passed["url"].replace("example", "Example")},
        )
        failure = subprocess.CompletedProcess([], 1, "", "private")
        for change, is_reversed, is_approved in product(
            changes, (False, True), (False, True)
        ):
            with self.subTest(
                change=change, reversed=is_reversed, approved=is_approved
            ):
                hints = [passed, passed | change]
                if is_reversed:
                    hints.reverse()
                self.data = SNAPSHOT | {
                    "github_pulls_approved": is_approved,
                    "pulls": [*hints, running, running],
                }
                cli = github_cli(self.scopes, {("user:example", 1): failure})
                snapshot, errors = self.run_fill(cli)

                panel = section(snapshot, "Open pull requests")
                text = snapshot.findtext("footer/details/pre")
                self.assertEqual(cli.called, is_approved)
                reason = "Incomplete" if is_approved else "Unavailable"
                self.assertIn(f"Open PRs | - | {reason}", text)
                self.assertNotRegex(
                    words(snapshot) + errors, "12 passed|2 failed|private"
                )
                self.assertIn("checks withheld", errors)
                self.assertEqual(
                    [link.get("href") for link in panel.iter("a")],
                    [passed["url"], running["url"]],
                )
                self.assertEqual(len(panel), 2)
                self.assertIn("Checks not available", words(panel[0]))
                self.assertIn("Checks not available", text)
                self.assertIsNone(panel[0].find(".//svg"))
                self.assertIn("4 passed, 8 running", panel[1].findtext(".//svg/title"))
                self.assertIn("4 passed, 8 running", text)

    def test_conflicting_project_names_cannot_move_checks_between_repositories(self):
        backend = {
            "project": "example/backend",
            "number": 8,
            "url": "https://github.com/example/backend/pull/8",
            "title": "Backend change",
            "passed": 3,
            "failed": 0,
            "running": 0,
        }
        frontend = backend | {
            "project": "example/frontend",
            "url": "https://github.com/example/frontend/pull/8",
            "title": "Frontend change",
            "passed": 2,
            "failed": 1,
        }
        older = backend | {
            "number": 5,
            "url": "https://github.com/example/backend/pull/5",
            "title": "Older change",
        }
        wrong = backend | {"project": frontend["project"]}
        wrong_url = backend | {"project": "https://github.com/example/frontend"}
        failed = backend | {"passed": 2, "failed": 1}
        missing = failed | {"url": None}
        clone_hints = [
            missing | {"project": address}
            for address in (
                "git@github.com:example/backend.git",
                "https://github.com/example/backend.git",
                "ssh://git@github.com/Example/Backend.git",
                "git+ssh://git@github.com:22/example/backend.git",
            )
        ]
        subpage = failed | {"url": backend["url"] + "/files"}
        alias = backend | {"project": "Backend service"}
        other = backend | {"project": "Other service"}
        failure = subprocess.CompletedProcess([], 1, "", "private")
        for lookup, hints in product(
            ("off", "failed", "complete"),
            (
                [wrong],
                [wrong_url],
                [wrong_url, backend],
                [backend, wrong_url],
                [missing, backend],
                [backend, missing],
                *([clone, backend] for clone in clone_hints),
                *([backend, clone] for clone in clone_hints),
                [subpage, backend],
                [backend, subpage],
                [wrong, backend],
                [backend, wrong],
                [alias, other],
                [other, alias],
            ),
        ):
            with self.subTest(lookup=lookup, hints=hints):
                self.data = SNAPSHOT | {
                    "github_pulls_approved": lookup != "off",
                    "pulls": [*hints, frontend],
                }
                cli = github_cli(
                    {"user:example": [frontend, backend, older]},
                    {("user:example", 1): failure} if lookup == "failed" else None,
                )
                snapshot, errors = self.run_fill(cli)

                panel = section(snapshot, "Open pull requests")
                text = snapshot.findtext("footer/details/pre")
                self.assertIn("checks withheld", errors)
                self.assertEqual(len(panel.findall("./li[@class='row pull']")), 2)
                self.assertEqual(panel[0].findtext("div/span"), backend["project"])
                self.assertEqual(panel[1].findtext("div/span"), frontend["project"])
                self.assertEqual(panel[0].find(".//a").get("href"), backend["url"])
                self.assertIsNone(panel[0].find(".//svg"))
                self.assertIn("2 passed, 1 failed", panel[1].findtext(".//svg/title"))
                for copy in (words(panel), text):
                    self.assertIn("Checks not available", copy)
                    self.assertNotIn("3 passed", copy)
                    self.assertIn("Failing", copy)
                self.assertEqual(text.splitlines().count(frontend["project"]), 1)
                self.assertIn(f"{backend['project']}\n#8 {backend['url']}", text)
                if lookup == "complete":
                    self.assertIn("Open PRs | 3 | 2 active, 1 failing", text)
                    self.assertEqual(panel.findtext(".//h3"), backend["project"])
                else:
                    self.assertIn("Open PRs | -", text)

    def test_repository_address_is_not_a_display_alias_or_a_pull_link(self):
        pull = open_pulls(4)[0]
        hint = scoped_data()["pulls"][0] | {
            "project": "https://GitHub.com/Example/Booking-site/",
        }
        for url, is_linked in ((None, False), (pull["url"], True)):
            with self.subTest(url=url):
                self.data = SNAPSHOT | {"pulls": [hint | {"url": url}]}
                snapshot, _ = self.run_fill(github_cli({}))
                panel = section(snapshot, "Open pull requests")
                text = snapshot.findtext("footer/details/pre")
                self.assertEqual(panel[0].findtext("div/span"), pull["project"])
                self.assertNotIn(hint["project"], text)
                self.assertEqual(panel.find(".//a") is not None, is_linked)
                self.assertEqual("9 passed, 2 failed" in text, is_linked)
                self.assertEqual("Checks not available" in text, not is_linked)

    def test_incomplete_hint_can_challenge_but_never_supply_a_friendly_match(self):
        _, running, passed, _ = scoped_data()["pulls"]
        for lookup, url, is_reversed in product(
            ("off", "failed", "complete"),
            (None, passed["url"] + "/files", "https://example.test/private"),
            (False, True),
        ):
            with self.subTest(lookup=lookup, url=url, reversed=is_reversed):
                conflict = passed | {"url": url, "failed": 1}
                hints = [conflict, passed] if is_reversed else [passed, conflict]
                data = SNAPSHOT | {
                    "github_pulls_approved": lookup != "off",
                    "pulls": [*hints, running],
                }
                source = github(
                    open_pulls(4), "offline" if lookup == "failed" else None
                )
                snapshot = fill(data, source)
                panel = section(snapshot, "Open pull requests")
                self.assertEqual(len(panel.findall("./li[@class='row pull']")), 2)
                self.assertEqual(panel[0].find(".//a").get("href"), passed["url"])
                self.assertIsNone(panel[0].find(".//svg"))
                for text in (words(panel), snapshot.findtext("footer/details/pre")):
                    self.assertNotRegex(text, "12 passed|1 failed|private|/files")
                    self.assertIn("Checks not available", text)
                    self.assertIn("4 passed, 8 running", text)

    def test_shared_label_and_number_do_not_conflate_two_linked_repositories(self):
        first, second, *_ = scoped_data()["pulls"]
        second = second | {
            "project": first["project"],
            "number": first["number"],
            "url": "https://github.com/example/online-store/pull/31",
        }
        for hints in ([first, second], [second, first]):
            with self.subTest(first=hints[0]["url"]):
                rows = fill_status.pull_facts(hints, None, None)["pull"]
                self.assertEqual(
                    {row["PR_PROJECT"]: row["PR_STATE"] for row in rows},
                    {
                        "example/booking-site": "Failing",
                        "example/online-store": "Running",
                    },
                )
                self.assertEqual(
                    [row["PR_URL"] for row in rows], [h["url"] for h in hints]
                )

    def test_user_and_org_pages_give_one_exact_total_with_every_link(self):
        cli = github_cli(self.scopes)
        snapshot, errors = self.run_fill(cli)

        self.assertIs(sys.modules["github_pulls"], github_pulls)
        self.assertEqual(errors, "")
        searches = [call.args[0] for call in cli.call_args_list]
        self.assertEqual(
            [command[2] for command in searches],
            ["user"] + ["search/repositories", "search/issues", "search/issues"] * 2,
        )
        tile = section(snapshot, "Summary")[1]
        self.assertEqual(
            (tile.findtext("strong"), tile.findtext("small")),
            ("277", "5 active, 1 failing · 272 older"),
        )
        panel = section(snapshot, "Open pull requests")
        self.assertEqual(
            [item.get("class") for item in panel], ["row pull"] * 5 + ["row older"]
        )
        expected = {pull["url"] for pulls in self.scopes.values() for pull in pulls}
        active = [pull["url"] for pull in self.data["pulls"]]
        links = [link.get("href") for link in panel.iter("a")]
        self.assertEqual(links[:5], active)
        self.assertEqual(len(links), 277)
        self.assertEqual(set(links), expected)
        self.assertEqual(panel[1].findtext("div/strong"), "Team change 120")
        older = panel[5].find("details")
        self.assertEqual(older.findtext("summary"), "272 older, in 13 projects")
        self.assertEqual(
            {link.get("href") for link in older.iter("a")}, expected - set(active)
        )
        self.assertEqual(
            snapshot.findtext("p[@class='quiet scope']"),
            "13 visible projects. Counts only repositories the connected GitHub account can see.",
        )

        text = snapshot.findtext("footer/details/pre")
        for fact in (
            "Open PRs | 277 | 5 active, 1 failing · 272 older",
            "272 older, in 13 projects",
            "13 visible projects. Counts only repositories the connected GitHub account can see.",
        ):
            self.assertIn(fact, text.splitlines())
        text_links = re.findall(r"https://github\.com/\S+", text)
        self.assertEqual(text_links, links)

    def test_owner_without_visible_repositories_makes_the_whole_scope_incomplete(self):
        for scopes, listed in (
            ({"user:example": []}, []),
            (self.scopes | {"org:hidden-owner": []}, []),
            (self.scopes | {"org:hidden-owner": []}, self.data["pulls"]),
            (self.scopes | {"user:hidden-owner": []}, []),
        ):
            with self.subTest(scopes=list(scopes), listed=len(listed)):
                self.data |= {"github_owners": list(scopes), "pulls": listed}
                snapshot, errors = self.run_fill(github_cli(scopes))

                tile = section(snapshot, "Summary")[1]
                self.assertEqual(
                    (tile.findtext("strong"), tile.findtext("small")),
                    ("-", "Incomplete. Some GitHub results could not be verified."),
                )
                panel = section(snapshot, "Open pull requests")
                self.assertEqual(
                    [link.get("href") for link in panel.iter("a")],
                    [pull["url"] for pull in listed],
                )
                self.assertIsNone(snapshot.find("p[@class='quiet scope']"))
                lines = snapshot.findtext("footer/details/pre").splitlines()
                self.assertIn(
                    "Open PRs | - | Incomplete. Some GitHub results could not be verified.",
                    lines,
                )
                self.assertNotRegex(
                    words(snapshot),
                    r"(?i)older, in|visible project|\b(?:131|146|277)\b"
                    r"|No open pull requests|hidden-owner|denied|permission",
                )
                self.assertEqual(
                    errors, "pulls: GitHub list incomplete, no total shown\n"
                )

    def test_visible_owner_without_open_pulls_is_a_verified_zero(self):
        empty = {"user:example": [], "org:example-team": []}
        self.data["pulls"] = []
        snapshot, errors = self.run_fill(github_cli(empty, quiet_repositories=2))

        self.assertEqual(section(snapshot, "Summary")[1].findtext("strong"), "0")
        self.assertEqual(
            words(section(snapshot, "Open pull requests")),
            "No open pull requests found.",
        )
        lines = snapshot.findtext("footer/details/pre").splitlines()
        self.assertIn("Open PRs | 0", lines)
        self.assertEqual(errors, "")

        scopes = self.scopes | {"org:example-team": []}
        snapshot, _ = self.run_fill(github_cli(scopes, quiet_repositories=1))
        self.assertEqual(section(snapshot, "Summary")[1].findtext("strong"), "131")

    def test_partial_later_page_is_incomplete_and_never_a_smaller_count(self):
        failed = subprocess.CompletedProcess
        for failure, reason in (
            ({"incomplete_results": True}, "Incomplete GitHub search."),
            ({"items": []}, "Inconsistent GitHub pagination."),
            ({"total_count": 101, "items": [{}]}, "GitHub search total changed."),
            (failed([], 1, "", "HTTP 429 private"), "GitHub rate limit reached."),
            (failed([], 0, "HTTP/2.0 200 OK\n\n{", ""), "Invalid GitHub response."),
            (subprocess.TimeoutExpired("gh", 30), "GitHub request failed."),
        ):
            for scope in self.scopes:
                with self.subTest(reason=reason, scope=scope):
                    cli = github_cli(self.scopes, {(scope, 2): failure})
                    snapshot, errors = self.run_fill(cli)

                    tile = section(snapshot, "Summary")[1]
                    self.assertEqual(
                        (tile.findtext("strong"), tile.findtext("small")),
                        ("-", "Incomplete. Some GitHub results could not be verified."),
                    )
                    panel = section(snapshot, "Open pull requests")
                    self.assertNotIn(reason, words(panel))
                    self.assertEqual(
                        [link.get("href") for link in panel.iter("a")],
                        [pull["url"] for pull in self.data["pulls"]],
                    )
                    self.assertIsNone(panel.find(".//details"))
                    self.assertIsNone(snapshot.find("p[@class='quiet scope']"))
                    text = snapshot.findtext("footer/details/pre")
                    self.assertIn(
                        "Open PRs | - | Incomplete. Some GitHub results could not be verified.",
                        text.splitlines(),
                    )
                    self.assertNotRegex(
                        words(snapshot),
                        r"older, in|visible project|\b(?:100|131|146|277)\b|private",
                    )
                    self.assertEqual(
                        errors, "pulls: GitHub list incomplete, no total shown\n"
                    )


class StatusTests(unittest.TestCase):
    def test_two_tiles_and_three_sections_keep_their_order(self):
        snapshot = fill(sample_data())

        self.assertEqual(
            [
                (tile.findtext("span"), tile.findtext("strong"))
                for tile in section(snapshot, "Summary")
            ],
            [("Needs you", "3"), ("Open PRs", "-")],
        )
        headings = ["Needs you", "Usage", "Active work (unverified)"]
        self.assertEqual([heading.text for heading in snapshot.iter("h2")], headings)
        text = snapshot.findtext("footer/details/pre")
        self.assertEqual(
            re.findall(r"\n\n(.+)", text), [heading.upper() for heading in headings]
        )
        for tag in ("button", "form", "input", "script", "template"):
            self.assertIsNone(snapshot.find(f".//{tag}"))
        self.assertNotRegex(
            fill_status.TEMPLATE, r"MANAGER_|WORKER_|VERSION_|SCHEDULE_|API_|DAY_"
        )
        for details in snapshot.iter("details"):
            self.assertNotIn("open", details.attrib)
            self.assertEqual(details[0].tag, "summary")

    def test_needs_start_with_the_project_and_have_no_labels(self):
        rows = section(fill(sample_data()), "Needs you, most urgent first")
        self.assertEqual(
            [[part.text for part in row.find("div")] for row in rows],
            [[need["project"], need["text"]] for need in sample_data()["needs"]],
        )

    def test_sample_is_labelled_and_cannot_request_live_data(self):
        data = sample_data() | {"is_sample": True}
        snapshot = fill(data)
        self.assertIn("Sample data", words(snapshot.find("header")))
        self.assertIn("Sample data", snapshot.findtext("footer/details/pre"))
        self.assertNotIn("Sample data", page(sample_data()))
        source = github()
        fill(data | {"github_owners": ["org:sample"]}, source)
        source.signed_in_owner.assert_not_called()
        source.collect_open_pulls.assert_not_called()

    def test_each_project_has_one_current_action(self):
        needs = [
            {"project": "Store", "text": "Review the new checkout."},
            {"project": "store ", "text": "Choose an icon."},
        ]
        with self.assertRaisesRegex(fill_status.InputError, "one action per project"):
            fill(SNAPSHOT | {"needs": needs})

    def test_pull_requests_start_with_the_project_and_show_counts(self):
        rows = section(fill(sample_data()), "Open pull requests").findall(
            "li[@class='row pull']"
        )
        self.assertEqual(
            [
                (
                    [row.findtext("div/span"), row.findtext("div/strong")],
                    row.findtext(".//a"),
                    [state.text for state in row.findall("div/div/span")],
                )
                for row in rows
            ],
            [
                (
                    ["Booking site", "Fix time zones in reminders"],
                    "#31",
                    ["Failing", "9 passed, 2 failed, 1 running"],
                ),
                (
                    [
                        "Online store",
                        "Show saved addresses at checkout and let shoppers edit them",
                    ],
                    "#42",
                    ["Running", "4 passed, 8 running"],
                ),
                (
                    ["Online store", "Add catalog filters"],
                    "#44",
                    ["Passed", "12 passed"],
                ),
                (
                    ["Mobile app", "Update the release notes"],
                    None,
                    ["Checks not available"],
                ),
            ],
        )
        self.assertEqual(
            [
                rect.get("width")
                for row in rows
                for rect in row.findall(".//rect[@class='fill']")
            ],
            ["75%", "33.3%", "100%"],
        )
        none = sample_data()["pulls"][2] | {"passed": 0}
        empty = section(fill(SNAPSHOT | {"pulls": [none]}), "Open pull requests")
        self.assertIn("No checks", words(empty))
        self.assertIsNone(empty.find(".//svg"))

    def test_active_number_stays_with_its_verified_target_and_check_state(self):
        pull = sample_data()["pulls"][0]
        for change, state, share in (
            ({}, "Failing", "75%"),
            ({"passed": 0, "failed": 0}, "Running", "0%"),
            ({"failed": 0, "running": 0}, "Passed", "100%"),
            ({"passed": 0, "failed": 0, "running": 0}, "No checks", None),
        ):
            with self.subTest(state=state):
                snapshot = fill(SNAPSHOT | {"pulls": [pull | change]})
                row = section(snapshot, "Open pull requests")[0]
                self.assertEqual(
                    [words(part) for part in row[0]],
                    [pull["project"], "#31", pull["title"]],
                )
                link = row.find("div/small/a")
                self.assertEqual(link.get("href"), pull["url"])
                self.assertEqual(link.get("title"), "Open pull request")
                self.assertEqual(row.findtext("div/div/span"), state)
                bar = row.find("div/svg")
                if share is None:
                    self.assertIsNone(bar)
                else:
                    self.assertEqual(bar.find("rect[2]").get("width"), share)
                    self.assertIn(pull["title"], bar.findtext("title"))
                copy = snapshot.findtext("footer/details/pre").splitlines()
                self.assertIn(f"#31 {pull['url']}", copy)
                self.assertIn(pull["title"], copy)

    def test_each_optional_section_is_off_until_it_is_shown(self):
        private = {
            "usage": ("Account limits", "Work account", "Other account", "64% left"),
            "github": ("GitHub reported cost", "Payer A", "14.80", "MTD"),
        }
        for show in (None, [], ["usage"], ["github"], ["usage", "github"]):
            with self.subTest(show=show):
                result = page(sample_data() | {"show": show})
                self.assertEqual("<h2>Usage</h2>" in result, bool(show))
                for name, values in private.items():
                    for value in values:
                        self.assertEqual(value in result, name in (show or []), value)
        for show in (["costs"], ["usage", 1], "usage", True):
            with (
                self.subTest(show=show),
                self.assertRaises(fill_status.InputError),
            ):
                page(SNAPSHOT | {"show": show})

    def test_only_opted_in_accounts_can_appear_in_either_version(self):
        data = sample_data()
        for approval in (False, None, "true", 1):
            with self.subTest(approval=approval):
                account = data["accounts"][0]
                if approval is None:
                    account.pop("approved", None)
                else:
                    account["approved"] = approval
                result = page(data)
                self.assertNotIn("Work account", result)
                self.assertNotIn("64% left", result)
                self.assertIn("Design account", result)

    def test_only_one_usage_pointer_for_verified_limits_and_gaps(self):
        data = sample_data()
        for count in (1, 2, 3, 4):
            with self.subTest(count=count):
                snapshot = fill(data | {"accounts": data["accounts"][:count]})
                self.assertEqual(
                    words(section(snapshot, "Account limits")).count("T3 Usage"), 1
                )
                self.assertEqual(
                    snapshot.findtext("footer/details/pre").count("T3 Usage"), 1
                )

    def test_accounts_have_their_own_windows_and_one_note_for_gaps(self):
        data = sample_data()
        data["accounts"][1]["limits"][0]["left_percent"] = None
        card = section(fill(data), "Account limits")

        self.assertEqual(
            [
                (
                    account.findtext("h3"),
                    [
                        (
                            limit.findtext("div/span"),
                            limit.findtext("div/b"),
                            limit.find("svg/rect[@class='fill']").get("width"),
                            limit.findtext("small"),
                        )
                        for limit in account.find("ul")
                    ],
                )
                for account in card.findall(".//div[@class='account']")
            ],
            [
                (
                    "Work account",
                    [
                        ("5 hours", "64% left", "64%", "Resets Dec 15, 5:00 PM"),
                        ("Weekly", "41% left", "41%", "Resets Dec 18, 9:00 AM"),
                    ],
                ),
                (
                    "Design account",
                    [("Weekly", "18% left (low)", "18%", "Resets Dec 17, 10:00 PM")],
                ),
            ],
        )
        gaps = "Design account (5 hours), Secondary account, Other account"
        self.assertEqual(
            [note.text for note in card.findall("p")],
            [f"Limits not available for {gaps}. See T3 Usage for details."],
        )
        self.assertNotIn("Not available", words(card))

    def test_missing_account_note_is_separate_from_the_last_measured_account(self):
        data = sample_data()
        name = "Build account for the booking, checkout and mobile release projects"
        data["accounts"] = [
            data["accounts"][1],
            {"name": name, "approved": True},
        ]
        snapshot = fill(data)
        card = section(snapshot, "Account limits")
        self.assertEqual(
            [child.get("class") for child in card], ["accounts", "quiet gap"]
        )
        self.assertNotIn(name, words(card[0]))
        self.assertIn(name, card[1].text)
        self.assertIn(
            card[1].text, snapshot.findtext("footer/details/pre").splitlines()
        )

    def test_unknown_lists_differ_from_verified_empty_lists(self):
        keys = ("needs", "pulls", "accounts", "github")
        show = SNAPSHOT | {"show": ["usage", "github"]}
        unknown = page(show)
        self.assertEqual(unknown, page(show | dict.fromkeys(keys)))
        snapshot = fill(show)
        self.assertEqual(
            [tile.findtext("strong") for tile in section(snapshot, "Summary")],
            ["Not available", "-"],
        )
        self.assertIsNone(snapshot.find(".//svg"))
        self.assertIsNone(snapshot.find(".//a"))
        for text in (
            "Limits are not available. See T3 Usage for details.",
            "GitHub costs are not available.",
        ):
            self.assertIn(text, unknown)

        empty = page(show | {key: [] for key in keys})
        for text in (
            '<strong class="value">0</strong>',
            "Nothing needs you.",
            "No pull requests listed.",
            "No connected accounts.",
            "No GitHub payers.",
        ):
            self.assertIn(text, empty)
            self.assertNotIn(text, unknown)
        self.assertNotIn("Not available", empty)

    def test_warnings_use_unrounded_readings_in_both_formats(self):
        for left, is_warning in ((18, True), (24.99, True), (25, True), (25.01, False)):
            with self.subTest(left=left):
                data = sample_data()
                data["accounts"][1]["limits"][1]["left_percent"] = left
                data["github"][0] |= {"minutes_left": left, "minutes_total": 100}
                snapshot = fill(data)

                lines = snapshot.findtext("footer/details/pre").splitlines()
                low = " (low)" if is_warning else ""
                limit = section(snapshot, "Account limits").findall(".//li")[-1]
                minutes = section(snapshot, "GitHub costs").find(
                    ".//svg[@class='bar']/.."
                )
                for meter, reading, width in (
                    (limit, f"{left:.0f}% left{low}", f"{left:.0f}%"),
                    (minutes, f"{left:.0f} of 100 left{low}", f"{left:.0f}%"),
                ):
                    label = meter.findtext("div/span")
                    self.assertEqual(meter.findtext("div/b"), reading)
                    self.assertIn(reading, meter.findtext("svg/title"))
                    self.assertEqual(meter.find("svg/rect[2]").get("width"), width)
                    self.assertEqual("is-warning" in meter.get("class"), is_warning)
                    self.assertIn(f"{label} | {reading}", lines)

    def test_remaining_allowances_warn_through_one_quarter_and_use_theme_colors(self):
        for left in (0, 24.9, 25, 25.1, 100):
            with self.subTest(left=left):
                account = {
                    "name": "Team",
                    "approved": True,
                    "limits": [{"window": "Weekly", "left_percent": left}],
                }
                snapshot = fill(SNAPSHOT | {"show": ["usage"], "accounts": [account]})
                meter = section(snapshot, "Account limits").find(".//li")
                self.assertEqual("is-warning" in meter.get("class").split(), left <= 25)
                self.assertEqual(meter.find("svg/rect[2]").get("width"), f"{left}%")
                self.assertIn(f"{left}% left", meter.findtext("svg/title"))
        css = fill_status.TEMPLATE.split("<style>")[1].split("</style>")[0]
        self.assertRegex(
            css, r"\.meter\.is-warning b\s*\{[^}]*color:\s*var\(--warning-foreground\)"
        )
        self.assertRegex(
            css,
            r"\.meter\.is-warning \.fill\s*\{[^}]*fill:\s*var\(--warning-foreground\)",
        )
        self.assertNotRegex(
            css, r"(?i)#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab)\("
        )

    def test_project_names_and_dollar_amounts_are_complete_in_both_formats(self):
        data = scoped_data()
        data["github"][0]["projects"] = [
            {"name": "Online store", "net": "9.40", "prior": "14.80"}
        ]
        snapshot = fill(data, github(open_pulls()))
        self.assertNotIn("Project:", words(snapshot))
        self.assertEqual(
            snapshot.findtext(".//div[@class='tile costs']/strong"), "$9.40"
        )
        self.assertEqual(snapshot.findtext(".//tbody/tr/td"), "$9.40")
        self.assertEqual(snapshot.findtext(".//tfoot/tr/td[2]"), "$14.80")
        self.assertIn("Dec MTD | $9.40", snapshot.findtext("footer/details/pre"))

    def test_wrong_numbers_types_and_totals_are_rejected(self):
        for value in (-1, 100.1, 101, "34", True, '5" onload="x', 1e300):
            with self.subTest(left_percent=value):
                data = sample_data()
                data["accounts"][0]["limits"][0]["left_percent"] = value
                with self.assertRaisesRegex(fill_status.InputError, "left_percent"):
                    page(data)

        pull = {"project": "A", "title": "B"}
        for data in (
            {"pulls": [pull | {"passed": 1}]},
            {"pulls": [pull | {"passed": 1.5, "failed": 0, "running": 0}]},
            {"pulls": [pull | {"number": "1"}]},
            {"needs": [{"project": "A"}]},
            {"needs": [{"project": "A", "text": " "}]},
            {"needs": [{"project": "A", "text": "B", "badge": "C"}]},
            {"needs": [{"project": "A", "text": "B\u202eC"}]},
            {"needs": [{"project": "A", "text": "B\u0000C"}]},
            {"needs": {}},
            {"snapshot_time": "2031-12-15T14:20:00"},
            {"snapshot_time": "2031-13-15T14:20:00Z"},
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(fill_status.InputError),
            ):
                page(SNAPSHOT | {"show": ["usage"]} | data)

    def test_times_keep_the_supplied_local_clock(self):
        for value, snapshot_time, reset in (
            (
                "2031-12-15T00:05:00-06:00",
                "Dec 15, 2031, 12:05 AM UTC-06:00",
                "12:05 AM",
            ),
            (
                "2031-07-01T12:30:00+05:30",
                "Jul 1, 2031, 12:30 PM UTC+05:30",
                "12:30 PM",
            ),
            ("2031-12-15T23:59:59Z", "Dec 15, 2031, 11:59 PM UTC", "11:59 PM UTC"),
            ("Today, 5 PM", "Today, 5 PM", "Today, 5 PM"),
        ):
            with self.subTest(value=value):
                limit = {"window": "Weekly", "left_percent": 1, "resets": value}
                snapshot = fill(
                    {
                        "snapshot_time": value,
                        "show": ["usage"],
                        "accounts": [
                            {"name": "A", "approved": True, "limits": [limit]}
                        ],
                    }
                )
                self.assertEqual(
                    snapshot.findtext("header/div/p"), f"Snapshot · {snapshot_time}"
                )
                self.assertTrue(
                    section(snapshot, "Account limits")
                    .findtext(".//li/small")
                    .endswith(reset)
                )

    def test_away_time_appears_beside_the_snapshot_and_in_plain_text(self):
        for away, snapshot_time, expected in (
            ("2031-12-15T12:26:00-06:00", None, "12:26 PM"),
            ("2031-12-15T00:05:00-06:00", None, "12:05 AM"),
            ("2031-12-15T14:20:00-06:00", None, "2:20 PM"),
            ("2031-12-14T22:15:00-06:00", None, "Dec 14, 10:15 PM"),
            ("2031-12-15T17:26:00Z", "2031-12-15T18:00:00Z", "5:26 PM UTC"),
            ("2031-12-15T12:26:00-06:00", "Dec 15, 2:20 PM", "Dec 15, 12:26 PM"),
        ):
            with self.subTest(away=away, snapshot_time=snapshot_time):
                data = sample_data() | {"away_since": away}
                data["snapshot_time"] = snapshot_time or data["snapshot_time"]
                snapshot = fill(data)
                times = snapshot.findall("header/div/p")
                self.assertEqual(len(times), 2)
                self.assertTrue(times[0].text.startswith("Snapshot · Dec 15"))
                self.assertEqual(times[1].text, f"Away since {expected}")
                lines = snapshot.findtext("footer/details/pre").splitlines()
                self.assertEqual(lines[1:3], [times[0].text, f"Away since {expected}"])

    def test_return_removes_the_away_badge_without_a_trace(self):
        away = page(sample_data() | {"away_since": "2031-12-15T12:26:00-06:00"})
        self.assertEqual(away.count("Away since 12:26 PM"), 2)
        returned = page(sample_data() | {"away_since": None})
        self.assertEqual(returned, page(sample_data()))
        self.assertNotIn("Away", returned)
        self.assertNotIn('class="away"', returned)
        self.assertEqual(len(fill(sample_data()).findall("header/div/*")), 1)

    def test_away_state_is_never_inferred_from_other_evidence(self):
        for change in (
            {"needs": [], "pulls": []},
            {"note": "No activity since 9:00 AM."},
            {"needs": [{"project": "Online store", "text": "Owner is away."}]},
        ):
            with self.subTest(change=change):
                header = fill(sample_data() | change).find("header")
                self.assertNotIn("Away", words(header))

    def test_invalid_away_times_stop_without_repeating_the_value(self):
        for value in (
            "",
            "Today, 5 PM",
            "12:26 PM",
            "2031-12-15",
            "2031-12-15T12:26:00",
            "2031-12-15T25:26:00-06:00",
            "2031-12-15T14:21:00-06:00",
            "2031-12-15T21:00:00Z",
            '2031-12-15T12:26:00-06:00"><b>',
            True,
            0,
            [],
            {},
        ):
            with (
                self.subTest(value=value),
                self.assertRaises(fill_status.InputError) as caught,
            ):
                page(sample_data() | {"away_since": value})
            self.assertTrue(str(caught.exception).startswith("away_since: "))
            self.assertNotRegex(str(caught.exception), r"\d|<b>|Today")

    def test_every_bar_has_a_number_in_its_accessible_label(self):
        bars = fill(sample_data()).findall(".//svg")
        self.assertEqual(len(bars), 4 + 5 + 3)
        for bar in bars:
            self.assertEqual(bar.get("role"), "img")
            self.assertRegex(bar.findtext("title"), r"\w.*: .*\d")
            for rect in bar.iter("rect"):
                self.assertRegex(rect.get("width"), r"^\d{1,3}(\.\d)?%$")

    def test_only_exact_github_pull_targets_become_links(self):
        good = "https://github.com/example/shop.web/pull/42"
        for url, number, is_linked in (
            (good, 42, True),
            (good, 43, False),
            (good, None, False),
            ("http://github.com/example/shop/pull/42", 42, False),
            ("https://github.com.evil.test/example/shop/pull/42", 42, False),
            ("https://evil.test/github.com/example/shop/pull/42", 42, False),
            ("https://user@github.com/example/shop/pull/42", 42, False),
            ("https://github.com:8443/example/shop/pull/42", 42, False),
            ("https://github.com/example/../pull/42", 42, False),
            ("https://github.com/example/shop/issues/42", 42, False),
            (good + "/files", 42, False),
            (good + "?token=x", 42, False),
            (good + "#x", 42, False),
            (good + '" onclick="x', 42, False),
            ("https://github.com/example/shop/pull/0", 0, False),
            ("javascript:alert(42)", 42, False),
        ):
            with self.subTest(url=url, number=number):
                pull = {"project": "Online store", "title": "Filters"}
                snapshot = fill(
                    SNAPSHOT | {"pulls": [pull | {"url": url, "number": number}]}
                )
                links = snapshot.findall(".//a")
                self.assertEqual(
                    [link.get("href") for link in links], [url] if is_linked else []
                )
                self.assertIn("Filters", words(snapshot))
                self.assertEqual(
                    snapshot.find(".//small[@class='identity']") is not None, is_linked
                )
                self.assertEqual("#42" in words(snapshot), is_linked)
                self.assertNotIn("#43", words(snapshot))
                for link in links:
                    self.assertEqual(link.text, "#42")
                    self.assertEqual(link.get("title"), "Open pull request")
                    self.assertEqual(link.get("target"), "_blank")
                    self.assertEqual(link.get("rel"), "noopener noreferrer")

    def test_unidentified_hints_keep_separate_titles_without_checks_or_links(self):
        first, second, valid, _ = sample_data()["pulls"]
        for url in (None, "https://example.test/private"):
            with self.subTest(url=url):
                hints = [first | {"url": url}, second | {"url": url}, valid]
                snapshot = fill(SNAPSHOT | {"pulls": hints})
                panel = section(snapshot, "Open pull requests")
                self.assertEqual(
                    [row.findtext("div/strong") for row in panel],
                    [hint["title"] for hint in hints],
                )
                self.assertEqual(
                    [link.get("href") for link in panel.iter("a")], [valid["url"]]
                )
                for text in (words(panel), snapshot.findtext("footer/details/pre")):
                    self.assertNotRegex(text, "private|9 passed|4 passed")
                    self.assertEqual(text.count("Checks not available"), 2)
                    self.assertIn("12 passed", text)

    def test_template_drops_unsafe_attribute_values(self):
        for value, is_drawn in (
            ("0", True),
            ("41.25", True),
            ("100", True),
            ("100.1", False),
            ("-1", False),
            ("1e1", False),
            ("\u0664", False),
            ("40%", False),
            ("40\n", False),
            ('5" onload="x', False),
        ):
            with self.subTest(value=value):
                row = {"PR_PASSED_PERCENT": value, "PR_STATE_CLASS": 'x" onclick="y'}
                markup = fill_status.render({"pull": [row]})
                self.assertEqual("<svg" in markup, is_drawn)
                self.assertIn('class="state is-unknown"', markup)
                self.assertNotRegex(markup, "onclick|onload")
        self.assertNotRegex(
            fill_status.BODY, r"<[^>]*\{\{(?!\w+_(?:STATE_CLASS|PERCENT|URL)\}\})"
        )

    def test_untrusted_text_stays_text_everywhere(self):
        label = """A & B <img src="x"/> 'quoted' {{COST_NET}} <!-- when X: start -->"""
        data = sample_data()
        data["needs"] = [{"project": label, "text": label}]
        data["pulls"] = [{"project": label, "title": label}]
        limit = {"window": label, "left_percent": 1, "resets": label}
        data["accounts"] = [
            {"name": label, "approved": True, "limits": [limit]},
            {"name": label, "approved": True},
        ]
        notes = ("comparison", "estimate", "savings", "warning")
        data["github"] = [
            payer(
                ("1", "1", "1", "1"),
                name=label,
                projects=[{"name": label, "net": "1"}],
                verified_days=14,
                **dict.fromkeys(notes, label),
            ),
            payer(("1", "1", "1", "1"), coverage=label),
        ]
        data["note"] = label
        self.assertIn(label, fill({"snapshot_time": label}).findtext("header/div/p"))

        result = page(data)
        self.assertEqual(result.count("<img"), 1)
        snapshot = fill(data)
        self.assertEqual(len(snapshot.findall(".//img")), 1)
        visible = [text for text in snapshot.itertext() if label in text]
        self.assertGreaterEqual(len(visible), 18)

        label = label.replace("\n", " ")
        pulls = [open_pulls()[0] | {"title": label}]
        scoped = fill(
            SNAPSHOT
            | {"github_pulls_approved": True, "github_owners": ["user:example"]},
            github(pulls),
        )
        self.assertEqual(scoped.findtext(".//section//a"), label)
        failed = fill(
            SNAPSHOT
            | {"github_pulls_approved": True, "github_owners": ["user:example"]},
            github(error=label),
        )
        self.assertNotIn(label, words(failed))
        self.assertEqual(len(failed.findall(".//img")), 1)
        self.assertIn(label, snapshot.findtext("footer/details/pre"))

    def test_rows_do_not_leak_between_projects(self):
        names = ["North", "South"]
        snapshot = fill(
            SNAPSHOT
            | {
                "needs": [{"project": name, "text": "Choose"} for name in names],
                "pulls": [{"project": name, "title": "Change"} for name in names],
            }
        )
        for name in names:
            visible = [text for text in snapshot.itertext() if name in text]
            self.assertEqual(len(visible), 2 + 1)

    def test_month_chart_compares_reported_monthly_nets(self):
        snapshot = fill(sample_data())
        chart = section(snapshot, "GitHub net by month")

        self.assertEqual(
            [(row.findtext("span"), row.findtext("b")) for row in chart],
            [
                ("Jul", "Not available"),
                ("Aug", "$6.35"),
                ("Sep", "$11.02"),
                ("Oct", "$8.47"),
                ("Nov", "$14.80"),
                ("Dec MTD", "$9.40"),
            ],
        )
        self.assertIsNone(chart[0].find("svg"))
        self.assertEqual(chart[-1].findtext("svg/title"), "Dec MTD: $9.40")
        card = snapshot.find(".//div[@class='tile costs']")
        self.assertEqual(card.findtext("strong"), "$9.40")
        self.assertEqual(card.findtext("small"), "Dec 2031 to date · Payer A")
        self.assertTrue(
            words(card).endswith("Monthly net · Jul to Dec 2031 · MTD is month to date")
        )

    def test_month_amounts_keep_large_zero_and_negative_numbers(self):
        for nets, labels, widths in (
            (
                ("1234567.885", "0", "-2.5", "0.004"),
                ["$1,234,567.88", "$0.00", "-$2.50", "$0.00"],
                ["100%", "0%", "0%", "0%"],
            ),
            (("0", "0", "0", "0"), ["$0.00"] * 4, ["0%"] * 4),
            (
                ("-1", "-2", "-3", "-4"),
                ["-$1.00", "-$2.00", "-$3.00", "-$4.00"],
                ["0%"] * 4,
            ),
        ):
            with self.subTest(nets=nets):
                chart = section(fill_costs(payer(nets)), "GitHub net by month")
                self.assertEqual([row.findtext("b") for row in chart], labels)
                self.assertEqual(
                    [row.find("svg/rect").get("width") for row in chart], widths
                )

    def test_months_are_consecutive_and_span_years(self):
        months = [
            {"month": month, "net": "1"}
            for month in ("2031-11", "2031-12", "2032-01", "2032-02")
        ]
        valid = payer(()) | {"months": months}
        snapshot = fill_costs(valid, snapshot_time="2032-02-15T12:00:00Z")
        self.assertIn("Nov 2031 to Feb 2032", words(snapshot))
        for wrong in (
            [],
            None,
            months[:3],
            months[::-1],
            [*months[:3], months[2]],
            [*months, *months],
            [*months[:3], {"month": "2032-13", "net": "1"}],
            [*months[:3], {"month": "2032-02", "net": 1.5}],
            [*months[:3], {"month": "2032-02", "net": "1e5"}],
            [*months[:3], {"month": "2032-02"}],
        ):
            with (
                self.subTest(months=wrong),
                self.assertRaises(fill_status.InputError),
            ):
                fill_costs(valid | {"months": wrong})

    def test_costs_require_the_snapshot_utc_month_in_both_formats(self):
        december = payer(
            ("1", "2", "3", "4"),
            projects=[{"name": "Store", "net": "4"}],
            coverage="Complete through Dec 14 UTC.",
            minutes_left=10,
            minutes_total=100,
            comparison="Up 1",
            estimate="Forecast",
            savings="Spend less",
            warning="Budget crossed",
        )
        for stamp in (
            "2032-01-15T12:00:00Z",
            "2031-12-31T23:30:00-06:00",
            "2031-12-01T00:30:00+06:00",
            "2032-12-15T12:00:00Z",
            "Dec 15, 2:20 PM",
        ):
            with self.subTest(stamp=stamp):
                snapshot = fill_costs(december, snapshot_time=stamp)
                card = section(snapshot, "GitHub costs")
                for text in (words(card), snapshot.findtext("footer/details/pre")):
                    self.assertIn("Payer A", text)
                    self.assertIn("UTC month", text)
                    self.assertNotRegex(
                        text,
                        r"MTD|to date|\$|Store|Complete through|Included minutes"
                        r"|Up 1|Forecast|Spend less|Budget crossed",
                    )
                self.assertIsNone(card.find(".//svg"))
                self.assertIsNone(card.find(".//details"))

    def test_only_the_payer_matching_the_utc_month_shows_current_costs(self):
        december = payer(
            ("1", "2", "3", "4"), verified_days=30, warning="Budget crossed"
        )
        january = payer(
            (),
            name="Payer B",
            months=[*december["months"][1:], {"month": "2032-01", "net": "5"}],
            verified_days=0,
            comparison="January comparison",
            estimate="January forecast",
        )
        for stamp, expected, omitted in (
            ("2032-01-01T00:30:00+06:00", "Dec 2031 to date", "Jan 2032 to date"),
            ("2031-12-31T23:30:00-06:00", "Jan 2032 to date", "Dec 2031 to date"),
        ):
            with self.subTest(stamp=stamp):
                snapshot = fill_costs(december, january, snapshot_time=stamp)
                for text in (
                    words(section(snapshot, "GitHub costs")),
                    snapshot.findtext("footer/details/pre"),
                ):
                    self.assertIn(expected, text)
                    self.assertNotIn(omitted, text)
                    self.assertNotRegex(text, "January forecast|January comparison")
                    self.assertEqual(
                        "Budget crossed" in text, expected.startswith("Dec")
                    )
                    self.assertEqual(text.count("UTC month"), 1)
                self.assertEqual(
                    page({"snapshot_time": stamp, "github": [december, january]}),
                    page({"snapshot_time": stamp}),
                )

    def test_estimates_need_seven_complete_days_through_utc_yesterday(self):
        for stamp, days, has_estimate in (
            ("2031-12-08T00:30:00+01:00", 6, False),
            ("2031-12-07T18:00:00-06:00", 7, True),
            ("2031-12-15T12:00:00Z", 14, True),
        ):
            with self.subTest(stamp=stamp):
                snapshot = fill_costs(
                    payer(
                        ("1", "2", "3", "4"),
                        verified_days=days,
                        estimate="Verified forecast",
                        warning="Actual limit crossed",
                        comparison="Same period",
                    ),
                    snapshot_time=stamp,
                )
                for text in (
                    words(section(snapshot, "GitHub costs")),
                    snapshot.findtext("footer/details/pre"),
                ):
                    self.assertIn("Actual limit crossed", text)
                    self.assertIn("Same period", text)
                    self.assertIn(f"Complete through Dec {days} UTC.", text)
                    self.assertEqual("Verified forecast" in text, has_estimate)
                    self.assertEqual("Month-end estimate" in text, has_estimate)

    def test_coverage_and_actuals_are_independent_per_payer(self):
        verified = payer(
            ("1", "2", "3", "4"),
            verified_days=14,
            warning="Actual limit crossed",
            estimate="Verified forecast",
        )
        other = payer(
            ("1", "2", "3", "8"),
            name="Payer B",
            currency="EUR",
            estimate="Private forecast",
            savings="Private savings",
            warning="Private warning",
            comparison="Private change",
            minutes_left=30,
        )
        projects = [{"name": "Private project", "net": "8"}]
        for evidence in (
            {},
            {"verified_days": None},
            {"verified_days": 13},
            {"verified_days": 15, "projects": projects},
            {"coverage": "Complete through Dec 14 UTC."},
            {
                "coverage": "Daily usage is incomplete. The project breakdown is unavailable."
            },
            {
                "coverage": "GitHub's daily entries do not add up to its reported monthly net.",
                "projects": [],
            },
            {"coverage": "Provisional.", "verified_days": 14, "projects": projects},
        ):
            with self.subTest(evidence=evidence):
                snapshot = fill_costs(verified, other | evidence)
                costs = section(snapshot, "GitHub costs")
                self.assertIsNone(
                    costs.findall(".//div[@class='tile costs']")[1].find("details")
                )
                for text in (words(costs), snapshot.findtext("footer/details/pre")):
                    self.assertIn("EUR 8.00", text)
                    self.assertIn("30 left", text)
                    self.assertIn("Actual limit crossed", text)
                    self.assertIn("Verified forecast", text)
                    if "coverage" in evidence:
                        self.assertIn(evidence["coverage"], text)
                    self.assertNotIn("Private", text)

    def test_invalid_verified_day_counts_do_not_echo_input(self):
        for days in ("private", True, -1, 1.5):
            with (
                self.subTest(days=days),
                self.assertRaises(fill_status.InputError) as caught,
            ):
                fill_costs(payer(("1", "2", "3", "4"), verified_days=days))
            self.assertIn("github[0].verified_days", str(caught.exception))
            self.assertNotIn("private", str(caught.exception))

    def test_missing_month_coverage_is_explained_without_bars(self):
        for current, shown in (("3.40", "$3.40"), (None, "Not available")):
            with self.subTest(current=current):
                snapshot = fill_costs(payer((None, None, None, current)))
                self.assertIsNone(section(snapshot, "GitHub net by month"))
                card = snapshot.find(".//div[@class='tile costs']")
                self.assertEqual(card.findtext("strong"), shown)
                self.assertIn("Monthly chart not available", card.findtext("p[2]"))

    def test_optional_cost_lines_appear_only_with_evidence(self):
        card = fill_costs(payer(("1", "2", "3", "4"))).find(
            ".//div[@class='tile costs']"
        )
        self.assertIsNone(card.find("details"))
        self.assertNotRegex(words(card), "Not available|Included minutes")
        for details, label, bars in (
            ({"minutes_left": 760, "minutes_total": 2000}, "760 of 2,000 left", 1),
            ({"minutes_left": 760}, "760 left", 0),
            ({"minutes_total": 2000}, None, 0),
        ):
            with self.subTest(details=details):
                snapshot = fill_costs(payer(("1", "2", "3", "4"), **details))
                self.assertEqual(
                    snapshot.findtext(".//div[@class='tile costs']/div/div/b"), label
                )
                self.assertEqual(len(snapshot.findall(".//svg[@class='bar']")), bars)
        with self.assertRaises(fill_status.InputError):
            fill_costs(payer(("1", "2", "3", "4"), minutes_left=3, minutes_total=2))

    def test_coverage_alone_is_visible_without_empty_detail_lines(self):
        snapshot = fill_costs(
            payer(("1", "2", "3", "4"), coverage="Complete through Dec 14 UTC.")
        )
        card = snapshot.find(".//div[@class='tile costs']")
        self.assertIn(
            "Complete through Dec 14 UTC.", card.findtext("p[@class='quiet coverage']")
        )
        self.assertIsNone(card.find("details"))
        self.assertIsNone(card.find(".//dl"))

    def test_unverified_costs_hide_dependent_figures(self):
        for current, projects, coverage in (
            (None, [], None),
            ("4", [{"name": "Store", "net": "3"}], "Complete through Dec 14 UTC."),
            (
                "4",
                [
                    {"name": "Store", "net": "4", "prior": "1"},
                    {"name": "App", "net": "0"},
                ],
                None,
            ),
        ):
            with self.subTest(current=current, projects=projects):
                snapshot = fill_costs(
                    payer(
                        ("1", "2", "3", current),
                        coverage=coverage,
                        verified_days=14,
                        projects=projects,
                        estimate="$5.00 to $6.00",
                        comparison="Up 1",
                        savings="Spend less",
                        warning="Limit reached",
                    )
                )
                card = snapshot.find(".//div[@class='tile costs']")
                self.assertIsNone(card.find("details"))
                self.assertNotRegex(
                    words(snapshot), "Limit reached|Up 1|Spend less|5 to 6"
                )
                if projects:
                    self.assertIn("breakdown", words(card))

    def test_separate_payers_keep_their_own_totals(self):
        snapshot = fill_costs(
            payer(("1", "1", "1", "1")),
            payer(("2", "2", "2", "2"), name="Payer B", currency="EUR"),
        )
        self.assertEqual(
            [
                (card.findtext("strong"), card.findtext("small"))
                for card in snapshot.findall(".//div[@class='tile costs']")
            ],
            [
                ("$1.00", "Dec 2031 to date · Payer A"),
                ("EUR 2.00", "Dec 2031 to date · Payer B"),
            ],
        )

    def test_plain_text_has_the_same_facts_in_the_same_order(self):
        for show in ([], ["usage", "github"]):
            with self.subTest(show=show):
                snapshot = fill(sample_data() | {"show": show})
                text = snapshot.findtext("footer/details/pre")
                footer = snapshot.find("footer")
                footer.remove(footer.find("details"))
                self.assertIn("Booking site | Keep guest checkout?", text.splitlines())
                self.assertEqual("Payer A" in text, bool(show))
                position = 0
                for element in snapshot.iter():
                    if element.tag in ("h2", "h3", "strong", "b", "td"):
                        value = (
                            element.text.upper()
                            if element.tag == "h2"
                            else element.text
                        )
                        position = text.index(value, position) + len(value)

    def test_finished_page_is_static_and_supports_both_themes(self):
        result = page(sample_data())
        self.assertNotRegex(result, r"<!--|\{\{|<template|@@")
        self.assertNotRegex(
            result,
            r"(?i)http-equiv|<script|<form|<iframe|\bon\w+\s*=\s*[\"']|@import|url\(",
        )
        self.assertEqual(
            set(re.findall(r"https?://[^/]+", result)), {"https://github.com"}
        )
        self.assertIn("prefers-color-scheme: dark", result)
        self.assertIn("forced-colors: active", result)
        css = result.split("<style>")[1].split("</style>")[0]
        common, narrow = css.split("@media (max-width: 700px)")
        self.assertRegex(
            common,
            r"\.ask, \.accounts, \.pull[^{]*\{[^}]*grid-template-columns: minmax\(0, 1fr\)",
        )
        self.assertNotRegex(
            narrow, r"\.(?:ask|accounts|pull)\b[^{]*\{[^}]*grid-template-columns:"
        )
        self.assertRegex(common, r"\.accounts \+ \.gap[^{]*\{ border-top: 1px solid")
        self.assertRegex(common, r"\.identity \{[^}]*grid-row: 2/4")
        self.assertRegex(common, r"\.pull \.fill \{ fill: var\(--muted-foreground\)")
        self.assertRegex(common, r"\.pull \.bar \{[^}]*height: 3px")
        self.assertRegex(common, r"\.account ul \{[^}]*minmax\(0, 10rem\)")
        self.assertRegex(narrow, r"\.account ul \{[^}]*minmax\(6\.25rem, 1fr\)")
        self.assertRegex(result, r"\.months li \{[^}]*subgrid")

    def test_pull_titles_take_priority_over_project_context_only_in_pull_rows(self):
        css = fill_status.TEMPLATE.split("<style>")[1].split("</style>")[0]
        project = css.split(".pull .project {")[1].split("}")[0]
        title = css.split(".pull strong {")[1].split("}")[0]
        self.assertIn("grid-column: 1/-1", project)
        self.assertIn("color: var(--muted-foreground)", project)
        self.assertIn("font-size: var(--small)", project)
        self.assertIn("font-size: calc(15rem / 14)", title)
        self.assertIn("font-weight: 400", title)
        self.assertNotIn("color:", title)
        self.assertRegex(css, r"\.project \{[^}]*font-size: calc\(14\.5rem / 14\)")

    def test_active_checks_align_state_counts_and_share_and_reflow(self):
        css = fill_status.TEMPLATE.split("<style>")[1].split("</style>")[0]
        self.assertRegex(
            css, r"ul\.panel \{[^}]*grid-template-columns: auto minmax\(0, 1fr\)"
        )
        self.assertIn(".pull:has(.identity) { grid-template-columns: subgrid; }", css)
        self.assertRegex(
            css,
            r"\.pull \.meter \{[^}]*grid-template-columns: [\d.]+rem minmax\(0, 1fr\) \d+%",
        )
        self.assertIn(".pull .spread { display: contents; }", css)
        self.assertRegex(css, r"\.state:only-child \{[^}]*grid-column: 1/-1")
        self.assertRegex(
            css,
            r"@container [^{]+\{\s*\.pull \.meter \{[^}]*grid-template-columns: minmax\(0, 1fr\)",
        )

    def test_usage_windows_have_muted_account_names_and_no_outer_frame(self):
        css = fill_status.TEMPLATE.split("<style>")[1].split("</style>")[0]
        self.assertNotRegex(css, r"\.limits\s*(?:,[^{]*)?\{[^}]*\bborder:")
        self.assertRegex(css, r"\.account h3[^{]*\{[^}]*var\(--muted-foreground\)")
        self.assertRegex(css, r"\.account \.track \{[^}]*stroke: none")

    def test_header_embeds_the_bundled_icon_unchanged(self):
        images = fill(SNAPSHOT).findall(".//img")
        self.assertEqual(len(images), 1)
        prefix, _, data = images[0].get("src").partition(",")
        self.assertEqual(prefix, "data:image/png;base64")
        self.assertEqual(
            b64decode(data, validate=True), (PACKAGE / "icon.png").read_bytes()
        )

    def tile(self, snapshot):
        tile = section(snapshot, "Summary")[1]
        return tile.findtext("strong"), tile.findtext("small")

    def test_verified_tile_counts_active_failures_and_older_pulls(self):
        data = scoped_data()
        pulls = open_pulls(9, 3)
        for hints, total, note in (
            (data["pulls"][:3], 9, "3 active, 1 failing · 6 older"),
            (data["pulls"][1:], 9, "3 active · 6 older"),
            (data["pulls"], 4, "4 active, 1 failing"),
            (data["pulls"][3:], 4, "1 active · 3 older"),
        ):
            with self.subTest(note=note):
                snapshot = fill(data | {"pulls": hints}, github(pulls[:total]))

                self.assertEqual(self.tile(snapshot), (str(total), note))
                lines = snapshot.findtext("footer/details/pre").splitlines()
                self.assertIn(f"Open PRs | {total} | {note}", lines)
                scope = snapshot.findtext("p[@class='quiet scope']")
                self.assertTrue(scope.startswith("3 visible projects. "))
                self.assertIn(scope, lines)

    def test_full_scope_counts_27_when_the_inbox_knows_4(self):
        data = scoped_data()
        data["github_owners"] = ["user:example", "org:Sample-Org", "user:Example"]
        pulls = open_pulls()
        source = github(pulls)
        snapshot = fill(data, source)

        source.collect_open_pulls.assert_called_once()
        owners = source.collect_open_pulls.call_args.args[0]
        self.assertEqual(owners, ["user:example", "org:Sample-Org"])
        self.assertEqual(self.tile(snapshot), ("27", "4 active, 1 failing · 23 older"))
        panel = section(snapshot, "Open pull requests")
        self.assertEqual(
            [item.get("class") for item in panel], ["row pull"] * 4 + ["row older"]
        )
        self.assertEqual(
            [row.findtext("div/span") for row in panel[:4]],
            [pull["project"] for pull in data["pulls"]],
        )
        self.assertEqual(panel[3].findtext("div/strong"), "Update the release notes")
        details = panel[4].find("details")
        self.assertNotIn("open", details.attrib)
        self.assertEqual(details.findtext("summary"), "23 older, in 9 projects")
        groups = details.findall("section")
        self.assertEqual(len(groups), 9)
        self.assertEqual(sum(len(group.findall("ul/li")) for group in groups), 23)
        links = [link.get("href") for link in panel.iter("a")]
        self.assertEqual(len(links), 27)
        self.assertEqual(set(links), {pull["url"] for pull in pulls})

    def test_more_than_100_open_pulls_are_all_listed(self):
        pulls = open_pulls(1234, 40)
        for listed, kind, remaining, note in (
            (
                scoped_data()["pulls"],
                "older",
                1230,
                "4 active, 1 failing · 1,230 older",
            ),
            ([], "open", 1234, "In 40 visible projects"),
        ):
            with self.subTest(kind=kind):
                snapshot = fill(scoped_data() | {"pulls": listed}, github(pulls))
                self.assertEqual(self.tile(snapshot), ("1,234", note))
                self.assertEqual(
                    snapshot.findtext(".//li[@class='row older']//summary"),
                    f"{remaining:,} {kind}, in 40 projects",
                )
                links = [link.get("href") for link in snapshot.iter("a")]
                self.assertEqual(len(links), 1234)
                self.assertEqual(set(links), {pull["url"] for pull in pulls})

    def test_stale_foreign_and_duplicate_pulls_never_change_the_count(self):
        data = scoped_data()
        first = data["pulls"][0]
        closed = first | {
            "title": "Closed last week",
            "number": 5,
            "url": "https://github.com/example/booking-site/pull/5",
        }
        upper = first | {"url": first["url"].replace("example", "Example")}
        data["pulls"] = [first | {"title": "Old title"}, closed, upper]
        pulls = open_pulls()
        pulls += [
            pulls[0],
            pulls[5] | {"url": pulls[5]["url"].replace("project", "Project")},
        ]
        facts, _ = fill_status.build(
            json.loads(json.dumps(data), parse_float=Decimal), github(pulls)
        )
        snapshot = fill(data, github(pulls))

        self.assertEqual(self.tile(snapshot), ("27", "1 active, 1 failing · 26 older"))
        self.assertEqual(len(list(snapshot.iter("a"))), 27)
        self.assertEqual(
            [
                row.findtext("div/strong")
                for row in snapshot.findall(".//li[@class='row pull']")
            ],
            ["Fix time zones in reminders"],
        )
        self.assertNotIn("Closed last week", words(snapshot))
        self.assertIn("9 passed, 2 failed, 1 running", words(snapshot))
        self.assertEqual(
            facts["warnings"], ["pulls[1]: not open in the chosen scope, left out"]
        )

    def test_incomplete_github_list_never_shows_a_number(self):
        reason = "Search stopped after 20 results for one owner."
        good = open_pulls(5)
        cases = [
            (github(error=reason), reason),
            (github(error=" "), "No reason given."),
        ]
        cases += [
            (github(value), "GitHub returned an entry")
            for value in (
                None,
                {"items": good},
                [*good, None],
                [*good, good[0] | {"number": 99}],
                [*good, good[0] | {"number": True}],
                [*good, good[0] | {"title": None}],
                [*good, good[0] | {"project": "example/other"}],
                [*good, good[0] | {"url": "https://example.test/pull/31"}],
                [
                    *good,
                    {
                        "project": "stranger/shop",
                        "title": "Outside the scope",
                        "number": 1,
                        "url": "https://github.com/stranger/shop/pull/1",
                    },
                ],
            )
        ]
        for source, message in cases:
            with self.subTest(message=message):
                snapshot = fill(scoped_data(), source)
                self.assertEqual(
                    self.tile(snapshot),
                    ("-", "Incomplete. Some GitHub results could not be verified."),
                )
                panel = section(snapshot, "Open pull requests")
                self.assertNotIn(message, words(snapshot))
                self.assertIsNone(panel.find(".//details"))
                self.assertEqual(len(panel), 4)
                self.assertNotIn("Outside the scope", words(snapshot))
                text = snapshot.findtext("footer/details/pre")
                self.assertIn("Open PRs | - | Incomplete.", text)
                for number in ("4", "5", "6"):
                    self.assertNotIn(f"Open PRs | {number}", text)
        alone = fill(scoped_data() | {"pulls": None}, github(error=reason))
        self.assertEqual(len(section(alone, "Open pull requests")), 1)
        self.assertNotIn("known active", words(alone))

    def test_missing_github_reader_is_unavailable_but_other_bugs_are_not_hidden(self):
        with mock.patch.dict(sys.modules, {"github_pulls": None}):
            snapshot = fill(scoped_data())
        self.assertEqual(self.tile(snapshot)[0], "-")
        self.assertIn("Unavailable", self.tile(snapshot)[1])
        source = github([])
        source.collect_open_pulls.side_effect = RuntimeError("bug")
        with self.assertRaises(RuntimeError):
            fill(scoped_data(), source)

    def test_manual_list_without_a_scope_is_not_a_github_count(self):
        source = github(open_pulls())
        for data in (
            SNAPSHOT,
            sample_data(),
            sample_data() | {"pulls": [], "github_owners": None},
            sample_data() | {"github_owners": []},
        ):
            with self.subTest(has_pulls=bool(data.get("pulls"))):
                snapshot = fill(data, source)
                self.assertEqual(
                    self.tile(snapshot), ("-", "Unavailable. GitHub lookup is off.")
                )
                self.assertNotIn("Choose owners", words(snapshot))
                self.assertNotRegex(
                    snapshot.findtext("footer/details/pre"), r"Open PRs \| \d"
                )
        source.collect_open_pulls.assert_not_called()

    def test_verified_empty_scope_is_zero(self):
        snapshot = fill(scoped_data() | {"pulls": []}, github([]))
        self.assertEqual(self.tile(snapshot), ("0", None))
        panel = section(snapshot, "Open pull requests")
        self.assertEqual(words(panel), "No open pull requests found.")

    def test_invalid_input_never_reaches_github(self):
        source = github(open_pulls())
        for change in (
            {"github_pulls_approved": "true"},
            {"github_pulls_approved": 1},
            {"github_owners": ["org:sample-"]},
            {"github_owners": "user:example"},
            {"github_owners": ["example"]},
            {"github_owners": ["user:example", "org:a b"]},
            {"github_owners": ["user:example\n"]},
            {"github_owners": ["team:example"]},
            {"github_owners": [1]},
            {"needs": "wrong"},
            {"pulls": [{"project": "Online store"}]},
        ):
            with (
                self.subTest(change=change),
                self.assertRaises(fill_status.InputError) as caught,
            ):
                fill(scoped_data() | change, source)
            self.assertNotIn("example", str(caught.exception))
        source.signed_in_owner.assert_not_called()
        source.collect_open_pulls.assert_not_called()

    def test_plain_text_lists_every_pull_request_with_its_link(self):
        pulls = open_pulls(120, 12)
        snapshot = fill(scoped_data(), github(pulls))
        text = snapshot.findtext("footer/details/pre")
        self.assertIn("Open PRs | 120 | 4 active, 1 failing · 116 older", text)
        self.assertIn("116 older, in 12 projects", text)
        for pull in pulls:
            lines = [line for line in text.splitlines() if pull["url"] in line.split()]
            self.assertEqual(len(lines), 1, pull["url"])
            self.assertIn(str(pull["number"]), lines[0])
        self.assertIn(
            "Older change 103 https://github.com/example/project-8/pull/103 | PR 103",
            text,
        )

    def test_older_list_is_easy_to_open_and_tap_on_a_phone(self):
        result = page(scoped_data(), github(open_pulls()))
        self.assertIn('<meta name="viewport"', result)
        self.assertRegex(result, r"\nsummary \{[^}]*min-height: 44px")
        self.assertRegex(result, r"\.older a \{[^}]*min-height: 44px")
        self.assertRegex(result, r"\.older li \{[^}]*minmax\(0, 1fr\) auto")
        self.assertRegex(result, r"body \{[^}]*overflow-wrap: anywhere")

    def test_scope_names_and_owner_choices_stay_out_of_the_page(self):
        data = scoped_data() | {"github_owners": ["user:example", "org:hidden-client"]}
        for source in (github(open_pulls()), github(error="Search timed out.")):
            result = page(data, source)
            self.assertNotIn("hidden-client", result)
            self.assertNotIn("user:example", result)

    def test_private_opt_in_and_evidence_gaps_override_verified_figures(self):
        rules = re.findall(
            r"^\| ([^|\n]+) \| (\w+) \| [^|\n]+ \|$", COSTS, re.MULTILINE
        )
        denied = "Access unavailable or denied"
        for conditions, expected in (
            ({"Outside the verified private inbox", denied}, "Omit"),
            ({"Missing or revoked authorization", denied}, "Omit"),
            ({denied}, "Unknown"),
            ({"Empty, malformed, partial, stale or late data"}, "Unknown"),
            ({"Detail disagrees with the summary"}, "Unknown"),
            ({"No direct allowance evidence"}, "Unknown"),
            ({"First or unchanged warning condition"}, "Omit"),
            (set(), "Show"),
        ):
            with self.subTest(conditions=conditions):
                events = conditions | {"Verified figure"}
                action = next(
                    (action for event, action in rules if event in events), None
                )
                self.assertEqual(action, expected)

        briefing, monitor = SCHEDULES.split("### Monitor prompt")
        self.assertRegex(briefing, r"separate.*opt-in.*inbox.md#optional-github-costs")
        self.assertRegex(monitor, r"Never.*billing")
        self.assertRegex(COSTS, r"Never.*expand access")
        self.assertRegex(
            COSTS, r"limited to projects.*only summaries.*repository.*verify"
        )
        self.assertRegex(COSTS, r"Only with payer-wide authorization.*usage.*detail")
        self.assertRegex(COSTS, r"free minutes.*payer.*cycle")

    def test_project_comparison_uses_net_once_and_rounds_only_for_display(self):
        items = [
            {"grossAmount": 3, "discountAmount": 3, "netAmount": 0},
            {"grossAmount": 2, "discountAmount": 1, "netAmount": 1},
            {"netAmount": Decimal("0.004")},
            {"netAmount": Decimal("0.004")},
        ]
        fields = re.findall(r"usageItems\[\]\.(\w+)", COSTS)
        self.assertEqual(fields, ["netAmount"])
        net = sum(row[fields[0]] for row in items)
        table = fill_costs(
            payer(
                ("0", "0", "0", str(net)),
                projects=[{"name": "A & B", "net": str(net), "prior": "0"}],
            )
        ).find(".//table")

        self.assertEqual(
            [cell.text for cell in table.findall(".//th[@scope='col']")],
            ["Project", "Dec 2031 to date", "Nov 2031 full month"],
        )
        self.assertEqual(
            [cell.text for cell in table.findall("tbody/tr/*")],
            ["A & B", "$1.01", "$0.00"],
        )
        self.assertEqual(
            [cell.text for cell in table.findall("tfoot/tr/td")], ["$1.01", "$0.00"]
        )
        self.assertIn("Unattributed", COSTS)

    def test_daily_discrepancy_preserves_the_summary_and_explains_coverage(self):
        messages = re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \|$", COSTS, re.MULTILINE)
        summary = [Decimal(0), Decimal("1.20"), Decimal("0.37")]
        detail = [Decimal(0), Decimal("1.20"), Decimal("0.21")]
        monthly = Decimal("1.57")
        self.assertNotEqual(monthly, sum(detail))
        for rows, complete, expected in (
            (detail, True, "Open UTC day only"),
            (detail, False, "Incomplete coverage"),
            (detail[:-1], True, "Incomplete coverage"),
            ([detail[1], detail[0], detail[2]], True, "Totals differ"),
            ([*detail[:2], Decimal("0.369")], True, "Open UTC day only"),
        ):
            with self.subTest(rows=rows, complete=complete):
                evidence = {"Totals differ"}
                if not complete or len(rows) != len(summary):
                    evidence.add("Incomplete coverage")
                if (
                    rows[:-1] == summary[:-1]
                    and monthly - summary[-1] == sum(rows) - rows[-1]
                ):
                    evidence.add("Open UTC day only")
                condition, note = next(
                    (label, text) for label, text in messages if label in evidence
                )
                self.assertEqual(condition, expected)
                self.assertEqual(
                    "today" in note.lower(), expected == "Open UTC day only"
                )
                snapshot = fill_costs(
                    payer(
                        ("1", "1", "1", str(monthly)),
                        coverage=note,
                        projects=[{"name": "Online store", "net": str(sum(rows))}],
                        comparison="Up 1.00",
                        estimate="$3.00 to $4.00",
                        savings="Use fewer minutes",
                        warning="Limit reached",
                    )
                )
                costs = snapshot.find(".//div[@class='tile costs']")
                self.assertEqual(costs.findtext("strong"), "$1.57")
                self.assertTrue(
                    costs.findtext("p[@class='quiet coverage']").startswith(note)
                )
                self.assertIn(note, snapshot.findtext("footer/details/pre"))
                self.assertIsNone(costs.find(".//table"))
                self.assertEqual(cost_facts(snapshot), {})
                self.assertNotIn("Limit reached", words(snapshot))

    def test_matching_discounts_cannot_fix_an_inconsistent_reported_net(self):
        summary = {"grossAmount": 7, "discountAmount": 4, "netAmount": 2}
        detail = [
            {"grossAmount": 4, "discountAmount": 4, "netAmount": 0},
            {"grossAmount": 1, "discountAmount": 0, "netAmount": 1},
        ]
        self.assertEqual(
            sum(row["discountAmount"] for row in detail), summary["discountAmount"]
        )
        net = summary[re.search(r"usageItems\[\]\.(\w+)", COSTS)[1]]
        self.assertNotEqual(net, sum(row["netAmount"] for row in detail))
        self.assertNotEqual(net, summary["grossAmount"] - summary["discountAmount"])
        note = re.search(r"“(Provisional\.[^”]+)”", COSTS)[1]
        costs = fill_costs(payer(("1", "1", "1", str(net)), coverage=note)).find(
            ".//div[@class='tile costs']"
        )
        self.assertEqual(costs.findtext("strong"), "$2.00")
        self.assertIn(note, costs.findtext("p[@class='quiet coverage']"))

    def test_matched_days_exclude_today_and_cap_at_the_shorter_month(self):
        self.assertRegex(COSTS, r"complete UTC days.*shorter month")
        self.assertRegex(COSTS, r"percentage.*zero")
        for today, previous, count in (
            (date(2032, 1, 1), "Dec 2031", 0),
            (date(2032, 1, 9), "Dec 2031", 8),
            (date(2032, 3, 31), "Feb 2032", 29),
            (date(2033, 3, 31), "Feb 2033", 28),
        ):
            with self.subTest(today=today):
                prior = today.replace(day=1) - timedelta(days=1)
                days = min(today.day - 1, prior.day)
                comparison = f"First {days} days" if days else None
                months = []
                month = today.replace(day=1)
                for _ in range(4):
                    months.insert(0, {"month": f"{month:%Y-%m}", "net": "1"})
                    month = (month - timedelta(days=1)).replace(day=1)
                snapshot = fill_costs(
                    payer(
                        (),
                        months=months,
                        verified_days=today.day - 1,
                        comparison=comparison,
                        projects=[{"name": "Online store", "net": "1"}],
                    ),
                    snapshot_time=f"{today}T12:00:00Z",
                )
                self.assertIn(previous + " full month", list(snapshot.itertext()))
                self.assertEqual(
                    cost_facts(snapshot),
                    {"Same days": f"First {count} days"} if count else {},
                )

    def test_estimates_and_warnings_are_distinct_from_actuals(self):
        self.assertRegex(COSTS, r"seven consecutive.*complete.*days")
        self.assertRegex(COSTS, r"month to date.*last three complete days")
        self.assertRegex(COSTS, r"owner.*monthly warning limit.*currency")
        self.assertRegex(COSTS, r"new crossing.*comparable private snapshot")
        self.assertRegex(COSTS, r"actual net.*agreed limit")
        self.assertRegex(COSTS, r"Suppress.*repeated.*queued")
        self.assertRegex(COSTS, r"savings only.*dated evidence.*net cost")
        complete_days = [1] * 7 + [4] * 3
        subtotal = Decimal(sum(complete_days))
        rates = subtotal / len(complete_days), Decimal(sum(complete_days[-3:])) / 3
        remaining_days = 31 - len(complete_days)
        estimate = " to ".join(
            f"${subtotal + remaining_days * rate:.2f}" for rate in rates
        )

        snapshot = fill_costs(
            payer(
                ("1", "1", "1", "28"),
                verified_days=len(complete_days),
                estimate=estimate,
                warning="Limit reached",
            ),
            snapshot_time="2031-12-11T12:00:00Z",
        )
        costs = snapshot.find(".//div[@class='tile costs']")
        self.assertEqual(costs.findtext("strong"), "$28.00")
        self.assertEqual(
            cost_facts(snapshot), {"Month-end estimate": "$58.90 to $103.00"}
        )
        self.assertEqual(
            costs.findtext("p[@class='warning state is-waiting']"), "Limit reached"
        )

    def test_near_limit_warning_requires_a_new_crossing_by_actual_spend(self):
        setup = (PACKAGE / "setup.md").read_text(encoding="utf-8")
        self.assertIn("inbox.md#optional-github-costs", setup)
        self.assertIn("only in the private inbox", setup)
        percentage = re.search(r"actual net reaches (\d+)% of the agreed limit", COSTS)
        self.assertIsNotNone(percentage)
        threshold = Decimal(50) * Decimal(percentage[1]) / 100
        for prior, current, warn in (
            (None, "45", False),
            ("20", "44.99", False),
            ("44.99", "45", True),
            ("45", "46", False),
            ("40", "51", True),
        ):
            with self.subTest(prior=prior, current=current):
                crossing = prior is not None and Decimal(prior) < threshold <= Decimal(
                    current
                )
                self.assertEqual(crossing, warn)


if __name__ == "__main__":
    unittest.main()
