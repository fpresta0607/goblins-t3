"""Install, update, roll back and remove the shipping files in disposable homes."""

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

FLOW = "workflows/goblins-ship.ts"
SHIPPING = ("shipping.md", FLOW)
# The files that arrived in the same release.
TRIGGERS = install.TRIGGER_FILES
BOTH = ("--agent", "codex", "claude-code", "--bundle", "core")


class ShippingPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        with ZipFile(release.build(self.base)) as archive:
            archive.extractall(self.base)
        self.package = self.base / release.NAME
        self.folders = [
            self.home / provider / "skills/goblins"
            for provider in (".agents", ".claude")
        ]

    def run_install(self, *arguments, source=None, success=True):
        environment = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        if os.name == "nt":
            environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        result = subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *arguments],
            cwd=source or self.package,
            env={**environment, "PATH": ""},
            input="",
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def snapshot(self):
        return {
            path.relative_to(self.home): path.is_file() and path.read_bytes()
            for path in self.home.rglob("*")
        }

    def make_previous(self, version="0.3.1"):
        previous = shutil.copytree(self.package, self.base / "previous")
        core = previous / "goblins"
        shutil.rmtree(core / "workflows")
        for name in ("shipping.md", *TRIGGERS):
            (core / name).unlink()
        skill = core / "SKILL.md"
        kept = [
            line
            for line in skill.read_bytes().splitlines(keepends=True)
            if not any(name.encode() in line for name in (*SHIPPING, *TRIGGERS))
        ]
        current = release.NAME.removeprefix("goblins-").encode()
        skill.write_bytes(b"".join(kept).replace(current, version.encode()))
        return previous

    def use_older_installer(self, previous):
        path = previous / "install.py"
        text = path.read_text(encoding="utf-8")
        line = 'SHIPPING_FILES = ("shipping.md", "workflows/goblins-ship.ts")'
        self.assertEqual(text.count(line), 1)
        text = text.replace(line, "SHIPPING_FILES = ()")
        line = f"TRIGGER_FILES = {TRIGGERS}".replace("'", '"')
        self.assertEqual(text.count(line), 1)
        path.write_text(text.replace(line, "TRIGGER_FILES = ()"), encoding="utf-8")

    def test_release_and_fresh_install_carry_both_files(self):
        self.run_install(*BOTH, "--apply")
        self.run_install(*BOTH, "--verify")
        for name in SHIPPING:
            source = (ROOT / "goblins" / name).read_text(encoding="utf-8").encode()
            self.assertEqual((self.package / "goblins" / name).read_bytes(), source)
            for folder in self.folders:
                self.assertEqual((folder / name).read_bytes(), source)

    def test_removal_leaves_no_file_or_folder(self):
        self.run_install(*BOTH, "--apply")
        self.run_install("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {})

    def test_update_adds_them_and_rollback_takes_them_out_again(self):
        for version in ("0.2.5", "0.3.1"):
            with self.subTest(version=version):
                previous = self.make_previous(version)
                self.use_older_installer(previous)
                self.run_install(*BOTH, "--apply", source=previous)
                old = self.snapshot()
                self.run_install("install")
                for folder in self.folders:
                    self.assertTrue((folder / FLOW).is_file())
                self.run_install(*BOTH, "--rollback", previous, "--apply")
                self.assertEqual(self.snapshot(), old)
                self.run_install("--uninstall", "--apply")
                shutil.rmtree(previous)

    def test_incomplete_packages_install_nothing(self):
        for name in SHIPPING:
            path = self.package / "goblins" / name
            content = path.read_bytes()
            for broken in (None, b" \n"):
                with self.subTest(name=name, broken=broken):
                    if broken is None:
                        path.unlink()
                    else:
                        path.write_bytes(broken)
                    self.run_install(*BOTH, "--apply", success=False)
                    self.assertEqual(self.snapshot(), {})
                    path.write_bytes(content)

    def test_unknown_files_beside_the_flow_are_refused(self):
        (self.package / "goblins/workflows/other.ts").write_bytes(b"other\n")
        result = self.run_install(*BOTH, "--apply", success=False)
        self.assertIn("Expected only", result.stderr)

    def test_an_edited_or_missing_flow_is_never_overwritten(self):
        self.run_install(*BOTH, "--apply")
        path = self.folders[0] / FLOW
        original = path.read_bytes()
        for change in (None, original + b"// mine\n"):
            with self.subTest(change=change):
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                before = self.snapshot()
                self.run_install("update", success=False)
                self.run_install("--uninstall", "--apply", success=False)
                self.assertEqual(self.snapshot(), before)

    def test_one_provider_is_installed_without_the_other(self):
        self.run_install("--agent", "codex", "--bundle", "core", "--apply")
        self.assertTrue((self.folders[0] / FLOW).is_file())
        self.assertFalse(self.folders[1].exists())

    def test_core_files_name_both(self):
        self.assertLessEqual(set(SHIPPING), set(install.CORE_FILES))


if __name__ == "__main__":
    unittest.main()
