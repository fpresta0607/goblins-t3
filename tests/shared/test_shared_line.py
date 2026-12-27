"""The program `ssh`: which one, with which options, and what it starts on the other machine."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from shared_world import SHARED
from test_shared_folder_way import block

import line
import link_way
import pack


class SshTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_no_ssh_from_the_folder_where_the_program_was_started(self):
        planted = self.folder / ("ssh.exe" if os.name == "nt" else "ssh")
        planted.write_text("", encoding="utf-8")
        planted.chmod(0o700)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder)
        for path in ("", ".", os.pathsep):
            with mock.patch.dict(os.environ, {"PATH": path}), self.assertRaisesRegex(ConnectionError, "no program `ssh`"):
                line.find_ssh()
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join((".", str(self.folder)))}):
            self.assertEqual([str(planted)], line.find_ssh())

    def settings_of_ssh(self, *options):
        """What the real ssh makes of an entry that asks for everything. It connects to nothing."""
        entry = self.folder / "config"
        entry.write_text("Host laptop\n HostName 192.0.2.1\n LocalForward 7001 localhost:7001\n"
                         " RemoteForward 7002 localhost:7002\n DynamicForward 7003\n ForwardAgent yes\n ForwardX11 yes\n"
                         " BatchMode no\n RequestTTY force\n ControlMaster auto\n ControlPath ~/x\n", encoding="utf-8")
        shown = subprocess.run([*line.find_ssh(), "-G", "-F", str(entry), *options, "--", "laptop"], capture_output=True,
                               text=True, check=True).stdout
        return dict(one.split(" ", 1) for one in shown.splitlines() if " " in one)

    def test_an_entry_of_the_owner_opens_no_port_and_asks_nothing(self):
        self.assertIn("localforward", self.settings_of_ssh())
        settings = self.settings_of_ssh(*line.OPTIONS)
        self.assertEqual("192.0.2.1", settings["hostname"])
        # A forward in the entry is still shown, and this one says that none of them is opened.
        self.assertEqual("yes", settings["clearallforwardings"])
        for name, wanted in (("batchmode", "yes"), ("forwardagent", "no"), ("forwardx11", "no"), ("requesttty", "false"),
                             ("serveraliveinterval", "5"), ("connecttimeout", "15")):
            self.assertEqual(wanted, settings[name], name)
        self.assertIn(settings.get("controlpath", "none"), ("none",))


@unittest.skipIf(os.name == "nt", "the other machine runs Linux or macOS")
class StartTest(unittest.TestCase):
    """The one line that a shell there gets."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The home folder there, and the only place besides those of the system where a Python is looked for.
        self.folder = Path(folder.name) / "Ada B"
        self.folder.mkdir()

    def python(self, name, script):
        file = self.folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        file.chmod(0o700)

    def start(self, shell="/bin/sh", said="print(6 * 7)"):
        # Without the two full paths, because they may exist where this test runs.
        command = line.START.replace("/opt/homebrew/bin/python3 /usr/local/bin/python3 ", "")
        return subprocess.run([shell, "-c", command], input=json.dumps(said) + "\n", capture_output=True, text=True,
                              cwd=self.folder, env={**os.environ, "HOME": str(self.folder),
                                                    "PATH": f"{self.folder}:/usr/bin:/bin"})

    def test_an_older_python_is_passed_over(self):
        self.python("python3", "exit 1")
        self.python("python3.14", "exit 1")
        self.python("python3.13", f'exec "{sys.executable}" "$@"')
        self.assertEqual("42\n", self.start().stdout)

    def no_python_in_the_path(self):
        for name in line.PYTHONS.split():
            if "/" not in name:
                self.python(name, 'touch "$HOME/asked"; exit 1')

    def test_without_a_good_python_it_says_so(self):
        self.no_python_in_the_path()
        done = self.start()
        self.assertEqual((1, "no Python 3.10 or newer was found\n"), (done.returncode, done.stderr))

    def test_every_shell_finds_the_one_of_goblins_before_a_plain_name_opens_a_window(self):
        self.no_python_in_the_path()
        self.python(".goblins-python/bin/python3", f'exec "{sys.executable}" "$@"')
        for shell in self.shells():
            with self.subTest(shell):
                self.assertEqual("42\n", self.start(shell).stdout)
                self.assertFalse((self.folder / "asked").exists())

    def test_a_file_in_the_home_folder_there_is_never_loaded(self):
        self.python("python3", f'exec "{sys.executable}" "$@"')
        (self.folder / "json.py").write_text("raise SystemExit('planted')", encoding="utf-8")
        self.assertEqual("42\n", self.start().stdout)

    def shells(self):
        return [shell for shell in ("/bin/sh", "/bin/bash", "/bin/zsh", "/bin/dash", "/usr/bin/fish", "/bin/tcsh")
                if os.path.exists(shell)]

    def test_every_shell_takes_it(self):
        self.python("python3", f'exec "{sys.executable}" "$@"')
        for shell in self.shells():
            with self.subTest(shell):
                self.assertEqual("42\n", self.start(shell).stdout)


