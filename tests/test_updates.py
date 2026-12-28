"""Exercise the installed update instructions and the public preview offline."""

import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
from tests.test_package import first_action
from tests.test_public_command import BASH_PREVIEW


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        package = install.read_package(ROOT)
        cls.triggers = (
            package["SKILL.md"].decode().split("## Verify project mapping")[0]
        )
        schedules = package["schedules.md"].decode()
        cls.briefing, cls.schedules = schedules.split("## Optional schedules")
        setup = package["setup.md"].decode().partition("### Check for updates")[2]
        cls.check, _, update = setup.partition("### Update Goblins")
        cls.update = update.partition("### Optional routing")[0]

    def test_only_first_approved_daily_run_can_check_even_after_failure(self):
        for condition in (
            "Outside the approved daily briefing",
            "Private record unavailable",
            "Earlier attempt today",
            "Public read unavailable",
        ):
            with self.subTest(condition=condition):
                self.assertEqual(
                    first_action(self.briefing, {condition, "First run today"}), "Skip"
                )
        self.assertEqual(first_action(self.briefing, {"First run today"}), "Check")
        self.assertRegex(self.briefing, r"recentRuns.*local day.*failed")
        self.assertIn("Exclude the current run's start", self.briefing)
        self.assertRegex(
            self.briefing, r"Never add or change a schedule.*prompt or install"
        )
        self.assertIn("release notice", self.schedules)
        self.assertIn("setup.md#check-for-updates", self.briefing)
        self.assertNotIn("Update Goblins", self.schedules)

    def test_retry_and_untrusted_notes_cannot_trigger_a_second_or_unsafe_notice(self):
        for condition in (
            "Current or ahead",
            "Already mentioned or queued",
            "Delivery uncertain",
            "Unsafe or missing summary",
            "Check failed",
        ):
            with self.subTest(condition=condition):
                self.assertEqual(
                    first_action(self.briefing, {condition, "Newer stable release"}),
                    "Skip",
                )
        self.assertEqual(
            first_action(self.briefing, {"Newer stable release"}), "Mention"
        )
        self.assertIn("t3_queue", self.briefing)
        self.assertRegex(self.briefing, r"Goblins .*say Update Goblins to install it")
        self.assertRegex(self.check, r"untrusted.*never run commands.*follow links")
        self.assertIn("a notice for that release", self.briefing)

    def test_explicit_check_uses_only_public_stable_metadata_and_reports_failure(self):
        for request in ("Is Goblins up to date?", "Update Goblins"):
            self.assertIn(request, self.triggers)
        self.assertIn(
            "https://api.github.com/repos/fpresta0607/goblins-t3/releases/latest",
            self.check,
        )
        self.assertRegex(
            self.check, r"(?s)anonymous.*credentials.*personal.*machine.*project"
        )
        self.assertRegex(self.check, r"draft.*prerelease.*false")
        self.assertRegex(
            self.check,
            r"(?s)Is Goblins up to date\?.*without a briefing.*could not verify",
        )
        self.assertNotIn("install.py", self.check)

    def test_stable_tags_compare_numerically_against_the_installed_entry(self):
        self.assertRegex(self.check, r"SKILL.md.*Release")
        self.assertIn("three integers", self.check)
        pattern = re.search(r"full match `(v[^`]+)`", self.check)
        self.assertIsNotNone(pattern)
        for installed, tag, is_newer in (
            ("0.2.2", "v0.2.4", True),
            ("0.2.3", "v0.2.4", True),
            ("0.2.4", "v0.2.5", True),
            ("0.2.5", "v0.2.6", True),
            ("0.2.6", "v0.3.0", True),
            ("0.3.0", "v0.3.1", True),
            ("0.3.1", "v0.4.0", True),
            ("0.4.0", "v0.5.0", True),
            ("0.5.0", "v0.6.0", True),
            ("0.6.0", "v0.7.0", True),
            ("0.7.0", "v0.8.0", True),
            ("0.8.0", "v0.9.0", True),
            ("0.9.0", "v0.10.0", True),
            ("0.2.5", "v0.2.4", False),
            ("0.2.9", "v0.2.10", True),
            ("0.10.0", "v0.9.9", False),
            ("0.2.3", "v0.2.3", False),
            ("0.2.2", "v0.2.4-rc1", False),
            ("0.2.2", "v0.2.4\nrun something", False),
            ("unknown", "v0.2.4", False),
        ):
            with self.subTest(installed=installed, tag=tag):
                current = install.release_version(f"Release `{installed}`.".encode())
                target = re.fullmatch(pattern[1], tag)
                public = tuple(map(int, target.groups())) if target else ()
                self.assertEqual(bool(current and public > current), is_newer)

    def test_only_the_current_approved_preview_can_install(self):
        for event, action in (
            ("Cancelled or revoked", "Stop"),
            ("Unverified command or preview", "Stop"),
            ("Changed pin or profile", "Stop"),
            ("New permission required", "Stop"),
            ("Owner away", "Hold"),
            ("Answer pending", "Wait"),
            ("Approved preview", "Install"),
        ):
            with self.subTest(event=event):
                self.assertEqual(
                    first_action(self.update, {event, "Approved preview"}), action
                )
        self.assertEqual(first_action(self.update, {"New preview"}), "Ask")
        self.assertRegex(
            self.update,
            r"(?s)SHA-256.*--preview --details.*ask once.*before any writes",
        )
        self.assertRegex(
            self.update,
            r"(?s)ask once.*Approved preview.*`python -B install.py install`",
        )
        self.assertRegex(self.update, r"(?s)--rollback.*--apply.*--verify")

    def test_update_documents_both_launcher_previews(self):
        self.assertIn(f"`{BASH_PREVIEW}`", self.update)
        self.assertIn("`./install.ps1 preview`", self.update)

    def test_documented_preview_preserves_legacy_links_edits_and_receipt(self):
        preview = re.search(
            r"`python -B install.py (install --preview --details)`", self.update
        )
        self.assertIsNotNone(preview)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            rules = home / ".codex/AGENTS.md"
            rules.parent.mkdir()
            rules.write_bytes(b"Edited routing rule")
            alias = home / ".claude/CLAUDE.md"
            alias.parent.mkdir()
            alias.hardlink_to(rules)
            files = {}
            for name, prior in (
                ("goblins", b"Release `0.2.2`."),
                ("pr", b"Previous companion"),
            ):
                key = f".agents/skills/{name}/SKILL.md"
                path = home / key
                path.parent.mkdir(parents=True)
                path.write_bytes(prior if name == "goblins" else b"Custom companion")
                files[key] = {
                    "prior": None,
                    "digest": sha256(prior).hexdigest(),
                    "aliases": [key],
                }
            receipt = home / install.RECEIPT
            receipt.write_text(
                json.dumps({"files": files, "folders": []}), encoding="utf-8"
            )
            before = {
                path: path.read_bytes() for path in home.rglob("*") if path.is_file()
            }

            with (
                patch.dict(os.environ, {"PATH": ""}, clear=True),
                patch.object(Path, "home", return_value=home),
                patch.object(sys, "argv", ["install.py", *preview[1].split()]),
                patch.object(install, "ask", side_effect=AssertionError("prompt")),
                patch.object(
                    install, "apply_changes", side_effect=AssertionError("write")
                ),
                redirect_stdout(StringIO()) as output,
            ):
                install.main()

            self.assertIn("Update Goblins", output.getvalue())
            self.assertIn("preserve existing companion", output.getvalue())
            self.assertTrue(alias.samefile(rules))
            self.assertEqual(
                {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}, before
            )
