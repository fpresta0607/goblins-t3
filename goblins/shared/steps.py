"""The steps of the owner on the home PC. Each says what it did and prints the next one."""

import contextlib
import json
import secrets
import shutil
import sys

import backup
import chat
import model
import pack
import sync
from files import Busy, Refusal, command, lock, read_json, when_free, without_ids, write_file, write_json
from folder_way import waiting_in
from home import computer
from store import FOLDER, MEMBER, OWNER, Store, check_form, check_search, create, is_empty


def on(home, arguments):
    """The first start, an update and a repair in one. After a kill at any point the same command finishes it."""
    new = arguments.project, arguments.person, arguments.machine
    if any(new) and not all(new):
        raise Refusal("a new project needs --project, --person and --machine together")
    check_search()
    home.make()
    with home.locked():
        settings = home.settings()
        with whole(home):
            is_first = is_empty(home.main)
        if is_first:
            if home.key_files() or home.newest_backup():
                raise Refusal(home.lost("there are keys or backups here, but no database"))
            if not any(new):
                raise Refusal(f"nothing is here yet, so name the first project:\n"
                              f"{command('on', '--project', '<name>', '--person', '<you>', '--machine', '<this PC>')}")
            settings = settings or {"installation": secrets.token_hex(16), "home": secrets.token_hex(16),
                                    "computer": computer(), "machines": {}}
            refuse_name_of_linked(settings, arguments.machine)
            home.write_settings(settings)
            create(home.main, settings["home"], settings["installation"])
        elif settings is None:
            raise Refusal(home.lost("the settings are missing", True))
        refuse_name_of_linked(settings, arguments.machine)
        with open_store(home) as store:
            if not any(new) and not store.projects():
                raise Refusal("there is no project yet, so name the first one: --project, --person and --machine")
            is_new = any(new) and is_new_project(home, store, *new)
            write_program(home)
            if is_new:
                store.add_project(*new)
            blocked = bring_in_line(home, store, settings)
    print(f"Shared work is switched on. Its data lies in {home.root}")
    print_start(home)
    if arguments.project:
        print(f"{for_chats_on('this PC')}\n{command('page', '--project', arguments.project, program=home.program)}")
    refuse_blocked(blocked)


def for_chats_on(machine):
    return f"A chat on {machine} starts with this command. It says how to work there:"


def whole(home):
    """Names the way back when the database is damaged."""
    return backup.refuse_damaged(lambda error: home.lost(f"the database is damaged: {error}"))


def open_store(home):
    with whole(home):
        if is_empty(home.main):
            raise Refusal(home.lost("there is no database here"))
        return Store(home.main)


def refuse_name_of_linked(settings, machine):
    if machine in settings["machines"]:
        raise Refusal(f"{machine} is the name of a machine that is linked, so this PC needs another one")


def is_new_project(home, store, project, person, machine):
    """One name means one project on this PC, and never that of somebody else."""
    for key in store.open_keys(FOLDER):
        if key["name"] == project:
            if (key["person"], key["machine"]) != (person, machine):
                raise Refusal(f"there is a project {project} already, of {key['person']} on {key['machine']}")
            return False
    if home.key_file(MEMBER, project).exists() or home.key_file(OWNER, project).exists():
        raise Refusal(f"there is a key for another project with the name {project} already, and this database does not "
                      f"know it: {home.key_file(MEMBER, project)}")
    return True


def write_program(home):
    if not home.program.exists() or home.program.read_bytes() != pack.HOME_PROGRAM:
        write_file(home.program, pack.HOME_PROGRAM)


def bring_in_line(home, store, settings):
    """At every start: the database follows the settings, and the key files follow the database. What cannot be laid
    for one project stops no other, and comes back as sentences."""
    missing = store.not_here(settings["machines"])
    for machine, project in missing:
        print(f"{project} is not open to {machine} any more: this database does not know that project or its key")
        del settings["machines"][machine]["keys"][project]
    if missing:
        home.write_settings(settings)
    store.follow(settings["machines"])
    blocked = []
    for key in store.open_keys(FOLDER):
        try:
            lay_key(home, key)
        except OSError as error:
            blocked.append(f"{key['name']} does not work for its {key['role']}: {without_ids(error)}")
    return blocked


def open_in_line(home, settings):
    """A step that was killed may have left the database behind the settings."""
    store = open_store(home)
    for line in bring_in_line(home, store, settings):
        print(line)
    return store


def lay_key(home, key):
    for name in ("inbox", "answers"):
        (home.keys / key["id"] / name).mkdir(parents=True, exist_ok=True)
    file = home.key_file(key["role"], key["name"])
    file.parent.mkdir(exist_ok=True)
    try:
        is_right = read_json(file, None) == {"key": key["id"]}
    except ValueError:
        is_right = False
    if not is_right:
        write_json(file, {"key": key["id"]})


