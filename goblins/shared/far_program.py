"""What chats need on the second machine. There is no step of the owner here at all."""

import argparse
from pathlib import Path

import chat
import page
from files import Refusal, hide_ids_in_errors, is_id, read_json
from private import make_private

# This one file lies in the folder of its home.
HOME = Path(__file__).resolve().parents[1]


def key_folder(project):
    make_private(HOME.parent)
    try:
        key = read_json(HOME / "projects.json", {}).get(project)
    except (OSError, ValueError, AttributeError):
        key = None
    if not is_id(key):
        raise Refusal(f"{project} is not open to this machine, and nothing was handed in")
    return HOME / "keys" / key


def make_parser():
    parser = argparse.ArgumentParser(prog="shared", description=chat.__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    chat.add_steps(parser.add_subparsers(dest="step", required=True))
    return parser


def main():
    hide_ids_in_errors()
    arguments = make_parser().parse_args()
    if arguments.step == "page":
        return page.show(arguments.project, key_folder)
    chat.run_step(arguments, key_folder)
