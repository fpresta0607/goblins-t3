"""What happens to the texts over time: they go out of use, come back, and nothing is ever gone."""

import json
import unicodedata
import unittest
from unittest import mock

from shared_world import World
from test_shared_owner import RuleTest
from test_shared_read import ReadCase
from test_shared_search import SearchCase
from test_shared_store import StoreCase

import store as store_module
from store import FOLDER, MEMBER, MOST_FOR_RULES, Store


class AgingCase(ReadCase):
    rule = RuleTest.rule

    def setUp(self):
        super().setUp()
        self.world.start()
        for chat in ("chat-1", "chat-2"):
            self.one("read", chat=chat)

    def fact(self, text, chat="chat-1"):
        return self.one("add-fact", text, chat=chat)

    def in_full(self, item, **options):
        field, = self.one("read", item, **options)["fields"].values()
        return field


class OutOfUseTest(AgingCase):
    def retire(self, fact, why="It was sold", chat="chat-1"):
        answer = self.one("retire-fact", fact["version"], why, chat=chat)
        self.assertEqual("saved", answer["state"], answer)
        return answer

    def test_a_fact_out_of_use_is_gone_from_everything_but_its_own_id(self):
        red, tall = self.fact("The pier is red"), self.fact("The crane at the pier is tall")
        retired = self.retire(red)
        shown = retired["current"][f"fact:{red['item']}"]
        self.assertEqual((red["item"], retired["version"], "The pier is red", "It was sold"),
                         tuple(shown[name] for name in ("id", "version", "text", "out_of_use")))
        self.assertNotEqual(red["version"], retired["version"])
        for chat in ("chat-1", "chat-2", "chat-3"):
            self.assertEqual([tall["item"]], [hit["id"] for hit in self.one("search", "pier", chat=chat)["hits"]])
            everything = self.one("read", "--all", chat=chat)["fields"]
            self.assertEqual([tall["item"]], [one["id"] for one in everything.values() if one.get("kind") == "fact"])
            self.assertEqual(1, self.one("read", chat=chat)["facts"])
        self.assertEqual(shown, self.in_full(red["item"]))
        printed = self.command("read", red["item"])[1].out
        self.assertLess(printed.index("It was sold"), printed.index("The pier is red"), "a cut answer would hide the reason")

    def test_a_chat_that_has_read_it_is_told_at_its_next_read(self):
        """Also when it has read everything in between, where a fact out of use is not shown."""
        for number, way in enumerate((["read"], ["search", "pier"], ["read", "--all"])):
            for between in ([], [["read", "--all"]], [["search", "crane"]]):
                with self.subTest(way=way, between=between):
                    fact = self.fact(f"Pier {number} is red")
                    self.one(*way, *([fact["item"]] if way == ["read"] else []), chat="chat-2")
                    self.one("read", chat="chat-2")
                    self.retire(fact)
                    for words in between:
                        self.assertNotIn(fact["item"], self.command(*words, chat="chat-2")[1].out)
                    told, = self.one("read", chat="chat-2")["changed_facts"]
                    self.assertEqual((fact["item"], "It was sold"), (told["id"], told["out_of_use"]))
                    self.one("search", "crane", chat="chat-2")
                    self.assertNotIn("changed_facts", self.one("read", chat="chat-2"))
        self.fact("Nobody has read this")
        self.assertNotIn("changed_facts", self.one("read", chat="chat-2"))

    def test_only_the_version_that_the_chat_was_shown_and_that_stands_there_now_goes_out_of_use(self):
        red = self.fact("The pier is red")
        self.assertIn("not the version", self.one("retire-fact", red["version"], "x", chat="chat-2")["reason"])
        self.one("read", red["item"], chat="chat-2")
        blue = self.one("change-fact", red["version"], "The pier is blue", chat="chat-2")
        late = self.one("retire-fact", red["version"], "It was sold")
        self.assertEqual(("refused", "this fact was changed since you read it", "The pier is blue"),
                         (late["state"], late["reason"], late["current"][f"fact:{red['item']}"]["text"]))
        for empty in ("", " \n"):
            self.assertIn("the reason is empty", self.one("retire-fact", blue["version"], empty)["reason"])
        self.assertNotIn("out_of_use", self.in_full(red["item"]))
        retired = self.retire(blue)
        again = self.one("retire-fact", retired["version"], "Once more")
        self.assertEqual(("refused", "this fact is out of use already", "It was sold"),
                         (again["state"], again["reason"], again["current"][f"fact:{red['item']}"]["out_of_use"]))

    def test_the_next_change_brings_it_back(self):
        red = self.fact("The pier is red")
        self.one("read", red["item"], chat="chat-2")
        retired = self.retire(red)
        refused = self.one("change-fact", red["version"], "The pier is green", chat="chat-2")
        self.assertEqual(("refused", "It was sold"), (refused["state"], refused["current"][f"fact:{red['item']}"]["out_of_use"]))
        back = self.one("change-fact", retired["version"], "The pier is ours again", chat="chat-2")
        self.assertNotIn("out_of_use", back["current"][f"fact:{red['item']}"])
        self.assertEqual([red["item"]], [hit["id"] for hit in self.one("search", "pier")["hits"]])
        self.assertEqual(1, self.one("read")["facts"])
        self.assertNotIn("out_of_use", self.in_full(red["item"], chat="chat-3"))

    def test_a_chat_that_works_on_a_task_keeps_it_with_this_step_too(self):
        red, task = self.fact("The pier is red"), self.one("add-task", "Paint it")["task"]
        claim = self.one("claim", task)["claim"]
        self.assertEqual("saved", self.one("retire-fact", red["version"], "It was sold", "--task", task)["state"])
        self.world.kill()
        with self.world.database() as database:
            entry = json.loads(database.execute("SELECT content FROM entries ORDER BY number DESC").fetchone()[0])
        self.assertEqual(("retire_fact", red["item"]), (entry["what"], entry["item"]))
        self.world.start()
        self.one("release", claim, "--handoff", "x")
        self.assertIn("no claim", self.one("retire-fact", red["version"], "x", "--task", task)["reason"])

    def test_a_rule_goes_out_of_use_only_with_the_step_of_the_owner(self):
        for number in (1, 2):
            self.rule(f"Rule {number}")
        first, second = self.one("read")["rule_texts"]
        self.assertEqual("saved", self.fact("The pier is red")["state"])
        for arguments in ((first["version"], "x"), ("--change", first["version"], "--retire", first["version"], "x")):
            lines, _ = self.command("retire-fact", *arguments) if len(arguments) == 2 else self.rule(*arguments)
            self.assertNotIn("saved", [line["state"] for line in lines])
        self.assertIn("the reason is empty", self.rule("--retire", first["version"], " ")[0][-1]["reason"])
        self.assertEqual(2, len(self.one("read")["rule_texts"]))
        (old, retired), _ = self.rule("--retire", first["version"], "Nobody paints any more")
        self.assertEqual(("Rule 1", "saved"), (old["old"], retired["state"]))
        # Who has read the rules before is refused, and the answer shows those that hold now.
        refused = self.fact("The pier is blue")
        self.assertEqual(("refused", ["Rule 2"]), (refused["state"], [one["text"] for one in refused["current"].values()]))
        self.assertEqual("saved", self.fact("The pier is blue")["state"])
        self.assertEqual([second], self.one("read")["rule_texts"])
        self.assertNotIn("Rule 1", self.command("read", "--all")[1].out)
        for version in (first["version"], retired["version"]):
            for step in ("--change", "--retire"):
                self.assertIn("no rule has this version now", self.rule(step, version, "x")[0][0]["reason"])
        self.assertEqual("saved", self.rule("Rule 1")[0][0]["state"])
        self.assertEqual({"Rule 1", "Rule 2"}, {rule["text"] for rule in self.one("read")["rule_texts"]})

    def test_a_rule_out_of_use_never_counts_as_read(self):
        """Otherwise each fact of that chat would be refused until its next `read`."""
        (rule,), _ = self.rule("Only blue")
        for chat in ("chat-1", "chat-2"):
            self.one("read", chat=chat)
        self.rule("--retire", rule["version"], "Every color goes")
        self.assertEqual("Every color goes", self.in_full(rule["item"])["out_of_use"])
        self.assertEqual("saved", self.fact("The pier is red")["state"])
        # chat-2 has read the rule and has not heard of it.
        self.assertEqual("refused", self.fact("The pier is wide", chat="chat-2")["state"])
        self.one("read", chat="chat-2")
        self.assertEqual("saved", self.fact("The pier is wide", chat="chat-2")["state"])

    def test_an_answer_that_is_given_again_shows_the_mark_and_counts_no_rule(self):
        rules = self.world.chat(self.owner, "rules")
        rules.read()
        lost = rules.request("add_rule", text="Only blue")
        list(rules.send([lost]))
        saved, = self.one("read")["rule_texts"]
        self.rule("--retire", saved["version"], "Every color goes")
        (_, again), = rules.settle([lost])
        self.assertEqual(("saved", "Every color goes"), (again["state"], again["current"][f"rule:{saved['id']}"]["out_of_use"]))
        self.assertEqual("saved", rules.ask("add_fact", text="The pier is red")["state"])
        chat = self.world.chat(self.member, "facts")
        chat.read()
        lost = chat.request("add_fact", text="The pier is long")
        (_, first), = chat.send([lost])
        self.one("read")
        self.one("read", first["item"])
        self.retire(first)
        (_, again), = chat.settle([lost])
        self.assertEqual("It was sold", again["current"][f"fact:{first['item']}"]["out_of_use"])

    def test_a_refused_step_about_one_rule_shows_that_one_and_the_others_still_count_as_read(self):
        rules = self.world.chat(self.owner, "rules")
        rules.read()
        first, _ = (rules.ask("add_rule", text=f"Rule {number}") for number in (1, 2))
        self.rule("--change", first["version"], "Rule 1 is new")
        for op, what in (("change_rule", {"text": "Rule 1 is old"}), ("retire_rule", {"reason": "Nobody paints"})):
            with self.subTest(op):
                late = rules.request(op, item=first["item"], version=first["version"], **what)
                for (_, refused), in (list(rules.send([late])), rules.settle([late])):
                    self.assertEqual(["Rule 1 is new"], [rule["text"] for rule in refused["current"].values()])
                self.assertEqual("saved", rules.ask("add_fact", text=f"The pier is red after {op}")["state"])

    def test_a_restored_backup_knows_what_was_out_of_use_and_why(self):
        red = self.fact("The pier is red")
        self.retire(red)
        (rule,), _ = self.rule("Only blue")
        self.rule("--retire", rule["version"], "Every color goes")
        backup = self.world.backup()
        self.world.kill()
        new = World()
        self.addCleanup(new.close)
        new.step("restore", backup)
        self.world = new
        new.start()
        read = self.one("read", chat="chat-9")
        self.assertEqual((0, []), (read["facts"], read["rule_texts"]))
        self.assertEqual([], self.one("search", "pier", chat="chat-9")["hits"])
        for item, why, text in ((red["item"], "It was sold", "The pier is red"), (rule["item"], "Every color goes", "Only blue")):
            self.assertEqual(why, self.in_full(item, chat="chat-9")["out_of_use"])
            versions = self.one("read", item, "--history", chat="chat-9")["history"]
            self.assertEqual([(text, None), (text, why)], [(one["text"], one.get("out_of_use")) for one in versions])


