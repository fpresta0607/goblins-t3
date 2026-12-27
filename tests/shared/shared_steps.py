"""The program, or the helper on another machine, is killed at one step after the other while a chat works."""

import itertools
import threading
import time
from concurrent.futures import ThreadPoolExecutor


class KilledProgram:
    """Starts the program so that it dies at the given step, and starts it again as soon as it is dead."""

    def __init__(self, world, step):
        self.world = world
        self.steps_file = world.folder / "steps.txt"
        self.steps_file.unlink(missing_ok=True)
        world.start(is_ready=False, KILL_AT=str(step), STEPS=str(self.steps_file))
        self.was_killed = False
        self.is_over = False
        self.watcher = threading.Thread(target=self._watch)
        self.watcher.start()

    def _watch(self):
        while not self.is_over:
            if self.world.process.poll() is not None:
                self.was_killed = True
                self.world.start(is_ready=False)
                return
            time.sleep(0.02)

    def end(self):
        self.is_over = True
        self.watcher.join()
        self.world.kill()
        return self.steps_file.read_text(encoding="utf-8").splitlines()[-1] if self.steps_file.exists() else "none"


class KilledHelper:
    """The helper on the other machine dies at the given step, and the program brings the next one by itself."""

    def __init__(self, world, step):
        self.world = world
        self.step = step
        self.steps_file = world.folder / "steps.txt"
        self.steps_file.unlink(missing_ok=True)
        world.start(is_ready=False, HELPER_DIES_AT=str(step), STEPS=str(self.steps_file))

    def end(self):
        self.world.kill()
        steps = self.steps_file.read_text(encoding="utf-8").splitlines()
        self.was_killed = len(steps) == self.step
        return steps[-1]


def work(chat, observer, number):
    """One small job, each request sent twice, the second time after everything else. Returns what went wrong."""
    observer.read()
    chat.read()
    asked = []

    def ask(op, **fields):
        saved = chat.request(op, **fields)
        (_, answer), = chat.send([saved])
        asked.append((saved, answer))
        chat.remember(saved, answer)
        if answer["state"] != "saved":
            raise AssertionError(f"{op}: {answer}")
        return answer

    fact = ask("add_fact", text=f"fact {number}")
    ask("change_fact", item=fact["item"], version=fact["version"], text=f"changed {number}")
    task = ask("add_task", title=f"task {number}")["task"]
    claim = ask("claim", task=task)["claim"]
    ask("finish", claim=claim, result=f"done {number}")
    for saved, first in asked:
        (_, again), = chat.send([saved])
        if saved["request"]["op"] == "claim":
            if again["state"] != "refused" or "this chat finished the task itself" not in again["reason"]:
                raise AssertionError(f"the repeated claim says that it still holds: {again}")
        elif {**again, "current": first["current"]} != first or list(again["current"]) != list(first["current"]):
            raise AssertionError(f"another answer for the same request: {first} {again}")


def kill_at_every_step(world, job, first=1, every=1, killed_one=KilledProgram):
    """Returns the steps at which it died. It ends when a job came through without a kill."""
    killed = []
    for step in itertools.count(first, every):
        program = killed_one(world, step)
        try:
            job(step)
        finally:
            name = program.end()
        if not program.was_killed:
            return killed
        killed.append(name)


def kills(kill_at, every=1):
    """Calls kill_at with one step after the other, four at a time, until one of them says that nothing was killed any
    more. Returns how many were."""
    count = 0
    with ThreadPoolExecutor(4) as pool:
        for first in itertools.count(1, 4 * every):
            is_through = list(pool.map(kill_at, range(first, first + 4 * every, every)))
            count += is_through.count(False)
            if any(is_through):
                return count
