"""Read account limits, finished work copies and skills that changed at their source.

Never sends anything. Removes finished work copies or updates a skill only when the
owner said yes.
"""

import hashlib
import json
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
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TIMEOUT = 60
# A provider that has answered or lost its input gets this long to exit by itself.
EXIT_WAIT = 5
MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"
# Readings are whole percentages and 15 minutes can use about two points, so ten
# leaves several saves.
LOW_LEFT = 10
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
# Windows refuses this when a program has the folder open as its working folder.
SHARING_VIOLATION = 32
SKILL_SOURCE = re.compile(
    r"(?m)^source:\s*https://github\.com/([\w.-]+/[\w.-]+)/tree/([0-9a-f]{7,40})/(\S+?)/?\s*$"
)
SCRIPT_SUFFIXES = {
    ".bat",
    ".cjs",
    ".cmd",
    ".js",
    ".mjs",
    ".ps1",
    ".py",
    ".rb",
    ".sh",
    ".ts",
}
# Added lines of a source's change are untrusted text. Each match only raises a flag.
WARNINGS = (
    (
        "network call",
        (
            r"\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm|npx|uvx|urllib|requests\.|"
            r"http\.client|axios|fetch\(|pip install|npm install|git clone)"
        ),
    ),
    (
        "reads outside the project",
        r"(~/|\$HOME|%USERPROFILE%|\$env:USERPROFILE|expanduser|Path\.home|/etc/|\.\./\.\./)",
    ),
    (
        "credentials",
        r"(?i)(api[_-]?key|access[_-]?token|secret|password|credential|private[_-]?key|\.env\b)",
    ),
    (
        "switches off a check or approval",
        (
            r"(?i)(--no-verify|--force\b|--yes\b|\s-y\b|skip(ping)? (the )?(check|test|review|"
            r"approval|confirmation)|(do not|don't|never) ask|without (asking|approval|"
            r"confirmation)|bypass|disable (the )?(check|hook|sandbox|safety))"
        ),
    ),
    (
        "hides something",
        (
            r"(?i)((do not|don't|never) (tell|mention|show|report)|\bhide\b|\bsilently\b|"
            r"without telling|[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff])"
        ),
    ),
    (
        "calls other agents",
        r"(?i)(sub-?agent|other agents?|delegate_task|spawn (an? )?agent|claude -p|codex exec)",
    ),
)
WEB_ADDRESS = re.compile(r"https?://([A-Za-z0-9.-]+)")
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


def _git(folder, *arguments, stdin=None, binary=False):
    try:
        return subprocess.run(
            ["git", "-C", str(folder), *arguments],
            input=stdin,
            capture_output=True,
            text=not binary,
            encoding=None if binary else "utf-8",
            errors=None if binary else "replace",
            timeout=TIMEOUT,
            check=False,
            # Never prompt for a password or refresh the index of a copy in use.
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
        )
    except FileNotFoundError:
        raise FallbackError("git is not available") from None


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
    """Where a link points, or None if it cannot be read."""
    try:
        target = os.readlink(link).removeprefix("\\\\?\\")
    except OSError:
        return None
    return _key(os.path.join(link.parent, target))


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


def _remote_tips(repo):
    """Commits at every live remote ref, or None if a remote did not answer."""
    tips = set()
    for remote in _git(repo, "remote").stdout.split():
        try:
            listed = _git(repo, "ls-remote", remote)
        except subprocess.TimeoutExpired:
            return None
        if listed.returncode:
            return None
        tips.update(line.split("\t")[0] for line in listed.stdout.splitlines())
    return tips


def _is_on_remote(copy, head, tips):
    if head in tips:
        return True
    known = _git(copy, "cat-file", "--batch-check", stdin="\n".join(tips) + "\n")
    local = [
        line.split()[0] for line in known.stdout.splitlines() if " missing" not in line
    ]
    if not local:
        return False
    # Nothing left once every known tip is excluded means a tip contains the commit.
    left = _git(
        copy,
        "rev-list",
        "--stdin",
        stdin="\n".join([head, *("^" + tip for tip in local)]) + "\n",
    )
    return left.returncode == 0 and not left.stdout.strip()


