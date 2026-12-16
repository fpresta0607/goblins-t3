"""Interrupt installer operations in disposable profiles without sending signals."""

import json
import os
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

PROTOTYPE = b"---\r\nname: afk\r\ndescription: Synthetic draft\r\n---\r\nDraft.\r\n"
ESSENTIALS = ("--agent", "codex", "--bundle", "essentials")


class InterruptTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.receipt = self.home / install.RECEIPT
        self.afk = self.home / ".agents/skills/afk/SKILL.md"
        self.afk.parent.mkdir(parents=True)
        self.afk.write_bytes(PROTOTYPE)
        self.rules = self.home / ".agents/AGENTS.md"
        self.rules.write_bytes(b"Local preferences\r\n")
        self.alias = self.home / "other"
        self.alias.hardlink_to(self.rules)
        self.identity = self.rules.stat()

    def run_setup(self, *arguments, error=None):
        with (
            patch.object(Path, "home", return_value=self.home),
            patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "", "PATH": ""}),
            patch.object(sys, "argv", ["install.py", *arguments]),
            patch.object(
                install, "AFK_PROTOTYPE_SHA256", sha256(PROTOTYPE).hexdigest()
            ),
            patch.object(install, "ask", return_value="yes"),
            redirect_stdout(StringIO()) as output,
        ):
            if error:
                with self.assertRaisesRegex(SystemExit, error):
                    install.main()
                self.assertNotIn("Verified", output.getvalue())
            else:
                install.main()
                self.assertIn("Verified", output.getvalue())

    def snapshot(self):
        self.assertTrue(self.rules.samefile(self.alias))
        self.assertTrue(os.path.samestat(self.rules.stat(), self.identity))
        self.assertEqual(self.rules.stat().st_nlink, 2)
        return {
            path: path.read_bytes() if path.is_file() else None
            for path in self.home.rglob("*")
        }

    def test_interrupted_install_restores_prototype_and_removes_new_files(self):
        self.check_adoption("install", self.snapshot())

    def test_interrupted_upgrade_restores_managed_files_and_receipt(self):
        original = self.snapshot()
        previous = install.read_package(ROOT)
        previous["SKILL.md"] += b"\nPrevious release\n"
        with patch.object(install, "read_package", return_value=previous):
            self.run_setup("install", "--agent", "codex", "--bundle", "core")
        self.check_adoption("update", original)

    def check_adoption(self, command, original):
        prior = self.snapshot()
        write = install.write_change
        read = Path.read_bytes

        def interrupt_write(path, before, after, linked_file):
            nonlocal is_verifying
            if phase == "next companion" and path.parent.name == "ask-matt":
                self.assertNotEqual(read(self.afk), PROTOTYPE)
                raise KeyboardInterrupt
            write(path, before, after, linked_file)
            if path == self.receipt and after != prior.get(path):
                if phase == "receipt write":
                    raise KeyboardInterrupt
                is_verifying = True

        def interrupt_read(path):
            nonlocal is_verifying
            content = read(path)
            if is_verifying and path == phase:
                is_verifying = False
                raise KeyboardInterrupt
            return content

        for phase in ("next companion", "receipt write", self.afk, self.receipt):
            is_verifying = False
            with (
                self.subTest(phase=phase),
                patch.object(install, "write_change", interrupt_write),
                patch.object(Path, "read_bytes", interrupt_read),
            ):
                self.run_setup(command, *ESSENTIALS, error="Interrupted.*rolled back")
                self.assertEqual(self.snapshot(), prior)

        self.run_setup(command, *ESSENTIALS)
        records = json.loads(self.receipt.read_bytes())["files"]
        key = self.afk.relative_to(self.home).as_posix()
        self.assertEqual(records[key]["prior"].encode(), PROTOTYPE)
        self.run_setup("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_partial_writes_preserve_hardlinks_and_unrelated_edits(self):
        original = self.snapshot()
        open_file = Path.open
        edited = self.home / "edited"

        def interrupt_open(path, mode="r", *args, **kwargs):
            file = open_file(path, mode, *args, **kwargs)
            if mode in ("xb", "r+b"):
                write = file.write

                def interrupt(data):
                    file.write = write
                    write(data[:2])
                    if path == edited:
                        file.close()
                        path.write_bytes(b"Later edit")
                    raise KeyboardInterrupt

                file.write = interrupt
            return file

        for path, aliases, message in (
            (self.home / "new", (), "Interrupted"),
            (self.rules, (self.rules, self.alias), "Interrupted"),
            (edited, (), "Could not verify rollback"),
        ):
            plan = {path: (original.get(path), b"Replacement")}
            with self.subTest(path=path), patch.object(Path, "open", interrupt_open):
                with self.assertRaisesRegex(install.SetupFailure, message):
                    install.apply_changes(self.home, plan, aliases=aliases)
                if path == edited:
                    original[path] = b"Later edit"
                self.assertEqual(self.snapshot(), original)

    def test_receipt_error_reports_whether_rollback_finished(self):
        original = self.snapshot()
        write = install.write_change

        def fail_receipt(path, before, after, linked_file):
            if path == self.receipt:
                raise OSError("Receipt unavailable")
            write(path, before, after, linked_file)
            if is_interrupted and path == self.afk and after == PROTOTYPE:
                raise KeyboardInterrupt

        for is_interrupted, message in (
            (False, "setup receipt.*rolled back"),
            (True, "Could not verify rollback"),
        ):
            with (
                self.subTest(is_interrupted=is_interrupted),
                patch.object(install, "write_change", fail_receipt),
            ):
                self.run_setup("install", *ESSENTIALS, error=message)
                self.assertEqual(self.snapshot(), original)

    def test_interrupted_cleanup_after_receipt_removal_never_reports_success(self):
        for step, failure, message in (
            ("remove_folders", KeyboardInterrupt(), "Interrupted.*Check files"),
            (
                "remove_legacy_rule",
                install.SetupFailure("Interrupted"),
                "receipt.*Interrupted",
            ),
        ):
            with (
                self.subTest(step=step),
                patch.object(install, step, side_effect=failure),
            ):
                self.receipt.write_bytes(
                    b'{"files":{".codex/AGENTS.md":{}},"folders":[]}'
                )
                self.run_setup("--uninstall", "--apply", error=message)
                self.assertFalse(self.receipt.exists())
