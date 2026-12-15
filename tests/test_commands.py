"""Exercise the interactive commands in extracted releases and disposable homes."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import release

ASSETS = ("icon.png", "status.html")
PUBLISHED_VERSION = "0.2.2"


class CommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        cls.package = base / release.NAME
        with ZipFile(release.build(base)) as archive:
            archive.extractall(base)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "empty home"
        self.home.mkdir()
        self.codex = self.home / ".agents/skills"
        self.claude = self.home / ".claude/skills"
        self.rules = self.home / ".codex/AGENTS.md"
        self.environment = {
            key: os.environ[key]
            for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if key in os.environ
        }
        self.environment.update(
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            PATH="",
            TMP=str(self.base),
            TEMP=str(self.base),
            TMPDIR=str(self.base),
        )

    def run_command(self, *arguments, answers="", source=None, success=True):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *arguments],
            cwd=source or self.package,
            env=self.environment,
            input=answers,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def run_cutoff_phase(self, phase, command, environment, answers=""):
        start = time.monotonic()
        try:
            return subprocess.run(
                command,
                cwd=self.base,
                env=environment,
                input=answers,
                text=True,
                capture_output=True,
                check=False,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            self.fail(f"{phase} exceeded 30 seconds")
        finally:
            print(f"{phase}: {time.monotonic() - start:.2f}s", flush=True)

    def check_powershell_prefixes(self, shell, environment, source):
        (self.base / "original.ps1").write_bytes(source.encode("ascii"))
        batch_size = 1200
        for first in range(1, len(source), batch_size):
            last = min(first + batch_size, len(source))
            phase = f"{Path(shell).name} prefixes {first}-{last - 1}"
            parser = f"""
$ErrorActionPreference = 'Stop'
$source = [IO.File]::ReadAllText('original.ps1')
for ($n = {first}; $n -lt {last}; $n++) {{
    $errors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseInput(
        $source.Substring(0, $n), [ref]$null, [ref]$errors)
    if (!$errors.Count) {{ throw "Executable prefix at byte $n" }}
}}
[Console]::WriteLine($n - {first})
"""
            result = self.run_cutoff_phase(
                phase,
                [shell, "-NoProfile", "-NonInteractive", "-Command", parser],
                environment,
            )
            self.assertEqual(result.returncode, 0, phase)
            self.assertEqual(result.stdout.strip(), str(last - first), phase)
            self.assertEqual(result.stderr, "", phase)

    def prepare_offline_download(self):
        for name in (f"{release.NAME}.zip", f"{release.NAME}.zip.sha256"):
            shutil.copyfile(self.package.parent / name, self.base / name)

    def run_bootstrap(
        self,
        action,
        answers="",
        *,
        missing_python=False,
        success=True,
        cut=False,
        is_detached_pipe=False,
    ):
        windows = os.name == "nt"
        script = ROOT / ("install.ps1" if windows else "install.sh")
        source = script.read_text(encoding="utf-8")
        version = release.NAME.removeprefix("goblins-")
        mock = f"""def urlopen(address, timeout):
    expected = 'https://github.com/fpresta0607/goblins-t3/releases/download/v{version}/{release.NAME}.zip'
    assert address in (expected, expected + '.sha256')
    return open(address.split('/')[-1], 'rb')"""
        self.assertEqual(source.count("from urllib.request import urlopen"), 1)
        if not (windows and cut):
            source = source.replace("from urllib.request import urlopen", mock)
            if cut:
                source = source.rstrip()[:-1]
        environment = self.environment.copy()
        if windows:
            # Restrict cold-start module discovery and caches to this shell and fixture.
            shell = shutil.which(os.environ.get("TEST_POWERSHELL", "powershell.exe"))
            self.assertIsNotNone(shell, "The selected PowerShell must be installed")
            shell_home = self.base / "shell profile"
            shell_home.mkdir(exist_ok=True)
            environment.update(
                HOME=str(shell_home),
                USERPROFILE=str(shell_home),
                PSModulePath=str(Path(shell).parent / "Modules"),
                PSModuleAnalysisCachePath=str(shell_home / "ModuleAnalysisCache"),
                INSTALL_TEST_HOME=str(self.home),
            )
            if cut:
                environment["GOBLINS_MARKER"] = "synthetic-cutoff-marker"
                environment["PATH"] = str(self.base)
                # Keep the real script bytes and record any attempt to launch Python.
                (self.base / "python.cmd").write_bytes(
                    b"@echo started>python-started\r\n"
                )
                self.check_powershell_prefixes(shell, environment, source)
                source = source[:-1]
            elif missing_python:
                (self.base / "python.cmd").write_bytes(
                    b"@echo Launcher unavailable 1>&2\r\n@exit /b 1\r\n"
                )
                environment["PATH"] = str(self.base)
            (self.base / "mock.ps1").write_bytes(source.encode("utf-8"))
            script_text = "[IO.File]::ReadAllText('mock.ps1')"
            url = f"https://github.com/fpresta0607/goblins-t3/releases/download/v{PUBLISHED_VERSION}/install.ps1"
            lines = (ROOT / "README.md").read_text("utf-8").splitlines()
            invocation = next(
                line
                for line in lines
                if url in line and (" update " in line) == (action == "update")
            ).replace(f"irm {url}", script_text)
            self.assertNotIn("https:", invocation)
            if cut:
                # Only the expected parser rejection in the requested shell can pass.
                invocation = f"""