class SimilarTest(AgingCase):
    def test_what_is_shown_as_similar_counts_as_read(self):
        """So the chat can put right at once what it has just made double, and hears of every later change."""
        old = self.fact("One fender costs 45 crowns", chat="chat-2")
        new = self.fact("One fender costs 52 crowns")
        shown, = new["similar"]
        self.assertEqual((old["item"], old["version"], "One fender costs 45 crowns"),
                         (shown["id"], shown["version"], shown["text"]))
        self.one("retire-fact", new["version"], "The other one says it now")
        self.assertEqual("saved", self.one("change-fact", shown["version"], "One fender costs 52 crowns")["state"])
        self.one("read", old["item"], chat="chat-2")
        self.one("retire-fact", self.in_full(old["item"], chat="chat-2")["version"], "Sold", chat="chat-2")
        self.assertEqual([old["item"]], [one["id"] for one in self.one("read")["changed_facts"]])

    def test_a_similar_one_out_of_use_is_only_named_and_does_not_count_as_read(self):
        """It may be a password that somebody took out of use."""
        old = self.fact("The password of the pump is heron", chat="chat-2")
        self.one("retire-fact", old["version"], "It stood here in the open", chat="chat-2")
        shown, = self.fact("The password of the pump is in the safe")["similar"]
        self.assertEqual({"id", "out_of_use", "date", "found"}, set(shown))
        self.assertEqual((old["item"], "It stood here in the open"), (shown["id"], shown["out_of_use"]))
        self.assertNotIn(old["item"], str(self.world.chat(self.member).seen()))
        self.assertEqual("The password of the pump is heron", self.in_full(shown["id"])["text"])

    def test_a_command_given_again_after_a_lost_answer_shows_it_again_as_it_is_now(self):
        old = self.fact("One fender costs 45 crowns", chat="chat-2")
        chat = self.world.chat(self.member, "facts")
        chat.read()
        lost = chat.request("add_fact", text="One fender costs 52 crowns")
        list(chat.send([lost]))
        self.one("retire-fact", old["version"], "We make none any more", chat="chat-2")
        (_, again), = chat.settle([lost])
        shown, = again["similar"]
        self.assertEqual((old["item"], "We make none any more"), (shown["id"], shown["out_of_use"]))
        self.assertNotIn("text", shown)
        self.assertEqual([again["item"]], [one["id"] for one in self.one("search", "fender")["hits"]])


