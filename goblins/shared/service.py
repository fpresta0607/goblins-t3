"""The start at sign-in, only on a Mac. The Mac starts the program and never a chat, because T3 ends everything that a
chat has started.

The lock says who serves, and nothing else has to be remembered. The program of the Mac waits for the lock without end.
A step that needs the program stopped kills it and takes the lock, and when the step ends, in whatever way, the system
frees the lock and the program goes on.
"""

import contextlib
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from xml.parsers.expat import ExpatError

from files import Refusal, command, this_python, without_ids, write_file
from home import AtWork

IS_MAC = sys.platform == "darwin"
LAUNCHCTL = ["/bin/launchctl"]
LABEL = "goblins-shared"
# A test names its invented home folder here. The real start file has no variables, so never one of T3.
VARIABLES = {}
START_SECONDS = 30
# The Mac may need so long until it lets an entry go, or takes the same one again.
AGAIN_SECONDS = 10
# Shorter than a step waits at its end, and longer than the Mac waits between two starts.
REFUSED_SECONDS = 20
LONGEST_LOG = 100_000
STARTS = "This Mac starts the program."


def domain():
    """The one of this user, and it is there only while they are signed in at the screen."""
    return f"gui/{os.getuid()}"


def ask_mac(*words):
    return subprocess.run([*LAUNCHCTL, *words], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                          errors="replace")


def entry():
    return f"{domain()}/{LABEL}"


def is_loaded():
    """What this prints is no interface, only its exit code counts."""
    return ask_mac("print", entry()).returncode == 0


# The start file


def start_file():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def content(home, with_python):
    """Again only after a failed end. Without a type the Mac slows the program down a little, and a chat waits for it."""
    return {"Label": LABEL, "ProgramArguments": [with_python, "-I", str(home.program), "run", "--at-sign-in"],
            "KeepAlive": {"SuccessfulExit": False}, "ProcessType": "Interactive",
            "StandardOutPath": str(home.start_log), "StandardErrorPath": str(home.start_log),
            **({"EnvironmentVariables": VARIABLES} if VARIABLES else {})}


def python_in_file(home):
    """The Python that it names, or None without a file. In every other word it has to be ours."""
    file = start_file()
    if not os.path.lexists(file):
        return None
    with contextlib.suppress(OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError, ExpatError):
        there = plistlib.loads(file.read_bytes())
        named = there["ProgramArguments"][0]
        if not file.is_symlink() and isinstance(named, str) and there == content(home, named):
            return named
    raise Refusal(f"somebody has changed the start file {file}, so it stays as it is. Look at it, move it away, and "
                  f"give this again:\n{command('on')}")


def lay_file(home):
    """With the Python that runs now. The Mac reads the file only when it takes the entry, so the old entry goes first and
    never stays beside a new file. After a kill before the new one is in, the next `on` or sign-in brings it."""
    if python_in_file(home) == this_python():
        return
    had_entry = is_loaded()
    take_out()
    try:
        start_file().parent.mkdir(parents=True, exist_ok=True)
        write_file(start_file(), plistlib.dumps(content(home, this_python())))
    except OSError as error:
        raise Refusal(f"the start file {start_file()} could not be written: {error}") from error
    finally:
        # Also the old one, when no new one could be written.
        if had_entry:
            load()


# Taking the place of the program, and giving it back


def is_set_up(home):
    """An invented home never touches the program of the real one, although both have the same name here. What was chosen
    may be unreadable, and the step that needs it says so itself."""
    if IS_MAC and not os.path.lexists(start_file()):
        with contextlib.suppress(Refusal):
            return home.chosen()["at_sign_in"]
    return IS_MAC


@contextlib.contextmanager
def taken(home):
    """Holds the lock, for a step that needs the program stopped. The end of the program is a kill, which loses nothing.
    One in a window stays, and then this is refused."""
    with contextlib.ExitStack() as held:
        for is_last in (False, False, False, True):
            if is_set_up(home):
                ask_mac("kill", "SIGKILL", entry())
            try:
                held.enter_context(home.locked())
                break
            except AtWork:
                # The next one was faster, or another step has just started one. After a kill the Mac waits ten seconds.
                if is_last or not is_set_up(home):
                    raise
        yield


