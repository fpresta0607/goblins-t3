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
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release

ASSETS = ("icon.png", "status.html")
PUBLISHED_VERSION = "0.2.3"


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
            if action == "update":
                invocation = f"& ([scriptblock]::Create({script_text})) update"
            else:
                invocation = next(line for line in lines if url in line).replace(
                    f"irm {url}", script_text
                )
            if not cut:
                invocation += "; exit $LASTEXITCODE"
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
        cancelled = self.run_bootstrap("install", "no\n")
        self.assertNotIn("Open T3 and type", cancelled.stdout)
        self.assertEqual(self.snapshot(), {})
        installed = self.run_bootstrap("install", "yes\n")
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 45)
        self.assertFalse(self.rules.exists())
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        before = self.snapshot()

        updated = self.run_bootstrap("update")
        self.assertIn("Codex", installed.stdout)
        self.assertIn("Claude Code", installed.stdout)
        self.assertEqual(installed.stdout.count("?"), 1)
        self.assertIn("Set up Goblins", installed.stdout)
        self.assertIn(
            f"Goblins {PUBLISHED_VERSION} is already up to date.", updated.stdout
        )
        self.assertNotIn("?", updated.stdout)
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
        self.run_bootstrap("install", "yes\n")
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 45)
        (self.base / "python.cmd").rename(self.base / "python3.cmd")
        (self.base / "python.exe").touch()
        result = self.run_bootstrap("update")
        self.assertIn("is already up to date.", result.stdout)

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

    def link_instructions(self, content):
        self.rules.parent.mkdir(exist_ok=True)
        self.rules.write_bytes(content)
        links = [self.rules]
        for name in (
            ".claude/CLAUDE.md",
            ".agents/AGENTS.md",
            ".pi/agent/AGENTS.md",
            ".gemini/GEMINI.md",
        ):
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.hardlink_to(self.rules)
            links.append(path)
        return links

    def assert_linked(self, links, content):
        self.assertEqual(self.rules.stat().st_nlink, len(links))
        for path in links:
            self.assertTrue(path.samefile(self.rules))
            self.assertEqual(path.read_bytes(), content)

    def install_previous(
        self, links, *, bundle="core", activate=True, custom_rule=None
    ):
        previous = self.base / "previous"
        shutil.copytree(self.package, previous)
        skill = previous / "goblins/SKILL.md"
        skill.write_bytes(
            skill.read_bytes().replace(PUBLISHED_VERSION.encode(), b"0.2.2")
            + b"\nEarlier instructions\n"
        )
        if custom_rule:
            (previous / "goblins/routing.txt").write_bytes(custom_rule)
        flags = ["--agent", "codex", "claude-code", "--bundle", bundle]
        if activate:
            flags.append("--activate")
            for path in links[2:]:
                flags.extend(["--shared-alias", path])
        self.run_command(*flags, "--apply", source=previous)
        receipt = self.home / ".goblins-install.json"
        state = json.loads(receipt.read_bytes())
        if activate:
            entry = state["files"][".claude/CLAUDE.md"]
            entry["aliases"] = [".claude/CLAUDE.md", ".codex/AGENTS.md"] + sorted(
                sha256(os.fsencode(path)).hexdigest() for path in links[2:]
            )
        receipt.write_bytes(
            json.dumps(
                {key: state[key] for key in ("files", "folders")},
                indent=2,
                sort_keys=True,
            ).encode()
        )
        return previous

    def previous_rule(self):
        rule = self.package / "goblins/routing.txt"
        published = (
            rule.read_bytes()
            .replace(b"any native question control available, such as ", b"")
            .replace(b", otherwise plain text,", b"")
        )
        self.assertIn(sha256(published.rstrip()).hexdigest(), install.RELEASE_RULES)
        return published

    def test_install_updates_managed_022_and_preserves_five_links_on_rollback(self):
        original = b"Local preferences\r\n"
        links = self.link_instructions(original)
        candidate = self.package
        skill = candidate / "goblins/SKILL.md"
        rule = candidate / "goblins/routing.txt"
        published = self.previous_rule()
        previous = self.install_previous(links, custom_rule=published)
        old = self.rules.read_bytes()
        declined = self.run_command("install", answers="no\n", source=candidate).stdout
        self.assertEqual(declined.count("?"), 1)
        for label in ("Codex", "Claude Code", "Pi", "Gemini", ".agents/AGENTS.md"):
            self.assertIn(label, declined)
        self.assert_linked(links, old)
        self.assertEqual(
            (self.codex / "goblins/SKILL.md").read_bytes(), skill.read_bytes()
        )

        output = self.run_command("install", answers="yes\n", source=candidate).stdout
        self.assertEqual(output.count("?"), 1)
        self.assertNotIn("SKILL.md", output)
        self.assertLessEqual(len(output.splitlines()), 6)
        new_rule = rule.read_bytes()
        self.assert_linked(links, original + b"\r\n" + new_rule.replace(b"\n", b"\r\n"))
        installed = self.snapshot()
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 1)
            self.assertEqual(
                (folder / "goblins/SKILL.md").read_bytes(),
                skill.read_bytes(),
            )
        for action in ("install", "update"):
            self.assertEqual(
                self.run_command(action, source=candidate).stdout.strip(),
                "Goblins 0.2.3 is already up to date.",
            )
            self.assertEqual(self.snapshot(), installed)
        self.run_command(
            "--agent",
            "codex",
            "claude-code",
            "--bundle",
            "core",
            "--activate",
            "--rollback",
            previous,
            "--apply",
            source=candidate,
        )
        self.assert_linked(links, old)
        self.run_command("--uninstall", "--apply")
        self.assert_linked(links, original)

    def test_skills_only_update_leaves_an_unrecorded_release_rule_unmanaged(self):
        self.install_previous([], activate=False)
        self.rules.parent.mkdir()
        original = self.previous_rule()
        self.rules.write_bytes(original)

        result = self.run_command("install")

        self.assertNotIn("routing", result.stdout)
        self.assertNotIn("?", result.stdout)
        self.assertEqual(self.rules.read_bytes(), original)
        state = json.loads((self.home / install.RECEIPT).read_bytes())
        self.assertNotIn(".codex/AGENTS.md", state["files"])
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {self.rules: original})

    def link_symbolically(self, alias, target):
        try:
            alias.symlink_to(target)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("This account cannot create Windows symbolic links")
            raise

    def link_directory(self, alias, target):
        if os.name == "nt":
            subprocess.run(
                [
                    self.environment["COMSPEC"],
                    "/d",
                    "/c",
                    "mklink",
                    "/J",
                    alias,
                    target,
                ],
                env=self.environment,
                capture_output=True,
                check=True,
                timeout=20,
            )
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(target, target_is_directory=True)
            self.addCleanup(alias.unlink)

    def test_redirected_skill_root_still_stops_before_consent(self):
        self.codex.parent.mkdir()
        target = self.base / "elsewhere"
        target.mkdir()
        self.link_directory(self.codex, target)

        result = self.run_command(
            "install", "--agent", "codex", answers="yes\n", success=False
        )

        self.assertIn("redirected destination", result.stderr)
        self.assertNotIn("?", result.stdout)
        self.assertFalse((self.home / install.RECEIPT).exists())
        self.assertEqual(list(target.iterdir()), [])

    def test_redirected_receipt_stops_before_skills_or_routing(self):
        target = self.base / "other receipt"
        original = b'{"files": {}, "folders": []}'
        target.write_bytes(original)
        (self.home / install.RECEIPT).hardlink_to(target)

        result = self.run_command("install", answers="routing\n", success=False)

        self.assertIn("redirected setup receipt", result.stderr)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def test_public_previews_never_follow_a_redirected_instruction_folder(self):
        target = self.base / "other profile"
        target.mkdir()
        self.link_directory(self.rules.parent, target)
        self.claude.parent.mkdir()
        (target / "AGENTS.md").write_bytes(b"Private")

        preview = self.run_command("install", "--preview")
        self.assertIn("Preview only.", preview.stdout)
        self.assertFalse((self.home / install.RECEIPT).exists())
        self.install_previous([], activate=False)
        before = self.snapshot()
        for action in ("install", "update"):
            with self.subTest(action=action):
                result = self.run_command(action, "--preview", "--details")
                self.assertIn("Preview only.", result.stdout)
                self.assertNotIn("Private", result.stdout)
                self.assertNotIn("?", result.stdout)
                self.assertEqual(self.snapshot(), before)
        self.run_command("--agent", "codex", "--activate", "--apply", success=False)
        self.assertEqual((target / "AGENTS.md").read_bytes(), b"Private")

    def test_initial_consent_covers_shared_routing_for_the_two_named_providers(self):
        self.rules.parent.mkdir()
        self.rules.write_bytes(b"Shared\n")
        self.claude.parent.mkdir()
        other = self.home / ".claude/CLAUDE.md"
        other.hardlink_to(self.rules)

        result = self.run_command("install", "--bundle", "core", answers="routing\n")

        self.assertEqual(result.stdout.count("?"), 1)
        self.assertIn("user instructions for Codex, Claude Code.", result.stdout)
        self.assert_linked(
            [self.rules, other],
            b"Shared\n\n" + (self.package / "goblins/routing.txt").read_bytes(),
        )
        self.run_command("--uninstall", "--apply")
        self.assert_linked([self.rules, other], b"Shared\n")

    def test_invalid_old_route_is_preserved_outside_the_skill_transaction(self):
        self.install_previous([], activate=False)
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        state["files"][".codex/AGENTS.md"] = {"prior": "Private"}
        state["folders"].append(".codex")
        receipt.write_bytes(json.dumps(state).encode())
        self.link_directory(self.rules.parent, self.base / "previous")
        before = self.snapshot()

        preview = self.run_command("update", "--preview")
        self.assertNotIn("?", preview.stdout)
        self.assertEqual(self.snapshot(), before)
        result = self.run_command("update")

        self.assertIn("Verified the installed files.", result.stdout)
        self.assertEqual(result.stdout.count("Skipped routing"), 1)
        self.assertNotIn("Private", result.stdout)
        updated = json.loads(receipt.read_bytes())
        self.assertEqual(updated["files"][".codex/AGENTS.md"], {"prior": "Private"})
        self.assertIn(".codex", updated["folders"])
        self.assertEqual(
            (self.codex / "goblins/SKILL.md").read_bytes(),
            (self.package / "goblins/SKILL.md").read_bytes(),
        )
        self.run_command("--uninstall", "--apply", success=False)

    def test_skills_only_never_touches_instructions_even_on_repeat(self):
        paths = {
            self.home / name
            for name in (
                *install.SHARED_INSTRUCTIONS,
                ".codex/AGENTS.override.md",
                ".codex",
                ".codex/AGENTS.md",
                ".claude/CLAUDE.md",
                "private.md",
            )
        }
        attempts = []

        def guard(operation):
            def checked(path, *args, **kwargs):
                if isinstance(path, (str, os.PathLike)) and Path(path) in paths:
                    attempts.append((operation.__name__, path))
                    raise AssertionError("Instructions touched")
                return operation(path, *args, **kwargs)

            return checked

        output = StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(output))
            ask = stack.enter_context(patch.object(install, "ask", return_value="yes"))
            routing = stack.enter_context(
                patch.object(install, "public_routing", wraps=install.public_routing)
            )
            for name in ("stat", "lstat", "resolve", "open", "is_symlink"):
                stack.enter_context(
                    patch.object(Path, name, guard(getattr(Path, name)))
                )
            stack.enter_context(
                patch.object(os.path, "realpath", guard(os.path.realpath))
            )
            for action in ("install", "install", "update"):
                with patch.object(
                    sys,
                    "argv",
                    [
                        "install.py",
                        action,
                        "--bundle",
                        "core",
                        "--shared-alias",
                        str(self.home / "private.md"),
                    ],
                ):
                    install.main()

        self.assertEqual(attempts, [])
        ask.assert_called_once()
        routing.assert_not_called()
        self.assertEqual(output.getvalue().count("already up to date"), 2)
        self.assertTrue((self.codex / "goblins/SKILL.md").is_file())
        self.assertTrue((self.claude / "goblins/SKILL.md").is_file())

    def test_routing_failures_leave_verified_skills_and_original_instructions(self):
        cases = {
            "import": b"@./other.md\n",
            "encoding": b"\xff\n",
            "null": b"N\x00o\x00",
            "override": b"Notes\n",
            "fence": b"```sh\nprivate\n",
            "comment": b"<!-- private\n",
            "unknown hardlink": b"Private\n",
            "directory link": b"Private\n",
            "symlink": b"Private\n",
            "cycle": b"Private\n",
            "permissions": b"Private\n",
            "read": b"Private\n",
            "write": b"Private\n",
            "partial hardlink": b"Private\n",
            "verify": b"Private\n",
            "link verification": b"Private\n",
            "unexpected": b"Private\n",
        }
        for scenario, original in cases.items():
            with self.subTest(scenario=scenario), ExitStack() as stack:
                self.check_routing_failure(scenario, original, stack)

    def check_routing_failure(self, scenario, original, stack):
        read = Path.read_bytes
        write = install.write_change
        checked_targets = install.checked_targets
        home = self.home / scenario
        home.mkdir()
        rules = home / ".codex/AGENTS.md"
        source = self.base / (scenario + " source")
        if scenario == "directory link":
            source.mkdir()
            self.link_directory(rules.parent, source)
            source = source / rules.name
        else:
            rules.parent.mkdir()
            if scenario in ("symlink", "cycle"):
                self.link_symbolically(
                    rules, source if scenario == "symlink" else rules
                )
            else:
                source = rules
        source.write_bytes(original)
        if scenario == "cycle":
            link = rules.readlink()
        if scenario == "unknown hardlink":
            (home / "unknown.md").hardlink_to(rules)
        if scenario == "partial hardlink":
            alias = home / ".agents/AGENTS.md"
            alias.parent.mkdir()
            alias.hardlink_to(rules)
            open_file = Path.open

            def open_fixture(path, mode="r", *args, **kwargs):
                file = open_file(path, mode, *args, **kwargs)
                if path == rules and mode == "r+b":
                    write_bytes = file.write

                    def interrupt(data):
                        file.write = write_bytes
                        write_bytes(data[:3])
                        raise OSError("Private partial write")

                    file.write = interrupt
                return file

            stack.enter_context(patch.object(Path, "open", open_fixture))
        if scenario == "override":
            rules.with_name("AGENTS.override.md").touch()
        if scenario == "permissions":
            rules.chmod(0o444)
            stack.callback(rules.chmod, 0o600)
        receipt = home / install.RECEIPT
        skill = home / ".agents/skills/goblins/SKILL.md"
        reads = []
        writes = []
        verified = set()

        def check_fixture(*args, **kwargs):
            if scenario == "link verification" and len(writes) == 1:
                raise RuntimeError("Private verification error")
            return checked_targets(*args, **kwargs)

        def read_fixture(path):
            if path in (receipt, skill) and receipt.is_file():
                verified.add(path)
            if path == rules or path == source:
                reads.append(verified == {receipt, skill})
                if scenario == "read":
                    raise PermissionError("Private read error")
                if scenario == "verify" and len(reads) == 3:
                    return b"Incorrect readback"
            return read(path)

        def write_fixture(path, before, after, linked_file):
            if path == rules:
                writes.append(path)
                if scenario == "write":
                    raise PermissionError("Private write error")
            write(path, before, after, linked_file)
            if path == rules and scenario == "unexpected" and len(writes) == 1:
                raise RuntimeError("Private unexpected error")

        output = stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
        stack.enter_context(patch.object(Path, "home", return_value=home))
        stack.enter_context(patch.object(Path, "read_bytes", read_fixture))
        stack.enter_context(patch.object(install, "checked_targets", check_fixture))
        stack.enter_context(patch.object(install, "write_change", write_fixture))
        stack.enter_context(
            patch.object(install, "ask", side_effect=["routing", "yes"])
        )
        stack.enter_context(
            patch.object(
                sys,
                "argv",
                [
                    "install.py",
                    "install",
                    "--agent",
                    "codex",
                    "--bundle",
                    "core",
                ],
            )
        )

        install.main()

        message = output.getvalue()
        self.assertEqual(message.count("Skipped routing"), 1, message)
        self.assertIn("Verified the installed files.", message)
        self.assertNotIn("Private", message)
        self.assertNotIn(str(home), message)
        self.assertTrue(all(reads), reads)
        if scenario in ("directory link", "symlink", "cycle", "unknown hardlink"):
            self.assertEqual(reads, [])
            self.assertEqual(writes, [])
        if scenario == "cycle":
            self.assertEqual(rules.readlink(), link)
        if scenario == "partial hardlink":
            self.assertEqual(writes, [rules])
            self.assertTrue(alias.samefile(rules))
        if scenario in ("verify", "link verification", "unexpected"):
            self.assertEqual(len(writes), 2)
        self.assertEqual(read(source), original)
        files = json.loads(read(receipt))["files"]
        self.assertNotIn(".codex/AGENTS.md", files)
        for name in install.CORE_FILES:
            path = skill.with_name(name)
            key = path.relative_to(home).as_posix()
            self.assertEqual(read(path), read(self.package / "goblins" / name))
            self.assertEqual(files[key]["digest"], sha256(read(path)).hexdigest())

    def test_public_command_leaves_both_sides_of_a_provider_symlink_untouched(self):
        self.rules.parent.mkdir()
        original = b"Shared notes\n"
        self.rules.write_bytes(original)
        alias = self.home / ".claude/CLAUDE.md"
        alias.parent.mkdir()
        self.link_symbolically(alias, self.rules)

        preview = self.run_command("install", "--preview")
        self.assertIn("Optional routing", preview.stdout)
        shared = self.home / ".agents/AGENTS.md"
        shared.parent.mkdir()
        shared.hardlink_to(self.rules)
        alias.unlink()
        self.link_symbolically(alias, shared)
        result = self.run_command("install", answers="routing\n")

        self.assertIn("Skipped routing", result.stdout)
        self.assertTrue(alias.is_symlink())
        self.assertTrue(alias.samefile(self.rules))
        self.assertEqual(alias.read_bytes(), original)
        self.assertTrue((self.codex / "goblins/SKILL.md").is_file())
        self.assertTrue((self.claude / "goblins/SKILL.md").is_file())

    def test_cyclic_instruction_link_does_not_block_independent_routing(self):
        self.rules.parent.mkdir()
        self.claude.parent.mkdir()
        self.link_symbolically(self.rules, self.rules)

        result = self.run_command("install", answers="routing\n")

        self.assertIn("Skipped routing for Codex (symbolic link)", result.stdout)
        self.assertTrue(self.rules.is_symlink())
        self.assertEqual(
            (self.home / ".claude/CLAUDE.md").read_bytes(),
            (self.package / "goblins/routing.txt").read_bytes(),
        )

    def test_matching_unmanaged_linked_rule_is_never_claimed(self):
        rule = (self.package / "goblins/routing.txt").read_bytes()
        links = self.link_instructions(rule)
        self.install_previous(links, activate=False)
        modified = self.rules.stat().st_mtime_ns
        output = self.run_command("install").stdout
        self.assertNotIn("?", output)
        self.assertNotIn("custom", output)
        state = json.loads((self.home / ".goblins-install.json").read_bytes())
        self.assertFalse(any("rule" in entry for entry in state["files"].values()))
        self.assertEqual(self.rules.stat().st_mtime_ns, modified)
        self.run_command("--uninstall", "--apply")
        self.assert_linked(links, rule)

    def test_one_provider_with_five_linked_instructions_does_not_install_others(self):
        original = b"Personal notes\n"
        links = self.link_instructions(original)
        output = self.run_command(
            "install", "--agent", "codex", "--bundle", "core", answers="routing\nyes\n"
        ).stdout
        self.assertEqual(output.count("?"), 2)
        self.assertLess(output.index("Verified"), output.index("Pi"))
        for label in ("Codex", "Claude Code", "Pi", "Gemini", ".agents/AGENTS.md"):
            self.assertIn(label, output)
        expected = (
            original + b"\n" + (self.package / "goblins/routing.txt").read_bytes()
        )
        self.assert_linked(links, expected)
        self.assertIn("already up to date", self.run_command("install").stdout)
        self.assertFalse(self.claude.exists())
        self.run_command("--uninstall", "--apply")
        self.assert_linked(links, original)

    def test_managed_no_routing_preserves_personal_instructions(self):
        original = b"Personal notes\n"
        links = self.link_instructions(original)
        self.install_previous(links, activate=False)
        result = self.run_command("install")
        self.assertNotIn("?", result.stdout)
        self.assertNotIn("routing", result.stdout)
        self.assert_linked(links, original)
        self.assertIn("already up to date", self.run_command("update").stdout)

    def test_previous_release_does_not_grant_consent_to_untracked_routing(self):
        previous = self.make_legacy_core()
        shutil.copytree(previous / "goblins", self.codex / "goblins")
        self.rules.parent.mkdir()
        self.rules.write_bytes(
            b"Existing\n" + (previous / "goblins/routing.txt").read_bytes()
        )
        original = self.snapshot()
        result = self.run_command("install", "--previous", previous)
        self.assertNotIn("?", result.stdout)
        self.assertEqual(self.rules.read_bytes(), original[self.rules])
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_bootstrap_install_keeps_unmanaged_custom_shared_rules(self):
        self.check_custom_shared_rules("install", activate=False)

    def test_bootstrap_update_keeps_managed_custom_shared_rules(self):
        self.check_custom_shared_rules("update", activate=True)

    def check_custom_shared_rules(self, action, *, activate):
        self.prepare_offline_download()
        links = self.link_instructions(b"Private header\n")
        block = b'- In T3 Code, use `goblins` with `mode: "auto"`.\n  Keep my policy.\n'
        custom = b"Private header\n" + block + b"- Private footer\n"
        self.install_previous(links, bundle="all", activate=activate, custom_rule=block)
        self.rules.write_bytes(custom)
        receipt = self.home / ".goblins-install.json"
        state = json.loads(receipt.read_bytes())
        old_files = state["files"]
        for folder, count in ((self.codex, 36), (self.claude, 28)):
            prefix = folder.relative_to(self.home).as_posix() + "/"
            companions = [
                key
                for key in old_files
                if key.startswith(prefix)
                and not key.startswith(prefix + "goblins/")
                and key != prefix + "pr/SKILL.md"
            ]
            for key in companions[count - len(install.CORE_FILES) - 1 :]:
                del old_files[key]
                state["folders"].remove(key.removesuffix("/SKILL.md"))
            (folder / "pr/SKILL.md").write_bytes(b"Private companion")
            (folder / "wizard/SKILL.md").write_bytes(b"Unmanaged companion")
        self.assertEqual(len(old_files), 64 + int(activate))
        receipt.write_bytes(json.dumps(state, sort_keys=True, indent=2).encode())
        result = self.run_bootstrap(action)
        self.assertEqual(
            result.stdout.count("Kept your custom Goblins rules."), int(activate)
        )
        self.assertEqual("--details" in result.stdout, activate)
        self.assertNotIn("Private", result.stdout)
        self.assertNotIn("?", result.stdout)
        self.assert_linked(links, custom)
        files = json.loads(receipt.read_bytes())["files"]
        self.assertEqual(files.keys(), old_files.keys())
        self.assertEqual(
            files.get(".claude/CLAUDE.md"), old_files.get(".claude/CLAUDE.md")
        )
        for folder in (self.codex, self.claude):
            self.assertEqual(
                (folder / "pr/SKILL.md").read_bytes(), b"Private companion"
            )
            self.assertEqual(
                (folder / "wizard/SKILL.md").read_bytes(), b"Unmanaged companion"
            )
            self.assertEqual(
                (folder / "goblins/SKILL.md").read_bytes(),
                (self.package / "goblins/SKILL.md").read_bytes(),
            )
        before = self.snapshot()
        details = self.run_command(action, "--preview", "--details").stdout
        self.assertEqual("-  Keep my policy." in details, activate)
        self.assertNotIn("Private", details)
        self.run_command(
            "--agent",
            "codex",
            "claude-code",
            "--activate",
            "--verify",
            success=False,
        )
        self.assertEqual(self.snapshot(), before)

    def test_linked_instructions_are_restored_if_receipt_write_fails(self):
        links = self.link_instructions(b"Local notes\n")
        original = self.snapshot()
        write = install.write_change

        def fail_on_receipt(path, before, after, linked_file):
            if path.name == install.RECEIPT and before is not None:
                self.assertTrue(all(link.samefile(self.rules) for link in links))
                self.assertIn(b"- In T3 Code", self.rules.read_bytes())
                raise OSError("Fixture write failure")
            write(path, before, after, linked_file)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(Path, "home", return_value=self.home),
            patch.object(sys, "argv", ["install.py", "install", "--bundle", "core"]),
            patch.object(install, "ask", side_effect=["routing", "yes"]),
            patch.object(install, "write_change", side_effect=fail_on_receipt),
            redirect_stdout(StringIO()) as output,
            self.assertRaisesRegex(SystemExit, "setup receipt"),
        ):
            install.main()
        self.assertNotIn("Set up Goblins", output.getvalue())
        self.assert_linked(links, original[self.rules])
        receipt = json.loads((self.home / install.RECEIPT).read_bytes())
        self.assertNotIn(".claude/CLAUDE.md", receipt["files"])
        for folder in (self.codex, self.claude):
            self.assertTrue((folder / "goblins/SKILL.md").is_file())
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_first_receipt_failure_rolls_back_skills_without_starting_routing(self):
        write = install.write_change

        def fail_on_receipt(path, before, after, linked_file):
            if path.name == install.RECEIPT:
                raise OSError("Private receipt error")
            write(path, before, after, linked_file)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "install", "--bundle", "core"]),
            patch.object(install, "ask", return_value="routing"),
            patch.object(install, "public_routing") as routing,
            patch.object(install, "write_change", side_effect=fail_on_receipt),
            redirect_stdout(StringIO()) as output,
            self.assertRaisesRegex(SystemExit, "setup receipt"),
        ):
            install.main()

        routing.assert_not_called()
        self.assertNotIn("Verified", output.getvalue())
        self.assertEqual(self.snapshot(), {})

    def test_unverified_routing_rollback_stops_without_disclosing_the_error(self):
        self.rules.parent.mkdir()
        self.rules.write_bytes(b"Local notes")
        write = install.write_change

        def fail_after_write(path, before, after, linked_file):
            if path == self.rules and after == b"Local notes":
                raise OSError("Private rollback error")
            write(path, before, after, linked_file)
            if path == self.rules:
                raise RuntimeError("Private failure")

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "install", "--bundle", "core"]),
            patch.object(install, "ask", return_value="routing"),
            patch.object(install, "write_change", side_effect=fail_after_write),
            redirect_stdout(StringIO()) as output,
            self.assertRaisesRegex(SystemExit, "Could not verify rollback") as failure,
        ):
            install.main()

        self.assertNotIn("Private", str(failure.exception))
        self.assertNotIn("Set up Goblins", output.getvalue())
        self.assertTrue((self.codex / "goblins/SKILL.md").is_file())

    def test_mixed_managed_bundles_do_not_expand_or_adopt_custom_skills(self):
        previous = self.base / "previous"
        shutil.copytree(self.package, previous)
        for name in ("goblins/SKILL.md", "companions/pocock/pr/SKILL.md"):
            path = previous / name
            path.write_bytes(path.read_bytes() + b"Earlier text.\n")
        for provider, bundle in (("codex", "essentials"), ("claude-code", "core")):
            self.run_command(
                "--agent", provider, "--bundle", bundle, "--apply", source=previous
            )
        custom = self.claude / "pr/SKILL.md"
        custom.parent.mkdir()
        custom.write_bytes(b"My own skill")
        result = self.run_command("install")
        self.assertNotIn("?", result.stdout)
        self.assertEqual(
            (self.codex / "pr/SKILL.md").read_bytes(),
            (self.package / "companions/pocock/pr/SKILL.md").read_bytes(),
        )
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 18)
        self.assertEqual(len(list(self.claude.glob("*/SKILL.md"))), 2)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {custom: b"My own skill"})

    def test_unknown_alias_stops_explicit_activation_and_skips_public_routing(self):
        links = self.link_instructions(b"Local preferences\n")
        self.install_previous(links)
        (self.home / "CLAUDE.md").hardlink_to(self.rules)
        original = self.snapshot()
        result = self.run_command(
            "--agent", "codex", "claude-code", "--activate", "--apply", success=False
        )
        self.assertIn("hardlink", result.stderr.lower())
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertEqual(self.snapshot(), original)
        result = self.run_command("install")
        self.assertIn("check file links", result.stdout)
        self.assertNotIn("?", result.stdout)
        self.assert_linked(links + [self.home / "CLAUDE.md"], original[self.rules])
        self.assertEqual(
            (self.codex / "goblins/SKILL.md").read_bytes(),
            (self.package / "goblins/SKILL.md").read_bytes(),
        )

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
        for answers in ("no\n", "\n", "unknown\n", "details\nno\n"):
            with self.subTest(answers=answers):
                preview = self.run_command("install", answers=answers).stdout
                self.assertLess(
                    preview.index("Optional routing"), preview.index("Install?")
                )
                self.assertIn("skills only", preview)
                self.assertIn("cancel", preview)
                if answers.startswith("details"):
                    self.assertIn("SKILL.md", preview)
                    self.assertIn("routing policy", preview)
                    self.assertIn("not on PATH", preview)
                else:
                    self.assertNotIn("SKILL.md", preview)
                    self.assertEqual(preview.count("?"), 1)
                self.assertEqual(list(self.home.iterdir()), [])
        for arguments, answers in (
            ((), ""),
            (("--apply",), "yes\n"),
            (("--activate",), "routing\n"),
            (("--uninstall",), "yes\n"),
            (("--preview", "--apply"), "yes\n"),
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
                self.run_command("install", "--agent", provider, answers="yes\n")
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

    def test_compatible_clients_share_one_install_without_codex_routing(self):
        for client, command, label in (
            ("pi", "pi", "Pi"),
            ("antigravity", "agy", "Antigravity"),
            ("cursor", "cursor-agent", "Cursor"),
            ("opencode", "opencode", "OpenCode"),
            ("kiro", "kiro-cli", "Kiro"),
            ("muse", "muse", "Muse"),
            ("fx", "fx", "fx"),
        ):
            with self.subTest(provider=client):
                tool = self.base / (command + (".exe" if os.name == "nt" else ""))
                tool.touch()
                tool.chmod(0o755)
                self.environment["PATH"] = str(self.base)
                result = self.run_command("install", answers="yes\n")
                self.assertIn(label, result.stdout)
                self.assertNotIn("Codex", result.stdout)
                self.assertFalse(self.rules.exists())
                self.assertFalse(self.claude.exists())
                self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 45)
                self.run_command("--agent", client, "--bundle", "all", "--verify")
                self.run_command("install")
                self.run_command("--uninstall", "--apply")
                tool.unlink()

    def test_shared_clients_and_codex_do_not_duplicate_the_skill(self):
        result = self.run_command(
            "install", "--agent", "codex", "pi", "antigravity", answers="routing\n"
        )
        self.assertIn("Codex, Pi, Antigravity", result.stdout)
        self.assertEqual(len(list(self.home.rglob("SKILL.md"))), 45)
        self.assertTrue(self.rules.exists())
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse((self.home / ".pi").exists())
        self.run_command("--uninstall", "--apply")
        self.assertFalse(list(self.home.rglob("SKILL.md")))

    def test_update_requires_an_existing_install_for_each_selected_provider(self):
        self.run_command("install", "--agent", "codex", answers="yes\n")
        original = self.snapshot()
        self.run_command("update", "--agent", "codex", "claude-code", success=False)
        self.assertEqual(self.snapshot(), original)

    def test_update_expansion_is_explicit_and_only_applies_to_selected_provider(self):
        self.run_command(
            "--agent", "codex", "claude-code", "--bundle", "core", "--apply"
        )
        original = self.snapshot()
        flags = ("update", "--agent", "codex", "--bundle")
        preview = self.run_command(*flags, "all", answers="no\n").stdout
        self.assertIn("Apply these changes?", preview)
        self.assertEqual(self.snapshot(), original)
        self.run_command(*flags, "essentials", answers="yes\n")
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 18)
        self.run_command(*flags, "all", answers="yes\n")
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
        result = self.run_bootstrap("update")
        self.assertIn("custom companion", result.stdout)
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
        self.assertEqual(self.rules.read_bytes(), before[self.rules])
        self.assertEqual(
            (self.home / ".claude/CLAUDE.md").read_bytes(),
            before[self.home / ".claude/CLAUDE.md"],
        )
        upgraded = self.snapshot()
        repeat = self.run_bootstrap("update")
        self.assertNotIn("Apply these changes", repeat.stdout)
        self.assertIn("is already up to date.", repeat.stdout)
        self.assertEqual(self.snapshot(), upgraded)
        self.run_command(*flags, "--apply", "--previous", self.package, source=old)
        self.assertEqual(self.snapshot(), before)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_untracked_core_needs_a_matching_previous_release(self):
        old = self.make_legacy_core()
        shutil.copytree(old / "goblins", self.codex / "goblins")
        original = self.snapshot()
        for arguments in (
            (),
            ("--previous", self.package),
            ("--previous", self.base / "missing"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command("update", *arguments, success=False)
                if not arguments:
                    self.assertIn("--previous", result.stderr)
                self.assertEqual(self.snapshot(), original)
        self.run_command("update", "--previous", old)
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 1)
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
                self.run_command("update", success=False)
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
        self.run_command("update", "--bundle", "core", "--previous", old)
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
        self.run_command("update", "--bundle", "core", "--previous", old)
        for name in ASSETS:
            self.assertEqual(
                (self.codex / "goblins" / name).read_bytes(),
                (self.package / "goblins" / name).read_bytes(),
            )
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_local_changes_are_never_silently_replaced(self):
        self.run_command("install", "--agent", "codex", answers="routing\n")
        for path in (self.rules, self.codex / "goblins/SKILL.md"):
            with self.subTest(path=path):
                content = path.read_bytes()
                path.write_bytes(content + b"  Local edit\n")
                original = self.snapshot()
                if path == self.rules:
                    result = self.run_command("update")
                    self.assertIn("Kept your custom Goblins rules.", result.stdout)
                else:
                    self.run_command("update", success=False)
                self.assertEqual(self.snapshot(), original)
                path.write_bytes(content)
        custom = self.codex / "pr/SKILL.md"
        custom.write_bytes(b"My edited skill")
        original = self.snapshot()
        result = self.run_command("update")
        self.assertIn("custom companion", result.stdout)
        self.assertEqual(self.snapshot(), original)

    def test_preview_never_writes_or_prompts_for_fresh_or_managed_commands(self):
        for details in ((), ("--details",)):
            result = self.run_command(
                "install", "--preview", *details, answers="routing\n"
            )
            self.assertIn("Preview only.", result.stdout)
            self.assertNotIn("?", result.stdout)
            self.assertEqual("SKILL.md" in result.stdout, bool(details))
            self.assertEqual(list(self.home.iterdir()), [])
        links = self.link_instructions(b"Private header\n")
        self.install_previous(links)
        original = self.snapshot()
        for action in ("install", "update"):
            result = self.run_command(action, "--preview", "--details", answers="yes\n")
            self.assertIn("Preview only.", result.stdout)
            self.assertIn("update ", result.stdout)
            self.assertNotIn("?", result.stdout)
            self.assertEqual(self.snapshot(), original)

    def test_newer_release_blocks_implicit_downgrade(self):
        newer = shutil.copytree(self.package, self.base / "newer")
        skill = newer / "goblins/SKILL.md"
        skill.write_bytes(
            skill.read_bytes().replace(PUBLISHED_VERSION.encode(), b"0.10.0")
        )
        self.run_command("--agent", "codex", "--apply", source=newer)
        original = self.snapshot()
        for action in ("install", "update"):
            result = self.run_command(action, success=False)
            self.assertIn("newer", result.stderr)
            self.assertEqual(self.snapshot(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
