"""Play each order in a fresh home, with harbor, castle and an initial backup before any link."""

import contextlib
import json
import shlex
from collections import Counter
from functools import partialmethod
from pathlib import Path

from shared_world import World
from test_shared_second import LINK, SecondCase

# One opens harbor, both adds castle too. Close takes back harbor, off takes back the machine.
# Hand uses harbor if open, otherwise castle. Kept restores what the last restore put aside.
ORDERS = (
    "both backup close one hand move both run",  # R2
    "one backup hand run restore hand run kept",  # R5
    "backup move both hand restore run",  # R10
    "both hand backup move off run",  # R14
    "one backup hand move close run",
    "both close hand backup restore one run",
    "one hand close both backup move both",
    "both hand hand off one backup restore",
    "one backup off both hand restore run",
    "both backup hand close restore one hand run",
    "both backup off restore one hand run",
    "one hand run backup both move one",
    "backup both hand move one run",
    "one backup both close hand move one run",
    "backup one hand restore both off",
    "both off one close both hand backup run",
    "one hand run restore kept close both backup",
    "both hand run backup close one restore hand",
    "both hand close one off backup move one",
    "move one hand run backup restore kept off",
    "one off backup restore kept one hand run",
    "both backup move both close hand one run",
    "one hand run backup restore kept move one",
    "both backup close restore kept restore one hand",
)


