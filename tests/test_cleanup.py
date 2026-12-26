"""Remove only finished work copies and check moved files before deleting them."""

import json
import os
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from goblins import fallback

HELPER = ROOT / "goblins/fallback.py"
REMOTE_ADDRESS = fallback._remote_address
COPIES = ("finished", "unsaved", "local", "program", "chat", "secret", "linked")
CACHE_TAG = "Signature: 8a477f597d28d172789f06886806bc55"
RUFF_NUMBER = "10644010851893067547"
# What the tools really write into their caches.
WRITTEN_BY_TOOLS = {
    ".pytest_cache": {
        ".gitignore": "# Created by pytest automatically.\n*\n",
        "CACHEDIR.TAG": f"{CACHE_TAG}\n"
        "# This file is a cache directory tag created by pytest.\n"
        "# For information about cache directory tags, see:\n"
        "#\thttps://bford.info/cachedir/spec.html\n",
        "README.md": "# pytest cache directory #\n\n"
        "This directory contains data from the pytest's cache plugin,\n"
        "which provides the `--lf` and `--ff` options, as well as the `cache` fixture.\n\n"
        "**Do not** commit this to version control.\n\n"
        "See [the docs](https://docs.pytest.org/en/stable/how-to/cache.html) for more information.\n",
        "v/cache/lastfailed": '{\n  "test_cart.py::test_total[\\"a\\"]": true\n}',
        "v/cache/nodeids": '[\n  "test_cart.py::test_tax",\n  "test_cart.py::test_total[\\"a\\"]"\n]',
        "v/cache/stepwise": "[]",
    },
    ".ruff_cache": {
        ".gitignore": "# Automatically created by ruff.\n*\n",
        "CACHEDIR.TAG": CACHE_TAG,
    },
}


def ruff_data(folder):
    """What Ruff writes about a folder: its path, and near the end the path's length and the way back."""
    path = str(folder).encode()
    data = path + b"cart.py" + bytes(5)
    # Two bits between the parts of the length say that the path lies elsewhere.
    length = len(path) >> 6 << 8 | 0b10 << 6 | len(path) & 63
    return data + struct.pack("<Ii", length, -len(data)) + bytes(12)


