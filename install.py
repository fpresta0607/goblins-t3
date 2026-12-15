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
from contextlib import ExitStack
from difflib import unified_diff
from hashlib import sha256
from pathlib import Path
from zlib import crc32

ROOT = Path(__file__).resolve().parent
PROVIDERS = {
    "codex": (".agents/skills", ".codex/AGENTS.md"),
    "claude-code": (".claude/skills", ".claude/CLAUDE.md"),
}
INSTRUCTIONS = {file: agent for agent, (_, file) in PROVIDERS.items()}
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
PROVIDER_OVERRIDES = {
    "codex": ("CODEX_HOME", ".codex"),
    "claude-code": ("CLAUDE_CONFIG_DIR", ".claude"),
}
SHARED_INSTRUCTIONS = {
    ".agents/AGENTS.md": "Shared agents",
    ".pi/agent/AGENTS.md": "Pi",
    ".gemini/GEMINI.md": "Antigravity / Gemini CLI",
    ".gemini/AGENTS.md": "Antigravity",
    ".gemini/config/AGENTS.md": "Antigravity",
    ".gemini/config/GEMINI.md": "Antigravity",
    ".config/opencode/AGENTS.md": "OpenCode",
    ".kiro/steering/AGENTS.md": "Kiro",
    ".fx/AGENTS.md": "fx",
}
# SHA-256 of LF routing paragraphs without the final newline, v0.1.0 and v0.2.0-2.
RELEASE_RULES = {
    "7cc581627cc2bf29f3935918852c4e0ecd393272a0f485c4c4ab63aeef31bf04",
    "7409fa3313ed50eae30b6964333f70b6d10b918b9bdab5948b1025ffde7b77e6",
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
NEXT_STEP = 'Open T3 and type "Set up Goblins"'


class InstallerParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, f"Setup stopped: {message.rstrip('.')}. See --help.\n")


class SkipRouting(ValueError):
    """A user-facing reason for leaving one set of instructions alone."""


class SetupFailure(ValueError):
    """A receipt or recovery failure that cannot be treated as optional."""


def ask(prompt, *, routing=False):
    try:
        answer = input(prompt).strip().lower()
        if not sys.stdin.isatty():
            print()
        return answer
    except (EOFError, KeyboardInterrupt):
        if routing:
            return "no"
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


def companions(bundle, root=ROOT):
    sources = {}
    for group in (ESSENTIALS, EXTRAS) if bundle == "all" else (ESSENTIALS,):
        for collection, names in group.items():
            for name in names:
                sources[name] = root / "companions" / collection / name / "SKILL.md"
    return sources if bundle != "core" else {}


def edit_rule(text, rule, previous):
    newline = "\r\n" if "\r\n" in text else "\n"
    rule = rule.rstrip("\n").replace("\n", newline)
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


def checked_targets(home, requested, shared_aliases, *, interactive=False):
    # Compare all provider trees, even when only one was selected.
    locations = {}
    for file in {name for name in requested.values() if name}:
        for folder, _ in PROVIDERS.values():
            locations[home / folder / file] = file
    instruction_links = {}
    if None in requested.values():
        for instructions in (*INSTRUCTIONS, *SHARED_INSTRUCTIONS):
            target = home / instructions
            if interactive:
                # realpath also covers junctions and tolerates cyclic links.
                source = Path(os.path.realpath(target))
                if (
                    target.parent.is_symlink()
                    or Path(os.path.realpath(target.parent)) != target.parent
                ):
                    instruction_links[target] = (source, "redirected folder")
                    continue
                if target.is_symlink() or source != target:
                    instruction_links[target] = (source, "symbolic link")
                    continue
            if instructions in INSTRUCTIONS:
                locations[target] = None
    extra = {path.resolve(strict=True) for path in shared_aliases}
    if any(
        path.is_symlink() or not path.is_file() for path in shared_aliases
    ) or extra.intersection(locations):
        raise ValueError("Only additional regular instruction hardlinks may be listed.")
    known = set()
    if None in requested.values():
        for name in SHARED_INSTRUCTIONS:
            path = home / name
            if (
                path not in instruction_links
                and path.is_file()
                and path.resolve() == path
            ):
                known.add(path)
    verified = set()
    resolved = {}
    for target, name in requested.items():
        if target in instruction_links:
            raise SkipRouting(instruction_links[target][1])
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
        if not aliases <= requested.keys() and (name or not interactive):
            raise ValueError(f"Select all providers sharing {path}")
        additional = set()
        linked_file = None
        if path.exists():
            if not path.is_file():
                raise ValueError(f"Expected a file at {path}")
            if path.stat().st_nlink > 1:
                linked = {
                    other
                    for other, role in locations.items()
                    if role == name
                    and other.exists()
                    and other.resolve() == other
                    and other.samefile(path)
                }
                additional = {other for other in extra | known if other.samefile(path)}
                if (
                    name
                    or len(linked) + len(additional) != path.stat().st_nlink
                    or (not interactive and not linked <= requested.keys())
                ):
                    if interactive:
                        raise SkipRouting("check file links")
                    raise ValueError(
                        f"Review every hardlink to {path} before continuing."
                    )
                path = min(linked)
                aliases.update(linked)
                verified.update(additional)
                info = path.stat()
                linked_file = (info.st_dev, info.st_ino, info.st_nlink)
        for source, reason in instruction_links.values():
            if source in aliases or source in additional:
                raise SkipRouting(reason)
        identity = sorted(other.relative_to(home).as_posix() for other in aliases)
        identity.extend(
            sorted(sha256(os.fsencode(other)).hexdigest() for other in additional)
        )
        resolved[path] = (name, identity, additional, linked_file)
    if not extra <= verified:
        raise ValueError(
            "Each additional alias must be a hardlink to selected user instructions."
        )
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


