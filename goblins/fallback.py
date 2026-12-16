"""Read account limits and choose one action per T3 thread. Never sends anything."""

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TIMEOUT = 60
MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
# Readings are whole percentages and 15 minutes can use about two points, so ten
# leaves several saves and five leaves one or two.
SAVE_LEFT = 10
FINAL_LEFT = 5
# Worth a warning only when the pace also ends before the reset.
WARN_LEFT = 25
# Comparing readings an hour apart keeps rounding from looking like a fast pace.
PACE_BASELINE = timedelta(hours=1)
LIMIT_TITLE = "Usage limit reached"
# A reset this close costs less than a move.
SHORT_WAIT = timedelta(minutes=10)
# Two missed 15-minute checks, plus a slow start.
CHECK_OVERDUE = timedelta(minutes=35)
ACTIVE = {"preparing", "starting", "running", "waiting", "queued"}
# Each thread has one owner, so two callers never move the same one.
SCOPE = {
    "manager": {"worker"},
    "ceo": {"manager", "checker"},
    "checker": {"manager", "ceo"},
}
PROFILES = {
    "claude": ("CLAUDE_CONFIG_DIR", ".claude"),
    "codex": ("CODEX_HOME", ".codex"),
}
# Inherited settings could point the CLI at another instance's account.
SIGN_IN_PREFIXES = ("CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_")
CLAUDE_WINDOW = re.compile(
    r"^Current (session|week \(([^)]+)\)): (\d+(?:\.\d+)?)% used"
    r"(?:.*? · resets (.+?) \(([^)]+)\))?$",
    re.MULTILINE,
)


class FallbackError(Exception):
    """The list, thread evidence or a reading cannot be used."""


def _time(value, *, optional=False):
    if value is None and optional:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise FallbackError("Use ISO times with an offset") from None
    if moment.tzinfo is None:
        raise FallbackError("Use ISO times with an offset")
    return moment


def _iso(moment):
    return moment and moment.isoformat()


def _entries(approved):
    entries = approved.get("entries", [])
    if not isinstance(entries, list) or not all(
        isinstance(entry, dict)
        and all(isinstance(entry.get(key), str) for key in ("instance", "model"))
        for entry in entries
    ):
        raise FallbackError("Each entry needs an instance and a model")
    names = [entry["instance"] for entry in entries]
    if len(set(names)) != len(names):
        raise FallbackError("List each provider instance once")
    order = [bool(entry.get("last_resort")) for entry in entries]
    if order != sorted(order) or (order and order[0]):
        raise FallbackError("Put last-resort entries after the regular ones")
    return entries


def _limit(failure, now):
    """Classify a failed run as out, reset, short or other."""
    if not failure or failure["title"] != LIMIT_TITLE:
        return "other"
    text = failure["text"].lower()
    resets_at = _time(failure.get("resets_at"), optional=True)
    if "usage limit" not in text and "quota" not in text:
        return "short" if "rate limit" in text else "other"
    if resets_at is None:
        return "out"
    if resets_at <= now:
        return "reset"
    return "short" if resets_at - now <= SHORT_WAIT else "out"


def _stop(run, now):
    """Say how a usage limit stopped this run, if it did."""
    if run["status"] == "failed":
        return _limit(run.get("failure"), now)
    if run.get("paused") and (
        run["status"] in ACTIVE or run.get("stopped_for_fallback")
    ):
        paused = {"title": LIMIT_TITLE, "text": "usage limit", **run["paused"]}
        return _limit(paused, now)
    return None


def _evidence(runs, now):
    """Find each instance's newest decisive run in one thread."""
    found = {}
    for run in runs:
        if run["instance"] in found:
            continue
        if run["status"] == "completed":
            found[run["instance"]] = None
        elif _stop(run, now) == "out":
            found[run["instance"]] = run.get("failure") or run["paused"]
    return {name: failure for name, failure in found.items() if failure}


