"""The requests of form 2 and what they save: subjects, proofs, links, and what a task says beside its title."""

import json
import secrets
import unittest

from test_shared_search import StandIn
from test_shared_store import StoreCase

import store as store_module
from backup import check_entries
from chat import EMPTY
from store import FOLDER, MEMBER, OWNER

LONG = "x" * 301


class FieldsCase(StoreCase):
    def send(self, sender, op, /, *, chat="chat-1", request_id=None, form=2, **fields):
        request_id = request_id or secrets.token_hex(16)
        more = {**({"rules": self.rules()} if "rules" in store_module.OPERATIONS[op][1] else {}),
                **(EMPTY.get(op, {}) if form == 2 else {})}
        body = json.dumps({"form": form, "request": request_id, "chat": chat, "op": op, **more, **fields}).encode()
        return self.store.handle(sender, self.ways[sender], request_id, body)

    def text(self, answer):
        """What this answer shows of its text or its task."""
        shown, = answer["current"].values()
        return shown

    def fact(self, text="The pier is red", **fields):
        return self.saved(self.member, "add_fact", text=text, **fields)

    def change(self, old, text="The pier is blue", **fields):
        return self.send(self.member, "change_fact", item=old["item"], version=old["version"], text=text, **fields)

    def retire(self, old, **fields):
        return self.send(self.member, "retire_fact", item=old["item"], version=old["version"], reason="It is gone", **fields)

    def history(self, item):
        return self.send(self.member, "history", item=item)["history"]

    def subjects(self):
        return [row["name"] for row in self.store._all("SELECT name FROM subjects WHERE project=? ORDER BY name", self.project)]

    def waiting(self):
        return [tuple(row) for row in self.store._all("SELECT text, item, project FROM waiting ORDER BY rowid")]


class FormTest(FieldsCase):
    def test_a_request_of_form_1_counts_and_what_it_does_not_know_is_empty(self):
        old = self.saved(self.member, "add_fact", form=1, text="The pier is red")
        new = self.fact("The pier is wide")
        self.assertEqual({"id", "kind", "version", "text", "date", "proof"}, set(self.text(old)))
        self.assertEqual(set(self.text(old)), set(self.text(new)))
        self.assertEqual("read", self.send(self.member, "overview", form=1)["state"])
        self.saved(self.member, "retire_fact", form=1, item=old["item"], version=old["version"], reason="It is gone")
        self.saved(self.member, "add_task", form=1, title="Paint the pier")

    def test_a_change_of_form_1_keeps_the_subjects_and_the_links_that_it_does_not_know(self):
        reason = self.fact("The paint is cheap")
        old = self.fact(about="paint", new_subjects=["paint"], because={reason["item"]: reason["version"]})
        new = self.saved(self.member, "change_fact", form=1, item=old["item"], version=old["version"], text="Blue")
        self.assertEqual(("paint", {reason["item"]: reason["version"]}),
                         tuple(self.text(new)[name] for name in ("about", "because")))

    def test_each_form_has_exactly_its_own_fields(self):
        self.assert_refused(self.send(self.member, "add_fact", form=1, text="x", proof="a letter"), "wrong fields")
        for op, empty in EMPTY.items():
            role, names = store_module.OPERATIONS[op]
            whole = {**{name: [] if name == "rules" else "x" for name in names}, **empty}
            for name in empty:
                with self.subTest(op=op, name=name):
                    request = secrets.token_hex(16)
                    body = {"form": 2, "request": request, "chat": "c", "op": op,
                            **{one: value for one, value in whole.items() if one != name}}
                    answer = self.store.handle(self.member, FOLDER, request, json.dumps(body).encode())
                    self.assert_refused(answer, "wrong fields")

    def test_a_value_of_another_kind_is_refused(self):
        for op, name, value in (
                ("overview", "known", {"a": 1}), ("overview", "known", ["a"]), ("overview", "since", True),
                ("overview", "since", None), ("overview", "all_tasks", 1), ("add_fact", "about", None),
                ("add_fact", "new_subjects", "paint"), ("add_fact", "new_subjects", [1]), ("add_fact", "proof", 5),
                ("add_fact", "because", ["a"]), ("change_fact", "about", ["paint"]), ("retire_fact", "replaced_by", "a"),
                ("add_task", "looked_at", "5"), ("add_task", "looked_at", True), ("drop_task", "replaced_by", {})):
            with self.subTest(op=op, name=name, value=value):
                names = store_module.OPERATIONS[op][1] - {"rules"}
                answer = self.send(self.member, op, **{**dict.fromkeys(names, "x"), name: value})
                self.assert_refused(answer, f"wrong value for {name}")

    def test_what_a_line_holds_is_one_line_of_at_most_300_characters(self):
        for op, name, fields in (("add_fact", "proof", {"text": "x"}), ("add_task", "issue", {"title": "x"}),
                                 ("add_task", "done_when", {"title": "x"})):
            for value, reason in (("a\nb", "one line"), ("a\n", "one line"), (LONG, "300 characters"), ("  ", "is empty")):
                with self.subTest(name=name, value=value[:5]):
                    self.assert_refused(self.send(self.member, op, **fields, **{name: value}), reason)
            self.saved(self.member, op, **fields, **{name: LONG[1:]})

    def test_a_repeat_of_form_2_gets_its_saved_answer(self):
        request = {"request_id": "a" * 32, "text": "The pier is red", "proof": "the letter of 3 May"}
        self.assertEqual(self.saved(self.member, "add_fact", **request), self.send(self.member, "add_fact", **request))


