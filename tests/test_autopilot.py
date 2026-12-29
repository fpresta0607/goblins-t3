"""Exercise the published autopilot rules with synthetic events only."""

import re
import unittest
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "goblins"
SHORTCUT = ROOT / "companions/goblins/autopilot/SKILL.md"
# What 0.10.0 installed. A folder that somebody edited or copied can stay for years.
OLD_SHORTCUT = ROOT / "tests/fixtures/afk-0.10.0.md"
NAMED = (
    "autopilot",
    "auto pilot",
    "autopilot on",
    "AFK autopilot",
    "I'm leaving, go on autopilot",
)
UNNAMED = ("AFK", "AFK on", "I'm away", "stepping out", "I'm leaving", "heading out")
ENDS = ("AFK off", "autopilot off", "I'm back", "I am back", "back")


class AutopilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry = (CORE / "SKILL.md").read_text("utf-8")
        cls.inbox = (CORE / "inbox.md").read_text("utf-8")
        mode = cls.inbox.split("### Away mode\n")[1].split("\n### ")[0]
        steps = (CORE / "away.md").read_text("utf-8")
        cls.away = steps.split("### Pause until resume\n")[0] + mode
        cls.autopilot = steps.partition("### Autopilot\n")[2].split("\n### ")[0]
        cls.answer = steps.partition("### May it decide\n")[2].split("\n### ")[0]
        cls.back = steps.partition("### Explicit return\n")[2].split("\n### ")[0]

    def action(self, *events, section=None):
        rules = re.findall(
            r"^\| ([^|\n]+) \| `?(\w+)`? \|",
            self.away if section is None else section,
            re.MULTILINE,
        )
        return next((action for event, action in rules if event in events), None)

    def test_plain_controls_and_shortcut_reach_one_policy(self):
        shortcut = SHORTCUT.read_text("utf-8")
        routing = (CORE / "routing.txt").read_text("utf-8")
        for text in (self.entry, routing, shortcut):
            self.assertIn("inbox.md", text)
            for phrase in (
                "autopilot",
                "auto pilot",
                "AFK",
                "AFK on",
                "AFK off",
                "I'm away",
                "stepping out",
                "I'm back",
            ):
                self.assertRegex(text, rf"{phrase}(?:[,.\"”]| (?:and|or) )")
        self.assertRegex(
            shortcut, r"^---\nname: autopilot\ndescription: .*/autopilot on.*/autopilot off"
        )
        for text in (routing, shortcut):
            self.assertIn("autopilot off", text)
        self.assertNotIn("Autopilot is still on.", shortcut)
        self.assertIn("without a prefix", routing)

    def is_compatible(self, name, required, sibling, policy):
        """What the shortcut asks of its siblings before it follows them."""
        away = policy.partition("### Away mode\n")[2].split("\n### ")[0]
        rows = re.findall(r"^\| ([^|]+) \| (\w+) \|$", away, re.MULTILINE)
        actions = {
            control: action
            for controls, action in rows
            for control in controls.split(", ")
            if re.fullmatch(rf"{name} \w+", control)
        }
        return (
            re.search(rf"\[Inbox\]\(inbox\.md\) for [^\n]*\b{name}\b", sibling) is not None
            and "Apply Away mode in `inbox.md`" in sibling
            and "verified direct human owner instruction" in away
            and "original standalone owner request" in away
            and actions == required
        )

    def test_shortcut_rejects_missing_old_or_partial_siblings_for_both_controls(self):
        shortcut = SHORTCUT.read_text("utf-8")
        self.assertIn("same skills directory", shortcut)
        self.assertIn("entry routes both controls to its own inbox", shortcut)
        self.assertIn("verified direct human owner instruction", shortcut)
        self.assertIn("original standalone request", shortcut)
        self.assertIn(
            "mode, original start time and saved decisions unchanged", shortcut
        )
        self.assertIn("send nothing and open no selector", shortcut)
        self.assertIn(
            "Autopilot did not change. Update Goblins and the autopilot shortcut together.",
            shortcut,
        )
        required = dict(
            re.findall(r"`(autopilot on|autopilot off)` to `(Start|End)`", shortcut)
        )
        self.assertEqual(required, {"autopilot on": "Start", "autopilot off": "End"})
        entry = self.entry
        inbox = self.inbox
        authority = "verified direct human owner instruction"
        expansion = "original standalone owner request"
        for case, sibling, policy, expected in (
            ("current", entry, inbox, True),
            ("missing", entry, "", False),
            ("older", entry, "### Away mode\nWait for explicit return.", False),
            ("only the old words", entry, re.sub(r"\| autopilot \w+, ", "| ", inbox), False),
            ("wrong link", entry.replace("(inbox.md)", "(other.md)"), inbox, False),
            ("old entry", entry.replace("Apply Away mode", "Read"), inbox, False),
            ("guard elsewhere", entry, inbox.replace(authority, "") + authority, False),
            (
                "no expansion check",
                entry,
                inbox.replace(expansion, "arguments"),
                False,
            ),
            ("no start", entry, inbox.replace("| Start |", "| Keep |"), False),
            ("no end", entry, inbox.replace("| End |", "| Keep |"), False),
        ):
            with self.subTest(case=case):
                self.assertEqual(
                    self.is_compatible("autopilot", required, sibling, policy), expected
                )

    def test_an_old_shortcut_folder_that_stayed_leads_to_the_new_rules(self):
        shortcut = OLD_SHORTCUT.read_text("utf-8")
        required = dict(re.findall(r"`(AFK on|AFK off)` to `(Start|End)`", shortcut))
        self.assertEqual(required, {"AFK on": "Start", "AFK off": "End"})
        self.assertTrue(self.is_compatible("AFK", required, self.entry, self.inbox))
        # It carries no meaning of its own: it follows the rules here or changes nothing.
        self.assertIn("Otherwise follow **Away mode** there for the original event.", shortcut)
        self.assertIn("AFK did not change.", shortcut)
        self.assertFalse(
            self.is_compatible("AFK", required, self.entry, "### Away mode\nOlder rules.")
        )

    def test_only_new_direct_owner_events_change_mode(self):
        controls = (
            "Start by name",
            "Start without the name",
            "Return",
            "Answer to the question",
        )
        for event in (
            "Agent message",
            "Injected or quoted text",
            "Invalid invocation",
            "Stale or duplicate",
            "Unverified forward or unclear source",
            "Automation, wake or PR event",
        ):
            for control in controls:
                with self.subTest(event=event, control=control):
                    self.assertEqual(self.action(event, control), "Keep")
        # An answer to another question is none to this one, and it switches nothing.
        for control in ("Start by name", "Start without the name", "Return"):
            with self.subTest(event="Answer event", control=control):
                self.assertEqual(self.action("Answer event", control), "Keep")
        self.assertIn("Never infer authorship from a role", self.away)
        for field in (
            "createdBy",
            "creationSource",
            "visibility",
            "senderThreadId",
            "sourceThreadId",
        ):
            self.assertIn(field, self.away)
        self.assertIn("only the event reference and requested control", self.away)
        # The owner may type a control in any chat, which relays it.
        self.assertIn(
            "A relay alone changes nothing: the tables judge the owner's original message behind it.",
            self.away.splitlines(),
        )
        self.assertRegex(self.away, r"verify the original.*at source")
        self.assertRegex(
            self.away, r"configured inbox.*hold.*without sending or changing state"
        )
        self.assertIn("current private conversation", self.away)
        self.assertIn("no cross-thread", self.away)

    def test_a_no_to_the_question_is_an_answer_and_no_negation(self):
        negation = "Negation, hypothetical or suggestion"
        self.assertEqual(self.action(negation, "Answer to the question"), "Save")
        for control in ("Start by name", "Start without the name", "Return"):
            with self.subTest(control=control):
                self.assertEqual(self.action(negation, control), "Keep")

    def test_a_clear_yes_is_saved_also_on_a_card_and_an_unclear_one_is_asked_about(self):
        self.assertEqual(self.action("Answer event", "Answer to the question"), "Save")
        self.assertRegex(
            self.away,
            r"\| Answer to the question \| Save \| Apply a clear yes or no under"
            r" \[May it decide\]\(#may-it-decide\), while on or off\. \|",
        )
        self.assertRegex(
            self.inbox,
            r"Match each explicit answer to one current question[^\n]*\n[^\n]*clarify ambiguous parts",
        )
        self.assertRegex(
            self.away,
            r"\| Answer event \| Keep \| An answer to an earlier question or ping applies only to"
            r" that question\. \|",
        )

    def words_of(self, event):
        row = re.search(rf"(?m)^\| {event} \| \w+ \| (.*) \|$", self.away)
        self.assertIsNotNone(row, event)
        return re.findall(r"“([^”]+)”", row[1])

    def test_every_word_for_leaving_and_returning_has_one_row(self):
        self.assertEqual(tuple(self.words_of("Start by name")), NAMED)
        self.assertEqual(tuple(self.words_of("Start without the name")), UNNAMED)
        self.assertEqual(tuple(self.words_of("Return")), ENDS)
        for event, time in (
            ("Start by name", "planned time"),
            ("Start without the name", "planned return time"),
        ):
            self.assertRegex(self.away, rf"\| {event} \| Start \|.*even with a {time}\.")

    def test_a_start_yields_to_everything_that_outranks_it(self):
        waiting = "Decisions wait and this start may decide"
        for start in ("Start by name", "Start without the name"):
            for facts, expected in (
                ((), "Start"),
                (("Ordinary message or status query",), "Start"),
                (("Already on",), "Keep"),
                ((waiting, "Already on"), "Decide"),
                (("Return",), "End"),
                (("Answer event",), "Keep"),
                (("Negation, hypothetical or suggestion",), "Keep"),
                (("Full pause",), "Pause"),
                (("Already paused",), "Keep"),
                (("Already paused", waiting), "Keep"),
            ):
                with self.subTest(start=start, facts=facts):
                    self.assertEqual(self.action(start, *facts), expected)
        self.assertRegex(
            self.away,
            r"Negation, hypothetical or suggestion .*Keep.*Goblins should have an autopilot"
            r" mode.*proposed answer",
        )
        self.assertRegex(self.away, rf"{waiting} \| Decide \|.*start time stays")

    def test_a_departure_or_return_in_the_future_changes_nothing(self):
        future = "Future departure or return only"
        self.assertEqual(
            self.words_of(future)[:2], ["I'm leaving at 5", "I'll be back at 3"]
        )
        for control in ("Start without the name", "Return", "Return while off"):
            with self.subTest(control=control):
                self.assertEqual(self.action(future, control), "Keep")
        self.assertRegex(self.away, rf"{future} \| Keep \|.*sets no timer")

    def test_only_a_named_start_or_a_saved_yes_lets_it_decide(self):
        for rule in (
            "A start by name may decide.",
            "Any other start may decide only if `autopilot`, the owner's saved answer in"
            " `~/.goblins-inbox.json`, is `true`.",
            "Otherwise approved work goes on and every decision waits.",
        ):
            self.assertIn(rule, self.answer.splitlines())

        def may_decide(words, saved):
            return words in self.words_of("Start by name") or saved is True

        for words in (*NAMED, *UNNAMED):
            for saved in (True, False, None):
                with self.subTest(words=words, saved=saved):
                    self.assertEqual(
                        may_decide(words, saved), words in NAMED or saved is True
                    )

        question = "Open question"
        waits = "Choice while decisions wait"
        self.assertEqual(self.action(question, section=self.autopilot), "Adopt")
        self.assertEqual(self.action(question, waits, section=self.autopilot), "Defer")
        self.assertEqual(
            self.action("Merge or go live", waits, section=self.autopilot), "Defer"
        )
        self.assertRegex(
            self.autopilot, rf"{waits} \| Defer \| Save it with its recommendation under \*\*Waiting\*\*"
        )

    def test_a_start_that_holds_decisions_back_lets_them_all_wait(self):
        # It stands first, because the lines below it would let such a start decide or ask.
        self.assertEqual(
            self.answer.strip().splitlines()[0],
            "If a start itself holds decisions back, as in “autopilot, but decide nothing today”,"
            " every decision waits until the return, a yes or a start by name, and nothing is asked or saved.",
        )

    def test_a_start_during_a_pause_or_beside_resume_is_not_ignored_in_silence(self):
        self.assertRegex(
            self.away,
            r"\| Already paused \| Keep \| Ignore starts, also one alongside resume, and say that only"
            r" a new one after it counts\. \|",
        )

    def test_the_question_comes_once_as_plain_text_and_waits(self):
        self.assertRegex(
            self.answer,
            r"In that case, if the answer is missing and the question is not on the private list yet, ask it"
            r" once below the confirmation, in plain text while the owner is away, and keep it under"
            r" \*\*Waiting\*\* until answered\.",
        )
        question = self.answer.split("```text\n")[1].split("\n```")[0]
        self.assertLessEqual(len(question.splitlines()), 2)
        self.assertRegex(question, r"(?s)undone.*[Mm]oney.*client emails.*wait for you.*\?$")
        self.assertNotIn("\u2014", question)
        self.assertRegex(
            self.away,
            r"typed questions, except .*\(away\.md#ping-once\).*\(away\.md#may-it-decide\) and a"
            r" \[pause's\]\(away\.md#pause-until-resume\)\.",
        )
        self.assertNotIn("only exception", self.away)

    def test_an_answer_is_saved_only_from_the_owner_and_keeps_the_start(self):
        self.assertRegex(
            self.answer,
            r"Save a verified yes as `true` and a no as `false`, read it back and keep every"
            r" other key\.",
        )
        self.assertRegex(
            self.answer,
            r"answer counts from that moment, during a pause only from the next start after it,"
            r".*start time stays",
        )
        self.assertRegex(self.answer, r"After a no nobody asks again.*yes at any time")
        self.assertRegex(self.answer, r"A start by name answers nothing for later")
        self.assertRegex(
            self.answer, r"file is missing, make it with this answer alone, which sets up no inbox"
        )
        self.assertRegex(
            self.away,
            r"verified direct human owner instruction for every mode change and for the"
            r" answer to \[May it decide\]\(#may-it-decide\)",
        )
        self.assertEqual(self.action("Answer to the question"), "Save")
        self.assertEqual(self.action("Answer to the question", "Already paused"), "Save")
        self.assertRegex(self.away, r"apply an answer to any question alongside a clear control")
        setup = (CORE / "setup.md").read_text("utf-8")
        self.assertRegex(setup, r"`autopilot`.*\(away\.md#may-it-decide\).*never asks? for it")
        self.assertRegex(setup, r"`environmentId`.*any lists and `autopilot`, .* choices")

    def test_a_mode_that_runs_during_the_update_goes_on(self):
        self.assertRegex(
            self.answer,
            r"already running when this version arrives keeps its start time, list and holds"
            r" without a new confirmation\.\n"
            r"Recorded as autopilot it may decide, and as plain AFK it counts as a start"
            r" without the name, with the question only under \*\*Waiting\*\*\.",
        )

    def test_no_rule_still_offers_the_old_level(self):
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        texts = {path.name: path.read_text("utf-8") for path in CORE.glob("*.md")}
        texts["routing.txt"] = (CORE / "routing.txt").read_text("utf-8")
        texts["guide"] = guide.split("### Autopilot\n")[1].split("\n### ")[0]
        for name, text in texts.items():
            with self.subTest(name=name):
                self.assertNotRegex(text, r"AFK (?:is|did|has been)\b|(?i:preflight)")
                self.assertNotRegex(text, r"(?i)ordinary AFK|AFK shortcut|toggle AFK")
        rules = "\n".join(texts.values())
        self.assertEqual(len(re.findall(r"(?i)plain AFK", rules)), 1)

    def test_autopilot_is_discoverable_without_extending_the_shortcut(self):
        for path in (CORE / "SKILL.md", CORE / "routing.txt", SHORTCUT):
            with self.subTest(path=path.name):
                text = path.read_text("utf-8")
                self.assertIn("autopilot", text)
                self.assertIn("auto pilot", text)
        self.assertRegex(SHORTCUT.read_text("utf-8"), r"only .*on.*off.*arguments")
        self.assertRegex(self.inbox, r"\[Away\]\(away\.md\) for every change and decision")

    def test_autopilot_rechecks_held_and_new_choices_before_adopting_once(self):
        changed = "Changed source, evidence or revision"
        for question in ("Open question",):
            for facts, expected in (
                ((), "Adopt"),
                ((changed,), "Recheck"),
                (("Already adopted",), "Keep"),
                (("Already adopted", "Delivery uncertain"), "Reconcile"),
                ((changed, "Delivery uncertain"), "Reconcile"),
                (("Delivery uncertain", "Owner answer or hold"), "Yield"),
                (("Already adopted", "Owner answer or hold"), "Yield"),
                (("Already adopted", changed), "Recheck"),
                (("Already adopted", "Autopilot ended"), "Hold"),
                (("Autopilot ended",), "Hold"),
            ):
                with self.subTest(question=question, facts=facts):
                    self.assertEqual(
                        self.action(question, *facts, section=self.autopilot), expected
                    )
        self.assertRegex(
            self.autopilot, r"recheck.*scope.*revision.*evidence.*answers.*holds"
        )
        self.assertRegex(
            self.autopilot,
            r"Before .*record.*Autopilot.*project.*revision.*reason.*undo",
        )
        self.assertRegex(self.autopilot, r"current safe recommendation.*once")
        self.assertRegex(self.autopilot, r"never.*human answer")
        self.assertRegex(self.autopilot, r"Delivery uncertain.*`t3_queue`")
        self.assertRegex(self.autopilot, r"Already adopted.*verify completion")
        self.assertRegex(self.inbox, r"keep.*autopilot.*until.*return")

    def test_a_decision_a_linked_worker_cannot_recheck_waits_for_the_owner(self):
        self.assertRegex(
            self.autopilot,
            r"worker on a linked machine cannot recheck at its source waits for the"
            r" owner's own yes, and nobody sends it there before\.\n"
            r"Only that part waits:[^\n]*confirmation at the start names[^\n]*known by then[^\n]*later"
            r"[^\n]*under \*\*Waiting\*\*\.",
        )
        placement = (CORE / "placement.md").read_text("utf-8")
        linked = placement.split("### Prepare for linked work\n")[1].split("\n### ")[0]
        self.assertRegex(
            linked,
            r"During autopilot.*linked worker cannot recheck at its source.*until the"
            r" owner's own yes[^\n]*\(away\.md#autopilot\)\.\n"
            r"Only that part waits, and what the linked machine can check itself goes on\.",
        )
        # The rule for whoever carries a decision out stays as strict as before.
        self.assertRegex(
            self.autopilot,
            r"recipient must recheck the original grant, whether it may still decide and all decision"
            r" evidence before acting[^\n]*\nIf the decision can no longer be verified,"
            r" stop and ping once\.",
        )

    def test_autopilot_uses_the_same_source_and_yields_to_a_later_correction(self):
        self.assertIn("(inbox.md#reports-and-owner-decisions)", self.autopilot)
        returns = self.inbox.split("### Reports and owner decisions\n")[1]
        decision = "First answer or new decision"
        match = "Exact representable match"
        for facts, expected in (
            ((decision, match), "Respond"),
            ((decision,), "queue"),
            ((decision, "Owner decision queue unavailable"), "Hold"),
            ((decision, match, "Native approval or credential"), "Source"),
            (("New hold", "Duplicate, queued or delivered"), "Return"),
            (("Hold", decision, match), "auto"),
            (("Newer hold", "Explicit current answer"), "Hold"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action(*facts, section=returns), expected)
        self.assertRegex(self.away, r"correction.*supersedes.*autopilot")
        self.assertRegex(self.away, r"recipient.*recheck.*before acting")

    def test_autopilot_stops_only_the_affected_action_even_with_a_recommendation(self):
        for risk in (
            "Money or spending",
            "Client email",
            "Deletion",
            "Sign-in, secret, permission or native approval",
            "Owner-only decision",
            "Someone else's consent",
            "Irreversible action",
            "Unresolved ambiguity or blocker",
        ):
            for facts in ((), ("Choice while decisions wait",)):
                with self.subTest(risk=risk, facts=facts):
                    self.assertEqual(self.action("Open question", risk, *facts), "Ping")
        self.assertRegex(self.away, r"consent.*client.*photo owner")
        self.assertRegex(
            self.away, r"Irreversible action.*database change without.*rollback"
        )
        self.assertRegex(self.away, r"Unresolved ambiguity.*no safe recommendation")
        self.assertRegex(self.away, r"Finish all unblocked work")

    def test_four_stops_yield_to_a_yes_given_with_the_start_or_after_it_and_no_other_does(self):
        # Such a yes says nothing about somebody else's consent, a missing check or a sign-in.
        self.assertIn(
            "Screen even preapproved work for these stops: only a payment, client email, deletion or"
            " irreversible action passes, and only with the owner's own yes to exactly that action, given"
            " with the start or after it.",
            self.autopilot.splitlines(),
        )
        # Every page that speaks of permissions while away names the same exception.
        self.assertRegex(
            self.inbox,
            r"Away mode adds no permission to merge.*takes none away except at"
            r" \[the stops\]\(away\.md#autopilot\)",
        )
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        section = guide.split("### Autopilot\n")[1].split("\n### ")[0]
        self.assertNotIn("takes none away", section)
        self.assertRegex(section, r"[Mm]oney, client emails, deletion.*even if you approved")

    def test_only_a_fully_stuck_task_can_use_one_input_card(self):
        stuck = "Nothing else can continue in the task"
        for facts, expected in (
            ((stuck,), "Card"),
            (("Inbox or manager", stuck), "Message"),
            (("Other work can continue", stuck), "Message"),
            (("No safe input card", stuck), "Message"),
            (("Already pinged", stuck), "Skip"),
            (("Already pinged", "Inbox or manager"), "Skip"),
            (("Ping delivery uncertain", stuck), "Reconcile"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action(*facts), expected)
        self.assertRegex(self.away, r"short safe message.*end the turn")
        self.assertRegex(self.away, r"(?i)no sensitive.*never retry")
        self.assertRegex(self.entry, r"Autopilot may decide.*away\.md#autopilot")

    def test_autopilot_preserves_source_and_routing_before_ordinary_deferral(self):
        closing = self.entry.split("## Check every reply before ending a turn\n")[1]
        for fact, expected in (
            ("Secret, access, sign-in or native approval", "Source"),
            ("Approved work ready to route", "Route"),
            ("Decision that `inbox.md` handles outside this thread", "Pass"),
            ("Owner away", "Check"),
            ("Native question available", "Check"),
        ):
            with self.subTest(fact=fact):
                self.assertEqual(
                    self.action("Autopilot may decide", fact, section=closing), expected
                )

    def test_autopilot_return_lists_unresolved_choices_without_asking_again(self):
        closing = self.entry.split("## Check every reply before ending a turn\n")[1]
        summary = "Return summary with decisions"
        mixed = "Report and decision in one message"
        for control in ("Native question available", "No native question available"):
            with self.subTest(control=control):
                self.assertEqual(self.action(summary, mixed, control, section=closing), "End")
                self.assertEqual(self.action(summary, control, section=closing), "End")
                self.assertEqual(self.action(mixed, control, section=closing), "Split")
        self.assertEqual(
            self.action(summary, "Return awaiting reconciliation", section=closing),
            "Defer",
        )

    def test_autopilot_requires_exact_head_evidence_and_respects_project_gates(self):
        ready = "Merge or go live"
        for facts, expected in (
            ((), "Verify"),
            (("Owner-only decision",), "Ping"),
            (("Someone else's consent",), "Ping"),
            (("Sign-in, secret, permission or native approval",), "Ping"),
            (("Irreversible action",), "Ping"),
            (("Changed source, evidence or revision",), "Recheck"),
            (("Checks or review pending",), "Wait"),
            (("Disputed or overridden blocker",), "Hold"),
            (("Disputed or overridden blocker", "Already adopted"), "Hold"),
            (("Missing gate or rollback",), "Ping"),
            (("Publishing in a stopped project",), "Hold"),
            (("Autopilot ended",), "Hold"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action(ready, *facts), expected)
        self.assertIn("(SKILL.md#one-merge-answer)", self.away)
        self.assertRegex(self.away, r"clean tests.*independent review.*exact head")
        self.assertRegex(self.away, r"all project gates.*known safe rollback")
        self.assertRegex(self.away, r"(?i)verify.*live result.*revision")
        shipping = (CORE / "shipping.md").read_text("utf-8")
        self.assertRegex(shipping, r"away\.md#autopilot.*before.*run")
        self.assertRegex(shipping, r"(?i)never.*owner.*signal")

    def test_autopilot_forbids_overriding_a_blocking_review_finding(self):
        shipping = (CORE / "shipping.md").read_text("utf-8")
        self.assertRegex(
            shipping,
            r"During autopilot.*only \*\*Fix\*\* or \*\*Stop\*\*.*without a failing case",
        )
        self.assertRegex(shipping, r"Outside autopilot.*\*\*Accept\*\*")
        self.assertRegex(shipping, r"Autopilot.*fresh independent pass.*exact head.*overruled")
        self.assertRegex(
            self.autopilot,
            r"Disputed or overridden blocker.*exact head.*independent review.*without overrides",
        )

    def test_failed_live_check_precedes_replay_and_stops_only_that_project(self):
        failure = "Live check failed"
        for facts, expected in (
            (("Already adopted", failure), "Recover"),
            (("Delivery uncertain", failure), "Recover"),
            (("Full pause", failure), "Pause"),
            (("Publishing in a stopped project", "Merge or go live"), "Hold"),
            (("Project go-lives stopped", "Open question"), "Adopt"),
            (
                ("Project go-lives stopped", "Merge without deployment", "Merge or go live"),
                "Verify",
            ),
            (("Open question",), "Adopt"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action(*facts), expected)
        live = self.autopilot.split("#### Live checks\n")[1].split("\n#### ")[0]
        self.assertRegex(
            live,
            r"(?s)stop.*that project.*until.*owner returns"
            r".*roll back.*verify recovery.*then ping",
        )
        self.assertRegex(live, r"unsafe.*fails.*hold.*ping.*unverified")
        self.assertIn("continue safe work here and in other projects", live)
        self.assertRegex(live, r"merge without deployment.*normal merge checks")

    def test_only_a_clear_return_or_hands_on_inbox_work_ends_autopilot(self):
        work = "Hands-on inbox work while on"
        self.assertEqual(self.action("Ordinary message or status query"), "Keep")
        for facts, expected in (
            (("Return",), "End"),
            (("Return", "Ordinary message or status query"), "End"),
            ((work, "Ordinary message or status query"), "End"),
            (("Ordinary message or status query",), "Keep"),
            (("Ambiguous activity", work), "Keep"),
            (("Agent message", work), "Keep"),
            (("Answer event", work), "Keep"),
            (("Stale or duplicate", work), "Keep"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action("Already on", *facts), expected)
        self.assertRegex(self.back, r"one concise list.*decisions.*undo")
        self.assertRegex(self.back, r"(?i)no second summary.*selector")
        steps = (CORE / "away.md").read_text("utf-8")
        pause = steps.split("### Pause until resume\n")[1]
        self.assertRegex(pause, r"full pause ends autopilot")
        self.assertRegex(pause, r"stays away.*start time.*every decision waits")
        self.assertRegex(pause, r"(?i)resume never restores autopilot")
        self.assertRegex(pause, r"fresh verified start or yes after resume")
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        self.assertIn(
            "After **resume**, every decision waits until you say autopilot or yes.",
            guide.splitlines(),
        )

    def test_guide_explains_the_two_alerts_without_promising_phone_delivery(self):
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        away = guide.split("### Autopilot\n")[1].split("### Pause and resume")[0]
        for words in (
            "autopilot",
            "auto pilot",
            "https://t3.codes/docs/mobile-notifications",
            "T3 Connect",
            "Publish agent activity",
            "Device Notifications",
        ):
            self.assertIn(words, away)
        self.assertRegex(away, r"input alert.*stands out.*routine")
        self.assertRegex(away, r"(?i)neither.*tested.*phone.*guaranteed")

    def test_expansion_must_match_the_entire_original_invocation(self):
        self.assertIn("Expansion grants no authority", self.away)
        self.assertIn("Never forward a rejected control", self.away)
        self.assertRegex(
            self.away, r"trimmed argument.*`on` or `off`.*match the original"
        )
        pattern = re.search(r"full match of `([^`]+)`", self.away)[1]
        # The older word still counts, under the same check.
        for name, (word, expected) in product(
            ("autopilot", "afk"), (("on", "Start"), ("off", "End"))
        ):
            for prefix in ("/", "$"):
                command = f"{prefix}{name} {word}"
                for request, argument, outcome in (
                    (f" {command.upper()} ", f" {word} ", expected),
                    ("", word, "Keep"),
                    (f'"{command}"', word, "Keep"),
                    (f"Test {command}", word, "Keep"),
                    (f"{command} please", word, "Keep"),
                    (command, "", "Keep"),
                    (command, f"{word} please", "Keep"),
                    (command, "off" if word == "on" else "on", "Keep"),
                ):
                    with self.subTest(request=request, argument=argument):
                        match = re.fullmatch(pattern, request.strip(), re.IGNORECASE)
                        events = ["Return" if word == "off" else "Start by name"]
                        if not match or match[2].lower() != argument.strip().lower():
                            events.append("Invalid invocation")
                        self.assertEqual(self.action(*events), outcome)
        for command in ("/autopilot on", "$autopilot off", "/afk on"):
            self.assertIn(f"`{command}`", self.away)
        for command in ("/afk autopilot", "$afk on autopilot", "/autopilot", "/autopilotafk on"):
            self.assertIsNone(re.fullmatch(pattern, command, re.IGNORECASE))
        self.assertIn(
            "Then treat it as the same words without the sign, so `/afk on` is “AFK on” and"
            " does not name autopilot.",
            self.away,
        )

    def test_malformed_command_hint_is_private_and_never_guesses_state(self):
        self.assertRegex(
            self.away,
            r"only for a new malformed standalone command, or a mismatched expansion of one, typed"
            r" directly by the verified human owner in the verified private inbox",
        )
        self.assertIn(
            "Autopilot did not change. Type **autopilot on** or **autopilot off**.", self.away
        )
        self.assertIn("After `/afk` or `$afk` name **AFK on** and **AFK off** instead", self.away)
        self.assertRegex(
            self.away,
            r"Skip the hint.*quotes.*injections.*agent messages.*older answers",
        )

    def test_repeats_and_answers_preserve_the_start_until_explicit_return(self):
        for start in ("Start by name", "Start without the name"):
            for events, expected in (
                ((start,), "Start"),
                (("Answer event", "Return"), "Keep"),
                (("Ordinary message or status query", "Already on"), "Keep"),
                (("Already on", start), "Keep"),
                (("Already on", "Return"), "End"),
                (("Return while off", "Return"), "Keep"),
            ):
                with self.subTest(events=events):
                    self.assertEqual(self.action(*events), expected)
        self.assertIn("Keep preserves the mode and original start time", self.away)
        self.assertIn("once without a summary or selector", self.away)
        self.assertIn("Autopilot has been on since 12:26 PM.", self.away)
        self.assertIn("Autopilot is already off.", self.away)
        self.assertIn(
            "Autopilot is still on. Say **I'm back** to end it.", self.away
        )
        self.assertRegex(
            self.away, r"Recheck authority.*before acting on any saved answer"
        )
        self.assertIn("only after source confirmation", self.away)
        self.assertRegex(
            self.away,
            r"suspend all selectors.*all typed questions, except \[an autopilot ping\]\(away\.md#ping-once\)",
        )
        self.assertIn("Leave existing automations unchanged", self.away)

    def test_simultaneous_return_and_pause_stops_work_before_the_summary(self):
        pause = (CORE / "away.md").read_text("utf-8").split("### Pause until resume\n")[1]
        stop = "“Pause”, “pause Goblins”, “pause everything” or “stop work”"
        away_event = "A start or end of autopilot, such as “I'm back”"
        self.assertEqual(self.action("Already on", "Return", "Full pause"), "Pause")
        self.assertEqual(self.action(away_event, stop, section=pause), "Pause")
        self.assertEqual(self.action(away_event, section=pause), "Keep")
        self.assertEqual(self.action("Already paused", "Return"), "End")
        self.assertRegex(pause, r"owner also returned.*explicit return.*once after.*pause.*holds")
        self.assertRegex(pause, r"pause confirmation.*return summary")

    def test_return_while_paused_ends_away_mode_without_resuming_work(self):
        paused = "Already paused"
        self.assertEqual(self.action(paused, "Already on", "Return"), "End")
        self.assertEqual(self.action(paused, "Return while off", "Return"), "Keep")
        self.assertEqual(self.action(paused, "Answer event", "Return"), "Keep")
        for start in ("Start by name", "Start without the name"):
            with self.subTest(start=start):
                self.assertEqual(self.action(paused, start), "Keep")
        self.assertRegex(
            self.back,
            r"return while paused.*ends autopilot.*summary.*without resuming work or restoring autopilot",
        )

    def test_the_confirmation_says_since_when_and_only_what_waits(self):
        self.assertRegex(self.autopilot, r"`away_since`.*ISO 8601.*offset")
        self.assertRegex(
            self.autopilot,
            r"Confirm once in at most two lines: the local start time and, only if there is"
            r" something, what waits for the owner\.",
        )
        confirmation = self.autopilot.split("```text\n")[1].split("\n```")[0].splitlines()
        self.assertEqual(len(confirmation), 2)
        self.assertEqual(confirmation[0], "Autopilot is on as of 12:26 PM.")
        self.assertRegex(confirmation[1], r"waits for you")

    def test_manager_finish_routes_only_ready_unassigned_work_once(self):
        self.assertRegex(
            self.away,
            r"When a manager finishes, look again and return only approved, ready and unassigned work once"
            r".*newer hold, planned wait, missing permission or blocked dependency",
        )
        self.assertRegex(self.away, r"Working.*Waiting")

    def test_return_reconciles_before_the_summary_then_asks_only_open_choices(self):
        self.assertRegex(
            self.back,
            r"(?s)reconcile.*revisions.*holds.*queued replies.*confirmations.*omit `away_since`"
            r".*\*\*Done\*\*.*\*\*Needs you\*\*.*\*\*Still running\*\*"
            r".*If autopilot decided nothing, group up to four unresolved.*native selector.*plain words",
        )
        self.assertRegex(self.back, r"stop deciding at once.*unused.*at their sources")
        self.assertIn("“Nothing pending.” only when verified empty", self.back)
        self.assertIn("“Not verified.”", self.back)
        self.assertRegex(self.back, r"\*\*Done\*\* Autopilot is off\.")
        self.assertRegex(self.back, r"source-only approvals.*never.*selector")
        self.assertIn("answered, withdrawn, superseded and already pending", self.back)
        self.assertRegex(self.back, r"lifts only the temporary go-live stop")

    def test_skill_picker_refresh_is_separate_from_activation(self):
        setup = (CORE / "setup.md").read_text("utf-8")
        self.assertRegex(
            setup, r"newly installed skill.*`\$`.*skill name.*intended chat"
        )
        self.assertRegex(setup, r"phone app.*model list.*pull down")
        self.assertRegex(setup, r"five-minute workspace cache.*typing")
        self.assertRegex(
            setup, r"desktop or web.*idle.*Ctrl/Cmd\+K.*Restart agent session"
        )
        self.assertRegex(setup, r"file presence.*picker availability.*activation")
        self.assertIn("without restarting", setup)
        self.assertIn("Never toggle autopilot to test discovery", setup)
