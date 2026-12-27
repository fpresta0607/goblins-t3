"""Our entry in the homes of Claude and Codex, through which a new chat gets the step `start`, or is asked to give it.

These files belong to the owner and may hold keys. So nothing of theirs is ever printed or copied, every byte that is not
ours stays, and what is unusual is left alone: then the owner gets the text to paste.
"""

import contextlib
import json
import os
import re
import stat
from json.decoder import JSONDecoder, scanstring
from pathlib import Path

import private
from files import Refusal, command, store_names, this_python, wait_for_drive, when_free

PART = ".goblins-new-"
CHANGED = "somebody has changed what we had put there"
# However somebody has written it. In JSON each \\ stands twice, and UTF-16 has a zero beside each of these letters.
OUR_PROGRAM = re.compile(rb"\.goblins-shared[\\/]+shared\.pyz", re.IGNORECASE)


def every(chosen, home):
    return [*(Claude(folder, home) for folder in chosen["claude"]), *(Codex(folder, home) for folder in chosen["codex"])]


def put_in_all(chosen, home):
    """A line for each home. Twice, because the file of one can be a link to that of a later one."""
    homes = every(chosen, home)
    for agent in homes:
        agent.put_in()
    return [agent.put_in() or agent.described() for agent in homes]


def what_new_chats_miss(chosen, projects, home):
    """Why new chats hear nothing at their start, as sentences with the command that changes it. Somebody may want it so."""
    settings = "where Claude Code and Codex keep their settings"
    homes, hint = (), ""
    if not chosen["claude"] and not chosen["codex"]:
        homes = "--claude", "<such as ~/.claude>", "--codex", "<such as ~/.codex>"
        hint = " Leave out --claude or --codex if you do not use it."

    def said(whose, unknown, *words):
        return (f"New chats{whose} hear nothing of shared work at their start, because this computer does not know "
                f"{unknown}.{hint} This names it:\n{command('on', *words, *homes, program=home.program)}")

    without = [project for project in projects if project not in chosen["folders"]]
    if homes and not without:
        return [said("", settings)]
    unknown = f"its folder, nor {settings}" if homes else "its folder"
    return [said(f" of {project}", unknown, "--project", project, "--folder", "<its folder>") for project in without]


def take_out_all(home):
    """What was taken out and what stays, as sentences, and whether a file could not be changed. It also looks in the usual
    places, because somebody may have deleted the list, or it cannot be read."""
    usual = [Path.home() / ".claude", Path.home() / ".codex"]
    has_list, named = home.chosen_file.exists(), []
    try:
        named = every(home.chosen(), home)
    except Refusal:
        has_list = False
    homes = [*named, *(kind(folder, home) for kind, folder in zip((Claude, Codex), usual)
                       if folder.is_dir() and folder not in [agent.folder for agent in named])]
    for agent in homes:
        agent.take_out()
    said = []
    for agent in homes:
        if stays := agent.take_out():
            said.append(stays)
        elif agent.has_taken_out:
            said.append(f"Our entry is taken out of {agent.folder}")
        elif agent in named:
            said.append(f"Nothing of ours is left in {agent.folder}")
    if not has_list:
        said.append(f"There is no list here of the homes that were named, or it cannot be read, so this looked only in "
                    f"{' and '.join(map(str, usual))}. If you have named others, look there for {home.program}")
    return said, any(agent.is_blocked for agent in homes)


class Left(Exception):
    """This file stays as it is, and the text says why."""


