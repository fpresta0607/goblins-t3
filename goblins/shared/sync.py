"""The program that `run` starts. Only one of it runs, and while it does nobody else opens the main database."""

import contextlib
import queue
import re
import sqlite3
import threading
import time
from concurrent.futures import Future

import backup
from files import Refusal, command, local_time, without_ids
from folder_way import FolderWay
from line import SignInRefused
from link_way import Ended, LinkWay, describe
from start import ForNewChats

# In the report behind "started". Without it the program runs in a window.
FROM_MAC = "this Mac has started it"
DATABASE = "the main database or a folder"
IDLE_SECONDS = 0.02
# Nobody asks for hours, and looking that often costs a laptop its battery.
REST_AFTER_SECONDS = 10
REST_SECONDS = 0.2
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
        self.is_shown = True
        self.lock = threading.Lock()

    def __call__(self, text):
        line = f"{local_time()} {without_ids(text)}\n"
        with self.lock:
            self.waiting.append(line)
        self.write()
        if self.is_shown:
            with contextlib.suppress(OSError):
                print(line, end="", flush=True)

    def write(self):
        with self.lock, contextlib.suppress(OSError):
            if self.waiting:
                with open(self.path, "a", encoding="utf-8", errors="backslashreplace") as file:
                    file.write("".join(self.waiting))
                self.waiting.clear()


def still_wrong(said):
    """What the program has reported and what has not come right since. On a Mac no window shows it. The links are not
    among it, because `check` has a line for each."""
    for goes_wrong, goes_right in ((r"backup \S+ failed: ", "backup saved: "),
                                   (f"trouble with {DATABASE}, ", f"{DATABASE} works again"),
                                   # It stays off until the next start.
                                   ("the search by meaning does not work", None)):
        last = None
        for text in said:
            if re.match(goes_wrong, text):
                last = text
            elif goes_right and text.startswith(goes_right):
                last = None
        if last:
            yield last


def keep_running(name, turn, report, pause, longest_pause=0, describe=lambda error: type(error).__name__,
                 first_words=None):
    """Again and again. An error ends nothing: it is reported, and after a pause the part goes on.

    Each pause is twice the one before it, up to `longest_pause`, until the part works again.
    Only the kind of error is reported, because its text can hold an address. The first words come once the part works.
    """
    last_trouble, next_pause = None, pause
    while True:
        try:
            turn()
            if last_trouble:
                report(f"{name} works again")
            elif first_words:
                report(first_words)
            last_trouble, next_pause, first_words = None, pause, None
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
        self.days_tried = set()
        self.search_trouble = None
        self.requests_seen, self.last_request = 0, clock()
        self.jobs = queue.Queue()
        self.folder_way = FolderWay(self.store, home.keys, home.data / "set-aside", clock, self.report)
        self.new_chats = ForNewChats(home, store, time.time, self.report)

    def run(self, is_from_mac=False):
        self.start_parts()
        self.report("started")
        self.report_newest_backup()
        if is_from_mac:
            self.report(FROM_MAC)
            # What the start says goes to a file, and it would grow as long as the program runs.
            self.report.is_shown = False
        keep_running(DATABASE, self.turn, self.report, IDLE_SECONDS, describe=repr)

    def start_parts(self):
        """The parts that wait for the network. They reach the database only through ask()."""
        for name, machine in self.settings["machines"].items():
            if machine["ssh"] is None:
                self.report(f"{name} is left out, because it was not linked from this PC yet: give the step `link`")
                continue
            way = LinkWay(name, self.settings, self.store, self.ask, self.home.data, self.clock, self.report)
            threading.Thread(target=keep_running, daemon=True, args=(
                f"the link to {name}", way.turn, self.report, 1, LONGEST_LINK_PAUSE_SECONDS, describe,
                f"the link to {name} is open")).start()

    def turn(self):
        self.report.write()
        self.folder_way.turn()
        self._back_up_if_wanted()
        self._back_up_once_a_day()
        self.new_chats.turn()
        if self.store.search.trouble != self.search_trouble:
            self.search_trouble = self.store.search.trouble
            self.report(f"the search by meaning does not work, and search goes by words: {self.search_trouble}. "
                        f"Everything else works. With this program stopped this repairs it:\n{command('meaning')}")
        try:
            work, future = self.jobs.get(timeout=self._pause())
        except queue.Empty:
            # Only when nobody waits, because the model needs about a second for each.
            self.store.search.read_in_one()
            return
        try:
            future.set_result(work())
        except Exception as error:
            future.set_exception(error)

    def _pause(self):
        """Every request of a chat goes through the store, also one from a linked machine, and no count of a round does.
        One from there wakes the program at once."""
        if self.store.requests_seen != self.requests_seen:
            self.requests_seen, self.last_request = self.store.requests_seen, self.clock()
        return IDLE_SECONDS if self.clock() - self.last_request < REST_AFTER_SECONDS else REST_SECONDS

    def ask(self, work, *values):
        """Called by the other parts: run this on the database between two rounds and wait for the result."""
        future = Future()
        self.jobs.put((lambda: work(*values), future))
        return future.result()

    def report_newest_backup(self):
        newest = self.home.newest_backup()
        self.report(f"the newest backup is from {local_time(backup.time_of(newest).isoformat())}: {newest}" if newest
                    else "there is no backup yet")

    def _back_up_once_a_day(self):
        """By the time of Greenwich. Each day is tried once, because a clock can jump there and back."""
        name = f"{backup.new_name()}-daily.db"
        day = name[:8]
        if day in self.days_tried or not backup.DAILY_KEPT:
            return
        self.days_tried.add(day)
        if not any(one.name.startswith(day) for one in backup.daily_ones(self.home)) and self._back_up(name):
            backup.remove_old_daily_ones(self.home, name)

    def _back_up(self, name):
        """Whether it was made."""
        try:
            backup.save(self.store, self.home, name)
            self.report(f"backup saved: {name}")
            return True
        except Refusal as refusal:
            self.report(f"backup {name} failed: {refusal}")
        except (OSError, sqlite3.Error) as error:
            self.report(f"backup {name} failed: {error!r}")
        return False

    def _back_up_if_wanted(self):
        """Each one is tried once. When the file is gone, the command looks whether its backup is there."""
        with contextlib.suppress(OSError):
            name = self.home.backup_wanted.read_text(encoding="utf-8")
            if name != self.last_backup:
                self.last_backup = name
                self._back_up(name)
            self.home.backup_wanted.unlink()