class SubjectTest(FieldsCase):
    def test_subjects_are_saved_as_one_sorted_line_and_a_new_one_comes_on_the_list_of_its_project(self):
        first = self.fact(about="reports,login", new_subjects=["reports", "login"])
        self.assertEqual("login, reports", self.text(first)["about"])
        self.assertEqual("billing, login", self.text(self.fact("Two", about="login", new_subjects=["billing"]))["about"])
        self.assertEqual("login", self.text(self.fact("Three", about=" login , login"))["about"])
        self.assertEqual(["billing", "login", "reports"], self.subjects())

    def test_a_subject_that_is_not_on_the_list_is_refused_with_the_list(self):
        self.fact(about="", new_subjects=["login", "reports"])
        answer = self.send(self.member, "add_fact", text="x", about="login,log-in")
        self.assert_refused(answer, "log-in")
        self.assertIn("login, reports", answer["reason"])
        self.assert_refused(self.send(self.member, "add_task", title="x", about="pier"), "login, reports")
        self.assertEqual(["login", "reports"], self.subjects())

    def test_the_limits_of_a_subject_of_a_text_and_of_a_project(self):
        for name in ("a", "Login", "log in", "x" * 31, "größe", "a_b", ""):
            with self.subTest(name):
                self.assert_refused(self.send(self.member, "add_fact", text="x", new_subjects=[name]), "2 to 30 small letters")
        self.saved(self.member, "add_fact", text="x", new_subjects=["ab", "x" * 30, "a-1"])
        self.assert_refused(self.send(self.member, "add_fact", text="x", about="ab,a-1", new_subjects=["cd", "ef"]), "at most 3")
        for number in range(0, 37, 3):
            self.fact(f"Fact {number}", new_subjects=[f"subject-{one}" for one in range(number, min(number + 3, 37))])
        self.assert_refused(self.send(self.member, "add_fact", text="x", new_subjects=["one-more"]), "at most 40")
        self.fact("An old one", new_subjects=["ab"])
        self.assertEqual(40, len(self.subjects()))

    def test_a_refused_request_puts_no_subject_on_the_list(self):
        self.assert_refused(self.send(self.member, "add_decision", text="x", new_subjects=["login"]), "proof")
        self.assert_refused(self.send(self.member, "add_fact", text="x", new_subjects=["login"], because={"a": "b"}), "exist")
        self.assertEqual([], self.subjects())

    def test_a_change_keeps_the_subjects_unless_it_names_others(self):
        fact = self.fact(new_subjects=["login", "reports"])
        kept = self.saved(self.member, "change_fact", item=fact["item"], version=fact["version"], text="Two")
        self.assertEqual("login, reports", self.text(kept)["about"])
        other = self.change(kept, about="login", new_subjects=["billing"])
        self.assertEqual("billing, login", self.text(other)["about"])
        self.assertEqual("reports", self.text(self.change(other, new_subjects=["reports"]))["about"])
        away = self.change(self.change(self.fact("Four", about="login"), "Five"), "Six", about="")
        self.assertNotIn("about", self.text(away))
        self.assertEqual("login", self.text(self.retire(self.fact("Seven", about="login")))["about"])

    def test_the_same_name_in_two_projects_is_on_two_lists(self):
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER}
        self.fact(new_subjects=["login"])
        self.assert_refused(self.send(other[MEMBER], "add_fact", rules=[], text="x", about="login"), "not on the list")


