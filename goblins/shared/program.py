"""Every step on the home PC: those of the owner, and those for chats."""

import argparse
import sys
from pathlib import Path

import chat
import page
from files import Refusal, a_folder, hide_ids_in_errors, plain_name, without_ids
from home import Home

HELP = {
    "on": "switch shared work on, update it, repair it, or add a project",
    "start": "what a new chat gets at its start in this folder",
    "run": "start the program in this window, Ctrl+C ends it",
    "check": "look whether every part works, and change nothing",
    "backup": "write a backup now",
    "restore": "bring a backup back, here or on another PC",
    "link": "open a project to a second machine, close it with --off, or list what is open",
    "meaning": "load what the search by meaning needs, or remove it with --off",
    "off": "switch shared work off, the data stays",
    "rule": "add a rule, change the one with this version, or take it out of use and say why",
    "end-claim": "end the claim on a task",
}


def make_parser():
    parser = argparse.ArgumentParser(prog="shared", description=chat.__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    every = parser.add_subparsers(dest="step", required=True, metavar="step")

    def add(step):
        return every.add_parser(step, help=HELP[step], allow_abbrev=False)

    on = add("on")
    on.add_argument("--project", type=plain_name)
    on.add_argument("--person", help="whose project it is")
    on.add_argument("--machine", type=plain_name, help="the name of this PC")
    on.add_argument("--folder", type=a_folder, action="append", default=[], help="where this project lies on this PC")
    on.add_argument("--claude", type=a_folder, action="append", default=[], metavar="HOME",
                    help="a home of Claude, such as ~/.claude, whose new chats get a short text")
    on.add_argument("--codex", type=a_folder, action="append", default=[], metavar="HOME",
                    help="a home of Codex, such as ~/.codex, whose new chats are asked to look for it")
    on.add_argument("--at-sign-in", action="store_true", help="this Mac starts the program at each sign-in")
    add("start")
    add("run").add_argument("--at-sign-in", action="store_true", help=argparse.SUPPRESS)
    add("check").add_argument(
        "--first-run", action="store_true", help="try the memory in an invented home, before any real note goes in")
    add("backup")
    add("restore").add_argument("backup", type=Path)
    second = add("link")
    second.add_argument("--machine", type=plain_name, help="the name of the second machine")
    second.add_argument("--ssh", metavar="ENTRY", help="how you name it after ssh")
    second.add_argument("--project", type=plain_name, action="append", default=[])
    second.add_argument("--off", action="store_true", help="close this project, or everything without --project")
    second.add_argument("--anyway", action="store_true", help="even if work that waits there is lost")
    add("meaning").add_argument("--off", action="store_true", help="search by words only again")
    add("off")
    rule = add("rule")
    rule.add_argument("--project", type=plain_name, required=True)
    either = rule.add_mutually_exclusive_group()
    either.add_argument("--change", metavar="VERSION")
    either.add_argument("--retire", metavar="VERSION")
    rule.add_argument("text", help="the rule, or with --retire why it goes")
    end = add("end-claim")
    end.add_argument("--project", type=plain_name, required=True)
    end.add_argument("task")
    chat.add_steps(every)
    return parser


def key_folder(project):
    home = Home()
    home.check()
    return home.key_folder(project)


def do_as_owner(arguments):
    # Python compiles each part again at every start, and a command of a chat needs none of these.
    import sqlite3

    import check
    import link
    import start
    import steps

    work = {"on": steps.on, "start": lambda home, arguments: start.main(), "run": steps.run, "check": check.check,
            "backup": steps.back_up, "restore": steps.restore, "link": link.link, "meaning": steps.meaning,
            "off": steps.off, "rule": steps.rule, "end-claim": steps.rule}[arguments.step]
    try:
        work(Home(), arguments)
    except Refusal as refusal:
        sys.exit(str(refusal))
    except (OSError, sqlite3.Error) as error:
        sys.exit(f"{arguments.step} failed: {without_ids(error)}")
    except KeyboardInterrupt:
        if arguments.step != "run":
            sys.exit("ended before it was done, and the same command finishes it")
        print("ended")


def main():
    hide_ids_in_errors()
    # A file name may hold anything, and what is printed must never stop the program.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    arguments = make_parser().parse_args()
    if arguments.step == "page":
        return page.show(arguments.project, key_folder)
    if arguments.step in HELP:
        return do_as_owner(arguments)
    chat.run_step(arguments, key_folder)
