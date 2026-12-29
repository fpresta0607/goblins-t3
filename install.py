"""Preview, install, update or remove a reviewed Goblins release offline."""

import argparse
import errno
import json
import os
import re
import shlex
import shutil
import stat
import sys
import time
from base64 import b64decode, b64encode
from contextlib import ExitStack, contextmanager, suppress
from functools import cache
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from zlib import crc32

ROOT = Path(__file__).resolve().parent
PROVIDERS = {
    "codex": (".agents/skills", ".codex/AGENTS.md"),
    "claude-code": (".claude/skills", ".claude/CLAUDE.md"),
}
LEGACY_INSTRUCTIONS = {file for _, file in PROVIDERS.values()}
PROVIDER_TOOLS = {
    "codex": ("Codex", "codex"),
    "claude-code": ("Claude Code", "claude"),
    "antigravity": ("Antigravity", "agy"),
    "cursor": ("Cursor", "cursor-agent"),
    "fx": ("fx", "fx"),
    "kiro": ("Kiro", "kiro-cli"),
    "muse": ("Muse", "muse"),
    "opencode": ("OpenCode", "opencode"),
    "pi": ("Pi", "pi"),
}
CLIENT_ROOTS = {
    "codex": ".codex",
    "claude-code": ".claude",
    "antigravity": ".gemini/antigravity-cli",
    "cursor": ".cursor",
    "fx": ".fx",
    "kiro": ".kiro",
    "muse": ".config/muse",
    "opencode": ".config/opencode",
    "pi": ".pi/agent/skills",
}
LEGACY_ALIASES = (
    ".agents/AGENTS.md",
    ".pi/agent/AGENTS.md",
    ".gemini/GEMINI.md",
    ".gemini/AGENTS.md",
    ".gemini/config/AGENTS.md",
    ".gemini/config/GEMINI.md",
    ".config/opencode/AGENTS.md",
    ".kiro/steering/AGENTS.md",
    ".fx/AGENTS.md",
)
# SHA-256 of LF routing paragraphs without the final newline, v0.1.0 and v0.2.0-2.
RELEASE_RULES = {
    "7cc581627cc2bf29f3935918852c4e0ecd393272a0f485c4c4ab63aeef31bf04",
    "7409fa3313ed50eae30b6964333f70b6d10b918b9bdab5948b1025ffde7b77e6",
}
AUTOPILOT_FILE = "autopilot/SKILL.md"
# What the shortcut was called up to 0.10.0.
LEGACY_AFK = "afk/SKILL.md"
DESIGN_FILE = "goblins-design/SKILL.md"
LEGACY_DESIGN = "rea-design/SKILL.md"
# All published releases from 0.1.0 through 0.2.6 installed the same bytes.
LEGACY_DESIGN_SHA256 = (
    "23f5ed7daa543fb690fb67bdd76857eb14363de9c45c58e0b29ef46850e1fe48"
)
ESSENTIALS = {
    "goblins": ["autopilot"],
    "pocock": [
        "ask-matt",
        "grilling",
        "grill-with-docs",
        "domain-modeling",
        "to-spec",
        "to-tickets",
        "implement-spec",
        "handoff",
        "pr",
        "retro",
    ],
    "tstack": [
        "full-stop",
        "full-send",
        "sol-loop",
        "council",
        "babysit-pr",
        "takeover",
    ],
}
EXTRAS = {
    "pocock": [
        "code-review",
        "codebase-design",
        "diagnosing-bugs",
        "grill-me",
        "implement",
        "improve-codebase-architecture",
        "loop-me",
        "perfect-docs",
        "prototype",
        "research",
        "setup-matt-pocock-skills",
        "software-factory",
        "tdd",
        "teach",
        "to-questionnaire",
        "triage",
        "wait-what",
        "wayfinder",
        "wizard",
        "writing-beats",
        "writing-for-agents",
        "writing-fragments",
        "writing-shape",
    ],
    "tstack": ["catch-up", "file-pr", "leaving-pr-comments", "modernize"],
}
RECEIPT = ".goblins-install.json"
# On a Mac install.sh brings a Python and marks it with its version and checksum.
OWN_PYTHON = ".goblins-python"
PYTHON_MARK = "goblins-python.txt"
# Says what stood here before, from before the first change of a setup until its end.
NOTE = ".goblins-setup.json"
# Files wait in folders of this name, so the next setup knows what a kill has left.
STAGING = f".goblins-setup-{token_hex(8)}"
# Seconds for another setup in the same home, which may ask somebody a question.
LONGEST_WAIT = 60
ROLLBACK_FAILURE = "Could not verify rollback. Check files and receipt before retrying."
LEGACY_FILES = ("SKILL.md", "routing.txt")
PREVIOUS_FILES = (*LEGACY_FILES, "icon.png", "status.html")
REFERENCE_FILES = ("setup.md", "placement.md", "inbox.md", "schedules.md")
PREVIOUS_CORE = (*PREVIOUS_FILES, *REFERENCE_FILES)
DASHBOARD_FILES = ("fill_status.py", "github_pulls.py")
DASHBOARD_CORE = (*PREVIOUS_CORE, *DASHBOARD_FILES)
FALLBACK_FILES = ("fallback.md", "fallback.py")
FALLBACK_CORE = (*DASHBOARD_CORE, *FALLBACK_FILES)
SHIPPING_FILES = ("shipping.md", "workflows/goblins-ship.ts")
TRIGGER_FILES = ("away.md", "cleanup.md", "github.md", "recovery.md", "status.md")
SHIPPING_CORE = (*FALLBACK_CORE, *SHIPPING_FILES, *TRIGGER_FILES)
REVIEW_FILES = ("review.md",)
REVIEW_CORE = (*SHIPPING_CORE, *REVIEW_FILES)
SHARED_WORK_FILES = (
    "shared/__main__.py",
    "shared/agents.py",
    "shared/backup.py",
    "shared/chat.py",
    "shared/check.py",
    "shared/far_program.py",
    "shared/far_side.py",
    "shared/files.py",
    "shared/first_run.py",
    "shared/folder_way.py",
    "shared/form.py",
    "shared/home.py",
    "shared/line.py",
    "shared/link.py",
    "shared/link_way.py",
    "shared/model.py",
    "shared/pack.py",
    "shared/packages.py",
    "shared/page.md",
    "shared/page.py",
    "shared/private.py",
    "shared/program.py",
    "shared/search.py",
    "shared/service.py",
    "shared/start.py",
    "shared/steps.py",
    "shared/store.py",
    "shared/sync.py",
)
CORE_FILES = (*REVIEW_CORE, *SHARED_WORK_FILES)
SHARED_WORK_CORE = tuple(name for name in CORE_FILES if name != "shared/form.py")
NEXT_STEP = 'Open T3 and say "Set up Goblins"'
SKIPPED_CLAUDE = "Skipped Claude Code. Install skills in its custom folder manually."


@contextmanager
def only_setup(home):
    """Let one setup at a time work in a home. The system lets go of it after a kill too."""
    if os.name == "nt":
        import ctypes

        system = ctypes.WinDLL("kernel32")
        system.CreateMutexW.restype = ctypes.c_void_p
        name = sha256(os.fsencode(os.path.normcase(home))).hexdigest()
        lock = ctypes.c_void_p(
            system.CreateMutexW(None, False, f"Global\\goblins-setup-{name}")
        )

        def is_free():
            return system.WaitForSingleObject(lock, 0) != 0x102  # WAIT_TIMEOUT

        def let_go():
            system.ReleaseMutex(lock)
            system.CloseHandle(lock)

    else:
        import fcntl

        folder = os.open(home, os.O_RDONLY)

        def is_free():
            try:
                fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            except OSError:
                # Some network drives know no lock. A setup works there without one.
                pass
            return True

        def let_go():
            os.close(folder)

    try:
        end = None
        while not is_free():
            if end is None:
                print(
                    "Another setup is running in this home. Waiting for it.", flush=True
                )
                end = time.monotonic() + LONGEST_WAIT
            if time.monotonic() > end:
                raise SetupFailure(
                    "Another setup is still running in this home, and nothing was changed now. "
                    "It may be waiting for an answer. End it and run the same command again."
                )
            time.sleep(0.1)
        yield
    finally:
        let_go()


class InstallerParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, f"Setup stopped: {message.rstrip('.')}. See --help.\n")


class SetupFailure(ValueError):
    """A receipt or recovery failure that needs manual review."""


class RollbackFailure(SetupFailure):
    """The files are between two states, so the note about them has to stay."""


def ask(prompt):
    try:
        answer = input(prompt).strip().lower()
        if not sys.stdin.isatty():
            print()
        return answer
    except (EOFError, KeyboardInterrupt):
        sys.exit("Cancelled. No changes made.")


