"""The way in from another machine of the owner, through a line that this PC opens.

The folder way runs there. For everything it has to know it asks here, one line for a question and one for its answer.
"""

import base64

import pack
from chat import LINK, Unreadable
from files import local_time
from folder_way import LONGEST_ROUND_SECONDS
from line import Line, plain


class Ended(Exception):
    """This part of the program stops for good, and the others go on."""


class LinkWay:
    def __init__(self, name, settings, store, ask, data, clock, report):
        self.name = name
        self.settings = settings
        self.machine = settings["machines"][name]
        self.way = LINK + self.machine["id"]
        self.store = store
        self.ask = ask
        self.errors = data / f"link-{name}.log"
        self.clock = clock
        self.report = report
        self.line = None
        self.last_round, self.uncounted = None, 0
        # Nothing else can be asked from there.
        self.answers = {"keys": self._keys, "handle": self._handle, "round": self._round, "report": self._report}

    def turn(self):
        """Answer one question from there. After any trouble the next turn starts everything anew."""
        try:
            if self.line is None:
                self._start()
            question, *values = self.line.hear()
            self.line.say(self._answer(self.answers[question], values))
        except BaseException:
            self.stop()
            raise

    def _start(self):
        """The machine shows first that it is the linked one, and then that this PC is the one that linked it last."""
        self.last_round, self.uncounted = None, 0
        self.line = Line(self.machine["ssh"], self.errors)
        if self.line.machine() != self.machine["id"]:
            raise Ended("this is another machine than the linked one")
        self.line.say(orders("serve", self.settings))
        state, *more = self.line.hear()
        if state == "gone":
            raise Ended("our folder is not there any more, so this machine has to be linked again")
        if state == "other":
            raise Ended(f"this machine was linked from another PC on {local_time(more[0])}. Stop here.")
        if state != "serving":
            raise ConnectionError("another helper there still holds our folder")

    def stop(self):
        line, self.line = self.line, None
        if line:
            line.close()

    def _answer(self, answer, values):
        try:
            return {"is": answer(*values)}
        except Unreadable as error:
            return {"unreadable": str(error)}

    def _keys(self):
        return [[key["id"], key["name"]] for key in self.ask(self.store.open_keys, self.way)]

    def _handle(self, key, request, body):
        return self.ask(self.store.handle, key, self.way, request, body.encode("latin-1"))

    def _round(self):
        """A round there is over, so every request that lay there when the one before it ended was handled.

        So the time until then counts now, by the clock of this PC, and the time of this round after the next one.
        """
        now = self.clock()
        if self.uncounted:
            self.ask(self.store.add_time, self.way, self.uncounted)
        if self.last_round is not None:
            self.uncounted = min(LONGEST_ROUND_SECONDS, now - self.last_round)
        self.last_round = now

    def _report(self, text):
        self.report(f"{self.name}: {plain(text)}")


def orders(step, settings, **more):
    """What the helper needs before it does anything."""
    return {"do": step, "home": settings["home"], "installation": settings["installation"],
            "program": base64.b64encode(pack.FAR_PROGRAM).decode(), **more}


def describe(error):
    """Why a line broke is what ssh said. The text of any other error can hold everything."""
    return str(error) if isinstance(error, ConnectionError) else type(error).__name__
