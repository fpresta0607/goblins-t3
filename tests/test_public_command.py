"""Run the public pipelines offline, with a real shell and disposable profiles."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import release

VERSION = release.NAME.removeprefix("goblins-")
DOWNLOAD = f"https://github.com/fpresta0607/goblins-t3/releases/download/v{VERSION}"
WEBSITE = "https://goblins.siqstack.com"
POWERSHELL_INSTALL = "irm https://goblins.siqstack.com/install.ps1 | iex"
BASH_INSTALL = "curl -fsSL https://goblins.siqstack.com/install.sh | bash"
POWERSHELL_UPDATE = (
    f"try {{ & ([scriptblock]::Create((irm {DOWNLOAD}/install.ps1))) update }} "
    'catch { throw "Nothing installed. $_" }'
)
BASH_UPDATE = f"curl -fsSL {DOWNLOAD}/install.sh | bash -s -- update"
VERIFIED = 'Verified the installed files.\nOpen T3 and type "Set up Goblins"\n'
PRESERVED = (
    "Kept your custom Goblins rules. Use --details to compare locally.\n"
    "Kept 2 custom companion files.\n"
)
CURRENT = f"Goblins {VERSION} is already up to date.\n"
INSTALL = f"Install Goblins {VERSION} for Codex, Claude Code (45 skills, 104 files and a private receipt).\n"
UPDATE = f"Update Goblins {VERSION} for Codex, Claude Code (8 skill files and a private receipt).\n"
PROMPT_END = "\n" if os.name == "nt" else ""
ROUTING_PROMPT = (
    "Install? [yes] skills only, [routing] include routing, [details], [N] cancel "
    + PROMPT_END
)
INSTALL_PROMPT = (
    INSTALL
    + "Optional routing changes user instructions for Codex, Claude Code.\n"
    + ROUTING_PROMPT
)


class PublicCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        with ZipFile(release.build(cls.base)) as archive:
            archive.extractall(cls.base)
        cls.previous = cls.base / release.NAME
        cls.skills = {
            f"goblins/{path.name}": path.read_bytes()
            for path in (cls.previous / "goblins").iterdir()
        }
        cls.skills.update(
            {
                f"{path.parent.name}/SKILL.md": path.read_bytes()
                for path in cls.previous.glob("companions/*/*/SKILL.md")
            }
        )
        # Only the extracted fixture is old. The pipeline downloads the original ZIP.
        skill = cls.previous / "goblins/SKILL.md"
        skill.write_bytes(skill.read_bytes().replace(VERSION.encode(), b"0.2.2"))
        for name in (
            "goblins/routing.txt",
            "goblins/setup.md",
            "companions/pocock/pr/SKILL.md",
        ):
            path = cls.previous / name
            path.write_bytes(path.read_bytes() + b"  Earlier release.\n")

        script = "install.ps1" if os.name == "nt" else "install.sh"
        source = (ROOT / script).read_text(encoding="utf-8")
        transport = "from urllib.request import urlopen"
        if source.count(transport) != 1:
            raise AssertionError("Cannot isolate the bootstrap download")
        mock = f"""def urlopen(address, timeout):
    expected = '{DOWNLOAD}/{release.NAME}.zip'
    if address not in (expected, expected + '.sha256'):
        raise AssertionError('Unexpected release URL')
    return open(address.split('/')[-1], 'rb')"""
        (cls.base / script).write_bytes(source.replace(transport, mock).encode())

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.environment = {
            key: os.environ[key]
            for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if key in os.environ
        }
        for tool in ("codex", "claude"):
            (self.work / (tool + ".cmd" if os.name == "nt" else tool)).touch(mode=0o755)
        self.environment.update(
            PATH=os.pathsep.join((str(self.work), str(Path(sys.executable).parent))),
            TMP=str(self.work),
            TEMP=str(self.work),
            TMPDIR=str(self.work),
        )

    def run_pipeline(self, expected, *, answer="", is_update=False, error=""):
        environment = self.environment.copy()
        url = DOWNLOAD if is_update else WEBSITE
        if os.name == "nt":
            environment.update(
                HOME=str(self.work),
                USERPROFILE=str(self.work),
                INSTALL_TEST_HOME=str(self.home),
                PSModulePath=str(Path(self.shell).parent / "Modules"),
                PSModuleAnalysisCachePath=str(self.work / "ModuleAnalysisCache"),
                POWERSHELL_TELEMETRY_OPTOUT="1",
                POWERSHELL_UPDATECHECK="Off",
            )
            invocation = POWERSHELL_UPDATE if is_update else POWERSHELL_INSTALL
            command = rf"""
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion -notlike '{self.version}.*') {{ throw 'Unexpected PowerShell version' }}
$PSModuleAutoLoadingPreference = 'None'
Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1"
$env:USERPROFILE = $env:HOME = $env:INSTALL_TEST_HOME
function Invoke-RestMethod($Uri) {{
    if ($Uri -cne '{url}/install.ps1' -or $args.Count) {{ throw 'Unexpected bootstrap URL' }}
    [IO.File]::ReadAllText('install.ps1')
}}
if ((Get-Command irm).ResolvedCommand.CommandType -ne 'Function') {{ throw 'Expected local irm' }}
{invocation}
[IO.File]::WriteAllText('returned', [string]$LASTEXITCODE)
exit $LASTEXITCODE
"""
            arguments = [self.shell, "-NoProfile", "-Command", command]
            result = subprocess.run(
                arguments,
                cwd=self.base,
                env=environment,
                input=answer,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        else:
            environment["PATH"] += os.pathsep + "/bin"
            invocation = BASH_UPDATE if is_update else BASH_INSTALL
            command = f"""
