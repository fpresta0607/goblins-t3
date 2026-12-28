"""The command for every chat on every machine.

`page` prints how to work with it. Every line that the others print is one JSON object. Its "state" is one of:
  saved    it is in the main database, and "current" shows the text as it stands there now
  refused  it does not count; "reason" says why, and "current" holds the current text or is empty: then read again
  read     the answer to a question, with the number of the last entry
  unknown  no answer yet: start nothing shared, the next use of this command asks again
It ends with 0, with 3 when something was refused, and with 4 when something is unknown.
"""

import contextlib
import hashlib
import json
import os
import secrets
import sys
import time
from collections import Counter

from files import Busy, Refusal, local_time, lock, now, plain_name, read_json, when_free, without_ids, write_json

# The number of the form of a request.
FORM = 2
# What came with form 2 and what it is when it is empty: every request carries it, and one of form 1 does not know it.
EMPTY = {
    "overview": {"known": {}, "since": 0, "checksum": "", "rules_id": "", "all_tasks": False},
    "add_task": {"issue": "", "done_when": "", "shown_until": 0, "none_of_these": None},
    "drop_task": {"replaced_by": ""},
}
# The ways in: a folder on the home PC, or one on another machine that the home PC reaches by itself.
FOLDER, LINK = "folder", "ssh:"
MAX_REQUEST_BYTES = 100_000
QUESTIONS = ("read", "read_all", "history", "overview", "search", "search_all")
WITH_RULES = ("add_fact", "change_fact", "retire_fact", "add_task", "drop_task", "claim", "finish")
FOR_A_TASK = ("add_fact", "change_fact", "retire_fact", "add_task")
# When one of these is refused, the answer shows that rule alone. When another one is, it shows all rules or none.
ABOUT_ONE_RULE = ("change_rule", "retire_rule")
NEEDS_A_CHAT = (*FOR_A_TASK, "drop_task", "claim", "release", "finish")
REFUSED_CODE, UNKNOWN_CODE = 3, 4
WAIT_SECONDS = 10
# A command that waited longer for an answer is noted in this file in the folder of the key, and `check` counts them.
SLOW_SECONDS, SLOW = 1, "slow.txt"
# Who reads or gives a step of the owner in a normal window, where there is no thread.
BY_HAND = "by hand"
# So many facts that a chat has read go in one request, or it would be too long.
MOST_KNOWN = 1000
# So much of an ID is printed, and every command takes this much or more of it.
SHORT = 8
# The fields of an answer that hold one ID or several, and those that hold whole things by their names.
IDS = ("id", "item", "version", "task", "claim", "rules", "replaced_by", "gone_facts")
BY_NAME = ("fields", "current")
CLOSED = "this project is not open to this machine any more"


class Unreachable(Exception):
    pass


class Unreadable(Exception):
    """This is no request at all, so there is nothing to save under its ID."""


def refused(reason, current=None):
    return {"state": "refused", "reason": reason, "current": current or {}}


def in_local_time(answer):
    """The home saves each time as one of Greenwich, and here it becomes one of this machine, however deep it lies."""
    if isinstance(answer, list):
        return [in_local_time(one) for one in answer]
    if not isinstance(answer, dict):
        return answer
    return {name: (local_time if name in ("time", "date", "since") else in_local_time)(value) for name, value in answer.items()}


def those_with(beginning, ids):
    return sorted(one for one in ids if len(beginning) >= SHORT and one.startswith(beginning))


def several(beginning, ids):
    return f"several IDs begin with {beginning}, so give more of the one you mean: {', '.join(ids)}"


def the_one(beginning, ids):
    """The ID that begins like this, or None."""
    found = those_with(beginning, ids)
    if len(found) > 1:
        raise Refusal(several(beginning, found))
    return found[0] if found else None


def by_short_name(things):
    """With a short ID in each name, such as "fact:ID". Two that would be the same stay whole."""
    short = {name: name[:name.find(":") + 1 + SHORT] for name in things}
    counts = Counter(short.values())
    return {short[name] if counts[short[name]] == 1 else name: thing for name, thing in things.items()}


