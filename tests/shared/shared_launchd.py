"""Takes the part of `launchctl`, so that the start at sign-in is tried on every system.

    python shared_launchd.py <its folder> bootstrap|bootout|kill|kickstart|print <words...>

As on a Mac the program gets only few variables, a new start comes after a failed end and a pause, and `bootout` may
come back before the program is gone. In its folder:

    is_away          while this file is there, nobody is signed in at the screen
    refusals         so many times `bootstrap` still fails
    settings.json    "pause": seconds between two starts, "slow_end": seconds until the program gets its end,
                     "constants": what the program gets replaced, as in shared_run.py. Without them it runs as it stands
                     in the start file
    program.pid, starts.txt, variables.json    what it has started
"""

import ctypes
import json
import os
import plistlib
import signal
import subprocess
import sys
import time
from pathlib import Path
from xml.parsers.expat import ExpatError

RUN = Path(__file__).with_name("shared_run.py")
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)
# Nothing that a test starts goes on after it for long, also when the test is killed.
LONGEST_SECONDS = 1800


def process(process_id):
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    return ctypes.c_void_p(kernel.OpenProcess(0x00100000, False, process_id))


class Mac:
    """The computer of this world becomes a Mac with this in the place of launchd."""

    def __init__(self, world, constants=True, **settings):
        self.world = world
        self.folder = world.folder / "launchd"
        self.folder.mkdir()
        self.start_file = world.user / "Library" / "LaunchAgents" / "goblins-shared.plist"
        world.constants |= {
            "service.IS_MAC": True, "service.LAUNCHCTL": [sys.executable, str(Path(__file__)), str(self.folder)],
            "service.domain": "gui/501",
            "service.VARIABLES": {"HOME": str(world.user), "USERPROFILE": str(world.user)}}
        self.set(constants=world.constants if constants else None, **settings)

    def set(self, **settings):
        file = self.folder / "settings.json"
        before = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"pause": 0.5, "slow_end": 0}
        file.write_text(json.dumps({**before, **settings}), encoding="utf-8")

    def program(self):
        """The ID of the running program, or None."""
        try:
            number = int((self.folder / "program.pid").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return number if self.world.is_alive(number) else None

    def starts(self):
        file = self.folder / "starts.txt"
        return len(file.read_text(encoding="utf-8").splitlines()) if file.exists() else 0

    def give(self, *words):
        return launchctl(self.folder, *words)

    def is_loaded(self):
        return (self.folder / "loaded.json").exists()

    def close(self):
        remove(self.folder / "loaded.json")
        self.world.wait_for(lambda: not (self.folder / "is_serving").exists())


def remove(file):
    """Windows removes nothing that a test reads at this moment."""
    for _ in range(250):
        try:
            return file.unlink(missing_ok=True)
        except PermissionError:
            time.sleep(0.02)
    raise TimeoutError(f"{file} stays blocked")


def launchctl(folder, *words):
    """Gives back the exit code. The numbers and the words are those of the real one."""
    loaded, serving = folder / "loaded.json", folder / "is_serving"

    def fail(code, text):
        print(text, file=sys.stderr)
        return code

    step, place, *more = words
    if (folder / "is_away").exists():
        return fail(125, "Domain does not support specified action")
    if step == "bootstrap":
        refusals = folder / "refusals"
        left = int(refusals.read_text(encoding="utf-8")) if refusals.exists() else 0
        if left:
            refusals.write_text(str(left - 1), encoding="utf-8")
        if left or loaded.exists() or serving.exists():
            return fail(5, "Bootstrap failed: 5: Input/output error")
        try:
            entry = plistlib.loads(Path(more[0]).read_bytes())
            entry["Label"], entry["ProgramArguments"]
        except (ValueError, LookupError, TypeError, ExpatError):
            return fail(5, "Bootstrap failed: 5: Input/output error")
        loaded.write_text(json.dumps(entry), encoding="utf-8")
        serving.touch()
        subprocess.Popen([sys.executable, "-B", __file__, str(folder), "serve"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return 0
    label = words[-1].rsplit("/", 1)[1]
    if not loaded.exists() or json.loads(loaded.read_text(encoding="utf-8"))["Label"] != label:
        return fail(3 if step == "bootout" else 113, "Could not find service in domain for user gui: 501")
    if step == "bootout":
        remove(loaded)
        # A Mac removes the log that the program still has open, and Windows does not.
        while os.name == "nt" and serving.exists():
            time.sleep(0.02)
    elif step == "kill":
        assert place == "SIGKILL"
        try:
            number = int((folder / "program.pid").read_text(encoding="utf-8"))
            handle = os.name == "nt" and process(number)
            os.kill(number, KILL)
        except (OSError, ValueError):
            return fail(3, "No process to signal.")
        # Windows frees the lock of a killed program a moment before its mapped memory, and SQLite needs both.
        if handle:
            ctypes.WinDLL("kernel32").WaitForSingleObject(handle, 60_000)
    elif step == "kickstart":
        (folder / "kick").touch()
    return 0


def serve(folder):
    """The part of launchd: it starts the program, and starts it again."""
    give_up = time.monotonic() + LONGEST_SECONDS

    def is_loaded():
        return (folder / "loaded.json").exists() and time.monotonic() < give_up

    def settings():
        return json.loads((folder / "settings.json").read_text(encoding="utf-8"))

    try:
        # A `bootout` may have come before this was up, and then nothing is left to do but to say that it is over.
        if not is_loaded():
            return
        entry = json.loads((folder / "loaded.json").read_text(encoding="utf-8"))
        assert entry["KeepAlive"] == {"SuccessfulExit": False}
        is_wanted = True
        while is_loaded():
            if not is_wanted:
                time.sleep(0.02)
                is_wanted = (folder / "kick").exists()
                continue
            remove(folder / "kick")
            program, started = begin(folder, entry, settings()["constants"]), time.monotonic()
            while is_loaded() and program.poll() is None:
                time.sleep(0.02)
            if program.poll() is None:
                time.sleep(settings()["slow_end"])
                program.terminate()
                program.wait()
            is_wanted = program.returncode != 0
            while is_wanted and is_loaded() and time.monotonic() - started < settings()["pause"]:
                time.sleep(0.02)
    finally:
        remove(folder / "program.pid")
        remove(folder / "is_serving")


def begin(folder, entry, constants):
    needed = {name: value for name, value in os.environ.items()
              if name.upper() in ("SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "SHELL", "USER", "LOGNAME", "USERNAME")}
    variables = {**needed, "PATH": os.environ["PATH"] if os.name == "nt" else "/usr/bin:/bin:/usr/sbin:/sbin",
                 "HOME": str(folder / "another"), "USERPROFILE": str(folder / "another"),
                 **entry.get("EnvironmentVariables", {})}
    (folder / "variables.json").write_text(json.dumps(sorted(variables)), encoding="utf-8")
    python, isolated, *words = entry["ProgramArguments"]
    if constants:
        words = [str(RUN), *words]
        variables["CONSTANTS"] = json.dumps(constants)
    with open(entry["StandardOutPath"], "ab") as said:
        program = subprocess.Popen([python, isolated, *words], stdin=subprocess.DEVNULL, stdout=said, stderr=said,
                                   env=variables, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    (folder / "program.pid").write_text(str(program.pid), encoding="utf-8")
    with open(folder / "starts.txt", "a", encoding="utf-8") as starts:
        starts.write(f"{program.pid}\n")
    return program


if __name__ == "__main__":
    here, what, *others = sys.argv[1:]
    sys.exit(serve(Path(here)) if what == "serve" else launchctl(Path(here), what, *others))
