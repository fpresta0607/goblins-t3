"""Bring a Python to a Mac, with played systems, invented homes and no internet."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
import venv
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install
import release
from offline_github import OfflineGitHub

VERSION = release.NAME.removeprefix("goblins-")
PYTHON = "~/.goblins-python/bin/python3"
MARK = "3.13.18 " + "a" * 64 + "\n"
PROMPT = "Apply these changes? [yes], [details], [N] cancel "
CANCELLED = "Cancelled. No changes made.\n"
PREVIEW_ONLY = "Preview only. No changes made.\n"
CURRENT = f"Goblins {VERSION} is already up to date.\n"
# Run the installer as the Python in the given folder. The second word names a step that fails or kills it.
RUN = """
import os, pathlib, runpy, shutil, sys
sys.prefix, fault = sys.argv[1:3]
copy, rename, remove = shutil.copytree, pathlib.Path.rename, shutil.rmtree

def stop():
    if fault.startswith("kill"):
        os._exit(9)
    raise OSError("Played failure")

def copytree(source, target, *rest, **options):
    if fault.endswith("copy"):
        os.mkdir(target)
        stop()
    return copy(source, target, *rest, **options)

def move(path, target):
    if fault.endswith(path.name):
        stop()
    return rename(path, target)

def rmtree(path, **options):
    if fault == "kill clean" and path.name == "old" and path.exists():
        stop()
    return remove(path, **options)

