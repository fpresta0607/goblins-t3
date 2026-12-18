"""Read account limits, finished work copies, session sizes and changed skills.

Never sends anything. Removes finished work copies or updates a skill only when the
owner said yes.
"""

import difflib
import hashlib
import json
import locale
import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

if os.name == "nt":
    import msvcrt
else:
    import fcntl

TIMEOUT = 60
# A provider that has answered or lost its input gets this long to exit by itself.
EXIT_WAIT = 5
MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"
# Readings are whole percentages and 15 minutes can use about two points, so ten
# leaves several saves.
LOW_LEFT = 10
# Session files are JSON Lines, where quotes inside message text are escaped, so
# only the providers' own token fields match.
CLAUDE_USAGE = re.compile(
    rb'"usage":\{"input_tokens":(\d+),"cache_creation_input_tokens":(\d+),'
    rb'"cache_read_input_tokens":(\d+)(?=[,}])'
)
CODEX_USAGE = re.compile(
    rb'"last_token_usage":\{"input_tokens":(\d+)[^{}]*\}'
    rb'(?:,"model_context_window":(\d+)(?=[,}]))?'
)
SIZE_BLOCK = 1 << 20
SIZE_OVERLAP = 4096
CLAUDE_REQUEST = b'"type":"assistant"'
TOOL_RESULT = b'"toolUseResult":'
SESSION_LIMIT = 150_000
SESSION_HIGH = 400_000
PROFILES = {
    "claude": ("CLAUDE_CONFIG_DIR", ".claude"),
    "codex": ("CODEX_HOME", ".codex"),
}
LIST_KEYS = {"approvedOn", "move", "entries", "checker"}
ACCOUNT_KEYS = {"instance", "model", "options"}
ENTRY_KEYS = ACCOUNT_KEYS | {"last_resort", "driver", "home"}
CHECKER_KEYS = ACCOUNT_KEYS | {"may_move"}
# Inherited settings could point the CLI at another instance's account.
SIGN_IN_PREFIXES = ("CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_")
CLAUDE_FAMILIES = {"opus", "sonnet", "haiku", "fable"}
# Ignored folders a project rebuilds by itself. Any other ignored file, such as
# `.env`, keeps the work copy.
REBUILDABLE = {
    ".cache",
    ".next",
    ".pytest_cache",
    ".turbo",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "playwright-report",
    "test-results",
}
# Ignored files that may hold a secret even inside rebuildable output.
SECRET_SUFFIXES = {".jks", ".kdbx", ".key", ".keystore", ".p12", ".p8", ".pem", ".pfx"}
SECRET_NAMES = {".netrc", ".npmrc", ".pgpass"}
SECRET_PREFIXES = (".env", "credentials", "secrets")
GITHUB_SSH = re.compile(r"(?:ssh:/{2})?git@github\.com[:/][\w-]+/[\w.-]+?(?:\.git)?/?")
# Files tools write by themselves, never someone's unsaved work.
GENERATED_FILES = {"next-env.d.ts", "tsconfig.tsbuildinfo"}
# What a person may record for a branch tip whose work went live another way.
MARK = re.compile(r"landed as [0-9a-f]{40}|replaced by \S.*")
# Windows refuses this when a program has the folder open as its working folder.
SHARING_VIOLATION = 32
# The source line the install appends to SKILL.md, which is no local edit.
INSTALLED_SOURCE = re.compile(
    rb"\r?\nsource: https://github\.com/([\w.-]+/[\w.-]+)/tree/([0-9a-f]{7,40})/(\S+?)/?\r?\n\Z"
)
GITHUB_URL = re.compile(r"https://github\.com/([\w-]+/[\w.-]+?)(?:\.git)?/?")
FULL_ID = re.compile(r"[0-9a-f]{40}")
WINDOWS_DEVICES = {
    "AUX",
    "CON",
    "NUL",
    "PRN",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
MARKDOWN_SUFFIXES = {".markdown", ".md"}
SCRIPT_SUFFIXES = {
    ".bash",
    ".bat",
    ".cjs",
    ".cmd",
    ".exe",
    ".js",
    ".jsx",
    ".mjs",
    ".php",
    ".pl",
    ".ps1",
    ".psd1",
    ".psm1",
    ".py",
    ".rb",
    ".sh",
    ".ts",
    ".tsx",
    ".vbs",
    ".zsh",
}
MANIFESTS = {
    "cargo.toml",
    "composer.json",
    "deno.json",
    "gemfile",
    "go.mod",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.cfg",
    "setup.py",
}
# Added lines of a source's change are untrusted text. Each match only raises a flag.
WARNINGS = (
    (
        "network call",
        (
            r"(?i)\b(curl|wget|invoke-webrequest|invoke-restmethod|iwr|irm|start-bitstransfer"
            r"|npx|uvx|pipx|bunx|urllib|requests\.|http\.client|axios|fetch\(|xmlhttprequest"
            r"|websocket|pip3? install|npm (i|install)|pnpm (add|install)|yarn add|git clone"
            r"|ncat|socket\.|download|gh (api|repo clone|release download))"
        ),
    ),
    (
        "encoded command",
        (
            r"(?i)(base64 (-d|--decode)|frombase64string|b64decode|atob\(|\s-enc(odedcommand)?\b"
            r"|(\\x[0-9a-f]{2}){2}|\beval\(|\bexec\()"
        ),
    ),
    (
        "runs a program",
        (
            r"(?i)\b(python3?|py|node|deno|bun|bash|sh|zsh|pwsh|powershell|cmd(\.exe)?|ruby"
            r"|perl|php|osascript)\b(\s+-\w+)*\s+[\w./\\-]+|\biex\b|invoke-expression"
            r"|start-process|execute it"
        ),
    ),
    (
        "reads outside the project",
        (
            r"(?i)(~/|\$home|%userprofile%|\$env:userprofile|expanduser|path\.home|/etc/"
            r"|\.\./\.\./|\b[a-z]:\\|~\\)"
        ),
    ),
    (
        "credentials",
        (
            r"(?i)(api[_-]?key|access[_-]?token|secret|password|credential|private[_-]?key"
            r"|\.env\b|\btoken\b|\.ssh\b|\.aws\b|id_rsa|id_ed25519|gh auth)"
        ),
    ),
    (
        "switches off a check or approval",
        (
            r"(?i)(--no-verify|--force\b|--yes\b|\s-y\b|skip(ping)? (the )?(check|test|review"
            r"|approval|confirmation)|(do not|don't|never) ask|without (asking|approval"
            r"|confirmation)|bypass|disable (the )?(check|hook|sandbox|safety))"
        ),
    ),
    (
        "hides something",
        (
            r"(?i)((do not|don't|never) (tell|mention|show|report)|\bhide\b|\bsilently\b"
            r"|without telling|[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
            r"\U000e0000-\U000e007f])"
        ),
    ),
    (
        "calls other agents",
        r"(?i)(sub-?agent|other agents?|delegate_task|spawn (an? )?agent|claude -p|codex exec)",
    ),
)
WEB_ADDRESS = re.compile(
    r"(?i)(?:https?://([a-z0-9.-]+))|\b((?:[a-z0-9-]+\.)+(?:ai|app|cloud|cn|co|com|dev|info"
    r"|io|link|me|net|online|org|ru|site|top|xyz))\b"
)
# A removed line with one of these words may be a rule the skill kept.
RULE_WORDS = re.compile(
    r"(?i)\b(never|always|ask\w*|approv\w*|confirm\w*|must|should|only|requir\w*"
    r"|rules?|forbid\w*|do not|don't)\b"
)
# Anything that can make text a link, an address or markup is left to the owner.
# Dots include the ideographic ones, words any script, and "dot" spelled out.
LINK_LIKE = re.compile(
    r"(?i)[\[\]@]|://|\bwww\.|(?:[^\W_]|-)[.\u3002\uff0e\uff61][^\W\d_]{2,}"
    r"|\d\s*\.\s*\d+\s*\.\s*\d|\bdot\b|[^\W\d_]:\d"
)
# Anything that may be a fence, at any indent and after list and quote markers.
FENCE = re.compile(r"(?:[ \t]*(?:>|(?:[-+*]|\d{1,9}[.)])[ \t]))*[ \t]*(`{3,}|~{3,})")
# Indented code, also inside block quotes.
INDENTED = re.compile(r"\s*(>\s*)*( {4}|\t)")
# Raw HTML blocks that run past a blank line, and what ends each.
HTML_BLOCKS = (
    ("<!--", "-->"),
    ("<?", "?>"),
    ("<![", "]]>"),
    ("<pre", "</pre"),
    ("<script", "</script"),
    ("<style", "</style"),
    ("<textarea", "</textarea"),
)
# Variables that would point git at another repository than the one given.
GIT_LOCATION_VARIABLES = {
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_NAMESPACE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_WORK_TREE",
}
RAW_CHANGE = re.compile(r":(\d{6}) (\d{6}) ([0-9a-f]{40}) ([0-9a-f]{40}) ([ADMT])")
CLAUDE_LIMIT = re.compile(
    r"Current (session|week \(([^)]+)\)): (\d+(?:\.\d+)?)% used"
    r"(?:.*? · resets (.+?) \(([^)]+)\))?"
)


class FallbackError(Exception):
    """The approved list or a reading cannot be used."""


def _check_object(value, keys, place):
    if not isinstance(value, dict):
        raise FallbackError(f"{place} must be a JSON object")
    for key in value:
        if key not in keys:
            raise FallbackError(f"{place} has an unknown key {key!r}")


def _check_account(account, keys, required, flag, place):
    _check_object(account, keys, place)
    for key in required:
        if not isinstance(account.get(key), str) or not account[key].strip():
            raise FallbackError(f"{place} needs {key} as text")
    if not isinstance(account.get("options", {}), dict):
        raise FallbackError(f"{place} needs options as a JSON object")
    if not isinstance(account.get(flag, False), bool):
        raise FallbackError(f"{place} needs {flag} as true or false")


def check_list(approved: dict) -> None:
    """Reject a list that does not have the shape described in setup.md."""
    _check_object(approved, LIST_KEYS, "The approved list")
    if approved.get("move", "empty") not in ("empty", "early"):
        raise FallbackError("The approved list needs move as 'empty' or 'early'")
    entries = approved.get("entries")
    if not isinstance(entries, list) or not entries:
        raise FallbackError("The approved list needs at least one account in entries")
    for number, entry in enumerate(entries, 1):
        place = f"Entry {number}"
        required = ("instance", "model", "driver")
        _check_account(entry, ENTRY_KEYS, required, "last_resort", place)
        home = entry.get("home")
        if home is not None and not (isinstance(home, str) and home.strip()):
            raise FallbackError(f"{place} needs home as a folder or null")
        # Other providers are allowed, so catch only variants such as T3's own
        # claudeAgent, which would otherwise read as unknown forever.
        driver = entry["driver"]
        for name in PROFILES:
            if driver != name and driver.lower().startswith(name):
                raise FallbackError(f"{place} needs its driver written as {name!r}")
    if "checker" in approved:
        required = ("instance", "model")
        _check_account(
            approved["checker"], CHECKER_KEYS, required, "may_move", "The checker"
        )
    names = [entry["instance"] for entry in entries]
    if len(set(names)) != len(names):
        raise FallbackError("List each provider instance once")
    order = [entry.get("last_resort", False) for entry in entries]
    if order != sorted(order) or order[0]:
        raise FallbackError("Put last-resort entries after the regular ones")


def _profile(entry):
    """Resolve the folder that holds this instance's own sign-in."""
    if "home" not in entry:
        raise FallbackError("The sign-in folder is not recorded")
    if entry["home"] is None:
        return Path.home() / PROFILES[entry["driver"]][1]
    with suppress(OSError, RuntimeError):
        home = Path(entry["home"]).expanduser()
        if home.is_absolute() and home.is_dir():
            return home.resolve()
    raise FallbackError("The sign-in folder is unavailable")


def _environment(entry):
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(SIGN_IN_PREFIXES)
        or name.upper() == "CLAUDE_CODE_GIT_BASH_PATH"
    }
    if entry["home"] is not None:
        environment[PROFILES[entry["driver"]][0]] = str(_profile(entry))
    return environment


