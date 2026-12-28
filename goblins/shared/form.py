"""The change of a database from form 1 to form 2."""

import contextlib
import sqlite3

from store import DATABASE_FORM, Store, connect, look_into, new_id

OLD_FORM = 1
NEW_COLUMNS = (
    "ALTER TABLE tasks ADD COLUMN issue TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN done_when TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE tasks ADD COLUMN replaced_by TEXT NOT NULL DEFAULT ''",
    "CREATE UNIQUE INDEX one_open_task_for_an_issue ON tasks(project, issue) WHERE state='open' AND issue!=''",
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
        connection.execute("BEGIN IMMEDIATE")
        for statement in NEW_COLUMNS:
            connection.execute(statement)
        # A chat may know this form already, when somebody went back to the older one since. It starts again then, as
        # after a restore.
        connection.execute("INSERT INTO notes VALUES('restored', ?)", (new_id(),))
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.DatabaseError("something in it names what is not there")
        connection.execute(f"PRAGMA user_version={DATABASE_FORM}")
        connection.execute("COMMIT")
