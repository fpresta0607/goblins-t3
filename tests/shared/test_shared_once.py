"""Nothing is written down twice: a task that is there already, and the same text again."""

import unittest
from unittest import mock

from test_shared_chat import ProgramCase
from test_shared_fields import FieldsCase

import search as search_module
from store import FOLDER, MEMBER


class TaskCase(FieldsCase):
    def last(self):
        return self.store.last_entry(self.project)[0]

    def add(self, title, **fields):
        return self.send(self.member, "add_task", title=title, **fields)

    def there(self, title, chat="chat-1", **fields):
        """A task that is saved whatever is there already."""
        return self.saved(self.member, "add_task", chat=chat, title=title, none_of_these=self.last(), **fields)["task"]

    def finish(self, task, result="It is done"):
        self.saved(self.member, "finish", claim=self.claim(task), result=result)
        return task

    def drop(self, task, reason="It is not needed", **fields):
        self.saved(self.member, "drop_task", task=task, reason=reason, **fields)
        return task

    def shown(self, title, **fields):
        """The open tasks that a refusal shows."""
        answer = self.add(title, **fields)
        self.assert_refused(answer, f"--none-of-these {self.last()}")
        self.assertEqual(self.last(), answer["none_of_these"])
        return [task["id"] for task in answer["open_tasks"]]


class IssueTest(TaskCase):
    def test_every_way_to_write_an_issue_of_github_is_the_same_issue(self):
        for issue in ("Harbor/App#41", " harbor/app#41 ", "harbor/app#041", "https://github.com/harbor/app/issues/041",
                      "https://github.com/Harbor/app/issues/41",
                      "http://www.github.com/harbor/app/pull/41/files", "github.com/harbor/app/issues/41#issuecomment-5",
                      "https://github.com/harbor/app/issues/41?a=b", "https://github.com/harbor/app/issues/41/",
                      "https://api.github.com/repos/harbor/app/issues/41", "https://api.github.com/repos/Harbor/app/pulls/41"):
            with self.subTest(issue):
                task = self.there("Paint", issue=issue)
                self.assertEqual("harbor/app#41", self.fields()[f"task:{task}"]["issue"])
                again = self.add("Something else", issue="harbor/app#41")
                self.assert_refused(again, "this issue has an open task already")
                self.assertEqual([f"task:{task}"], list(again["current"]))
                self.drop(task)

    def test_a_bare_number_is_refused_and_any_other_name_is_taken_in_small_letters(self):
        for issue in ("41", "#41", " # 41"):
            with self.subTest(issue):
                self.assert_refused(self.add("Paint", issue=issue), "owner/repo#41")
        for issue, saved in (("WORKS-7", "works-7"), ("https://example.org/A/B/issues/41", "https://example.org/a/b/issues/41"),
                             ("github.com/harbor/app", "github.com/harbor/app"), ("Pier 41", "pier 41")):
            with self.subTest(issue):
                task = self.there("Paint", issue=issue)
                self.assertEqual(saved, self.fields()[f"task:{task}"]["issue"])

    def test_no_number_opens_a_second_task_for_an_open_issue(self):
        self.there("Paint", issue="harbor/app#41")
        self.assert_refused(self.add("Paint", issue="harbor/app#41", none_of_these=self.last()), "open task already")