class SameSubjectTest(FieldsCase):
    def similar(self, text="Refunds take a week", **fields):
        return [(one.get("text", one.get("out_of_use")), one["found"]) for one in self.fact(text, **fields).get("similar", ())]

    def test_similar_ends_with_the_newest_of_the_same_subject_and_each_says_how_it_was_found(self):
        self.fact("Invoices go out on Monday", new_subjects=["billing"])
        self.fact("The invoice shows the tax", about="billing", new_subjects=["reports"])
        self.fact("Every report is a PDF", about="reports")
        self.fact("The bridge opens at noon", new_subjects=["bridge"])
        self.assertEqual([], self.similar("Dana has the key"))
        self.assertEqual([("Every report is a PDF", "by subject"), ("The invoice shows the tax", "by subject"),
                          ("Invoices go out on Monday", "by subject")], self.similar(about="billing,reports"))
        self.assertEqual([("Invoices go out on Monday", "by words"), ("Refunds take a week", "by subject"),
                          ("The invoice shows the tax", "by subject")],
                         self.similar("Invoices go out on Friday", about="billing"))

    def test_of_the_same_subject_only_those_in_use_and_of_this_project_are_shown(self):
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER}
        self.saved(other[MEMBER], "add_fact", rules=[], text="Hidden", new_subjects=["billing"])
        self.retire(self.fact("Invoices go out on Monday", new_subjects=["billing"]))
        self.fact("Old bills lie in the cellar", new_subjects=["old-billing"])
        self.assertEqual([], self.similar(about="billing"))

    def test_the_same_text_comes_first_whatever_its_subjects_are(self):
        self.fact("Red pier")
        self.fact("The pier is red", new_subjects=["paint", "harbor", "colors"])
        decision = self.saved(self.member, "add_decision", text="The pier is red", proof="chat of Ada")
        self.assertEqual("The pier is red", decision["similar"][0]["text"])

    def test_an_answer_from_before_the_update_still_shows_what_was_similar(self):
        old = self.fact("The pier is red")
        request = {"request_id": "a" * 32, "text": "The pier is blue"}
        self.fact(**request)
        kept = json.loads(self.store._one("SELECT answer FROM requests WHERE request=?", "a" * 32)["answer"])
        self.store._run("UPDATE requests SET answer=? WHERE request=?",
                        json.dumps({**kept, "similar": [old["item"]]}), "a" * 32)
        shown, = self.fact(**request)["similar"]
        self.assertEqual((old["item"], "by words"), (shown["id"], shown["found"]))


class SubjectSearchTest(FieldsCase):
    def found(self, words):
        return [hit["text"] for hit in self.send(self.member, "search", text=words)["hits"]]

    def test_a_text_is_found_by_its_subjects_as_they_are_now(self):
        fact = self.fact(new_subjects=["harbor-works"])
        self.assertEqual(["The pier is red"], self.found("harbor works"))
        fact = self.change(fact, new_subjects=["paint"])
        self.assertEqual(([], ["The pier is blue"]), (self.found("harbor works"), self.found("paint")))
        self.assertEqual("saved", self.change(fact, about="")["state"])
        self.assertEqual([], self.found("paint"))

    def test_the_model_reads_the_text_without_its_subjects(self):
        self.store.search.model = StandIn()
        self.fact(new_subjects=["paint"])
        self.store.search.read_in_one()
        self.assertEqual("The pier is red", self.store.search.model.texts[-1])

    def test_an_overview_names_the_subjects_of_its_project_in_one_line(self):
        self.assertNotIn("subjects", self.send(self.member, "overview"))
        self.fact(new_subjects=["reports", "billing"])
        self.fact("Two", new_subjects=["login"])
        self.assertEqual("billing, login, reports", self.send(self.member, "overview")["subjects"])