def is_redirect(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def checked_path(root, path, *, directory=False, linked=False):
    # Check each parent before looking up its child, including Windows junctions.
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return None
        if is_redirect(info):
            raise ValueError(f"Review redirected destination manually: {current}")
        if current != path or directory:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError(f"Expected a directory at {current}")
        elif not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Expected a file at {path}")
        elif not linked and info.st_nlink != 1:
            raise ValueError(f"Review hardlinks to {path} before continuing.")
    return info


def read_package(root, *, allow_legacy=False):
    folder = root / "goblins"
    absolute = Path(os.path.abspath(folder))
    checked_path(Path(absolute.anchor), absolute, directory=True)
    names = set()
    for path in folder.iterdir():
        if path.name in ("workflows", "shared") and checked_path(
            root, path, directory=True
        ):
            names.update(f"{path.name}/{file.name}" for file in path.iterdir())
        else:
            names.add(path.name)
    is_legacy = allow_legacy and names in (set(LEGACY_FILES), set(PREVIOUS_FILES))
    is_previous = allow_legacy and names in (
        set(PREVIOUS_CORE),
        set(DASHBOARD_CORE),
        set(FALLBACK_CORE),
        set(SHIPPING_CORE),
        set(REVIEW_CORE),
        set(SHARED_WORK_CORE),
    )
    if not is_legacy and not is_previous and names != set(CORE_FILES):
        raise ValueError(f"Expected only {', '.join(CORE_FILES)} in goblins/")
    files = {}
    for name in sorted(names):
        path = folder / name
        checked_path(root, path)
        files[name] = (
            path.read_bytes()
            if name == "icon.png"
            else path.read_text(encoding="utf-8").encode()
        )
    skill = files["SKILL.md"].decode()
    if is_previous and names != previous_core(files["SKILL.md"]):
        raise ValueError("Missing helpers in goblins/")
    for name in sorted(name for name in names if name.endswith(".py")):
        if not files[name].strip():
            raise ValueError(f"Incomplete {name}")
        try:
            compile(files[name].decode(), name, "exec")
        except SyntaxError:
            raise ValueError(f"Incomplete {name}") from None
    for name in names.intersection((*SHIPPING_FILES, "shared/page.md")):
        if not files[name].strip():
            raise ValueError(f"Incomplete {name}")
    if (
        not skill.startswith("---\nname: goblins\ndescription: ")
        or not skill.partition("\n---\n")[2].strip()
        or not files["routing.txt"].strip()
    ):
        raise ValueError("Unrecognized Goblins package")
    if any(name in skill for name in set(CORE_FILES) - names):
        raise ValueError("Missing files referenced by the previous release.")
    if "icon.png" not in files:
        return files
    if not is_legacy:
        links = re.findall(r"(?<!!)\[[^\]\n]+\]\(([^)\n]+)\)", skill)
        for name in names.intersection(
            (
                *REFERENCE_FILES,
                "fallback.md",
                "shipping.md",
                *TRIGGER_FILES,
                *REVIEW_FILES,
            )
        ):
            if name not in links:
                raise ValueError(f"Missing link to {name} in SKILL.md")
            text = files[name].decode()
            if "\0" in text or not re.match(r"^#{1,6} \S[^\n]*\n\s*\S", text):
                raise ValueError(f"Incomplete {name}")
    icon = files["icon.png"]
    if not icon.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR") or not icon.endswith(
        b"\0\0\0\0IEND\xaeB`\x82"
    ):
        raise ValueError("Incomplete icon.png")
    offset = 8
    has_pixels = False
    while offset < len(icon):
        size = int.from_bytes(icon[offset : offset + 4], "big")
        end = offset + 8 + size
        chunk = icon[offset + 4 : end]
        if end + 4 > len(icon) or crc32(chunk) != int.from_bytes(
            icon[end : end + 4], "big"
        ):
            raise ValueError("Corrupted icon.png")
        if chunk.startswith(b"IDAT") and size:
            has_pixels = True
        offset = end + 4
    if not has_pixels:
        raise ValueError("Missing image data in icon.png")
    if not re.fullmatch(
        r"\s*<!doctype html>\s*<html\b[^>]*>.*<body\b[^>]*>\s*\S.*</body>\s*</html>\s*",
        files["status.html"].decode(),
        re.IGNORECASE | re.DOTALL,
    ):
        raise ValueError("Incomplete status.html")
    return files


def companions(bundle, root=ROOT, *, has_design=False):
    sources = {}
    if bundle != "core":
        for group in (ESSENTIALS, EXTRAS) if bundle == "all" else (ESSENTIALS,):
            for collection, names in group.items():
                for name in names:
                    sources[name] = root / "companions" / collection / name / "SKILL.md"
    if has_design:
        # No bundle includes the design checklist. Only --with or the receipt adds it.
        sources["goblins-design"] = root / "companions/goblins" / DESIGN_FILE
    return sources


def inside_example(text):
    fence = None
    for match in re.finditer(r"(?m)^[ \t]*(```+|~~~+)(.*)$", text):
        if fence is None:
            fence = match[1]
        elif match[1].startswith(fence) and not match[2].strip():
            fence = None
    return bool(fence or text.rfind("<!--") > text.rfind("-->"))


def check_write(home, path, *, linked=False):
    info = checked_path(home, path, linked=linked)
    parent = path.parent
    while not parent.exists():
        parent = parent.parent
    if (
        not parent.is_dir()
        or not os.access(parent, os.W_OK)
        or not parent.stat().st_mode & 0o222
    ):
        raise ValueError(f"Cannot write in {parent}")
    if info and (not info.st_mode & 0o222 or not os.access(path, os.W_OK)):
        raise ValueError(f"Cannot update {path}")


def write_change(path, before, after, linked_file=None):
    if before is None:
        # New files supply their identity for rollback.
        record_creation, linked_file = linked_file, None
    info = checked_path(Path(path.anchor), path, linked=bool(linked_file))
    if (path.read_bytes() if info else None) != before:
        raise ValueError(f"Destination changed during setup: {path}")
    is_private = os.name == "posix" and path.name == RECEIPT

    def create(destination):
        if is_private:
            mode = info.st_mode & 0o600 if info else 0o600
            return open(
                destination, "xb", opener=lambda name, flags: os.open(name, flags, mode)
            )
        return destination.open("xb")

    if linked_file:
        # Atomic replacement would split the verified instruction links.
        with path.open("r+b") as file:
            info = os.fstat(file.fileno())
            if (
                info.st_dev,
                info.st_ino,
                info.st_nlink,
            ) != linked_file or after is None:
                raise ValueError(
                    f"Check the shared instructions at {path} before retrying."
                )
            try:
                if file.write(after) != len(after):
                    raise OSError("Incomplete write")
                file.truncate()
                file.flush()
                os.fsync(file.fileno())
            except (Exception, KeyboardInterrupt):
                file.seek(0)
                file.write(before)
                file.truncate()
                file.flush()
                raise
    elif after is None:
        path.unlink()
    else:
        if before is None:
            path.parent.mkdir(parents=True, exist_ok=True)
        directory = directory_info = None
        file = staged_info = None

        def remove_stage():
            if directory is None:
                return
            try:
                identity = staged_info
                if file is not None and not file.closed:
                    # An interrupt can precede the first identity check.
                    with file:
                        identity = os.stat(file.fileno())
                current = checked_path(Path(path.anchor), directory, directory=True)
                if current is None:
                    return
                if directory_info and not os.path.samestat(current, directory_info):
                    raise ValueError("Staging directory changed.")
                entry = identity and checked_path(directory, staged, linked=True)
                if entry:
                    if not os.path.samestat(entry, identity):
                        raise ValueError("Staging file changed.")
                    staged.unlink()
                directory.rmdir()
            except (OSError, ValueError) as error:
                raise RollbackFailure(ROLLBACK_FAILURE) from error

        with ExitStack() as recovery:
            recovery.callback(remove_stage)
            directory = path.parent / STAGING
            os.mkdir(directory, 0o700)
            directory_info = directory.lstat()
            staged = directory / path.name
            file = create(staged)
            staged_info = os.fstat(file.fileno())
            with file:
                if before is None and record_creation:
                    record_creation(path, file, staged_info)
                if file.write(after) != len(after):
                    raise OSError("Incomplete write")
                file.flush()
                os.fsync(file.fileno())
            if before is not None and not is_private:
                staged.chmod(info.st_mode & 0o777)
            if before is None:
                # Only Windows rename refuses to replace an existing destination.
                if os.name == "nt":
                    os.rename(staged, path)
                else:
                    os.link(staged, path)
            else:
                staged.replace(path)
            # Keep cleanup armed until our POSIX link and staging directory are gone.
            remove_stage()
            recovery.pop_all()


def undo(path, content, entry):
    """What stood here before the setup, also for a file that is gone."""
    if content is not None and sha256(content).hexdigest() != entry["digest"]:
        raise ValueError(
            f"Local edits in {path}. Reconcile before removal. "
            "Move that file to another folder and run the command again."
        )
    if path.name == "icon.png" and entry["prior"] is not None:
        return b64decode(entry["prior"], validate=True)
    return entry["prior"].encode() if entry["prior"] is not None else None


def release_version(skill):
    match = re.search(rb"(?m)^Release `(\d+\.\d+\.\d+)`\.", skill)
    return tuple(map(int, match[1].split(b"."))) if match else ()


def dotted(version):
    return ".".join(map(str, version))


def describe_newer(installed, own):
    return (
        f"Goblins {dotted(installed)} is installed, newer than the {dotted(own)} of this installer. "
        f"Use the package of {dotted(installed)} to go on."
    )


def previous_core(skill):
    version = release_version(skill)
    if (0, 2, 0) <= version < (0, 2, 4):
        return set(PREVIOUS_CORE)
    if version == (0, 2, 4):
        return set(DASHBOARD_CORE)
    if (0, 2, 5) <= version <= (0, 3, 1):
        return set(FALLBACK_CORE)
    if (0, 4, 0) <= version <= (0, 7, 0):
        return set(SHIPPING_CORE)
    if version == (0, 8, 0):
        return set(REVIEW_CORE)
    return set(SHARED_WORK_CORE) if version == (0, 9, 0) else set()


