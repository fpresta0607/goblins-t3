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
WITH_A_TEXT = {"about": "", "new_subjects": [], "proof": "", "because": {}}
EMPTY = {
    "overview": {"known": {}, "since": 0, "checksum": "", "rules_id": "", "all_tasks": False},
    "add_fact": WITH_A_TEXT,
    "add_decision": WITH_A_TEXT,
    # Without a value the subjects stay as they are.
    "change_fact": {**WITH_A_TEXT, "about": None},
    "retire_fact": {"proof": "", "replaced_by": {}},
    "add_task": {"issue": "", "done_when": "", "about": "", "new_subjects": [], "looked_at": None},
    "drop_task": {"replaced_by": ""},
}
# The ways in: a folder on the home PC, or one on another machine that the home PC reaches by itself.
FOLDER, LINK = "folder", "ssh:"
MAX_REQUEST_BYTES = 100_000
QUESTIONS = ("read", "read_all", "history", "overview", "search", "search_all")
WITH_RULES = ("add_fact", "add_decision", "change_fact", "retire_fact", "add_task", "drop_task", "claim", "finish")
FOR_A_TASK = ("add_fact", "add_decision", "change_fact", "retire_fact", "add_task")
WITH_A_PROOF = ("add_fact", "add_decision", "change_fact", "retire_fact")
# When one of these is refused, the answer shows that rule alone. When another one is, it shows all rules or none.
ABOUT_ONE_RULE = ("change_rule", "retire_rule")
NEEDS_A_CHAT = (*FOR_A_TASK, "claim", "release", "finish")
REFUSED_CODE, UNKNOWN_CODE = 3, 4
WAIT_SECONDS = 10
# A command that waited longer for an answer is noted in this file in the folder of the key, and `check` counts them.
SLOW_SECONDS, SLOW = 1, "slow.txt"
# Who reads or gives a step of the owner in a normal window, where there is no thread.
BY_HAND = "by hand"
# So much of an ID is printed, and every command takes this much or more of it.
SHORT = 8
# The fields of an answer that hold one ID or several, and those that hold whole things by their names.
IDS = ("id", "item", "version", "task", "claim", "rules", "because", "replaced_by", "reason_changed", "gone_facts")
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
    return {name: (local_time if name in ("time", "date") else in_local_time)(value) for name, value in answer.items()}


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
    """With a short ID in each name, such as "fact:ID" or the ID alone. Two that would be the same stay whole."""
    short = {name: name[:name.find(":") + 1 + SHORT] for name in things}
    counts = Counter(short.values())
    return {short[name] if counts[short[name]] == 1 else name: thing for name, thing in things.items()}


def shortened(ids):
    if isinstance(ids, dict):
        return by_short_name({item: version[:SHORT] for item, version in ids.items()})
    return [one[:SHORT] for one in ids] if isinstance(ids, list) else ids[:SHORT]


def in_short(value, chat, shows_chats):
    """What a field is says how it is printed, whatever command it comes from. No text is ever changed, and what is empty
    is left out, except the proof that a fact should have."""
    if isinstance(value, list):
        return [in_short(one, chat, shows_chats) for one in value]
    if not isinstance(value, dict):
        return value
    shown = {}
    for name, part in value.items():
        is_holder = name in ("claim", "holder") and isinstance(part, dict)
        if is_holder and "id" in part and part["chat"] == chat:
            part = part["id"][:SHORT]
        elif is_holder and not shows_chats:
            name, part = "holder", f"{part['person']} on {part['machine']}"
        elif name in BY_NAME:
            part = by_short_name({one: {field: said for field, said in in_short(thing, chat, shows_chats).items()
                                        if field not in ("id", "kind")} for one, thing in part.items()})
        elif name in IDS and part and not is_holder:
            part = shortened(part)
        else:
            part = in_short(part, chat, shows_chats)
        if name == "proof" or not (part is None or part is False or part == ""):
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


