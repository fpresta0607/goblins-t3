"""The steps of the owner on the home PC. Each says what it did and prints the next one."""

import contextlib
import math
import os
import secrets
import shutil
import sys
import time

import agents
import backup
import chat
import form
import model
import pack
import service
import start
import sync
from files import Busy, Refusal, command, lock, quoted, read_json, when_free, without_ids, write_file, write_json
from folder_way import waiting_in
from home import AtWork, computer
from store import FOLDER, MEMBER, OWNER, Store, check_form, check_search, create, is_empty


TOGETHER = "a new project needs --project, --person and --machine together"


def on(home, arguments):
    """The first start, an update and a repair in one. After a kill at any point the same command finishes it."""
    new = arguments.project, arguments.person, arguments.machine
    if arguments.folder and not arguments.project:
        raise Refusal("--folder says where a project lies, so it needs --project")
    # For a folder of a project that is here already, its name is enough.
    if any(new) and not all(new) and not (arguments.folder and new == (arguments.project, None, None)):
        raise Refusal(TOGETHER)
    if arguments.at_sign_in and not service.IS_MAC:
        raise Refusal("only a Mac starts the program at sign-in. Give this without --at-sign-in, and it names the command "
                      "that starts the program in a window")
    check_search()
    home.make()
    with service.taken(home):
        # `off` removes both, so somebody has deleted this list.
        is_list_gone = home.program.exists() and not home.chosen_file.exists()
        settings = home.settings()
        with whole(home):
            is_first = is_empty(home.main)
        if is_first:
            if home.key_files() or home.newest_backup():
                raise Refusal(home.lost("there are keys or backups here, but no database"))
            if not all(new):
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
        bring_to_new_form(home)
        with open_store(home) as store:
            if not all(new) and not store.projects():
                raise Refusal("there is no project yet, so name the first one: --project, --person and --machine")
            is_new = all(new) and is_new_project(home, store, *new)
            chosen, moved = choose(home, store, arguments)
            write_program(home)
            if is_new:
                store.add_project(*new)
            blocked = bring_in_line(home, store, settings)
            # Also an empty one, so that `off` can tell from a missing one that somebody has deleted it.
            if chosen != home.chosen() or not home.chosen_file.exists():
                home.write_chosen(chosen)
            start.ForNewChats(home, store, None, None).write()
            names = [project["name"] for project in store.projects()]
        # Only now, because `off` has to know every place outside this folder, also after a kill.
        put_in = agents.put_in_all(chosen, home)
        if chosen["at_sign_in"]:
            try:
                service.lay_file(home)
            except Refusal as refusal:
                blocked.append(str(refusal))
    print(f"Shared work is switched on. Its data lies in {home.root}")
    if is_list_gone:
        print("There was no list here of what was chosen on this computer, so a new one begins. If you have named homes of "
              "Claude or Codex before, name them again: without that `off` looks only in ~/.claude and ~/.codex.")
    for line in [*moved, *put_in]:
        print(line)
    for project, folders in chosen["folders"].items():
        for folder in folders:
            if not start.seen(folder):
                print(f"This folder of {project} is not there now, or a link has taken its place, so it only counts in a "
                      f"worktree that has it: {folder}")
            elif project == arguments.project and arguments.folder:
                print(f"A new chat in this folder belongs to {project}: {folder}")
    if arguments.folder:
        print(f"The text for it, up to date while the program runs: {home.new_chats_file}")
    for missing in agents.what_new_chats_miss(chosen, names, home):
        print(missing)
    # What keeps the start file from being laid may have been said already.
    blocked += [trouble for trouble in print_start(home) if trouble not in blocked]
    if arguments.project:
        print(f"{for_chats_on('this PC')}\n{command('page', '--project', arguments.project, program=home.program)}")
    refuse_blocked(home, blocked)


def for_chats_on(machine):
    return f"A chat on {machine} starts with this command. It says how to work there:"


def whole(home):
    """Names the way back when the database is damaged."""
    return backup.refuse_damaged(lambda error: home.lost(f"the database is damaged: {error}"))