def skill_link_target(path, info):
    if not stat.S_ISLNK(info.st_mode) and not (
        os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    ):
        raise ValueError(f"Review redirected destination manually: {path}")
    target = os.readlink(path)
    if os.name == "nt":
        target = target.removeprefix("\\\\?\\")
    link = Path(target)
    absolute = Path(os.path.abspath(path.parent / link))
    # Collapsing an intermediate link followed by ".." can disguise its destination.
    if link == absolute or (
        not link.anchor and link == Path(os.path.relpath(absolute, path.parent))
    ):
        return absolute
    raise ValueError(f"Review redirected destination manually: {path}")


def shared_skill_directory(home, name):
    for agent, (folder, _) in PROVIDERS.items():
        root = home / folder / name
        if not checked_path(home, root.parent, directory=True):
            continue
        try:
            link = root.lstat()
        except FileNotFoundError:
            continue
        if not is_redirect(link):
            continue
        # Compare the link itself with the other known path, never resolve it.
        other = "claude-code" if agent == "codex" else "codex"
        destination = home / PROVIDERS[other][0] / name
        if skill_link_target(root, link) == destination:
            physical = checked_path(home, destination, directory=True)
            if physical and link.st_ino and physical.st_ino:
                return (
                    other,
                    (link.st_dev, link.st_ino),
                    (physical.st_dev, physical.st_ino),
                )
        raise ValueError(f"Review redirected destination manually: {root}")


def shared_skill_directories(home, names):
    # An empty suffix represents the entire skills root.
    root = shared_skill_directory(home, "")
    if root:
        return {"": root}
    return {
        name: link
        for name in names
        if name and (link := shared_skill_directory(home, name))
    }


def file_identity(path):
    # One folder can have several names, so compare what the system knows it by.
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino


def skill_redirects(folder, *, include_skills):
    # Inspect only skills and their direct entries, without opening files or links.
    with os.scandir(folder) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if is_redirect(info):
                yield Path(entry.path), info
            elif include_skills and stat.S_ISDIR(info.st_mode):
                yield from skill_redirects(entry.path, include_skills=False)


def check_skill_destinations(home, shared, paths, custom_claude):
    if shared_skill_directories(home, shared) != shared:
        raise ValueError("Shared skill destinations changed during setup.")
    if "" in shared or not paths:
        return
    roots = {home / folder for folder, _ in PROVIDERS.values()}
    allowed = {
        home / folder / name: home / PROVIDERS[physical][0] / name
        for name, (physical, _, _) in shared.items()
        for agent, (folder, _) in PROVIDERS.items()
        if agent != physical
    }
    siblings = {
        root
        for root in roots
        if shared or any(not path.is_relative_to(root) for path in paths)
    }
    if custom_claude:
        siblings.add(custom_claude / "skills")
    touched = {item for path in paths for item in (path, *path.parents)}
    affected = {str(item).casefold() for item in touched}
    elsewhere = []
    try:
        for root in siblings:
            alias = root
            base = home if root in roots else Path(root.anchor)
            if not checked_path(base, root, directory=True):
                continue
            for alias, info in list(skill_redirects(root, include_skills=True)):
                target = skill_link_target(alias, info)
                if allowed.get(alias) == target:
                    continue
                if str(target).casefold() in affected:
                    raise ValueError
                if target.parent in roots:
                    if checked_path(home, target, directory=True) and any(
                        skill_redirects(target, include_skills=False)
                    ):
                        raise ValueError
                elif target.parent.parent in roots:
                    checked_path(home, target, linked=True)
                elif any(target.is_relative_to(root) for root in roots):
                    raise ValueError
                else:
                    # Skills kept elsewhere may stay linked, with the links directly in them.
                    place = Path(os.path.realpath(target, strict=True))
                    elsewhere.append((alias, place))
                    if place.is_dir():
                        for alias, _ in skill_redirects(place, include_skills=False):
                            place = Path(os.path.realpath(alias, strict=True))
                            elsewhere.append((alias, place))
        if elsewhere:
            identity = cache(file_identity)
            own_folders = {root / "goblins" for root in roots} | {
                item for item in touched if item.parent in roots
            }
            touched_identities = {identity(item) for item in touched}
            own_identities = {identity(folder) for folder in own_folders}
            for alias, place in elsewhere:
                if identity(place) in touched_identities or any(
                    identity(parent) in own_identities for parent in place.parents
                ):
                    raise ValueError
    except (OSError, ValueError):
        raise ValueError(
            f"Review redirected destination manually: {alias}. This link leads to files that"
            " Goblins changes or to a place that cannot be checked. Move it aside and run the"
            " command again."
        ) from None


def skill_aliases(key, shared):
    name, file = key.split("/", 3)[2:]
    link = shared.get("") or shared.get(name)
    if not link:
        return [key]
    if not key.startswith(PROVIDERS[link[0]][0] + "/"):
        raise ValueError("Shared skill destination changed. Check the setup receipt.")
    return sorted(f"{root}/{name}/{file}" for root, _ in PROVIDERS.values())


def select_scope(home, args, aliases, custom_claude, shared):
    # The receipt tracks physical installations. Eight clients can share one.
    def destination(client):
        return "claude-code" if client == "claude-code" else "codex"

    recorded = {
        agent
        for agent, (folder, _) in PROVIDERS.items()
        if any(key.startswith(folder + "/") for key in aliases)
    }
    candidates = (
        {destination(client) for client in args.agent}
        if args.agent
        else recorded or PROVIDERS
    )
    core = shared.get("") or shared.get("goblins")
    if core:
        candidates = [core[0]]
    installed = {
        agent
        for agent in candidates
        if not (agent == "claude-code" and custom_claude)
        and checked_path(home, home / PROVIDERS[agent][0] / "goblins/SKILL.md")
    }
    if core and installed:
        installed = set(PROVIDERS)

    args.clients = args.agent
    if not args.clients:

        def has_profile(client):
            if client == "claude-code" and custom_claude:
                return True
            root = home / CLIENT_ROOTS[client]
            if client in PROVIDERS:
                return bool(core) or root in home.iterdir()
            candidates = [root]
            if client == "antigravity":
                candidates.append(home / ".gemini/config/skills")
            for path in candidates:
                try:
                    if checked_path(home, path, directory=True):
                        return True
                except ValueError:
                    continue
            return False

        detected = [
            client
            for client, (_, tool) in PROVIDER_TOOLS.items()
            if shutil.which(tool) or has_profile(client)
        ]
        existing = PROVIDERS if core else recorded or installed
        args.clients = [
            client
            for client in detected
            if not existing or destination(client) in existing
        ]
        for agent in PROVIDERS:
            if agent in existing and not any(
                destination(client) == agent for client in args.clients
            ):
                args.clients.append(agent)
        if not args.clients:
            args.clients = list(PROVIDERS)
    if custom_claude and "claude-code" in args.clients:
        print(SKIPPED_CLAUDE)
        args.clients = [client for client in args.clients if client != "claude-code"]
        if not args.clients:
            raise ValueError("No eligible provider selected.")
    args.agent = list(dict.fromkeys(destination(client) for client in args.clients))
    if core and set(args.agent) != PROVIDERS.keys():
        raise ValueError("Select both providers sharing the skill directory.")
    if "" in shared:
        args.agent = [core[0]]
    fresh = set(args.agent) - installed
    if fresh and (args.command == "update" or args.rollback or fresh & recorded):
        reason = f"Missing Goblins for {', '.join(sorted(fresh))}."
        if fresh & recorded:
            raise ValueError(describe_new_start(home, reason))
        raise ValueError(f"{reason} Use the install command to install it.")
    bundles = {}
    for agent in args.agent:
        if args.bundle or agent in fresh:
            bundles[agent] = args.bundle or "all"
            continue
        folder = PROVIDERS[agent][0]
        bundles[agent] = "core"
        for group, bundle in ((ESSENTIALS, "essentials"), (EXTRAS, "all")):
            if any(
                f"{folder}/{name}/SKILL.md" in aliases
                for names in group.values()
                for name in names
            ):
                bundles[agent] = bundle
        if bundles[agent] == "core" and f"{folder}/{LEGACY_AFK}" in aliases:
            bundles[agent] = "essentials"
    return bundles, fresh


def show_details(plan, preserved):
    for label, tool in (*PROVIDER_TOOLS.values(), ("Git", "git"), ("GitHub CLI", "gh")):
        print(f"{label} ({tool})", "on PATH" if shutil.which(tool) else "not on PATH")
    for path in preserved:
        print("preserve existing companion", path)
    for path, (before, after) in plan.items():
        action = (
            "unchanged"
            if before == after
            else "remove"
            if after is None
            else "create"
            if before is None
            else "update"
        )
        print(action, path)


def is_unchanged(name, content, entry):
    return (
        name != LEGACY_DESIGN or entry["digest"] == LEGACY_DESIGN_SHA256
    ) and sha256(content).hexdigest() == entry["digest"]


def skill_locations(aliases, file):
    return ", ".join(
        "shared skills" if agent == "codex" else "Claude Code"
        for agent, (folder, _) in PROVIDERS.items()
        if f"{folder}/{file}" in aliases
    )


def move_away(home, paths):
    """Commands that move files aside, for a Unix shell or for PowerShell and cmd."""
    commands = []
    for path in paths:
        name = path.name.removeprefix(".goblins-")
        if path.name == "goblins":
            name = path.parent.parent.name.strip(".")
        away = home / f"goblins-old-{name}"
        number = 2
        while os.path.lexists(away):
            away = home / f"goblins-old-{number}-{name}"
            number += 1
        if os.name == "nt":
            commands.append(f'move "{path}" "{away}"')
        else:
            commands.append(shlex.join(["mv", str(path), str(away)]))
    return "\n".join(commands)