def give_entry(home):
    """With the lock, so a whole `off` comes before this or after it, and nothing is left when one of them is killed. The
    program that the Mac starts here waits for the lock."""
    with taken(home):
        if not home.chosen()["at_sign_in"]:
            raise Refusal("an `off` at the same moment has taken the start at sign-in out again")
        if not os.path.lexists(start_file()):
            lay_file(home)
        if not is_loaded() and (said := load()):
            python_in_file(home)
            raise Refusal(f"{not_loaded()}\nThe Mac says: {said}")


def start(home, has_model):
    """Asks the Mac to start the program if it does not run. None when it runs then, otherwise a sentence."""
    if os.path.lexists(start_file()) and is_loaded():
        ask_mac("kickstart", entry())
    else:
        try:
            give_entry(home)
        except Refusal as refusal:
            return str(refusal)
    # With the model it answers only a minute later.
    runs = home.is_locked(START_SECONDS) if has_model else home.seconds_to_answer(START_SECONDS) is not None
    return None if runs else not_running(home)


def load():
    """None when the Mac has taken the entry, otherwise what it says."""
    give_up = time.monotonic() + AGAIN_SECONDS
    while (done := ask_mac("bootstrap", domain(), str(start_file()))).returncode:
        if time.monotonic() > give_up:
            return without_ids(done.stderr.strip())
        time.sleep(0.5)
    return None


def not_loaded():
    return (f"this Mac does not start the program now. Either nobody is signed in at its screen, then it starts at the "
            f"next sign-in, or it is switched off in System Settings, General, Login Items. After that this puts it "
            f"right:\n{command('on')}")


def not_running(home):
    return (f"the program does not run yet. {last_words(home)}\n"
            f"This looks at every part:\n{command('check', program=home.program)}")


def last_words(home):
    """The last lines of what its last start has said."""
    said = ""
    with contextlib.suppress(OSError):
        said = home.start_log.read_text(encoding="utf-8", errors="replace").rpartition(STARTS)[2]
    lines = [line for line in without_ids(said).splitlines() if line.strip()][-10:]
    return "\n".join(["Its start has said:", *lines] if lines else ["Its start has said nothing."])


def take_out():
    """Out of the Mac, which ends the program too. That may come a moment later."""
    give_up = time.monotonic() + AGAIN_SECONDS
    while is_loaded():
        done = ask_mac("bootout", entry())
        if time.monotonic() > give_up:
            raise Refusal(f"this Mac does not let the program go: {without_ids(done.stderr.strip())}")
        time.sleep(0.1)


def remove(home):
    """None when there was nothing, otherwise what is gone, or what stays and why."""
    # From an `on` that ended while it wrote the file. The Mac never reads it, and the list of choices may be gone.
    start_file().with_name(f"{start_file().name}.part").unlink(missing_ok=True)
    if not is_set_up(home):
        return None
    take_out()
    home.start_log.unlink(missing_ok=True)
    try:
        python_in_file(home)
    except Refusal:
        return (f"{start_file()} stays, because somebody has changed it. The Mac tries it again at the next sign-in, so "
                f"look at it and remove it.")
    start_file().unlink(missing_ok=True)
    # An `on` may have been killed while the Mac still took the entry.
    take_out()
    return "This Mac does not start the program any more."


# Looking, and what the program does for its start


def trouble(home):
    """None when the Mac holds the program and starts it at the next sign-in too, otherwise a sentence."""
    try:
        named = python_in_file(home)
    except Refusal as changed:
        return str(changed)
    if named is None:
        return f"the start file {start_file()} is missing. This puts it right:\n{command('on')}"
    if not os.access(named, os.X_OK):
        return f"the start file names a Python that is not there any more: {named}. This puts it right:\n{command('on')}"
    return None if is_loaded() else not_loaded()


def begin_log(home):
    """While a start fails, the Mac tries again every ten seconds, and each time something is added."""
    with contextlib.suppress(OSError):
        if home.start_log.stat().st_size > LONGEST_LOG:
            os.truncate(home.start_log, 0)
            # What this start says goes on at the beginning, also where the file was not opened for its end.
            for handle in (1, 2):
                os.lseek(handle, 0, os.SEEK_SET)
    print(STARTS, flush=True)
