"""Copies of the main database: made whole, looked at, and put in its place whole or not at all."""

import contextlib
import hashlib
import json
import re
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from chat import FOLDER, LINK
from files import Busy, Refusal, command, is_id, is_name, lock, replace_file, wait_for_drive, write_file
from form import OLD_FORM
from store import LINKS, look_into, open_to_write

ANSWER_SECONDS = 60
# So many of those that the program makes by itself stay, one for each day. With 0 it makes none.
DAILY_KEPT = 7
TIME = "%Y%m%d-%H%M%S-%f"
# What SQLite lays beside a database.
ENDS = ("", "-wal", "-shm", "-journal")
OURS = r"\d{8}-\d{6}-\d{6}Z"
# Of any other name nobody knows whether somebody else is still copying it there.
PART = rf"{OURS}(-daily|-form-1)?\.db\.part({'|'.join(ENDS)})"

# What an entry says of each row there. The second ones came with form 2, and an entry has them only when they are not empty.
WRITTEN = {"versions": (("text", "date", "out_of_use"), ("about", "proof")),
           "tasks": (("title", "state", "handoff", "result"), ("issue", "done_when", "about", "replaced_by"))}


def new_name():
    """The time of Greenwich, and the Z says so: of ours the newest is the one with the last name, also when the clocks
    go back or the PC travels."""
    return f"{datetime.now(timezone.utc):{TIME}}Z"


def time_of(backup):
    """From its name, because a copy may have a new time. One that the owner has named has only that."""
    try:
        return datetime.strptime(backup.name.partition("Z")[0], TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.fromtimestamp(backup.stat().st_mtime, timezone.utc)


def daily_ones(home):
    """The last one at the end. What the owner has named never counts as one, whatever its end."""
    return sorted(file for file in home.backups.glob("*.db") if re.fullmatch(rf"{OURS}-daily\.db", file.name))


def remove_old_daily_ones(home, made):
    """When the clock was set back, the one just made may be the first of all. One that another program still reads goes
    the next day."""
    for old in [one for one in daily_ones(home) if one.name != made][:1 - DAILY_KEPT]:
        with contextlib.suppress(OSError):
            old.unlink()


def save(store, home, name):
    """It gets its name only when it is whole, because a damaged page goes along into every copy."""
    def not_kept(error):
        newest = home.newest_backup()
        older = (f"The older ones are all still there, and with the program stopped this brings the newest one back:\n"
                 f"{command('restore', newest)}" if newest else "There is no older one.")
        return f"the database is damaged, so this backup was not kept. {older}"

    home.backups.mkdir(exist_ok=True)
    clear_parts(home.backups)
    part = home.backups / f"{name}.part"
    try:
        with refuse_damaged(not_kept):
            store.back_up(part)
            # Some versions of SQLite look at a search table by writing to it.
            with contextlib.closing(open_to_write(part)) as copy:
                check_whole(copy)
        replace_file(part, home.backups / name)
    finally:
        clear_parts(home.backups)
    return home.backups / name


def clear_parts(backups):
    """Also what a killed one has left. One that another program still reads goes with the next backup."""
    for left in backups.iterdir():
        if re.fullmatch(PART, left.name):
            with contextlib.suppress(OSError):
                left.unlink()


def check_whole(database):
    found = database.execute("PRAGMA integrity_check").fetchone()[0]
    if found != "ok":
        raise sqlite3.DatabaseError(found)
    check_entries(database)


def check_entries(database):
    """SQLite looks only at the form of its pages. What a chat has written stands in an entry too, and each entry has the
    checksum of all before it. Everything is read as bytes, because damaged ones may be no text any more.

    A database of form 1 counts as one in which everything that came later is empty."""
    is_old = database.execute("PRAGMA user_version").fetchone()[0] == OLD_FORM
    said, subjects, links = {"versions": {}, "tasks": {}}, set(), set()
    project = None
    for name, number, right, content in database.execute(
            "SELECT CAST(project AS BLOB), number, CAST(checksum AS BLOB), CAST(content AS BLOB) FROM entries"
            " ORDER BY project, number"):
        if name != project:
            project, last, previous = name, 0, digest(name)
        if number != last + 1 or right != digest(previous + content):
            raise sqlite3.DatabaseError("an entry does not match its checksum")
        last, previous = number, right
        for field, value in json.loads(content)["fields"].items():
            if field == "project":
                continue
            table, key = ("tasks", value["id"]) if field.startswith("task:") else ("versions", value["version"])
            first, later = WRITTEN[table]
            said[table][key] = [*(value.get(column) for column in first), *(value.get(column, "") for column in later)]
            subjects |= {(name, subject.encode()) for subject in value.get("about", "").split(", ") if subject}
            if table == "versions":
                links |= {tuple(map(str.encode, (key, kind, *link)))
                          for kind, shown in LINKS.items() for link in value.get(shown, {}).items()}

    def rows(table, *columns):
        """Each value as bytes."""
        return database.execute(f"SELECT {', '.join(f'CAST({column} AS BLOB)' for column in columns)} FROM {table}")

    for table, (first, later) in WRITTEN.items():
        there = {row[0]: [*row[1:], *([b""] * len(later) if is_old else [])]
                 for row in rows(table, "id", *first, *(() if is_old else later))}
        if there != {key.encode(): [None if value is None else value.encode() for value in row] for key, row in said[table].items()}:
            raise sqlite3.DatabaseError(f"what stands in {table} is not what its entries say")
    if not is_old and (set(map(tuple, rows("subjects", "project", "name"))) != subjects
                       or set(map(tuple, rows("links", "version", "kind", "target", "target_version"))) != links):
        raise sqlite3.DatabaseError("what stands in subjects or links is not what the entries say")


def digest(content):
    return hashlib.sha256(content).hexdigest().encode()


@contextlib.contextmanager
def refuse_damaged(reason):
    """A full disk or a lock is no damage, so that stays the error it is."""
    try:
        yield
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as error:
        raise Refusal(reason(error)) from error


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
        raise Refusal(f"the backup failed: {why_it_failed(home, name)}")
    return home.backups / name


def why_it_failed(home, name):
    """As the program has reported it. A command stands there on lines of its own, and each report begins with its
    time."""
    with contextlib.suppress(OSError):
        report = (home.data / "report.log").read_text(encoding="utf-8")
        if said := re.search(rf"backup {name} failed: (.*?)\n(?:\d{{4}}-\d\d-\d\d |\Z)", report, re.DOTALL):
            return said[1]
    return "the window of the program says why"


def files_of(database):
    """The database first: the others mean nothing without it, but a new one beside an old log would be wrong."""
    return [file for file in (Path(f"{database}{end}") for end in ENDS) if file.exists()]


def remove_database(path):
    for file in files_of(path):
        file.unlink()


def copy_whole(backup, target):
    with refuse_damaged(lambda error: f"{backup} is not a whole database: {error}"), contextlib.closing(
            look_into(backup)) as source, contextlib.closing(open_to_write(target)) as copy:
        source.backup(copy)
        check_whole(copy)
        refuse_changed(backup, copy)


def refuse_changed(backup, copy):
    """The IDs and names in it become paths, here and on the second machine. A trigger could change them after this."""
    def column(sql):
        return [value for value, in copy.execute(sql)]

    ways = [way for way in column("SELECT way FROM keys") if way != FOLDER]
    notes = dict(copy.execute("SELECT name, value FROM notes").fetchall())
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
