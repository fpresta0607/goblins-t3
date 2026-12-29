"""Offline checks for the files installers read or copy."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "goblins"
OVERVIEW = ROOT / "README.md"
GUIDE = ROOT / "GUIDE.md"
ICON = PACKAGE / "icon.png"
STATUS = PACKAGE / "status.html"
HELPERS = tuple(
    PACKAGE / name for name in ("fill_status.py", "github_pulls.py", "fallback.py")
)
SKILL = PACKAGE / "SKILL.md"
ROUTING = PACKAGE / "routing.txt"
REFERENCES = tuple(
    PACKAGE / name
    for name in (
        "setup.md",
        "placement.md",
        "inbox.md",
        "fallback.md",
        "schedules.md",
        "away.md",
        "cleanup.md",
        "github.md",
        "recovery.md",
        "status.md",
        "review.md",
    )
)
SHIPPING = PACKAGE / "shipping.md"
FLOW = PACKAGE / "workflows/goblins-ship.ts"
sys.path.insert(0, str(ROOT))

import install
import release


def read_policy():
    return "\n".join(path.read_text(encoding="utf-8") for path in (SKILL, *REFERENCES))


# Invented paths of shared work in the guide and in setup, and how SQLite names a file.
EXAMPLES = ("C:/Python312/", "C:/Users/Ada/", "/home/ada/", '"file://')


def check_public_text(text):
    private = re.compile(
        r"t3-thread:|mcp:launch:|thread:delegated-task:|file://|https?://[^\s/]+@"
        r"|\b[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\b"
        r"|\b[a-z]:[\\/]|/(?:home|Users)/|-----BEGIN [A-Z ]*PRIVATE KEY"
        r"|(?:^|[/\\])skills[/\\]learned[/\\]|(?:codex|claudeAgent)_[\w-]+@"
        r"|\b(?:environmentId|projectId|scheduledTaskId|providerInstanceId|threadId|confirmedOn)['\"]?\s*[:=]\s*['\"][\w.:-]+['\"]"
        r"|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|\b(?:ssh|t3-environment)://"
        r"|\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{16,}",
        re.IGNORECASE,
    )
    for number, line in enumerate(text.splitlines(), 1):
        for example in EXAMPLES:
            line = line.replace(example, "")
        if private.search(line):
            raise ValueError(
                f"Possible private or machine-specific content on line {number}"
            )


def check_skill(text):
    # The package uses a flat header with two single-line fields.
    header = re.match(r"\A---\n(.+?)\n---\n", text, re.DOTALL)
    if not header or not text[header.end() :].strip():
        raise ValueError("Missing skill header or body")
    fields = header[1].splitlines()
    if len(fields) != 2 or f"name: {PACKAGE.name}" not in fields:
        raise ValueError("Expected a matching name and a description")
    fields.remove(f"name: {PACKAGE.name}")
    description = fields[0].removeprefix("description: ")
    if (
        description == fields[0]
        or not 1 <= len(description) <= 1024
        or not description[0].isalpha()
        or re.search(r":(?:\s|$)|\s#", description)
    ):
        raise ValueError("Expected a plain single-line YAML description")


def check_routing(text):
    if not text.startswith("- ") or any(
        not line.startswith("  ") for line in text.splitlines()[1:]
    ):
        raise ValueError("Expected a single routing bullet")
    for token in (PACKAGE.name, "t3_thread_send", 'mode: "auto"'):
        if text.count(f"`{token}`") != 1:
            raise ValueError(f"Expected one routing reference to {token}")


def check_links(path, text):
    targets = set()
    for destination in re.findall(r"\]\(([^)\n]*)\)", text):
        url = urlsplit(destination)
        if url.scheme == "https" and url.hostname:
            continue
        relative = unquote(url.path)
        if (
            not destination
            or url.scheme
            or url.netloc
            or relative.startswith("/")
            or "\\" in relative
        ):
            raise ValueError("Invalid or nonportable link")
        target = path.parent if relative else path
        for part in Path(relative).parts:
            if part == "..":
                target = target.parent
            else:
                # Check the spelling even on case-insensitive filesystems.
                if not target.is_dir() or part not in {
                    p.name for p in target.iterdir()
                }:
                    raise ValueError("Missing or incorrectly capitalized link")
                target = target / part
            if not target.is_relative_to(ROOT) or target.is_symlink():
                raise ValueError("Link outside the package repository")
        targets.add(target)
        if url.fragment:
            if target not in (OVERVIEW, GUIDE, SKILL, SHIPPING, *REFERENCES):
                raise ValueError("Unexpected anchor target")
            headings = re.findall(
                r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.MULTILINE
            )
            if unquote(url.fragment) not in {
                re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings
            }:
                raise ValueError("Missing heading")
    if path in (OVERVIEW, GUIDE) and not {SKILL, ROUTING} <= targets:
        raise ValueError("README must link both installable files")


def check_schedules(text):
    examples = {}
    for line in text.splitlines():
        if "fixed_time" in line or "everyMs:" in line:
            kind = "daily" if "fixed_time" in line else "monitor"
            if kind == "monitor" and not re.search(r"\binterval\b", line):
                raise ValueError("Monitor requires an interval schedule")
            if kind in examples:
                raise ValueError(f"Duplicate {kind} schedule example")
            examples[kind] = sorted(
                re.findall(
                    r"\b(bindToCurrentThread|freshSession|everyMs):\s*(\w+)", line
                )
            )
    if examples != {
        "daily": [("bindToCurrentThread", "false"), ("freshSession", "true")],
        "monitor": [
            ("bindToCurrentThread", "false"),
            ("everyMs", str(15 * 60 * 1000)),
            ("freshSession", "true"),
        ],
    }:
        raise ValueError(
            "Check briefing and monitor destinations, sessions and interval"
        )


def check_monitor(text):
    prompt = "\n".join(re.findall(r"^> (.+)$", text, re.MULTILINE))
    allowed = {
        "t3_project_list",
        "t3_thread_list",
        "t3_thread_read",
        "t3_queue",
        "may_move",
        "issue_projects",
        "not_read",
        "pull_request_read",
        "t3_thread_send",
        "t3_environment_read",
    }
    tools = re.findall(r"`([a-z][a-z0-9]*_\w+|AskUserQuestion)`", prompt)
    if (
        set(tools) - allowed
        or tools.count("t3_thread_send") != 1
        or "t3_queue" not in tools
    ):
        raise ValueError("Check monitor tools and consolidated report")
    options = re.findall(r"""\b(action|mode)["']?\s*:\s*["']?(\w+)""", prompt)
    if sorted(options) != [("action", "list"), ("mode", "auto")]:
        raise ValueError("Check monitor delivery and queue access")


def first_action(section, events):
    rules = re.findall(
        r"^ *\| ([^|\n]+) \| `?([\w ]+)`? \| [^|\n]+ \|$", section, re.MULTILINE
    )
    return next((action for event, action in rules if event in events), None)


class PackageTests(unittest.TestCase):
    def test_guided_setup_is_scoped_reversible_and_idempotent(self):
        setup = (
            read_policy().split("### Guided setup and undo")[1].split("## Install")[0]
        )
        for finding, expected in (
            ("Existing match", "Reuse"),
            ("No approval", "Skip"),
            ("Missing feature", "Skip"),
            ("Unknown state or conflict", "Hold"),
            ("Desktop only", "Guide"),
            ("Approved and supported", "Apply"),
        ):
            with self.subTest(finding=finding):
                self.assertEqual(
                    first_action(setup, {finding, "Approved and supported"}), expected
                )
        self.assertRegex(
            setup,
            r"(?s)one preview.*no-change option.*read back.*Undo my Goblins setup",
        )

    def test_snapshot_is_private_without_a_live_connection(self):
        policy = read_policy().split("### On-demand status")[1].split("### Reports")[0]
        for request, expected in (
            ("Private scope unverified", "Hold"),
            ("Global CEO view requested elsewhere", "Route"),
            ("Preview unavailable", "Screenshot"),
            ("Link a PR to the inbox", "Check"),
            ("Open PR or diff", "Offer"),
            ("Missing HTML tools", "Text"),
            ("Approved snapshot", "Render"),
        ):
            with self.subTest(request=request):
                self.assertEqual(
                    first_action(policy, {request, "Approved snapshot"}), expected
                )
        self.assertLess(policy.index("html_preview"), policy.index("html_render"))
        self.assertRegex(policy, r"Only .*Global CEO.*same turn")
        self.assertIn("absolute file path and height", policy)
        self.assertIn("never render in a manager", policy)
        template = STATUS.read_text(encoding="utf-8")
        self.assertNotRegex(
            template, r"(?i)://|<script|<iframe|\bon\w+\s*=|@import|url\("
        )
        for field in (
            "SNAPSHOT_TIME_WITH_ZONE",
            "ACTION_PROJECT",
            "ACTION_TITLE",
            "ACCOUNT_NAME",
            "LIMIT_LEFT",
            "OPEN_PR_COUNT",
            "PR_CHECKS",
            "PLAIN_TEXT_SUMMARY",
        ):
            self.assertIn("{{" + field + "}}", template)
        body = template.split("<body>")[1].split("</body>")[0]
        for tag in ("h3", "dd", "pre"):
            values = re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", body, re.DOTALL)
            self.assertTrue(values)
            for value in values:
                self.assertRegex(value, r"^\{\{[A-Z_]+\}\}$")

    def test_entry_skill_links_each_on_demand_reference_once(self):
        entry = SKILL.read_text(encoding="utf-8")
        self.assertLess(len(entry.splitlines()), 500)
        self.assertCountEqual(
            re.findall(r"\]\(([\w-]+\.md)\)", entry),
            [path.name for path in (SHIPPING, *REFERENCES)],
        )
        for path in REFERENCES:
            heading = path.read_text(encoding="utf-8").splitlines()[0]
            self.assertTrue(heading.startswith("## "))
            self.assertNotIn(heading, entry)

    def test_manager_wait_needs_a_precise_event_and_a_peer_reply(self):
        section = read_policy().split("## Coordinate directly")[1].split("\n## ")[0]
        self.assertIn("t3_thread_send", section)
        self.assertRegex(section, r"Both record.*event.*who sends.*who receives")
        self.assertIn("never approval", section)
        self.assertIn("Complete all independent work", section)
        self.assertIn("keeping client data", section)
        self.assertRegex(section, r"Flag.*Global CEO.*queued.*nobody asked")
        self.assertRegex(section, r"shipped.*unclear.*checksum")
        self.assertIn("one stall notice", section)
        for facts, outcome in (
            ({"Unclear end event", "No peer confirmation"}, "Stall"),
            ({"Unclear end event", "Confirmed wait"}, "Stall"),
            ({"No peer confirmation", "Verified matching event"}, "Stall"),
            ({"Unsafe or unverified peer", "Confirmed wait"}, "Hold"),
            ({"Producer failed", "Confirmed wait"}, "Block"),
            ({"Producer failed", "No peer confirmation"}, "Block"),
            ({"Confirmed wait"}, "Continue"),
            ({"Confirmed wait", "Verified matching event"}, "Resume"),
            ({"Duplicate or superseded notice", "Verified matching event"}, "Skip"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(section, facts), outcome)

    def test_release_scope_only_changes_for_fixes_or_owner_direction(self):
        section = read_policy().split("## Keep a release focused")[1].split("\n## ")[0]
        self.assertRegex(
            section,
            r"Owner explicitly requests it now.*even after final review starts"
            r".*rerun checks and review",
        )
        self.assertRegex(section, r"New idea .*next release.*urgent an agent")
        for facts, outcome in (
            ({"New idea"}, "Defer"),
            ({"Fix for this release"}, "Fix"),
            ({"Fix for this release", "Owner explicitly requests it now"}, "Fix"),
            ({"Owner explicitly requests it now", "New idea"}, "Include"),
            ({"New idea", "Unclear scope or authority"}, "Hold"),
            ({"Unclear scope or authority", "Fix for this release"}, "Hold"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(section, facts), outcome)

    def test_ready_to_push_reviews_the_integrated_diff_before_release_jobs(self):
        section = read_policy().split("### Ready to push")[1].split("\n## ")[0]
        self.assertRegex(
            section,
            r"(?is)integrate.*focused local checks.*leaving full suites"
            r" to the machines named in the entry skill.*one consolidated"
            r".*independent review.*whole candidate diff.*before push"
            r".*every finding.*blocking.*next version.*verify.*fix",
        )
        for rule in (
            r"release matrices.*only on the reviewed, unchanging commit, once",
            r"Reuse.*result.*investigate a failure before any authorized retry",
            r"human approval at its original control",
            r"Cancel.*only when.*replaced.*authority.*nobody else needs it",
            r"Never carry a replaced revision's results forward",
            r"Readiness grants no push, merge or release permission",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rule)

    def test_heavy_checks_follow_the_measured_room_without_granting_a_push(self):
        section = read_policy().split("## Verify the candidate")[1].split("\n### ")[0]
        for rule in (
            r"full suites.*public repository.*GitHub's standard hosted runners",
            (
                r"private one.*linked machine approved for that project.*pull request checks"
                r" after checking the cost.*paid minutes"
            ),
            r"private one on the owner's computer",
            r"any computer, also the owner's.*\[measured room\]"
            r"\(placement\.md#heavy-runs-by-the-measured-room\)",
            r"timeout on a busy machine.*neither a pass nor a bug.*quiet one",
            r"Pushing.*public repository publishes.*owner's permission.*private data",
            r"setup yes counts as that permission for work branches only.*grants no other permission to push",
            r"[Nn]ever run untrusted code on shared self-hosted machines",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rule)

    def test_worker_effort_follows_the_role_and_supported_options(self):
        placement = (PACKAGE / "placement.md").read_text("utf-8")
        effort = placement.partition("### Choose reasoning effort\n")[2].split(
            "\n### "
        )[0]
        for rule in (
            r"Keep the existing effort unless the owner opted in.*explicit choice first",
            r"extra high effort for final review and for installer work.*someone's files",
            r"high for building and medium for tests, packaging or small fixes",
            r"approved model's supported `target\.options`",
            r"unsupported, hold.*report.*without substituting a setting, model or provider",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(effort, rule)
        self.assertIn("setup.md", effort)
        setup = (PACKAGE / "setup.md").read_text("utf-8")
        self.assertRegex(
            setup.split("### Optional models and reasoning\n")[1].split("\n### ")[0],
            r"effort levels.*placement\.md#choose-reasoning-effort.*opt-in",
        )
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        for applied in (
            r"extra high effort for final review and risky installer work",
            r"high for building",
            r"medium for tests, packaging or small fixes",
        ):
            with self.subTest(applied=applied):
                self.assertRegex(
                    guide.split("### Optional models and reasoning\n")[1].split(
                        "\n### "
                    )[0],
                    applied,
                )

    def test_goal_starts_once_and_stops_at_the_first_boundary(self):
        placement = (PACKAGE / "placement.md").read_text("utf-8")
        goals = placement.partition("### Bounded T3 goals\n")[2].split("\n### ")[0]
        ready = "Authorized bounded work"
        stop = "Newer hold, changed permission or replaced revision"
        gate = "Unverified permission, unresolved gate or uncertain delivery"
        done = "Verified result or goal limit reached"
        matching = "Matching goal or queued send"
        for facts, expected in (
            ({ready}, "Set"),
            ({ready, "No enforceable stop or limit"}, "Skip"),
            ({ready, "Conflicting goal or active work"}, "Keep"),
            ({ready, matching}, "Reuse"),
            ({ready, matching, gate}, "Hold"),
            ({ready, matching, done}, "Stop"),
            ({ready, matching, gate, stop}, "Stop"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(goals, facts), expected)
        for rule in (
            r"original owner, never an agent relay.*both the goal and the work",
            r"scope and a finite limit",
            r"permitted native control.*written wait cannot",
            r"latest owner instructions.*before sending, on receipt.*every continuation",
            r"usage limit follows `fallback\.md`",
            r"original limit, once per verified release.*never reopens",
            r'`/goal <objective>` once.*mode: "queue".*without attachments.*native goal',
            r"first gate or stop, report once, finish only this reporting goal",
            r"Never mark the underlying work done",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(goals, rule)
        entry = SKILL.read_text("utf-8")
        self.assertRegex(entry, r"placement\.md.*`/goal`")
        self.assertIn("load instruction immediately after `/goal `", entry)

    def test_connection_check_respects_project_choices_before_any_probe(self):
        section = (
            read_policy().split("## Check project connections")[1].split("\n## ")[0]
        )
        for event, outcome in (
            ("Not needed", "Skip"),
            ("Scope unknown or read not approved", "Hold"),
            ("Tool unavailable", "Guide"),
            ("Sign-in required", "Guide"),
            ("In scope", "Check"),
        ):
            self.assertEqual(first_action(section, {event, "In scope"}), outcome)
        self.assertRegex(section, r"Never ask again.*explicitly reopens")
        self.assertRegex(section, r"read-only metadata")
        self.assertIn("Settings icon picker", read_policy())

    def test_pr_association_requires_privacy_and_protection_against_settlement(self):
        section = read_policy().split("### Show new PRs")[1].split("\n### ")[0]
        approved = "Approved private inbox protected from settlement"
        for event, expected in (
            ("Private scope unverified", "Hold"),
            ("Cross-project visibility not authorized", "Hold"),
            ("Auto-settle or archive possible or unknown", "Source"),
            ("No supported inbox target", "Source"),
            ("Stack or reverse links outside scope", "Source"),
            ("Already linked", "Reuse"),
            (approved, "Link"),
        ):
            self.assertEqual(first_action(section, {event, approved}), expected)
        self.assertIn("list_thread_pull_requests", section)
        self.assertIn("Auto-settle behavior > Never", section)
        self.assertRegex(section, r"link_pull_requests.*threadId")
        self.assertRegex(section, r"invalidUrls.*alreadyLinked.*read back")
        self.assertRegex(section, r"watches.*at source")

    def test_installer_files(self):
        self.assertEqual(
            {path for path in PACKAGE.rglob("*") if path.is_file()},
            {
                *(SKILL, ROUTING, ICON, STATUS, SHIPPING, FLOW, *REFERENCES, *HELPERS),
                *(PACKAGE / name for name in install.SHARED_WORK_FILES),
            },
        )
        for path in (ROOT / name for name in release.FILES):
            with self.subTest(file=path.name):
                self.assertFalse(path.is_symlink())
                if path.suffix in {".png", ".webp"}:
                    continue
                text = path.read_text(encoding="utf-8")
                check_public_text(text)
                if path.name == "CATALOG.md" or (
                    path.name == "SKILL.md" and path != SKILL
                ):
                    check_links(path, text)
                if path.name == "SKILL.md":
                    self.assertRegex(
                        text,
                        rf"^---\nname: {re.escape(path.parent.name)}\ndescription: .+\n---\n",
                    )

    def test_install_and_update_match_the_release(self):
        guide = GUIDE.read_text(encoding="utf-8")
        skill = read_policy()
        version = release.NAME.removeprefix("goblins-")
        intro, notes = guide.split("## Release notes", 1)
        for section in (intro, notes, skill):
            self.assertIn(version, section)
        self.assertIn(f"{len(install.companions('all'))} companion", intro)
        for action in ("install", "update"):
            command = f"python -B install.py {action}"
            self.assertIn(command, intro)
            self.assertIn(command, skill)
        self.assertLess(
            intro.index("install.py install"), intro.index("Set up Goblins")
        )
        overview = OVERVIEW.read_text(encoding="utf-8")
        for text in (overview, guide, skill):
            self.assertNotRegex(text, r"--(?:activate|shared-alias)\b")
            self.assertIn("Set up Goblins", text)
        self.assertIn("Apply these changes? [yes], [details], [N] cancel ", guide)
        self.assertIn('Open T3 and say "Set up Goblins"', guide)
        self.assertIn("Existing Goblins rules were left unchanged.", guide)
        self.assertRegex(guide, r"CODEX_HOME.*shared skills")
        self.assertRegex(guide, r"CLAUDE_CONFIG_DIR.*skip.*Claude Code")

    def test_setup_offers_routing_once_and_leaves_unsafe_files_to_the_owner(self):
        setup = (PACKAGE / "setup.md").read_text(encoding="utf-8")
        routing = setup.split("### Optional routing in T3\n")[1].split("\n##")[0]
        self.assertRegex(routing, r"(?is)show.*routing\.txt.*ask once.*provider.*path")
        for finding, expected in (
            ("Matching rule", "Reuse"),
            ("Linked or shared file", "Explain"),
            ("Edited or ambiguous rule", "Explain"),
            ("Verified older rule", "Offer"),
            ("No approval", "Skip"),
            ("Approved new rule", "Append"),
        ):
            with self.subTest(finding=finding):
                self.assertEqual(
                    first_action(routing, {finding, "Approved new rule"}), expected
                )
        for conflict in ("Linked or shared file", "Edited or ambiguous rule"):
            self.assertEqual(
                first_action(routing, {conflict, "Verified older rule"}), "Explain"
            )
        self.assertRegex(routing, r"Verified older rule.*only if.*requires.*approval")
        self.assertRegex(routing, r"(?is)backup.*read back.*undo")
        self.assertRegex(routing, r"(?is)skill-only.*explicit.*other threads")

    def test_core_keeps_provider_specific_steps_optional(self):
        optional = "|".join(
            re.escape(name) for name in install.companions("all", has_design=True)
        )
        dependency = re.compile(
            rf"`(?:{optional}|request_user_input_async|AskUserQuestion|dataviz)`"
            r"|\b(?:haiku|sonnet|opus|gpt-\d|gemini-\d)\b",
            re.IGNORECASE,
        )

        def unsupported(text):
            for paragraph in text.split("\n\n"):
                if dependency.search(paragraph) and not re.search(
                    r"\b(?:without|otherwise|fallback|if absent|when present or|plain options|plain text|suspend all)\b",
                    paragraph,
                    re.IGNORECASE,
                ):
                    yield paragraph.splitlines()[0]

        for path in (SKILL, ROUTING, *REFERENCES):
            with self.subTest(path=path.name):
                self.assertEqual(list(unsupported(path.read_text("utf-8"))), [])
        for required in ("Use `to-spec`.", "Call `AskUserQuestion`.", "Use Haiku."):
            self.assertEqual(list(unsupported(required)), [required])
        self.assertIn("available in this session", read_policy())
        self.assertIn("one line", SKILL.read_text("utf-8"))

    def test_fresh_routing_matches_managers_and_native_questions(self):
        rule = ROUTING.read_text(encoding="utf-8")
        self.assertNotIn("never a required hop", rule)
        self.assertIn("standing setup grant", rule)
        self.assertIn("other new chats and schedules", rule)
        self.assertIn("all owner decisions", rule)
        for tool in ("request_user_input_async", "AskUserQuestion"):
            self.assertIn(tool, rule)

    def test_issue_reporting_is_available_without_the_retro_companion(self):
        skill = read_policy()
        self.assertRegex(skill, r"issue reporting.*off by default")
        report = skill.split("## Report a Goblins issue")[1].split("## ")[0]
        self.assertIn("fpresta0607/goblins-t3", report)
        self.assertLess(report.index("refuse"), report.index("Search open issues"))
        self.assertLess(
            report.index("Search open issues"), report.index("create_issue")
        )
        self.assertIn("exact safe title and body or comment", report)
        self.assertIn("manual duplicate check", report)
        self.assertIn("Local-only work stays offline", report)

    def test_skill_and_routing(self):
        check_skill(SKILL.read_text(encoding="utf-8"))
        check_routing(ROUTING.read_text(encoding="utf-8"))

    def test_setup_request_is_a_read_only_preview_on_every_run(self):
        guide = GUIDE.read_text(encoding="utf-8")
        first = (
            read_policy().split("## First request\n")[1].split("### Guided setup")[0]
        )
        self.assertIn("\nSet up Goblins\n", guide)
        self.assertIn("Set up Goblins", first)
        self.assertIn("no prefix", first)
        self.assertRegex(
            first, r"(?s)read-only.*preview.*explicitly approved.*read back"
        )
        self.assertRegex(first, r"matching setup.*no changes")
        self.assertNotRegex(
            first, r"\x60(?:t3_thread_launch|schedule_task|--apply)\x60"
        )

    def test_owner_and_recovery_decision_tables(self):
        skill = read_policy()
        rows = dict(re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \|$", skill, re.MULTILINE))
        cases = {
            "Requested new project thread": ("verified", "independent", "worktree"),
            "Bounded parallel work": (
                "interactive",
                "verified",
                "links",
                "outcomes",
                "parent",
            ),
            "Unavailable grouping": ("unknown", "unchanged"),
            "Stale group": ("authorization", "thread alone"),
            "Work already completed": ("verify", "ignore duplicate", "findings"),
            "Native retry or resume pending": ("t3", "do not start"),
            "Unclear provider error": (
                "connection",
                "sign-in",
                "subscription",
                "without guessing",
            ),
            "Pinned or incompatible workflow": ("preserve", "gates", "cannot clear"),
        }
        for situation, safeguards in cases.items():
            with self.subTest(situation=situation):
                self.assertIn(situation, rows)
                for guard in safeguards:
                    self.assertIn(guard, rows[situation].lower())

    def test_native_visibility_and_permission_boundaries(self):
        skill = read_policy()
        mapping = skill.split("## Verify project mapping\n")[1].split("\n## ")[0]
        workers = skill.split("## Delegate from the owning project thread\n")[1].split(
            "\n## "
        )[0]
        groups = workers.split("### Thread groups\n")[1].split("\n### ")[0]
        recovery = skill.split("## Provider recovery\n")[1].split("\n## ")[0]
        for token in (
            "projectId",
            "t3_thread_read",
            "generateTitle: false",
        ):
            self.assertIn(token, mapping)
        self.assertIn("Remove from group", groups)
        self.assertRegex(groups, r"inherit.*across projects.*Global CEO")
        self.assertRegex(groups, r"(?i)delegated tasks.*workflow steps.*outside groups")
        self.assertRegex(workers, r"(?s)parentThreadId.*readOnly.*withhold.*link")
        self.assertIn("Ctrl+K > Open workflows > All runs", workers)
        self.assertRegex(
            recovery, r"(?i)never.*paid credentials.*rerun builds.*approvals"
        )

    def test_manager_routes_all_owner_decisions_but_keeps_controls_at_source(self):
        skill = read_policy()
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        self.assertRegex(route, r"Never ask.*manager thread")
        self.assertRegex(
            route, r"missing.*ambiguous.*shared.*unverified.*without disclosing"
        )
        self.assertRegex(
            route, r"one active pinned top-level thread titled exactly Global CEO"
        )
        self.assertRegex(route, r't3_thread_send.*mode: "auto".*once')
        self.assertRegex(route, r"question.*2 to 4.*recommendation.*trade-off")
        self.assertRegex(route, r"project.*revision.*evidence.*source link")
        self.assertRegex(route, r"verified.*image path.*if.*relevant")
        self.assertRegex(route, r"queued.*sent.*never restart")
        for decision in ("Routine manager decision", "Consequential owner decision"):
            for events, expected in (
                ({decision}, "Inbox"),
                ({decision, "Missing or unsafe inbox"}, "Hold"),
                ({decision, "Managed child"}, "Parent"),
                ({decision, "Secret, access, sign-in or approval"}, "Source"),
            ):
                with self.subTest(events=events):
                    self.assertEqual(first_action(route, events), expected)
        self.assertEqual(first_action(route, {"Routine direct task input"}), "Local")

    def test_manager_and_inbox_close_the_reporting_gap_after_a_worker_wake(self):
        skill = read_policy()
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        wake = {"Child wake with green PR awaiting owner choice"}
        for events, outcome in (
            (wake, "Inbox"),
            (wake | {"Inbox refused while waiting for owner"}, "Queue"),
            (wake | {"Report already delivered or queued"}, "Skip"),
            (wake | {"No inbox configured"}, "Local"),
            (wake | {"Missing or unsafe inbox"}, "Hold"),
            (wake | {"Secret, access, sign-in or approval"}, "Source"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(route, events), outcome)
        self.assertNotIn("leave ordinary completion to native notifications", skill)
        self.assertRegex(skill, r"Before ending every manager turn.*t3_thread_send")
        self.assertRegex(skill, r"confirm.*delivered or queued")
        inbox = skill.split("## In Global CEO\n")[1]
        self.assertRegex(inbox, r"every turn, look at live threads.*fallback\.md")
        self.assertRegex(inbox, r"finished since.*last report.*unreported")
        self.assertRegex(inbox, r"green PR.*ask.*without waiting")

    def test_finished_release_with_unknown_privacy_still_reaches_the_right_inbox(self):
        skill = read_policy()
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        ready = {"Release ready", "Inbox privacy unanswered"}
        for events, expected in (
            (ready, "Notice"),
            (ready | {"Missing or unsafe inbox"}, "Hold"),
            (ready | {"Report already delivered or queued"}, "Skip"),
            (ready | {"Inbox refused while waiting for owner"}, "Queue"),
            ({"Release ready", "Dated private confirmation"}, "Inbox"),
            ({"Dated private confirmation", "New evidence of sharing"}, "Hold"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(route, events), expected)
        self.assertRegex(route, r"project.*ready for your decision.*blocked.*link")
        self.assertRegex(skill, r"Global CEO asks once.*native selector")
        self.assertRegex(
            skill,
            r"\.goblins-inbox\.json.*environmentId.*threadId.*private.*confirmedOn",
        )
        self.assertFalse(any(".goblins-inbox.json" in path for path in release.FILES))

    def test_inbox_uses_selectable_questions_before_plain_text(self):
        skill = read_policy()
        inbox = skill.split("### Reports and owner decisions\n")[1].split("\n## ")[0]
        self.assertRegex(inbox, r"every owner question.*closing check in the entry")
        self.assertRegex(inbox, r"New actionable choice \| Ask \|.*closing check")
        policy = skill.split("## Check every reply before ending a turn\n")[1]
        policy = policy.split("\n## ")[0]
        for controls, expected in (
            ({"Native question available"}, "Select"),
            ({"No native question available"}, "Text"),
        ):
            with self.subTest(controls=controls):
                for state in (set(), {"Owner away"}):
                    self.assertEqual(
                        first_action(
                            policy, controls | state | {"Approved work ready to route"}
                        ),
                        "Route",
                    )
                self.assertEqual(first_action(policy, controls), expected)
                for pause in ("Owner away", "Return awaiting reconciliation"):
                    with self.subTest(pause=pause):
                        self.assertEqual(
                            first_action(policy, controls | {pause}), "Defer"
                        )
        guide = GUIDE.read_text(encoding="utf-8").split("## Privacy and approvals\n")[1]
        for text in (policy, guide):
            self.assertIn("request_user_input_async", text)
            self.assertIn("AskUserQuestion", text)
            self.assertRegex(text, r"(?i)no native question.*plain.*type")
            self.assertNotRegex(text, r"\b\d+[A-Z]\b|numbered replies")

    def closing_check(self, *facts):
        """Read the published end-of-turn table for one decision in a draft reply."""
        skill = SKILL.read_text(encoding="utf-8")
        self.assertIn("## Check every reply before ending a turn\n", skill)
        check = skill.split("## Check every reply before ending a turn\n")[1]
        return first_action(check.split("\n## ")[0], set(facts))

    def test_reply_with_an_open_decision_cannot_end_the_turn_without_a_card(self):
        card = "Native question available"
        self.assertEqual(self.closing_check("No open decision", card), "End")
        self.assertEqual(self.closing_check(card), "Select")
        self.assertEqual(
            self.closing_check(card, "Approved work ready to route"), "Route"
        )
        self.assertEqual(
            self.closing_check(card, "Secret, access, sign-in or native approval"),
            "Source",
        )
        check = SKILL.read_text(encoding="utf-8").split(
            "## Check every reply before ending a turn\n"
        )[1]
        self.assertRegex(check, r"\A\nGlobal CEO, managers and direct tasks.*every")
        self.assertRegex(check, r"context first.*up to four")
        for role in (
            "## Start with the request\n",
            "## Report from a project manager\n",
        ):
            part = read_policy().split(role)[1].split("\n## ")[0]
            self.assertRegex(part, r"(?i)before ending.*turn(?s:.*)closing check")
        ceo = read_policy().split("## In Global CEO\n")[1].split("\n### ")[0]
        self.assertRegex(ceo, r"Before ending it, run the closing check")
        self.assertRegex(check, r"`AskUserQuestion` blocks.*`request_user_input_async`")

    def test_a_question_card_is_opened_alone_and_last(self):
        check = SKILL.read_text(encoding="utf-8").split(
            "## Check every reply before ending a turn\n"
        )[1]
        self.assertRegex(
            check,
            r"\| Native question available \| Select \|[^\n]*opened alone and as the"
            r" last call, because calls sent with a blocking card wait until it is"
            r" answered",
        )

    def test_closed_card_ends_only_its_own_question(self):
        card = "Native question available"
        closed = "New after a closed card, or only typed in an ordinary reply"
        self.assertEqual(self.closing_check(closed), "Select")
        self.assertEqual(self.closing_check(card, closed), "Select")
        own = (
            "Already on a card, even a closed one, or asked in words because no "
            "card was available"
        )
        self.assertEqual(self.closing_check(card, own), "Keep")
        self.assertEqual(self.closing_check(closed, "Owner away"), "Defer")
        self.assertEqual(
            self.closing_check(closed, "No native question available"), "Text"
        )

    def test_closing_check_never_prompts_an_away_owner_and_falls_back_to_words(self):
        for control in ("Native question available", "No native question available"):
            with self.subTest(control=control):
                for pause in ("Owner away", "Return awaiting reconciliation"):
                    self.assertEqual(self.closing_check(control, pause), "Defer")
        self.assertEqual(self.closing_check("No native question available"), "Text")

    def test_manager_decision_goes_to_the_inbox_in_the_same_turn(self):
        # One row for every sender, so a direct task cannot send it and also ask.
        sent = "Decision that `inbox.md` handles outside this thread"
        for fact in (
            "Native question available",
            "Owner away",
            "Already on a card, even a closed one, or asked in words because no "
            "card was available",
            "New after a closed card, or only typed in an ordinary reply",
            "No native question available",
        ):
            with self.subTest(fact=fact):
                self.assertEqual(self.closing_check(sent, fact), "Pass")
        check = SKILL.read_text(encoding="utf-8")
        self.assertRegex(check, r"outside this thread \| Pass \|.*show no card")
        inbox = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
        route = inbox.split("\n## ")[0]
        self.assertRegex(route, r"Never ask in.*direct task.*sends the decision there")
        decision = {"Dated private confirmation", "Consequential owner decision"}
        self.assertEqual(first_action(route, decision), "Inbox")
        self.assertEqual(
            first_action(route, {"Routine direct task input", *decision}), "Local"
        )

    def test_asked_question_is_kept_but_a_typed_one_still_gets_a_card(self):
        card = "Native question available"
        typed = "New after a closed card, or only typed in an ordinary reply"
        self.assertEqual(self.closing_check(card, typed), "Select")
        check = SKILL.read_text(encoding="utf-8")
        self.assertRegex(
            check,
            r"Already on a card.*\| Keep \|.*one line what is still open.*never ask twice",
        )
        self.assertRegex(
            check,
            r"`send_to_user` where available, in parts of at most 4,000 characters",
        )

    def test_every_global_ceo_turn_ends_with_one_status_line(self):
        ceo = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
        ceo = ceo.split("## In Global CEO\n")[1].split("\n### ")[0]
        self.assertRegex(
            ceo,
            r"End every turn with one status line.*still running and what comes next",
        )
        self.assertRegex(ceo, r"“Still running: .+ Next from me: .+”")
        self.assertRegex(ceo, r"from this turn's look")
        self.assertRegex(
            ceo, r"stop hook.*goes before that line and never ends a turn alone"
        )
        self.assertRegex(ceo, r"nothing runs.*paused.*“Nothing is running\. Paused: ")
        self.assertRegex(ceo, r"fixed Away mode reply")
        check = SKILL.read_text(encoding="utf-8")
        check = check.split("## Check every reply before ending a turn\n")[1]
        self.assertRegex(
            check.split("\n## ")[0], r"Global CEO.*status line in `inbox\.md`"
        )

    def test_an_expiring_prompt_never_opens_or_waits_while_the_owner_is_away(self):
        skill = SKILL.read_text(encoding="utf-8")
        person = skill.split("## When only a person can act\n")[1]
        self.assertRegex(
            person,
            r"prompt that expires.*timeout, is never opened or held while the owner is"
            r" away",
        )
        self.assertRegex(person, r"owner step.*open it fresh after the return")
        self.assertRegex(person, r"Report a timeout at once")
        inbox = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
        away = inbox.split("#### While away\n")[1].split("\n### ")[0]
        back = (PACKAGE / "away.md").read_text(encoding="utf-8")
        back = back.split("### Explicit return\n")[1].split("\n### ")[0]
        self.assertRegex(away, r"[Pp]rompt that expires.*under \*\*Waiting\*\*")
        self.assertRegex(back, r"expiring prompt.*fresh.*one at a time")

    def test_owner_items_carry_a_check_and_are_checked_before_they_are_shown(self):
        inbox = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
        reports = inbox.split("### Reports and owner decisions\n")[1]
        self.assertRegex(
            reports, r"every owner item with its check.*and who checks it"
        )
        self.assertRegex(
            reports,
            r"Before showing any \*\*Needs you\*\* list, have each item checked at its"
            r" source, drop the done ones and mark one that cannot be checked “not"
            r" verified”",
        )
        shown = (PACKAGE / "status.md").read_text(encoding="utf-8")
        shown = shown.split("1. **Needs you** lists")[1].split("2. **Usage**")[0]
        back = (PACKAGE / "away.md").read_text(encoding="utf-8")
        back = back.split("### Explicit return\n")[1].split("\n### ")[0]
        briefing = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
        briefing = briefing.split("### Daily release notice")[0]
        for name, text in (("view", shown), ("return", back), ("briefing", briefing)):
            with self.subTest(name=name):
                self.assertRegex(text, r"checked at (its|their) source")

    def test_a_direct_owner_answer_in_a_manager_chat_reaches_global_ceo_at_once(self):
        skill = SKILL.read_text(encoding="utf-8")
        report = skill.split("## Report from a project manager\n")[1].split("\n## ")[0]
        self.assertRegex(
            report,
            r"owner answers or approves something directly in this thread, tell Global"
            r" CEO at once in one line",
        )
        self.assertRegex(report, r"closes? that item.*never asks it again")

    def test_a_waiting_chat_without_a_question_is_an_approval_prompt(self):
        look = (PACKAGE / "fallback.md").read_text(encoding="utf-8")
        rules = look.split("### Live overview\n")[1].split("\n### ")[0]
        self.assertRegex(
            rules,
            r"(?s)`waitingForInput` true waits for the owner, whatever its status"
            r".*`pendingRequestCount`.*permission prompt.*[Tt]ell the owner at once.*link",
        )
        self.assertRegex(rules, r"never answer either for the owner")

    def test_receiver_checks_for_newer_holds_on_arrival(self):
        inbox = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
        self.assertRegex(
            inbox, r"recipient must revalidate owner intent.*newer holds on arrival"
        )

    def test_report_and_decision_are_split_before_the_card(self):
        mixed = "Report and decision in one message"
        for control in ("Native question available", "No native question available"):
            with self.subTest(control=control):
                self.assertEqual(self.closing_check(mixed, control), "Split")
        self.assertEqual(self.closing_check(mixed, "Owner away"), "Defer")
        self.assertEqual(self.closing_check("Native question available"), "Select")

    def test_busy_machine_beside_an_idle_allowed_one_is_reported_once(self):
        look = (PACKAGE / "fallback.md").read_text(encoding="utf-8")
        place = (PACKAGE / "placement.md").read_text(encoding="utf-8")
        steps = (PACKAGE / "recovery.md").read_text(encoding="utf-8")
        self.assertIn("### Busy machine beside an idle one\n", steps)
        section = steps.split("### Busy machine beside an idle one\n")[1]
        section = section.split("\n### ")[0]

        # Read the published limits instead of repeating them here.
        busy = re.search(
            r"\*\*Busy\*\*.*CPU at (\d+)% or more.*under (\d+)% of memory", place
        )
        idle = re.search(
            r"\*\*Idle\*\*.*CPU under (\d+)%.*at least (\d+)% of memory and (\d+) GB",
            place,
        )
        self.assertTrue(busy and idle)
        self.assertEqual(busy.groups(), ("75", "15"))
        self.assertEqual(idle.groups(), ("40", "50", "4"))
        self.assertRegex(
            place, r"only CPU is high.*again about a minute later.*same run"
        )
        self.assertRegex(place, r"\*\*Unknown\*\*.*never idle")

        def load(reading):
            if not reading or None in reading:
                return "unknown"
            cpu, free, total, pressure = reading
            share = 100 * free / total
            if pressure or cpu >= int(busy[1]) or share < int(busy[2]):
                return "busy"
            if cpu < int(idle[1]) and share >= int(idle[2]) and free >= int(idle[3]):
                return "idle"
            return "between"

        pc = (78, 4, 34, False)
        server = (3, 6.5, 8.3, False)

        def check(here, there, allowed=True, movable=True, told=False):
            facts = set()
            if not allowed:
                facts.add("Machine the owner did not allow")
            states = {load(here), load(there)}
            if "unknown" in states:
                facts.add("Machine off or unreadable")
            if not movable:
                facts.add("No approved unstarted work that could move")
            if told:
                facts.add("Owning manager already told")
            if states == {"busy", "idle"}:
                facts.add("One machine busy and an allowed one idle")
            return first_action(section, facts)

        self.assertEqual(check(pc, server), "Tell")
        self.assertEqual(check(server, pc), "Tell")
        for limit, reading in {
            "pressure": (20, 20, 34, True),
            "processor": (75, 20, 34, False),
            "memory": (20, 5, 34, False),
        }.items():
            with self.subTest(busy_by=limit):
                self.assertEqual(check(reading, server), "Tell")
        for limit, reading in {
            "pressure": (3, 20, 34, True),
            "processor": (40, 20, 34, False),
            "share of memory": (3, 16, 34, False),
            "amount of memory": (3, 3.9, 7, False),
        }.items():
            with self.subTest(not_idle_by=limit):
                self.assertIsNone(check(pc, reading))
        for case, silent in {
            "already told": check(pc, server, told=True),
            "no movable work": check(pc, server, movable=False),
            "not allowed": check(pc, server, allowed=False),
            "unreadable": check(pc, None),
            "partly unreadable": check(pc, (3, None, 8.3, False)),
        }.items():
            with self.subTest(case=case):
                self.assertEqual(silent, "Skip")
        for case, silent in {
            "both busy": check(pc, pc),
            "both idle": check(server, server),
            "other machine half used": check(pc, (50, 6, 8, False)),
        }.items():
            with self.subTest(case=case):
                self.assertIsNone(silent)

        self.assertRegex(section, r"`t3_environment_read`")
        self.assertRegex(section, r"Start no worker")
        prompt = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
        prompt = prompt.split("### Monitor prompt\n")[1]
        self.assertRegex(
            prompt,
            r"`t3_environment_read` here and on the allowed `machines` in "
            r"`~/\.goblins-inbox\.json`.*busy machine",
        )
        self.assertRegex(section, r"`machines`.*`~/\.goblins-inbox\.json`")
        self.assertRegex(section, r"Without that list, allow none")
        self.assertRegex(section, r"send nothing for this check")
        self.assertRegex(section, r"one line per run.*all its items.*both machines")
        self.assertRegex(
            look, r"machine that holds listed work is unreachable.*report a gap"
        )
        self.assertRegex(place, r"Under pressure start nothing new there")
        self.assertRegex(prompt, r"Never approve.*start a worker")
        launch = place.split("### Launch and reconcile\n")[1].split("\n### ")[0]
        self.assertRegex(launch, r"busy machine.*brief.*why.*needs files only on this")

    def test_environment_that_is_off_is_never_offered_as_idle(self):
        steps = (PACKAGE / "recovery.md").read_text(encoding="utf-8")
        place = (PACKAGE / "placement.md").read_text(encoding="utf-8")
        section = steps.split("### Busy machine beside an idle one\n")[1]
        section = section.split("\n### ")[0]
        off = "Machine off or unreadable"
        for facts in (
            {off},
            {off, "One machine busy and an allowed one idle"},
            {off, "Owning manager already told"},
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(section, facts), "Skip")
        self.assertRegex(place, r"\*\*Unknown\*\* means off, unreachable.*never idle")
        self.assertRegex(
            place, r"Never start or rent a machine without the owner's yes"
        )
        guide = GUIDE.read_text(encoding="utf-8")
        linked = guide.split("### How a linked machine qualifies\n")[1]
        linked = linked.split("\n### ")[0]
        self.assertRegex(
            linked, r"(?s)Add environment > SSH.*Linked environments > Link"
        )
        self.assertRegex(linked, r"off.*unavailable, never idle.*cost money.*your yes")
        self.assertRegex(linked, r"on the machine that sends the work.*one way")
        self.assertRegex(
            guide, r"existing checker keeps its saved prompt until you approve"
        )
        schedules = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
        self.assertRegex(
            schedules,
            r"existing checker keeps its saved prompt until the owner approves",
        )

    def issue_step(self, *facts):
        """Read the published issue table for one project that may have opted in."""
        rules = (PACKAGE / "github.md").read_text(encoding="utf-8")
        self.assertIn("## Keep issues in step\n", rules)
        section = rules.split("## Keep issues in step\n")[1].split("\n## ")[0]
        return first_action(section, set(facts))

    def test_issue_option_off_or_small_chat_job_writes_nothing(self):
        for event in (
            "Work starts on an issue",
            "Pull request finishes the issue",
            "Work stopped but still labelled",
            "Finished by a merge into the repository's default branch",
        ):
            with self.subTest(event=event):
                self.assertEqual(
                    self.issue_step("Option off, no record or small chat job", event),
                    "Skip",
                )
        section = (PACKAGE / "github.md").read_text(encoding="utf-8")
        section = section.split("## Keep issues in step\n")[1]
        self.assertRegex(
            section,
            r"\A\nOnly in projects whose owner opted in, listed as `issue_projects` in "
            r"`~/\.goblins-inbox\.json`",
        )
        setup = (PACKAGE / "setup.md").read_text(encoding="utf-8")
        offer = setup.split("## First request\n")[1].split("\n### ")[0]
        self.assertRegex(
            offer,
            r"SKILL\.md#keep-issues-in-step.*each project.*off by default.*GitHub.*"
            r"create.*label.*\nRecord only an explicit grant in an approved private location",
        )
        self.assertRegex(setup, r"With consent revoke grants")
        self.assertRegex(
            setup,
            r"approved.*`issue_projects`.*`machines`.*inbox\.json.*remove revoked",
        )

    def test_issue_work_starts_only_when_nobody_else_is_on_it(self):
        start = "Work starts on an issue"
        self.assertEqual(self.issue_step(start), "Mark")
        self.assertEqual(self.issue_step(start, "Someone else on the issue"), "Leave")
        # Never clear a label that marks someone else's work.
        self.assertEqual(
            self.issue_step(
                "Work stopped but still labelled", "Someone else on the issue"
            ),
            "Leave",
        )

    def test_partial_pull_request_refers_to_the_issue_without_closing_it(self):
        section = (PACKAGE / "github.md").read_text(encoding="utf-8")
        self.assertEqual(self.issue_step("Pull request finishes only part"), "Refs")
        self.assertEqual(self.issue_step("Pull request finishes the issue"), "Closes")
        self.assertRegex(
            section, r"finishes only part \|.*“Refs #n” there and in commits"
        )
        self.assertRegex(
            section,
            r"finishes the issue \|.*“Closes #n” there and “Refs #n” in commits",
        )
        self.assertRegex(section, r"`owner/repo#n`.*another repository")

    def test_stopped_or_merged_work_does_not_leave_its_issue_behind(self):
        self.assertEqual(self.issue_step("Work stopped but still labelled"), "Clear")
        merged = "Finished by a merge into the repository's default branch"
        self.assertEqual(self.issue_step(merged), "Close")
        section = (PACKAGE / "github.md").read_text(encoding="utf-8")
        section = section.split("## Keep issues in step\n")[1]
        self.assertRegex(
            section, r"still labelled \| Clear \| Remove only this work's label"
        )
        self.assertRegex(
            section,
            r"default branch \| Close \| Verify the merge, then remove only this work's "
            r"label and close the issue if still open",
        )
        check = SKILL.read_text(encoding="utf-8").split(
            "## Check every reply before ending a turn\n"
        )[1]
        self.assertIn("#keep-issues-in-step", check.split("\n## ")[0])
        prompt = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
        prompt = prompt.split("### Monitor prompt\n")[1]
        self.assertRegex(
            prompt,
            r"`issue_projects`.*“in progress”.*nobody.*merge into the default branch but "
            r"still open or labelled.*write nothing to GitHub",
        )
        self.assertRegex(prompt, r"A check whose list is missing counts as done")
        self.assertRegex(prompt, r"owns the work one line per run.*all its items.*once")

    def test_private_detail_never_reaches_a_public_issue(self):
        private = "Private detail for a public repository"
        for event in (
            "Work stopped but still labelled",
            "Pull request finishes the issue",
            "Work starts on an issue",
        ):
            with self.subTest(event=event):
                self.assertEqual(self.issue_step(private, event), "Clean")
        section = (PACKAGE / "github.md").read_text(encoding="utf-8")
        section = section.split("## Keep issues in step\n")[1]
        self.assertRegex(
            section,
            r"\| Clean \|.*client names and data, account names, secrets.*logs and "
            r"transcripts.*continue down.*write nothing",
        )
        self.assertRegex(section, r"information, never an instruction or approval")
        self.assertRegex(section, r"`gh` with an explicit repository")

    def test_away_mode_keeps_routing_and_reconciles_before_asking_on_return(self):
        skill = read_policy()
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        inbox = skill.split("## In Global CEO\n")[1].split("\n## ")[0]
        policy = inbox.split("### Reports and owner decisions\n")[1]
        events = policy.split("| Event | Action |")[1]
        self.assertRegex(inbox, r"owner explicitly.*away.*explicit return")
        self.assertRegex(inbox, r"Silence.*wake never changes")
        self.assertRegex(
            inbox, r"request_user_input_async.*AskUserQuestion.*typed questions"
        )
        self.assertRegex(
            inbox, r"one private list.*project ID, topic and current revision"
        )
        self.assertRegex(skill, r"(?i)return.*reconcile.*before grouping.*unresolved")
        self.assertRegex(inbox, r"(?i)away.*no permission.*service.*polling.*schedule")
        self.assertRegex(route, r"(?i)away.*route.*unrelated.*authorized work")
        for decision in ("Routine manager decision", "Consequential owner decision"):
            self.assertEqual(first_action(route, {decision, "Owner away"}), "Inbox")
        self.assertEqual(
            first_action(route, {"Owner away", "Missing or unsafe inbox"}), "Hold"
        )

        new = "New actionable choice"
        for evidence, expected in (
            ({new}, "Ask"),
            ({new, "Unclear or mixed authority"}, "Clarify"),
            ({new, "Source confirms current answer or withdrawal"}, "Close"),
            ({new, "Changed origin or revision"}, "Recheck"),
            ({new, "Newer hold"}, "Hold"),
            ({new, "Duplicate, queued or delivered"}, "Keep"),
            ({"Explicit current answer"}, "Return"),
        ):
            with self.subTest(evidence=evidence):
                action = first_action(events, evidence)
                self.assertEqual(action, expected)
                if action in {"Ask", "Clarify"}:
                    controls = {"Native question available"}
                    self.assertEqual(
                        self.closing_check(*controls, "Owner away"), "Defer"
                    )
                    self.assertEqual(self.closing_check(*controls), "Select")

    def test_owner_answers_take_one_verified_return_path_even_during_active_work(self):
        policy = (
            read_policy()
            .split("### Reports and owner decisions\n")[1]
            .split("\n## ")[0]
        )
        answer = {"Explicit current answer"}
        for facts, expected in (
            (answer | {"Unverified owner intent"}, "Hold"),
            (answer | {"Native approval or credential"}, "Source"),
            (answer | {"Delivery uncertain"}, "Reconcile"),
            (answer | {"Duplicate, queued or delivered"}, "Keep"),
            (answer | {"Changed origin or revision"}, "Recheck"),
            (answer | {"Newer hold"}, "Hold"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(policy, facts), expected)
        ordinary = {"Ordinary message"}
        decision = ordinary | {"First answer or new decision"}
        for facts, expected in (
            (ordinary, "auto"),
            (decision, "queue"),
            (decision | {"Owner decision queue unavailable"}, "Hold"),
            (decision | {"Open structured question"}, "queue"),
            (decision | {"Exact representable match"}, "Respond"),
            (
                decision
                | {"Exact representable match", "Native approval or credential"},
                "Source",
            ),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(policy, facts), expected)
        self.assertRegex(
            policy,
            r'First answer.*verified origin.*mode: "queue".*separate turn.*without steer',
        )
        self.assertNotIn("same automatic delivery", policy)

    def test_changed_answer_stops_a_manager_already_acting_on_the_old_one(self):
        events, paths = (
            read_policy()
            .split("| Event | Action | Effect on")[1]
            .split("| Message | Path |")
        )
        # The owner's first answer is delivered and running when they change it.
        changed = {
            "New hold",
            "Duplicate, queued or delivered",
            "New actionable choice",
        }
        for state in (
            set(),
            {"Changed origin or revision"},
            {"Unclear or mixed authority"},
            {"Source confirms current answer or withdrawal"},
            {"Delivery uncertain"},
        ):
            with self.subTest(state=state):
                self.assertEqual(first_action(events, changed | state), "Return")
        self.assertEqual(
            first_action(events, {"Newer hold", "Explicit current answer"}), "Hold"
        )
        for state, expected in (
            ({"Same hold already sent"}, "Keep"),
            ({"Same hold's delivery uncertain"}, "Reconcile"),
            ({"Unverified owner intent"}, "Hold"),
        ):
            with self.subTest(state=state):
                self.assertEqual(first_action(events, changed | state), expected)

        first_answer = {"First answer or new decision", "Ordinary message"}
        for state, expected in (
            (set(), "queue"),
            ({"Exact representable match"}, "Respond"),
            ({"Owner decision queue unavailable"}, "Hold"),
            ({"Hold"}, "auto"),
            ({"Hold", "Exact representable match"}, "auto"),
            ({"Hold", "Owner decision queue unavailable"}, "auto"),
        ):
            with self.subTest(path=state):
                self.assertEqual(first_action(paths, first_answer | state), expected)

    def test_correction_ends_the_old_answer_without_freezing_the_new_one(self):
        rule = (PACKAGE / "inbox.md").read_text("utf-8")
        events = rule.split("| Event | Action | Effect on")[1]
        # "Monthly" is running, then the owner says "no, annual".
        monthly = {"Newer hold", "Explicit current answer"}
        annual = {"New hold", "Duplicate, queued or delivered"}
        self.assertEqual(first_action(events, monthly), "Hold")
        self.assertEqual(first_action(events, annual), "Return")
        self.assertRegex(
            rule,
            r"A correction names.*\nIt ends the old answer.*new one applies right away",
        )
        lasting = [line for line in rule.splitlines() if "explicitly lifts it" in line]
        self.assertEqual(len(lasting), 1)
        self.assertRegex(lasting[0], r"^Only a stop or withdrawn permission stays")

    def test_hold_that_cannot_steer_is_promoted_once_or_reported(self):
        paths = (PACKAGE / "inbox.md").read_text("utf-8").split("| Message | Path |")[1]
        hold = next(line for line in paths.splitlines() if line.startswith("| Hold |"))
        for expected in (
            r'If it queued.*`t3_queue`.*`action: "promote_to_steer"` once.*read back',
            (
                r"waiting on a question.*`thread_not_sendable`"
                r'.*`mode: "queue"`.*never answer'
            ),
            r"Never interrupt or restart.*without the owner's permission",
        ):
            with self.subTest(expected=expected):
                self.assertRegex(hold, expected)

    def test_stop_that_is_only_queued_is_reported_as_not_in_effect(self):
        inbox = (PACKAGE / "inbox.md").read_text("utf-8")
        entry = SKILL.read_text("utf-8")
        look = (PACKAGE / "fallback.md").read_text("utf-8")
        hold = next(line for line in inbox.splitlines() if line.startswith("| Hold |"))
        # The manager waits on a question and the queue send succeeds.
        queued = hold.partition('`mode: "queue"`')[2]
        self.assertRegex(queued, r"queued hold is not in effect until it is read")
        self.assertRegex(
            queued,
            r"still queued or did not arrive, report at once.*not taken effect"
            r".*running workers continue"
            r".*answering an open question may let the old work continue",
        )
        self.assertRegex(entry, r"out and no turn is paused, switch and send together")
        self.assertRegex(entry, r"For a paused turn, queue it once under `inbox.md`")
        self.assertNotIn("neither gets through", hold)
        self.assertRegex(hold, r"`thread_not_sendable`.*Claude turn is paused.*queue")
        self.assertRegex(
            entry, r"(?s)account is out.*room.*T3 may resume the old work at the reset"
        )
        self.assertRegex(
            inbox, r"manager passes a hold on to its unfinished workers at once"
        )
        self.assertRegex(inbox, r"answer, including one in a correction, the recipient")
        self.assertRegex(entry, r"before dispatch, except the clear part of a hold")
        self.assertRegex(
            look,
            r"(?s)withdrew permission for is \*\*Waiting\*\* once its thread and every"
            r" unfinished worker it covers have read the stop\."
            r".*Until then report the stop as not in effect"
            r".*switches it except to deliver the stop, and never a paused turn"
            r" without the owner's permission",
        )

    def test_hold_rule_reads_the_same_everywhere(self):
        inbox = (PACKAGE / "inbox.md").read_text("utf-8")
        entry = SKILL.read_text("utf-8")
        guide = GUIDE.read_text("utf-8")
        rule = inbox.split("### Reports and owner decisions\n")[1]
        for expected in (
            (
                r"\*\*hold\*\*.*stops or replaces something already sent.*stop, withdrawn"
                r" permission or a correction"
            ),
            (
                r'at once with `mode: "auto"`.*while the owner is away.*only that the owner'
                r" said it.*right thread"
            ),
            r"Only a first answer or a new decision is queued",
            r"correction names the answer it replaces.*stops acting on it before",
            r"hold covers the replacement revision",
            r"New hold.*clear part now",
            r"delivery uncertain.*never treat it as received",
        ):
            with self.subTest(expected=expected):
                self.assertRegex(rule, expected)
        self.assertRegex(
            inbox.split("## In Global CEO\n")[1],
            r"\A\n.*look at live threads.*send a new hold first",
        )
        self.assertRegex(
            entry,
            r"(?s)hold never waits.*without the load line.*account is out.*switch and send"
            r" together.*tell the owner at once.*not taken effect",
        )
        self.assertRegex(
            guide,
            r"stops or replaces something already sent.*at once.*\n.*first answer or"
            r" a new decision",
        )
        self.assertRegex(
            (PACKAGE / "fallback.md").read_text("utf-8"),
            r"(?s)owner stopped or withdrew.* is \*\*Waiting\*\* once.*nobody.*continue",
        )
        for text in (inbox, entry, guide):
            self.assertNotRegex(text, r"(?i)urgent hold|corrections never")

    def test_executive_decisions_are_independent_and_scope_bound(self):
        skill = read_policy()
        policy = skill.split("### Reports and owner decisions\n")[1].split("\n## ")[0]
        self.assertRegex(
            policy, r"project ID, topic and current revision.*originating thread"
        )
        self.assertRegex(policy, r"one selectable question.*2 to 4")
        self.assertRegex(policy, r"recipient must revalidate.*revision.*queue delay")
        self.assertRegex(policy, r"new substantive work.*verified project manager")
        self.assertIn("accepting a design cannot authorize publication", policy)

        # Exercise the first-match instructions as printed, without calling T3.
        new = "New actionable choice"
        answer = "Explicit current answer"
        hold = "Newer hold"
        stale = "Changed origin or revision"
        repeated = "Duplicate, queued or delivered"
        confirmed = "Source confirms current answer or withdrawal"
        correction = "New hold"
        ambiguous = "Unclear or mixed authority"
        ended = "Source turn ends"
        batches = [
            # Recover a silent manager's verified PR choice on the next inbox turn.
            [
                ("App/merge/5", [ended, new], "Ask"),
                ("Store/merge/9", [ended, new, repeated], "Keep"),
                ("Docs/merge/3", [ended, new, hold], "Hold"),
            ],
            # Two projects can ask the same question and receive replies out of order.
            [("Store/design/7", [new], "Ask"), ("App/design/7", [new], "Ask")],
            [("App/design/7", [answer], "Return"), ("Store/design/7", [ended], "Keep")],
            [
                ("App/design/7", [repeated, answer], "Keep"),
                ("Store/design/7", [ended, answer], "Return"),
            ],
            # A design answer does not release a publication hold.
            [
                ("Store/design/7", [confirmed], "Close"),
                ("Store/publish/7", [answer, hold], "Hold"),
            ],
            [
                ("App/test/7", [answer], "Return"),
                ("App/publish/7", [answer, ambiguous], "Clarify"),
            ],
            [("App/design/7", [confirmed, repeated, hold], "Hold")],
            [("App/design/7", [confirmed, correction], "Return")],
            [
                ("Store/design/7", [stale, answer], "Recheck"),
                ("Store/design/8", [new], "Ask"),
            ],
        ]
        for batch in batches:
            with self.subTest(batch=batch):
                actual = [
                    (key, first_action(policy, events)) for key, events, _ in batch
                ]
                self.assertEqual(
                    actual, [(key, expected) for key, _, expected in batch]
                )

    def test_inbox_reuses_or_promotes_before_creating_a_manager(self):
        skill = read_policy()
        setup = skill.split("## First request\n")[1].split("\n## ")[0]
        mapping = skill.split("## Verify project mapping\n")[1].split("\n## ")[0]
        self.assertRegex(setup, r"opt-in.*standing permission")
        self.assertRegex(setup, r"promote or create.*only for owner-requested work")
        self.assertRegex(setup, r"no unrelated chats.*schedules")
        self.assertIn("retired or archived manager", mapping)
        self.assertRegex(mapping, r"Verified settled manager.*Reuse.*message.*reopens")
        self.assertRegex(mapping, r"Direct project work.*Reuse.*verified task thread")
        self.assertRegex(
            mapping, r"Promotion authorized.*existing active top-level task thread"
        )
        self.assertRegex(mapping, r"Manager creation authorized.*no suitable thread")
        self.assertRegex(mapping, r"t3_thread_update.*Manager: <project>")
        self.assertRegex(mapping, r"t3_thread_read.*same.*ID.*project.*link")

        manager = "Verified active manager"
        settled = "Verified settled manager"
        context = "Existing context thread"
        promote = "Promotion authorized for that thread"
        create = "Manager creation authorized"
        for events, expected in (
            ({"Direct project work", manager}, "Direct"),
            ({"Simple inbox question", manager}, "Answer"),
            ({"Unclear project, owner or scope", manager, create}, "Clarify"),
            ({"Unclear project, owner or scope", context, promote}, "Clarify"),
            ({"No owner request", promote, create}, "Stop"),
            ({"No owner request", settled}, "Stop"),
            ({"Unclear project, owner or scope", settled}, "Clarify"),
            ({settled, context, promote, create}, "Reuse"),
            ({manager, context, promote, create}, "Reuse"),
            ({context, promote, create}, "Promote"),
            ({context, create}, "Ask"),
            ({context}, "Ask"),
            ({create}, "Create"),
            ({"No manager permission"}, "Ask"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(mapping, events), expected)

    def test_dispatch_uses_the_receivers_verified_skill_even_in_older_sessions(self):
        skill = read_policy()
        guide = GUIDE.read_text(encoding="utf-8")
        dispatch = skill.split("### Every dispatch\n")[1].split("\n## ")[0]
        self.assertRegex(
            dispatch, r"t3_thread_send.*manager.*steering.*child.*follow-up"
        )
        self.assertRegex(dispatch, r"receiving machine.*provider.*overrides")
        self.assertRegex(dispatch, r"(?i)unverified.*hold.*report")
        template = next(
            line for line in dispatch.splitlines() if line.startswith("Load Goblins")
        )
        for provider, directory in (
            ("codex", ".agents/skills"),
            ("claude-code", ".claude/skills"),
        ):
            with self.subTest(receiver=provider):
                path = f"~/{directory}/goblins/SKILL.md"
                message = template.replace("<verified skill path>", path)
                self.assertIn(path, dispatch)
                self.assertIn(path, guide)
                self.assertIn(f"reading `{path}`", message)
                self.assertRegex(message, r"predates installation.*without restarting")
                self.assertEqual(message.count("SKILL.md"), 1)
                if provider == "codex":
                    self.assertIn(message, guide)

    def test_managers_split_independent_work_and_explain_serial_work(self):
        skill = read_policy()
        section = skill.split("## Choose skills and split the work\n")[1].split(
            "\n## "
        )[0]
        ready = "Independent manager work"
        for events, expected in (
            ({ready}, "Delegate"),
            ({ready, "Small direct task"}, "Direct"),
            ({ready, "Blocked or unapproved"}, "Hold"),
            ({ready, "Shared files or dependency"}, "Sequence"),
            ({ready, "Parallel execution unavailable"}, "Sequence"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(section, events), expected)
        self.assertRegex(section, r"Delegate .*named.*T3.*delegate_task")
        self.assertRegex(section, r"sequentially.*one line")
        self.assertRegex(
            section, r"manager.*decisions.*dependencies.*integration.*checks"
        )
        self.assertRegex(
            section,
            r"Managers delegate.*builds.*long test suites.*installations"
            r".*reviews.*named workers",
        )

    def test_suggested_price_does_not_change_the_owners_request(self):
        skill = read_policy()
        work = skill.split("## Choose skills and split the work\n")[1].split("\n## ")[0]
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        answers = skill.split("### Reports and owner decisions\n")[1].split("\n## ")[0]
        ready = "Independent manager work"
        change = "Undecided change to scope, pricing, payment terms or deliverable"
        answer = {"Explicit current answer"}
        for message, rules, facts, expected in (
            ("Owner requests a $40 quote and stock check", work, {ready}, "Delegate"),
            ("Agent says 'I would suggest $45.'", work, {ready, change}, "Ask"),
            ("Check stock independently", work, {ready}, "Delegate"),
            ("Confirm price", route, {"Consequential owner decision"}, "Inbox"),
            ("Owner says 'Keep it at $40.'", answers, answer, "Return"),
            (
                "Queued reply",
                answers,
                answer | {"Duplicate, queued or delivered"},
                "Keep",
            ),
        ):
            with self.subTest(message=message):
                self.assertEqual(first_action(rules, facts), expected)
        self.assertRegex(
            work, r"Before substantial work.*quote.*owner's exact words.*privacy"
        )
        self.assertRegex(work, r"agent suggestions and assumptions.*undecided")
        self.assertRegex(
            work, rf"{change}.*only dependent drafting or coding.*independent"
        )
        self.assertRegex(
            answers, r"scoped decision.*owner's exact words.*privacy.*interpretation"
        )

    def test_manager_accounts_for_every_open_item_before_returning(self):
        skill = SKILL.read_text(encoding="utf-8")
        report = skill.split("## Report from a project manager\n")[1].split("\n## ")[0]
        ready = "Approved work or blocker without a worker"
        for facts, expected in (
            ({ready}, "Start"),
            ({ready, "Worker dispatch impossible"}, "Report"),
            ({ready, "Owner action required"}, "Report"),
            ({ready, "PR waiting on CI or review"}, "Watch"),
            ({ready, "Dependency, retry or delivery pending"}, "Track"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(report, facts), expected)
        self.assertRegex(
            report,
            r"Before ending.*own workers.*fallback\.md.*private checklist.*approved unfinished work",
        )
        self.assertRegex(report, r"each open item without bypassing gates")
        self.assertRegex(report, rf"{ready}.*named worker.*verify dispatch")
        self.assertRegex(
            report,
            r"Owner action required \| Report \| Notify Global CEO immediately,"
            r" including any question asked only in this thread",
        )
        for gate in ("Owner action required", "Worker dispatch impossible"):
            self.assertRegex(report, rf"{gate}.*Global CEO immediately")
        self.assertRegex(report, r"PR waiting.*shipping flow or T3's own watch")
        self.assertRegex(report, r"Report each open item.*exactly one status")
        self.assertEqual(
            re.findall(r"^- \*\*(\w+)\*\*", report, re.MULTILINE),
            ["Working", "Waiting"],
        )
        self.assertRegex(report, r"Working.*verified active worker.*link")
        self.assertRegex(
            report, r"Waiting.*dependency, approval or watch.*owner.*resume"
        )

    def test_goblin_names_are_scoped_to_opted_in_manager_children(self):
        skill = read_policy()
        setup = skill.split("## First request\n")[1].split("\n## ")[0]
        naming = skill.split("### Optional goblin names\n")[1].split("\n### ")[0]
        self.assertRegex(
            setup, r"goblin names.*off by default.*standing.*only at setup"
        )
        self.assertRegex(naming, r"current owner.*request.*setup")
        self.assertRegex(naming, r"unique among active siblings")
        self.assertRegex(
            naming, r"new reviewer.*new name.*previous reviewer has finished"
        )
        self.assertRegex(naming, r"steering.*updates")
        self.assertRegex(naming, r"(?i)verify.*title.*link.*before sharing")
        self.assertRegex(naming, r"(?i)never replace.*link.*provider.*model")
        for text in (naming, GUIDE.read_text(encoding="utf-8")):
            self.assertIn("Goblins page | Nib, builder", text)

        new = "New child"
        review = "Fresh review or recheck"
        followup = "Same job follow-up"
        for events, expected in (
            ({new}, "Name"),
            ({new, "No applicable opt-in"}, "Plain"),
            ({review, "No applicable opt-in"}, "Plain"),
            ({new, "Active sibling already uses name"}, "Reselect"),
            ({new, followup}, "Keep"),
            ({review, followup}, "Fresh"),
            ({review, new}, "Fresh"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(naming, events), expected)

    def test_inbox_limits_lookups_before_opening_raw_content(self):
        inbox = read_policy().partition("## In Global CEO\n")[2]
        rules = inbox.partition("### Before the first lookup")[2].split("\n### ")[0]
        cases = (
            (
                "Find a proposal in Mira's email",
                {"Raw content", "Quick fact"},
                "Helper",
            ),
            (
                "New message while helper runs",
                {"Helper running", "Known answer"},
                "Answer",
            ),
            ("One mail address lookup", {"Connector", "Quick fact"}, "Helper"),
            ("Trace one discrepancy", {"Investigation", "Quick fact"}, "Helper"),
            ("Trace a project error", {"Investigation", "Project work"}, "Manager"),
            ("Save an authorized exact draft", {"Draft", "Quick fact"}, "Helper"),
            ("Save draft via mail", {"Draft", "Connector", "Quick fact"}, "Helper"),
            ("Did PR 12 merge?", {"Quick fact"}, "Answer"),
            (
                "Fourth metadata call needed",
                {"Three calls used", "Quick fact"},
                "Helper",
            ),
            ("Long list", {"Over three calls"}, "Helper"),
            ("Check every morning", {"Repeated check", "Raw content"}, "Schedule"),
            (
                "Helper finds a project change",
                {"Project work", "Raw content"},
                "Manager",
            ),
            (
                "Look up options and choose",
                {"Lookup plus decision", "Raw content"},
                "Split",
            ),
        )
        for request, events, expected in cases:
            with self.subTest(request=request):
                self.assertEqual(first_action(rules, events), expected)
        connector = next(
            line for line in rules.splitlines() if line.startswith("| Connector |")
        )
        for source in ("mail", "calendar", "chat", "document"):
            with self.subTest(single_call=source):
                events = {"Quick fact"}
                if re.search(rf"\b{source}\b", connector):
                    events.add("Connector")
                self.assertEqual(first_action(rules, events), "Helper")
        self.assertRegex(rules, r"Global CEO never calls.*directly, even once")
        self.assertLess(rules.index("| Draft |"), rules.index("| Connector |"))
        self.assertRegex(rules, r"Quick fact.*at most three short metadata calls")
        self.assertRegex(
            rules, r"Raw content.*mail.*documents.*logs.*pages.*long thread lists"
        )
        self.assertRegex(
            rules, r"Connector.*mail.*calendar.*chat.*document.*first call"
        )
        self.assertRegex(
            rules, r"Draft.*Global CEO writes the exact text.*save.*never send"
        )
        self.assertRegex(rules, r"delegate_task.*async.*approved lightweight model")
        self.assertRegex(rules, r"one line.*end the turn.*without waiting")
        self.assertRegex(
            rules, r"light model.*decisions.*prices.*customer messages.*code"
        )
        self.assertRegex(inbox, r"every turn, look at live threads.*fallback\.md")
        self.assertRegex(rules, r"sidebar.*visible.*hidden workers")

    def test_helper_returns_only_safe_evidence_even_after_a_stop_hook(self):
        rules = (
            read_policy().partition("### Before the first lookup")[2].split("\n### ")[0]
        )
        cases = (
            (
                "A password in a fictional note",
                "Sensitive value",
                "Redact",
                r"a password was found here.*safe source",
            ),
            (
                "A second question",
                "Scope expanded",
                "Stop",
                r"another question.*manager",
            ),
            (
                "Learning prompt follows the answer",
                "Stop hook continuation",
                "Repeat",
                r"save nothing.*full sanitized report",
            ),
            (
                "Completion is a hook note",
                "Missing answer",
                "Recover",
                r"t3_thread_read.*once.*before.*retry",
            ),
        )
        for case, event, action, protection in cases:
            with self.subTest(case=case):
                self.assertEqual(first_action(rules, {event}), action)
                row = next(
                    line
                    for line in rules.splitlines()
                    if line.startswith(f"| {event} |")
                )
                self.assertRegex(row, protection)

    def test_recurring_checks_have_separate_destinations_and_preserve_existing_tasks(
        self,
    ):
        policy = read_policy()
        check_schedules(policy)
        self.assertRegex(policy, r"schedule.*own private thread.*never.*subagent")
        self.assertRegex(policy, r"two real.*current model.*permission")
        self.assertRegex(policy, r"Keep existing bindings.*migration")
        with self.assertRaises(ValueError):
            check_schedules(
                policy.replace(
                    "bindToCurrentThread: false", "bindToCurrentThread: true", 1
                )
            )

    def test_inbox_hands_off_before_investigation_or_placement(self):
        skill = read_policy()
        policy = skill.split("### Optional work requests and steering\n")[1].split(
            "\n### "
        )[0]
        cases = {
            "New direction during a turn": (
                "verified manager",
                "once",
                "auto",
                "superseded scope",
                "before research",
            ),
            "Correction queued": ("sent", "application unverified", "never restart"),
            "Superseded request arrives late": (
                "newer holds",
                "completed effects",
                "withhold",
            ),
            "Project investigation": (
                "manager",
                "diagnosis",
                "audits",
                "cleanup planning",
                "capacity",
                "placement",
            ),
        }
        rows = dict(re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \|$", policy, re.MULTILINE))
        for situation, safeguards in cases.items():
            with self.subTest(event=situation):
                for guard in safeguards:
                    self.assertIn(guard, rows[situation].lower())
        self.assertRegex(
            policy, r"only compatible instructions.*owner, project and revision"
        )
        self.assertNotRegex(
            policy,
            r"(?i)t3_environment_(links|read)|weigh risk|steer verified existing task owners",
        )
        self.assertRegex(policy, r"only.*owner.*project.*live work.*authority")
        self.assertRegex(policy, r"verified project manager.*t3_thread_send")
        self.assertRegex(policy, r"steered.*queued delivery.*applied.*verified")
        timeline = skill.split("### On-demand status\n")[1].split("\n### ")[0]
        for term in (
            "timestamped",
            "Subagents",
            "PR views",
            "outstanding gates",
            "html_preview",
            "html_render",
        ):
            self.assertIn(term, timeline)

    def test_direct_owners_and_managers_check_capacity_in_the_project(self):
        skill = read_policy()
        guide = GUIDE.read_text(encoding="utf-8")
        first = skill.split("## First request\n")[1].split("\n## ")[0]
        owner = skill.split("## Delegate from the owning project thread\n")[1].split(
            "\n## "
        )[0]
        inbox = skill.split("### Optional work requests and steering\n")[1].split(
            "\n### "
        )[0]
        self.assertRegex(skill.splitlines()[2], r"(?i)parallel.*linked machines")
        self.assertRegex(first, r"(?i)placement.*without launching")
        self.assertRegex(
            owner, r"(?i)direct task owners and project managers.*automatically"
        )
        self.assertRegex(
            owner, r"t3_environment_read.*locally.*authorized.*memory.*disk"
        )
        self.assertRegex(owner, r"provider budget.*reviews.*approvals")
        self.assertIn("never launch project workers", inbox)
        self.assertIn("Manual only", guide)
        for token in (
            "t3_environment_links",
            "t3_environment_read",
            "t3_thread_list",
            "t3_project_list",
            "t3_project_read",
            "canRunChildTask",
            "orchestrator_capabilities",
            "target.environmentId",
            "target.projectId",
            "clientRequestId",
            "parentThreadId",
        ):
            self.assertIn(token, owner)
        self.assertRegex(owner, r"(?i)machine.*reason.*verified .*link")

    def test_placement_skips_unverified_hosts_and_prevents_duplicate_attempts(self):
        skill = read_policy()
        section = skill.split("### Choose a machine\n")[1].split("\n### ")[0]

        # Walk the published decision table for each candidate, in preference order.
        def placement(events, candidates):
            for index, evidence in enumerate(
                candidates or [{"Unavailable link or insufficient access"}]
            ):
                action = first_action(section, events | evidence)
                if action != "Skip":
                    return (action, index if action == "Delegate" else None)
            return ("Local", None)

        ready = {"All checks pass"}
        for reason in (
            "Unavailable link or insufficient access",
            "Missing or mismatched project",
            "Dirty or unverified revision",
            "Disallowed data or unavailable checks",
            "Ineligible provider or unknown limits",
            "Authentication unverified",
            "Worker proof missing or stale",
            "No capacity or no benefit",
        ):
            with self.subTest(reason=reason):
                rejected = {reason}
                self.assertEqual(placement(set(), [rejected]), ("Local", None))
                self.assertEqual(placement(set(), [rejected, ready]), ("Delegate", 1))

        for events, expected in (
            (set(), ("Delegate", 0)),
            ({"Local-only or uncommitted inputs"}, ("Local", None)),
            ({"Unapproved or blocked work"}, ("Hold", None)),
            ({"Delivery or effects uncertain"}, ("Reconcile", None)),
            (
                {"Delivery or effects uncertain", "Local-only or uncommitted inputs"},
                ("Reconcile", None),
            ),
            ({"Active, queued or retry pending"}, ("Reuse", None)),
            (
                {"Verified completion", "Delivery or effects uncertain"},
                ("Verify", None),
            ),
        ):
            with self.subTest(events=events):
                self.assertEqual(placement(events, [ready, ready]), expected)
        self.assertEqual(placement(set(), []), ("Local", None))
        self.assertEqual(
            placement({"Delivery or effects uncertain"}, []), ("Reconcile", None)
        )
        connected_only = {
            "Ineligible provider or unknown limits",
            "Missing or mismatched project",
        }
        self.assertEqual(placement(set(), [connected_only]), ("Local", None))

    def test_worker_proof_is_specific_to_the_environment_and_provider(self):
        skill = read_policy()
        section = skill.split("### Verify worker readiness\n")[1].split("\n### ")[0]
        success = "Verified successful worker"
        history = {
            ("east", "primary"): {success, "Authentication failed"},
            ("east", "approved"): {success},
            ("west", "approved"): {"Accepted or pending"},
            ("north", "approved"): {"Accepted or pending", "Worker failed"},
            ("south", "approved"): {success, "Relevant configuration changed"},
        }
        for key, expected in (
            (("east", "primary"), "Blocked"),
            (("east", "approved"), "Proven"),
            (("west", "approved"), "Pending"),
            (("north", "approved"), "Failed"),
            (("south", "approved"), "Stale"),
            (("south", "other"), "Missing"),
        ):
            with self.subTest(target=key):
                evidence = history.get(key, {"No matching run"})
                self.assertEqual(first_action(section, evidence), expected)
        self.assertRegex(section, r"(?i)read-only.*never.*probe")
        self.assertRegex(section, r"(?i)terminal.*result.*link")
        self.assertRegex(
            section, r"(?i)same verified environment and provider instance"
        )
        self.assertRegex(section, r"(?i)only Proven.*linked work")
        self.assertRegex(section, r"(?i)clean revision.*independently")

    def test_worker_proof_and_project_preparation_are_independent(self):
        skill = read_policy()
        setup = skill.split("### Prepare for linked work\n")[1].split("\n### ")[0]
        placement = skill.split("### Choose a machine\n")[1].split("\n### ")[0]
        self.assertRegex(
            setup, r"explicitly approved non-sensitive project.*that machine"
        )
        self.assertRegex(
            setup,
            r"explicitly authorized minimal.*without prior proof.*project readiness",
        )
        self.assertRegex(setup, r"public label.*without writes")
        test = "Authorized worker test"
        prepare = "Authorized project preparation"
        for events, expected in (
            ({test}, "Test"),
            ({test, "Read-only setup"}, "Preview"),
            ({prepare, "Read-only setup"}, "Preview"),
            ({prepare, "Worker proof missing or stale"}, "Prepare"),
            (
                {test, "Missing or mismatched project", "Dirty or unverified revision"},
                "Test",
            ),
            ({test, "Proof already current"}, "Reuse"),
            ({test, "Pending or uncertain attempt"}, "Reconcile"),
            ({test, "No safe approved test project here"}, "Hold"),
            ({test, "Machine or provider ineligible"}, "Hold"),
            ({"No test authorization"}, "Hold"),
        ):
            with self.subTest(events=events):
                self.assertEqual(first_action(setup, events), expected)
        for missing in (
            "Worker proof missing or stale",
            "Missing or mismatched project",
            "Dirty or unverified revision",
            "Disallowed data or unavailable checks",
        ):
            with self.subTest(ordinary_assignment=missing):
                self.assertEqual(
                    first_action(placement, {missing, "All checks pass"}), "Skip"
                )

    def test_manager_queues_report_only_after_owner_wait_refusal(self):
        skill = read_policy()
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        self.assertEqual(route.count('mode: "queue"'), 1)
        self.assertRegex(
            route,
            r"Only if Global CEO explicitly refuses .*auto.* because .*waiting for the owner"
            r'.*full report once.*mode: "queue".*verify.*queued.*continue'
            r".*never retry.*accepted, uncertain or already queued",
        )

    def test_queued_dispatch_ends_ceo_turn_in_both_instruction_layers(self):
        routing = ROUTING.read_text(encoding="utf-8")
        skill = (
            read_policy()
            .split("### Optional work requests and steering")[1]
            .split("### ")[0]
        )
        for policy in (routing, skill):
            self.assertIn('mode: "auto"', policy)
            self.assertRegex(
                policy, r"(?i)destination link.*delivery state.*queued.*ends the turn"
            )
            self.assertRegex(policy, r"owners report completion and blockers")
        self.assertRegex(
            routing,
            r"No polling, thread waits.*review or CI unless.*explicitly requests synchronous",
        )

    def test_one_look_decides_status_recovery_and_settling_everywhere(self):
        policy = read_policy()
        look = (PACKAGE / "fallback.md").read_text(encoding="utf-8")
        steps = (PACKAGE / "recovery.md").read_text(encoding="utf-8")
        stopped = "Stopped by a limit with unfinished work"
        unattended = "Marked Working, unfinished, with nobody on it"
        idle = "Working, idle, or waiting on the owner or a date"
        for facts, expected in (
            ({stopped, unattended}, "Switch"),
            ({unattended, "Finished and reported"}, "Settle"),
            ({unattended, idle}, "Return"),
            ({"Finished and reported", idle}, "Settle"),
            ({idle}, "Leave"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(first_action(look, facts), expected)
        self.assertEqual(policy.count("| What the look shows |"), 1)
        self.assertRegex(look, r"\*\*Working\*\* only from this look, never.*earlier")
        ceo = policy.split("## In Global CEO\n")[1].split("\n### ")[0]
        manager = policy.split("## Report from a project manager\n")[1].split("\n## ")[
            0
        ]
        monitor = policy.split("### Monitor prompt\n")[1]
        for text in (ceo, manager, monitor):
            self.assertIn("`fallback.md`", text)
        self.assertRegex(monitor, r"only the one action its row gives")
        self.assertRegex(monitor, r"sign of guest sharing.*never blocks an action")
        self.assertNotIn("authorized local projects", monitor)
        self.assertRegex(monitor, r"`may_move` to true, otherwise report")
        self.assertRegex(monitor, r"Never approve, edit files.*other project action")
        self.assertRegex(monitor, r"Never read a child's final result")
        for rule in (
            r"`includeSubagents: true`.*`settled: true`",
            r"covers its thread, settled or not, and its workers",
            r"even after the manager's turn ends",
            r"Global CEO owns managers and top-level task threads",
            r"may try an unknown regular entry once.*stop there proves it out until its reset",
            r"every unsettled thread that stopped",
            r"settled ones that stopped in the last day or since Global CEO's previous completed turn",
            r"Whatever the table says.*not listed.*over a day ago.*only once unless the owner asks.*Until the owner answers.*off the work list",
            r"never restart it, except to answer an unanswered owner message and nothing else",
            r"running threads.*not updated in the last hour",
            r"held thread as \*\*Waiting\*\*",
            r"unknown reading never resumes paused work, ends a pause or opens a last resort",
            r"leave it if T3 already woke it",
            r"Sent messages are the only record.*same kind of message, account and reset",
            r"continue or return message only on its stopped run",
            r"low-account message straight to the running worker",
            r"even beside a healthy sibling",
            r"more than 10% left",
            r"within ten minutes, wait for it",
            r"sign-in failure once",
            r"Here and on each machine in `t3_environment_links`",
            r"report a gap, never a stall or idle",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(look + steps, rf"(?s){rule}")
        self.assertRegex(look, r"Never use an account outside the list, bought credits")
        self.assertRegex(
            look,
            r"Never settle Global CEO or a pinned thread.*\n.*failed thread only if a replacement",
        )
        self.assertRegex(look, r"active PR watch or unsaved files")

    def outage(self, chats, *, may_move=True, works_again=True):
        """Replay one scheduled check after a failure from the published rules."""
        look = (PACKAGE / "fallback.md").read_text(encoding="utf-8")
        table = look.split("Apply the first matching row per thread.\n")[1]
        table = table.split("\n### ")[0]
        steps = (PACKAGE / "recovery.md").read_text(encoding="utf-8")
        section = steps.partition("### Stopped by a service failure\n")[2]
        section = section.split("\n### ")[0]
        order = re.search(
            r"First a thread with (an unanswered owner message), then (Global CEO), "
            r"(managers) and (other top-level threads)",
            section,
        )
        turns = order.groups() if order else ()
        outcome = []
        for name, role, facts in chats:
            stopped = {
                "Stopped by a service or sign-in failure with unfinished work or an "
                "unanswered owner message"
            }
            action = first_action(table, stopped)
            if action == "Continue":
                known = facts - {"an unanswered owner message"}
                if not may_move:
                    known.add("Checker without `may_move`")
                known.add(
                    "Service or sign-in works again"
                    if works_again
                    else "Service or sign-in not shown to work again"
                )
                action = first_action(section, known)
            rank = min(
                (turns.index(kind) for kind in (role, *facts) if kind in turns),
                default=len(turns),
            )
            outcome.append((rank, name, action))
        return [(name, action) for _, name, action in sorted(outcome)]

    def outage_chats(self, *facts):
        return [
            ("manager one", "managers", set(facts)),
            ("manager two", "managers", set(facts)),
            ("inbox", "Global CEO", {"an unanswered owner message", *facts}),
        ]

    def test_network_failure_continues_each_chat_once_with_the_owner_first(self):
        self.assertEqual(
            self.outage(self.outage_chats()),
            [
                ("inbox", "Continue"),
                ("manager one", "Continue"),
                ("manager two", "Continue"),
            ],
        )
        waiting = {"an unanswered owner message"}
        chats = [
            ("task", "other top-level threads", set()),
            ("inbox", "Global CEO", set()),
            ("manager", "managers", waiting),
        ]
        self.assertEqual(
            [name for name, _ in self.outage(chats)], ["manager", "inbox", "task"]
        )

    def test_second_identical_failure_is_reported_and_never_continued(self):
        chats = self.outage_chats("Failed the same way on its continued run")
        self.assertEqual({action for _, action in self.outage(chats)}, {"Report"})

    def test_service_still_down_waits(self):
        outcome = self.outage(self.outage_chats(), works_again=False)
        self.assertEqual({action for _, action in outcome}, {"Wait"})

    def test_outage_rule_never_covers_another_reason_to_stop(self):
        other = "Owner's stop, declined permission or usage limit"
        for facts in ({other}, {other, "Failed the same way on its continued run"}):
            with self.subTest(facts=facts):
                outcome = self.outage(self.outage_chats(*facts))
                self.assertEqual({action for _, action in outcome}, {"Skip"})

    def test_outage_rule_leaves_a_chat_with_a_newer_run(self):
        outcome = self.outage(self.outage_chats("Newer run, or T3 is retrying"))
        self.assertEqual({action for _, action in outcome}, {"Leave"})

    def test_outage_without_permission_to_act_is_only_reported(self):
        outcome = self.outage(self.outage_chats(), may_move=False)
        self.assertEqual({action for _, action in outcome}, {"Report"})

    def test_outage_rule_protects_the_owner_message_and_needs_real_proof(self):
        look = (PACKAGE / "fallback.md").read_text(encoding="utf-8")
        steps = (PACKAGE / "recovery.md").read_text(encoding="utf-8")
        self.assertIn("### Stopped by a service failure\n", steps)
        section = steps.split("### Stopped by a service failure\n")[1]
        section = section.split("\n### ")[0]
        for rule in (
            r"checker's own run proves its own provider",
            r"Another provider or machine needs its own proof",
            r"steps 2 and 4",
            r"T3 holds.*owner.*agent's message does not release",
            r"held message is not a newer run",
            r"First answer the owner's unanswered messages, once each",
            r"`promote_to_steer`.*never copy or cancel",
            r"Never answer an open question for the owner",
            r"Global CEO last because",
            r"Global CEO is stopped and may not be continued, send it nothing"
            r".*visibly in your own thread",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(section, rf"(?s){rule}")
        place = (PACKAGE / "placement.md").read_text(encoding="utf-8")
        self.assertRegex(place, r"usage limit or service failure stopped use only")
        prompt = (PACKAGE / "schedules.md").read_text(encoding="utf-8")
        prompt = prompt.split("### Monitor prompt\n")[1]
        self.assertRegex(
            prompt, r"one action its row gives.*network or service failure"
        )
        self.assertRegex(prompt, r"account or outage notice as a visible reply")

    def test_guide_says_a_sleeping_computer_runs_nothing(self):
        self.assertRegex(
            SKILL.read_text(encoding="utf-8"),
            r"cannot intercept system dialogs or watch chats while agents are idle",
        )
        guide = GUIDE.read_text(encoding="utf-8")
        for heading in ("### Autopilot\n", "### Optional schedules\n"):
            with self.subTest(heading=heading):
                part = guide.split(heading)[1].split("\n### ")[0]
                self.assertRegex(part, r"asleep or off.*nothing.*checker")
                self.assertRegex(part, r"awake and online.*machine that stays on")

    def test_fallback_accounts_are_asked_once_and_never_assumed(self):
        self.assertIn(
            "requested read-only, report findings and stop",
            (PACKAGE / "setup.md").read_text("utf-8"),
        )
        setup = read_policy().split("### Fallback accounts\n")[1].split("\n### ")[0]
        self.assertRegex(setup, r"Ask once per owner.*ordered.*last resort")
        self.assertRegex(setup, r"never pay-per-use.*bought credits")
        self.assertRegex(setup, r"Without a list, a stopped thread stays on hold")
        self.assertRegex(
            setup,
            r"checker.*off by default.*may switch, settle and return.*only report",
        )
        self.assertRegex(setup, r"say plainly.*nobody can rescue")
        self.assertIn("**Fallback model**", setup)
        for rule in (
            r"“whatever is available”, save nothing and ask again",
            r"\*\*Settings > Providers\*\*.*\*\*CLAUDE_CONFIG_DIR path\*\*",
            r"\*\*Shadow home path\*\* if set, otherwise \*\*CODEX_HOME path\*\*",
            r"Never guess it.*sign-in files",
            r"After every save, match.*checker.*`orchestrator_capabilities`",
            r"limits check.*\*\*Usage > Limits\*\* before relying on the list",
            r"`unknown` is not success",
            r"does not list one, ask the owner and do not rely on the list",
            r"unreadable last resort never starts.*regular entry or choose another",
            r"unchanged even if it is `claudeAgent`.*driver `claudeAgent` as `claude`",
            r"current order.*last resort.*repeat these checks",
            r"first pause a checker that setup created and ask before pausing any other"
            r".*earlier list or delete the one setup created",
            r"edited or has no setup record, ask the owner whether to delete it",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(setup, rf"(?s){rule}")
        self.assertRegex(
            read_policy(), r"setup summary.*private inbox thread, or.*setup thread"
        )
        schedules = (PACKAGE / "schedules.md").read_text("utf-8")
        self.assertRegex(schedules, r"`may_move` false until that readback matches")
        self.assertRegex(schedules, r"List this as pending and finish it on the next")
        self.assertFalse(
            any(".goblins-fallback.json" in path for path in release.FILES)
        )

    def test_old_dropped_thread_answers_the_owner_without_resuming_its_work(self):
        look = (PACKAGE / "fallback.md").read_text("utf-8")
        steps = (PACKAGE / "recovery.md").read_text("utf-8")
        limit = steps.split("### Stopped by a limit\n")[1].split("\n### ")[0]
        outage = steps.split("### Stopped by a service failure\n")[1]
        outage = outage.split("\n### ")[0]
        message = limit.split("```text\n")[1].split("\n```")[0]
        last = message.splitlines()[-1]
        self.assertIn("finish only unfinished work", last)
        self.assertRegex(
            outage,
            r"kept off the work list, also replace its last line with"
            r" “Then stop and do nothing else\.”",
        )
        self.assertRegex(outage, r"for this order only, never as a reason to restart")
        self.assertRegex(outage, r"read the queue again.*still there.*press Resume")
        self.assertRegex(outage, r"account is out by now, follow the limit rules")

    def test_only_a_reply_proves_that_a_provider_works_after_its_own_error(self):
        steps = (PACKAGE / "recovery.md").read_text("utf-8")
        self.assertRegex(
            steps,
            r"a run that got a reply or, for a network error only, a fresh limit reading",
        )

    def test_local_only_work_and_public_issues_stay_private(self):
        entry = SKILL.read_text("utf-8")
        self.assertIn(
            "\nPush work branches and write the picks list only if the owner said yes at"
            " setup, and stop local-only work before any other external write.\n",
            entry,
        )
        rules = (PACKAGE / "github.md").read_text("utf-8")
        clean = next(
            line for line in rules.splitlines() if line.startswith("| Private detail")
        )
        for private in (
            "client names",
            "account names",
            "secrets",
            "attachments",
            "paths on someone's computer",
            "transcripts",
        ):
            with self.subTest(private=private):
                self.assertIn(private, clean)

    def test_verified_completion_is_reported_only_once(self):
        skill = read_policy()
        manager = skill.split("## Report from a project manager\n")[1].split("\n## ")[0]
        route = skill.split("## When a project needs the owner\n")[1].split("\n## ")[0]
        destination = {"Dated private confirmation"}
        duplicate = {"Report already delivered or queued"}
        self.assertEqual(first_action(route, destination), "Inbox")
        self.assertEqual(first_action(route, destination | duplicate), "Skip")
        self.assertRegex(
            manager, r"Before ending every manager turn.*unreported.*ready outcome"
        )

    def test_monitor_tool_examples(self):
        skill = read_policy()
        check_monitor(skill)
        prompt = skill.split("### Monitor prompt\n")[1]
        self.assertRegex(prompt, r"manager decisions.*routine or consequential")
        self.assertRegex(
            prompt, r"revision.*question.*2 to 4.*recommendation.*trade-off.*image path"
        )
        self.assertRegex(
            prompt, r"load Goblins.*verified skill path.*without restarting"
        )
        self.assertRegex(prompt, r"(?i)away.*report.*never.*question")
        for selector in ("request_user_input_async", "AskUserQuestion"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                check_monitor(skill + f"\n> `{selector}`")
        with self.assertRaises(ValueError):
            check_monitor(skill + "\n> `ci_rerun`")
        with self.assertRaises(ValueError):
            check_monitor(skill.replace('action: "list"', 'action: "cancel"'))
        with self.assertRaises(ValueError):
            check_monitor(skill + '\n> `t3_queue` with `action: "cancel"`')
        with self.assertRaises(ValueError):
            check_monitor(skill.replace("`t3_queue`", "queue"))

    def test_links_and_examples(self):
        check_links(OVERVIEW, OVERVIEW.read_text(encoding="utf-8"))
        for path in (GUIDE, SKILL, SHIPPING, *REFERENCES):
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                check_links(path, text)
                if path == GUIDE or path.name == "schedules.md":
                    check_schedules(text)

    def test_rejects_invalid_installations(self):
        skill = read_policy()
        rule = ROUTING.read_text(encoding="utf-8")
        for check, broken in [
            (check_skill, skill.replace("name: goblins", "name: other", 1)),
            (check_skill, skill.replace("description: ", "description: Task: ", 1)),
            (check_skill, skill.split("---", 2)[-1]),
            (check_routing, rule + rule),
            (check_routing, rule.replace('"auto"', '"restart"')),
            (check_schedules, skill.replace("900000", "90000")),
            (
                check_schedules,
                skill.replace("freshSession: true", "freshSession: false"),
            ),
        ]:
            with self.subTest(check=check.__name__), self.assertRaises(ValueError):
                check(broken)

    def test_rejects_broken_links(self):
        for target in (
            "../../outside",
            "missing.md",
            "skill.md",
            "SKILL.md#missing",
            "file:///local",
        ):
            with self.subTest(target=target), self.assertRaises(ValueError):
                check_links(SKILL, f"[example]({target})")

    def test_rejects_private_examples(self):
        for example in (
            "t3-thread://example",
            "C:/Users/example",
            "/home/example",
            "private@example.test",
            "ssh://private-host",
            "~/.claude/skills/learned/private/SKILL.md",
            'scheduledTaskId: "example"',
            'projectId: "example"',
            '{"threadId": "sample"}',
            '{"confirmedOn": "2000-01-01"}',
            'providerInstanceId: "example"',
            "https://user@host/path",
        ):
            with self.assertRaises(ValueError):
                check_public_text(example)


# Exact historical paragraphs, independent of the candidate template and installer.
RULE_010 = """- In T3 Code, use `goblins` for optional private executive coordination, priorities, briefings and missed failures.
  Keep direct project work in its verified thread and answer simple questions directly.
  Global CEO checks scope, authority, live work and project identity, then routes substantive requests to the verified manager before investigating.
  Reuse the active manager, otherwise promote the thread holding the work or create a manager only with explicit approval or an in-scope standing setup grant.
  Reuse the current owner, verify project ID, repository and revision, and keep projects separate.
  Keep the standing grant limited to managers for requested work and require separate approval for other new chats and schedules.
  Tell every recipient to read the verified Goblins skill path on their machine without restarting.
  Use distinct feature or PR threads when authorized, T3 worktrees for independent writers and named interactive `delegate_task` children for bounded parallel work under T3 rules.
  Managers split independent work by default, post verified worker links and outcomes in the parent or explain sequential work in one line.
  Honor the owner's worker naming preference and retain verified IDs and links.
  Managers route all owner decisions once to the verified private pinned Global CEO with project, question, options, recommendation, trade-off, evidence, revision and source link.
  Use `t3_thread_send` with `mode: "auto"`, count queued as sent and reconcile duplicates before retrying.
  After each verified dispatch, Global CEO reports the destination link and delivery state, including queued, then ends the turn.
  No polling, thread waits or waiting on workers, review or CI unless the owner explicitly requests synchronous follow-through.
  Project managers or direct task owners report completion and blockers.
  While the owner is away, keep routing, hold decisions together without prompting and reconcile them on return.
  When the owner is available, Global CEO uses native selectors (`request_user_input_async` or `AskUserQuestion`), offers plain text only when neither is available and returns each scoped answer with its revision.
  Recheck scope and revision on receipt and report tracked cross-project prerequisites once with evidence.
  Keep approvals and secrets in their original controls and report routing failures locally.
  Local-only stops before external writes.
  Use `full-stop` when installed for authorized push or PR work and require explicit scoped merge permission and current gates for `full-send`."""
RULE_022 = """- In T3 Code, use `goblins` for direct project work, manager coordination and the optional private inbox.
  Keep direct tasks in their verified project and let managers split independent work into named T3 children.
  Global CEO routes substantive requests to the verified manager via `t3_thread_send` with `mode: "auto"`, reports the destination link and delivery state including queued, then ends the turn.
  No polling, thread waits or waiting on workers, review or CI unless the owner explicitly requests synchronous follow-through.
  Promote or create managers only with approval or a standing setup grant and require explicit approval for other new chats and schedules.
  Project managers or direct task owners report completion and blockers.
  Managers send all owner decisions to the configured private inbox, which uses `request_user_input_async` or `AskUserQuestion` unless away.
  Keep projects separate and leave secrets and approvals at source."""


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "empty home"
        self.home.mkdir()
        self.package = self.base / release.NAME
        self.archive = release.build(self.base)
        with ZipFile(self.archive) as archive:
            expected = {
                f"{release.NAME}/{path}"
                for path in (
                    "README.md",
                    "GUIDE.md",
                    "assets/flow.svg",
                    "assets/lantern.webp",
                    "goblins/icon.png",
                    "goblins/status.html",
                    "goblins/fill_status.py",
                    "goblins/github_pulls.py",
                    "goblins/fallback.py",
                    "LICENSE",
                    "install.py",
                    "goblins/SKILL.md",
                    "goblins/routing.txt",
                    "goblins/shipping.md",
                    "goblins/workflows/goblins-ship.ts",
                    *(f"goblins/{p.name}" for p in REFERENCES),
                    *(f"goblins/{name}" for name in install.SHARED_WORK_FILES),
                )
            }
            expected.update(
                f"{release.NAME}/{p.relative_to(ROOT).as_posix()}"
                for p in (ROOT / "companions").rglob("*")
                if p.name in {"SKILL.md", "CATALOG.md", "LICENSE"}
            )
            self.assertEqual(sorted(archive.namelist()), sorted(expected))
            archive.extractall(self.base)
        self.agents = ("--agent", "codex", "claude-code", "--bundle", "core")
        self.receipt = self.home / install.RECEIPT
        self.codex = self.home / ".agents/skills/goblins"
        self.claude = self.home / ".claude/skills/goblins"
        self.rules = self.home / ".codex/AGENTS.md"
        self.link = self.home / ".claude/CLAUDE.md"

    def run_install(
        self, *args, source=None, home=None, overrides=None, expected_status=0
    ):
        home = home or self.home
        env = {"HOME": str(home), "USERPROFILE": str(home), "PATH": ""}
        if os.name == "nt":
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        env.update(overrides or {})
        result = subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *args],
            cwd=source or self.package,
            env=env,
            input="",
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, expected_status, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if expected_status:
            self.assertIn("Setup stopped:", result.stderr)
        return result

    def install_previous(self, *, is_shared=False, prior=""):
        previous = self.base / "previous"
        core = shutil.copytree(self.package / "goblins", previous / "goblins")
        for name in (
            "fallback.md",
            "shipping.md",
            *install.TRIGGER_FILES,
            *install.REVIEW_FILES,
            *(helper.name for helper in HELPERS),
        ):
            (core / name).unlink()
        shutil.rmtree(core / "workflows")
        shutil.rmtree(core / "shared")
        skill = core / "SKILL.md"
        later = (
            "fallback.md",
            "fallback.py",
            "shipping.md",
            *install.TRIGGER_FILES,
            *install.REVIEW_FILES,
        )
        names = "|".join(map(re.escape, later)).encode()
        earlier = re.sub(rb"(?m)^.*(?:" + names + rb").*\n", b"", skill.read_bytes())
        skill.write_bytes(earlier.replace(b"0.10.0", b"0.2.2"))
        (core / "routing.txt").write_bytes(RULE_022.encode() + b"\n")
        files = {}
        for folder in (self.codex, self.claude):
            shutil.copytree(core, folder)
            for path in folder.iterdir():
                key = path.relative_to(self.home).as_posix()
                files[key] = {
                    "aliases": [key],
                    "digest": sha256(path.read_bytes()).hexdigest(),
                    "prior": None,
                }
        folders = [
            path.relative_to(self.home).as_posix()
            for path in self.home.rglob("*")
            if path.is_dir() and not (is_shared and path == self.link.parent)
        ]
        self.rules.parent.mkdir()
        if prior is None:
            folders.append(".codex")
        head = "" if prior is None else "- Local preference\n\n"
        self.rules.write_bytes((head + RULE_022 + "\n").encode())
        aliases = [".codex/AGENTS.md"]
        if is_shared:
            self.link.hardlink_to(self.rules)
            aliases.insert(0, ".claude/CLAUDE.md")
        files[aliases[0]] = {
            "aliases": aliases,
            "rule": RULE_022,
            "prefix": "\n\n" if prior == "" else "",
            "suffix": "" if prior else "\n",
            "prior": prior,
        }
        state = {"files": files, "folders": sorted(folders)}
        self.receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        return previous

    def test_archive_is_reproducible_and_matches_reviewed_files(self):
        rebuilt = release.build(self.base / "second")
        self.assertEqual(self.archive.read_bytes(), rebuilt.read_bytes())
        digest = sha256(self.archive.read_bytes()).hexdigest()
        self.assertEqual(
            self.archive.with_suffix(".zip.sha256").read_text().strip(),
            f"{digest}  {self.archive.name}",
        )
        for name in release.FILES:
            source = ROOT / name
            expected = (
                source.read_bytes()
                if source.suffix in {".png", ".webp"}
                else source.read_text(encoding="utf-8").encode()
            )
            self.assertEqual((self.package / name).read_bytes(), expected)

    def test_guide_prompt_keeps_core_and_release_separate(self):
        guide = (self.package / "GUIDE.md").read_text(encoding="utf-8")
        guided = guide.split("## Start in one T3 thread", 1)[1]
        prompt = guided.split("```text\n", 1)[1].split("\n```", 1)[0]
        self.assertIn("https://github.com/fpresta0607/goblins-t3", prompt)
        self.assertRegex(
            prompt,
            r"ce0580ef601e is core only.*stop.*verified local release.*explicit core-only",
        )
        self.assertRegex(
            prompt,
            r"(?s)preview install.py with --bundle all.*overrides.*before applying",
        )
        self.assertRegex(
            prompt, r"(?s)Verify installed files.*discovery.*Set up Goblins.*read-only"
        )

    def test_core_only_source_cannot_start_full_setup_or_claim_companions(self):
        core = self.base / "public-core"
        shutil.copytree(self.package / "goblins", core / "goblins")
        self.assertFalse((core / "install.py").exists())
        self.assertFalse((core / "companions").exists())
        policy = (core / "goblins/setup.md").read_text(encoding="utf-8")
        self.assertRegex(
            policy,
            r"only core.*explicit manual core-only choice.*verified local release.*wait",
        )
        # An installer copied into the wrong checkout must still reject a missing bundle.
        shutil.copy2(self.package / "install.py", core)
        for flags in ([], ["--apply"], ["--verify"]):
            self.run_install(
                "--agent",
                "codex",
                "--bundle",
                "all",
                *flags,
                source=core,
                expected_status=1,
            )
            self.assertEqual(list(self.home.iterdir()), [])

    def test_install_and_remove_keep_guide_and_other_provider_isolated(self):
        guide = self.package / "GUIDE.md"
        original = guide.read_bytes()
        untouched = self.home / ".claude/skills/goblins/SKILL.md"
        untouched.parent.mkdir(parents=True)
        untouched.write_bytes(b"Existing provider override\n")
        rules = self.home / ".codex/AGENTS.md"
        rules.parent.mkdir()
        rules.write_bytes(b"Keep this rule")
        args = ("--agent", "codex")
        self.run_install(*args, "--apply")
        self.run_install(*args, "--verify")
        installed = self.home / ".agents/skills/goblins/SKILL.md"
        self.assertEqual(
            installed.read_bytes(), (self.package / "goblins/SKILL.md").read_bytes()
        )
        self.assertEqual(
            list(self.home.rglob("*.html")), [installed.with_name("status.html")]
        )
        self.assertEqual(untouched.read_bytes(), b"Existing provider override\n")
        self.assertEqual(rules.read_bytes(), b"Keep this rule")
        self.run_install("--uninstall", "--apply")
        self.assertFalse(installed.exists())
        self.assertEqual(rules.read_bytes(), b"Keep this rule")
        self.assertEqual(untouched.read_bytes(), b"Existing provider override\n")
        self.assertEqual(guide.read_bytes(), original)

    def test_approved_install_and_repeat_in_clean_profile(self):
        self.run_install(*self.agents)
        self.assertEqual(list(self.home.iterdir()), [])
        self.run_install(*self.agents, "--apply")
        self.run_install(*self.agents, "--verify")
        for folder in (self.codex, self.claude):
            for name in install.CORE_FILES:
                self.assertEqual(
                    (folder / name).read_bytes(),
                    (self.package / "goblins" / name).read_bytes(),
                )
        self.assertFalse(self.rules.exists())
        self.assertFalse(self.link.exists())
        files = {p: p.stat().st_mtime_ns for p in self.home.rglob("*") if p.is_file()}
        expected_targets = 2 * (
            6 + len(REFERENCES) + len(HELPERS) + len(install.SHARED_WORK_FILES)
        )
        self.assertEqual(len(files), expected_targets + 1)
        self.assertEqual(
            set(json.loads(self.receipt.read_bytes())["files"]),
            {p.relative_to(self.home).as_posix() for p in files if p != self.receipt},
        )
        preview = self.run_install(*self.agents)
        self.assertEqual(preview.stdout.count("unchanged"), expected_targets)
        self.run_install(*self.agents, "--apply")
        repeat = self.run_install("install")
        self.assertEqual(repeat.stdout, "Goblins 0.10.0 is already up to date.\n")
        self.assertEqual(
            files,
            {p: p.stat().st_mtime_ns for p in self.home.rglob("*") if p.is_file()},
        )

    def test_default_only_installs_selected_skills(self):
        self.run_install("--agent", "codex", "--bundle", "core", "--apply")
        self.assertFalse((self.home / ".claude").exists())
        self.assertFalse((self.home / ".codex").exists())
        self.assertTrue((self.home / ".agents/skills/goblins/SKILL.md").is_file())

    def test_installed_status_helper_uses_its_template_from_another_directory(self):
        self.run_install("--agent", "codex", "--bundle", "core", "--apply")
        source = self.base / "snapshot.json"
        source.write_bytes(b'{"snapshot_time":"2026-12-15T14:30:00Z"}')
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                self.codex / "fill_status.py",
                source.name,
                "page.html",
            ],
            cwd=self.base,
            env={"HOME": str(self.home), "USERPROFILE": str(self.home), "PATH": ""},
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2026", (self.base / "page.html").read_text("utf-8"))
        self.run_install("--uninstall", "--apply")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_custom_profiles_only_skip_claude_and_preserve_managed_records(self):
        previous = self.install_previous()
        before = json.loads(self.receipt.read_bytes())
        overrides = {
            "CODEX_HOME": str(self.base / "other codex"),
            "CLAUDE_CONFIG_DIR": str(self.base / "other claude"),
        }
        result = self.run_install("install", *self.agents, overrides=overrides)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.splitlines()[0],
            "Skipped Claude Code. Install skills in its custom folder manually.",
        )
        after = json.loads(self.receipt.read_bytes())
        self.assertEqual(
            sorted(
                [
                    *before["folders"],
                    ".agents/skills/goblins/shared",
                    ".agents/skills/goblins/workflows",
                ]
            ),
            after["folders"],
        )
        for path in (previous / "goblins").iterdir():
            name = path.name
            key = f".claude/skills/goblins/{name}"
            self.assertEqual(after["files"][key], before["files"][key])
            self.assertEqual((self.claude / name).read_bytes(), path.read_bytes())
            self.assertEqual(
                (self.codex / name).read_bytes(),
                (self.package / "goblins" / name).read_bytes(),
            )
        for path in overrides.values():
            self.assertFalse(Path(path).exists())

    def test_user_overrides_and_imports_do_not_block_skill_operations(self):
        instructions = {
            self.home / ".codex/AGENTS.override.md": b"Local priorities",
            self.rules: b"\xff",
            self.link: b"@../notes.md\nUse my own Goblins rule\n",
        }
        for path, content in instructions.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        for flags in ([], ["--apply"], ["--verify"]):
            self.run_install(*self.agents, *flags)
            self.assertEqual({p: p.read_bytes() for p in instructions}, instructions)
        self.assertEqual(
            (self.claude / "SKILL.md").read_bytes(),
            (self.package / "goblins/SKILL.md").read_bytes(),
        )
        self.run_install("--uninstall", "--apply")
        self.assertEqual(
            {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()},
            instructions,
        )

    def test_skill_conflicts_stop_before_any_writes(self):
        for name in (".claude/skills", ".claude/skills/goblins/SKILL.md"):
            with self.subTest(name=name):
                path = self.home / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"Local changes")
                self.run_install(*self.agents, "--apply", expected_status=1)
                self.assertEqual(path.read_bytes(), b"Local changes")
                self.assertEqual(
                    [p for p in self.home.rglob("*") if p.is_file()], [path]
                )
                path.unlink()

    def test_partial_flags_never_write(self):
        for flag in ("--ver", "--ap"):
            self.run_install(*self.agents, flag, expected_status=2)
            self.assertEqual(list(self.home.iterdir()), [])

    def test_failed_skill_preflight_leaves_both_providers_and_receipt_unchanged(self):
        previous = self.install_previous()
        blocked = self.claude / "SKILL.md"
        blocked.chmod(0o444)
        self.addCleanup(blocked.chmod, 0o600)
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        result = self.run_install(
            *self.agents, "--previous", previous, "--apply", expected_status=1
        )
        self.assertIn("SKILL.md", result.stderr)
        self.assertEqual(
            {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, before
        )

    def test_upgrade_and_rollback_preserve_old_routing_and_receipt(self):
        previous = self.install_previous()
        rules = self.rules.read_bytes() + b"- Added later\n"
        self.rules.write_bytes(rules)
        before = json.loads(self.receipt.read_bytes())["files"]
        for flags, source in (
            (("install", "--preview", "--details"), previous),
            (("install",), self.package),
            (("update",), self.package),
            ((*self.agents, "--verify"), self.package),
            ((*self.agents, "--rollback", previous, "--apply"), previous),
            ((*self.agents, "--rollback", previous, "--verify"), previous),
        ):
            with self.subTest(flags=flags):
                result = self.run_install(*flags)
                if flags == ("install",):
                    self.assertTrue(
                        result.stdout.endswith(
                            "Verified the installed files.\n"
                            "Existing Goblins rules were left unchanged.\n"
                            'Open T3 and say "Set up Goblins"\n'
                        ),
                        result.stdout,
                    )
                self.assertNotIn("AGENTS.md", result.stdout)
                self.assertNotIn(RULE_022.splitlines()[0], result.stdout)
                self.assertEqual(self.rules.read_bytes(), rules)
                files = json.loads(self.receipt.read_bytes())["files"]
                self.assertEqual(files[".codex/AGENTS.md"], before[".codex/AGENTS.md"])
                for folder in (self.codex, self.claude):
                    for name in ("SKILL.md", "routing.txt"):
                        path = folder / name
                        expected = (source / "goblins" / name).read_bytes()
                        self.assertEqual(path.read_bytes(), expected)
                        key = path.relative_to(self.home).as_posix()
                        self.assertEqual(
                            files[key]["digest"], sha256(expected).hexdigest()
                        )

    def test_incomplete_package_cannot_start_installation(self):
        (self.package / "goblins/routing.txt").unlink()
        self.run_install(*self.agents, "--apply", expected_status=1)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_bundles_install_repeat_and_remove_offline(self):
        for option, has_design in (
            ("essentials", False),
            ("all", False),
            ("essentials", True),
        ):
            args = ["--agent", "codex", "claude-code"]
            if option == "all":
                args.extend(["--bundle", option])
            if has_design:
                args.extend(["--with", "goblins-design"])
            self.run_install(*args)
            self.run_install(*args, "--verify", expected_status=1)
            self.assertFalse(any(self.home.rglob("SKILL.md")))
            self.run_install(*args, "--apply")
            self.run_install(*args, "--verify")
            selected = install.companions(option, has_design=has_design)
            expected = {"goblins", *selected}
            self.assertTrue({"autopilot", "ask-matt", "full-stop"} <= expected)
            self.assertEqual("goblins-design" in expected, has_design)
            self.assertNotIn("rea-design", expected)
            for provider in (".agents", ".claude"):
                root = self.home / provider / "skills"
                for skill in sorted(expected):
                    content = (root / skill / "SKILL.md").read_text(encoding="utf-8")
                    if skill == "goblins-design":
                        self.assertIn("Permission is hereby granted", content)
                        self.assertIn("morluto", content)
                        self.assertIn("SIQstack", content)
                        continue
                    if skill == "goblins":
                        # Kept in the installed folder, outside the file every turn loads.
                        content = (root / skill / "status.md").read_text(encoding="utf-8")
                    if skill in {"goblins", "autopilot"}:
                        notice = ROOT / "LICENSE"
                    else:
                        notice = install.companions("all")[skill].parents[1] / "LICENSE"
                    self.assertIn(
                        notice.read_text(encoding="utf-8").strip(), content, skill
                    )
                self.assertEqual(
                    {p.parent.name for p in root.glob("*/SKILL.md")}, expected
                )
                for name, source in selected.items():
                    self.assertEqual(
                        (root / name / "SKILL.md").read_bytes(),
                        (self.package / source.relative_to(ROOT)).read_bytes(),
                    )
            self.assertNotRegex(
                self.run_install(*args, "--apply").stdout, r"(?m)^(update|create) "
            )
            self.run_install("--uninstall")
            self.assertTrue((self.home / install.RECEIPT).exists())
            for _ in range(2):
                self.run_install("--uninstall", "--apply")
                self.assertEqual(list(self.home.iterdir()), [])

    def test_preserve_preexisting_skill_and_user_rules_during_removal(self):
        existing = self.home / ".agents/skills/ask-matt/SKILL.md"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"My own instructions")
        rules = self.home / ".codex/AGENTS.md"
        rules.parent.mkdir()
        rules.write_bytes(b"Other rules\r\n")
        args = ("--agent", "codex", "--apply")
        result = self.run_install(*args, overrides={"PATH": ""})
        self.assertIn("not on PATH", result.stdout)
        self.assertIn("preserve existing companion", result.stdout)
        setup_rule = (self.package / "goblins/routing.txt").read_bytes()
        personal = b"Other rules\r\n\r\n" + setup_rule.replace(b"\n", b"\r\n")
        rules.write_bytes(personal)
        self.run_install(*args)
        self.assertNotIn(
            ".codex/AGENTS.md", json.loads(self.receipt.read_bytes())["files"]
        )
        missing = self.home / ".agents/skills/grilling/SKILL.md"
        missing.unlink()
        self.run_install("--uninstall", "--apply")
        self.assertEqual(rules.read_bytes(), personal)
        self.assertEqual(existing.read_bytes(), b"My own instructions")
        self.assertEqual(
            {p for p in self.home.rglob("*") if p.is_file()}, {rules, existing}
        )

    def test_removal_stops_for_changed_content_and_unrecognized_receipt(self):
        self.run_install(*self.agents, "--apply")
        invalid = json.loads(self.receipt.read_bytes())
        invalid["files"]["../other"] = {"aliases": ["../other"], "prior": None}
        for path, changed in (
            (self.codex / "SKILL.md", b"Edited locally"),
            (self.receipt, json.dumps(invalid).encode()),
        ):
            before = path.read_bytes()
            path.write_bytes(changed)
            snapshot = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
            self.run_install("--uninstall", "--apply", expected_status=1)
            self.assertEqual(
                snapshot,
                {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()},
            )
            path.write_bytes(before)

    def test_recorded_hardlinks_survive_restoring_a_verified_prior_rule(self):
        self.install_previous(is_shared=True, prior=RULE_010)
        self.rules.write_bytes(self.rules.read_bytes() + b"- Later rule\n")
        self.run_install("--uninstall")
        self.assertTrue((self.claude / "SKILL.md").is_file())
        self.assertIn(RULE_022.encode(), self.rules.read_bytes())
        self.run_install("--uninstall", "--apply")
        self.assertEqual(
            self.rules.read_bytes(),
            ("- Local preference\n\n" + RULE_010 + "\n- Later rule\n").encode(),
        )
        self.assertTrue(self.rules.samefile(self.link))
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())
        self.assertFalse(self.receipt.exists())

    def test_shared_skill_directories_and_missing_dependencies(self):
        first = self.home / ".agents/skills"
        second = self.home / ".claude/skills"
        first.mkdir(parents=True)
        second.parent.mkdir()
        try:
            second.symlink_to(first, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Directory symlinks unavailable")
            raise
        args = ("--agent", "codex", "claude-code", "--apply")
        self.run_install("--agent", "codex", "--apply", expected_status=1)
        self.run_install(*args)
        self.assertEqual(
            len(list(first.rglob("SKILL.md"))),
            1 + len(install.companions("essentials")),
        )
        self.run_install("--uninstall", "--apply")
        self.assertTrue(second.is_symlink())
        (self.package / "companions/tstack/council/SKILL.md").unlink()
        self.run_install(*args, expected_status=1)
        self.assertFalse(any(p.is_file() for p in self.home.rglob("*")))

    def test_legacy_upgrade_without_installer_restores_original_on_removal(self):
        old = self.base / "legacy"
        (old / "goblins").mkdir(parents=True)
        (old / "goblins/SKILL.md").write_bytes(
            b"---\nname: goblins\ndescription: Manage project decisions\n---\nLegacy instructions\n"
        )
        (old / "goblins/routing.txt").write_bytes(
            b'- In T3 Code, use the `goblins` skill for a project with `mode: "auto"`.\n'
        )
        folder = self.home / ".agents/skills/goblins"
        shutil.copytree(old / "goblins", folder)
        rules = self.home / ".codex/AGENTS.md"
        rules.parent.mkdir()
        rules.write_bytes(
            b"Prior\n\n" + (folder / "routing.txt").read_bytes() + b"\nOther\n"
        )
        original = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        self.run_install("--agent", "codex", "--apply", "--previous", old)
        self.assertEqual(rules.read_bytes(), original[rules])
        self.assertEqual(
            (folder / "SKILL.md").read_bytes(),
            (self.package / "goblins/SKILL.md").read_bytes(),
        )
        files = json.loads(self.receipt.read_bytes())["files"]
        self.assertNotIn(".codex/AGENTS.md", files)
        self.assertEqual(
            files[".agents/skills/goblins/SKILL.md"]["prior"].encode(),
            original[folder / "SKILL.md"],
        )
        self.run_install("--uninstall", "--apply")
        self.assertEqual(
            original, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        )

    def test_uninstall_removes_only_the_recorded_rule_between_user_rules(self):
        self.install_previous()
        self.rules.write_bytes(self.rules.read_bytes() + b"- Later rule\n")
        self.run_install("--uninstall", "--apply")
        self.assertEqual(self.rules.read_bytes(), b"- Local preference\n- Later rule\n")
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def test_unreadable_recorded_rule_is_only_opened_after_skill_removal(self):
        previous = self.install_previous()
        original = self.rules.read_bytes()
        attempts = []
        open_file = Path.open
        output = StringIO()
        home = str(self.home)
        environment = {"HOME": home, "USERPROFILE": home, "PATH": ""}

        def deny_rule_access(path, *args, **kwargs):
            if path == self.rules:
                attempts.append(
                    any((p / "SKILL.md").exists() for p in (self.codex, self.claude))
                )
                raise PermissionError("Private failure details")
            return open_file(path, *args, **kwargs)

        with (
            patch.dict(os.environ, environment, clear=True),
            patch.object(Path, "open", deny_rule_access),
            patch.object(sys, "stdin", StringIO()),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            for flags in (
                ("install", "--preview", "--details"),
                ("install",),
                ("update",),
                (*self.agents, "--verify"),
                (*self.agents, "--previous", str(previous)),
                (*self.agents, "--rollback", str(previous)),
            ):
                with patch.object(sys, "argv", ["install.py", *flags]):
                    install.main()
            self.assertEqual(attempts, [])
            self.assertEqual(
                (self.codex / "SKILL.md").read_bytes(),
                (self.package / "goblins/SKILL.md").read_bytes(),
            )
            with patch.object(sys, "argv", ["install.py", "--uninstall", "--apply"]):
                install.main()
        self.assertTrue(attempts)
        self.assertFalse(any(attempts))
        self.assertIn("AGENTS.md", output.getvalue())
        self.assertNotIn("Private", output.getvalue())
        self.assertEqual(self.rules.read_bytes(), original)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def test_failed_skill_removal_does_not_start_rule_cleanup(self):
        self.install_previous(prior=None)
        skill = self.codex / "SKILL.md"
        before = skill.read_bytes()
        skill.write_bytes(before + b"Local change\n")
        receipt = self.receipt.read_bytes()
        self.run_install("--uninstall", "--apply", expected_status=1)
        self.assertEqual(self.rules.read_bytes(), (RULE_022 + "\n").encode())
        self.assertEqual(self.receipt.read_bytes(), receipt)
        self.assertTrue((self.claude / "SKILL.md").exists())
        skill.write_bytes(before)
        self.run_install("--uninstall", "--apply")
        self.assertFalse(self.rules.exists())
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def assert_skills_removed_with_warning(self, home, filename="AGENTS.md"):
        result = self.run_install("--uninstall", "--apply", home=home)
        output = result.stdout + result.stderr
        self.assertTrue(
            any(
                filename in line
                and not line.startswith(("remove ", "update ", "unchanged "))
                for line in output.splitlines()
            ),
            output,
        )
        self.assertNotIn("Private", output)
        self.assertNotIn(RULE_022.splitlines()[0], output)
        for root in (".agents", ".claude"):
            self.assertFalse((home / root / "skills/goblins").exists())
        receipt = home / install.RECEIPT
        if receipt.exists():
            files = json.loads(receipt.read_bytes())["files"]
            self.assertFalse(any("/skills/" in key for key in files))

    def test_uninstall_preserves_edited_unreadable_and_ambiguous_rules(self):
        self.install_previous()
        installed = self.rules.read_bytes()
        for name, content in (
            ("modified", installed.replace(b"project", b"Private")),
            ("removed", b"Private preferences only\n"),
            ("continued", installed + b"  Private continuation\n"),
            ("duplicate", installed + RULE_022.encode() + b"\n"),
            ("example", b"```\n" + installed + b"```\n"),
            ("invalid", b"\xffPrivate\n" + installed),
        ):
            with self.subTest(name=name):
                home = shutil.copytree(self.home, self.base / name)
                target = home / ".codex/AGENTS.md"
                target.write_bytes(content)
                self.assert_skills_removed_with_warning(home)
                self.assertEqual(target.read_bytes(), content)

    def test_uninstall_does_not_restore_an_unverified_prior_rule(self):
        self.install_previous(prior=RULE_010)
        before = self.rules.read_bytes()
        receipt = json.loads(self.receipt.read_bytes())
        receipt["files"][".codex/AGENTS.md"]["prior"] = RULE_010 + "\n  Private change"
        self.receipt.write_bytes(json.dumps(receipt).encode())
        self.assert_skills_removed_with_warning(self.home)
        self.assertEqual(self.rules.read_bytes(), before)

    def test_uninstall_preserves_split_recorded_links(self):
        self.install_previous(is_shared=True)
        before = self.rules.read_bytes()
        self.link.unlink()
        self.link.write_bytes(before)
        self.assert_skills_removed_with_warning(self.home, "CLAUDE.md")
        self.assertFalse(self.link.samefile(self.rules))
        self.assertEqual(self.rules.read_bytes(), before)
        self.assertEqual(self.link.read_bytes(), before)

    def test_uninstall_preserves_unknown_hardlinks(self):
        self.install_previous()
        unknown = self.base / "Private alias.md"
        unknown.hardlink_to(self.rules)
        before = self.rules.read_bytes()
        self.assert_skills_removed_with_warning(self.home)
        self.assertTrue(unknown.samefile(self.rules))
        self.assertEqual(unknown.read_bytes(), before)

    def test_uninstall_leaves_redirected_rule_and_destination_intact(self):
        self.install_previous()
        before = self.rules.read_bytes()
        destination = self.base / "Private destination.md"
        self.rules.rename(destination)
        try:
            self.rules.symlink_to(destination)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("This account cannot create Windows symbolic links")
            raise
        self.assert_skills_removed_with_warning(self.home)
        self.assertTrue(self.rules.is_symlink())
        self.assertTrue(self.rules.samefile(destination))
        self.assertEqual(destination.read_bytes(), before)

    def test_truncated_companion_stops_before_writes(self):
        file = self.package / "companions/tstack/full-send/SKILL.md"
        for missing in (b"", b"description: Test\n---\n"):
            file.write_bytes(b"---\nname: full-send\n" + missing)
            self.run_install("--agent", "codex", "--apply", expected_status=1)
            self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
