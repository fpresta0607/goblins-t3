"""The folder of shared work on the home PC: what lies where, its settings, and the computer that they belong to."""

import contextlib
import hashlib
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

from chat import BY_HAND, FORM, FolderDoor, Unreachable
from files import Busy, Refusal, command, is_id, lock, read_json, try_to_lock, write_json
from private import make_private

# As long as the longest name in the folder: data/keys/ID/chats/ID/open/ID.json.part
LONGEST_NAME = 129


def computer():
    """The ID that the system gives this computer, as a checksum, and its name only where there is none."""
    return hashlib.sha256((system_id() or platform.node()).encode()).hexdigest()


def system_id():
    if os.name == "nt":
        import winreg
        with contextlib.suppress(OSError), winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as place:
            return winreg.QueryValueEx(place, "MachineGuid")[0]
    if sys.platform == "darwin":
        with contextlib.suppress(OSError):
            about = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True)
            found = re.search(rb'"IOPlatformUUID" = "([^"]+)"', about.stdout)
            return found and found[1].decode()
    with contextlib.suppress(OSError):
        return Path("/etc/machine-id").read_text(encoding="utf-8").strip()
    return None


class AtWork(Refusal):
    """The program runs, or a step is at work."""


class Home:
    def __init__(self):
        self.root = Path.home() / ".goblins-shared"
        self.program = self.root / "shared.pyz"
        self.settings_file = self.root / "settings.json"
        self.chosen_file = self.root / "chosen.json"
        self.new_chats_file = self.root / "for-new-chats.json"
        self.data = self.root / "data"
        self.main = self.data / "main.db"
        self.keys = self.data / "keys"
        self.backups = self.data / "backups"
        self.backup_wanted = self.data / "backup-wanted"
        self.start_log = self.data / "start.log"
        self.meaning = self.root / "meaning"

    def make(self):
        """Only `on` and `restore` make this folder, and only where the longest name in it still fits."""
        is_new = not os.path.lexists(self.root)
        if is_new:
            self.root.mkdir(mode=0o700)
        make_private(self.root)
        longest = self.root / ("x" * LONGEST_NAME)
        try:
            longest.touch()
            longest.unlink()
        except OSError as error:
            if is_new:
                self.root.rmdir()
            raise Refusal(f"{self.root} lies too deep for the names in it: {error.strerror}") from error

    def enter(self):
        """What every other step does first."""
        self.refuse_missing()
        make_private(self.root)

    def refuse_missing(self):
        if not os.path.lexists(self.root):
            raise Refusal(f"shared work was never switched on here: there is no {self.root}")

    def check(self):
        """For every step but `on`, `backup` and `restore`. Gives back the settings."""
        self.enter()
        return self.look()

    def look(self):
        """The same, and nothing is changed."""
        self.refuse_missing()
        if not self.program.exists():
            raise Refusal(f"shared work is switched off on this PC, and its data lies in {self.root}. "
                          f"This switches it on again:\n{command('on')}")
        settings = self.settings()
        if settings is None:
            raise Refusal(self.lost("the settings are missing", True))
        return settings

    def read_settings(self):
        """None when there are none."""
        try:
            settings = read_json(self.settings_file, None)
            if settings is not None and not (is_id(settings["installation"]) and is_id(settings["home"])
                                             and settings["computer"] and isinstance(settings["machines"], dict)):
                raise ValueError
            return settings
        except (OSError, ValueError, LookupError, TypeError):
            raise Refusal(self.lost("the settings cannot be read", self.main.exists())) from None

    def settings(self):
        """The same for every step that goes on with them."""
        settings = self.read_settings()
        if settings is None:
            return None
        if settings["computer"] != computer():
            raise Refusal(self.lost(
                "this folder comes from another computer, and a copy never runs beside the first", self.main.exists()))
        if settings.get("is_restoring"):
            raise Refusal(self.lost("a restore has not come to its end"))
        return settings

    def write_settings(self, settings):
        write_json(self.settings_file, settings)

    def chosen(self):
        """What the owner has set up on this computer: the folders of each project, the homes of Claude and Codex, and
        whether the program starts at sign-in."""
        nothing = {"folders": {}, "claude": [], "codex": [], "at_sign_in": False}
        try:
            chosen = read_json(self.chosen_file, nothing)
            lists = [*chosen["folders"].values(), chosen["claude"], chosen["codex"]]
            if (chosen.keys() != nothing.keys() or not isinstance(chosen["at_sign_in"], bool)
                    or not all(isinstance(one, list) and all(isinstance(path, str) for path in one) for one in lists)):
                raise ValueError
            return chosen
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            raise Refusal(f"{self.chosen_file} cannot be read, so nobody here knows what was set up on this computer. "
                          f"Give the step `off`, and then name it all again in the step `on`: the folders, the homes of "
                          f"Claude and Codex, and the start at sign-in") from None

    def write_chosen(self, chosen):
        write_json(self.chosen_file, chosen)

    def lost(self, reason, is_database_good=False):
        """The way out of everything that stands in the way of a start."""
        make = f"This makes one of the database that lies here:\n{command('backup')}\n" if is_database_good else ""
        return (f"{reason}. Nothing starts before a backup is brought back. {make}This brings one back:\n"
                f"{command('restore', self.newest_backup() or '<backup>')}")

    def newest_backup(self):
        """By their times, because every name that the owner gives one comes after ours."""
        import backup  # With it comes the whole database, and a command of a chat needs none of that.
        return max(self.backups.glob("*.db"), key=backup.time_of, default=None)

    def key_file(self, role, project):
        """The member's keys are for the chats on this PC. No step for chats reads one of an owner."""
        return self.root / {"member": "keys", "owner": "owner"}[role] / f"{project}.json"

    def key_files(self):
        return [*self.root.glob("keys/*.json"), *self.root.glob("owner/*.json")]

    def key_folder(self, project, role="member"):
        """Where the requests, the answers and the notes of this key lie."""
        try:
            key = read_json(self.key_file(role, project), {})["key"]
        except (OSError, ValueError, LookupError, TypeError):
            key = None
        if not is_id(key):
            raise Refusal(f"shared work is not switched on for {project} on this PC")
        return self.keys / key

    def seconds_to_answer(self, longest, project=None):
        """Asks the running program something that changes nothing. None when no answer comes, and then nothing is left of
        the question. Without a project any one will do."""
        request = secrets.token_hex(16)
        body = json.dumps({"form": FORM, "request": request, "chat": BY_HAND, "op": "read", "ids": ["none"]})
        for name in [project] if project else [file.stem for file in self.root.glob("keys/*.json")]:
            with contextlib.suppress(Refusal, Unreachable):
                door = FolderDoor(self.key_folder(name))
                started = time.monotonic()
                door.hand_in(request, 1, body)
                break
        else:
            return None
        try:
            while (seconds := time.monotonic() - started) < longest:
                if door.answer(request, 1):
                    return seconds
                time.sleep(door.pause)
            return None
        finally:
            with contextlib.suppress(OSError):
                (door.inbox / f"{request}.1.json").unlink(missing_ok=True)
            door.forget(request)

    def is_locked(self, longest):
        """Whether somebody holds the lock, at the latest after so many seconds. Without the file nobody does, and to look
        makes none."""
        give_up = time.monotonic() + longest
        while True:
            with contextlib.suppress(FileNotFoundError):
                if (file := try_to_lock(self.data / "lock", 0)) is None:
                    return True
                os.close(file)
            if time.monotonic() > give_up:
                return False
            time.sleep(0.2)

    @contextlib.contextmanager
    def locked(self, seconds=1, while_waiting=lambda: None):
        """Whoever opens the main database holds this lock."""
        self.data.mkdir(exist_ok=True)
        try:
            with lock(self.data / "lock", seconds, while_waiting):
                yield
        except Busy:
            raise AtWork(
                "the program is running, or another step is. Stop it first, with Ctrl+C in its window") from None
