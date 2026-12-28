"""The step `check`: one line for each part, whether it works or needs a look. It asks and changes nothing."""

import contextlib
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import agents
import backup
import first_run
import service
from chat import SLOW, WAIT_SECONDS
from files import Refusal, command, local_time, read_json, when_free
from start import OLD_SECONDS, seen
from sync import FROM_MAC, still_wrong

# The program makes one a day, and a computer may sleep over one.
OLD_BACKUP = timedelta(days=2)
SLOW_ANSWERS = timedelta(days=7)
# One bad day happens, such as one with a heavy job beside it.
MANY_IN_A_DAY = 10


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
    is_running, projects = home.is_locked(0), sorted({file.stem for file in home.key_files()})
    answers = dict.fromkeys(projects)
    if is_running:
        with ThreadPoolExecutor() as pool:
            answers = dict(zip(projects, pool.map(lambda project: home.seconds_to_answer(WAIT_SECONDS, project), projects)))
    seconds, slowest = max(((answer, project) for project, answer in answers.items() if answer is not None),
                           default=(None, None))
    said = said_since_start(home)
    is_from_mac = FROM_MAC in said
    chosen, unreadable = {"folders": {}, "claude": [], "codex": [], "at_sign_in": False}, None
    try:
        chosen = home.chosen()
    except Refusal as refusal:
        unreadable = str(refusal)
    if seconds is not None:
        who = "this Mac has started it" if is_from_mac else "in a window"
        yield True, f"The program runs, {who}, and has answered in {seconds:.2f} seconds, slowest in {slowest}."
    elif is_running:
        yield False, ("The program does not answer. Its start may still go on, which takes a minute with the model, or a "
                      f"step is at work. Look again in a minute. If it says this then too, this puts it right:\n{command('on')}")
    elif chosen["at_sign_in"]:
        yield False, f"The program does not run. {service.last_words(home)}\nThis starts it again:\n{command('on')}"
    else:
        yield False, f"The program does not run. This starts it in a window:\n{command('run', program=home.program)}"
    if is_running:
        for trouble in still_wrong(said):
            yield False, f"The program has reported: {trouble}"
    if seconds is not None:
        for project in (project for project in projects if answers[project] is None):
            yield False, f"The chats of {project} get no answer. This puts it right:\n{command('on')}"
        if chosen["folders"] and not is_kept(home.new_chats_file, chosen["folders"], projects):
            yield False, (f"The text for new chats is old, damaged or missing: {home.new_chats_file}. Look again in a "
                          f"minute. When it is so then too, the program says why in {home.data / 'report.log'}")
    if unreadable:
        yield False, unreadable
    if service.IS_MAC and chosen["at_sign_in"]:
        if trouble := service.trouble(home):
            yield False, trouble
        elif seconds is not None and not is_from_mac:
            yield False, ("This Mac should start the program, and one runs in a window. End that one with Ctrl+C, and the "
                          "Mac takes over by itself.")
        else:
            yield True, "This Mac starts it at each sign-in."
    for agent in agents.every(chosen, home):
        trouble = agent.trouble()
        yield not trouble, trouble or agent.described()
    if not unreadable:
        yield from folders(home, chosen, projects)
    for name, machine in settings["machines"].items():
        yield link_to(home, name, machine, said if seconds is not None else None)
    yield slow_answers(home)
    yield newest_backup(home)


def is_kept(file, folders, projects):
    """The program confirms it every minute while it runs. One that a `restore` took out has a folder and no text."""
    with contextlib.suppress(OSError, ValueError, LookupError, TypeError, RecursionError):
        # Windows cannot open it in the moment in which another one takes its place.
        ready = when_free(lambda: read_json(file, None))
        return (ready["folders"] == folders and all(ready["texts"][project] for project in folders if project in projects)
                and time.time() - file.stat().st_mtime < OLD_SECONDS)
    return False


def said_since_start(home):
    """What the program has reported since its last start, without the time in front. A text of several lines has it only
    in front of the first."""
    said = []
    with contextlib.suppress(OSError):
        for line in (home.data / "report.log").read_text(encoding="utf-8", errors="replace").splitlines():
            text = re.sub(r"^[\d-]{10} [\d:]{8} [+-]\d{4} ", "", line)
            if text == line and said:
                said[-1] += f"\n{line}"
            else:
                said = [] if text == "started" else [*said, text]
    return said


def folders(home, chosen, projects):
    """Without one that exists a new chat of this project gets nothing at its start."""
    for project in projects:
        named = chosen["folders"].get(project, [])
        if there := [folder for folder in named if seen(folder)]:
            gone = [folder for folder in named if folder not in there]
            yield True, f"{project} lies in {', '.join(there)}" + (
                f". Not there now, or a link has taken its place, so it only counts in a worktree that has it: {', '.join(gone)}"
                if gone else "")
        elif named:
            yield False, (f"{project} lies in a folder that is not there now, or a link has taken its place: "
                          f"{', '.join(named)}. Only a worktree that has it still counts. If it lies somewhere else now, "
                          f"this names it:\n"
                          f"{command('on', '--project', project, '--folder', '<its folder>')}")
    for missing in agents.what_new_chats_miss(chosen, projects, home):
        yield False, missing


def link_to(home, name, machine, said):
    """As the running program has met it, because it does not know everything that a terminal knows."""
    if machine["ssh"] is None:
        words = "link", "--machine", name, "--ssh", "<name>"
        return False, f"{name} was not linked from this PC yet:\n{command(*words, program=home.program)}"
    if said is None:
        return False, f"{name}: only the program can say how it reaches this machine, and it does not run."
    last = None
    for line in said:
        if found := re.fullmatch(rf"(trouble with )?the link to {re.escape(name)}([ ,].*)", line, re.DOTALL):
            last = found
    if last is None:
        return False, f"{name}: the program has not reached it yet. Look again in a minute."
    if not last[1] and not last[2].startswith(" has ended"):
        return True, f"{name} is linked, and the program reaches it."
    return False, (f"{name}: {last[2].lstrip(' ,:')}. The program knows less than your terminal: a key that only the "
                   f"terminal finds, such as one of a password manager, has to stand in ~/.ssh/config.")


def slow_answers(home):
    """As the chats on this computer have noted them, in all projects together."""
    days = Counter()
    for file in home.keys.glob(f"*/{SLOW}"):
        for line in file.read_text(encoding="utf-8").splitlines():
            # A power loss can cut a line, and then the time may have no zone.
            with contextlib.suppress(ValueError, TypeError):
                noted = datetime.fromisoformat(line.partition(" ")[0])
                if datetime.now(timezone.utc) - noted < SLOW_ANSWERS:
                    days[local_time(noted.isoformat())[:10]] += 1
    text = f"Commands of chats here that waited longer than a second for an answer in the last seven days: {days.total()}"
    for day, most in days.most_common(1):
        text += f", and most of them on {day}: {most}"
    if sum(count > MANY_IN_A_DAY for count in days.values()) < 2:
        return True, text
    return False, f"{text}\nEach stands with its project and its step in a file {SLOW} under {home.keys}"


def newest_backup(home):
    newest = home.newest_backup()
    make = f"This makes one:\n{command('backup', program=home.program)}"
    if newest is None:
        return False, f"There is no backup yet. {make}"
    made = backup.time_of(newest)
    text = f"The newest backup is from {local_time(made.isoformat())}: {newest}"
    is_old = datetime.now(timezone.utc) - made > OLD_BACKUP
    return not is_old, f"{text}\n{make}" if is_old else text
