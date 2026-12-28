"""Many chats at once, each command a process of its own as in a real chat, while the program is killed again and again.

What each chat gave and heard is kept, and shared_replay.py looks whether all of it was right.
"""

import contextlib
import itertools
import json
import os
import random
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from shared_world import PYTHON, RUN, filled

THINGS = ("crane", "ladder", "lantern", "anchor", "barrel", "compass", "rudder", "winch")
PLACES = ("harbor", "tower", "garden", "bridge", "cellar", "market")
COLORS = ("red", "blue", "green", "white", "black", "yellow")
QUESTIONS = ("read", "search")
# Each of them waits ten seconds, and after that somebody would look for the program.
MOST_CALLS = 10
NOT_HANDED_IN = "the program does not answer, so nothing was changed"


class Enough(Exception):
    """This chat has given all its commands."""


def give_as_printed(world, *words, **variables):
    """The command that the page prints. The way over shared_run.py would load more than a real chat ever waits for."""
    return subprocess.run([PYTHON, str(world.root / "shared.pyz"), *words], capture_output=True, encoding="utf-8",
                          timeout=300, env=world.variables(**variables))


class Command:
    """One command of a chat. Given again after "unknown" it is still the same one."""

    def __init__(self, chat, step, *arguments, **about):
        self.chat, self.step, self.arguments, self.about = chat, step, arguments, about
        self.op = about.pop("op", step.replace("-", "_"))
        self.calls = []
        self.answer = None

    def __str__(self):
        return f"{self.chat.name} in {self.chat.project}: {self.step} {' '.join(self.arguments)}"

    @property
    def first(self):
        return self.calls[0][0]

    @property
    def asked(self):
        """A question that is given again is a new one, and everything else stays the request that it was."""
        return self.calls[-1][0] if self.op in QUESTIONS else self.first

    @property
    def ended(self):
        return self.calls[-1][1]

    @property
    def seconds(self):
        return self.ended - self.first


