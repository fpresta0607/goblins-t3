"""The step `link`: opens projects to a second machine of the owner, closes them again, and lists what is open."""

import contextlib
import secrets
import shlex

import service
from chat import FOLDER
from files import Refusal, command, is_id, local_time, quoted, when_free, without_ids
from line import LONGEST_QUOTE, Line, plain
from link_way import orders
from steps import bring_in_line, for_chats_on, open_in_line, print_start, refuse_blocked


def link(home, arguments):
    settings = home.check()
    if arguments.machine is None:
        if arguments.ssh or arguments.project or arguments.off or arguments.anyway:
            raise Refusal("name the machine too, with --machine")
        return print_linked(settings)
    if arguments.anyway and not arguments.off:
        raise Refusal("--anyway belongs to --off")
    arguments.project = list(dict.fromkeys(arguments.project))
    with service.taken(home):
        settings = home.check()
        with open_in_line(home, settings) as store:
            (close_there if arguments.off else open_there)(home, store, settings, arguments)
    refuse_blocked(home, print_start(home))


def print_linked(settings):
    if not settings["machines"]:
        print("No machine is linked.")
    for name, machine in settings["machines"].items():
        print(f"{name}, which `ssh` reaches as {machine['ssh'] or 'nobody knows what yet'}. "
              f"Open to it: {', '.join(machine['keys']) or 'nothing'}")


@contextlib.contextmanager
def line_to(home, name, entry):
    """What goes wrong on the line comes out as ConnectionError, whatever was said there."""
    if entry.startswith("-") or not entry.isprintable():
        raise Refusal(f"{plain(entry)} is no name for ssh")
    with contextlib.closing(Line(entry, home.data / f"link-{name}.log")) as line:
        try:
            yield line
        except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as error:
            raise ConnectionError(f"what came from there is no answer of ours: {type(error).__name__}") from error


# Opening


def open_there(home, store, settings, arguments):
    """First the settings, then the database, then the machine: after a kill the same command finishes it."""
    name = arguments.machine
    known = settings["machines"].get(name, {"ssh": None, "keys": {}})
    entry = arguments.ssh or known["ssh"]
    if name in {key["machine"] for key in store.open_keys(FOLDER)}:
        raise Refusal(f"{name} is the name of this PC, so the other machine needs another one")
    if entry is None:
        raise Refusal("name the machine as you do after ssh, with --ssh")
    projects = [*known["keys"], *(project for project in arguments.project if project not in known["keys"])]
    if not projects:
        raise Refusal("name the project that this machine may use, with --project")
    here = {project["name"] for project in store.projects()}
    for project in projects:
        if project not in here:
            raise Refusal(f"there is no project {project} on this PC")
    try:
        with line_to(home, name, entry) as line:
            refuse_wrong_machine(home, settings, name, entry, line.machine())
            line.say(orders("link", settings))
            state, *more = line.hear()
            if state != "ready":
                raise ConnectionError("another helper there still holds our folder")
            machine, python, program, there = more
            if not is_id(machine) or [str, str, dict] != [type(python), type(program), type(there)]:
                raise ValueError
            refuse_wrong_machine(home, settings, name, entry, machine)
            unknown = {project: key for project, key in there.items() if is_id(key) and not store.has_key(key)}
            refuse_left_out(home, name, entry, projects, here & set(unknown))
            keys = {}
            for project in projects:
                # What lies there is newer than what a backup knows, and work may wait for it.
                adopted = unknown.get(project)
                keys[project] = (adopted if adopted not in keys.values() else None) or (
                    known["keys"].get(project)) or secrets.token_hex(16)
            settings["machines"][name] = {"id": machine, "ssh": entry, "keys": keys}
            follow(home, store, settings)
            line.say(keys)
            if line.hear() != ["done"]:
                raise ValueError
    except ConnectionError as error:
        raise Refusal(f"{name} is not linked: {error}. Put this right, and give the same command again.") from error
    print(f"{name} is linked. Open to it: {', '.join(keys)}")
    for project in set(unknown) - here:
        print(f"{plain(project)} was open to it too, and this database has no such project. What waits there for it "
              f"stays there and does not count.")
    print(for_chats_on(name))
    for project in keys:
        line = shlex.join([python, program, "page", "--project", project])
        print("".join(sign for sign in line if sign.isprintable()))


def follow(home, store, settings):
    home.write_settings(settings)
    for line in bring_in_line(home, store, settings):
        print(line)


def refuse_wrong_machine(home, settings, name, entry, machine):
    """A key belongs to a machine and not to a name, so each machine has one name, and each name one machine."""
    for other, about in settings["machines"].items():
        if (other == name) == (about["id"] == machine):
            continue
        what, how, more = f"{name} is linked, and this is another machine", "First take that back", []
        if other != name:
            # This entry leads to it, and after a move nobody knows another one.
            what, more = f"this machine is linked already, with the name {other}", ["--ssh", entry]
        elif about["ssh"] in (None, entry):
            how = "When the linked one is gone for good, this takes it back, and what waits there is lost"
            more = ["--anyway"]
        off = command("link", "--machine", other, "--off", *more, program=home.program)
        raise Refusal(f"{what}. {how}:\n{off}")