def describe_unrecorded(home, core):
    """Say what to do with files of Goblins that no receipt knows."""
    return (
        f"Goblins files are already in {core}, but there is no record that this installer put them there. "
        "Some differ from this release and may hold your own changes, so nothing was changed.\n"
        f"To go on, move that folder away with this command, then run the installer again:\n{move_away(home, [core])}"
    )


def describe_new_start(home, reason):
    """A record and files that do not fit can only go together."""
    cores = {}
    for folder, _ in PROVIDERS.values():
        core = home / folder / "goblins"
        if os.path.lexists(core):
            # Two providers can share one folder.
            cores.setdefault(core.resolve(), core)
    receipt = [home / RECEIPT] if os.path.lexists(home / RECEIPT) else []
    commands = move_away(home, [*cores.values(), *receipt])
    return (
        f"{reason} Nothing was changed.\n"
        "A new start leaves the other skills that Goblins has installed as they are, "
        "and it no longer updates or removes them.\n"
        "To start anew, move Goblins and its record away with these commands, "
        f"then run the command again:\n{commands}"
    )


def is_required(name):
    """Whether an update stops when this recorded file is missing."""
    return (
        name.removeprefix("goblins/")
        in REFERENCE_FILES
        + DASHBOARD_FILES
        + FALLBACK_FILES
        + SHIPPING_FILES
        + TRIGGER_FILES
        + REVIEW_FILES
        + SHARED_WORK_FILES
        or name == AUTOPILOT_FILE
    )


def plan_setup(home, args, records, custom_claude, shared, folders, new_python):
    preserved = []
    has_custom_autopilot = False
    replacements = {}
    retained = {}
    if args.uninstall:
        requested = {home / key: key.split("/", 2)[2] for key in records}
    else:
        managed = {alias for entry in records.values() for alias in entry["aliases"]}
        bundles, fresh = select_scope(home, args, managed, custom_claude, shared)

        def has_design(agent):
            return (
                bool(args.design) or f"{PROVIDERS[agent][0]}/{DESIGN_FILE}" in managed
            )

        current = read_package(ROOT)
        old = read_package(args.previous, allow_legacy=True) if args.previous else {}
        if args.rollback:
            old, current = current, read_package(args.rollback, allow_legacy=True)
        if "goblins" in shared:
            folder = PROVIDERS[shared["goblins"][0]][0]
            missing = {
                name for name in current if f"{folder}/goblins/{name}" not in records
            }
            core = home / folder / "goblins"
            if missing and (
                current.keys() - missing
                != previous_core((core / "SKILL.md").read_bytes())
                or any(checked_path(home, core / name) for name in missing)
            ):
                raise ValueError(
                    "Incomplete shared Goblins receipt. Review it manually."
                )
        version = release_version(current["SKILL.md"])
        if args.command and not version:
            raise ValueError("Check the release version in goblins/SKILL.md.")
        if args.rollback and not args.bundle:
            # Everything recorded goes back, but a copy older than that release stays.
            for agent in list(bundles):
                skill = home / PROVIDERS[agent][0] / "goblins/SKILL.md"
                if () < release_version(skill.read_bytes()) < version:
                    del bundles[agent]
            if not bundles:
                raise ValueError(
                    f"Every installed copy is older than Goblins {dotted(version)}, so nothing goes back."
                )
        sources = {f"goblins/{name}": value for name, value in current.items()}
        selected = {}
        for agent, bundle in bundles.items():
            selected.update(
                companions(bundle, args.rollback or ROOT, has_design=has_design(agent))
            )
        if (
            "goblins-design" in selected
            and "rea-design" in shared
            and checked_path(
                home, home / PROVIDERS[shared["rea-design"][0]][0] / LEGACY_DESIGN
            )
        ):
            raise ValueError(
                "Review the linked rea-design folder manually before replacing it."
            )
        has_both_providers = bundles.keys() == PROVIDERS.keys()
        unmanaged_links = {}
        for name, source in selected.items():
            is_shared = name in shared or (name == "autopilot" and "afk" in shared)
            if is_shared and not has_both_providers:
                raise ValueError("Select both providers sharing the skill directory.")
            if (
                "" not in shared
                and (name == "autopilot" or (has_both_providers and not fresh))
                and not any(
                    f"{folder}/{name}/SKILL.md" in records
                    for folder, _ in PROVIDERS.values()
                )
                and (link := shared_skill_directory(home, name))
            ):
                unmanaged_links[name] = link
            if args.rollback and name == "autopilot" and version < (0, 2, 4):
                continue
            has_source = checked_path(args.rollback or ROOT, source)
            if args.rollback and name == "goblins-design":
                legacy = args.rollback / "companions/rea" / LEGACY_DESIGN
                if checked_path(args.rollback, legacy):
                    if has_source:
                        raise ValueError(
                            "Ambiguous design companions in rollback package."
                        )
                    original = legacy.read_text(encoding="utf-8").encode()
                    if sha256(original).hexdigest() != LEGACY_DESIGN_SHA256:
                        raise ValueError("Unexpected rollback companion: rea-design")
                    sources[LEGACY_DESIGN] = original
                    continue
            if args.rollback and name == "autopilot" and not has_source:
                name = "afk"
                source = source.parent.with_name(name) / source.name
                has_source = checked_path(args.rollback, source)
            if not has_source:
                raise ValueError(f"Missing reviewed companion: {name}")
            value = source.read_text(encoding="utf-8")
            if not re.match(
                rf"\A---\nname: {re.escape(name)}\ndescription: \S[^\n]*\n---\n\s*\S",
                value,
            ):
                raise ValueError(f"Unexpected companion: {name}")
            sources[f"{name}/SKILL.md"] = value.encode()
        requested = {}
        for agent, bundle in bundles.items():
            folder = PROVIDERS[agent][0]
            if "goblins" not in shared or shared["goblins"][0] == agent:
                for name in CORE_FILES if args.rollback else current:
                    file = f"goblins/{name}"
                    requested[home / folder / file] = file
            is_implicit = not args.bundle and agent not in fresh
            for name in companions(bundle, has_design=has_design(agent)):
                file = f"{name}/SKILL.md"
                path = home / folder / file
                if (
                    file == AUTOPILOT_FILE
                    and args.rollback
                    and f"{folder}/{LEGACY_AFK}" in records
                ):
                    # An edited afk folder stayed, so it goes back like any other companion.
                    requested[home / folder / LEGACY_AFK] = LEGACY_AFK
                if (
                    file == AUTOPILOT_FILE
                    and f"{folder}/{file}" not in managed
                    and (
                        name in unmanaged_links
                        or checked_path(home, path.parent, directory=True)
                    )
                ):
                    has_custom_autopilot = True
                    continue
                link = shared.get(name) or unmanaged_links.get(name)
                if link and link[0] != agent:
                    continue
                # A design skill kept only by its receipt stays deleted once deleted.
                is_kept_design = file == DESIGN_FILE and not (
                    args.design or args.rollback
                )
                if (
                    file != AUTOPILOT_FILE
                    and (not args.verify or is_implicit)
                    and (
                        name in unmanaged_links
                        or (is_implicit and file != DESIGN_FILE)
                        or is_kept_design
                    )
                ):
                    if not checked_path(home, path):
                        continue
                    if f"{folder}/{file}" not in records:
                        if (
                            file in sources
                            and path.read_bytes().replace(b"\r\n", b"\n")
                            != sources[file]
                        ):
                            preserved.append(path)
                        continue
                requested[path] = file
                if (
                    file == DESIGN_FILE
                    and LEGACY_DESIGN in sources
                    and f"{folder}/{LEGACY_DESIGN}" in records
                ):
                    # Check a restored or retained rea-design like any other companion.
                    requested[home / folder / LEGACY_DESIGN] = LEGACY_DESIGN

    plan = {}
    for path, name in requested.items():
        before = path.read_bytes() if checked_path(home, path) else None
        key = path.relative_to(home).as_posix()
        # A removal goes on without a file that is gone.
        if (
            key in records
            and before is None
            and is_required(name)
            and not args.uninstall
        ):
            raise ValueError(
                describe_new_start(home, f"Missing managed file at {path}.")
            )
        if args.uninstall or (args.rollback and name not in sources):
            if key not in records:
                continue
            entry = records.pop(key)
            if (
                args.uninstall
                and name in (LEGACY_AFK, LEGACY_DESIGN, DESIGN_FILE)
                and before is not None
                and not is_unchanged(name, before, entry)
            ):
                if entry["prior"] is not None:
                    raise ValueError(
                        f"Reconcile {path} with the receipt backup before removal."
                    )
                preserved.append(path)
                plan[path] = (before, before)
                continue
            plan[path] = (before, undo(path, before, entry))
            if args.rollback and before is not None and "rea_design_folder" in entry:
                legacy = path.parent.parent / LEGACY_DESIGN
                if checked_path(home, legacy):
                    raise ValueError(
                        f"Cannot restore rea-design over an existing file at {legacy}."
                    )
                old_key = legacy.relative_to(home).as_posix()
                records[old_key] = {
                    "digest": LEGACY_DESIGN_SHA256,
                    "prior": None,
                    "aliases": skill_aliases(old_key, shared),
                }
                if entry["rea_design_folder"]:
                    folders.add(legacy.parent.relative_to(home).as_posix())
                plan[legacy] = (None, sources[LEGACY_DESIGN])
            if args.rollback and name == AUTOPILOT_FILE and LEGACY_AFK in sources:
                legacy = path.parent.parent / LEGACY_AFK
                folder = legacy.parent
                # A skill or a link in its place is of somebody else, or was kept.
                if not os.path.lexists(legacy) and not (
                    os.path.lexists(folder) and is_redirect(folder.lstat())
                ):
                    old_key = legacy.relative_to(home).as_posix()
                    records[old_key] = {
                        "digest": sha256(sources[LEGACY_AFK]).hexdigest(),
                        "prior": None,
                        "aliases": skill_aliases(old_key, shared),
                    }
                    plan[legacy] = (None, sources[LEGACY_AFK])
            continue
        if args.rollback and before is None and name in (LEGACY_DESIGN, DESIGN_FILE):
            continue
        after = sources[name]
        is_icon = name == "goblins/icon.png"
        installed = (
            before if is_icon or before is None else before.replace(b"\r\n", b"\n")
        )
        if args.rollback and key not in records:
            if name.startswith("goblins/") and installed != after:
                reason = f"Rollback needs a matching unmanaged file at {path}."
                raise ValueError(describe_new_start(home, reason))
            continue
        recorded = (
            records.get(key)
            if args.command
            or args.rollback
            or name in (AUTOPILOT_FILE, LEGACY_AFK, DESIGN_FILE)
            else None
        )
        if before is not None:
            if (
                name == "goblins/SKILL.md"
                and not args.rollback
                and release_version(installed) > version
            ):
                # Without a receipt nothing was recorded that a rollback could undo.
                raise ValueError(describe_newer(release_version(installed), version))
            if (
                key in records
                and name.startswith("goblins/")
                and sha256(before).hexdigest() != records[key]["digest"]
            ):
                raise ValueError(describe_new_start(home, f"Local edits in {path}."))
            if installed == sources[name]:
                after = before
            else:
                if name == LEGACY_DESIGN:
                    is_previous = False
                elif recorded:
                    is_previous = sha256(before).hexdigest() == recorded["digest"]
                elif name == DESIGN_FILE:
                    is_previous = False
                elif name.startswith("goblins/"):
                    is_previous = installed == old.get(name.removeprefix("goblins/"))
                else:
                    source = selected[name.split("/")[0]]
                    prior = (
                        args.previous / source.relative_to(ROOT)
                        if args.previous
                        else None
                    )
                    is_previous = (
                        prior is not None
                        and checked_path(args.previous, prior)
                        and prior.read_text(encoding="utf-8").encode() == installed
                    )
                if not is_previous:
                    if name.startswith("goblins/"):
                        core = key.removesuffix(name) + "goblins/"
                        if not any(alias.startswith(core) for alias in managed):
                            raise ValueError(describe_unrecorded(home, home / core))
                        reason = (
                            f"Local difference at {path}. Reconcile edits manually. "
                            "For an older release use update, adding --previous "
                            "<verified-old-folder> for untracked files."
                        )
                        raise ValueError(describe_new_start(home, reason))
                    preserved.append(path)
                    if args.verify:
                        raise ValueError(
                            "Preserved companion differs from the reviewed bundle."
                        )
                    continue
        if before != after:
            if key not in records:
                prior = None
                if before is not None:
                    prior = (
                        b64encode(before).decode("ascii")
                        if is_icon
                        else before.decode()
                    )
                records[key] = {"prior": prior, "aliases": skill_aliases(key, shared)}
            records[key]["digest"] = sha256(after).hexdigest()
        plan[path] = (before, after)
        if (name == DESIGN_FILE and before is None) or (
            name == AUTOPILOT_FILE and not args.rollback
        ):
            legacy_file = LEGACY_DESIGN if name == DESIGN_FILE else LEGACY_AFK
            legacy = path.parent.parent / legacy_file
            old_key = legacy.relative_to(home).as_posix()
            if old_key not in records:
                continue
            if not checked_path(home, legacy):
                # Rollback must not bring back a skill deleted before this upgrade.
                del records[old_key]
                plan[legacy] = (None, None)
                continue
            original = legacy.read_bytes()
            entry = records[old_key]
            if entry["prior"] is not None or not is_unchanged(
                legacy_file, original, entry
            ):
                preserved.append(legacy)
                retained.setdefault(legacy_file, set()).update(entry["aliases"])
                continue
            del records[old_key]
            if name == DESIGN_FILE:
                # Only replacements restore the old skill. Its folder may predate setup.
                records[key]["rea_design_folder"] = (
                    legacy.parent.relative_to(home).as_posix() in folders
                )
            plan[legacy] = (original, None)
            replacements.setdefault(legacy_file, set()).update(entry["aliases"])
    changed = {path for path, (before, after) in plan.items() if before != after}
    if changed:
        check_skill_destinations(home, shared, changed, custom_claude)
    if LEGACY_DESIGN in replacements:
        locations = skill_locations(replacements[LEGACY_DESIGN], LEGACY_DESIGN)
        print(f"Replace managed rea-design with goblins-design in {locations}.")
    if LEGACY_DESIGN in retained:
        locations = skill_locations(retained[LEGACY_DESIGN], LEGACY_DESIGN)
        print(f"Keep rea-design and add goblins-design in {locations}.")
    if LEGACY_AFK in replacements:
        locations = skill_locations(replacements[LEGACY_AFK], LEGACY_AFK)
        print(f"Replace managed afk with autopilot in {locations}.")
    if LEGACY_AFK in retained:
        locations = skill_locations(retained[LEGACY_AFK], LEGACY_AFK)
        print(f"Kept your edited afk folder in {locations}. autopilot replaces it.")
    if has_custom_autopilot and not args.verify and not args.rollback:
        print(
            "Kept your existing autopilot folder. To switch, move it out of skills and rerun the installer."
        )
    if args.details or not args.command:
        show_details(plan, preserved)
    if not args.command:
        return plan, changed, False
    if preserved:
        noun = "file" if len(preserved) == 1 else "files"
        print(f"Kept {len(preserved)} custom companion {noun}.")
    label = "Goblins " + dotted(version)
    has_additions = any(
        plan[path][0] is None and path.name == "SKILL.md" for path in changed
    )
    if not changed:
        print(f"{label} is already up to date.")
    else:
        names = ", ".join(PROVIDER_TOOLS[client][0] for client in args.clients)
        action = "Install" if fresh else "Update"
        check_write(home, home / RECEIPT)
        for path in changed:
            check_write(home, path)
        count = len(changed)
        files = f"{count} skill file" + ("s" if count != 1 else "")
        if fresh:
            skills = len({name.split("/")[0] for name in requested.values()})
            files = f"{skills} skills, {count} files" if skills > 1 else files
        print(f"{action} {label} for {names} ({files} and a private receipt).")
    if new_python:
        print(describe_new_python(home, new_python))
    if not args.preview and (fresh or has_additions or new_python):
        prompt = "Apply these changes? [yes], [details], [N] cancel "
        answer = ask(prompt)
        if answer in ("d", "details"):
            show_details(plan, preserved)
            answer = ask(prompt)
        if answer not in ("y", "yes"):
            print("Cancelled. No changes made.")
            return
    if args.preview:
        print("Preview only. No changes made.")
    elif changed or new_python:
        return plan, changed, not fresh


