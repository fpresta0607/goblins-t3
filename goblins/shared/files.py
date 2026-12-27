"""Files that several programs use at the same time: one writer behind a lock, and every file whole or not at all."""

import argparse
import contextlib
import errno
import json
import os
import re
import shlex
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

BLOCKED_SECONDS = 5
# A name of a project or a machine becomes a file name, and these Windows keeps for itself.
KEPT_BY_WINDOWS = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}

if os.name == "nt":
    import msvcrt

    def lock_file(file):
        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    def lock_file(file):
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Refusal(Exception):
    """This step cannot be done, and the text says why."""


class Busy(Exception):
    """Another program holds the lock."""


@contextlib.contextmanager
def lock(path, seconds, while_waiting=lambda: None):
    """The system frees this lock when the program ends or dies."""
    give_up = time.monotonic() + seconds
    while (file := try_to_lock(path)) is None:
        if time.monotonic() > give_up:
            raise Busy
        while_waiting()
        time.sleep(0.05)
    try:
        yield
    finally:
        os.close(file)


def try_to_lock(path, when_missing=os.O_CREAT):
    file = os.open(path, os.O_RDWR | when_missing, 0o600)
    with contextlib.suppress(OSError):
        lock_file(file)
        # Whoever held it before may have removed the file, and then this lock keeps nobody out.
        if os.path.samestat(os.fstat(file), os.stat(path)):
            return file
    os.close(file)
    return None


def when_free(step):
    """Windows deletes and replaces no file that another program reads, such as a virus scanner or a backup."""
    give_up = time.monotonic() + BLOCKED_SECONDS
    while True:
        try:
            return step()
        except PermissionError:
            if os.name != "nt" or time.monotonic() > give_up:
                raise
            time.sleep(0.02)


def wait_for_drive(handle):
    """Until this open file or folder is really stored. On a Mac `fsync` comes back while it still lies in the memory of
    the drive, and a power loss takes it away."""
    if sys.platform == "darwin":
        try:
            fcntl.fcntl(handle, fcntl.F_FULLFSYNC)
            return
        except OSError as error:
            # A drive that does not know this, such as one in the network, says so. After a real error
            # the usual question would only hide it.
            if error.errno == errno.EIO:
                raise
    os.fsync(handle)


def flush_drive(file):
    """Apple's own SQLite may leave a commit in the memory of the drive. What waits there goes to the disk together, so
    one small file of our own is enough. The database itself is not opened for that: closing it would end the locks
    that SQLite has on it in this program."""
    if sys.platform == "darwin":
        with open(file, "wb", 0) as written:
            written.write(b"x")
            wait_for_drive(written.fileno())


def replace_file(part, path):
    """In one step, and it stays there after a power loss."""
    when_free(lambda: os.replace(part, path))
    store_names(path.parent)


def store_names(path):
    """Except on Windows a new name is something that the folder has to store, and where a folder cannot be told to,
    nobody can do more."""
    if os.name != "nt":
        folder = os.open(path, os.O_RDONLY)
        try:
            with contextlib.suppress(OSError):
                wait_for_drive(folder)
        finally:
            os.close(folder)


def write_file(path, content):
    """Written and read again beside its place, and then put there in one step. It never makes the folder around it."""
    part = path.with_name(path.name + ".part")
    handle = when_free(lambda: os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600))
    with open(handle, "wb") as file:
        file.write(content)
        file.flush()
        wait_for_drive(file.fileno())
    if part.read_bytes() != content:
        raise OSError(f"{part} does not hold what was written")
    replace_file(part, path)


def write_json(path, content):
    write_file(path, json.dumps(content).encode())


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def now():
    """Every time that is saved is one of Greenwich."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_time(saved=None):
    """Every time that is printed is one of the machine where the command runs, so nobody takes a wrong day from it."""
    return f"{datetime.fromisoformat(saved or now()).astimezone():%Y-%m-%d %H:%M:%S %z}"


def this_python():
    """The one that runs now. The one of Goblins without its number, so a later version of it breaks nothing."""
    of_goblins = Path.home() / ".goblins-python" / "bin" / "python3"
    is_that_one = of_goblins.exists() and os.path.samefile(of_goblins, sys.executable)
    return str(of_goblins) if is_that_one else sys.executable


def command(*arguments, program=None, python=None):
    """Ready to paste, and without `program` for the one that runs. On Windows one line with / works in cmd, PowerShell
    and Git Bash. With a space in a path PowerShell needs its own, with a sign in front of a program in quotes."""
    words = [Path(python or this_python()), program or Path(__file__).resolve().parent, *arguments]
    words = [word.as_posix() if isinstance(word, Path) else word for word in words]
    if os.name != "nt":
        return shlex.join(words)
    if all(re.fullmatch(r"[\w.:/~-]+", word) for word in words):
        return " ".join(words)
    in_cmd = " ".join(word if re.fullmatch(r"[\w.:/~-]+", word) else f'"{word}"' for word in words)
    in_powershell = " ".join("'" + word.replace("'", "''") + "'" for word in words)
    return f"{in_cmd}\nor in PowerShell:\n& {in_powershell}"


def is_id(text):
    return isinstance(text, str) and re.fullmatch("[0-9a-f]{32}", text) is not None


def without_ids(text):
    """The ID of a key opens a project, and it stands in the path of every file that belongs to it."""
    return re.sub("[0-9a-f]{32}", "<ID>", str(text))


def quoted(written):
    """What a chat has written, in one line, so nothing in it looks like a line of ours. JSON leaves some line breaks
    as they are, and signs that steer the window."""
    return "".join(sign if sign.isprintable() else ascii(sign)[1:-1]
                   for sign in json.dumps(written, ensure_ascii=False))


def hide_ids_in_errors():
    """Also in those that nobody expected."""
    sys.excepthook = lambda *error: print(without_ids("".join(traceback.format_exception(*error))), file=sys.stderr)


def is_name(text):
    """Of a project or a machine."""
    return (isinstance(text, str) and re.fullmatch("[a-z0-9][a-z0-9-]{0,39}", text) is not None
            and text not in KEPT_BY_WINDOWS)


def plain_name(text):
    """For the command line."""
    if not is_name(text):
        raise argparse.ArgumentTypeError(
            f"{text!r} is no name: use a to z, 0 to 9 and hyphens, at most 40, and none of Windows, such as con")
    return text


def a_folder(text):
    """For the command line. Not every shell on Windows knows what ~ is."""
    folder = os.path.abspath(os.path.expanduser(text))
    if not os.path.isdir(folder):
        raise argparse.ArgumentTypeError(f"there is no folder {folder}")
    return folder