class LookedThroughTest(TaskCase):
    def test_a_task_is_refused_until_the_chat_names_the_number_of_the_open_tasks_of_others(self):
        other = self.there("Oil the crane", "chat-2")
        self.assertEqual([other], self.shown("Paint the pier"))
        self.assertNotIn("Paint the pier", str(self.fields()))
        self.assertEqual("saved", self.add("Paint the pier", none_of_these=self.last())["state"])

    def test_without_an_open_task_of_another_chat_it_is_saved_at_once(self):
        self.finish(self.there("Paint the pier", "chat-2"))
        self.drop(self.there("Paint the pier", "chat-2"))
        castle = self.store.add_project("castle", "Ben", "desk")[MEMBER]
        self.ways[castle] = FOLDER
        self.saved(castle, "add_task", chat="chat-2", title="Paint the pier", rules=[])
        for _ in range(2):
            self.assertEqual("saved", self.add("Paint the pier")["state"])

    def test_a_task_that_the_chat_holds_is_one_of_its_own(self):
        task = self.there("Paint the pier", "chat-2")
        claim = self.claim(task)
        self.assertEqual("saved", self.add("Paint the pier too")["state"])
        self.saved(self.member, "release", claim=claim, handoff="Half of it")
        self.assertEqual([task], self.shown("Paint the pier three times"))

    def test_the_same_chat_name_with_another_key_is_another_chat(self):
        task = self.there("Paint the pier")
        answer = self.send(self.owner, "add_task", title="Paint the pier")
        self.assertEqual([task], [one["id"] for one in answer["open_tasks"]])

    def test_each_is_shown_with_when_it_is_done_and_who_holds_it(self):
        free, held = self.there("Oil the crane", "chat-2"), self.there("Paint the pier", "chat-2", done_when="It is dry")
        self.claim(held, chat="chat-3")
        self.assertEqual([
            {"id": held, "title": "Paint the pier", "done_when": "It is dry",
             "holder": {"chat": "chat-3", "person": "Ada", "machine": "desk"}},
            {"id": free, "title": "Oil the crane"}], self.add("Paint the pier")["open_tasks"])

    def test_the_most_words_in_common_come_first_and_then_the_newest(self):
        titles = ("Paint the lamp", "Count boats", "Sell the hut", "Paint the old PIER")
        lamp, boats, hut, pier = (self.there(title, "chat-2") for title in titles)
        dry = self.there("Make it nice", "chat-2", done_when="The pier and the paint are dry")
        self.assertEqual([dry, pier, lamp, hut, boats], self.shown("Paint the pier", done_when="It is dry"))

    def test_at_most_sixty_are_shown_and_how_many_more_there_are(self):
        tasks = [self.there(f"Errand {number}", "chat-2") for number in range(61)]
        self.assertNotIn("more_open_tasks", self.add("Paint", shown_until=self.last() - 60))
        answer = self.add("Paint")
        self.assertEqual((tasks[:0:-1], 1), ([task["id"] for task in answer["open_tasks"]], answer["more_open_tasks"]))
        # With the number the chat would say that it has looked at the one that is left out.
        self.assertNotIn("none_of_these", answer)
        self.assert_refused(answer, "1 more")
        self.assertIn("`read --tasks`", answer["reason"])

    def test_of_those_shown_before_at_most_five_come_again_and_only_with_words_in_common(self):
        self.there("Oil the crane", "chat-2")
        piers = [self.there(f"Look at the pier {number}", "chat-2") for number in range(6)]
        until = self.last()
        self.assertEqual(piers[:0:-1], self.shown("Paint the pier", shown_until=until))
        self.assertEqual([], self.shown("Sell the hut", shown_until=until))
        new = self.there("Count boats", "chat-2")
        self.assertEqual([new], self.shown("Sell the hut", shown_until=until))

    def test_with_the_number_only_what_was_added_after_it_is_shown(self):
        self.there("Paint the pier", "chat-2")
        number = self.last()
        new = self.there("Paint the pier", "chat-3")
        self.there("Paint the pier")
        self.assertEqual([new], self.shown("Paint the pier", none_of_these=number, shown_until=self.last()))
        self.finish(new)
        self.assertEqual("saved", self.add("Paint the pier", none_of_these=number)["state"])

    def test_a_number_that_no_entry_has_yet_hides_nothing(self):
        """A backup that was brought back has fewer entries than the chats have seen."""
        task = self.there("Oil the crane", "chat-2")
        for fields in ({"none_of_these": self.last() + 1}, {"shown_until": self.last() + 1}):
            with self.subTest(fields):
                self.assertEqual([task], self.shown("Paint the pier", **fields))

    def test_a_repeat_shows_the_same_tasks_as_they_are_now_and_without_those_that_have_ended(self):
        ended, held = self.there("Oil the crane", "chat-2"), self.there("Paint the pier", "chat-2")
        first = {"request_id": "a" * 32, "title": "Paint the pier"}
        number = self.send(self.member, "add_task", **first)["none_of_these"]
        self.finish(ended)
        self.claim(held, chat="chat-3")
        again = self.send(self.member, "add_task", **first)
        self.assertEqual((number, [(held, "chat-3")]),
                         (again["none_of_these"], [(task["id"], task["holder"]["chat"]) for task in again["open_tasks"]]))

    def test_a_request_from_before_the_update_is_saved_because_it_cannot_say_that_it_has_looked(self):
        self.there("Paint the pier", "chat-2")
        self.saved(self.member, "add_task", form=1, title="Paint the pier")