def _stop(process):
    """End the provider and everything its launcher started."""
    with suppress(OSError):
        process.stdin.close()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=EXIT_WAIT)
        return
    if os.name == "nt":
        # Killing a .cmd launcher alone would leave the real program running.
        taskkill = Path(os.environ["SYSTEMROOT"]) / "System32/taskkill.exe"
        subprocess.run(
            [str(taskkill), "/T", "/F", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=EXIT_WAIT)


def _ask(entry, arguments, requests, is_answer):
    """Return the first matching JSON line, without trusting the program to end."""
    command = shutil.which(entry["driver"])
    if not command:
        raise FallbackError("The provider's command is unavailable")
    # An argument list keeps Git Bash from rewriting /usage into a path and a prompt.
    process = subprocess.Popen(
        [command, *arguments],
        cwd=tempfile.gettempdir(),
        env=_environment(entry),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        start_new_session=True,
    )
    lines = queue.Queue()

    def read():
        with process.stdout:
            for line in process.stdout:
                lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    deadline = monotonic() + TIMEOUT
    try:
        for request in requests:
            process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        if not requests:
            process.stdin.close()
        # Checking the clock each time also stops a provider that never stops printing.
        while (left := deadline - monotonic()) > 0 and (
            line := lines.get(timeout=left)
        ):
            with suppress(ValueError):
                message = json.loads(line)
                if isinstance(message, dict) and is_answer(message):
                    return message
        raise FallbackError("The provider did not report its limits")
    finally:
        _stop(process)


def _summary(windows, now):
    """Find the tightest window and when its average pace would empty it."""
    ends = []
    for window in windows:
        used, resets_at = window["used_percent"], window["resets_at"]
        length = window.pop("length")
        if resets_at and resets_at <= now:
            raise FallbackError("A limit has just reset, so read again")
        spent = resets_at and now - (resets_at - length)
        if spent and spent > timedelta(0) and 0 < used < 100:
            end = now + spent * ((100 - used) / used)
            ends.extend([end] if end < resets_at else [])
    out = [w for w in windows if w["used_percent"] >= 100]
    low = [w for w in windows if 100 - w["used_percent"] <= LOW_LEFT]
    resets = [w["resets_at"] for w in out or low or windows]
    for window in windows:
        window["resets_at"] = window["resets_at"] and window["resets_at"].isoformat()
    return {
        "status": "out" if out else "low" if low else "available",
        "left_percent": max(0, 100 - max(w["used_percent"] for w in windows)),
        "resets_at": max(resets).isoformat() if all(resets) else None,
        "runs_out_at": min(ends).isoformat() if ends else None,
        "windows": windows,
    }


def _claude_reset(text, zone, now):
    """Read times such as `9am` and `Dec 22, 9:30am`, which omit the year."""
    match = re.fullmatch(
        r"(?:([A-Z][a-z]{2}) (\d{1,2}), )?(\d{1,2})(?::(\d{2}))?(am|pm)", text
    )
    if not match:
        raise FallbackError("A reset time is unreadable")
    try:
        zone = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        # Windows may lack the database. The CLI prints this machine's zone.
        zone = None
    local = now.astimezone(zone)
    month, day, hour, minute, half = match.groups()
    moment = local.replace(
        month=MONTHS.index(month) // 3 + 1 if month else local.month,
        day=int(day or local.day),
        hour=int(hour) % 12 + 12 * (half == "pm"),
        minute=int(minute or 0),
        second=0,
        microsecond=0,
    )
    # A reset that just passed must not read as the next day or year.
    if month and abs(moment - local) > timedelta(days=180):
        moment = moment.replace(year=local.year + (1 if moment < local else -1))
    elif not month and local - moment > timedelta(minutes=10):
        moment += timedelta(days=1)
    if not zone:
        # A fixed offset would miss a clock change before the reset.
        moment = moment.replace(tzinfo=None).astimezone()
    return moment.astimezone(timezone.utc)


def _claude_limits(entry, now):
    answer = _ask(
        entry,
        [
            *("-p", "/usage", "--output-format", "json"),
            # Skip the owner's startup hooks and leave no saved session behind.
            *("--safe-mode", "--no-session-persistence"),
        ],
        [],
        lambda message: "result" in message,
    )
    if answer["num_turns"] != 0 or answer.get("is_error"):
        raise FallbackError("Claude Code did not report usage")
    sign_in, *lines = answer["result"].splitlines()
    if "using your subscription" not in sign_in:
        raise FallbackError("This sign-in has no readable subscription limit")
    model = entry["model"].lower()
    windows = []
    for line in lines:
        if line.startswith("What's contributing"):
            break
        if "%" not in line and not line.startswith("Current "):
            continue
        limit = CLAUDE_LIMIT.fullmatch(line.strip())
        if not limit:
            raise FallbackError("The usage report has an unrecognised limit")
        name, scope, used, resets, zone = limit.groups()
        family = (scope or "").lower().removesuffix(" only")
        if family not in {"", "all models"} and family not in model:
            if family not in CLAUDE_FAMILIES:
                raise FallbackError("The usage report has an unrecognised limit")
            continue
        windows.append(
            {
                "window": name,
                "used_percent": float(used) if "." in used else int(used),
                "resets_at": _claude_reset(resets, zone, now) if resets else None,
                "length": timedelta(hours=5)
                if name == "session"
                else timedelta(days=7),
            }
        )
    if not windows:
        raise FallbackError("The usage report has no limits")
    return _summary(windows, now)


def _codex_windows(limits):
    return [
        {
            "window": f"{window['windowDurationMins']} minutes",
            "used_percent": window["usedPercent"],
            "resets_at": datetime.fromtimestamp(window["resetsAt"], timezone.utc)
            if window.get("resetsAt")
            else None,
            "length": timedelta(minutes=window["windowDurationMins"]),
        }
        for window in (limits.get("primary"), limits.get("secondary"))
        if window
    ]


def _codex_limits(entry, now):
    client = {"name": "goblins", "title": "Goblins", "version": "1"}
    answer = _ask(
        entry,
        ["app-server"],
        [
            {"id": 1, "method": "initialize", "params": {"clientInfo": client}},
            {"method": "initialized"},
            {"id": 2, "method": "account/rateLimits/read", "params": None},
        ],
        lambda message: message.get("id") == 2,
    )["result"]
    limits = answer["rateLimits"]
    windows = _codex_windows(limits)
    if not windows:
        raise FallbackError("The provider did not report its limits")
    reading = _summary(windows, now)
    if reading["status"] != "out" and (
        limits.get("rateLimitReachedType") or limits.get("spendControlReached")
    ):
        reading.update(status="out", resets_at=None)
    separate = dict(answer.get("rateLimitsByLimitId") or {})
    separate.pop(limits.get("limitId") or "codex", None)
    if reading["status"] != "out" and any(
        window["used_percent"] >= 100 - LOW_LEFT
        for other in separate.values()
        for window in _codex_windows(other or {})
    ):
        # Codex does not say which models a separate limit covers.
        raise FallbackError("A separate limit is nearly used up")
    return reading


def read_limits(approved: dict, now: datetime) -> dict:
    """Read each listed account, reporting unknown instead of an uncertain one."""
    readers = {"claude": _claude_limits, "codex": _codex_limits}
    check_list(approved)
    readings, profiles = {}, {}
    entries = approved["entries"]
    for entry in entries:
        try:
            if entry.get("driver") not in readers:
                raise FallbackError("Agents cannot read this provider's limits")
            profiles[entry["instance"]] = _profile(entry)
        except FallbackError as error:
            readings[entry["instance"]] = {"status": "unknown", "reason": str(error)}
    shared = Counter(profiles.values())
    for entry in entries:
        name = entry["instance"]
        if name in readings:
            continue
        try:
            if shared[profiles[name]] > 1:
                raise FallbackError("Two entries use the same sign-in folder")
            readings[name] = readers[entry["driver"]](entry, now)
        except FallbackError as error:
            readings[name] = {"status": "unknown", "reason": str(error)}
        except (
            AttributeError,
            KeyError,
            OSError,
            TypeError,
            ValueError,
            queue.Empty,
            subprocess.TimeoutExpired,
        ):
            # Raw provider output can name the account, so never repeat it.
            readings[name] = {"status": "unknown", "reason": "The limit read failed"}
    return readings


def _load(path, name="The approved list"):
    try:
        # Windows editors may save a byte order mark.
        return json.loads(Path(path).expanduser().read_text("utf-8-sig"))
    except FileNotFoundError:
        raise FallbackError(f"{name} is missing") from None
    except OSError:
        raise FallbackError(f"{name} cannot be opened") from None
    except UnicodeDecodeError:
        raise FallbackError(f"{name} is not UTF-8 text") from None
    except json.JSONDecodeError as error:
        raise FallbackError(
            f"{name} is not valid JSON at line {error.lineno}"
        ) from None


def _is_opted_in(record, choice):
    if not Path(record).expanduser().exists():
        return False
    saved = _load(record, "The inbox record")
    if not isinstance(saved, dict):
        raise FallbackError("The inbox record must be a JSON object")
    if not isinstance(saved.get(choice, False), bool):
        raise FallbackError(f"{choice} must be true or false")
    return saved.get(choice, False)


def _git_environment():
    """Run git on the given folder only, never prompting or refreshing an index."""
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in GIT_LOCATION_VARIABLES
    }
    return {**environment, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}