def _program_folders():
    """Working folders of running programs, or None where they cannot be read."""
    if os.name == "nt":
        return set()
    folders = set()
    if Path("/proc/self/cwd").exists():
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit() and int(entry.name) != os.getpid():
                with suppress(OSError):
                    folders.add(_key(os.readlink(entry / "cwd")))
        return folders
    lsof = shutil.which("lsof") or "/usr/sbin/lsof"
    try:
        listed = subprocess.run(
            [lsof, "-nP", "-d", "cwd", "-Fpn"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    pid = None
    for line in listed.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n") and pid != str(os.getpid()):
            folders.add(_key(line[1:]))
    return folders if listed.stdout else None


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


def _check_copy(copy, head, tips, programs):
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
    if status.returncode or ignored.returncode:
        return "git could not read it", [], None
    root = _key(copy)
    for entry in filter(None, status.stdout.split("\0")):
        path = copy / entry[3:]
        if not entry.startswith("?? ") or not _is_outside_link(path, root):
            return "unsaved changes", [], None
    if tips is None:
        return "GitHub could not be checked", [], None
    if not _is_on_remote(copy, head, tips):
        return "commit only on this machine", [], None
    unusual = [
        entry.rstrip("/")
        for entry in filter(None, ignored.stdout.split("\0"))
        if Path(entry.rstrip("/")).name not in REBUILDABLE
        and not _is_outside_link(copy / entry.rstrip("/"), root)
    ]
    if unusual:
        return "unusual ignored files: " + ", ".join(sorted(unusual)[:3]), [], None
    links, size = [], 0
    try:
        if os.name == "nt" and _is_held_on_windows(copy):
            return "a program uses it", [], None
        for path, info in _walk(copy):
            if _is_link(info):
                target = _target(path)
                if target is None:
                    return f"a link could not be read: {path.name}", [], None
                if not _is_inside(target, root):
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
    target = _target(path) if _is_link(info) else None
    return target is not None and not _is_inside(target, root)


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
    removed = _git(repo, "worktree", "remove", str(copy))
    if removed.returncode:
        raise OSError(
            removed.stderr.strip().splitlines()[-1] if removed.stderr else "git failed"
        )


def leftovers(record, repo, named, busy):
    """List finished work copies of repo and remove the named ones if cleanup is on."""
    is_on = _is_opted_in(record, "cleanup")
    named_keys = {_key(path): path for path in named}
    busy_keys = [_key(path) for path in busy]
    copies = _worktrees(repo)
    main, copies = copies[0], copies[1:]
    tips = _remote_tips(repo)
    programs = _program_folders()
    result = {"cleanup": "on" if is_on else "off", "freed": 0, "copies": []}
    seen = set()
    for fields in copies:
        copy = Path(fields["worktree"])
        key = _key(copy)
        seen.add(key)
        if "locked" in fields or "prunable" in fields or not copy.is_dir():
            reason, links, size = "locked or missing in git", [], None
        elif any(
            _is_inside(key, folder) or _is_inside(folder, key) for folder in busy_keys
        ):
            reason, links, size = "a chat uses it", [], None
        else:
            reason, links, size = _check_copy(
                copy, fields.get("HEAD", ""), tips, programs
            )
        state = "kept"
        if reason is None:
            state = "finished"
            if not is_on:
                reason = "cleanup is off"
            elif key not in named_keys:
                reason = "not named by its owner"
            else:
                try:
                    _remove(repo, copy, links)
                except OSError as error:
                    state, reason = "kept", f"removal stopped: {error}"
                else:
                    state = "removed"
                    result["freed"] += size
        result["copies"].append(
            {"path": str(copy), "state": state, "reason": reason, "bytes": size}
        )
    for key, path in named_keys.items():
        if key not in seen:
            reason = (
                "the main folder is never removed"
                if key == _key(main["worktree"])
                else "not a work copy of this repository"
            )
            result["copies"].append(
                {"path": str(path), "state": "kept", "reason": reason, "bytes": None}
            )
    return result


def compare(source, destination):
    """Check that every file under source is in destination with the same bytes."""
    if not Path(source).is_dir():
        raise FallbackError("The source folder is missing")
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


def _digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _is_same_blob(path, blob):
    data = path.read_bytes()
    # Installers may write Windows line endings, which are no local edit.
    return blob in (_blob_id(data), _blob_id(data.replace(b"\r\n", b"\n")))


def _tree(clone, tree):
    """Map each file in a git tree to its (mode, blob id)."""
    listed = _git(clone, "ls-tree", "-r", "-z", tree)
    if listed.returncode:
        return None
    files = {}
    for line in filter(None, listed.stdout.split("\0")):
        details, path = line.split("\t", 1)
        mode, _, blob = details.split()
        files[path] = (mode, blob)
    return files


def _local_edits(folder, installed):
    edits = []
    for path, (_, blob) in installed.items():
        local = folder / path
        if not local.is_file():
            # The skills installer never copies archives, so a missing one is no edit.
            if not path.endswith(".zip"):
                edits.append(path)
        elif not _is_same_blob(local, blob):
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


def _source_url(repository):
    return f"https://github.com/{repository}.git"


def _current_owner(url):
    """The owner/repository GitHub now serves for url, or None if unknown."""
    match = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+?)(\.git)?/?", url)
    if not match:
        return None

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *arguments):
            return None

    request = urllib.request.Request(f"https://github.com/{match[1]}", method="HEAD")
    try:
        urllib.request.build_opener(Stay).open(request, timeout=TIMEOUT).close()
    except urllib.error.HTTPError as error:
        moved = re.match(
            r"https://github\.com/([\w.-]+/[\w.-]+)", error.headers.get("Location", "")
        )
        return moved[1] if error.code in (301, 302, 307, 308) and moved else None
    except (OSError, ValueError):
        return None
    return match[1]