class SearchStepTest(AgingCase):
    def test_a_chat_gets_the_rest_with_all_and_a_cut_result_with_its_id(self):
        for number in range(5):
            self.fact(f"Pier {number} is painted")
        task = self.one("add-task", "Paint the pier")["task"]
        claim, rules = self.one("claim", task)["claim"], self.one("read")["rules"]
        self.one("finish", claim, "--rules", rules, "--result", "pier " * 200)
        answer, everything = self.one("search", "pier"), self.one("search", "--all", "pier")
        self.assertEqual((3, 2, 5), (len(answer["hits"]), answer["more_facts"], len(everything["hits"])))
        cut, = answer["finished_tasks"]
        self.assertIn(f"read {task}", cut["cut"])
        in_full = self.in_full(task)
        self.assertEqual(("pier " * 200, cut["date"]), (in_full["result"], in_full["date"]))


class HistoryTest(AgingCase):
    def history(self, item, **options):
        return self.one("read", item, "--history", **options)["history"]

    def test_it_shows_every_version_the_oldest_first_and_who_wrote_it(self):
        first = self.fact("One fender costs 45 crowns")
        self.one("read", first["item"], chat="chat-2")
        second = self.one("change-fact", first["version"], "One fender costs 52 crowns", chat="chat-2")
        self.one("read")
        third = self.one("retire-fact", second["version"], "We make none any more")
        fourth = self.one("change-fact", third["version"], "One fender costs 60 crowns")
        history = self.history(first["item"])
        self.assertEqual(
            [(first["version"], "One fender costs 45 crowns", True, None, "chat-1"),
             (second["version"], "One fender costs 52 crowns", True, None, "chat-2"),
             (third["version"], "One fender costs 52 crowns", True, "We make none any more", "chat-1"),
             (fourth["version"], "One fender costs 60 crowns", None, None, "chat-1")],
            [(one["version"], one["text"], one.get("outdated"), one.get("out_of_use"), one["written_by"]["chat"])
             for one in history])
        self.assertEqual([("Ada", "desk")] * 4, [(one["written_by"]["person"], one["written_by"]["machine"]) for one in history])
        self.assertEqual({(first["item"], "fact")}, {(one["id"], one["kind"]) for one in history})
        self.assertEqual(self.in_full(first["item"])["date"], history[-1]["date"])
        # Nothing else says who wrote a text.
        for arguments in (["read"], ["read", "--all"], ["read", first["item"]], ["search", "fender"]):
            self.assertNotIn("chat-1", str(self.one(*arguments)))

    def test_only_the_version_of_today_counts_as_read(self):
        first = self.fact("One fender costs 45 crowns")
        second = self.one("change-fact", first["version"], "One fender costs 52 crowns")
        self.one("read", chat="chat-3")
        self.history(first["item"], chat="chat-3")
        for step in ("change-fact", "retire-fact"):
            self.assertEqual("refused", self.one(step, first["version"], "x", chat="chat-3")["state"])
        self.assertEqual("saved", self.one("change-fact", second["version"], "x", chat="chat-3")["state"])

    def test_the_versions_of_a_rule_are_shown_and_one_out_of_use_never_counts_as_read(self):
        (first,), _ = self.rule("Only blue")
        (_, second), _ = self.rule("Only green", "--change", first["version"])
        self.one("read")
        self.assertEqual([("Only blue", True), ("Only green", None)],
                         [(one["text"], one.get("outdated")) for one in self.history(first["item"])])
        self.assertEqual("saved", self.fact("One")["state"])
        self.rule("--retire", second["version"], "Every color goes")
        self.one("read")
        self.assertEqual("Every color goes", self.history(first["item"])[-1]["out_of_use"])
        self.assertEqual("saved", self.fact("Two")["state"])

    def test_it_needs_the_id_of_one_fact_or_rule(self):
        fact, task = self.fact("The pier is red")["item"], self.one("add-task", "Paint")["task"]
        for ids in ([], [fact, fact], [fact, "--all"], [task], ["0" * 32]):
            with self.subTest(ids):
                answer = self.one("read", "--history", *ids)
                self.assertEqual("refused", answer["state"])
                self.assertTrue(answer["reason"].isprintable())
        self.assertEqual(self.history(fact), self.one("read", "--history", fact)["history"])


