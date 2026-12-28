"""The search over the facts of one project, by words and by meaning."""

import math
import os
import time
import unicodedata
import unittest
from array import array

import shared_model
from test_shared_store import StoreCase

import model
from search import BEFORE_QUESTION
from store import FOLDER, MEMBER

# The number of this setting in Windows. It holds a version, a mask of what is set, and a mask of what is on.
POWER_THROTTLING = 4
FACTS = ("The crane on the north pier lifts two tons.", "The ferry leaves every day at seven.",
         "Fresh paint needs a day to dry.", "The lighthouse keeper is called Mira.")


class StandIn:
    """What the program asks of the model, without its packages."""

    def __init__(self):
        self.texts = []

    def embed(self, text):
        self.texts.append(text)
        with model.only_this_search():
            numbers = shared_model.numbers(shared_model.ids(text))
            return array("f", (number / math.hypot(*numbers) for number in numbers))


class SearchCase(StoreCase):
    def ask(self, text, sender=None):
        return self.send(sender or self.member, "search", text=text)

    def found(self, text, sender=None):
        return [(hit["text"], hit["found"]) for hit in self.ask(text, sender)["hits"]]

    def add(self, *facts, sender=None):
        return [self.saved(sender or self.member, "add_fact", text=text, rules=[]) for text in facts]

    def switch_on(self):
        self.store.search.model = StandIn()
        self.read_in()

    def read_in(self):
        while not self.store.search.is_all_read_in:
            self.store.search.read_in_one()
            self.assertIsNone(self.store.search.trouble)


class WordsTest(SearchCase):
    def test_a_hit_carries_id_and_version_and_a_change_replaces_the_old_text(self):
        facts = self.add(*FACTS)
        hit = self.ask("When does the ferry leave?")["hits"][0]
        self.assertEqual((facts[1]["item"], facts[1]["version"]), (hit["id"], hit["version"]))
        changed = self.saved(self.member, "change_fact", item=facts[1]["item"], version=facts[1]["version"],
                             text="The ferry leaves at nine.", rules=[])
        hits = self.ask("When does the ferry leave?")["hits"]
        self.assertEqual([changed["version"]], [hit["version"] for hit in hits if "ferry" in hit["text"]])

    def test_up_to_three_are_found_the_best_first_and_nothing_found_is_an_answer(self):
        self.add(*FACTS, "The north pier is closed.", "The south pier is open.", "The east pier has no crane.")
        self.assertEqual([], self.ask("bicycle repair")["hits"])
        found = self.found("the crane on the north pier")
        self.assertEqual((FACTS[0], "by words"), found[0])
        self.assertEqual(3, len(found))
        self.assertNotIn("note", self.ask("pier"))

    def test_an_exact_word_is_found_in_a_small_project_also_when_it_is_a_common_one(self):
        for text, question in {
                "IT is run by Mira.": "IT", "The price is $45.": "45", "Will signs for the crew.": "Who is Will?",
                "Order 7731 is late.": "7731", "Our code word is in.": "in"}.items():
            with self.subTest(question):
                self.add(text)
                self.assertIn((text, "by words"), self.found(question))

    def test_common_words_do_not_count_beside_others(self):
        self.add("What is the plan for the day?", FACTS[1])
        self.assertEqual([(FACTS[1], "by words")], self.found("what is the time of the ferry"))

    def test_the_words_of_a_question_are_never_read_as_search_commands(self):
        self.add(FACTS[0])
        for text in ('"', "crane AND NOT", "text:crane*", "NEAR(", "'; DROP TABLE found", ""):
            with self.subTest(text):
                self.assertEqual("read", self.ask(text)["state"])

    def test_a_word_whose_signs_come_in_parts_is_found_as_a_file_name_on_a_mac_carries_it(self):
        """Whichever of the two forms the fact has."""
        for word in ("Müller", "Größe", "café", "ガラス", "서울"):
            forms = [word, unicodedata.normalize("NFD", word)]
            facts = [forms[0], f"{forms[1]} again"]
            self.add(*facts)
            for question in forms:
                with self.subTest(ascii(question)):
                    self.assertEqual({(fact, "by words") for fact in facts}, set(self.found(f"ask {question}")))

    def test_when_nothing_is_found_it_says_what_that_means(self):
        self.add(*FACTS)
        for question in ("bicycle", "!!!", ""):
            self.assertIn("does not mean that there is none", self.ask(question)["note"])
        self.assertNotIn("note", self.ask("crane"))
        self.switch_on()
        self.assertIn("does not mean that there is none", self.ask("bicycle")["note"])
        self.assertNotIn("note", self.ask("departure of the boat"))
        self.add("The gate is new")
        self.assertRegex(self.ask("bicycle")["note"], r"not read yet: 1.*words only\. no fact holds")

    def test_a_question_that_is_too_long_is_refused(self):
        for text in ("x" * 1001, "a " * 101, "a_" * 101):
            with self.subTest(text[:4]):
                self.assert_refused(self.ask(text), "at most")
        self.assertEqual("read", self.ask("pier " * 100 + " " * 500)["state"])

    def test_the_longest_question_holds_up_nobody(self):
        self.store._run("BEGIN")
        for number in range(500):
            self.store.search.add(self.project, str(number), "pier crane " * 500, "")
        self.store._run("COMMIT")
        for text in ("pier " * 100, "pier " * 49 + "crane " * 51):
            seconds = []
            for _ in range(3):
                started = time.perf_counter()
                self.assertEqual(3, len(self.store.search.find(self.project, text)[0]))
                seconds.append(time.perf_counter() - started)
            self.assertLess(min(seconds), 0.1)