class ReasonTest(unittest.TestCase):
    def reason(self, said):
        """What is said when ssh ends with this."""
        script = f"import sys; sys.stderr.write({said!r}); sys.exit(255)"
        with tempfile.TemporaryDirectory() as folder, mock.patch("line.find_ssh", lambda: [sys.executable, "-c", script]):
            there = line.Line("laptop", Path(folder) / "log")
            try:
                there.hear()
            except ConnectionError as error:
                return type(error).__name__, str(error)
            finally:
                there.close()

    def test_it_is_the_last_line_of_ssh_and_a_refused_sign_in_is_known(self):
        refused, other = "SignInRefused", "ConnectionError"
        for said, kind, reason in (
                ("ada@laptop: Permission denied (publickey).\r\n", refused, "ada@laptop: Permission denied (publickey)"),
                ("Received disconnect: Too many authentication failures\nDisconnected from laptop\n", refused,
                 "Received disconnect: Too many authentication failures"),
                ("Host key verification failed.\n", refused, "Host key verification failed"),
                ("first\nConnection reset\n** a warning\n", other, "Connection reset"),
                ("", other, "the connection has ended"),
                (f"PermissionError: [Errno 13] Permission denied: 'keys/{'a' * 32}'", other,
                 "PermissionError: [Errno 13] Permission denied: 'keys/<ID>'"),
                ("\x1b[2J" + "x" * 900, other, "\\x1b[2J" + "x" * 293)):
            with self.subTest(said[:40]):
                self.assertEqual((kind, reason), self.reason(said))


class SlowLineTest(unittest.TestCase):
    """Only a line on which nothing moves is given up, however long one answer takes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def line_to(self, script):
        """It has begun: on a busy computer the start alone may take longer than a second."""
        script = f"import sys, time\nprint('here', flush=True)\nheard = b''\n{script}"
        with mock.patch("line.find_ssh", lambda: [sys.executable, "-c", script]):
            there = line.Line("laptop", self.folder / "log")
        self.addCleanup(there.close)
        self.assertEqual("here\n", there._read())
        return there

    def test_a_line_that_dies_in_the_middle_of_a_long_answer_is_given_up(self):
        there = self.line_to("while len(heard) < 100_000:\n    heard += sys.stdin.buffer.read1(4096)\ntime.sleep(40)")
        started = time.monotonic()
        with mock.patch("line.SILENT_SECONDS", 1), self.assertRaises(ConnectionError):
            there.say("x" * 300_000)
        self.assertLess(time.monotonic() - started, 30)

    def test_a_long_answer_is_sent_as_long_as_it_moves(self):
        # It hears the same amount before each pause, however much a pipe holds on this system.
        there = self.line_to("while not heard.endswith(b'\\n'):\n    heard += sys.stdin.buffer.readline(16_384)\n"
                             "    time.sleep(0.1)\nprint(len(heard) > 600_000, flush=True)")
        with mock.patch("line.SILENT_SECONDS", 2):
            started = time.monotonic()
            there.say("x" * 600_000)
            self.assertEqual("True\n", there._read())
            self.assertGreater(time.monotonic() - started, 2.5)

    def test_the_helper_there_waits_for_the_rest_of_an_answer_that_still_arrives(self):
        source = pack.SOURCES["far_side.py"].decode().replace("NO_ANSWER_SECONDS = 30", "NO_ANSWER_SECONDS = 1")
        # Git on Windows may have given the file other line ends.
        self.assertIn("NO_ANSWER_SECONDS = 1", source.splitlines())
        orders = json.dumps(link_way.orders("serve", {"home": "a" * 32, "installation": "b" * 32})) + "\n"
        script = line.START.split('exec "$p" -I -c "')[1].split('"')[0]
        # The line dies before the first piece, or in the middle.
        for pauses, answer in (([0.5] * 5, b'["gone"]'), ([3], b""), ([0, 0, 3], b"")):
            with self.subTest(pauses):
                there = subprocess.Popen([sys.executable, "-I", "-c", script], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         env={**os.environ, "HOME": str(self.folder), "USERPROFILE": str(self.folder)})
                with contextlib.suppress(OSError):
                    there.stdin.write(json.dumps(source).encode() + b"\n")
                    there.stdin.flush()
                    self.assertEqual(b'["machine", null]', there.stdout.readline().strip())
                    piece = len(orders) // 5 + 1
                    for number, pause in enumerate([*pauses, *[0] * 5][:5]):
                        time.sleep(pause)
                        there.stdin.write(orders[number * piece:(number + 1) * piece].encode())
                        there.stdin.flush()
                with contextlib.suppress(OSError):
                    there.stdin.close()
                self.assertEqual(answer, there.stdout.read().strip())
                there.stdout.close()
                there.wait(20)


class LogTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "only Windows holds a file back")
    def test_a_log_that_the_ssh_before_still_holds_is_waited_for(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "log"
            log.write_text("old", encoding="utf-8")
            timer = threading.Timer(0.5, block(log))
            timer.start()
            with mock.patch("line.find_ssh", lambda: [sys.executable, "-c", ""]):
                line.Line("laptop", log).close()
            timer.join()


class PortTest(unittest.TestCase):
    def test_the_line_opens_no_port_itself(self):
        """Nothing in the program listens."""
        for file in SHARED.glob("*.py"):
            for word in ("import socket", ".listen(", ".bind(", "http.server", "socketserver"):
                self.assertNotIn(word, file.read_text(encoding="utf-8"), file.name)


if __name__ == "__main__":
    unittest.main()
