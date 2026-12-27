"""The page for agents. It lies inside the program, so both always fit together."""

import os
import sys

from files import Refusal, command, without_ids

PAGE = __loader__.get_data(os.path.join(os.path.dirname(__file__), "page.md")).decode()


def show(project, key_folder):
    """Only for a project that is open here, and with the command and the name of this machine filled in."""
    try:
        key_folder(project)
    except (Refusal, OSError) as error:
        sys.exit(without_ids(error))
    for line in PAGE.replace("<name>", project).splitlines():
        if "<shared>" not in line:
            print(line)
            continue
        # With a space in a path there is one for cmd and one for PowerShell, and a line between them.
        for one in command().splitlines():
            print(one if one.endswith(":") else line.replace("<shared>", one))
        if os.name == "nt":
            print("\nIn cmd, put each text in double quotes instead of single ones.")
