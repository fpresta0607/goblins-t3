"""Exercise the interactive commands in extracted releases and disposable homes."""

import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from base64 import b64decode
from contextlib import ExitStack, contextmanager, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from itertools import product
from pathlib import Path
from ssl import SSLCertVerificationError, SSLError
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release
from offline_github import OFFLINE_CURL

HELPERS = ("fill_status.py", "github_pulls.py", "fallback.md", "fallback.py")
ASSETS = ("icon.png", "status.html", *HELPERS)
ADDED_FILES = (
    *HELPERS,
    "shipping.md",
    "workflows/goblins-ship.ts",
    *install.TRIGGER_FILES,
    *install.REVIEW_FILES,
    *install.SHARED_WORK_FILES,
)
PUBLISHED_VERSION = "0.10.0"
PREVIOUS_RULE = """- In T3 Code, use `goblins` for direct project work, manager coordination and the optional private inbox.
  Keep direct tasks in their verified project and let managers split independent work into named T3 children.
  Global CEO routes substantive requests to the verified manager via `t3_thread_send` with `mode: "auto"`, reports the destination link and delivery state including queued, then ends the turn.
  No polling, thread waits or waiting on workers, review or CI unless the owner explicitly requests synchronous follow-through.
  Promote or create managers only with approval or a standing setup grant and require explicit approval for other new chats and schedules.
  Project managers or direct task owners report completion and blockers.
  Managers send all owner decisions to the configured private inbox, which uses `request_user_input_async` or `AskUserQuestion` unless away.
  Keep projects separate and leave secrets and approvals at source."""
PROMPT = "Apply these changes? [yes], [details], [N] cancel "
NEXT_STEP = 'Open T3 and say "Set up Goblins"'
KEPT_AUTOPILOT = "Kept your existing autopilot folder. To switch, move it out of skills and rerun the installer.\n"
REPLACED_AFK = "Replace managed afk with autopilot in shared skills, Claude Code.\n"
SKIPPED_CLAUDE = "Skipped Claude Code. Install skills in its custom folder manually."
DESIGN = "goblins-design/SKILL.md"
OLD_DESIGN = "rea-design/SKILL.md"
# The exact file every release from 0.1.0 through 0.2.6 installed.
OLD_DESIGN_BYTES = (
    (ROOT / "tests/fixtures/rea-design-0.2.4.md").read_text(encoding="utf-8").encode()
)
AUTOPILOT = "autopilot/SKILL.md"
OLD_AFK = "afk/SKILL.md"
# The exact file release 0.10.0 installed.
OLD_AFK_BYTES = (
    (ROOT / "tests/fixtures/afk-0.10.0.md").read_text(encoding="utf-8").encode()
)


def earlier_skill(skill):
    """Drop what a release without the later files could not mention."""
    names = b"|".join(
        re.escape(name.encode())
        for name in install.FALLBACK_FILES
        + install.TRIGGER_FILES
        + install.REVIEW_FILES
        + ("shipping.md",)
    )
    return re.sub(rb"(?m)^.*(?:" + names + rb").*\n", b"", skill)


