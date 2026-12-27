"""Writes down who opens the main database, and "both" when another process has it open at that moment.

It has a lock of its own for that, which the system frees when a process dies, so it does not rely on what it watches.
"""

import os
import sys


def patch(file):
    import files
    from store import Store
    who = {("run", "--at-sign-in"): "mac", ("run",): "window"}.get(tuple(sys.argv[1:]), sys.argv[1])
    held = []
    begin, end = Store.__init__, Store.close

    def write(line):
        with open(file, "a", encoding="utf-8") as lines:
            lines.write(line + "\n")

    def __init__(self, path, *more):
        if path.name == "main.db" and not held:
            held.append(files.try_to_lock(file + ".lock"))
            write(who if held[0] is not None else f"both: {who}")
        begin(self, path, *more)
        self.is_main = path.name == "main.db"

    def close(self):
        end(self)
        if self.is_main and held and (handle := held.pop()) is not None:
            os.close(handle)

    Store.__init__, Store.close = __init__, close