class RoomForRulesTest(AgingCase):
    def test_all_rules_together_may_be_as_long_as_the_limit_and_not_longer(self):
        """Counted in what `read` really prints, with the dates of this machine and with every sign that JSON adds."""
        def printed():
            _, result = self.command("read")
            rules = self.one("read")["rule_texts"]
            text = json.dumps(rules, ensure_ascii=False)
            self.assertIn(text, result.out)
            return len(text)

        self.rule('Say "pier" and never \u201eM\u00f6le\u201c')
        self.rule("x" * 3000)
        (last,), _ = self.rule("y")
        most = "y" * (1 + 8000 - printed())
        (_, last), _ = self.rule(most, "--change", last["version"])
        self.assertEqual(("saved", 8000, MOST_FOR_RULES), (last["state"], printed(), MOST_FOR_RULES))
        before = self.one("read")["rule_texts"]
        for arguments, length in (([most + "y", "--change", last["version"]], "8,001"), (["z"], "8,1")):
            with self.subTest(length):
                answers, result = self.rule(*arguments)
                self.assertEqual(("refused", 3), (answers[-1]["state"], result.returncode))
                for part in (length, "8,000", "shorten one", "take one out of use"):
                    self.assertIn(part, answers[-1]["reason"])
        self.assertEqual(before, self.one("read")["rule_texts"])
        # Both ways out work.
        (_, last), _ = self.rule(most[:-200], "--change", last["version"])
        self.assertEqual("saved", self.rule("z")[0][0]["state"])
        self.rule("--retire", last["version"], "Too long")
        self.assertEqual("saved", self.rule("x" * 3000)[0][0]["state"])

    def test_a_long_rule_is_never_cut(self):
        self.rule("Only blue. " * 700)
        rule, = self.one("read")["rule_texts"]
        self.assertEqual("Only blue. " * 700, rule["text"])