def bring_to_new_form(home):
    """An older program brings back only the backup from before, so the owner hears where it lies. The new program comes
    right after the change, because the old one works only with the old form."""
    with whole(home):
        if not form.is_old(home.main):
            return
        with form.OldStore(home.main) as store:
            before = backup.save(store, home, f"{backup.new_name()}-form-1.db")
        print(f"The database gets the form of this version. As it was before, it lies in {before}", flush=True)
        form.change(home.main)
    write_program(home)


def open_store(home):
    with whole(home):
        if is_empty(home.main):
            raise Refusal(home.lost("there is no database here"))
        if form.is_old(home.main):
            raise Refusal(f"{home.main} still has the form of an older version. This makes a backup and brings it to the new "
                          f"one:\n{command('on')}")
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


def choose(home, store, arguments):
    """What was chosen before and what this command adds, and which folder moves here from another project, as sentences.
    A project that a `restore` took out has no folder any more."""
    chosen = home.chosen()
    names = {project["name"] for project in store.projects()}
    if arguments.project and not arguments.person and arguments.project not in names:
        raise Refusal(f"there is no project {arguments.project} here yet, and {TOGETHER}")
    chosen["folders"] = {name: folders for name, folders in chosen["folders"].items() if name in names}
    moved = []
    for folder in (start.upwards(one)[0] for one in arguments.folder):
        if is_among(folder, [home.root.parent, *home.root.parent.parents]):
            raise Refusal(f"{folder} holds more than one project, so name the folder of the project itself")
        for name, folders in chosen["folders"].items():
            others = [one for one in folders if not is_one_folder(folder, one)]
            if name != arguments.project and others != folders:
                moved.append(f"This folder belonged to {name} until now: {folder}")
                folders[:] = others
        folders = chosen["folders"].setdefault(arguments.project, [])
        if not any(is_one_folder(folder, one) for one in folders):
            folders.append(folder)
    chosen["folders"] = {name: folders for name, folders in chosen["folders"].items() if folders}
    for kind in ("claude", "codex"):
        for folder in getattr(arguments, kind):
            if not is_among(folder, chosen[kind]):
                chosen[kind].append(folder)
    chosen["at_sign_in"] |= arguments.at_sign_in
    return chosen, moved


def is_one_folder(folder, other):
    return start.is_same(folder, start.seen(folder), other, start.seen(other))


def is_among(path, paths):
    """Also under another name. One that is gone is none of them."""
    return os.path.exists(path) and any(os.path.exists(one) and os.path.samefile(path, one) for one in paths)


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


def refuse_blocked(home, blocked):
    """Never the same step again: a second `restore` would set aside what the chats have saved after the first one."""
    if blocked:
        raise Refusal("\n".join([*blocked, "Everything else works. Put this right, and this does what is left:",
                                 command("on", program=home.program)]))


def print_start(home):
    """What keeps the Mac from it comes back as sentences."""
    has_model = home.read_settings().get("meaning", False)
    if service.IS_MAC and home.chosen()["at_sign_in"]:
        if trouble := service.start(home, has_model) or service.trouble(home):
            return [trouble]
        print(f"The program {'starts' if has_model else 'runs'}, and this Mac starts it at each sign-in."
              + (" It answers in about a minute, because of the model." if has_model else ""))
        return []
    more = " Its start can take a minute, because of the model." if has_model else ""
    print(f"Start the program in a window of its own and leave it open. Ctrl+C ends it.{more}\n"
          f"{command('run', program=home.program)}")
    if service.IS_MAC:
        print(f"Or this Mac starts it, now and at each sign-in, and no window is needed:\n"
              f"{command('on', '--at-sign-in', program=home.program)}")
    return []


def run(home, arguments):
    """In a window it ends well beside another one. The one that the Mac has started waits until it is alone."""
    if not arguments.at_sign_in:
        home.check()
        try:
            # The one that was stopped a moment ago may still need a little.
            return serve(home, seconds=10)
        except AtWork:
            print("This `run` has ended, because the program runs already, or a step is at work.")
            return None
    service.begin_log(home)
    try:
        home.enter()
        serve(home, True, seconds=math.inf, while_waiting=lambda: time.sleep(1))
    except Refusal as refusal:
        # A step settles it, or it was only for a moment. After a failed end the Mac starts it again.
        print(refusal, flush=True)
        time.sleep(service.REFUSED_SECONDS)
        sys.exit(1)


