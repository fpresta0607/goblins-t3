"""The main database: its tables, and what each request does to them.

It knows no clock: the program that runs tells it how much time has passed.
"""

import contextlib
import hashlib
import json
import re
import secrets
import sqlite3

from chat import (ABOUT_ONE_RULE, EMPTY, FOLDER, FOR_A_TASK, FORM, LINK, MAX_REQUEST_BYTES, QUESTIONS, SHORT, Unreadable,
                  in_short, one_line, refused, rules_among, rules_id, several)
from files import Refusal, flush_drive, now
from search import MOST_CHARACTERS, MOST_WORDS, SCHEMA as SEARCH_SCHEMA, SIMILAR, Search, words_in

MEMBER, OWNER = "member", "owner"
CLAIM_SECONDS = 3600
# So much of the result of a finished task a search shows, and so much a `read`.
START_OF_RESULT, START_IN_READ = 500, 200
# So many tasks of each sort stand in a `read`, and behind them how many more there are.
MOST_IN_READ = 10
NO_HITS = ("no fact holds one of these words, and that does not mean that there is none: try the word that you expect"
           " in the fact, or give `read --all`")
# Before a new task so many open ones of other chats are shown, and so many again of those that the chat has seen.
MOST_TASKS, MOST_TASKS_AGAIN = 60, 5
# All rules together, as `read` prints them: every chat gets all of them each time, and a tool cuts a long answer.
MOST_FOR_RULES = 8000
# Why a second claim of the chat that has the task is refused.
HAS_TASK = "this chat has this task already"

# The number of the tables below and of those for the search. Whoever changes them raises it.
DATABASE_FORM = 2
SCHEMA = """
CREATE TABLE notes(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE keys(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects, person TEXT NOT NULL, machine TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('member', 'owner')), way TEXT NOT NULL CHECK(way='folder' OR way LIKE 'ssh:_%'),
    taken_back INTEGER NOT NULL DEFAULT 0);
CREATE TABLE requests(
    key TEXT NOT NULL REFERENCES keys, request TEXT NOT NULL, checksum TEXT NOT NULL, answer TEXT NOT NULL,
    evidence TEXT, PRIMARY KEY(key, request));
CREATE TABLE texts(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects, kind TEXT NOT NULL CHECK(kind IN ('fact', 'rule')),
    version TEXT NOT NULL REFERENCES versions DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE versions(
    id TEXT PRIMARY KEY, item TEXT NOT NULL REFERENCES texts, text TEXT NOT NULL, date TEXT NOT NULL, out_of_use TEXT,
    key TEXT NOT NULL REFERENCES keys, chat TEXT NOT NULL);
CREATE TABLE tasks(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects, title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', handoff TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL,
    issue TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', replaced_by TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX one_open_task_for_an_issue ON tasks(project, issue) WHERE state='open' AND issue!='';
CREATE TABLE claims(
    id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks, key TEXT NOT NULL REFERENCES keys,
    chat TEXT NOT NULL, used REAL NOT NULL DEFAULT 0, ended TEXT);
CREATE UNIQUE INDEX one_open_claim ON claims(task) WHERE ended IS NULL;
CREATE TABLE entries(
    project TEXT NOT NULL REFERENCES projects, number INTEGER NOT NULL, checksum TEXT NOT NULL, content TEXT NOT NULL,
    PRIMARY KEY(project, number));
"""

# What each request must contain beside its ID, the chat, the operation and what stands in EMPTY, and who may send it.
OPERATIONS = {
    "read": (MEMBER, {"ids"}),
    "read_all": (MEMBER, set()),
    "history": (MEMBER, {"item"}),
    "overview": (MEMBER, set()),
    "search": (MEMBER, {"text"}),
    "search_all": (MEMBER, {"text"}),
    "add_fact": (MEMBER, {"text", "rules"}),
    "change_fact": (MEMBER, {"item", "version", "text", "rules"}),
    "retire_fact": (MEMBER, {"item", "version", "reason", "rules"}),
    "add_task": (MEMBER, {"title", "rules"}),
    "drop_task": (MEMBER, {"task", "rules", "reason"}),
    "claim": (MEMBER, {"task", "rules"}),
    "renew": (MEMBER, {"claim"}),
    "release": (MEMBER, {"claim", "handoff"}),
    "finish": (MEMBER, {"claim", "result", "rules"}),
    "add_rule": (OWNER, {"text"}),
    "change_rule": (OWNER, {"item", "version", "text"}),
    "retire_rule": (OWNER, {"item", "version", "reason"}),
    "end_claim": (OWNER, {"claim"}),
}
# Every other value without an empty one to go by is a text.
KINDS = {"ids": list, "rules": list, "none_of_these": int}
TEXTS = {"text", "title", "result", "handoff", "reason"}
LINES = {"issue", "done_when"}
MOST_IN_A_LINE = 300
GITHUB_ISSUE = (r"(?:https?://)?(?:(?:www\.)?github\.com|api\.github\.com/repos)/([^/\s]+/[^/\s]+)/(?:issues|pulls?)/(\d+)"
                r"(?:[/?#].*)?")


class Newer(Exception):
    """A request of a form that this program does not know yet."""


class Refused(Exception):
    def __init__(self, reason, current=None, **more):
        super().__init__(reason)
        self.answer = {**refused(reason, current), **more}


def newest(name, tasks, show):
    return {name: [show(task) for task in tasks[:MOST_IN_READ]],
            **({f"more_{name}": len(tasks) - MOST_IN_READ} if len(tasks) > MOST_IN_READ else {})}


def new_id():
    return secrets.token_hex(16)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()


def has_ended(claim, key, request):
    """A chat that gave its task back while an older answer was still open would take it again otherwise."""
    how = claim["ended"]
    if (claim["key"], claim["chat"]) == (key["id"], request["chat"]):
        how = {"released": "this chat gave the task back itself",
               "finished": "this chat finished the task itself",
               "dropped": "this chat dropped the task itself"}.get(how, how)
    return f"this claim has ended: {how}"


