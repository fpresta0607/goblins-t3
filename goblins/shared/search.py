"""Our own search over the facts of one project: by words, and with the step `meaning` by meaning too."""

import re
import unicodedata
from array import array
from collections import Counter

from model import Broken, Model, likeness

BY_MEANING, BY_WORDS, BY_SUBJECT = "by meaning", "by words", "by subject"
HITS, HITS_BY_WORDS_BESIDE_MEANING = 3, 2
SIMILAR, FINISHED_TASKS = 3, 2
# Both were measured together with this model. When the best hit is under the limit, nothing is found by meaning.
MEANING_LIMIT = 0.4494253396987915
BEFORE_QUESTION = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
MOST_CHARACTERS, MOST_WORDS = 1000, 100
# So many words tell a text from nearly all others.
BEGINNING = 20

# Words that say nothing about the subject of a question.
COMMON = set(
    "a an and any are as at be been but by can could did do does for from get had has have how i if in into is it its"
    " me must my no not of on or our should so than that the their them then there these they this those to us was we"
    " were what when where which who whom whose why will with would you your".split())

# What lies aside is never a hit, and neither is an open task, which waits. Each has a table of its own, because each text
# in a table changes the scores there.
SCHEMA = """
CREATE VIRTUAL TABLE found USING fts5(
    text, item UNINDEXED, project UNINDEXED, tokenize='porter unicode61');
CREATE VIRTUAL TABLE aside USING fts5(
    text, item UNINDEXED, project UNINDEXED, kind UNINDEXED, tokenize='porter unicode61');
CREATE VIRTUAL TABLE waiting USING fts5(text, item UNINDEXED, project UNINDEXED, tokenize='porter unicode61');
CREATE TABLE vectors(item TEXT PRIMARY KEY, project TEXT NOT NULL, vector BLOB NOT NULL);
"""


def in_one_form(text):
    """Names of files on a Mac carry an accent as a sign of its own, and that would cut a word in two or make it another
    one."""
    return unicodedata.normalize("NFC", text)


def as_it_reads(text):
    """Without what nobody sees: how many spaces there are, and how an accent is written."""
    return " ".join(in_one_form(text).split())


def with_subjects(text, about):
    """What the words are looked for in: the subjects stand on a last line of their own."""
    return in_one_form("\n".join(filter(None, (text, about))))


def words_in(text, most=None):
    """The common ones count only when there are no others."""
    words = re.findall(r"\w+", in_one_form(text).lower())[:most]
    return [word for word in words if word not in COMMON] or words


