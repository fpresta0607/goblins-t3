"""The way in for chats on this PC: a request is a file in an inbox folder, its answer a file next to it."""

import json
import os
import re
import secrets
import time

from chat import FOLDER, MAX_REQUEST_BYTES, QUESTIONS, Unreadable, refused
from files import quoted, read_json

BLOCKED_SECONDS = 60
ROUND_SECONDS = 1
LOOK_SECONDS = 1
LONGEST_ROUND_SECONDS = 5
ANSWER_SECONDS = 3600
FILE_NAME = re.compile(r"([0-9a-f]{32})\.\d{1,9}\.json")


class FolderWay:
    def __init__(self, store, keys_folder, set_aside_folder, clock, report):
        self.store = store
        self.keys_folder = keys_folder
        self.set_aside_folder = set_aside_folder
        self.clock = clock
        self.report = report
        self.blocked_since = {}
        self.answered = set()
        self.last_round = None
        self.last_cleaning = None
        self.look_at_keys()

    def look_at_keys(self):
        """Only the steps make the folder of a key. When it is not there, this project was closed on this machine."""
        self.last_look = self.clock()
        self.open_keys = self.store.open_keys(FOLDER)
        self.names = {key["id"]: key["name"] for key in self.open_keys}
        self.unusable = {}
        for key in self.open_keys:
            try:
                for name in ("inbox", "answers"):
                    (self.keys_folder / key["id"] / name).mkdir(exist_ok=True)
            except OSError as error:
                self.unusable[self.keys_folder / key["id"]] = error

    def turn(self):
        """Handle everything that lies in the inbox folders now. This is one round, and only rounds move the time."""
        started = self.clock()
        if started - self.last_look >= LOOK_SECONDS:
            self.look_at_keys()
        self.still_blocked = {}
        for folder, error in self.unusable.items():
            self._note_blocked(folder, error, started)
        waiting = self._waiting(started)
        self.answered &= set(waiting)
        for path in waiting:
            try:
                self._take(path)
            except FileNotFoundError:
                continue
            except OSError as error:
                self._note_blocked(path, error, started)
        self.blocked_since = self.still_blocked
        if all(started - since >= BLOCKED_SECONDS for since in self.blocked_since.values()):
            self._count_round(started)

    def _note_blocked(self, path, error, started):
        """A file, or the whole folder of a key, that is tried again."""
        if path not in self.blocked_since | self.still_blocked:
            what, key = ("the folder", path) if path.parent == self.keys_folder else ("a request", path.parents[1])
            self.report(f"{what} of {self.names[key.name]} is blocked and is tried again: {error}")
        self.still_blocked[path] = self.blocked_since.get(path, started)

    def _waiting(self, started):
        files = []
        for folder in (self.keys_folder / key["id"] for key in self.open_keys):
            inbox = folder / "inbox"
            try:
                files += [(file.stat().st_mtime_ns, file.name, inbox / file.name)
                          for file in (os.scandir(inbox) if inbox.is_dir() else ()) if not file.name.endswith(".part")]
            except OSError as error:
                self._note_blocked(folder, error, started)
        return [path for _, _, path in sorted(files)]

    def _take(self, path):
        if path not in self.answered:
            key = path.parent.parent
            name = FILE_NAME.fullmatch(path.name)
            with open(path, "rb") as file:
                body = file.read(MAX_REQUEST_BYTES + 1)
            try:
                if name is None:
                    raise Unreadable("the file name is no request")
                answer = self.store.handle(key.name, FOLDER, name[1], body)
            except Unreadable as error:
                if name:
                    self._write_answer(key, path.name, refused(f"this is no request: {error}"))
                self.set_aside_folder.mkdir(exist_ok=True)
                os.replace(path, self.set_aside_folder / f"{secrets.token_hex(8)}-{path.name}")
                self.report(f"{quoted(path.name)} is no request and was set aside: {error}")
                return
            self._write_answer(key, path.name, answer)
            self.answered.add(path)
        path.unlink()
        self.answered.discard(path)

    def _write_answer(self, key, name, answer):
        part = key / "answers" / f"{name}.part"
        part.write_text(json.dumps(answer), encoding="utf-8")
        os.replace(part, key / "answers" / name)

    def _count_round(self, started):
        if self.last_round is None:
            self.last_round = started
        elif started - self.last_round >= ROUND_SECONDS:
            self.store.add_time(FOLDER, min(LONGEST_ROUND_SECONDS, started - self.last_round))
            self.last_round = started
        if self.last_cleaning is None or started - self.last_cleaning >= ANSWER_SECONDS:
            self._remove_old_answers()
            self.last_cleaning = started

    def _remove_old_answers(self):
        """A chat that still wants one of them hands its request in again and gets the saved answer."""
        for file in (file for key in self.open_keys for file in (self.keys_folder / key["id"]).glob("answers/*")):
            try:
                if time.time() - file.stat().st_mtime > ANSWER_SECONDS:
                    file.unlink()
            except OSError:
                continue


def waiting_in(folder):
    """What lies in the folder of a key and may not count yet: its ID, its chat, and the words of its command if it was
    not handed in."""
    handed_in = set()
    for file in sorted(folder.glob("inbox/*.json")):
        name, request = FILE_NAME.fullmatch(file.name), request_in(file)
        if name and name[1] not in handed_in and request.get("op") not in QUESTIONS:
            handed_in.add(name[1])
            yield name[1], request.get("chat"), None
    for file in sorted(folder.glob("chats/*/open/*.json")):
        saved = request_in(file)
        if file.stem not in handed_in and isinstance(saved.get("request"), dict):
            yield file.stem, saved["request"].get("chat"), saved.get("words") or {}


def request_in(file):
    """Empty when it is none: anybody can lay a file there."""
    try:
        request = read_json(file, {})
    except (OSError, ValueError, RecursionError):
        request = {}
    return request if isinstance(request, dict) else {}
