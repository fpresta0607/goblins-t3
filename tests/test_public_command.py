"""Run the public commands offline, with a real shell and disposable profiles."""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from itertools import product
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release
from offline_github import OFFLINE_CURL

VERSION = "0.10.0"
DOWNLOAD = f"https://github.com/fpresta0607/goblins-t3/releases/download/v{VERSION}"
WEBSITE = "https://goblins.siqstack.com"
POWERSHELL_INSTALL = f"irm {WEBSITE}/install.ps1 | iex"
POWERSHELL_RELEASE = POWERSHELL_INSTALL.replace(WEBSITE, DOWNLOAD)
BASH_INSTALL = f"curl -fsSL {WEBSITE}/install.sh | bash"
BASH_RELEASE = BASH_INSTALL.replace(WEBSITE, DOWNLOAD)
POWERSHELL_UPDATE = (
    f"& {{ try {{ $script=irm {DOWNLOAD}/install.ps1 -ErrorAction Stop; "
    "if ([string]::IsNullOrWhiteSpace($script)) { throw 'Empty Goblins download' }; "
    '& ([scriptblock]::Create($script)) update } catch { throw "Nothing installed. $_" } }'
)
BASH_UPDATE = f"{BASH_RELEASE} -s -- update"
BASH_PREVIEW = r"""[[ $script == *$'\n}' ]] && bash -c "$script" -- preview"""
if os.name == "nt":
    HOSTS = (
        ("powershell.exe", "5.1"),
        (os.environ.get("TEST_POWERSHELL", "pwsh.exe"), "7"),
    )
else:
    HOSTS = (("/bin/sh", None), ("bash", None))
    if shutil.which("zsh"):
        HOSTS += (("zsh", None),)

VERIFIED = "Verified the installed files.\n"
NEXT_STEP = 'Open T3 and say "Set up Goblins"\n'
PRESERVED = "Existing Goblins rules were left unchanged.\n"
COMPANIONS = "Kept 2 custom companion files.\n"
SKIPPED_CLAUDE = "Skipped Claude Code. Install skills in its custom folder manually.\n"
CURRENT = f"Goblins {VERSION} is already up to date.\n"
INSTALL = f"Install Goblins {VERSION} for Codex, Claude Code (45 skills, 184 files and a private receipt).\n"
HELPERS = {
    "goblins/fill_status.py",
    "goblins/github_pulls.py",
    "goblins/fallback.md",
    "goblins/fallback.py",
    "goblins/shipping.md",
    "goblins/workflows/goblins-ship.ts",
    "goblins/away.md",
    "goblins/cleanup.md",
    "goblins/github.md",
    "goblins/recovery.md",
    "goblins/status.md",
    "goblins/review.md",
    *(f"goblins/{name}" for name in install.SHARED_WORK_FILES),
}
AUTOPILOT = "autopilot/SKILL.md"
DESIGN = "goblins-design/SKILL.md"
OLD_DESIGN = "rea-design/SKILL.md"
PROMPT_END = "\n" if os.name == "nt" else ""
PROMPT = "Apply these changes? [yes], [details], [N] cancel " + PROMPT_END
INSTRUCTIONS = (
    ".codex/AGENTS.md",
    ".claude/CLAUDE.md",
    ".agents/AGENTS.md",
    ".pi/agent/AGENTS.md",
    ".gemini/GEMINI.md",
)
TOOLS = """Codex (codex) on PATH
Claude Code (claude) on PATH
Antigravity (agy) not on PATH
Cursor (cursor-agent) not on PATH
fx (fx) not on PATH
Kiro (kiro-cli) not on PATH
Muse (muse) not on PATH
OpenCode (opencode) not on PATH
Pi (pi) not on PATH
Git (git) not on PATH
GitHub CLI (gh) not on PATH
"""

# The published rule is verbatim. The three other changed texts are abbreviated
# fixtures for a managed 0.2.2 installation, independent of the installer under test.
PREVIOUS = {
    "goblins/SKILL.md": (
        b"---\nname: goblins\ndescription: Set up Goblins in T3 Code\n---\n\n"
        b"# Goblins for T3 Code\n\nRelease `0.2.2`.\n"
    ),
    "goblins/setup.md": b"## First request\n\nOn every run, start read-only.\n",
    "goblins/inbox.md": (
        b"## When a project needs the owner\n\n"
        b"Check instructions, decisions, work in progress and docs before asking for input.\n"
    ),
    "goblins/routing.txt": b"""- In T3 Code, use `goblins` for direct project work, manager coordination and the optional private inbox.
  Keep direct tasks in their verified project and let managers split independent work into named T3 children.
  Global CEO routes substantive requests to the verified manager via `t3_thread_send` with `mode: "auto"`, reports the destination link and delivery state including queued, then ends the turn.
  No polling, thread waits or waiting on workers, review or CI unless the owner explicitly requests synchronous follow-through.
  Promote or create managers only with approval or a standing setup grant and require explicit approval for other new chats and schedules.
  Project managers or direct task owners report completion and blockers.
  Managers send all owner decisions to the configured private inbox, which uses `request_user_input_async` or `AskUserQuestion` unless away.
  Keep projects separate and leave secrets and approvals at source.
""",
}


