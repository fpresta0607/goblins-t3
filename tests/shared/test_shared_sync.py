"""How often the program looks, with a test clock."""

import json
import queue
import secrets

from test_shared_backup import home_of
from test_shared_chat import ProgramCase

from link_way import LinkWay
from store import Store
from sync import SyncProgram


class Jobs(queue.Queue):
    """Notes how long the program would wait here, and nobody waits."""

    def get(self, timeout):
        self.pause = timeout
        return super().get(block=False)


class RestTest(ProgramCase):
    def setUp(self):
        super().setUp()
        self.far_key = self.world.new_key(self.owner)["key"]
        self.world.step("on")
        home, settings, self.time = home_of(self.world), self.world.settings(), 1000.0
        self.store = Store(home.main)
        self.addCleanup(self.store.close)
        self.program = SyncProgram(home, self.store, settings, lambda: self.time)
        self.program.jobs = Jobs()
        self.link = LinkWay("laptop", settings, self.store, lambda work, *values: work(*values), home.data,
                            lambda: self.time, self.program.report)

    def pause(self, at):
        self.time = 1000.0 + at
        self.program.turn()
        return self.program.jobs.pause

    def request(self):
        request = secrets.token_hex(16)
        return request, json.dumps({"form": 1, "request": request, "chat": "chat-1", "op": "read", "ids": ["none"]})

    def test_it_rests_after_ten_seconds_without_a_request_of_a_chat_here_or_there(self):
        self.assertEqual([0.02, 0.02, 0.2, 0.2], [self.pause(at) for at in (0, 9.9, 10, 11)])
        request, body = self.request()
        (self.inbox / f"{request}.1.json").write_text(body, encoding="utf-8")
        self.assertEqual([0.02, 0.02, 0.2], [self.pause(at) for at in (20, 29.9, 30)])
        self.assertTrue((self.inbox.parent / "answers" / f"{request}.1.json").exists())
        self.assertEqual("read", self.link._handle(self.far_key, *self.request())["state"])
        self.assertEqual([0.02, 0.02, 0.2], [self.pause(at) for at in (40, 49.9, 50)])

    def test_the_count_of_the_rounds_on_a_linked_machine_does_not_keep_it_awake(self):
        for at in range(10):
            self.pause(at)
        for at in range(10, 14):
            self.link._keys()
            self.link._round()
            self.assertEqual(0.2, self.pause(at))
