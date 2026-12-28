"""An invented world: the real program with a database and a home folder of its own, and chats that use it."""

import contextlib
import ctypes
import json
import os
import secrets
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SHARED = next(program for folder in Path(__file__).resolve().parents if (program := folder / "goblins/shared").is_dir())
sys.path.insert(0, str(SHARED))

from chat import Chat  # noqa: E402

# On Windows the Python of a virtual environment only starts the real one. To kill or freeze the program itself,
# the real one is started directly, in the way multiprocessing does it.
PYTHON = getattr(sys, "_base_executable", sys.executable) if os.name == "nt" else sys.executable
RUN = Path(__file__).with_name("shared_run.py")
OTHER_MACHINE = Path(__file__).with_name("shared_other_machine.py")
PYTHON_VARIABLES = {"__PYVENV_LAUNCHER__": sys.executable} if PYTHON != sys.executable else {}
# Takes the place of `launchctl` and knows no program. The real one would end the program of whoever runs the tests on
# their Mac, because it has the same name there. `Mac` in shared_launchd.py brings one that can do something.
NO_LAUNCHCTL = [sys.executable, "-I", "-c", "raise SystemExit(1)"]


def words_for(line):
    """The words of a printed command after its Python, whose path may hold a space, and the program file."""
    return (line.split() if os.name == "nt" else shlex.split(line))[2:]


def filled(line):
    """A printed answer with what it leaves out, because that stands there already or is empty. So a test can ask for each
    part by its name, as in an answer of the home. What a line really holds is tested in test_shared_short.py."""
    answer = json.loads(line)
    if answer["state"] == "saved" and "current" in answer:
        kind, item = answer["current"].get("kind", "task"), answer.get("item") or answer["task"]
        beside = {name: answer[name] for name in ("version", "claim") if name in answer and (name, answer["op"]) not in (
            ("claim", "release"), ("claim", "finish"), ("claim", "end_claim"))}
        answer["current"] = {f"{kind}:{item}": {**beside, **answer["current"]}}
    for version in answer.get("history", ()):
        version |= {name: answer[name] for name in ("id", "kind")}
    for things in (answer.get("current", {}), answer.get("fields", {})):
        for name, thing in things.items():
            kind, _, item = name.partition(":")
            things[name] = thing if kind == "project" else {
                "id": item, **({"handoff": "", "result": "", "claim": None} if kind == "task" else {"kind": kind}), **thing}
    return answer


def process(process_id):
    """A handle that may end, freeze and wait for this process on Windows."""
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    return ctypes.c_void_p(kernel.OpenProcess(0x00100800, False, process_id))


class Link:
    """The connection to the other machine: "open", "cut" (none for now) or "silent" (it stands still)."""

    def __init__(self, folder):
        self.folder = folder
        self.frozen = None

    def helper(self):
        return int((self.folder / "helper.pid").read_text(encoding="utf-8"))

    def set(self, state):
        if self.frozen:
            self._freeze(self.frozen, False)
            self.frozen = None
        if state == "open":
            (self.folder / "away").unlink(missing_ok=True)
        elif state == "cut":
            (self.folder / "away").touch()
            with contextlib.suppress(OSError):
                # When the program was ended before, this one has ended too.
                os.kill(self.helper(), signal.SIGTERM)
        else:
            self.frozen = self.helper()
            self._freeze(self.frozen, True)

    def close(self):
        self.set("open")

    @staticmethod
    def _freeze(process_id, is_on):
        if os.name != "nt":
            os.kill(process_id, signal.SIGSTOP if is_on else signal.SIGCONT)
            return
        handle = process(process_id)
        windows = ctypes.WinDLL("ntdll")
        (windows.NtSuspendProcess if is_on else windows.NtResumeProcess)(handle)
        ctypes.WinDLL("kernel32").CloseHandle(handle)