class Accounts:
    """Combine limit readings with the failures seen in the threads."""

    def __init__(self, approved, state, now):
        self.entries = _entries(approved)
        self.regular = [e for e in self.entries if not e.get("last_resort")]
        self.moves_early = approved.get("move") == "early"
        self.readings = state["providers"]
        self.resets = {}
        for entry in self.entries:
            reading = self.readings.get(entry["instance"], {})
            resets_at = _time(reading.get("resets_at"), optional=True)
            if reading.get("status") == "out" and not (resets_at and resets_at <= now):
                self.resets[entry["instance"]] = resets_at
        for thread in state["threads"]:
            for name, failure in _evidence(thread["runs"], now).items():
                resets_at = _time(failure.get("resets_at"), optional=True)
                if resets_at is None and (
                    self.readings.get(name, {}).get("status") in {"available", "low"}
                ):
                    continue
                known = self.resets.get(name)
                self.resets[name] = max(filter(None, (known, resets_at)), default=None)

    def status(self, entry):
        if entry["instance"] in self.resets:
            return "out"
        reading = self.readings.get(entry["instance"], {}).get("status", "unknown")
        return "unknown" if reading == "out" else reading

    def left(self, entry):
        return self.readings.get(entry["instance"], {}).get("left_percent")

    def closing(self, entry):
        """Keep the end of the last account with room for saving and restarting."""
        others = (e for e in self.entries if e is not entry)
        return self.status(entry) == "low" and all(
            self.status(other) == "out" for other in others
        )

    def ready(self, entry):
        reading = self.readings.get(entry["instance"], {})
        return reading.get("ready") is True and self.status(entry) != "out"

    def find(self, instance):
        return next((e for e in self.entries if e["instance"] == instance), None)

    def target(self):
        usable = [entry for entry in self.regular if self.ready(entry)]
        if not usable and all(self.status(e) == "out" for e in self.regular):
            usable = [entry for entry in self.entries if self.ready(entry)]
        usable = [entry for entry in usable if not self.closing(entry)]
        with_room = [entry for entry in usable if self.status(entry) != "low"]
        return next(iter(self.moves_early and with_room or usable), None)

    def verified(self):
        return next(
            (
                entry
                for entry in self.regular
                if self.ready(entry) and self.status(entry) == "available"
            ),
            None,
        )


def _result(thread, action, reason, entry=None):
    result = {"thread": thread["id"], "action": action, "reason": reason}
    if entry:
        result["to"] = {
            key: entry[key] for key in ("instance", "model", "options") if key in entry
        }
    if action in {"switch", "continue"} and thread["runs"]:
        result["request_id"] = f"fallback:{thread['runs'][0]['id']}"
    return result


def _is_working(thread, now):
    runs = thread["runs"]
    return bool(runs) and runs[0]["status"] in ACTIVE and _stop(runs[0], now) is None


def _recover(thread, accounts, now):
    """Handle a thread that a usage limit stopped."""
    run = thread["runs"][0]
    stop = _stop(run, now)
    if thread.get("replaced") and run["status"] not in ACTIVE:
        return _result(thread, "settle", "A replacement has this work")
    if stop == "short":
        return _result(thread, "leave", "Short limit, wait for the reset")
    if not accounts.entries:
        return _result(thread, "hold", "No approved list")
    current = accounts.find(thread["instance"])
    if not current or not accounts.find(run["instance"]):
        return _result(thread, "hold", "Provider is not on the approved list")
    if thread.get("pinned_provider") or thread.get("needs_owner"):
        return _result(thread, "hold", "Keep the pinned provider or open question")
    if run["status"] in ACTIVE:
        target = accounts.target() if stop == "out" else None
        if target:
            return _result(thread, "interrupt", "Stop the paused turn first", target)
        return _result(thread, "hold", "Paused turn resumes at the reset")
    if accounts.closing(current):
        return _result(thread, "hold", "Paused until an account resets")
    if accounts.ready(current):
        return _result(thread, "continue", "Already on a usable entry", current)
    target = accounts.target()
    if target:
        return _result(thread, "switch", "Its provider is out", target)
    return _result(thread, "hold", "No approved entry is usable")


def _address(thread, accounts):
    """Choose the provider for a message that is due now."""
    current = accounts.find(thread["instance"])
    if not current or thread.get("pinned_provider"):
        return "send", current
    status = accounts.status(current)
    if status == "out":
        target = accounts.target()
        return ("switch", target) if target else ("hold", None)
    if accounts.closing(current):
        return "hold", None
    verified = accounts.verified()
    is_low = status == "low" and accounts.moves_early
    if verified and (is_low or current.get("last_resort")):
        return "switch", verified
    return "send", current


