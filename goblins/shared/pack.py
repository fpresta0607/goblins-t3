"""The program as one file that Python runs directly, and the one for the second machine.

Both are made from what this program itself was started from. All of it is read here, at the start, so an update that
replaces the files while the program runs mixes nothing.
"""

import io
import os
import zipfile

FOR_BOTH = ("__main__.py", "files.py", "private.py", "chat.py", "folder_way.py", "page.py", "page.md")
FOR_HOME = (*FOR_BOTH, "program.py", "home.py", "steps.py", "link.py", "pack.py", "store.py", "search.py", "model.py",
            "packages.py", "backup.py", "form.py", "sync.py", "line.py", "link_way.py", "far_side.py", "far_program.py",
            "start.py", "agents.py", "service.py", "check.py", "first_run.py")
# Inside one file there is no path beside this one, so Python's own loader reads them.
SOURCES = {name: __loader__.get_data(os.path.join(os.path.dirname(__file__), name)) for name in FOR_HOME}


def pack(sources):
    """The same sources always make the same file, also with another Python. Compressed they would not, because each
    brings its own zlib, and then the program would take its own file for another version."""
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as packed:
        for name, source in sources.items():
            packed.writestr(zipfile.ZipInfo(name), source, zipfile.ZIP_STORED)
    return file.getvalue()


HOME_PROGRAM = pack(SOURCES)
FAR_PROGRAM = pack({**{name: SOURCES[name] for name in FOR_BOTH}, "program.py": SOURCES["far_program.py"]})
