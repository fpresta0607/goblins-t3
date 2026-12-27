"""Ends the program that loads this at once at the step whose number stands in KILL_AT, or fills its disk. With IS_FULL
the disk is full from that step on, where removing still works, and the program goes on.
The helper on another machine is ended in the same way, see shared_other_machine.py.

A step is each writing statement, each commit before and after, and each file that is written, moved or removed.
The names go to the file STEPS.
"""

import os
import shutil
import sqlite3
import sys
import threading
from pathlib import Path

LAST = int(os.environ.get("KILL_AT", 0))
READING = ("SELECT", "PRAGMA", "CREATE", "EXPLAIN")
lock = threading.Lock()
count = 0


def step(name):
    global count
    if name != "before remove" and Path(os.environ.get("FULL", os.devnull)).is_file():
        raise sqlite3.OperationalError("database or disk is full") if "BEGIN" in name else OSError(28, "No space left")
    if not LAST:
        return
    with lock:
        count += 1
        with open(os.environ["STEPS"], "a", encoding="utf-8") as file:
            file.write(f"{count} {name}\n")
        if "IS_FULL" in os.environ:
            if count >= LAST and "remove" not in name:
                raise OSError(28, "No space left")
        elif count == LAST:
            os._exit(9)


def around(name, work, *arguments, **options):
    step("before " + name)
    result = work(*arguments, **options)
    step("after " + name)
    return result


def around_change(is_change, name, work, *arguments, **options):
    """While the program waits it does again and again what changes nothing. As steps these would move the numbers of all
    others with the time."""
    return around(name, work, *arguments, **options) if is_change else work(*arguments, **options)


class Input:
    """What the helper hears: a step before and after each answer, which may come in pieces."""

    def __init__(self, file):
        self.file = file
        self.buffer = self
        self.is_new = True

    def readline(self):
        return around("answer", self.file.readline)

    def read1(self):
        if self.is_new:
            step("before answer")
        piece = self.file.buffer.read1()
        self.is_new = piece.endswith(b"\n")
        if self.is_new:
            step("after answer")
        return piece


class Connection(sqlite3.Connection):
    def execute(self, sql, *values):
        if sql.lstrip().upper().startswith(READING):
            return super().execute(sql, *values)
        if sql == "COMMIT":
            return around(sql, super().execute, sql, *values)
        step("before " + " ".join(sql.split()[:3]))
        return super().execute(sql, *values)

    def backup(self, target, **options):
        def progress(status, remaining, total):
            step(f"in backup, {remaining} pages left")

        step("before backup")
        super().backup(target, pages=1, progress=progress, **options)
        step("after backup")


def patch():
    connect = sqlite3.connect
    sqlite3.connect = lambda *arguments, **options: connect(*arguments, factory=Connection, **options)
    replace, copy, unlink, write_text = os.replace, shutil.copy2, Path.unlink, Path.write_text
    sync, mkdir = os.fsync, os.mkdir
    os.fsync = lambda file: around("sync", sync, file)
    if sys.platform == "darwin":
        import fcntl
        ask = fcntl.fcntl
        fcntl.fcntl = lambda file, wish, *more: around_change(
            wish == fcntl.F_FULLFSYNC, "sync", ask, file, wish, *more)
    os.mkdir = lambda folder, *arguments, **options: around_change(
        not os.path.isdir(folder), "mkdir", mkdir, folder, *arguments, **options)
    shutil.copy2 = lambda source, target: around("copy", copy, source, target)
    os.replace = lambda source, target: around("move", replace, source, target)
    Path.unlink = lambda self, **options: around_change(os.path.lexists(self), "remove", unlink, self, **options)
    Path.write_text = lambda self, *arguments, **options: around("write", write_text, self, *arguments, **options)