curl() {{
    [[ $# == 2 && $1 == -fsSL && $2 == '{url}/install.sh' ]] || exit 1
    cat install.sh
}}
{invocation}
"""
            # Own the tty inside the timed session. Bash reads the pipe, then /dev/tty.
            launcher = r"""
import fcntl
import os
import subprocess
import sys
import termios

master, slave = os.openpty()
fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
attributes = termios.tcgetattr(slave)
attributes[3] &= ~termios.ECHO
termios.tcsetattr(slave, termios.TCSANOW, attributes)
os.write(master, sys.argv[1].encode() + b"\x04")
sys.exit(subprocess.call(sys.argv[2:], stdin=slave))
"""
            arguments = [
                sys.executable,
                "-I",
                "-B",
                "-c",
                launcher,
                answer,
                self.shell,
                "-o",
                "pipefail",
                "-c",
                command,
            ]
            with subprocess.Popen(
                arguments,
                cwd=self.base,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            ) as process:
                try:
                    stdout, stderr = process.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    raise
            result = subprocess.CompletedProcess(
                arguments, process.returncode, stdout, stderr
            )
        self.assertEqual(result.stderr, error)
        self.assertEqual(result.stdout, expected)
        self.assertEqual(result.returncode, 1 if error else 0)
        if os.name == "nt":
            returned = self.base / "returned"
            self.assertEqual(returned.read_text(), str(result.returncode))
            returned.unlink()

    def snapshot(self):
        return {
            path: (
                path.stat().st_ino,
                path.stat().st_mtime_ns,
                sha256(path.read_bytes()).digest(),
            )
            for path in self.home.rglob("*")
            if path.is_file()
        }

    def assert_skills(self, custom):
        receipt = json.loads((self.home / ".goblins-install.json").read_bytes())[
            "files"
        ]
        for folder in self.folders:
            expected = {folder / name: data for name, data in self.skills.items()}
            self.assertEqual(
                {p for p in folder.rglob("*") if p.is_file()}, set(expected)
            )
            for path, data in expected.items():
                self.assertEqual(path.read_bytes(), custom.get(path, data), path)
                if path not in custom:
                    key = path.relative_to(self.home).as_posix()
                    self.assertEqual(
                        receipt[key]["digest"], sha256(data).hexdigest(), key
                    )

    def check_clean(self):
        self.run_pipeline(
            INSTALL_PROMPT + "Cancelled. No changes made.\n", answer="no\n"
        )
        self.assertEqual(list(self.home.iterdir()), [])
        self.run_pipeline(INSTALL_PROMPT + VERIFIED, answer="routing\n")
        self.assert_skills({})
        for path in self.links[:2]:
            self.assertEqual(path.read_bytes(), self.skills["goblins/routing.txt"])
        installed = self.snapshot()
        self.run_pipeline(CURRENT)
        self.assertEqual(self.snapshot(), installed)

    def install_previous(self, *flags):
        selection = ("--agent", "codex", "claude-code", "--bundle", "all")
        subprocess.run(
            [sys.executable, "-I", "-B", "install.py", *selection, *flags, "--apply"],
            cwd=self.previous,
            env=self.environment,
            capture_output=True,
            check=True,
            timeout=30,
        )

    def check_manual_routing(self, scenario, is_update):
        codex, claude = self.links[:2]
        codex.parent.mkdir()
        claude.parent.mkdir()
        if scenario == "imports":
            codex.write_bytes(b"@RTK.md\n")
            claude.write_bytes(b"Use @types/node for this project.\n")
            skipped = (
                "Skipped routing for Codex (possible import).\n"
                "Skipped routing for Claude Code (possible import).\n"
            )
        elif scenario == "override":
            codex.write_bytes(b"Keep this file.\n")
            codex.with_name("AGENTS.override.md").write_bytes(b"Personal rules\n")
            skipped = "Skipped routing for Codex (AGENTS.override.md).\n"
        elif scenario == "symlink":
            source = self.home / "personal.md"
            source.write_bytes(b"Personal rules\n")
            try:
                codex.symlink_to(source)
            except OSError as error:
                if getattr(error, "winerror", None) == 1314:
                    self.skipTest("This account cannot create Windows symbolic links")
                raise
            skipped = "Skipped routing for Codex (symbolic link).\n"
        else:
            codex.write_bytes(b"Notes: \xff\n")
            claude.write_bytes("Private".encode("utf-16-le"))
            skipped = (
                "Skipped routing for Codex (unsupported encoding).\n"
                "Skipped routing for Claude Code (unsupported encoding).\n"
            )
        before = self.snapshot()
        has_safe_route = not is_update and scenario in ("override", "symlink")
        if is_update:
            self.install_previous()
            self.run_pipeline(skipped + UPDATE + VERIFIED, is_update=True)
        elif has_safe_route:
            prompt = (
                skipped
                + INSTALL
                + "Optional routing changes user instructions for Claude Code.\n"
                + ROUTING_PROMPT
            )
            self.run_pipeline(prompt + VERIFIED, answer="routing\n")
            self.assertEqual(claude.read_bytes(), self.skills["goblins/routing.txt"])
        else:
            prompt = (
                skipped
                + INSTALL
                + "Apply these changes? [yes], [details], [N] cancel "
                + PROMPT_END
            )
            self.run_pipeline(prompt + VERIFIED, answer="yes\n")
        self.assert_skills({})
        after = self.snapshot()
        for path in before:
            self.assertEqual(after[path], before[path])
        if scenario == "symlink":
            self.assertTrue(codex.is_symlink())
        files = json.loads((self.home / ".goblins-install.json").read_bytes())["files"]
        self.assertNotIn(".codex/AGENTS.md", files)
        self.assertEqual(".claude/CLAUDE.md" in files, has_safe_route)

    def check_previous(self, scenario):
        rules = self.links[0]
        rules.parent.mkdir()
        rules.write_bytes(b"Local preferences\r\n")
        for link in self.links[1:]:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.hardlink_to(rules)
        existing, edited = [folder / "ask-matt/SKILL.md" for folder in self.folders]
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"Pre-existing companion")
        flags = ["--activate"]
        for path in self.links[2:]:
            flags.extend(["--shared-alias", path])
        self.install_previous(*flags)
        edited.write_bytes(b"Edited companion")
        custom = {existing: b"Pre-existing companion", edited: b"Edited companion"}
        content = rules.read_bytes() + b"  Keep my local policy.\r\n"
        rules.write_bytes(content)
        identity = rules.stat().st_ino
        if scenario == "unknown alias":
            extra = self.home / "CLAUDE.md"
            extra.hardlink_to(rules)
            self.links.append(extra)
            before = self.snapshot()
            self.run_pipeline(
                "",
                error=f"Setup stopped: Review every hardlink to {rules} before continuing.\n",
            )
            self.assertEqual(self.snapshot(), before)
        else:
            is_update = scenario == "update"
            self.run_pipeline(PRESERVED + UPDATE + VERIFIED, is_update=is_update)
            self.assert_skills(custom)
            installed = self.snapshot()
            self.run_pipeline(PRESERVED + CURRENT, is_update=is_update)
            self.assertEqual(self.snapshot(), installed)
        self.assertEqual(rules.stat().st_nlink, len(self.links))
        self.assertEqual(rules.stat().st_ino, identity)
        for path in self.links:
            self.assertTrue(path.samefile(rules))
            self.assertEqual(path.read_bytes(), content)

    def check_profiles(self, shell, version=None):
        self.shell = shutil.which(shell)
        self.version = version
        self.assertIsNotNone(self.shell, f"{shell} is required")
        manual = ("imports", "override", "symlink", "encoding")
        cases = [
            (name, False) for name in ("clean", "upgrade", "update", "unknown alias")
        ]
        cases.extend(
            (name, is_update) for name in manual for is_update in (False, True)
        )
        for scenario, is_update in cases:
            with self.subTest(scenario=scenario, is_update=is_update):
                self.home = (
                    self.work / f"{scenario}{' update' if is_update else ''} profile"
                )
                self.home.mkdir()
                self.environment.update(HOME=str(self.home), USERPROFILE=str(self.home))
                self.folders = [
                    self.home / ".agents/skills",
                    self.home / ".claude/skills",
                ]
                self.links = [
                    self.home / name
                    for name in (
                        ".codex/AGENTS.md",
                        ".claude/CLAUDE.md",
                        ".agents/AGENTS.md",
                        ".pi/agent/AGENTS.md",
                        ".gemini/GEMINI.md",
                    )
                ]
                if scenario == "clean":
                    self.check_clean()
                elif scenario in manual:
                    self.check_manual_routing(scenario, is_update)
                else:
                    self.check_previous(scenario)

    if os.name == "nt":

        def test_bootstrap_windows_powershell(self):
            self.check_profiles("powershell.exe", "5.1")

        def test_bootstrap_powershell_7(self):
            if "TEST_POWERSHELL" not in os.environ and not shutil.which("pwsh.exe"):
                self.skipTest("Set TEST_POWERSHELL to the PowerShell 7 executable")
            self.check_profiles(os.environ.get("TEST_POWERSHELL", "pwsh.exe"), "7")
    else:

        def test_bootstrap_bash(self):
            self.check_profiles("bash")


if __name__ == "__main__":
    unittest.main(verbosity=2)