try {{
    {invocation}
}} catch [System.Management.Automation.ParseException] {{
    if ($_.Exception.Errors[0].ErrorId -ne 'MissingEndCurlyBrace') {{ throw }}
    $version = $PSVersionTable.PSVersion
    if ($version.Major -eq 5 -and $version.Minor -eq 1) {{ exit 51 }}
    if ($version.Major -eq 7) {{ exit 7 }}
    throw 'Unexpected PowerShell version'
}}
"""
            command = [
                shell,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference = 'Stop'; "
                # Load iex and Get-Variable without scanning modules in a fresh profile.
                "$PSModuleAutoLoadingPreference = 'None'; "
                r"Import-Module ($PSHOME + '\Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1'); "
                "$env:USERPROFILE = $env:HOME = $env:INSTALL_TEST_HOME; " + invocation,
            ]
            if cut:
                version = "7" if Path(shell).name.lower() == "pwsh.exe" else "5.1"
                phase = f"PowerShell {version} interrupted pipe"
                result = self.run_cutoff_phase(phase, command, environment, answers)
                self.assertEqual(result.returncode, 7 if version == "7" else 51, phase)
                self.assertFalse((self.base / "python-started").exists())
                return result
        else:
            command = [shutil.which("bash"), "-c", source, "--"]
            if action == "update":
                command.append(action)
            if cut or is_detached_pipe:
                command = [shutil.which("bash")]
                answers = source
        if not missing_python:
            paths = [str(self.base), str(Path(sys.executable).parent)]
            if windows:
                other = self.base / "second Python"
                other.mkdir(exist_ok=True)
                (other / "python.cmd").write_bytes(b"@exit /b 1\r\n")
                paths.append(str(other))
            else:
                paths.append("/bin")
            environment["PATH"] = os.pathsep.join(paths)
        result = subprocess.run(
            command,
            cwd=self.base,
            env=environment,
            start_new_session=is_detached_pipe,
            input=answers,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_bootstraps_verify_the_same_published_layout(self):
        overview = (ROOT / "README.md").read_text(encoding="utf-8")
        version = release.NAME.removeprefix("goblins-")
        self.assertEqual(version, PUBLISHED_VERSION)
        base = f"https://github.com/fpresta0607/goblins-t3/releases/download/v{PUBLISHED_VERSION}"
        self.assertEqual(
            [line for line in overview.splitlines() if base in line],
            [
                f"irm {base}/install.ps1 | iex",
                f"curl -fsSL {base}/install.sh | bash",
                f'try {{ & ([scriptblock]::Create((irm {base}/install.ps1))) update }} catch {{ throw "Nothing installed. $_" }}',
                f"curl -fsSL {base}/install.sh | bash -s -- update",
            ],
        )
        self.assertIn("independent, unofficial", overview)
        self.assertIn(
            f"Release `{version}`", (ROOT / "goblins/SKILL.md").read_text("utf-8")
        )
        bash = (ROOT / "install.sh").read_text(encoding="utf-8")
        powershell = (ROOT / "install.ps1").read_text(encoding="utf-8")
        body = bash.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        self.assertEqual(body, powershell.split("@'\n", 1)[1].split("\n'@", 1)[0])
        names = sorted(f"{release.NAME}/{name}".encode() for name in release.FILES)
        self.assertIn(sha256(b"\0".join(names)).hexdigest(), body)
        self.assertFalse({"install.sh", "install.ps1"}.intersection(release.FILES))

    def test_bootstrap_consent_install_update_and_removal_for_both_providers(self):
        self.prepare_offline_download()
        for tool in ("codex", "claude"):
            path = self.base / (tool + ".cmd" if os.name == "nt" else tool)
            path.touch(mode=0o755)
        cancelled = self.run_bootstrap("install", "both\nyes\nno\n")
        self.assertNotIn("Open T3 and type", cancelled.stdout)
        self.assertEqual(self.snapshot(), {})
        installed = self.run_bootstrap("install", "both\nno\nyes\n")
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 45)
        self.assertFalse(self.rules.exists())
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        before = self.snapshot()

        updated = self.run_bootstrap("update", "both\nno\n")
        for result in (installed, updated):
            self.assertIn("Codex (codex) on PATH", result.stdout)
            self.assertIn("Claude Code (claude) on PATH", result.stdout)
            self.assertEqual(
                result.stdout.strip().splitlines()[-1],
                'Open T3 and type "$goblins set up"',
            )
        self.assertIn("No changes planned", updated.stdout)
        self.assertEqual(self.snapshot(), before)
        self.run_command(
            "--agent", "codex", "claude-code", "--bundle", "all", "--verify"
        )
        self.run_command("--uninstall")
        self.assertEqual(self.snapshot(), before)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "Bash installer requires a terminal")
    def test_bootstrap_full_pipe_without_a_terminal_cannot_grant_consent(self):
        result = self.run_bootstrap("install", is_detached_pipe=True, success=False)
        self.assertIn("/dev/tty", result.stderr)
        self.assertNotIn("Downloading", result.stdout)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_bootstrap_cut_short_never_reaches_the_installation(self):
        if os.name == "posix":
            source = (ROOT / "install.sh").read_text("utf-8")
            prefix = source[: source.index("set -eu") + len("set")]
            early = subprocess.run(
                [shutil.which("bash")],
                input=prefix,
                cwd=self.base,
                env={"HOME": str(self.home), "PATH": "", "GOBLINS_MARKER": "fixture"},
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
            )
            self.assertFalse("GOBLINS_MARKER" in early.stdout + early.stderr)
            self.assertNotEqual(early.returncode, 0)
            self.assertIn("Nothing installed", early.stderr)
        self.prepare_offline_download()
        result = self.run_bootstrap(
            "install", "both\nyes\nyes\n", cut=True, success=False
        )
        self.assertNotIn("Downloading", result.stdout)
        if os.name == "nt":
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "")
        else:
            self.assertIn("Nothing installed", result.stderr)
        self.assertEqual(self.snapshot(), {})

    @unittest.skipUnless(os.name == "nt", "Windows launcher behavior")
    def test_bootstrap_runs_the_interpreter_behind_a_batch_launcher(self):
        self.prepare_offline_download()
        self.environment["TEST_INTERPRETER"] = sys.executable
        launcher = b'@echo off\r\n@"%TEST_INTERPRETER%" %*\r\n'
        (self.base / "python.cmd").write_bytes(launcher)
        self.run_bootstrap("install", "both\nno\nyes\n")
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 45)
        (self.base / "python.cmd").rename(self.base / "python3.cmd")
        (self.base / "python.exe").touch()
        result = self.run_bootstrap("update", "both\nno\n")
        self.assertIn("No changes planned", result.stdout)

    def test_bootstrap_fails_before_install_for_missing_python_download_checksum_or_layout(
        self,
    ):
        missing = self.run_bootstrap("install", missing_python=True, success=False)
        (self.base / "python.cmd").unlink(missing_ok=True)
        self.assertIn("Python 3.10+", missing.stderr)
        self.assertNotIn("Downloading", missing.stdout)
        failure = self.run_bootstrap("update", success=False)
        self.assertIn("download failed", failure.stderr)
        self.assertIn("Nothing installed", failure.stderr)
        archive = self.base / f"{release.NAME}.zip"
        with ZipFile(archive, "w") as package:
            package.writestr("../unexpected", b"invalid")
        sidecar = archive.with_suffix(".zip.sha256")
        for digest, error in (
            ("0" * 64, "SHA-256 verification failed"),
            (sha256(archive.read_bytes()).hexdigest(), "ZIP layout"),
        ):
            with self.subTest(error=error):
                sidecar.write_bytes(f"{digest}  {archive.name}\n".encode())
                result = self.run_bootstrap(
                    "install", "both\nyes\nyes\n", success=False
                )
                self.assertIn(error, result.stderr)
                self.assertIn("Nothing installed", result.stderr)
                self.assertEqual(self.snapshot(), {})

    def snapshot(self):
        return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def make_legacy_core(self):
        folder = self.base / "old release" / "goblins"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_bytes(
            b"---\nname: goblins\ndescription: Original release\n---\nLegacy core\n"
        )
        (folder / "routing.txt").write_bytes(
            b'- In T3 Code, use the `goblins` skill with `mode: "auto"`.\n'
        )
        return folder.parent

    def test_install_previews_before_consent_and_cannot_skip_prompts(self):
        for answers in ("codex\nno\nno\n", "both\nyes\n\n"):
            with self.subTest(answers=answers):
                preview = self.run_command("install", answers=answers).stdout
                self.assertLess(
                    preview.index("SKILL.md"), preview.index("Apply these changes")
                )
                self.assertEqual(list(self.home.iterdir()), [])
        for arguments, answers in (
            ((), ""),
            ((), "all\nyes\nyes\n"),
            ((), "codex\nyes\n"),
            (("--apply",), "codex\nno\nyes\n"),
            (("--activate",), "both\nyes\nyes\n"),
            (("--uninstall",), "both\nyes\nyes\n"),
        ):
            with self.subTest(arguments=arguments, answers=answers):
                self.run_command("install", *arguments, answers=answers, success=False)
                self.assertEqual(list(self.home.iterdir()), [])

    def test_install_only_selected_provider_and_leave_routing_alone_by_default(self):
        for provider, selected, other in (
            ("codex", self.codex, self.claude),
            ("claude-code", self.claude, self.codex),
        ):
            with self.subTest(provider=provider):
                self.run_command("install", answers=f"{provider}\n\nyes\n")
                self.assertEqual(len(list(selected.glob("*/SKILL.md"))), 45)
                receipt = json.loads((self.home / ".goblins-install.json").read_bytes())
                for name in ASSETS:
                    path = selected / "goblins" / name
                    expected = (self.package / "goblins" / name).read_bytes()
                    self.assertEqual(path.read_bytes(), expected)
                    entry = receipt["files"][path.relative_to(self.home).as_posix()]
                    self.assertEqual(entry["digest"], sha256(expected).hexdigest())
                    self.assertIsNone(entry["prior"])
                self.assertFalse(other.exists())
                self.assertFalse(self.rules.exists())
                self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
                self.run_command("--agent", provider, "--bundle", "all", "--verify")
                self.run_command("--uninstall", "--apply")
                self.assertEqual(list(self.home.iterdir()), [])

    def test_update_requires_an_existing_install_for_each_selected_provider(self):
        self.run_command("install", answers="codex\nno\nyes\n")
        original = self.snapshot()
        self.run_command("update", answers="both\nyes\nyes\n", success=False)
        self.assertEqual(self.snapshot(), original)

    def test_update_expansion_is_explicit_and_only_applies_to_selected_provider(self):
        self.run_command(
            "--agent", "codex", "claude-code", "--bundle", "core", "--apply"
        )
        original = self.snapshot()
        preview = self.run_command("update", answers="codex\nno\nno\n").stdout
        self.assertRegex(preview, r"Apply.*45")
        self.assertEqual(self.snapshot(), original)
        self.run_command("update", "--bundle", "essentials", answers="codex\nno\nyes\n")
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 18)
        self.run_command("update", answers="codex\nno\nyes\n")
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 45)
        self.assertEqual(len(list(self.claude.glob("*/SKILL.md"))), 1)

    def test_bootstrap_upgrade_preserves_rules_and_custom_skills_and_can_roll_back(
        self,
    ):
        old = self.base / "old release"
        shutil.copytree(self.package, old)
        paths = (
            "goblins/SKILL.md",
            "goblins/routing.txt",
            "companions/pocock/pr/SKILL.md",
        )
        for name in paths:
            path = old / name
            path.write_bytes(path.read_bytes() + b"  Older version\n")
        self.rules.parent.mkdir()
        self.rules.write_bytes(b"Other rules\r\n")
        custom = self.claude / "ask-matt/SKILL.md"
        custom.parent.mkdir(parents=True)
        custom.write_bytes(b"Private customization")
        original = self.snapshot()
        flags = ("--agent", "codex", "claude-code", "--bundle", "all", "--activate")
        self.run_command(*flags, "--apply", source=old)
        before = self.snapshot()

        self.run_command(
            "update", "--agent", "codex", "--bundle", "core", answers="no\nyes\n"
        )
        self.assertEqual(self.rules.read_bytes(), before[self.rules])
        companion = self.codex / "pr/SKILL.md"
        self.assertEqual(companion.read_bytes(), before[companion])
        self.prepare_offline_download()
        result = self.run_bootstrap("update", answers="both\nyes\nyes\n")
        self.assertIn("preserve existing companion", result.stdout)
        self.assertEqual(custom.read_bytes(), original[custom])
        for folder in (self.codex, self.claude):
            self.assertEqual(
                (folder / "pr/SKILL.md").read_bytes(),
                (self.package / paths[2]).read_bytes(),
            )
            self.assertEqual(
                (folder / paths[0]).read_bytes(), (self.package / paths[0]).read_bytes()
            )
        self.assertTrue(self.rules.read_bytes().startswith(b"Other rules\r\n"))
        self.assertNotIn(b"Older version", self.rules.read_bytes())
        self.assertEqual(
            (self.home / ".claude/CLAUDE.md").read_bytes(),
            (self.package / paths[1]).read_bytes(),
        )
        upgraded = self.snapshot()
        repeat = self.run_bootstrap("update", answers="both\nyes\n")
        self.assertNotIn("Apply these changes", repeat.stdout)
        self.assertIn("No changes planned", repeat.stdout)
        self.assertEqual(self.snapshot(), upgraded)
        self.run_command(*flags, "--apply", "--previous", self.package, source=old)
        self.assertEqual(self.snapshot(), before)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_untracked_core_needs_a_matching_previous_release(self):
        old = self.make_legacy_core()
        shutil.copytree(old / "goblins", self.codex / "goblins")
        original = self.snapshot()
        answers = "codex\nno\nyes\n"
        for arguments in (
            (),
            ("--previous", self.package),
            ("--previous", self.base / "missing"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command(
                    "update", *arguments, answers=answers, success=False
                )
                if not arguments:
                    self.assertIn("--previous", result.stderr)
                self.assertEqual(self.snapshot(), original)
        self.run_command("update", "--previous", old, answers=answers)
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 45)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_incomplete_or_corrupted_core_stops_before_writes(self):
        source = self.base / "incomplete"
        shutil.copytree(self.package / "goblins", source / "goblins")
        shutil.copy2(self.package / "install.py", source)
        for name in ASSETS:
            path = source / "goblins" / name
            data = path.read_bytes()
            corrupt = (
                data[:20] + bytes([data[20] ^ 1]) + data[21:]
                if name == "icon.png"
                else data[:20]
            )
            for content in (None, corrupt):
                with self.subTest(name=name, missing=content is None):
                    if content is None:
                        path.unlink()
                    else:
                        path.write_bytes(content)
                    self.run_command(
                        "--agent",
                        "codex",
                        "--bundle",
                        "core",
                        "--apply",
                        source=source,
                        success=False,
                    )
                    self.assertEqual(list(self.home.iterdir()), [])
                    path.write_bytes(data)

    def test_occupied_assets_and_managed_edits_block_the_entire_plan(self):
        folder = self.codex / "goblins"
        folder.mkdir(parents=True)
        flags = ("--agent", "codex", "--bundle", "core", "--apply")
        for name in ASSETS:
            with self.subTest(occupied=name):
                path = folder / name
                path.write_bytes(b"Unrelated file")
                self.run_command(*flags, success=False)
                self.assertEqual(self.snapshot(), {path: b"Unrelated file"})
                path.unlink()
        self.run_command(*flags)
        old = self.make_legacy_core()
        for name in ASSETS:
            with self.subTest(edited=name):
                path = folder / name
                content = path.read_bytes()
                path.write_bytes(content + b"Edited")
                original = self.snapshot()
                self.run_command("update", answers="codex\nno\nyes\n", success=False)
                self.run_command(*flags, "--rollback", old, success=False)
                self.run_command("--uninstall", "--apply", success=False)
                self.assertEqual(self.snapshot(), original)
                path.write_bytes(content)

    def test_rollback_to_two_files_only_removes_managed_assets(self):
        old = self.make_legacy_core()
        shared = self.claude / "goblins/icon.png"
        shared.parent.mkdir(parents=True)
        shutil.copyfile(self.package / "goblins/icon.png", shared)
        original = self.snapshot()
        flags = ("--agent", "codex", "claude-code", "--bundle", "core")
        self.run_command(*flags, "--activate", "--apply")
        installed = self.snapshot()
        rollback = (*flags, "--rollback", old)
        self.run_command(*rollback)
        self.assertEqual(self.snapshot(), installed)
        self.run_command(*rollback, "--apply")
        self.assertEqual(self.rules.read_bytes(), installed[self.rules])
        self.assertEqual(shared.read_bytes(), original[shared])
        for folder in (self.codex, self.claude):
            for name in ("SKILL.md", "routing.txt"):
                self.assertEqual(
                    (folder / "goblins" / name).read_bytes(),
                    (old / "goblins" / name).read_bytes(),
                )
            self.assertFalse((folder / "goblins/status.html").exists())
        self.assertFalse((self.codex / "goblins/icon.png").exists())
        self.run_command(*rollback, "--activate", "--apply")
        self.assertEqual(
            self.rules.read_bytes(), (old / "goblins/routing.txt").read_bytes()
        )
        self.run_command(*rollback, "--activate", "--verify")
        self.run_command("update", "--bundle", "core", answers="both\nyes\nyes\n")
        self.assertEqual(self.snapshot(), installed)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_verified_prior_binary_and_template_are_restored_exactly(self):
        old = self.base / "older assets"
        shutil.copytree(self.package / "goblins", old / "goblins")
        (old / "goblins/icon.png").write_bytes(
            b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
        )
        (old / "goblins/status.html").write_bytes(
            b"<!doctype html>\r\n<html><body>Previous status</body></html>\r\n"
        )
        shutil.copytree(old / "goblins", self.codex / "goblins")
        original = self.snapshot()
        self.run_command(
            "update", "--bundle", "core", "--previous", old, answers="codex\nno\nyes\n"
        )
        for name in ASSETS:
            self.assertEqual(
                (self.codex / "goblins" / name).read_bytes(),
                (self.package / "goblins" / name).read_bytes(),
            )
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_local_changes_are_never_silently_replaced(self):
        self.run_command("install", answers="codex\nyes\nyes\n")
        for path in (self.rules, self.codex / "goblins/SKILL.md"):
            with self.subTest(path=path):
                content = path.read_bytes()
                path.write_bytes(content + b"  Local edit\n")
                original = self.snapshot()
                self.run_command("update", answers="codex\nyes\nyes\n", success=False)
                self.assertEqual(self.snapshot(), original)
                path.write_bytes(content)
        custom = self.codex / "pr/SKILL.md"
        custom.write_bytes(b"My edited skill")
        original = self.snapshot()
        result = self.run_command("update", answers="codex\nno\nyes\n")
        self.assertIn("preserve existing companion", result.stdout)
        self.assertEqual(self.snapshot(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