def legacy_identity(home, paths):
    identity = None
    for path in paths:
        info = checked_path(home, path, linked=True)
        if info is None or info.st_nlink != len(paths):
            raise ValueError("Unverified links")
        current = (info.st_dev, info.st_ino, info.st_nlink)
        if identity is not None and current != identity:
            raise ValueError("Split links")
        identity = current
    return identity


def remove_folders(home, folders):
    """Remove empty folders, returning any that could not be removed."""
    blocked = []
    for name in sorted(folders, key=lambda name: name.count("/"), reverse=True):
        folder = home / name
        try:
            if checked_path(home, folder, directory=True):
                folder.rmdir()
        except (OSError, ValueError) as error:
            number = getattr(error, "errno", None)
            if number == errno.ENOENT:
                continue
            # Report a parent only when nothing but blocked folders keeps it in place.
            if number in (errno.ENOTEMPTY, errno.EEXIST) and not (
                any(child.parent == folder for child in blocked)
                and all(child in blocked for child in folder.iterdir())
            ):
                continue
            blocked.append(folder)
    return blocked


def finish_folders(home, folders):
    blocked = remove_folders(home, folders)
    for folder in blocked:
        print(
            f"Could not remove the folder {folder}. "
            "Close any program using it, then delete it if it is empty."
        )
    for folder in sorted(home / name for name in folders):
        if folder.parent.name == "goblins" and folder not in blocked and folder.exists():
            print(f"Kept the folder {folder}, because it holds files of your own.")


def describe_shared_work(home):
    """No command here touches this folder, so a removal says that it stays."""
    folder = home / ".goblins-shared"
    if not folder.exists():
        return
    try:
        machines = json.loads((folder / "settings.json").read_bytes())["machines"]
        names = [
            name
            for name in sorted(machines.keys())
            if re.fullmatch("[a-z0-9][a-z0-9-]{0,39}", name)
        ]
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        names = []
    linked = f" It is still linked to {', '.join(names)}." if names else ""
    print(f"Your shared work stays in {folder}.{linked}")


def python_version(folder):
    """The version of a Python that install.sh has marked, or None for any other folder."""
    try:
        if not checked_path(folder.parent, folder / PYTHON_MARK):
            return None
        return (folder / PYTHON_MARK).read_text(encoding="ascii").split()[0]
    except (OSError, ValueError, IndexError):
        return None


def check_python_folder(folder):
    if os.path.lexists(folder) and not python_version(folder):
        raise ValueError(
            f"{folder} is not from Goblins. Rename it and run the command again."
        )


def find_new_python(home):
    """The folder of the Python that runs this, when it is ours and not in its place yet."""
    source = Path(sys.prefix)
    place = home / OWN_PYTHON
    if not python_version(source):
        return None
    check_python_folder(place)
    return None if place.exists() and source.samefile(place) else source


