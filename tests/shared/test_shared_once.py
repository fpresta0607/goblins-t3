"""Nothing is written down twice: the same text again."""

import unittest

from test_shared_fields import FieldsCase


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