class SimilarTaskTest(TaskCase):
    def similar(self, title, **fields):
        return self.add(title, **fields).get("similar", [])

    def test_a_saved_task_shows_those_that_ended_with_the_same_issue_and_then_those_with_the_same_words(self):
        words = self.finish(self.there("Paint the old pier"), "It is red")
        issue = self.finish(self.there("Oil the crane", issue="harbor/app#41"), "x" * 501)
        self.finish(self.there("Count the boats"))
        shown = self.similar("Paint the pier", issue="harbor/app#41")
        self.assertEqual([(issue, "done", "x" * 500), (words, "done", "It is red")],
                         [(task["id"], task["state"], task["result"]) for task in shown])
        self.assertIn("`read` with this ID", shown[0]["cut"])
        self.assertEqual([], self.similar("Sell the hut"))

    def test_at_most_three_are_shown_and_no_open_one(self):
        for number in range(4):
            self.finish(self.there(f"Paint the pier {number}"))
        self.there("Paint the pier")
        self.assertEqual({"done"}, {task["state"] for task in self.similar("Paint the pier")})
        self.assertEqual(3, len(self.similar("Paint the pier")))


class DropTest(TaskCase):
    def test_a_dropped_task_is_shown_beside_a_new_one_with_its_reason_and_is_no_result_of_the_search(self):
        other = self.there("Oil the crane")
        task = self.drop(self.there("Paint the pier"), "It is made of steel", replaced_by=other)
        shown, = self.add("Paint the pier")["similar"]
        self.assertEqual((task, "dropped", "It is made of steel", other),
                         tuple(shown[name] for name in ("id", "state", "result", "replaced_by")))
        for op in ("search", "search_all"):
            self.assertNotIn("finished_tasks", self.send(self.member, op, text="pier steel"))

    def test_a_dropped_task_replaces_nothing_and_a_finished_one_does(self):
        """Otherwise two could name each other, and nobody would know which of them stays."""
        one, two, three = (self.there(title) for title in ("Paint", "Oil", "Sweep"))
        self.drop(one, replaced_by=two)
        refused = self.send(self.member, "drop_task", task=two, reason="Twice", replaced_by=one)
        self.assert_refused(refused, "was dropped itself")
        self.assertEqual(two, self.text(refused)["replaced_by"])
        self.drop(two, replaced_by=self.finish(three))