class CrowdChat:
    def __init__(self, crowd, project, name, commands):
        self.crowd, self.project, self.name, self.left = crowd, project, name, commands
        self.open = []
        self.heard = []
        self.random = random.SystemRandom()

    def text(self):
        """Its mark is there once in the whole world."""
        mark = f"m{next(self.crowd.marks):06}"
        thing, place, color = map(self.random.choice, (THINGS, PLACES, COLORS))
        return f"The {thing} near the {place} has a {color} stripe, note {mark}", mark

    # One command

    def give(self, step, *arguments, **about):
        """Its answer. After "unknown" it is given again as the page says, and now and then another one comes first."""
        if not self.left:
            raise Enough
        self.left -= 1
        self.crowd.count_one()
        command = Command(self, step, *arguments, **about)
        self.crowd.commands.append(command)
        self.call(command)
        while command.answer is None:
            if len(command.calls) >= MOST_CALLS:
                raise RuntimeError(f"no answer after {MOST_CALLS} times: {command}")
            if self.name and command.op not in QUESTIONS and self.left and self.random.random() < 0.3:
                self.give("read")
            if command.answer is None:
                self.call(command)
        return command.answer

    def call(self, command):
        started = time.perf_counter()
        result = self.run_command(command.step, "--project", self.project, *command.arguments)
        ended = time.perf_counter()
        command.calls.append((started, ended))
        try:
            answers = [filled(line) for line in result.stdout.splitlines()]
        except ValueError:
            answers = []
        states = [answer["state"] for answer in answers]
        code = 4 if "unknown" in states else 3 if "refused" in states else 0
        if not answers or result.stderr or result.returncode != code:
            self.crowd.strange.append(f"{command} ended with {result.returncode}: {result.stdout}{result.stderr}")
        answered = []
        for answer in answers:
            self.take(command, answer, answered, (started, ended))
        if command not in answered and command.answer is None:
            self.crowd.strange.append(f"{command} said nothing about itself: {result.stdout}")

    def run_command(self, *words):
        return give_as_printed(self.crowd.world, *words, T3CODE_THREAD_ID=self.name)

    def take(self, command, answer, answered, call):
        """First come the answers to what was open, the oldest first, then that to the renewal and to the command."""
        op, state = answer.pop("op"), answer["state"]
        if op == "rule":
            # The step of the owner first shows the old text, and what it refuses by itself was never handed in.
            if state == "read":
                return
            op = command.op
            if answer["reason"].startswith(NOT_HANDED_IN):
                answered.append(command)
                return
        mine = [one for one in [*(one for one in self.open if one is not command), command]
                if one.op == op and one not in answered]
        if not mine and op == "renew":
            mine = [Command(self, "renew", task=command.about.get("task"))]
            self.crowd.commands += mine
        if not mine:
            self.crowd.strange.append(f"{command} got an answer to something else: {op} {answer}")
            return
        one = mine[0]
        answered.append(one)
        if one is not command:
            one.calls.append(call)
        if state == "unknown":
            self.crowd.unknown.append((one, answer["reason"]))
            if one not in self.open and one.op not in QUESTIONS:
                self.open.append(one)
            return
        one.answer = answer
        self.heard.append(one)
        if one in self.open:
            self.open.remove(one)

    # What a chat does all day

    def run(self):
        with contextlib.suppress(Enough):
            self.give("read")
            while True:
                self.work_on_a_task()

    def work_on_a_task(self):
        # What a claim could take, as far as this chat knows.
        free = [task["id"] for task in self.give("read", "--tasks", is_tasks=True)["open_tasks"] if "holder" not in task]
        if len(free) < 2 or self.random.random() < 0.2:
            added = self.write_down()
            if added["state"] == "saved":
                free.insert(0, added["task"])
        if not free:
            return
        # Everybody likes the oldest ones, so some want the same one at the same time.
        task = self.random.choice(free[-3:])
        answer = self.give("claim", task, task=task)
        if answer["state"] != "saved":
            return
        claim = answer["claim"]
        for _ in range(self.random.randint(1, 5)):
            self.random.choices((self.look_for, self.add_fact, self.read_one, self.read_everything, self.add_task),
                                (45, 25, 15, 3, 7))[0](task)
        text, mark = self.text()
        if self.random.random() < 0.3:
            self.give("release", claim, "--handoff", text, claim=claim, task=task, text=text, mark=mark)
        elif self.random.random() < 0.1:
            self.give("drop-task", task, text, claim=claim, task=task, text=text, mark=mark)
        else:
            self.finish(task, claim)

    def finish(self, task, claim):
        answer = {"state": "refused"}
        while answer["state"] == "refused":
            rules = self.give("read", "--task", task, task=task)["rules"]
            text, mark = self.text()
            answer = self.give("finish", claim, "--rules", rules, "--result", text,
                               claim=claim, task=task, rules=rules, text=text, mark=mark)

    def for_task(self, task):
        """Half of the commands name the task."""
        return (("--task", task), {"task": task}) if self.random.random() < 0.5 else ((), {})

    def add_fact(self, task):
        named, about = self.for_task(task)
        text, mark = self.text()
        self.give("add-fact", text, *named, text=text, mark=mark, **about)

    def add_task(self, task):
        named, _ = self.for_task(task)
        self.write_down(*named)

    def write_down(self, *named):
        """The refusal shows the open tasks of the others, and none of them is ever the same."""
        number, about = (), {}
        while True:
            text, mark = self.text()
            answer = self.give("add-task", text, *named, *number, text=text, mark=mark, **about)
            if "none_of_these" not in answer:
                return answer
            about = {"none_of_these": answer["none_of_these"]}
            number = "--none-of-these", str(answer["none_of_these"])

    def read_one(self, task):
        named, about = self.for_task(task)
        known = [field["id"] for one in self.heard[-10:] for field in one.answer.get("current", {}).values()]
        ids = [self.random.choice(known or [task])]
        self.give("read", *ids, *named, ids=ids, **about)

    def read_everything(self, task):
        self.give("read", "--all", is_all=True)

    def look_for(self, task):
        """By words, and often the best hit gets a new text or goes out of use."""
        named, about = self.for_task(task)
        words = self.random.choice(THINGS), self.random.choice(PLACES)
        hits = self.give("search", " ".join(words), *named, words=words, **about)["hits"]
        if not hits or self.random.random() < 0.4:
            return
        self.correct(hits[0], task)

    def correct(self, fact, task):
        named, about = self.for_task(task)
        text, mark = self.text()
        step = "change-fact" if self.random.random() < 0.85 else "retire-fact"
        answer = self.give(step, fact["version"], text, *named, item=fact["id"], version=fact["version"],
                           text=text, mark=mark, **about)
        current = answer["current"].get(f"fact:{fact['id']}") if answer["state"] == "refused" else None
        if current and "out_of_use" not in current and self.random.random() < 0.5:
            self.correct(current, task)


