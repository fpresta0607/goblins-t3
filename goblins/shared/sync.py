"""The program that `run` starts. Only one of it runs, and while it does nobody else opens the main database."""

import contextlib
import queue
import sqlite3
import threading
import time
from concurrent.futures import Future

import backup
from files import Refusal, command, local_time, without_ids
from folder_way import FolderWay
from line import SignInRefused
from link_way import Ended, LinkWay, describe

IDLE_SECONDS = 0.02
# An SSH server counts five seconds for each sign-in that fails, and above fifteen it refuses this whole PC for minutes.
# With pauses that grow up to this one it never comes to that.
LONGEST_LINK_PAUSE_SECONDS = 10
# Common guards such as fail2ban count the sign-ins that were refused in ten minutes.
REFUSED_PAUSE_SECONDS = 300


class Report:
    """Prints a line and writes it to the file. It never raises: what cannot be written now waits for write()."""

    def __init__(self, path):
        self.path = path
        self.waiting = []
        self.lock = threading.Lock()

    def __call__(self, text):
        line = f"{local_time()} {without_ids(text)}\n"
        with self.lock:
            self.waiting.append(line)
        self.write()
        with contextlib.suppress(OSError):
            print(line, end="", flush=True)

    def write(self):
        with self.lock, contextlib.suppress(OSError):
            if self.waiting:
                with open(self.path, "a", encoding="utf-8", errors="backslashreplace") as file:
                    file.write("".join(self.waiting))
                self.waiting.clear()


def keep_running(name, turn, report, pause, longest_pause=0, describe=lambda error: type(error).__name__):
    """Again and again. An error ends nothing: it is reported, and after a pause the part goes on.

    Each pause is twice the one before it, up to `longest_pause`, until the part works again.
    Only the kind of error is reported, because its text can hold an address.
    """
    last_trouble, next_pause = None, pause
    while True:
        try:
            turn()
            if last_trouble:
                report(f"{name} works again")
            last_trouble, next_pause = None, pause
        except Ended as end:
            report(f"{name} has ended: {end}")
            return
        except Exception as error:
            trouble = describe(error)
            if trouble != last_trouble:
                report(f"trouble with {name}, trying again: {trouble}")
            last_trouble = trouble
            time.sleep(REFUSED_PAUSE_SECONDS if isinstance(error, SignInRefused) else next_pause)
            next_pause = max(pause, min(2 * next_pause, longest_pause))


class SyncProgram:
    def __init__(self, home, store, settings, clock=time.monotonic):
        self.home = home
        self.store = store
        self.settings = settings
        self.clock = clock
        self.report = Report(home.data / "report.log")
        self.last_backup = None
        self.search_trouble = None
        self.jobs = queue.Queue()
        self.folder_way = FolderWay(self.store, home.keys, home.data / "set-aside", clock, self.report)

    def run(self):
        self.start_parts()
        self.report("started")
        keep_running("the main database or a folder", self.turn, self.report, IDLE_SECONDS, describe=repr)

    def start_parts(self):
        """The parts that wait for the network. They reach the database only through ask()."""
        for name, machine in self.settings["machines"].items():
            if machine["ssh"] is None:
                self.report(f"{name} is left out, because it was not linked from this PC yet: give the step `link`")
                continue
            way = LinkWay(name, self.settings, self.store, self.ask, self.home.data, self.clock, self.report)
            threading.Thread(target=keep_running, daemon=True, args=(
                f"the link to {name}", way.turn, self.report, 1, LONGEST_LINK_PAUSE_SECONDS, describe)).start()

    def turn(self):
        self.report.write()
        self.folder_way.turn()
        self._back_up_if_wanted()
        if self.store.search.trouble != self.search_trouble:
            self.search_trouble = self.store.search.trouble
            self.report(f"the search by meaning does not work, and search goes by words: {self.search_trouble}. "
                        f"Everything else works. With this program stopped this repairs it:\n{command('meaning')}")
        try:
            work, future = self.jobs.get(timeout=IDLE_SECONDS)
        except queue.Empty:
            # Only when nobody waits, because the model needs about a second for each.
            self.store.search.read_in_one()
            return
        try:
            future.set_result(work())
        except Exception as error:
            future.set_exception(error)

    def ask(self, work, *values):
        """Called by the other parts: run this on the database between two rounds and wait for the result."""
        future = Future()
        self.jobs.put((lambda: work(*values), future))
        return future.result()

    def _back_up_if_wanted(self):
        """Each one is tried once. When the file is gone, the command looks whether its backup is there."""
        with contextlib.suppress(OSError):
            name = self.home.backup_wanted.read_text(encoding="utf-8")
            if name != self.last_backup:
                self.last_backup = name
                try:
                    backup.save(self.store, self.home, name)
                    self.report(f"backup saved: {name}")
                except Refusal as refusal:
                    self.report(f"backup {name} failed: {refusal}")
                except (OSError, sqlite3.Error) as error:
                    self.report(f"backup {name} failed: {error!r}")
            self.home.backup_wanted.unlink()
