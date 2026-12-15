"""Preview, install, update or remove a reviewed Goblins release offline."""

import argparse
import errno
import json
import os
import re
import shutil
import sys
import tempfile
from base64 import b64decode, b64encode
from hashlib import sha256
from pathlib import Path
from zlib import crc32

ROOT = Path(__file__).resolve().parent
PROVIDERS = {
    "codex": (".agents/skills", ".codex/AGENTS.md"),
    "claude-code": (".claude/skills", ".claude/CLAUDE.md"),
}


ESSENTIALS = {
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
    "rea": ["rea-design"],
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
LEGACY_FILES = ("SKILL.md", "routing.txt")
PREVIOUS_FILES = (*LEGACY_FILES, "icon.png", "status.html")
REFERENCE_FILES = ("setup.md", "placement.md", "inbox.md", "schedules.md")
CORE_FILES = (*PREVIOUS_FILES, *REFERENCE_FILES)
NEXT_STEP = 'Open T3 and type "$goblins set up"'


def ask(prompt):
    try:
        return input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Cancelled. No changes made.")


def read_package(root, *, allow_legacy=False):
    folder = root / "goblins"
    names = {p.name for p in folder.iterdir()}
    is_legacy = allow_legacy and names in (set(LEGACY_FILES), set(PREVIOUS_FILES))
    if folder.is_symlink() or (not is_legacy and names != set(CORE_FILES)):
        raise ValueError(f"Expected only {', '.join(CORE_FILES)} in goblins/")
    files = {}
    for name in sorted(names):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular {name}")
        files[name] = (
            path.read_bytes()
            if name == "icon.png"
            else path.read_text(encoding="utf-8").encode()
        )
    skill = files["SKILL.md"].decode()
    rule = files["routing.txt"].decode()
    if (
        not skill.startswith("---\nname: goblins\ndescription: ")
        or not skill.partition("\n---\n")[2].strip()
        or not re.match(r"^- In T3 Code, use (?:the )?`goblins`", rule)
        or any(not line.startswith("  ") for line in rule.splitlines()[1:])
        or '`mode: "auto"`' not in rule
    ):
        raise ValueError("Unrecognized Goblins package")
    if any(name in skill for name in set(CORE_FILES) - names):
        raise ValueError("Missing files referenced by the previous release.")
    if "icon.png" not in files:
        return files
    if not is_legacy:
        links = re.findall(r"(?<!!)\[[^\]\n]+\]\(([^)\n]+)\)", skill)
        for name in REFERENCE_FILES:
            if name not in links:
                raise ValueError(f"Missing link to {name} in SKILL.md")
            text = files[name].decode()
            if "\0" in text or not re.match(r"^#{1,6} \S[^\n]*\n\s*\S", text):
                raise ValueError(f"Incomplete {name}")
    icon = files["icon.png"]
    if not icon.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR") or not icon.endswith(
        b"\0\0\0\0IEND\xaeB\x60\x82"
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


def companions(bundle, root=ROOT):
    sources = {}
    for group in (ESSENTIALS, EXTRAS) if bundle == "all" else (ESSENTIALS,):
        for collection, names in group.items():
            for name in names:
                sources[name] = root / "companions" / collection / name / "SKILL.md"
    return sources if bundle != "core" else {}


def edit_rule(content, rule, previous):
    text = content.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    rule = rule.rstrip("\n").replace("\n", newline)
    if "\x00" in text or re.search(r"(?:^|\s|\ufeff)@(?:[.~\\/]|[\w-]+[.:\\/])", text):
        raise ValueError("Check instruction encoding and imports manually.")
    if re.search(r"\bgoblins\b", text, re.IGNORECASE):
        for known in (rule, previous.rstrip("\n").replace("\n", newline)):
            if not known:
                continue
            match = re.search(r"(?m)^" + re.escape(known) + r"(?=\r?$)", text)
            if match:
                head, tail = text[: match.start()], text[match.end() :]
                if (
                    re.search(r"\bgoblins\b", head + tail, re.IGNORECASE)
                    or re.match(r"\r?\n[ \t]+\S", tail)
                    or inside_example(head)
                ):
                    continue
                return (head + rule + tail).encode(), {
                    "rule": rule,
                    "prior": known,
                    "prefix": "",
                    "suffix": "",
                }
        raise ValueError(
            "Existing Goblins instructions differ, repeat or are examples. Reconcile manually."
        )
    if inside_example(text):
        raise ValueError(
            "Close the example in the instructions before appending a rule."
        )
    prefix = "" if not text else newline if text.endswith("\n") else newline * 2
    return (text + prefix + rule + newline).encode(), {
        "rule": rule,
        "prior": "",
        "prefix": prefix,
        "suffix": newline,
    }


def inside_example(text):
    fence = None
    for match in re.finditer(r"(?m)^[ \t]*(```+|~~~+)(.*)$", text):
        if fence is None:
            fence = match[1]
        elif match[1].startswith(fence) and not match[2].strip():
            fence = None
    return bool(fence or text.rfind("<!--") > text.rfind("-->"))


def checked_targets(home, requested, shared_aliases):
    # Compare both provider trees, even when only one was selected.
    locations = {}
    for file in {name for name in requested.values() if name}:
        for folder, _ in PROVIDERS.values():
            locations[home / folder / file] = file
    for _, instructions in PROVIDERS.values():
        locations[home / instructions] = None
    extra = {path.resolve(strict=True) for path in shared_aliases}
    if any(
        path.is_symlink() or not path.is_file() for path in shared_aliases
    ) or extra.intersection(locations):
        raise ValueError("Only additional regular instruction hardlinks may be listed.")
    verified = set()
    resolved = {}
    for target, name in requested.items():
        path = target.resolve()
        if (
            path not in requested
            or requested[path] != name
            or (target.is_symlink() and not path.exists())
        ):
            raise ValueError(f"Review redirected destination manually: {target}")
        aliases = {
            other
            for other, role in locations.items()
            if role == name and other.resolve() == path
        }
        if not aliases <= requested.keys():
            raise ValueError(f"Select both providers sharing {path}")
        additional = set()
        if path.exists():
            if not path.is_file():
                raise ValueError(f"Expected a file at {path}")
            if path.stat().st_nlink > 1:
                linked = [
                    other
                    for other, role in locations.items()
                    if role == name
                    and other.exists()
                    and not other.is_symlink()
                    and other.samefile(path)
                ]
                additional = {other for other in extra if other.samefile(path)}
                if (
                    name
                    or len(linked) + len(additional) != path.stat().st_nlink
                    or not set(linked) <= requested.keys()
                ):
                    raise ValueError(f"Review hardlinked destination manually: {path}")
                path = min(linked)
                aliases.update(linked)
                verified.update(additional)
        identity = sorted(other.relative_to(home).as_posix() for other in aliases)
        identity.extend(
            sorted(sha256(os.fsencode(other)).hexdigest() for other in additional)
        )
        resolved[path] = (name, identity)
    if extra != verified:
        raise ValueError(
            "Each additional alias must be a hardlink to selected user instructions."
        )
    for other in sorted(verified):
        print("shared instructions also affect", other)
    return resolved


def check_write(path):
    parent = path.parent
    while not parent.exists():
        if parent.is_symlink():
            raise ValueError(f"Dangling directory link: {parent}")
        parent = parent.parent
    if (
        not parent.is_dir()
        or not os.access(parent, os.W_OK)
        or not parent.stat().st_mode & 0o222
    ):
        raise ValueError(f"Cannot write in {parent}")
    if path.exists() and (
        not path.is_file()
        or not path.stat().st_mode & 0o222
        or not os.access(path, os.W_OK)
    ):
        raise ValueError(f"Cannot update {path}")


def write_change(path, before, after):
    if (
        path.resolve() != path
        or (path.read_bytes() if path.exists() else None) != before
    ):
        raise ValueError(f"Destination changed during setup: {path}")
    if after is None:
        path.unlink()
    elif before is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(after)
    elif path.stat().st_nlink > 1:
        # Atomic replacement would split the verified instruction links.
        path.write_bytes(after)
    else:
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory) / path.name
            staged.write_bytes(after)
            staged.chmod(path.stat().st_mode & 0o777)
            staged.replace(path)


