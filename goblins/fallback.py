"""Read account limits, finished work copies, session sizes and changed skills.

Keeps the private record of work that waits only for an account's usage and of a
pause. Never sends anything. Removes finished work copies only when the owner said yes.
Lists changed skills and never updates them.
"""

import difflib
import hashlib
import http.client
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
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from functools import partial
from importlib import import_module
from pathlib import Path
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
# A whole string, with a colon when it is a key, or one bracket.
JSON_TOKEN = re.compile(rb'("[^"\\]*(?:\\.[^"\\]*)*")(:)?|[{}\[\]]', re.DOTALL)
# Where a session line keeps its own request's numbers.
SIZE_PATHS = {
    (None, b'"message"', b'"usage"'): CLAUDE_USAGE,
    (None, b'"payload"', b'"info"', b'"last_token_usage"'): CODEX_USAGE,
}
SIZE_BLOCK = 1 << 20
SESSION_LIMIT = 150_000
PULL_URL = "https://github.com/{owner}/{repository}/pull/{number}"
SESSION_HIGH = 400_000
# One page the next session reads whole, about 2,500 tokens.
HANDOFF_LIMIT = 10_000
# Only the page may end in this, so swapped files never overwrite the new page.
HANDOFF_NAME = "handoff.md"
PROFILES = {
    "claude": ("CLAUDE_CONFIG_DIR", ".claude"),
    "codex": ("CODEX_HOME", ".codex"),
}
LIST_KEYS = {"approvedOn", "move", "never_move_to", "entries", "checker"}
ACCOUNT_KEYS = {"instance", "model", "options"}
ENTRY_KEYS = ACCOUNT_KEYS | {"last_resort", "driver", "home"}
CHECKER_KEYS = ACCOUNT_KEYS | {"may_move"}
WAIT_KEYS = {"id", "thread", "machine", "entry", "work", "recorded_at", "told_at"}
PAUSE_KEYS = {"paused_at", "schedules", "threads"}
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
# What pytest and Ruff write into their caches, as a path there and its whole content.
# Git lists these files one by one, because the caches ignore themselves. Any other file
# or content is someone's own and keeps the work copy. Only text typed into one of the
# tools' data files, still in its format, cannot be told apart and goes with the copy.
TOOL_CACHES = {
    ".pytest_cache": {
        r"\.gitignore": rb"# Created by pytest automatically\.\n\*\n?",
        r"CACHEDIR\.TAG": rb"Signature: 8a477f597d28d172789f06886806bc55\n"
        rb"# This file is a cache directory tag created by pytest\.\n"
        rb"# For information about cache directory tags, see:\n"
        rb"#\thttps?://(?:www\.)?bford\.info/cachedir/spec\.html\n",
        r"README\.md": rb"# pytest cache directory #\n\n"
        rb"This directory contains data from the pytest's cache plugin,\n"
        rb"which provides the `--lf` and `--ff` options, as well as the `cache` fixture\.\n\n"
        rb"\*\*Do not\*\* commit this to version control\.\n\n"
        rb"See \[the docs\]\(https://docs\.pytest\.org/[\w./-]+\) for more information\.\n",
        r"v/cache/lastfailed": rb'\{(?:\n  "(?:[^"\\\n]|\\.)*": true,?)*\n?\}',
        r"v/cache/nodeids": rb'\[(?:\n  "(?:[^"\\\n]|\\.)*",?)*\n?\]',
        r"v/cache/stepwise": rb'\[\]|\{\n  "last_failed": .+,\n  "last_test_count": .+,\n'
        rb'  "last_cache_date_str": .+\n\}',
    },
    ".ruff_cache": {
        r"\.gitignore": rb"(?:# Automatically created by ruff\.\n)?\*\n?",
        r"CACHEDIR\.TAG": rb"Signature: 8a477f597d28d172789f06886806bc55\n?",
    },
}
# Ruff's own data, one binary file per folder. The number stands for the folder and its settings.
RUFF_DATA = re.compile(r"(?:.+/)?\.ruff_cache/\d+(?:\.\d+){2}/\d{15,20}")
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
# The tools the update watch looks at: name, command, npm package and repository.
WATCHED_TOOLS = (
    ("T3 Code", "t3", "t3", "pingdotgg/t3code"),
    ("Claude Code", "claude", "@anthropic-ai/claude-code", "anthropics/claude-code"),
    ("Codex", "codex", "@openai/codex", "openai/codex"),
    ("gh-axi", "gh-axi", "gh-axi", "kunchenguid/gh-axi"),
    (
        "chrome-devtools-axi",
        "chrome-devtools-axi",
        "chrome-devtools-axi",
        "kunchenguid/chrome-devtools-axi",
    ),
)
VERSION = re.compile(r"\d{1,9}(?:\.\d{1,9}){2}", re.ASCII)
# An installed version may also be a preview or own build, such as 1.2.0-beta.3.
INSTALLED_VERSION = re.compile(
    VERSION.pattern + r"(?:-[a-z]{1,20}(?:\.\d{1,9}){0,3})?", re.ASCII
)
UNCLEAR_VERSION = "only plain x.y.z versions are compared"
# Repositories, branches and folders from a marketplace, so no sentence fits in.
PLAIN_PATH = re.compile(r"(?=.{1,200}\Z)\w[\w.-]*(?:/\w[\w.-]*)*", re.ASCII)
PLUGIN_NAME = re.compile(r"\w[\w.-]{0,99}@\w[\w.-]{0,99}", re.ASCII)
RUN_ID = re.compile(r"\w[\w-]{0,99}", re.ASCII)
WEB_TIMEOUT = 15
WINDOWS_DEVICES = {
    "AUX",
    "CON",
    "NUL",
    "PRN",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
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
# Added lines of a source's change are untrusted text. Each match only shows a hint.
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
    if approved.get("move", "empty") not in ("empty", "early", "urgent"):
        raise FallbackError(
            "The approved list needs move as 'empty', 'early' or 'urgent'"
        )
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
    drivers = {entry["driver"] for entry in entries}
    kept_off = approved.get("never_move_to", {})
    _check_object(kept_off, kept_off, "never_move_to")
    for driver, projects in kept_off.items():
        if driver not in drivers:
            raise FallbackError(
                f"never_move_to names {driver!r}, which no account uses"
            )
        if (
            not isinstance(projects, list)
            or not projects
            or not all(isinstance(item, str) and item.strip() for item in projects)
        ):
            raise FallbackError(
                f"never_move_to needs {driver} as a list of project IDs"
            )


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


def _moves(approved):
    """When work may move and which projects never do, for whoever moves it."""
    return {
        "move": approved.get("move", "empty"),
        "never_move_to": approved.get("never_move_to", {}),
    }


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
    except (RecursionError, ValueError):
        # Endless nesting or a number too long to read.
        raise FallbackError(f"{name} is not valid JSON") from None


def _check_waits(saved):
    broken = FallbackError("The waits record is damaged, so repair it by hand")
    if not isinstance(saved, dict) or saved.keys() != {"waits", "short", "pause"}:
        raise broken
    if not isinstance(saved["waits"], list) or not isinstance(saved["short"], dict):
        raise broken
    for wait in saved["waits"]:
        if not isinstance(wait, dict) or wait.keys() != WAIT_KEYS:
            raise broken
    pause = saved["pause"]
    if pause is not None and (
        not isinstance(pause, dict) or pause.keys() != PAUSE_KEYS
    ):
        raise broken


@contextmanager
def _locked(path):
    """Wait for other commands on this record. A crash frees the lock by itself."""
    with open(path.with_name(path.name + ".lock"), "a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def _waits(record):
    """Open the waits record for one change and save it only if it changed."""
    path = Path(record).expanduser()
    try:
        with _locked(path):
            saved = {"waits": [], "short": {}, "pause": None}
            if path.exists():
                saved = _load(path, "The waits record")
                _check_waits(saved)
            before = json.dumps(saved)
            yield saved
            if json.dumps(saved) != before:
                staged = path.with_name(path.name + ".new")
                staged.touch(0o600)
                staged.write_text(json.dumps(saved, indent=2), encoding="utf-8")
                os.replace(staged, path)
    except OSError:
        raise FallbackError("The waits record is in use or cannot be saved") from None


def _items(options, first, more):
    """Read flags as items, where each `first` flag starts the next one."""
    items = []
    for flag, value in zip(options[::2], options[1::2]):
        name = flag.removeprefix("--")
        if not value.strip():
            raise FallbackError(f"{flag} needs a value")
        if flag in first:
            items.append({"machine": None, name: value})
        elif flag in more and items:
            items[-1][name] = value
        else:
            raise FallbackError(USAGE)
    return items


def add_wait(record: str, options: list[str], now: datetime) -> dict:
    """Record work that waits only for one account's usage, once until it is told."""
    items = _items(options, ("--thread",), ("--entry", "--work", "--machine"))
    if len(items) != 1 or not {"entry", "work"} <= items[0].keys():
        raise FallbackError(USAGE)
    with _waits(record) as saved:
        others = []
        for wait in saved["waits"]:
            if any(wait[key] != value for key, value in items[0].items()):
                others.append(wait)
            elif not wait["told_at"]:
                return wait
        # Work parked again needs a new id, because the old message was sent.
        wait = {"id": str(uuid4()), **items[0]}
        wait.update(recorded_at=now.isoformat(), told_at=None)
        saved["waits"] = [*others, wait]
        return wait


def open_waits(record: str, options: list[str]) -> dict:
    """List one thread's waits, told or not, until they are cleared."""
    items = _items(options, ("--thread",), ())
    if len(items) != 1:
        raise FallbackError(USAGE)
    with _waits(record) as saved:
        thread = items[0]["thread"]
        return {"waits": [wait for wait in saved["waits"] if wait["thread"] == thread]}


def ready(record: str, approved_list: str, now: datetime) -> dict:
    """Name untold waits and accounts that have room again. Marks nothing as told."""
    held = {"waits": [], "accounts": [], "unlisted": [], "limits": {}}
    # A pause shows even without a readable list, and the record stays free
    # while the providers answer.
    with _waits(record) as saved:
        if saved["pause"]:
            return {"pause": saved["pause"], **held}
    approved = _load(approved_list)
    limits = read_limits(approved, now)
    with _waits(record) as saved:
        if saved["pause"]:
            return {"pause": saved["pause"], **held}
        # An account stays short through unknown readings until its return is told.
        short = {name: key for name, key in saved["short"].items() if name in limits}
        for name, reading in limits.items():
            if reading["status"] in ("low", "out"):
                short.setdefault(name, str(uuid4()))
        saved["short"] = short
        room = {name for name in limits if limits[name]["status"] == "available"}
        untold = [wait for wait in saved["waits"] if not wait["told_at"]]
        return {
            "pause": None,
            "waits": [wait for wait in untold if wait["entry"] in room],
            "accounts": [
                {"id": key, "entry": name}
                for name, key in short.items()
                if name in room
            ],
            "unlisted": [wait for wait in untold if wait["entry"] not in limits],
            "limits": limits,
            "moves": _moves(approved),
        }


def mark_told(record: str, key: str, now: datetime) -> dict:
    """Record that the message for this wait or returned account was sent."""
    with _waits(record) as saved:
        found = False
        for wait in saved["waits"]:
            if wait["id"] == key:
                found = True
                wait["told_at"] = wait["told_at"] or now.isoformat()
        for name, other in list(saved["short"].items()):
            if other == key:
                found = True
                del saved["short"][name]
        return {"id": key, "found": found}


def clear_wait(record: str, key: str) -> dict:
    """Remove a wait whose work was picked up or is no longer wanted."""
    with _waits(record) as saved:
        kept = [wait for wait in saved["waits"] if wait["id"] != key]
        found = len(kept) < len(saved["waits"])
        saved["waits"] = kept
        return {"id": key, "found": found}


def pause(record: str, options: list[str], now: datetime) -> dict:
    """Record what a pause stops. A repeat adds only what is missing."""
    items = _items(options, ("--schedule", "--thread"), ("--work", "--machine"))
    if any(("thread" in item) != ("work" in item) for item in items):
        raise FallbackError(USAGE)
    with _waits(record) as saved:
        current = saved["pause"]
        is_new = current is None
        if is_new:
            current = {"paused_at": now.isoformat(), "schedules": [], "threads": []}
            saved["pause"] = current
        before = json.dumps(current)
        for item in items:
            kind = "thread" if "thread" in item else "schedule"
            saved_item = next(
                (
                    other
                    for other in current[f"{kind}s"]
                    if other[kind] == item[kind] and other["machine"] == item["machine"]
                ),
                None,
            )
            if saved_item is None:
                saved_item = {**item, "work": []} if kind == "thread" else item
                current[f"{kind}s"].append(saved_item)
            if kind == "thread" and item["work"] not in saved_item["work"]:
                saved_item["work"].append(item["work"])
                # New work means the thread ran again, so it needs a new hold.
                saved_item.update(pause_id=str(uuid4()), resume_id=str(uuid4()))
        return {
            "changed": is_new or json.dumps(current) != before,
            "pause": current,
        }


def paused(record: str) -> dict:
    """Show the current pause without changing it."""
    with _waits(record) as saved:
        return {"pause": saved["pause"]}


def resume(record: str) -> dict:
    """End the pause, once everything it recorded runs again."""
    with _waits(record) as saved:
        is_paused = saved["pause"] is not None
        saved["pause"] = None
        return {"changed": is_paused, "pause": None}


def _start(command):
    return subprocess.Popen(
        command,
        cwd=tempfile.gettempdir(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )


def _output(command):
    """What a program prints, or None if it is missing, fails or hangs."""
    try:
        with _start(command) as process:
            try:
                output, _ = process.communicate(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                _stop(process)
                return None
    except OSError:
        return None
    return output if process.returncode == 0 else None


def t3_command() -> str:
    """Find T3's own command, which a session may not find by its bare name.

    On Windows T3 installs only t3.cmd, and Git Bash never tries that ending.
    """
    name = "t3.cmd" if os.name == "nt" else "t3"
    home = os.environ.get("T3CODE_HOME")
    places = [
        home and Path(home).expanduser() / "bin" / name,
        # T3 names its launcher here in the sessions it starts.
        os.environ.get("T3CODE_CLI_PATH"),
        Path.home() / ".t3/bin" / name,
        Path.home() / ".local/bin" / name,
        shutil.which("t3"),
    ]
    for place in filter(None, places):
        if Path(place).is_file():
            return str(place)
    raise FallbackError(
        "The t3 command was not found, so set it up in T3 under "
        "Settings > About > t3 command"
    )


def _let_end(process):
    try:
        process.wait(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        _stop(process)


def _workflow(command, *arguments):
    """Read T3's one line of JSON. Its command can take a minute more to exit."""
    line = ""
    with suppress(OSError):
        process = _start([command, "workflow", *arguments, "--json"])
        threading.Thread(target=_let_end, args=(process,), daemon=True).start()
        process.stdin.close()
        with process.stdout:
            line = process.stdout.readline()
    if not line.endswith("\n"):
        raise FallbackError("T3 could not read its workflow runs")
    return json.loads(line)


def _look_at_run(command, run, asked, children):
    """Say why an open run needs a look, if it does, without its title or details."""
    if not _plain(run["runId"], RUN_ID):
        return {"run": None, "why": ["unreadable run ID, so it was not checked"]}
    steps = _workflow(command, "show", run["runId"])["steps"]
    failed = [step["name"] for step in steps if step["status"] == "failed"]
    # A run also counts as waiting while an agent, timer, queue or child run goes on.
    goes_on = any(
        step["status"] == "running"
        and (
            step["kind"] not in ("wait", "ask")
            or (run["runId"], step["name"]) in children
        )
        for step in steps
    )
    is_stuck = run["status"] == "waiting" and run["runId"] not in asked and not goes_on
    why = ["paused"] * (run["status"] == "paused")
    why += ["failed step"] * bool(failed)
    why += ["open question"] * (run["runId"] in asked)
    why += ["waiting without a question"] * is_stuck
    # T3 keeps a retired run open but cannot continue it.
    why += ["workflow version no longer loaded"] * bool(run.get("retired"))
    subject = run.get("subject") or {}
    return {
        "run": run["runId"],
        "workflow": run["workflow"],
        "thread": (subject.get("address") or {}).get("threadId"),
        "why": why,
        "steps": failed,
        "updated_at": run["updatedAt"],
        "resumes_at": run["resumesAt"],
    }


def workflow_runs() -> dict:
    """List open workflow runs. T3 says nothing when one pauses."""
    command = t3_command()
    try:
        found = {}
        # Runs move both ways, so the second look finds one that moved back meanwhile.
        for status in ("running", "waiting", "paused", "running", "waiting"):
            listed = _workflow(command, "list", "--status", status, "--limit", "500")
            if len(listed) == 500:
                raise FallbackError(
                    "T3 has more open workflow runs than one read shows"
                )
            found |= {run["runId"]: run for run in listed}
        runs = list(found.values())
        asked = {question["runId"] for question in _workflow(command, "questions")}
        if asked - set(found):
            raise FallbackError("A workflow run asked during the read, so read again")
        children = {(run["parentRunId"], run["parentStep"]) for run in runs}
        looks = [_look_at_run(command, run, asked, children) for run in runs]
    except (AttributeError, KeyError, TypeError, ValueError):
        # Raw output can hold private titles, so never repeat it.
        raise FallbackError("T3's workflow list gave an unexpected answer") from None
    return {
        "open_runs": len(runs),
        "attention": [look for look in looks if look["why"]],
        "running": [
            {key: look[key] for key in ("run", "workflow", "thread", "updated_at")}
            for look in looks
            if not look["why"]
        ],
    }


def overview(record: str, owners: list[str]) -> dict:
    """Read workflow runs and open pull requests, naming each source that failed."""
    github = import_module("github_pulls")
    not_read = []

    def read(source, work):
        try:
            return work()
        except (FallbackError, github.PullCoverageError, RuntimeError) as error:
            not_read.append({"source": source, "why": str(error)})
        except OSError:
            # Its text can hold a private path.
            not_read.append({"source": source, "why": "a file could not be opened"})
        return None

    def signed_in_owner():
        if not _is_opted_in(record, "read_pull_requests"):
            raise FallbackError("the owner has not approved reading them")
        return github.signed_in_owner()

    with ThreadPoolExecutor() as pool:
        runs = pool.submit(read, "workflow runs", workflow_runs)
        account = "open pull requests of the signed-in account"
        signed_in = read(account, signed_in_owner)
        scopes = dict.fromkeys(
            scope.lower() for scope in (signed_in, *owners) if scope is not None
        )
        answers = {
            scope: pool.submit(
                read,
                f"open pull requests of {scope}",
                partial(github.collect_open_pulls, [scope], with_checks=True),
            )
            for scope in scopes
        }
    found = {scope: answer.result() for scope, answer in answers.items()}
    pulls = [
        {**pull, "url": PULL_URL.format_map(pull)}
        for listed in found.values()
        for pull in listed or []
    ]
    pull_owners = [scope for scope, listed in found.items() if listed is not None]
    return {
        "runs": runs.result(),
        "pulls": pulls if pull_owners else None,
        "pull_owners": pull_owners,
        "not_read": not_read,
        "still_to_read": "T3's chats, with T3's own tools, under Live overview in "
        "fallback.md",
    }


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


def _is_ruff_data(content, root):
    """Whether Ruff wrote this about a folder in root. It also writes how long that path is."""
    if int.from_bytes(content[-16:-12], "little", signed=True) == 20 - len(content):
        # Since 0.16 the path comes first. Its length is near the end, around two other bits.
        length = int.from_bytes(content[-20:-16], "little")
        start, length = 0, length & 63 | length >> 8 << 6
    elif content[2:8] == bytes(6):
        start, length = 8, int.from_bytes(content[:2], "little")
    elif content[:1] == b"\xfb":
        start, length = 3, int.from_bytes(content[1:3], "little")
    else:
        start, length = 1, int.from_bytes(content[:1], "little")
    folder = content[start : start + length].decode("utf-8", "replace")
    return (
        b"\0" in content
        and "\0" not in folder
        and os.path.isabs(folder)
        and _is_inside(_key(folder), root)
    )


def _is_tool_output(copy, name):
    """Whether pytest or Ruff wrote this file in its cache, judged by its content."""
    if RUFF_DATA.fullmatch(name):
        return _is_ruff_data((copy / name).read_bytes(), _key(copy))
    return any(
        re.fullmatch(rf"(?:.+/)?{re.escape(cache)}/{place}", name)
        and re.fullmatch(text, (copy / name).read_bytes().replace(b"\r\n", b"\n"))
        for cache, written in TOOL_CACHES.items()
        for place, text in written.items()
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
        path = copy / name
        is_in_cache = not TOOL_CACHES.keys().isdisjoint(Path(name).parts)
        if not is_in_cache and path.name not in REBUILDABLE:
            unusual.append(name)
        elif is_in_cache or path.name != "node_modules":
            # Someone may have put a secret into build output, or any file into a cache.
            files = [name]
            try:
                if path.is_dir():
                    files = [
                        found.relative_to(copy).as_posix()
                        for found, info in _walk(path)
                        if stat.S_ISREG(info.st_mode)
                    ]
                unusual += [
                    file
                    for file in files
                    if (
                        not _is_tool_output(copy, file)
                        if is_in_cache
                        else _is_secret_name(Path(file).name)
                    )
                ]
            except OSError:
                return "files could not be checked", [], None
    if unusual:
        return "unusual ignored files: " + ", ".join(sorted(set(unusual))[:3]), [], None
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


def _page_text(path, name):
    try:
        return Path(path).read_text("utf-8-sig")
    except OSError as error:
        raise FallbackError(f"{name} cannot be opened: {error.strerror}") from None
    except UnicodeDecodeError:
        raise FallbackError(f"{name} is not UTF-8 text") from None


def save_handoff(draft, page):
    """Replace the one handoff page, and refuse a page that grew."""
    draft, page = Path(draft), Path(page)
    if draft.name.lower().endswith(HANDOFF_NAME) or not page.name.lower().endswith(
        HANDOFF_NAME
    ):
        raise FallbackError(
            f"Give the new page first, under another name, then the {HANDOFF_NAME}"
            " it replaces"
        )
    text = _page_text(draft, "The new page")
    if not text.strip():
        raise FallbackError("The new page is empty")
    if len(text) > HANDOFF_LIMIT:
        raise FallbackError(
            f"The new page has {len(text):,} characters and the limit is"
            f" {HANDOFF_LIMIT:,}, so shorten it"
        )
    # A longer old page was never written here and may be the only copy.
    if page.exists() and len(_page_text(page, "The old page")) > HANDOFF_LIMIT:
        raise FallbackError(
            f"The old page is over {HANDOFF_LIMIT:,} characters, so move it aside first"
        )
    staged = page.with_name(f"{page.name}.{uuid4().hex}.new")
    try:
        try:
            staged.write_text(text, encoding="utf-8", newline="\n")
        except OSError as error:
            raise FallbackError(
                f"The new page cannot be written there: {error.strerror}"
            ) from None
        try:
            os.replace(staged, page)
        except OSError as error:
            if page.exists() and not page.stat().st_mode & stat.S_IWRITE:
                raise FallbackError(
                    "The old page is read-only, so make it writable and save again:"
                    f" {error.strerror}"
                ) from None
            raise FallbackError(
                "The old page cannot be replaced, so close any program that has it"
                f" open: {error.strerror}"
            ) from None
    finally:
        with suppress(OSError):
            staged.unlink()
    return {"page": str(page), "characters": len(text), "limit": HANDOFF_LIMIT}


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


def _lines_from_end(handle):
    """Yield a file's lines from the last to the first, however long they are."""
    end = handle.seek(0, os.SEEK_END)
    pieces = []
    while end > 0:
        start = max(0, end - SIZE_BLOCK)
        handle.seek(start)
        first, *rest = handle.read(end - start).split(b"\n")
        if rest:
            yield b"".join([rest.pop(), *reversed(pieces)])
            yield from reversed(rest)
            pieces = []
        pieces.append(first)
        end = start
    yield b"".join(reversed(pieces))


def _own_numbers(line):
    """The numbers of the line's own request, never of a tool result or a quoted one."""
    path, key, kind = [], None, None
    numbers = {}
    for token in JSON_TOKEN.finditer(line):
        text = token[0]
        if text in (b"{", b"["):
            path.append(key and key[1])
            usage = SIZE_PATHS.get(tuple(path))
            if usage:
                numbers[usage] = usage.match(line, key.start())
            key = None
        elif text in (b"}", b"]"):
            if not path:
                return None
            path.pop()
            key = None
        elif token[2]:
            key = token
            if path == [None] and key[1] == b'"toolUseResult"':
                return None
        else:
            if path == [None] and key and key[1] == b'"type"':
                kind = text
            key = None
    if kind == b'"assistant"' and (match := numbers.get(CLAUDE_USAGE)):
        return sum(int(number) for number in match.groups()), None
    if match := numbers.get(CODEX_USAGE):
        return int(match[1]), match[2] and int(match[2])
    return None


def _newest_size(path):
    """Read the newest request's token numbers from the end, never decoding text."""
    with open(path, "rb") as handle:
        for line in _lines_from_end(handle):
            if CLAUDE_USAGE.search(line) or CODEX_USAGE.search(line):
                size = _own_numbers(line)
                if size and size[0]:
                    return size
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
    wanted = "\n".join(ids).encode() + b"\n"
    # One request for all of them, because git otherwise asks for each on its own.
    fetch = ("fetch", "--quiet", "--no-tags", "--no-write-fetch-head")
    _git(clone, *fetch, "--stdin", "origin", stdin=wanted, binary=True)
    data = _plumb(clone, "cat-file", "--batch", stdin=wanted, binary=True)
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


def _redirect(url):
    """Where a GitHub address leads, itself if it stays, or None if unknown."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *arguments):
            return None

    request = urllib.request.Request(url, method="HEAD")
    try:
        urllib.request.build_opener(Stay).open(request, timeout=TIMEOUT).close()
    except urllib.error.HTTPError as error:
        if error.code in (301, 302, 307, 308):
            return error.headers.get("Location")
        return None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return url


def _current_owner(repository):
    """The owner/repository GitHub now serves for repository, or None if unknown."""
    now = _redirect(f"https://github.com/{repository}")
    found = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)", now or "")
    return found and found[1]


def _warnings(text, place):
    return [
        f"{label} in {place}" for label, pattern in WARNINGS if re.search(pattern, text)
    ]


def _lines(text):
    return [line.removesuffix("\r") for line in text.split("\n")]


def _added_lines(previous, text):
    """The lines of text that are not in the matching places of previous."""
    old, new = _lines(previous), _lines(text)
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    return [
        line
        for tag, _, _, start, end in matcher.get_opcodes()
        if tag in ("replace", "insert")
        for line in new[start:end]
    ]


def _changes(clone, installed, current, subjects):
    """List the files that changed between two trees, the added lines and plain hints.

    The text itself is never followed.
    """
    files = {"added": [], "removed": [], "changed": []}
    added = {}
    hints = [
        hint for subject in subjects for hint in _warnings(subject, "a commit message")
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
    needed = [new for _, _, _, _, new, status in changes if status != "D"]
    needed += [old for _, _, _, old, _, status in changes if status == "M"]
    blobs = _blobs(clone, list(dict.fromkeys(needed)))
    for name, _, mode, old, new, status in changes:
        if status == "D":
            files["removed"].append(name)
            continue
        files["added" if status == "A" else "changed"].append(name)
        suffix = Path(name).suffix.lower()
        if mode == "120000":
            hints.append(f"link: {name}")
        if mode == "100755":
            hints.append(f"executable file: {name}")
        if suffix in SCRIPT_SUFFIXES:
            hints.append(f"script: {name}")
        elif Path(name).name.lower() in MANIFESTS:
            hints.append(f"package manifest: {name}")
        try:
            text = blobs[new].decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None or "\0" in text:
            hints.append(f"binary or non-UTF-8 file: {name}")
            continue
        previous = blobs[old].decode("utf-8", "replace") if status == "M" else ""
        added[name] = _added_lines(previous, text)
        hints += _warnings("\n".join(added[name]), name)
    return files, added, list(dict.fromkeys(hints))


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
    except (OSError, subprocess.TimeoutExpired):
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
    """Fill in one skill's state, local edits, changed files and hints, and return the added lines."""
    head = clone and _git(clone, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    current = head and _git(
        clone, "rev-parse", "--verify", "--quiet", f"HEAD:{source['folder']}"
    )
    if not clone or head.returncode or current.returncode:
        skill["state"] = "source gone or unreachable"
        return {}
    installed = _installed_tree(clone, source)
    if installed is None or _git(clone, "cat-file", "-e", installed).returncode:
        skill["state"] = "installed version not found at the source"
        return {}
    skill["local_edits"] = _local_edits(folder, _tree(clone, installed), source)
    if owner is None:
        skill["hints"].append("owner could not be checked")
    elif owner.lower() != source["repository"].lower():
        skill["hints"].append(f"source moved to a new owner: {owner}")
    if current.stdout.strip() == installed:
        skill["state"] = "unchanged"
        return {}
    skill["state"] = "changed"
    skill["new"] = _what_is_new(clone, head.stdout.strip(), source["folder"], installed)
    skill["files"], added, hints = _changes(
        clone, installed, current.stdout.strip(), skill["new"]
    )
    skill["hints"] += hints
    return added


def _skills(roots):
    """Compare installed skills with their source's current commit. Read only."""
    skills = []
    with tempfile.TemporaryDirectory() as temporary:
        clones, owners = {}, {}
        for name, folder, source in _installed_skills(roots):
            skill = {
                "name": name,
                "state": "no source known",
                "local_edits": [],
                "hints": [],
            }
            skills.append(skill)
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
                skill["hints"].append(f"check failed: {error}")
            if skill["state"] == "changed":
                skill["verdict"] = "look at it yourself"
                skill["added"] = {path: lines for path, lines in added.items() if lines}
    return skills


def _get(url):
    with urllib.request.urlopen(url, timeout=WEB_TIMEOUT) as answer:
        return answer.read()


def _read_web(url, down):
    """Read public JSON, None if it does not exist. A host in down is not asked again."""
    host = url.split("/")[2]
    if host in down:
        raise FallbackError(down[host])
    try:
        return json.loads(_get(url))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        reason = f"{host} refused the read (HTTP {error.code})"
        if error.code in (403, 429):
            down[host] = reason
    except (OSError, http.client.HTTPException):
        reason = down[host] = f"{host} could not be reached"
    except (RecursionError, ValueError):
        reason = f"{host} gave an unexpected answer"
    raise FallbackError(reason)


def _plain(value, pattern=VERSION):
    """The value if it has exactly this plain shape, so no other text gets further."""
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _is_newer(version, than):
    return [int(part) for part in version.split(".")] > [
        int(part) for part in than.split(".")
    ]


def _npm_folder(launcher, package):
    """The npm package folder a launcher starts, or None if it is no npm launcher."""
    if os.name != "nt":
        for folder in Path(os.path.realpath(launcher)).parents:
            if folder.as_posix().endswith(f"/node_modules/{package}"):
                return folder
        return None
    folder = launcher.parent / "node_modules" / package
    inside = "\\node_modules\\" + package.replace("/", "\\") + "\\"
    if (
        launcher.suffix.lower() == ".cmd"
        and inside in launcher.read_text("utf-8", "replace")
        and not _is_link(os.lstat(folder))
    ):
        return folder
    return None


def _installed_tool(command, package, npm_root):
    """How a tool is installed, its version and the command that installs a version."""
    launcher = t3_command() if command == "t3" else shutil.which(command)
    if not launcher:
        raise FallbackError(f"no {command} command was found")
    folder = command != "t3" and _npm_folder(Path(launcher), package)
    if folder and npm_root and _key(folder.parents[package.count("/")]) == npm_root:
        saved = _load(folder / "package.json", f"The {command} package file")
        return (
            "npm global",
            _plain(saved.get("version"), INSTALLED_VERSION),
            f"npm install -g {package}@",
        )
    output = _output([launcher, "--version"]) or ""
    # Read the whole word, so 1.2.0-beta never passes as 1.2.0.
    printed = re.search(r"(?<![\w.])v?(\d+\.\d+\.\d+\S*)", output, re.ASCII)
    version = printed and _plain(printed[1], INSTALLED_VERSION)
    if command == "t3":
        return "T3's own command", version, None
    own = Path.home() / ".local"
    if (
        command == "claude"
        and _key(Path(launcher).parent) == _key(own / "bin")
        and version
        and (own / "share/claude/versions" / version).exists()
    ):
        return "its own installer", version, "claude install "
    return "could not tell", version, None


def _check_tool(row, command, package, npm_root, down):
    """Fill in one tool. Only fixed text and plain version numbers form a command."""
    row["how"], installed, install = _installed_tool(command, package, npm_root)
    row["installed"] = installed
    address = "https://registry.npmjs.org/" + package.replace("/", "%2f")
    newest = _plain((_read_web(f"{address}/latest", down) or {}).get("version"))
    row["newest"] = newest
    if (
        row["how"] == "npm global"
        and installed not in (None, newest)
        and not _read_web(f"{address}/{installed}", down)
    ):
        row.update(
            state="own build",
            note="npm does not have this version, so an update would replace it for good",
        )
        return
    if not newest or not _plain(installed):
        raise FallbackError(UNCLEAR_VERSION)
    if installed == newest:
        if row["how"] == "could not tell":
            raise FallbackError("same version number, but from an unknown install")
        row["state"] = "current"
        return
    if not _is_newer(newest, installed):
        row["state"] = "ahead of the newest release"
        return
    row["state"] = "newer"
    if install:
        row.update(update=install + newest, restore=install + installed)
    if command == "t3":
        row["note"] = "report only, installing it stops every project's work"
    elif row["how"] == "its own installer":
        row["note"] = "it also updates itself"


def _tools():
    """Compare the watched tools with their newest release."""
    npm = shutil.which("npm")
    printed = npm and _output([npm, "root", "-g"])
    npm_root = _key(printed.strip()) if printed and printed.strip() else None
    rows, down = [], {}
    for name, command, package, repository in WATCHED_TOOLS:
        row = {"name": name, "state": "could not tell"}
        row["notes"] = f"https://github.com/{repository}/releases"
        rows.append(row)
        try:
            _check_tool(row, command, package, npm_root, down)
        except (FallbackError, RuntimeError) as error:
            row["note"] = str(error)
        except (AttributeError, OSError):
            row["note"] = "its files or newest version could not be read"
    return rows


def _plugin_source(source, market):
    """The (repository, commit or branch, folder) a marketplace takes a plugin from."""
    if isinstance(source, str):
        repository, ref = market
        folder = source.removeprefix("./").strip("/")
    else:
        repository = _github_source(source)
        ref = source.get("sha") or source.get("ref") or "HEAD"
        folder = source.get("path", "").removeprefix("./").strip("/")
    names = [repository, ref, *filter(None, [folder])]
    if not all(_plain(name, PLAIN_PATH) for name in names):
        raise FallbackError("its source is not a plain GitHub repository")
    return repository, ref, folder


def _github_source(source):
    """The owner/repository of a marketplace's or plugin's recorded source, or None."""
    if source.get("source") == "github":
        return _github_repository(f"https://github.com/{source.get('repo')}")
    if source.get("source") in ("git", "url", "git-subdir"):
        return _github_repository(source["url"])
    return None


def _check_plugin(row, name, saved_market, down):
    """Fill in one plugin from what its marketplace offers now."""
    raw = "https://raw.githubusercontent.com"
    market = _plugin_source(saved_market["source"], None)[:2]
    listed = _read_web(
        f"{raw}/{'/'.join(market)}/.claude-plugin/marketplace.json", down
    )
    offer = next(
        (
            offer
            for offer in (listed or {})["plugins"]
            if isinstance(offer, dict) and offer.get("name") == name
        ),
        None,
    )
    if not offer:
        raise FallbackError("its marketplace no longer offers it")
    source = offer["source"]
    repository, ref, folder = _plugin_source(source, market)
    is_external = not isinstance(source, str)
    page = f"https://github.com/{repository}"
    row["notes"] = (
        f"{page}/releases" if is_external else f"{page}/commits/{ref}/{folder}"
    )
    if market[1] != "HEAD":
        row["note"] = "its marketplace is pinned here, which hides newer versions"
    parts = [
        raw,
        repository,
        ref,
        *filter(None, [folder]),
        ".claude-plugin/plugin.json",
    ]
    manifest = _read_web("/".join(parts), down) or {}
    newest = _plain(manifest.get("version") or offer.get("version"))
    row["newest"] = newest
    if not newest or not _plain(row["installed"]):
        raise FallbackError(UNCLEAR_VERSION)
    if _is_newer(newest, row["installed"]):
        row["state"] = "newer"
        row["note"] = "no command restores an older plugin version"
        return
    if newest != row["installed"]:
        row["state"] = "ahead of the newest release"
        return
    if is_external and not folder:
        # The maker may have released more than the marketplace offers so far.
        latest = _redirect(f"{page}/releases/latest") or ""
        released = _plain(latest.partition("/releases/tag/")[2].removeprefix("v"))
        # GitHub leads to the plain list when there was never a release.
        if not released and latest != f"{page}/releases":
            raise FallbackError("its releases could not be read")
        if released and _is_newer(released, newest):
            row["released"] = released
            row["state"] = "released, but not offered here yet"
            return
    row["state"] = "current"


def _plugins():
    """Compare Claude Code's installed plugins with what their marketplaces offer."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    folder = Path(folder).expanduser() / "plugins"
    if not (folder / "installed_plugins.json").is_file():
        return []
    installed = _load(folder / "installed_plugins.json", "The plugins file")
    markets = _load(folder / "known_marketplaces.json", "The plugin marketplaces file")
    rows, down = [], {}
    for key, entries in installed["plugins"].items():
        name, _, market = key.rpartition("@")
        for version, commit in dict.fromkeys(
            (
                _plain(entry.get("version"), INSTALLED_VERSION),
                _plain(entry.get("gitCommitSha"), FULL_ID),
            )
            for entry in entries
        ):
            row = {
                "name": _plain(key, PLUGIN_NAME),
                "state": "could not tell",
                "installed": version,
                "commit": commit,
            }
            rows.append(row)
            try:
                if not row["name"]:
                    raise FallbackError("its name is not a plain plugin name")
                _check_plugin(row, name, markets[market], down)
            except FallbackError as error:
                row["note"] = str(error)
            except (AttributeError, KeyError, TypeError):
                row["note"] = "its source could not be read"
    return rows


def check_updates(record: str, roots: list[str]) -> dict:
    """Look for newer tools, plugins and skills. Reads only and judges nothing."""
    if not _is_opted_in(record, "update_watch"):
        return {"update_watch": "off"}
    result = {"update_watch": "on", "problems": []}
    with ThreadPoolExecutor() as pool:
        looks = {
            "tools": pool.submit(_tools),
            "plugins": pool.submit(_plugins),
            "skills": pool.submit(_skills, roots),
        }
    for part, look in looks.items():
        try:
            result[part] = look.result()
        except (FallbackError, RuntimeError) as error:
            result[part] = []
            result["problems"].append(f"{part} could not be read: {error}")
        except (
            AttributeError,
            LookupError,
            OSError,
            TypeError,
            ValueError,
            subprocess.SubprocessError,
        ):
            result[part] = []
            result["problems"].append(f"{part} could not be read")
    return result


USAGE = (
    "Usage: fallback.py limits LIST"
    " | leftovers RECORD REPO [--copy PATH]... [--busy PATH]..."
    " | compare SOURCE DESTINATION"
    " | updates RECORD SKILLS..."
    " | unshipped REPO | mark REPO TIP landed as COMMIT|replaced by WHAT"
    " | sizes [--hours HOURS] FOLDER..."
    " | handoff NEW_PAGE FOLDER/handoff.md"
    " | wait RECORD --thread ID --entry ACCOUNT --work TEXT [--machine ID]"
    " | waits RECORD --thread ID"
    " | ready RECORD LIST | told RECORD ID | clear RECORD ID"
    " | pause RECORD [--schedule ID [--machine ID]]..."
    " [--thread ID --work TEXT [--machine ID]]... | paused RECORD | resume RECORD"
    " | runs | overview RECORD [user:NAME|org:NAME]..."
)


def main(arguments: list[str]) -> None:
    """Print account limits, finished work copies or a moved-file check."""
    stopped = "Cleanup check stopped"
    now = datetime.now(timezone.utc)
    try:
        match arguments:
            case ["limits", path]:
                stopped = "Limit check stopped"
                approved = _load(path)
                limits = read_limits(approved, now)
                result = {"limits": limits, "moves": _moves(approved)}
            case ["wait", record, *options] if len(options) % 2 == 0:
                stopped = "Wait stopped"
                result = add_wait(record, options, now)
            case ["waits", record, *options] if len(options) % 2 == 0:
                stopped = "Wait check stopped"
                result = open_waits(record, options)
            case ["ready", record, path]:
                stopped = "Wait check stopped"
                result = ready(record, path, now)
            case ["told", record, key]:
                stopped = "Wait stopped"
                result = mark_told(record, key, now)
            case ["clear", record, key]:
                stopped = "Wait stopped"
                result = clear_wait(record, key)
            case ["pause", record, *options] if len(options) % 2 == 0:
                stopped = "Pause stopped"
                result = pause(record, options, now)
            case ["paused", record]:
                stopped = "Pause check stopped"
                result = paused(record)
            case ["resume", record]:
                stopped = "Resume stopped"
                result = resume(record)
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
            case ["handoff", draft, page]:
                stopped = "Handoff not saved"
                result = save_handoff(draft, page)
            case ["runs"]:
                stopped = "Workflow check stopped"
                result = workflow_runs()
            case ["overview", record, *owners]:
                stopped = "Overview stopped"
                result = overview(record, owners)
            case ["compare", source, destination]:
                result = compare(source, destination)
            case ["updates", record, *roots] if roots:
                stopped = "Update watch stopped"
                result = check_updates(record, roots)
            case _:
                raise FallbackError(USAGE)
    except (FallbackError, RuntimeError) as error:
        # Python raises RuntimeError without a home folder.
        sys.exit(f"{stopped}: {error}")
    print(json.dumps(result, indent=2))
    if result.get("same") is False:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
