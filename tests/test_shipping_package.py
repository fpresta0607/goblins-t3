"""Install, update, roll back and remove the shipping files in disposable homes."""

import json
import os
import re
import shlex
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
REVIEW = "review.md"
VERSION = release.NAME.removeprefix("goblins-")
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

    def run_install(self, *arguments, source=None, success=True, code=1):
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
        self.assertEqual(result.returncode, 0 if success else code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def snapshot(self):
        return {
            path.relative_to(self.home): path.is_file() and path.read_bytes()
            for path in self.home.rglob("*")
        }

    def make_previous(self, version="0.3.1", later=(*SHIPPING, *TRIGGERS, REVIEW)):
        previous = shutil.copytree(self.package, self.base / "previous")
        core = previous / "goblins"
        for name in later:
            (core / name).unlink()
        if FLOW in later:
            (core / "workflows").rmdir()
        skill = core / "SKILL.md"
        kept = [
            line
            for line in skill.read_bytes().splitlines(keepends=True)
            if not any(name.encode() in line for name in later)
        ]
        current = release.NAME.removeprefix("goblins-").encode()
        skill.write_bytes(b"".join(kept).replace(current, version.encode()))
        return previous

    def use_older_installer(self, previous, groups=("SHIPPING", "TRIGGER", "REVIEW")):
        path = previous / "install.py"
        text = path.read_text(encoding="utf-8")
        for group in groups:
            text, count = re.subn(
                rf"(?m)^{group}_FILES = .*$", f"{group}_FILES = ()", text
            )
            self.assertEqual(count, 1)
        path.write_text(text, encoding="utf-8")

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

    def test_update_adds_the_review_rules_and_rollback_takes_them_out_again(self):
        for version in ("0.4.0", "0.7.0"):
            with self.subTest(version=version):
                previous = self.make_previous(version, (REVIEW,))
                self.use_older_installer(previous, ("REVIEW",))
                self.run_install(*BOTH, "--apply", source=previous)
                old = self.snapshot()
                self.run_install("install")
                for folder in self.folders:
                    self.assertEqual(
                        (folder / REVIEW).read_bytes(),
                        (self.package / "goblins" / REVIEW).read_bytes(),
                    )
                self.run_install(*BOTH, "--rollback", previous, "--apply")
                self.assertEqual(self.snapshot(), old)
                self.run_install("--uninstall", "--apply")
                shutil.rmtree(previous)

    def make_older(self, version="0.7.0"):
        older = self.make_previous(version, (REVIEW,))
        self.use_older_installer(older, ("REVIEW",))
        return older

    def link_directory(self, alias, target):
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(alias))
        else:
            alias.symlink_to(target, target_is_directory=True)

    def read_way_back(self, result, older="0.7.0"):
        """Check that both versions are named, and return the options to copy."""
        self.assertIn(
            f"Goblins {VERSION} is installed, newer than the {older} of this installer.",
            result.stderr,
        )
        [command] = re.findall(
            rf"in the folder of Goblins {VERSION}: python -B install\.py (.+)\n",
            result.stderr,
        )
        options = shlex.split(command.replace("\\", "/"))
        self.assertEqual([options[0], *options[2:]], ["--rollback", "--apply"])
        return options

    def test_an_older_installer_names_both_versions_for_every_action(self):
        older = self.make_older()
        self.run_install(*BOTH, "--apply")
        before = self.snapshot()
        for action in (
            ("install",),
            ("update",),
            ("update", "--preview"),
            BOTH,
            (*BOTH, "--apply"),
            (*BOTH, "--verify"),
            ("--uninstall",),
            ("--uninstall", "--apply"),
        ):
            with self.subTest(action=action):
                self.read_way_back(
                    self.run_install(*action, source=older, success=False)
                )
                self.assertEqual(self.snapshot(), before)

    def test_the_way_back_to_the_older_installer_works_as_it_is_written(self):
        older = self.make_older()
        for agents in (("codex",), ("claude-code",), ("codex", "claude-code")):
            for bundle in ("core", "essentials", "all"):
                with self.subTest(agents=agents, bundle=bundle):
                    flags = ("--agent", *agents, "--bundle", bundle)
                    self.run_install(*flags, "--apply", source=older)
                    old = self.snapshot()
                    self.run_install("update")
                    options = self.read_way_back(
                        self.run_install("update", source=older, success=False)
                    )
                    self.assertEqual(options[1], older.as_posix())
                    self.run_install(*options)
                    self.assertEqual(self.snapshot(), old)
                    self.run_install(*flags, "--verify", source=older)
                    self.run_install("--uninstall", "--apply")

    def test_the_way_back_works_when_it_is_copied_into_a_shell(self):
        environment = {
            **os.environ,
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        }
        environment.pop("CLAUDE_CONFIG_DIR", None)
        # The guide names python3 for systems without a plain python.
        python = "python3"
        cases = (("bash", "O'Brien"), ("bash", "older-$HOME`s"))
        if os.name == "nt":
            python = "python"
            powershell = "powershell -NoProfile -Command -"
            cases = (
                ("cmd /d /q", "older release"),
                ("cmd /d /q", "older-$HOME`s"),
                (powershell, "O'Brien"),
                (powershell, "older-$HOME`s"),
            )
        older = self.make_older()
        for shell, name in cases:
            with self.subTest(shell=shell, name=name):
                older = older.rename(self.base / name)
                self.run_install(*BOTH, "--apply", source=older)
                self.run_install("update")
                result = self.run_install("update", source=older, success=False)
                commands = re.findall(r": python( -B .+)\n", result.stderr)
                command = commands[-1 if shell.startswith("cmd") else 0]
                subprocess.run(
                    shell.split(),
                    cwd=self.package,
                    env=environment,
                    input=f"{python}{command}\n",
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.run_install(*BOTH, "--verify", source=older)
                self.run_install("--uninstall", "--apply", source=older)

    def test_the_newer_version_is_named_before_any_doubt_about_the_receipt(self):
        older = self.make_older()
        self.run_install(*BOTH, "--apply")
        receipt = self.home / install.RECEIPT
        saved = json.loads(receipt.read_bytes())
        key = ".agents/skills/goblins/SKILL.md"
        entry = {**saved["files"][key], "later": True}
        for name, content in {
            "field": json.dumps({**saved, "later": []}),
            "entry": json.dumps({**saved, "files": {**saved["files"], key: entry}}),
            "folder": json.dumps({**saved, "folders": [*saved["folders"], "later"]}),
            "encoding": json.dumps(saved).encode("utf-16"),
        }.items():
            with self.subTest(name=name):
                receipt.write_bytes(
                    content if isinstance(content, bytes) else content.encode()
                )
                before = self.snapshot()
                for action in (("update",), ("--uninstall", "--apply")):
                    self.read_way_back(
                        self.run_install(*action, source=older, success=False)
                    )
                self.assertEqual(self.snapshot(), before)

    def test_a_damaged_receipt_hides_no_newer_copy_and_promises_no_way_back(self):
        older = self.make_older()
        for agent, bundle in (("codex", "all"), ("claude-code", "core")):
            self.run_install(
                "--agent", agent, "--bundle", bundle, "--apply", source=older
            )
        self.run_install("update", "--agent", "claude-code")
        receipt = self.home / install.RECEIPT
        saved = receipt.read_text(encoding="utf-8")
        cut = saved[: saved.index(".claude/skills/goblins/")]
        self.assertIn(".agents/skills/goblins/", cut)
        state = json.loads(saved)
        flow = f".claude/skills/goblins/{FLOW}"
        of_codex = {
            key: entry
            for key, entry in state["files"].items()
            if key.startswith(".agents/")
        }
        for name, content in {
            "names only the older agent": cut,
            "cut at the end": saved.rstrip()[:-1],
            "empty": "",
            "no object": "[]",
            "no files": json.dumps({"folders": []}),
            "files are no object": json.dumps({"files": [], "folders": []}),
            "no text": b"\xff\xfe{}",
            "folders are a text": json.dumps({**state, "folders": "bad"}),
            "folders are an object": json.dumps({**state, "folders": {}}),
            "folder without its files": json.dumps(
                {**state, "files": of_codex}, indent=2
            ),
            "folder with one other file": json.dumps(
                {
                    **state,
                    "files": {
                        **of_codex,
                        flow: state["files"][flow],
                    },
                }
            ),
        }.items():
            with self.subTest(name=name):
                receipt.write_bytes(
                    content if isinstance(content, bytes) else content.encode()
                )
                before = self.snapshot()
                for action in (
                    ("update",),
                    ("update", "--agent", "codex"),
                    (*BOTH, "--verify"),
                    ("--uninstall", "--apply"),
                ):
                    result = self.run_install(*action, source=older, success=False)
                    self.assertIn(
                        f"Goblins {VERSION} is installed, newer than the 0.7.0 of this"
                        " installer.",
                        result.stderr,
                    )
                    self.assertNotIn("--rollback", result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_a_newer_copy_the_record_does_not_know_is_left_alone(self):
        older = self.make_older()
        self.run_install(
            "--agent", "codex", "--bundle", "core", "--apply", source=older
        )
        shutil.copytree(self.package / "goblins", self.folders[1])
        before = self.snapshot()
        result = self.run_install("update", source=older)
        self.assertNotIn("newer", result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_only_a_newer_version_is_called_newer(self):
        self.run_install(*BOTH, "--apply")
        receipt = self.home / install.RECEIPT
        receipt.write_text("[]", encoding="utf-8")
        skill = self.folders[0] / "SKILL.md"
        current = skill.read_bytes()
        (self.folders[1] / "SKILL.md").unlink()
        for name, version in (
            ("equal", VERSION),
            ("older", "0.2.10"),
            ("unreadable", "next"),
        ):
            with self.subTest(name=name):
                skill.write_bytes(current.replace(VERSION.encode(), version.encode()))
                before = self.snapshot()
                result = self.run_install("update", success=False)
                self.assertIn("Unexpected setup receipt.", result.stderr)
                self.assertNotIn("newer", result.stderr)
                self.assertEqual(self.snapshot(), before)
        skill.write_bytes(current.replace(VERSION.encode(), b"0.10.0"))
        self.assertIn(
            f"Goblins 0.10.0 is installed, newer than the {VERSION} of this installer.",
            self.run_install("update", success=False).stderr,
        )

    def install_older(self, codex="core", claude="core"):
        older = self.make_older()
        for agent, bundle in (("codex", codex), ("claude-code", claude)):
            self.run_install(
                "--agent", agent, "--bundle", bundle, "--apply", source=older
            )
        return older

    def change_receipt(self, change):
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        change(state)
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())

    def check_way_back(self, older, old, action=("update",)):
        self.run_install(
            *self.read_way_back(self.run_install(*action, source=older, success=False))
        )
        self.assertEqual(self.snapshot(), old)

    def test_the_way_back_leaves_an_agent_at_the_older_version_as_it_is(self):
        older = self.install_older(codex="essentials")
        # With the bundle of the other agent the way back would stop here.
        (self.home / ".claude/skills/pr/SKILL.md").mkdir(parents=True)
        old = self.snapshot()
        for action in (("update",), ("update", "--agent", "codex")):
            with self.subTest(action=action):
                self.run_install("update", "--agent", "claude-code")
                self.check_way_back(older, old, action)

    def test_the_way_back_leaves_an_agent_alone_that_is_older_than_its_goal(self):
        goal = self.make_previous("0.7.9", ()).rename(self.base / "goal")
        older = self.make_older()
        for agent, source in (("codex", older), ("claude-code", goal)):
            self.run_install(
                "--agent", agent, "--bundle", "core", "--apply", source=source
            )
        old = self.snapshot()
        self.run_install("update", "--agent", "claude-code")
        options = self.read_way_back(
            self.run_install("update", source=goal, success=False), "0.7.9"
        )
        self.run_install(*options)
        self.assertEqual(self.snapshot(), old)
        self.run_install(*options[:-1], "--verify")

    def test_the_way_back_gives_two_agents_their_own_bundles(self):
        older = self.install_older(codex="all")
        old = self.snapshot()
        self.run_install("update")
        self.check_way_back(older, old)

    def test_the_way_back_works_for_a_shared_installation(self):
        older = self.make_older()
        for provider in (".agents", ".claude"):
            (self.home / provider).mkdir()
        (self.home / ".agents/skills").mkdir()
        self.link_directory(self.home / ".claude/skills", self.home / ".agents/skills")
        self.run_install(*BOTH, "--apply", source=older)
        old = self.snapshot()
        self.run_install("update")
        self.check_way_back(older, old)
        self.run_install(*BOTH, "--verify", source=older)

    def test_the_way_back_works_with_different_bundles_and_one_shared_companion(self):
        older = self.install_older(codex="all", claude="essentials")
        key, other = ".agents/skills/pr/SKILL.md", ".claude/skills/pr/SKILL.md"

        def share(state):
            del state["files"][other]
            state["files"][key]["aliases"] = [key, other]
            shared = {
                parent.as_posix() for name in (key, other) for parent in Path(name).parents
            }
            state["folders"] = [name for name in state["folders"] if name not in shared]

        self.change_receipt(share)
        shutil.rmtree(self.home / ".claude/skills/pr")
        self.link_directory(
            self.home / ".claude/skills/pr", self.home / ".agents/skills/pr"
        )
        old = self.snapshot()
        self.run_install("update")
        self.check_way_back(older, old)

    def test_an_earlier_text_that_reads_like_a_path_changes_no_way_back(self):
        older = self.make_older()
        core = ("--agent", "claude-code", "--bundle", "core")
        self.run_install(*core, "--apply", source=older)
        self.change_receipt(
            lambda state: state["files"][".claude/skills/goblins/SKILL.md"].update(
                prior=".claude/skills/pr/SKILL.md"
            )
        )
        (self.home / ".claude/skills/pr/SKILL.md").mkdir(parents=True)
        old = self.snapshot()
        self.run_install("update")
        self.check_way_back(older, old)

    def test_a_rollback_by_the_record_shows_applies_and_verifies_the_same(self):
        older = self.install_older(codex="essentials")
        self.run_install("update")
        # One companion is the owner's own by now and one is gone.
        (self.folders[0].parent / "pr/SKILL.md").unlink()

        def forget(state):
            del state["files"][".agents/skills/retro/SKILL.md"]
            state["folders"].remove(".agents/skills/retro")

        self.change_receipt(forget)
        (self.folders[0].parent / "retro/SKILL.md").write_text("Mine.\n")
        before = self.snapshot()
        shown = self.run_install("--rollback", older).stdout
        self.assertIn("goblins", shown)
        self.assertNotIn("create", shown)
        self.run_install("--rollback", older, "--verify", success=False)
        self.assertEqual(self.snapshot(), before)
        self.run_install("--rollback", older, "--apply")
        after = self.snapshot()
        self.run_install("--rollback", older, "--verify")
        self.assertEqual(self.snapshot(), after)
        self.assertIn(b"0.7.0", (self.folders[0] / "SKILL.md").read_bytes())
        self.assertFalse((self.folders[0].parent / "pr/SKILL.md").exists())

    def test_a_wrong_rollback_says_what_is_possible(self):
        older = self.make_older()
        self.run_install(*BOTH, "--apply")
        before = self.snapshot()
        for options in (
            ("update", "--rollback", older),
            ("--uninstall", "--rollback", older),
            ("--rollback", older, "--bundle", "core", "--apply"),
            ("--rollback", older, "--with", "goblins-design", "--apply"),
        ):
            with self.subTest(options=options):
                self.assertIn(
                    "Use --rollback alone for everything recorded, or with --agent and"
                    " the original bundle.",
                    self.run_install(*options, success=False, code=2).stderr,
                )
        self.assertEqual(self.snapshot(), before)

    def test_a_rollback_to_a_release_newer_than_every_copy_says_so(self):
        goal = self.make_previous("0.7.9", ()).rename(self.base / "goal")
        self.run_install(*BOTH, "--apply", source=self.make_older())
        before = self.snapshot()
        for mode in ((), ("--verify",), ("--apply",)):
            with self.subTest(mode=mode):
                self.assertIn(
                    "Every recorded copy is older than Goblins 0.7.9, so nothing goes back.",
                    self.run_install("--rollback", goal, *mode, success=False).stderr,
                )
        self.assertEqual(self.snapshot(), before)

    def test_a_rollback_without_a_record_changes_nothing(self):
        older = self.make_older()
        for is_installed in (False, True):
            with self.subTest(is_installed=is_installed):
                if is_installed:
                    shutil.copytree(self.package / "goblins", self.folders[0])
                before = self.snapshot()
                self.run_install("--rollback", older, "--apply", success=False)
                self.assertEqual(self.snapshot(), before)

    def test_no_installed_file_is_read_through_a_link(self):
        older = self.make_older()
        self.run_install(*BOTH, "--apply")
        (self.home / install.RECEIPT).write_text("[]", encoding="utf-8")
        skill = self.folders[0] / "SKILL.md"
        with self.subTest(name="hardlink"):
            skill.with_name("copy.md").hardlink_to(skill)
            result = self.run_install("update", source=older, success=False)
            self.assertIn("Unexpected setup receipt.", result.stderr)
            skill.with_name("copy.md").unlink()
        with self.subTest(name="redirected folder"):
            moved = self.folders[0].rename(self.base / "elsewhere")
            self.link_directory(self.folders[0], moved)
            result = self.run_install("update", source=older, success=False)
            self.assertIn("Unexpected setup receipt.", result.stderr)

    def test_a_newer_copy_without_a_receipt_is_named_without_a_way_back(self):
        older = self.make_older()
        shutil.copytree(self.package / "goblins", self.folders[0])
        before = self.snapshot()
        result = self.run_install("update", source=older, success=False)
        self.assertIn(
            f"Goblins {VERSION} is installed, newer than the 0.7.0 of this installer.",
            result.stderr,
        )
        self.assertNotIn("--rollback", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_release_with_the_review_rules_never_passes_without_them(self):
        previous = self.make_previous("0.7.1", (REVIEW,))
        result = self.run_install(
            *BOTH, "--previous", previous, "--apply", success=False
        )
        self.assertIn("Missing helpers", result.stderr)
        self.assertEqual(self.snapshot(), {})

    def test_incomplete_packages_install_nothing(self):
        for name in (*SHIPPING, REVIEW):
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
