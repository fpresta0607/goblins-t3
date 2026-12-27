"""Exercise the flat Goblins references with disposable releases and homes."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release

REFERENCES = (
    "setup.md",
    "placement.md",
    "inbox.md",
    "schedules.md",
    "fallback.md",
    "shipping.md",
    *install.TRIGGER_FILES,
    "review.md",
)
BOTH = ("--agent", "codex", "claude-code", "--bundle", "core")


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "empty home"
        self.home.mkdir()
        with ZipFile(release.build(self.base)) as archive:
            archive.extractall(self.base)
        self.package = self.base / release.NAME
        self.core = self.package / "goblins"
        self.folders = [
            self.home / provider / "skills/goblins"
            for provider in (".agents", ".claude")
        ]

    def run_install(self, *arguments, success=True):
        environment = (
            {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {}
        )
        environment.update(
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            PATH="",
            TMP=str(self.base),
            TEMP=str(self.base),
            TMPDIR=str(self.base),
        )
        result = subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *arguments],
            cwd=self.package,
            env=environment,
            input="",
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if not success:
            self.assertIn("Setup stopped:", result.stderr)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_verify_checks_installed_references_and_template_only(self):
        self.run_install(*BOTH, "--apply")
        for name in (".codex/AGENTS.md", ".claude/CLAUDE.md"):
            rules = self.home / name
            self.assertFalse(rules.exists())
            rules.parent.mkdir(exist_ok=True)
            rules.write_bytes(b"- In T3 Code, use my own Goblins rule.\n")
        original = self.snapshot()
        self.run_install(*BOTH, "--verify")
        self.assertEqual(self.snapshot(), original)
        for folder in self.folders:
            for target, replacement in (
                (folder / "SKILL.md", b"Earlier release without the linked references"),
                (folder / "inbox.md", None),
                (folder / "routing.txt", b"Edited routing template"),
            ):
                with self.subTest(provider=folder.parent.parent.name, file=target.name):
                    if replacement is None:
                        target.unlink()
                    else:
                        target.write_bytes(replacement)
                    changed = self.snapshot()
                    self.run_install(*BOTH, "--verify", success=False)
                    self.assertEqual(self.snapshot(), changed)
                    target.write_bytes(original[target])
        self.run_install(*BOTH, "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_partial_packages_cannot_pass_as_previous_releases(self):
        previous = self.base / "previous"
        folder = shutil.copytree(self.core, previous / "goblins")
        for name in REFERENCES:
            with self.subTest(removed=name):
                (folder / name).unlink()
                self.run_install(
                    *BOTH, "--previous", previous, "--apply", success=False
                )
                self.assertEqual(list(self.home.iterdir()), [])
        for name in ("icon.png", "status.html"):
            (folder / name).unlink()
        with self.assertRaises(ValueError):
            install.read_package(previous, allow_legacy=True)

    def test_missing_invalid_or_unlinked_references_block_the_whole_install(self):
        skill = self.core / "SKILL.md"
        original = skill.read_bytes()
        for name in REFERENCES:
            path = self.core / name
            content = path.read_bytes()
            with self.subTest(missing=name):
                path.unlink()
                self.run_install(*BOTH, "--apply", success=False)
                path.write_bytes(content)
            with self.subTest(unlinked=name):
                skill.write_bytes(
                    original.replace(f"]({name})".encode(), f"](other/{name})".encode())
                )
                self.run_install(*BOTH, "--apply", success=False)
                skill.write_bytes(original)
        for invalid in (b"", b"\xff", b"Plain text", b"# Title\n\n", b"# Title\nA\0B"):
            with self.subTest(invalid=invalid):
                (self.core / "setup.md").write_bytes(invalid)
                self.run_install(*BOTH, "--apply", success=False)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_upgrade_repeat_and_rollback_preserve_unmanaged_files(self):
        previous = self.base / "previous"
        folder = previous / "goblins"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_bytes(
            b"---\nname: goblins\ndescription: Earlier release\n---\nEarlier core\n"
        )
        shutil.copyfile(self.core / "routing.txt", folder / "routing.txt")
        for has_assets in (False, True):
            with self.subTest(has_assets=has_assets):
                if has_assets:
                    for name in ("icon.png", "status.html"):
                        shutil.copyfile(self.core / name, folder / name)
                for target in self.folders:
                    shutil.copytree(folder, target, dirs_exist_ok=True)
                existing = self.folders[0] / "setup.md"
                shutil.copyfile(self.core / existing.name, existing)
                original = self.snapshot()
                self.run_install(*BOTH, "--previous", previous, "--apply")
                self.run_install(*BOTH, "--verify")
                installed = self.snapshot()
                for target in self.folders:
                    for name in REFERENCES:
                        self.assertEqual(
                            installed[target / name], (self.core / name).read_bytes()
                        )
                self.run_install("update", *BOTH)
                self.assertEqual(self.snapshot(), installed)
                existing.write_bytes(b"Personal setup")
                edited = self.snapshot()
                self.run_install(
                    *BOTH, "--rollback", self.package, "--apply", success=False
                )
                self.assertEqual(self.snapshot(), edited)
                existing.write_bytes(original[existing])
                self.run_install(*BOTH, "--rollback", previous, "--apply")
                self.run_install(*BOTH, "--rollback", previous, "--verify")
                self.run_install(
                    *BOTH, "--rollback", self.package, "--apply", success=False
                )
                restored = self.snapshot()
                del restored[self.home / install.RECEIPT]
                self.assertEqual(restored, original)
                self.run_install("update", *BOTH)
                self.assertEqual(self.snapshot(), installed)
                self.run_install("--uninstall", "--apply")
                self.assertEqual(self.snapshot(), original)

    def test_missing_or_edited_managed_reference_preserves_all_files_and_receipt(self):
        previous = self.base / "previous"
        shutil.copytree(self.core, previous / "goblins")
        path = self.folders[1] / "schedules.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"Personal schedules")
        self.run_install(*BOTH, "--apply", success=False)
        self.assertEqual(self.snapshot(), {path: b"Personal schedules"})
        prior = b"# Schedules\r\n\r\nCheck the earlier briefing.\r\n"
        (previous / "goblins" / path.name).write_bytes(prior)
        path.write_bytes(prior)
        self.run_install(*BOTH, "--previous", previous, "--apply")
        installed = path.read_bytes()
        for change in (None, prior, installed + b"Local edit\n"):
            with self.subTest(change=change):
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                snapshot = self.snapshot()
                self.run_install(*BOTH, "--verify", success=False)
                self.run_install("update", *BOTH, success=False)
                self.run_install(
                    *BOTH, "--rollback", previous, "--apply", success=False
                )
                if change is not None:
                    self.run_install("--uninstall", "--apply", success=False)
                self.assertEqual(self.snapshot(), snapshot)
        path.write_bytes(installed)
        self.run_install("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {path: prior})
        self.run_install(*BOTH, "--previous", previous, "--apply")
        path.unlink()
        personal = path.with_name("personal.md")
        personal.write_bytes(b"Personal notes\r\n")
        self.run_install("--uninstall", "--apply")
        # Somebody deleted this file, so the one of the older release stays away on purpose.
        self.assertEqual(self.snapshot(), {personal: b"Personal notes\r\n"})