class DecisionTest(FieldsCase):
    def decide(self, text="Dogs may come aboard", **fields):
        return self.saved(self.member, "add_decision", text=text, **{"proof": "chat of Ada, 3 May", **fields})

    def test_a_decision_is_read_found_changed_and_taken_out_of_use_like_a_fact(self):
        one = self.decide()
        name = f"decision:{one['item']}"
        self.assertEqual(("decision", "chat of Ada, 3 May"), tuple(one["current"][name][part] for part in ("kind", "proof")))
        self.assertEqual({name}, self.send(self.member, "read", ids=[one["item"]])["fields"].keys())
        self.assertIn(name, self.send(self.member, "read_all")["fields"])
        overview = self.send(self.member, "overview")
        self.assertEqual(({one["item"]: one["version"]}, 1), (overview["facts"], overview["facts_in_use"]))
        self.assertEqual((0, 1, 0, []), self.store.for_new_chats("harbor", 5))
        self.assertEqual(["decision"], [hit["kind"] for hit in self.send(self.member, "search", text="dogs")["hits"]])
        self.assertEqual([one["item"]], [fact["id"] for fact in self.fact("Dogs may come")["similar"]])
        two = self.change(one, "Dogs stay ashore", proof="chat of Ada, 4 May")
        away = self.retire(two, proof="chat of Ada, 5 May")
        self.assertEqual(["saved", "saved"], [two["state"], away["state"]])
        self.assertEqual("It is gone", away["current"][name]["out_of_use"])
        self.assertEqual(one["item"], self.fact("Dogs stay")["similar"][0]["id"])
        self.assertEqual([f"chat of Ada, {day} May" for day in (3, 4, 5)], [one["proof"] for one in self.history(one["item"])])

    def test_a_decision_needs_a_proof_each_time(self):
        self.assert_refused(self.send(self.member, "add_decision", text="Dogs may come"), "needs a proof")
        one = self.decide()
        self.assert_refused(self.change(one), "needs a proof")
        self.assert_refused(self.retire(one), "needs a proof")
        old = self.send(self.member, "change_fact", form=1, item=one["item"], version=one["version"], text="x")
        self.assert_refused(old, "needs a proof")

    def test_a_proof_holds_only_for_the_version_it_came_with(self):
        one = self.fact(proof="the letter of 3 May")
        self.assertEqual("the letter of 3 May", self.text(one)["proof"])
        two = self.change(one)
        self.assertIsNone(self.text(two)["proof"])
        self.assertEqual(["the letter of 3 May", None], [version.get("proof") for version in self.history(one["item"])])

    def test_a_fact_in_use_without_a_proof_says_so_wherever_it_is_shown(self):
        one, rule = self.fact(), self.saved(self.owner, "add_rule", text="Paint in May")
        item, request = one["item"], {"item": one["item"], "version": "x", "text": "y"}
        for shown in (one["current"], self.send(self.member, "read", ids=[item])["fields"],
                      self.send(self.member, "read_all")["fields"], self.send(self.member, "change_fact", **request)["current"]):
            self.assertIsNone(shown[f"fact:{item}"]["proof"])
        self.assertIsNone(self.send(self.member, "search", text="pier")["hits"][0]["proof"])
        self.assertIsNone(self.fact("The pier is wide")["similar"][0]["proof"])
        self.assertNotIn("proof", self.text(rule))
        self.assertNotIn("proof", self.text(self.retire(one)))
        self.assertNotIn('"proof"', " ".join(entry["content"] for entry in self.entries()))

    def test_an_outdated_version_of_a_decision_is_refused_with_the_new_text(self):
        one = self.decide()
        self.change(one, "Dogs stay ashore", proof="chat of Ada, 4 May")
        late = self.change(one, "Dogs may swim", proof="chat of Ben, 4 May")
        self.assert_refused(late, "this decision was changed since you read it")
        self.assertEqual("Dogs stay ashore", self.text(late)["text"])


