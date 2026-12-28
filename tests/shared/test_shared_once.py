"""Nothing is written down twice: an issue and the same text again."""

import unittest

from test_shared_fields import FieldsCase


class TaskCase(FieldsCase):
    def add(self, title, **fields):
        return self.send(self.member, "add_task", title=title, **fields)

    def there(self, title, **fields):
        """A task that is saved whatever is there already."""
        return self.saved(self.member, "add_task", title=title, looked_at=self.store.last_entry(self.project)[0], **fields)["task"]

    def finish(self, task, result="It is done"):
        self.saved(self.member, "finish", claim=self.claim(task), result=result)
        return task

    def drop(self, task, reason="It is not needed", **fields):
        self.saved(self.member, "drop_task", task=task, reason=reason, **fields)
        return task

    def found(self, title, **fields):
        """The tasks that could be the same, in the order in which they are shown, each with the way it was found."""
        answer = self.add(title, **fields)
        self.assert_refused(answer, f"--none-of-these {answer['number']}")
        return [(one["id"], one["found"]) for one in answer["could_be_the_same"]]


class IssueTest(TaskCase):
    def test_every_way_to_write_an_issue_of_github_is_the_same_issue(self):
        for issue in ("Harbor/App#41", " harbor/app#41 ", "https://github.com/Harbor/app/issues/41",
                      "http://www.github.com/harbor/app/pull/41/files", "github.com/harbor/app/issues/41#issuecomment-5",
                      "https://github.com/harbor/app/issues/41?a=b", "https://github.com/harbor/app/issues/41/"):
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
        self.assert_refused(self.add("Paint", issue="harbor/app#41", looked_at=self.store.last_entry(self.project)[0]), "open task already")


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
        self.saved(self.member, "add_decision", text="The pier is red", proof="chat of Ada")
        self.assert_refused(self.send(self.member, "add_decision", text="The pier is red", proof="chat of Ada"), "this decision is there")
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
        self.assertEqual("the photo", self.text(self.change(blue, "The pier is blue", proof="the photo"))["proof"])
        gone = self.retire(red)
        other = self.fact("The pier is red")
        self.assert_refused(self.change(gone, "The pier is red"), "this fact is there already")
        self.retire(other)
        self.assertEqual("saved", self.change(gone, "The pier is red")["state"])


if __name__ == "__main__":
    unittest.main()