class SameTextTest(FieldsCase):
    def test_a_text_in_use_is_saved_once_however_its_spaces_and_accents_are_written(self):
        there = self.fact("The caf\u00e9 opens  at six")
        for text in ("The caf\u00e9 opens  at six", " The caf\u00e9 opens at six\n", "The\tcafe\u0301 opens\nat six"):
            with self.subTest(text):
                again = self.send(self.member, "add_fact", text=text)
                self.assert_refused(again, "this fact is there already")
                self.assertEqual("The caf\u00e9 opens  at six", again["current"][f"fact:{there['item']}"]["text"])
        for text in ("The caf\u00e9 opens at Six", "The cafe opens at six", "The caf\u00e9 opens at six."):
            self.fact(text)

    def test_a_text_without_any_word_is_saved_once_too(self):
        self.fact("-> !")
        self.assert_refused(self.send(self.member, "add_fact", text="->  !"), "there already")

    def test_a_symbol_that_the_search_takes_for_a_word_is_saved_once_too(self):
        for symbol in ("\u2705", "\U0001f6e0\ufe0f", "\U0001f7e2", "\U0001faaa"):
            with self.subTest(symbol):
                self.fact(f"Signal {symbol} means stop")
                self.assert_refused(self.send(self.member, "add_fact", text=f"Signal {symbol}  means stop"), "there already")

    def test_only_the_texts_that_hold_its_longest_word_are_compared_in_full(self):
        """In a project with many facts, comparing each one would take most of the time in which a fact is saved."""
        for number in range(20):
            self.fact(f"Berth {number} is free")
        with mock.patch.object(search_module, "as_it_reads", side_effect=search_module.as_it_reads) as compared:
            self.fact("The crane is rusty")
            self.assertEqual(1, compared.call_count)
            self.assert_refused(self.send(self.member, "add_fact", text="The crane  is rusty"), "there already")
            self.assertEqual(3, compared.call_count)

    def test_the_refusal_shows_the_similar_ones_too_as_they_are_now(self):
        """The first answer may be lost, and nothing else would show them."""
        other = self.fact("The pier is wide")
        first = {"request_id": "a" * 32, "text": "The pier is red"}
        self.fact(first["text"])
        for text in ("The pier is wide", "The pier is narrow"):
            again = self.send(self.member, "add_fact", **first)
            self.assertEqual([(other["item"], text)], [(one["id"], one["text"]) for one in again["similar"]])
            self.change(other, "The pier is narrow")

    def test_another_kind_another_project_and_one_out_of_use_do_not_count(self):
        fact = self.fact()
        self.saved(self.owner, "add_rule", text="The pier is red")
        castle = self.store.add_project("castle", "Ben", "desk")["member"]
        self.ways[castle] = self.ways[self.member]
        self.saved(castle, "add_fact", rules=[], text="The pier is red")
        self.retire(fact)
        self.fact()

    def test_a_change_to_the_text_of_another_one_is_refused_and_an_own_one_is_not(self):
        red, blue = self.fact("The pier is red"), self.fact("The pier is blue")
        refused = self.change(blue, "The pier  is red")
        self.assert_refused(refused, "this fact is there already")
        self.assertEqual([f"fact:{red['item']}"], list(refused["current"]))
        self.assertEqual("saved", self.change(blue, "The pier is  blue")["state"])
        gone = self.retire(red)
        other = self.fact("The pier is red")
        self.assert_refused(self.change(gone, "The pier is red"), "this fact is there already")
        self.retire(other)
        self.assertEqual("saved", self.change(gone, "The pier is red")["state"])