class SimilarInTheStoreTest(SearchCase):
    def similar(self, text, **options):
        return [one["text"] for one in self.add(text, **options)[0].get("similar", [])]

    def test_three_with_at_least_half_of_the_words_are_shown_the_most_words_first(self):
        self.add("The ferry is blue.", "A ferry leaves at nine.", "At seven the ferry leaves.", "The harbor opens at seven.",
                 "The ferries leave the harbor at seven, or later.")
        self.assertEqual(["The ferries leave the harbor at seven, or later.", "At seven the ferry leaves.",
                          "A ferry leaves at nine."], self.similar("The ferry leaves the harbor at seven"))
        self.assertEqual(6, len(self.fields()) - 1)
        # One of three words is less than half, and a word that is there again is still one word.
        self.assertEqual([], self.similar("The crane is blue and heavy"))
        self.assertEqual(["The harbor opens at seven."], self.similar("Crane, crane, crane, harbor")[:1])

    def test_one_out_of_use_stands_among_the_three_by_its_words_and_once_after_it_came_back(self):
        *_, best = self.add("A ferry leaves.", "One ferry leaves late.", "Some ferry leaves early.", "The green ferry leaves.")
        gone = self.saved(self.member, "retire_fact", item=best["item"], version=best["version"], reason="Sold", rules=[])
        shown = self.add("The green ferry leaves")[0]["similar"]
        self.assertEqual((3, best["item"], "Sold"), (len(shown), shown[0]["id"], shown[0]["out_of_use"]))
        self.saved(self.member, "change_fact", item=best["item"], version=gone["version"], text="The green tug", rules=[])
        shown = [one["id"] for one in self.add("A green tug")[0]["similar"]]
        self.assertEqual((best["item"], 1), (shown[0], shown.count(best["item"])))

    def test_the_same_sentence_is_never_saved_twice(self):
        """Whatever it is made of. A sentence of common words alone has no others that could count."""
        for text in ("It is what it is", "Паром отходит в семь", "渡轮七点出发", "تغادر العبارة في السابعة", "नौका सात बजे जाती है",
                     "Cafe\u0301 cre\u0300me", 'He said "45" AND NOT 46', "x_y", "harbor " * 300, " ".join(map(str, range(300)))):
            with self.subTest(text[:20]):
                self.assertNotIn(text, self.similar(text))
                again = self.send(self.member, "add_fact", text=text, rules=[])
                self.assert_refused(again, "this fact is there already")
                self.assertEqual([text], [one["text"] for one in again["current"].values()])

    def test_the_same_sentence_comes_first_among_those_that_hold_as_many_of_its_words(self):
        """Or three others would hide it."""
        longer = "The red crane at the pier is new", "A red pier needs a coat of paint", "The pier got a red lamp"
        shorter = "pier red", "red pier", "Red: pier"
        for name, others in (("longer", longer), ("shorter", shorter)):
            for is_in_use in (True, False):
                with self.subTest(name, is_in_use=is_in_use):
                    ids = self.store.add_project(f"{name}-{is_in_use}", "Ada", "desk")
                    sender = ids[MEMBER]
                    self.ways[sender] = FOLDER
                    *_, same = self.add(*others, "The pier is red", sender=sender)
                    if not is_in_use:
                        self.saved(sender, "retire_fact", item=same["item"], version=same["version"], reason="x", rules=[])
                    shown = self.store.search.similar(ids["project"], "The pier is red", "")
                    self.assertEqual((3, (same["item"], "by words")), (len(shown), shown[0]))

    def test_among_those_that_hold_as_many_words_the_shortest_comes_first(self):
        self.add("The red crane at the pier is new", "The pier got a red lamp", "A red pier")
        self.assertEqual(["A red pier", "The pier got a red lamp", "The red crane at the pier is new"],
                         self.similar("The pier is red"))

    def test_a_text_without_a_word_is_saved_like_any_other(self):
        for text in ("!!!", "_", "\u2713"):
            with self.subTest(text):
                self.assertEqual([], self.similar(text))

    def test_a_word_whose_signs_come_in_parts_is_the_same_word(self):
        """Whichever of the two forms the older fact has, and it is shown as it was saved."""
        for word in ("Müller", "ガラス", "서울"):
            in_parts = unicodedata.normalize("NFD", word)
            for older, newer in ((word, in_parts), (in_parts, word), (in_parts, in_parts)):
                with self.subTest(ascii(older), newer=ascii(newer)):
                    sender = self.store.add_project(f"{ascii(older)} {ascii(newer)}", "Ada", "desk")[MEMBER]
                    self.ways[sender] = FOLDER
                    self.add(older, sender=sender)
                    self.assertEqual([older], self.similar(f"{newer} again", sender=sender))

    def test_common_words_make_nothing_similar(self):
        self.add("What is the plan for the day?")
        self.assertEqual([], self.similar("What is the price of the ferry?"))

    def test_of_a_long_text_the_first_hundred_words_count(self):
        self.add(" ".join(f"early{number}" for number in range(50)), " ".join(f"late{number}" for number in range(500)))
        long = " ".join([*(f"early{number}" for number in range(100)), *(f"late{number}" for number in range(500))])
        self.assertEqual([" ".join(f"early{number}" for number in range(50))], self.similar(long))

    def test_nothing_of_another_project_and_nothing_twice(self):
        other = self.store.add_project("secret", "Ada", "desk")[MEMBER]
        self.ways[other] = FOLDER
        hidden, gone = self.add("The ferry leaves at seven", "The ferry leaves at eight", sender=other)
        self.saved(other, "retire_fact", item=gone["item"], version=gone["version"], reason="x", rules=[])
        self.assertEqual([], self.similar("The ferry leaves at nine"))
        self.assertEqual(["The ferry leaves at nine"], self.similar("The ferry leaves at ten"))

    def test_with_the_model_the_same_meaning_comes_behind_the_same_words(self):
        self.add("The ferry leaves at seven")
        self.assertEqual([], self.similar("Departure of the boat"))
        self.switch_on()
        shown = self.add("The ferry departs")[0]["similar"]
        self.assertEqual([("The ferry leaves at seven", "by words"), ("Departure of the boat", "by meaning")],
                         [(one["text"], one["found"]) for one in shown])

    def test_nobody_waits_for_the_model_when_three_with_the_same_words_are_there(self):
        self.add(*(f"The ferry leaves at {hour}" for hour in ("six", "seven", "eight")))
        self.switch_on()
        asked = list(self.store.search.model.texts)
        self.assertEqual(3, len(self.similar("The ferry leaves at nine")))
        self.assertEqual(asked, self.store.search.model.texts)


