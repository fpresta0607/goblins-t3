"""The main database: its tables, and what each request does to them.

It knows no clock: the program that runs tells it how much time has passed.
"""

import contextlib
import hashlib
import json
import re
import secrets
import sqlite3

from chat import ABOUT_ONE_RULE, EMPTY, FOLDER, FOR_A_TASK, FORM, LINK, MAX_REQUEST_BYTES, QUESTIONS, Unreadable, refused
from files import Refusal, flush_drive, now
from search import BY_WORDS, MOST_CHARACTERS, MOST_WORDS, SCHEMA as SEARCH_SCHEMA, Search, as_it_reads

MEMBER, OWNER = "member", "owner"
CLAIM_SECONDS = 3600
# So much of the result of a finished task the search shows.
START_OF_RESULT = 500
# Of the texts that rest on a changed one so many are shown, and so much of each.
BUILDS_ON_IT, START_OF_TEXT = 10, 100
NO_HITS = ("no fact holds one of these words, and that does not mean that there is none: try the word that you expect"
           " in the fact, or give `read --all`")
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
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
    kind TEXT NOT NULL CHECK(kind IN ('fact', 'rule', 'decision')),
    version TEXT NOT NULL REFERENCES versions DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE versions(
    id TEXT PRIMARY KEY, item TEXT NOT NULL REFERENCES texts, text TEXT NOT NULL, date TEXT NOT NULL, out_of_use TEXT,
    key TEXT NOT NULL REFERENCES keys, chat TEXT NOT NULL,
    about TEXT NOT NULL DEFAULT '', proof TEXT NOT NULL DEFAULT '');