def git(folder, *arguments):
    return subprocess.run(
        ["git", "-C", str(folder), *arguments],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout


def github_origin(repo, remote):
    if remote == "origin":
        return "https://github.com/example/main.git"
    return REMOTE_ADDRESS(repo, remote)


def files(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


class LeftoverTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(os.path.realpath(temporary.name))
        config = self.base / "gitconfig"
        config.write_text("", encoding="utf-8")
        environment = mock.patch.dict(
            os.environ,
            {
                "GIT_CONFIG_GLOBAL": str(config),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.main = self.base / "main"
        self.main.mkdir()
        origin = self.base / "origin.git"
        git(self.base, "init", "-q", "--bare", str(origin))
        git(self.main, "init", "-q")
        git(self.main, "checkout", "-q", "-b", "main")
        (self.main / ".gitignore").write_text(
            "node_modules/\n.next/\n.env\n", encoding="utf-8"
        )
        (self.main / "app.txt").write_text("app\n", encoding="utf-8")
        git(self.main, "add", ".")
        git(self.main, "commit", "-q", "-m", "start")
        # The remote is a local folder that the address check calls GitHub.
        git(self.main, "remote", "add", "origin", str(origin))
        git(self.main, "push", "-q", "origin", "main")
        address = mock.patch.object(
            fallback, "_remote_address", side_effect=github_origin
        )
        address.start()
        self.addCleanup(address.stop)
        package = self.main / "node_modules/package"
        package.mkdir(parents=True)
        (package / "index.js").write_text("module.exports = 1\n", encoding="utf-8")
        (package / "README.md").write_text("Package\n", encoding="utf-8")
        self.modules = files(self.main / "node_modules")

        self.copies = {}
        for name in COPIES:
            path = self.base / "copies" / name
            git(self.main, "worktree", "add", "-q", "--detach", str(path), "main")
            self.copies[name] = path
        build = self.copies["finished"] / ".next/cache"
        build.mkdir(parents=True)
        (build / "page.js").write_bytes(b"x" * 4096)
        (self.copies["unsaved"] / "app.txt").write_text("edit\n", encoding="utf-8")
        local = self.copies["local"]
        (local / "new.txt").write_text("new\n", encoding="utf-8")
        git(local, "add", "new.txt")
        git(local, "commit", "-q", "-m", "only here")
        (self.copies["secret"] / ".env").write_text("TOKEN=1\n", encoding="utf-8")
        self.link_directory(
            self.copies["linked"] / "node_modules", self.main / "node_modules"
        )
        self.record = self.base / "inbox.json"

    def link_directory(self, alias, target):
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(alias))
        else:
            alias.symlink_to(target, target_is_directory=True)

    @contextmanager
    def hold(self, folder):
        with subprocess.Popen(
            [sys.executable, "-c", "print(flush=True); input()"],
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as process:
            process.stdout.readline()
            try:
                yield
            finally:
                process.communicate(b"\n")

    def check(self, *, copies=COPIES):
        with self.hold(self.copies["program"]):
            return fallback.leftovers(
                self.record,
                self.main,
                [self.copies[name] for name in copies],
                [self.copies["chat"]],
            )

    def states(self, result):
        named = {os.path.normcase(path): name for name, path in self.copies.items()}
        return {
            named[os.path.normcase(os.path.realpath(copy["path"]))]: (
                copy["state"],
                copy["reason"],
            )
            for copy in result["copies"]
        }

    def assert_kept(self, states):
        reasons = {
            "unsaved": "unsaved changes",
            "local": "commit only on this machine",
            "program": "a program uses it",
            "chat": "a chat uses it",
            "secret": ".env",
        }
        for name, reason in reasons.items():
            state, text = states[name]
            self.assertEqual(state, "kept", name)
            self.assertIn(reason, text, name)
            self.assertTrue(self.copies[name].is_dir(), name)

    def test_cleanup_removes_only_finished_and_linked_copies(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")

        result = self.check()

        states = self.states(result)
        self.assertEqual(states["finished"], ("removed", None))
        self.assertEqual(states["linked"], ("removed", None))
        self.assert_kept(states)
        self.assertFalse(self.copies["finished"].exists())
        self.assertFalse(self.copies["linked"].exists())
        self.assertEqual(files(self.main / "node_modules"), self.modules)
        self.assertGreaterEqual(result["freed"], 4096)
        self.assertEqual(result["cleanup"], "on")
        listed = git(self.main, "worktree", "list", "--porcelain")
        for name in COPIES:
            self.assertEqual(
                self.copies[name].as_posix() in listed.replace("\\", "/"),
                name not in ("finished", "linked"),
                name,
            )

    def test_cleanup_off_lists_and_removes_nothing(self):
        for record in (None, {"private": True}, {"cleanup": False}):
            with self.subTest(record=record):
                if record is not None:
                    self.record.write_text(json.dumps(record), encoding="utf-8")

                result = self.check()

                states = self.states(result)
                self.assertEqual(result["cleanup"], "off")
                self.assertEqual(result["freed"], 0)
                for name in ("finished", "linked"):
                    self.assertEqual(states[name], ("finished", "cleanup is off"))
                    self.assertTrue(self.copies[name].is_dir())
                self.assert_kept(states)
                self.assertEqual(files(self.main / "node_modules"), self.modules)

    def test_an_unnamed_copy_is_listed_but_never_removed(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")

        result = self.check(copies=())

        states = self.states(result)
        self.assertEqual(states["finished"], ("finished", "not named by its owner"))
        self.assertGreaterEqual(
            next(
                copy["bytes"]
                for copy in result["copies"]
                if copy["state"] == "finished"
            ),
            0,
        )
        for path in self.copies.values():
            self.assertTrue(path.is_dir())

    def test_an_unreachable_remote_keeps_every_copy(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        git(self.main, "remote", "set-url", "origin", str(self.base / "missing.git"))

        states = self.states(self.check())

        for name in ("finished", "linked"):
            self.assertEqual(states[name][0], "kept")
            self.assertIn("GitHub could not be checked", states[name][1])
            self.assertTrue(self.copies[name].is_dir())

    def test_command_prints_the_list_and_rejects_a_broken_record(self):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(HELPER),
                "leftovers",
                str(self.record),
                str(self.main),
                "--copy",
                str(self.copies["finished"]),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        listed = json.loads(result.stdout)
        self.assertEqual(listed["cleanup"], "off")
        self.assertTrue(self.copies["finished"].is_dir())
        self.record.write_text(json.dumps({"cleanup": "yes"}), encoding="utf-8")
        broken = subprocess.run(
            [
                sys.executable,
                "-B",
                str(HELPER),
                "leftovers",
                str(self.record),
                str(self.main),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertNotEqual(broken.returncode, 0)
        self.assertIn("cleanup must be true or false", broken.stderr)
        self.assertTrue(self.copies["finished"].is_dir())

    def add_copy(self, name):
        path = self.base / "copies" / name
        git(self.main, "worktree", "add", "-q", "--detach", str(path), "main")
        return path

    def remove_one(self, path):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        return self.entry(fallback.leftovers(self.record, self.main, [path], []), path)

    def entry(self, result, path):
        return next(
            copy
            for copy in result["copies"]
            if os.path.normcase(os.path.realpath(copy["path"]))
            == os.path.normcase(os.path.realpath(path))
        )

    def test_a_committed_link_to_an_outside_folder_is_left_to_git(self):
        outside = self.base / "outside"
        (outside / "keep.txt").parent.mkdir()
        (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
        git(self.main, "config", "core.symlinks", "true")
        target = self.blob(
            os.path.relpath(outside, self.base / "copies/x").replace("\\", "/")
        )
        git(
            self.main, "update-index", "--add", "--cacheinfo", f"120000,{target},shared"
        )
        git(self.main, "commit", "-q", "-m", "share a folder")
        git(self.main, "push", "-q", "origin", "main")
        copy = self.add_copy("committed-link")

        kept = self.remove_one(copy)

        self.assertEqual(kept["state"], "removed", kept["reason"])
        self.assertFalse(copy.exists())
        self.assertEqual((outside / "keep.txt").read_text("utf-8"), "keep\n")

    def blob(self, text):
        return (
            subprocess.run(
                ["git", "-C", str(self.main), "hash-object", "-w", "--stdin"],
                input=text.encode(),
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .strip()
        )

    def test_a_copy_with_a_submodule_is_kept_with_its_links(self):
        first = git(self.main, "rev-parse", "main").strip()
        git(self.main, "update-index", "--add", "--cacheinfo", f"160000,{first},sub")
        git(self.main, "commit", "-q", "-m", "add a submodule")
        git(self.main, "push", "-q", "origin", "main")
        copy = self.add_copy("submodule")
        self.link_directory(copy / "node_modules", self.main / "node_modules")

        kept = self.remove_one(copy)

        self.assertEqual((kept["state"], kept["reason"]), ("kept", "has submodules"))
        self.assertTrue(os.path.lexists(copy / "node_modules"))
        self.assertEqual(files(self.main / "node_modules"), self.modules)

    def test_a_git_timeout_keeps_the_copy_and_still_prints_a_list(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        run = subprocess.run
        removals = []

        def slow_status(command, *arguments, **options):
            if "status" in command:
                raise subprocess.TimeoutExpired(command, options.get("timeout"))
            if "remove" in command:
                removals.append(options.get("timeout"))
            return run(command, *arguments, **options)

        with mock.patch.object(fallback.subprocess, "run", slow_status):
            result = fallback.leftovers(
                self.record, self.main, [self.copies["finished"]], []
            )

        states = self.states(result)
        self.assertEqual(states["finished"], ("kept", "git status timed out"))
        self.assertTrue(self.copies["finished"].is_dir())
        self.assertEqual(removals, [])

    def test_removal_has_no_time_limit(self):
        run = subprocess.run
        limits = []

        def record_limit(command, *arguments, **options):
            if "remove" in command:
                limits.append(options.get("timeout"))
            return run(command, *arguments, **options)

        with mock.patch.object(fallback.subprocess, "run", record_limit):
            self.assertEqual(
                self.remove_one(self.copies["finished"])["state"], "removed"
            )

        self.assertEqual(limits, [None])

    def test_a_commit_only_in_the_copy_history_keeps_it(self):
        copy = self.copies["finished"]
        (copy / "lost.txt").write_text("lost\n", encoding="utf-8")
        git(copy, "add", "lost.txt")
        git(copy, "commit", "-q", "-m", "only here")
        git(copy, "checkout", "-q", "--detach", "main")

        kept = self.remove_one(copy)

        self.assertEqual(
            (kept["state"], kept["reason"]),
            ("kept", "rewritten history only on this machine"),
        )

    def test_changes_hidden_from_git_status_keep_the_copy(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag=flag):
                copy = self.add_copy("hidden" + flag)
                (copy / "app.txt").write_text("hidden edit\n", encoding="utf-8")
                git(copy, "update-index", flag, "app.txt")

                kept = self.remove_one(copy)

                self.assertEqual(
                    (kept["state"], kept["reason"]),
                    ("kept", "changes hidden from git status"),
                )

    def test_a_secret_inside_build_output_keeps_the_copy(self):
        copy = self.copies["finished"]
        (copy / ".next/.env.local").write_text("TOKEN=1\n", encoding="utf-8")

        kept = self.remove_one(copy)

        self.assertEqual(kept["state"], "kept")
        self.assertIn(".next/.env.local", kept["reason"])

    def add_folder_that_ignores_itself(self, copy, name):
        """A cache as its tool writes it, or any other folder."""
        other = {".gitignore": "*\n", "v/result": "x\n"}
        self.write_files(copy / name, WRITTEN_BY_TOOLS.get(Path(name).name, other))
        if name == ".ruff_cache":
            data = {f"0.16.0/{RUFF_NUMBER}": ruff_data(copy / "api")}
            self.write_files(copy / name, data)

    def write_files(self, folder, contents):
        for name, content in contents.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                (folder / name).write_bytes(content)
            else:
                (folder / name).write_text(content, encoding="utf-8")

    def test_tool_caches_do_not_keep_a_copy_unless_they_hold_a_secret(self):
        # The repository ignores neither folder, so Git lists their content one by one.
        (self.main / "api").mkdir()
        (self.main / "api/server.txt").write_text("server\n", encoding="utf-8")
        git(self.main, "add", "api")
        git(self.main, "commit", "-q", "-m", "add server")
        git(self.main, "push", "-q", "origin", "main")
        for name in (".ruff_cache", "api/.pytest_cache"):
            label = name.replace(".", "-").replace("/", "-")
            with self.subTest(name=name):
                copy = self.add_copy("cache" + label)
                self.add_folder_that_ignores_itself(copy, name)
                self.assertEqual(self.remove_one(copy)["state"], "removed")
            for secret in (".env", "v/server.key"):
                with self.subTest(name=name, secret=secret):
                    copy = self.add_copy("secret" + label + secret.replace("/", "-"))
                    self.add_folder_that_ignores_itself(copy, name)
                    self.write_files(copy / name, {secret: "TOKEN=1\n"})
                    kept = self.remove_one(copy)
                    self.assertEqual(kept["state"], "kept")
                    self.assertIn(f"{name}/{secret}", kept["reason"])

    def test_a_file_of_a_person_in_a_tool_cache_keeps_the_copy(self):
        exclude = self.main / ".git/info/exclude"
        exclude.parent.mkdir(exist_ok=True)
        notes = "Call the bank.\n"
        own_files = {
            ".pytest_cache": {
                "README.md": WRITTEN_BY_TOOLS[".pytest_cache"]["README.md"] + notes,
                "notes.md": notes,
                "v/cache/nodeids": notes,
            },
            ".ruff_cache": {
                f"0.16.0/{RUFF_NUMBER}": notes,
                "2026.12.25/001": notes,
                # Windows saves some text with a zero byte after every letter.
                "2026.12.25/20261225174500123": "\0".join(notes),
            },
        }
        for name, own in own_files.items():
            # Git names the whole folder only if the repository ignores it.
            for rule in ("", f"{name}/\n"):
                with self.subTest(name=name, rule=rule):
                    exclude.write_text(rule, encoding="utf-8")
                    copy = self.add_copy(f"own{name.replace('.', '-')}{len(rule)}")
                    self.add_folder_that_ignores_itself(copy, name)
                    self.write_files(copy / name, own)

                    kept = self.remove_one(copy)

                    self.assertEqual(kept["state"], "kept")
                    named = ", ".join(f"{name}/{file}" for file in own)
                    self.assertEqual(kept["reason"], f"unusual ignored files: {named}")

    def test_an_archive_of_a_person_in_a_ruff_cache_keeps_the_copy(self):
        for index, folder in enumerate(("2026.12.25", "0.16.0")):
            for start in ("./", "in full: "):
                with self.subTest(folder=folder, start=start):
                    copy = self.add_copy(f"archive-{index}-{len(start)}")
                    self.add_folder_that_ignores_itself(copy, ".ruff_cache")
                    name = f".ruff_cache/{folder}/20261225174500123"
                    draft = str(copy / "draft.txt") if start != "./" else "./draft.txt"
                    entry = tarfile.TarInfo(draft)
                    entry.size = 6
                    (copy / name).parent.mkdir(exist_ok=True)
                    with tarfile.open(copy / name, "w") as archive:
                        archive.addfile(entry, BytesIO(b"draft\n"))

                    kept = self.remove_one(copy)

                    self.assertEqual(kept["state"], "kept")
                    self.assertEqual(kept["reason"], f"unusual ignored files: {name}")

    def test_ruff_data_counts_only_when_it_names_a_folder_of_the_copy(self):
        path = str(self.main).encode()
        name = f".ruff_cache/0.16.0/{RUFF_NUMBER}"
        for label, content in (
            ("a folder beside it", ruff_data(f"{self.main}-old")),
            ("the folder above it", ruff_data(self.base)),
            ("text after the data", ruff_data(self.main) + b"Call the bank.\n"),
            ("a wrong length", bytes([len(path) - 1]) + path + b"\0"),
            ("text that names it", bytes([len(path)]) + path + b" is broken\n"),
            ("a relative path", b"\x03api\0"),
            ("nothing", b""),
        ):
            with self.subTest(label=label):
                self.write_files(self.main, {name: content})
                self.assertFalse(fallback._is_tool_output(self.main, name))

    def test_caches_of_other_tool_versions_are_recognized(self):
        pytest_files = WRITTEN_BY_TOOLS[".pytest_cache"]
        path = str(self.main).encode()
        deep = str(self.main / "a" / ("b" * 250)).encode()
        for name, content in (
            (".pytest_cache/.gitignore", "# Created by pytest automatically.\n*"),
            (
                ".pytest_cache/CACHEDIR.TAG",
                pytest_files["CACHEDIR.TAG"].replace("https://", "http://www."),
            ),
            (
                "api/.pytest_cache/README.md",
                pytest_files["README.md"].replace("stable/how-to", "latest"),
            ),
            (
                ".pytest_cache/v/cache/stepwise",
                '{\n  "last_failed": null,\n  "last_test_count": 12,\n'
                '  "last_cache_date_str": "2026-12-25T17:45:00.123456"\n}',
            ),
            (".ruff_cache/.gitignore", "*"),
            (f".ruff_cache/0.9.0/{RUFF_NUMBER}", struct.pack("<Q", len(path)) + path + b"\0"),
            (f".ruff_cache/0.14.0/{RUFF_NUMBER}", bytes([len(path)]) + path + b"\0"),
            (f".ruff_cache/0.15.0/{RUFF_NUMBER}", struct.pack("<BH", 251, len(deep)) + deep + b"\0"),
            (f".ruff_cache/0.16.0/{RUFF_NUMBER}", ruff_data(self.main)),
            (f"api/.ruff_cache/0.16.0/{RUFF_NUMBER}", ruff_data((self.main / "api").as_posix())),
            (f".ruff_cache/0.17.7/{RUFF_NUMBER}", ruff_data(deep.decode())),
        ):
            with self.subTest(name=name):
                self.write_files(self.main, {name: content})
                self.assertTrue(fallback._is_tool_output(self.main, name))

    def test_a_secret_below_node_modules_in_a_tool_cache_keeps_the_copy(self):
        # Git lists a folder in a cache on its own once the cache has a committed file.
        caches = (".ruff_cache", ".pytest_cache")
        for name in caches:
            (self.main / name).mkdir()
            (self.main / name / ".gitignore").write_text("*\n", encoding="utf-8")
            git(self.main, "add", "-f", f"{name}/.gitignore")
        git(self.main, "commit", "-q", "-m", "commit both caches")
        git(self.main, "push", "-q", "origin", "main")
        for name in caches:
            with self.subTest(name=name):
                copy = self.add_copy("packages" + name.replace(".", "-"))
                secret = f"{name}/node_modules/server.key"
                (copy / secret).parent.mkdir()
                (copy / secret).write_text("KEY\n", encoding="utf-8")
                kept = self.remove_one(copy)
                self.assertEqual(kept["state"], "kept")
                self.assertIn(secret, kept["reason"])

    def test_ignored_files_in_a_folder_people_also_use_keep_the_copy(self):
        for name in ("build", "dist"):
            with self.subTest(name=name):
                copy = self.add_copy("own-" + name)
                self.add_folder_that_ignores_itself(copy, name)
                kept = self.remove_one(copy)
                self.assertEqual(kept["state"], "kept")
                self.assertIn(f"{name}/v", kept["reason"])

    def test_a_cache_the_repository_ignores_does_not_keep_a_copy(self):
        exclude = self.main / ".git/info/exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text(".ruff_cache/\n", encoding="utf-8")
        copy = self.add_copy("ignored-cache")
        self.add_folder_that_ignores_itself(copy, ".ruff_cache")
        self.assertEqual(self.remove_one(copy)["state"], "removed")

    def test_a_refused_removal_names_a_non_ascii_path_readably(self):
        copy = self.add_copy("caf\u00e9 copy")
        (copy / "untracked.txt").write_text("x\n", encoding="utf-8")

        with mock.patch.object(fallback, "_check_copy", return_value=(None, [], 0)):
            kept = self.remove_one(copy)

        self.assertEqual(kept["state"], "kept")
        self.assertIn("caf\u00e9 copy", kept["reason"])
        self.assertTrue(copy.is_dir())

    def test_an_unreadable_build_folder_keeps_that_copy_and_reports_the_rest(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        late = self.add_copy("zz-unreadable")
        (late / ".next/cache").mkdir(parents=True)
        walk = fallback._walk

        def unreadable(root):
            if Path(root).name == ".next" and Path(root).parent == late:
                raise PermissionError(13, "Access is denied", str(root))
            yield from walk(root)

        with mock.patch.object(fallback, "_walk", unreadable):
            result = fallback.leftovers(
                self.record, self.main, [self.copies["finished"], late], []
            )

        states = {
            os.path.basename(copy["path"]): (copy["state"], copy["reason"])
            for copy in result["copies"]
        }
        self.assertEqual(states["finished"], ("removed", None))
        self.assertEqual(
            states["zz-unreadable"], ("kept", "files could not be checked")
        )
        self.assertTrue(late.is_dir())

    @unittest.skipUnless(os.name == "nt", "Windows refuses to delete an open file")
    def test_a_file_held_open_keeps_the_copy_whole(self):
        copy = self.copies["finished"]
        held = copy / ".next/cache/page.js"
        with open(held, "rb"):
            kept = self.remove_one(copy)
            self.assertEqual(
                (kept["state"], kept["reason"]),
                ("kept", "a program has a file open in it"),
            )
            self.assertEqual(files(copy)[".next/cache/page.js"], b"x" * 4096)
        self.assertIn(
            copy.as_posix(), git(self.main, "worktree", "list").replace("\\", "/")
        )

    @unittest.skipUnless(os.name == "nt", "Windows refuses to delete an open file")
    def test_a_partial_removal_is_reported_with_its_path(self):
        copy = self.copies["finished"]
        with (
            open(copy / ".next/cache/page.js", "rb"),
            mock.patch.object(fallback, "_is_held_open", return_value=False),
        ):
            kept = self.remove_one(copy)

        self.assertEqual(kept["state"], "partly removed")
        self.assertIn(str(copy), kept["reason"])

    def test_secrets_with_other_names_inside_build_output_keep_the_copy(self):
        for name in (
            "id_rsa",
            "credentials.json",
            "secrets.yml",
            ".npmrc",
            ".netrc",
            ".pgpass",
            "vault.kdbx",
            "release.jks",
            "app.keystore",
            "AuthKey.p8",
        ):
            with self.subTest(name=name):
                copy = self.add_copy("secret-" + name.replace(".", "-"))
                (copy / ".next").mkdir()
                (copy / ".next" / name).write_text("x\n", encoding="utf-8")

                kept = self.remove_one(copy)

                self.assertEqual(kept["state"], "kept")
                self.assertIn(f".next/{name}", kept["reason"])
        copy = self.add_copy("public-key")
        (copy / ".next").mkdir()
        (copy / ".next/id_rsa.pub").write_text("ssh-rsa x\n", encoding="utf-8")
        self.assertEqual(self.remove_one(copy)["state"], "removed")

    def test_only_a_github_remote_counts_as_published(self):
        mirror = self.base / "mirror.git"
        git(self.base, "init", "-q", "--bare", str(mirror))
        git(self.main, "remote", "add", "mirror", str(mirror))
        git(self.main, "push", "-q", "mirror", "main")
        git(self.main, "remote", "remove", "origin")

        kept = self.remove_one(self.copies["finished"])

        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "not published on GitHub")
        )

    def test_a_busy_main_checkout_does_not_keep_copies_inside_it(self):
        copy = self.main / ".copies/inner"
        git(self.main, "worktree", "add", "-q", "--detach", str(copy), "main")
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")

        result = fallback.leftovers(self.record, self.main, [copy], [self.main])

        inner = next(
            item for item in result["copies"] if item["path"].endswith("inner")
        )
        self.assertEqual(inner["state"], "removed")

    def test_programs_are_read_again_just_before_removal(self):
        copy = self.copies["finished"]
        readings = iter(
            [(set(), True), ({os.path.normcase(os.path.realpath(copy))}, True)]
        )

        with mock.patch.object(fallback, "_program_paths", lambda: next(readings)):
            kept = self.remove_one(copy)

        self.assertEqual((kept["state"], kept["reason"]), ("kept", "a program uses it"))
        self.assertTrue(copy.is_dir())

    def test_the_only_copy_of_uncommitted_or_untracked_files_is_never_removed(self):
        for name, change in (("untracked", "new.md"), ("uncommitted", "app.txt")):
            with self.subTest(name=name):
                copy = self.add_copy("only-" + name)
                (copy / change).write_text("only here\n", encoding="utf-8")

                kept = self.remove_one(copy)

                self.assertEqual(
                    (kept["state"], kept["reason"]), ("kept", "unsaved changes")
                )
                self.assertEqual((copy / change).read_text("utf-8"), "only here\n")

    def test_the_only_copy_of_a_branch_is_never_removed(self):
        copy = self.base / "copies/only-branch"
        git(
            self.main,
            "worktree",
            "add",
            "-q",
            "-b",
            "work/only-here",
            str(copy),
            "main",
        )
        (copy / "feature.txt").write_text("feature\n", encoding="utf-8")
        git(copy, "add", "feature.txt")
        subprocess.run(
            ["git", "-C", str(copy), "commit", "-q", "-m", "old work"],
            env=dict(
                os.environ,
                GIT_COMMITTER_DATE="2020-01-01T00:00:00",
                GIT_AUTHOR_DATE="2020-01-01T00:00:00",
            ),
            check=True,
            capture_output=True,
        )

        kept = self.remove_one(copy)

        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "commit only on this machine")
        )
        self.assertTrue((copy / "feature.txt").is_file())

    def test_the_only_copy_of_a_commit_is_never_removed(self):
        copy = self.add_copy("only-commit")
        (copy / "commit.txt").write_text("commit\n", encoding="utf-8")
        git(copy, "add", "commit.txt")
        git(copy, "commit", "-q", "-m", "detached work")

        kept = self.remove_one(copy)

        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "commit only on this machine")
        )
        self.assertTrue((copy / "commit.txt").is_file())

    def test_cleanup_shows_its_list_before_removing_anything(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        events = []
        remove = fallback._remove

        def record_removal(repo, copy, links):
            events.append(("remove", os.path.basename(str(copy))))
            remove(repo, copy, links)

        with mock.patch.object(fallback, "_remove", record_removal):
            fallback.leftovers(
                self.record,
                self.main,
                [self.copies["finished"], self.copies["linked"]],
                [],
                announce=lambda plan: events.append(("list", plan)),
            )

        self.assertEqual(events[0][0], "list")
        planned = {
            os.path.basename(copy["path"]): copy["state"]
            for copy in events[0][1]["copies"]
        }
        self.assertEqual(planned["finished"], "to remove")
        self.assertEqual(planned["unsaved"], "kept")
        self.assertEqual([event[0] for event in events[1:]], ["remove", "remove"])

    def run_command(self, *arguments):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            fallback.main(["leftovers", str(self.record), str(self.main), *arguments])
        return json.loads(output.getvalue()), errors.getvalue()

    def test_the_command_prints_the_list_before_it_removes(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")

        _, errors = self.run_command("--copy", str(self.copies["finished"]))

        self.assertIn("Cleanup plan:", errors)
        self.assertIn(f"to remove: {self.copies['finished']}", errors)
        self.assertIn("kept (unsaved changes):", errors)
        self.assertFalse(self.copies["finished"].exists())

    def test_the_plan_says_when_other_users_programs_were_not_checked(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")

        for is_complete, said in ((False, True), (True, False)):
            with (
                self.subTest(is_complete=is_complete),
                mock.patch.object(
                    fallback, "_program_paths", return_value=(set(), is_complete)
                ),
            ):
                result, errors = self.run_command()

                self.assertEqual(
                    "Other users' programs could not be checked." in errors, said
                )
                self.assertEqual(
                    result["programs"],
                    "checked"
                    if is_complete
                    else "other users' programs could not be checked",
                )

    @unittest.skipUnless(
        os.name != "nt" and Path("/proc/self/cwd").exists(), "reads /proc"
    )
    def test_programs_of_other_users_are_counted_as_not_checked(self):
        def refuse(path):
            raise PermissionError(path)

        with mock.patch.object(fallback.os, "readlink", refuse):
            paths, is_complete = fallback._program_paths()

        self.assertEqual(paths, set())
        self.assertFalse(is_complete)

    def pushed_branch_copy(self, name, text, *, conflict=None):
        copy = self.base / "copies" / name
        git(self.main, "worktree", "add", "-q", "-b", f"work/{name}", str(copy), "main")
        (copy / "app.txt").write_text(text, encoding="utf-8")
        git(copy, "commit", "-q", "-am", f"work on {name}")
        git(copy, "push", "-q", "origin", f"work/{name}")
        if conflict:
            (self.main / "app.txt").write_text(conflict, encoding="utf-8")
            git(self.main, "commit", "-q", "-am", "main moves on")
            git(self.main, "push", "-q", "origin", "main")
        return copy

    def branches(self):
        with mock.patch.object(
            fallback, "_pull_requests", return_value={"open": [], "merged": []}
        ):
            listed = fallback.unshipped(self.main)["branches"]
        return {branch["branch"]: branch["state"] for branch in listed}

    def test_a_clean_pushed_copy_goes_even_when_its_work_is_not_live(self):
        for name, conflict, state in (
            ("pushed", None, "not live"),
            ("conflict", "our change\n", "unclear"),
        ):
            with self.subTest(state=state):
                copy = self.pushed_branch_copy(
                    name, f"{name} change\n", conflict=conflict
                )

                removed = self.remove_one(copy)

                self.assertEqual(
                    (removed["state"], removed["reason"]), ("removed", None)
                )
                self.assertFalse(copy.exists())
                self.assertEqual(self.branches()[f"work/{name}"], state)

    def test_a_detached_copy_stays_unless_its_work_is_live(self):
        for name, pushed_to, pulls, state, reason in (
            (
                "detached",
                "work/detached",
                "none",
                "kept",
                "no branch here holds it and its work is not live",
            ),
            (
                "reviewed",
                "work/reviewed",
                "open",
                "kept",
                "no branch here holds it and its work is in a pull request",
            ),
            (
                "unread",
                "work/unread",
                None,
                "kept",
                "no branch here holds it and it is unclear whether its work is live",
            ),
            ("landed", "main", "none", "removed", None),
        ):
            with self.subTest(name=name):
                copy = self.add_copy(name)
                (copy / "app.txt").write_text(f"{name} change\n", encoding="utf-8")
                git(copy, "commit", "-q", "-am", f"work on {name}")
                git(copy, "push", "-q", "origin", f"HEAD:refs/heads/{pushed_to}")
                head = git(copy, "rev-parse", "HEAD").strip()
                found = {
                    "none": {"open": [], "merged": []},
                    "open": {
                        "open": [{"headRefOid": head, "baseRefName": "main"}],
                        "merged": [],
                    },
                    None: None,
                }[pulls]

                with mock.patch.object(fallback, "_pull_requests", return_value=found):
                    entry = self.remove_one(copy)

                self.assertEqual((entry["state"], entry["reason"]), (state, reason))
                self.assertEqual(copy.is_dir(), state == "kept")
        # unshipped lists only local branches, so nothing else would list it.
        self.assertNotIn("work/detached", self.branches())

    def test_work_only_in_a_pushed_copy_keeps_it(self):
        def extra_commit(copy):
            (copy / "extra.txt").write_text("extra\n", encoding="utf-8")
            git(copy, "add", "extra.txt")
            git(copy, "commit", "-q", "-m", "only here")

        def commit_in_history(copy):
            extra_commit(copy)
            git(copy, "reset", "-q", "--hard", "HEAD~1")

        def copy_ref(copy):
            unique = git(
                copy, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "kept"
            ).strip()
            git(copy, "update-ref", "refs/worktree/keep", unique)

        for change, reason in (
            (extra_commit, "commit only on this machine"),
            (commit_in_history, "rewritten history only on this machine"),
            (copy_ref, "a ref only in this copy"),
        ):
            with self.subTest(reason=reason):
                copy = self.pushed_branch_copy(change.__name__, "pushed change\n")
                change(copy)

                kept = self.remove_one(copy)

                self.assertEqual((kept["state"], kept["reason"]), ("kept", reason))
                self.assertTrue(copy.is_dir())

    def test_a_pushed_copy_stays_when_github_cannot_vouch_for_it(self):
        origin = str(self.base / "origin.git")
        for change, undo, reason in (
            (
                ("remote", "rename", "origin", "elsewhere"),
                ("remote", "rename", "elsewhere", "origin"),
                "not published on GitHub",
            ),
            (
                ("remote", "set-url", "origin", str(self.base / "gone.git")),
                ("remote", "set-url", "origin", origin),
                "GitHub could not be checked",
            ),
        ):
            with self.subTest(reason=reason):
                copy = self.pushed_branch_copy(change[1], "pushed change\n")
                git(self.main, *change)

                kept = self.remove_one(copy)

                git(self.main, *undo)
                self.assertEqual((kept["state"], kept["reason"]), ("kept", reason))
                self.assertTrue(copy.is_dir())

    def test_a_copy_pushed_only_to_another_host_is_kept(self):
        mirror = self.base / "mirror.git"
        git(self.base, "init", "-q", "--bare", str(mirror))
        git(self.main, "remote", "add", "mirror", str(mirror))
        copy = self.base / "copies/mirrored"
        git(
            self.main, "worktree", "add", "-q", "-b", "work/mirrored", str(copy), "main"
        )
        (copy / "app.txt").write_text("mirrored change\n", encoding="utf-8")
        git(copy, "commit", "-q", "-am", "work on mirrored")
        git(copy, "push", "-q", "-u", "mirror", "work/mirrored")

        kept = self.remove_one(copy)

        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "commit only on this machine")
        )
        self.assertTrue(copy.is_dir())

    def test_a_github_branch_deleted_after_the_plan_keeps_the_copy(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        copy = self.pushed_branch_copy("deleted", "deleted change\n")
        planned = []

        def delete_on_github(plan):
            planned.extend(entry["state"] for entry in plan["copies"])
            git(self.main, "push", "-q", "origin", "--delete", "work/deleted")

        result = fallback.leftovers(
            self.record, self.main, [copy], [], announce=delete_on_github
        )

        self.assertIn("to remove", planned)
        kept = self.entry(result, copy)
        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "commit only on this machine")
        )
        self.assertTrue((copy / "app.txt").is_file())

    def test_an_address_rewritten_away_from_github_is_not_github(self):
        github = "https://github.com/example/main.git"
        git(self.main, "remote", "set-url", "origin", github)
        self.assertEqual(REMOTE_ADDRESS(self.main, "origin"), github)
        local = (self.base / "origin.git").as_posix()
        git(self.main, "config", f"url.{local}.insteadOf", github)

        with mock.patch.object(fallback, "_remote_address", REMOTE_ADDRESS):
            kept = self.remove_one(self.copies["finished"])

        self.assertEqual(REMOTE_ADDRESS(self.main, "origin"), local)
        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "not published on GitHub")
        )

    def test_a_commit_made_after_the_plan_keeps_the_copy(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        copy = self.copies["finished"]

        def commit_meanwhile(plan):
            (copy / "late.txt").write_text("late\n", encoding="utf-8")
            git(copy, "add", "late.txt")
            git(copy, "commit", "-q", "-m", "made after the plan")

        result = fallback.leftovers(
            self.record, self.main, [copy], [], announce=commit_meanwhile
        )

        self.assertEqual(
            self.states(result)["finished"], ("kept", "changed since the plan")
        )
        self.assertTrue((copy / "late.txt").is_file())

    def test_a_ref_kept_only_in_one_copy_keeps_it(self):
        copy = self.copies["finished"]
        unique = git(
            copy, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "kept by a ref"
        ).strip()
        git(copy, "update-ref", "refs/worktree/keep", unique)

        kept = self.remove_one(copy)

        self.assertEqual(
            (kept["state"], kept["reason"]), ("kept", "a ref only in this copy")
        )

    def test_a_file_held_open_by_a_program_keeps_the_copy(self):
        copy = self.copies["finished"]
        held = copy / ".next/cache/page.js"
        with subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; f = open(sys.argv[1], 'rb'); print(flush=True); input()",
                str(held),
            ],
            cwd=self.base,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as process:
            process.stdout.readline()
            try:
                kept = self.remove_one(copy)
            finally:
                process.communicate(b"\n")

        self.assertEqual(kept["state"], "kept")
        self.assertIn("program", kept["reason"])
        self.assertTrue(held.is_file())

    def test_the_plan_names_the_links_removed_first(self):
        self.record.write_text(json.dumps({"cleanup": True}), encoding="utf-8")
        plans = []

        fallback.leftovers(
            self.record, self.main, [self.copies["linked"]], [], announce=plans.append
        )

        linked = next(
            entry for entry in plans[0]["copies"] if entry["path"].endswith("linked")
        )
        self.assertEqual(
            [os.path.basename(link) for link in linked["links"]], ["node_modules"]
        )


class MovedFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.source = base / "source"
        self.destination = base / "destination"
        for root in (self.source, self.destination):
            (root / "sub").mkdir(parents=True)
            (root / "a.txt").write_text("a\n", encoding="utf-8")
            (root / "b.txt").write_text("b\n", encoding="utf-8")
            (root / "sub/c.txt").write_text("c\n", encoding="utf-8")

    def run_compare(self):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(HELPER),
                "compare",
                str(self.source),
                str(self.destination),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def test_identical_copy_passes(self):
        result = self.run_compare()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout), {"same": True, "missing": [], "changed": []}
        )

    def test_missing_and_changed_files_fail_the_check(self):
        (self.destination / "sub/c.txt").unlink()
        (self.destination / "b.txt").write_text("B\n", encoding="utf-8")

        result = self.run_compare()

        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            json.loads(result.stdout),
            {"same": False, "missing": ["sub/c.txt"], "changed": ["b.txt"]},
        )
        self.assertTrue((self.source / "sub/c.txt").is_file())

    def test_the_same_folder_is_never_proof_of_a_move(self):
        link = self.source.parent / "link"
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(self.source), str(link))
        else:
            link.symlink_to(self.source, target_is_directory=True)
        places = [self.source, link, self.source / "sub", self.source.parent]
        if os.name == "nt":
            places.append(Path(str(self.source).upper()))
        for place in places:
            with self.subTest(place=place):
                with self.assertRaisesRegex(fallback.FallbackError, "same place"):
                    fallback.compare(self.source, place)
                self.destination = place
                self.assertEqual(self.run_compare().returncode, 1)

    def test_a_file_that_is_the_same_file_counts_as_not_moved(self):
        (self.destination / "a.txt").unlink()
        os.link(self.source / "a.txt", self.destination / "a.txt")

        result = fallback.compare(self.source, self.destination)

        self.assertEqual(result, {"same": False, "missing": ["a.txt"], "changed": []})

    def test_links_are_compared_by_where_they_point(self):
        target = self.source.parent / "target.txt"
        target.write_text("t\n", encoding="utf-8")
        for root in (self.source, self.destination):
            (root / "absolute").symlink_to(target)
            (root / "broken").symlink_to(self.source.parent / "missing.txt")

        self.assertEqual(
            fallback.compare(self.source, self.destination),
            {"same": True, "missing": [], "changed": []},
        )


class CleanupPolicyTests(unittest.TestCase):
    def read(self, name):
        return (ROOT / "goblins" / name).read_text(encoding="utf-8")

    def test_retention_table_and_never_touched_items(self):
        cleanup = self.read("cleanup.md")
        for row in (
            "| Work copy | Until its result is delivered and merged or rejected |",
            "| Build output, test browsers and scratch | Until the worker's final report |",
            "| Proof and screenshots | Until the decision plus 7 days |",
            "| Raw files of a project with its own storage | Move them there |",
        ):
            self.assertIn(row, cleanup)
        self.assertRegex(
            cleanup,
            r"Never touch chats, transcripts, memory, client files, backups, credentials, "
            r"unsaved work or work only on this machine",
        )
        self.assertRegex(
            cleanup, r"T3's 7 days.*settling, which deletes nothing"
        )

    def test_cleanup_keeps_only_what_github_does_not_hold(self):
        finished = self.read("cleanup.md").split("## Remove finished work copies")[1]
        finished = finished.split("\n### ")[0]
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        clean = guide.split("### Clean up finished work\n")[1].split("\n### ")[0]
        notes = guide.split("\n**0.3.0**")[1].split("\n**0.2.6**")[0]
        for name, text in (("cleanup", finished), ("guide", clean), ("notes", notes)):
            with self.subTest(name=name):
                self.assertNotIn("proven live", text)
                self.assertRegex(text, r"even when its work is not live or unclear")
                self.assertRegex(
                    text,
                    r"copy no local branch points at goes only when its work is live",
                )
        for name, text in (("cleanup", finished), ("guide", clean)):
            with self.subTest(name=name):
                self.assertRegex(text, r"GitHub's refs again just before each removal")
                self.assertRegex(text, r"`unshipped` keeps listing")
        self.assertRegex(finished, r"[Oo]ther users' programs.*the plan says so")

    def test_work_copy_paths_come_from_the_tool_that_returns_them(self):
        finished = self.read("cleanup.md").split("## Remove finished work copies")[1]
        finished = finished.split("\n### ")[0]
        for text in (finished, self.read("schedules.md")):
            self.assertRegex(text, r"`worktreePath` in `t3_thread_read`")
            self.assertNotRegex(
                text,
                r"worktree paths[^.\n]*from `t3_thread_list`|_list` worktree paths",
            )

    def test_settling_runs_the_leftover_check_without_force(self):
        finished = self.read("cleanup.md").split("## Remove finished work copies")[1]
        finished = finished.split("\n### ")[0]
        self.assertIn('fallback.py" leftovers', finished)
        self.assertIn("never `--force`", finished)
        self.assertRegex(finished, r"one line.*freed.*skipped")

    def test_setup_asks_once_and_names_the_t3_setting(self):
        setup = self.read("setup.md")
        self.assertRegex(setup, r"`cleanup`.*off until.*yes")
        self.assertIn("`worktreeOnMerge`", setup)
        self.assertIn("`any-local-files`", setup)
        self.assertIn("`worktreeSettledAfterDays`", setup)
        self.assertRegex(setup, r"other modes.*delete ignored files such as `\.env`")

    def test_workers_clean_up_and_reviewers_reuse_copies(self):
        placement = self.read("placement.md")
        self.assertRegex(placement, r"reviewer who only reads.*no install")
        self.assertRegex(placement, r"same work.*reuses its copy at the exact commit")
        self.assertRegex(
            placement, r"fresh, independent `delegate_task`.*existing copy"
        )
        skill = self.read("SKILL.md")
        self.assertRegex(
            skill,
            r"Before the final report.*servers.*build output.*test browsers.*scratch",
        )
        self.assertRegex(skill, r"one cleanup line.*freed.*skipped and why")

    def test_workers_free_temp_folders_on_every_machine(self):
        skill = self.read("SKILL.md")
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        clean = guide.split("### Clean up finished work\n")[1].split("\n### ")[0]
        for name, text in (("skill", skill), ("guide", clean)):
            for rule in (
                r"every machine it ran on",
                r"temp folders it made, also outside its work copy",
                (
                    r"locked on purpose.*read-only files or denied ACLs.*access back"
                    r" in a `finally` or teardown before deleting it, also when"
                    r" (a|the) test fails"
                ),
                r"linked machine.*large files.*work folder on disk.*never `/tmp`",
                r"never `/tmp` or `/dev/shm`",
                r"never the only copy of results or the proof",
                r"only what it made for this finished task.*never the only copy of",
            ):
                with self.subTest(name=name, rule=rule):
                    self.assertRegex(text, rule)
        self.assertIn(
            "| Temp folders it made, on every machine it ran on"
            " | The worker's final report |",
            clean,
        )

    def test_daily_briefing_names_session_temp_folder_sizes_per_machine(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        clean = guide.split("### Clean up finished work\n")[1].split("\n### ")[0]
        for name, text in (
            ("schedules", self.read("schedules.md")),
            ("cleanup", self.read("cleanup.md")),
            ("guide", clean),
        ):
            with self.subTest(name=name):
                self.assertRegex(
                    text,
                    r"one line per machine where helpers ran.*size of the harness's"
                    r" own session temp folders|session temp folders.*`/tmp/claude-<uid>`"
                    r".*one line per machine where helpers ran",
                )
                self.assertRegex(text, r"`/tmp/claude-<uid>`")
                self.assertRegex(
                    text, r"measured read-only by a helper on that machine"
                )
                self.assertRegex(
                    text, r"(?i)removing (them|those folders) comes in a later release"
                )
        self.assertRegex(
            self.read("schedules.md"), r"With none on a machine, add no line for it\.\n"
        )
        self.assertRegex(
            self.read("schedules.md"),
            r"one line per machine where helpers ran[^\n]*removing them comes in a"
            r" later release",
        )

    def test_daily_briefing_reports_finished_copies_in_one_line(self):
        schedules = self.read("schedules.md")
        self.assertRegex(
            schedules, r"(?s)leftovers.*one line.*size.*should have removed"
        )
        self.assertRegex(schedules, r"[Nn]o finished copies.*no line")


if __name__ == "__main__":
    unittest.main()