def undo(path, content, entry):
    if content is None:
        return None
    if "rule" in entry:
        text = content.decode("utf-8")
        block = entry["prefix"] + entry["rule"] + entry["suffix"]
        head, found, tail = text.partition(block)
        if (
            not found
            or text.count(entry["rule"]) != 1
            or inside_example(head)
            or re.match(r"\r?\n[ \t]+\S", entry["suffix"] + tail)
            or (not entry["suffix"] and tail and not tail.startswith(("\n", "\r\n")))
            or (not entry["prefix"] and head and not head.endswith("\n"))
        ):
            raise ValueError(f"Routing changed in {path}. Reconcile manually.")
        if (
            head
            and tail
            and not head.endswith("\n")
            and not tail.startswith(("\n", "\r"))
        ):
            head += entry["suffix"]
        restored = head + (entry["prior"] or "") + tail
        return restored.encode() if restored or entry["prior"] is not None else None
    if sha256(content).hexdigest() != entry["digest"]:
        raise ValueError(f"Local edits in {path}. Reconcile before removal.")
    if path.name == "icon.png" and entry["prior"] is not None:
        return b64decode(entry["prior"], validate=True)
    return entry["prior"].encode() if entry["prior"] is not None else None


def plan_setup(home, args, records):
    rule_paths = {home / instructions for _, instructions in PROVIDERS.values()}
    known = {f"goblins/{name}" for name in CORE_FILES} | {
        f"{name}/SKILL.md" for name in companions("all")
    }
    permitted = {
        home / folder / file: file for folder, _ in PROVIDERS.values() for file in known
    }
    permitted.update(dict.fromkeys(rule_paths))
    if not isinstance(records, dict) or not records.keys() <= {
        p.relative_to(home).as_posix() for p in permitted
    }:
        raise ValueError("Unexpected setup receipt. Review it manually.")
    for key, entry in records.items():
        is_rule = home / key in rule_paths
        if (
            not isinstance(entry, dict)
            or "prior" not in entry
            or ("rule" in entry) != is_rule
            or (
                is_rule
                and (
                    not isinstance(entry["rule"], str)
                    or not entry["rule"].startswith("- In T3 Code, use ")
                )
            )
        ):
            raise ValueError("Invalid receipt entry. Review it manually.")
    if args.uninstall:
        requested = {home / key: permitted[home / key] for key in records}
        for path, name in list(requested.items()):
            for other, role in permitted.items():
                if role == name and (
                    other.resolve() == path
                    or (other.exists() and path.exists() and other.samefile(path))
                ):
                    requested[other] = name
    else:
        current = read_package(ROOT)
        old = read_package(args.previous, allow_legacy=True) if args.previous else {}
        if args.rollback:
            old, current = current, read_package(args.rollback, allow_legacy=True)
        if args.command and args.activate:
            print("Proposed user routing rule:")
            print(current["routing.txt"].decode())
        sources = {f"goblins/{name}": value for name, value in current.items()}
        selected = companions(args.bundle, args.rollback or ROOT)
        for name, source in selected.items():
            if source.resolve() != source or not source.is_file():
                raise ValueError(f"Missing reviewed companion: {name}")
            value = source.read_text(encoding="utf-8")
            if not re.match(
                rf"\A---\nname: {re.escape(name)}\ndescription: \S[^\n]*\n---\n\s*\S",
                value,
            ):
                raise ValueError(f"Unexpected companion: {name}")
            sources[f"{name}/SKILL.md"] = value.encode()
        requested = {}
        for agent in args.agent:
            folder, instructions = PROVIDERS[agent]
            if (args.command == "update" or args.rollback) and not (
                home / folder / "goblins/SKILL.md"
            ).is_file():
                raise ValueError(
                    f"No Goblins installation for {agent}. Use install first."
                )
            requested.update({home / folder / file: file for file in sources})
            if args.rollback:
                for name in CORE_FILES:
                    file = f"goblins/{name}"
                    requested[home / folder / file] = file
            if args.activate:
                requested[home / instructions] = None

    plan = {}
    targets = checked_targets(home, requested, args.shared_alias)
    for path, (name, aliases) in targets.items():
        before = path.read_bytes() if path.exists() else None
        key = path.relative_to(home).as_posix()
        if key in records and records[key]["aliases"] != aliases:
            raise ValueError(
                f"Shared destinations changed at {path}. Review before continuing."
            )
        if key in records and path.name in REFERENCE_FILES and before is None:
            raise ValueError(f"Missing managed file at {path}. Reconcile manually.")
        if args.rollback and key not in records:
            if (
                path.name in REFERENCE_FILES
                and name in sources
                and (before is None or before.replace(b"\r\n", b"\n") != sources[name])
            ):
                raise ValueError(f"Rollback needs a matching unmanaged file at {path}.")
            continue
        recorded = (
            records.get(key) if args.command == "update" or args.rollback else None
        )
        if args.uninstall or (args.rollback and name and name not in sources):
            after = undo(path, before, records.pop(key))
            plan[path] = (before, after)
            continue
        if name is None:
            previous = (
                recorded["rule"].replace("\r\n", "\n")
                if recorded
                else old.get("routing.txt", b"").decode()
            )
            after, entry = edit_rule(
                before or b"", current["routing.txt"].decode(), previous
            )
            if before is None:
                entry["prior"] = None
            elif key in records and entry["prior"]:
                if records[key]["rule"] != entry["prior"]:
                    raise ValueError(
                        f"Routing differs from the recorded version at {path}."
                    )
                entry = {**records[key], "rule": entry["rule"]}
        else:
            after = sources[name]
            is_icon = name == "goblins/icon.png"
            if before is not None:
                installed = before if is_icon else before.replace(b"\r\n", b"\n")
                if (
                    key in records
                    and path.name in ("icon.png", "status.html", *REFERENCE_FILES)
                    and sha256(before).hexdigest() != records[key]["digest"]
                ):
                    raise ValueError(f"Local edits in {path}. Reconcile manually.")
                if installed == sources[name]:
                    after = before
                else:
                    if recorded:
                        is_previous = sha256(before).hexdigest() == recorded["digest"]
                    elif name.startswith("goblins/"):
                        is_previous = installed == old.get(path.name)
                    else:
                        source = selected[name.split("/")[0]]
                        prior = (
                            args.previous / source.relative_to(ROOT)
                            if args.previous
                            else None
                        )
                        is_previous = (
                            prior is not None
                            and prior.is_file()
                            and prior.read_text(encoding="utf-8").encode() == installed
                        )
                    if not is_previous:
                        if name.startswith("goblins/"):
                            raise ValueError(
                                f"Local difference at {path}. Reconcile edits manually. "
                                "For an older release use update, adding --previous "
                                "<verified-old-folder> for untracked files."
                            )
                        print("preserve existing companion", path)
                        if args.verify:
                            raise ValueError(
                                "Preserved companion differs from the reviewed bundle."
                            )
                        continue
            if key in records:
                prior = records[key]["prior"]
            elif before is None:
                prior = None
            else:
                prior = (
                    b64encode(before).decode("ascii") if is_icon else before.decode()
                )
            entry = {"digest": sha256(after).hexdigest(), "prior": prior}
        if before != after:
            records[key] = {**entry, "aliases": aliases}
        plan[path] = (before, after)
    if args.uninstall and records:
        raise ValueError("Shared file identities changed. Review before removal.")
    return plan, requested, targets


