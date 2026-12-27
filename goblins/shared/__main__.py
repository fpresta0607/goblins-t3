"""Shared work for Goblins. `on` switches it on, and each step prints the next one."""

import os
import sys

# The folder of Goblins stays as it is. Python has kept a compiled copy of this one file there already, without -B.
sys.dont_write_bytecode = True
kept = getattr(__spec__, "cached", None)
if kept and os.path.exists(kept):
    os.unlink(kept)
    if not os.listdir(os.path.dirname(kept)):
        os.rmdir(os.path.dirname(kept))

if sys.version_info < (3, 10):
    sys.exit("shared work needs Python 3.10 or newer, and this is Python %d.%d" % sys.version_info[:2])

if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        # In front of every new chat, so nothing else is loaded for it. On the second machine there is no such step.
        try:
            import start
        except ModuleNotFoundError:
            pass
        else:
            sys.exit(start.main())
    import program
    program.main()
