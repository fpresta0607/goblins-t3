"""`check --first-run`: the short check before any real note, in an invented home that goes again. It takes at most two
minutes, and it never touches the real home, a hook or the start at sign-in."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LONGEST_SECONDS = 120
CHATS = 15
SLOWEST_SECONDS = 5
BACK_SECONDS = 15
PROJECT = "first-run"


class Failed(Exception):
    """One part did not come through, and the text says how."""


def first_run():
    print("This takes a minute or two, in an invented home that goes again. Nothing of yours is touched.", flush=True)
    folder = Path(tempfile.mkdtemp(prefix="goblins-first-run-"))
    trial = Trial(folder)
    is_good = True
    with ended_as_by_hand():
        try:
            for home in trial.homes:
                home.mkdir()
            for part in (trial.save_and_bring_back, trial.kill_during_a_save, trial.many_at_once, trial.ask_the_drive):
                try:
                    if said := part():
                        print(f"works  {said}", flush=True)
                except (Failed, OSError, ValueError, LookupError, subprocess.SubprocessError) as error:
                    print(f"look   {error}", flush=True)
                    is_good = False
        finally:
            trial.close()
    if folder.exists():
        print(f"look   This folder could not be removed, so remove it by hand: {folder}")
        is_good = False
    if not is_good:
        sys.exit("Put no real notes in before this check comes through. On a busy computer give it once more when it is "
                 "quiet.")
    print("All of it works, so real notes can go in.")


@contextlib.contextmanager
def ended_as_by_hand():
    """T3 ends the commands of a chat with a signal, and a window that closes sends another one. Then too nothing stays."""
    def end(*_):
        raise KeyboardInterrupt

    # Windows has no SIGHUP.
    before = {number: signal.signal(number, end) for number in {signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)}}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


class Trial:
    def __init__(self, folder):
        self.folder = folder
        self.homes = [folder / "first", folder / "second"]
        self.programs = {}
        self.end = time.monotonic() + LONGEST_SECONDS
        self.lock = threading.Lock()

    def left(self):
        seconds = self.end - time.monotonic()
        if seconds <= 0:
            raise Failed(f"This was not done after {LONGEST_SECONDS} seconds.")
        return seconds

    # The parts

    def save_and_bring_back(self):
        first, second = self.homes
        note = "The pier is blue"
        self.owner(first, "on", "--project", PROJECT, "--person", "you", "--machine", "this-computer")
        self.start(first)
        self.chat("read")
        self.save(note)
        self.expect(note, self.texts(first))
        backup = self.owner(first, "backup").splitlines()[0].removeprefix("Saved: ")
        self.owner(second, "restore", backup)
        self.start(second)
        self.expect(note, self.texts(second))
        self.kill(second)
        return "A note was saved, read, backed up and brought back into an empty home."

    def kill_during_a_save(self):
        """The chat has written its request down, and the program is killed before or while it handles it."""
        home, note = self.homes[0], "The rope is red"
        requests = home / ".goblins-shared" / "data" / "keys"
        saving = self.begin(home, "add-fact", note)
        while not next(requests.glob("*/chats/*/open/*.json"), None) and saving.poll() is None:
            self.left()
            time.sleep(0.001)
        self.kill(home)
        killed = time.monotonic()
        self.start(home, is_waited_for=False)
        if self.state(self.finish(saving)) != "saved":
            self.save(note)
        seconds = time.monotonic() - killed
        self.expect(note, self.texts(home))
        if seconds > BACK_SECONDS:
            raise Failed(f"After a hard end of the program a note was saved only after {seconds:.0f} seconds.")
        return f"The program was ended hard during a save. After {seconds:.1f} seconds the note was there, once."

    def many_at_once(self):
        home = self.homes[0]
        slowest = 0

        def work(number):
            nonlocal slowest
            for words in (("read",), ("add-fact", f"Note {number}"), ("read", "--all")):
                started = time.monotonic()
                answer = self.finish(self.begin(home, *words, chat=f"chat-{number}"))
                seconds = time.monotonic() - started
                with self.lock:
                    slowest = max(slowest, seconds)
                wanted = "saved" if words[0] == "add-fact" else "read"
                if self.state(answer) != wanted:
                    raise Failed(f"One of {CHATS} chats at once got no good answer: {answer[-300:]}")

        with ThreadPoolExecutor(CHATS) as pool:
            for done in [pool.submit(work, number) for number in range(CHATS)]:
                done.result()
        texts = self.texts(home)
        for number in range(CHATS):
            self.expect(f"Note {number}", texts)
        if slowest > SLOWEST_SECONDS:
            raise Failed(f"{CHATS} chats at once saved everything, but the slowest answer took {slowest:.1f} seconds.")
        return f"{CHATS} chats saved and read at once. Every note is there, and the slowest answer took {slowest:.1f} seconds."

    def ask_the_drive(self):
        """Only a Mac makes a difference between its drive and the memory of its drive."""
        if sys.platform != "darwin":
            return None
        import fcntl
        seconds = []
        with open(self.folder / "drive", "wb", 0) as file:
            for ask in (os.fsync, lambda handle: fcntl.fcntl(handle, fcntl.F_FULLFSYNC)):
                file.write(b"x" * 4096)
                started = time.monotonic()
                try:
                    ask(file.fileno())
                except OSError as error:
                    raise Failed(f"This drive cannot say when something is really stored: {error}") from error
                seconds.append(1000 * (time.monotonic() - started))
        return (f"The drive says when something is really stored. That took {seconds[1]:.1f} ms, and the usual question "
                f"{seconds[0]:.1f} ms.")

    # What they are made of

    def begin(self, home, *words, chat="chat", **options):
        """Nothing of a chat of T3 goes along, or of the home of this user."""
        given = {name: value for name, value in os.environ.items() if not name.startswith("T3CODE_")}
        program = Path(__file__).resolve().parent
        project = ["--project", PROJECT] if chat else []
        return subprocess.Popen(
            [sys.executable, "-I", "-B", str(program), *words, *project], stdin=subprocess.DEVNULL,
            **{"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, **options}, encoding="utf-8", errors="replace",
            env={**given, "HOME": str(home), "USERPROFILE": str(home), **({"T3CODE_THREAD_ID": chat} if chat else {})})

    def finish(self, process):
        try:
            return process.communicate(timeout=self.left())[0]
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise Failed("A command did not come to its end.") from None

    def owner(self, home, *words):
        process = self.begin(home, *words, chat=None)
        said = self.finish(process)
        if process.returncode:
            raise Failed(f"The step {words[0]} failed: {said.strip()[-1000:]}")
        return said

    def chat(self, *words):
        return self.finish(self.begin(self.homes[0], *words))

    def save(self, note):
        answer = self.chat("add-fact", note)
        if self.state(answer) != "saved":
            raise Failed(f"A note was not saved: {answer.strip()[-300:]}")

    @staticmethod
    def state(answer):
        """Of the last line, because what was open stands before it."""
        lines = answer.strip().splitlines()
        return json.loads(lines[-1])["state"] if lines and lines[-1].startswith("{") else answer

    def texts(self, home):
        answer = json.loads(self.finish(self.begin(home, "read", "--all")).strip().splitlines()[-1])
        return [field.get("text") for field in answer["fields"].values()]

    @staticmethod
    def expect(note, texts):
        if texts.count(note) != 1:
            raise Failed(f"The note \"{note}\" stands there {texts.count(note)} times, and not once.")

    def start(self, home, is_waited_for=True):
        log = home / "said.txt"
        with open(log, "wb") as said:
            self.programs[home] = self.begin(home, "run", chat=None, stdout=said)
        while is_waited_for and b" started" not in log.read_bytes():
            if self.programs[home].poll() is not None:
                raise Failed(f"The program did not start: {log.read_text(encoding='utf-8', errors='replace')[-1000:]}")
            self.left()
            time.sleep(0.02)

    def kill(self, home):
        if program := self.programs.pop(home, None):
            program.kill()
            program.wait()

    def close(self):
        for home in self.homes:
            self.kill(home)
        # Windows removes nothing that a program has open, and one that was killed may need a moment.
        for _ in range(50):
            shutil.rmtree(self.folder, ignore_errors=True)
            if not self.folder.exists():
                return
            time.sleep(0.1)