class Search:
    """`trouble` says why the search by meaning does not work although it is switched on."""

    def __init__(self, connection):
        self.connection = connection
        self.model, self.trouble = None, None
        self.is_all_read_in = False

    def start_model(self, folder):
        try:
            self.model = Model(folder)
        except Broken as error:
            self.trouble = str(error)

    def _embed(self, text):
        """None when the model fails, and from then on the search goes by words."""
        try:
            return self.model.embed(text)
        except Broken as error:
            self.model, self.trouble = None, str(error)
            return None

    # These run inside the transaction that saves the text.

    def add(self, project, item, text, about):
        """The model reads it later, so nobody waits for that."""
        self.connection.execute("INSERT INTO found VALUES(?,?,?)", (with_subjects(text, about), item, project))
        self.is_all_read_in = False

    def set_aside(self, project, item, kind, text, about=""):
        self.connection.execute("INSERT INTO aside VALUES(?,?,?,?)", (with_subjects(text, about), item, project, kind))

    def add_waiting(self, project, task, title, done_when):
        """The title and when it is done, each on a line of its own."""
        text = "\n".join(filter(None, (title, done_when)))
        self.connection.execute("INSERT INTO waiting VALUES(?,?,?)", (in_one_form(text), task, project))

    def remove_waiting(self, task):
        self.connection.execute("DELETE FROM waiting WHERE item=?", (task,))

    def remove(self, item):
        """SQLite has to look at each text for that, so only what changes a text does it."""
        for table in ("found", "aside", "vectors"):
            self.connection.execute(f"DELETE FROM {table} WHERE item=?", (item,))

    def read_in_one(self):
        """Lets the model read one fact that it has not read yet, and of a long one only the start, because everybody
        waits meanwhile. The words find the rest and the subjects too."""
        if self.model is None or self.is_all_read_in:
            return
        fact = self.connection.execute(
            "SELECT f.item, f.project, v.text FROM found f JOIN texts t ON t.id=f.item JOIN versions v ON v.id=t.version"
            " WHERE f.item NOT IN (SELECT item FROM vectors) LIMIT 1").fetchone()
        if fact is None:
            self.is_all_read_in = True
            return
        item, project, text = fact
        if vector := self._embed(in_one_form(text)[:MOST_CHARACTERS]):
            self.connection.execute("INSERT INTO vectors VALUES(?,?,?)", (item, project, vector.tobytes()))

    @staticmethod
    def is_too_long(question):
        """One long question would hold up everybody."""
        return len(question) > MOST_CHARACTERS or len(re.findall(r"[^\W_]+", question)) > MOST_WORDS

    def find(self, project, question, is_all=False):
        """Each hit with the way it was found, how many other facts hold one of the words, and what the chat has to know
        about the way, or None."""
        missing = self._missing(project) if self.model else 0
        by_meaning = self._by_meaning(project, question) if self.model and not missing else []
        note = None
        if self.trouble:
            note = ("the search by meaning does not work right now, so this one went by words only. The step `meaning` "
                    "on the home PC repairs it")
        elif missing:
            note = f"facts of this project that the model has not read yet: {missing}. So this one went by words only"
        by_words = [item for item in self._by_words(project, question) if item not in by_meaning]
        most = len(by_words) if is_all else HITS_BY_WORDS_BESIDE_MEANING if by_meaning else HITS
        hits = [*((item, BY_MEANING) for item in by_meaning), *((item, BY_WORDS) for item in by_words[:most])]
        return hits, len(by_words[most:]), note

    def finished_tasks(self, project, question, is_all=False):
        """Those that hold one of the words, the best first, and how many more there are."""
        tasks = self._by_words(project, question, "aside", "AND kind='task'")
        most = len(tasks) if is_all else FINISHED_TASKS
        return tasks[:most], len(tasks[most:])

    def _missing(self, project):
        count, = self.connection.execute(
            "SELECT count(*) FROM found WHERE project=? AND item NOT IN (SELECT item FROM vectors)",
            (project,)).fetchone()
        return count

    def _by_words(self, project, question, table="found", only=""):
        """Everything there that holds one of the words, the best first. A word that is there twice counts twice. SQLite
        is asked for it once, because repeats make it very slow."""
        counts = Counter(words_in(question))
        scores = Counter()
        for count in set(counts.values()):
            any_of = " OR ".join(f'"{word}"' for word in counts if counts[word] == count)
            for row, item, score in self.connection.execute(
                    f"SELECT rowid, item, -bm25({table}) FROM {table} WHERE {table} MATCH ? AND project=? {only}",
                    (any_of, project)):
                scores[row, item] += count * score
        return [item for (_, item), _ in sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))]

    def begin_alike(self, project, text):
        """The texts in use that hold the first words of this one, one behind the other. One without any word is only found
        among all."""
        words = [word for word in as_it_reads(text.replace("\0", " ")).split() if any(map(str.isalnum, word))][:BEGINNING]
        phrase = " ".join(words).replace('"', '""')
        return [item for item, in self.connection.execute(
            f"SELECT item FROM found WHERE project=? {'AND found MATCH ?' if words else ''}",
            (project, f'"{phrase}"') if words else (project,))]

    def similar(self, project, text, about):
        """What a chat should look at beside its new text, each with the way it was found. The model is asked only when the
        words have not found enough, because whoever saves a text waits for it."""
        found = dict.fromkeys(self._with_the_same_words(project, text), BY_WORDS)
        if len(found) < SIMILAR and self.model:
            for item in self._by_meaning(project, text[:MOST_CHARACTERS]):
                found.setdefault(item, BY_MEANING)
        for item in self._with_a_subject(project, about):
            found.setdefault(item, BY_SUBJECT)
        return list(found.items())[:SIMILAR]

    def _with_a_subject(self, project, about):
        """The newest texts in use with one of these subjects."""
        if not about:
            return []
        named = [f"%, {name},%" for name in about.split(", ")]
        return [item for item, in self.connection.execute(
            "SELECT t.id FROM texts t JOIN versions v ON v.id=t.version WHERE t.project=? AND v.out_of_use IS NULL"
            f" AND ({' OR '.join(["', '||v.about||',' LIKE ?"] * len(named))}) ORDER BY v.rowid DESC LIMIT {SIMILAR}",
            (project, *named))]

    def _with_the_same_words(self, project, text):
        """The facts that hold at least half of its words, the most words first, and those out of use too. Of those with
        as many words the same text comes first and then the shortest, so three others never hide the same sentence."""
        words = list(dict.fromkeys(words_in(text, MOST_WORDS)))
        if not words:
            return []
        most = []
        for table, only in (("found", ""), ("aside", "AND kind!='task'")):
            each = " UNION ALL ".join([f"SELECT rowid AS place FROM {table} WHERE {table} MATCH ?"] * len(words))
            most += self.connection.execute(
                f"SELECT item, -held, instr(text||char(10), ?||char(10))!=1, length(text)"
                f" FROM (SELECT place, count(*) AS held FROM ({each}) GROUP BY place)"
                f" JOIN {table} ON {table}.rowid=place WHERE 2*held>=? AND project=? {only}"
                f" ORDER BY 2, 3, 4, place LIMIT {SIMILAR}",
                (in_one_form(text), *(f'"{word}"' for word in words), len(words), project))
        return [item for item, *order in sorted(most, key=lambda one: one[1:])[:SIMILAR]]

    def _by_meaning(self, project, question):
        asked = self._embed(BEFORE_QUESTION + question)
        if asked is None:
            return []
        scores = [(likeness(asked, array("f", vector)), item) for item, vector in self.connection.execute(
            "SELECT item, vector FROM vectors WHERE project=? ORDER BY item", (project,))]
        best = sorted(scores, key=lambda pair: -pair[0])[:HITS]
        return [item for _, item in best] if best and best[0][0] >= MEANING_LIMIT else []