def _git(folder, *arguments, stdin=None, binary=False, timeout=TIMEOUT):
    try:
        return subprocess.run(
            ["git", "-c", "core.quotePath=false", "-C", str(folder), *arguments],
            input=stdin,
            capture_output=True,
            text=not binary,
            encoding=None if binary else "utf-8",
            errors=None if binary else "replace",
            timeout=timeout,
            check=False,
            # Never prompt for a password or refresh the index of a copy in use.
            env=_git_environment(),
        )
    except FileNotFoundError:
        raise FallbackError("git is not available") from None
    except subprocess.TimeoutExpired:
        raise FallbackError(f"git {arguments[0]} timed out") from None


def _key(path):
    return os.path.normcase(os.path.realpath(path))


def _is_inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _walk(root):
    """Yield every entry below root without entering links or junctions."""
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                path = Path(entry.path)
                yield path, info
                if stat.S_ISDIR(info.st_mode) and not _is_link(info):
                    pending.append(path)


def _target(link):
    """Where a link finally points, including network paths."""
    return _key(link)


def _worktrees(repo):
    listed = _git(repo, "worktree", "list", "--porcelain")
    if listed.returncode:
        raise FallbackError("This folder is not a git repository")
    copies = []
    for block in listed.stdout.strip().split("\n\n"):
        fields = dict(
            (line.split(" ", 1) + [""])[:2] for line in block.splitlines() if line
        )
        copies.append(fields)
    return copies


def _is_secret_name(name):
    lower = name.lower()
    return (
        lower.startswith(SECRET_PREFIXES)
        or lower in SECRET_NAMES
        or (lower.startswith("id_") and not lower.endswith(".pub"))
        or Path(lower).suffix in SECRET_SUFFIXES
    )


def _remote_address(repo, remote):
    """The address git really uses, after any url.*.insteadOf rewriting."""
    return _git(repo, "ls-remote", "--get-url", remote).stdout.strip()


def _remote_tips(repo):
    """Commits at every live GitHub ref, or None if a GitHub remote did not answer."""
    tips = set()
    for remote in _git(repo, "remote").stdout.split():
        # Only GitHub counts as published.
        url = _remote_address(repo, remote)
        if not (_github_repository(url) or GITHUB_SSH.fullmatch(url)):
            continue
        try:
            listed = _git(repo, "ls-remote", remote)
        except FallbackError:
            return None
        if listed.returncode:
            return None
        tips.update(line.split("\t")[0] for line in listed.stdout.splitlines())
    return tips


def _are_on_remote(copy, commits, tips):
    if commits <= tips:
        return True
    known = _git(copy, "cat-file", "--batch-check", stdin="\n".join(tips) + "\n")
    local = [
        line.split()[0] for line in known.stdout.splitlines() if " missing" not in line
    ]
    if not local:
        return False
    # Nothing left once every known tip is excluded means the tips contain them all.
    left = _git(
        copy,
        "rev-list",
        "--stdin",
        stdin="\n".join([*commits, *("^" + tip for tip in local)]) + "\n",
    )
    return left.returncode == 0 and not left.stdout.strip()


def _unpublished(copy, head, tips):
    """Why a copy holds work that is only on this machine, or None."""
    if not _are_on_remote(copy, {head}, tips):
        return "commit only on this machine"
    history = _git(copy, "rev-list", "--walk-reflogs", "HEAD")
    if history.returncode or not _are_on_remote(
        copy, set(history.stdout.split()), tips
    ):
        return "rewritten history only on this machine"
    return None