def _warn(thread, accounts):
    """Tell a working thread once per threshold that its account is ending."""
    current = accounts.find(thread["instance"])
    left = current and accounts.left(current)
    if left is None or left > SAVE_LEFT or accounts.status(current) == "out":
        return None
    closing = accounts.closing(current)
    threshold = SAVE_LEFT if closing or left > FINAL_LEFT else FINAL_LEFT
    told = thread.get("told") or {}
    if told.get("instance") == thread["instance"] and (
        told["threshold"] <= threshold and told.get("pause", False) >= closing
    ):
        return None
    action = "pause" if closing else "save"
    warning = _result(thread, action, f"{left}% left on its account")
    stop_early = not closing and accounts.moves_early and bool(accounts.verified())
    return {**warning, "threshold": threshold, "stop_early": stop_early}


def _check_checker(thread, now):
    """Report a stopped checker. It stays on the account the owner chose."""
    run = thread["runs"][0] if thread["runs"] else None
    if thread.get("enabled") is False or run is None:
        return _result(thread, "report", "The checker is off or never ran")
    if _stop(run, now) == "out":
        return _result(thread, "report", "The checker's own account is out")
    if run["status"] == "failed" or now - _time(run["started_at"]) > CHECK_OVERDUE:
        return _result(thread, "report", "The checker stopped")
    return _result(thread, "leave", "Its last check ran")


def _stuck_work(thread, threads, work_list, now):
    """List work this idle thread should be on that nobody is doing."""
    workers = [t for t in threads.values() if t.get("parent") == thread["id"]]
    stuck = [
        worker["id"]
        for worker in workers
        if not worker.get("replaced")
        and not worker.get("settled")
        and worker["runs"]
        and _stop(worker["runs"][0], now) in {"out", "reset"}
    ]
    if thread.get("finished") or any(_is_working(w, now) for w in workers):
        return stuck
    listed = (
        item["thread"]
        for item in work_list
        if item["status"] == "Working" or item.get("paused")
    )
    return stuck or [name for name in listed if name == thread["id"]]


def _decide(thread, threads, accounts, listed, now, role):
    run = thread["runs"][0] if thread["runs"] else None
    ceo = next((t for t in threads.values() if t["role"] == "ceo"), None)
    ceo_acts = role == "checker" and ceo and _is_working(ceo, now)
    # Anyone who looks may pass on a warning, since it moves nothing.
    if thread["role"] != "checker" and not ceo_acts and _is_working(thread, now):
        return _warn(thread, accounts) or _result(thread, "leave", "Working")
    if thread["role"] not in SCOPE[role]:
        return _result(thread, "leave", "Another thread owns this one")
    if thread["role"] == "checker":
        return _check_checker(thread, now)
    if ceo_acts and thread["role"] == "manager":
        return _result(thread, "leave", "Global CEO is awake and owns this")
    if thread.get("settled") and not thread.get("message_due"):
        return _result(thread, "leave", "Already settled")
    if run and _stop(run, now) in {"out", "reset", "short"}:
        return _recover(thread, accounts, now)
    if run and run["status"] in ACTIVE:
        return _result(thread, "leave", "Working")
    if thread.get("message_due"):
        action, target = _address(thread, accounts)
        return _result(thread, action, "A message is due", target)
    if run and run["status"] == "failed":
        return _result(thread, "leave", "Not a usage limit, see the failure")
    stuck = _stuck_work(thread, threads, listed, now)
    if stuck and not thread.get("returned"):
        action, target = _address(thread, accounts)
        if action == "hold":
            closing = any(accounts.closing(entry) for entry in accounts.entries)
            reason = (
                "Paused until an account resets"
                if closing
                else "No approved entry is usable"
            )
            return _result(thread, action, reason)
        result = _result(thread, "return", "Nobody is on this work", target)
        return {**result, "work": stuck}
    is_done = thread.get("finished") and not thread.get("pinned") and not stuck
    if thread["role"] == "manager" and is_done:
        return _result(thread, "settle", "Finished and reported")
    return _result(thread, "leave", "Idle or waiting")