def serve(home, is_from_mac=False, **how_long):
    with home.locked(**how_long):
        # Only now nobody else changes them, such as a `link` that was still at work.
        settings = home.check()
        if home.program.read_bytes() != pack.HOME_PROGRAM:
            sys.exit(f"another version of the program was put in its place meanwhile. This starts that one:\n"
                     f"{command('run', program=home.program)}")
        program = sync.SyncProgram(home, open_in_line(home, settings), settings)
        if settings.get("meaning"):
            print("The model for the search by meaning starts first. That can take a minute.", flush=True)
            program.store.search.start_model(home.meaning)
        program.run(is_from_mac)


def back_up(home, arguments):
    """It works on a copied folder too, because it is the first step out of there. Only good settings count then. For the
    same reason it takes a database of the old form, as it is."""
    home.enter()
    try:
        with lock(home.data / "lock", 0), whole(home):
            is_old = not is_empty(home.main) and form.is_old(home.main)
            with form.OldStore(home.main) if is_old else open_store(home) as store:
                with contextlib.suppress(Refusal):
                    if not is_old and (settings := home.settings()):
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


def restore(home, arguments):
    """The present database stays as a file, and the copy of the backup takes its place as a whole."""
    check_search()
    if not arguments.backup.is_file():
        raise Refusal(f"there is no file {arguments.backup}")
    is_old = form.is_old(arguments.backup)
    if not is_old:
        check_form(arguments.backup)
    home.make()
    with service.taken(home):
        prepared = home.data / "restore-prepared.db"
        backup.remove_database(prepared)
        try:
            backup.copy_whole(arguments.backup, prepared)
            if is_old:
                form.change(prepared)
            with Store(prepared) as copy:
                if not copy.projects():
                    raise Refusal(f"{arguments.backup} holds no project")
                before = settings_there(home)
                settings = settings_to_restore(home, before, copy)
                lost = [*backup.how_much_newer(home.main, copy), *machines_left_out(home, before, settings, copy),
                        *choices_that_came_along(home, before)]
                copy.prepare_restored(settings["installation"])
            if kept := backup.keep_replaced(home):
                print(f"The database that was here lies in {kept}")
            # Now, because after a kill the same command would only compare the backup with itself.
            for line in lost:
                print(line)
            sys.stdout.flush()
            # No new chat gets the text of a project that is not in this backup, also after a kill.
            when_free(lambda: home.new_chats_file.unlink(missing_ok=True))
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
            # Without a list that can be read the file stays away, and the end of this step says so.
            with contextlib.suppress(Refusal):
                try:
                    start.ForNewChats(home, store, None, None).write()
                except OSError as error:
                    blocked.append(f"New chats get no text at their start: {without_ids(error)}")
            names = [project["name"] for project in store.projects()]
    print(f"Restored: {arguments.backup}\nEvery claim has ended, so a chat that held a task takes it again.")
    if is_move and settings["machines"]:
        print("Open each linked machine again before you start the program, with the name that you use after ssh:")
        for machine in settings["machines"]:
            print(command("link", "--machine", machine, "--ssh", "<name>", program=home.program))
    try:
        chosen = home.chosen()
    except Refusal as unreadable:
        # The notes are back all the same. The way out that it names ends with `on`, and `on` prints the start.
        print(unreadable)
        return refuse_blocked(home, blocked)
    if is_move:
        # A backup holds no path of the computer that it comes from.
        for missing in agents.what_new_chats_miss(chosen, names, home):
            print(missing)
    refuse_blocked(home, blocked + print_start(home))


def settings_there(home):
    """None also when they cannot be read, because a restore repairs them."""
    try:
        return home.read_settings()
    except Refusal:
        return None