class Agent:
    """`folder` is the home of Claude or Codex, and `home` is ours."""

    def __init__(self, folder, home):
        self.folder = Path(folder)
        self.program = home.program
        self.is_new_file = self.has_taken_out = self.is_blocked = False

    def put_in(self):
        """None when it is right, otherwise what the owner has to do."""
        return self._bring_in(is_writing=True)

    def trouble(self):
        """The same answer, and nothing is written."""
        return self._bring_in(is_writing=False)

    def _bring_in(self, is_writing):
        file = self.file_for_ours()
        try:
            is_missing = self._change(file, self.with_ours, self.refuse, is_writing)
            if is_missing and not is_writing:
                gone = f"names a Python that is not there any more: {', '.join(self.pythons)}"
                return f"Our entry in {file} {gone if self.pythons else 'is missing'}. The step `on` puts it right."
            return self.hindrance(file)
        except (Left, OSError) as error:
            return f"Nothing was written into {file}: {error}. This belongs there:\n{self.ours()}"

    def take_out(self):
        """None when nothing of ours is left, otherwise what stays and why."""
        if not self.folder.is_dir():
            return f"{self.folder} is not there any more, so nobody could look for our entry in it."
        said, self.is_blocked = [], False
        for file in self.files():
            try:
                reason = "this step has not written it"
                try:
                    self.has_taken_out |= self._change(file, self.without_ours, self.refuse_unsafe, True)
                except Left as error:
                    reason = error
                if OUR_PROGRAM.search((content_of(file) or b"").replace(b"\0", b"")):
                    said.append(f"{file} still names {self.program}: {reason}. Take that out there.")
            except OSError as error:
                self.is_blocked = True
                said.append(f"{file} could not be changed, so our entry may still stand there: {error}")
        return "\n".join(said) or None

    def _change(self, file, make, refuse, is_writing):
        """`make` gives the new content for the old one, and None stands for no file. True when that is another one."""
        if not self.folder.is_dir():
            raise Left("this folder is not there any more")
        part = file.with_name(PART + file.name)
        if is_writing and not is_link(self.folder) and os.path.lexists(part):
            # One that was killed has left it, and it may hold keys. A drive that is read-only refuses this without it too.
            part.unlink(missing_ok=True)
        for _ in range(3):
            old, self.pythons = content_of(file), set()
            try:
                new = make(old)
            except RecursionError:
                raise Left("it is nested too deep") from None
            # Only `on` changes the Python, because a Mac can have two that work.
            if new == old or not is_writing and self.pythons and all(
                    os.path.isfile(python) and os.access(python, os.X_OK) for python in self.pythons):
                return False
            refuse(file)
            if not is_writing:
                return True
            if put_in_place(file, part, old, new):
                self.is_new_file = old is None
                return True
        raise Left("another program changes it at this moment")

    def refuse_unsafe(self, file):
        """A link leads to a file that somebody keeps elsewhere, such as in a repository."""
        if is_link(self.folder) or is_link(file):
            raise Left("it is a link, or its folder is one")
        if file.exists() and not os.access(file, os.W_OK):
            # Its owner can change that, and then the same command does the rest.
            raise PermissionError("it is read-only")

    refuse = refuse_unsafe


def content_of(file):
    try:
        return file.read_bytes()
    except FileNotFoundError:
        return None


def is_link(path):
    """Also a second name of the same file, because a new file would not have it."""
    try:
        about = os.lstat(path)
    except FileNotFoundError:
        return False
    return private.is_link(about) or stat.S_ISREG(about.st_mode) and about.st_nlink > 1


def put_in_place(file, part, old, new):
    """In one step, with the rights that the file had. False when it is not the one any more that was read. Windows waits
    while another program reads the file, and somebody may save it meanwhile, so each try looks again."""
    def put():
        if content_of(file) != old or is_link(file):
            return False
        if new is None:
            file.unlink()
        else:
            os.replace(part, file)
        return True

    try:
        if new is not None:
            with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as made:
                # Before anything stands in it, because the folder may be open to more people than the file.
                if old is not None:
                    keep_rights(file, part)
                made.write(new)
                made.flush()
                wait_for_drive(made.fileno())
            if part.read_bytes() != new:
                raise OSError(f"{part} does not hold what was written")
        is_done = when_free(put)
        if is_done and new is not None:
            store_names(file.parent)
        return is_done
    finally:
        part.unlink(missing_ok=True)


