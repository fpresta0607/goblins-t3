"""The released 0.9.0, whose database has form 1, and a home that was filled with it."""

import contextlib
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest
import zipfile

from shared_world import SHARED, World

RELEASE = "v0.9.0"


def unpack(folder):
    """The program of that release, as it stands in the history."""
    done = subprocess.run(["git", "-C", str(SHARED.parents[1]), "archive", "--format=zip", f"{RELEASE}:goblins/shared"],
                          capture_output=True, check=False)
    if done.returncode:
        raise unittest.SkipTest(f"the release {RELEASE} is not in this copy of the repository")
    zipfile.ZipFile(io.BytesIO(done.stdout)).extractall(folder)
    return folder


def rows(path):
    """Each table with its columns and all of its rows, in their order, and the number of the form."""
    with contextlib.closing(sqlite3.connect(path)) as database:
        names = [name for name, in database.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        tables = {}
        for name in names:
            found = database.execute(f"SELECT * FROM {name}")
            tables[name] = [column[0] for column in found.description], found.fetchall()
        return database.execute("PRAGMA user_version").fetchone()[0], tables


def tables_of(path):
    """What SQLite says about each table and index. After a change it only sets the names in quotes."""
    with contextlib.closing(sqlite3.connect(path)) as database:
        return {name: sql and re.sub(r'[\s"]+', "", sql) for name, sql in database.execute("SELECT name, sql FROM sqlite_master")}


# Runs with the released program alone, because the new one has parts with the same names.
FILL = """
import json, secrets, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from store import Store
owner, member, rules, said = sys.argv[3], sys.argv[4], [], {}
with Store(Path(sys.argv[2])) as store:
    def do(op, key=member, **fields):
        request = secrets.token_hex(16)
        body = {"form": 1, "request": request, "chat": "chat-1", "op": op, **fields}
        answer = store.handle(key, "folder", request, json.dumps(body).encode())
        assert answer["state"] == "saved", answer
        return answer
    def fact(text):
        return do("add_fact", text=text, rules=rules)
    rules = [do("add_rule", owner, text="Say it short")["version"]]
    said["pier"] = fact("The pier is red")["item"]
    fact("Mu\\u0308ller has the key of the gate")
    ferry = fact("The ferry leaves at seven")
    do("change_fact", item=ferry["item"], version=ferry["version"], text="The ferry leaves at eight", rules=rules)
    crane = fact("The crane is broken")
    do("retire_fact", item=crane["item"], version=crane["version"], reason="it was sold", rules=rules)
    tasks = [do("add_task", title=title, rules=rules)["task"] for title in ("Paint the lighthouse", "Sweep the hall")]
    claims = [do("claim", task=task, rules=rules)["claim"] for task in tasks]
    do("release", claim=claims[0], handoff="the left half is dry")
    do("finish", claim=claims[1], result="no dust any more", rules=rules)
    do("claim", task=tasks[0], rules=rules)
    said["lighthouse"] = tasks[0]
print(json.dumps(said))
"""


class OldHome(World):
    """A home of the released program with something of each kind in it. From then on `program` is the new one."""

    def __init__(self):
        super().__init__()
        self.old_program = unpack(self.folder / "released")
        self.program = self.old_program
        self.add_project("harbor")
        keys = dict(self.key_files("harbor"))
        done = subprocess.run([sys.executable, "-B", "-c", FILL, str(self.old_program), str(self.main), keys["owner"], keys["member"]],
                              capture_output=True, encoding="utf-8", check=False)
        if done.returncode:
            raise RuntimeError(done.stderr)
        self.said = json.loads(done.stdout)
        self.program = SHARED

    def say(self, *words, chat="chat-1", **variables):
        """A command of a chat, and all of its answers."""
        done = self.step(*words, "--project", "harbor", is_checked=False, T3CODE_THREAD_ID=chat, **variables)
        if "Traceback" in done.stderr:
            raise RuntimeError(done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def copy(self):
        """The same home once more, in a world of its own."""
        world = World()
        shutil.copytree(self.root, world.root)
        return world

    @property
    def main(self):
        return self.data / "main.db"