def _notices(accounts, actions, threads, checker, listed, reported, now):
    """Name each gap the owner should hear about once."""
    held = {a["reason"] for a in actions if a["action"] == "hold"}
    entries = accounts.entries
    first = min((reset for reset in accounts.resets.values() if reset), default=None)
    found = {}
    if "No approved list" in held:
        found["no-list"] = first
    elif entries and all(accounts.status(entry) == "out" for entry in entries):
        found["out"] = first
    elif "No approved entry is usable" in held:
        found["unverified"] = first
    elif entries and all(accounts.status(e) == "out" for e in accounts.regular):
        found["last-resort"] = first
    shared = {entry["instance"] for entry in accounts.regular}
    shared |= {t["instance"] for t in threads.values() if t["role"] == "ceo"}
    if entries and (not checker or checker["instance"] in shared):
        found["uncovered"] = None
    for entry in entries:
        name = entry["instance"]
        left, status = accounts.left(entry), accounts.status(entry)
        reading = accounts.readings.get(name, {})
        ends_early = bool(reading.get("runs_out_at")) and left <= WARN_LEFT
        if accounts.closing(entry):
            found["paused"] = first
        if status != "out" and (status == "low" or ends_early):
            found[f"low:{name}"] = _time(reading.get("resets_at"), optional=True)
    for a in actions:
        thread = threads[a["thread"]]
        if thread["role"] == "checker" and a["action"] == "report":
            found["checker-down"] = accounts.resets.get(thread["instance"])
        if a["action"] == "switch" and thread["instance"] in accounts.resets:
            name = thread["instance"]
            found[f"moved:{name}"] = accounts.resets[name]
        if a["action"] in {"return", "continue"} and any(
            item.get("paused") and item["thread"] in a.get("work", [a["thread"]])
            for item in listed
        ):
            # It happens once, so it must not block the next outage's notice.
            found["running-again"] = now
    known = {note["kind"]: _time(note["until"], optional=True) for note in reported}
    states = [
        {
            "instance": entry["instance"],
            "state": accounts.status(entry),
            "left_percent": accounts.left(entry),
            "runs_out_at": accounts.readings.get(entry["instance"], {}).get(
                "runs_out_at"
            ),
            "resets_at": _iso(accounts.resets.get(entry["instance"]))
            or accounts.readings.get(entry["instance"], {}).get("resets_at"),
        }
        for entry in entries
    ]
    return [
        {"kind": kind, "until": _iso(until), "entries": states}
        for kind, until in found.items()
        if kind not in known or (known[kind] and known[kind] <= now)
    ]


def plan(approved: dict, state: dict) -> dict:
    """Return one action per thread from thread evidence, without side effects."""
    try:
        now, role = _time(state["now"]), state["role"]
        if role not in SCOPE:
            raise FallbackError("Unknown role")
        accounts = Accounts(approved, state, now)
        threads = {thread["id"]: thread for thread in state["threads"]}
        listed = state.get("work_list", [])
        actions = [
            _decide(thread, threads, accounts, listed, now, role)
            for thread in state["threads"]
        ]
        checker = approved.get("checker")
        if role == "checker" and not (checker and checker.get("may_move") is True):
            # Without the owner's yes, the checker only says what it found.
            actions = [
                a
                if a["action"] in {"leave", "hold", "report"}
                else {**a, "action": "report", "reason": f"Needs {a['action']}"}
                for a in actions
            ]
        resumed = {
            a["thread"]
            for a in actions
            if a["action"] in {"switch", "continue", "return"}
        }
        pausing = {a["thread"] for a in actions if a["action"] == "pause"}
        work_list = []
        for item in listed:
            thread = threads.get(item["thread"], {"runs": []})
            if thread.get("finished"):
                continue
            is_working = item["thread"] in resumed or _is_working(thread, now)
            item = {**item, "status": "Working" if is_working else "Waiting"}
            if item["thread"] in pausing:
                item["paused"] = True
            elif is_working:
                item.pop("paused", None)
            work_list.append(item)
        target = accounts.target()
        return {
            "actions": actions,
            "start_on": target and _result({"id": None}, "start", "", target)["to"],
            "work_list": work_list,
            "notices": _notices(
                accounts,
                actions,
                threads,
                checker,
                listed,
                state.get("reported", []),
                now,
            ),
        }
    except (AttributeError, KeyError, TypeError) as error:
        raise FallbackError(f"Incomplete evidence: {error}") from None