CREATE TABLE tasks(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects, title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', handoff TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL,
    issue TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', about TEXT NOT NULL DEFAULT '',
    replaced_by TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX one_open_task_for_an_issue ON tasks(project, issue) WHERE state='open' AND issue!='';
CREATE TABLE subjects(project TEXT NOT NULL REFERENCES projects, name TEXT NOT NULL, PRIMARY KEY(project, name));
CREATE TABLE links(
    version TEXT NOT NULL REFERENCES versions, kind TEXT NOT NULL CHECK(kind IN ('because of', 'replaced by')),
    target TEXT NOT NULL REFERENCES texts, target_version TEXT NOT NULL REFERENCES versions,
    PRIMARY KEY(version, kind, target));
CREATE INDEX links_to ON links(target);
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
    "add_decision": (MEMBER, {"text", "rules"}),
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
KINDS = {"ids": list, "rules": list, "looked_at": int}
TEXTS = {"text", "title", "result", "handoff", "reason"}
LINES = {"proof", "issue", "done_when"}
MOST_IN_A_LINE = 300
SUBJECT = "[a-z0-9-]{2,30}"
GITHUB_ISSUE = r"(?:https?://)?(?:www\.)?github\.com/([^/\s]+/[^/\s]+)/(?:issues|pull)/(\d+)(?:[/?#].*)?"
MOST_SUBJECTS, MOST_SUBJECTS_IN_A_PROJECT = 3, 40
# The kinds of a link, and how an answer names them.
BECAUSE_OF, REPLACED_BY = "because of", "replaced by"
LINKS = {BECAUSE_OF: "because", REPLACED_BY: "replaced_by"}
# What a chat may change. Rules are the owner's.
FACT_OR_DECISION = ("fact", "decision")


class Newer(Exception):
    """A request of a form that this program does not know yet."""


class Refused(Exception):
    def __init__(self, reason, current=None, **more):
        super().__init__(reason)
        self.answer = {**refused(reason, current), **more}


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
            f"INSERT INTO notes VALUES('home', '{home}'), ('installation', '{installation}');"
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

    def _links(self, version):
        """As an answer names them, and only what is there."""
        links = {}
        for row in self._all("SELECT * FROM links WHERE version=? ORDER BY rowid", version):
            links.setdefault(LINKS[row["kind"]], {})[row["target"]] = row["target_version"]
        return links

    def _text_field(self, item):
        """As an answer shows it: a fact in use without a proof says so, and what a text rests on may have another version
        by now."""
        (name, text), = self._saved_text(item).items()
        if text["kind"] == "fact" and "out_of_use" not in text:
            text.setdefault("proof", None)
        changed = [target for target, version in text.get("because", {}).items()
                   if self._one("SELECT version FROM texts WHERE id=?", target)["version"] != version]
        return {name: {"reason_changed": changed, **text} if changed else text}

    def _builds_on(self, item):
        """The start of the newest texts in use that rest on this one, and how many more there are."""
        texts = self._all("SELECT t.id, t.kind, v.text FROM links l JOIN versions v ON v.id=l.version JOIN texts t ON t.version=v.id"
                          " AND t.id=v.item WHERE l.target=? AND l.kind=? AND v.out_of_use IS NULL ORDER BY v.rowid DESC",
                          item, BECAUSE_OF)
        shown = [{**dict(text), "text": text["text"][:START_OF_TEXT]} for text in texts[:BUILDS_ON_IT]]
        more = len(texts) - len(shown)
        return {**({"builds_on_it": shown} if shown else {}), **({"more_builds_on_it": more} if more else {})}

    def _saved_text(self, item):
        """As an entry has it: only what is not empty. A tool may cut a long answer, so why it is out of use comes before the
        text."""
        row = self._one("SELECT t.kind, t.version, v.* FROM texts t JOIN versions v ON v.id=t.version WHERE t.id=?", item)
        field = {"id": item, "kind": row["kind"], "version": row["version"], "out_of_use": row["out_of_use"],
                 **self._links(row["version"]), **{name: row[name] for name in ("about", "proof", "text", "date")}}
        return {f"{row['kind']}:{item}": {name: value for name, value in field.items() if value}}

    def _task_field(self, task):
        row = dict(self._one("SELECT id, title, state, issue, done_when, about, replaced_by, handoff, result, date"
                             " FROM tasks WHERE id=?", task))
        for name in ("issue", "done_when", "about", "replaced_by"):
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
        for kind in FACT_OR_DECISION:
            fields |= self._in_use(project, kind)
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
            return self._with_text(request["op"], answer)

        answer = self._transaction(work)
        flush_drive(self.flushed)
        return answer

    def _with_text(self, op, answer):
        """A saved answer shows what it is about as it stands now. The first one shows the text as it was saved, because
        a shell can change it on the way, and only the chat can see that."""
        shown = dict(answer)
        if answer["state"] == "saved":
            shown["current"] = self._task_field(answer["task"]) if "task" in answer else self._text_field(answer["item"])
        # A tool may cut a long answer. So the own text comes before others, and the handoff before the ID of the claim.
        if answer["state"] == "saved" and op in ("change_fact", "retire_fact", "change_rule", "retire_rule"):
            shown |= self._builds_on(answer["item"])
        if "similar" in shown:
            # An answer from before form 2 has only the IDs, and all of these were found by words.
            shown["similar"] = [self._similar_fact(*((one, BY_WORDS) if isinstance(one, str) else one))
                                for one in shown.pop("similar")]
        if "claim" in shown:
            shown["claim"] = shown.pop("claim")
        return shown

    def _similar_fact(self, item, way):
        """The text of one out of use may be what nobody should see any more, for example a password. So it stays out,
        and without its version this does not count as read."""
        fact, = self._text_field(item).values()
        if "out_of_use" in fact:
            fact = {name: fact[name] for name in ("id", "out_of_use", "replaced_by", "date") if name in fact}
        return {**fact, "found": way}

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
            return self._with_text(op, answer)
        shown = [name.split(":") for name in answer["current"]]
        answer["current"] = {}
        for kind, item in shown:
            answer["current"] |= self._task_field(item) if kind == "task" else self._text_field(item)
        if any(kind == "rule" for kind, _ in shown) and op not in ABOUT_ONE_RULE:
            answer["current"] |= self._in_use(key["project"], "rule")
        return self._with_text(op, answer)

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

    # Checks by ID

    def _check_text(self, project, kinds, item, version):
        row = self._one("SELECT kind FROM texts WHERE id=? AND project=?", item, project)
        if row is None or row["kind"] not in kinds:
            raise Refused(f"this {kinds[0]} does not exist in this project")
        field = self._text_field(item)
        text, = field.values()
        if text["version"] != version:
            raise Refused(f"this {text['kind']} was changed since you read it", field)
        return text

    def _check_links(self, project, named, item=None):
        """The facts, decisions and rules that this one names, each in the version that the chat has read."""
        if item in named:
            raise Refused("a text can neither rest on itself nor replace itself")
        return [self._check_text(project, (*FACT_OR_DECISION, "rule"), *link) for link in named.items()]

    def _check_is_new(self, project, kind, text, item=None, similar=()):
        """Of the same text in two places only one would be corrected later. The similar ones are shown here too, because
        this may be the same command again after an answer that got lost, and then the chat has not seen them."""
        for other in self.search.begin_alike(project, text):
            there, = self._text_field(other).values()
            if other != item and there["kind"] == kind and as_it_reads(there["text"]) == as_it_reads(text):
                others = [one for one in similar if one[0] != other]
                raise Refused(f"this {kind} is there already", self._text_field(other), **({"similar": others} if others else {}))

    @staticmethod
    def _check_proof(kind, proof):
        if kind == "decision" and not proof:
            raise Refused("a decision needs a proof each time: name the chat, issue, file or message where a person decided it"
                          " with --proof")

    def _check_subjects(self, project, about, new):
        """Gives back the line that is saved. A name that nobody has put on the list may be another word for one there."""
        names = sorted({name for part in about.split(",") if (name := part.strip())} | set(new))
        if wrong := [name for name in names if not re.fullmatch(SUBJECT, name)]:
            raise Refused(f"a subject has 2 to 30 small letters, digits or hyphens, and this is none: {', '.join(wrong)}")
        if len(names) > MOST_SUBJECTS:
            raise Refused(f"a text or a task has at most {MOST_SUBJECTS} subjects")
        there = self._subjects(project)
        if unknown := [name for name in names if name not in there and name not in new]:
            raise Refused(f"not on the list of subjects: {', '.join(unknown)}. On it are: {', '.join(there) or 'none yet'}."
                          " Take one of these, or put a new one on the list with --new-subject")
        if len({*there, *names}) > MOST_SUBJECTS_IN_A_PROJECT:
            raise Refused(f"a project has at most {MOST_SUBJECTS_IN_A_PROJECT} subjects, so take one of these:"
                          f" {', '.join(there)}")
        return ", ".join(names)

    def _subjects(self, project):
        return [row["name"] for row in self._all("SELECT name FROM subjects WHERE project=? ORDER BY name", project)]

    def _add_subjects(self, project, about):
        for name in filter(None, about.split(", ")):
            self._run("INSERT OR IGNORE INTO subjects VALUES(?,?)", project, name)

    @staticmethod
    def _check_issue(issue):
        """The one way in which it is saved."""
        issue = issue.strip().lower()
        if re.fullmatch(r"#?\s*\d+", issue):
            raise Refused("a project can have several repositories, so name the issue as owner/repo#41 or with its address")
        address = re.fullmatch(GITHUB_ISSUE, issue)
        return f"{address[1]}#{address[2]}" if address else issue

    def _check_open_task(self, project, task):
        row = self._one("SELECT * FROM tasks WHERE id=? AND project=?", task, project)
        if row is None:
            raise Refused("this task does not exist in this project")
        if row["state"] != "open":
            raise Refused(f"this task {'was dropped' if row['state'] == 'dropped' else 'is finished'}", self._task_field(task))
        return row

    def _check_rules(self, project, rules):
        current = self._in_use(project, "rule")
        if sorted(rules) != sorted(rule["version"] for rule in current.values()):
            raise Refused("the rules changed since you read them", current)

    def _check_claim(self, key, request):
        claim = self._one(
            "SELECT c.* FROM claims c JOIN tasks t ON t.id=c.task WHERE c.id=? AND t.project=?",
            request["claim"], key["project"])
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
        for item in request["ids"]:
            for table, field in (("texts", self._text_field), ("tasks", self._task_field)):
                if self._one(f"SELECT 1 FROM {table} WHERE id=? AND project=?", item, key["project"]):
                    fields |= field(item)
                    break
            else:
                missing.append(item)
        return {"state": "read", **({"not_found": missing} if missing else {}), "fields": fields,
                **self._last(key["project"])}

    def _do_read_all(self, key, request):
        return {"state": "read", "fields": self.fields(key["project"]), **self._last(key["project"])}

    def _do_history(self, key, request):
        """Every version of one fact or rule, the oldest first. Nothing else says who wrote it."""
        project, item = key["project"], request["item"]
        if self._one("SELECT 1 FROM texts WHERE id=? AND project=?", item, project) is None:
            raise Refused("no fact, no decision and no rule of this project has this ID")
        current, = self._text_field(item).values()
        versions = []
        for row in self._all("SELECT v.*, k.person, k.machine FROM versions v"
                             " JOIN keys k ON k.id=v.key WHERE v.item=? ORDER BY v.rowid", item):
            versions.append({
                "id": item, "kind": current["kind"], "version": row["id"],
                **({} if row["id"] == current["version"] else {"outdated": True}),
                **({} if row["out_of_use"] is None else {"out_of_use": row["out_of_use"]}),
                **self._links(row["id"]), **{name: row[name] for name in ("about", "proof") if row[name]},
                "text": row["text"], "date": row["date"],
                "written_by": {name: row[name] for name in ("chat", "person", "machine")}})
        return {"state": "read", "history": versions, **self._last(project)}

    def _do_overview(self, key, request):
        """The rules and the open tasks, and of the facts only their versions, also of those out of use: a chat that has
        read one has to hear of it. The chat that holds a task sees it whole, with its claim and the handoff that its
        release replaces, and nobody sees one of these without the other."""
        project, tasks = key["project"], []
        for row in self._all("SELECT id FROM tasks WHERE project=? AND state='open'", project):
            task, = self._task_field(row["id"]).values()
            holder = task["claim"]
            if holder and self._one("SELECT key FROM claims WHERE id=?", holder["id"])["key"] == key["id"] and (
                    holder["chat"] == request["chat"]):
                tasks.append(task)
            else:
                tasks.append({**{name: task[name] for name in ("id", "title", "issue", "about", "date") if name in task},
                              "holder": holder and {name: holder[name] for name in ("chat", "person", "machine")},
                              "handoff_waits": holder is None and task["handoff"] != ""})
        facts = self._all("SELECT t.id, t.version, v.out_of_use IS NULL AS is_in_use FROM texts t"
                          " JOIN versions v ON v.id=t.version WHERE t.project=? AND t.kind!='rule'", project)
        finished = self._one("SELECT count(*) AS count FROM tasks WHERE project=? AND state='done'", project)["count"]
        subjects = ", ".join(self._subjects(project))
        return {"state": "read", "rules": list(self._in_use(project, "rule").values()),
                **({"subjects": subjects} if subjects else {}), "tasks": tasks,
                "facts": {row["id"]: row["version"] for row in facts},
                "facts_in_use": sum(row["is_in_use"] for row in facts), "finished": finished, **self._last(project)}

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
                **({"finished_tasks": [self._finished_task(task) for task in tasks]} if tasks else {}),
                **({"more_finished_tasks": more_tasks} if more_tasks else {})}

    def _do_search_all(self, key, request):
        return self._do_search(key, request, is_all=True)

    def _finished_task(self, task):
        """A long result is cut, and says so."""
        field, = self._task_field(task).values()
        shown = {name: field[name] for name in ("id", "title", "state", "date", "result")}
        length = len(shown["result"])
        if length > START_OF_RESULT:
            shown |= {"result": shown["result"][:START_OF_RESULT],
                      "cut": f"the result has {length} characters, and read {task} shows all of them"}
        return shown

    # Facts and rules

    def _add_text(self, key, request, kind, **more):
        item = new_id()
        self._run("INSERT INTO texts VALUES(?,?,?,'')", item, key["project"], kind)
        return self._save_version(key, request, item, request["text"], **more)

    def _save_version(self, key, request, item, text, out_of_use=None, about="", because=None, replaced_by=None):
        """Its proof is only the one that came with it."""
        version = new_id()
        self._run("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?)", version, item, text, now(), out_of_use, key["id"],
                  request["chat"], about, request.get("proof", ""))
        self._run("UPDATE texts SET version=? WHERE id=?", version, item)
        self._add_subjects(key["project"], about)
        for kind, named in ((BECAUSE_OF, because), (REPLACED_BY, replaced_by)):
            for target, target_version in (named or {}).items():
                self._run("INSERT INTO links VALUES(?,?,?,?)", version, kind, target, target_version)
        return self._save(key, request, self._saved_text(item), item=item, version=version)

    def _retire(self, key, request, text):
        """The text stays as it was and gets a new version with the reason, so nothing is ever taken away."""
        if "out_of_use" in text:
            raise Refused(f"this {text['kind']} is out of use already", self._text_field(text["id"]))
        return self._save_version(key, request, text["id"], text["text"], request["reason"], text.get("about", ""),
                                  text.get("because"), request.get("replaced_by"))

    def _do_add_fact(self, key, request, kind="fact"):
        project = key["project"]
        self._check_rules(project, request["rules"])
        self._check_proof(kind, request["proof"])
        self._check_links(project, request["because"])
        about = self._check_subjects(project, request["about"], request["new_subjects"])
        similar = self.search.similar(project, request["text"], about)
        self._check_is_new(project, kind, request["text"], similar=similar)
        answer = self._add_text(key, request, kind, about=about, because=request["because"])
        self.search.add(project, answer["item"], request["text"], about)
        return {**answer, "similar": similar} if similar else answer

    def _do_add_decision(self, key, request):
        return self._do_add_fact(key, request, "decision")

    def _do_change_fact(self, key, request):
        """That of a fact out of use brings it back. It takes along what it rests on, and its subjects too, unless the
        request names others."""
        project = key["project"]
        fact = self._check_text(project, FACT_OR_DECISION, request["item"], request["version"])
        self._check_rules(project, request["rules"])
        self._check_is_new(project, fact["kind"], request["text"], fact["id"])
        self._check_proof(fact["kind"], request["proof"])
        self._check_links(project, request["because"], fact["id"])
        about = fact.get("about", "")
        if request["about"] is not None or request["new_subjects"]:
            about = self._check_subjects(project, request["about"] or "", request["new_subjects"])
        self.search.remove(fact["id"])
        self.search.add(project, fact["id"], request["text"], about)
        return self._save_version(key, request, fact["id"], request["text"], about=about,
                                  because=request["because"] or fact.get("because"))

    def _do_retire_fact(self, key, request):
        project = key["project"]
        fact = self._check_text(project, FACT_OR_DECISION, request["item"], request["version"])
        self._check_rules(project, request["rules"])
        self._check_proof(fact["kind"], request["proof"])
        for other in self._check_links(project, request["replaced_by"], fact["id"]):
            if "out_of_use" in other:
                raise Refused(f"this {other['kind']} is out of use itself, so it replaces nothing", self._text_field(other["id"]))
        answer = self._retire(key, request, fact)
        self.search.remove(fact["id"])
        self.search.set_aside(project, fact["id"], fact["kind"], fact["text"], fact.get("about", ""))
        return answer

    def _check_room(self, project, item, text):
        """Whether this text of this rule fits in with the others."""
        rules = self._in_use(project, "rule")
        rules[f"rule:{item}"] = {"id": item, "kind": "rule", "version": new_id(), "text": text, "date": now()}
        length = len(json.dumps(list(rules.values()), ensure_ascii=False))
        if length > MOST_FOR_RULES:
            raise Refused(f"all rules together would have {length:,} characters as `read` prints them, and at most"
                          f" {MOST_FOR_RULES:,} fit: shorten one, or take one out of use")

    def _do_add_rule(self, key, request):
        self._check_room(key["project"], new_id(), request["text"])
        return self._add_text(key, request, "rule")

    def _do_change_rule(self, key, request):
        rule = self._check_text(key["project"], ("rule",), request["item"], request["version"])
        if "out_of_use" in rule:
            raise Refused("this rule is out of use, so add it again instead", self._text_field(rule["id"]))
        self._check_room(key["project"], rule["id"], request["text"])
        return self._save_version(key, request, rule["id"], request["text"])

    def _do_retire_rule(self, key, request):
        rule = self._check_text(key["project"], ("rule",), request["item"], request["version"])
        return self._retire(key, request, rule)

    # Tasks and claims

    def _do_add_task(self, key, request):
        project, title, done_when = key["project"], request["title"], request["done_when"]
        self._check_rules(project, request["rules"])
        issue = self._check_issue(request["issue"])
        about = self._check_subjects(project, request["about"], request["new_subjects"])
        same = self._one("SELECT id FROM tasks WHERE project=? AND issue=? AND issue!='' AND state='open'", project, issue)
        if same:
            raise Refused("this issue has an open task already", self._task_field(same["id"]))
        task = new_id()
        self._run("INSERT INTO tasks(id, project, title, date, issue, done_when, about) VALUES(?,?,?,?,?,?,?)",
                  task, project, title, now(), issue, done_when, about)
        self._add_subjects(project, about)
        self.search.add_waiting(project, task, title, done_when)
        return self._save(key, request, self._task_field(task), task=task)

    def _do_drop_task(self, key, request):
        """Its reason stands where a finished one has its result."""
        project, other = key["project"], request["replaced_by"]
        self._check_rules(project, request["rules"])
        task = self._check_open_task(project, request["task"])
        holder = self._one("SELECT * FROM claims WHERE task=? AND ended IS NULL", task["id"])
        if holder and (holder["key"], holder["chat"]) != (key["id"], request["chat"]):
            raise Refused("this task is taken", self._task_field(task["id"]))
        if other == task["id"]:
            raise Refused("a task cannot replace itself")
        if other and self._one("SELECT 1 FROM tasks WHERE id=? AND project=?", other, project) is None:
            raise Refused("the task that should replace it does not exist in this project")
        if holder:
            self._run("UPDATE claims SET ended='dropped' WHERE id=?", holder["id"])
        self._run("UPDATE tasks SET state='dropped', result=?, replaced_by=?, date=? WHERE id=?",
                  request["reason"], other, now(), task["id"])
        self.search.remove_waiting(task["id"])
        return self._save(key, request, self._task_field(task["id"]), task=task["id"])

    def _do_claim(self, key, request):
        self._check_rules(key["project"], request["rules"])
        task = self._check_open_task(key["project"], request["task"])
        holder = self._one("SELECT key, chat FROM claims WHERE task=? AND ended IS NULL", task["id"])
        if holder:
            is_own = (holder["key"], holder["chat"]) == (key["id"], request["chat"])
            raise Refused(HAS_TASK if is_own else "this task is taken", self._task_field(task["id"]))
        claim = new_id()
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
        self.search.remove_waiting(claim["task"])
        self.search.set_aside(key["project"], claim["task"], "task", f"{title}\n{request['result']}")
        return self._save(key, request, task, claim=claim["id"], task=claim["task"])

    def _end_claims(self, claims, reason):
        for claim in claims:
            self._run("UPDATE claims SET ended=? WHERE id=?", reason, claim["id"])
            project = self._one("SELECT project FROM tasks WHERE id=?", claim["task"])["project"]
            self._add_entry(project, "claim_ended", self._task_field(claim["task"]), claim=claim["id"], reason=reason)

    def _do_end_claim(self, key, request):
        claim = self._one(
            "SELECT c.* FROM claims c JOIN tasks t ON t.id=c.task WHERE c.id=? AND t.project=? AND c.ended IS NULL",
            request["claim"], key["project"])
        if claim is None:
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
                                  " WHERE t.project=? AND (t.kind='rule')=? AND v.out_of_use IS NULL", row["id"], is_rule)["count"]
                        for is_rule in (True, False))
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

        self._transaction(work)
