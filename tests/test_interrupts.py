"""Interrupt installer operations in disposable profiles."""

import builtins
import json
import os
import stat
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
                expected = "Preview only" if "--preview" in arguments else "Verified"
                self.assertIn(expected, output.getvalue())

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

    def test_interrupted_afk_replacement_restores_the_prototype(self):
        original = self.snapshot()
        publish = "rename" if os.name == "nt" else "link"

        def interrupt(path, *args, **kwargs):
            if hits or not matches(path):
                return operation(path, *args, **kwargs)
            hits.append(when)
            if when == "after":
                operation(path, *args, **kwargs)
            raise KeyboardInterrupt

        def is_displaced(path):
            return path.parent.parent == self.afk.parent and path.name == "original"

        for owner, name, matches in (
            (os, "rename", lambda path: path == self.afk),
            (Path, "read_bytes", is_displaced),
            (os, publish, lambda path: path.parent.parent == self.afk.parent),
            (os, "unlink", is_displaced),
            (os, "rmdir", lambda path: path.parent == self.afk.parent),
        ):
            operation = getattr(owner, name)
            for when in ("before", "after"):
                hits = []
                with (
                    self.subTest(name=name, when=when),
                    patch.object(owner, name, interrupt),
                ):
                    self.run_setup(
                        "install", *ESSENTIALS, error="Interrupted.*rolled back"
                    )
                    self.assertEqual(hits, [when])
                    self.assertEqual(self.snapshot(), original)

        self.run_setup("install", *ESSENTIALS)
        self.run_setup(*ESSENTIALS, "--verify")
        self.run_setup("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_afk_publication_and_rollback_leave_editor_replacements_alone(self):
        original = self.snapshot()
        publish = os.rename if os.name == "nt" else os.link
        bundled = (
            install.companions("essentials")["afk"].read_text(encoding="utf-8").encode()
        )
        write = install.write_change

        def save():
            temporary = self.afk.with_suffix(".tmp")
            temporary.write_bytes(content)
            temporary.replace(self.afk)
            saves.append(self.afk.stat())

        def race(source, destination):
            if destination != self.afk or saves:
                return publish(source, destination)
            if when == "before":
                save()
            publish(source, destination)
            if when == "rollback":
                raise KeyboardInterrupt
            save()

        def rollback(path, before, after, linked_file):
            if when == "rollback" and path == self.afk and after == PROTOTYPE:
                save()
            write(path, before, after, linked_file)

        for when in ("before", "after", "rollback"):
            for content in (b"Editor save", bundled):
                saves = []
                self.afk.write_bytes(PROTOTYPE)
                with (
                    self.subTest(when=when, identical=content == bundled),
                    patch.object(os, publish.__name__, race),
                    patch.object(install, "write_change", rollback),
                ):
                    self.run_setup(
                        "install", *ESSENTIALS, error="Could not verify rollback"
                    )
                    self.assertEqual(len(saves), 1)
                    self.assertTrue(os.path.samestat(self.afk.stat(), saves[0]))
                    self.assertEqual(self.snapshot(), original | {self.afk: content})

    def test_conflicting_afk_saves_keep_both_copies_and_report_failed_recovery(self):
        original = self.snapshot()
        rename = os.rename
        displaced = []

        def save_twice(source, destination):
            rename(source, destination)
            if source == self.afk:
                displaced.append(destination)
                destination.write_bytes(b"First edit")
                self.afk.write_bytes(b"Second edit")

        with patch.object(os, "rename", save_twice):
            self.run_setup("install", *ESSENTIALS, error="Could not verify rollback")
        (backup,) = displaced
        original.update(
            {backup.parent: None, backup: b"First edit", self.afk: b"Second edit"}
        )
        self.assertEqual(self.snapshot(), original)

    def test_afk_adoption_refuses_a_new_hardlink_before_reading_it(self):
        original = self.snapshot()
        alias = self.home / "new link"
        rename = os.rename
        read = Path.read_bytes

        def add_link(source, destination):
            if source == self.afk:
                alias.hardlink_to(source)
            return rename(source, destination)

        def guard(path):
            if alias.exists():
                self.assertFalse(path.samefile(alias))
            return read(path)

        with (
            patch.object(os, "rename", add_link),
            patch.object(Path, "read_bytes", guard),
        ):
            self.run_setup("install", *ESSENTIALS, error="Could not verify rollback")
        self.assertTrue(self.afk.samefile(alias))
        self.assertEqual(self.snapshot(), original | {alias: PROTOTYPE})

    def test_interrupted_staging_cleanup_restores_empty_home(self):
        base = self.home
        core = ("--agent", "codex", "--bundle", "core")
        operations = ("rmdir",) if os.name == "nt" else ("unlink", "rmdir")
        for name in (".agents/skills/goblins/SKILL.md", install.RECEIPT):
            for operation in operations:
                for when in ("before", "after"):
                    with self.subTest(name=name, operation=operation, when=when):
                        self.home = base / f"{Path(name).name}-{operation}-{when}"
                        self.home.mkdir()
                        self.interrupt_cleanup(
                            self.home / name, operation, when, "install", *core
                        )
                        self.assertEqual(list(self.home.iterdir()), [])
                        self.run_setup("install", *core, "--preview")
                        self.run_setup("install", *core)
                        self.run_setup(*core, "--verify")
                        self.run_setup("--uninstall", "--apply")
                        self.assertEqual(list(self.home.iterdir()), [])

    def interrupt_cleanup(self, target, operation, when, *arguments):
        remove = getattr(os, operation)
        hits = []

        def interrupt(path, *args, **kwargs):
            if hits or not target.exists():
                return remove(path, *args, **kwargs)
            if operation == "unlink":
                published = target.stat()
                self.assertEqual(published.st_nlink, 2)
                self.assertTrue(os.path.samestat(os.stat(path, **kwargs), published))
            elif Path(path).parent != target.parent:
                return remove(path, *args, **kwargs)
            hits.append(when)
            if when == "after":
                remove(path, *args, **kwargs)
            raise KeyboardInterrupt

        with patch.object(os, operation, interrupt):
            self.run_setup(*arguments, error="Interrupted.*rolled back")
        self.assertEqual(hits, [when])

    def test_interrupted_cleanup_preserves_replaced_staging_entry(self):
        original = self.snapshot()
        remove = os.rmdir
        replacement = None

        def interrupt(path, *args, **kwargs):
            nonlocal replacement
            if replacement is None and self.receipt.exists():
                replacement = Path(path) / install.RECEIPT
                replacement.write_bytes(b"Owner data")
                raise KeyboardInterrupt
            return remove(path, *args, **kwargs)

        with patch.object(os, "rmdir", interrupt):
            self.run_setup("install", *ESSENTIALS, error="Could not verify rollback")
        self.assertIsNotNone(replacement)
        original[replacement.parent] = None
        original[replacement] = b"Owner data"
        self.assertEqual(self.snapshot(), original)

    def test_interrupted_upgrade_restores_managed_files_and_receipt(self):
        original = self.snapshot()
        previous = install.read_package(ROOT)
        previous["SKILL.md"] += b"\nPrevious release\n"
        with patch.object(install, "read_package", return_value=previous):
            self.run_setup("install", "--agent", "codex", "--bundle", "core")
        prior = self.snapshot()
        self.interrupt_cleanup(self.receipt, "rmdir", "before", "update", *ESSENTIALS)
        self.assertEqual(self.snapshot(), prior)
        self.check_adoption("update", original)

    def check_adoption(self, command, original):
        prior = self.snapshot()
        companion = self.home / ".agents/skills/ask-matt/SKILL.md"
        targets = (companion, self.receipt) if command == "install" else (companion,)
        for target in targets:
            for step in ("identity", "write", "before publish", "after publish"):
                for failure in (KeyboardInterrupt, OSError):
                    with self.subTest(target=target, step=step, failure=failure):
                        self.check_new_file_failure(command, target, step, failure)
                        self.assertEqual(self.snapshot(), prior)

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
        self.run_setup(*ESSENTIALS, "--verify")
        records = json.loads(self.receipt.read_bytes())["files"]
        self.assertIn(companion.relative_to(self.home).as_posix(), records)
        key = self.afk.relative_to(self.home).as_posix()
        self.assertEqual(records[key]["prior"].encode(), PROTOTYPE)
        self.run_setup("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def check_new_file_failure(self, command, target, step, failure):
        write = install.write_change
        publish = os.rename if os.name == "nt" else os.link
        opener = builtins if os.name == "posix" and target == self.receipt else Path
        open_file = opener.open
        fstat = os.fstat
        hits = []

        def fail():
            hits.append(step)
            raise failure("Simulated write failure")

        def interrupt_identity(descriptor):
            info = fstat(descriptor)
            if stat.S_ISREG(info.st_mode):
                self.assertFalse(target.exists())
                fail()
            return info

        def partial_open(path, mode, *args, **kwargs):
            file = open_file(path, mode, *args, **kwargs)
            if mode == "xb":
                original_write = file.write

                def partial_write(data):
                    original_write(data[:2])
                    file.flush()
                    self.assertFalse(target.exists())
                    fail()

                file.write = partial_write
            return file

        def interrupt_publish(source, destination):
            self.assertEqual(destination, target)
            self.assertFalse(target.exists())
            self.assertEqual(source.read_bytes(), expected)
            if step == "before publish":
                fail()
            publish(source, destination)
            self.assertEqual(target.read_bytes(), expected)
            fail()

        def interrupt(path, before, after, linked_file):
            nonlocal expected
            if path != target or before is not None:
                return write(path, before, after, linked_file)
            expected = after
            if step == "identity":
                fault = patch.object(os, "fstat", interrupt_identity)
            elif step == "write":
                fault = patch.object(opener, "open", partial_open)
            else:
                fault = patch.object(os, publish.__name__, interrupt_publish)
            with fault:
                write(path, before, after, linked_file)

        expected = None
        message = "Interrupted.*rolled back"
        if failure is OSError:
            message = (
                "setup receipt.*rolled back"
                if target == self.receipt
                else "Simulated write failure"
            )
        with patch.object(install, "write_change", interrupt):
            self.run_setup(command, *ESSENTIALS, error=message)
        self.assertEqual(hits, [step])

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
                    hits.append(path.name)
                    if path.name == edited.name:
                        edited.write_bytes(b"Later edit")
                    raise KeyboardInterrupt

                file.write = interrupt
            return file

        for path, aliases, message in (
            (self.home / "new", (), "Interrupted"),
            (self.rules, (self.rules, self.alias), "Interrupted"),
            (edited, (), "Could not verify rollback"),
        ):
            hits = []
            plan = {path: (original.get(path), b"Replacement")}
            with self.subTest(path=path), patch.object(Path, "open", interrupt_open):
                with self.assertRaisesRegex(install.SetupFailure, message):
                    install.apply_changes(self.home, plan, aliases=aliases)
                self.assertEqual(hits, [path.name])
                if path == edited:
                    original[path] = b"Later edit"
                self.assertEqual(self.snapshot(), original)

    def test_rollback_preserves_concurrent_creations_even_with_identical_bytes(self):
        path = self.home / "new"
        planned = b"Replacement"
        publish = os.rename if os.name == "nt" else os.link
        read = Path.read_bytes

        def change():
            if phase in ("replace", "replace during rollback"):
                path.unlink()
            path.write_bytes(content)
            changes.append(phase)

        def change_after_read(file):
            data = read(file)
            if file == path and "rollback" in phase and not changes:
                change()
            return data

        def race(source, destination):
            if phase == "before publish":
                change()
                return publish(source, destination)
            publish(source, destination)
            if phase in ("replace", "edit"):
                change()
            raise KeyboardInterrupt

        original = self.snapshot()
        for phase, content in (
            ("before publish", b""),
            ("before publish", planned),
            ("replace", b""),
            ("replace", planned),
            ("edit", b""),
            ("edit", b"Later edit"),
            ("replace during rollback", planned),
            ("edit during rollback", b"Later edit"),
        ):
            changes = []
            with (
                self.subTest(phase=phase, content=content),
                patch.object(os, publish.__name__, race),
                patch.object(Path, "read_bytes", change_after_read),
            ):
                with self.assertRaisesRegex(
                    install.SetupFailure, "Could not verify rollback"
                ):
                    install.apply_changes(self.home, {path: (None, planned)})
                self.assertEqual(changes, [phase])
                self.assertEqual(self.snapshot(), original | {path: content})
                path.unlink()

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
