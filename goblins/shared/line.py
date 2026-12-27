"""One line to another machine of the owner: `ssh` here, our helper at its other end, and JSON in between."""

import contextlib
import json
import os
import re
import subprocess
import threading

import pack
from files import is_id, when_free, without_ids

# No questions, no agent, no window, no port that an entry of the owner asks for, no line shared with others, and signs
# of life.
OPTIONS = ("-T", "-a", "-x", "-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes", "-o", "ControlPath=none",
           "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3")
# On a Mac the plain name may only open a window that offers to install one, so it comes after the full paths. The third
# is the one that the installer of Goblins brings to a Mac.
PYTHONS = ("/opt/homebrew/bin/python3 /usr/local/bin/python3 ~/.goblins-python/bin/python3 python3 "
           "python3.14 python3.13 python3.12 python3.11 python3.10")
# Every shell there takes this as it stands. The helper itself comes through its input.
START = (f"sh -c 'for p in {PYTHONS}; do "
         '"$p" -c "import sys,zlib;sys.exit(sys.version_info<(3,10))" </dev/null >/dev/null 2>&1 && '
         'exec "$p" -I -c "import json,sys;exec(json.loads(sys.stdin.readline()))"; done; '
         "echo no Python 3.10 or newer was found >&2; exit 1'")
LONGEST_LINE = 1_000_000
PIECE = 16_384
LONGEST_QUOTE = 300
# Nothing moves for so long. The helper asks something every second, and only at its start it may wait for another one,
# up to a minute.
SILENT_SECONDS = 90
REFUSED = re.compile(r"permission denied \(|authentication fail|host key verification failed", re.IGNORECASE)


class SignInRefused(ConnectionError):
    """The server there counts these, and after some of them many a server shuts this whole PC out."""


def plain(text):
    """Whatever comes from there is quoted in one short line of plain signs."""
    return ascii(without_ids(text))[1:-1][:LONGEST_QUOTE]


def find_ssh():
    """Never one that lies in the folder where somebody has started this program: Windows would look there first."""
    for folder in os.get_exec_path():
        file = os.path.join(folder, "ssh.exe" if os.name == "nt" else "ssh")
        if os.path.isabs(folder) and os.path.isfile(file) and os.access(file, os.X_OK):
            return [file]
    raise ConnectionError("this PC has no program `ssh`")


class Line:
    def __init__(self, entry, errors):
        """`entry` is the name that the owner uses after ssh, and the file `errors` gets what ssh says."""
        self.errors = errors
        # The `ssh` of a line that ended a moment ago may still hold it.
        with when_free(lambda: open(errors, "wb")) as file:
            self.process = subprocess.Popen(
                [*find_ssh(), *OPTIONS, "--", entry, START], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=file,
                encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def machine(self):
        """The ID of the machine there, or None. No name and no key goes out before this one was looked at."""
        self.say(pack.SOURCES["far_side.py"].decode())
        line = self._read()
        try:
            word, machine = json.loads(line)
        except (ValueError, TypeError, RecursionError):
            word = machine = None
        if word != "machine" or not (machine is None or is_id(machine)):
            raise ConnectionError(f"a login script there prints this, and it may do so only in a window: {plain(line)}")
        return machine

    def say(self, value):
        """In pieces, because a long answer may take minutes on a slow line."""
        text = json.dumps(value) + "\n"
        for start in range(0, len(text), PIECE):
            with self._limited():
                try:
                    self.process.stdin.write(text[start:start + PIECE])
                    self.process.stdin.flush()
                except OSError as error:
                    raise self._broken() from error

    def hear(self):
        return json.loads(self._read())

    def _read(self):
        with self._limited():
            line = self.process.stdout.readline(LONGEST_LINE)
        if not line.endswith("\n"):
            raise self._broken()
        return line

    @contextlib.contextmanager
    def _limited(self):
        """A dead line can stay silent for hours."""
        end = threading.Timer(SILENT_SECONDS, self.process.kill)
        end.daemon = True
        end.start()
        try:
            yield
        finally:
            end.cancel()

    def _broken(self):
        """With the last line that ssh or the helper said, or the one that says that the sign-in was refused."""
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(2)
        said = [line for line in self.errors.read_bytes().decode("utf-8", "replace").splitlines()
                if line.strip() and not line.startswith("**")]
        refusals = [line for line in said if REFUSED.search(line)]
        reason = [*said, *refusals][-1].strip().rstrip(".") if said else "the connection has ended"
        return (SignInRefused if refusals else ConnectionError)(plain(reason))

    def close(self):
        """The helper there ends when its input does."""
        self.process.kill()
        self.process.wait()
        # Closing tries once more to send what could not be sent.
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        self.process.stdout.close()