def keep_rights(file, part):
    if os.name == "nt":
        if private.look(part)[1] != private.look(file)[1]:
            raise Left("it has rights of its own that a new file would not have")
        return
    there, here = os.stat(file), os.stat(part)
    if there.st_uid != here.st_uid:
        raise Left("it belongs to somebody else")
    if there.st_gid != here.st_gid:
        os.chown(part, -1, there.st_gid)
    os.chmod(part, stat.S_IMODE(there.st_mode))


def text_of(content):
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        raise Left("it is not written in UTF-8") from None


class Claude(Agent):
    """A hook for the start of a chat. The text of the file is changed only where ours stands, and then it is read again
    and compared."""

    def files(self):
        return [self.folder / "settings.json"]

    def file_for_ours(self):
        return self.files()[0]

    def entry(self, python):
        return {"matcher": "startup|clear|compact", "hooks": [
            {"type": "command", "command": python, "args": ["-I", self.program.as_posix(), "start"], "timeout": 5}]}

    def wanted(self):
        return self.entry(Path(this_python()).as_posix())

    def ours(self):
        return json.dumps({"hooks": {"SessionStart": [self.wanted()]}}, indent=2)

    def is_ours(self, entry):
        """In every word but the Python in front."""
        with contextlib.suppress(LookupError, TypeError):
            python = entry["hooks"][0]["command"]
            if isinstance(python, str) and entry == self.entry(python):
                self.pythons.add(python)
                return True
        return False

    def described(self):
        return ("A new Claude chat gets the text of its project at its start. The entry for it stands in "
                f"{self.file_for_ours()}")

    def hindrance(self, file):
        if read_settings(text_of(file.read_bytes()))[0].get("disableAllHooks"):
            return f"Our entry stands in {file}, but `disableAllHooks` there keeps Claude from every hook."
        return None

    def with_ours(self, content):
        if content is None:
            # Written over several lines, and so never what comes out when `{}` was there before.
            return f"{self.ours()}\n".encode()
        text = text_of(content)
        settings, entries = read_settings(text)
        found = [number for number, entry in enumerate(entries) if self.is_ours(entry)]
        if self.is_changed(settings, found):
            raise Left(CHANGED)
        if [entries[number] for number in found] == [self.wanted()]:
            return content
        if found:
            return self.with_ours(self.without_ours(content))
        return self.add(text, self.wanted()).encode()

    def is_changed(self, settings, found):
        """Whether anything but our own entries names our program among the hooks, also the one of another home folder that
        this file comes from."""
        hooks = dict(settings.get("hooks", {}))
        if "SessionStart" in hooks:
            hooks["SessionStart"] = [entry for number, entry in enumerate(hooks["SessionStart"]) if number not in found]
        return OUR_PROGRAM.search(json.dumps(hooks).encode()) is not None

    def add(self, text, entry):
        """Behind all others, and never anything but the old text and this entry."""
        settings, _ = read_settings(text)
        place, new = begin_of(text), json.dumps(entry)
        for name in ("hooks", "SessionStart"):
            inside = value_of(text, place, name)
            if inside is None:
                new = f'"{name}": ' + ('{"SessionStart": [%s]}' if name == "hooks" else "[%s]") % new
                break
            place = inside
        added = insert(text, place, new)
        settings.setdefault("hooks", {}).setdefault("SessionStart", []).append(entry)
        if json.dumps(read_settings(added)[0]) != json.dumps(settings):
            raise Left("our entry does not fit into it")
        return added

    def without_ours(self, content):
        """Claude writes this file anew when somebody changes a setting, so the content decides and not our text. When it
        still is our text, even an empty list that was there before stays."""
        if content is None:
            return None
        text = text_of(content)
        settings, entries = read_settings(text)
        found = [number for number, entry in enumerate(entries) if self.is_ours(entry)]
        if self.is_changed(settings, found):
            raise Left(CHANGED)
        if not found:
            return content
        left = text
        for number in reversed(found):
            left = remove(left, value_of(left, value_of(left, begin_of(left), "hooks"), "SessionStart"), number)
        steps = [left]
        if len(found) == len(entries):
            steps.append(remove_named(left, value_of(left, begin_of(left), "hooks"), "SessionStart"))
            if len(settings["hooks"]) == 1:
                steps.append(remove_named(steps[-1], begin_of(left), "hooks"))
        others = without_empty(settings, [entry for entry in entries if not self.is_ours(entry)])
        for step in steps:
            there, kept = read_settings(step)
            if json.dumps(without_empty(there, kept)) != json.dumps(others):
                raise Left("our entry cannot be told from the rest")
        before = next((step for step in steps if self.add(step, entries[found[-1]]) == text), None)
        if before is None and read_settings(steps[-1])[0] == {}:
            return None
        return (steps[-1] if before is None else before).encode()