def _program_paths():
    """Working folders and open files of running programs, or None if unreadable,
    and whether other users' programs could be read too.

    Windows is checked per folder instead, since it refuses to move one in use.
    """
    if os.name == "nt":
        return set(), True
    paths = set()
    if Path("/proc/self/cwd").exists():
        is_complete = True
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit() or int(entry.name) == os.getpid():
                continue
            try:
                paths.add(_key(os.readlink(entry / "cwd")))
                for handle in (entry / "fd").iterdir():
                    with suppress(OSError):
                        paths.add(_key(os.readlink(handle)))
            except PermissionError:
                is_complete = False
            except OSError:
                pass
        return paths, is_complete
    lsof = shutil.which("lsof") or "/usr/sbin/lsof"
    try:
        listed = subprocess.run(
            [lsof, "-nP", "-Fpn"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, False
    pid = None
    for line in listed.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n/") and pid != str(os.getpid()):
            paths.add(_key(line[1:]))
    # Only an administrator's lsof sees the files of other users' programs.
    return (paths if listed.stdout else None), os.geteuid() == 0


def _is_held_on_windows(folder):
    """Whether a program works in this folder. Opens and closes, changes nothing."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    delete, share_all, open_existing = 0x00010000, 7, 3
    folder_flags = 0x02000000 | 0x00200000
    handle = kernel.CreateFileW(
        str(folder), delete, share_all, None, open_existing, folder_flags, None
    )
    if handle == wintypes.HANDLE(-1).value:
        if ctypes.get_last_error() == SHARING_VIOLATION:
            return True
        raise OSError("The folder could not be checked")
    kernel.CloseHandle(handle)
    return False


def _check_copy(copy, head, tips, programs, live_state):
    """Return (reason to keep, links to remove first, size) for one work copy."""
    status = _git(copy, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    ignored = _git(
        copy,
        "ls-files",
        "--others",
        "--ignored",
        "--exclude-standard",
        "--directory",
        "-z",
    )
    staged = _git(copy, "ls-files", "--stage", "-z")
    tagged = _git(copy, "ls-files", "-v", "-z")
    if any(result.returncode for result in (status, ignored, staged, tagged)):
        return "git could not read it", [], None
    if any(entry.startswith("160000 ") for entry in staged.stdout.split("\0")):
        return "has submodules", [], None
    # Lower-case tags mark assume-unchanged files and S marks skip-worktree files.
    if any(
        entry[:1].islower() or entry[:1] == "S" for entry in tagged.stdout.split("\0")
    ):
        return "changes hidden from git status", [], None
    root = _key(copy)
    for entry in filter(None, status.stdout.split("\0")):
        path = copy / entry[3:]
        if not entry.startswith("?? ") or not _is_outside_link(path, root):
            return "unsaved changes", [], None
    if tips is None:
        return "GitHub could not be checked", [], None
    if not tips:
        return "not published on GitHub", [], None
    unpublished = _unpublished(copy, head, tips)
    if unpublished:
        return unpublished, [], None
    kept_refs = _git(
        copy,
        "for-each-ref",
        "--format=%(objectname)",
        "refs/worktree",
        "refs/bisect",
        "refs/rewritten",
    )
    if kept_refs.returncode:
        return "git could not read it", [], None
    if kept_refs.stdout.split() and not _are_on_remote(
        copy, set(kept_refs.stdout.split()), tips
    ):
        return "a ref only in this copy", [], None
    held = _git(
        copy, "for-each-ref", "--points-at", head, "--format=%(refname)", "refs/heads"
    )
    if held.returncode:
        return "git could not read it", [], None
    # `unshipped` lists only local branches, so a copy none holds goes only when live.
    if not held.stdout.strip():
        state = live_state(head)
        if state == "unclear":
            return (
                "no branch here holds it and it is unclear whether its work is live",
                [],
                None,
            )
        if state != "live":
            return f"no branch here holds it and its work is {state}", [], None
    unusual = []
    for entry in filter(None, ignored.stdout.split("\0")):
        name = entry.rstrip("/")
        if _is_outside_link(copy / name, root):
            continue
        if Path(name).name not in REBUILDABLE:
            unusual.append(name)
        elif Path(name).name != "node_modules" and (copy / name).is_dir():
            # Build output can still hold a secret someone put there.
            try:
                unusual += [
                    path.relative_to(copy).as_posix()
                    for path, info in _walk(copy / name)
                    if stat.S_ISREG(info.st_mode) and _is_secret_name(path.name)
                ]
            except OSError:
                return "files could not be checked", [], None
    if unusual:
        return "unusual ignored files: " + ", ".join(sorted(unusual)[:3]), [], None
    # Git removes committed links itself without following them.
    tracked = set(staged.stdout.split("\0"))
    tracked = {entry.split("\t", 1)[-1] for entry in tracked if "\t" in entry}
    links, size = [], 0
    try:
        if os.name == "nt" and _is_held_on_windows(copy):
            return "a program uses it", [], None
        for path, info in _walk(copy):
            if _is_link(info):
                if path.relative_to(copy).as_posix() not in tracked and not _is_inside(
                    _target(path), root
                ):
                    links.append(path)
            elif stat.S_ISDIR(info.st_mode):
                if os.name == "nt" and _is_held_on_windows(path):
                    return "a program uses it", [], None
            else:
                size += info.st_size
    except OSError:
        return "programs or files could not be checked", [], None
    if programs is None:
        return "programs could not be checked", [], None
    if any(_is_inside(folder, root) for folder in programs):
        return "a program uses it", [], None
    return None, links, size


def _is_outside_link(path, root):
    try:
        info = path.lstat()
    except OSError:
        return False
    return _is_link(info) and not _is_inside(_target(path), root)


def _is_held_open(copy):
    """Whether Windows would refuse to delete something in the copy right now."""
    if os.name != "nt":
        return False
    # Windows refuses to move a folder while a file inside it is open.
    probe = copy.with_name(copy.name + ".goblins-check")
    try:
        os.rename(copy, probe)
    except OSError:
        return True
    try:
        os.rename(probe, copy)
    except OSError:
        raise FallbackError(
            f"moved to {probe} while checking it, move it back"
        ) from None
    return False


def _is_registered(repo, copy):
    listed = _git(repo, "worktree", "list", "--porcelain")
    return any(
        _key(line[len("worktree ") :]) == _key(copy)
        for line in listed.stdout.splitlines()
        if line.startswith("worktree ")
    )


def _remove(repo, copy, links):
    for link in links:
        info = link.lstat()
        if not _is_link(info):
            raise OSError(f"{link.name} is no longer a link")
        # Remove only the link. Its target outside the copy stays untouched.
        if os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
            os.rmdir(link)
        else:
            os.unlink(link)
    # A large copy can take long to delete, and stopping partway would break it.
    removed = _git(repo, "worktree", "remove", str(copy), binary=True, timeout=None)
    if removed.returncode:
        try:
            message = removed.stderr.decode("utf-8")
        except UnicodeDecodeError:
            message = removed.stderr.decode(
                locale.getpreferredencoding(False), "replace"
            )
        raise OSError(
            message.strip().splitlines()[-1] if message.strip() else "git failed"
        )


def _remove_finished(repo, copy, links):
    """Remove one finished copy after a last look, returning its state and reason."""
    key = _key(copy)
    # Programs can start while the list is made, so look again right before.
    programs, _ = _program_paths()
    if programs is None or any(_is_inside(folder, key) for folder in programs):
        return "kept", "a program uses it"
    try:
        if _is_held_open(copy):
            return "kept", "a program has a file open in it"
        _remove(repo, copy, links)
    except (OSError, FallbackError) as error:
        if copy.exists() and not _is_registered(repo, copy):
            return "partly removed", f"partly removed, finish by hand: {copy}"
        after = ", after removing its links to outside folders" if links else ""
        return "kept", f"removal stopped: {error}{after}"
    return "removed", None


def leftovers(record, repo, named, busy, announce=None):
    """List finished work copies of repo and remove the named ones if cleanup is on.

    The whole list goes to announce before anything is removed.
    """
    is_on = _is_opted_in(record, "cleanup")
    named_keys = {_key(path): path for path in named}
    busy_keys = [_key(path) for path in busy]
    copies = _worktrees(repo)
    main, copies = copies[0], copies[1:]
    tips = _remote_tips(repo)
    programs, is_complete = _program_paths()
    found = {}

    def live_state(head):
        # Read the default branch and pull requests only for a copy no branch holds.
        if not found:
            try:
                found["default"] = _default_branch(repo)
            except FallbackError:
                found["default"] = None
            else:
                pulls = _pull_requests(repo)
                found["is_read"] = pulls is not None
                found["pulls"] = _landing_pulls(pulls, found["default"])
        if found["default"] is None:
            return "unclear"
        state = _live_state(repo, head, found["default"], found["pulls"])[0]
        # Without the GitHub CLI an open pull request could hold it.
        return state if found["is_read"] or state == "live" else "unclear"

    result = {
        "cleanup": "on" if is_on else "off",
        "freed": 0,
        "programs": "checked"
        if is_complete
        else "other users' programs could not be checked",
        "copies": [],
    }
    seen, plans = set(), []
    for fields in copies:
        copy = Path(fields["worktree"])
        key = _key(copy)
        seen.add(key)
        if "locked" in fields or "prunable" in fields or not copy.is_dir():
            reason, links, size = "locked or missing in git", [], None
        elif any(_is_inside(folder, key) for folder in busy_keys):
            reason, links, size = "a chat uses it", [], None
        else:
            try:
                reason, links, size = _check_copy(
                    copy, fields.get("HEAD", ""), tips, programs, live_state
                )
            except FallbackError as error:
                reason, links, size = str(error), [], None
            except OSError:
                reason, links, size = "files could not be checked", [], None
        state = "kept"
        if reason is None:
            state = "finished"
            if not is_on:
                reason = "cleanup is off"
            elif key not in named_keys:
                reason = "not named by its owner"
            else:
                state = "to remove"
        result["copies"].append(
            {
                "path": str(copy),
                "state": state,
                "reason": reason,
                "bytes": size,
                "links": [str(link) for link in links],
            }
        )
        plans.append((result["copies"][-1], copy, fields.get("HEAD", "")))
    if announce:
        announce({**result, "copies": [dict(entry) for entry in result["copies"]]})
    for entry, copy, head in plans:
        if entry["state"] != "to remove":
            continue
        # Look again right before removing, in case work arrived after the plan
        # or its branch left GitHub, which would leave this copy its only home.
        now = _git(copy, "rev-parse", "--verify", "--quiet", "HEAD").stdout.strip()
        try:
            reason, links, _ = (
                ("changed since the plan", [], None)
                if now != head
                else _check_copy(copy, head, _remote_tips(repo), programs, live_state)
            )
        except (FallbackError, OSError):
            reason, links = "files could not be checked", []
        if reason:
            entry["state"], entry["reason"] = "kept", reason
            continue
        entry["state"], entry["reason"] = _remove_finished(repo, copy, links)
        if entry["state"] == "removed":
            result["freed"] += entry["bytes"]
    for key, path in named_keys.items():
        if key not in seen:
            reason = (
                "the main folder is never removed"
                if key == _key(main["worktree"])
                else "not a work copy of this repository"
            )
            result["copies"].append(
                {
                    "path": str(path),
                    "state": "kept",
                    "reason": reason,
                    "bytes": None,
                    "links": [],
                }
            )
    return result


def _print_plan(plan):
    lines = ["Cleanup plan:"]
    if plan["programs"] != "checked":
        lines.append("  Other users' programs could not be checked.")
    for entry in plan["copies"]:
        if entry["state"] in ("to remove", "kept"):
            label = entry["state"] + (
                f" ({entry['reason']})" if entry["reason"] else ""
            )
        else:
            label = f"{entry['state']}, {entry['reason']}"
        lines.append(f"  {label}: {entry['path']}")
        if entry["state"] == "to remove" and entry["links"]:
            lines.append(
                "    first removes only these links: " + ", ".join(entry["links"])
            )
    print("\n".join(lines), file=sys.stderr, flush=True)


def _default_branch(repo):
    """The remote default branch as last fetched. This check never fetches."""
    named = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    candidates = [named.stdout.strip()] if named.returncode == 0 else []
    for ref in [*candidates, "origin/main", "origin/master"]:
        if not _git(
            repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"
        ).returncode:
            return ref
    raise FallbackError("No default branch was found on the remote")


def _pull_requests(repo):
    """Open and merged pull requests from the GitHub CLI, or None when it cannot say."""
    gh = shutil.which("gh")
    if not gh:
        return None
    found = {}
    for state, fields in (
        ("open", "number,headRefName,headRefOid,baseRefName"),
        ("merged", "number,headRefName,headRefOid,baseRefName,mergeCommit"),
    ):
        try:
            listed = subprocess.run(
                [gh, "pr", "list", "--state", state, "--limit", "1000"]
                + ["--json", fields],
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                check=False,
                env=_git_environment(),
            )
            if listed.returncode:
                return None
            found[state] = json.loads(listed.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return None
    return found


def _landing_pulls(pulls, default):
    """Pull requests into the default branch: one into another branch lands nothing yet."""
    base = default.split("/", 1)[1]
    return {
        state: [pull for pull in listed if pull.get("baseRefName") == base]
        for state, listed in (pulls or {}).items()
    }


def _contains(repo, ancestor, descendant):
    return (
        bool(descendant)
        and not _git(
            repo, "merge-base", "--is-ancestor", ancestor, descendant
        ).returncode
    )


def _loose_files(copy):
    """Uncommitted and untracked files, leaving out rebuildable output."""
    status = _git(copy, "status", "--porcelain=v1", "-z", "--untracked-files=normal")
    if status.returncode:
        return None
    return sorted(
        entry[3:].rstrip("/")
        for entry in filter(None, status.stdout.split("\0"))
        if len(entry) > 3
        and not REBUILDABLE.intersection(Path(entry[3:]).parts)
        and Path(entry[3:]).name not in GENERATED_FILES
    )


def _marks_file(repo):
    common = _plumb(repo, "rev-parse", "--git-common-dir").strip()
    return (Path(repo) / common).resolve() / "goblins-marks.json"


def _marks(repo):
    path = _marks_file(repo)
    if not path.is_file():
        return {}
    saved = _load(path, "The marks record")
    return saved if isinstance(saved, dict) else {}


def mark(repo, tip, text):
    """Record that the work at exactly this tip went live another way."""
    if (
        not FULL_ID.fullmatch(tip)
        or _git(repo, "cat-file", "-e", f"{tip}^{{commit}}").returncode
    ):
        raise FallbackError("Give the full commit of the branch tip")
    if not MARK.fullmatch(text):
        raise FallbackError("Write landed as <full commit> or replaced by <what>")
    if text.startswith("landed as ") and not _contains(
        repo, text.removeprefix("landed as "), _default_branch(repo)
    ):
        raise FallbackError("The landed commit must be in the default branch here")
    path = _marks_file(repo)
    saved = _marks(repo)
    saved[tip] = text
    staged = path.with_name(path.name + ".new")
    staged.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    os.replace(staged, path)
    return {"tip": tip, "mark": text}


def _live_state(repo, tip, default, found):
    """Whether a tip's work is live, proven not live, or unclear, and why."""
    if _contains(repo, tip, default):
        return "live", None
    merged = [pull.get("headRefOid") for pull in found.get("merged", [])]
    if tip in merged:
        return "live", None
    if any(
        _contains(repo, tip, pull.get("headRefOid")) for pull in found.get("open", [])
    ):
        return "in a pull request", None
    if any(head and _contains(repo, head, tip) for head in merged):
        return "unclear", "commits after its merged pull request"
    # A merge that would change nothing proves the work is already in.
    merged_tree = _git(
        repo, "merge-tree", "--write-tree", "--no-messages", default, tip
    )
    if merged_tree.returncode == 1:
        return "unclear", "conflicts with the default branch"
    result = merged_tree.stdout.split("\n", 1)[0].strip()
    if merged_tree.returncode or not FULL_ID.fullmatch(result):
        return "unclear", "could not be checked"
    current = _git(repo, "rev-parse", f"{default}^{{tree}}").stdout.strip()
    return ("live", None) if result == current else ("not live", None)


def _not_on_github(repo, commits, tips):
    return tips is None or not _are_on_remote(repo, set(commits), tips)


def unshipped(repo):
    """Work built on this machine that is in neither the default branch nor a PR."""
    default = _default_branch(repo)
    pulls = _pull_requests(repo)
    landing = _landing_pulls(pulls, default)
    tips = _remote_tips(repo)
    marks = _marks(repo)
    branches, marked = [], []
    listed = _plumb(
        repo,
        "for-each-ref",
        "--format=%(refname:short)%00%(objectname)%00%(committerdate:unix)",
        "refs/heads",
    )
    for row in listed.splitlines():
        name, tip, when = row.split("\0")
        state, reason = _live_state(repo, tip, default, landing)
        if state in ("live", "in a pull request"):
            continue
        if tip in marks:
            marked.append({"branch": name, "mark": marks[tip]})
            continue
        only_here = None if tips is None else _not_on_github(repo, [tip], tips)
        if state == "not live":
            reason = {
                True: "only on this machine",
                False: "pushed, on no train",
                None: "GitHub could not be checked",
            }[only_here]
        branches.append(
            {
                "branch": name,
                "state": state,
                "reason": reason,
                "age_days": int(
                    (datetime.now(timezone.utc).timestamp() - int(when)) // 86400
                ),
                "only_here": only_here,
            }
        )
    stashes = _git(repo, "stash", "list", "--format=%H%x00%gs")
    tags = _git(
        repo,
        "for-each-ref",
        "--format=%(refname:short)%00%(objectname)%00%(*objectname)",
        "refs/tags",
    )
    copies = []
    for fields in _worktrees(repo):
        copy = Path(fields["worktree"])
        if not copy.is_dir():
            continue
        loose = _loose_files(copy)
        commits = 0
        if "detached" in fields:
            counted = _git(
                copy, "rev-list", "--count", "HEAD", "--not", "--branches", "--remotes"
            )
            commits = int(counted.stdout.strip() or 0) if counted.returncode == 0 else 0
        if loose is None or loose or commits:
            copies.append(
                {
                    "path": str(copy),
                    "branch": fields.get("branch", "no branch").removeprefix(
                        "refs/heads/"
                    ),
                    "uncommitted": loose
                    if loose is not None
                    else ["could not be read"],
                    "loose_commits": commits,
                }
            )
    return {
        "default": default,
        "pull_requests": "checked"
        if pulls is not None
        else "not checked, so nothing counts as in a pull request",
        "github": "checked" if tips is not None else "could not be checked",
        "branches": sorted(branches, key=lambda branch: -branch["age_days"]),
        "marked": marked,
        "stashes": [
            {"commit": line.split("\0")[0], "message": line.split("\0")[-1][:100]}
            for line in stashes.stdout.splitlines()
            if stashes.returncode == 0 and line
        ],
        "tags": [
            {"tag": name, "commit": peeled or target}
            for name, target, peeled in (
                line.split("\0") for line in tags.stdout.splitlines() if line
            )
            if _not_on_github(repo, [peeled or target], tips)
        ],
        "work_copies": copies,
    }


def compare(source, destination):
    """Check that every file under source is in destination with the same bytes."""
    if not Path(source).is_dir():
        raise FallbackError("The source folder is missing")
    first, second = _key(source), _key(destination)
    if (
        _is_inside(first, second)
        or _is_inside(second, first)
        or (Path(destination).exists() and os.path.samefile(source, destination))
    ):
        raise FallbackError("Both folders are the same place, so nothing was moved")
    missing, changed = [], []
    for path, info in _walk(Path(source)):
        if stat.S_ISDIR(info.st_mode) and not _is_link(info):
            continue
        relative = path.relative_to(source).as_posix()
        other = Path(destination) / relative
        try:
            other_info = other.lstat()
        except FileNotFoundError:
            missing.append(relative)
            continue
        except OSError:
            changed.append(relative)
            continue
        if _is_link(info):
            is_same = _is_link(other_info) and os.readlink(path) == os.readlink(other)
        elif os.path.samefile(path, other):
            # Two names for one file prove nothing was moved.
            missing.append(relative)
            continue
        else:
            is_same = (
                stat.S_ISREG(other_info.st_mode)
                and other_info.st_size == info.st_size
                and _digest(path) == _digest(other)
            )
        if not is_same:
            changed.append(relative)
    return {
        "same": not missing and not changed,
        "missing": sorted(missing),
        "changed": sorted(changed),
    }


def _is_claude_request(handle, block, start, match):
    """Whether numbers belong to the request on their own line, not a tool result."""
    marks = (CLAUDE_REQUEST, TOOL_RESULT)
    keep = max(map(len, marks)) - 1
    found = set()
    # A line can be longer than a block, so read back to its start in pieces.
    text, position = block[: match.start()], start
    while True:
        line_start = text.rfind(b"\n") + 1
        found.update(mark for mark in marks if mark in text[line_start:])
        if line_start or position == 0:
            break
        piece_start = max(0, position - SIZE_BLOCK)
        handle.seek(piece_start)
        text = handle.read(position - piece_start) + text[:keep]
        position = piece_start
    # Claude Code writes the type after the message, so read on to the line's end.
    handle.seek(start + match.end())
    carried = b""
    while chunk := handle.read(SIZE_BLOCK):
        line, *rest = (carried + chunk).split(b"\n", 1)
        found.update(mark for mark in marks if mark in line)
        if rest:
            break
        carried = line[-keep:]
    return CLAUDE_REQUEST in found and TOOL_RESULT not in found


def _newest_size(path):
    """Read the newest request's token numbers from the end, never decoding text."""
    with open(path, "rb") as handle:
        end = handle.seek(0, os.SEEK_END)
        carried = b""
        while end > 0:
            start = max(0, end - SIZE_BLOCK)
            handle.seek(start)
            block = handle.read(end - start) + carried
            matches = [*CLAUDE_USAGE.finditer(block), *CODEX_USAGE.finditer(block)]
            for match in sorted(matches, key=lambda match: -match.start()):
                if match.re is CODEX_USAGE:
                    if int(match[1]):
                        return int(match[1]), match[2] and int(match[2])
                    continue
                tokens = sum(int(number) for number in match.groups())
                if tokens and _is_claude_request(handle, block, start, match):
                    return tokens, None
            # Numbers cut by the block's start are read with the block before it.
            carried = block[:SIZE_OVERLAP]
            end = start
    return None


def session_sizes(folders: list[str], hours: float) -> dict:
    """List sessions used in the last hours whose newest request is above the limit."""
    since = datetime.now(timezone.utc).timestamp() - hours * 3600
    sessions, missing = [], []
    checked = without_numbers = unreadable = 0
    errors = []
    for folder in folders:
        if not Path(folder).is_dir():
            missing.append(folder)
            continue
        found = []
        for parent, _, names in os.walk(folder, onerror=errors.append):
            found += [Path(parent, name) for name in names if name.endswith(".jsonl")]
        for path in sorted(found):
            try:
                used = path.stat().st_mtime
                if not path.is_file() or used < since:
                    continue
                checked += 1
                size = _newest_size(path)
            except OSError:
                unreadable += 1
                continue
            if size is None:
                without_numbers += 1
                continue
            tokens, window = size
            sessions.append(
                {
                    "tokens": tokens,
                    "window": window,
                    "session": path.stem,
                    "folder": path.parent.name,
                    "last_used": datetime.fromtimestamp(used, timezone.utc).isoformat(
                        timespec="minutes"
                    ),
                }
            )
    sessions.sort(key=lambda row: row["tokens"], reverse=True)
    return {
        "sessions": [row for row in sessions if row["tokens"] > SESSION_LIMIT],
        "checked": checked,
        "over_150000": sum(row["tokens"] > SESSION_LIMIT for row in sessions),
        "over_400000": sum(row["tokens"] > SESSION_HIGH for row in sessions),
        "without_numbers": without_numbers,
        "unreadable": unreadable + len(errors),
        "missing": missing,
    }


def _hours(text):
    try:
        hours = float(text)
    except ValueError:
        hours = 0
    if not 0 < hours < float("inf"):
        raise FallbackError("--hours needs a positive number of hours")
    return hours


def _digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _is_same_blob(path, blob, is_pinned):
    data = path.read_bytes()
    # Installers may write Windows line endings, which are no local edit.
    forms = [data, data.replace(b"\r\n", b"\n")]
    if is_pinned:
        forms += [INSTALLED_SOURCE.sub(b"", form) for form in forms]
    return blob in map(_blob_id, forms)


def _is_pinned(source, path):
    """Whether path is the SKILL.md whose last line the install wrote."""
    return "commit" in source and path == "SKILL.md"


def _is_safe_name(path):
    """Whether a file name from a source stays a plain relative name on every system."""
    if "\\" in path or ":" in path or any(ord(c) < 32 for c in path):
        return False
    return all(
        part not in ("", ".", "..")
        and part.lower() != ".git"
        and part == part.rstrip(" .")
        and part.split(".")[0].upper() not in WINDOWS_DEVICES
        # Windows short names such as GIT~1 can reach another folder.
        and not re.search(r"~\d", part)
        for part in path.split("/")
    )


def _inside_skill(folder, path):
    """Where a source file goes in the skill folder. Refuses any name that leaves it."""
    target = folder / path
    if not _is_safe_name(path) or not _is_inside(_key(target), _key(folder)):
        raise FallbackError("unsafe file name at the source")
    return target


def _plumb(clone, *arguments, stdin=None, binary=False):
    """Run a git plumbing command in a source clone and fail on any error."""
    done = _git(clone, *arguments, stdin=stdin, binary=binary)
    if done.returncode:
        raise FallbackError(f"git {arguments[0]} failed")
    return done.stdout


def _tree(clone, tree):
    """Map each file in a git tree to its (mode, blob id), refusing anything else."""
    files = {}
    listed = _plumb(clone, "ls-tree", "-r", "-z", "--full-tree", tree, binary=True)
    for line in filter(None, listed.split(b"\0")):
        details, _, raw = line.partition(b"\t")
        mode, kind, blob = details.decode("ascii").split()
        try:
            path = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise FallbackError("unsafe file name at the source") from None
        if kind != "blob":
            raise FallbackError(f"the source holds a {kind}, not a file")
        if not _is_safe_name(path):
            raise FallbackError("unsafe file name at the source")
        files[path] = (mode, blob)
    return files


def _blobs(clone, ids):
    """Read many blobs in one call."""
    if not ids:
        return {}
    data = _plumb(
        clone, "cat-file", "--batch", stdin="\n".join(ids).encode() + b"\n", binary=True
    )
    blobs = {}
    for blob in ids:
        header, _, data = data.partition(b"\n")
        fields = header.decode("ascii", "replace").split()
        if len(fields) != 3 or fields[:2] != [blob, "blob"]:
            raise FallbackError("a file could not be read at the source")
        size = int(fields[2])
        blobs[blob], data = data[:size], data[size + 1 :]
    return blobs


def _local_edits(folder, installed, source):
    edits = []
    for path, (_, blob) in installed.items():
        local = _inside_skill(folder, path)
        if not local.is_file():
            # The skills installer never copies archives, so a missing one is no edit.
            if not path.endswith(".zip"):
                edits.append(path)
        elif not _is_same_blob(local, blob, _is_pinned(source, path)):
            edits.append(path)
    for path, info in _walk(folder):
        relative = path.relative_to(folder).as_posix()
        if (
            stat.S_ISREG(info.st_mode)
            and relative not in installed
            and "__pycache__" not in path.parts
        ):
            edits.append(relative)
    return sorted(edits)


def _github_repository(url):
    """The owner/repository of a plain GitHub address, or None for anything else."""
    match = GITHUB_URL.fullmatch(url)
    if not match or any(part in (".", "..") for part in match[1].split("/")):
        return None
    return match[1]


def _remote(repository):
    return f"https://github.com/{repository}.git"


def _current_owner(repository):
    """The owner/repository GitHub now serves for repository, or None if unknown."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *arguments):
            return None

    request = urllib.request.Request(f"https://github.com/{repository}", method="HEAD")
    try:
        urllib.request.build_opener(Stay).open(request, timeout=TIMEOUT).close()
    except urllib.error.HTTPError as error:
        moved = re.match(
            r"https://github\.com/([\w.-]+/[\w.-]+)", error.headers.get("Location", "")
        )
        return moved[1] if error.code in (301, 302, 307, 308) and moved else None
    except (OSError, ValueError):
        return None
    return repository


def _plain(text):
    """Text as a reader sees it: compatibility forms folded, invisible marks dropped."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def _warnings(text, place):
    plain = _plain(text)
    flags = [
        f"{label} in {place}"
        for label, pattern in WARNINGS
        if re.search(pattern, text) or re.search(pattern, plain)
    ]
    for word in re.findall(r"[^\W\d_]+", plain):
        if re.search(r"[A-Za-z]", word) and any(
            not c.isascii() and not unicodedata.name(c, "").startswith("LATIN")
            for c in word
        ):
            flags.append(f"mixed-script word in {place}")
    if "<!--" in text:
        flags.append(f"HTML comment in {place}")
    return flags


def _addresses(text):
    return {first or second for first, second in WEB_ADDRESS.findall(_plain(text))}


def _is_plain_text(text):
    """Only ordinary printable characters and tab, also after NFKC."""
    return all(
        character == "\t"
        or character == " "
        or (character.isprintable() and unicodedata.category(character)[0] in "LNPS")
        for character in text + unicodedata.normalize("NFKC", text)
    )


def _header_bytes(data):
    """The raw SKILL.md header with its fences, or None if there is none."""
    lines = data.split(b"\n")
    if lines[0].rstrip(b"\r") != b"---":
        return None
    for index, line in enumerate(lines[1:], 1):
        if line.rstrip(b"\r") == b"---":
            return b"\n".join(lines[: index + 1])
    return None


def _lines(text):
    return [line.removesuffix("\r") for line in text.split("\n")]


def _code_lines(lines):
    """Lines that may be in a fenced code block or raw HTML, where text is not prose."""
    # Fences are never paired: a line with one that may be a fence on each side
    # may be code, however the fences around it would really pair up.
    fences = [index for index, line in enumerate(lines) if FENCE.match(line)]
    inside = set(range(fences[0], fences[-1] + 1)) if fences else set()
    closer, is_raw = None, False
    for index, line in enumerate(lines):
        lower = line.lower()
        if closer:
            inside.add(index)
            if closer in lower:
                closer = None
        elif "<" in line:
            inside.add(index)
            for start, end in HTML_BLOCKS:
                if start in lower and end not in lower[lower.index(start) + 1 :]:
                    closer = end
                    break
            is_raw = closer is None
        elif is_raw and line.strip():
            inside.add(index)
        else:
            is_raw = False
    return inside


def _body_flags(name, previous, text):
    """Flags for a change that is more than added plain prose, and the added lines."""
    flags = []
    is_skill = Path(name).name.lower() == "skill.md"
    old, new = _lines(previous), _lines(text)
    code = _code_lines(new)
    added, removed = [], []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed += old[old_start:old_end]
        if tag in ("replace", "insert"):
            added += range(new_start, new_end)
    for index in added:
        line = new[index]
        plain = _plain(line)
        if not _is_plain_text(line):
            flags.append(f"unusual character in {name}")
        if LINK_LIKE.search(line) or LINK_LIKE.search(plain):
            flags.append(f"link or web address in {name}")
        if "<" in line or "<" in plain or re.search(r"&(#|\w+;)", plain):
            flags.append(f"HTML or angle bracket in {name}")
        if index in code or "`" in plain or "~~~" in plain or INDENTED.match(line):
            flags.append(f"code in {name}")
        if is_skill and line.strip() in ("---", "..."):
            flags.append(f"header marker in {name}")
        if re.fullmatch(r"\s*(=+|-+)\s*", line):
            # An underline turns the line above it into a heading.
            flags.append(f"header change in {name}")
        flags += _warnings(line, name)
        if is_skill and re.match(r"(?i)\s*source:", plain):
            flags.append(f"changes its source line in {name}")
    if removed:
        # Only added text can be shown in full, so any other change is the owner's.
        flags.append(f"removes or changes a line in {name}")
    if any(RULE_WORDS.search(_plain(line)) for line in removed):
        flags.append(f"removes a safety step in {name}")
    return flags, [new[index] for index in added]


def _flags(clone, installed, current, subjects):
    """Flag risky changes between two trees and list the added lines of each file.

    The text itself is never followed.
    """
    added = {}
    flags = [
        flag for subject in subjects for flag in _warnings(subject, "a commit message")
    ]
    raw = _plumb(
        clone,
        "diff-tree",
        "-r",
        "-z",
        "--no-renames",
        "--no-abbrev",
        "--no-ext-diff",
        "--no-textconv",
        installed,
        current,
        binary=True,
    )
    fields = raw.split(b"\0")
    if fields[-1] != b"" or len(fields) % 2 == 0:
        raise FallbackError("the change could not be read")
    changes = []
    for meta, path in zip(fields[:-1:2], fields[1::2]):
        match = RAW_CHANGE.fullmatch(meta.decode("ascii", "replace"))
        try:
            name = path.decode("utf-8")
        except UnicodeDecodeError:
            name = ""
        if not match:
            raise FallbackError("the change could not be read")
        if not _is_safe_name(name):
            raise FallbackError("unsafe file name at the source")
        if match[2] == "160000":
            raise FallbackError("the source holds a commit, not a file")
        changes.append((name, *match.groups()))
    old_files = _tree(clone, installed)
    needed = [new for _, _, _, _, new, status in changes if status != "D"]
    needed += [blob for _, blob in old_files.values()]
    blobs = _blobs(clone, list(dict.fromkeys(needed)))
    known = {
        address
        for blob in (blob for _, blob in old_files.values())
        for address in _addresses(blobs[blob].decode("utf-8", "replace"))
    }
    for name, old_mode, mode, old, new, status in changes:
        if status == "D":
            flags.append(f"deleted file: {name}")
            continue
        if status == "A":
            flags.append(f"new file: {name}")
        suffix = Path(name).suffix.lower()
        if status != "A" and old_mode != mode:
            flags.append(f"mode change: {name}")
        if mode == "120000":
            flags.append(f"link: {name}")
        if mode == "100755":
            flags.append(f"executable file: {name}")
        if suffix in SCRIPT_SUFFIXES:
            flags.append(f"new or changed script: {name}")
        elif Path(name).name.lower() in MANIFESTS:
            flags.append(f"package manifest: {name}")
        elif status == "A" and suffix not in MARKDOWN_SUFFIXES:
            flags.append(f"new file that is not Markdown: {name}")
        elif suffix not in MARKDOWN_SUFFIXES:
            flags.append(f"changed file that is not Markdown: {name}")
        try:
            text = blobs[new].decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None or "\0" in text:
            flags.append(f"binary or non-UTF-8 file: {name}")
            continue
        previous = b""
        if status != "A" and old in blobs:
            previous = blobs[old]
        if Path(name).name.lower() == "skill.md":
            # Compared as raw bytes, so no way of writing a header can slip past.
            header = _header_bytes(blobs[new])
            if header is None or header != _header_bytes(previous):
                flags.append(f"header change in {name}")
        previous_text = previous.decode("utf-8", "replace")
        body_flags, added[name] = _body_flags(name, previous_text, text)
        flags += body_flags
        before = set(_lines(previous_text))
        flags += [
            f"new web address: {address}"
            for line in _lines(text)
            if line not in before
            for address in sorted(_addresses(line))
            if address not in known
        ]
    return list(dict.fromkeys(flags)), added


def _subject(clone, commit):
    message = _plumb(clone, "cat-file", "commit", commit, binary=True)
    body = message.decode("utf-8", "replace").partition("\n\n")[2]
    return body.partition("\n")[0][:100]


def _what_is_new(clone, commit, folder, installed):
    """Commit subjects since the installed version, as untrusted text."""
    subjects = []
    listed = _plumb(clone, "rev-list", "-20", commit, "--", folder or ".")
    for change in listed.split():
        found = _git(clone, "rev-parse", "--verify", "--quiet", f"{change}:{folder}")
        if found.returncode == 0 and found.stdout.strip() == installed:
            break
        subjects.append(_subject(clone, change))
    return subjects


def _installed_skills(roots):
    """Each installed skill once, with its source from a lock file or its own text."""
    receipt = Path.home() / ".goblins-install.json"
    managed = set()
    if receipt.is_file():
        managed = {
            key.split("/")[2]
            for key in _load(receipt, "The Goblins receipt").get("files", {})
            if key.count("/") >= 3
        }
    skills, seen = [], set()
    for root in map(Path, roots):
        lock = root.parent / ".skill-lock.json"
        entries = {}
        if lock.is_file():
            saved = _load(lock, "The skills lock file")
            entries = saved.get("skills") if isinstance(saved, dict) else None
            if not isinstance(entries, dict):
                entries = None
        for folder in sorted(root.iterdir()) if root.is_dir() else ():
            key = _key(folder)
            if (
                folder.name in managed
                or key in seen
                or not (folder / "SKILL.md").is_file()
            ):
                continue
            seen.add(key)
            entry = entries.get(folder.name, {}) if entries is not None else None
            named = INSTALLED_SOURCE.search(
                (folder / "SKILL.md").read_bytes().replace(b"\r\n", b"\n")
            )
            source = None
            if not isinstance(entry, dict):
                # A lock file of an unexpected shape is never guessed at.
                source = {
                    "repository": None,
                    "problem": "the lock entry cannot be read",
                }
            elif entry.get("sourceType") == "github":
                path = entry.get("skillPath")
                tree = entry.get("skillFolderHash")
                url = entry.get("sourceUrl")
                source = {
                    "repository": _github_repository(url)
                    if isinstance(url, str)
                    else None,
                    "folder": path.rpartition("/")[0] if isinstance(path, str) else "",
                    "tree": tree,
                    "lock": lock,
                }
                if not (
                    isinstance(tree, str)
                    and FULL_ID.fullmatch(tree)
                    and (source["folder"] == "" or _is_safe_name(source["folder"]))
                ):
                    source["repository"] = None
            elif named:
                repository, commit, path = (
                    part.decode("ascii") for part in named.groups()
                )
                source = {
                    "repository": _github_repository(
                        f"https://github.com/{repository}"
                    ),
                    "folder": path if _is_safe_name(path) else "",
                    "commit": commit,
                    "lock": None,
                }
                if not source["folder"]:
                    source["repository"] = None
            skills.append((folder.name, Path(os.path.realpath(folder)), source))
    return skills


def _clone(repository, into):
    clone = Path(tempfile.mkdtemp(dir=into))
    command = ["git", "clone", "--quiet", "--no-checkout", "--filter=blob:none"]
    try:
        cloned = subprocess.run(
            [*command, "--", _remote(repository), str(clone)],
            capture_output=True,
            timeout=TIMEOUT * 5,
            check=False,
            env=_git_environment(),
        )
    except subprocess.TimeoutExpired:
        return None
    return clone if cloned.returncode == 0 else None


def _installed_tree(clone, source):
    if "tree" in source:
        return source["tree"]
    found = _git(
        clone,
        "rev-parse",
        "--verify",
        "--quiet",
        f"{source['commit']}:{source['folder']}",
    )
    return found.stdout.strip() if found.returncode == 0 else None


def _check_skill(skill, folder, source, clone, owner):
    """Fill in one skill's state, local edits and flags, and return the added lines."""
    head = clone and _git(clone, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    current = head and _git(
        clone, "rev-parse", "--verify", "--quiet", f"HEAD:{source['folder']}"
    )
    if not clone or head.returncode or current.returncode:
        skill["state"] = "source gone"
        return {}
    installed = _installed_tree(clone, source)
    if installed is None or _git(clone, "cat-file", "-e", installed).returncode:
        skill["state"] = "installed version not found at the source"
        return {}
    skill["local_edits"] = _local_edits(folder, _tree(clone, installed), source)
    skill["checked_commit"] = head.stdout.strip()
    skill["checked_tree"] = current.stdout.strip()
    if owner is None:
        skill["flags"].append("owner could not be checked")
    elif owner.lower() != source["repository"].lower():
        skill["flags"].append(f"source moved to a new owner: {owner}")
    if skill["checked_tree"] == installed:
        skill["state"] = "unchanged"
        return {}
    skill["state"] = "changed"
    skill["new"] = _what_is_new(
        clone, skill["checked_commit"], source["folder"], installed
    )
    flags, added = _flags(clone, installed, skill["checked_tree"], skill["new"])
    skill["flags"] += flags
    return added


def check_skills(record, roots):
    """Compare installed skills with their source's current commit. Read only."""
    if not _is_opted_in(record, "skill_updates"):
        return {"skill_updates": "off"}
    with _update_lock():
        restored = _finish_pending(roots)
    result = {
        "skill_updates": "on",
        "restored": restored,
        "skills": [],
        "recommended": [],
    }
    with tempfile.TemporaryDirectory() as temporary:
        clones, owners = {}, {}
        for name, folder, source in _installed_skills(roots):
            skill = {
                "name": name,
                "state": "no source known",
                "local_edits": [],
                "flags": [],
            }
            result["skills"].append(skill)
            if source is None:
                continue
            repository = source["repository"]
            if repository is None:
                skill["state"] = source.get(
                    "problem", "source is not a GitHub repository"
                )
                continue
            skill["source"] = repository
            if repository not in clones:
                clones[repository] = _clone(repository, temporary)
                owners[repository] = _current_owner(repository)
            added = {}
            try:
                added = _check_skill(
                    skill, folder, source, clones[repository], owners[repository]
                )
            except FallbackError as error:
                # Anything that cannot be checked counts as flagged.
                skill["flags"].append(f"check failed: {error}")
            if skill["state"] == "changed":
                # Only plain prose added to existing Markdown is recommended, and
                # every added line goes on the card for the owner to read.
                skill["verdict"] = (
                    "look at it yourself" if skill["flags"] else "recommended"
                )
                if not skill["flags"]:
                    skill["added"] = {
                        path: lines for path, lines in added.items() if lines
                    }
                    result["recommended"].append(name)
    return result


def _write_skill_file(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if mode == "100755" and os.name != "nt":
        path.chmod(0o755)


def _check_updated(folder, name, written):
    try:
        text = (folder / "SKILL.md").read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise FallbackError("SKILL.md is missing or not UTF-8 text") from None
    header = re.match(r"---\n(.*?)\n---\n", text.replace("\r\n", "\n"), re.DOTALL)
    if not (
        header
        and re.search(rf"(?m)^name:\s*{re.escape(name)}\s*$", header[1])
        and re.search(r"(?m)^description:\s*\S", header[1])
    ):
        raise FallbackError("SKILL.md no longer names and describes this skill")
    for path, content in written.items():
        if path.read_bytes() != content:
            raise FallbackError(f"{path.name} does not match the checked commit")


def _plan_update(clone, folder, source, new_tree):
    """Decide which files to write, remove or keep as conflicts."""
    old = _tree(clone, _installed_tree(clone, source) or "")
    new = _tree(clone, new_tree)
    conflicts, writes, removals = [], {}, []
    for path in sorted(old.keys() | new.keys()):
        local = _inside_skill(folder, path)
        before = old.get(path)
        if path in new and before and new[path][1] == before[1]:
            continue
        is_pinned = _is_pinned(source, path)
        is_kept = (
            before is not None
            and local.is_file()
            and _is_same_blob(local, before[1], is_pinned)
        )
        is_new = (
            path in new
            and local.is_file()
            and _is_same_blob(local, new[path][1], is_pinned)
        )
        if local.exists() and not is_kept and not is_new:
            conflicts.append(path)
        elif path in new:
            writes[local] = new[path]
        elif local.exists():
            removals.append(local)
    return conflicts, writes, removals


@contextmanager
def _update_lock():
    """Hold the one skill update lock, or stop when another run holds it.

    The system frees it when the process ends, so a killed run never leaves it held.
    """
    with open(_backup_folder() / "update.lock", "a+b") as file:
        try:
            if os.name == "nt":
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise FallbackError(
                "Another skill update or check is already running, so this one stopped"
            ) from None
        try:
            yield
        finally:
            if os.name == "nt":
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def _saved_lock(backup, name):
    """The lock file saved with the backup, which must hold this skill's entry."""
    saved = _load(backup / "skill-lock.json", "The saved lock file")
    if not isinstance(saved, dict) or not isinstance(
        saved.get("skills", {}).get(name), dict
    ):
        raise OSError("The backup holds no lock entry for this skill")
    return saved


def _restore_lock_entry(lock, name, backup, saved):
    """Put back this skill's lock entry and leave every other entry as it is now."""
    current = _load(lock, "The skills lock file")
    if not (isinstance(current, dict) and isinstance(current.get("skills"), dict)):
        raise OSError("The skills lock file can no longer be read")
    if current["skills"].get(name) == saved["skills"][name]:
        return

    def others(record):
        return {**record, "skills": {**record["skills"], name: None}}

    if others(current) == others(saved):
        # Nothing else changed, so the saved file comes back byte for byte.
        staged = lock.with_name(lock.name + ".goblins-restore")
        shutil.copy2(backup / "skill-lock.json", staged)
        os.replace(staged, lock)
    else:
        _save_lock(lock, name, lambda _: saved["skills"][name])


def _restore(backup, folder, name, lock):
    """Put back one skill and only its own lock entry, checking the backup first."""
    files = backup / "files"
    if not (files / "SKILL.md").is_file():
        raise OSError("The backup is missing")
    saved = _saved_lock(backup, name) if lock else None
    staged = folder.with_name(folder.name + ".goblins-restore")
    if staged.exists():
        shutil.rmtree(staged)
    shutil.copytree(files, staged, symlinks=True)
    for one, other in ((files, staged), (staged, files)):
        if not compare(one, other)["same"]:
            raise OSError("The restored skill differs from its backup")
    if folder.exists():
        shutil.rmtree(folder)
    os.replace(staged, folder)
    if lock:
        _restore_lock_entry(lock, name, backup, saved)


def _holds_only_update(folder, files, expected):
    """Whether the folder holds only its backup's files and the update's own changes.

    expected maps each path the update writes to its blob id, and each it removes
    to None.
    """
    if not folder.is_dir():
        return False
    present = set()
    for path, info in _walk(folder):
        if stat.S_ISDIR(info.st_mode) and not _is_link(info):
            continue
        relative = path.relative_to(folder).as_posix()
        present.add(relative)
        saved = files / relative
        if _is_link(info):
            if not (saved.is_symlink() and os.readlink(saved) == os.readlink(path)):
                return False
        elif not stat.S_ISREG(info.st_mode):
            return False
        else:
            data = path.read_bytes()
            is_saved = (
                saved.is_file()
                and not saved.is_symlink()
                and saved.read_bytes() == data
            )
            if _blob_id(data) != expected.get(relative) and not is_saved:
                return False
    return all(
        relative in present or relative in expected
        for relative in (
            path.relative_to(files).as_posix()
            for path, info in _walk(files)
            if not stat.S_ISDIR(info.st_mode) or _is_link(info)
        )
    )


def _marker(folder):
    """The unfinished update record of one skill folder."""
    digest = hashlib.sha256(_key(folder).encode("utf-8")).hexdigest()[:16]
    return _backup_folder() / f"pending-{digest}.json"


def _finish_pending(roots):
    """Restore updates a killed process left half done, for skills in these roots.

    Runs under the update lock, before anything else.
    """
    restored = []
    given = {os.path.normcase(os.path.abspath(root)) for root in roots}
    backups = _key(_backup_folder())
    for marker in sorted(_backup_folder().glob("pending-*.json")):
        saved = _load(marker, "The unfinished update record")
        if not (
            isinstance(saved, dict)
            and all(
                isinstance(saved.get(key), str)
                for key in ("folder", "backup", "name", "root")
            )
            and (saved.get("lock") is None or isinstance(saved["lock"], str))
            and isinstance(saved.get("files"), dict)
            and all(
                blob is None or isinstance(blob, str)
                for blob in saved["files"].values()
            )
        ):
            raise FallbackError(f"Check {marker} by hand: it cannot be read")
        folder, backup, name, root = (
            Path(saved["folder"]),
            Path(saved["backup"]),
            saved["name"],
            Path(saved["root"]),
        )
        # A record may only restore a skill folder from a backup of Goblins' own.
        if not (
            _is_safe_name(name)
            and "/" not in name
            and marker == _marker(folder)
            and _key(backup.parent) == backups
            and f"-{name}-" in backup.name
        ):
            raise FallbackError(
                f"Check {marker} by hand: it points outside its folders"
            )
        if os.path.normcase(os.path.abspath(root)) not in given:
            # A skill of other roots waits for a run over its own root.
            continue
        files = backup / "files"
        if (files / "SKILL.md").is_file() and not (
            _key(root / name) == _key(folder)
            and _holds_only_update(folder, files, saved["files"])
        ):
            # Removed, moved or changed after the update stopped: never overwrite it.
            raise FallbackError(
                f"Check {marker} by hand: {folder} changed after an update stopped,"
                f" so nothing was restored. Its old version is in {backup}"
            )
        try:
            # The lock file the update used, which may not be beside the real folder.
            _restore(backup, folder, name, saved["lock"] and Path(saved["lock"]))
        except (OSError, FallbackError):
            raise FallbackError(
                f"An unfinished update could not be undone. Copy it back from {backup}"
            ) from None
        marker.unlink()
        restored.append(saved["folder"])
    return restored


def _remove_skill_file(path, folder):
    path.unlink()
    parent = path.parent
    while parent != folder and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent


def update_skill(record, root, name, commit, tree):
    """Apply exactly the checked commit and tree to one skill, keeping local edits."""
    if not _is_opted_in(record, "skill_updates"):
        raise FallbackError("Skill updates are off")
    if not (FULL_ID.fullmatch(commit) and FULL_ID.fullmatch(tree)):
        raise FallbackError("Give the full checked commit and tree")
    with _update_lock():
        _finish_pending([root])
        return _update_skill(root, name, commit, tree)


def _update_skill(root, name, commit, tree):
    found = [skill for skill in _installed_skills([root]) if skill[0] == name]
    if not found or found[0][2] is None or found[0][2]["repository"] is None:
        raise FallbackError("No GitHub source is known for this skill")
    _, folder, source = found[0]
    with tempfile.TemporaryDirectory() as temporary:
        clone = _clone(source["repository"], temporary)
        if clone is None:
            raise FallbackError("The source is gone")
        if _git(clone, "cat-file", "-e", f"{commit}^{{commit}}").returncode:
            raise FallbackError("The checked commit is not at the source")
        new_tree = _plumb(
            clone, "rev-parse", "--verify", f"{commit}:{source['folder']}"
        ).strip()
        if new_tree != tree:
            raise FallbackError("The source no longer matches the checked version")
        conflicts, writes, removals = _plan_update(clone, folder, source, new_tree)
        blobs = _blobs(clone, [blob for _, blob in writes.values()])
    skill_file = folder / "SKILL.md"
    if "commit" in source and skill_file in writes:
        # Only the line the install appends names the source, never the source's text.
        text = blobs[writes[skill_file][1]].decode("utf-8", "replace")
        if any(re.match(r"(?i)\s*source:", _plain(line)) for line in _lines(text)):
            raise FallbackError(
                "The new SKILL.md has a source line of its own, so nothing changed"
            )
    backup = Path(
        tempfile.mkdtemp(
            prefix=f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{name}-",
            dir=_backup_folder(),
        )
    )
    shutil.copytree(folder, backup / "files", symlinks=True)
    if source["lock"]:
        shutil.copy2(source["lock"], backup / "skill-lock.json")
    if not compare(folder, backup / "files")["same"]:
        raise FallbackError("The backup could not be verified, so nothing changed")
    written = {path: blobs[blob] for path, (_, blob) in writes.items()}
    lock = source["lock"]
    pinned = None
    if "commit" in source and not conflicts:
        # Without a lock entry the source line names the version, so it moves too,
        # but only once every file of the checked commit is in place.
        current = skill_file.read_bytes()
        if skill_file in written:
            # The source's new text, with the install's line moved to this commit.
            found = INSTALLED_SOURCE.search(current.replace(b"\r\n", b"\n"))
            if not found:
                raise FallbackError("SKILL.md lost its source line, so nothing changed")
            line, start = found[0], found.start()
            pinned = (
                written[skill_file]
                + line[: found.start(2) - start]
                + commit.encode("ascii")
                + line[found.end(2) - start :]
            )
        else:
            found = INSTALLED_SOURCE.search(current)
            if not found:
                raise FallbackError("SKILL.md lost its source line, so nothing changed")
            pinned = (
                current[: found.start(2)]
                + commit.encode("ascii")
                + current[found.end(2) :]
            )
    # A killed process leaves this record, and the next run restores the backup.
    marker = _marker(folder)
    staged = marker.with_name(marker.name + ".new")
    changes = {path.relative_to(folder).as_posix(): None for path in removals}
    changes |= {
        path.relative_to(folder).as_posix(): blob for path, (_, blob) in writes.items()
    }
    if pinned is not None:
        changes["SKILL.md"] = _blob_id(pinned)
    staged.write_text(
        json.dumps(
            {
                "folder": str(folder),
                "backup": str(backup),
                "name": name,
                "root": os.path.abspath(root),
                "lock": lock and os.path.abspath(lock),
                "files": changes,
            }
        ),
        encoding="utf-8",
    )
    os.replace(staged, marker)
    try:
        # Removals go first so a file can become a folder and the other way round.
        for path in removals:
            _remove_skill_file(path, folder)
        for path, (mode, blob) in writes.items():
            _write_skill_file(path, blobs[blob], mode)
        _check_updated(folder, name, written)
        if pinned is not None:
            skill_file.write_bytes(pinned)
        if lock:
            _save_lock(lock, name, lambda entry: _updated_entry(entry, new_tree))
    except BaseException as error:
        try:
            _restore(backup, folder, name, lock)
            marker.unlink()
        except (OSError, FallbackError):
            raise FallbackError(
                f"The update failed ({error}) and so did the restore."
                f" Copy the old version back from {backup}"
            ) from None
        if not isinstance(error, Exception):
            raise
        raise FallbackError(
            f"The update failed ({error}), old version restored"
        ) from None
    marker.unlink()
    return {
        "name": name,
        "commit": commit,
        "backup": str(backup),
        "conflicts": conflicts,
    }


def _backup_folder():
    folder = Path.home() / ".goblins-backup" / "skills"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _updated_entry(entry, tree):
    return {
        **entry,
        "skillFolderHash": tree,
        "updatedAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds")[:-6]
        + "Z",
    }


def _save_lock(lock, name, change):
    """Replace one skill's lock entry, keeping any byte order mark the file had."""
    data = lock.read_bytes()
    text = data.decode("utf-8-sig")
    saved = json.loads(text)
    saved["skills"][name] = change(saved["skills"][name])
    staged = lock.with_name(lock.name + ".goblins-new")
    try:
        staged.write_bytes(
            data[: len(data) - len(text.encode("utf-8"))]
            + (
                json.dumps(saved, indent=2, ensure_ascii=False)
                + ("\n" if text.endswith("\n") else "")
            ).encode("utf-8")
        )
        os.replace(staged, lock)
    finally:
        staged.unlink(missing_ok=True)


USAGE = (
    "Usage: fallback.py limits LIST"
    " | leftovers RECORD REPO [--copy PATH]... [--busy PATH]..."
    " | compare SOURCE DESTINATION"
    " | skills RECORD SKILLS... | skill-update RECORD SKILLS NAME COMMIT TREE"
    " | unshipped REPO | mark REPO TIP landed as COMMIT|replaced by WHAT"
    " | sizes [--hours HOURS] FOLDER..."
)


def main(arguments: list[str]) -> None:
    """Print account limits, finished work copies or a moved-file check."""
    stopped = "Cleanup check stopped"
    try:
        match arguments:
            case ["limits", path]:
                stopped = "Limit check stopped"
                result = read_limits(_load(path), datetime.now(timezone.utc))
            case ["leftovers", record, repo, *options] if len(options) % 2 == 0:
                pairs = list(zip(options[::2], options[1::2]))
                if any(flag not in ("--copy", "--busy") for flag, _ in pairs):
                    raise FallbackError(USAGE)
                result = leftovers(
                    record,
                    repo,
                    [Path(path) for flag, path in pairs if flag == "--copy"],
                    [Path(path) for flag, path in pairs if flag == "--busy"],
                    announce=_print_plan,
                )
            case ["unshipped", repo]:
                stopped = "Built, not live check stopped"
                result = unshipped(repo)
            case ["mark", repo, tip, *words] if words:
                stopped = "Mark stopped"
                result = mark(repo, tip, " ".join(words))
            case ["sizes", "--hours", hours, *folders] if folders:
                stopped = "Size check stopped"
                result = session_sizes(folders, _hours(hours))
            case ["sizes", *folders] if folders and folders[0] != "--hours":
                stopped = "Size check stopped"
                result = session_sizes(folders, 3)
            case ["compare", source, destination]:
                result = compare(source, destination)
            case ["skills", record, *roots] if roots:
                stopped = "Skill check stopped"
                result = check_skills(record, roots)
            case ["skill-update", record, root, name, commit, tree]:
                stopped = "Skill update stopped"
                result = update_skill(record, root, name, commit, tree)
            case _:
                raise FallbackError(USAGE)
    except FallbackError as error:
        sys.exit(f"{stopped}: {error}")
    print(json.dumps(result, indent=2))
    if result.get("same") is False:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