def write_change(path, before, after, linked_file=None):
    if (
        path.resolve() != path
        or (path.read_bytes() if path.exists() else None) != before
    ):
        raise ValueError(f"Destination changed during setup: {path}")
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
                file.write(after)
                file.truncate()
                file.flush()
            except Exception:
                file.seek(0)
                file.write(before)
                file.truncate()
                file.flush()
                raise
    elif before is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = path.open("xb")
        try:
            with file:
                file.write(after)
        except Exception:
            path.unlink()
            raise
    elif path.stat().st_nlink != 1:
        raise ValueError(f"Review new hardlinks to {path} before retrying.")
    elif after is None:
        path.unlink()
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
        return (
            restored.encode()
            if restored or entry["prior"] is not None or path.stat().st_nlink > 1
            else None
        )
    if sha256(content).hexdigest() != entry["digest"]:
        raise ValueError(f"Local edits in {path}. Reconcile before removal.")
    if path.name == "icon.png" and entry["prior"] is not None:
        return b64decode(entry["prior"], validate=True)
    return entry["prior"].encode() if entry["prior"] is not None else None


def release_version(skill):
    match = re.search(rb"(?m)^Release `(\d+\.\d+\.\d+)`\.", skill)
    return tuple(map(int, match[1].split(b"."))) if match else ()


def select_scope(home, args, records):
    managed = {
        alias
        for entry in records.values()
        if "rule" not in entry
        for alias in entry["aliases"]
    }
    installed = {
        agent
        for agent, (folder, _) in PROVIDERS.items()
        if (home / folder / "goblins/SKILL.md").is_file()
    }
    recorded = {
        agent
        for agent, (folder, _) in PROVIDERS.items()
        if any(key.startswith(folder + "/") for key in managed)
    }

    # The receipt tracks physical installations. Eight clients can share one.
    def destination(client):
        return "claude-code" if client == "claude-code" else "codex"

    args.clients = args.agent
    if not args.clients:

        def has_profile(client):
            root = home / CLIENT_ROOTS[client]
            if args.command and client == "codex":
                # The profile may redirect independently of the shared skills.
                return root in home.iterdir()
            return root.is_dir()

        detected = [
            client
            for client, (_, tool) in PROVIDER_TOOLS.items()
            if shutil.which(tool)
            or has_profile(client)
            or (client == "antigravity" and (home / ".gemini/config/skills").is_dir())
        ]
        existing = recorded or installed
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
    args.agent = list(dict.fromkeys(destination(client) for client in args.clients))
    if args.activate and not set(args.clients).intersection(PROVIDERS):
        raise ValueError("Use skill-only setup for this provider. Omit --activate.")
    fresh = set(args.agent) - installed
    if fresh and (args.command == "update" or args.rollback or fresh & recorded):
        raise ValueError(
            f"Missing Goblins for {', '.join(sorted(fresh))}. Check the installation before updating."
        )
    bundles = {}
    for agent in args.agent:
        if args.bundle or agent in fresh:
            bundles[agent] = args.bundle or "all"
            continue
        folder = PROVIDERS[agent][0]
        bundles[agent] = "core"
        for group, bundle in ((ESSENTIALS, "essentials"), (EXTRAS, "all")):
            if any(
                f"{folder}/{name}/SKILL.md" in managed
                for names in group.values()
                for name in names
            ):
                bundles[agent] = bundle
    return bundles, fresh, managed