def refuse_blocked(blocked):
    if blocked:
        raise Refusal("\n".join([*blocked, "Everything else works. Put this right, and give the same command again."]))


def print_start(home):
    more = " Its start can take a minute, because of the model." if home.read_settings().get("meaning") else ""
    print(f"Start the program in a window of its own and leave it open. Ctrl+C ends it.{more}\n"
          f"{command('run', program=home.program)}")


def run(home, arguments):
    """Beside another one it ends well, because a Mac that starts the program at sign-in tries again after a refusal."""
    home.check()
    home.data.mkdir(exist_ok=True)
    try:
        # The one that was stopped a moment ago may still need a little.
        with lock(home.data / "lock", 10):
            # Only now nobody else changes them, such as a `link` that was still at work.
            settings = home.check()
            program = sync.SyncProgram(home, open_in_line(home, settings), settings)
            if settings.get("meaning"):
                print("The model for the search by meaning starts first. That can take a minute.", flush=True)
                program.store.search.start_model(home.meaning)
            program.run()
    except Busy:
        print("This `run` has ended, because the program runs already, or a step is at work.")


def back_up(home, arguments):
    """It works on a copied folder too, because it is the first step out of there. Only good settings count then."""
    home.enter()
    try:
        with lock(home.data / "lock", 0), whole(home), open_store(home) as store:
            with contextlib.suppress(Refusal):
                if settings := home.settings():
                    bring_in_line(home, store, settings)
            file, waiting = backup.save(store, home, f"{backup.new_name()}.db"), waiting_requests(home, store)
    except Busy:
        file, waiting = backup.ask_running_program(home), []
    print(f"Saved: {file}")
    print_waiting(waiting)
    print(f"This brings it back on this PC:\n{command('restore', file)}")
    print("On another PC, bring the file there and give this in the Goblins folder there:\n"
          "python -B shared restore <the file>")


def waiting_requests(home, store):
    """What chats on this PC have written and the database does not know yet, each with its project."""
    return [(key["name"], chat, words) for key in store.open_keys(FOLDER)
            for request, chat, words in waiting_in(home.keys / key["id"]) if not store.knows(key["id"], request)]


def print_waiting(waiting):
    for project, name, words in waiting:
        if words is None:
            print(f"Waits in {project}, from the chat {quoted(name)}: start the program once, and it counts.")
        else:
            print(f"Waits in {project}, and the chat {quoted(name)} has not handed it in. Its next command does. These "
                  f"are its words: {quoted(words)}")


def quoted(written):
    """What a chat has written, in one line, so nothing in it looks like a line of ours. JSON leaves some line breaks
    as they are, and signs that steer the window."""
    return "".join(sign if sign.isprintable() else ascii(sign)[1:-1]
                   for sign in json.dumps(written, ensure_ascii=False))


def restore(home, arguments):
    """The present database stays as a file, and the copy of the backup takes its place as a whole."""
    check_search()
    if not arguments.backup.is_file():
        raise Refusal(f"there is no file {arguments.backup}")
    check_form(arguments.backup)
    home.make()
    with home.locked():
        prepared = home.data / "restore-prepared.db"
        backup.remove_database(prepared)
        try:
            backup.copy_whole(arguments.backup, prepared)
            with Store(prepared) as copy:
                backup.refuse_changed(arguments.backup, copy)
                if not copy.projects():
                    raise Refusal(f"{arguments.backup} holds no project")
                before = settings_there(home)
                settings = settings_to_restore(home, before, copy)
                lost = [*backup.how_much_newer(home.main, copy), *machines_left_out(home, before, settings, copy)]
                copy.prepare_restored(settings["installation"])
            if kept := backup.keep_replaced(home):
                print(f"The database that was here lies in {kept}")
            # Now, because after a kill the same command would only compare the backup with itself.
            for line in lost:
                print(line)
            sys.stdout.flush()
            home.write_settings(settings)
            backup.put_in_place(prepared, home.main)
        finally:
            backup.remove_database(prepared)
        is_move = settings.pop("is_restoring", False)
        home.write_settings(settings)
        with Store(home.main) as store:
            write_program(home)
            remove_other_key_files(home, store)
            blocked = bring_in_line(home, store, settings)
    print(f"Restored: {arguments.backup}\nEvery claim has ended, so a chat that held a task takes it again.")
    if is_move and settings["machines"]:
        print("Open each linked machine again before you start the program, with the name that you use after ssh:")
        for machine in settings["machines"]:
            print(command("link", "--machine", machine, "--ssh", "<name>", program=home.program))
    print_start(home)
    refuse_blocked(blocked)


def settings_there(home):
    """None also when they cannot be read, because a restore repairs them."""
    try:
        return home.read_settings()
    except Refusal:
        return None