def in_short(value, chat, shows_chats):
    """What a field is says how it is printed, whatever command it comes from. No text is ever changed, and what is empty
    is left out."""
    if isinstance(value, list):
        return [in_short(one, chat, shows_chats) for one in value]
    if not isinstance(value, dict):
        return value
    shown = {}
    for name, part in value.items():
        is_holder = name in ("claim", "holder") and isinstance(part, dict)
        if is_holder and "id" in part and part["chat"] == chat:
            part = part["id"][:SHORT]
        elif is_holder:
            name, part = "holder", {field: part[field] for field in ("chat", "person", "machine")} if shows_chats else (
                f"{part['person']} on {part['machine']}")
        elif name in BY_NAME:
            part = by_short_name({one: {field: said for field, said in in_short(thing, chat, shows_chats).items()
                                        if field not in ("id", "kind")} for one, thing in part.items()})
        elif name in IDS and part:
            part = [one[:SHORT] for one in part] if isinstance(part, list) else part[:SHORT]
        else:
            part = in_short(part, chat, shows_chats)
        if not (part is None or part is False or part == ""):
            shown[name] = part
    return shown


def one_line(value):
    """The signs between two parts cost a chat as much as the parts, so there is no space there."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def as_printed(op, answer, chat, shows_chats=False):
    """An answer of the home with nothing in it twice. `chat` is the one that reads it."""
    if (op, answer["state"]) == ("renew", "saved"):
        return {"state": "saved"}
    shown = in_short(answer, chat, shows_chats)
    if answer["state"] == "saved":
        # The one thing that this answer is about, and its IDs stand beside it already.
        (name, current), = shown["current"].items()
        kind = name.split(":")[0]
        shown["current"] = {**({} if kind == "task" else {"kind": kind}),
                            **{field: said for field, said in current.items() if field not in IDS or said != shown.get(field)}}
    if "history" in answer:
        first = shown["history"][0]
        shown = {"state": shown["state"], "id": first["id"], "kind": first["kind"], **shown, "history": [
            {field: said for field, said in one.items() if field not in ("id", "kind")} for one in shown["history"]]}
    return shown


class FolderDoor:
    pause = 0.01

    def __init__(self, folder):
        self.folder = folder
        self.inbox = folder / "inbox"
        self.answers = folder / "answers"

    def hand_in(self, request_id, number, body):
        if self.folder.is_dir() and not (self.inbox.is_dir() and self.answers.is_dir()):
            raise Unreachable("a part of the folder of this project is missing on this machine. While the project is "
                              "open here, the program makes it again as soon as it runs")
        part = self.inbox / f"{request_id}.{number}.json.part"
        try:
            part.write_text(body, encoding="utf-8")
            when_free(lambda: os.replace(part, self.inbox / f"{request_id}.{number}.json"))
        except OSError as error:
            if not self.folder.is_dir():
                raise Refusal(f"{CLOSED}, and nothing was handed in") from None
            raise Unreachable(without_ids(error)) from error

    def answer(self, request_id, number):
        try:
            return json.loads((self.answers / f"{request_id}.{number}.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, PermissionError):
            return None

    def forget(self, request_id):
        for file in self.answers.glob(f"{request_id}.*"):
            try:
                file.unlink()
            except OSError:
                continue


class Chat:
    def __init__(self, folder, name, wait_seconds=None, show=lambda op, answer: None):
        """`folder` is the one of a key. `show` gets each answer before the chat remembers what it says."""
        self.name = name
        self.wait_seconds = WAIT_SECONDS if wait_seconds is None else wait_seconds
        self.show = show
        self.longest_wait = 0
        self.door = FolderDoor(folder)
        # A checksum, because some systems take two names for one folder.
        self.folder = folder / "chats" / hashlib.sha256(name.encode()).hexdigest()[:32]
        self.open = self.folder / "open"
        self.shown = self.folder / "shown.json"
        try:
            # Never the folder of the key itself: when it is gone, the project was closed.
            for one in (self.folder.parent, self.folder, self.open):
                one.mkdir(exist_ok=True)
        except FileNotFoundError:
            raise Refusal(f"{CLOSED}, and nothing was handed in") from None

    # What this chat has read and holds, by ID

    def seen(self):
        return read_json(self.folder / "seen.json", None)

    def claims(self):
        return read_json(self.folder / "claims.json", {})

    def _see(self, shown, has_all_rules=False, gone=(), none_of_these=None, **more):
        """These texts were printed in full. A rule counts as read at once, a fact only from the next command on. A rule
        out of use is none that holds, so with it the rules that this chat names would not be those of the home.
        `none_of_these` is the number of the last entry when this chat was shown the open tasks of the others.

        Until that next command this answer may be lost, and then the chat goes by what it knew before. Where the two
        differ, a fact is `unsure` and `rules_id` is empty, and each `read` shows it again, also when the older one holds
        again by then."""
        seen = {"fact": {}, "rule": {}, "told": {}, "unsure": [], **(self.seen() or {}), **more}
        if none_of_these is not None:
            seen["none_of_these"] = none_of_these
        rules, told = {} if has_all_rules else dict(seen["rule"]), dict.fromkeys(gone)
        for text in shown:
            if text.get("kind") == "rule" and "out_of_use" in text:
                rules.pop(text["id"], None)
            elif text.get("kind") == "rule":
                rules[text["id"]] = text["version"]
            elif text.get("kind") == "fact":
                told[text["id"]] = text["version"]
        if rules != seen["rule"]:
            seen |= {"rule": rules, "rules_id": ""}
        known = {**seen["fact"], **seen["told"]}
        seen["unsure"] = sorted({*seen["unsure"], *(item for item in known.keys() & told.keys() if known[item] != told[item])})
        seen["told"] |= told
        write_json(self.folder / "seen.json", seen)

    def count_as_read(self, may_be_lost, named):
        """At the start of a command, the facts that the last answers have shown and the last `read`. The last answer may
        be lost, and a chat that names another version of a fact than the newest it was shown has not seen it. Then each
        fact stays in the version from before, and the next `read` measures by that."""
        seen = self.seen()
        if seen and (seen["told"] or "this_read" in seen or not seen.get("rules_id")):
            before, told = seen["fact"], seen["told"]
            newest = {item: version for item, version in {**before, **told}.items() if version}
            if may_be_lost or named and not those_with(named, newest.values()):
                facts = {item: version for item, version in {**told, **before}.items() if version}
            else:
                facts, told = newest, {}
                seen |= {"unsure": [], "rules_id": rules_id(seen["rule"].values())}
                if "this_read" in seen:
                    seen["last_read"] = seen.pop("this_read")
            write_json(self.folder / "seen.json", {**seen, "fact": facts, "told": told})

    def _forget_reads(self):
        """The next `read` shows everything, as at the first time."""
        seen = self.seen()
        if seen:
            write_json(self.folder / "seen.json", {
                name: value for name, value in seen.items()
                if name not in ("last_read", "this_read", "none_of_these", "looked_until")})

    def _known(self):
        """The facts that this chat has read. One that is unsure has no version here, so the home shows it in any case."""
        seen = {"fact": {}, "told": {}, "unsure": [], **(self.seen() or {})}
        known = {**seen["told"], **seen["fact"], **dict.fromkeys(seen["unsure"], "")}
        return {item: version for item, version in known.items() if version is not None}

    def _hold(self, task, claim):
        claims = self.claims()
        claims[task] = claim
        write_json(self.folder / "claims.json", {t: c for t, c in claims.items() if c})

    # Requests

    def request(self, op, words=None, **fields):
        """A new request, saved on this disk before it is sent. `words` are those of the command, to know it again."""
        if op in WITH_RULES and "rules" not in fields:
            fields["rules"] = rules_in(self.seen())
        request = {"form": FORM, "request": secrets.token_hex(16), "chat": self.name, "op": op, **EMPTY.get(op, {}), **fields}
        saved = {"request": request, "try": 0, "words": words,
                 "order": max((one["order"] for one in self.open_requests()), default=0) + 1}
        self._keep(saved)
        return saved

    def _keep(self, saved):
        """A question is not kept, because a late answer to it could be wrong."""
        if saved["request"]["op"] not in QUESTIONS:
            write_json(self.open / f"{saved['request']['request']}.json", saved)

    def open_requests(self):
        shown = read_json(self.shown, [])
        for request_id in shown:
            with contextlib.suppress(PermissionError):
                (self.open / f"{request_id}.json").unlink(missing_ok=True)
        return sorted((read_json(path, None) for path in self.open.glob("*.json") if path.stem not in shown),
                      key=lambda saved: saved["order"])

    def send_open(self):
        return self.send(self.open_requests())

    def send(self, requests):
        """Hand in each request with a new try number and yield it with the answer to this newest try."""
        waiting, started = {}, time.monotonic()
        for saved in requests:
            saved["try"] += 1
            self._keep(saved)
            request = saved["request"]
            try:
                self.door.hand_in(request["request"], saved["try"], json.dumps(request))
                waiting[request["request"]] = saved
            except Unreachable as error:
                yield saved, {"state": "unknown", "reason": str(error)}
        give_up = time.monotonic() + self.wait_seconds
        problem = "no answer yet"
        while waiting and time.monotonic() < give_up:
            for request_id, saved in list(waiting.items()):
                try:
                    answer = self.door.answer(request_id, saved["try"])
                except Unreachable as error:
                    problem = error
                    continue
                if answer:
                    self.longest_wait = max(self.longest_wait, time.monotonic() - started)
                    del waiting[request_id]
                    yield saved, in_local_time(answer)
                    if answer["state"] != "unknown":
                        self._close(request_id)
            if waiting:
                time.sleep(self.door.pause)
        for saved in waiting.values():
            self.longest_wait = max(self.longest_wait, time.monotonic() - started)
            yield saved, {"state": "unknown", "reason": str(problem)}

    def _close(self, request_id):
        """Only after the answer was shown. A file that stays blocked is noted, or the same words later would count as
        this request."""
        try:
            when_free(lambda: (self.open / f"{request_id}.json").unlink(missing_ok=True))
        except PermissionError:
            # When this file is blocked too, the next command shows the answer once more.
            with contextlib.suppress(PermissionError):
                write_json(self.shown, [*read_json(self.shown, []), request_id])
        self.door.forget(request_id)

    def remember(self, saved, answer):
        op, looked_until = saved["request"]["op"], saved["request"].get("none_of_these")
        if looked_until is not None:
            self._see((), looked_until=looked_until)
        if answer["state"] == "refused":
            current, number = answer["current"], answer.get("none_of_these")
            if number is not None and saved["try"] > 1:
                # The answer to an older request can come later than one that showed more.
                number = max(number, (self.seen() or {}).get("none_of_these", 0))
            are_all_rules = op not in ABOUT_ONE_RULE and any(name.startswith("rule:") for name in current)
            self._see([*current.values(), *answer.get("similar", ())], are_all_rules, none_of_these=number)
            for task in current.values():
                held = self.claims().get(task.get("id"))
                if held and held != (task.get("claim") or {}).get("id"):
                    self._hold(task["id"], None)
        elif answer["state"] == "saved":
            self._see([*answer["current"].values(), *answer.get("similar", ())])
            if op == "claim":
                self._hold(answer["task"], answer["claim"])
            if op in ("release", "finish", "drop_task"):
                self._hold(answer["task"], None)

    def settle(self, requests):
        """Send these, show each answer, and only then remember what it says."""
        results = []
        for saved, answer in self.send(requests):
            self.show(saved["request"]["op"], answer)
            self.remember(saved, answer)
            results.append((saved, answer))
        return results

    def ask(self, op, **fields):
        """Send one new request alone and return its answer."""
        (_, answer), = self.settle([self.request(op, **fields)])
        return answer

    # Reading and searching

    def question(self, op, **fields):
        (_, answer), = self.send([self.request(op, **fields)])
        return answer

    def _tell(self, op, answer, shown=(), **more):
        """Only what was printed counts as read."""
        self.show(op, answer)
        if answer["state"] == "read":
            self._see(shown, none_of_these=answer.get("none_of_these"), **more)
        return answer

    def read(self, ids=()):
        """These things in full, or without any what a chat needs at its start and before its end."""
        if not ids:
            return self._read_what_is_new()
        answer = self.question("read", ids=list(ids))
        return self._tell("read", answer, answer.get("fields", {}).values())

    def read_all(self):
        answer = self.question("read_all")
        if answer["state"] == "read":
            fields = answer["fields"]
            answer = {"state": "read", "rules": rules_id(rules_among(fields.values())), **answer}
        # A fact out of use is not among them, and the next `read` still has to tell a chat that has read it.
        return self._tell("read", answer, answer.get("fields", {}).values(), has_all_rules=True)

    def history(self, item):
        answer = self.question("history", item=item)
        # Only the newest one counts as read, not those that it replaced.
        return self._tell("read", answer, answer.get("history", ())[-1:])

    def read_again(self):
        """For a chat that has lost its beginning."""
        self._forget_reads()
        return self._read_what_is_new()

    def read_tasks(self):
        """All open ones."""
        answer = self.question("overview", all_tasks=True)
        answer.pop("checksum", None)
        return self._tell("read", answer)

    def _read_what_is_new(self):
        answer = self._what_is_new()
        if answer["state"] != "read":
            return self._tell("read", answer)
        if "since" not in answer:
            # It shows everything, as at the first time. After a restore nothing else counts any more that this chat has
            # been shown of the tasks.
            self._forget_reads()
        this = {"number": answer["number"], "checksum": answer.pop("checksum")}
        return self._tell("read", answer, [*answer.get("rule_texts", ()), *answer.get("changed_facts", ())],
                          has_all_rules="rule_texts" in answer, gone=answer.get("gone_facts", ()), this_read=this)

    def _new_in_parts(self):
        """Since the last `read` that counts. The first answer says it all but the facts that go in the next requests, and
        after one that did not come there is no other."""
        seen, known = self.seen() or {}, list(self._known().items())
        last, since = seen.get("last_read"), {}
        if last:
            since = {"since": last["number"], "checksum": last["checksum"], "rules_id": seen["rules_id"]}
        for start in range(0, len(known) or 1, MOST_KNOWN):
            answer = self.question("overview", known=dict(known[start:start + MOST_KNOWN]), **since)
            yield answer
            if answer["state"] != "read":
                return

    def _what_is_new(self):
        whole, *more = self._new_in_parts()
        for answer in more:
            if answer["state"] != "read":
                return answer
            for name in ("changed_facts", "gone_facts"):
                if name in answer:
                    whole[name] = whole.get(name, []) + answer[name]
        return whole

    def check_facts(self):
        """Before a result, which may go by a text that no longer holds. The refusal does not show the new text, or it
        would open the way for the same command also when nobody has seen it. Without any answer the result is handed
        in, or no chat on another machine could finish while this one sleeps. After a first one it is awake."""
        first, *more = self._new_in_parts()
        if any({"changed_facts", "gone_facts"} & answer.keys() for answer in (first, *more)):
            raise Refusal("a fact that this chat has read was changed or went out of use since. Give read, it shows"
                          " what holds now, and finish again if your result still fits")
        if any(answer["state"] != "read" for answer in more):
            raise Refusal("only some of the facts that this chat has read could be checked. Give read, it shows what"
                          " holds now, and finish again if your result still fits")

    def search(self, text, is_all=False):
        answer = self.question("search_all" if is_all else "search", text=text)
        return self._tell("search", answer, answer.get("hits", ()))


def add_step(steps, step, *positional, **options):
    """Every step names its project, also when there is only one: a chat of another client must never land in it."""
    parser = steps.add_parser(step, allow_abbrev=False)
    for argument in positional:
        parser.add_argument(argument)
    for option, more in {"project": {"required": True, "type": plain_name}, **options}.items():
        parser.add_argument("--" + option, **more)
    return parser


def add_steps(steps):
    """The steps for chats, on both machines."""
    needed = {"required": True}
    for_a_task = {"task": {"help": "the task you do this for: its claim is renewed, and work needs it open"}}
    add_step(steps, "page")
    add_step(steps, "read", all={"action": "store_true", "default": None, "help": "everything, each text in full"},
             again={"action": "store_true", "default": None, "help": "as at the first time, after your tool shortened the chat"},
             tasks={"action": "store_true", "default": None, "help": "all open tasks"},
             history={"action": "store_true", "default": None, "help": "every version of one fact or rule"},
             **for_a_task).add_argument("ids", nargs="*")
    add_step(steps, "search", "text", **for_a_task, all={
        "action": "store_true", "default": None, "help": "everything that holds one of the words"})
    add_step(steps, "add-fact", "text", **for_a_task)
    add_step(steps, "change-fact", "version", "text", **for_a_task)
    add_step(steps, "retire-fact", "version", "why", **for_a_task)
    add_step(steps, "add-task", "title", **for_a_task, issue={"help": "owner/repo#41, or its address"}, **{
        "done-when": {"help": "one sentence"},
        "none-of-these": {"type": int, "help": "the number that came with the open tasks: none of them is this one"}})
    add_step(steps, "drop-task", "task", "why", **{
        "replaced-by": {"help": "the task that stays, when both are the same"}})
    add_step(steps, "claim", "task")
    add_step(steps, "release", "claim", handoff=needed)
    add_step(steps, "finish", "claim", rules=needed, result=needed)


def rules_in(seen):
    if seen is None:
        raise Refusal("read the context first")
    return list(seen["rule"].values())


def rules_among(texts):
    return [text["version"] for text in texts if text.get("kind") == "rule"]


def rules_id(versions):
    """One ID for all rules together."""
    return hashlib.sha256(" ".join(sorted(versions)).encode()).hexdigest()[:16]


def looked_until(seen, none_of_these):
    """The number that this chat has named last. What an answer showed since may be lost, so the chat has not looked at it.
    A higher number than it was shown says nothing."""
    if none_of_these is not None and none_of_these > seen.get("none_of_these", 0):
        raise Refusal("this chat was not shown this number: give the same command without --none-of-these, and look through"
                      " the open tasks that it shows")
    return seen.get("looked_until", 0)


def claim_on(chat, task):
    claims = chat.claims()
    held = the_one(task, claims)
    if held is None:
        raise Refusal("this chat holds no claim on this task")
    return claims[held]


def fields_for(chat, arguments):
    """The operation of this step and what its request says. The chat itself names the version that it replaces and
    the rules that a result follows, and it knows them only from an answer. So it replaces no text that it has not been
    shown, and finishes nothing under a rule that it has not been shown."""
    step = arguments.step
    for_a_task = {}
    if step.replace("-", "_") in FOR_A_TASK and arguments.task:
        for_a_task = {"claim": claim_on(chat, arguments.task)}
    if step == "add-fact":
        return "add_fact", {"text": arguments.text, **for_a_task}
    if step in ("change-fact", "retire-fact"):
        items = {version: item for item, version in (chat.seen() or {}).get("fact", {}).items()}
        version = the_one(arguments.version, items)
        if version is None:
            raise Refusal("this is not the version that this chat read last: read the text and name its version")
        what = {"text": arguments.text} if step == "change-fact" else {"reason": arguments.why}
        return step.replace("-", "_"), {
            "item": items[version], "version": version, **what, **for_a_task}
    if step == "add-task":
        return "add_task", {"title": arguments.title, "issue": arguments.issue or "", "done_when": arguments.done_when or "",
                            "none_of_these": arguments.none_of_these, **for_a_task}
    if step == "drop-task":
        return "drop_task", {"task": arguments.task, "reason": arguments.why, "replaced_by": arguments.replaced_by or ""}
    if step == "claim":
        return "claim", {"task": arguments.task}
    if step == "release":
        return "release", {"claim": arguments.claim, "handoff": arguments.handoff}
    return "finish", {"claim": arguments.claim, "result": arguments.result}


def words_of(arguments):
    """Only the options that were given, or a new one in an update would make a second request out of a repeated one."""
    return {name: value for name, value in vars(arguments).items()
            if name not in ("project", "work") and value is not None}


def run(chat, arguments, fields_for=fields_for):
    """First everything that is open. The same words again are the request that was just handed in, and no second one.
    What only the answer to something open shows here does not count as read yet."""
    step = arguments.step
    words = words_of(arguments)
    chat.count_as_read(step == "read" and not arguments.ids, words.get("version"))
    seen = chat.seen()
    done = [saved["words"] for saved, _ in chat.settle(chat.open_requests())]
    if step in QUESTIONS:
        renewal = {"step": "renew", "task": arguments.task}
        if arguments.task and renewal not in done:
            try:
                chat.ask("renew", words=renewal, claim=claim_on(chat, arguments.task))
            except Refusal as refusal:
                chat.show("renew", refused(str(refusal)))
        if step == "read" and sum(map(bool, (arguments.ids, arguments.all, arguments.again, arguments.tasks))) > 1:
            raise Refusal("read takes one of these at a time: IDs, --all, --again or --tasks")
        if step == "read" and arguments.history:
            if len(arguments.ids) != 1:
                raise Refusal("--history goes with the ID of one fact or rule and nothing else")
            chat.history(arguments.ids[0])
        elif step == "read" and arguments.all:
            chat.read_all()
        elif step == "read" and arguments.again:
            chat.read_again()
        elif step == "read" and arguments.tasks:
            chat.read_tasks()
        elif step == "read":
            chat.read(arguments.ids)
        else:
            chat.search(arguments.text, arguments.all)
    elif words not in done:
        op, fields = fields_for(chat, arguments)
        if op in WITH_RULES:
            fields["rules"] = rules_in(seen)
        if op == "add_task":
            fields["shown_until"] = looked_until(seen, arguments.none_of_these)
        if op == "finish":
            if not those_with(arguments.rules, [rules_id(fields["rules"])]):
                raise Refusal("these are not the rules that this chat read last: read them and name their ID")
            chat.check_facts()
        chat.ask(op, words=words, **fields)


def run_step(arguments, key_folder, fields_for=fields_for):
    """`key_folder` finds the folder of the key that this machine has for a project."""
    # What is printed must never stop the program, whatever the text holds.
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    states = []
    op, folder, thread = arguments.step.replace("-", "_"), None, os.environ.get("T3CODE_THREAD_ID")

    def show(op, answer):
        states.append(answer["state"])
        # Only a question for this one task names the chat that holds it, because one of T3 has 75 signs.
        shown = as_printed(op, answer, thread or BY_HAND, shows_chats=bool(arguments.step == "read" and arguments.ids))
        print(one_line({"op": op, **shown}), flush=True)

    try:
        if not thread and op in NEEDS_A_CHAT:
            raise Refusal("only a chat may do this, and there is no thread here: T3CODE_THREAD_ID is not set")
        folder = key_folder(arguments.project)
        chat = Chat(folder, thread or BY_HAND, show=show)
        with lock(chat.folder / "lock", chat.wait_seconds):
            try:
                run(chat, arguments, fields_for)
            finally:
                if chat.longest_wait > SLOW_SECONDS:
                    with contextlib.suppress(OSError), open(folder / SLOW, "a", encoding="utf-8") as file:
                        file.write(f"{now()} {arguments.project} {arguments.step} {chat.longest_wait:.1f}\n")
    except Busy:
        show(op, {"state": "unknown", "reason": "another command of this chat still runs, this one was not saved"})
    except Refusal as refusal:
        show(op, {"state": "refused", "reason": str(refusal), "current": {}})
    except OSError as error:
        is_closed = folder is not None and not folder.is_dir()
        show(op, {"state": "unknown", "reason": CLOSED if is_closed else without_ids(error)})
    sys.exit(UNKNOWN_CODE if "unknown" in states else REFUSED_CODE if "refused" in states else 0)
