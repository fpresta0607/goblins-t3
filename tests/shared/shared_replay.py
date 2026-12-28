"""Whether all that many chats have heard was right.

The entries of the database are played again one by one, and each text comes from the command that a chat gave. So what
stands there and what each answer said is measured against the chats and not against the program.
"""

import bisect
import json
import re
from collections import Counter, defaultdict, deque

import shared_world  # noqa: F401 - it says where the program lies

from chat import in_local_time, rules_id  # noqa: E402
from store import MOST_TASKS, checksum  # noqa: E402

QUESTIONS = ("read", "search")
FACT_CHANGED = "a fact that this chat has read was changed or went out of use since"
LOOK_FIRST = "first look through the open tasks of the other chats"
NOT_READ_LAST = "this is not the version that this chat read last"
PERSON, MACHINE = "Ada", "desk"


def as_shown(task, chat, shows_chats=False):
    """The claim is only its ID for the chat that has it, and the others see who holds it: in one line, unless they read
    this one task."""
    claim = task.get("claim")
    if not claim:
        return task
    if claim["chat"] == chat.name:
        return {**task, "claim": claim["id"]}
    return {**task, "claim": None, "holder": {name: claim[name] for name in ("chat", "person", "machine")} if shows_chats
            else f"{claim['person']} on {claim['machine']}"}


def words_in(text):
    return set(re.findall(r"\w+", text.lower()))


class History:
    """What stood in one project after each entry."""

    def __init__(self):
        self.things = defaultdict(list)
        self.touched = []
        self.added_by = {}
        self.last = 0

    def put(self, number, name, field):
        self.things[name].append((number, in_local_time(field)))

    def at(self, name, number):
        steps = self.things.get(name, ())
        place = bisect.bisect_right(steps, number, key=lambda step: step[0])
        return steps[place - 1][1] if place else None

    def all_at(self, kind, number):
        return [field for name in self.things if name.startswith(kind + ":") and (field := self.at(name, number))]

    def in_use(self, kind, number):
        return [field for field in self.all_at(kind, number) if "out_of_use" not in field]

    def open_tasks_of_others(self, chat, until, number):
        """What stood open there after entry `number` and came after entry `until`, and is not one of this chat."""
        return {task["id"] for task in self.all_at("task", number) if task["state"] == "open"
                and self.things[f"task:{task['id']}"][0][0] > until and self.added_by[task["id"]] != chat
                and (task["claim"] or {}).get("chat") != chat}

    def during(self, name, first, last):
        """Everything that this was from after entry `first` until after entry `last`."""
        steps = self.things.get(name, ())
        ends = [number for number, _ in steps[1:]] + [last + 1]
        return [field for (number, field), end in zip(steps, ends) if number <= last and end > first]


def by_id(fields):
    return sorted(fields, key=lambda field: field["id"])


def facts_in(answer):
    """Every fact that an answer has shown with its version."""
    fields = answer.get("fields", {})
    for field in (*answer.get("current", {}).values(), *fields.values(), *answer.get("similar", ()),
                  *answer.get("hits", ()), *answer.get("changed_facts", ())):
        if field.get("kind") == "fact" and "version" in field:
            yield field