def choices_that_came_along(home, before):
    """Apple's assistant for a new Mac brings the whole home folder, and with it all that the choices name."""
    if before and before["computer"] != computer():
        # A list that cannot be read is named at the end of the step.
        with contextlib.suppress(Refusal):
            if any(home.chosen().values()):
                return [f"What was chosen on the other computer has come along, and it counts here too. When this step "
                        f"has ended, this brings it in line with this computer:\n{command('on', program=home.program)}\n"
                        f"And this takes it out:\n{command('off', program=home.program)}"]
    return []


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
    """Only one at a time, because a second one would take away what the first is loading."""
    home.check()
    try:
        with lock(home.root / "meaning.lock", 0):
            switch_meaning(home, arguments.off)
    except Busy:
        raise Refusal("another `meaning` is at work, so this one has changed nothing") from None
    refuse_blocked(home, print_start(home))


def switch_meaning(home, is_off):
    """The setting comes last and goes first, so after a kill at any point the search by words works.

    The first time the program goes on while 1.2 GB are loaded, because it does not use that folder yet.
    """
    is_first = not is_off and not home.check().get("meaning")
    if is_first:
        model.load(home.meaning)
        print("Everything is loaded and works. To switch it on, the program must not run for a moment. If it still does, "
              "the same command does that later and loads nothing again.", flush=True)
    with service.taken(home):
        # As they are now, because another step may have changed them during the load.
        settings = home.check()
        settings.pop("meaning", None)
        if is_off:
            home.write_settings(settings)
            if home.meaning.exists():
                shutil.rmtree(home.meaning)
            print("The search goes by words only, and the model is not here any more.")
        else:
            if not is_first:
                model.load(home.meaning)
            home.write_settings({**settings, "meaning": True})
            print("The model works. From the next start on search finds by meaning too, in every project.")


def take_out(home):
    """When a file could not be changed, `off` ends here: only the list knows that home, and the entry calls the program."""
    said, is_blocked = agents.take_out_all(home)
    for line in said:
        print(line)
    if line := service.remove(home):
        print(line)
    if is_blocked:
        raise Refusal(f"Shared work is not switched off yet, because of the file that could not be changed. Put right what "
                      f"the error says, or take out by hand what names {home.program} there. Then give this again, and it "
                      f"does what is left:\n{command('off')}")


def off(home, arguments):
    """No network, and no other machine is touched. What was chosen for this computer goes first, also when the settings
    or the database are damaged, and the program goes last. So after a kill the same command finishes it."""
    if not os.path.lexists(home.root):
        # Whoever deletes the folder by hand still has our entries, and they call a file that is not there.
        print(f"Shared work was never switched on here, or somebody has deleted its folder: there is no {home.root}")
        take_out(home)
        return
    home.enter()
    with service.taken(home):
        take_out(home)
        for file in (home.chosen_file, home.new_chats_file):
            when_free(lambda file=file: file.unlink(missing_ok=True))
        if not home.program.exists():
            print(f"Shared work is switched off already. Its data lies in {home.root}")
            return
        try:
            settings = home.check()
            store = open_in_line(home, settings)
        except Refusal as refusal:
            raise Refusal(f"Outside of {home.root} everything of ours is taken out, but for what is named above. The rest "
                          f"stays as it is, because {refusal}") from refusal
        with store:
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
        # Of all tasks, or the short ID of one that has just ended could mean another one.
        claims = {field["id"]: field["claim"] for field in context["fields"].values() if "claim" in field}
        claim = claims.get(chat.the_one(arguments.task, claims))
        if claim is None:
            raise Refusal("nobody holds this task")
        return "end_claim", {"claim": claim["id"]}
    named = arguments.retire if arguments.change is None else arguments.change
    if named is None:
        return "add_rule", {"text": arguments.text}
    rules = {field["version"]: field for field in context["fields"].values() if field.get("kind") == "rule"}
    version = chat.the_one(named, rules)
    if version is None:
        raise Refusal("no rule has this version now: read --all shows each rule with its version")
    owner.show("rule", {"state": "read", "old": rules[version]["text"]})
    rule = {"item": rules[version]["id"], "version": version}
    if arguments.change is None:
        return "retire_rule", {**rule, "reason": arguments.text}
    return "change_rule", {**rule, "text": arguments.text}