# Isolated Python ignores PYTHONIOENCODING. Exercise the downloaded entry point
# under a real cp1252 stream or deny instruction opens even on privileged runners.
PROBE = """
import builtins
import io
import os
import runpy
import sys
from pathlib import Path

marker = Path(os.environ["TMP"]) / "probe"
if os.environ["INSTALL_TEST_PROBE"] == "cp1252":
    sys.stdout.reconfigure(encoding="cp1252", errors="strict")
    sys.stderr.reconfigure(encoding="cp1252", errors="strict")
    marker.write_text(sys.stdout.encoding, encoding="ascii")
else:
    def guard(operation):
        def checked(path, *args, **kwargs):
            if not isinstance(path, int) and Path(os.fsdecode(path)).name in (
                "AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md"
            ):
                marker.write_text("attempted", encoding="ascii")
                raise PermissionError("Unreadable instructions")
            return operation(path, *args, **kwargs)
        return checked

    builtins.open = guard(builtins.open)
    io.open = guard(io.open)
    os.open = guard(os.open)
    try:
        (Path.home() / ".codex/AGENTS.md").read_bytes()
    except PermissionError:
        marker.write_text("blocked", encoding="ascii")
    else:
        raise AssertionError("Instruction reads were not blocked")
sys.argv.pop(0)
runpy.run_path("install.py", run_name="__main__")
"""


def bash_command(invocation, response):
    url = WEBSITE if invocation == BASH_INSTALL else DOWNLOAD
    return f"""
curl() {{
    [ "$#" = 2 ] && [ "$1" = -fsSL ] && [ "$2" = '{url}/install.sh' ] || exit 64
    {response}
}}
{invocation}
"""


class PublicCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        with ZipFile(release.build(cls.base)) as archive:
            cls.skills = {
                name.removeprefix(f"{release.NAME}/"): archive.read(name)
                for name in sorted(archive.namelist())
                if name.startswith(f"{release.NAME}/goblins/")
            }
            for name in archive.namelist():
                if name.startswith(f"{release.NAME}/companions/") and name.endswith(
                    "/SKILL.md"
                ):
                    cls.skills["/".join(name.split("/")[-2:])] = archive.read(name)
        # The release ships the design checklist, but only --with installs it.
        del cls.skills[DESIGN]

        script = "install.ps1" if os.name == "nt" else "install.sh"
        source = (ROOT / script).read_text(encoding="utf-8")
        if os.name == "nt":
            transport = "from urllib.request import urlopen"
            if source.count(transport) != 1:
                raise AssertionError("Cannot isolate the bootstrap download")
            mock = f"""def urlopen(address, timeout):
    import os
    expected = '{DOWNLOAD}/{release.NAME}.zip'
    if address not in (expected, expected + '.sha256'):
        raise AssertionError('Unexpected release URL')
    if 'INSTALL_TEST_DOWNLOAD_FAILURE' in os.environ:
        raise OSError('Offline')
    if 'INSTALL_TEST_SHORT_CHECKSUM' in os.environ and address.endswith('.sha256'):
        return io.BytesIO(Path(address.split('/')[-1]).read_bytes()[:-1])
    return open(address.split('/')[-1], 'rb')"""
            source = source.replace(transport, mock)
        (cls.base / script).write_bytes(source.encode())
        launch = "'install.py', *args"
        if source.count(launch) != 1:
            raise AssertionError("Cannot isolate the installer process")
        (cls.base / "probe.py").write_text(PROBE, encoding="utf-8")
        (cls.base / f"probe-{script}").write_bytes(
            source.replace(launch, f"Path('probe.py').resolve(), {launch}").encode()
        )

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
        search_path = [str(self.work)]
        if os.name == "nt":
            search_path.append(str(Path(sys.executable).parent))
        else:
            for tool in ("bash", "cat"):
                (self.work / tool).symlink_to(shutil.which(tool))
            curl = self.work / "curl"
            curl.write_text(
                OFFLINE_CURL.format(address=f"{DOWNLOAD}/{release.NAME}.zip"),
                encoding="ascii",
            )
            curl.chmod(0o755)
            (self.work / "python3").symlink_to(sys.executable)
        self.environment.update(
            PATH=os.pathsep.join(search_path),
            TMP=str(self.work),
            TEMP=str(self.work),
            TMPDIR=str(self.work),
        )

    def run_powershell(
        self, invocation, response, *, answer="", probe="", failure_code=None
    ):
        environment = dict(
            self.environment,
            HOME=str(self.work),
            USERPROFILE=str(self.work),
            INSTALL_TEST_HOME=str(self.home),
            PSModulePath=str(Path(self.shell).parent / "Modules"),
            PSModuleAnalysisCachePath=str(self.work / "ModuleAnalysisCache"),
            POWERSHELL_TELEMETRY_OPTOUT="1",
            POWERSHELL_UPDATECHECK="Off",
            INSTALL_TEST_PROBE=probe,
        )
        url = WEBSITE if invocation == POWERSHELL_INSTALL else DOWNLOAD
        command = rf"""
if ($PSVersionTable.PSVersion -notlike '{self.version}.*') {{ throw 'Unexpected PowerShell version' }}
$PSModuleAutoLoadingPreference = 'None'
Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1" -ErrorAction Stop
$env:USERPROFILE = $env:HOME = $env:INSTALL_TEST_HOME
function Invoke-RestMethod {{
    [CmdletBinding()]param([string]$Uri)
    if ($Uri -cne '{url}/install.ps1' -or $PSBoundParameters.Count -ne {2 if invocation == POWERSHELL_UPDATE else 1}) {{
        throw 'Unexpected bootstrap URL or parameters'
    }}
    {response}
}}
if ((Get-Command irm).ResolvedCommand.CommandType -ne 'Function') {{ throw 'Expected local irm' }}
{invocation}
"""

        def run(stdin, *options):
            return subprocess.run(
                [self.shell, "-NoProfile", *options, "-Command", command],
                cwd=self.base,
                env=environment,
                input=stdin,
                capture_output=True,
                text=True,
                encoding="cp1252" if probe == "cp1252" else None,
                timeout=30,
                check=False,
            )

        result = run(answer)
        if failure_code is not None:
            # A separate prompt can inspect $? without changing the host exit above.
            resumed = run(
                '[Console]::WriteLine("success=$? code=$LASTEXITCODE preference=$ErrorActionPreference")\n',
                "-NoExit",
            )
            self.assertIn(
                f"success=False code={failure_code} preference=Continue",
                resumed.stdout.splitlines(),
            )
            self.assertEqual(resumed.stderr, result.stderr)
        return result

    def run_pipeline(self, expected, *, answer="", is_update=False, error="", probe=""):
        instructions = self.snapshot(self.profile, instructions_only=True)
        script = "install"
        if probe:
            script = "probe-install"
            marker = self.work / "probe"
            self.assertFalse(marker.exists())
        invocation = self.update_command if is_update else self.install_command
        if os.name == "nt":
            result = self.run_powershell(
                invocation,
                f"[IO.File]::ReadAllText('{script}.ps1')",
                answer=answer,
                probe=probe,
                failure_code=1 if error else None,
            )
        else:
            environment = dict(
                self.environment,
                HOME=str(self.home),
                USERPROFILE=str(self.home),
                INSTALL_TEST_PROBE=probe,
            )
            command = bash_command(invocation, f"cat {script}.sh")
            original_paths = set(self.base.iterdir()) | set(self.work.iterdir())
            result = self.run_terminal(
                [self.shell, "-c", command],
                environment,
                answer,
                encoding="cp1252" if probe == "cp1252" else None,
            )
        if probe:
            self.assertTrue(marker.is_file(), result.stderr)
            observed = marker.read_text(encoding="ascii")
            marker.unlink()
            self.assertEqual(observed, probe, result.stderr)
        if os.name != "nt":
            self.assertEqual(
                set(self.base.iterdir()) | set(self.work.iterdir()), original_paths
            )
        self.assertEqual(
            self.snapshot(self.profile, instructions_only=True), instructions
        )
        self.assertEqual(result.returncode, 1 if error else 0, result.stderr)
        self.assertEqual(result.stderr, error)
        self.assertEqual(result.stdout, expected)

    def snapshot(self, root, *, instructions_only=False):
        names = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md"}
        paths = list(root.iterdir())
        snapshot = {}
        while paths:
            path = paths.pop()
            info = path.lstat()
            is_link = stat.S_ISLNK(info.st_mode) or bool(
                getattr(info, "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
            if not is_link and stat.S_ISDIR(info.st_mode):
                paths.extend(path.iterdir())
            if instructions_only and path.name not in names and not is_link:
                continue
            content = None
            if is_link:
                content = os.readlink(path)
            elif stat.S_ISREG(info.st_mode):
                content = path.read_bytes()
            snapshot[path] = (
                info.st_dev,
                info.st_ino,
                info.st_nlink,
                info.st_mode,
                info.st_mtime_ns,
                content,
            )
        return snapshot

    def redirect_folder(self, folder, target):
        if os.name == "nt":
            subprocess.run(
                [
                    self.environment["COMSPEC"],
                    "/d",
                    "/c",
                    "mklink",
                    "/J",
                    folder,
                    target,
                ],
                env=self.environment,
                capture_output=True,
                check=True,
                timeout=30,
            )
            self.addCleanup(folder.rmdir)
        else:
            folder.symlink_to(target, target_is_directory=True)
            self.addCleanup(folder.unlink)
        self.assertTrue(folder.samefile(target))

    def missing_folders(self, linked_skills=(), *, previous=False):
        return sorted(
            {
                parent.relative_to(self.home).as_posix()
                for folder in (self.shared, self.claude)
                for name in (*self.skills, *((DESIGN,) if previous else ()))
                if not previous or name not in {AUTOPILOT, *HELPERS}
                if folder != self.claude or name.partition("/")[0] not in linked_skills
                for parent in (
                    folder / (OLD_DESIGN if previous and name == DESIGN else name)
                ).parents
                if self.home in parent.parents and not parent.exists()
            }
        )

    def seed_previous(self, *, has_custom, linked_skills=()):
        rules = self.links[0]
        rule = (
            PREVIOUS["goblins/routing.txt"].decode().rstrip("\n").replace("\n", "\r\n")
        )
        rules.parent.mkdir()
        rules.write_bytes(f"Local preferences\r\n\r\n{rule}\r\n".encode())
        for link in self.links[1:]:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.hardlink_to(rules)
        self.assertEqual(rules.stat().st_nlink, 5)
        records = {
            ".claude/CLAUDE.md": {
                "aliases": sorted(INSTRUCTIONS[:2])
                + sorted(
                    sha256(os.fsencode(path)).hexdigest() for path in self.links[2:]
                ),
                "rule": rule,
                "prior": "",
                "prefix": "\r\n",
                "suffix": "\r\n",
            }
        }
        if has_custom:
            existing = self.shared / "ask-matt/SKILL.md"
            existing.parent.mkdir(parents=True)
            existing.write_bytes(b"Pre-existing companion")
            self.custom[existing] = existing.read_bytes()
        folders = self.missing_folders(linked_skills, previous=True)
        for folder in (self.shared, self.claude):
            for name, content in (self.skills | PREVIOUS | {DESIGN: b""}).items():
                if name in HELPERS or name == AUTOPILOT:
                    continue
                if name == DESIGN:
                    name = OLD_DESIGN
                    content = b"Personal edits to the old design skill.\n"
                path = folder / name
                is_linked = path.parent.name in linked_skills
                if path in self.custom or (is_linked and folder == self.claude):
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                key = path.relative_to(self.home).as_posix()
                records[key] = {
                    "aliases": [key, f".claude/skills/{name}"] if is_linked else [key],
                    "digest": sha256(content).hexdigest(),
                    "prior": None,
                }
                if name == OLD_DESIGN:
                    # Keep the published digest in the receipt, never ship the retired skill.
                    records[key]["digest"] = (
                        "23f5ed7daa543fb690fb67bdd76857eb14363de9c45c58e0b29ef46850e1fe48"
                    )
                    self.custom[path] = content
        state = {"files": records, "folders": folders}
        self.receipt.write_bytes(json.dumps(state, indent=2, sort_keys=True).encode())
        if has_custom:
            edited = self.claude / "ask-matt/SKILL.md"
            edited.write_bytes(b"Edited companion")
            self.custom[edited] = edited.read_bytes()
        return state

    def assert_installed(self, state, *, should_skip_claude=False):
        for folder in (self.shared, self.claude):
            if should_skip_claude and folder == self.claude:
                continue
            expected = dict(self.skills)
            if folder / OLD_DESIGN in self.custom:
                expected[OLD_DESIGN] = self.custom[folder / OLD_DESIGN]
            self.assertEqual(
                {path for path in folder.rglob("*") if path.is_file()},
                {folder / name for name in expected},
            )
            for name, content in expected.items():
                path = folder / name
                self.assertEqual(
                    path.read_bytes(), self.custom.get(path, content), path
                )
                if path not in self.custom:
                    key = path.relative_to(self.home).as_posix()
                    state["files"][key] = {
                        "aliases": [key],
                        "digest": sha256(content).hexdigest(),
                        "prior": None,
                    }
        self.assertEqual(json.loads(self.receipt.read_bytes()), state)

    def check_fresh(self, *, should_show_details):
        prompt = INSTALL + PROMPT
        if should_show_details:
            for path in self.links:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes("Local rules \u2603 \u65e5\u672c\u8a9e\r\n".encode())
            self.links[0].with_name("AGENTS.override.md").write_bytes(b"@local.md\n")
            self.links[1].write_bytes(b"<!-- Personal example\n")
            self.links[2].write_bytes(b"private \xff\n")
            custom = self.profile / "custom Codex"
            custom.mkdir()
            (custom / "AGENTS.md").write_bytes("Personal \u2603\n".encode())
            self.environment["CODEX_HOME"] = str(custom)
            before = self.snapshot(custom)
            prompt += (
                TOOLS
                + "".join(
                    f"create {folder / name}\n"
                    for folder in (self.shared, self.claude)
                    for name in self.skills
                )
                + PROMPT
            )
        else:
            empty = self.snapshot(self.profile)
            self.run_pipeline(prompt + "Cancelled. No changes made.\n", answer="no\n")
            self.assertEqual(self.snapshot(self.profile), empty)
        folders = self.missing_folders()
        self.run_pipeline(
            prompt + VERIFIED + NEXT_STEP,
            answer="details\nyes\n" if should_show_details else "yes\n",
            probe="cp1252" if should_show_details else "",
        )
        self.assert_installed({"files": {}, "folders": folders})
        if should_show_details:
            self.assertEqual(self.snapshot(custom), before)
        else:
            self.assertEqual(
                set(self.home.iterdir()),
                {self.shared.parent, self.claude.parent, self.receipt},
            )
            installed = self.snapshot(self.profile)
            self.run_pipeline(CURRENT)
            self.assertEqual(self.snapshot(self.profile), installed)

    def check_upgrade(self, scenario):
        should_skip_claude = scenario == "custom Claude"
        has_custom = scenario not in ("managed", "custom Claude")
        state = self.seed_previous(has_custom=has_custom)
        rules = self.links[0]
        expected = COMPANIONS if has_custom else ""
        count = 90
        providers = "Codex, Claude Code"
        probe = ""
        if scenario == "edited":
            rules.write_bytes(
                rules.read_bytes() + "  Personal policy \u2603\r\n".encode()
            )
            probe = "cp1252"
        elif scenario == "unreadable":
            probe = "blocked"
        elif scenario == "redirected Codex":
            rules.write_bytes(rules.read_bytes() + b"```sh\r\n")
            target = self.profile / "Codex settings"
            rules.parent.rename(target)
            self.redirect_folder(rules.parent, target)
            self.environment["CODEX_HOME"] = str(target)
        elif scenario == "unknown alias":
            (self.home / "CLAUDE.md").hardlink_to(rules)
            self.assertEqual(rules.stat().st_nlink, 6)
        elif should_skip_claude:
            custom = self.profile / "custom Claude"
            custom.mkdir()
            (custom / "CLAUDE.md").write_bytes(b"Private Claude instructions\n")
            self.environment["CLAUDE_CONFIG_DIR"] = str(custom)
            previous_claude = self.snapshot(self.claude.parent)
            previous_custom = self.snapshot(custom)
            expected = SKIPPED_CLAUDE
            count = 45
            providers = "Codex"

        for folder in (self.shared, self.claude):
            if not (should_skip_claude and folder == self.claude):
                for name in (AUTOPILOT,):
                    state["folders"].append(
                        (folder / name).parent.relative_to(self.home).as_posix()
                    )
                for name in ("shared", "workflows"):
                    state["folders"].append(
                        (folder / "goblins" / name).relative_to(self.home).as_posix()
                    )
            for name, content in PREVIOUS.items():
                self.assertNotEqual(content, self.skills[name])
                self.assertEqual((folder / name).read_bytes(), content)
        state["folders"].sort()
        expected += f"Update Goblins {VERSION} for {providers} ({count} skill files and a private receipt).\n"
        self.run_pipeline(
            expected + PROMPT + VERIFIED + PRESERVED + NEXT_STEP,
            answer="yes\n",
            is_update=scenario in ("edited", "redirected Codex"),
            probe=probe,
        )
        self.assert_installed(state, should_skip_claude=should_skip_claude)
        if should_skip_claude:
            self.assertEqual(self.snapshot(self.claude.parent), previous_claude)
            self.assertEqual(self.snapshot(custom), previous_custom)
        if scenario == "redirected Codex":
            self.assertTrue(rules.parent.samefile(target))
        if scenario in ("managed", "edited"):
            installed = self.snapshot(self.profile)
            self.run_pipeline(
                COMPANIONS + CURRENT if has_custom else CURRENT, is_update=True
            )
            self.assertEqual(self.snapshot(self.profile), installed)

    def check_linked_upgrade(self):
        personal = set(release.companions("essentials")) - {"goblins-design", "autopilot"}
        self.assertEqual(len(personal), 16)
        linked_skills = personal | {"goblins", "local-notes", "local-tools"}
        self.shared.mkdir(parents=True)
        self.claude.mkdir(parents=True)
        for skill in sorted(linked_skills):
            target = self.shared / skill
            target.mkdir()
            if skill != "goblins":
                path = target / "SKILL.md"
                self.custom[path] = f"Personal {skill}\n".encode()
                path.write_bytes(self.custom[path])
            self.redirect_folder(self.claude / skill, target)

        state = self.seed_previous(has_custom=False, linked_skills=linked_skills)
        rules = self.links[0]
        rules.write_bytes(rules.read_bytes() + b"  Personal policy\r\n")
        for provider, count in ((".agents", 36), (".claude", 28)):
            self.assertEqual(
                sum(key.startswith(f"{provider}/skills/") for key in state["files"]),
                count,
            )
        before = self.snapshot(self.profile)
        kept = "Kept 16 custom companion files.\n"
        update = (
            f"Update Goblins {VERSION} for Codex, Claude Code "
            "(46 skill files and a private receipt).\n"
        )
        self.run_pipeline(
            kept + update + PROMPT + VERIFIED + PRESERVED + NEXT_STEP,
            answer="yes\n",
        )

        installed = self.snapshot(self.profile)
        added = {self.shared / name for name in HELPERS}
        for name in ("goblins/shared", "goblins/workflows"):
            added.add(self.shared / name)
            state["folders"].append(f".agents/skills/{name}")
        for root, name in product((self.shared, self.claude), (AUTOPILOT,)):
            path = root / name
            added.update((path.parent, path))
            self.assertEqual(installed[path][-1], self.skills[name])
            key = path.relative_to(self.home).as_posix()
            state["files"][key] = {
                "aliases": [key],
                "digest": sha256(self.skills[name]).hexdigest(),
                "prior": None,
            }
            state["folders"].append(path.parent.relative_to(self.home).as_posix())
        state["folders"].sort()
        self.assertEqual(installed.keys(), before.keys() | added)
        for name in HELPERS:
            self.assertEqual(installed[self.shared / name][-1], self.skills[name])
            key = f".agents/skills/{name}"
            state["files"][key] = {
                "aliases": [key, f".claude/skills/{name}"],
                "digest": sha256(self.skills[name]).hexdigest(),
                "prior": None,
            }
        for name, previous in PREVIOUS.items():
            path = self.shared / name
            self.assertNotEqual(previous, self.skills[name])
            self.assertEqual(before[path][-1], previous)
            self.assertEqual(installed[path][-1], self.skills[name])
            state["files"][f".agents/skills/{name}"]["digest"] = sha256(
                self.skills[name]
            ).hexdigest()
        self.assertEqual(json.loads(installed[self.receipt][-1]), state)
        changed = {self.shared / name for name in PREVIOUS} | {self.receipt}
        for path in before.keys() - changed:
            # Atomic replacement can change the parent directory timestamps.
            if path in (self.shared, self.claude, self.shared / "goblins"):
                # Link counts include every added entry on macOS, only folders on Linux.
                device, inode, links, mode = before[path][:-2]
                entries = [item for item in added if item.parent == path]
                folders = [item for item in entries if item.is_dir()]
                self.assertIn(
                    installed[path][:-2],
                    {
                        (device, inode, links + len(additions), mode)
                        for additions in ((), entries, folders)
                    },
                    path,
                )
            elif path == self.home:
                self.assertEqual(installed[path][:-2], before[path][:-2], path)
            else:
                self.assertEqual(installed[path], before[path], path)

        self.run_pipeline(kept + CURRENT)
        self.assertEqual(self.snapshot(self.profile), installed)

    def check_relative_claude(self):
        self.seed_previous(has_custom=False)
        custom = self.base / "custom"
        skills = custom / "skills"
        skills.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, custom)
        (custom / "CLAUDE.md").write_bytes(b"Private Claude instructions\n")
        self.redirect_folder(skills / "team-goblins", self.shared / "goblins")
        self.environment["CLAUDE_CONFIG_DIR"] = "custom"
        before = self.snapshot(self.profile)
        previous_custom = self.snapshot(custom)

        for is_update in (False, True):
            with self.subTest(is_update=is_update):
                self.run_pipeline(
                    "",
                    answer="yes\n",
                    is_update=is_update,
                    error="Setup stopped: Set CLAUDE_CONFIG_DIR to an absolute path and try again.\n",
                    probe="blocked",
                )
                self.assertEqual(self.snapshot(self.profile), before)
                self.assertEqual(self.snapshot(custom), previous_custom)

    def check_rejected(self, scenario):
        self.links[0].parent.mkdir()
        self.links[0].write_bytes(b"Local policy.\n")
        if scenario == "missing Python":
            self.environment["PATH"] = str(self.work)
            error = "Install Python 3.10+ from https://www.python.org/downloads/ and reopen your terminal."
        elif scenario == "failed download":
            self.environment["INSTALL_TEST_DOWNLOAD_FAILURE"] = "1"
            error = "The connection to GitHub failed - check your internet connection and run the command again (Nothing installed)."
        elif scenario == "short checksum":
            self.environment["INSTALL_TEST_SHORT_CHECKSUM"] = (
                f"{release.NAME}.zip.sha256"
            )
            error = "Goblins SHA-256 verification failed - get a fresh copy from GitHub (Nothing installed)."
        elif scenario == "redirected skills":
            self.shared.parent.mkdir()
            target = self.profile / "other skills"
            target.mkdir()
            self.redirect_folder(self.shared, target)
            error = (
                f"Setup stopped: Review redirected destination manually: {self.shared}"
            )
        else:
            target = self.profile / "other receipt"
            target.write_bytes(b'{"files": {}, "folders": []}')
            self.receipt.hardlink_to(target)
            error = (
                f"Setup stopped: Review redirected setup receipt manually. {self.receipt} is no file of its own. "
                "Move it to another folder and run the command again."
            )
        before = self.snapshot(self.profile)
        for is_update in (False, True) if os.name == "nt" else (False,):
            with self.subTest(is_update=is_update):
                self.run_pipeline(
                    "", answer="yes\n", error=error + "\n", is_update=is_update
                )
                self.assertEqual(self.snapshot(self.profile), before)

    def prepare_profile(self, scenario):
        self.profile = self.work / scenario
        self.home = self.profile / "test home"
        self.home.mkdir(parents=True)
        self.shared = self.home / ".agents/skills"
        self.claude = self.home / ".claude/skills"
        self.receipt = self.home / ".goblins-install.json"
        self.links = [self.home / name for name in INSTRUCTIONS]
        self.custom = {}

    def check_profiles(self, shell, version=None):
        self.shell = shutil.which(shell)
        self.version = version
        self.assertIsNotNone(self.shell, f"{shell} is required")
        self.assertEqual(release.NAME, f"goblins-{VERSION}")
        self.assertEqual(len(self.skills), 92)
        self.assertIn(f"Release `{VERSION}`.".encode(), self.skills["goblins/SKILL.md"])
        environment = self.environment
        failures = ("redirected skills", "redirected receipt", "short checksum")
        if os.name == "nt":
            failures += ("missing Python", "failed download")
        for scenario in (
            "fresh",
            "details",
            "managed",
            "edited",
            "linked skills",
            "redirected Codex",
            "unknown alias",
            "custom Claude",
            "relative Claude",
            "unreadable",
            *failures,
        ):
            with self.subTest(scenario=scenario):
                self.prepare_profile(scenario)
                self.environment = environment.copy()
                if scenario in ("fresh", "details"):
                    self.check_fresh(should_show_details=scenario == "details")
                elif scenario == "linked skills":
                    self.check_linked_upgrade()
                elif scenario == "relative Claude":
                    self.check_relative_claude()
                elif scenario in failures:
                    self.check_rejected(scenario)
                else:
                    self.check_upgrade(scenario)

    def test_release_install_commands(self):
        overview = (ROOT / "README.md").read_text(encoding="utf-8")
        for shell, version in HOSTS:
            with self.subTest(shell=shell):
                self.shell = shutil.which(shell)
                self.assertIsNotNone(self.shell, shell)
                self.version = version
                self.install_command = POWERSHELL_RELEASE if version else BASH_RELEASE
                self.assertIn(self.install_command, overview.splitlines())
                self.prepare_profile(f"release {Path(shell).name}")
                self.check_fresh(should_show_details=False)

    if os.name == "nt":
        install_command = POWERSHELL_INSTALL
        update_command = POWERSHELL_UPDATE

        def test_bootstrap_windows_powershell(self):
            self.check_profiles("powershell.exe", "5.1")

        def test_bootstrap_powershell_7(self):
            self.check_profiles(os.environ.get("TEST_POWERSHELL", "pwsh.exe"), "7")

        def test_powershell_failed_and_incomplete_script_downloads(self):
            for shell, version in HOSTS:
                self.shell = shutil.which(shell)
                self.assertIsNotNone(self.shell, shell)
                self.version = version
                self.prepare_profile(f"download {version}")
                before = self.snapshot(self.profile)
                script = "[IO.File]::ReadAllText('install.ps1')"
                for invocation, response, message, should_check_exit in (
                    (POWERSHELL_INSTALL, "Write-Error 'Offline'", "Offline", False),
                    (POWERSHELL_RELEASE, "throw 'Offline'", "Offline", False),
                    (
                        POWERSHELL_INSTALL,
                        f"{script}.Substring(0, 3)",
                        "Missing closing",
                        True,
                    ),
                    (
                        POWERSHELL_RELEASE,
                        f"$text = {script}; $text.Substring(0, $text.Length - 1)",
                        "Missing closing",
                        True,
                    ),
                    (POWERSHELL_UPDATE, "''", "Empty Goblins download", True),
                    (POWERSHELL_UPDATE, "Write-Error 'Offline'", "Offline", True),
                ):
                    with self.subTest(version=version, response=response):
                        result = self.run_powershell(invocation, response)
                        self.assertEqual(result.stdout, "")
                        self.assertIn(message, result.stderr)
                        if should_check_exit:
                            self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertEqual(self.snapshot(self.profile), before)
    else:
        install_command = BASH_INSTALL
        update_command = BASH_UPDATE

        def run_terminal(self, shell_arguments, environment, answer, *, encoding=None):
            # The pipeline reads approval from /dev/tty. Let zsh finish editing first.
            launcher = r"""
import fcntl
import os
import select
import subprocess
import sys
import termios

master, slave = os.openpty()
fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
attributes = termios.tcgetattr(slave)
attributes[3] &= ~termios.ECHO
termios.tcsetattr(slave, termios.TCSANOW, attributes)
if sys.argv[-1] == "-i":
    command, answer = sys.argv[1].encode().split(b"\n", 1)
    lines = iter((command + b"\n", b"exit $?\n"))
    terminal = b""
    stdout = bytearray()
    with subprocess.Popen(sys.argv[3:], stdin=slave, stdout=subprocess.PIPE) as shell:
        # zsh can wait for the terminal to drain before running a command or exiting.
        while True:
            readable, _, _ = select.select([master, shell.stdout], [], [])
            if master in readable:
                terminal += os.read(master, 4096)
                if b"READY>" in terminal:
                    os.write(master, next(lines))
                    terminal = b""
            if shell.stdout in readable:
                chunk = os.read(shell.stdout.fileno(), 4096)
                if not chunk:
                    break
                stdout.extend(chunk)
                if answer and stdout.endswith(sys.argv[2].encode()):
                    os.write(master, answer)
                    answer = b""
        if answer:
            raise AssertionError("Missing approval prompt")
        sys.stdout.buffer.write(stdout)
        sys.exit(shell.wait())
os.write(master, sys.argv[1].encode() + b"\x04")
sys.exit(subprocess.call(sys.argv[3:], stdin=slave))
"""
            arguments = [
                sys.executable,
                "-I",
                "-B",
                "-c",
                launcher,
                answer,
                PROMPT,
                *shell_arguments,
            ]
            with subprocess.Popen(
                arguments,
                cwd=self.base,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding=encoding,
                start_new_session=True,
            ) as process:
                try:
                    stdout, stderr = process.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    raise
            return subprocess.CompletedProcess(
                arguments, process.returncode, stdout, stderr
            )

        def test_bash_website_install(self):
            self.check_website_install("bash")

        def test_zsh_website_install(self):
            self.check_website_install("zsh")

        def test_interactive_zsh_website_install(self):
            self.check_website_install("zsh", interactive_startup="")

        def test_interactive_zsh_website_install_without_line_editor(self):
            # Fill the PTY before both the install and exit, even on buffered systems.
            self.check_website_install(
                "zsh",
                interactive_startup="unsetopt zle\npreexec() { printf '%65536s' '' > /dev/tty }\n",
            )

        def check_website_install(self, name, *, interactive_startup=None):
            shell = shutil.which(name)
            if name == "zsh" and shell is None and sys.platform != "darwin":
                self.skipTest("zsh is not installed")
            self.assertIsNotNone(shell, f"{name} is required")
            self.prepare_profile("website")
            # macOS /etc/zshrc invokes locale by name on the isolated PATH.
            if interactive_startup is not None and Path("/usr/bin/locale").is_file():
                (self.work / "locale").symlink_to("/usr/bin/locale")
            invocation = BASH_INSTALL
            environment = dict(
                self.environment,
                HOME=str(self.home),
                USERPROFILE=str(self.home),
                ZDOTDIR=str(self.work),
            )

            def run(response, answer=""):
                command = bash_command(invocation, response)
                if interactive_startup is not None:
                    # Without ZLE the prompt goes to stderr. Signal on the PTY in both modes.
                    (self.work / ".zshrc").write_text(
                        interactive_startup
                        + command.removesuffix(invocation + "\n")
                        + "PROMPT=''\nprecmd() { print -r -- 'READY>' > /dev/tty }\n",
                        encoding="utf-8",
                    )
                    return self.run_terminal(
                        [shell, "-i"], environment, invocation + "\n" + answer
                    )
                return self.run_terminal([shell, "-c", command], environment, answer)

            source = (self.base / "install.sh").read_text(encoding="ascii")
            failure = 'echo "curl: (18) partial file" >&2; return 18'

            def check_cutoff(size, transfer):
                before = self.snapshot(self.profile)
                environment["body"] = source[:size]
                result = run(f'printf %s "$body"; {transfer}')
                self.assertEqual(result.stdout, "")
                if transfer == failure:
                    self.assertIn("curl: (18) partial file", result.stderr)
                if "\n{" in source[:size]:
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn("syntax error", result.stderr)
                self.assertNotIn(VERIFIED.strip(), result.stderr)
                self.assertNotIn(CURRENT.strip(), result.stderr)
                self.assertEqual(self.snapshot(self.profile), before)

            python = self.work / "python3"
            python.unlink()
            python.write_text('#!/bin/sh\n: > "$HOME/python-started"\nexit 99\n')
            python.chmod(0o755)
            for size, transfer in (
                (20, failure),
                (88, failure),
                (len(source) - 2, "return 0"),
                (len(source) - 1, failure),
                (len(source) - 1, "return 0"),
            ):
                with self.subTest(size=size, transfer=transfer):
                    check_cutoff(size, transfer)
            python.unlink()
            python.symlink_to(sys.executable)

            folders = self.missing_folders()
            result = run("cat install.sh", "yes\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.stdout, INSTALL + PROMPT + VERIFIED + NEXT_STEP)
            self.assert_installed({"files": {}, "folders": folders})
            installed = self.snapshot(self.profile)
            result = run("cat install.sh")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.stdout, CURRENT)
            self.assertEqual(self.snapshot(self.profile), installed)

            # A change to a managed file can be applied without another prompt.
            path = self.shared / "goblins/setup.md"
            path.write_bytes(PREVIOUS["goblins/setup.md"])
            state = json.loads(self.receipt.read_bytes())
            key = path.relative_to(self.home).as_posix()
            state["files"][key]["digest"] = sha256(path.read_bytes()).hexdigest()
            self.receipt.write_bytes(json.dumps(state).encode())
            for transfer in (failure, "return 0"):
                with self.subTest(managed=True, transfer=transfer):
                    check_cutoff(len(source) - 1, transfer)

        def test_bash_preview_without_a_terminal_leaves_the_profile_unchanged(self):
            self.prepare_profile("preview")
            before = self.snapshot(self.profile)
            result = subprocess.run(
                ["bash", "-c", BASH_PREVIEW],
                cwd=self.base,
                env=dict(
                    self.environment,
                    HOME=str(self.home),
                    USERPROFILE=str(self.home),
                    script=(self.base / "install.sh").read_text(encoding="utf-8"),
                ),
                input="yes\n",
                start_new_session=True,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                result.stdout, INSTALL + "Preview only. No changes made.\n"
            )
            self.assertEqual(self.snapshot(self.profile), before)

        def test_bash_preview_rejects_blank_and_truncated_launcher_text(self):
            self.prepare_profile("incomplete preview")
            before = self.snapshot(self.profile)
            source = (self.base / "install.sh").read_text(encoding="utf-8")
            for script in (
                "   ",
                source[:20],
                source[:88],
                source[:-2],
                source[:-1],
                source + "\n",
            ):
                with self.subTest(length=len(script)):
                    result = subprocess.run(
                        ["bash", "-c", BASH_PREVIEW],
                        cwd=self.base,
                        env=dict(self.environment, HOME=str(self.home), script=script),
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                        capture_output=True,
                        timeout=30,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertEqual(result.stdout, b"")
                    self.assertEqual(result.stderr, b"")
                    self.assertEqual(self.snapshot(self.profile), before)

        def test_bootstrap_bash(self):
            self.check_profiles("bash")

        def test_bash_rejects_failed_or_incomplete_script_downloads(self):
            self.prepare_profile("download")
            source = (self.base / "install.sh").read_text(encoding="ascii")
            early = source[: source.index("set -eu") + len("set")]
            responses = (
                (BASH_INSTALL, "", 22),
                (BASH_INSTALL, early, 0),
                (BASH_RELEASE, source[:-1], 0),
                (BASH_UPDATE, source[:-1], 18),
            )
            environment = dict(
                self.environment, HOME=str(self.home), USERPROFILE=str(self.home)
            )
            python = self.work / "python3"
            python.unlink()
            python.write_text(
                "#!/bin/sh\necho started > python-started\n", encoding="ascii"
            )
            python.chmod(0o755)
            before = self.snapshot(self.base)
            for (shell, _), (invocation, body, status) in product(HOSTS, responses):
                with self.subTest(shell=shell, invocation=invocation, status=status):
                    response = 'printf %s "$body"'
                    if status:
                        response += (
                            f"; echo 'curl: ({status}) failed' >&2; return {status}"
                        )
                    result = subprocess.run(
                        [shutil.which(shell), "-c", bash_command(invocation, response)],
                        cwd=self.base,
                        env=dict(environment, body=body),
                        input="yes\n",
                        start_new_session=True,
                        text=True,
                        capture_output=True,
                        timeout=30,
                        check=False,
                    )
                    self.assertEqual(result.stdout, "")
                    if status:
                        self.assertIn(f"curl: ({status})", result.stderr)
                    if body:
                        self.assertIn("syntax error", result.stderr)
                        self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(self.snapshot(self.base), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