def _profile(entry):
    """Resolve the folder that holds this instance's own sign-in."""
    if "home" not in entry:
        raise FallbackError("The sign-in folder is not recorded")
    if entry["home"] is None:
        return Path.home() / PROFILES[entry["driver"]][1]
    home = Path(entry["home"]).expanduser()
    if not home.is_absolute() or not home.is_dir():
        raise FallbackError("The sign-in folder is unavailable")
    return home.resolve()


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


def _summary(windows, now, earlier):
    """Find the tightest window and when the faster pace would empty it."""
    out = [w for w in windows if w["used_percent"] >= 100]
    low = [w for w in windows if 100 - w["used_percent"] <= SAVE_LEFT]
    ends = []
    for window in windows:
        used, resets_at = (
            window["used_percent"],
            _time(window["resets_at"], optional=True),
        )
        before = next((w for w in earlier if w["window"] == window["window"]), None)
        length = window.pop("length")
        paces = []
        if resets_at and length:
            paces.append((used, (now - (resets_at - length)).total_seconds()))
        if before:
            since = (now - _time(before["read_at"])).total_seconds()
            paces.append((used - before["used_percent"], since))
        pace = max((points / spent for points, spent in paces if spent > 0), default=0)
        if pace > 0 and resets_at and used < 100:
            end = now + timedelta(seconds=(100 - used) / pace)
            ends.extend([end] if end < resets_at else [])
    resets = [w["resets_at"] for w in out or low or windows]
    return {
        "status": "out" if out else "low" if low else "available",
        "left_percent": max(0, 100 - max(w["used_percent"] for w in windows)),
        "resets_at": max(resets) if all(resets) else None,
        "runs_out_at": _iso(min(ends, default=None)),
        "windows": windows,
    }


def _claude_reset(text, zone, now):
    """Read times such as `9am` and `Dec 22, 9:30am`, which omit the year."""
    try:
        zone = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        # Windows may lack the database. The CLI prints this machine's zone.
        zone = None
    local = now.astimezone(zone)
    match = re.fullmatch(
        r"(?:([A-Z][a-z]{2}) (\d{1,2}), )?(\d{1,2})(?::(\d{2}))?(am|pm)", text
    )
    if not match:
        return None
    month, day, hour, minute, half = match.groups()
    try:
        moment = local.replace(
            month=MONTHS.index(month) + 1 if month else local.month,
            day=int(day or local.day),
            hour=int(hour) % 12 + 12 * (half == "pm"),
            minute=int(minute or 0),
            second=0,
            microsecond=0,
        )
        if moment < local and month:
            moment = moment.replace(year=local.year + 1)
        elif moment < local:
            moment += timedelta(days=1)
        if not zone:
            # A fixed offset would miss a clock change before the reset.
            moment = moment.replace(tzinfo=None).astimezone()
        return _iso(moment.astimezone(timezone.utc))
    except ValueError:
        return None


def _claude_limits(entry, now, earlier):
    command = shutil.which("claude")
    if not command:
        raise FallbackError("Claude Code is unavailable")
    # An argument list keeps Git Bash from rewriting /usage into a path and a prompt.
    result = subprocess.run(
        [command, "-p", "/usage", "--output-format", "json"],
        cwd=tempfile.gettempdir(),
        env=_environment(entry),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=TIMEOUT,
        check=False,
    )
    data = json.loads(result.stdout)
    if data["num_turns"] != 0 or data.get("is_error"):
        raise FallbackError("Claude Code did not report usage")
    text = data["result"]
    if "using your subscription" not in text.partition("\n")[0]:
        raise FallbackError("This sign-in has no readable subscription limit")
    windows = [
        {
            "window": name,
            "used_percent": float(used) if "." in used else int(used),
            "resets_at": _claude_reset(resets, zone, now) if resets else None,
            "length": timedelta(hours=5) if name == "session" else timedelta(days=7),
        }
        for name, scope, used, resets, zone in CLAUDE_WINDOW.findall(text)
        if scope in ("", "all models") or scope.lower() in entry["model"].lower()
    ]
    if not windows:
        raise FallbackError("The usage report has no limits")
    return _summary(windows, now, earlier)