def restore_afk(package):
    """Give the package the shortcut and the installer that releases up to 0.10.0 had."""
    folder = package / "companions/goblins/autopilot"
    folder.rename(folder.with_name("afk"))
    (package / "companions/goblins" / OLD_AFK).write_bytes(OLD_AFK_BYTES)
    installer = package / "install.py"
    content = installer.read_bytes()
    for current, earlier in (
        (b'LEGACY_AFK = "afk/SKILL.md"', b'LEGACY_AFK = "unused/SKILL.md"'),
        (b'"autopilot', b'"afk'),
    ):
        assert current in content
        content = content.replace(current, earlier)
    installer.write_bytes(content)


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

    def run_command(self, *arguments, answers="", source=None, success=True, umask=-1):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *arguments],
            cwd=source or self.package,
            env=self.environment,
            input=answers,
            capture_output=True,
            text=True,
            timeout=20,
            umask=umask,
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
        options=(),
    ):
        windows = os.name == "nt"
        script = ROOT / ("install.ps1" if windows else "install.sh")
        source = script.read_text(encoding="utf-8")
        version = release.NAME.removeprefix("goblins-")
        address = f"https://github.com/fpresta0607/goblins-t3/releases/download/v{version}/{release.NAME}.zip"
        mock = f"""def urlopen(address, timeout):
    expected = '{address}'
    assert address in (expected, expected + '.sha256')
    return open(address.split('/')[-1], 'rb')"""
        if not windows:
            curl = self.base / "curl"
            curl.write_text(OFFLINE_CURL.format(address=address), encoding="ascii")
            curl.chmod(0o755)
        elif not cut:
            self.assertEqual(source.count("from urllib.request import urlopen"), 1)
            source = source.replace("from urllib.request import urlopen", mock)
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
            if action != "install" or options:
                invocation = " ".join(
                    (f"& ([scriptblock]::Create({script_text}))", action, *options)
                )
            else:
                invocation = next(line for line in lines if url in line).replace(
                    f"irm {url}", script_text
                )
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
            if is_detached_pipe:
                command = [shutil.which("bash"), "-s", "--"]
                answers = source + answers
            if action != "install" or options:
                command.extend((action, *options))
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
        self.assertTrue(bash.startswith("#!/usr/bin/env bash\n{\n"))
        self.assertEqual(bash.find("\n}"), len(bash) - 2)
        powershell = (ROOT / "install.ps1").read_text(encoding="utf-8")
        body = bash.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        other = powershell.split("@'\n", 1)[1].split("\n'@", 1)[0]
        # Only the download step may differ, and it cannot skip the shared checks.
        starts = (
            "# Only this download step differs between install.sh and install.ps1.\n"
        )
        ends = "# Every step below is identical in install.sh and install.ps1.\n"
        for program in (body, other):
            self.assertEqual(program.count(starts), 1)
            self.assertEqual(program.count(ends), 1)
        before, rest = body.split(starts)
        download, checks = rest.split(ends)
        other_before, other_rest = other.split(starts)
        other_download, other_checks = other_rest.split(ends)
        self.assertEqual(before, other_before)
        self.assertEqual(checks, other_checks)
        self.assertNotEqual(download, other_download)
        for check in ("hashlib.sha256(data)", "!= layout", "extractall", "install.py"):
            self.assertIn(check, checks)
            self.assertNotIn(check, download + other_download)
        for text in ("--insecure", "'-k'", "unverified", "http://"):
            self.assertNotIn(text, body + other)
        names = sorted(f"{release.NAME}/{name}".encode() for name in release.FILES)
        self.assertIn(sha256(b"\0".join(names)).hexdigest(), body)
        self.assertFalse({"install.sh", "install.ps1"}.intersection(release.FILES))

    def test_bootstrap_consent_install_update_and_removal_for_both_providers(self):
        self.prepare_offline_download()
        for tool in ("codex", "claude"):
            path = self.base / (tool + ".cmd" if os.name == "nt" else tool)
            path.touch(mode=0o755)
        cancelled = self.run_bootstrap("install", "no\n")
        self.assertNotIn(NEXT_STEP, cancelled.stdout)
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

    def test_bootstrap_passes_the_design_option_through(self):
        self.prepare_offline_download()
        for tool in ("codex", "claude"):
            path = self.base / (tool + ".cmd" if os.name == "nt" else tool)
            path.touch(mode=0o755)
        for options in (
            ("--with",),
            ("--with", "autopilot"),
            ("--with", "goblins-design", "extra"),
            ("--bundle", "all"),
        ):
            with self.subTest(options=options):
                result = self.run_bootstrap("install", options=options, success=False)
                self.assertIn("--with goblins-design", result.stderr)
                self.assertEqual(self.snapshot(), {})
        self.run_bootstrap("install", "yes\n")
        for folder in (self.codex, self.claude):
            self.assertFalse((folder / DESIGN).exists())

        self.run_bootstrap("update", "yes\n", options=("--with", "goblins-design"))

        content = (self.package / "companions/goblins" / DESIGN).read_bytes()
        for folder in (self.codex, self.claude):
            self.assertEqual((folder / DESIGN).read_bytes(), content)
        preview = self.run_bootstrap("preview", options=("--with", "goblins-design"))
        self.assertIn("already up to date", preview.stdout)

    @unittest.skipUnless(os.name == "posix", "Bash installer requires a terminal")
    def test_bootstrap_full_pipe_without_a_terminal_cannot_grant_consent(self):
        for action, extra in (("install", ""), ("install", "\nyes\n"), ("update", "")):
            with self.subTest(action=action, extra=extra):
                result = self.run_bootstrap(
                    action, extra, is_detached_pipe=True, success=False
                )
                self.assertEqual(
                    result.stderr, "Run this command in an interactive terminal.\n"
                )
                self.assertEqual(result.stdout, "")
                self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "Bash installer requires a terminal")
    def test_bootstrap_preview_through_a_pipe_needs_no_terminal(self):
        self.prepare_offline_download()
        (self.base / "codex").touch(mode=0o755)
        for options, skills in (((), 45), (("--with", "goblins-design"), 46)):
            with self.subTest(options=options):
                result = self.run_bootstrap(
                    "preview", "\nyes\n", options=options, is_detached_pipe=True
                )
                self.assertEqual(result.stderr, "")
                self.assertIn(f"({skills} skills, ", result.stdout)
                self.assertTrue(
                    result.stdout.endswith("Preview only. No changes made.\n")
                )
                self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "PowerShell bootstrap parser")
    def test_bootstrap_cut_short_never_reaches_the_installation(self):
        result = self.run_bootstrap(
            "install", "both\nyes\nyes\n", cut=True, success=False
        )
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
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
        self.assertIn("connection to GitHub failed", failure.stderr)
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

    def test_bootstrap_rejects_failed_downloads_before_starting_installer(self):
        # Only PowerShell downloads with Python. test_bash_download.py covers curl.
        source = (ROOT / "install.ps1").read_text(encoding="ascii")
        program = self.base / "download.py"
        program.write_bytes(source.split("@'\n", 1)[1].split("\n'@", 1)[0].encode())
        archive = self.package.parent / f"{release.NAME}.zip"
        data = archive.read_bytes()
        checksum = archive.with_suffix(".zip.sha256").read_bytes()

        def response(content, *, missing=0, status=200):
            stream = BytesIO(content)
            stream.status = status
            stream.headers = {"Content-Length": str(len(content) + missing)}
            return stream

        def status(code):
            return HTTPError("https://github.com", code, "Failed", {}, BytesIO())

        failure = "^Goblins download failed"
        offline = "^The connection to GitHub failed"
        insecure = "^The secure connection to GitHub failed"
        missing = "^This Goblins release was not found"
        untrusted = SSLCertVerificationError(1, "CERTIFICATE_VERIFY_FAILED")
        for label, sidecar, body, error in (
            ("missing LF", response(checksum[:-1]), response(data), "SHA-256"),
            ("extra LF", response(checksum + b"\n"), response(data), "SHA-256"),
            ("leading space", response(b" " + checksum), response(data), "SHA-256"),
            ("short ZIP", response(checksum), response(data[:-1]), "SHA-256"),
            ("checksum size", response(checksum, missing=1), response(data), offline),
            ("ZIP size", response(checksum), response(data, missing=1), offline),
            ("large checksum", response(bytes(257)), None, "^Unexpected release size"),
            ("no host", URLError(OSError("No address")), None, offline),
            ("timeout", response(checksum), TimeoutError("Timed out"), offline),
            ("dropped", response(checksum), ConnectionResetError(), offline),
            ("certificate", URLError(untrusted), None, insecure),
            ("broken TLS", response(checksum), SSLError(1, "Bad record"), insecure),
            ("404 checksum", status(404), None, missing),
            ("404 ZIP", response(checksum), status(404), missing),
            ("503", status(503), None, failure),
            ("interrupted", response(checksum), KeyboardInterrupt(), "stopped"),
            ("206 checksum", response(checksum, status=206), response(data), failure),
            ("206 ZIP", response(checksum), response(data, status=206), failure),
        ):
            with self.subTest(label=label):
                with (
                    patch.dict(os.environ, self.environment, clear=True),
                    patch.object(sys, "argv", ["-c", "install"]),
                    patch("urllib.request.urlopen", side_effect=[sidecar, body]),
                    patch("subprocess.run") as launch,
                    self.assertRaisesRegex(SystemExit, error + ".*Nothing installed"),
                ):
                    runpy.run_path(str(program))
                launch.assert_not_called()
                self.assertEqual(list(self.home.iterdir()), [])
                for reply in (sidecar, body):
                    if isinstance(reply, HTTPError):
                        self.assertTrue(reply.closed)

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

    def prepare_previous_design(self, previous):
        (previous / "companions/goblins" / DESIGN).unlink()
        source = previous / "companions/rea" / OLD_DESIGN
        source.parent.mkdir(parents=True)
        source.write_bytes(OLD_DESIGN_BYTES)
        self.package = shutil.copytree(self.package, self.base / "current")
        return source

    def install_previous(self, links=(), *, bundle="core", version="0.2.2"):
        previous = self.base / "previous"
        shutil.copytree(self.package, previous)
        restore_afk(previous)
        skill = previous / "goblins/SKILL.md"
        skill.write_bytes(
            earlier_skill(skill.read_bytes()).replace(
                PUBLISHED_VERSION.encode(), version.encode()
            )
            + b"\nEarlier instructions\n"
        )
        for name in (
            install.FALLBACK_FILES
            + install.SHIPPING_FILES
            + install.TRIGGER_FILES
            + install.REVIEW_FILES
            + install.SHARED_WORK_FILES
        ):
            (previous / "goblins" / name).unlink()
        (previous / "goblins/workflows").rmdir()
        (previous / "goblins/shared").rmdir()
        installer = previous / "install.py"
        installer.write_bytes(
            re.sub(
                rb"(?ms)^(FALLBACK|SHIPPING|TRIGGER|REVIEW|SHARED_WORK)_FILES = \(.*?\)$",
                rb"\1_FILES = ()",
                installer.read_bytes(),
            )
        )
        (previous / "goblins/routing.txt").write_bytes(PREVIOUS_RULE.encode() + b"\n")
        self.run_command(
            "--agent",
            "codex",
            "claude-code",
            "--bundle",
            bundle,
            # Every release before 0.3.0 installed a design skill with its companions.
            *(() if bundle == "core" else ("--with", "goblins-design")),
            "--apply",
            source=previous,
        )
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        has_afk = version == "0.2.4"
        if not has_afk:
            for name in HELPERS:
                (previous / "goblins" / name).unlink(missing_ok=True)
            (previous / "companions/goblins/afk/SKILL.md").unlink()
        if bundle != "core":
            self.prepare_previous_design(previous)
        for key in list(state["files"]):
            path = self.home / key
            if path.parent.name == "goblins-design":
                old = path.parent.parent / OLD_DESIGN
                path.parent.rename(old.parent)
                old.write_bytes(OLD_DESIGN_BYTES)
                old_key = old.relative_to(self.home).as_posix()
                del state["files"][key]
                state["files"][old_key] = {
                    "aliases": [old_key],
                    "prior": None,
                    "digest": sha256(OLD_DESIGN_BYTES).hexdigest(),
                }
                state["folders"].remove(key.removesuffix("/SKILL.md"))
                state["folders"].append(old_key.removesuffix("/SKILL.md"))
            if not has_afk and (path.name in HELPERS or path.parent.name == "afk"):
                del state["files"][key]
                path.unlink()
                if path.parent.name == "afk":
                    state["folders"].remove(key.removesuffix("/SKILL.md"))
                    path.parent.rmdir()
        if links:
            original = self.rules.read_bytes()
            newline = "\r\n" if b"\r\n" in original else "\n"
            prefix = (
                newline if original.endswith(b"\n") else newline * 2 if original else ""
            )
            rule = PREVIOUS_RULE.replace("\n", newline)
            self.rules.write_bytes(original + (prefix + rule + newline).encode())
            aliases = sorted(
                path.relative_to(self.home).as_posix() for path in links[:2]
            )
            aliases.extend(
                sorted(sha256(os.fsencode(path)).hexdigest() for path in links[2:])
            )
            state["files"][aliases[0]] = {
                "rule": rule,
                "prior": "",
                "prefix": prefix,
                "suffix": newline,
                "aliases": aliases,
            }
        state["folders"].sort()
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        return previous

    def test_upgrade_and_rollback_preserve_five_links_until_legacy_removal(self):
        original = b"Local preferences\r\n"
        links = self.link_instructions(original)
        previous = self.install_previous(links)
        old = self.snapshot()
        receipt = self.home / install.RECEIPT
        entry = json.loads(old[receipt])["files"][".claude/CLAUDE.md"]

        output = self.run_command("install").stdout

        self.assertEqual(
            output,
            f"Update Goblins {PUBLISHED_VERSION} for Codex, Claude Code (84 skill files and a private receipt).\n"
            "Verified the installed files.\n"
            "Existing Goblins rules were left unchanged.\n"
            f"{NEXT_STEP}\n",
        )
        self.assert_linked(links, old[self.rules])
        self.assertEqual(
            json.loads(receipt.read_bytes())["files"][".claude/CLAUDE.md"], entry
        )
        installed = self.snapshot()
        for folder in (self.codex, self.claude):
            self.assertEqual(len(list(folder.glob("*/SKILL.md"))), 1)
            for name in install.CORE_FILES:
                self.assertEqual(
                    (folder / "goblins" / name).read_bytes(),
                    (self.package / "goblins" / name).read_bytes(),
                )
        for action in ("install", "update"):
            self.assertEqual(
                self.run_command(action).stdout,
                f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
            )
            self.assertEqual(self.snapshot(), installed)
        self.run_command(
            "--agent",
            "codex",
            "claude-code",
            "--bundle",
            "core",
            "--rollback",
            previous,
            "--apply",
        )
        self.assertEqual(self.snapshot(), old)
        preview = self.run_command("--uninstall").stdout
        self.assertIn(
            "Remove the old Goblins rule if unchanged: .claude/CLAUDE.md", preview
        )
        self.assertEqual(self.snapshot(), old)
        self.run_command("--uninstall", "--apply")
        self.assert_linked(links, original)
        self.assertEqual(self.snapshot(), dict.fromkeys(links, original))

    def test_upgrade_from_024_adds_the_fallback_files_and_rolls_back(self):
        for bundle in ("core", "essentials"):
            with self.subTest(bundle=bundle):
                previous = self.install_previous(bundle=bundle, version="0.2.4")
                old = self.snapshot()

                has_shortcut = bundle != "core"
                output = self.run_command(
                    "install", answers="yes\n" if has_shortcut else ""
                ).stdout

                count = 84 if has_shortcut else 80
                self.assertIn(f"({count} skill files and a private receipt)", output)
                self.assertEqual(output.count(PROMPT), has_shortcut)
                self.assertEqual(output.count(REPLACED_AFK), has_shortcut)
                for folder in (self.codex, self.claude):
                    for name in install.CORE_FILES:
                        self.assertEqual(
                            (folder / "goblins" / name).read_bytes(),
                            (self.package / "goblins" / name).read_bytes(),
                        )
                flags = ("--agent", "codex", "claude-code", "--bundle", bundle)
                self.run_command(*flags, "--verify")
                self.run_command(*flags, "--rollback", previous, "--apply")
                self.assertEqual(self.snapshot(), old)
                self.run_command(*flags, "--rollback", previous, "--verify")
                self.run_command("--uninstall", "--apply")
                self.assertEqual(self.snapshot(), {})
                shutil.rmtree(previous)

    def test_upgrade_from_025_to_090_replaces_changed_files_and_rolls_back(self):
        for version, notice in (
            ("0.2.5", "Goblins 0.2.5 adds fallback accounts for usage limits"),
            ("0.2.6", "Goblins 0.2.6 fixes the install command on Macs"),
            ("0.3.0", "Goblins 0.3.0 continues chats after a network outage"),
            ("0.3.1", "Goblins 0.3.1 continues work that waited for an account"),
            ("0.4.0", "Goblins 0.4.0 ships one change from build to live in one flow"),
            ("0.5.0", "Goblins 0.5.0 finishes work you can undo while you are away"),
            ("0.6.0", "Goblins 0.6.0 shows everything that needs you in one look"),
            ("0.7.0", "Goblins 0.7.0 gives new work to the account with the most room"),
            ("0.8.0", "Goblins 0.8.0 checks every change as hard as its risk needs"),
            ("0.9.0", "Goblins 0.9.0 lets your chats share what they know"),
        ):
            changed = {
                "SKILL.md": ("Release `0.10.0`.", f"Release `{version}`."),
                "schedules.md": (
                    "Goblins 0.10.0 spreads work over the room that is free",
                    notice,
                ),
            }
            previous = shutil.copytree(self.package, self.base / version)
            restore_afk(previous)
            for name, (current, earlier) in changed.items():
                path = previous / "goblins" / name
                content = path.read_bytes()
                self.assertEqual(content.count(current.encode()), 1)
                path.write_bytes(content.replace(current.encode(), earlier.encode()))
            for bundle in ("core", "essentials", "all"):
                with self.subTest(version=version, bundle=bundle):
                    flags = ("--agent", "codex", "claude-code", "--bundle", bundle)
                    self.run_command(*flags, "--apply", source=previous)
                    old = self.snapshot()

                    has_shortcut = bundle != "core"
                    output = self.run_command(
                        "install", answers="yes\n" if has_shortcut else ""
                    ).stdout

                    replaced = REPLACED_AFK if has_shortcut else ""
                    self.assertTrue(
                        output.startswith(replaced + "Update Goblins 0.10.0 for ")
                    )
                    count = 8 if has_shortcut else 4
                    self.assertIn(
                        f"({count} skill files and a private receipt)", output
                    )
                    self.assertEqual(output.count(PROMPT), has_shortcut)
                    for folder in (self.codex, self.claude):
                        for name in install.CORE_FILES:
                            self.assertEqual(
                                (folder / "goblins" / name).read_bytes(),
                                (self.package / "goblins" / name).read_bytes(),
                            )
                    self.run_command(*flags, "--verify")
                    self.run_command(*flags, "--rollback", previous, "--apply")
                    self.assertEqual(self.snapshot(), old)
                    self.run_command(*flags, "--rollback", previous, "--verify")
                    self.run_command("--uninstall", "--apply")
                    self.assertEqual(self.snapshot(), {})

    def test_skills_only_update_leaves_an_unrecorded_release_rule_unmanaged(self):
        self.install_previous()
        self.rules.parent.mkdir()
        original = PREVIOUS_RULE.encode()
        self.rules.write_bytes(original)

        result = self.run_command("install")

        self.assertIn("Existing Goblins rules were left unchanged.", result.stdout)
        self.assertNotIn("?", result.stdout)
        self.assertEqual(self.rules.read_bytes(), original)
        state = json.loads((self.home / install.RECEIPT).read_bytes())
        self.assertNotIn(".codex/AGENTS.md", state["files"])
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {self.rules: original})

    def link_symbolically(self, alias, target, *, is_directory=False):
        try:
            alias.symlink_to(target, target_is_directory=is_directory)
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

    def share_skills(self, provider):
        home = self.home / provider
        other = ".claude" if provider == ".agents" else ".agents"
        root = home / provider / "skills"
        link = home / other / "skills"
        root.mkdir(parents=True)
        link.parent.mkdir(parents=True)
        self.link_directory(link, root)
        self.environment.update(HOME=str(home), USERPROFILE=str(home))
        return home, root, link

    def share_recorded_skills(self, *names, unmanaged=()):
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        for root in (self.codex, self.claude):
            state["folders"].remove(root.relative_to(self.home).as_posix())
            state["folders"].remove(root.parent.name)
        for name in (*names, *unmanaged):
            physical = self.codex / name
            alias = self.claude / name
            for path in alias.iterdir():
                key = (physical / path.name).relative_to(self.home).as_posix()
                other = path.relative_to(self.home).as_posix()
                del state["files"][other]
                if name in unmanaged:
                    del state["files"][key]
                else:
                    state["files"][key]["aliases"] = [key, other]
                path.unlink()
            for folder in (physical, alias):
                state["folders"].remove(folder.relative_to(self.home).as_posix())
            alias.rmdir()
            self.link_symbolically(alias, physical, is_directory=True)
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())

    def test_files_without_a_record_stop_with_a_command_that_helps(self):
        cores = {
            self.home / folder / "skills/goblins" for folder in (".claude", ".agents")
        }
        for core in cores:
            shutil.copytree(self.package / "goblins", core)
            (core / "shared/store.py").write_text("own = 1\n", encoding="utf-8")
        while cores:
            before = self.snapshot()
            result = self.run_command("install", success=False)
            self.assertEqual(self.snapshot(), before)
            words, command = result.stderr.removesuffix("\n").rsplit("\n", 1)
            core = next(core for core in cores if str(core) in words)
            cores.remove(core)
            away = self.home / f"goblins-old-{core.parent.parent.name[1:]}"
            self.assertEqual(
                words,
                f"Setup stopped: Goblins files are already in {core}, but there is no record that this installer put them there. "
                "Some differ from this release and may hold your own changes, so nothing was changed.\n"
                "To go on, move that folder away with this command, then run the installer again:",
            )
            subprocess.run(
                command,
                shell=True,
                check=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=20,
            )
            self.assertEqual((away / "shared/store.py").read_text("utf-8"), "own = 1\n")
        self.run_command("install", answers="yes\n")

    def test_shared_core_preserves_independent_and_unmanaged_companions(self):
        previous = self.install_previous(bundle="all")
        unmanaged = list(install.companions("all"))[-16:]
        self.share_recorded_skills("goblins", unmanaged=unmanaged)
        (self.codex / unmanaged[0] / "SKILL.md").write_bytes(b"Custom companion")
        for root, other in ((self.codex, self.claude), (self.claude, self.codex)):
            folder = root / root.parent.name
            folder.mkdir()
            (folder / "SKILL.md").write_bytes(b"Unrelated skill")
            self.link_symbolically(other / folder.name, folder, is_directory=True)
        receipt = self.home / install.RECEIPT
        original = self.snapshot()
        records = json.loads(original[receipt])["files"]
        self.assertEqual(len(records), 64)
        self.assertEqual(sum(key.startswith(".agents/") for key in records), 36)
        links = [self.claude / name for name in ("goblins", *unmanaged)]
        links.extend((self.claude / ".agents", self.codex / ".claude"))
        identities = {path: path.lstat().st_ino for path in links}
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            output = stack.enter_context(redirect_stdout(StringIO()))
            stack.enter_context(
                patch.object(
                    sys, "argv", ["install.py", "update", "--with", "goblins-design"]
                )
            )
            forbidden = {self.rules, self.claude.parent / "CLAUDE.md"}
            forbidden.update(
                self.claude / "goblins" / name for name in install.CORE_FILES
            )
            forbidden.update(
                root / name / "SKILL.md"
                for root in (self.codex, self.claude)
                for name in (".agents", ".claude")
            )
            forbidden.update(self.claude / name / "SKILL.md" for name in unmanaged)
            attempts = self.guard_paths(stack, forbidden)
            consent = stack.enter_context(
                patch.object(install, "ask", return_value="yes")
            )
            install.main()
            consent.assert_called_once_with(PROMPT)
            self.assertEqual(attempts, [])

        self.assertEqual(
            output.getvalue(),
            "Replace managed rea-design with goblins-design in shared skills, Claude Code.\n"
            "Kept 1 custom companion file.\n"
            f"Update Goblins {PUBLISHED_VERSION} for Codex, Claude Code (48 skill files and a private receipt).\n"
            "Verified the installed files.\n"
            "Existing Goblins rules were left unchanged.\n"
            f"{NEXT_STEP}\n",
        )
        expected = dict(original)
        state = json.loads(original[receipt])
        for folder in (self.codex, self.claude):
            del expected[folder / OLD_DESIGN]
            content = (self.package / "companions/goblins" / DESIGN).read_bytes()
            expected[folder / DESIGN] = content
            prefix = folder.relative_to(self.home).as_posix()
            key = f"{prefix}/{DESIGN}"
            del state["files"][f"{prefix}/{OLD_DESIGN}"]
            state["files"][key] = {
                "aliases": [key],
                "prior": None,
                "digest": sha256(content).hexdigest(),
                "rea_design_folder": True,
            }
            state["folders"].remove(f"{prefix}/rea-design")
            state["folders"].append(f"{prefix}/goblins-design")
        state["folders"].sort()
        state["folders"].append(".agents/skills/goblins/shared")
        state["folders"].append(".agents/skills/goblins/workflows")
        for name in (*install.LEGACY_FILES, *ADDED_FILES):
            path = self.codex / "goblins" / name
            expected[path] = (self.package / "goblins" / name).read_bytes()
            key = path.relative_to(self.home).as_posix()
            if name in ADDED_FILES:
                state["files"][key] = {
                    "aliases": [key, f".claude/skills/goblins/{name}"],
                    "prior": None,
                }
            state["files"][key]["digest"] = sha256(expected[path]).hexdigest()
        for root in (self.codex, self.claude):
            path = root / "autopilot/SKILL.md"
            key = path.relative_to(self.home).as_posix()
            expected[path] = (
                self.package / "companions/goblins/autopilot/SKILL.md"
            ).read_bytes()
            state["files"][key] = {
                "aliases": [key],
                "digest": sha256(expected[path]).hexdigest(),
                "prior": None,
            }
            state["folders"].append(path.parent.relative_to(self.home).as_posix())
        state["folders"].sort()
        expected[receipt] = json.dumps(state, indent=2, sort_keys=True).encode()
        self.assertEqual(self.snapshot(), expected)
        self.assertEqual(
            self.run_command("install").stdout,
            "Kept 1 custom companion file.\n"
            f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
        )
        self.assertEqual(self.snapshot(), expected)
        flags = ("--agent", "codex", "claude-code", "--bundle", "all")
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.run_command(*flags, "--rollback", previous, "--verify")
        self.assertEqual(self.snapshot(), original)
        self.run_command("--uninstall", "--apply")
        for path in (receipt, *(self.home / key for key in records)):
            del original[path]
        self.assertEqual(self.snapshot(), original)
        self.assertEqual({path: path.lstat().st_ino for path in links}, identities)

    def test_shared_core_requires_both_providers_and_exact_recorded_aliases(self):
        self.install_previous()
        self.share_recorded_skills("goblins")
        receipt = self.home / install.RECEIPT
        original = self.snapshot()
        for client in ("codex", "claude-code", "pi"):
            with self.subTest(client=client):
                result = self.run_command("update", "--agent", client, success=False)
                self.assertIn("both providers", result.stderr)
                self.assertEqual(self.snapshot(), original)
        self.environment["CLAUDE_CONFIG_DIR"] = str(self.base / "custom")
        for args in (("install",), ("--uninstall", "--apply")):
            result = self.run_command(*args, success=False)
            self.assertIn("Cannot skip Claude Code", result.stderr)
            self.assertEqual(self.snapshot(), original)
        del self.environment["CLAUDE_CONFIG_DIR"]
        for change in ("missing", "single", "reversed", "duplicate"):
            with self.subTest(change=change):
                state = json.loads(original[receipt])
                key = ".agents/skills/goblins/setup.md"
                entry = state["files"][key]
                if change == "missing":
                    del state["files"][key]
                elif change == "single":
                    entry["aliases"] = [key]
                elif change == "reversed":
                    entry["aliases"].reverse()
                else:
                    state["files"][entry["aliases"][1]] = entry
                receipt.write_bytes(json.dumps(state).encode())
                before = self.snapshot()
                result = self.run_command("update", success=False)
                self.assertIn("receipt", result.stderr)
                self.assertEqual(self.snapshot(), before)
        receipt.write_bytes(original[receipt])
        target = self.codex / "goblins"
        self.link_symbolically(self.claude / "team", target, is_directory=True)
        result = self.run_command("install", success=False)
        self.assertIn("redirected destination", result.stderr)
        self.assertEqual(self.snapshot(), original)

    def test_design_rollback_to_0_2_4_keeps_autopilot_after_repeated_updates(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        old = self.codex / OLD_DESIGN
        new = self.codex / DESIGN
        receipt = self.home / install.RECEIPT
        original = self.snapshot()

        self.run_command("update", "--with", "goblins-design", answers="yes\n")
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback)
        source = self.package / "companions/goblins" / DESIGN
        source.write_bytes(source.read_bytes() + b"Updated design.\n")
        self.run_command("update")
        self.assertEqual(new.read_bytes(), source.read_bytes())
        self.assertTrue(
            json.loads(receipt.read_bytes())["files"][f".agents/skills/{DESIGN}"][
                "rea_design_folder"
            ]
        )
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_published_design_fingerprint_matches_the_released_file(self):
        self.assertTrue(OLD_DESIGN_BYTES.startswith(b"---\nname: rea-design\n"))
        self.assertIn(b"morluto", OLD_DESIGN_BYTES)
        self.assertEqual(
            sha256(OLD_DESIGN_BYTES).hexdigest(), install.LEGACY_DESIGN_SHA256
        )

    def test_fresh_install_adds_the_design_skill_only_when_asked(self):
        unmanaged = self.claude / DESIGN
        unmanaged.parent.mkdir(parents=True)
        unmanaged.write_bytes(
            b"---\nname: goblins-design\ndescription: Mine\n---\nMine\n"
        )
        mine = unmanaged.read_bytes()

        self.run_command("install", "--agent", "codex", "claude-code", answers="yes\n")

        self.assertFalse((self.codex / DESIGN).parent.exists())
        self.assertEqual(unmanaged.read_bytes(), mine)
        for folder in (self.codex, self.claude):
            self.assertTrue((folder / "autopilot/SKILL.md").is_file())
            self.assertEqual(
                len(list(folder.glob("*/SKILL.md"))), 45 + (folder == self.claude)
            )
        receipt = self.home / install.RECEIPT
        files = json.loads(receipt.read_bytes())["files"]
        self.assertFalse(any(key.endswith(DESIGN) for key in files))
        self.assertIn("already up to date", self.run_command("update").stdout)

        output = self.run_command("update", "--with", "goblins-design", answers="yes\n")

        content = (self.package / "companions/goblins" / DESIGN).read_bytes()
        self.assertEqual((self.codex / DESIGN).read_bytes(), content)
        self.assertEqual(unmanaged.read_bytes(), mine)
        self.assertIn("Kept 1 custom companion file.", output.stdout)
        files = json.loads(receipt.read_bytes())["files"]
        self.assertIn(f".agents/skills/{DESIGN}", files)
        self.assertNotIn(f".claude/skills/{DESIGN}", files)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {unmanaged: mine})

    def test_fresh_install_with_the_design_skill_records_it_for_both_providers(self):
        flags = ("--agent", "codex", "claude-code", "--with", "goblins-design")
        self.run_command(*flags, "--apply")

        content = (self.package / "companions/goblins" / DESIGN).read_bytes()
        files = json.loads((self.home / install.RECEIPT).read_bytes())["files"]
        for folder in (self.codex, self.claude):
            self.assertEqual((folder / DESIGN).read_bytes(), content)
            self.assertIn((folder / DESIGN).relative_to(self.home).as_posix(), files)
        self.run_command(*flags, "--verify")
        self.assertIn("already up to date", self.run_command("update").stdout)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {})

    def test_design_option_is_rejected_for_removal_and_unknown_skills(self):
        self.run_command("--agent", "codex", "--apply")
        original = self.snapshot()
        for arguments, error in (
            (("--uninstall", "--with", "goblins-design"), "Omit provider and setup"),
            (("install", "--with", "autopilot"), "invalid choice"),
            (("install", "--with"), "expected one argument"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command(*arguments, success=False)
                self.assertIn(error, result.stderr)
                self.assertEqual(self.snapshot(), original)

    def test_updates_keep_a_chosen_design_skill_edited_or_not(self):
        self.package = shutil.copytree(self.package, self.base / "current")
        self.run_command(
            "install",
            *("--agent", "codex", "claude-code", "--with", "goblins-design"),
            answers="yes\n",
        )
        edited = self.claude / DESIGN
        edited.write_bytes(edited.read_bytes() + b"My own checklist item.\n")
        mine = edited.read_bytes()
        source = self.package / "companions/goblins" / DESIGN
        source.write_bytes(source.read_bytes() + b"Updated design.\n")

        output = self.run_command("update").stdout

        self.assertEqual((self.codex / DESIGN).read_bytes(), source.read_bytes())
        self.assertEqual(edited.read_bytes(), mine)
        self.assertIn("Kept 1 custom companion file.", output)
        for bundle in ("core", "essentials", "all"):
            with self.subTest(bundle=bundle):
                self.run_command("update", "--bundle", bundle)
                self.assertEqual(
                    (self.codex / DESIGN).read_bytes(), source.read_bytes()
                )
                self.assertEqual(edited.read_bytes(), mine)
        (self.codex / DESIGN).unlink()
        self.assertIn("already up to date", self.run_command("update").stdout)
        self.assertFalse((self.codex / DESIGN).exists())
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {edited: mine})

    def test_rea_design_is_replaced_only_when_the_design_skill_is_chosen(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        original = self.snapshot()

        output = self.run_command("update", answers="yes\n").stdout

        self.assertNotIn("goblins-design", output)
        for folder in (self.codex, self.claude):
            self.assertEqual((folder / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)
            self.assertFalse((folder / DESIGN).parent.exists())
        output = self.run_command(
            "update", "--with", "goblins-design", answers="yes\n"
        ).stdout
        self.assertIn(
            "Replace managed rea-design with goblins-design in shared skills, Claude Code.",
            output,
        )
        for folder in (self.codex, self.claude):
            self.assertFalse((folder / OLD_DESIGN).parent.exists())
            self.assertTrue((folder / DESIGN).is_file())
        self.assertIn("already up to date", self.run_command("update").stdout)
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--with", "goblins-design", "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_update_respects_a_design_skill_deleted_before_the_upgrade(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        (self.codex / OLD_DESIGN).unlink()
        (self.codex / OLD_DESIGN).parent.rmdir()
        original = self.snapshot()
        key = f".agents/skills/{OLD_DESIGN}"

        output = self.run_command("update", answers="yes\n").stdout

        self.assertNotIn("goblins-design", output)
        self.assertFalse((self.codex / DESIGN).exists())
        self.assertFalse((self.claude / DESIGN).exists())
        self.assertEqual((self.claude / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)
        files = json.loads((self.home / install.RECEIPT).read_bytes())["files"]
        self.assertIn(key, files)
        self.assertNotIn(f".agents/skills/{DESIGN}", files)
        self.assertIn("already up to date", self.run_command("update").stdout)
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(self.snapshot(), original)
        self.run_command("update", answers="yes\n")
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {})
        self.assertFalse(self.codex.exists())

    def test_update_respects_a_design_skill_deleted_after_the_upgrade(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        self.run_command("update", "--with", "goblins-design", answers="yes\n")
        new = self.codex / DESIGN
        new.unlink()
        deleted = self.snapshot()
        skill = self.package / "goblins/inbox.md"
        original = skill.read_bytes()

        self.assertIn("already up to date", self.run_command("update").stdout)
        self.assertEqual(self.snapshot(), deleted)
        skill.write_bytes(original + b"Later guidance.\n")
        self.run_command("update")
        self.assertFalse(new.exists())
        same = ("--agent", "codex", "claude-code", "--rollback", self.package)
        self.run_command(*same, "--apply")
        self.run_command(*same, "--verify")
        self.assertFalse(new.exists())

        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertFalse(new.parent.exists())
        self.assertFalse((self.codex / OLD_DESIGN).exists())
        self.assertEqual((self.claude / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)
        state = json.loads((self.home / install.RECEIPT).read_bytes())
        for name in (DESIGN, OLD_DESIGN):
            self.assertNotIn(f".agents/skills/{name}", state["files"])
            self.assertNotIn(
                f".agents/skills/{name}".removesuffix("/SKILL.md"), state["folders"]
            )
        self.run_command("update", answers="yes\n")
        self.assertFalse(new.exists())
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {})

    def test_removal_accepts_a_deleted_design_skill(self):
        self.run_command("--agent", "codex", "--with", "goblins-design", "--apply")
        (self.codex / DESIGN).unlink()

        self.run_command("--uninstall", "--apply")

        self.assertEqual(self.snapshot(), {})
        self.assertFalse(self.codex.exists())

    def test_choosing_the_design_skill_again_restores_a_deleted_one(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        old = self.codex / OLD_DESIGN
        old.unlink()
        original = self.snapshot()

        preview = self.run_command("update", "--with", "goblins-design", "--preview")
        self.assertNotIn(PROMPT, preview.stdout)
        self.assertEqual(self.snapshot(), original)
        self.run_command("update", "--with", "goblins-design", answers="yes\n")

        content = (self.package / "companions/goblins" / DESIGN).read_bytes()
        self.assertEqual((self.codex / DESIGN).read_bytes(), content)
        self.assertFalse(old.parent.exists())
        files = json.loads((self.home / install.RECEIPT).read_bytes())["files"]
        self.assertNotIn(f".agents/skills/{OLD_DESIGN}", files)
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertFalse(old.exists())
        self.assertFalse((self.codex / DESIGN).exists())

    def test_rollback_verification_rejects_a_changed_design_skill(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        self.run_command("update", "--with", "goblins-design", answers="yes\n")
        rollback = (
            "--agent",
            "codex",
            "claude-code",
            "--rollback",
            previous,
            "--with",
            "goblins-design",
        )
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        for folder in (self.codex, self.claude):
            with self.subTest(folder=folder):
                old = folder / OLD_DESIGN
                old.write_bytes(OLD_DESIGN_BYTES + b"Tampered")
                changed = self.snapshot()
                result = self.run_command(*rollback, "--verify", success=False)
                self.assertIn("differs from the reviewed bundle", result.stderr)
                self.run_command(*rollback, "--apply")
                self.assertEqual(self.snapshot(), changed)
                old.write_bytes(OLD_DESIGN_BYTES)
        self.run_command(*rollback, "--verify")

    def test_upgrade_succeeds_when_the_old_design_folder_cannot_be_removed(self):
        self.install_previous(bundle="essentials", version="0.2.4")
        folder = (self.codex / OLD_DESIGN).parent
        output = StringIO()
        remove = Path.rmdir

        def rmdir(path):
            if path == folder:
                raise PermissionError(13, "The folder is in use", str(path))
            remove(path)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(
                sys, "argv", ["install.py", "update", "--with", "goblins-design"]
            ),
            patch.object(install, "ask", return_value="yes"),
            patch.object(Path, "rmdir", rmdir),
            redirect_stdout(output),
        ):
            install.main()

        self.assertIn(f"Could not remove the folder {folder}.", output.getvalue())
        self.assertIn("Verified the installed files.", output.getvalue())
        self.assertFalse((self.claude / OLD_DESIGN).parent.exists())
        self.assertEqual(list(folder.iterdir()), [])
        self.assertIn("already up to date", self.run_command("update").stdout)

    @contextmanager
    def hold_folder(self, folder):
        with subprocess.Popen(
            [sys.executable, "-c", "print(flush=True); input()"],
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as process:
            process.stdout.readline()
            try:
                yield
            finally:
                process.communicate(b"\n")

    @unittest.skipUnless(os.name == "nt", "Windows locks a process's folder")
    def test_removal_finishes_rule_cleanup_while_a_process_uses_a_skill_folder(self):
        for scenario in ("intact rule", "edited rule", "personal file"):
            with self.subTest(scenario=scenario):
                self.setUp()
                original = b"Local preferences\n"
                links = self.link_instructions(original)
                self.install_previous(links)
                held = self.codex / "goblins"
                expected = original
                if scenario == "edited rule":
                    expected = self.rules.read_bytes().replace(b"direct", b"my own")
                    self.rules.write_bytes(expected)
                notes = held / "notes.md"
                if scenario == "personal file":
                    notes.write_bytes(b"Personal notes")

                with self.hold_folder(held):
                    output = self.run_command("--uninstall", "--apply").stdout

                self.assert_linked(links, expected)
                self.assertFalse((self.home / install.RECEIPT).exists())
                self.assertFalse(self.claude.exists())
                self.assertEqual(
                    list(held.iterdir()), [notes] if notes.exists() else []
                )
                for folder in (held, self.codex):
                    self.assertIn(f"Could not remove the folder {folder}.", output)
                self.assertNotIn(f"folder {self.codex.parent}.", output)
                self.assertEqual(
                    "Skipped legacy cleanup" in output, scenario == "edited rule"
                )
                if scenario == "personal file":
                    self.assertEqual(notes.read_bytes(), b"Personal notes")

    @unittest.skipUnless(os.name == "nt", "Windows locks a process's folder")
    def test_upgrade_succeeds_while_a_process_uses_the_old_design_folder(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        original = self.snapshot()
        folder = (self.codex / OLD_DESIGN).parent
        with self.hold_folder(folder):
            result = self.run_command(
                "update", "--with", "goblins-design", answers="yes\n"
            )

        self.assertIn(f"Could not remove the folder {folder}.", result.stdout)
        self.assertTrue((self.codex / DESIGN).is_file())
        self.assertEqual(list(folder.iterdir()), [])
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_design_replacement_requires_consent_and_recovers_after_interrupt(self):
        previous = self.install_previous(bundle="essentials")
        old = self.codex / OLD_DESIGN
        new = self.codex / DESIGN
        receipt = self.home / install.RECEIPT
        (old.parent / "notes").write_bytes(b"Personal notes")
        original = self.snapshot()
        args = ("update", "--agent", "codex", "--with", "goblins-design")

        preview = self.run_command(*args, "--preview", "--details").stdout
        self.assertIn(
            "Replace managed rea-design with goblins-design in shared skills.", preview
        )
        self.assertIn(f"remove {old}", preview)
        self.assertIn(f"create {new}", preview)
        self.assertNotIn(PROMPT, preview)
        self.assertIn("Cancelled", self.run_command(*args, answers="no\n").stdout)
        self.assertEqual(self.snapshot(), original)
        write = install.write_change

        def interrupt(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if path == target and after != original.get(path):
                raise KeyboardInterrupt

        for target in (new, old, receipt):
            with (
                self.subTest(target=target),
                patch.dict(os.environ, self.environment, clear=True),
                patch.object(sys, "argv", ["install.py", *args]),
                patch.object(install, "ask", return_value="yes"),
                patch.object(install, "write_change", interrupt),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(SystemExit, "Interrupted.*rolled back"):
                    install.main()
                self.assertEqual(self.snapshot(), original)
                self.assertFalse(new.parent.exists())

        self.run_command(*args, answers="yes\n")
        self.assertFalse(old.exists())
        self.assertEqual((self.claude / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)
        rollback = ("--agent", "codex", "--rollback", previous)
        for path in (new, old, previous / "companions/rea" / OLD_DESIGN):
            with self.subTest(edited=path):
                saved = path.read_bytes() if path.exists() else None
                path.write_bytes(b"Personal copy")
                edited = self.snapshot()
                self.run_command(*rollback, "--apply", success=False)
                self.assertEqual(self.snapshot(), edited)
                if saved is None:
                    path.unlink()
                else:
                    path.write_bytes(saved)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_design_preserves_edited_unrelated_and_unmanaged_copies_on_removal(self):
        previous = self.install_previous(bundle="essentials")
        edited = self.codex / OLD_DESIGN
        unrelated = self.claude / OLD_DESIGN
        existing = self.claude / DESIGN
        edited.write_bytes(OLD_DESIGN_BYTES + b"Local edit")
        unrelated.write_bytes(b"Another design skill")
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        key = unrelated.relative_to(self.home).as_posix()
        state["files"][key]["digest"] = sha256(unrelated.read_bytes()).hexdigest()
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        existing.parent.mkdir()
        existing.write_bytes(
            b"---\nname: goblins-design\ndescription: Local\n---\nUnmanaged copy\n"
        )
        (previous / "companions/goblins" / DESIGN).write_bytes(existing.read_bytes())
        original = self.snapshot()

        flags = ("--agent", "codex", "claude-code", "--with", "goblins-design")
        result = self.run_command(*flags, "--previous", previous, "--apply")
        self.assertIn(
            "Keep rea-design and add goblins-design in shared skills.", result.stdout
        )
        for path in (edited, unrelated, existing):
            self.assertEqual(path.read_bytes(), original[path])
        records = json.loads(receipt.read_bytes())["files"]
        self.assertNotIn(existing.relative_to(self.home).as_posix(), records)
        ambiguous = self.snapshot()
        self.run_command(*flags, "--rollback", previous, "--apply", success=False)
        self.assertEqual(self.snapshot(), ambiguous)
        (previous / "companions/goblins" / DESIGN).unlink()
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertEqual(self.snapshot(), original)
        self.run_command("update", "--with", "goblins-design", answers="yes\n")
        new = self.codex / DESIGN
        new.write_bytes(b"New design with local edits")
        preserved = {
            path: path.read_bytes() for path in (edited, unrelated, existing, new)
        }
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), preserved)

    def test_a_recorded_rea_design_alone_never_selects_the_design_skill(self):
        previous = self.install_previous(bundle="essentials")
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        for key in list(state["files"]):
            if "/goblins/" not in key and key != f".agents/skills/{OLD_DESIGN}":
                del state["files"][key]
                state["folders"].remove(key.removesuffix("/SKILL.md"))
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        original = self.snapshot()

        self.run_command("update", "--bundle", "core")
        self.assertTrue((self.codex / OLD_DESIGN).is_file())
        self.assertFalse((self.codex / DESIGN).exists())
        self.assertIn("already up to date", self.run_command("install").stdout)
        self.assertTrue((self.codex / OLD_DESIGN).is_file())
        self.assertFalse((self.codex / DESIGN).exists())
        self.run_command(
            "install", "--agent", "codex", "--with", "goblins-design", answers="yes\n"
        )
        self.assertTrue((self.codex / DESIGN).is_file())
        self.assertFalse((self.codex / OLD_DESIGN).exists())
        self.assertFalse((self.claude / DESIGN).exists())
        self.assertFalse((self.codex / "autopilot").exists())
        self.assertIn("already up to date", self.run_command("update").stdout)
        self.run_command(
            "--agent", "codex", "claude-code", "--rollback", previous, "--apply"
        )
        self.assertEqual(self.snapshot(), original)
        self.run_command("--uninstall", "--apply")
        self.assertEqual((self.claude / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)

    def test_linked_design_folder_stops_before_consent(self):
        self.install_previous(bundle="essentials")
        self.share_recorded_skills("rea-design")
        original = self.snapshot()
        result = self.run_command(
            "update", "--with", "goblins-design", answers="yes\n", success=False
        )
        self.assertIn("linked rea-design", result.stderr)
        self.assertNotIn(PROMPT, result.stdout)
        self.assertEqual(self.snapshot(), original)

    def test_update_respects_a_design_skill_deleted_from_a_linked_folder(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        self.share_recorded_skills("rea-design")
        (self.codex / OLD_DESIGN).unlink()
        original = self.snapshot()

        self.run_command("update", answers="yes\n")

        for folder in (self.codex, self.claude):
            self.assertFalse((folder / DESIGN).exists())
        rollback = ("--agent", "codex", "claude-code", "--rollback", previous)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(self.snapshot(), original)

    def test_removal_does_not_discard_a_design_backup_after_an_edit(self):
        self.install_previous(bundle="essentials")
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        state["files"][f".agents/skills/{OLD_DESIGN}"]["prior"] = "Original copy"
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        (self.codex / OLD_DESIGN).write_bytes(b"Later edits")
        original = self.snapshot()

        result = self.run_command("--uninstall", "--apply", success=False)

        self.assertIn("rea-design", result.stderr)
        self.assertEqual(self.snapshot(), original)

    def test_fresh_install_never_claims_matching_design_files_or_invents_a_predecessor(
        self,
    ):
        previous = shutil.copytree(self.package, self.base / "previous")
        self.prepare_previous_design(previous)
        skill = previous / "goblins/SKILL.md"
        skill.write_bytes(
            skill.read_bytes().replace(PUBLISHED_VERSION.encode(), b"0.2.3")
        )
        old = self.codex / OLD_DESIGN
        old.parent.mkdir(parents=True)
        old.write_bytes(OLD_DESIGN_BYTES)
        new = self.codex / DESIGN
        new.parent.mkdir()
        new.write_bytes((self.package / "companions/goblins" / DESIGN).read_bytes())
        original = self.snapshot()

        flags = ("--agent", "codex", "claude-code", "--with", "goblins-design")
        self.run_command(*flags, "--apply")
        receipt = self.home / install.RECEIPT
        records = json.loads(receipt.read_bytes())["files"]
        for path in (new, old):
            self.assertNotIn(path.relative_to(self.home).as_posix(), records)
        self.assertTrue((self.claude / DESIGN).is_file())
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertFalse((self.claude / OLD_DESIGN).exists())
        self.assertFalse((self.claude / DESIGN).exists())
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_unmanaged_empty_autopilot_survives_install_verify_repeat_and_removal(self):
        folder = self.codex / "autopilot"
        folder.mkdir(parents=True)
        flags = ("--agent", "codex", "--bundle", "essentials")
        summary = (
            KEPT_AUTOPILOT
            + f"Install Goblins {PUBLISHED_VERSION} for Codex (17 skills, 64 files and a private receipt).\n"
        )

        preview = self.run_command("install", *flags, "--preview")
        self.assertEqual(preview.stdout, summary + "Preview only. No changes made.\n")
        self.assertEqual(self.snapshot(), {})
        result = self.run_command("install", *flags, answers="yes\n")
        self.assertEqual(
            result.stdout,
            summary + f"{PROMPT}\nVerified the installed files.\n{NEXT_STEP}\n",
        )
        self.assertEqual(list(folder.iterdir()), [])
        receipt = self.home / install.RECEIPT
        self.assertNotIn("skills/autopilot", receipt.read_text(encoding="utf-8"))
        before = self.snapshot()
        self.run_command(*flags, "--verify")
        for action in ("install", "update"):
            self.assertEqual(
                self.run_command(action).stdout,
                KEPT_AUTOPILOT + f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
            )
        self.assertEqual(self.snapshot(), before)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(list(folder.iterdir()), [])
        self.assertEqual(self.snapshot(), {})

    def test_custom_autopilot_in_both_roots_is_skipped_without_reading_either_file(self):
        identical = self.codex / "autopilot/SKILL.md"
        identical.parent.mkdir(parents=True)
        identical.write_bytes(
            (self.package / "companions/goblins/autopilot/SKILL.md").read_bytes()
        )
        notes = self.claude / "autopilot/notes.txt"
        notes.parent.mkdir(parents=True)
        notes.write_bytes(b"Private")
        original = self.snapshot()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(
                patch.object(
                    sys,
                    "argv",
                    ["install.py", "install", "--agent", "codex", "claude-code"],
                )
            )
            stack.enter_context(patch.object(install, "ask", return_value="yes"))
            output = stack.enter_context(redirect_stdout(StringIO()))
            attempts = self.guard_paths(
                stack, {identical, notes, notes.with_name("SKILL.md")}
            )
            install.main()
            self.assertEqual(attempts, [])

        self.assertEqual(
            output.getvalue(),
            KEPT_AUTOPILOT
            + f"Install Goblins {PUBLISHED_VERSION} for Codex, Claude Code (44 skills, 182 files and a private receipt).\n"
            + f"Verified the installed files.\n{NEXT_STEP}\n",
        )
        receipt = self.home / install.RECEIPT
        self.assertNotIn("skills/autopilot", receipt.read_text(encoding="utf-8"))
        self.run_command(
            "--agent", "codex", "claude-code", "--bundle", "all", "--verify"
        )
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), original)

    def test_partial_selection_offers_only_autopilot_after_owner_moves_it_out(self):
        personal = self.codex / "autopilot"
        personal.mkdir(parents=True)
        other = self.codex / "pr"
        other.mkdir()
        (other / "SKILL.md").write_bytes(b"Personal PR skill")
        flags = ("--agent", "codex", "--bundle", "essentials")
        result = self.run_command("install", *flags, answers="yes\n")
        self.assertIn(KEPT_AUTOPILOT + "Kept 1 custom companion file.\n", result.stdout)
        personal.rename(self.base / "personal")
        other.rename(self.base / "other")
        original = self.snapshot()
        update = f"Update Goblins {PUBLISHED_VERSION} for Codex (1 skill file and a private receipt).\n"
        for command in ("install", "update"):
            declined = self.run_command(command, answers="no\n")
            self.assertEqual(
                declined.stdout, update + PROMPT + "\nCancelled. No changes made.\n"
            )
            self.assertEqual(self.snapshot(), original)
            self.assertFalse(personal.exists())
        result = self.run_command("update", answers="yes\n")
        self.assertIn(update + PROMPT, result.stdout)
        self.assertEqual(
            (personal / "SKILL.md").read_bytes(),
            (self.package / "companions/goblins/autopilot/SKILL.md").read_bytes(),
        )
        self.assertFalse(other.exists())
        self.assertEqual(
            self.run_command("update").stdout,
            f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
        )
        self.run_command("--uninstall", "--apply")
        self.assertFalse(personal.exists())
        self.assertFalse(other.exists())

    def test_shared_core_only_adds_helpers_to_an_intact_previous_receipt(self):
        self.install_previous()
        self.share_recorded_skills("goblins")
        helper = self.codex / "goblins" / HELPERS[0]
        helper.write_bytes((self.package / "goblins" / helper.name).read_bytes())
        occupied = self.snapshot()
        self.run_command("update", success=False)
        self.assertEqual(self.snapshot(), occupied)
        helper.unlink()
        self.run_command("update")
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        for name in HELPERS:
            del state["files"][f".agents/skills/goblins/{name}"]
            (helper.parent / name).unlink()
            receipt.write_bytes(json.dumps(state).encode())
            before = self.snapshot()
            self.run_command("update", success=False)
            self.assertEqual(self.snapshot(), before)

    def test_edited_and_unowned_autopilot_are_preserved_even_with_previous(self):
        draft = b"---\nname: autopilot\ndescription: Local\n---\nKeep this.\n"
        custom = self.codex / "autopilot/SKILL.md"
        custom.parent.mkdir(parents=True)
        custom.write_bytes(draft)
        previous = shutil.copytree(self.package, self.base / "previous")
        prior = previous / "companions/goblins/autopilot/SKILL.md"
        prior.write_bytes(draft)
        flags = ("--agent", "codex", "claude-code", "--previous", previous)
        preview = self.run_command(
            "install", *flags, "--bundle", "essentials", "--preview"
        )
        self.assertEqual(preview.stdout.count(KEPT_AUTOPILOT), 1)
        self.assertIn("18 skills, 129 files", preview.stdout)
        result = self.run_command(*flags, "--apply")
        self.assertEqual(result.stdout.count(KEPT_AUTOPILOT), 1)
        self.assertEqual(custom.read_bytes(), draft)
        receipt = self.home / install.RECEIPT
        self.assertNotIn(
            ".agents/skills/autopilot/SKILL.md", json.loads(receipt.read_bytes())["files"]
        )
        managed = self.claude / "autopilot/SKILL.md"
        bundled = managed.read_bytes()
        managed.write_bytes(draft)
        original = self.snapshot()
        result = self.run_command("update")
        self.assertIn(KEPT_AUTOPILOT + "Kept 1 custom companion file.\n", result.stdout)
        self.run_command(*flags, "--apply")
        self.run_command("--agent", "claude-code", "--verify", success=False)
        self.run_command("--uninstall", "--apply", success=False)
        self.assertEqual(self.snapshot(), original)
        managed.write_bytes(bundled)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {custom: draft})

    def install_0_10_0(self, *agents, bundle="essentials"):
        previous = shutil.copytree(self.package, self.base / "0.10.0")
        restore_afk(previous)
        flags = ("--agent", *agents, "--bundle", bundle)
        self.run_command(*flags, "--apply", source=previous)
        return previous, flags

    def test_update_replaces_an_unchanged_afk_and_rolls_back(self):
        for agents, locations in (
            (("codex",), "shared skills"),
            (("claude-code",), "Claude Code"),
            (("codex", "claude-code"), "shared skills, Claude Code"),
        ):
            for bundle in ("essentials", "all"):
                with self.subTest(agents=agents, bundle=bundle):
                    previous, flags = self.install_0_10_0(*agents, bundle=bundle)
                    roots = [
                        self.home / install.PROVIDERS[agent][0] for agent in agents
                    ]
                    for root in roots:
                        self.assertEqual((root / OLD_AFK).read_bytes(), OLD_AFK_BYTES)
                    old = self.snapshot()
                    replaced = f"Replace managed afk with autopilot in {locations}.\n"

                    self.run_command(*flags, "--verify", success=False)
                    preview = self.run_command(
                        "update", "--preview", "--details"
                    ).stdout
                    self.assertEqual(preview.count(replaced), 1)
                    self.assertNotIn(PROMPT, preview)
                    for root in roots:
                        self.assertIn(f"remove {root / OLD_AFK}", preview)
                        self.assertIn(f"create {root / AUTOPILOT}", preview)
                    self.run_command("update", answers="no\n")
                    self.assertEqual(self.snapshot(), old)

                    output = self.run_command("update", answers="yes\n").stdout

                    self.assertEqual(output.count(replaced), 1)
                    self.assertEqual(output.count(PROMPT), 1)
                    new = self.snapshot()
                    receipt = self.home / install.RECEIPT
                    shortcut = (
                        self.package / "companions/goblins" / AUTOPILOT
                    ).read_bytes()
                    self.assertEqual(
                        {
                            path: content
                            for path, content in new.items()
                            if path != receipt
                        },
                        {
                            path: content
                            for path, content in old.items()
                            if path != receipt and path.parent.name != "afk"
                        }
                        | {root / AUTOPILOT: shortcut for root in roots},
                    )
                    self.assertNotIn(b"skills/afk", new[receipt])
                    self.assertFalse(any((root / "afk").exists() for root in roots))
                    self.run_command(*flags, "--verify")
                    for command in ("install", "update"):
                        self.assertEqual(
                            self.run_command(command).stdout,
                            f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
                        )
                    self.assertEqual(self.snapshot(), new)

                    self.run_command(*flags, "--rollback", previous, "--apply")
                    self.assertEqual(self.snapshot(), old)
                    self.assertFalse(
                        any((root / "autopilot").exists() for root in roots)
                    )
                    self.run_command(*flags, "--rollback", previous, "--verify")
                    self.run_command("update", answers="yes\n")
                    self.assertEqual(self.snapshot(), new)
                    self.run_command("--uninstall", "--apply")
                    self.assertEqual(self.snapshot(), {})
                    self.assertFalse(any(root.exists() for root in roots))
                    shutil.rmtree(previous)

    def test_update_replaces_afk_in_linked_skill_folders(self):
        previous = shutil.copytree(self.package, self.base / "0.10.0")
        restore_afk(previous)
        flags = ("--agent", "codex", "claude-code", "--bundle", "essentials")
        for provider in (".agents", ".claude"):
            with self.subTest(provider=provider):
                home, root, link = self.share_skills(provider)
                self.run_command(*flags, "--apply", source=previous)
                old = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}

                output = self.run_command("update", answers="yes\n").stdout

                self.assertEqual(output.count(REPLACED_AFK), 1)
                self.assertFalse((root / "afk").exists())
                self.assertEqual(
                    (link / AUTOPILOT).read_bytes(),
                    (self.package / "companions/goblins" / AUTOPILOT).read_bytes(),
                )
                files = json.loads((home / install.RECEIPT).read_bytes())["files"]
                self.assertNotIn(f"{provider}/skills/{OLD_AFK}", files)
                self.assertEqual(
                    files[f"{provider}/skills/{AUTOPILOT}"]["aliases"],
                    [f".agents/skills/{AUTOPILOT}", f".claude/skills/{AUTOPILOT}"],
                )
                self.run_command(*flags, "--verify")
                self.run_command(*flags, "--rollback", previous, "--apply")
                self.assertEqual(
                    {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}, old
                )
                self.run_command("update", answers="yes\n")
                self.run_command("--uninstall", "--apply")
                self.assertTrue(link.samefile(root))
                self.assertEqual(list(root.iterdir()), [])

    def test_update_replaces_an_afk_folder_that_both_providers_share(self):
        previous, flags = self.install_0_10_0("codex", "claude-code")
        self.share_recorded_skills("afk")
        old = self.snapshot()
        self.run_command("update", "--agent", "codex", success=False)
        self.assertEqual(self.snapshot(), old)

        output = self.run_command("update", answers="yes\n").stdout

        self.assertEqual(output.count(REPLACED_AFK), 1)
        # The folder and the link to it were there before Goblins.
        self.assertEqual(list((self.claude / "afk").iterdir()), [])
        for root in (self.codex, self.claude):
            self.assertTrue((root / AUTOPILOT).is_file())
        self.run_command(*flags, "--verify")
        self.assertIn("already up to date", self.run_command("update").stdout)
        updated = self.snapshot()
        rollback = (*flags, "--rollback", previous, "--apply")
        refused = self.run_command(*rollback, success=False)
        self.assertIn(str(self.claude / "afk"), refused.stderr)
        self.assertEqual(self.snapshot(), updated)
        (self.claude / "afk").unlink()
        self.run_command(*rollback)
        for root in (self.codex, self.claude):
            self.assertEqual((root / OLD_AFK).read_bytes(), OLD_AFK_BYTES)
            self.assertFalse((root / "autopilot").exists())

    def test_update_keeps_an_edited_afk_and_says_so_in_one_line(self):
        for has_both in (False, True):
            with self.subTest(has_both=has_both):
                agents = ("codex", "claude-code") if has_both else ("codex",)
                previous, flags = self.install_0_10_0(*agents)
                edited = self.codex / OLD_AFK
                edited.write_bytes(b"Personal edit")
                old = self.snapshot()
                kept = "Kept your edited afk folder in shared skills. autopilot replaces it.\n"

                output = self.run_command("update", answers="yes\n").stdout

                self.assertEqual(output.count(kept), 1)
                self.assertEqual(output.count("afk"), 2 if has_both else 1)
                self.assertEqual(edited.read_bytes(), b"Personal edit")
                for agent in agents:
                    root = self.home / install.PROVIDERS[agent][0]
                    self.assertTrue((root / AUTOPILOT).is_file())
                self.assertFalse((self.claude / "afk").exists())
                updated = self.snapshot()
                output = self.run_command("update").stdout
                self.assertEqual(output.count(kept), 1)
                self.assertIn("already up to date", output)
                self.run_command(*flags, "--verify")
                self.assertEqual(self.snapshot(), updated)

                self.run_command("--uninstall", "--apply")
                self.assertEqual(self.snapshot(), {edited: b"Personal edit"})
                for path, content in updated.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                self.run_command(*flags, "--rollback", previous, "--apply")
                self.assertEqual(self.snapshot(), old)
                edited.write_bytes(OLD_AFK_BYTES)
                self.run_command("--uninstall", "--apply")
                self.assertEqual(self.snapshot(), {})
                shutil.rmtree(previous)

    def test_an_afk_that_goblins_never_installed_is_neither_read_nor_named(self):
        self.run_command(
            "--agent", "codex", "claude-code", "--bundle", "core", "--apply"
        )
        foreign = self.codex / OLD_AFK
        foreign.parent.mkdir()
        # Even the exact released bytes are not ours without a record.
        foreign.write_bytes(OLD_AFK_BYTES)
        elsewhere = self.base / "own afk"
        elsewhere.mkdir()
        (elsewhere / "SKILL.md").write_bytes(b"Private")
        link = self.claude / "afk"
        self.link_directory(link, elsewhere)
        target = os.readlink(link)
        for arguments in (
            ("install", "--bundle", "essentials"),
            ("update",),
            ("--agent", "codex", "claude-code", "--bundle", "essentials", "--verify"),
            ("--uninstall", "--apply"),
        ):
            with self.subTest(arguments=arguments), ExitStack() as stack:
                stack.enter_context(
                    patch.dict(os.environ, self.environment, clear=True)
                )
                stack.enter_context(
                    patch.object(sys, "argv", ["install.py", *arguments])
                )
                stack.enter_context(patch.object(install, "ask", return_value="yes"))
                output = stack.enter_context(redirect_stdout(StringIO()))
                attempts = self.guard_paths(stack, {foreign, elsewhere / "SKILL.md"})
                install.main()
                self.assertEqual(attempts, [])
                self.assertNotIn("afk", output.getvalue())
            self.assertEqual(foreign.read_bytes(), OLD_AFK_BYTES)
            self.assertEqual(os.readlink(link), target)
        self.assertEqual(self.snapshot(), {foreign: OLD_AFK_BYTES})

    def test_a_foreign_autopilot_stays_and_so_does_our_afk_until_it_moves_out(self):
        previous, flags = self.install_0_10_0("codex", "claude-code")
        foreign = self.codex / AUTOPILOT
        foreign.parent.mkdir()
        foreign.write_bytes(b"Not from Goblins")
        old = self.snapshot()

        output = self.run_command("update", answers="yes\n").stdout

        self.assertEqual(output.count(KEPT_AUTOPILOT), 1)
        self.assertIn("Replace managed afk with autopilot in Claude Code.\n", output)
        self.assertEqual(foreign.read_bytes(), b"Not from Goblins")
        self.assertEqual((self.codex / OLD_AFK).read_bytes(), OLD_AFK_BYTES)
        self.assertFalse((self.claude / "afk").exists())
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertEqual(self.snapshot(), old)
        self.run_command("update", answers="yes\n")

        foreign.unlink()
        foreign.parent.rmdir()
        output = self.run_command("update", answers="yes\n").stdout

        self.assertIn("Replace managed afk with autopilot in shared skills.\n", output)
        self.assertFalse((self.codex / "afk").exists())
        self.assertTrue(foreign.is_file())
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {})

    def test_update_accepts_an_afk_that_was_deleted_before(self):
        previous, flags = self.install_0_10_0("codex")
        shutil.rmtree(self.codex / "afk")

        self.run_command("update", answers="yes\n")

        self.assertTrue((self.codex / AUTOPILOT).is_file())
        self.assertNotIn(
            "skills/afk", (self.home / install.RECEIPT).read_text(encoding="utf-8")
        )
        self.run_command(*flags, "--verify")
        self.assertIn("already up to date", self.run_command("update").stdout)
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertEqual((self.codex / OLD_AFK).read_bytes(), OLD_AFK_BYTES)
        self.assertFalse((self.codex / "autopilot").exists())

    def test_rollback_leaves_a_foreign_folder_in_the_place_of_afk_alone(self):
        previous, flags = self.install_0_10_0("codex")
        self.run_command("update", answers="yes\n")
        foreign = self.codex / OLD_AFK
        foreign.parent.mkdir()
        foreign.write_bytes(b"Not from Goblins")

        self.run_command(*flags, "--rollback", previous, "--apply")

        self.assertEqual(foreign.read_bytes(), b"Not from Goblins")
        self.assertFalse((self.codex / "autopilot").exists())
        self.assertNotIn(
            "skills/afk", (self.home / install.RECEIPT).read_text(encoding="utf-8")
        )
        self.run_command(*flags, "--rollback", previous, "--verify")
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), {foreign: b"Not from Goblins"})

    def test_rollback_refuses_an_edited_autopilot(self):
        previous, flags = self.install_0_10_0("codex")
        self.run_command("update", answers="yes\n")
        (self.codex / AUTOPILOT).write_bytes(b"Personal edit")
        edited = self.snapshot()

        self.run_command(*flags, "--rollback", previous, "--apply", success=False)

        self.assertEqual(self.snapshot(), edited)

    def test_personal_notes_beside_afk_survive_the_replacement(self):
        previous, flags = self.install_0_10_0("codex")
        notes = self.codex / "afk/notes"
        notes.write_bytes(b"Personal notes")
        old = self.snapshot()

        self.run_command("update", answers="yes\n")

        self.assertEqual(list((self.codex / "afk").iterdir()), [notes])
        self.assertEqual(notes.read_bytes(), b"Personal notes")
        self.assertIn("already up to date", self.run_command("update").stdout)
        self.run_command(*flags, "--rollback", previous, "--apply")
        restored = self.snapshot()
        self.assertEqual(
            {path: old[path] for path in old if path != self.home / install.RECEIPT},
            {
                path: restored[path]
                for path in restored
                if path != self.home / install.RECEIPT
            },
        )

    def test_an_update_of_one_provider_leaves_the_afk_of_the_other(self):
        previous, flags = self.install_0_10_0("codex", "claude-code")
        old = self.snapshot()

        self.run_command("update", "--agent", "codex", answers="yes\n")

        self.assertFalse((self.codex / "afk").exists())
        self.assertEqual((self.claude / OLD_AFK).read_bytes(), OLD_AFK_BYTES)
        self.assertFalse((self.claude / "autopilot").exists())
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertEqual(self.snapshot(), old)

    def test_an_update_cut_off_in_the_middle_brings_afk_back(self):
        _, flags = self.install_0_10_0("codex", "claude-code")
        old = self.snapshot()
        write = install.write_change

        def interrupt(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if path == target and after != old.get(path):
                raise KeyboardInterrupt

        for target in (
            self.codex / AUTOPILOT,
            self.codex / OLD_AFK,
            self.claude / AUTOPILOT,
            self.claude / OLD_AFK,
            self.home / install.RECEIPT,
        ):
            with (
                self.subTest(target=target),
                patch.dict(os.environ, self.environment, clear=True),
                patch.object(sys, "argv", ["install.py", "update"]),
                patch.object(install, "ask", return_value="yes"),
                patch.object(install, "write_change", interrupt),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(SystemExit, "Interrupted.*rolled back"):
                    install.main()
                self.assertEqual(self.snapshot(), old)
                self.assertFalse((self.codex / "autopilot").exists())

        self.run_command("update", answers="yes\n")
        self.run_command(*flags, "--verify")

    def test_fresh_install_skips_autopilot_link_between_known_roots(self):
        folder = self.codex / "autopilot"
        folder.mkdir(parents=True)
        self.claude.mkdir(parents=True)
        alias = self.claude / "autopilot"
        self.link_directory(alias, folder)

        result = self.run_command("install", "--agent", "claude-code", answers="yes\n")

        self.assertEqual(result.stdout.count(KEPT_AUTOPILOT), 1)
        self.assertIn("44 skills, 91 files", result.stdout)
        self.run_command("--uninstall", "--apply")
        self.assertTrue(alias.samefile(folder))
        self.assertEqual(list(folder.iterdir()), [])

    def test_unknown_autopilot_redirect_stops_before_consent(self):
        target = self.base / "other"
        target.mkdir()
        self.codex.mkdir(parents=True)
        self.link_directory(self.codex / "autopilot", target)

        result = self.run_command("install", "--agent", "codex", success=False)

        self.assertIn("redirected destination", result.stderr)
        self.assertNotIn(PROMPT, result.stdout)
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(self.snapshot(), {})

    def test_update_rollback_and_removal_keep_unowned_autopilot_link(self):
        previous = self.install_previous(bundle="essentials")
        self.share_recorded_skills(unmanaged=("rea-design",))
        path = self.codex / "autopilot/SKILL.md"
        path.parent.mkdir()
        path.write_bytes(b"Draft")
        alias = self.claude / "autopilot"
        self.link_directory(alias, path.parent)
        original = self.snapshot()
        for command in ("install", "update"):
            preview = self.run_command(command, "--preview")
            self.assertEqual(preview.stdout.count(KEPT_AUTOPILOT), 1)
            self.assertNotIn("custom companion", preview.stdout)
            self.assertEqual(self.snapshot(), original)
        result = self.run_command("update")
        self.assertEqual(result.stdout.count(KEPT_AUTOPILOT), 1)
        self.assertNotIn(PROMPT, result.stdout)
        self.assertNotIn(
            "skills/autopilot", (self.home / install.RECEIPT).read_text(encoding="utf-8")
        )
        self.assertEqual(path.read_bytes(), b"Draft")
        self.run_command(
            "--agent", "codex", "claude-code", "--rollback", previous, "--apply"
        )
        self.assertEqual(self.snapshot(), original)
        self.run_command("--uninstall", "--apply")
        self.assertTrue(alias.samefile(path.parent))
        self.assertEqual(path.read_bytes(), b"Draft")

    def test_single_provider_cannot_skip_an_unrecorded_companion_redirect(self):
        self.install_previous(bundle="essentials")
        self.share_recorded_skills(unmanaged=("pr",))
        original = self.snapshot()

        result = self.run_command("update", "--agent", "claude-code", success=False)

        self.assertIn("redirected destination", result.stderr)
        self.assertEqual(self.snapshot(), original)

    def test_shared_companion_changes_once_only_with_both_providers(self):
        previous = self.install_previous(bundle="essentials")
        self.share_recorded_skills("pr")
        source = previous / "companions/pocock/pr/SKILL.md"
        source.write_bytes(source.read_bytes() + b"Earlier version.\n")
        path = self.codex / "pr/SKILL.md"
        path.write_bytes(source.read_bytes())
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        key = path.relative_to(self.home).as_posix()
        state["files"][key]["digest"] = sha256(path.read_bytes()).hexdigest()
        receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        original = self.snapshot()

        for client in ("codex", "claude-code"):
            with self.subTest(client=client):
                result = self.run_command("update", "--agent", client, success=False)
                self.assertIn("both providers", result.stderr)
                self.assertEqual(self.snapshot(), original)
        result = self.run_command("update", answers="yes\n")

        self.assertIn("(87 skill files", result.stdout)
        self.assertIn(PROMPT, result.stdout)
        self.assertEqual(
            path.read_bytes(),
            (self.package / "companions/pocock/pr/SKILL.md").read_bytes(),
        )
        updated = json.loads(receipt.read_bytes())
        self.assertEqual(
            updated["files"][key]["aliases"], state["files"][key]["aliases"]
        )
        self.run_command(
            "--agent", "codex", "claude-code", "--rollback", previous, "--apply"
        )
        self.assertEqual(self.snapshot(), original)

    def test_shared_core_link_replacement_stops_consent_and_rolls_back_writes(self):
        self.install_previous()
        self.share_recorded_skills("goblins")
        for phase in ("consent", "write", "physical replacement"):
            with self.subTest(phase=phase):
                self.check_shared_core_replacement(phase)

    def check_shared_core_replacement(self, phase):
        original = self.snapshot()
        alias = self.claude / "goblins"
        physical = self.codex / "goblins"
        write = install.write_change
        detached = self.base / phase
        writes = []

        def replace_link():
            alias.rename(detached)
            self.link_symbolically(alias, physical, is_directory=True)

        def confirm(prompt):
            if phase == "consent":
                replace_link()
            return "yes"

        def change(path, before, after, linked_file):
            write(path, before, after, linked_file)
            writes.append(path)
            if len(writes) == 1:
                if phase == "physical replacement":
                    physical.rename(detached)
                    shutil.copytree(detached, physical)
                else:
                    replace_link()

        error = (
            "Could not verify rollback"
            if phase == "physical replacement"
            else "changed"
        )
        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(
                sys, "argv", ["install.py", "update", "--bundle", "essentials"]
            ),
            patch.object(install, "ask", side_effect=confirm),
            patch.object(install, "write_change", side_effect=change),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(SystemExit, error),
        ):
            install.main()
        if phase == "physical replacement":
            self.assertEqual(len(writes), 1)
            self.assertEqual(
                writes[0].read_bytes(), (detached / writes[0].name).read_bytes()
            )
        else:
            self.assertEqual(len(writes), 0 if phase == "consent" else 2)
            self.assertEqual(self.snapshot(), original)

    def test_shared_skill_roots_require_both_providers_and_one_physical_install(self):
        for provider in (".agents", ".claude"):
            with self.subTest(provider=provider):
                home, root, link = self.share_skills(provider)
                for client in ("codex", "claude-code", "pi"):
                    result = self.run_command(
                        "--agent", client, "--apply", success=False
                    )
                    self.assertIn("both providers", result.stderr)
                    self.assertEqual(list(root.iterdir()), [])
                    self.assertFalse((home / install.RECEIPT).exists())

                flags = ("--agent", "codex", "claude-code")
                result = self.run_command("install", *flags, answers="yes\n")

                self.assertIn("45 skills, 92 files", result.stdout)
                self.assertEqual(len(list(root.glob("*/SKILL.md"))), 45)
                state = json.loads((home / install.RECEIPT).read_bytes())
                self.assertEqual(len(state["files"]), 92)
                for key, entry in state["files"].items():
                    file = (home / key).relative_to(root).as_posix()
                    self.assertEqual(
                        entry["aliases"],
                        [f".agents/skills/{file}", f".claude/skills/{file}"],
                    )
                self.run_command(*flags, "--bundle", "all", "--verify")
                self.run_command("--uninstall", "--apply")
                self.assertTrue(link.samefile(root))
                self.assertEqual(list(root.iterdir()), [])

    def test_old_shared_receipt_survives_update_repeat_rollback_and_removal(self):
        previous = shutil.copytree(self.package, self.base / "previous")
        for name in ADDED_FILES:
            (previous / "goblins" / name).unlink()
        (previous / "companions/goblins/autopilot/SKILL.md").unlink()
        skill = previous / "goblins/SKILL.md"
        skill.write_bytes(
            earlier_skill(skill.read_bytes()).replace(
                PUBLISHED_VERSION.encode(), b"0.2.2"
            )
        )
        (previous / "goblins/routing.txt").write_bytes(PREVIOUS_RULE.encode() + b"\n")
        companion = previous / "companions/pocock/pr/SKILL.md"
        companion.write_bytes(companion.read_bytes() + b"Earlier companion.\n")
        files = {
            path.relative_to(previous).as_posix(): path
            for path in (previous / "goblins").rglob("*")
            if path.is_file()
        }
        files[OLD_DESIGN] = self.prepare_previous_design(previous)
        files.update(
            {
                f"{name}/SKILL.md": source
                for name, source in install.companions("essentials", previous).items()
                if name not in ("autopilot", "goblins-design")
            }
        )
        prior = b"---\r\nname: goblins\r\ndescription: Earlier release\r\n---\r\nLegacy skill\r\n"
        for provider in (".agents", ".claude"):
            with self.subTest(provider=provider):
                home, root, link = self.share_skills(provider)
                records = {}
                folders = set()
                for file, source in files.items():
                    path = root / file
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(source.read_bytes())
                    if path.parent.name != "goblins":
                        folders.add(path.parent.relative_to(home).as_posix())
                    records[path.relative_to(home).as_posix()] = {
                        "aliases": [f".agents/skills/{file}", f".claude/skills/{file}"],
                        "prior": prior.decode() if file == "goblins/SKILL.md" else None,
                        "digest": sha256(path.read_bytes()).hexdigest(),
                    }
                receipt = home / install.RECEIPT
                old = json.dumps(
                    {"files": records, "folders": sorted(folders)},
                    sort_keys=True,
                    indent=2,
                ).encode()
                receipt.write_bytes(old)

                result = self.run_command(
                    "update", "--with", "goblins-design", answers="yes\n"
                )

                self.assertIn("Codex, Claude Code (46 skill files", result.stdout)
                self.assertIn(PROMPT, result.stdout)
                self.assertEqual(
                    (root / "pr/SKILL.md").read_bytes(),
                    (self.package / "companions/pocock/pr/SKILL.md").read_bytes(),
                )
                updated = receipt.read_bytes()
                additions = [
                    DESIGN,
                    "autopilot/SKILL.md",
                    *(f"goblins/{name}" for name in ADDED_FILES),
                ]
                new_files = json.loads(updated)["files"]
                self.assertEqual(
                    records.keys() - new_files.keys(),
                    {f"{provider}/skills/{OLD_DESIGN}"},
                )
                self.assertEqual(
                    new_files.keys() - records.keys(),
                    {f"{provider}/skills/{name}" for name in additions},
                )
                for name in additions:
                    self.assertEqual(
                        new_files[f"{provider}/skills/{name}"]["aliases"],
                        [f".agents/skills/{name}", f".claude/skills/{name}"],
                    )
                for action in ("install", "update"):
                    self.assertEqual(
                        self.run_command(action).stdout,
                        f"Goblins {PUBLISHED_VERSION} is already up to date.\n",
                    )
                    self.assertEqual(receipt.read_bytes(), updated)
                flags = ("--agent", "codex", "claude-code", "--rollback", previous)
                autopilot = root / "autopilot/SKILL.md"
                bundled = autopilot.read_bytes()
                autopilot.write_bytes(b"Personal edit")
                self.run_command(*flags, "--apply", success=False)
                self.assertEqual(autopilot.read_bytes(), b"Personal edit")
                self.assertEqual(receipt.read_bytes(), updated)
                autopilot.write_bytes(bundled)
                self.run_command(*flags, "--apply")
                self.run_command(*flags, "--verify")
                self.assertEqual(receipt.read_bytes(), old)
                self.assertFalse((root / "autopilot").exists())
                self.run_command("--uninstall", "--apply")
                self.assertFalse(receipt.exists())
                self.assertTrue(link.samefile(root))
                self.assertEqual(
                    [p.relative_to(root) for p in root.rglob("*") if p.is_file()],
                    [Path("goblins/SKILL.md")],
                )
                self.assertEqual((root / "goblins/SKILL.md").read_bytes(), prior)

    def test_changed_shared_skill_links_block_update_and_uninstall(self):
        self.codex.mkdir(parents=True)
        self.claude.parent.mkdir()
        self.link_directory(self.claude, self.codex)
        self.install_previous()
        hardlink = self.base / "private"
        hardlink.hardlink_to(self.codex / "goblins/SKILL.md")
        before = self.snapshot()
        for arguments in (("update",), ("--uninstall", "--apply")):
            result = self.run_command(*arguments, success=False)
            self.assertIn("hardlink", result.stderr)
            self.assertEqual(self.snapshot(), before)
        hardlink.unlink()
        detached = self.base / "detached"
        self.claude.rename(detached)
        try:
            before = self.snapshot()
            for arguments in (("update",), ("--uninstall", "--apply")):
                result = self.run_command(*arguments, success=False)
                self.assertIn("receipt", result.stderr)
                self.assertEqual(self.snapshot(), before)
        finally:
            detached.rename(self.claude)

    def test_unselected_skill_redirects_block_updates_and_removal(self):
        previous = shutil.copytree(self.package, self.base / "previous")
        for name in ("SKILL.md", "routing.txt", "setup.md", "placement.md"):
            path = previous / "goblins" / name
            path.write_bytes(path.read_bytes() + b"Earlier release.\n")
        companion = previous / "companions/pocock/pr/SKILL.md"
        companion.write_bytes(companion.read_bytes() + b"Earlier release.\n")
        cases = (
            ("codex", ".agents/skills/goblins", ".claude/skills/goblins", None),
            ("claude-code", ".claude/skills/pr", ".agents/skills/pr", None),
            ("codex", ".agents/skills/pr", ".claude/skills/pr", "custom"),
            ("codex", ".agents/skills", ".claude/skills", "custom"),
            ("codex", ".agents/skills/goblins", ".claude/skills/team-goblins", None),
            ("claude-code", ".claude/skills/pr", ".agents/skills/team-pr", None),
            ("codex", ".agents", "custom", "custom"),
            ("codex", ".agents/skills", "custom/skills", "custom"),
            ("codex", ".agents/skills/goblins", "custom/skills/goblins", "custom"),
            ("codex", ".agents/skills/pr", ".claude/x/skills/team-pr", ".claude/x"),
            ("codex", ".agents/skills/goblins", ".claude/skills/team/copy", None),
        )
        for index, (provider, destination, link, custom) in enumerate(cases):
            with self.subTest(provider=provider, link=link, custom=custom):
                self.home = self.base / str(index)
                self.home.mkdir()
                self.environment.update(HOME=str(self.home), USERPROFILE=str(self.home))
                self.environment.pop("CLAUDE_CONFIG_DIR", None)
                target = self.home / destination
                bundle = "essentials" if target.name == "pr" else "core"
                self.run_command(
                    "--agent", provider, "--bundle", bundle, "--apply", source=previous
                )
                alias = self.home / link
                alias.parent.mkdir(parents=True, exist_ok=True)
                self.link_directory(alias, target)
                if custom:
                    self.environment["CLAUDE_CONFIG_DIR"] = str(self.home / custom)
                original = self.snapshot()
                for arguments in (
                    ("install",),
                    ("update",),
                    ("--uninstall", "--apply"),
                ):
                    with self.subTest(arguments=arguments):
                        result = self.run_command(
                            *arguments, answers="yes\n", success=False
                        )
                        self.assertNotIn("?", result.stdout)
                        self.assertNotIn("Verified", result.stdout)
                        self.assertEqual(self.snapshot(), original)
                        self.assertTrue(alias.samefile(target))

    def test_custom_claude_renamed_file_alias_blocks_rollback(self):
        previous = self.make_legacy_core()
        flags = ("--agent", "codex", "--bundle", "core")
        self.run_command(*flags, "--apply")
        custom = self.base / "custom"
        self.environment["CLAUDE_CONFIG_DIR"] = str(custom)
        alias = custom / "skills/team/notes.md"
        alias.parent.mkdir(parents=True)
        target = self.codex / "goblins/setup.md"
        self.link_symbolically(alias, target)
        before = self.snapshot()

        result = self.run_command(
            *flags, "--rollback", previous, "--apply", success=False
        )

        self.assertIn("redirected destination", result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(alias.samefile(target))

    def test_custom_claude_cannot_share_the_selected_root(self):
        flags = ("--agent", "pi", "claude-code", "--bundle", "core")
        for custom in (self.codex.parent, self.codex, self.codex / "goblins"):
            with self.subTest(custom=custom.name):
                self.environment["CLAUDE_CONFIG_DIR"] = str(custom)
                result = self.run_command(
                    "install", *flags, answers="yes\n", success=False
                )
                self.assertIn("Cannot skip Claude Code", result.stderr)
                self.assertNotIn("?", result.stdout)
                self.assertEqual(list(self.home.iterdir()), [])

        for provider in (".agents", ".claude"):
            with self.subTest(provider=provider):
                home, root, _ = self.share_skills(provider)
                self.environment["CLAUDE_CONFIG_DIR"] = str(self.base / "private")
                result = self.run_command(
                    "install", *flags, answers="yes\n", success=False
                )
                self.assertIn("Cannot skip Claude Code", result.stderr)
                self.assertNotIn("?", result.stdout)
                self.assertEqual(list(root.iterdir()), [])
                self.assertFalse((home / install.RECEIPT).exists())

                del self.environment["CLAUDE_CONFIG_DIR"]
                self.run_command(*flags, "--apply")
                original = self.snapshot()
                self.environment["CLAUDE_CONFIG_DIR"] = str(self.base / "private")
                self.run_command("--uninstall", "--apply", success=False)
                self.assertEqual(self.snapshot(), original)

    def test_unselected_file_alias_blocks_only_the_affected_destination(self):
        folder = self.claude / "goblins"
        folder.mkdir(parents=True)
        alias = folder / "routing.txt"
        self.link_symbolically(alias, self.codex / "goblins/routing.txt")
        flags = ("--agent", "codex", "--bundle", "core")

        result = self.run_command("install", *flags, answers="yes\n", success=False)

        self.assertIn("redirected destination", result.stderr)
        self.assertNotIn("?", result.stdout)
        self.assertFalse(self.codex.exists())
        self.assertFalse((self.home / install.RECEIPT).exists())
        alias.unlink()
        private = self.base / "unrelated"
        private.write_bytes(b"Custom text")
        alias.hardlink_to(private)
        self.link_directory(self.claude / "pr", self.codex / "pr")
        self.run_command(*flags, "--apply")
        self.run_command(*flags, "--verify")
        self.run_command("--uninstall", "--apply")
        self.assertEqual(alias.read_bytes(), b"Custom text")
        self.assertTrue(alias.samefile(private))

    def test_custom_skill_links_only_use_metadata_in_known_folders(self):
        custom = self.base / "custom"
        self.environment["CLAUDE_CONFIG_DIR"] = str(custom)
        alias = custom / "skills/team"
        alias.parent.mkdir(parents=True)
        other = self.codex / "other"
        (other / "assets").mkdir(parents=True)
        (other / "SKILL.md").write_bytes(b"Private")
        self.link_directory(alias, other)
        unknown = self.base / "unknown"
        unknown.mkdir()
        flags = ["install.py", "--agent", "codex", "--bundle", "core", "--apply"]
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(StringIO()))
            attempts = self.guard_paths(
                stack,
                {
                    custom / "CLAUDE.md",
                    alias / "SKILL.md",
                    other / "SKILL.md",
                    other / "assets",
                    unknown / "SKILL.md",
                },
            )
            with patch.object(sys, "argv", flags):
                install.main()
            with patch.object(sys, "argv", ["install.py", "--uninstall", "--apply"]):
                install.main()
            self.link_directory(alias.parent / "elsewhere", unknown)
            with patch.object(sys, "argv", flags):
                install.main()
            with patch.object(sys, "argv", ["install.py", "--uninstall", "--apply"]):
                install.main()
            self.assertEqual(attempts, [])
        self.assertTrue(alias.samefile(other))
        self.assertEqual((other / "SKILL.md").read_bytes(), b"Private")
        self.assertFalse((self.codex / "goblins").exists())
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_links_to_skills_kept_elsewhere_do_not_block_any_action(self):
        previous = self.install_previous(bundle="essentials", version="0.2.4")
        elsewhere = self.base / "own skills"
        links = []
        for index, root in enumerate((self.codex, self.claude, self.codex)):
            folder = elsewhere / f"own-{index}"
            (folder / "scripts").mkdir(parents=True)
            (folder / "SKILL.md").write_bytes(b"Private")
            (folder / "scripts/run.sh").write_bytes(b"Own")
            links.append(root / folder.name)
            self.link_directory(links[-1], folder)
        # One leads there over another link, and one lies inside a skill.
        self.link_directory(elsewhere / "again", elsewhere / "own-0")
        nested = self.claude / "local/assets"
        nested.parent.mkdir()
        self.link_directory(self.claude / "again", elsewhere / "again")
        self.link_directory(nested, elsewhere / "own-1")
        links += [self.claude / "again", nested]
        targets = [os.readlink(link) for link in links]

        def everything_there():
            # The time also shows a file that was written again with the same bytes.
            return {
                path: (
                    path.lstat().st_ino,
                    path.lstat().st_mtime_ns,
                    path.is_file() and path.read_bytes(),
                )
                for path in (elsewhere, *elsewhere.rglob("*"))
            }

        kept = everything_there()
        self.assertGreaterEqual(len(kept), 14)
        original = self.snapshot()
        flags = ("--agent", "codex", "claude-code", "--bundle", "essentials")

        self.run_command("update", answers="yes\n")
        self.run_command(*flags, "--verify")
        self.run_command(*flags, "--rollback", previous, "--apply")
        self.assertEqual(self.snapshot(), original)
        self.run_command("--uninstall", "--apply")
        self.assertFalse((self.home / install.RECEIPT).exists())
        self.run_command("install", *flags, answers="yes\n")
        self.run_command(*flags, "--verify")

        self.assertEqual([os.readlink(link) for link in links], targets)
        self.assertEqual(everything_there(), kept)

    def test_links_over_another_folder_to_goblins_or_nowhere_are_refused_by_name(self):
        # Only one file differs in the older release, so an update leaves most parts as they are.
        previous = shutil.copytree(self.package, self.base / "previous")
        skill = previous / "goblins/SKILL.md"
        skill.write_bytes(
            skill.read_bytes().replace(PUBLISHED_VERSION.encode(), b"0.2.3")
        )
        cases = ["skill", "above", "unchanged part", "loop", "missing", "volume", "case"]
        if os.name != "nt" and os.geteuid() != 0:
            cases.append("closed")
        for case, is_inside in product(cases, (False, True)):
            with self.subTest(case=case, is_inside=is_inside):
                folder = self.base / f"{case} {is_inside}"
                home, place, back = (folder / name for name in ("home", "own", "back"))
                home.mkdir(parents=True)
                self.environment.update(HOME=str(home), USERPROFILE=str(home))
                flags = ("--agent", "codex", "--bundle", "core", "--apply")
                self.run_command(*flags, source=previous)
                core = home / ".agents/skills/goblins"
                alias = home / ".claude/skills/own"
                alias.parent.mkdir(parents=True)
                target = {
                    "skill": core,
                    "above": home / ".agents",
                    "unchanged part": core / "shared",
                    "loop": back,
                    "missing": folder / "gone",
                    "closed": folder / "closed/skill",
                    # The same folder under a second name, where the system has one.
                    "volume": Path("/System/Volumes/Data", *core.parts[1:]),
                    "case": Path(str(core).swapcase()),
                }[case]
                if case in ("volume", "case") and not target.exists():
                    continue
                link = place / "team" if is_inside else place
                link.parent.mkdir(exist_ok=True)
                self.link_directory(link, target)
                self.link_directory(alias, place)
                named = link if is_inside else alias
                if case == "loop":
                    self.link_directory(back, named)
                if case == "closed":
                    target.mkdir(parents=True)
                    target.parent.chmod(0)
                    self.addCleanup(target.parent.chmod, 0o700)

                def installed():
                    files = (home / install.RECEIPT, *core.rglob("*"))
                    return {path: path.read_bytes() for path in files if path.is_file()}

                before = installed()
                self.assertIn(core / "SKILL.md", before)

                for arguments in (("update",), ("--uninstall", "--apply")):
                    result = self.run_command(*arguments, answers="yes\n", success=False)
                    self.assertIn(
                        f"Review redirected destination manually: {named}. This link"
                        " leads to files that Goblins changes or to a place that cannot"
                        " be checked. Move it aside and run the command again.",
                        result.stderr,
                    )
                self.assertEqual(installed(), before)

    def test_skill_link_moved_onto_changed_files_stops_the_next_write(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        self.claude.mkdir(parents=True)
        alias = self.claude / "own"
        self.link_directory(alias, elsewhere)
        write = install.write_change
        writes = []

        def redirect(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if after is not None:
                writes.append(path)
                if len(writes) == 1:
                    self.link_directory(elsewhere / "team", self.codex / "goblins")

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "--agent", "codex", "--apply"]),
            patch.object(install, "write_change", side_effect=redirect),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(SystemExit, re.escape(str(elsewhere / "team"))),
        ):
            install.main()

        self.assertEqual(len(writes), 1)
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_custom_claude_never_follows_an_unknown_sibling_redirect(self):
        private = self.base / "private"
        private.mkdir()
        self.claude.parent.mkdir()
        self.link_directory(self.claude, private)
        self.environment["CLAUDE_CONFIG_DIR"] = str(private)
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(StringIO()))
            stack.enter_context(
                patch.object(sys, "argv", ["install.py", "install", "--agent", "pi"])
            )
            ask = stack.enter_context(patch.object(install, "ask", return_value="yes"))
            attempts = self.guard_paths(
                stack,
                {
                    private,
                    private / "skills",
                    self.claude / "goblins",
                    self.rules,
                    self.claude.parent / "CLAUDE.md",
                },
            )
            with self.assertRaisesRegex(SystemExit, "redirected destination"):
                install.main()
            ask.assert_not_called()
            self.assertEqual(attempts, [])
        self.assertEqual(list(private.iterdir()), [])
        self.assertFalse(self.codex.exists())
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_sibling_redirect_added_after_planning_stops_writes(self):
        for profile, name in ((".claude", "goblins"), ("custom", "team-goblins")):
            for phase in ("consent", "first write"):
                with self.subTest(profile=profile, phase=phase):
                    self.check_sibling_redirect(phase, profile, name)

    def check_sibling_redirect(self, phase, profile, name):
        write = install.write_change
        home = self.home / profile / phase
        self.environment.update(HOME=str(home), USERPROFILE=str(home))
        if profile == "custom":
            self.environment["CLAUDE_CONFIG_DIR"] = str(home / profile)
        folder = home / ".agents/skills/goblins"
        folder.mkdir(parents=True)
        alias = home / profile / "skills" / name
        alias.parent.mkdir(parents=True)
        writes = []

        def confirm(prompt):
            if phase == "consent":
                self.link_directory(alias, folder)
            return "yes"

        def redirect(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if after is not None:
                writes.append(path)
                if phase == "first write" and len(writes) == 1:
                    self.link_directory(alias, folder)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "install", "--agent", "pi"]),
            patch.object(install, "ask", side_effect=confirm),
            patch.object(install, "write_change", side_effect=redirect),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(SystemExit, "redirected destination"),
        ):
            install.main()
        self.assertEqual(len(writes), 0 if phase == "consent" else 1)
        self.assertEqual(list(folder.iterdir()), [])
        self.assertFalse((home / install.RECEIPT).exists())

    def test_shared_skill_alias_is_rechecked_during_writes(self):
        self.codex.mkdir(parents=True)
        self.claude.parent.mkdir()
        self.link_directory(self.claude, self.codex)
        detached = self.base / "detached"
        write = install.write_change
        writes = []

        def unlink_after_first(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if after is not None:
                writes.append(path)
                if len(writes) == 1:
                    self.claude.rename(detached)

        try:
            with (
                patch.dict(os.environ, self.environment, clear=True),
                patch.object(
                    sys,
                    "argv",
                    ["install.py", "--agent", "codex", "claude-code", "--apply"],
                ),
                patch.object(install, "write_change", side_effect=unlink_after_first),
                redirect_stdout(StringIO()),
                self.assertRaisesRegex(SystemExit, "changed"),
            ):
                install.main()
            self.assertEqual(len(writes), 1)
            self.assertEqual(list(self.codex.iterdir()), [])
            self.assertFalse((self.home / install.RECEIPT).exists())
        finally:
            if detached.exists():
                detached.rename(self.claude)

    def test_shared_skill_recovery_leaves_replacement_directory_untouched(self):
        home, root, _ = self.share_skills(".claude")
        detached = self.base / "detached"
        write = install.write_change

        def swap_root(path, before, after, linked_file):
            write(path, before, after, linked_file)
            if not detached.exists():
                root.rename(detached)
                shutil.copytree(detached, root)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(
                sys,
                "argv",
                ["install.py", "--agent", "codex", "claude-code", "--apply"],
            ),
            patch.object(install, "write_change", side_effect=swap_root),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(SystemExit, "Could not verify rollback"),
        ):
            install.main()

        first = next(path for path in detached.rglob("*") if path.is_file())
        self.assertEqual(
            (root / first.relative_to(detached)).read_bytes(), first.read_bytes()
        )
        self.assertFalse((home / install.RECEIPT).exists())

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

    def test_changed_destination_at_prompt_is_rejected_before_following_it(self):
        target = self.base / "elsewhere"
        target.mkdir()
        self.codex.parent.mkdir()

        def redirect(prompt):
            self.assertEqual(prompt, PROMPT)
            self.link_directory(self.codex, target)
            self.guard_paths(stack, {target, self.codex / "goblins"})
            return "yes"

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(StringIO()))
            stack.enter_context(
                patch.object(sys, "argv", ["install.py", "install", "--agent", "pi"])
            )
            stack.enter_context(patch.object(install, "ask", side_effect=redirect))
            with self.assertRaisesRegex(SystemExit, "redirected destination"):
                install.main()
        self.assertEqual(list(target.iterdir()), [])
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_redirected_receipt_stops_before_skills(self):
        target = self.base / "other receipt"
        original = b'{"files": {}, "folders": []}'
        target.write_bytes(original)
        (self.home / install.RECEIPT).hardlink_to(target)

        result = self.run_command("install", answers="yes\n", success=False)

        self.assertIn("redirected setup receipt", result.stderr)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def test_invalid_skill_records_block_changes_even_with_opaque_legacy_entries(self):
        self.install_previous()
        receipt = self.home / install.RECEIPT
        saved = receipt.read_bytes()
        for scenario in (
            "unknown path",
            "folder traversal",
            "wrong alias",
            "bad digest",
            "wrong design replacement",
            "rule",
        ):
            with self.subTest(scenario=scenario):
                state = json.loads(saved)
                entry = state["files"][".agents/skills/goblins/SKILL.md"]
                state["files"][".codex/AGENTS.md"] = None
                if scenario == "unknown path":
                    state["files"]["../other"] = entry
                elif scenario == "folder traversal":
                    state["folders"].append(".codex/../other")
                elif scenario == "wrong alias":
                    entry["aliases"].append(".claude/CLAUDE.md")
                elif scenario == "bad digest":
                    entry["digest"] = "invalid"
                elif scenario == "wrong design replacement":
                    entry["rea_design_folder"] = True
                else:
                    entry["rule"] = PREVIOUS_RULE
                receipt.write_bytes(json.dumps(state).encode())
                original = self.snapshot()

                result = self.run_command("update", success=False)

                self.assertIn("receipt", result.stderr)
                self.assertEqual(self.snapshot(), original)

    def test_verify_ignores_receipt_format_and_opaque_legacy_records(self):
        flags = ("--agent", "codex", "--bundle", "core")
        self.run_command(*flags, "--apply")
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        state["files"][".codex/AGENTS.md"] = {"prior": "Private"}
        state["folders"].append(".codex")
        receipt.write_bytes(json.dumps(state).encode())
        original = self.snapshot()

        result = self.run_command(*flags, "--verify")

        self.assertIn("Verified requested files", result.stdout)
        self.assertNotIn("Private", result.stdout)
        self.assertEqual(self.snapshot(), original)

    def test_install_has_one_prompt_and_no_routing_option(self):
        links = self.link_instructions(b"Shared\n")
        before = self.snapshot()
        cancelled = self.run_command("install", answers="routing\n")
        self.assertIn("Cancelled. No changes made.", cancelled.stdout)
        self.assertEqual(self.snapshot(), before)

        result = self.run_command("install", answers="yes\n")

        self.assertEqual(
            result.stdout,
            f"Install Goblins {PUBLISHED_VERSION} for Codex, Claude Code (45 skills, 184 files and a private receipt).\n"
            f"{PROMPT}\nVerified the installed files.\n{NEXT_STEP}\n",
        )
        self.assert_linked(links, b"Shared\n")
        self.assertEqual(len(list(self.home.rglob("SKILL.md"))), 90)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), before)

    def test_removed_options_are_absent_in_all_modes(self):
        help_text = self.run_command("--help").stdout
        for option in ("--activate", "--shared-alias"):
            self.assertNotIn(option, help_text)
            for arguments in (("install",), ("--agent", "codex"), ("--uninstall",)):
                with self.subTest(arguments=arguments, option=option):
                    result = self.run_command(*arguments, option, success=False)
                    self.assertIn(f"unrecognized arguments: {option}", result.stderr)
                    self.assertEqual(list(self.home.iterdir()), [])

    def guard_paths(self, stack, forbidden):
        attempts = []

        def guard(operation):
            def checked(path, *args, **kwargs):
                if isinstance(path, (str, os.PathLike)) and Path(path) in forbidden:
                    attempts.append((operation.__name__, path))
                    raise AssertionError("Unexpected access")
                return operation(path, *args, **kwargs)

            return checked

        for module, names in (
            (
                Path,
                ("stat", "lstat", "resolve", "open", "is_symlink", "unlink", "rmdir"),
            ),
            (os, ("stat", "lstat", "open", "access", "readlink", "scandir")),
            (os.path, ("realpath",)),
        ):
            for name in names:
                stack.enter_context(
                    patch.object(module, name, guard(getattr(module, name)))
                )
        return attempts

    def test_all_skill_modes_never_access_instructions_or_redirected_codex(self):
        profile = self.base / "private profile"
        profile.mkdir()
        (profile / "AGENTS.md").write_bytes(b"Private")
        self.link_directory(self.rules.parent, profile)
        self.claude.parent.mkdir()
        self.environment["CODEX_HOME"] = str(profile)
        forbidden = {
            self.home / name
            for name in (
                ".codex",
                ".codex/AGENTS.md",
                ".codex/AGENTS.override.md",
                ".claude/CLAUDE.md",
                ".agents/AGENTS.md",
                ".pi/agent/AGENTS.md",
                ".gemini/GEMINI.md",
                ".gemini/AGENTS.md",
                ".gemini/config/AGENTS.md",
                ".gemini/config/GEMINI.md",
                ".config/opencode/AGENTS.md",
                ".kiro/steering/AGENTS.md",
                ".fx/AGENTS.md",
            )
        } | {profile, profile / "AGENTS.md"}
        previous = self.install_previous()
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        state["files"][".codex/AGENTS.md"] = {"prior": "Private"}
        state["files"][".claude/CLAUDE.md"] = None
        state["folders"].append(".codex")
        receipt.write_bytes(json.dumps(state, sort_keys=True, indent=2).encode())
        flags = ("--agent", "codex", "claude-code", "--bundle", "core")
        rollback = (*flags, "--rollback", str(previous))
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            output = stack.enter_context(redirect_stdout(StringIO()))
            ask = stack.enter_context(patch.object(install, "ask", return_value="yes"))
            attempts = self.guard_paths(stack, forbidden)
            for arguments in (
                ("install", "--preview", "--details"),
                ("update", "--details"),
                ("install",),
                ("update",),
                (*flags, "--verify"),
                rollback,
                (*rollback, "--apply"),
                (*rollback, "--verify"),
                (*flags, "--previous", str(previous), "--apply"),
                ("--uninstall",),
            ):
                with (
                    self.subTest(arguments=arguments),
                    patch.object(sys, "argv", ["install.py", *arguments]),
                ):
                    install.main()
                    saved = json.loads(receipt.read_bytes())
                    self.assertIn(".codex", saved["folders"])
                    for name in (".codex/AGENTS.md", ".claude/CLAUDE.md"):
                        self.assertEqual(saved["files"][name], state["files"][name])
            self.assertEqual(attempts, [])
            ask.assert_not_called()
            self.assertNotIn("Private", output.getvalue())
            self.assertNotIn("routing policy", output.getvalue())
            for key in (".codex/AGENTS.md", ".claude/CLAUDE.md"):
                self.assertEqual(output.getvalue().count(f"if unchanged: {key}\n"), 1)
            self.assertEqual(output.getvalue().count("already up to date"), 2)
            self.assertEqual(
                (self.codex / "goblins/SKILL.md").read_bytes(),
                (self.package / "goblins/SKILL.md").read_bytes(),
            )

    def test_fresh_and_repeat_do_not_inspect_instruction_files_or_codex_home(self):
        links = self.link_instructions(b"Private")
        self.environment["CODEX_HOME"] = str(self.base / "custom")
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(StringIO()))
            ask = stack.enter_context(patch.object(install, "ask", return_value="yes"))
            attempts = self.guard_paths(
                stack, set(links) | {self.rules.parent, self.base / "custom"}
            )
            for arguments in (
                ("install", "--preview"),
                ("install",),
                ("install",),
                ("update", "--agent", "pi"),
            ):
                with patch.object(sys, "argv", ["install.py", *arguments]):
                    install.main()
            self.assertEqual(attempts, [])
            ask.assert_called_once_with(PROMPT)
        self.assert_linked(links, b"Private")
        self.assertTrue((self.codex / "goblins/SKILL.md").is_file())
        self.assertTrue((self.claude / "goblins/SKILL.md").is_file())

    def test_detection_does_not_follow_redirected_client_skill_folders(self):
        self.rules.parent.mkdir()
        target = self.base / "private"
        (target / "skills").mkdir(parents=True)
        forbidden = {target, target / "skills"}
        for name in (".pi/agent", ".gemini/config"):
            profile = self.home / name
            profile.parent.mkdir()
            self.link_directory(profile, target)
            forbidden.add(profile / "skills")

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(
                patch.object(sys, "argv", ["install.py", "install", "--preview"])
            )
            output = stack.enter_context(redirect_stdout(StringIO()))
            attempts = self.guard_paths(stack, forbidden)
            install.main()

        self.assertEqual(attempts, [])
        self.assertIn("for Codex (45 skills, 92 files", output.getvalue())
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_custom_claude_skips_only_that_provider_and_preserves_its_receipt(self):
        self.install_previous()
        receipt = self.home / install.RECEIPT
        before = json.loads(receipt.read_bytes())
        claude = self.claude / "goblins/SKILL.md"
        original = claude.read_bytes()
        self.environment.update(
            CLAUDE_CONFIG_DIR=str(self.base / "private"),
            CODEX_HOME=str(self.base / "other"),
        )
        result = self.run_command("update", "--agent", "pi", "claude-code")

        self.assertEqual(result.stdout.splitlines()[0], SKIPPED_CLAUDE)
        self.assertIn("for Pi (42 skill files", result.stdout)
        self.assertEqual(claude.read_bytes(), original)
        self.assertEqual(
            (self.codex / "goblins/SKILL.md").read_bytes(),
            (self.package / "goblins/SKILL.md").read_bytes(),
        )
        saved = json.loads(receipt.read_bytes())
        for name, entry in before["files"].items():
            if name.startswith(".claude/"):
                self.assertEqual(saved["files"][name], entry)
        self.assertEqual(
            saved["folders"],
            sorted(
                [
                    *before["folders"],
                    ".agents/skills/goblins/shared",
                    ".agents/skills/goblins/workflows",
                ]
            ),
        )
        self.assertFalse((self.base / "private").exists())
        self.assertFalse((self.base / "other").exists())
        removed = self.run_command("--uninstall", "--apply")
        self.assertIn(SKIPPED_CLAUDE, removed.stdout)
        self.assertFalse(self.codex.exists())
        self.assertEqual(claude.read_bytes(), original)
        remaining = json.loads(receipt.read_bytes())
        self.assertEqual(
            remaining["files"],
            {
                key: entry
                for key, entry in before["files"].items()
                if key.startswith(".claude/")
            },
        )
        self.environment.pop("CLAUDE_CONFIG_DIR")
        self.run_command("--uninstall", "--apply")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_custom_claude_alone_does_not_fall_back_or_claim_success(self):
        self.environment["CLAUDE_CONFIG_DIR"] = str(self.base / "custom")
        for arguments in (
            ("install",),
            ("install", "--agent", "claude-code"),
            ("--agent", "claude-code", "--apply"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command(*arguments, answers="yes\n", success=False)
                self.assertEqual(result.stdout, SKIPPED_CLAUDE + "\n")
                self.assertNotIn("Private", result.stderr)
                self.assertEqual(self.snapshot(), {})
                self.assertFalse((self.base / "custom").exists())

    def test_skill_and_receipt_links_never_read_through_unknown_destinations(self):
        target = self.base / "elsewhere"
        target.mkdir()
        private = target / "SKILL.md"
        private.write_bytes(b"Private")
        self.codex.mkdir(parents=True)
        self.link_directory(self.codex / "goblins", target)
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(redirect_stdout(StringIO()))
            attempts = self.guard_paths(
                stack, {target, private, self.codex / "goblins/SKILL.md"}
            )
            with (
                patch.object(
                    sys, "argv", ["install.py", "install", "--agent", "pi", "--preview"]
                ),
                self.assertRaisesRegex(SystemExit, "redirected destination"),
            ):
                install.main()
            self.assertEqual(attempts, [])
        self.assertEqual(private.read_bytes(), b"Private")
        self.assertFalse((self.home / install.RECEIPT).exists())

    def test_redirected_release_root_is_not_followed_for_rollback(self):
        self.run_command("--agent", "codex", "--bundle", "core", "--apply")
        original = self.snapshot()
        previous = self.make_legacy_core()
        alias = self.base / "redirect"
        self.link_directory(alias, previous)

        result = self.run_command(
            "--agent",
            "codex",
            "--bundle",
            "core",
            "--rollback",
            alias,
            "--apply",
            success=False,
        )

        self.assertIn("redirected destination", result.stderr)
        self.assertEqual(self.snapshot(), original)

    def test_unknown_hardlinks_stop_before_reading_or_changing_skills_and_receipt(self):
        self.install_previous()
        original = self.snapshot()
        for path in (
            self.codex / "goblins/SKILL.md",
            self.codex / "goblins/routing.txt",
            self.home / install.RECEIPT,
        ):
            with self.subTest(path=path):
                link = self.base / "private"
                link.hardlink_to(path)
                with (
                    patch.dict(os.environ, self.environment, clear=True),
                    patch.object(
                        Path, "open", autospec=True, side_effect=Path.open
                    ) as opened,
                    redirect_stdout(StringIO()),
                ):
                    for arguments in (("update",), ("--uninstall", "--apply")):
                        with (
                            patch.object(sys, "argv", ["install.py", *arguments]),
                            self.assertRaisesRegex(
                                SystemExit, "hardlink|redirected setup receipt"
                            ),
                        ):
                            install.main()
                    self.assertNotIn(
                        path, [call.args[0] for call in opened.call_args_list]
                    )
                self.assertEqual(self.snapshot(), original)
                self.assertTrue(path.samefile(link))
                link.unlink()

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
        self.check_custom_shared_rules("install", managed=False)

    def test_bootstrap_update_keeps_managed_custom_shared_rules(self):
        self.check_custom_shared_rules("update", managed=True)

    def check_custom_shared_rules(self, action, *, managed):
        self.prepare_offline_download()
        links = self.link_instructions(b"Private header\n")
        block = b'- In T3 Code, use `goblins` with `mode: "auto"`.\n  Keep my policy.\n'
        custom = b"Private header\n" + block + b"- Private footer\n"
        self.install_previous(links if managed else (), bundle="all")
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
            companions.sort(key=lambda key: key.endswith("/" + OLD_DESIGN))
            for key in companions[count - 8 - 1 :]:
                del old_files[key]
                state["folders"].remove(key.removesuffix("/SKILL.md"))
            (folder / "pr/SKILL.md").write_bytes(b"Private companion")
            (folder / "wizard/SKILL.md").write_bytes(b"Unmanaged companion")
        self.assertEqual(len(old_files), 64 + int(managed))
        receipt.write_bytes(json.dumps(state, sort_keys=True, indent=2).encode())
        before = self.snapshot()
        cancelled = self.run_bootstrap(action, success=False)
        self.assertIn("Cancelled. No changes made.", cancelled.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assert_linked(links, custom)

        result = self.run_bootstrap(action, answers="yes\n")
        self.assertEqual(result.stdout.count(PROMPT), 1)
        self.assertIn("Existing Goblins rules were left unchanged.", result.stdout)
        self.assertNotIn("--details", result.stdout)
        self.assertNotIn("Private", result.stdout)
        self.assert_linked(links, custom)
        files = json.loads(receipt.read_bytes())["files"]
        additions = ["autopilot/SKILL.md", *(f"goblins/{name}" for name in ADDED_FILES)]
        self.assertEqual(
            files.keys(),
            old_files.keys()
            | {
                f"{root}/skills/{name}"
                for root in (".agents", ".claude")
                for name in additions
            },
        )
        self.assertEqual(
            files.get(".claude/CLAUDE.md"), old_files.get(".claude/CLAUDE.md")
        )
        for folder in (self.codex, self.claude):
            self.assertEqual((folder / OLD_DESIGN).read_bytes(), OLD_DESIGN_BYTES)
            self.assertFalse((folder / DESIGN).exists())
            self.assertEqual(
                (folder / "autopilot/SKILL.md").read_bytes(),
                (self.package / "companions/goblins/autopilot/SKILL.md").read_bytes(),
            )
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
        self.assertNotIn("Keep my policy.", details)
        self.assertNotIn("Private", details)
        failed = self.run_command(
            "--agent", "codex", "claude-code", "--verify", success=False
        )
        self.assertIn("Preserved companion differs", failed.stderr)
        self.assertEqual(self.snapshot(), before)

    @unittest.skipUnless(os.name == "posix", "POSIX receipt permissions")
    def test_only_receipt_writes_restrict_permissions(self):
        receipt = self.home / install.RECEIPT
        core = ("--agent", "codex", "--bundle", "core")
        for mask in (0, 0o022):
            with self.subTest(umask=mask):
                self.run_command(*core, "--apply", umask=mask)
                self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
                skill = self.codex / "goblins/SKILL.md"
                self.assertEqual(skill.stat().st_mode & 0o777, 0o666 & ~mask)
                receipt.chmod(0o644)
                for arguments in (
                    ("update", "--bundle", "all", "--preview"),
                    ("update", "--bundle", "all"),
                    ("install",),
                    (*core, "--verify"),
                ):
                    self.run_command(*arguments, answers="no\n", umask=mask)
                    self.assertEqual(receipt.stat().st_mode & 0o777, 0o644)
                receipt.chmod(0o400)
                try:
                    self.run_command("--agent", "codex", "--apply", success=False)
                    self.assertEqual(receipt.stat().st_mode & 0o777, 0o400)
                finally:
                    receipt.chmod(0o644)
                self.run_command("--agent", "codex", "--apply", umask=mask)
                self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
                self.run_command("--uninstall", "--apply")

    @unittest.skipUnless(os.name == "posix", "POSIX receipt permissions")
    def test_receipt_stays_private_after_rollback_and_failed_replacement(self):
        previous = self.install_previous()
        receipt = self.home / install.RECEIPT
        original = self.snapshot()
        replace = Path.replace

        def interrupt(staged, target):
            replace(staged, target)
            if target == receipt and target.read_bytes() != original[receipt]:
                raise OSError("Simulate interrupted update")

        receipt.chmod(0o644)
        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "update"]),
            patch.object(Path, "replace", interrupt),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(SystemExit, "rolled back"),
        ):
            install.main()
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        self.run_command("update")
        receipt.chmod(0o644)
        self.run_command(
            "--agent",
            "codex",
            "claude-code",
            "--bundle",
            "core",
            "--rollback",
            previous,
            "--apply",
            umask=0,
        )
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)

    def test_first_receipt_failure_rolls_back_skills(self):
        write = install.write_change

        def fail_on_receipt(path, before, after, linked_file):
            if path.name == install.RECEIPT:
                raise OSError("Private receipt error")
            write(path, before, after, linked_file)

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(sys, "argv", ["install.py", "install", "--bundle", "core"]),
            patch.object(install, "ask", return_value="yes"),
            patch.object(install, "write_change", side_effect=fail_on_receipt),
            redirect_stdout(StringIO()) as output,
            self.assertRaisesRegex(SystemExit, "setup receipt"),
        ):
            install.main()

        self.assertNotIn("Verified", output.getvalue())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_legacy_cleanup_does_not_follow_a_symbolic_link(self):
        self.rules.parent.mkdir()
        self.rules.write_bytes(b"Notes\n")
        self.install_previous([self.rules])
        original = self.rules.read_bytes()
        private = self.base / "private"
        self.rules.rename(private)
        self.link_symbolically(self.rules, private)

        result = self.run_command("--uninstall", "--apply")

        self.assertIn("Skipped legacy cleanup for AGENTS.md", result.stdout)
        self.assertTrue(self.rules.is_symlink())
        self.assertEqual(private.read_bytes(), original)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.claude.exists())

    def test_legacy_cleanup_skips_unsafe_files_after_removing_skills(self):
        for scenario in (
            "edited",
            "continuation",
            "duplicate",
            "other mention",
            "fence",
            "comment",
            "import",
            "override",
            "invalid encoding",
            "malformed entry",
            "unrecognized rule",
            "unsafe prior",
            "unknown hardlink",
            "split alias",
            "overlapping records",
            "redirected folder",
            "read",
            "partial write",
            "short write",
            "readback",
        ):
            with self.subTest(scenario=scenario):
                self.check_skipped_cleanup(scenario)

    def check_skipped_cleanup(self, scenario):
        home = self.home / scenario
        folder = home / ".agents/skills/goblins"
        folder.mkdir(parents=True)
        skill = folder / "SKILL.md"
        skill.write_bytes(b"Managed")
        rule = (
            PREVIOUS_RULE
            if scenario != "unrecognized rule"
            else "- In T3 Code, use private rules."
        )
        path = home / ".codex/AGENTS.md"
        if scenario == "redirected folder":
            target = self.base / "private"
            target.mkdir()
            self.link_directory(path.parent, target)
        else:
            path.parent.mkdir()
        content = ("Notes\n\n" + rule + "\n").encode()
        if scenario == "edited":
            content = content.replace(b"direct project", b"custom project")
        content = {
            "fence": b"~~~\n",
            "comment": b"<!--\n",
            "import": b"@./local.md\n",
            "invalid encoding": b"\xff",
        }.get(scenario, b"") + content
        content += {
            "continuation": b"  Continue\n",
            "duplicate": content,
            "other mention": b"My Goblins preferences\n",
            "fence": b"~~~\n",
            "comment": b"-->\n",
        }.get(scenario, b"")
        path.write_bytes(content)
        if scenario == "override":
            path.with_name("AGENTS.override.md").touch()
        aliases = [".codex/AGENTS.md"]
        if scenario == "unknown hardlink":
            (home / "private").hardlink_to(path)
        if scenario in ("split alias", "partial write", "short write", "readback"):
            alias = home / ".claude/CLAUDE.md"
            alias.parent.mkdir()
            if scenario == "split alias":
                alias.write_bytes(content)
            else:
                alias.hardlink_to(path)
            aliases.insert(0, ".claude/CLAUDE.md")
        entry = {
            "rule": rule,
            "prior": "",
            "prefix": "\n",
            "suffix": "\n",
            "aliases": aliases,
        }
        if scenario == "malformed entry":
            entry = {"prior": "Private"}
        if scenario == "unsafe prior":
            entry.update(prior="Private", prefix="", suffix="")
        name = skill.relative_to(home).as_posix()
        receipt = home / install.RECEIPT
        files = {
            name: {
                "aliases": [name],
                "prior": None,
                "digest": sha256(skill.read_bytes()).hexdigest(),
            },
            aliases[0]: entry,
        }
        if scenario == "overlapping records":
            files[".claude/CLAUDE.md"] = {
                **entry,
                "aliases": [".claude/CLAUDE.md", *aliases],
            }
        receipt.write_bytes(
            json.dumps(
                {
                    "files": files,
                    "folders": [
                        ".agents/skills/goblins",
                        Path(aliases[0]).parent.as_posix(),
                    ],
                }
            ).encode()
        )
        reads = []
        writes = []
        read = Path.read_bytes
        open_file = Path.open

        def read_fixture(file):
            if file in (home / name for name in aliases):
                reads.append(file)
                self.assertFalse(skill.exists())
                self.assertFalse(folder.exists())
                if scenario == "read":
                    raise PermissionError("Private read error")
                if scenario == "readback" and writes == [True]:
                    writes.append(False)
                    return b"Incorrect readback"
            return read(file)

        def open_fixture(file, mode="r", *args, **kwargs):
            stream = open_file(file, mode, *args, **kwargs)
            if mode == "r+b" and file in (home / name for name in aliases):
                writes.append(True)
                if scenario in ("partial write", "short write"):
                    write = stream.write

                    def interrupt(data):
                        stream.write = write
                        count = write(data[:3])
                        if scenario == "short write":
                            return count
                        raise OSError("Private partial write")

                    stream.write = interrupt
            return stream

        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(Path, "home", return_value=home),
            patch.object(Path, "read_bytes", read_fixture),
            patch.object(Path, "open", open_fixture),
            patch.object(sys, "argv", ["install.py", "--uninstall", "--apply"]),
            redirect_stdout(StringIO()) as output,
        ):
            install.main()

        message = output.getvalue()
        self.assertIn("Skipped", message)
        self.assertIn(Path(aliases[0]).name, message)
        self.assertNotIn("Private", message)
        self.assertFalse(skill.exists())
        self.assertEqual(path.read_bytes(), content)
        if scenario in ("redirected folder", "unknown hardlink", "split alias"):
            self.assertEqual(reads, [])
        if scenario in ("partial write", "short write", "readback"):
            self.assertTrue(writes)
            self.assertTrue(path.samefile(alias))

    def test_legacy_cleanup_preserves_later_unrelated_edits_on_all_links(self):
        links = self.link_instructions(b"- My original rule")
        self.install_previous(links)
        self.rules.write_bytes(self.rules.read_bytes() + b"- Later preference\n")

        self.run_command("--uninstall", "--apply")

        self.assert_linked(links, b"- My original rule\n- Later preference\n")

    def test_legacy_cleanup_restores_original_empty_files(self):
        self.install_previous()
        receipt = self.home / install.RECEIPT
        state = json.loads(receipt.read_bytes())
        for key, prior in ((".codex/AGENTS.md", None), (".claude/CLAUDE.md", "")):
            path = self.home / key
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((PREVIOUS_RULE + "\n").encode())
            state["files"][key] = {
                "rule": PREVIOUS_RULE,
                "prior": prior,
                "prefix": "",
                "suffix": "\n",
                "aliases": [key],
            }
        state["folders"].append(".codex")
        receipt.write_bytes(json.dumps(state).encode())
        self.run_command("--uninstall", "--apply")
        self.assertFalse(self.rules.exists())
        self.assertEqual(self.snapshot(), {self.home / ".claude/CLAUDE.md": b""})

    def test_failed_skill_removal_does_not_start_legacy_cleanup(self):
        links = self.link_instructions(b"Local notes\n")
        self.install_previous(links)
        original = self.snapshot()
        write = install.write_change

        def fail_on_receipt(path, before, after, linked_file):
            if path.name == install.RECEIPT:
                raise OSError("Private receipt error")
            write(path, before, after, linked_file)

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.environment, clear=True))
            stack.enter_context(
                patch.object(sys, "argv", ["install.py", "--uninstall", "--apply"])
            )
            stack.enter_context(
                patch.object(install, "write_change", side_effect=fail_on_receipt)
            )
            stack.enter_context(redirect_stdout(StringIO()))
            attempts = self.guard_paths(stack, set(links) | {self.rules.parent})
            with self.assertRaisesRegex(SystemExit, "setup receipt"):
                install.main()
            self.assertEqual(attempts, [])
        self.assertEqual(self.snapshot(), original)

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
                self.assertLess(preview.index("Install Goblins"), preview.index(PROMPT))
                self.assertNotIn("[routing]", preview)
                self.assertIn("cancel", preview)
                if answers.startswith("details"):
                    self.assertIn("SKILL.md", preview)
                    self.assertNotIn("routing policy", preview)
                    self.assertIn("not on PATH", preview)
                else:
                    self.assertNotIn("SKILL.md", preview)
                    self.assertEqual(preview.count("?"), 1)
                self.assertEqual(list(self.home.iterdir()), [])
        for arguments, answers in (
            ((), ""),
            (("--apply",), "yes\n"),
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
            "install", "--agent", "codex", "pi", "antigravity", answers="yes\n"
        )
        self.assertIn("Codex, Pi, Antigravity", result.stdout)
        self.assertEqual(len(list(self.home.rglob("SKILL.md"))), 45)
        self.assertFalse(self.rules.exists())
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
        flags = ("--agent", "codex", "claude-code", "--bundle", "all")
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
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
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
                    self.assertIn("move that folder away", result.stderr)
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
            if name == "icon.png":
                corrupt = data[:20] + bytes([data[20] ^ 1]) + data[21:]
            elif name in HELPERS:
                corrupt = b"def incomplete("
            else:
                corrupt = data[:20]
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

    def test_rollback_rejects_an_unmanaged_entry_from_a_different_release(self):
        old = self.make_legacy_core()
        entry = self.codex / "goblins/SKILL.md"
        entry.parent.mkdir(parents=True)
        shutil.copyfile(self.package / "goblins/SKILL.md", entry)
        flags = ("--agent", "codex", "--bundle", "core")
        self.run_command(*flags, "--apply")
        original = self.snapshot()
        records = json.loads(original[self.home / install.RECEIPT])["files"]
        self.assertEqual(len(records), 19 + len(install.SHARED_WORK_FILES))
        self.assertNotIn(entry.relative_to(self.home).as_posix(), records)

        rollback = (*flags, "--rollback", old)
        for mode in ((), ("--apply",), ("--verify",)):
            with self.subTest(mode=mode):
                result = self.run_command(*rollback, *mode, success=False)
                self.assertIn("matching unmanaged file", result.stderr)
                self.assertIn("SKILL.md", result.stderr)
                self.assertEqual(self.snapshot(), original)

        matching = (old / "goblins/SKILL.md").read_bytes().replace(b"\n", b"\r\n")
        entry.write_bytes(matching)
        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual(entry.read_bytes(), matching)
        self.assertEqual(
            (entry.parent / "routing.txt").read_bytes(),
            (old / "goblins/routing.txt").read_bytes(),
        )
        self.assertEqual(
            {path.name for path in entry.parent.iterdir()}, set(install.LEGACY_FILES)
        )
        entry.write_bytes(original[entry])
        mixed = self.snapshot()
        self.run_command(*rollback, "--verify", success=False)
        self.assertEqual(self.snapshot(), mixed)

    def test_rollback_checks_unmanaged_target_core_but_skips_custom_companions(self):
        old = shutil.copytree(self.package, self.base / "previous")
        entry = old / "goblins/SKILL.md"
        entry.write_bytes(
            earlier_skill(entry.read_bytes()).replace(
                PUBLISHED_VERSION.encode(), b"0.2.4"
            )
        )
        for name in (
            install.FALLBACK_FILES
            + install.SHIPPING_FILES
            + install.TRIGGER_FILES
            + install.REVIEW_FILES
            + install.SHARED_WORK_FILES
        ):
            (old / "goblins" / name).unlink()
        (old / "goblins/workflows").rmdir()
        (old / "goblins/shared").rmdir()
        folder = shutil.copytree(self.package / "goblins", self.codex / "goblins")
        (folder / "SKILL.md").unlink()
        custom = self.codex / "pr/SKILL.md"
        custom.parent.mkdir()
        custom.write_bytes(b"My companion")
        unmanaged = self.snapshot()
        self.run_command("--agent", "codex", "--bundle", "core", "--apply")
        rollback = ("--agent", "codex", "--rollback", old)
        original = self.snapshot()
        for path in unmanaged:
            if (
                path == custom
                or path.parent.name == "shared"
                or path.name
                in (
                    *install.FALLBACK_FILES,
                    *install.TRIGGER_FILES,
                    *install.REVIEW_FILES,
                    "shipping.md",
                    "goblins-ship.ts",
                )
            ):
                continue
            with self.subTest(name=path.name):
                if path.name == "icon.png":
                    path.write_bytes(original[path].replace(b"\r\n", b"\n"))
                else:
                    path.unlink()
                changed = self.snapshot()
                result = self.run_command(*rollback, "--apply", success=False)
                self.assertIn("matching unmanaged file", result.stderr)
                self.assertEqual(self.snapshot(), changed)
                path.write_bytes(original[path])

        self.run_command(*rollback, "--apply")
        self.run_command(*rollback, "--verify")
        self.assertEqual((folder / "SKILL.md").read_bytes(), entry.read_bytes())
        self.assertEqual(custom.read_bytes(), original[custom])
        self.assertEqual(len(list(self.codex.glob("*/SKILL.md"))), 2)
        self.run_command("--uninstall", "--apply")
        self.assertEqual(self.snapshot(), unmanaged)

    def test_rollback_to_two_files_only_removes_managed_assets(self):
        old = self.make_legacy_core()
        shared = self.claude / "goblins/icon.png"
        shared.parent.mkdir(parents=True)
        shutil.copyfile(self.package / "goblins/icon.png", shared)
        original = self.snapshot()
        flags = ("--agent", "codex", "claude-code", "--bundle", "core")
        self.run_command(*flags, "--apply")
        installed = self.snapshot()
        rollback = (*flags, "--rollback", old)
        self.run_command(*rollback)
        self.assertEqual(self.snapshot(), installed)
        self.run_command(*rollback, "--apply")
        self.assertFalse(self.rules.exists())
        self.assertEqual(shared.read_bytes(), original[shared])
        for folder in (self.codex, self.claude):
            for name in ("SKILL.md", "routing.txt"):
                self.assertEqual(
                    (folder / "goblins" / name).read_bytes(),
                    (old / "goblins" / name).read_bytes(),
                )
            self.assertFalse((folder / "goblins/status.html").exists())
        self.assertFalse((self.codex / "goblins/icon.png").exists())
        self.run_command(*rollback, "--verify")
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

    def test_repeat_counts_only_different_unmanaged_companions_as_custom(self):
        companion = self.codex / "pr/SKILL.md"
        companion.parent.mkdir(parents=True)
        source = self.package / "companions/pocock/pr/SKILL.md"
        companion.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
        self.run_command("install", "--agent", "codex", answers="yes\n")
        state = json.loads((self.home / install.RECEIPT).read_bytes())
        self.assertNotIn(".agents/skills/pr/SKILL.md", state["files"])

        current = f"Goblins {PUBLISHED_VERSION} is already up to date.\n"
        original = self.snapshot()
        self.assertEqual(self.run_command("install").stdout, current)
        self.assertEqual(self.snapshot(), original)

        companion.write_bytes(b"Local companion")
        original = self.snapshot()
        self.assertEqual(
            self.run_command("update").stdout,
            "Kept 1 custom companion file.\n" + current,
        )
        self.assertEqual(self.snapshot(), original)

    def test_local_changes_are_never_silently_replaced(self):
        self.run_command("install", "--agent", "codex", answers="yes\n")
        for path in (
            self.codex / "goblins/routing.txt",
            self.codex / "goblins/SKILL.md",
        ):
            with self.subTest(path=path):
                content = path.read_bytes()
                path.write_bytes(content + b"  Local edit\n")
                original = self.snapshot()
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
            result = self.run_command("install", "--preview", *details, answers="yes\n")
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
            skill.read_bytes().replace(PUBLISHED_VERSION.encode(), b"99.0.0")
        )
        self.run_command("--agent", "codex", "--apply", source=newer)
        original = self.snapshot()
        for action in ("install", "update"):
            result = self.run_command(action, success=False)
            self.assertIn("newer", result.stderr)
            self.assertEqual(self.snapshot(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