def read_request(request_id, body):
    if len(body) > MAX_REQUEST_BYTES:
        raise Unreadable(f"it is longer than {MAX_REQUEST_BYTES:,} bytes")
    try:
        request = json.loads(body)
        content = canonical(request)
        content.encode()
    except (ValueError, RecursionError) as error:
        raise Unreadable("no valid JSON") from error
    if not isinstance(request, dict):
        raise Unreadable("no JSON object")
    form = request.get("form")
    if type(form) is not int or form < 1:
        raise Unreadable("the form is missing")
    if form > FORM:
        raise Newer
    if not all(isinstance(request.get(name), str) and request[name] for name in ("request", "chat", "op")):
        raise Unreadable("request, chat or op is missing")
    if request["request"] != request_id:
        raise Unreadable("the ID beside the request is another one")
    return request, content


def is_right_value(name, value, empty):
    if value is None:
        return name in empty and empty[name] is None
    kind = KINDS.get(name, str) if empty.get(name) is None else type(empty[name])
    return type(value) is kind and all(
        isinstance(part, str) for part in (value if kind is list else value.values() if kind is dict else ()))


def check_fields(request):
    """The role that this needs, and the request with what one of form 1 does not know."""
    op = request["op"]
    if op not in OPERATIONS:
        raise Refused("unknown operation")
    role, names = OPERATIONS[op]
    if op in ("overview", "finish") and request["form"] == 1:
        # Only a command from before the update asks so. It does not know the shape of the overview, and so it would
        # finish without having looked whether its facts still hold.
        raise Refused("Goblins was updated while this command waited, so give it again")
    if "claim" in request and op in FOR_A_TASK:
        names = names | {"claim"}
    empty = EMPTY.get(op, {})
    if set(request) != names | {"form", "request", "chat", "op"} | (empty.keys() if request["form"] > 1 else set()):
        raise Refused("wrong fields for this operation")
    request = {**empty, **request}
    for name in sorted(names | empty.keys()):
        value = request[name]
        if not is_right_value(name, value, empty):
            raise Refused(f"wrong value for {name}")
        if name in TEXTS and op not in QUESTIONS and not value.strip() or name in LINES and value and not value.strip():
            raise Refused(f"the {name} is empty")
        if name in LINES and (len(value) > MOST_IN_A_LINE or value.splitlines() not in ([], [value])):
            raise Refused(f"the {name} is one line of at most {MOST_IN_A_LINE} characters")
    return role, request


def check_settings(connection):
    journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
    synchronous = connection.execute("PRAGMA synchronous").fetchone()[0]
    is_full = connection.execute("PRAGMA fullfsync").fetchone()[0]
    if journal != "wal" or synchronous != 2 or is_full != 1:
        raise RuntimeError(f"SQLite must run with WAL, synchronous FULL and fullfsync, but has {journal}, "
                           f"{synchronous} and {is_full}")


def open_to_write(path):
    """What is written through this is really stored when SQLite says so. On a Mac that needs the second setting, and
    elsewhere it changes nothing."""
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA fullfsync=ON")
    except BaseException:
        connection.close()
        raise
    return connection