class World:
    """`constants` replace those of the program, such as {"store.CLAIM_SECONDS": 3}, and nothing else differs."""

    def __init__(self, claim_minutes=60, is_linked=False, program=SHARED, machines=None, user="home"):
        self.folder = Path(os.path.realpath(tempfile.mkdtemp(prefix="shared-")))
        self.user = self.folder / user
        self.user.mkdir()
        self.root = self.user / ".goblins-shared"
        self.settings_file = self.root / "settings.json"
        self.data = self.root / "data"
        self.program = program
        # Without the backup of the day, because few tests are about it and all would wait for it.
        self.constants = {"store.CLAIM_SECONDS": claim_minutes * 60, "backup.DAILY_KEPT": 0,
                          "service.LAUNCHCTL": NO_LAUNCHCTL}
        self.more_variables = {}
        self.process = None
        self.keys = []
        self.watch = lambda chat: chat
        self.machines = machines or self.folder / "machines"
        self.far_user = self.machines / "laptop"
        self.link = Link(self.far_user)
        self.is_linked = is_linked
        if is_linked:
            self.far_user.mkdir(parents=True, exist_ok=True)
            self.constants["line.find_ssh"] = [PYTHON, str(OTHER_MACHINE), str(self.machines)]

    # The program

    def variables(self, **more):
        """Nothing here knows the real home folder, and nothing here is a chat of T3 unless it says so."""
        given = {name: value for name, value in os.environ.items() if name != "T3CODE_THREAD_ID"}
        return {**given, "HOME": str(self.user), "USERPROFILE": str(self.user), "CONSTANTS": json.dumps(self.constants),
                **PYTHON_VARIABLES, **self.more_variables, **more}

    def step(self, *arguments, is_checked=True, timeout=60, **variables):
        """One step of the owner, in a process of its own."""
        result = subprocess.run([PYTHON, str(RUN), str(self.program), *map(str, arguments)], capture_output=True,
                                encoding="utf-8", timeout=timeout, env=self.variables(**variables))
        if is_checked and result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        return result

    def settings(self):
        return json.loads(self.settings_file.read_text(encoding="utf-8"))

    def write_settings(self, settings):
        self.settings_file.write_text(json.dumps(settings), encoding="utf-8")

    def add_project(self, name, person="Ada", machine="desk"):
        self.step("on", "--project", name, "--person", person, "--machine", machine)
        with contextlib.closing(self.database()) as database:
            project, = database.execute("SELECT id FROM projects WHERE name=?", (name,)).fetchone()
        owner, member = ({"project": project, "name": name, "role": role, "folder": str(self.data / "keys" / key), "key": key}
                         for role, key in self.key_files(name))
        self.keys += [owner, member]
        return owner, member

    def key_files(self, project):
        for role, folder in (("owner", "owner"), ("member", "keys")):
            yield role, json.loads((self.root / folder / f"{project}.json").read_text(encoding="utf-8"))["key"]

    def backup(self):
        return Path(self.step("backup").stdout.splitlines()[0].removeprefix("Saved: "))

    def stopped(self, work):
        """The steps that need the program stopped. It runs again afterwards if it ran before."""
        is_running = self.process is not None and self.process.poll() is None
        if is_running:
            self.kill()
        result = work()
        if is_running:
            self.start()
        return result

    def add_project_while_running(self, name):
        return self.stopped(lambda: self.add_project(name))

    def step_killed_at(self, step, *arguments):
        """True when the command came through because there was no such step."""
        steps_file = self.folder / "steps.txt"
        steps_file.unlink(missing_ok=True)
        result = self.step(*arguments, is_checked=False, KILL_AT=str(step), STEPS=str(steps_file))
        if result.returncode not in (0, 9):
            raise RuntimeError(result.stdout + result.stderr)
        return result.returncode == 0

    def step_full_at(self, step, *arguments):
        """What came out when the disk was full from this step on, and None when there was no such step."""
        steps_file = self.folder / "steps.txt"
        steps_file.unlink(missing_ok=True)
        result = self.step(*arguments, is_checked=False, KILL_AT=str(step), STEPS=str(steps_file), IS_FULL="1")
        return result if len(steps_file.read_text(encoding="utf-8").splitlines()) >= step else None

    def start(self, is_ready=True, **variables):
        log = open(self.folder / "output.log", "ab")
        self.before_start = log.tell()
        self.process = subprocess.Popen([PYTHON, str(RUN), str(self.program), "run"], stdout=log, stderr=subprocess.STDOUT,
                                        env=self.variables(**variables))
        log.close()
        if is_ready:
            self.wait_for(self._is_answering)
        return self.process

    def _is_answering(self):
        """This program and not an older one that still runs with the same folder."""
        output = (self.folder / "output.log").read_bytes()[self.before_start:].decode(errors="replace")
        if self.process.poll() is not None:
            raise RuntimeError(f"{output[-3000:]}\nThis was {self.user}")
        return "started" in output and self.answers()

    def answers(self):
        """Whichever program runs with this folder."""
        # Not just any folder there: that of a project which a backup did not hold gets no answer.
        keys = [json.loads(file.read_text(encoding="utf-8"))["key"] for file in self.root.glob("keys/*.json") if file.is_file()]
        inbox = next(inbox for key in keys if (inbox := self.data / "keys" / key / "inbox").is_dir())
        name = f"{secrets.token_hex(16)}.1.json"
        # In one step, as a chat does it. Otherwise a fast program reads half of it and sets it aside.
        part = inbox / f"{name}.part"
        part.write_text(
            json.dumps({"form": 1, "request": name[:32], "chat": "start", "op": "read", "ids": ["none"]}), encoding="utf-8")
        os.replace(part, inbox / name)
        answer = inbox.parent / "answers" / name
        give_up = time.monotonic() + 1
        while time.monotonic() < give_up:
            if answer.exists():
                return True
            time.sleep(0.01)
        return False

    def freeze(self):
        """The program stands still as in standby. The function that comes back lets it go on."""
        if os.name != "nt":
            os.kill(self.process.pid, signal.SIGSTOP)
            return lambda: os.kill(self.process.pid, signal.SIGCONT)
        handle = ctypes.c_void_p(int(self.process._handle))
        ctypes.WinDLL("ntdll").NtSuspendProcess(handle)
        return lambda: ctypes.WinDLL("ntdll").NtResumeProcess(handle)

    def kill(self):
        self.process.kill()
        self.process.wait()

    def restart(self):
        self.kill()
        self.start()

    def close(self):
        if self.process and self.process.poll() is None:
            self.kill()
        for _ in range(50):
            shutil.rmtree(self.folder, ignore_errors=True)
            if not self.folder.exists():
                return
            time.sleep(0.1)

    # The other machine

    def far_file(self, *names):
        """A file in the folder of this home there, or None."""
        return next(self.far_user.glob("/".join((".goblins-shared", "home-*", *names))), None)

    @contextlib.contextmanager
    def link_away(self):
        """The connection breaks, and there is no new one before the end."""
        self.link.set("cut")
        try:
            yield
        finally:
            self.link.set("open")

    @staticmethod
    def is_alive(process_id):
        if os.name != "nt":
            try:
                os.kill(process_id, 0)
            except ProcessLookupError:
                return False
            return True
        kernel, handle = ctypes.WinDLL("kernel32"), process(process_id)
        is_running = bool(handle) and kernel.WaitForSingleObject(handle, 0) == 0x102
        kernel.CloseHandle(handle)
        return is_running

    @staticmethod
    def wait_for(is_true, seconds=60):
        """So long, because now and then Windows holds up a new program or file, once for more than 15 seconds."""
        give_up = time.monotonic() + seconds
        while not (result := is_true()):
            if time.monotonic() > give_up:
                raise TimeoutError("this did not happen in time")
            time.sleep(0.02)
        return result

    # The chats

    def chat(self, key, name="chat-1", wait=15):
        return self.watch(Chat(Path(key["folder"]), name, wait))

    def new_key(self, owner):
        """The project of this owner is opened to the other machine. Without a line only the settings say so."""
        if self.is_linked:
            self.stopped(lambda: self.step(
                "link", "--machine", "laptop", "--ssh", "laptop", "--project", owner["name"]))
        else:
            settings = self.settings()
            machine = settings["machines"].setdefault(
                "laptop", {"id": secrets.token_hex(16), "ssh": "laptop", "keys": {}})
            machine["keys"][owner["name"]] = secrets.token_hex(16)
            self.write_settings(settings)
        settings = self.settings()
        key = settings["machines"]["laptop"]["keys"][owner["name"]]
        folder = self.far_user / ".goblins-shared" / f"home-{settings['home']}" / "keys" / key
        far = {**owner, "role": "member", "key": key, "folder": str(folder)}
        self.keys.append(far)
        return far

    def close_project(self, name):
        """The project is taken back from the other machine."""
        if self.is_linked:
            self.stopped(lambda: self.step("link", "--machine", "laptop", "--project", name, "--off"))
        else:
            settings = self.settings()
            del settings["machines"]["laptop"]["keys"][name]
            self.write_settings(settings)

    def add_key(self, owner):
        """The same, and the context can be read with it."""
        key = self.new_key(owner)
        self.wait_for(lambda: self.chat(key, "first").read()["state"] == "read")
        return key

    # Looking at the result, only while the program has ended

    def database(self):
        assert self.process is None or self.process.poll() is not None, "the program still has the database"
        connection = sqlite3.connect(self.data / "main.db")
        connection.row_factory = sqlite3.Row
        return connection

    def report(self):
        return (self.data / "report.log").read_text(encoding="utf-8")