def describe_new_python(home, source):
    place = home / OWN_PYTHON
    files = (path for path in source.rglob("*") if not path.is_symlink())
    size = round(sum(path.stat().st_size for path in files if path.is_file()) / 1e6)
    name = f"Python {python_version(source)}"
    action = f"Put {name} for Goblins in {place}"
    if place.exists():
        action = f"Replace Python {python_version(place)} in {place} with {name}"
    return f"{action} ({size} MB). It runs as ~/{OWN_PYTHON}/bin/python3."


def remove_python_copy(part):
    """The mark goes last, so a kill leaves no folder that seems to be of somebody else."""
    for folder in (part / "new", part / "old", part):
        shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def bring_python(home, source):
    """Copy our Python beside its place, and name it only after the block has worked."""
    if not source:
        yield
        return
    place = home / OWN_PYTHON
    # The running Python stays where it is, because a moved one no longer finds its files.
    part = home / f"{OWN_PYTHON}.part"
    with suppress(OSError):
        # A kill can leave it empty and without its mark.
        part.rmdir()
    check_python_folder(part)
    try:
        try:
            remove_python_copy(part)
            part.mkdir()
            shutil.copyfile(source / PYTHON_MARK, part / PYTHON_MARK)
            shutil.copytree(source, part / "new", symlinks=True)
        except OSError:
            raise SetupFailure(
                f"Could not copy Python to {part}. Check the disk space. No changes made."
            ) from None
        yield
        try:
            check_python_folder(place)
            if place.exists():
                place.rename(part / "old")
            try:
                (part / "new").rename(place)
            except (OSError, KeyboardInterrupt):
                if (part / "old").exists():
                    (part / "old").rename(place)
                raise
        except (OSError, ValueError) as error:
            raise SetupFailure(
                f"The skills are installed, but Python is not in {place}: {error}"
            ) from None
    finally:
        remove_python_copy(part)


def describe_own_python(home):
    folder = home / OWN_PYTHON
    if python_version(folder):
        print(
            f"The Python that Goblins brought stays in {folder}. "
            "You can delete that folder once shared work is off."
        )


def apply_changes(home, plan, *, aliases=(), new_folders=(), verify_roots=None):
    receipt = home / RECEIPT
    linked_file = legacy_identity(home, aliases) if len(aliases) > 1 else None
    created = {}
    handles = ExitStack()

    def record_creation(path, file, info):
        created[path] = info
        if os.name == "posix":
            # Pin the inode until rollback finishes, even if the owner unlinks it.
            handles.callback(os.close, os.dup(file.fileno()))

    def checked_destination(path):
        info = checked_path(home, path)
        if (
            info
            and plan[path][0] is None
            and (path not in created or not os.path.samestat(info, created[path]))
        ):
            raise ValueError(f"Destination changed during setup: {path}")
        return info

    def read_current(path):
        if linked_file:
            if legacy_identity(home, aliases) != linked_file:
                raise ValueError("Shared destinations changed during setup.")
        elif not checked_destination(path):
            return None
        return path.read_bytes()

    def restore(path):
        if verify_roots:
            verify_roots(recovering=True)
        before, after = plan[path]
        current = read_current(path)
        if current != before:
            if before is not None:
                write_change(path, after, before, linked_file)
            elif current != after or read_current(path) != after:
                raise ValueError(f"Destination changed during setup: {path}")
            elif checked_destination(path):
                path.unlink()
        if read_current(path) != before:
            raise ValueError("Restored content differs.")

    def restore_folders():
        if remove_folders(home, new_folders):
            raise ValueError("New folders remain.")

    attempted = []
    try:
        for path, (before, after) in plan.items():
            if before != after:
                if verify_roots:
                    verify_roots()
                attempted.append(path)
                link = record_creation if before is None else linked_file
                write_change(path, before, after, link)
        for path, (_, after) in plan.items():
            if read_current(path) != after:
                raise ValueError(f"Readback failed: {path}")
        if verify_roots:
            verify_roots()
    except (Exception, KeyboardInterrupt) as failure:
        # A write can fail after the data reached disk. Check even the last attempt.
        try:
            if verify_roots:
                verify_roots(recovering=True)
            with ExitStack() as rollback:
                rollback.callback(restore_folders)
                for destination in attempted:
                    rollback.callback(restore, destination)
        except (Exception, KeyboardInterrupt) as error:
            raise RollbackFailure(ROLLBACK_FAILURE) from error
        if isinstance(failure, KeyboardInterrupt):
            raise SetupFailure("Interrupted. Changes rolled back.") from None
        if path == receipt and not isinstance(failure, SetupFailure):
            raise SetupFailure(
                "Could not update the setup receipt. Changes rolled back."
            ) from None
        raise
    finally:
        handles.close()


def sync_folder(folder):
    if os.name == "posix":
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def sync_drive(file):
    """Wait for the drive itself. On a Mac fsync leaves the data in its cache."""
    if sys.platform == "darwin":
        import fcntl

        try:
            fcntl.fcntl(file.fileno(), fcntl.F_FULLFSYNC)
            return
        except OSError as error:
            # Only a drive that does not know this gets the usual question. It would hide a real error.
            if error.errno == errno.EIO:
                raise
    os.fsync(file.fileno())


def describe_change(before, after, aliases=()):
    return {
        "before": None if before is None else b64encode(before).decode("ascii"),
        "after": None if after is None else sha256(after).hexdigest(),
        "size": None if after is None else len(after),
        "aliases": list(aliases),
    }


def write_note(home, note):
    staged = home / f"{NOTE}.new"
    for path in (home / NOTE, staged):
        checked_path(home, path)
    if staged.exists():
        staged.unlink()

    def open_private(name, flags):
        return os.open(name, flags, 0o600)

    try:
        with open(staged, "xb", opener=open_private) as file:
            file.write(json.dumps(note).encode())
            file.flush()
            sync_drive(file)
        os.replace(staged, home / NOTE)
    except (Exception, KeyboardInterrupt):
        if staged.exists():
            staged.unlink()
        raise
    sync_folder(home)


def remove_note(home, note):
    """The files have to be on the drive before the note about them goes."""
    folders = {home, *((home / key).parent for key in note["files"])}
    for folder in folders:
        if folder.is_dir():
            sync_folder(folder)
    with (home / NOTE).open("r+b") as file:
        sync_drive(file)
    (home / NOTE).unlink()
    sync_folder(home)


@contextmanager
def noted_setup(home, plan, new_folders):
    """Keep a note on the drive while files change, so the next command can take them back."""
    note = {
        "files": {
            path.relative_to(home).as_posix(): describe_change(before, after)
            for path, (before, after) in plan.items()
            # A file that was missing before must not count as deleted later.
            if before != after or before is None
        },
        "folders": sorted(new_folders),
        "staging": [STAGING],
    }
    write_note(home, note)
    try:
        yield note
    except RollbackFailure:
        raise
    except Exception as error:
        # After a real error of the drive nobody knows what it has stored.
        if getattr(error, "errno", None) != errno.EIO:
            remove_note(home, note)
        raise
    remove_note(home, note)


def read_note(home):
    path = home / NOTE
    if not os.path.lexists(path):
        return None
    skills = [folder for folder, _ in PROVIDERS.values()]
    others = {RECEIPT, *LEGACY_INSTRUCTIONS, *LEGACY_ALIASES}

    def is_ours(key):
        return not {"", ".", ".."} & set(re.split(r"[/\\:]", key)) and (
            key in others or any(key.startswith(folder + "/") for folder in skills)
        )

    try:
        checked_path(home, path)
        note = json.loads(path.read_bytes())
        if (
            set(note) != {"files", "folders", "staging"}
            or not all(
                is_ours(key)
                and all(is_ours(alias) for alias in entry["aliases"])
                and isinstance(entry["before"], (str, type(None)))
                and b64decode(entry["before"] or "", validate=True) is not None
                and (
                    entry["after"] is None
                    or re.fullmatch("[a-f0-9]{64}", entry["after"])
                    and entry["size"] >= 0
                )
                for key, entry in note["files"].items()
            )
            or not all(
                is_ours(folder)
                or any(f"{skill}/".startswith(f"{folder}/") for skill in skills)
                for folder in note["folders"]
            )
            or not all(
                re.fullmatch(r"\.goblins-setup-[a-f0-9]{16}", name)
                for name in note["staging"]
            )
        ):
            raise ValueError
    except (ValueError, LookupError, TypeError, AttributeError):
        raise SetupFailure(
            f"An earlier setup was cut off, and its note {path} is damaged. "
            "Nothing was touched. Move it to another folder and run the command again."
        ) from None
    return note


def read_noted(home, path, entry, staging):
    """The content of a file of a cut-off setup. A kill can leave its second name in our folder."""
    info = checked_path(home, path, linked=True)
    if not info:
        return None
    names = [path.parent / name / path.name for name in staging]
    ours = [name for name in names if name.exists() and path.samefile(name)]
    if info.st_nlink != (len(entry["aliases"]) or 1) + len(ours):
        raise ValueError(f"Review hardlinks to {path} before continuing.")
    return path.read_bytes()


