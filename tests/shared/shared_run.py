"""Runs the real program: shared_run.py <the folder or the one file> <step> [arguments...]

CONSTANTS holds what replaces constants in it, and what a function in it gives back.
With KILL_AT it ends at once at the step with that number. While the file FULL exists, its disk is full.
"""

import importlib
import json
import os
import sys

if __name__ == "__main__":
    if "KILL_AT" in os.environ or "FULL" in os.environ:
        import shared_killed
        shared_killed.patch()
    del sys.argv[0]
    sys.path.insert(0, sys.argv[0])
    sys.dont_write_bytecode = True
    import program
    for name, value in json.loads(os.environ["CONSTANTS"]).items():
        module, constant = name.split(".")
        module = importlib.import_module(module)
        is_function = callable(getattr(module, constant))
        setattr(module, constant, (lambda value=value: value) if is_function else value)
    program.main()
