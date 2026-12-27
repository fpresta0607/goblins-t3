"""Copies of the main database: made whole, looked at, and put in its place whole or not at all."""

import contextlib
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from chat import FOLDER, LINK
from files import Busy, Refusal, is_id, is_name, lock, replace_file, wait_for_drive, write_file
from store import look_into, open_to_write

ANSWER_SECONDS = 60


def new_name():
    """The time of Greenwich, and the Z says so: the newest backup is the one with the last name, also when the clocks
    go back or the PC travels."""
    return f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}Z"


def save(store, backups, name):
    backups.mkdir(exist_ok=True)
    part = backups / f"{name}.part"
    part.unlink(missing_ok=True)
    store.back_up(part)
    replace_file(part, backups / name)
    return backups / name


def ask_running_program(home):
    """No second program may open the database, so the one that runs makes the backup."""
    name = f"{new_name()}.db"
    write_file(home.backup_wanted, name.encode())
    give_up = time.monotonic() + ANSWER_SECONDS
    while home.backup_wanted.exists():
        if time.monotonic() > give_up:
            home.backup_wanted.unlink(missing_ok=True)
            raise Refusal("the program did not make the backup within a minute")
        with contextlib.suppress(Busy), lock(home.data / "lock", 0):
            if home.backup_wanted.exists():
                home.backup_wanted.unlink()
                raise Refusal("another step was at work, and it has ended now. Give the same command again.")
        time.sleep(0.05)
    if not (home.backups / name).is_file():
        raise Refusal("the backup failed, and the window of the program says why")
    return home.backups / name


def files_of(database):
    """The database first: the others mean nothing without it, but a new one beside an old log would be wrong."""
    return [file for file in (Path(f"{database}{end}") for end in ("", "-wal", "-shm", "-journal")) if file.exists()]


def remove_database(path):
    for file in files_of(path):
        file.unlink()


def copy_whole(backup, target):
    try:
        with contextlib.closing(look_into(backup)) as source, contextlib.closing(open_to_write(target)) as copy:
            source.backup(copy)
            is_whole = copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        is_whole = False
    if not is_whole:
        raise Refusal(f"{backup} is not a whole database")


def refuse_changed(backup, copy):
    """The IDs and names in it become paths, here and on the second machine. A trigger could change them after this."""
    def column(sql):
        return [value for value, in copy.connection.execute(sql)]

    ways = [way for way in column("SELECT way FROM keys") if way != FOLDER]
    notes = dict(copy.connection.execute("SELECT name, value FROM notes").fetchall())
    ids = [notes.get("home"), notes.get("installation"), *column("SELECT id FROM keys"),
           *(way.removeprefix(LINK) for way in ways)]
    names = column("SELECT name FROM projects UNION ALL SELECT machine FROM keys")
    if not (all(map(is_id, ids)) and all(map(is_name, names))) or (
            column("SELECT name FROM sqlite_master WHERE type IN ('trigger', 'view')")):
        raise Refusal(f"{backup} was changed: it holds something that this program never writes. Nothing was brought "
                      f"back, so take another backup")


def keep_replaced(home):
    """Gives back the folder with the files of the present database, or None when there is none."""
    if not home.main.exists():
        return None
    kept = home.data / "replaced" / new_name()
    kept.mkdir(parents=True)
    for file in files_of(home.main):
        copy = shutil.copy2(file, kept)
        with open(copy, "rb+") as copied:
            wait_for_drive(copied.fileno())
    return kept


def how_much_newer(main, backup):
    """What the present database holds and the backup does not, as sentences. `backup` is open already.

    Each entry has the checksum of all before it, so from where the two part no entry of one is in the other."""
    if not main.exists():
        return []
    try:
        with contextlib.closing(look_into(main)) as present:
            projects = present.execute("SELECT id, name FROM projects ORDER BY rowid").fetchall()
            entries = present.execute("SELECT project, checksum FROM entries").fetchall()
    except sqlite3.Error:
        return ["The database that was here cannot be read, so nobody can say how much newer it is."]
    there = {project["id"] for project in backup.projects()}
    known = backup.checksums()
    said = []
    for project, name in projects:
        newer = sum(entry["project"] == project and entry["checksum"] not in known for entry in entries)
        if project not in there:
            said.append(f"The project {name} is not in this backup at all.")
        elif newer:
            said.append(f"Entries of {name} that this backup does not hold: {newer}")
    return said


def machines_in(main):
    """What the present database knows of the linked machines, for a home without good settings."""
    machines = {}
    with contextlib.suppress(sqlite3.Error), contextlib.closing(look_into(main)) as present:
        for key in present.execute("SELECT k.machine, k.way, p.name FROM keys k JOIN projects p ON p.id=k.project"
                                   " WHERE k.way!=? AND NOT k.taken_back", (FOLDER,)):
            machine = machines.setdefault(key["machine"], {
                "id": key["way"].removeprefix(LINK), "ssh": None, "keys": []})
            machine["keys"].append(key["name"])
    return machines


def put_in_place(prepared, main):
    """With SQLite's own backup, whole or not at all, or as a file when the present database is too damaged for that."""
    with contextlib.closing(open_to_write(prepared)) as source:
        source.execute("PRAGMA journal_mode=DELETE")
        if main.exists() and overwrite(main, source):
            return
    remove_database(main)
    replace_file(prepared, main)


def overwrite(main, source):
    try:
        with contextlib.closing(open_to_write(main)) as target:
            source.backup(target)
        return True
    except sqlite3.DatabaseError:
        return False
