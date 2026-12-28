"""The change of a database from form 1 to form 2."""

import contextlib
import sqlite3

from search import Search
from store import DATABASE_FORM, Store, connect, look_into

OLD_FORM = 1
# Adding a column writes no row anew. Only `texts` is copied, because SQLite changes no CHECK of a table that is there.
NEW_TABLES = (
    "ALTER TABLE versions ADD COLUMN about TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE versions ADD COLUMN proof TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN issue TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN done_when TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN about TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN replaced_by TEXT NOT NULL DEFAULT ''",
    """CREATE TABLE new_texts(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
    kind TEXT NOT NULL CHECK(kind IN ('fact', 'rule', 'decision')),
    version TEXT NOT NULL REFERENCES versions DEFERRABLE INITIALLY DEFERRED)""",
    "INSERT INTO new_texts SELECT * FROM texts ORDER BY rowid",
    "DROP TABLE texts",
    "ALTER TABLE new_texts RENAME TO texts",
    "CREATE UNIQUE INDEX one_open_task_for_an_issue ON tasks(project, issue) WHERE state='open' AND issue!=''",
    "CREATE TABLE subjects(project TEXT NOT NULL REFERENCES projects, name TEXT NOT NULL, PRIMARY KEY(project, name))",
    """CREATE TABLE links(
    version TEXT NOT NULL REFERENCES versions, kind TEXT NOT NULL CHECK(kind IN ('because of', 'replaced by')),
    target TEXT NOT NULL REFERENCES texts, target_version TEXT NOT NULL REFERENCES versions,
    PRIMARY KEY(version, kind, target))""",
    "CREATE INDEX links_to ON links(target)",
    "CREATE VIRTUAL TABLE waiting USING fts5(text, item UNINDEXED, project UNINDEXED, tokenize='porter unicode61')",
)


class OldStore(Store):
    """A database of form 1, only for what both forms have alike: its copy, its keys and the requests that it knows."""

    def __init__(self, path):
        self.connection = connect(path)


def is_old(path):
    with contextlib.closing(look_into(path)) as database:
        return database.execute("PRAGMA user_version").fetchone()[0] == OLD_FORM


def change(path):
    """All of it in one transaction with the new number, so a kill at any moment leaves the old form whole."""
    with contextlib.closing(connect(path)) as connection:
        # Otherwise the versions would hold on to the table that goes. Inside a transaction SQLite ignores this.
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("BEGIN IMMEDIATE")
        for statement in NEW_TABLES:
            connection.execute(statement)
        search = Search(connection)
        for task in connection.execute("SELECT * FROM tasks WHERE state='open' ORDER BY rowid").fetchall():
            search.add_waiting(task["project"], task["id"], task["title"], task["done_when"])
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.DatabaseError("something in it names what is not there")
        connection.execute(f"PRAGMA user_version={DATABASE_FORM}")
        connection.execute("COMMIT")