def routing_block(text):
    match = re.search(
        r"(?im)^- In T3 Code, use [^\n]*\bgoblins\b[^\n]*(?:\n  (?![-*+#] )\S[^\n]*)*",
        text.replace("\r\n", "\n"),
    )
    return match[0] if match else ""


def show_details(plan, preserved, rule):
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
    if rule:
        print("Goblins routing policy:")
        print(rule.rstrip())


def provider_labels(files):
    return [
        PROVIDER_TOOLS[agent][0]
        for file, agent in INSTRUCTIONS.items()
        if file in files
    ]


def validate_entry(key, entry):
    is_rule = key in INSTRUCTIONS
    if (
        not isinstance(entry, dict)
        or "prior" not in entry
        or not isinstance(entry.get("aliases"), list)
        or key not in entry["aliases"]
        or not all(isinstance(alias, str) for alias in entry["aliases"])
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


def instruction_text(home, aliases, before):
    if ".codex/AGENTS.md" in aliases and (home / ".codex/AGENTS.override.md").exists():
        raise SkipRouting("AGENTS.override.md")
    try:
        text = (before or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise SkipRouting("unsupported encoding") from None
    if "\x00" in text:
        raise SkipRouting("unsupported encoding")
    if re.search(r"(?:^|\s|\ufeff)@(?:[.~\\/]|[\w-]+[.:\\/])", text):
        raise SkipRouting("possible import")
    return text


def rule_entry(before, entry, recorded):
    if before is None:
        entry["prior"] = None
    elif recorded and entry["prior"]:
        if recorded["rule"] != entry["prior"]:
            raise ValueError("Routing differs from the recorded version.")
        entry = {**recorded, "rule": entry["rule"]}
    return entry


def plan_setup(home, args, records):
    known = {f"goblins/{name}" for name in CORE_FILES} | {
        f"{name}/SKILL.md" for name in companions("all")
    }
    permitted = {
        home / folder / file: file for folder, _ in PROVIDERS.values() for file in known
    }
    if not args.command:
        permitted.update(dict.fromkeys(home / name for name in INSTRUCTIONS))
    if not records.keys() <= {p.relative_to(home).as_posix() for p in permitted}:
        raise ValueError("Unexpected setup receipt. Review it manually.")
    for key, entry in records.items():
        validate_entry(key, entry)
    preserved = []
    if not args.uninstall:
        bundles, fresh, managed = select_scope(home, args, records)
    for agent, (variable, default) in PROVIDER_OVERRIDES.items():
        if (
            (args.uninstall or agent in args.agent)
            and os.environ.get(variable)
            and not (
                args.command
                and agent == "codex"
                and Path(os.environ[variable]) == home / default
            )
            and Path(os.environ[variable]).resolve() != home / default
        ):
            raise ValueError(
                f"Custom {variable}. Use manual setup at the effective location."
            )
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
        version = release_version(current["SKILL.md"])
        if args.command and not version:
            raise ValueError("Check the release version in goblins/SKILL.md.")
        sources = {f"goblins/{name}": value for name, value in current.items()}
        selected = {}
        for bundle in set(bundles.values()):
            selected.update(companions(bundle, args.rollback or ROOT))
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
        for agent, bundle in bundles.items():
            folder, instructions = PROVIDERS[agent]
            for name in current:
                file = f"goblins/{name}"
                requested[home / folder / file] = file
            for name in companions(bundle):
                file = f"{name}/SKILL.md"
                path = home / folder / file
                if not args.bundle and agent not in fresh:
                    if not path.exists():
                        continue
                    if f"{folder}/{file}" not in managed:
                        preserved.append(path)
                        continue
                requested[path] = file
            if args.rollback:
                for name in CORE_FILES:
                    file = f"goblins/{name}"
                    requested[home / folder / file] = file
            if args.activate and (agent in args.clients or instructions in records):
                requested[home / instructions] = None

    plan = {}
    shared = [] if args.command else args.shared_alias
    approved_aliases = {path.resolve(strict=True) for path in shared}
    targets = checked_targets(home, requested, shared)
    for path, (name, aliases, additional, _) in targets.items():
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
        recorded = records.get(key) if args.command or args.rollback else None
        if args.uninstall or (args.rollback and name and name not in sources):
            after = undo(path, before, records.pop(key))
            plan[path] = (before, after)
            continue
        if name is None:
            try:
                text = instruction_text(home, aliases, before)
            except SkipRouting as reason:
                raise ValueError(
                    f"Review instructions at {path} manually ({reason})."
                ) from None
            previous = (
                recorded["rule"] if recorded else old.get("routing.txt", b"").decode()
            )
            after, entry = edit_rule(
                text, current["routing.txt"].decode(), previous.replace("\r\n", "\n")
            )
            if (
                before != after
                and key not in records
                and not additional <= approved_aliases
            ):
                raise ValueError(
                    "Approve each additional hardlink with --shared-alias or use install."
                )
            entry = rule_entry(before, entry, records.get(key))
        else:
            after = sources[name]
            is_icon = name == "goblins/icon.png"
            if before is not None:
                installed = before if is_icon else before.replace(b"\r\n", b"\n")
                if (
                    name == "goblins/SKILL.md"
                    and not args.rollback
                    and release_version(installed) > version
                ):
                    raise ValueError(
                        "A newer Goblins version is installed. Use that release or --rollback."
                    )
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
                        preserved.append(path)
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
    if not args.command:
        show_details(plan, preserved, "")
        return plan, requested, targets, None

    rule = current["routing.txt"].decode()
    if args.details:
        show_details(plan, preserved, rule)
    if preserved:
        print(f"Kept {len(preserved)} custom companion files.")
    changed = {path for path, (before, after) in plan.items() if before != after}
    label = "Goblins " + ".".join(map(str, version))
    consent = set()
    if not changed:
        print(f"{label} is already up to date.")
    else:
        names = ", ".join(PROVIDER_TOOLS[client][0] for client in args.clients)
        has_additions = any(
            plan[path][0] is None and path.name == "SKILL.md" for path in changed
        )
        action = "Install" if fresh else "Update"
        check_write(home / RECEIPT)
        for path in changed:
            check_write(path)
        count = len(changed)
        files = f"{count} skill file" + ("s" if count != 1 else "")
        if fresh:
            skills = 1 + len(companions(args.bundle or "all"))
            files = f"{skills} skills, {count} files" if skills > 1 else files
        print(f"{action} {label} for {names} ({files} and a private receipt).")
        if fresh:
            consent = {
                file
                for file, agent in INSTRUCTIONS.items()
                if agent in fresh and agent in args.clients
            }
            if consent:
                affected = ", ".join(provider_labels(consent))
                print(f"Optional routing changes user instructions for {affected}.")
            else:
                print("Skills only. Routing stays manual for these providers.")
        if not args.preview and (fresh or has_additions):
            if consent:
                prompt = "Install? [yes] skills only, [routing] include routing, [details], [N] cancel "
            else:
                prompt = "Apply these changes? [yes], [details], [N] cancel "
            answer = ask(prompt)
            if answer in ("d", "details"):
                show_details(plan, preserved, rule)
                answer = ask(prompt)
            if answer in ("y", "yes"):
                if fresh:
                    consent = None
            elif not consent or answer not in ("r", "routing"):
                print("Cancelled. No changes made.")
                return
    if args.preview:
        print("Preview only. No changes made.")
        consent = set()
    routing = (
        None
        if consent is None
        else (consent, rule, old.get("routing.txt", b"").decode())
    )
    return plan, requested, targets, routing


def check_receipt(receipt):
    try:
        if receipt.is_symlink() or (receipt.exists() and receipt.stat().st_nlink != 1):
            raise SetupFailure("Review redirected setup receipt manually.")
    except OSError:
        raise SetupFailure("Could not check the setup receipt.") from None


def apply_plan(home, args, state, saved, plan, requested, targets, *, routing=False):
    receipt = home / RECEIPT
    folders = {home / name for name in state["folders"]}
    if not args.uninstall:
        for path, (before, after) in plan.items():
            if before is None and after is not None:
                folders.update(
                    p for p in path.parents if home in p.parents and not p.exists()
                )
        state["folders"] = sorted(p.relative_to(home).as_posix() for p in folders)
    updated = (
        json.dumps(state, indent=2, sort_keys=True).encode() if state["files"] else None
    )
    if saved != updated or args.command:
        plan[receipt] = (saved, updated)
    for path, (before, after) in plan.items():
        if before != after:
            try:
                check_write(path)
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
        print("Preview only. No changes made.")
        return

    def verify_links():
        check_receipt(receipt)
        shared = [] if args.command else args.shared_alias
        if checked_targets(home, requested, shared, interactive=routing) != targets:
            raise ValueError(
                "Shared destinations changed during setup. Check the links."
            )

    verify_links()
    linked_files = {path: target[3] for path, target in targets.items() if target[3]}

    def restore(path):
        before, after = plan[path]
        if path.resolve() != path:
            raise ValueError("Destination moved during setup.")
        if (path.read_bytes() if path.exists() else None) != before:
            write_change(path, after, before, linked_files.get(path))
        if (path.read_bytes() if path.exists() else None) != before:
            raise ValueError("Restored content differs.")

    attempted = []
    try:
        for path, (before, after) in plan.items():
            if before != after:
                attempted.append(path)
                write_change(path, before, after, linked_files.get(path))
        path = None
        verify_links()
        for path, (_, after) in plan.items():
            if (path.read_bytes() if path.exists() else None) != after:
                raise ValueError(f"Readback failed: {path}")
    except Exception:
        is_receipt_failure = path == receipt
        # A write can fail after the data reached disk. Check even the last attempt.
        try:
            with ExitStack() as rollback:
                rollback.callback(verify_links)
                for destination in attempted:
                    rollback.callback(restore, destination)
        except Exception as error:
            raise SetupFailure(
                "Could not verify rollback. Check files and receipt before retrying."
            ) from error
        if is_receipt_failure:
            raise SetupFailure(
                "Could not update the setup receipt. Changes rolled back."
            ) from None
        raise
    if args.uninstall:
        for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
            try:
                folder.rmdir()
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                    raise
    if not args.command:
        print(
            "Verified planned files. Restart affected idle agent sessions and check skill visibility in T3."
        )
    return updated


def public_routing(home, args, state, saved, consent, rule, prior_rule):
    records = state["files"]
    handled = set()
    custom = {}
    skipped = {}
    for file in INSTRUCTIONS:
        if file in handled or (file not in consent and file not in records):
            continue
        affected = {file}
        try:
            if file in records:
                validate_entry(file, records[file])
                affected.update(INSTRUCTIONS.keys() & set(records[file]["aliases"]))
            if not any(INSTRUCTIONS[name] in args.agent for name in affected):
                continue
            requested = {home / file: None}
            targets = checked_targets(home, requested, [], interactive=True)
            path, (_, aliases, additional, _) = next(iter(targets.items()))
            key = path.relative_to(home).as_posix()
            affected.update(INSTRUCTIONS.keys() & set(aliases))
            handled.update(affected)
            if key != file and key in records:
                validate_entry(key, records[key])
            recorded = records.get(key)
            if (affected & records.keys()) - {key} or (
                recorded and not set(recorded["aliases"]) <= set(aliases)
            ):
                raise SkipRouting("check file links")
            before = path.read_bytes() if path.exists() else None
            text = instruction_text(home, aliases, before)
            if inside_example(text):
                raise SkipRouting("unclosed example")
            block = routing_block(text)
            has_rule = bool(re.search(r"\bgoblins\b", text, re.IGNORECASE))
            if recorded and not has_rule:
                continue
            if (
                has_rule
                and block != rule.rstrip("\n")
                and (
                    not block
                    or (recorded and recorded["rule"].replace("\r\n", "\n") != block)
                    or (
                        block != prior_rule.rstrip("\n")
                        and sha256(block.encode()).hexdigest() not in RELEASE_RULES
                    )
                )
            ):
                custom[path] = block
                continue
            try:
                after, entry = edit_rule(text, rule, block)
            except ValueError:
                custom[path] = block
                continue
            if before == after:
                continue
            entry = rule_entry(before, entry, recorded)
            check_write(path)
            if args.preview or (
                len(aliases) > 1 and (additional or not affected <= consent)
            ):
                labels = provider_labels(affected)
                labels.extend(
                    f"{label} (~/{name})"
                    for name, label in SHARED_INSTRUCTIONS.items()
                    if home / name in additional
                )
                print(
                    f"Routing update changes user instructions for {', '.join(labels)}."
                )
                if args.preview:
                    continue
                if ask("Update shared routing? [yes], [N] skip ", routing=True) not in (
                    "yes",
                    "y",
                ):
                    raise SkipRouting("declined")
            files = {**records, key: {**entry, "aliases": aliases}}
            candidate = {"files": files, "folders": state["folders"]}
            saved = apply_plan(
                home,
                args,
                candidate,
                saved,
                {path: (before, after)},
                requested,
                targets,
                routing=True,
            )
            state = candidate
            records = files
            continue
        except Exception as error:
            if isinstance(error, SetupFailure):
                raise
            # Optional routing must not undo verified skills or expose local errors.
            reason = (
                str(error) if isinstance(error, SkipRouting) else "manual review needed"
            )
        handled.update(affected)
        skipped.setdefault(reason, set()).update(affected)
    for reason, files in skipped.items():
        print(f"Skipped routing for {', '.join(provider_labels(files))} ({reason}).")
    if custom:
        print("Kept your custom Goblins rules. Use --details to compare locally.")
        if args.details:
            for path, block in custom.items():
                if block:
                    print(
                        "\n".join(
                            unified_diff(
                                block.splitlines(),
                                rule.splitlines(),
                                fromfile=f"{path} (local rule)",
                                tofile="Goblins routing policy",
                                lineterm="",
                            )
                        )
                    )


def install(home, args):
    receipt = home / RECEIPT
    check_receipt(receipt)
    saved = receipt.read_bytes() if receipt.exists() else None
    state = json.loads(saved) if saved is not None else {"files": {}, "folders": []}
    if (
        not isinstance(state, dict)
        or set(state) != {"files", "folders"}
        or not isinstance(state["files"], dict)
    ):
        raise ValueError("Unexpected setup receipt. Review it manually.")
    records = state["files"]
    folders = {home / name for name in state["folders"]}
    if args.command:
        # Keep prior routing entries opaque until the skill transaction has committed.
        records = {
            key: entry for key, entry in records.items() if key not in INSTRUCTIONS
        }
    parents = {p for key in records for p in (home / key).parents if home in p.parents}
    if args.command:
        for file in INSTRUCTIONS.keys() & state["files"].keys():
            parent = (home / file).parent
            if parent not in parents:
                folders.discard(parent)
    if not folders <= parents or any(path.resolve() != path for path in folders):
        raise ValueError("Unexpected directories in receipt.")
    setup = plan_setup(home, args, records)
    if not setup:
        return
    plan, requested, targets, routing = setup
    if not args.command:
        apply_plan(home, args, state, saved, plan, requested, targets)
        return
    changed = any(before != after for before, after in plan.values())
    if changed and not args.preview:
        state["files"].update(records)
        saved = apply_plan(home, args, state, saved, plan, requested, targets)
        print("Verified the installed files.")
    if routing:
        consent, rule, prior_rule = routing
        if consent or INSTRUCTIONS.keys() & state["files"].keys():
            public_routing(home, args, state, saved, consent, rule, prior_rule)
    if changed and not args.preview:
        print(NEXT_STEP)


def main():
    parser = InstallerParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "command",
        nargs="?",
        choices=("install", "update"),
        help="Install or update Goblins. Omit for flag-only use.",
    )
    parser.add_argument("--agent", choices=PROVIDER_TOOLS, nargs="+")
    parser.add_argument(
        "--shared-alias",
        action="append",
        type=Path,
        default=[],
        help="Additional authorized hardlink of a user instructions file. Repeat for each extra link.",
    )
    parser.add_argument("--bundle", choices=("core", "essentials", "all"))
    parser.add_argument(
        "--details", action="store_true", help="List tools, files and routing policy"
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Show the install or update plan without changes",
    )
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
    if args.command:
        if args.apply or args.verify or args.uninstall or args.activate:
            parser.error("Use install or update without mode flags.")
    elif args.preview:
        parser.error("Use --preview with install or update.")
    elif args.uninstall:
        if args.agent or args.bundle or args.previous or args.activate:
            parser.error(
                "Removal uses the recorded installation. Omit provider and setup options."
            )
    elif not args.agent:
        parser.error("Select at least one provider with --agent.")
    if not args.command:
        args.bundle = args.bundle or "essentials"
    home = Path.home().resolve()
    try:
        install(home, args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"Setup stopped: {error}")


if __name__ == "__main__":
    main()
