"""Download releases with the real public bash command, real curl and no internet."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import suppress
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import release
from offline_github import ASSETS, OfflineGitHub

ARCHIVE = f"{release.NAME}.zip"
CHECKSUM = f"{ARCHIVE}.sha256"
VERSION = release.NAME.removeprefix("goblins-")
COMMAND = next(
    line
    for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    if line.startswith("curl ") and line.endswith("/install.sh | bash")
)
OFFLINE = "The connection to GitHub failed - check your internet connection and run the command again (Nothing installed)."
INSECURE = "The secure connection to GitHub failed - check the date and time on this computer or try another network, then run the command again (Nothing installed)."
MISSING = "This Goblins release was not found on GitHub - copy the current command from https://github.com/fpresta0607/goblins-t3 (Nothing installed)."
FAILED = "Goblins download failed - wait a few minutes and run the command again (Nothing installed)."
OVERSIZED = (
    "Unexpected release size - get a fresh copy from GitHub (Nothing installed)."
)
CORRUPT = "Goblins SHA-256 verification failed - get a fresh copy from GitHub (Nothing installed)."
LAYOUT = (
    "Unexpected Goblins ZIP layout - get a fresh copy from GitHub (Nothing installed)."
)
STOPPED = "Goblins download stopped - run the command again when you are ready (Nothing installed)."
NO_CURL = "Goblins needs curl to download - install curl and run the command again (Nothing installed)."
# The public command reads the answer from the terminal, not from its input.
TERMINAL = """
import fcntl, os, subprocess, sys, termios
master, slave = os.openpty()
fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
os.write(master, b"yes\\n")
sys.exit(subprocess.call(sys.argv[1:], stdin=slave))
"""


@unittest.skipUnless(os.name == "posix", "The bash command is for macOS and Linux")
class BashDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        archive = release.build(folder)
        files = {path.name: path.read_bytes() for path in folder.iterdir()}
        files["install.sh"] = (ROOT / "install.sh").read_text("ascii").encode()
        cls.archive = files[archive.name]
        cls.checksum = files[CHECKSUM]
        cls.script = files["install.sh"].decode()
        cls.github = OfflineGitHub(folder, files)
        cls.github.start()
        cls.addClassCleanup(cls.github.stop)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.home = base / "home"
        self.tools = base / "tools"
        self.temporary = base / "temporary"
        for folder in (self.home, self.tools, self.temporary):
            folder.mkdir()
        for tool in ("bash", "cat", "curl"):
            (self.tools / tool).symlink_to(shutil.which(tool))
        (self.tools / "python3").symlink_to(sys.executable)
        (self.tools / "codex").touch(mode=0o755)
        self.github.replies.clear()
        self.github.requests.clear()
        self.environment = {
            "HOME": str(self.home),
            "PATH": str(self.tools),
            "TMPDIR": str(self.temporary),
            "http_proxy": self.github.address,
            "https_proxy": self.github.address,
            # Only curl reads this one. Like Python from python.org on a new Mac,
            # Python has no certificates while curl works.
            "CURL_CA_BUNDLE": str(self.github.certificate),
            "SSL_CERT_FILE": "/dev/null",
            "SSL_CERT_DIR": "/nonexistent",
        }

    def test_public_command_installs_when_python_has_no_certificates(self):
        probe = subprocess.run(
            [sys.executable, "-I", "-c"]
            + ["from urllib.request import urlopen; urlopen('https://github.com')"],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertIn("CERTIFICATE_VERIFY_FAILED", probe.stderr)

        result = subprocess.run(
            [sys.executable, "-I", "-c", TERMINAL, "/bin/sh", "-c", COMMAND],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Verified the installed files.", result.stdout)
        skill = self.home / ".agents/skills/goblins/SKILL.md"
        self.assertIn(f"Release `{VERSION}`.", skill.read_text(encoding="utf-8"))
        self.assertEqual(list(self.temporary.iterdir()), [])
        self.assertIn((ASSETS, f"/{ARCHIVE}"), self.github.requests)

    def start_installer(self):
        return subprocess.Popen(
            [shutil.which("bash"), "-c", self.script],
            env=self.environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            text=True,
        )

    def assert_nothing_installed(self):
        self.assertEqual(list(self.temporary.iterdir()), [])
        self.assertEqual(
            [path for path in self.home.iterdir() if path.name != ".curlrc"], []
        )

    def assert_rejected(self, message):
        with self.start_installer() as process:
            try:
                stdout, stderr = process.communicate("yes\n", timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                raise
        self.assertEqual(stderr, message + "\n")
        self.assertEqual(stdout, "")
        self.assertEqual(process.returncode, 1)
        self.assert_nothing_installed()

    def replace_curl(self, script):
        curl = self.tools / "curl"
        curl.unlink()
        curl.write_text(f"#!/bin/sh\n{script}\n", encoding="ascii")
        curl.chmod(0o755)

    def test_each_curl_failure_has_its_own_message(self):
        for message, status, codes in (
            (OFFLINE, "000", (5, 6, 7, 28, 52, 55, 56)),
            (OFFLINE, "200", (18, 28, 56)),
            # The release address redirected before the second connection failed.
            (OFFLINE, "302", (6, 7)),
            (INSECURE, "000", (35, 51, 60, 77)),
            (INSECURE, "302", (35, 60)),
            # Some curl versions report an HTTP error as 56 over HTTP/2.
            (MISSING, "404", (22, 56)),
            (FAILED, "403", (22,)),
            (FAILED, "429", (22,)),
            (FAILED, "503", (22, 56)),
            (FAILED, "204", (0,)),
            (FAILED, "302", (1, 47)),
            (FAILED, "", (2, 127)),
            (FAILED, "000", (3, 16, 92)),
        ):
            for code in codes:
                with self.subTest(status=status, code=code):
                    self.replace_curl(f"printf 'partial%s' '{status}'\nexit {code}")
                    self.assert_rejected(message)

    def test_missing_curl_is_named(self):
        (self.tools / "curl").unlink()
        self.assert_rejected(NO_CURL)

    def test_refused_connection_is_a_connection_failure(self):
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))
            address = f"http://127.0.0.1:{closed.getsockname()[1]}"
            self.environment["https_proxy"] = address
            self.assert_rejected(OFFLINE)

    def test_untrusted_certificate_is_refused_despite_personal_curl_settings(self):
        (self.home / ".curlrc").write_text("insecure\n", encoding="ascii")
        for name in ("CURL_CA_BUNDLE", "SSL_CERT_FILE", "SSL_CERT_DIR"):
            del self.environment[name]
        self.assert_rejected(INSECURE)
        self.environment["CURL_CA_BUNDLE"] = "/nonexistent"
        self.assert_rejected(INSECURE)
        self.assertEqual(self.github.requests, [])

    def test_redirect_to_an_unencrypted_address_is_refused(self):
        location = {"Location": f"http://{ASSETS}/{CHECKSUM}"}
        self.github.replies[CHECKSUM] = lambda handler: handler.reply(
            302, headers=location
        )
        self.assert_rejected(FAILED)
        self.assertEqual([host for host, _ in self.github.requests], ["github.com"])

    def test_bad_replies_for_either_file_install_nothing(self):
        def endless(handler):
            handler.send_response(200)
            handler.end_headers()
            while True:
                handler.wfile.write(bytes(1024 * 1024))

        for name, content in ((CHECKSUM, self.checksum), (ARCHIVE, self.archive)):
            for label, message, reply in (
                ("missing", MISSING, lambda handler: handler.reply(404, b"Not Found")),
                ("unavailable", FAILED, lambda handler: handler.reply(503)),
                ("206", FAILED, lambda handler: handler.reply(206, content)),
                (
                    "partial",
                    OFFLINE,
                    lambda handler: handler.reply(200, content, missing=1),
                ),
                ("no reply", OFFLINE, lambda handler: None),
                ("empty", CORRUPT, lambda handler: handler.reply(200)),
                ("short", CORRUPT, lambda handler: handler.reply(200, content[:-1])),
                ("oversized", OVERSIZED, endless),
            ):
                with self.subTest(name=name, reply=label):
                    self.github.replies.clear()
                    self.github.replies[name] = reply
                    self.assert_rejected(message)

    def test_wrong_checksum_and_unexpected_archive_install_nothing(self):
        archive = BytesIO()
        with ZipFile(archive, "w") as package:
            package.writestr("../unexpected", b"invalid")
        unexpected = archive.getvalue()
        for digest, body, message in (
            ("0" * 64, self.archive, CORRUPT),
            (sha256(unexpected).hexdigest(), unexpected, LAYOUT),
        ):
            with self.subTest(message=message):
                sidecar = f"{digest}  {ARCHIVE}\n".encode()
                self.github.replies[CHECKSUM] = lambda handler: handler.reply(
                    200, sidecar
                )
                self.github.replies[ARCHIVE] = lambda handler: handler.reply(200, body)
                self.assert_rejected(message)

    def test_stalled_download_times_out(self):
        # Shorten the installer's own limits from 30 seconds to one.
        self.replace_curl(f"""for argument do
    shift
    if [ "$argument" = 30 ]; then argument=1; fi
    set -- "$@" "$argument"