class MeaningTest(SearchCase):
    def test_three_by_meaning_come_first_then_two_others_by_words_and_each_says_how(self):
        by_meaning = ["The ferry leaves at seven.", "The ferry leaves at eight.", "The ferry leaves at nine."]
        by_words = ["A boat needs paint, wood, rope and a lot of patience.",
                    "The departure hall, gate two, smells of fish and tar."]
        self.add(*by_meaning, *by_words, "A boat lies in the yard of the museum, without mast or sail or crew.", FACTS[0])
        self.switch_on()
        found = self.found("departure of the boat")
        self.assertEqual({(text, "by meaning") for text in by_meaning}, set(found[:3]))
        self.assertEqual({(text, "by words") for text in by_words}, set(found[3:]))
        self.assertNotIn("note", self.ask("departure of the boat"))

    def test_when_the_best_one_is_under_the_limit_three_come_by_words(self):
        self.add(*(f"The boat {number} has a red sail, a new mast, two anchors and no name yet." for number in range(4)))
        self.switch_on()
        self.assertEqual(["by words"] * 3, [way for _, way in self.found("boat")])

    def test_a_fact_that_is_found_both_ways_stands_there_once(self):
        self.add(*FACTS)
        self.switch_on()
        self.assertEqual([(FACTS[1], "by meaning")], [hit for hit in self.found("ferry leaves") if "ferry" in hit[0]])

    def test_the_model_gets_only_the_start_of_a_long_fact_and_the_words_find_the_rest(self):
        """Everybody waits while it reads."""
        self.add("pier " * 1000 + "lighthouse")
        self.switch_on()
        self.assertEqual(["pier " * 200], self.store.search.model.texts)
        self.assertEqual(["by words"], [way for _, way in self.found("lighthouse")])

    def test_the_model_gets_a_question_with_the_sentence_it_was_measured_with(self):
        self.add(FACTS[0])
        self.switch_on()
        self.ask("crane")
        self.assertEqual(BEFORE_QUESTION + "crane", self.store.search.model.texts[-1])

    def test_until_it_has_read_all_facts_of_the_project_the_search_goes_by_words_and_says_how_many_are_missing(self):
        member = self.store.add_project("castle", "Ada", "desk")[MEMBER]
        self.ways[member] = FOLDER
        self.add(*FACTS)
        self.add("The gate of the castle is closed.", sender=member)
        self.store.search.model = StandIn()
        for missing in (4, 3, 2, 1):
            answer = self.ask("boat")
            self.assertEqual([], answer["hits"])
            self.assertIn(f"has not read yet: {missing}.", answer["note"])
            self.store.search.read_in_one()
        self.assertEqual([(FACTS[1], "by meaning")], self.found("departure of the boat")[:1])
        self.assertNotIn("note", self.ask("boat"))
        self.assertIn("has not read yet: 1.", self.ask("gate", member)["note"])

    def test_a_changed_fact_is_read_again(self):
        fact, = self.add("The lighthouse is white.")
        self.switch_on()
        self.saved(self.member, "change_fact", item=fact["item"], version=fact["version"], text=FACTS[1], rules=[])
        self.assertIn("has not read yet: 1.", self.ask("boat")["note"])
        self.read_in()
        self.assertEqual([(FACTS[1], "by meaning")], self.found("departure of the boat"))

    def test_a_fact_out_of_use_is_not_found_and_not_counted_as_unread_until_it_comes_back(self):
        facts = self.add(*FACTS)
        about = {name: facts[1][name] for name in ("item", "version")}
        retired = self.saved(self.member, "retire_fact", **about, reason="No more ferry", rules=[])
        self.switch_on()
        self.assertNotIn(FACTS[1], self.store.search.model.texts)
        self.assertNotIn(FACTS[1], str(self.found("departure of the boat")))
        self.assertNotIn("not read yet", str(self.ask("ferry")))
        self.assertEqual([], [hit for hit in self.found("ferry") if hit[1] == "by words"])
        about["version"] = self.saved(self.member, "change_fact", item=about["item"], version=retired["version"],
                                      text=FACTS[1], rules=[])["version"]
        self.assertIn("has not read yet: 1.", self.ask("ferry")["note"])
        self.read_in()
        self.assertEqual([(FACTS[1], "by meaning")], self.found("departure of the boat")[:1])
        self.saved(self.member, "retire_fact", **about, reason="No more ferry", rules=[])
        self.assertNotIn(FACTS[1], str(self.found("departure of the boat")))

    def test_what_is_out_of_use_changes_no_score_of_the_others(self):
        self.add(*FACTS, "The north pier is closed.", "The pier needs a new pier post.")
        rows = "SELECT item, bm25(found) FROM found WHERE found MATCH 'pier' ORDER BY item"
        before = [tuple(row) for row in self.store._all(rows)]
        for number in range(20):
            late, = self.add(f"The pier post {number} is loose.")
            self.saved(self.member, "retire_fact", item=late["item"], version=late["version"], reason="Repaired", rules=[])
        self.assertEqual(before, [tuple(row) for row in self.store._all(rows)])

    def test_nothing_of_another_project_is_found_in_either_way(self):
        other = self.store.add_project("secret", "Ada", "desk")[MEMBER]
        self.ways[other] = FOLDER
        self.add(FACTS[0])
        self.add("The boat departs at midnight.", sender=other)
        self.switch_on()
        for question in ("departure of the boat", "midnight", "boat"):
            with self.subTest(question):
                self.assertEqual([], self.found(question))
                self.assertEqual(1, len(self.found(question, other)))

    def test_a_model_that_fails_while_it_runs_stops_nothing_and_the_search_says_so(self):
        self.add(*FACTS)
        self.switch_on()
        answer = self.ask(f"ferry {shared_model.BREAKS}")
        self.assertEqual([(FACTS[1], "by words")], [(hit["text"], hit["found"]) for hit in answer["hits"]])
        self.assertIn("does not work right now", answer["note"])
        self.assertIn("the stand-in is broken", self.store.search.trouble)
        self.assertIn("does not work right now", self.ask("ferry")["note"])

    def test_a_fact_that_breaks_the_model_is_saved_all_the_same(self):
        self.switch_on()
        self.add(f"The {shared_model.BREAKS} of the ferry.")
        self.store.search.read_in_one()
        self.assertIn("does not work right now", self.ask("ferry")["note"])
        self.assertEqual(1, len(self.found("ferry")))

    @unittest.skipUnless(os.name == "nt", "only Windows does that")
    def test_windows_does_not_hold_the_search_on_its_slow_cores(self):
        """It does that to a program without a window. Questions took 6 seconds there, some more than a chat waits."""
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        process = ctypes.c_void_p(kernel.GetCurrentProcess())
        throttling = (ctypes.c_uint32 * 3)(1, 1, 1)
        self.assertTrue(kernel.SetProcessInformation(process, POWER_THROTTLING, throttling, 12))
        self.addCleanup(lambda: kernel.SetProcessInformation(process, POWER_THROTTLING, (ctypes.c_uint32 * 3)(1), 12))
        self.assertTrue(model.stay_on_fast_cores())
        self.assertTrue(kernel.GetProcessInformation(process, POWER_THROTTLING, throttling, 12))
        self.assertEqual([1, 1, 0], list(throttling))


if __name__ == "__main__":
    unittest.main()