class OrdersTest(SecondCase):
    def play(self, order):
        self.world.add_project("castle")
        self.saved = set()
        self.waiting = {}
        self.backup = self.make_backup()
        self.relink = None
        self.check_state()
        for number, step in enumerate(order.split(), 1):
            if step == "backup":
                self.backup = self.make_backup()
            elif step in ("restore", "kept", "move"):
                self.restore(self.kept if step == "kept" else self.backup, step == "move")
                continue
            elif step in ("one", "both"):
                projects = ("--project", "harbor")
                if step == "both":
                    projects += ("--project", "castle")
                self.open_projects(*(self.relink or (*LINK, *projects)))
            elif step in ("close", "off"):
                self.close_projects(step)
            elif step == "hand":
                project = "harbor" if "harbor" in self.open_there() else "castle"
                name = f"chat-{number}"
                text = f"The tide at noon was {number} feet"
                self.hand_in(text, project, name)
                self.waiting[name] = (project, text)
            else:
                self.assertEqual("run", step)
                self.serve()
            self.check_state()

        if "laptop" not in self.world.settings()["machines"]:
            self.open_projects(*LINK, "--project", "harbor", "--project", "castle")
            self.check_state()
        self.assertTrue(self.open_there())
        if step != "run":
            self.serve()
            self.check_state()
        self.assertFalse(self.waiting)

    def entries(self):
        with contextlib.closing(self.world.database()) as database:
            return set(map(tuple, database.execute(
                "SELECT p.name, e.content FROM entries e JOIN projects p ON p.id=e.project")))

    def make_backup(self):
        return self.world.backup(), self.saved.copy(), self.entries()

    def restore(self, snapshot, is_move):
        path, saved, entries = snapshot
        before = self.world.settings()["machines"].get("laptop")
        if is_move:
            self.world = World(is_linked=True, machines=self.world.machines)
            self.addCleanup(self.world.close)
            self.world.constants["home.system_id"] = "new PC"
        else:
            replaced = self.entries()
        shown = self.world.step("restore", path).stdout
        if not is_move:
            prefix = "The database that was here lies in "
            folder, = (line[len(prefix):] for line in shown.splitlines() if line.startswith(prefix))
            self.kept = Path(folder) / "main.db", self.saved.copy(), replaced
            for project, count in Counter(project for project, _ in replaced - entries).items():
                self.assertIn(f"Entries of {project} that this backup does not hold: {count}", shown.splitlines())
        else:
            self.assertEqual(self.saved, saved)
        self.saved = saved.copy()
        after = self.world.settings()["machines"].get("laptop")
        if not is_move and before and not after:
            self.assertIn("laptop was linked, and this backup does not know it", shown)
            self.check_state(is_reconnecting=True)
            self.open_projects(*self.printed_link(shown))
        elif is_move:
            self.relink = self.printed_link(shown) if after else None
            self.check_state(is_reconnecting=True)
            return
        self.check_state()

    def printed_link(self, shown):
        line = next(line for line in shown.splitlines() if " link --machine laptop " in line)
        words = shlex.split(line)[2:]
        self.assertEqual(["link", "--machine", "laptop"], words[:3])
        self.assertNotIn("--anyway", words)
        return ["laptop" if word == "<name>" else word for word in words]

    def open_projects(self, *arguments):
        result = self.world.step(*arguments, is_checked=False)
        if result.returncode:
            self.assertIn("was open to this machine too", result.stderr)
            self.check_state(is_reconnecting=True)
            self.world.step(*self.printed_link(result.stderr))
        self.relink = None

    def close_projects(self, step):
        arguments = (*LINK, "--off")
        if step == "close":
            arguments += ("--project", "harbor")
        if self.relink:
            shown = self.refused(*arguments)
            self.assertIn("laptop was linked last from another PC, on ", shown)
            self.assertIn("nothing was changed", shown)
            self.check_state(is_reconnecting=True)
            self.open_projects(*self.printed_link(shown))
            return
        waiting = sorted(name for name, (project, _) in self.waiting.items() if step == "off" or project == "harbor")
        if waiting:
            shown = self.refused(*arguments)
            names = ", ".join(f'"{name}"' for name in waiting)
            self.assertIn(f"nobody has counted: {len(waiting)}, from the chats {names}.", shown)
            self.check_state()
            if step == "off":
                self.assertIn("--anyway", shown)
                arguments += ("--anyway",)
                self.waiting.clear()
            else:
                self.assertIn("Start the program once", shown)
                self.serve()
                self.check_state()
        self.world.step(*arguments)

    def serve(self):
        self.world.start()
        if self.world.settings()["machines"] and self.open_there():
            project = next(iter(self.open_there()))
            self.assertEqual("read", self.far_chat(project=project).read()["state"])
        if self.waiting:
            inboxes = self.there() / "keys"
            self.world.wait_for(lambda: not any(inboxes.glob("*/inbox/*.json")))
        self.world.kill()
        self.saved.update(self.waiting.values())
        self.waiting.clear()

    def check_state(self, is_reconnecting=False):
        settings = self.world.settings()
        self.assertFalse(settings.get("is_restoring"))
        machine = settings["machines"].get("laptop")
        keys = machine["keys"] if machine else {}
        with contextlib.closing(self.world.database()) as database:
            opened = list(database.execute(
                "SELECT p.name, k.id, k.machine FROM keys k JOIN projects p ON p.id=k.project"
                " WHERE k.way LIKE 'ssh:%' AND NOT k.taken_back"))
            self.assertCountEqual([(project, key, "laptop") for project, key in keys.items()], map(tuple, opened))
            for project in ("harbor", "castle"):
                local = database.execute(
                    "SELECT k.role, k.id FROM keys k JOIN projects p ON p.id=k.project"
                    " WHERE k.way='folder' AND NOT k.taken_back AND p.name=?", (project,))
                self.assertEqual(dict(self.world.key_files(project)), dict(local))
            facts = database.execute(
                "SELECT p.name, v.text FROM texts t JOIN versions v ON v.id=t.version"
                " JOIN projects p ON p.id=t.project WHERE t.kind='fact'")
            self.assertCountEqual(self.saved, map(tuple, facts))
        # Before the printed link is given, only the PC has seen the backup.
        if not is_reconnecting:
            self.laptop = machine
        laptop = self.laptop
        if not laptop:
            self.assertFalse(self.there().parent.exists())
            return
        there = self.there()
        self.assertEqual(laptop["id"], (there.parent / "machine").read_text(encoding="utf-8"))
        self.assertEqual(laptop["keys"], json.loads((there / "projects.json").read_text(encoding="utf-8")))
        for key in laptop["keys"].values():
            self.assertTrue((there / "keys" / key / "inbox").is_dir())
        for project, text in self.waiting.values():
            inbox = there / "keys" / laptop["keys"][project] / "inbox"
            self.assertIn(text, [json.loads(file.read_text(encoding="utf-8"))["text"] for file in inbox.glob("*.json")])
        for name in ("closed", "stop"):
            self.assertFalse((there / name).exists())


for number, order in enumerate(ORDERS, 1):
    name = f"test_order_{number:02}_" + order.replace(" ", "_")
    setattr(OrdersTest, name, partialmethod(OrdersTest.play, order))
