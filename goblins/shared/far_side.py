"""The helper on another machine of the owner. line.py sends this text there and starts it.

It says which machine this is, hears what to do, and ends with the connection. `serve` is for the program that runs,
`link` and `close` are for the step `link`. It writes only into the folder of its home, ~/.goblins-shared/home-ID, and
beside it only the ID of this machine.
"""

import base64
import contextlib
import io
import json
import os
import secrets
import shutil
import sys
import threading
import time
import types
import zipfile
from pathlib import Path

PAUSE_SECONDS = 0.05
NO_ANSWER_SECONDS = 30
STEP_WAITS_SECONDS = 60
ROOT = Path.home() / ".goblins-shared"
MACHINE = ROOT / "machine"
waiting_since = None


def say(*values):
    print(json.dumps(values), flush=True)


def hear():
    """A long answer may need minutes on a slow line, so what counts is when its last piece came."""
    global waiting_since
    line = piece = b""
    while not piece.endswith(b"\n"):
        waiting_since = time.monotonic()
        piece = sys.stdin.buffer.read1()
        waiting_since = None
        if not piece:
            sys.exit("the connection has ended")
        line += piece
    return json.loads(line)


def ask(question, *values):
    say(question, *values)
    answer = hear()
    if "unreadable" in answer:
        raise Unreadable(answer["unreadable"])
    return answer["is"]


def end(*values):
    say(*values)
    sys.exit()


def end_without_answers():
    """After a sleep of the home PC nobody tells this machine for hours that the connection is dead."""
    while True:
        time.sleep(1)
        since = waiting_since
        if since is not None and time.monotonic() - since > NO_ANSWER_SECONDS:
            os._exit(1)


threading.Thread(target=end_without_answers, daemon=True).start()
say("machine", MACHINE.read_text(encoding="utf-8") if MACHINE.is_file() else None)
given = hear()
PROGRAM = base64.b64decode(given["program"])
# From memory, because nothing is written here before this helper has the lock.
with zipfile.ZipFile(io.BytesIO(PROGRAM)) as packed:
    for name in ("files", "private", "chat", "folder_way"):
        sys.modules[name] = types.ModuleType(name)
        exec(compile(packed.read(f"{name}.py"), f"{name}.py", "exec"), vars(sys.modules[name]))
from chat import Unreadable  # noqa: E402
from files import Busy, lock, now, read_json, when_free, write_file, write_json  # noqa: E402
from folder_way import FolderWay, waiting_in  # noqa: E402
from private import make_private  # noqa: E402

HOME = ROOT / f"home-{given['home']}"
KEYS, CLOSED, PROJECTS, LINKED = HOME / "keys", HOME / "closed", HOME / "projects.json", HOME / "linked"
GONE = ROOT / f"gone-{given['home']}"
# While this lies here, a step waits for the lock, and the helper that has it ends after its round.
STOP = HOME / "stop"


def linked():
    """Which PC has linked this machine last, or None when no `link` has come to its end."""
    try:
        return read_json(LINKED, None)
    except (OSError, ValueError):
        return None


def projects_there():
    try:
        return read_json(PROJECTS, {})
    except ValueError:
        sys.exit(f"{PROJECTS} cannot be read")


def end_if_other(there):
    if there and there["installation"] != given["installation"]:
        end("other", there["at"])


def put_back(keys):
    """A `close` was killed after it had put these aside."""
    if CLOSED.is_dir():
        KEYS.mkdir(exist_ok=True)
        for key in keys:
            if (CLOSED / key).exists() and not (KEYS / key).exists():
                os.rename(CLOSED / key, KEYS / key)
        with contextlib.suppress(OSError):
            CLOSED.rmdir()


# serve


class Home:
    """The main database, as the folder way sees it from here."""

    def open_keys(self, way):
        return [{"id": key, "name": project} for key, project in ask("keys")]

    def handle(self, key, way, request, body):
        return ask("handle", key, request, body.decode("latin-1"))

    def add_time(self, way, seconds):
        ask("round")


class FarFolderWay(FolderWay):
    def look_at_keys(self):
        """The chats here find the key of their project in this file."""
        super().look_at_keys()
        projects = {key["name"]: key["id"] for key in self.open_keys}
        try:
            is_right = projects == read_json(PROJECTS, None)
        except (OSError, ValueError):
            is_right = False
        if not is_right:
            write_json(PROJECTS, projects)