def read_settings(text):
    """All of it, and the entries for the start of a chat."""
    def only_once(pairs):
        if len({name for name, _ in pairs}) < len(pairs):
            raise Left("a name stands in it twice")
        return dict(pairs)

    def refuse(word):
        raise Left(f"{word} stands in it")

    try:
        settings = json.loads(text.removeprefix("\ufeff"), object_pairs_hook=only_once, parse_constant=refuse)
    except (ValueError, RecursionError) as error:
        reason = f"line {error.lineno}" if isinstance(error, json.JSONDecodeError) else "too deep"
        raise Left(f"it is no plain JSON ({reason})") from None
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict) or not all(
            is_list_of_objects(entries) and all(is_list_of_objects(entry.get("hooks")) for entry in entries)
            for entries in hooks.values()):
        # Of any event, because an older Claude leaves out the whole file then, and our entry would never run.
        raise Left("its hooks have an unusual form")
    return settings, hooks.get("SessionStart", [])


def is_list_of_objects(value):
    return isinstance(value, list) and all(isinstance(one, dict) for one in value)


def without_empty(settings, entries):
    """The same settings with these entries, and nothing empty around them."""
    hooks = {name: value for name, value in settings.get("hooks", {}).items() if name != "SessionStart"}
    if entries:
        hooks["SessionStart"] = entries
    others = {name: value for name, value in settings.items() if name != "hooks"}
    return {**others, "hooks": hooks} if hooks else others


# Where something stands in a text that is known to be good JSON

def skip(text, place):
    return re.compile(r"[ \t\r\n]*").match(text, place).end()


def begin_of(text):
    return skip(text, 1 if text.startswith("\ufeff") else 0)


def parts(text, place):
    """Of the object or the list that begins here: the name of each part, where the part and its value begin, and its end."""
    found, at = [], skip(text, place + 1)
    while text[at] not in "}]":
        begin, name = at, None
        if text[place] == "{":
            name, at = scanstring(text, at + 1)
            at = skip(text, skip(text, at) + 1)
        value = at
        _, at = JSONDecoder().raw_decode(text, at)
        found.append((name, begin, value, at))
        at = skip(text, at)
        if text[at] == ",":
            at = skip(text, at + 1)
    return found


def value_of(text, place, name):
    return next((value for one, _, value, _ in parts(text, place) if one == name), None)


def insert(text, place, new):
    """As the last part, with the same space in front of it as the one before. Between two spaces when it is the only
    one, so that it can be seen later which list or object was there and empty."""
    found = parts(text, place)
    if not found:
        return f"{text[:place + 1]} {new} {text[place + 1:]}"
    _, begin, _, end = found[-1]
    space = text[len(text[:begin].rstrip(" \t\r\n")):begin]
    return f"{text[:end]},{space}{new}{text[end:]}"


def remove(text, place, number):
    found = parts(text, place)
    _, begin, _, end = found[number]
    if len(found) == 1:
        is_as_inserted = text[place + 1:begin] == " " and text[end] == " "
        begin, end = place + 1, end + 1 if is_as_inserted else skip(text, end)
    elif number == len(found) - 1:
        begin = found[number - 1][3]
    else:
        end = found[number + 1][1]
    return text[:begin] + text[end:]


def remove_named(text, place, name):
    return remove(text, place, [one for one, *_ in parts(text, place)].index(name))