class CommandTest(ProgramCase):
    def setUp(self):
        super().setUp()
        self.world.start()
        for chat in ("chat-1", "chat-2", "chat-3"):
            self.command("read", chat=chat)

    def one(self, *words, **options):
        return self.command(*words, **options)[0][-1]

    def test_only_a_number_that_the_chat_was_shown_goes_on(self):
        self.one("add-task", "Oil the crane", chat="chat-2")
        words = "add-task", "Paint the pier", "--done-when", "It is dry", "--issue", "Harbor/App#41"
        self.assertIn("was not shown", self.one(*words, "--none-of-these", "2")["reason"])
        refused = self.one(*words)
        number = refused["none_of_these"]
        self.assertEqual(["Oil the crane"], [task["title"] for task in refused["open_tasks"]])
        self.assertIn("was not shown", self.one(*words, "--none-of-these", str(number + 1))["reason"])
        saved = self.one(*words, "--none-of-these", str(number))
        task = saved["current"][f"task:{saved['task']}"]
        self.assertEqual(("saved", "It is dry", "harbor/app#41"), (saved["state"], task["done_when"], task["issue"]))

    def test_a_task_comes_again_until_the_chat_itself_has_named_the_number(self):
        """A refusal may be lost on its way, and then nobody has looked at what it shows."""
        def shown(*words):
            answer = self.one("add-task", "Sell the hut", *words)
            return [task["title"] for task in answer["open_tasks"]], str(answer["none_of_these"])

        self.one("add-task", "Oil the crane", chat="chat-2")
        self.one("read", "--tasks")
        for _ in range(2):
            titles, number = shown()
            self.assertEqual(["Oil the crane"], titles)
        self.one("add-task", "Count boats", chat="chat-2")
        for words in (["--none-of-these", number], []):
            titles, newer = shown(*words)
            self.assertEqual(["Count boats"], titles)
        self.one("add-task", "Sweep the hall", "--none-of-these", newer)
        self.assertEqual([], shown()[0])
        self.one("read", "--again")
        self.assertEqual(["Count boats", "Oil the crane"], shown()[0])

    def test_a_refusal_that_came_only_after_unknown_counts_as_shown_from_the_next_command_on(self):
        self.one("add-task", "Oil the crane", chat="chat-2")
        number = self.one("add-fact", "The pier is red")["number"]
        self.world.kill()
        words = "add-task", "Paint the pier"
        self.assertEqual("unknown", self.one(*words, wait=0.1)["state"])
        self.world.start()
        (refused, guessed), _ = self.command(*words, "--none-of-these", str(number))
        self.assertEqual(number, refused["none_of_these"])
        self.assertIn("was not shown", guessed["reason"])
        self.assertEqual("saved", self.one(*words, "--none-of-these", str(number))["state"])

    def test_a_refusal_that_comes_late_takes_back_no_newer_number(self):
        self.one("add-task", "Oil the crane", chat="chat-2")
        self.world.kill()
        self.assertEqual("unknown", self.one("add-task", "Paint the pier", wait=0.1)["state"])
        self.world.start()
        self.one("add-task", "Count boats", chat="chat-2")
        only_first_tries = """
hand_in = chat.FolderDoor.hand_in
def hand_in_once(door, request_id, number, body):
    if number > 1:
        raise chat.Unreachable("no way there")
    hand_in(door, request_id, number, body)
chat.FolderDoor.hand_in = hand_in_once"""
        (still_open, shown), _ = self.command("read", "--tasks", before=only_first_tries)
        self.assertEqual("unknown", still_open["state"])
        (late, _), _ = self.command("search", "pier")
        self.assertLess(late["none_of_these"], shown["none_of_these"])
        self.assertEqual("saved", self.one("add-task", "Sell the hut", "--none-of-these", str(shown["none_of_these"]))["state"])

    def test_a_chat_drops_a_task_and_holds_it_no_more(self):
        other, task = (self.one("add-task", title)["task"] for title in ("Oil the crane", "Oil it"))
        self.one("claim", task)
        self.assertIn("is taken", self.one("drop-task", task, "It is twice", chat="chat-2")["reason"])
        dropped = self.one("drop-task", task, "It is twice", "--replaced-by", other)
        field = dropped["current"][f"task:{task}"]
        self.assertEqual(("saved", "dropped", "It is twice", other),
                         (dropped["state"], *(field[name] for name in ("state", "result", "replaced_by"))))
        self.assertIn("holds no claim", self.command("read", "--task", task)[0][0]["reason"])
        self.assertEqual([other], [one["id"] for one in self.one("read", "--tasks")["open_tasks"]])
        self.assertEqual("saved", self.one("drop-task", other, "No oil", chat="chat-2")["state"])

    def test_of_two_chats_at_the_same_moment_the_second_is_shown_the_task_of_the_first(self):
        chats, number = ("chat-1", "chat-2"), {}
        self.one("add-task", "Oil the crane", chat="chat-3")
        for turn in range(5):
            with self.subTest(turn):
                for chat in chats:
                    number[chat] = str(self.one("add-task", f"Errand {turn}", chat=chat)["none_of_these"])
                started = [self.begin("add-task", f"Errand {turn}", "--none-of-these", number[chat], chat=chat)
                           for chat in chats]
                refused, saved = sorted((self.end(one)[0][0] for one in started), key=lambda answer: answer["state"])
                self.assertEqual(("refused", "saved"), (refused["state"], saved["state"]))
                self.assertEqual([saved["task"]], [task["id"] for task in refused["open_tasks"]])


if __name__ == "__main__":
    unittest.main()