def end_if_not_linked():
    there = linked()
    if there is None:
        end("gone")
    end_if_other(there)


def serve():
    end_if_not_linked()
    make_private(ROOT)
    # An older helper of the same home may still wait for its last answer.
    with lock(HOME / "lock", NO_ANSWER_SECONDS + 5):
        end_if_not_linked()
        STOP.unlink(missing_ok=True)
        write_file(HOME / "shared.pyz", PROGRAM)
        say("serving")
        put_back([key["id"] for key in Home().open_keys(None)])
        way = FarFolderWay(Home(), KEYS, HOME / "set-aside", time.monotonic, lambda text: ask("report", text))
        while not STOP.exists():
            way.turn()
            time.sleep(PAUSE_SECONDS)


# link


def make_machine():
    """Written once for all homes, and never replaced. What a kill has left of it goes with the next `link`."""
    part = ROOT / f"machine-{given['home']}"
    if not MACHINE.is_file():
        write_file(part, secrets.token_hex(16).encode())
        with contextlib.suppress(FileExistsError):
            os.link(part, MACHINE)
    for left in ROOT.glob(f"{part.name}*"):
        left.unlink()
    return MACHINE.read_text(encoding="utf-8")


def link():
    """From `linked` on nobody gets an answer from an older PC, and only then the rest is laid."""
    ROOT.mkdir(mode=0o700, exist_ok=True)
    make_private(ROOT)
    HOME.mkdir(exist_ok=True)
    with lock(HOME / "lock", STEP_WAITS_SECONDS, STOP.touch):
        say("ready", make_machine(), sys.executable, str(HOME / "shared.pyz"), projects_there())
        projects = hear()
        write_json(LINKED, {"installation": given["installation"], "at": now()})
        write_file(HOME / "shared.pyz", PROGRAM)
        put_back(projects.values())
        for key in projects.values():
            for folder in ("inbox", "answers"):
                (KEYS / key / folder).mkdir(parents=True, exist_ok=True)
        write_json(PROJECTS, projects)
        STOP.unlink(missing_ok=True)
    say("done")


# close


def close():
    """Closes first and looks then, so nothing can be handed in between. Without `keys` it is about the whole home."""
    if not HOME.is_dir():
        if given["keys"] is None:
            leave()
        end("gone")
    end_if_other(linked())
    with lock(HOME / "lock", STEP_WAITS_SECONDS, STOP.touch):
        end_if_other(linked())
        if CLOSED.is_dir():
            put_back(os.listdir(CLOSED))
        put_aside()
        for folder in sorted(CLOSED.iterdir()) if CLOSED.is_dir() else ():
            for request, chat, _ in waiting_in(folder):
                say("waits", folder.name, request, str(chat)[:100])
        say("all")
        if hear() != "remove":
            put_back(os.listdir(CLOSED) if CLOSED.is_dir() else ())
            STOP.unlink(missing_ok=True)
            end("done")
        if given["keys"] is None:
            LINKED.unlink(missing_ok=True)
        else:
            write_json(PROJECTS, {name: key for name, key in projects_there().items() if key not in given["keys"]})
        if CLOSED.is_dir():
            shutil.rmtree(CLOSED)
        STOP.unlink(missing_ok=True)
    if given["keys"] is None:
        if GONE.is_dir():
            shutil.rmtree(GONE)
        when_free(lambda: os.rename(HOME, GONE))
        leave()
    say("done")


def leave():
    """What a kill has left of it goes too. The ID of the machine stays while another home needs it."""
    if GONE.is_dir():
        shutil.rmtree(GONE)
    if not list(ROOT.glob("home-*")):
        for file in ROOT.glob("machine*"):
            file.unlink()
        with contextlib.suppress(OSError):
            ROOT.rmdir()


def put_aside():
    if given["keys"] is None:
        if KEYS.is_dir():
            when_free(lambda: os.rename(KEYS, CLOSED))
        return
    CLOSED.mkdir(exist_ok=True)
    for key in given["keys"]:
        if (KEYS / key).exists():
            when_free(lambda key=key: os.rename(KEYS / key, CLOSED / key))


try:
    {"serve": serve, "link": link, "close": close}[given["do"]]()
except Busy:
    end("busy")