shutil.copytree, pathlib.Path.rename, shutil.rmtree = copytree, move, rmtree
del sys.argv[1:3]
sys.argv[0] = "install.py"
runpy.run_path("install.py", run_name="__main__")
"""


def make_python(folder, mark=MARK, content=b"x" * 2_000_000):
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/python3.13").write_bytes(content)
    if os.name == "posix":
        (folder / "bin/python3").symlink_to("python3.13")
    (folder / install.PYTHON_MARK).write_text(mark, encoding="ascii")
    return folder


class PlacePythonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        with ZipFile(release.build(base)) as archive:
            archive.extractall(base)
        cls.package = base / release.NAME

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.home = base / "invented home"
        self.home.mkdir()
        self.place = self.home / ".goblins-python"
        self.python = make_python(base / "temporary" / "python")
        self.put = f"Put Python 3.13.18 for Goblins in {self.place} (2 MB). It runs as {PYTHON}.\n"

    def run_install(self, *options, answer="", python=None, fault="", code=0):
        environment = {
            key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ
        }
        environment.update(HOME=str(self.home), USERPROFILE=str(self.home), PATH="")
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", RUN]
            + [str(python or self.python), fault, *options],
            cwd=self.package,
            env=environment,
            input=answer,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def snapshot(self, folder=None):
        return {
            path: os.readlink(path)
            if path.is_symlink()
            else path.is_file() and path.read_bytes()
            for path in (folder or self.home).rglob("*")
        }

    def assert_in_place(self):
        self.assertEqual(
            [path.name for path in self.home.glob(".goblins-python*")], [self.place.name]
        )
        expected = {
            path.relative_to(self.python): content
            for path, content in self.snapshot(self.python).items()
        }
        found = {
            path.relative_to(self.place): content
            for path, content in self.snapshot(self.place).items()
        }
        self.assertEqual(found, expected)

    def test_nothing_is_written_before_the_yes(self):
        for options, answer, end in (
            (("install", "--preview"), "", PREVIEW_ONLY),
            (("install",), "no\n", PROMPT + "\n" + CANCELLED),
            (("install",), "", None),
        ):
            with self.subTest(options=options, answer=answer):
                result = self.run_install(
                    *options, answer=answer, code=0 if end else 1
                )
                self.assertIn(self.put + (end or PROMPT), result.stdout)
                self.assertEqual(self.snapshot(), {})

    def test_after_the_yes_it_is_in_its_place_and_nothing_is_left_over(self):
        result = self.run_install("install", answer="yes\n")
        self.assertIn(
            f"Verified the installed files.\nPython 3.13.18 is in {self.place}.\n",
            result.stdout,
        )
        self.assertTrue((self.home / ".agents/skills/goblins/SKILL.md").is_file())
        self.assert_in_place()
        self.assertTrue(self.python.is_dir())
        before = self.snapshot()
        for python in (self.place, Path(sys.prefix)):
            with self.subTest(python=python):
                result = self.run_install("install", python=python)
                self.assertEqual(result.stdout, CURRENT)
                self.assertEqual(self.snapshot(), before)

    def test_goblins_that_is_current_still_gets_its_python_after_a_yes(self):
        self.run_install("install", answer="yes\n", python=sys.prefix)
        before = self.snapshot()
        result = self.run_install("update", answer="no\n")
        self.assertEqual(
            result.stdout, CURRENT + self.put + PROMPT + "\n" + CANCELLED
        )
        self.assertEqual(self.snapshot(), before)
        self.run_install("update", answer="yes\n")
        self.assert_in_place()

    def test_an_older_one_of_ours_is_replaced_and_shared_work_stays(self):
        make_python(self.place, "3.13.17 " + "b" * 64 + "\n", b"older")
        (self.place / "only-in-the-older").touch()
        data = self.home / ".goblins-shared/settings.json"
        data.parent.mkdir()
        data.write_bytes(b"{}")
        info = data.stat()
        result = self.run_install("install", answer="yes\n")
        self.assertIn(
            f"Replace Python 3.13.17 in {self.place} with Python 3.13.18 (2 MB). It runs as {PYTHON}.\n",
            result.stdout,
        )
        self.assert_in_place()
        self.assertEqual(data.stat(), info)

    def test_a_folder_of_somebody_else_is_refused_and_stays(self):
        def folder(path):
            path.mkdir()
            (path / "notes.txt").touch()

        def link(path):
            path.symlink_to(self.python, target_is_directory=True)

        for name in (".goblins-python", ".goblins-python.part"):
            for make in (folder, Path.touch, *((link,) if os.name == "posix" else ())):
                with self.subTest(name=name, make=make.__name__):
                    path = self.home / name
                    make(path)
                    before = self.snapshot()
                    result = self.run_install("install", answer="yes\n", code=1)
                    self.assertEqual(
                        result.stderr,
                        f"Setup stopped: {path} is not from Goblins. Rename it and run the command again.\n",
                    )
                    self.assertEqual(self.snapshot(), before)
                    if make is folder:
                        shutil.rmtree(path)
                    else:
                        path.unlink()

    def test_a_kill_at_any_step_leaves_nothing_that_counts_as_finished(self):
        for fault, had_older, is_there in (
            ("kill copy", False, False),
            ("kill new", False, False),
            ("kill copy", True, True),
            ("kill new", True, False),
            ("kill clean", True, True),
        ):
            with self.subTest(fault=fault, had_older=had_older):
                if had_older:
                    make_python(self.place, "3.13.17 " + "b" * 64 + "\n", b"older")
                self.run_install("install", answer="yes\n", fault=fault, code=9)
                self.assertEqual(self.place.exists(), is_there)
                if fault == "kill clean":
                    self.assertEqual(install.python_version(self.place), "3.13.18")
                    (self.place / install.PYTHON_MARK).write_text(
                        "3.13.17 " + "b" * 64, encoding="ascii"
                    )
                self.run_install("install", answer="yes\n")
                self.assert_in_place()
                shutil.rmtree(self.home)
                self.home.mkdir()

    def test_a_kill_before_the_python_is_in_place_ends_well_at_any_next_command(self):
        for fault in ("kill copy", "kill new"):
            # Without Goblins, with an older Python, and with only the Python to bring.
            for start in ("empty", "older", "current"):
                for command in ("install", "removal"):
                    with self.subTest(fault=fault, start=start, command=command):
                        if start == "older":
                            make_python(
                                self.place, "3.13.17 " + "b" * 64 + "\n", b"older"
                            )
                        before = self.snapshot()
                        if start == "current":
                            self.run_install(
                                "install", answer="yes\n", python=sys.prefix
                            )
                        self.run_install("install", answer="yes\n", fault=fault, code=9)
                        if command == "install":
                            result = self.run_install("install", answer="yes\n")
                            self.assert_in_place()
                            self.assertFalse((self.home / install.NOTE).exists())
                        else:
                            result = self.run_install(
                                "--uninstall", "--apply", python=sys.prefix
                            )
                            self.assertEqual(self.snapshot(), before)
                        self.assertTrue(
                            result.stdout.startswith(
                                "An earlier setup was cut off. Took it back first.\n"
                            )
                        )
                        shutil.rmtree(self.home)
                        self.home.mkdir()

    def test_a_kill_before_the_mark_does_not_block_the_next_run(self):
        (self.home / ".goblins-python.part").mkdir()
        self.run_install("install", answer="yes\n")
        self.assert_in_place()

    def test_a_copy_that_fails_changes_nothing(self):
        result = self.run_install("install", answer="yes\n", fault="fail copy", code=1)
        self.assertEqual(
            result.stderr,
            f"Setup stopped: Could not copy Python to {self.place}.part. Check the disk space. No changes made.\n",
        )
        self.assertEqual(self.snapshot(), {})

    def test_a_name_that_cannot_be_given_keeps_the_older_one_and_says_so(self):
        make_python(self.place, "3.13.17 " + "b" * 64 + "\n", b"older")
        before = self.snapshot(self.place)
        result = self.run_install("install", answer="yes\n", fault="fail new", code=1)
        self.assertEqual(
            result.stderr,
            f"Setup stopped: The skills are installed, but Python is not in {self.place}: Played failure\n",
        )
        self.assertEqual(self.snapshot(self.place), before)
        self.assertFalse(self.place.with_name(".goblins-python.part").exists())

    def test_a_removal_names_our_python_and_leaves_it(self):
        self.run_install("install", answer="yes\n")
        before = self.snapshot(self.place)
        line = (
            f"The Python that Goblins brought stays in {self.place}. "
            "You can delete that folder once shared work is off.\n"
        )
        self.assertIn(line, self.run_install("--uninstall").stdout)
        result = self.run_install("--uninstall", "--apply", python=self.place)
        self.assertIn(line, result.stdout)
        self.assertEqual(self.snapshot(self.place), before)
        self.assertEqual(list(self.home.iterdir()), [self.place])

        (self.place / install.PYTHON_MARK).unlink()
        self.run_install("install", answer="yes\n", python=sys.prefix)
        result = self.run_install("--uninstall", "--apply")
        self.assertNotIn(self.place.name, result.stdout)

    def test_the_way_back_names_the_python_that_stays(self):
        self.run_install("install", answer="yes\n")
        skill = self.home / ".agents/skills/goblins/SKILL.md"
        text = skill.read_text(encoding="utf-8")
        skill.write_text(
            text.replace(f"Release `{VERSION}`.", "Release `99.0.0`."), encoding="utf-8"
        )
        result = self.run_install("install", code=1)
        self.assertIn(
            f"{PYTHON} -B install.py --rollback \"{self.package}\" --apply\n",
            result.stderr,
        )

    def test_the_rules_name_the_python_that_stays(self):
        self.assertIn(
            f"On a Mac with `~/.goblins-python`, every `python` in these pages is `{PYTHON}`.\n",
            (ROOT / "goblins/SKILL.md").read_text(encoding="utf-8"),
        )


BUILD = "cpython-3.13.18%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
DOWNLOADING = "Downloading Python 3.13.18 for Goblins (23 MB) into a temporary folder.\n"
OFFLINE = "The connection to GitHub failed - check your internet connection and run the command again (Nothing installed)."
INSECURE = "The secure connection to GitHub failed - check the date and time on this computer or try another network, then run the command again (Nothing installed)."
FAILED = "Python download failed - wait a few minutes and run the command again (Nothing installed)."
CORRUPT = "Python SHA-256 verification failed - run the command again (Nothing installed)."
UNPACK = "Cannot unpack Python - check disk space and retry (Nothing installed)."
UNUSABLE = "Python 3.13.18 does not start on this Mac - it needs macOS 11 or newer (Nothing installed)."
NO_PYTHON = "Install Python 3.10+ from https://www.python.org/downloads/ and reopen your terminal."
# The public command reads the answer from the terminal and must not go on reading commands there.
TERMINAL = """
import fcntl, os, subprocess, sys, termios
master, slave = os.openpty()
fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
os.write(master, b"yes\\necho still reading\\n")
sys.exit(subprocess.call(sys.argv[1:], stdin=slave))
"""


def pack(files):
    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for path, name in files:
            archive.add(path, name)
    return data.getvalue()


@unittest.skipUnless(os.name == "posix", "The bash command is for macOS and Linux")
class DownloadPythonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        folder = Path(temporary.name).resolve()
        archive = release.build(folder)
        files = {path.name: path.read_bytes() for path in folder.iterdir()}
        # An environment of this Python knows its own folder, like the real one.
        python = folder / "python"
        venv.create(python, symlinks=True)
        links = python / "bin"
        interpreter = os.path.realpath(links / "python3")
        for link in links.glob("python*"):
            link.unlink()
        (links / "python3.13").symlink_to(interpreter)
        (links / "python3").symlink_to("python3.13")
        cls.python = files[BUILD] = pack([(python, "python")])
        cls.source = (ROOT / "install.sh").read_text("ascii")
        cls.github = OfflineGitHub(folder, files)
        cls.github.start()
        cls.addClassCleanup(cls.github.stop)
        cls.archive = archive.name

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.home = base / "invented home"
        self.tools = base / "tools"
        self.temporary = base / "temporary files"
        for folder in (self.home, self.tools, self.temporary):
            folder.mkdir()
        self.place = self.home / ".goblins-python"
        for tool in ("cat", "curl", "gzip", "mktemp", "openssl", "rm", "tar"):
            (self.tools / tool).symlink_to(shutil.which(tool))
        (self.tools / "codex").touch(mode=0o755)
        # Another Python is never used, and nothing asks for a password.
        for tool in ("python3", "python", "sudo", "xcode-select"):
            self.play(tool, 'echo "$0" >>"$HOME/unexpected"; exit 1')
        self.play_system("Darwin", "arm64", "")
        self.github.replies.clear()
        self.github.requests.clear()
        self.environment = {
            "HOME": str(self.home),
            "PATH": str(self.tools),
            "TMPDIR": str(self.temporary),
            "http_proxy": self.github.address,
            "https_proxy": self.github.address,
            "CURL_CA_BUNDLE": str(self.github.certificate),
        }
        self.script = self.pin(self.python)

    def pin(self, data):
        checksum = "d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"
        self.assertEqual(self.source.count(checksum), 1)
        return self.source.replace(checksum, sha256(data).hexdigest())

    def play(self, tool, script):
        path = self.tools / tool
        path.unlink(missing_ok=True)
        path.write_text(f"#!/bin/sh\n{script}\n", encoding="ascii")
        path.chmod(0o755)

    def play_system(self, system, machine, processor):
        self.play("uname", f"case $1 in -s) echo {system} ;; -m) echo {machine} ;; esac")
        self.play(
            "sysctl",
            f'[ "$*" = "-n hw.optional.arm64" ] && [ -n "{processor}" ] && echo {processor}',
        )

    def start(self, action="install"):
        return subprocess.Popen(
            ["/bin/bash", "-c", self.script, "--", action],
            env=self.environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            text=True,
        )

    def run_script(self, action="install", answer="yes\n", code=0):
        with self.start(action) as process:
            try:
                stdout, stderr = process.communicate(answer, timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                raise
        self.assertEqual(process.returncode, code, stderr)
        self.assertEqual(list(self.temporary.iterdir()), [])
        return stdout, stderr

    def assert_rejected(self, message, stdout=DOWNLOADING):
        self.assertEqual(self.run_script(code=1), (stdout, message + "\n"))
        self.assertEqual(list(self.home.iterdir()), [])

    def loaded(self):
        return [path for _, path in self.github.requests if path.endswith("/" + BUILD)]

    def assert_installed(self):
        self.assertEqual(
            sorted(path.name for path in self.home.iterdir()),
            [".agents", ".goblins-install.json", ".goblins-python"],
        )
        self.assertEqual(os.readlink(self.place / "bin/python3"), "python3.13")
        shown = subprocess.run(
            [self.place / "bin/python3", "-I", "-c", "import sys; print(sys.prefix)"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        self.assertEqual(shown.stdout, f"{self.place}\n")

    def test_public_command_brings_a_python_and_the_second_run_loads_none(self):
        script = self.temporary.with_name("install.sh")
        script.write_text(self.script, encoding="ascii")
        for machine, processor in (("arm64", "1"), ("arm64", ""), ("x86_64", "1")):
            with self.subTest(machine=machine, processor=processor):
                self.play_system("Darwin", machine, processor)
                self.github.requests.clear()
                for is_first in (True, False):
                    result = subprocess.run(
                        [sys.executable, "-I", "-c", TERMINAL]
                        + ["/bin/sh", "-c", f"cat '{script}' | /bin/bash"],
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
                    self.assertNotIn("still reading", result.stdout)
                    self.assertEqual(list(self.temporary.iterdir()), [])
                    self.assert_installed()
                    if is_first:
                        self.assertTrue(result.stdout.startswith(DOWNLOADING))
                        self.assertIn(f"in {self.place} (", result.stdout)
                    else:
                        self.assertEqual(result.stdout, CURRENT)
                # GitHub and the address it leads to.
                self.assertEqual(len(self.loaded()), 2)
                for path in self.home.iterdir():
                    shutil.rmtree(path) if path.is_dir() else path.unlink()

    def test_preview_and_a_no_write_nothing_into_the_home(self):
        for action, answer, end in (
            ("preview", "", PREVIEW_ONLY),
            ("install", "no\n", CANCELLED),
        ):
            with self.subTest(action=action):
                stdout, stderr = self.run_script(action, answer)
                self.assertEqual(stderr, "")
                self.assertTrue(stdout.startswith(DOWNLOADING))
                self.assertIn(f"Put Python 3.13.18 for Goblins in {self.place} (", stdout)
                self.assertTrue(stdout.endswith(end))
                self.assertEqual(list(self.home.iterdir()), [])

    def test_bad_replies_install_nothing(self):
        data = self.python
        for label, message, reply in (
            ("missing", FAILED, lambda handler: handler.reply(404)),
            ("unavailable", FAILED, lambda handler: handler.reply(503)),
            ("206", FAILED, lambda handler: handler.reply(206, data)),
            ("too large", FAILED, lambda handler: handler.reply(200, missing=10**8)),
            ("breaks off", OFFLINE, lambda handler: handler.reply(200, data, missing=1)),
            ("no reply", OFFLINE, lambda handler: None),
            ("empty", CORRUPT, lambda handler: handler.reply(200)),
            ("short", CORRUPT, lambda handler: handler.reply(200, data[:-1])),
            ("changed", CORRUPT, lambda handler: handler.reply(200, data[:-1] + b"x")),
            (
                "unencrypted",
                FAILED,
                lambda handler: handler.reply(
                    302, headers={"Location": f"http://github.com/{BUILD}"}
                ),
            ),
        ):
            with self.subTest(label):
                self.github.replies[BUILD] = reply
                self.assert_rejected(message)

    def test_no_internet_and_an_untrusted_certificate_are_named(self):
        (self.home.parent / ".curlrc").write_text("insecure\n", encoding="ascii")
        self.environment["CURL_HOME"] = str(self.home.parent)
        self.environment["CURL_CA_BUNDLE"] = "/nonexistent"
        self.assert_rejected(INSECURE)
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))
            port = closed.getsockname()[1]
            self.environment["https_proxy"] = f"http://127.0.0.1:{port}"
            self.assert_rejected(OFFLINE)

    def test_either_checksum_tool_is_enough_and_none_is_not(self):
        self.play("openssl", "exit 1")
        self.assert_rejected(CORRUPT)
        digest = sha256(self.python).hexdigest()
        self.play("shasum", f'[ "$*" = "-a 256" ] && echo "{digest}  -"')
        self.run_script()
        self.assert_installed()

    def test_a_file_that_cannot_be_unpacked_or_started_installs_nothing(self):
        broken = self.temporary.with_name("broken")
        broken.write_text("#!/bin/sh\nexit 1\n", encoding="ascii")
        broken.chmod(0o755)
        for data, message in (
            (b"no archive", UNPACK),
            (pack([(broken, "other/bin/python3")]), UNPACK),
            (pack([(broken, "python/bin/python3")]), UNUSABLE),
        ):
            with self.subTest(message=message):
                self.script = self.pin(data)
                self.github.replies[BUILD] = lambda handler: handler.reply(200, data)
                self.assert_rejected(message)

    def test_a_foreign_folder_is_refused_before_the_download(self):
        for make in (Path.mkdir, Path.touch, lambda path: path.symlink_to(self.tools)):
            with self.subTest(make=make):
                make(self.place)
                self.assertEqual(
                    self.run_script(code=1),
                    (
                        "",
                        f"{self.place} is not from Goblins - rename it and run the command again (Nothing installed).\n",
                    ),
                )
                self.assertEqual(self.github.requests, [])
                self.place.rmdir() if make is Path.mkdir else self.place.unlink()

    def test_an_older_or_a_damaged_one_is_replaced(self):
        self.run_script()
        mark = self.place / install.PYTHON_MARK
        for label, damage in (
            ("older", lambda: mark.write_text("3.13.17 " + "b" * 64)),
            ("damaged", (self.place / "bin/python3").unlink),
        ):
            with self.subTest(label):
                damage()
                stdout, stderr = self.run_script("update")
                self.assertEqual(stderr, "")
                self.assertIn("Replace Python 3.13.1", stdout)
                self.assert_installed()

    def test_a_stop_during_the_download_leaves_nothing_in_the_home(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(number=number):
                started = Event()

                def stall(handler):
                    handler.reply(200, b"partial", missing=1000)
                    started.set()
                    handler.connection.recv(1)

                self.github.replies[BUILD] = stall
                with self.start() as process:
                    self.assertTrue(started.wait(30))
                    os.killpg(process.pid, number)
                    process.communicate(timeout=30)
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(list(self.home.iterdir()), [])
                if number != signal.SIGKILL:
                    self.assertEqual(list(self.temporary.iterdir()), [])

    def test_a_stop_at_the_question_removes_the_temporary_folder(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number):
                with self.start() as process:
                    output = ""
                    while not output.endswith("cancel "):
                        character = process.stdout.read(1)
                        self.assertTrue(character, output)
                        output += character
                    os.killpg(process.pid, number)
                    process.communicate(timeout=30)
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(list(self.home.iterdir()), [])
                self.assertEqual(list(self.temporary.iterdir()), [])

    def test_an_intel_mac_and_linux_use_the_python_that_is_there(self):
        for system, machine, processor in (
            ("Darwin", "x86_64", "0"),
            ("Darwin", "x86_64", ""),
            ("Linux", "aarch64", "1"),
        ):
            with self.subTest(system=system, processor=processor):
                self.play_system(system, machine, processor)
                (self.tools / "python3").unlink()
                (self.tools / "python3").symlink_to(sys.executable)
                stdout, stderr = self.run_script("preview")
                self.assertEqual(stderr, "")
                self.assertNotIn("Python", stdout)
                self.assertEqual(self.loaded(), [])

    @unittest.skipUnless(
        Path("/usr/bin/python3").exists(), "Needs the Python of the system"
    )
    def test_an_intel_mac_asks_for_apples_tools_before_their_python(self):
        self.play_system("Darwin", "x86_64", "0")
        for tool in ("python3", "python"):
            (self.tools / tool).unlink()
        self.environment["PATH"] += ":/usr/bin"
        self.play("python", "exit 1")
        self.play("xcode-select", '[ "$*" = -p ] && exit 2')
        self.assert_rejected(NO_PYTHON, stdout="")
        if sys.platform == "darwin":
            # Apple's own Python is too old, and without the tools it opens a window.
            return
        self.play("xcode-select", '[ "$*" = -p ] && echo /Library/Developer')
        stdout, stderr = self.run_script("preview")
        self.assertEqual(stderr, "")
        self.assertTrue(stdout.endswith(PREVIEW_ONLY))

    @unittest.skipUnless(
        sys.platform == "darwin" and os.environ.get("GOBLINS_REAL_PYTHON"),
        "Set GOBLINS_REAL_PYTHON on a Mac with Apple silicon to load 23 MB",
    )
    def test_the_real_file_runs_on_a_mac(self):
        for tool in ("uname", "sysctl", "openssl"):
            (self.tools / tool).unlink()
        self.environment["PATH"] += ":/usr/bin:/usr/sbin:/bin"
        # Only this release of Goblins comes from the played GitHub.
        self.play(
            "curl",
            f"""for address do :; done
case $address in
    */goblins-t3/*) exec /usr/bin/curl "$@" ;;
esac
unset http_proxy https_proxy CURL_CA_BUNDLE
echo real >>'{self.temporary.with_name("real")}'
exec /usr/bin/curl "$@\"""",
        )
        self.script = self.source
        for _ in range(2):
            self.run_script()
        self.assertEqual(self.temporary.with_name("real").read_text(), "real\n")
        shown = subprocess.run(
            [self.place / "bin/python3", "-I", "-B", "-c"]
            + ["import ctypes, sqlite3, ssl, sys; print(sys.version.split()[0], sys.prefix)"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        self.assertEqual(shown.stdout, f"3.13.18 {self.place}\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
