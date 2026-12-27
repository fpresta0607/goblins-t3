"""Takes the part of `ssh`: runs one shell line on another machine, which is a home folder on this one.

    python shared_other_machine.py <folder of the machines> [options of ssh...] -- [user@]<machine> <line>

While the file `away` lies in the folder of that machine, there is no way to it.
With HELPER_DIES_AT the helper dies at the step with this number, and the one after it lives.
"""

import os
import shlex
import sys
from pathlib import Path

entry, line = sys.argv[sys.argv.index("--") + 1:]
folder = Path(sys.argv[1]) / entry.split("@")[-1]
if (folder / "away").exists():
    sys.exit("no way to this machine")
shell, option, script = shlex.split(line)
assert (shell, option) == ("sh", "-c")
# What the first good Python there gets. The loop that looks for one has a test of its own.
script = script.split('exec "$p" -I -c "')[1].split('"')[0]
(folder / "helper.pid").write_text(str(os.getpid()), encoding="utf-8")
os.environ["HOME"] = os.environ["USERPROFILE"] = str(folder)
dies_at = os.environ.get("HELPER_DIES_AT")
if dies_at and not Path(os.environ["STEPS"]).exists():
    os.environ["KILL_AT"] = dies_at
    import shared_killed
    shared_killed.patch()
    sys.stdin = shared_killed.Input(sys.stdin)
exec(script)