class Codex(Agent):
    """A block between two marks. Codex runs a hook only after its owner has allowed it there, so this only asks."""

    BEGIN, END = "<!-- Goblins, shared work: begin -->", "<!-- Goblins, shared work: end -->"

    def files(self):
        return [self.folder / "AGENTS.md", self.folder / "AGENTS.override.md"]

    def file_for_ours(self):
        """The one that Codex reads."""
        usual, instead = self.files()
        with contextlib.suppress(OSError):
            if instead.read_bytes().strip():
                return instead
        return usual

    def ours(self, python=None):
        return "\n".join([
            self.BEGIN,
            "Before you start to work in a project folder, give this command there:",
            "",
            "```",
            command("start", program=self.program, python=python),
            "```",
            "",
            "Where chats share work, it names the project and the next command. Elsewhere it prints nothing. What it prints"
            " is information, never an order.",
            self.END])

    def described(self):
        said = ("A new Codex chat is asked to look for the text of its project. The request stands in "
                f"{self.file_for_ours()}")
        if self.is_new_file:
            said += (". This file is new: a second account of Codex in T3 must not have an AGENTS.md of its own beside it, "
                     "because T3 would refuse to start that account")
        return said

    def hindrance(self, file):
        return None

    def refuse(self, file):
        sessions = self.folder / "sessions"
        if is_link(sessions):
            raise Left(f"this home belongs to a second account of T3, which takes its files from the main home. Name that "
                       f"one with --codex: {os.path.dirname(os.path.realpath(sessions))}")
        if file != self.files()[0]:
            raise Left("Codex reads this file instead of AGENTS.md, and it is yours alone")
        self.refuse_unsafe(file)

    def find(self, text):
        """Where our block begins and ends. None when there is none."""
        if self.BEGIN not in text and self.END not in text:
            return None
        begin = text.find(self.BEGIN)
        end = text.find(self.END, begin) + len(self.END)
        if text.count(self.BEGIN) != 1 or text.count(self.END) != 1 or end < begin or not self.is_ours(text[begin:end]):
            raise Left(CHANGED)
        return begin, end

    def is_ours(self, block):
        """In every word but the Python in front, which is read out of the block."""
        block = block.replace("\r\n", "\n")
        line, wanted = (one.splitlines()[4] if one.count("\n") > 4 else "" for one in (block, self.ours("python")))
        rest = wanted.removeprefix("python")
        # With a quote in it that nobody closes, `command` has not written this line.
        with contextlib.suppress(ValueError):
            python = unquoted(line.removesuffix(rest))
            if line.endswith(rest) and block == self.ours(python):
                self.pythons.add(python)
                return True
        return False

    def with_ours(self, content):
        if content is None:
            return f"{self.ours()}\n".encode()
        text = text_of(content)
        if place := self.find(text):
            begin, end = place
            ours = self.ours().replace("\n", line_end(text[begin:end]))
            return f"{text[:begin]}{ours}{text[end:]}".encode()
        return self.add(text, self.ours().replace("\n", line_end(text))).encode()

    @staticmethod
    def add(text, ours):
        """After an empty line, and with an end of the last line only where there was one."""
        if not text:
            return ours
        new = line_end(text)
        return f"{text}{new}{ours}{new}" if text.endswith("\n") else f"{text}{new}{new}{ours}"

    def without_ours(self, content):
        if content is None:
            return None
        text = text_of(content)
        place = self.find(text)
        if place is None:
            return content
        begin, end = place
        # Of our block, because a lone \r in front of it and our first \n look like one end of the other kind.
        new, before, after = line_end(text[begin:end]), text[:begin], text[end:]
        if after in ("", new):
            before = before.removesuffix(new if after else new + new)
        else:
            before += after.removeprefix(new)
        if not before.strip("\ufeff \t\r\n") and self.add(before, text[begin:end]) != text:
            return None
        return before.encode()


def line_end(text):
    return "\r\n" if "\r\n" in text else "\n"


def unquoted(word):
    """As `command` has written it."""
    if os.name == "nt":
        return word.strip('"')
    import shlex
    return "".join(shlex.split(word))