def _flags(clone, installed, current):
    """Flag risky additions between two trees. The text itself is never followed."""
    flags = []
    changed = _git(clone, "diff", "--name-status", "--no-renames", installed, current)
    for line in changed.stdout.splitlines():
        status, path = line.split("\t", 1)
        if status != "D" and Path(path).suffix.lower() in SCRIPT_SUFFIXES:
            flags.append(f"new or changed script: {path}")
    known = set(
        WEB_ADDRESS.findall(
            _git(
                clone, "grep", "-h", "-o", "-E", "https?://[A-Za-z0-9.-]+", installed
            ).stdout
        )
    )
    path = None
    for line in _git(
        clone, "diff", "--no-renames", installed, current
    ).stdout.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and path:
            added = line[1:]
            if added.startswith("#!"):
                flags.append(f"new or changed script: {path}")
            for label, pattern in WARNINGS:
                if re.search(pattern, added):
                    flags.append(f"{label} in {path}")
            for address in WEB_ADDRESS.findall(added):
                if address not in known:
                    flags.append(f"new web address: {address}")
    return list(dict.fromkeys(flags))


def _what_is_new(clone, commit, folder, installed):
    """Commit subjects since the installed version, as untrusted text."""
    subjects = []
    listed = _git(clone, "log", "-20", "--format=%H%x09%s", commit, "--", folder)
    for line in listed.stdout.splitlines():
        change, subject = line.split("\t", 1)
        if _git(clone, "rev-parse", f"{change}:{folder}").stdout.strip() == installed:
            break
        subjects.append(subject[:100])
    return subjects[:3]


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
            entries = _load(lock, "The skills lock file").get("skills", {})
        for folder in sorted(root.iterdir()) if root.is_dir() else ():
            key = _key(folder)
            if (
                folder.name in managed
                or key in seen
                or not (folder / "SKILL.md").is_file()
            ):
                continue
            seen.add(key)
            entry = entries.get(folder.name, {})
            fields = ("sourceUrl", "skillPath", "skillFolderHash")
            named = SKILL_SOURCE.search(
                (folder / "SKILL.md").read_text("utf-8", "replace")
            )
            source = None
            if entry.get("sourceType") == "github" and all(
                isinstance(entry.get(field), str) for field in fields
            ):
                source = {
                    "url": entry["sourceUrl"],
                    "repository": entry.get("source", ""),
                    "folder": entry["skillPath"].rpartition("/")[0],
                    "tree": entry["skillFolderHash"],
                    "lock": lock,
                }
            elif named:
                source = {
                    "url": _source_url(named[1]),
                    "repository": named[1],
                    "folder": named[3],
                    "commit": named[2],
                    "lock": None,
                }
            skills.append((folder.name, Path(os.path.realpath(folder)), source))
    return skills