class Owner(CrowdChat):
    """Changes the one rule of a project now and then, by hand."""

    def __init__(self, crowd, project, changes):
        super().__init__(crowd, project, None, changes)
        self.changes = changes

    def text(self):
        text, mark = super().text()
        return f"Rule: {text}", mark

    def run_command(self, *words):
        return self.crowd.world.step(*words, is_checked=False, timeout=300)

    def run(self):
        version = None
        for number in range(self.changes):
            while self.crowd.count < number * self.crowd.total // self.changes and not self.crowd.is_over:
                time.sleep(0.02)
            text, mark = self.text()
            words, about = (("--change", version, text), {"item": item, "version": version}) if version else ((text,), {})
            answer = self.give("rule", *words, op="change_rule" if version else "add_rule", text=text, mark=mark, **about)
            if answer["state"] == "saved":
                item, version = answer["item"], answer["version"]


class Crowd:
    """`play` lets all of them work, and what they have heard stands in `commands` and in `heard` of each chat."""

    def __init__(self, world, projects, chats, commands, kills, rule_changes=5):
        self.world, self.projects = world, projects
        self.total = commands
        self.lock = threading.Lock()
        self.marks = itertools.count()
        self.count = 0
        self.commands, self.strange, self.unknown, self.kills, self.searches = [], [], [], [], []
        self.waiting_at_kills = self.saved_at_kills = 0
        self.is_over = False
        # Nobody chooses these moments: after so many commands of all chats together, and a little later.
        self.moments = sorted(random.SystemRandom().sample(range(commands // 50, commands - commands // 50), kills))
        each, more = divmod(commands, chats)
        self.chats = [CrowdChat(self, projects[number % len(projects)], f"chat-{number + 1:02}", each + (number < more))
                      for number in range(chats)]
        self.owners = [Owner(self, project, rule_changes) for project in projects]

    def count_one(self):
        with self.lock:
            self.count += 1

    def play(self):
        threads = [threading.Thread(target=self.guarded, args=(chat,)) for chat in (*self.chats, *self.owners)]
        killer = threading.Thread(target=self.kill_again_and_again)
        self.started = time.perf_counter()
        for thread in (*threads, killer):
            thread.start()
        for thread in threads:
            thread.join()
        self.seconds = time.perf_counter() - self.started
        self.is_over = True
        killer.join()
        self.world.wait_for(self.look_if_ready)

    def guarded(self, chat):
        try:
            chat.run()
        except Exception as error:
            self.strange.append(f"{chat.name} in {chat.project} broke off: {error!r}")

    # The kills

    def kill_again_and_again(self):
        chance = random.SystemRandom()
        for number, moment in enumerate(self.moments):
            if not self.wait_until(lambda moment=moment: self.count >= moment):
                return
            time.sleep(chance.uniform(0, 0.5))
            self.interrupt(number, chance)
        self.wait_until(lambda: False)

    def interrupt(self, number, chance):
        if number % 2:
            self.wait_for_worst_moment(chance)
        self.away()
        self.restart()

    def away(self):
        """From now on the program is gone, until `gone` has seen its end and the report names another start."""
        self.look_if_ready()
        self.starts = float("inf")
        self.kills.append([time.perf_counter(), None])

    def gone(self):
        """Only now, because it may have said "started" in its last moment."""
        self.starts = self.count_starts()

    def restart(self):
        if self.world.process.poll() is not None:
            self.strange.append(f"the program had ended by itself with {self.world.process.returncode}")
        self.world.kill()
        self.gone()
        self.note_what_waits()
        self.world.start(is_ready=False)

    def freeze(self):
        return self.world.freeze()

    def note_what_waits(self):
        waiting, saved = self.what_waits()
        self.waiting_at_kills += len(waiting)
        self.saved_at_kills += len(saved)

    def wait_for_worst_moment(self, chance):
        """Between "saved" and its answer. That is over so quickly that hardly any kill falls into it by itself. So the
        program stands still at one moment after the other, and goes on when it was another one."""
        self.wait_until(self.look_if_ready)
        search = [time.perf_counter(), float("inf")]
        self.searches.append(search)
        self.search(chance)
        search[1] = time.perf_counter()

    def search(self, chance):
        give_up = time.perf_counter() + 5
        while time.perf_counter() < give_up and not self.is_over:
            if self.look_if_ready() and next(self.world.data.glob("keys/*/inbox/*.json"), None):
                time.sleep(chance.uniform(0, 0.005))
                go_on = self.freeze()
                if self.what_waits()[1]:
                    return
                go_on()
            time.sleep(0.002)

    def what_waits(self):
        """The requests in the inboxes, and those of them that are saved already. It looks into a copy, because the next
        program has to find everything as the kill has left it."""
        waiting = {file.name[:32] for file in self.world.data.glob("keys/*/inbox/*.json")}
        with tempfile.TemporaryDirectory(dir=self.world.folder) as folder:
            for file in self.world.data.glob("main.db*"):
                if not file.name.endswith("-shm"):
                    shutil.copy(file, folder)
            with contextlib.closing(sqlite3.connect(Path(folder) / "main.db")) as database:
                saved = {request for request, in database.execute("SELECT request FROM requests")}
        return waiting, waiting & saved

    def count_starts(self):
        return self.world.report().count(" started\n")

    def look_if_ready(self):
        if self.kills and self.kills[-1][1] is None and self.count_starts() > self.starts:
            up = time.perf_counter()
            for kill in self.kills:
                kill[1] = kill[1] or up
        return not self.kills or self.kills[-1][1] is not None

    def wait_until(self, is_true):
        while not self.is_over:
            self.look_if_ready()
            if is_true():
                return True
            time.sleep(0.005)
        return False

    def kills_in(self, command):
        """How many fell into it, also when it began before the program was back."""
        return sum(killed < command.ended and command.first < up for killed, up in self.kills)


class CrowdOnMac(Crowd):
    """The Mac starts the program after each kill, and nobody else does. Now and then a step takes the place of the
    program: every fifth time `on` is given again, and every second one of these is killed hard while it has the lock."""

    def __init__(self, world, mac, *arguments, **options):
        super().__init__(world, *arguments, **options)
        self.mac = mac
        self.steps_done = self.steps_killed = 0

    def interrupt(self, number, chance):
        if number % 5 != 4:
            return super().interrupt(number, chance)
        # The program that is there now, because the Mac waits before it starts the next one.
        program = self.world.wait_for(self.mac.program)
        self.away()
        step = subprocess.Popen([PYTHON, str(RUN), str(self.world.program), "on"], env=self.world.variables(),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        while self.mac.program() == program and step.poll() is None:
            time.sleep(0.002)
        self.gone()
        if number % 10 == 9:
            time.sleep(chance.uniform(0, 0.2))
            if step.poll() is None:
                self.steps_killed += 1
                step.kill()
        said, _ = step.communicate(timeout=120)
        if step.returncode == 0:
            self.steps_done += 1
            self.world.wait_for(self.world.answers, 10)
        elif number % 10 != 9:
            self.strange.append(f"`on` ended with {step.returncode}: {said}")

    def restart(self):
        program = self.world.wait_for(self.mac.program)
        os.kill(program, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.world.wait_for(lambda: self.mac.program() != program)
        self.gone()
        self.note_what_waits()

    def freeze(self):
        program = self.mac.program()
        if program:
            self.world.link._freeze(program, True)
        return lambda: program and self.world.link._freeze(program, False)