class Replay:
    """`problems` holds for each thing that has to be true what was not."""

    def __init__(self, crowd, database):
        self.crowd = crowd
        self.problems = {name: [] for name in (
            "saved once", "refused never", "one holder", "answers", "order", "database")}
        self.projects = {row["name"]: row["id"] for row in database.execute("SELECT * FROM projects")}
        self.commands = defaultdict(list)
        for command in crowd.commands:
            if command.answer:
                self.commands[command.chat.project].append(command)
            elif command.calls:
                self.problems["saved once"].append(f"{command} never got an answer")
        # A chat sees only the beginning of each ID, and so does all of this, but the ID of the rules comes from whole ones.
        self.whole = {}
        self.histories = {}
        for project in crowd.projects:
            self.histories[project] = self.play(project, database)
            self.look_for_refused(project, database)
        self.look_at_tables(database)
        for project in crowd.projects:
            self.look_at_order(project)
        self.look_at_holders()
        for chat in (*crowd.chats, *crowd.owners):
            self.look_at_answers(chat)

    def wrong(self, what, text):
        self.problems[what].append(str(text))

    def in_short(self, content):
        self.whole |= {item[:8]: item for item in re.findall(r"\b[0-9a-f]{32}\b", content)}
        return json.loads(re.sub(r"\b([0-9a-f]{8})[0-9a-f]{24}\b", r"\1", content))

    def rules_id(self, rules):
        return rules_id(self.whole[rule["version"]] for rule in rules)[:8]

    def rules_told(self, answer):
        """By their ID, or None. A project has only one rule here, so one that is read alone is all of them."""
        shown = [field for name in ("current", "fields") for field in answer.get(name, {}).values()
                 if field.get("kind") == "rule"]
        return answer.get("rules") or (self.rules_id(shown) if shown else None)

    # What stands there

    def play(self, project, database):
        """Each entry belongs to one command that was told "saved", and does what this one said and nothing else."""
        history, holders = History(), {}
        saved, renewals = defaultdict(list), defaultdict(deque)
        for command in self.commands[project]:
            if command.op == "renew" and command.answer["state"] == "saved":
                renewals[command.chat.name].append(command)
            elif command.answer["state"] == "saved":
                saved[command.answer["number"]].append(command)
        entries = database.execute(
            "SELECT * FROM entries WHERE project=? ORDER BY number", (self.projects[project],)).fetchall()
        before = checksum(self.projects[project])
        for place, row in enumerate(entries, 1):
            before = checksum(before + row["content"])
            if (row["number"], row["checksum"]) != (place, before):
                self.wrong("database", f"gap or wrong checksum at {row['number']} in {project}")
            entry = self.in_short(row["content"])
            commands = saved.pop(row["number"], [])
            if entry["what"] == "renew" and renewals[entry["chat"]]:
                # Its answer says nothing but "saved", and a chat gives one after the other.
                commands = [renewals[entry["chat"]].popleft()]
                commands[0].answer |= {"number": row["number"], "task": entry["task"], "claim": entry["claim"]}
            if entry["what"] == "add_project":
                history.put(place, "project:", {"name": project})
            elif len(commands) != 1:
                self.wrong("saved once", f"entry {place} of {project} ({entry['what']}) belongs to {len(commands)} commands")
            else:
                try:
                    self.play_one(history, holders, place, entry, commands[0])
                except (LookupError, TypeError, ValueError) as error:
                    self.wrong("saved once", f"entry {place} of {project} goes with nothing before it: {error!r}, "
                                             f"{commands[0]}")
        for command in (one for left in renewals.values() for one in left):
            self.wrong("saved once", f"saved, and there is no such entry: {command}")
        for number, commands in saved.items():
            self.wrong("saved once", f"saved as {number}, and there is no such entry: {commands[0]}")
        history.last = len(entries)
        requests = Counter(json.loads(row["content"]).get("request") for row in entries)
        twice = [request for request, count in requests.items() if request and count > 1]
        if twice:
            self.wrong("saved once", f"{len(twice)} requests of {project} stand there twice")
        return history

    def play_one(self, history, holders, number, entry, command):
        op, about, before = command.op, command.about, number - 1
        text = about.get("text")
        if (entry["what"], entry["chat"]) != (op, command.chat.name or "by hand"):
            self.wrong("saved once", f"entry {number} is {entry['what']} of {entry['chat']}, and was {command}")
            return
        for name in ("item", "version", "task", "claim"):
            if name in entry and entry[name] != command.answer.get(name):
                self.wrong("answers", f"another {name} than in entry {number}: {command}")
        if op == "renew":
            if holders.get(entry["task"]) != (entry["claim"], command.chat.name) or entry["task"] != about["task"]:
                self.wrong("answers", f"renewed what it does not hold: {command}")
            return
        (name, shown), = entry["fields"].items()
        old = history.things[name][-1][1] if history.things.get(name) else None
        kind = name.split(":")[0]
        rules = self.rules_id(history.in_use("rule", before))
        if op == "add_task":
            history.added_by[name.split(":")[1]] = command.chat.name
        if op.startswith("add_"):
            new = {"id": name.split(":")[1], **({"title": text, "state": "open", "handoff": "", "result": "", "claim": None}
                                               if op == "add_task" else {"kind": kind, "text": text})}
        elif op in ("change_fact", "change_rule", "retire_fact"):
            if name != f"{kind}:{about['item']}" or old["version"] != about["version"]:
                self.wrong("answers", f"replaced another text than the one it named: {command}")
            new = {**old, "text": text} if op != "retire_fact" else {**old, "out_of_use": text}
            if op == "change_fact":
                new.pop("out_of_use", None)
        elif op == "claim":
            if old["state"] != "open" or holders.get(entry["task"]):
                self.wrong("one holder", f"entry {number} gives a task that is not free: {command}")
            holders[entry["task"]] = entry["claim"], command.chat.name
            new = {**old, "claim": {"id": entry["claim"], "chat": command.chat.name, "person": PERSON, "machine": MACHINE}}
        else:
            if holders.pop(entry["task"], None) != (about["claim"], command.chat.name):
                self.wrong("one holder", f"entry {number} ends what this chat did not hold: {command}")
            if op == "finish" and about["rules"] != rules:
                self.wrong("answers", f"finished under rules that did not hold: {command}")
            new = {**old, "claim": None, **({"handoff": text} if op == "release" else {
                "state": "done" if op == "finish" else "dropped", "result": text})}
        # Only the program knows these two.
        shown = in_local_time(shown)
        new |= {given: shown[given] for given in ("version", "date") if given in shown}
        if new != shown:
            self.wrong("saved once", f"entry {number} holds {shown}, and the command was {command}")
        history.things[name].append((number, new))
        if kind == "task":
            history.touched.append((number, op, command.chat.name, name))

    def look_for_refused(self, project, database):
        refused = [command for command in self.commands[project] if command.answer["state"] == "refused"]
        texts = " ".join(row["content"] for row in database.execute("SELECT content FROM entries"))
        for table, columns in (("versions", "text || coalesce(out_of_use, '')"), ("tasks", "title || handoff || result"),
                               ("found", "text"), ("aside", "text")):
            texts += " ".join(row[0] for row in database.execute(f"SELECT {columns} FROM {table}"))
        marks = set(re.findall(r"\bm\d{6}\b", texts))
        for command in refused:
            if command.about.get("mark") in marks:
                self.wrong("refused never", command)
        heard = Counter(command.answer["reason"] for command in refused
                        if not command.answer["reason"].startswith((FACT_CHANGED, NOT_READ_LAST)))
        there = Counter()
        for row in database.execute("SELECT answer FROM requests JOIN keys ON keys.id=requests.key WHERE project=?",
                                    (self.projects[project],)):
            answer = json.loads(row["answer"])
            there["saved" if answer["state"] == "saved" else answer["reason"]] += 1
        heard["saved"] = sum(command.answer["state"] == "saved" for command in self.commands[project])
        if heard != there:
            self.wrong("saved once", f"{project} has answered {dict(there)}, and the chats have heard {dict(heard)}")

    def look_at_tables(self, database):
        state = database.execute("PRAGMA integrity_check").fetchone()[0]
        if state != "ok":
            self.wrong("database", state)
        for project, history in self.histories.items():
            rows = database.execute("SELECT substr(t.id, 1, 8) AS id, t.kind, substr(t.version, 1, 8) AS version, v.text, v.out_of_use FROM texts t"
                                    " JOIN versions v ON v.id=t.version WHERE t.project=?", (self.projects[project],))
            texts = {(row["id"], row["version"], row["text"], row["out_of_use"]) for row in rows}
            played = {(field["id"], field["version"], field["text"], field.get("out_of_use"))
                      for kind in ("fact", "rule") for field in history.all_at(kind, history.last)}
            rows = database.execute(
                "SELECT substr(t.id, 1, 8) AS id, title, state, handoff, result, substr(c.id, 1, 8) AS claim FROM tasks t LEFT JOIN claims c ON c.task=t.id AND c.ended IS NULL"
                " WHERE t.project=?", (self.projects[project],))
            tasks = Counter(tuple(row[name] for name in ("id", "title", "state", "handoff", "result", "claim"))
                            for row in rows)
            played_tasks = Counter((*(field[name] for name in ("id", "title", "state", "handoff", "result")),
                                    field["claim"] and field["claim"]["id"])
                                   for field in history.all_at("task", history.last))
            if texts != played or tasks != played_tasks:
                self.wrong("database", f"the tables of {project} and its entries differ")

    # When it happened

    def look_at_order(self, project):
        """No answer is older than what somebody had heard before it was asked, and none knows what came after it."""
        commands = [command for command in self.commands[project] if "number" in command.answer]
        ended = sorted((command.ended, command.answer["number"]) for command in commands)
        highest = []
        for _, number in ended:
            highest.append(max(number, highest[-1] if highest else 0))
        writes = sorted((command.first, command.answer["number"]) for command in commands
                        if command.answer["state"] == "saved")
        lowest = []
        for _, number in reversed(writes):
            lowest.append(min(number, lowest[-1] if lowest else number))
        lowest.reverse()
        last = self.histories[project].last
        for command in self.commands[project]:
            place = bisect.bisect_left(ended, (command.asked,))
            least = highest[place - 1] if place else 0
            place = bisect.bisect_right(writes, (command.ended, last + 1))
            most = lowest[place] - 1 if place < len(lowest) else last
            command.span = least, most
            number = command.answer.get("number")
            if number is not None and not (least + (command.op not in QUESTIONS) <= number <= most):
                self.wrong("order", f"{command} got the number {number}, and only {least} to {most} fits")

    def look_at_holders(self):
        """Seen from outside: from the moment a chat has heard "saved" until it gives the command that ends its claim."""
        holds = defaultdict(list)
        for commands in self.commands.values():
            ends = {command.about["claim"]: command.first for command in commands
                    if command.op in ("release", "finish", "drop_task") and command.answer["state"] == "saved"}
            for command in commands:
                if command.op == "claim" and command.answer["state"] == "saved":
                    holds[command.about["task"]].append(
                        (command.ended, ends.get(command.answer["claim"], float("inf")), command))
        self.held = sum(map(len, holds.values()))
        for spans in holds.values():
            spans.sort(key=lambda span: span[0])
            for (_, end, one), (start, _, other) in zip(spans, spans[1:]):
                if start < end:
                    self.wrong("one holder", f"at the same time: {one} and {other}")

    # What each chat has heard

    def look_at_answers(self, chat):
        history, known, read, looked = self.histories[chat.project], {}, [(0, None)], [(0, 0)]
        self.measured_by = self.what_counts(chat)
        for command in chat.heard:
            answer = command.answer
            # A request that stayed open names those that its chat had read when it was given first.
            rules = [version for ended, version in read if ended <= command.first][-1]
            command.shown_until = [number for given, number in looked if given <= command.first][-1]
            look = {"read": self.look_at_read, "search": self.look_at_search}.get(command.op) or {
                "saved": self.look_at_saved, "refused": self.look_at_refused}[answer["state"]]
            try:
                is_right = answer["state"] != "read" if look in (self.look_at_saved, self.look_at_refused) else (
                    answer["state"] == "read")
                trouble = look(history, command, answer, known, rules) if is_right else "a wrong state"
            except (LookupError, TypeError, ValueError) as error:
                trouble = repr(error)
            if trouble:
                self.wrong("answers", f"{command}: {trouble}: {json.dumps(answer)[:600]}")
            known |= {fact["id"]: fact["version"] for fact in facts_in(answer)}
            if "none_of_these" in command.about:
                looked.append((command.first, command.about["none_of_these"]))
            told = self.rules_told(answer)
            if told:
                read.append((command.ended, told))

    def look_at_saved(self, history, command, answer, known, rules):
        """A lost answer comes again later, and then it shows what stands there by then."""
        _, most = command.span
        for name, field in answer.get("current", {}).items():
            if field not in [as_shown(one, command.chat) for one in history.during(name, answer["number"], most)]:
                return f"{name} was never like that"
        if command.op == "add_task":
            until = command.about.get("none_of_these", 0)
            if history.open_tasks_of_others(command.chat.name, until, answer["number"] - 1):
                return "there was an open task that this chat had not been shown"
            return None if all(any(task == {name: field[name] for name in task} for field in history.during(
                f"task:{task['id']}", answer["number"] - 1, most)) for task in answer.get("similar", ())) else (
                "a similar task was never like that")
        for fact in answer.get("similar", ()):
            fields = history.during(f"fact:{fact['id']}", answer["number"] - 1, most)
            if fact not in fields and fact not in [
                    {name: field[name] for name in ("id", "out_of_use", "date")} for field in fields if "out_of_use" in field]:
                return "a similar fact was never like that"

    def look_at_refused(self, history, command, answer, known, rules):
        reason, current, (least, most) = answer["reason"], answer["current"], command.span
        if reason.startswith(FACT_CHANGED) and command.op == "finish":
            is_true = any(field["version"] != version for item, version in known.items()
                          for field in history.during(f"fact:{item}", least, most))
            return None if is_true else "no fact that this chat has read was changed"
        if reason.startswith(NOT_READ_LAST) and command.op in ("change_fact", "retire_fact"):
            return None if known[command.about["item"]] != command.about["version"] else "it is the version it read last"
        if reason.startswith(LOOK_FIRST) and command.op == "add_task":
            return self.look_at_open_tasks(history, command, answer)
        for name, field in current.items():
            if field not in [as_shown(one, command.chat) for one in history.during(name, least, most)]:
                return f"{name} was never like that"
        if reason == "the rules changed since you read them":
            is_true = any(by_id(current.values()) == by_id(history.in_use("rule", number))
                          for number in range(least, most + 1))
            differs = self.rules_id(current.values()) != rules
            return None if is_true and differs else "the rules had not changed, or these are others"
        field, = current.values()
        if reason == "this fact was changed since you read it":
            is_true = field["id"] == command.about["item"] and field["version"] != command.about["version"]
        elif reason == "this task is taken":
            is_true = field["id"] == command.about["task"] and "holder" in field
        elif reason == "this task is finished":
            is_true = field["id"] == command.about["task"] and field["state"] == "done"
        elif reason == "this task was dropped":
            is_true = field["id"] == command.about["task"] and field["state"] == "dropped"
        else:
            return "nobody expected this reason"
        return None if is_true else "the reason is not true"

    def look_at_open_tasks(self, history, command, answer):
        """Every task that this chat has not answered for is there, or no number. A lost answer comes again later, and then without those
        that have ended."""
        if "none_of_these" not in answer:
            return None if answer["more_open_tasks"] and len(answer["open_tasks"]) >= MOST_TASKS else "it names no number"
        chat, given = command.chat.name, command.about.get("none_of_these")
        number, (least, most) = answer["none_of_these"], command.span
        shown = {task["id"] for task in answer["open_tasks"]}
        new = history.open_tasks_of_others(chat, command.shown_until if given is None else given, number)
        if not least <= number <= most:
            return f"only the numbers {least} to {most} fit"
        if not shown <= history.open_tasks_of_others(chat, 0, number) or given is not None and not shown <= new:
            return "it shows a task that does not belong there"
        still_open = [task for task in new - shown
                      if all(field["state"] == "open" for field in history.during(f"task:{task}", number, most))]
        if still_open:
            return "it does not show every open task that is new to this chat"
        return None if history.open_tasks_of_others(chat, given or 0, number) else "there was nothing to look through"

    def look_at_read(self, history, command, answer, known, rules):
        number = answer["number"]
        if "ids" in command.about:
            names = [name for item in command.about["ids"] for name in (f"fact:{item}", f"rule:{item}", f"task:{item}")
                     if history.at(name, number)]
            fields = {name: as_shown(history.at(name, number), command.chat, shows_chats=True) for name in names}
            return None if answer["fields"] == fields else "not what stood there"
        in_use = history.in_use("rule", number)
        if "is_tasks" in command.about:
            own, others = self.open_tasks(history, command.chat, number)
            shown = answer.get("own_tasks", []), answer["open_tasks"], answer["none_of_these"]
            return None if shown == (own, list(others.values()), number) else "not all open tasks"
        if answer["rules"] != self.rules_id(in_use):
            return "the ID of the rules is another one"
        if "is_all" in command.about:
            fields = {f"{field['kind']}:{field['id']}": field for field in (*in_use, *history.in_use("fact", number))}
            fields |= {f"task:{task['id']}": as_shown(task, command.chat) for task in history.all_at("task", number)}
            fields["project"] = {"name": command.chat.project}
            return None if answer["fields"] == fields else "not everything that stood there"
        shown = {name: value for name, value in answer.items() if name not in (
            "state", "rules", "number", "time", "changed_facts")}
        if "rule_texts" in shown:
            shown["rule_texts"] = by_id(shown["rule_texts"])
        expected = [self.what_is_new(history, command, since, rules, in_use) for since, rules in self.measured_by[command]]
        if shown not in expected:
            return f"not what was new, which is {json.dumps(expected)[:600]}"
        changed = {fact["id"]: fact for fact in answer.get("changed_facts", ())}
        for item, fact in changed.items():
            if fact not in history.during(f"fact:{item}", number, command.span[1]):
                return "a changed fact was never like that"
        missing = [item for item, version in known.items()
                   if history.at(f"fact:{item}", number)["version"] != version and item not in changed]
        return f"it does not tell that {missing} changed" if missing else None

    def what_counts(self, chat):
        """For each plain `read` what it may measure by: the one before it, or None for a first one, and the ID of the
        rules that this chat has for sure, or None. An answer counts as soon as the chat gives another command, and then
        its rules and its place count together. A correction that is given again may name an older text than this answer
        has shown, and then it does not say whether the chat has seen it."""
        steps = []
        for command in chat.crowd.commands:
            # A renewal goes along with another command.
            if command.chat is chat and command.calls and command.op != "renew":
                is_read = command.op == "read" and "ids" not in command.about
                for call, (started, ended) in enumerate(command.calls):
                    is_sure = not (call and command.op in ("change_fact", "retire_fact"))
                    steps.append((started, None if is_read else is_sure, command))
                if command.answer:
                    steps.append((command.ended, "answer", command))
        measured_by, may_be, shown, told = {}, [(None, None)], None, None
        for _, what, command in sorted(steps, key=lambda step: step[0]):
            if what == "answer":
                rules = self.rules_told(command.answer)
                if rules and rules != told:
                    told, may_be = rules, list(dict.fromkeys((since, None) for since, _ in may_be))
                if command.op == "read" and not {"ids", "is_all", "is_tasks"} & command.about.keys():
                    shown = command
            elif what is None:
                measured_by[command] = may_be
            else:
                seen = [(shown or since, told) for since, _ in may_be]
                may_be = list(dict.fromkeys(seen if what else [*may_be, *seen]))
                shown = None if what else shown
        return measured_by

    def open_tasks(self, history, chat, number):
        """The own ones whole and those of the others by their names, the newest first."""
        own, others = [], {}
        places = {name: place for place, name in enumerate(history.things)}
        tasks = {f"task:{task['id']}": task for task in history.all_at("task", number) if task["state"] == "open"}
        for name in sorted(tasks, key=lambda name: (tasks[name]["date"], places[name]), reverse=True):
            shown = self.as_seen_by(chat, tasks[name])
            if "claim" in shown:
                own.append(shown)
            else:
                others[name] = shown
        return own, others

    def what_is_new(self, history, command, since, known_rules, rules):
        """All that `read` shows beside the changed facts, measured by this one before it and these rules."""
        number = command.answer["number"]
        own, others = self.open_tasks(history, command.chat, number)
        done = [task for task in history.all_at("task", number) if task["state"] == "done"]
        expected = {"facts": len(history.in_use("fact", number)), "finished_tasks": len(done),
                    **({"own_tasks": own} if own else {})}
        if since is None or known_rules != command.answer["rules"]:
            expected["rule_texts"] = by_id(rules)
        if since is None:
            parts = {"open_tasks": list(others.values())}
            if len(others) <= 10:
                expected["none_of_these"] = number
        else:
            expected["since"] = since.answer["time"]
            touched = [(op, name) for place, op, chat, name in reversed(history.touched)
                       if since.answer["number"] < place <= number and chat != command.chat.name]
            results = [history.at(name, number) for op, name in touched if op in ("finish", "drop_task")]
            parts = {"changed_tasks": [others[name] for name in dict.fromkeys(name for _, name in touched) if name in others],
                     "results": [{name: task[name] for name in ("id", "title", "state", "date", "result")} for task in results]}
        for name, tasks in parts.items():
            if tasks or since is None:
                expected[name] = tasks[:10]
            if len(tasks) > 10:
                expected[f"more_{name}"] = len(tasks) - 10
        return expected

    @staticmethod
    def as_seen_by(chat, task):
        shown = as_shown(task, chat)
        if shown["claim"]:
            return {name: value for name, value in shown.items() if value}
        return {**{name: task[name] for name in ("id", "title", "date")},
                **({"holder": shown["holder"]} if "holder" in shown else {"handoff_waits": True} if task["handoff"] else {})}

    def look_at_search(self, history, command, answer, known, rules):
        number, words = answer["number"], set(command.about["words"])
        facts = {fact["id"]: fact for fact in history.in_use("fact", number) if words & words_in(fact["text"])}
        for hit in answer["hits"]:
            if {name: value for name, value in hit.items() if name != "found"} != facts.get(hit["id"]):
                return "a hit is not what stood there"
        if len({hit["id"] for hit in answer["hits"]}) + answer.get("more_facts", 0) != len(facts):
            return f"{len(facts)} facts hold one of the words"
        tasks = {task["id"]: {name: task[name] for name in ("id", "title", "state", "date", "result")}
                 for task in history.all_at("task", number)
                 if task["state"] == "done" and words & words_in(f"{task['title']} {task['result']}")}
        shown = answer.get("finished_tasks", ())
        if any(task != tasks.get(task["id"]) for task in shown) or (
                len(shown) + answer.get("more_finished_tasks", 0) != len(tasks)):
            return f"{len(tasks)} finished tasks hold one of the words, or one is shown in another way"