class LinkTest(FieldsCase):
    def test_a_text_names_what_it_rests_on_and_a_new_version_takes_that_along(self):
        rule, fact = self.saved(self.owner, "add_rule", text="Paint in May"), self.fact("The paint is cheap")
        because = {one["item"]: one["version"] for one in (rule, fact)}
        one = self.fact(because=because)
        self.assertEqual(because, self.text(one)["because"])
        self.change(fact, "The paint is dear")
        two = self.change(one)
        self.assertEqual(because, self.text(two)["because"])
        three = self.change(two, because={rule["item"]: rule["version"]})
        self.assertEqual({rule["item"]: rule["version"]}, self.text(three)["because"])
        self.assertEqual({rule["item"]: rule["version"]}, self.text(self.retire(three))["because"])
        self.assertEqual([2, 2, 1, 1], [len(version["because"]) for version in self.history(one["item"])])

    def test_a_link_to_another_version_than_the_newest_is_refused_with_the_new_text(self):
        reason, fact = self.fact("The paint is cheap"), self.fact()
        self.change(reason, "The paint is dear")
        old = {reason["item"]: reason["version"]}
        for answer in (self.send(self.member, "add_fact", text="x", because=old), self.change(fact, because=old),
                       self.retire(fact, replaced_by=old)):
            self.assert_refused(answer, "this fact was changed since you read it")
            self.assertEqual("The paint is dear", self.text(answer)["text"])

    def test_a_link_to_nothing_or_to_itself_is_refused(self):
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER}
        hidden = self.saved(other[MEMBER], "add_fact", rules=[], text="Hidden")
        fact = self.fact()
        for named in ({"a" * 32: "b" * 32}, {hidden["item"]: hidden["version"]}):
            answer = self.send(self.member, "add_fact", text="x", because=named)
            self.assert_refused(answer, "does not exist in this project")
            self.assertNotIn("Hidden", json.dumps(answer))
        itself = {fact["item"]: fact["version"]}
        self.assert_refused(self.change(fact, because=itself), "itself")
        self.assert_refused(self.retire(fact, replaced_by=itself), "itself")

    def test_a_text_out_of_use_shows_what_replaced_it_until_it_is_brought_back(self):
        new, old = self.fact("The pier is wide"), self.fact()
        replaced_by = {new["item"]: new["version"]}
        away = self.retire(old, replaced_by=replaced_by)
        self.assertEqual(replaced_by, self.text(away)["replaced_by"])
        self.assertNotIn("replaced_by", self.text(self.change(away)))

    def test_only_a_text_in_use_can_replace_another_one(self):
        gone, fact = self.retire(self.fact("Two")), self.fact()
        self.assert_refused(self.retire(fact, replaced_by={gone["item"]: gone["version"]}), "out of use itself")


