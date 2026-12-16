"""Read how much is left on each approved account. Never sends anything."""

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from difflib import get_close_matches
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
        if not isinstance(entry.get("home"), str | None):
            raise FallbackError(f"{place} needs home as a folder or null")
        # Other providers are allowed, so catch only near misses such as T3's
        # own claudeAgent, which would otherwise read as unknown forever.
        driver = entry["driver"]
        near = get_close_matches(driver.lower(), PROFILES, n=1, cutoff=0.7)
        if near and driver not in PROFILES:
            raise FallbackError(f"{place} needs its driver written as {near[0]!r}")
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


def _load(path):
    try:
        # Windows editors may save a byte order mark.
        return json.loads(Path(path).expanduser().read_text("utf-8-sig"))
    except FileNotFoundError:
        raise FallbackError("The approved list is missing") from None
    except OSError:
        raise FallbackError("The approved list cannot be opened") from None
    except UnicodeDecodeError:
        raise FallbackError("The approved list is not UTF-8 text") from None
    except json.JSONDecodeError as error:
        raise FallbackError(
            f"The approved list is not valid JSON at line {error.lineno}"
        ) from None


def main(arguments: list[str]) -> None:
    """Print what is left on each account in the approved list."""
    try:
        match arguments:
            case ["limits", path]:
                result = read_limits(_load(path), datetime.now(timezone.utc))
            case _:
                raise FallbackError("Usage: fallback.py limits LIST")
    except FallbackError as error:
        sys.exit(f"Limit check stopped: {error}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