def take_back(home, note, *, is_removal):
    """Bring back what stood here before a setup was cut off, or touch nothing at all."""
    old = note["files"].get(RECEIPT, {}).get("before")
    missing = [
        home / key
        for key in (json.loads(b64decode(old))["files"] if old else ())
        if key not in note["files"]
        and is_required(key.split("/", 2)[-1])
        and not os.path.lexists(home / key)
    ]
    # Somebody who took the files and the record away has started anew.
    is_outdated = bool(missing) and not os.path.lexists(home / RECEIPT)
    if missing and not is_outdated and not is_removal:
        reason = f"An earlier setup was cut off, and {missing[0]} was deleted after that."
        raise SetupFailure(describe_new_start(home, reason))
    plan = {}
    linked = []
    changed = []
    kept = []
    for key, entry in () if is_outdated else note["files"].items():
        path = home / key
        aliases = [home / alias for alias in entry["aliases"]]
        if aliases:
            try:
                legacy_identity(home, aliases)
            except ValueError:
                # An editor can part the two names. A removal leaves these files alone too.
                kept += [str(alias) for alias in aliases if os.path.lexists(alias)]
                continue
        before = None if entry["before"] is None else b64decode(entry["before"])
        try:
            current = read_noted(home, path, entry, note["staging"])
        except ValueError as error:
            raise SetupFailure(
                f"An earlier setup was cut off. {str(error).rstrip('.')}. Nothing was touched. "
                "Move that file or folder to another folder and run the command again."
            ) from None
        if current == before:
            continue
        size = entry["size"]
        # Shared instructions are written in place, so their old end can still be there.
        if current is None or (
            size is not None
            and sha256(current[:size]).hexdigest() == entry["after"]
            and (len(current) == size or current[size:] == (before or b"")[size:])
        ):
            if aliases:
                linked.append(({path: (current, before)}, aliases))
            else:
                plan[path] = (current, before)
        else:
            changed.append(str(path))
    if changed:
        raise SetupFailure(
            f"An earlier setup was cut off, and these files were changed after that: {', '.join(changed)}. "
            "Nothing was touched. Move them to another folder and run the command again."
        )
    # A second kill leaves a folder of this run too.
    note["staging"].append(STAGING)
    write_note(home, note)
    for path in (home / key for key in note["files"]):
        for name in note["staging"]:
            folder = path.parent / name
            # What is no longer as we made it stays.
            with suppress(ValueError):
                if checked_path(home, folder, directory=True):
                    if checked_path(home, folder / path.name, linked=True):
                        (folder / path.name).unlink()
                    with suppress(OSError):
                        folder.rmdir()
    for change, aliases in linked:
        apply_changes(home, change, aliases=aliases)
    apply_changes(home, plan)
    remove_folders(home, note["folders"])
    part = home / f"{OWN_PYTHON}.part"
    if python_version(part):
        if (part / "old").exists() and not (home / OWN_PYTHON).exists():
            (part / "old").rename(home / OWN_PYTHON)
        remove_python_copy(part)
    remove_note(home, note)
    if is_outdated:
        print("An earlier setup was cut off, and its files were deleted after that. Forgot it.")
        return
    print("An earlier setup was cut off. Took it back first.")
    if kept:
        print(
            f"Kept {' and '.join(kept)} as they are, because they were changed after that."
        )


def remove_legacy_rule(home, key, entry, records, note):
    if not isinstance(entry, dict) or set(entry) != {
        "aliases",
        "rule",
        "prior",
        "prefix",
        "suffix",
    }:
        raise ValueError("Unrecognized record")
    aliases = entry["aliases"]
    known = {name: home / name for name in LEGACY_INSTRUCTIONS}
    known.update(
        {
            sha256(os.fsencode(home / name)).hexdigest(): home / name
            for name in LEGACY_ALIASES
        }
    )
    if (
        not isinstance(aliases, list)
        or not all(isinstance(alias, str) and alias in known for alias in aliases)
        or key not in aliases
        or len(set(aliases)) != len(aliases)
        or set(aliases) & records.keys() != {key}
        or any(
            name != key
            and isinstance(other, dict)
            and isinstance(other.get("aliases"), list)
            and key in other["aliases"]
            for name, other in records.items()
        )
    ):
        raise ValueError("Unverified aliases")
    rule = entry["rule"]
    prior = entry["prior"]
    prefix = entry["prefix"]
    suffix = entry["suffix"]
    if not isinstance(rule, str) or not rule:
        raise ValueError("Unrecognized rule")
    newline = "\r\n" if "\r\n" in rule else "\n"
    for paragraph in (rule, prior) if prior else (rule,):
        if (
            not isinstance(paragraph, str)
            or sha256(paragraph.replace(newline, "\n").encode()).hexdigest()
            not in RELEASE_RULES
        ):
            raise ValueError("Unrecognized rule")
    if prior:
        if prefix != "" or suffix != "":
            raise ValueError("Unrecognized replacement")
    elif (
        prior not in (None, "")
        or prefix not in ("", newline, newline * 2)
        or suffix != newline
        or (prior is None and prefix)
    ):
        raise ValueError("Unrecognized insertion")

    paths = [known[alias] for alias in aliases]
    legacy_identity(home, paths)
    if ".codex/AGENTS.md" in aliases and checked_path(
        home, home / ".codex/AGENTS.override.md"
    ):
        raise ValueError("Overridden instructions")
    path = home / key
    before = path.read_bytes()
    text = before.decode("utf-8")
    head, found, tail = text.partition(prefix + rule + suffix)
    if (
        not found
        or "\0" in text
        or re.search(r"\bgoblins\b", head + tail, re.IGNORECASE)
        or re.search(r"(?:^|\s|\ufeff)@(?:[.~\\/]|[\w-]+[.:\\/])", text)
        or inside_example(head)
        or inside_example(text)
        or re.match(r"\r?\n[ \t]+\S", suffix + tail)
        or (not suffix and tail and not tail.startswith(("\n", "\r\n")))
        or (not prefix and head and not head.endswith("\n"))
    ):
        raise ValueError("Edited or ambiguous instructions")
    if head and tail and not head.endswith("\n") and not tail.startswith(("\n", "\r")):
        head += suffix
    restored = head + (prior or "") + tail
    after = (
        restored.encode() if restored or prior is not None or len(paths) > 1 else None
    )
    check_write(home, path, linked=len(paths) > 1)
    linked = [alias.relative_to(home).as_posix() for alias in paths]
    note["files"][key] = describe_change(
        before, after, linked if len(paths) > 1 else ()
    )
    write_note(home, note)
    apply_changes(home, {path: (before, after)}, aliases=paths)


def check_newer_release(home, saved, custom_claude):
    """Name a newer release before anything fails on a receipt only that release can read."""
    try:
        own = release_version((ROOT / "goblins/SKILL.md").read_bytes())
        shared = shared_skill_directories(home, ("goblins",))
        core = shared.get("") or shared.get("goblins")
        if core and custom_claude:
            return
        installed = {}
        for agent in PROVIDERS:
            path = home / PROVIDERS[core[0] if core else agent][0] / "goblins/SKILL.md"
            if not (agent == "claude-code" and custom_claude) and checked_path(
                home, path
            ):
                installed[agent] = release_version(path.read_bytes())
    except (OSError, ValueError):
        # The checks below name a link, another place or a file nobody can read.
        return
    folders = {agent: f"{PROVIDERS[agent][0]}/goblins" for agent in installed}
    # A newer release may have added to a whole record. A damaged one counts for nothing.
    try:
        state = json.loads(saved)
        files, known = state["files"].keys(), state["folders"]
    except (ValueError, TypeError, KeyError, AttributeError):
        files, known = (), None
    recorded = [agent for agent in installed if f"{folders[agent]}/SKILL.md" in files]
    if not isinstance(known, list) or any(
        folders[agent] in known for agent in installed if agent not in recorded
    ):
        recorded = []
    newest = max((installed[agent] for agent in recorded or installed), default=())
    if not own or newest <= own:
        return
    message = describe_newer(newest, own)
    # The newer installer stops at the same damage, so then no way back is promised.
    if recorded:
        python = "python"
        if python_version(home / OWN_PYTHON):
            python = f"~/{OWN_PYTHON}/bin/python3"
        command = f'{python} -B install.py --rollback "{ROOT}" --apply'
        if {"$", "`"} & set(str(ROOT)):
            # Between double quotes PowerShell and Bash replace $ and `, and cmd knows no other quotes.
            command = f"{python} -B install.py --rollback '{ROOT}' --apply\nIn cmd run this instead: {command}"
        message += (
            f"\nTo go back to {dotted(own)}, run this in the folder of Goblins {dotted(newest)}: {command}\n"
            f"If the folder after --rollback is gone by then, unpack goblins-{dotted(own)}.zip and name that folder."
        )
    raise ValueError(message)