class WhatElseIsThereTest(SearchCase):
    """What a search says besides its hits."""

    def finished(self, title, result, sender=None):
        sender = sender or self.member
        task = self.saved(sender, "add_task", title=title, rules=[])["task"]
        claim = self.saved(sender, "claim", task=task, rules=[])["claim"]
        return self.saved(sender, "finish", claim=claim, result=result, rules=[])["task"]

    def ask_for_all(self, text, sender=None):
        return self.send(sender or self.member, "search_all", text=text)

    def test_it_says_how_many_other_facts_hold_one_of_the_words_and_all_shows_them(self):
        self.add(*(f"Pier {number} is painted." for number in range(8)), "The ferry leaves at seven.")
        answer, everything = self.ask("the pier"), self.ask_for_all("the pier")
        self.assertEqual((3, 5), (len(answer["hits"]), answer["more_facts"]))
        self.assertEqual(answer["hits"], everything["hits"][:3])
        self.assertEqual({f"Pier {number} is painted." for number in range(8)}, {hit["text"] for hit in everything["hits"]})
        self.assertEqual(8, len(everything["hits"]))
        for full in (everything, self.ask("ferry"), self.ask("museum"), self.ask("!!!"), self.ask_for_all("museum")):
            self.assertNotIn("more_facts", full)

    def test_with_the_model_it_counts_those_that_hold_a_word_and_are_not_shown(self):
        self.add("The ferry leaves at seven.", *(f"A boat {number} has a red sail and a new mast." for number in range(6)))
        self.switch_on()
        answer, everything = self.ask("departure of the boat"), self.ask_for_all("departure of the boat")
        shown = [(hit["id"], hit["found"]) for hit in everything["hits"]]
        self.assertEqual([(hit["id"], hit["found"]) for hit in answer["hits"]], shown[:len(answer["hits"])])
        self.assertEqual("by meaning", answer["hits"][0]["found"])
        self.assertEqual(7, len(answer["hits"]) + answer["more_facts"])
        self.assertEqual((7, 7), (len(shown), len({item for item, _ in shown})))

    def test_a_finished_task_is_found_by_its_title_and_by_its_result(self):
        task = self.finished("Look at the crane", "The brake was worn, and Mira changed it")
        for question in ("crane", "Who changed the brake?"):
            with self.subTest(question):
                answer = self.ask(question)
                self.assertEqual([], answer["hits"])
                one, = answer["finished_tasks"]
                self.assertEqual({"id": task, "title": "Look at the crane", "state": "done",
                                  "result": "The brake was worn, and Mira changed it"},
                                 {name: one[name] for name in one if name != "date"})
                self.assertEqual(self.fields()[f"task:{task}"]["date"], one["date"])
        self.assertNotIn("finished_tasks", self.ask("ferry"))

    def test_a_task_that_is_not_finished_is_not_among_them(self):
        task = self.saved(self.member, "add_task", title="Paint the crane", rules=[])["task"]
        self.assertNotIn("finished_tasks", self.ask("crane"))
        claim = self.claim(task)
        self.assertNotIn("finished_tasks", self.ask("crane"))
        self.saved(self.member, "release", claim=claim, handoff="The crane is half red")
        self.assertNotIn("finished_tasks", self.ask("crane"))

    def test_two_stand_there_with_the_number_of_the_others_and_all_shows_them(self):
        tasks = {self.finished(f"Look at crane {number}", "All is well") for number in range(5)}
        best = self.finished("Look at the crane", "The crane has a new hook, the old crane hook broke")
        answer, everything = self.ask("crane hook"), self.ask_for_all("crane hook")
        self.assertEqual((best, 2, 4), (answer["finished_tasks"][0]["id"], len(answer["finished_tasks"]), answer["more_finished_tasks"]))
        self.assertEqual({best, *tasks}, {task["id"] for task in everything["finished_tasks"]})
        self.assertEqual(answer["finished_tasks"], everything["finished_tasks"][:2])
        self.assertNotIn("more_finished_tasks", everything)

    def test_a_long_result_is_cut_and_says_so(self):
        for length, is_cut in ((500, False), (501, True), (10_000, True)):
            with self.subTest(length):
                task = self.finished(f"Count {length}", "ü" * length)
                shown, = self.ask(str(length))["finished_tasks"]
                self.assertEqual("ü" * min(length, 500), shown["result"])
                self.assertEqual(is_cut, "cut" in shown)
                if is_cut:
                    self.assertIn(str(length), shown["cut"])
                    self.assertIn(f"read {task}", shown["cut"])

    def test_finished_tasks_and_facts_out_of_use_take_no_place_from_a_fact_and_change_no_score(self):
        self.add(*(f"The pier {number} needs paint." for number in range(4)), "The pier needs a new pier post.", "No crane.")
        rows = "SELECT item, bm25(found) FROM found WHERE found MATCH 'pier OR post' ORDER BY item"
        scores, hits = [tuple(row) for row in self.store._all(rows)], self.ask("pier post")["hits"]
        for number in range(10):
            self.finished(f"Pier post {number}", "pier post pier post")
            gone, = self.add(f"The pier post {number} is loose.")
            self.saved(self.member, "retire_fact", item=gone["item"], version=gone["version"], reason="Repaired", rules=[])
        self.assertEqual(scores, [tuple(row) for row in self.store._all(rows)])
        answer = self.ask("pier post")
        self.assertEqual((hits, 2), (answer["hits"], answer["more_facts"]))
        self.assertEqual((2, 8), (len(answer["finished_tasks"]), answer["more_finished_tasks"]))
        self.assertNotIn("loose", str(self.ask_for_all("pier post loose")))

    def test_a_finished_task_is_never_similar_to_a_fact(self):
        self.finished("The ferry leaves at seven", "The ferry leaves at seven")
        answer, = self.add("The ferry leaves at seven")
        self.assertNotIn("similar", answer)

    def test_nothing_of_another_project_is_shown_or_counted(self):
        other = self.store.add_project("secret", "Ada", "desk")[MEMBER]
        self.ways[other] = FOLDER
        self.add(*(f"The hidden pier {number}" for number in range(5)), sender=other)
        for number in range(3):
            self.finished(f"Hidden pier {number}", "It is hidden", other)
        for answer in (self.ask("hidden pier"), self.ask_for_all("hidden pier")):
            self.assertEqual({"state", "number", "note", "hits"}, set(answer))
            self.assertEqual([], answer["hits"])
        self.assertEqual((5, 3), tuple(len(self.ask_for_all("hidden pier", other)[name]) for name in ("hits", "finished_tasks")))