class BuildsOnTest(FieldsCase):
    def on(self, *reasons, text="Paint in May"):
        return self.fact(text, because={one["item"]: one["version"] for one in reasons})

    def test_who_changes_a_text_or_takes_it_out_of_use_sees_what_rests_on_it(self):
        cheap = self.fact("The paint is cheap")
        self.assertNotIn("builds_on_it", self.change(cheap, "The paint is cheap now"))
        cheap = self.fact("The oil is cheap")
        may, june = self.on(cheap), self.on(cheap, text="Oil it in June " + "x" * 200)
        gone = self.on(cheap, text="Oil it twice")
        self.retire(gone)
        other = self.change(self.on(cheap, text="Oil it now"), "Oil it never", because={june["item"]: june["version"]})
        self.assertEqual("saved", other["state"])
        shown = [{"id": june["item"], "kind": "fact", "text": ("Oil it in June " + "x" * 200)[:100]},
                 {"id": may["item"], "kind": "fact", "text": "Paint in May"}]
        dear = self.change(cheap, "The oil is dear")
        self.assertEqual(shown, dear["builds_on_it"])
        self.assertNotIn("more_builds_on_it", dear)
        self.assertEqual(shown, self.retire(dear)["builds_on_it"])

    def test_the_owner_sees_what_rests_on_a_rule(self):
        rule = self.saved(self.owner, "add_rule", text="Paint in May")
        fact = self.on(rule, text="The paint comes in April")
        changed = self.saved(self.owner, "change_rule", item=rule["item"], version=rule["version"], text="Paint in June")
        away = self.saved(self.owner, "retire_rule", item=rule["item"], version=changed["version"], reason="No paint")
        for answer in (changed, away):
            self.assertEqual([fact["item"]], [one["id"] for one in answer["builds_on_it"]])

    def test_ten_are_shown_the_newest_first_and_how_many_more_there_are(self):
        cheap = self.fact("The paint is cheap")
        texts = [self.on(cheap, text=f"Paint {number}")["item"] for number in range(12)]
        answer = self.change(cheap)
        self.assertEqual((texts[:1:-1], 2), ([one["id"] for one in answer["builds_on_it"]], answer["more_builds_on_it"]))

    def test_an_answer_given_again_names_what_rests_on_it_now(self):
        cheap = self.fact("The paint is cheap")
        first = self.change(cheap, "The paint is dear", request_id="a" * 32)
        self.assertNotIn("builds_on_it", first)
        fact = self.on(first)
        again = self.change(cheap, "The paint is dear", request_id="a" * 32)
        self.assertEqual([fact["item"]], [one["id"] for one in again["builds_on_it"]])

    def test_a_text_says_which_reason_has_changed_until_a_new_version_names_it_again(self):
        cheap, wide = self.fact("The paint is cheap"), self.fact("The pier is wide")
        fact = self.on(cheap, wide)
        self.assertNotIn("reason_changed", self.text(fact))
        dear = self.change(cheap, "The paint is dear")

        def shown():
            return self.text({"current": self.send(self.member, "read", ids=[fact["item"]])["fields"]})

        self.assertEqual([cheap["item"]], shown()["reason_changed"])
        again = self.change(fact, "Paint in May", because={dear["item"]: dear["version"], wide["item"]: wide["version"]})
        self.assertNotIn("reason_changed", self.text(again))
        gone = self.retire(dear)
        self.assertEqual([cheap["item"]], shown()["reason_changed"])
        settled = self.change(again, "Paint in May", because={gone["item"]: gone["version"]})
        self.assertNotIn("reason_changed", self.text(settled))
        self.assertNotIn("reason_changed", " ".join(entry["content"] for entry in self.entries()))

    def test_a_similar_one_out_of_use_names_what_replaced_it(self):
        new, old = self.fact("Boats land here"), self.fact("The pier is red")
        self.retire(old, replaced_by={new["item"]: new["version"]})
        shown, = self.fact("The pier is wide")["similar"]
        self.assertEqual({new["item"]: new["version"]}, shown["replaced_by"])