def install(home, args):
    receipt = home / RECEIPT
    if receipt.is_symlink() or (receipt.exists() and receipt.stat().st_nlink != 1):
        raise ValueError("Review redirected setup receipt manually.")
    saved = receipt.read_bytes() if receipt.exists() else None
    state = json.loads(saved) if saved is not None else {"files": {}, "folders": []}
    if not isinstance(state, dict) or set(state) != {"files", "folders"}:
        raise ValueError("Unexpected setup receipt. Review it manually.")
    records = state["files"]
    folders = {home / name for name in state["folders"]}
    parents = {p for key in records for p in (home / key).parents if home in p.parents}
    if not folders <= parents or any(path.resolve() != path for path in folders):
        raise ValueError("Unexpected directories in receipt.")
    plan, requested, targets = plan_setup(home, args, records)
    if not args.uninstall:
        for path, (before, after) in plan.items():
            if before is None and after is not None:
                folders.update(
                    p for p in path.parents if home in p.parents and not p.exists()
                )
        state["folders"] = sorted(p.relative_to(home).as_posix() for p in folders)
    updated = json.dumps(state, indent=2, sort_keys=True).encode() if records else None
    if saved != updated:
        plan[receipt] = (saved, updated)
    for path, (before, after) in plan.items():
        if before != after:
            check_write(path)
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
    has_changes = any(before != after for before, after in plan.values())
    if args.verify:
        if has_changes:
            raise ValueError("The requested installation differs from disk.")
        print("Verified requested files on disk. Check discovery in T3 separately.")
        return
    if args.command:
        if not has_changes:
            print("No changes planned. Check any preserved companions separately.")
            print(NEXT_STEP)
            return
        count = 1 + len(companions(args.bundle))
        prompt = (
            f"Apply these changes for {', '.join(args.agent)}, including any missing "
            f"skills in the {count}-skill bundle? [y/N] "
        )
        if ask(prompt) not in ("y", "yes"):
            print("Cancelled. No changes made.")
            return
        if checked_targets(home, requested, args.shared_alias) != targets:
            raise ValueError(
                "Shared destinations changed during preview. Review again."
            )
    elif not args.apply:
        print("Preview only. No changes made.")
        return

    changed = []
    try:
        for path, (before, after) in plan.items():
            if before != after:
                write_change(path, before, after)
                changed.append(path)
        for path, (_, after) in plan.items():
            if (path.read_bytes() if path.exists() else None) != after:
                raise ValueError(f"Readback failed: {path}")
    except (OSError, ValueError):
        for path in reversed(changed):
            before, after = plan[path]
            write_change(path, after, before)
        raise
    if args.uninstall:
        for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
            try:
                folder.rmdir()
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    raise
    print(
        "Verified planned files. Restart affected idle agent sessions and check skill visibility in T3."
    )
    if args.command:
        print(NEXT_STEP)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "command",
        nargs="?",
        choices=("install", "update"),
        help="Interactively preview and approve a full bundle. Omit for flag-only use.",
    )
    parser.add_argument("--agent", choices=PROVIDERS, nargs="+")
    parser.add_argument(
        "--shared-alias",
        action="append",
        type=Path,
        default=[],
        help="Additional authorized hardlink of a user instructions file. Repeat for each extra link.",
    )
    parser.add_argument("--bundle", choices=("core", "essentials", "all"))
    parser.add_argument(
        "--activate", action="store_true", help="Include user routing instructions"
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
    if args.rollback:
        if args.command or args.uninstall:
            parser.error(
                "Use --rollback with --agent and the original bundle selection."
            )
        args.rollback = args.rollback.resolve(strict=False)
    for label, tool in (
        ("Codex", "codex"),
        ("Claude Code", "claude"),
        ("Git", "git"),
        ("GitHub CLI", "gh"),
    ):
        print(f"{label} ({tool})", "on PATH" if shutil.which(tool) else "not on PATH")
    if args.command:
        if args.apply or args.verify or args.uninstall or args.activate:
            parser.error(
                "Interactive commands ask for routing and approval separately. Omit mode flags."
            )
        if not args.agent:
            choice = ask("Choose installed providers (codex, claude-code or both): ")
            if choice not in (*PROVIDERS, "both"):
                parser.error("Choose codex, claude-code or both.")
            args.agent = list(PROVIDERS) if choice == "both" else [choice]
        args.activate = ask("Include Goblins routing in user instructions? [y/N] ") in (
            "y",
            "yes",
        )
        print("\nPreview for", ", ".join(args.agent))
    elif args.uninstall:
        if args.agent or args.bundle or args.previous or args.activate:
            parser.error(
                "Removal uses the recorded installation. Omit provider and setup options."
            )
    elif not args.agent:
        parser.error("Select --agent codex, claude-code or both.")
    args.bundle = args.bundle or ("all" if args.command else "essentials")
    home = Path.home().resolve()
    for provider, variable, default in [
        ("codex", "CODEX_HOME", ".codex"),
        ("claude-code", "CLAUDE_CONFIG_DIR", ".claude"),
    ]:
        if (
            (args.uninstall or provider in args.agent)
            and os.environ.get(variable)
            and Path(os.environ[variable]).resolve() != home / default
        ):
            parser.error(
                f"Custom {variable}. Use manual setup at the effective location."
            )
    if (
        args.activate
        and "codex" in args.agent
        and (home / ".codex/AGENTS.override.md").exists()
    ):
        parser.error("Inspect AGENTS.override.md and apply the routing rule manually.")
    try:
        install(home, args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"Setup stopped: {error}")


if __name__ == "__main__":
    main()