def refuse_left_out(home, name, entry, projects, unknown):
    """After a move with a backup that is older than the link. Not to name them would lose what waits there."""
    left_out = sorted(unknown - set(projects))
    if left_out:
        words = [word for project in [*projects, *left_out] for word in ("--project", project)]
        raise Refusal(f"{', '.join(left_out)} was open to this machine too, and this database does not know it. "
                      f"Open that too, or what waits there is lost:\n"
                      f"{command('link', '--machine', name, '--ssh', entry, *words, program=home.program)}")


# Closing


def close_there(home, store, settings, arguments):
    """First the machine, then its log, the settings and the database: after a kill the same command finishes it."""
    name = arguments.machine
    machine = settings["machines"].get(name)
    if machine is None:
        raise Refusal(f"no machine with the name {name} is linked")
    for project in arguments.project:
        if project not in machine["keys"]:
            raise Refusal(f"{project} is not open to {name}")
    try:
        said = close_folder(home, store, settings, arguments, machine)
    except ConnectionError as error:
        if not arguments.anyway:
            raise Refusal(f"{name} does not answer: {error}. Nobody can see whether work waits there, so nothing was "
                          f"changed here. With --anyway the keys end all the same.") from error
        said = (f"{name} does not answer: {error}. What is still there of ours stays: ~/.goblins-shared, and in it "
                f"home-{settings['home']} with what may wait there.")
    if arguments.project:
        for project in arguments.project:
            del machine["keys"][project]
    else:
        when_free(lambda: (home.data / f"link-{name}.log").unlink(missing_ok=True))
        del settings["machines"][name]
    follow(home, store, settings)
    print(f"{', '.join(arguments.project) or 'Everything'} is closed to {name}.\n{said}")


def close_folder(home, store, settings, arguments, machine):
    """Returns what the owner has to know about it."""
    name, entry = arguments.machine, arguments.ssh or machine["ssh"]
    if entry is None:
        raise ConnectionError("nobody knows its name for ssh yet, and --ssh gives it")
    keys = [machine["keys"][project] for project in arguments.project] or None
    with line_to(home, name, entry) as line:
        there = line.machine()
        if there is None:
            raise ConnectionError("the machine that has answered has no ID of ours, as after a step that was ended in "
                                  "the middle")
        if there != machine["id"]:
            raise ConnectionError("another machine than the linked one has answered")
        line.say(orders("close", settings, keys=keys))
        open_here = {key["id"] for key in store.open_keys()}
        waiting, too_late = [], []
        state, *more = line.hear()
        while state == "waits":
            key, request, chat = more
            if not store.knows(key, request):
                (waiting if key in open_here else too_late).append(quoted(without_ids(chat)[:LONGEST_QUOTE]))
            state, *more = line.hear()
        if state == "gone":
            return "Our folder there was gone already."
        if state == "other":
            # After a move that was the old PC, and otherwise a new one. From here both look the same.
            last = f"{name} was linked last from another PC, on {local_time(more[0])}"
            if machine["keys"] and not arguments.anyway:
                raise Refusal(f"{last}. Nobody here can see whether work waits there, so nothing was changed. With "
                              f"--anyway the keys end all the same. If this PC has taken the place of that one, this "
                              f"links {name} here, and what waits there counts:\n"
                              f"{command('link', '--machine', name, '--ssh', entry, program=home.program)}")
            return f"{last}, so nothing was touched there."
        if state != "all":
            raise ConnectionError("another helper there still holds our folder")
        lost = [*waiting, *too_late]
        those = f"requests that nobody has counted: {len(lost)}, from the chats {names_of(lost)}."
        line.say("back" if lost and not arguments.anyway else "remove")
        if line.hear() != ["done"]:
            raise ValueError
        if lost and not arguments.anyway:
            advice = [f"On {name} wait {those} Nothing was changed."]
            if waiting:
                advice.append("Start the program once, and what was handed in counts. What a chat there has not handed "
                              "in yet, its next command does. Then give this step again.")
            if too_late:
                advice.append(f"Those from the chats {names_of(too_late)} wait for a key that ended here, so no start "
                              f"brings them in.")
            raise Refusal(" ".join([*advice, "With --anyway this step ends all the same, and they are lost."]))
    folder = f"The folder of {', '.join(arguments.project)}" if arguments.project else "Our folder"
    return f"{folder} there is removed, and with it {those}" if lost else f"{folder} there is removed."


def names_of(chats):
    return ", ".join(sorted(set(chats)))