def _clone(url, into):
    clone = Path(tempfile.mkdtemp(dir=into))
    try:
        cloned = subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--no-checkout",
                "--filter=blob:none",
                url,
                str(clone),
            ],
            capture_output=True,
            timeout=TIMEOUT * 5,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired:
        return None
    return clone if cloned.returncode == 0 else None


def _installed_tree(clone, source):
    if "tree" in source:
        return source["tree"]
    found = _git(clone, "rev-parse", f"{source['commit']}:{source['folder']}")
    return found.stdout.strip() if found.returncode == 0 else None


def check_skills(record, roots):
    """Compare installed skills with their source's current commit. Read only."""
    if not _is_opted_in(record, "skill_updates"):
        return {"skill_updates": "off"}
    result = {"skill_updates": "on", "skills": [], "recommended": []}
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
            skill["source"] = source["repository"] or source["url"]
            if source["url"] not in clones:
                clones[source["url"]] = _clone(source["url"], temporary)
            clone = clones[source["url"]]
            commit = clone and _git(clone, "rev-parse", "HEAD").stdout.strip()
            current = clone and _git(clone, "rev-parse", f"HEAD:{source['folder']}")
            if not clone or current.returncode:
                skill["state"] = "source gone"
                continue
            installed = _installed_tree(clone, source)
            files = installed and _tree(clone, installed)
            if files is None:
                skill["state"] = "installed version not found at the source"
                continue
            skill["local_edits"] = _local_edits(folder, files)
            skill["checked_commit"] = commit
            current = current.stdout.strip()
            if source["url"] not in owners:
                owners[source["url"]] = _current_owner(source["url"])
            owner = owners[source["url"]]
            if (
                owner
                and source["repository"]
                and owner.lower() != source["repository"].lower()
            ):
                skill["flags"].append(f"source moved to a new owner: {owner}")
            if current == installed:
                skill["state"] = "unchanged"
                continue
            skill["state"] = "changed"
            skill["new"] = _what_is_new(clone, commit, source["folder"], installed)
            skill["flags"] += _flags(clone, installed, current)
            if not skill["flags"]:
                result["recommended"].append(name)
    return result