def _codex_response(server):
    """Wait for the rate-limit reply without trusting the server to finish."""
    lines = queue.Queue()

    def read():
        for line in server.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    deadline = monotonic() + TIMEOUT
    while True:
        line = lines.get(timeout=max(deadline - monotonic(), 0.001))
        if line is None:
            raise FallbackError("Codex did not report its limits")
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("id") == 2:
            return message["result"]["rateLimits"]


def _codex_limits(entry, now, earlier):
    command = shutil.which("codex")
    if not command:
        raise FallbackError("Codex is unavailable")
    server = subprocess.Popen(
        [command, "app-server"],
        cwd=tempfile.gettempdir(),
        env=_environment(entry),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
    )
    client = {"name": "goblins", "title": "Goblins", "version": "1"}
    try:
        for message in (
            {"id": 1, "method": "initialize", "params": {"clientInfo": client}},
            {"method": "initialized"},
            {"id": 2, "method": "account/rateLimits/read", "params": None},
        ):
            server.stdin.write(json.dumps(message) + "\n")
        server.stdin.flush()
        limits = _codex_response(server)
    finally:
        # Closing the input also ends a server started through a .cmd wrapper.
        server.stdin.close()
        server.kill()
        server.wait(timeout=5)
    windows = [
        {
            "window": f"{window['windowDurationMins']} minutes",
            "used_percent": window["usedPercent"],
            "resets_at": window.get("resetsAt")
            and _iso(datetime.fromtimestamp(window["resetsAt"], timezone.utc)),
            "length": timedelta(minutes=window["windowDurationMins"]),
        }
        for window in (limits.get("primary"), limits.get("secondary"))
        if window
    ]
    if not windows:
        raise FallbackError("Codex did not report its limits")
    reading = _summary(windows, now, earlier)
    if reading["status"] != "out" and (
        limits.get("rateLimitReachedType") or limits.get("spendControlReached")
    ):
        reading.update(status="out", resets_at=None)
    return reading


def read_limits(approved: dict, now: datetime, history: dict | None = None) -> dict:
    """Read each listed account, reporting unknown instead of an uncertain one."""
    readers = {"claude": _claude_limits, "codex": _codex_limits}
    readings, profiles = {}, {}
    entries = _entries(approved)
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
            earlier = (history or {}).get(name, [])
            readings[name] = readers[entry["driver"]](entry, now, earlier)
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


def _remember(history, readings, now):
    """Keep one baseline per window, replaced after an hour or a reset."""
    kept = dict(history)
    for name, reading in readings.items():
        if "windows" not in reading:
            continue
        old = {window["window"]: window for window in history.get(name, [])}
        kept[name] = []
        for window in reading["windows"]:
            before = old.get(window["window"])
            if (
                not before
                or now - _time(before["read_at"]) >= PACE_BASELINE
                or before["used_percent"] > window["used_percent"]
            ):
                before = {
                    "window": window["window"],
                    "used_percent": window["used_percent"],
                    "read_at": _iso(now),
                }
            kept[name].append(before)
    return kept


def _load(path, *, optional=False):
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except FileNotFoundError:
        if optional:
            return {}
        raise FallbackError("Input file not found") from None
    except (OSError, ValueError):
        raise FallbackError("Could not read the JSON input") from None
    if not isinstance(data, dict):
        raise FallbackError("Use one JSON object per file")
    return data


def main(arguments: list[str]) -> None:
    """Print limits for a list, or a plan for a list and thread evidence."""
    try:
        match arguments:
            case ["limits", approved]:
                result = read_limits(_load(approved), datetime.now(timezone.utc))
            case ["limits", approved, readings]:
                now = datetime.now(timezone.utc)
                history = _load(readings, optional=True)
                result = read_limits(_load(approved), now, history)
                target = Path(readings).expanduser()
                kept = json.dumps(_remember(history, result, now), indent=2)
                target.write_text(kept, encoding="utf-8")
            case ["plan", approved, state]:
                result = plan(_load(approved, optional=True), _load(state))
            case _:
                raise FallbackError(
                    "Usage: fallback.py limits LIST [READINGS] | plan LIST STATE"
                )
    except (FallbackError, OSError) as error:
        detail = error if isinstance(error, FallbackError) else "file unavailable"
        sys.exit(f"Fallback check stopped: {detail}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