def look_into(path):
    """Opened only for reading, so a database that this program must not touch stays as it is."""
    address = path.resolve().as_uri()
    if not address.startswith("file:///"):
        # On a network path the name of the server stands here, and SQLite takes it only as a part of the path.
        address = address.replace("file://", "file:////", 1)
    connection = sqlite3.connect(f"{address}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def check_form(path):
    with contextlib.closing(look_into(path)) as database:
        form = database.execute("PRAGMA user_version").fetchone()[0]
    if form != DATABASE_FORM:
        raise Refusal(f"{path} has the format {form}, and this program knows only the format {DATABASE_FORM}")


def is_empty(path):
    """A kill in the middle of the first start leaves a file without tables, and that is no database yet."""
    if not path.exists():
        return True
    with contextlib.closing(look_into(path)) as database:
        return database.execute("SELECT 1 FROM sqlite_master").fetchone() is None


def check_search():
    """Before anything is written: not every SQLite has the search for words."""
    with contextlib.closing(sqlite3.connect(":memory:")) as database:
        try:
            database.executescript(SEARCH_SCHEMA)
        except sqlite3.OperationalError as error:
            raise Refusal(f"the SQLite of this Python cannot search for words, so take another one: {error}") from error


def connect(path):
    if "onedrive" in str(path).lower():
        raise Refusal("the main database must not lie in a OneDrive folder")
    connection = open_to_write(path)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        check_settings(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def create(path, home, installation):
    """The tables, their number and whose they are come together or not at all."""
    with contextlib.closing(connect(path)) as connection:
        connection.executescript(
            f"BEGIN;{SCHEMA}{SEARCH_SCHEMA}"
            f"INSERT INTO notes VALUES('home', '{home}'), ('installation', '{installation}'), ('restored', '');"
            f"PRAGMA user_version={DATABASE_FORM};COMMIT;")


class Store:
    def __init__(self, path, claim_seconds=None):
        check_form(path)
        self.connection = connect(path)
        self.flushed = path.with_name("flushed")
        self.requests_seen = 0
        self.claim_seconds = CLAIM_SECONDS if claim_seconds is None else claim_seconds
        self.search = Search(self.connection)

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _all(self, sql, *values):
        return self.connection.execute(sql, values).fetchall()

    def _one(self, sql, *values):
        return self.connection.execute(sql, values).fetchone()

    def _run(self, sql, *values):
        self.connection.execute(sql, values)

    def _transaction(self, work):
        self._run("BEGIN IMMEDIATE")
        try:
            result = work()
            self._run("COMMIT")
        except BaseException:
            if self.connection.in_transaction:
                self._run("ROLLBACK")
            raise
        return result

    # Entries and context

    def last_entry(self, project):
        row = self._one(
            "SELECT number, checksum FROM entries WHERE project=? ORDER BY number DESC LIMIT 1", project)
        return (row["number"], row["checksum"]) if row else (0, checksum(project))

    def checksums(self):
        """Of every entry of all projects."""
        return {row["checksum"] for row in self._all("SELECT checksum FROM entries")}

    def _add_entry(self, project, what, fields, /, **details):
        number, previous = self.last_entry(project)
        content = canonical({"id": new_id(), "at": now(), "what": what, "fields": fields, **details})
        self._run("INSERT INTO entries VALUES(?,?,?,?)", project, number + 1, checksum(previous + content), content)
        return number + 1

    def _text_field(self, item):
        """A tool may cut a long answer, so the reason why it is out of use stands before the text."""
        row = dict(self._one(
            "SELECT t.id, t.kind, t.version, v.out_of_use, v.text, v.date"
            " FROM texts t JOIN versions v ON v.id=t.version WHERE t.id=?", item))
        if row["out_of_use"] is None:
            del row["out_of_use"]
        return {f"{row['kind']}:{item}": row}

    def _task_field(self, task):
        row = dict(self._one("SELECT id, title, state, issue, done_when, replaced_by, handoff, result, date"
                             " FROM tasks WHERE id=?", task))
        for name in ("issue", "done_when", "replaced_by"):
            if not row[name]:
                del row[name]
        claim = self._one(
            "SELECT c.id, c.chat, k.person, k.machine FROM claims c JOIN keys k ON k.id=c.key"
            " WHERE c.task=? AND c.ended IS NULL", task)
        return {f"task:{task}": {**row, "claim": dict(claim) if claim else None}}

    def _in_use(self, project, kind):
        fields = {}
        for row in self._all("SELECT t.id FROM texts t JOIN versions v ON v.id=t.version"
                             " WHERE t.project=? AND t.kind=? AND v.out_of_use IS NULL", project, kind):
            fields |= self._text_field(row["id"])
        return fields

    def fields(self, project):
        """Everything but what is out of use, and the rules first."""
        fields = self._in_use(project, "rule")
        fields["project"] = {"name": self._one("SELECT name FROM projects WHERE id=?", project)["name"]}
        fields |= self._in_use(project, "fact")
        for row in self._all("SELECT id FROM tasks WHERE project=?", project):
            fields |= self._task_field(row["id"])
        return fields

    def _last(self, project):
        """The number of the last entry and its time."""
        number, _ = self.last_entry(project)
        row = self._one("SELECT content FROM entries WHERE project=? AND number=?", project, number)
        return {"number": number, "time": json.loads(row["content"])["at"]}

    # Setting up, only by hand on this PC

    def add_project(self, name, person, machine):
        project, owner, member = new_id(), new_id(), new_id()

        def work():
            self._run("INSERT INTO projects VALUES(?,?)", project, name)
            for key, role in ((owner, OWNER), (member, MEMBER)):
                self._run("INSERT INTO keys(id, project, person, machine, role, way) VALUES(?,?,?,?,?,?)",
                          key, project, person, machine, role, FOLDER)
            self._add_entry(project, "add_project", {"project": {"name": name}}, keys=[owner, member])

        self._transaction(work)
        return {"project": project, OWNER: owner, MEMBER: member}

    def open_keys(self, way=None):
        """Of one way or of all, each with the name of its project."""
        return [dict(row) for row in self._all(
            "SELECT k.*, p.name FROM keys k JOIN projects p ON p.id=k.project"
            " WHERE k.way=coalesce(?, k.way) AND NOT k.taken_back ORDER BY k.rowid", way)]

    def projects(self):
        return [dict(row) for row in self._all("SELECT * FROM projects ORDER BY rowid")]

    # One request, whatever way it came

    def handle(self, key_id, way, request_id, body):
        self.requests_seen += 1
        key = self._one("SELECT * FROM keys WHERE id=? AND way=? AND NOT taken_back", key_id, way)
        if key is None:
            return refused("this key is not valid or was taken back")
        try:
            request, content = read_request(request_id, body)
        except Newer:
            return {"state": "unknown", "reason": "the home of this project needs a newer program for this request"}
        content_checksum = checksum(content)
        earlier = self._one("SELECT * FROM requests WHERE key=? AND request=?", key_id, request_id)
        if earlier:
            if earlier["checksum"] != content_checksum:
                return refused("this request ID was used before with other content")
            flush_drive(self.flushed)
            return self._answer_again(key, request, json.loads(earlier["answer"]))
        if request["op"] in QUESTIONS:
            try:
                return self._operate(key, request)
            except Refused as refusal:
                return refusal.answer

        def work():
            evidence = None
            try:
                answer = self._operate(key, request)
            except Refused as refusal:
                answer = refusal.answer
                if "claim" in request and request["op"] not in ("renew", "end_claim"):
                    evidence = content
            self._run("INSERT INTO requests VALUES(?,?,?,?,?)",
                      key_id, request_id, content_checksum, canonical(answer), evidence)
            return self._with_text(answer)

        answer = self._transaction(work)
        flush_drive(self.flushed)
        return answer

    def _with_text(self, answer):
        """A saved answer shows what it is about as it stands now. The first one shows the text as it was saved, because
        a shell can change it on the way, and only the chat can see that."""
        shown = dict(answer)
        if answer["state"] == "saved":
            shown["current"] = self._task_field(answer["task"]) if "task" in answer else self._text_field(answer["item"])
        # A tool may cut a long answer. So the own text comes before others, and the handoff before the ID of the claim.
        if "similar" in shown:
            similar = self._ended_task if "task" in answer else self._similar_fact
            shown["similar"] = [similar(item) for item in shown.pop("similar")]
        if "open_tasks" in shown:
            tasks = [task for item in shown["open_tasks"] for task in self._task_field(item).values()]
            shown["open_tasks"] = [self._task_to_compare(task) for task in tasks if task["state"] == "open"]
        if "claim" in shown:
            shown["claim"] = shown.pop("claim")
        return shown

    def _similar_fact(self, item):
        """The text of one out of use may be what nobody should see any more, for example a password. So it stays out,
        and without its version this does not count as read."""
        fact, = self._text_field(item).values()
        return {name: fact[name] for name in ("id", "out_of_use", "date")} if "out_of_use" in fact else fact

    @staticmethod
    def _holder(claim):
        return claim and {name: claim[name] for name in ("chat", "person", "machine")}

    def _task_to_compare(self, task):
        return {**{name: task[name] for name in ("id", "title", "done_when") if name in task},
                **({"holder": self._holder(task["claim"])} if task["claim"] else {})}

    def _answer_again(self, key, request, answer):
        """The saved answer, and "current" is what is now. But a saved claim, a saved renewal and HAS_TASK also say that
        this chat has the task, and that is over when the claim they show has ended."""
        op, is_saved = request["op"], answer["state"] == "saved"
        if op in ("claim", "renew") and (is_saved or answer["reason"] == HAS_TASK):
            claim = answer["claim"] if is_saved else next(iter(answer["current"].values()))["claim"]["id"]
            claim = self._one("SELECT * FROM claims WHERE id=?", claim)
            if claim["ended"]:
                return refused(has_ended(claim, key, request), self._task_field(claim["task"]))
        if is_saved:
            return self._with_text(answer)
        shown = [name.split(":") for name in answer["current"]]
        answer["current"] = {}
        for kind, item in shown:
            answer["current"] |= self._task_field(item) if kind == "task" else self._text_field(item)
        if any(kind == "rule" for kind, _ in shown) and op not in ABOUT_ONE_RULE:
            answer["current"] |= self._in_use(key["project"], "rule")
        return self._with_text(answer)

    def _operate(self, key, request):
        """Every operation checks everything first and raises Refused before it writes anything."""
        role, request = check_fields(request)
        if role == OWNER and key["role"] != OWNER:
            raise Refused("only the project's owner may do this")
        # Work for a task needs its claim like a finish does, and its time starts again.
        claim = self._check_claim(key, request) if "claim" in request and request["op"] in FOR_A_TASK else None
        answer = getattr(self, "_do_" + request["op"])(key, request)
        if claim:
            self._run("UPDATE claims SET used=0 WHERE id=?", claim["id"])
        return answer

    def _save(self, key, request, fields, /, **details):
        number = self._add_entry(key["project"], request["op"], fields, key=key["id"], chat=request["chat"],
                                 request=request["request"], **details)
        return {"state": "saved", "number": number, **details}

    # Finding and checking by ID

    def _new_id(self, table):
        """No other one there begins alike, so a short ID that is out of date never means something else by now."""
        new = new_id()
        while self._one(f"SELECT 1 FROM {table} WHERE id>=? AND id<?||'g'", new[:SHORT], new[:SHORT]):
            new = new_id()
        return new

    def _those_with(self, table, project, beginning):
        """The whole IDs that begin like this. Each has only digits and letters up to f."""
        if len(beginning) < SHORT:
            return []
        return [row["id"] for row in self._all(
            f"SELECT id FROM {table} WHERE id>=? AND id<?||'g' AND project=? ORDER BY id", beginning, beginning, project)]

    def _the_one(self, table, project, beginning):
        found = self._those_with(table, project, beginning)
        if len(found) > 1:
            raise Refused(several(beginning, found))
        return found[0] if found else None

    def _claim_of(self, project, beginning):
        claims = "(SELECT c.id, t.project FROM claims c JOIN tasks t ON t.id=c.task)"
        return self._one("SELECT * FROM claims WHERE id=?", self._the_one(claims, project, beginning))

    def _check_text(self, project, kind, item, version):
        if self._one("SELECT 1 FROM texts WHERE id=? AND project=? AND kind=?", item, project, kind) is None:
            raise Refused(f"this {kind} does not exist in this project")
        field = self._text_field(item)
        text, = field.values()
        if text["version"] != version:
            raise Refused(f"this {kind} was changed since you read it", field)
        return text

    def _check_is_new(self, project, text, item=None, similar=()):
        """Of the same text in two places only one would be corrected later. The similar ones are shown here too, because
        this may be the same command again after an answer that got lost, and then the chat has not seen them."""
        for other in self.search.that_read_like(project, text):
            if other != item:
                others = [one for one in similar if one != other]
                raise Refused("this fact is there already", self._text_field(other), **({"similar": others} if others else {}))

    @staticmethod
    def _check_issue(issue):
        """The one way in which it is saved."""
        issue = issue.strip().lower()
        if re.fullmatch(r"#?\s*\d+", issue):
            raise Refused("a project can have several repositories, so name the issue as owner/repo#41 or with its address")
        of_github = re.fullmatch(GITHUB_ISSUE, issue) or re.fullmatch(r"([^/\s]+/[^/\s]+)#(\d+)", issue)
        return f"{of_github[1]}#{int(of_github[2])}" if of_github else issue

    def _check_open_task(self, project, task):
        row = self._one("SELECT * FROM tasks WHERE id=?", self._the_one("tasks", project, task))
        if row is None:
            raise Refused("this task does not exist in this project")
        if row["state"] != "open":
            raise Refused(f"this task {'was dropped' if row['state'] == 'dropped' else 'is finished'}", self._task_field(row["id"]))
        return row

    def _check_rules(self, project, rules):
        current = self._in_use(project, "rule")
        if sorted(rules) != sorted(rule["version"] for rule in current.values()):
            raise Refused("the rules changed since you read them", current)

    def _check_claim(self, key, request):
        claim = self._claim_of(key["project"], request["claim"])
        if claim is None:
            raise Refused("this claim does not exist in this project")
        if claim["ended"] is not None:
            raise Refused(has_ended(claim, key, request), self._task_field(claim["task"]))
        if claim["key"] != key["id"] or claim["chat"] != request["chat"]:
            raise Refused("this claim belongs to another chat", self._task_field(claim["task"]))
        return claim

    # Reading

    def _do_read(self, key, request):
        fields, missing = {}, []
        for beginning in request["ids"]:
            found = {}
            for table, field in (("texts", self._text_field), ("tasks", self._task_field)):
                for item in self._those_with(table, key["project"], beginning):
                    found |= field(item)
            fields |= found
            if not found:
                missing.append(beginning)
        return {"state": "read", **({"not_found": missing} if missing else {}), "fields": fields,
                **self._last(key["project"])}

    def _do_read_all(self, key, request):
        return {"state": "read", "fields": self.fields(key["project"]), **self._last(key["project"])}

    def _do_history(self, key, request):
        """Every version of one fact or rule, the oldest first. Nothing else says who wrote it."""
        project = key["project"]
        item = self._the_one("texts", project, request["item"])
        if item is None:
            raise Refused("no fact and no rule of this project has this ID")
        current, = self._text_field(item).values()
        versions = []
        for row in self._all("SELECT v.id, v.out_of_use, v.text, v.date, v.chat, k.person, k.machine FROM versions v"
                             " JOIN keys k ON k.id=v.key WHERE v.item=? ORDER BY v.rowid", item):
            versions.append({
                "id": item, "kind": current["kind"], "version": row["id"],
                **({} if row["id"] == current["version"] else {"outdated": True}),
                **({} if row["out_of_use"] is None else {"out_of_use": row["out_of_use"]}),
                "text": row["text"], "date": row["date"],
                "written_by": {name: row[name] for name in ("chat", "person", "machine")}})
        return {"state": "read", "history": versions, **self._last(project)}

    def _do_overview(self, key, request):
        """What a chat needs at its start, or what is new since the entry that it names. After a restore it is a start
        again, also when that entry is still there: no entry says what is undone by it. A tool may cut a long answer, so
        the rules stand right behind their ID and before everything else."""
        project = key["project"]
        number, last_checksum = self.last_entry(project)
        own, others = self._open_tasks(key, request["chat"])
        restored = self.note("restored")
        end = {"checksum": restored + last_checksum, **self._last(project)}
        if request["all_tasks"]:
            return {"state": "read", **({"own_tasks": own} if own else {}),
                    "open_tasks": [self._task_in_list(task) for task in others], "none_of_these": number, **end}
        since = self._one("SELECT content FROM entries WHERE project=? AND number=? AND ?||checksum=?",
                          project, request["since"], restored, request["checksum"])
        if since is None:
            tasks = newest("open_tasks", others, self._task_in_list)
            if len(others) <= MOST_IN_READ:
                tasks["none_of_these"] = number
        else:
            tasks = {"since": json.loads(since["content"])["at"]}
            touched, ended = self._touched_by_others(key, request)
            open_ones = set(others)
            changed = [task for task in touched if task in open_ones]
            if changed:
                tasks |= newest("changed_tasks", changed, self._task_in_list)
            if ended:
                tasks |= newest("results", ended, lambda task: self._ended_task(task, START_IN_READ))
        rules = list(self._in_use(project, "rule").values())
        rules_now = rules_id(rules_among(rules))
        changed_facts, gone_facts = self._other_versions(project, request["known"])
        facts = self._one("SELECT count(*) AS count FROM texts t JOIN versions v ON v.id=t.version"
                          " WHERE t.project=? AND t.kind='fact' AND v.out_of_use IS NULL", project)["count"]
        done = self._one("SELECT count(*) AS count FROM tasks WHERE project=? AND state='done'", project)["count"]
        has_rules = since is not None and request["rules_id"] == rules_now
        return {"state": "read", "rules": rules_now, **({} if has_rules else {"rule_texts": rules}),
                **({"changed_facts": changed_facts} if changed_facts else {}),
                **({"gone_facts": gone_facts} if gone_facts else {}), **({"own_tasks": own} if own else {}), **tasks,
                "facts": facts, "finished_tasks": done, **end}

    def _open_tasks(self, key, chat):
        """Those of this chat whole, each with its claim and the handoff that its release replaces, and the IDs of those
        of all others. The newest come first."""
        own, others = [], []
        for row in self._all("SELECT t.id, c.key, c.chat FROM tasks t LEFT JOIN claims c ON c.task=t.id AND c.ended IS NULL"
                             " WHERE t.project=? AND t.state='open' ORDER BY t.date DESC, t.rowid DESC", key["project"]):
            if (row["key"], row["chat"]) == (key["id"], chat):
                own += self._task_field(row["id"]).values()
            else:
                others.append(row["id"])
        return own, others

    def _task_in_list(self, task):
        """What another chat sees of it: never the claim, and that a handoff waits, but not which."""
        field, = self._task_field(task).values()
        return {**{name: field[name] for name in ("id", "title", "issue", "date") if name in field},
                "holder": self._holder(field["claim"]), "handoff_waits": field["claim"] is None and field["handoff"] != ""}

    def _touched_by_others(self, key, request):
        """The IDs of all tasks that an entry of somebody else is about since the one that this chat names, and of those
        that it finished or dropped, the newest first."""
        touched, ended = {}, []
        for row in self._all("SELECT content FROM entries WHERE project=? AND number>? ORDER BY number DESC",
                             key["project"], request["since"]):
            entry = json.loads(row["content"])
            if (entry.get("key"), entry.get("chat")) != (key["id"], request["chat"]):
                tasks = [name.removeprefix("task:") for name in entry["fields"] if name.startswith("task:")]
                touched |= dict.fromkeys(tasks)
                if entry["what"] in ("finish", "drop_task"):
                    ended += tasks
        return touched, ended

    def _other_versions(self, project, known):
        """Of these facts the ones that have another version now, also one out of use, and the IDs that are gone."""
        changed, gone = [], []
        for item, version in known.items():
            row = self._one("SELECT version FROM texts WHERE id=? AND project=? AND kind='fact'", item, project)
            if row is None:
                gone.append(item)
            elif row["version"] != version:
                changed += self._text_field(item).values()
        return changed, gone

    def _do_search(self, key, request, is_all=False):
        project, question = key["project"], request["text"]
        if self.search.is_too_long(question):
            raise Refused(f"a question has at most {MOST_CHARACTERS} characters and {MOST_WORDS} words")
        found, more_facts, note = self.search.find(project, question, is_all)
        tasks, more_tasks = self.search.finished_tasks(project, question, is_all)
        hits = [{**fact, "found": way} for item, way in found for fact in self._text_field(item).values()]
        if not hits:
            note = ". ".join(filter(None, (note, NO_HITS)))
        return {"state": "read", "number": self.last_entry(project)[0], **({"note": note} if note else {}),
                "hits": hits, **({"more_facts": more_facts} if more_facts else {}),
                **({"finished_tasks": [self._ended_task(task) for task in tasks]} if tasks else {}),
                **({"more_finished_tasks": more_tasks} if more_tasks else {})}

    def _do_search_all(self, key, request):
        return self._do_search(key, request, is_all=True)

    def _ended_task(self, task, most=START_OF_RESULT):
        """A long result is cut, and says so. That of a dropped one is its reason."""
        field, = self._task_field(task).values()
        shown = {name: field[name] for name in ("id", "title", "state", "date", "replaced_by", "result") if name in field}
        length = len(shown["result"])
        if length > most:
            shown |= {"result": shown["result"][:most],
                      "cut": f"the result has {length} characters, and `read` with this ID shows all of them"}
        return shown

    # Facts and rules

    def _add_text(self, key, request, kind):
        item = self._new_id("texts")
        self._run("INSERT INTO texts VALUES(?,?,?,'')", item, key["project"], kind)
        return self._save_version(key, request, item, request["text"])

    def _save_version(self, key, request, item, text, out_of_use=None):
        version = self._new_id("versions")
        self._run("INSERT INTO versions VALUES(?,?,?,?,?,?,?)",
                  version, item, text, now(), out_of_use, key["id"], request["chat"])
        self._run("UPDATE texts SET version=? WHERE id=?", version, item)
        return self._save(key, request, self._text_field(item), item=item, version=version)

    def _retire(self, key, request, text):
        """The text stays as it was and gets a new version with the reason, so nothing is ever taken away."""
        if "out_of_use" in text:
            raise Refused(f"this {text['kind']} is out of use already", self._text_field(text["id"]))
        return self._save_version(key, request, text["id"], text["text"], request["reason"])

    def _do_add_fact(self, key, request):
        self._check_rules(key["project"], request["rules"])
        similar = self.search.similar(key["project"], request["text"])
        self._check_is_new(key["project"], request["text"], similar=similar)
        answer = self._add_text(key, request, "fact")
        self.search.add(key["project"], answer["item"], request["text"])
        return {**answer, "similar": similar} if similar else answer

    def _do_change_fact(self, key, request):
        """That of a fact out of use brings it back."""
        fact = self._check_text(key["project"], "fact", request["item"], request["version"])
        self._check_rules(key["project"], request["rules"])
        self._check_is_new(key["project"], request["text"], fact["id"])
        self.search.remove(fact["id"])
        self.search.add(key["project"], fact["id"], request["text"])
        return self._save_version(key, request, fact["id"], request["text"])

    def _do_retire_fact(self, key, request):
        fact = self._check_text(key["project"], "fact", request["item"], request["version"])
        self._check_rules(key["project"], request["rules"])
        answer = self._retire(key, request, fact)
        self.search.remove(fact["id"])
        self.search.set_aside(key["project"], fact["id"], "fact", fact["text"])
        return answer

    def _check_room(self, project, item, text):
        """Whether this text of this rule fits in with the others."""
        rules = self._in_use(project, "rule")
        rules[f"rule:{item}"] = {"id": item, "kind": "rule", "version": new_id(), "text": text, "date": now()}
        length = len(one_line(in_short(list(rules.values()), "", False)))
        if length > MOST_FOR_RULES:
            raise Refused(f"all rules together would have {length:,} characters as `read` prints them, and at most"
                          f" {MOST_FOR_RULES:,} fit: shorten one, or take one out of use")

    def _do_add_rule(self, key, request):
        self._check_room(key["project"], new_id(), request["text"])
        return self._add_text(key, request, "rule")

    def _do_change_rule(self, key, request):
        rule = self._check_text(key["project"], "rule", request["item"], request["version"])
        if "out_of_use" in rule:
            raise Refused("this rule is out of use, so add it again instead", self._text_field(rule["id"]))
        self._check_room(key["project"], rule["id"], request["text"])
        return self._save_version(key, request, rule["id"], request["text"])

    def _do_retire_rule(self, key, request):
        rule = self._check_text(key["project"], "rule", request["item"], request["version"])
        return self._retire(key, request, rule)

    # Tasks and claims

    def _check_looked_through(self, key, request):
        """Nobody writes a task down without having looked through the open ones of the other chats. This is the transaction
        that saves, so one that was added meanwhile is seen too. A request of form 1 cannot say that it has looked."""
        project, given = key["project"], request["none_of_these"]
        number, _ = self.last_entry(project)
        until = request["shown_until"] if given is None else given
        if until > number:
            # It is from before a backup was brought back, and says nothing about what came after that.
            until = 0
        added = self._tasks_of_others(key, request)
        unseen = [task for task, entry in added.items() if entry > until]
        if request["form"] == 1 or not added or given is not None and not unseen:
            return
        words, in_common = set(words_in(f"{request['title']}\n{request['done_when']}")), {}
        for row in self._all("SELECT id, title, done_when FROM tasks WHERE project=? AND state='open'", project):
            in_common[row["id"]] = len(words.intersection(words_in(f"{row['title']}\n{row['done_when']}")))
        order = sorted(added, key=lambda task: (-in_common[task], -added[task]))
        shown = [task for task in order if task in unseen][:MOST_TASKS]
        again = [task for task in order if task not in unseen and in_common[task]] if given is None else []
        more = len(unseen) - len(shown)
        if more:
            # The number would say that the chat has looked at these too.
            rest = {"more_open_tasks": more}
            way_on = f"Not shown here: {more} more. `read --tasks` shows all of them, with the number for --none-of-these"
        else:
            rest = {"none_of_these": number}
            way_on = f"If none of them is yours, give the same command again with --none-of-these {number}"
        raise Refused(
            "first look through the open tasks of the other chats. Under `open_tasks` stand those that this chat has not"
            f" looked through yet, and the ones most like yours. If yours is among them, claim that one. {way_on}",
            open_tasks=[task for task in order if task in shown or task in again[:MOST_TASKS_AGAIN]], **rest)

    def _tasks_of_others(self, key, request):
        """The open tasks that this chat has not added and does not hold, each with the number of its first entry."""
        project, chat = key["project"], request["chat"]
        is_open = {row["id"] for row in self._all(
            "SELECT id FROM tasks WHERE project=? AND state='open' AND id NOT IN"
            " (SELECT task FROM claims WHERE ended IS NULL AND key=? AND chat=?)", project, key["id"], chat)}
        # In a text the quotes would have a backslash.
        entries = [(row["number"], json.loads(row["content"])) for row in self._all(
            "SELECT number, content FROM entries WHERE project=? AND instr(content, ?)", project, '"what":"add_task"')]
        return {entry["task"]: number for number, entry in entries
                if entry["task"] in is_open and (entry["key"], entry["chat"]) != (key["id"], chat)}

    def _tasks_like(self, project, title, issue):
        """Those that have ended, because each open one was shown before."""
        same_issue = [row["id"] for row in self._all(
            "SELECT id FROM tasks WHERE project=? AND issue=? AND issue!='' AND state!='open' ORDER BY date DESC, rowid DESC",
            project, issue)]
        return list(dict.fromkeys([*same_issue, *self.search.similar_tasks(project, title)]))[:SIMILAR]

    def _do_add_task(self, key, request):
        project, title, done_when = key["project"], request["title"], request["done_when"]
        self._check_rules(project, request["rules"])
        issue = self._check_issue(request["issue"])
        same = self._one("SELECT id FROM tasks WHERE project=? AND issue=? AND issue!='' AND state='open'", project, issue)
        if same:
            raise Refused("this issue has an open task already", self._task_field(same["id"]))
        self._check_looked_through(key, request)
        similar = self._tasks_like(project, title, issue)
        task = self._new_id("tasks")
        self._run("INSERT INTO tasks(id, project, title, date, issue, done_when) VALUES(?,?,?,?,?,?)",
                  task, project, title, now(), issue, done_when)
        answer = self._save(key, request, self._task_field(task), task=task)
        return {**answer, "similar": similar} if similar else answer

    def _do_drop_task(self, key, request):
        """Its reason stands where a finished one has its result."""
        project, other = key["project"], ""
        self._check_rules(project, request["rules"])
        task = self._check_open_task(project, request["task"])
        holder = self._one("SELECT * FROM claims WHERE task=? AND ended IS NULL", task["id"])
        if holder and (holder["key"], holder["chat"]) != (key["id"], request["chat"]):
            raise Refused("this task is taken", self._task_field(task["id"]))
        if request["replaced_by"]:
            other = self._the_one("tasks", project, request["replaced_by"])
            if other is None:
                raise Refused("the task that should replace it does not exist in this project")
            if other == task["id"]:
                raise Refused("a task cannot replace itself")
            if self._one("SELECT state FROM tasks WHERE id=?", other)["state"] == "dropped":
                raise Refused("the task that should replace it was dropped itself", self._task_field(other))
        if holder:
            self._run("UPDATE claims SET ended='dropped' WHERE id=?", holder["id"])
        self._run("UPDATE tasks SET state='dropped', result=?, replaced_by=?, date=? WHERE id=?",
                  request["reason"], other, now(), task["id"])
        self.search.set_aside(project, task["id"], "dropped", f"{task['title']}\n{request['reason']}")
        return self._save(key, request, self._task_field(task["id"]), task=task["id"])

    def _do_claim(self, key, request):
        self._check_rules(key["project"], request["rules"])
        task = self._check_open_task(key["project"], request["task"])
        holder = self._one("SELECT key, chat FROM claims WHERE task=? AND ended IS NULL", task["id"])
        if holder:
            is_own = (holder["key"], holder["chat"]) == (key["id"], request["chat"])
            raise Refused(HAS_TASK if is_own else "this task is taken", self._task_field(task["id"]))
        claim = self._new_id("claims")
        self._run("INSERT INTO claims(id, task, key, chat) VALUES(?,?,?,?)",
                  claim, task["id"], key["id"], request["chat"])
        return self._save(key, request, self._task_field(task["id"]), claim=claim, task=task["id"])

    def _do_renew(self, key, request):
        claim = self._check_claim(key, request)
        self._run("UPDATE claims SET used=0 WHERE id=?", claim["id"])
        return self._save(key, request, {}, claim=claim["id"], task=claim["task"])

    def _do_release(self, key, request):
        claim = self._check_claim(key, request)
        self._run("UPDATE claims SET ended='released' WHERE id=?", claim["id"])
        self._run("UPDATE tasks SET handoff=?, date=? WHERE id=?", request["handoff"], now(), claim["task"])
        return self._save(key, request, self._task_field(claim["task"]), claim=claim["id"], task=claim["task"])

    def _do_finish(self, key, request):
        self._check_rules(key["project"], request["rules"])
        claim = self._check_claim(key, request)
        self._run("UPDATE claims SET ended='finished' WHERE id=?", claim["id"])
        self._run("UPDATE tasks SET state='done', result=?, date=? WHERE id=?", request["result"], now(), claim["task"])
        task = self._task_field(claim["task"])
        title = task[f"task:{claim['task']}"]["title"]
        self.search.set_aside(key["project"], claim["task"], "task", f"{title}\n{request['result']}")
        return self._save(key, request, task, claim=claim["id"], task=claim["task"])

    def _end_claims(self, claims, reason):
        for claim in claims:
            self._run("UPDATE claims SET ended=? WHERE id=?", reason, claim["id"])
            project = self._one("SELECT project FROM tasks WHERE id=?", claim["task"])["project"]
            self._add_entry(project, "claim_ended", self._task_field(claim["task"]), claim=claim["id"], reason=reason)

    def _do_end_claim(self, key, request):
        claim = self._claim_of(key["project"], request["claim"])
        if claim is None or claim["ended"] is not None:
            raise Refused("there is no such open claim in this project")
        self._run("UPDATE claims SET ended='by hand' WHERE id=?", claim["id"])
        return self._save(key, request, self._task_field(claim["task"]), claim=claim["id"], task=claim["task"])

    def has_open_claims(self, way):
        return self._one("SELECT 1 FROM claims c JOIN keys k ON k.id=c.key WHERE c.ended IS NULL AND k.way=?",
                         way) is not None

    def add_time(self, way, seconds):
        """Add the time of one complete round of this way, and end every claim whose time has run out."""
        if not self.has_open_claims(way):
            return

        def work():
            self._run("UPDATE claims SET used=used+? WHERE ended IS NULL AND key IN (SELECT id FROM keys WHERE way=?)",
                      seconds, way)
            self._end_claims(
                self._all("SELECT * FROM claims WHERE ended IS NULL AND used>=?", self.claim_seconds), "time")

        self._transaction(work)

    # Keys

    def _can_take(self, project, machine, key):
        """Whether this key of the settings can hold here. One that was taken back never comes back."""
        known = self._one("SELECT project, way FROM keys WHERE id=? AND NOT taken_back", key)
        if known is None and self.has_key(key):
            return False
        row = self._one("SELECT id FROM projects WHERE name=?", project)
        return row is not None and (known is None or tuple(known) == (row["id"], LINK + machine["id"]))

    def not_here(self, machines):
        """What stands in the settings and cannot hold here, as pairs of machine and project."""
        return [(name, project) for name, machine in machines.items() for project, key in machine["keys"].items()
                if not self._can_take(project, machine, key)]

    def follow(self, machines):
        """The settings say which keys the second machines have, and the database follows them, in both directions."""
        named = {key: (project, name, LINK + machine["id"]) for name, machine in machines.items()
                 for project, key in machine["keys"].items()}

        def work():
            there = {key["id"] for key in self.open_keys() if key["way"] != FOLDER}
            for key in there - set(named):
                project = self._one("SELECT project FROM keys WHERE id=?", key)["project"]
                self._run("UPDATE keys SET taken_back=1 WHERE id=?", key)
                self._end_claims(self._all("SELECT * FROM claims WHERE key=? AND ended IS NULL", key), "key taken back")
                self._add_entry(project, "take_back_key", {}, key=key)
            for key, (project, name, way) in named.items():
                if key not in there:
                    project, person = self._one(
                        "SELECT p.id, k.person FROM projects p JOIN keys k ON k.project=p.id AND k.role='owner'"
                        " WHERE p.name=?", project)
                    self._run("INSERT INTO keys(id, project, person, machine, role, way) VALUES(?,?,?,?,?,?)",
                              key, project, person, name, MEMBER, way)
                    self._add_entry(project, "add_key", {}, key=key)

        if named.keys() != {key["id"] for key in self.open_keys() if key["way"] != FOLDER}:
            self._transaction(work)

    def machines(self):
        """What the settings say when they are made from this database, as after a move."""
        machines = {}
        for key in self.open_keys():
            if key["way"] != FOLDER:
                machine = machines.setdefault(key["machine"], {
                    "id": key["way"].removeprefix(LINK), "ssh": None, "keys": {}})
                machine["keys"][key["name"]] = key["id"]
        return machines

    def note(self, name):
        return self._one("SELECT value FROM notes WHERE name=?", name)["value"]

    def has_key(self, key):
        """Also one that was taken back."""
        return self._one("SELECT 1 FROM keys WHERE id=?", key) is not None

    def knows(self, key, request):
        return self._one("SELECT 1 FROM requests WHERE key=? AND request=?", key, request) is not None

    def for_new_chats(self, project, most):
        """How many rules, facts and open tasks there are, and the titles of the tasks that changed last. None when there
        is no such project."""
        row = self._one("SELECT id FROM projects WHERE name=?", project)
        if row is None:
            return None
        rules, facts = (self._one("SELECT count(*) AS count FROM texts t JOIN versions v ON v.id=t.version"
                                  " WHERE t.project=? AND t.kind=? AND v.out_of_use IS NULL", row["id"], kind)["count"]
                        for kind in ("rule", "fact"))
        titles = [task["title"] for task in self._all(
            "SELECT title FROM tasks WHERE project=? AND state='open' ORDER BY date DESC, rowid DESC", row["id"])]
        return rules, facts, len(titles), titles[:most]

    def open_claims(self):
        return [dict(row) for row in self._all(
            "SELECT p.name, t.title, c.chat, k.machine FROM claims c JOIN tasks t ON t.id=c.task"
            " JOIN projects p ON p.id=t.project JOIN keys k ON k.id=c.key WHERE c.ended IS NULL ORDER BY c.rowid")]

    # Backup and restore

    def back_up(self, path):
        with contextlib.closing(open_to_write(path)) as target:
            self.connection.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")

    def prepare_restored(self, installation):
        """Runs in the copy of a backup, before this copy becomes the main database."""
        def work():
            self._end_claims(self._all("SELECT * FROM claims WHERE ended IS NULL"), "restore")
            self._run("UPDATE notes SET value=? WHERE name='installation'", installation)
            self._run("UPDATE notes SET value=? WHERE name='restored'", new_id())

        self._transaction(work)