class OutOfUseOnTheSecondMachineTest(ReadCase):
    options = {"is_linked": True}

    def test_a_chat_there_retires_and_is_told_as_one_here(self):
        key = self.world.new_key(self.owner)
        self.world.start()
        here, there = self.world.chat(self.member, "here"), self.world.chat(key, "there")
        for chat in (here, there):
            chat.read()
        fact = here.ask("add_fact", text="The pier is red")
        there.read([fact["item"]])
        here.read([fact["item"]])
        self.assertEqual("saved", there.ask("retire_fact", item=fact["item"], version=fact["version"], reason="Sold")["state"])
        told, = here.read()["changed_facts"]
        self.assertEqual("Sold", told["out_of_use"])
        self.assertEqual([], there.search("pier")["hits"])
        similar, = there.ask("add_fact", text="The pier is blue")["similar"]
        self.assertEqual((fact["item"], "Sold"), (similar["id"], similar["out_of_use"]))
        for chat in (here, there):
            self.assertEqual([("here", "desk"), ("there", "laptop")], [
                (one["written_by"]["chat"], one["written_by"]["machine"]) for one in chat.history(fact["item"])["history"]])


class OutOfUseInTheStoreTest(StoreCase):
    def test_a_finished_task_has_the_date_of_its_end(self):
        task = self.saved(self.member, "add_task", title="Paint the pier", rules=[])["task"]
        claim = self.saved(self.member, "claim", task=task, rules=[])["claim"]
        with mock.patch.object(store_module, "now", lambda: "2046-12-27T00:00:00+00:00"):
            self.saved(self.member, "finish", claim=claim, result="Red", rules=[])
        self.assertEqual("2046-12-27T00:00:00+00:00", self.fields()[f"task:{task}"]["date"])

    def test_each_version_and_each_entry_knows_which_chat_wrote_it(self):
        far = self.add_key()
        fact = self.saved(self.member, "add_fact", text="One", rules=[], chat="chat-1")
        about = {"item": fact["item"], "rules": []}
        fact = self.saved(far, "change_fact", **about, version=fact["version"], text="Two", chat="chat-2")
        fact = self.saved(self.member, "retire_fact", **about, version=fact["version"], reason="Sold", chat="chat-3")
        wrote = [(self.member, "chat-1"), (far, "chat-2"), (self.member, "chat-3")]
        rows = self.store._all("SELECT key, chat FROM versions WHERE item=? ORDER BY rowid", fact["item"])
        self.assertEqual(wrote, [tuple(row) for row in rows])
        entries = [json.loads(entry["content"]) for entry in self.entries()[-3:]]
        self.assertEqual(wrote, [(entry["key"], entry["chat"]) for entry in entries])
        self.assertNotIn("chat-3", json.dumps([fact, self.fields()]))

    def test_nothing_expires_merges_or_goes_away_by_itself(self):
        """Two say the same, and each older version is there too, also twenty years and a new start later."""
        def everything():
            versions = self.store.connection.execute("SELECT * FROM versions ORDER BY rowid").fetchall()
            return self.fields(), [tuple(row) for row in versions], [tuple(row) for row in self.entries()]

        first, _ = (self.saved(self.member, "add_fact", text=text, rules=[]) for text in ("The pier is red", "The pier is red."))
        self.saved(self.member, "change_fact", item=first["item"], version=first["version"], text="The pier is blue", rules=[])
        self.saved(self.owner, "add_rule", text="Only blue")
        before = everything()
        self.store.close()
        with mock.patch.object(store_module, "now", lambda: "2046-12-27T00:00:00+00:00"):
            self.store = Store(self.folder / "main.db", 60)
            self.assertEqual(2, len(self.send(self.member, "search", text="pier")["hits"]))
            self.saved(self.member, "add_fact", text="The pier is red", rules=self.rules())
            after = everything()
        self.assertEqual(before[0], {name: after[0][name] for name in before[0]})
        self.assertEqual(len(before[0]) + 1, len(after[0]))
        self.assertEqual(before[1:], (after[1][:-1], after[2][:-1]))

    def test_what_the_command_never_sends_is_refused_too(self):
        fact = self.saved(self.member, "add_fact", text="The pier is red", rules=[])
        rule = self.saved(self.owner, "add_rule", text="Only blue")
        rules = self.rules()
        about = {name: rule[name] for name in ("item", "version")}
        self.assert_refused(self.send(self.member, "retire_rule", **about, reason="x"), "only the project's owner")
        self.assert_refused(self.send(self.member, "retire_fact", **about, reason="x", rules=rules), "does not exist")
        about_fact = {name: fact[name] for name in ("item", "version")}
        self.assert_refused(self.send(self.owner, "retire_rule", **about_fact, reason="x"), "does not exist")
        self.assert_refused(self.send(self.member, "retire_fact", **about_fact, reason="x", rules=[]), "rules changed")
        before = self.fields()
        retired = self.saved(self.owner, "retire_rule", **about, reason="Every color goes")
        self.assertEqual(before.keys() - {f"rule:{rule['item']}"}, self.fields().keys())
        about["version"] = retired["version"]
        self.assert_refused(self.send(self.owner, "change_rule", **about, text="x"), "add it again")
        self.assert_refused(self.send(self.owner, "retire_rule", **about, reason="x"), "out of use already")


if __name__ == "__main__":
    unittest.main()
