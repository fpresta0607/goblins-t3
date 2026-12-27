"""The step `check`: one line for each part, whether it works or needs a look. It asks and changes nothing."""

import contextlib
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import agents
import backup
import first_run
import service
from chat import WAIT_SECONDS
from files import Refusal, command, local_time
from sync import FROM_MAC

# The program makes one a day, and a computer may sleep over one.
OLD_BACKUP = timedelta(days=2)


def check(home, arguments):
    if arguments.first_run:
        return first_run.first_run()
    all_work = True
    for works, text in parts(home, home.look()):
        print(f"{'works' if works else 'look '}  {text}", flush=True)
        all_work &= works
    if not all_work:
        sys.exit(1)


def parts(home, settings):
    """Whether each part works, and a text that names the way out when it does not."""
    seconds = home.seconds_to_answer(WAIT_SECONDS)
    said = said_since_start(home)
    is_from_mac = FROM_MAC in said
    chosen, trouble = {"folders": {}, "claude": [], "codex": [], "at_sign_in": False}, None
    try:
        chosen = home.chosen()
    except Refusal as refusal:
        trouble = str(refusal)
    if seconds is not None:
        who = "this Mac has started it" if is_from_mac else "in a window"
        yield True, f"The program runs, {who}, and has answered in {seconds:.2f} seconds."
    elif home.is_locked(0):
        yield False, ("The program does not answer. Its start may still go on, which takes a minute with the model, or a "
                      "step is at work. Look again in a minute.")
    elif chosen["at_sign_in"]:
        yield False, f"The program does not run. {service.last_words(home)}\nThis starts it again:\n{command('on')}"
    else:
        yield False, f"The program does not run. This starts it in a window:\n{command('run', program=home.program)}"
    if trouble:
        yield False, trouble
    if service.IS_MAC and chosen["at_sign_in"]:
        if trouble := service.trouble(home):
            yield False, trouble
        elif seconds is not None and not is_from_mac:
            yield False, ("This Mac should start the program, and one runs in a window. End that one with Ctrl+C, and the "
                          "Mac takes over by itself.")
        else:
            yield True, "This Mac starts it at each sign-in."
    homes = agents.every(chosen, home)
    for agent in homes:
        trouble = agent.trouble()
        yield not trouble, trouble or agent.described()
    if homes:
        yield from folders(home, chosen["folders"])
    for name, machine in settings["machines"].items():
        yield link_to(home, name, machine, said if seconds is not None else None)
    yield newest_backup(home)


def said_since_start(home):
    """What the program has reported since its last start, without the time in front."""
    said = []
    with contextlib.suppress(OSError):
        for line in (home.data / "report.log").read_text(encoding="utf-8", errors="replace").splitlines():
            text = re.sub(r"^[\d-]{10} [\d:]{8} [+-]\d{4} ", "", line)
            said = [] if text == "started" else [*said, text]
    return said


def folders(home, chosen):
    """Without one that exists a new chat of this project gets nothing at its start."""
    for project in sorted(file.stem for file in home.root.glob("keys/*.json")):
        named = chosen.get(project, [])
        there = [folder for folder in named if os.path.isdir(folder)]
        name_it = f"This names it:\n{command('on', '--project', project, '--folder', '<its folder>')}"
        if there:
            yield True, f"{project} lies in {', '.join(there)}"
        elif named:
            yield False, f"{project} lies in a folder that is not there any more: {', '.join(named)}. {name_it}"
        else:
            yield False, f"No folder is named for {project}, so a new chat there does not hear of it. {name_it}"


def link_to(home, name, machine, said):
    """As the running program has met it, because it does not know everything that a terminal knows."""
    if machine["ssh"] is None:
        words = "link", "--machine", name, "--ssh", "<name>"
        return False, f"{name} was not linked from this PC yet:\n{command(*words, program=home.program)}"
    if said is None:
        return False, f"{name}: only the program can say how it reaches this machine, and it does not run."
    last = None
    for line in said:
        if found := re.fullmatch(rf"(trouble with )?the link to {re.escape(name)}([ ,].*)", line):
            last = found
    if last is None:
        return False, f"{name}: the program has not reached it yet. Look again in a minute."
    if not last[1] and not last[2].startswith(" has ended"):
        return True, f"{name} is linked, and the program reaches it."
    return False, (f"{name}: {last[2].lstrip(' ,:')}. The program knows less than your terminal: a key that only the "
                   f"terminal finds, such as one of a password manager, has to stand in ~/.ssh/config.")


def newest_backup(home):
    newest = home.newest_backup()
    make = f"This makes one:\n{command('backup', program=home.program)}"
    if newest is None:
        return False, f"There is no backup yet. {make}"
    made = backup.time_of(newest)
    text = f"The newest backup is from {local_time(made.isoformat())}: {newest}"
    is_old = datetime.now(timezone.utc) - made > OLD_BACKUP
    return not is_old, f"{text}\n{make}" if is_old else text