def machines_left_out(home, before, settings, copy):
    """What was linked and is not any more, as sentences with the command that links it again."""
    known = {machine["id"] for machine in settings["machines"].values()}
    projects = {project["name"] for project in copy.projects()}
    said = []
    for name, machine in (before["machines"] if before else backup.machines_in(home.main)).items():
        if machine["id"] not in known:
            said.append(f"{name} was linked, and this backup does not know it, so it gets no more answers.")
            words = [word for project in machine["keys"] if project in projects for word in ("--project", project)]
            if words:
                again = "link", "--machine", name, "--ssh", machine["ssh"] or "<name>", *words
                said.append(f"When this step has ended, this links it again:\n{command(*again, program=home.program)}")
    return said


def settings_to_restore(home, there, copy):
    """On the same PC they stay and count. After a move they are made from the backup, and this home is a new
    installation. They are written first, so a kill before the database is in its place closes nothing."""
    if not is_same_home(home, there, copy):
        raise Refusal(f"this backup belongs to another home, and only an empty one takes it, because the same name can "
                      f"mean another project there. {home.root} is not empty. When you need nothing in it, move that "
                      f"folder away, and give the same command again")
    if there and not there.get("is_restoring") and there["computer"] == computer() and (
            there["installation"] == copy.note("installation")):
        return there
    return {"installation": secrets.token_hex(16), "home": copy.note("home"), "computer": computer(),
            "machines": copy.machines(), "is_restoring": True}


def is_same_home(home, settings, copy):
    """The settings know it. Without them one key that both have proves it, and an empty home takes any backup."""
    if settings:
        return settings["home"] == copy.note("home")
    files = home.key_files()
    ids = {key["id"] for key in copy.open_keys(FOLDER)}
    return not files and is_empty(home.main) or any(key_in(file) in ids for file in files)


def key_in(file):
    try:
        return read_json(file, {})["key"]
    except (OSError, ValueError, LookupError, TypeError):
        return None


def remove_other_key_files(home, store):
    """Of projects that came after the backup. They were named, and their keys open nothing in this database."""
    names = {project["name"] for project in store.projects()}
    for file in home.key_files():
        if file.stem not in names:
            when_free(file.unlink)


def meaning(home, arguments):
    """The setting comes last and goes first, so after a kill at any point the search by words works."""
    home.check()
    with home.locked():
        settings = home.check()
        settings.pop("meaning", None)
        if arguments.off:
            home.write_settings(settings)
            if home.meaning.exists():
                shutil.rmtree(home.meaning)
            print("The search goes by words only, and the model is not here any more.")
        else:
            model.load(home.meaning)
            home.write_settings({**settings, "meaning": True})
            print("The model works. From the next start on search finds by meaning too, in every project.")
    print_start(home)


def off(home, arguments):
    """No network, and no other machine is touched."""
    home.enter()
    if not home.program.exists():
        print(f"Shared work is switched off already. Its data lies in {home.root}")
        return
    home.check()
    with home.locked():
        settings = home.check()
        with open_in_line(home, settings) as store:
            for claim in store.open_claims():
                print(f"Still open in {claim['name']}: {quoted(claim['title'])}, held by the chat "
                      f"{quoted(claim['chat'])} on {claim['machine']}")
            print_waiting(waiting_requests(home, store))
        for machine in settings["machines"]:
            print(f"On {machine} our folder ~/.goblins-shared/home-{settings['home']} stays and gets no more answers. "
                  f"Whether something waits there, nobody here can see.")
        when_free(home.program.unlink)
    print(f"Shared work is switched off. Its data stays in {home.root}")
    if home.meaning.exists():
        size = sum(file.stat().st_size for file in home.meaning.rglob("*") if file.is_file())
        print(f"{size / 10**9:.1f} GB of it are the model for the search by meaning: {home.meaning}")


def rule(home, arguments):
    chat.run_step(arguments, lambda project: home.check() and home.key_folder(project, OWNER), fields_of_owner)


def fields_of_owner(owner, arguments):
    """The owner names a version or a task, and the current text stands beside it before it is replaced."""
    context = owner.question("read_all")
    if context["state"] != "read":
        raise Refusal("the program does not answer, so nothing was changed. It has to run for this step")
    if arguments.step == "end-claim":
        claim = context["fields"].get(f"task:{arguments.task}", {}).get("claim")
        if claim is None:
            raise Refusal("nobody holds this task")
        return "end_claim", {"claim": claim["id"]}
    version = arguments.retire if arguments.change is None else arguments.change
    if version is None:
        return "add_rule", {"text": arguments.text}
    for field in context["fields"].values():
        if field.get("kind") == "rule" and field["version"] == version:
            owner.show("rule", {"state": "read", "old": field["text"]})
            rule = {"item": field["id"], "version": version}
            if arguments.change is None:
                return "retire_rule", {**rule, "reason": arguments.text}
            return "change_rule", {**rule, "text": arguments.text}
    raise Refusal("no rule has this version now: read shows each rule with its version")
