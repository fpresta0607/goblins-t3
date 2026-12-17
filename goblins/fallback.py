"""Read how much is left on each approved account and which work copies are finished.

Never sends anything. Removes only finished work copies, and only when the owner said yes.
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


def _is_cleanup_on(record):
    if not Path(record).expanduser().exists():
        return False
    saved = _load(record, "The inbox record")
    if not isinstance(saved, dict):
        raise FallbackError("The inbox record must be a JSON object")
    if not isinstance(saved.get("cleanup", False), bool):
        raise FallbackError("cleanup must be true or false")
    return saved.get("cleanup", False)


def _git(folder, *arguments, stdin=None):
    try:
        return subprocess.run(
            ["git", "-C", str(folder), *arguments],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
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
    is_on = _is_cleanup_on(record)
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


USAGE = (
    "Usage: fallback.py limits LIST"
    " | leftovers RECORD REPO [--copy PATH]... [--busy PATH]..."
    " | compare SOURCE DESTINATION"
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
            case _:
                raise FallbackError(USAGE)
    except FallbackError as error:
        sys.exit(f"{stopped}: {error}")
    print(json.dumps(result, indent=2))
    if result.get("same") is False:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