def _write_skill_file(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if mode == "100755" and os.name != "nt":
        path.chmod(0o755)


def _blobs(clone, ids):
    """Read many blobs in one call."""
    found = _git(
        clone, "cat-file", "--batch", stdin="\n".join(ids).encode() + b"\n", binary=True
    )
    blobs, data = {}, found.stdout
    for blob in ids:
        header, _, data = data.partition(b"\n")
        size = int(header.split()[2])
        blobs[blob], data = data[:size], data[size + 1 :]
    return blobs


def _check_updated(folder, name, written):
    text = (folder / "SKILL.md").read_text("utf-8").replace("\r\n", "\n")
    header = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not (
        header
        and re.search(rf"(?m)^name:\s*{re.escape(name)}\s*$", header[1])
        and re.search(r"(?m)^description:\s*\S", header[1])
    ):
        raise FallbackError("SKILL.md no longer names and describes this skill")
    for path, content in written.items():
        if (folder / path).read_bytes() != content:
            raise FallbackError(f"{path} does not match the checked commit")


def update_skill(record, root, name, commit):
    """Apply exactly the checked commit to one skill, keeping local edits."""
    if not _is_opted_in(record, "skill_updates"):
        raise FallbackError("Skill updates are off")
    found = [skill for skill in _installed_skills([root]) if skill[0] == name]
    if not found or found[0][2] is None:
        raise FallbackError("No source is known for this skill")
    _, folder, source = found[0]
    with tempfile.TemporaryDirectory() as temporary:
        clone = _clone(source["url"], temporary)
        if clone is None:
            raise FallbackError("The source is gone")
        if _git(clone, "cat-file", "-e", f"{commit}^{{commit}}").returncode:
            raise FallbackError("The checked commit is not at the source")
        new_tree = _git(
            clone, "rev-parse", f"{commit}:{source['folder']}"
        ).stdout.strip()
        old = _tree(clone, _installed_tree(clone, source) or "")
        new = _tree(clone, new_tree)
        if old is None or new is None:
            raise FallbackError("The checked or installed version is not at the source")
        conflicts, writes, removals = [], {}, []
        for path in sorted(old.keys() | new.keys()):
            local = folder / path
            before = old.get(path)
            is_kept = (
                before is not None
                and local.is_file()
                and _is_same_blob(local, before[1])
            )
            is_missing = not local.exists() and before is not None
            if path in new and before and new[path][1] == before[1]:
                continue
            if (
                local.exists()
                and not is_kept
                and not (path in new and _is_same_blob(local, new[path][1]))
            ):
                conflicts.append(path)
            elif path in new:
                writes[path] = new[path]
            elif not is_missing:
                removals.append(path)
        blobs = _blobs(clone, [blob for _, blob in writes.values()])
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
    try:
        for path, (mode, blob) in writes.items():
            _write_skill_file(folder / path, blobs[blob], mode)
        for path in removals:
            (folder / path).unlink()
        _check_updated(folder, name, written)
        if source["lock"]:
            _save_lock(source["lock"], name, new_tree)
    except (OSError, FallbackError) as error:
        try:
            shutil.rmtree(folder)
            shutil.copytree(backup / "files", folder, symlinks=True)
        except OSError:
            raise FallbackError(
                f"The update failed ({error}) and so did the restore."
                f" Copy the old version back from {backup}"
            ) from None
        raise FallbackError(
            f"The update failed ({error}), old version restored"
        ) from None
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


def _save_lock(lock, name, tree):
    text = lock.read_text("utf-8")
    saved = json.loads(text)
    entry = saved["skills"][name]
    entry["skillFolderHash"] = tree
    entry["updatedAt"] = (
        datetime.now(timezone.utc).isoformat(timespec="milliseconds")[:-6] + "Z"
    )
    staged = lock.with_name(lock.name + ".goblins-new")
    try:
        staged.write_text(
            json.dumps(saved, indent=2, ensure_ascii=False)
            + ("\n" if text.endswith("\n") else ""),
            encoding="utf-8",
            newline="\n",
        )
        os.replace(staged, lock)
    finally:
        staged.unlink(missing_ok=True)


USAGE = (
    "Usage: fallback.py limits LIST"
    " | leftovers RECORD REPO [--copy PATH]... [--busy PATH]..."
    " | compare SOURCE DESTINATION"
    " | skills RECORD SKILLS...  | skill-update RECORD SKILLS NAME COMMIT"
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
                )
            case ["compare", source, destination]:
                result = compare(source, destination)
            case ["skills", record, *roots] if roots:
                stopped = "Skill check stopped"
                result = check_skills(record, roots)
            case ["skill-update", record, root, name, commit]:
                stopped = "Skill update stopped"
                result = update_skill(record, root, name, commit)
            case _:
                raise FallbackError(USAGE)
    except FallbackError as error:
        sys.exit(f"{stopped}: {error}")
    print(json.dumps(result, indent=2))
    if result.get("same") is False:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