def changes(known, versions):
    """Which of these facts stand there in another version now, and which are gone."""
    return ([item for item, version in known.items() if versions.get(item, version) != version],
            [item for item in known if item not in versions])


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

    def _see(self, shown, has_all_rules=False, gone=()):
        """These texts were printed in full. A rule counts as read at once, a fact only from the next command on. A rule
        out of use is none that holds, so with it the rules that this chat names would not be those of the home. But a fact
        may rest on it."""
        seen = {"fact": {}, "rule": {}, "old_rule": {}, "told": {}, **(self.seen() or {})}
        if has_all_rules:
            seen["rule"] = {}
        for text in shown:
            if text.get("kind") == "rule" and "out_of_use" in text:
                seen["rule"].pop(text["id"], None)
                seen["old_rule"][text["id"]] = text["version"]
            elif text.get("kind") == "rule":
                seen["rule"][text["id"]] = text["version"]
            elif "kind" in text:
                seen["told"][text["id"]] = text["version"]
        seen["told"] |= dict.fromkeys(gone)
        write_json(self.folder / "seen.json", seen)

    def count_as_read(self, may_be_lost, named):
        """At the start of a command, the facts that the last answers have shown. The last one may be lost, and a chat
        that still names an older version of such a fact has not seen it. Then each fact stays in the version from
        before, and the next `read` measures by that."""
        seen = self.seen()
        if seen and seen["told"]:
            before, told = seen["fact"], seen["told"]
            older = [before[item] for item in before.keys() & told.keys() if before[item] != told[item]]
            if may_be_lost or named and those_with(named, older):
                facts = {**told, **before}
            else:
                facts, told = {**before, **told}, {}
            facts = {item: version for item, version in facts.items() if version}
            write_json(self.folder / "seen.json", {**seen, "fact": facts, "told": told})

    def _known(self):
        """The facts that this chat has read, each in the version from before its last answers, because one of these may
        be lost."""
        seen = self.seen() or {"fact": {}, "told": {}}
        return {item: version for item, version in {**seen["told"], **seen["fact"]}.items() if version}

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
        op = saved["request"]["op"]
        if answer["state"] == "refused":
            current = answer["current"]
            are_all_rules = op not in ABOUT_ONE_RULE and any(name.startswith("rule:") for name in current)
            self._see(current.values(), are_all_rules)
            for task in current.values():
                held = self.claims().get(task.get("id"))
                if held and held != (task.get("claim") or {}).get("id"):
                    self._hold(task["id"], None)
        elif answer["state"] == "saved":
            self._see([*answer["current"].values(), *answer.get("similar", ())])
            if op == "claim":
                self._hold(answer["task"], answer["claim"])
            if op in ("release", "finish"):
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
            self._see(shown, **more)
        return answer

    def read(self, ids=()):
        """These things in full, or without any what a chat needs at its start and before its end."""
        if not ids:
            return self._read_overview()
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

    def _read_overview(self):
        """The home names the version of each fact, and only those that this chat has read in another one are fetched.
        A tool may cut a long answer, so the rules stand right behind their ID and before everything else."""
        answer = self.question("overview")
        if answer["state"] != "read":
            return self._tell("read", answer)
        known, versions = self._known(), answer["facts"]
        changed, gone = changes(known, versions)
        fields = {}
        if changed:
            fetched = self.question("read", ids=changed)
            if fetched["state"] != "read":
                return self._tell("read", fetched)
            fields = fetched["fields"]
        rules, facts = answer["rules"], list(fields.values())
        return self._tell("read", {
            "state": "read", "rules": rules_id(rules_among(rules)), "rule_texts": rules,
            **({"subjects": answer["subjects"]} if "subjects" in answer else {}),
            **({"changed_facts": facts} if facts else {}), **({"gone_facts": gone} if gone else {}),
            "open_tasks": answer["tasks"], "facts": answer["facts_in_use"], "finished_tasks": answer["finished"],
            "number": answer["number"], "time": answer["time"]},
            [*rules, *facts], has_all_rules=True, gone=gone)

    def check_facts(self):
        """Before a result, which may go by a text that no longer holds. The refusal does not show the new text, or it
        would open the way for the same command also when nobody has seen it. Without an answer the result is handed
        in, or no chat on another machine could finish while this one sleeps."""
        answer = self.question("overview")
        if answer["state"] == "read" and any(changes(self._known(), answer["facts"])):
            raise Refusal("a fact that this chat has read was changed or went out of use since. Give read, it shows"
                          " what holds now, and finish again if your result still fits")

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
    subjects = {
        "about": {"action": "append", "help": "what it is about: up to three subjects of the list that read shows"},
        "new-subject": {"action": "append", "help": "a subject that is not on the list yet"}}
    where = "the chat, issue, file or message where others can check it"
    proof = {"proof": {"help": where}}
    because = {"because": {"action": "append", "help": "the ID of a fact, decision or rule that this follows from"}}
    add_step(steps, "page")
    add_step(steps, "read", all={"action": "store_true", "default": None, "help": "everything, each text in full"},
             history={"action": "store_true", "default": None, "help": "every version of one fact, decision or rule"},
             **for_a_task).add_argument("ids", nargs="*")
    add_step(steps, "search", "text", **for_a_task, all={
        "action": "store_true", "default": None, "help": "everything that holds one of the words"})
    add_step(steps, "add-fact", "text", **subjects, **proof, **because, **for_a_task)
    add_step(steps, "add-decision", "text", proof={"help": where, **needed}, **subjects, **because, **for_a_task)
    add_step(steps, "change-fact", "version", "text", **subjects, **proof, **because, **for_a_task)
    add_step(steps, "retire-fact", "version", "why", **proof, **for_a_task, **{
        "replaced-by": {"help": "the ID of the fact or decision that holds instead"}})
    add_step(steps, "add-task", "title", **subjects, **for_a_task)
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