class TaskTest(FieldsCase):
    def test_a_task_says_its_issue_when_it_is_done_and_its_subjects(self):
        fields = {"issue": "pier/works#4", "done_when": "It is dry"}
        task = self.saved(self.member, "add_task", title="Paint", new_subjects=["paint"], **fields)
        shown = self.text(task)
        self.assertEqual({**fields, "about": "paint"}, {name: shown[name] for name in (*fields, "about")})
        in_list, = self.send(self.member, "overview")["tasks"]
        self.assertEqual(("pier/works#4", "paint"), (in_list["issue"], in_list["about"]))
        plain = self.saved(self.member, "add_task", title="Oil the crane")
        self.assertEqual({"id", "title", "state", "handoff", "result", "date", "claim"}, set(self.text(plain)))
        self.assertEqual({"id", "title", "date", "holder", "handoff_waits"},
                         set(self.send(self.member, "overview")["tasks"][1]))

    def test_one_issue_has_one_open_task(self):
        task = self.saved(self.member, "add_task", title="Paint", issue="pier/works#4")["task"]
        again = self.send(self.member, "add_task", title="Paint it", issue="pier/works#4")
        self.assert_refused(again, "this issue has an open task already")
        self.assertEqual(task, self.text(again)["id"])
        other = self.store.add_project("secret", "Ada", "desk")
        self.ways |= {other[MEMBER]: FOLDER}
        self.saved(other[MEMBER], "add_task", rules=[], title="Paint", issue="pier/works#4")
        self.saved(self.member, "finish", claim=self.claim(task), result="done")
        self.saved(self.member, "add_task", title="Paint again", issue="pier/works#4")

    def test_a_dropped_task_keeps_its_handoff_and_shows_its_reason_and_the_same_task(self):
        task, same = (self.saved(self.member, "add_task", title=title)["task"] for title in ("Paint", "Paint it"))
        self.saved(self.member, "release", claim=self.claim(task), handoff="Dana has the key")
        claim = self.claim(task)
        self.assert_refused(self.send(self.member, "drop_task", chat="chat-2", task=task, reason="twice"), "taken")
        self.assert_refused(self.send(self.member, "drop_task", task=task, reason="twice", replaced_by=task), "itself")
        self.assert_refused(self.send(self.member, "drop_task", task=task, reason="twice", replaced_by="a" * 32), "not exist")
        dropped = self.text(self.saved(self.member, "drop_task", task=task, reason="twice", replaced_by=same))
        self.assertEqual(("dropped", "Dana has the key", "twice", same, None),
                         tuple(dropped[name] for name in ("state", "handoff", "result", "replaced_by", "claim")))
        self.assert_refused(self.send(self.member, "renew", claim=claim), "this chat dropped the task itself")
        for op, fields in (("claim", {}), ("drop_task", {"reason": "twice"})):
            self.assert_refused(self.send(self.member, op, task=task, **fields), "this task was dropped")
        overview = self.send(self.member, "overview")
        self.assertEqual(([same], 0), ([one["id"] for one in overview["tasks"]], overview["finished"]))
        self.assertNotIn("finished_tasks", self.send(self.member, "search", text="twice"))

    def test_the_open_tasks_lie_in_a_search_table_of_their_own(self):
        one = self.saved(self.member, "add_task", title="Paint the cafe\u0301", done_when="It is dry")["task"]
        two, three = (self.saved(self.member, "add_task", title=title)["task"] for title in ("Oil", "Tar"))
        self.assertEqual([("Paint the caf\u00e9\nIt is dry", one, self.project), ("Oil", two, self.project),
                          ("Tar", three, self.project)], self.waiting())
        self.saved(self.member, "finish", claim=self.claim(one), result="done")
        self.saved(self.member, "drop_task", task=two, reason="no oil")
        self.assertEqual([three], [item for _, item, _ in self.waiting()])


class EntryTest(FieldsCase):
    def test_the_entries_hold_everything_that_the_tables_hold(self):
        fact = self.fact(new_subjects=["paint"], proof="the letter of 3 May")
        named = {fact["item"]: fact["version"]}
        self.saved(self.member, "add_decision", text="Paint it", proof="chat of Ada", because=named, about="paint")
        self.retire(self.fact("The pier is wet"), replaced_by=named)
        task = self.saved(self.member, "add_task", title="Paint", issue="pier/works#4", done_when="It is dry", about="paint")
        self.saved(self.member, "drop_task", task=task["task"], reason="no paint")
        fields = {}
        for entry in self.entries():
            fields |= json.loads(entry["content"])["fields"]
        in_use = {name: field for name, field in fields.items() if "out_of_use" not in field}
        self.assertEqual(self.saved_fields(), in_use)
        about = {name for field in fields.values() for name in field.get("about", "").split(", ") if name}
        self.assertEqual(self.subjects(), sorted(about))
        check_entries(self.store.connection)


if __name__ == "__main__":
    unittest.main()