done
exec '{shutil.which("curl")}' "$@\"""")

        def stall(handler):
            handler.reply(200, self.archive[:1000], missing=1000)
            handler.connection.recv(1)

        self.github.replies[ARCHIVE] = stall
        self.assert_rejected(OFFLINE)

    def test_interrupted_download_stops_curl_and_installs_nothing(self):
        for name in (CHECKSUM, ARCHIVE):
            with self.subTest(name=name):
                started, closed = Event(), Event()

                def stall(handler):
                    handler.reply(200, b"partial", missing=1000)
                    started.set()
                    # A killed curl closes or resets the connection.
                    with suppress(OSError):
                        handler.connection.recv(1)
                    closed.set()

                self.github.replies.clear()
                self.github.replies[name] = stall
                with self.start_installer() as process:
                    self.assertTrue(started.wait(30))
                    # Ctrl+C reaches bash, Python and curl together.
                    os.killpg(process.pid, signal.SIGINT)
                    stdout, stderr = process.communicate(timeout=30)
                self.assertTrue(closed.wait(30))
                self.assertEqual(stderr, STOPPED + "\n")
                self.assertEqual(stdout, "")
                self.assertEqual(process.returncode, 1)
                self.assert_nothing_installed()

    def test_interrupted_prompt_removes_the_temporary_folder(self):
        with self.start_installer() as process:
            output = ""
            while not output.endswith("cancel "):
                character = process.stdout.read(1)
                self.assertTrue(character, output)
                output += character
            self.assertEqual(len(list(self.temporary.iterdir())), 1)
            os.killpg(process.pid, signal.SIGINT)
            process.communicate(timeout=30)
        self.assertNotEqual(process.returncode, 0)
        self.assert_nothing_installed()


if __name__ == "__main__":
    unittest.main(verbosity=2)