def subjects_in(arguments):
    """Only what was named, because without that a change keeps the subjects."""
    named = {}
    if arguments.about:
        named["about"] = ",".join(arguments.about)
    if arguments.new_subject:
        named["new_subjects"] = [name.strip() for names in arguments.new_subject for name in names.split(",")]
    return named


def links_to(chat, name, items):
    """Each with the version that this chat has read, so the home can tell when there is a newer one."""
    if not items:
        return {}
    seen = chat.seen() or {}
    versions = {**seen.get("old_rule", {}), **seen.get("rule", {}), **seen.get("fact", {})}
    named = {}
    for beginning in items:
        item = the_one(beginning, versions)
        if item is None:
            raise Refusal(f"this chat has not read {beginning}, so it cannot name it yet: read it first")
        named[item] = versions[item]
    return {name: named}


def claim_on(chat, task):
    claims = chat.claims()
    held = the_one(task, claims)
    if held is None:
        raise Refusal("this chat holds no claim on this task")
    return claims[held]


def own_claim(chat, claim):
    """One that this chat does not hold any more goes to the home as it is, which knows why it ended."""
    return the_one(claim, chat.claims().values()) or claim


def fields_for(chat, arguments):
    """The operation of this step and what its request says. The chat itself names the version that it replaces, the
    claim that it ends and the rules that a result follows, and it knows them only from an answer. So it replaces no
    text and no handoff that it has not been shown, and finishes nothing under a rule that it has not been shown."""
    step = arguments.step
    op, more = step.replace("-", "_"), {}
    if op in FOR_A_TASK and arguments.task:
        more["claim"] = claim_on(chat, arguments.task)
    if op in WITH_A_PROOF and arguments.proof is not None:
        more["proof"] = arguments.proof
    if op in ("add_fact", "add_decision", "change_fact"):
        more |= {"text": arguments.text, **subjects_in(arguments), **links_to(chat, "because", arguments.because)}
    if step in ("add-fact", "add-decision"):
        return op, more
    if step in ("change-fact", "retire-fact"):
        items = {version: item for item, version in (chat.seen() or {}).get("fact", {}).items()}
        version = the_one(arguments.version, items)
        if version is None:
            raise Refusal("this is not the version that this chat read last: read the text and name its version")
        if step == "retire-fact":
            replaced_by = arguments.replaced_by and [arguments.replaced_by]
            more |= {"reason": arguments.why, **links_to(chat, "replaced_by", replaced_by)}
        return op, {"item": items[version], "version": version, **more}
    if step == "add-task":
        return op, {"title": arguments.title, **subjects_in(arguments), **more}
    if step == "claim":
        return "claim", {"task": arguments.task}
    if step == "release":
        return "release", {"claim": own_claim(chat, arguments.claim), "handoff": arguments.handoff}
    return "finish", {"claim": own_claim(chat, arguments.claim), "result": arguments.result}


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
        if step == "read" and arguments.history:
            if len(arguments.ids) != 1 or arguments.all:
                raise Refusal("--history goes with the ID of one fact, decision or rule and nothing else")
            chat.history(arguments.ids[0])
        elif step == "read" and arguments.all:
            chat.read_all()
        elif step == "read":
            chat.read(arguments.ids)
        else:
            chat.search(arguments.text, arguments.all)
    elif words not in done:
        op, fields = fields_for(chat, arguments)
        if op in WITH_RULES:
            fields["rules"] = rules_in(seen)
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