def install(home, args):
    note = read_note(home)
    if note:
        if args.preview or not (args.command or args.apply):
            way = "without the preview" if args.command else "with --apply"
            if args.verify:
                way += " instead of --verify"
            raise ValueError(
                "An earlier setup was cut off, and nothing was changed now. "
                f"Run the same command {way}. It takes that setup back first and then goes on."
            )
        take_back(home, note, is_removal=args.uninstall)
    receipt = home / RECEIPT
    try:
        info = checked_path(home, receipt)
    except ValueError:
        raise SetupFailure(
            f"Review redirected setup receipt manually. {receipt} is no file of its own. "
            "Move it to another folder and run the command again."
        ) from None
    except OSError:
        raise SetupFailure("Could not check the setup receipt.") from None
    saved = receipt.read_bytes() if info else None
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    custom_claude = Path(override) if override else None
    if custom_claude and not custom_claude.is_absolute():
        raise ValueError("Set CLAUDE_CONFIG_DIR to an absolute path and try again.")
    if custom_claude == home / ".claude":
        custom_claude = None
    if saved is not None and not args.rollback:
        check_newer_release(home, saved, custom_claude)
    state = json.loads(saved) if saved is not None else {"files": {}, "folders": []}
    if (
        not isinstance(state, dict)
        or set(state) != {"files", "folders"}
        or not isinstance(state["files"], dict)
        or not isinstance(state["folders"], list)
        or not all(isinstance(name, str) for name in state["folders"])
    ):
        raise ValueError("Unexpected setup receipt. Review it manually.")
    known = (
        {LEGACY_AFK, LEGACY_DESIGN}
        | {f"goblins/{name}" for name in CORE_FILES}
        | {f"{name}/SKILL.md" for name in companions("all", has_design=True)}
    )
    permitted = {
        f"{folder}/{file}" for folder, _ in PROVIDERS.values() for file in known
    }
    check_roots = not args.uninstall or bool(
        state["files"].keys() - LEGACY_INSTRUCTIONS
    )
    records = {}
    legacy = {}
    for key, entry in state["files"].items():
        if key in LEGACY_INSTRUCTIONS:
            legacy[key] = entry
            continue
        fields = {"prior", "digest", "aliases"}
        if isinstance(entry, dict) and "rea_design_folder" in entry:
            if (
                not key.endswith("/" + DESIGN_FILE)
                or not isinstance(entry["rea_design_folder"], bool)
                or entry.get("prior") is not None
                or key.replace(DESIGN_FILE, LEGACY_DESIGN) in state["files"]
            ):
                raise ValueError("Invalid design replacement in setup receipt.")
            fields.add("rea_design_folder")
        if key not in permitted or (
            not isinstance(entry, dict)
            or set(entry) != fields
            or not isinstance(entry["digest"], str)
            or not re.fullmatch("[a-f0-9]{64}", entry["digest"])
            or (entry["prior"] is not None and not isinstance(entry["prior"], str))
        ):
            raise ValueError("Invalid receipt entry. Review it manually.")
        records[key] = entry
    paired = {
        key.split("/")[2] for key, entry in records.items() if entry["aliases"] != [key]
    }
    shared = shared_skill_directories(home, paired) if check_roots else {}
    if any(
        entry["aliases"] != skill_aliases(key, shared) for key, entry in records.items()
    ):
        raise ValueError("Invalid receipt entry. Review it manually.")
    if check_roots and custom_claude:
        profile = Path(os.path.abspath(custom_claude))
        codex = home / PROVIDERS["codex"][0]
        if shared or profile == codex.parent or profile.is_relative_to(codex):
            raise ValueError(
                "Cannot skip Claude Code when both providers share skills."
            )
    folders = set(state["folders"])
    parents = {
        parent.as_posix()
        for key in state["files"]
        for parent in Path(key).parents
        if parent != Path(".")
    }
    if not folders <= parents:
        raise ValueError("Unexpected directories in receipt.")

    if args.uninstall and custom_claude:
        skipped = {key for key in records if key.startswith(".claude/")}
        if skipped or ".claude/CLAUDE.md" in legacy:
            print(SKIPPED_CLAUDE)
            for key in skipped:
                del records[key]
            legacy.pop(".claude/CLAUDE.md", None)
            if not records and not legacy:
                raise ValueError("No eligible provider selected.")
    new_python = find_new_python(home) if args.command else None
    setup = plan_setup(
        home, args, records, custom_claude, shared, folders, new_python
    )
    if not setup:
        return
    plan, changed, is_upgrade = setup

    def verify_roots(*, recovering=False):
        if recovering:
            # A detached alias is harmless for recovery only while the physical root remains.
            for name, (agent, _, identity) in shared.items():
                folder = home / PROVIDERS[agent][0] / name
                root = checked_path(home, folder, directory=True)
                if not root or (root.st_dev, root.st_ino) != identity:
                    raise ValueError("Physical skill directory changed during setup.")
        elif check_roots:
            check_skill_destinations(home, shared, changed, custom_claude)

    verify_roots()
    new_folders = set()
    for path, (before, after) in plan.items():
        if before is None and after is not None:
            new_folders.update(
                p.relative_to(home).as_posix()
                for p in path.parents
                if home in p.parents and not checked_path(home, p, directory=True)
            )
    if args.uninstall:
        for path in plan:
            del state["files"][path.relative_to(home).as_posix()]
        for key in legacy:
            del state["files"][key]
        kept = {
            name
            for name in folders
            if any(key.startswith(name + "/") for key in state["files"])
        }
        folders -= kept
        state["folders"] = sorted(kept)
    else:
        state["files"] = records | legacy
        removed = {
            name
            for name in folders
            & {
                path.parent.relative_to(home).as_posix()
                for path, (_, after) in plan.items()
                if after is None
                and path.parent.name
                in (
                    "afk",
                    "autopilot",
                    "rea-design",
                    "goblins-design",
                    "workflows",
                    "shared",
                )
            }
            if not any(key.startswith(name + "/") for key in state["files"])
        }
        folders -= removed
        state["folders"] = sorted(folders | new_folders)
    if not args.uninstall and not changed:
        updated = saved
    else:
        updated = (
            json.dumps(state, indent=2, sort_keys=True).encode()
            if state["files"]
            else None
        )
    if saved != updated or args.command:
        plan[receipt] = (saved, updated)
    for path, (before, after) in plan.items():
        if before != after:
            try:
                check_write(home, path)
            except (OSError, ValueError):
                if path == receipt:
                    raise SetupFailure("Cannot update the setup receipt.") from None
                raise
        if path == receipt and (args.details or not args.command):
            print("update" if after else "remove", path)
    if args.verify:
        if any(before != after for before, after in plan.values()):
            raise ValueError("The requested installation differs from disk.")
        print("Verified requested files on disk. Check discovery in T3 separately.")
        return
    if not args.command and not args.apply:
        if args.uninstall:
            for key in legacy:
                print(f"Remove the old Goblins rule if unchanged: {key}")
            describe_shared_work(home)
            describe_own_python(home)
        print("Preview only. No changes made.")
        return

    with noted_setup(home, plan, new_folders) as note:
        with bring_python(home, new_python):
            apply_changes(home, plan, new_folders=new_folders, verify_roots=verify_roots)
        if args.uninstall:
            legacy_folders = folders & {Path(key).parent.as_posix() for key in legacy}
            removed = folders - legacy_folders
            # Retry blocked folders after the rules, so none can stop that cleanup.
            remove_folders(home, removed)
            try:
                for key, entry in legacy.items():
                    try:
                        remove_legacy_rule(home, key, entry, legacy, note)
                        removed |= legacy_folders & {Path(key).parent.as_posix()}
                    except SetupFailure as error:
                        raise type(error)(
                            f"Legacy cleanup failed after updating the receipt. {error}"
                        ) from None
                    except (OSError, ValueError, RuntimeError) as error:
                        if getattr(error, "errno", None) == errno.EIO:
                            raise
                        print(
                            f"Skipped legacy cleanup for {Path(key).name}. Could not verify safe removal."
                        )
            finally:
                finish_folders(home, removed)
                describe_shared_work(home)
                describe_own_python(home)
        else:
            finish_folders(home, removed)
    if args.command:
        print("Verified the installed files.")
        if new_python:
            print(f"Python {python_version(home / OWN_PYTHON)} is in {home / OWN_PYTHON}.")
        if is_upgrade:
            print("Existing Goblins rules were left unchanged.")
        print(NEXT_STEP)
    else:
        print(
            "Verified planned files. Restart affected idle agent sessions and check skill visibility in T3."
        )


def main():
    parser = InstallerParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "command",
        nargs="?",
        choices=("install", "update"),
        help="Install or update Goblins. Omit for flag-only use.",
    )
    parser.add_argument("--agent", choices=PROVIDER_TOOLS, nargs="+")
    parser.add_argument("--bundle", choices=("core", "essentials", "all"))
    parser.add_argument(
        "--with",
        choices=("goblins-design",),
        dest="design",
        help="Also install the optional design checklist",
    )
    parser.add_argument("--details", action="store_true", help="List tools and files")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Show the install or update plan without changes",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Write the reviewed changes")
    mode.add_argument(
        "--verify", action="store_true", help="Check the requested state without writes"
    )
    version = parser.add_mutually_exclusive_group()
    version.add_argument(
        "--previous", type=Path, help="Verified previous release root for upgrades"
    )
    version.add_argument(
        "--rollback",
        type=Path,
        help="Restore selected managed files from a verified older release",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Undo all recorded changes on this machine",
    )
    args = parser.parse_args()
    if args.rollback and (
        args.command
        or args.uninstall
        or (not args.agent and (args.bundle or args.design))
    ):
        parser.error(
            "Use --rollback alone for everything recorded, or with --agent and the original bundle."
        )
    if args.command:
        if args.apply or args.verify or args.uninstall:
            parser.error("Use install or update without mode flags.")
    elif args.preview:
        parser.error("Use --preview with install or update.")
    elif args.uninstall:
        if args.agent or args.bundle or args.design or args.previous:
            parser.error(
                "Removal uses the recorded installation. Omit provider and setup options."
            )
    elif not args.agent and not args.rollback:
        parser.error("Select at least one provider with --agent.")
    if args.agent and not args.command:
        args.bundle = args.bundle or "essentials"
    home = Path.home().resolve()
    try:
        with only_setup(home):
            install(home, args)
    except KeyboardInterrupt:
        sys.exit("Setup stopped: Interrupted. Check files and receipt before retrying.")
    except (ValueError, OSError, KeyError, TypeError) as error:
        if getattr(error, "errno", None) == errno.EIO:
            state, way = "Nothing is left half done.", ""
            if os.path.lexists(home / NOTE):
                state = "The files may not be stored yet."
                way = " It takes this setup back first and then goes on."
            error = (
                f"The drive reported an error ({error.strerror}). {state} "
                f"Check the drive and run the command again.{way}"
            )
        sys.exit(f"Setup stopped: {error}")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
