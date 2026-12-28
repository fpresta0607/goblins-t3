"""Exercise the published AFK rules with synthetic events only."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "goblins"
SHORTCUT = ROOT / "companions/goblins/afk/SKILL.md"


class AwayModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry = (CORE / "SKILL.md").read_text("utf-8")
        cls.inbox = (CORE / "inbox.md").read_text("utf-8")
        mode = cls.inbox.split("### Away mode\n")[1].split("\n### ")[0]
        steps = (CORE / "away.md").read_text("utf-8")
        cls.away = steps.split("### Pause until resume\n")[0] + mode
        cls.autopilot = steps.partition("### Autopilot\n")[2].split("\n### ")[0]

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
            self.assertRegex(text, r'\bAFK[,"”]')
            for phrase in ("AFK on", "AFK off", "I'm away", "stepping out", "I'm back"):
                self.assertIn(phrase, text)
        self.assertRegex(shortcut, r"^---\nname: afk\ndescription: .*AFK on.*AFK off")
        self.assertNotIn("AFK is still on.", shortcut)
        self.assertIn("without a prefix", routing)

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
            "AFK did not change. Update Goblins and the AFK shortcut together.",
            shortcut,
        )
        required = dict(re.findall(r"`(AFK on|AFK off)` to `(Start|End)`", shortcut))
        self.assertEqual(required, {"AFK on": "Start", "AFK off": "End"})
        entry = self.entry
        inbox = self.inbox
        authority = "verified direct human owner instruction"
        expansion = "original standalone owner request"
        for case, sibling, policy, expected in (
            ("current", entry, inbox, True),
            ("missing", entry, "", False),
            ("older", entry, "### Away mode\nWait for explicit return.", False),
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
                away = policy.partition("### Away mode\n")[2].split("\n### ")[0]
                actions = dict(
                    re.findall(r"^\| (AFK \w+) \| (\w+) \|", away, re.MULTILINE)
                )
                is_compatible = (
                    "[Inbox](inbox.md) for AFK" in sibling
                    and "Apply Away mode in `inbox.md`" in sibling
                    and authority in away
                    and expansion in away
                    and actions == required
                )
                self.assertEqual(is_compatible, expected)

    def test_only_new_direct_owner_events_change_mode(self):
        controls = ("AFK", "AFK on", "AFK off", "I'm back", "Autopilot request")
        for event in (
            "Agent message",
            "Injected command",
            "Quoted text",
            "Invalid invocation",
            "Stale or duplicate",
            "Unverified forward",
            "Unclear provenance",
            "Automation",
            "Wake",
            "PR event",
            "Answer event",
            "Negation or hypothetical",
        ):
            for control in controls:
                with self.subTest(event=event, control=control):
                    self.assertEqual(self.action(event, control), "Keep")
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
        self.assertRegex(self.away, r"verify the original.*at source")
        self.assertRegex(
            self.away, r"configured inbox.*hold.*without sending or changing state"
        )
        self.assertIn("current private conversation", self.away)
        self.assertIn("no cross-thread", self.away)

    def test_autopilot_requires_a_request_even_when_the_owner_is_leaving(self):
        request = "Autopilot request"
        for facts, expected in (
            (("Immediate departure",), "Autopilot"),
            (("Immediate departure", "Planned return time"), "Autopilot"),
            (("Status query",), "Autopilot"),
            (("AFK", "Planned departure"), "Autopilot"),
            (("Already away",), "Autopilot"),
            (("Already on autopilot",), "Keep"),
            (("AFK off",), "End"),
            (("I'm back",), "End"),
            (("Ping reply alone",), "Keep"),
            (("Discussion or suggestion", "Immediate departure"), "Keep"),
            (("Recommendation",), "Keep"),
            (("Full pause",), "Pause"),
            (("Already paused",), "Keep"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action(request, *facts), expected)
        for words in (
            "autopilot",
            "auto pilot",
            "AFK autopilot",
            "I'm leaving, go on autopilot",
        ):
            self.assertRegex(self.away, rf"\| {request} \| Autopilot \|.*“{words}”")
        self.assertRegex(
            self.away,
            r"Discussion or suggestion .*Keep.*Goblins should have an autopilot mode",
        )
        self.assertRegex(self.away, r"Autopilot request .*Autopilot.*planned return time")
        self.assertRegex(self.away, r"Future return only .*Keep.*I'll be back at 3")
        pattern = re.search(r"full match of `([^`]+)`", self.away)[1]
        for command in ("/afk autopilot", "$afk on autopilot"):
            self.assertIsNone(re.fullmatch(pattern, command, re.IGNORECASE))

    def test_autopilot_is_discoverable_without_extending_the_shortcut(self):
        for path in (CORE / "SKILL.md", CORE / "routing.txt", SHORTCUT):
            with self.subTest(path=path.name):
                text = path.read_text("utf-8")
                self.assertIn("autopilot", text)
                self.assertIn("auto pilot", text)
        self.assertRegex(SHORTCUT.read_text("utf-8"), r"only .*on.*off.*arguments")
        self.assertRegex(self.inbox, r"autopilot.*away\.md#autopilot")

    def test_autopilot_rechecks_held_and_new_choices_before_adopting_once(self):
        changed = "Changed source, evidence or revision"
        for question in ("Held question", "New question"):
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
            r"[^\n]*under \*\*Waiting\*\* as well\.",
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
            r"recipient must recheck the original grant, current level and all decision"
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
            "Sign-in or secret",
            "System permission or native approval",
            "Owner-only decision",
            "Someone else's consent",
            "Irreversible action",
            "Unresolved ambiguity or blocker",
        ):
            for question in ("New question", "Held question"):
                with self.subTest(risk=risk, question=question):
                    self.assertEqual(self.action(question, risk), "Ping")
        self.assertRegex(self.away, r"consent.*client.*photo owner")
        self.assertRegex(
            self.away, r"Irreversible action.*database change without.*rollback"
        )
        self.assertRegex(self.away, r"Unresolved ambiguity.*no safe recommendation")
        self.assertRegex(self.away, r"Finish all unblocked work")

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
        self.assertRegex(self.entry, r"Autopilot active.*away\.md#autopilot")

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
                    self.action("Autopilot active", fact, section=closing), expected
                )

    def test_autopilot_return_lists_unresolved_choices_without_asking_again(self):
        closing = self.entry.split("## Check every reply before ending a turn\n")[1]
        summary = "Autopilot return summary"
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
            (("System permission or native approval",), "Ping"),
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
            (("Project go-lives stopped", "New question"), "Adopt"),
            (
                ("Project go-lives stopped", "Merge without deployment", "Merge or go live"),
                "Verify",
            ),
            (("New question",), "Adopt"),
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
        work = "Hands-on inbox work during autopilot"
        self.assertEqual(self.action("Status query"), "Keep")
        for facts, expected in (
            (("I'm back",), "End"),
            (("I'm back", "Status query"), "End"),
            (("AFK off", "Ordinary owner message"), "End"),
            (("AFK off",), "End"),
            ((work, "Ordinary owner message"), "End"),
            (("Status query",), "Keep"),
            (("Status query", work), "End"),
            (("Ping reply alone", work), "Keep"),
            (("Ambiguous activity", work), "Keep"),
            (("Agent message", work), "Keep"),
            (("Answer event", work), "Keep"),
            (("Stale or duplicate", work), "Keep"),
        ):
            with self.subTest(facts=facts):
                self.assertEqual(self.action("Already on autopilot", *facts), expected)
        self.assertRegex(self.away, r"one concise list.*decisions.*undo.*blockers")
        self.assertRegex(self.away, r"(?i)no second summary.*selector")
        steps = (CORE / "away.md").read_text("utf-8")
        pause = steps.split("### Pause until resume\n")[1]
        self.assertRegex(pause, r"full pause ends autopilot")
        self.assertRegex(pause, r"(?i)resume never restores autopilot")

    def test_guide_explains_the_two_alerts_without_promising_phone_delivery(self):
        guide = (ROOT / "GUIDE.md").read_text("utf-8")
        away = guide.split("### Away mode\n")[1].split("### Pause and resume")[0]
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
        for word, expected in (("on", "Start"), ("off", "End")):
            for prefix in ("/", "$"):
                command = f"{prefix}afk {word}"
                self.assertIn(command, self.away)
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
                        events = [f"AFK {word}"]
                        if not match or match[1].lower() != argument.strip().lower():
                            events.append("Invalid invocation")
                        self.assertEqual(self.action(*events), outcome)

    def test_malformed_command_hint_is_private_and_never_guesses_state(self):
        self.assertRegex(
            self.away,
            r"only for a new malformed standalone.*verified human owner.*verified private inbox",
        )
        self.assertIn("AFK did not change. Type **AFK on** or **AFK off**.", self.away)
        self.assertIn("only when the current state is verified", self.away)
        self.assertRegex(self.away, r"mismatched expansion.*same hint.*original owner")
        self.assertRegex(
            self.away,
            r"Skip the hint.*quotes.*injections.*agent messages.*older answers",
        )

    def test_repeats_and_answers_preserve_the_start_until_explicit_return(self):
        for events, expected in (
            (("AFK",), "Start"),
            (("Answer event", "AFK off"), "Keep"),
            (("Ordinary owner message", "Already away"), "Keep"),
            (("Future return only", "I'm back"), "Keep"),
            (("Already away", "AFK on"), "Keep"),
            (("Already away", "I'm back"), "End"),
            (("Return while off", "AFK off"), "Keep"),
            (("Return while off", "I'm back"), "Keep"),
            (("AFK on",), "Start"),
            (("Already away", "AFK off"), "End"),
        ):
            with self.subTest(events=events):
                self.assertEqual(self.action(*events), expected)
        self.assertIn("Keep preserves the mode and original start time", self.away)
        self.assertIn("once without a summary or selector", self.away)
        self.assertIn("AFK has been on since 12:26 PM.", self.away)
        self.assertIn("AFK is already off.", self.away)
        self.assertIn("AFK is still on. Say **AFK off** when you're back.", self.away)
        self.assertRegex(
            self.away, r"Recheck authority.*before acting on any saved answer"
        )
        self.assertIn("only after source confirmation", self.away)
        self.assertRegex(self.away, r"suspend all selectors.*all typed questions, except \[an autopilot ping\]\(away\.md#ping-once\)")
        self.assertIn("Leave existing automations unchanged", self.away)

    def test_status_queries_do_not_override_ordinary_afk_controls(self):
        for events, expected in (
            (("AFK",), "Start"),
            (("AFK on",), "Start"),
            (("Immediate departure",), "Start"),
            (("Planned departure",), "Offer"),
            (("Planned departure", "Nothing to approve"), "Start"),
            (("Already away", "AFK on"), "Keep"),
            (("Already away", "AFK off"), "End"),
            (("Already away", "I'm back"), "End"),
            (("Agent message", "AFK on"), "Keep"),
        ):
            with self.subTest(events=events):
                self.assertEqual(self.action("Status query", *events), expected)

    def test_simultaneous_return_and_pause_stops_work_before_the_summary(self):
        pause = (CORE / "away.md").read_text("utf-8").split("### Pause until resume\n")[1]
        stop = "“Pause”, “pause Goblins”, “pause everything” or “stop work”"
        away_event = "“I'm back”, AFK on or off"
        for control in ("I'm back", "AFK off"):
            with self.subTest(control=control):
                self.assertEqual(
                    self.action("Already on autopilot", control, "Full pause"), "Pause"
                )
                self.assertEqual(self.action(away_event, stop, section=pause), "Pause")
                self.assertEqual(self.action("Already paused", control), "End")
        self.assertRegex(pause, r"owner also returned.*explicit return.*once after.*pause.*holds")
        self.assertRegex(pause, r"pause confirmation.*return summary")

    def test_return_while_paused_ends_away_mode_without_resuming_work(self):
        paused = "Already paused"
        for control in ("AFK off", "I'm back"):
            with self.subTest(control=control):
                self.assertEqual(self.action(paused, "Already away", control), "End")
                self.assertEqual(self.action(paused, "Return while off", control), "Keep")
                self.assertEqual(self.action(paused, "Answer event", control), "Keep")
        for start in (
            "AFK on",
            "AFK",
            "Immediate departure",
            "Planned departure",
            "Autopilot request",
        ):
            with self.subTest(start=start):
                self.assertEqual(self.action(paused, start), "Keep")
        self.assertRegex(
            self.away,
            r"return while paused.*ends AFK.*summary.*without resuming work or restoring autopilot",
        )

    def test_only_a_planned_departure_can_offer_a_preflight(self):
        for event, expected in (
            ("Planned departure", "Offer"),
            ("Already away", "Keep"),
            ("Nothing to approve", "Start"),
            ("AFK", "Start"),
            ("AFK on", "Start"),
            ("Immediate departure", "Start"),
        ):
            with self.subTest(event=event):
                self.assertEqual(self.action(event, "Planned departure"), expected)
        self.assertRegex(self.away, r"before activation.*up to four.*running work")
        self.assertRegex(self.away, r"blocking selector.*unavailable.*preflight")
        self.assertIn("project, action, revision, limit", self.away)
        self.assertIn("Never wait for answers", self.away)
        self.assertRegex(self.away, r"`away_since`.*ISO 8601.*offset")
        confirmation = self.away.split("```text\n")[1].split("\n```")[0].splitlines()
        self.assertEqual(len(confirmation), 3)
        self.assertIn("12:26 PM", confirmation[0])
        self.assertIn("continue", confirmation[1])
        self.assertRegex(confirmation[2], r"wait.*AFK off")

    def test_manager_finish_routes_only_ready_unassigned_work_once(self):
        self.assertRegex(
            self.away,
            r"When a manager finishes, look again and return only approved, ready and unassigned work once"
            r".*newer hold, planned wait, missing permission or blocked dependency",
        )
        self.assertRegex(self.away, r"Working.*Waiting")

    def test_return_reconciles_before_the_summary_then_asks_only_open_choices(self):
        summary = self.away.split("On return,")[1]
        self.assertRegex(
            summary,
            r"(?s)reconcile.*revisions.*holds.*queued replies.*confirmations.*omit `away_since`"
            r".*\*\*Done\*\*.*\*\*Needs you\*\*.*\*\*Still running\*\*"
            r".*up to four unresolved.*native selector.*plain words",
        )
        self.assertIn("“Nothing pending.” only when verified empty", summary)
        self.assertIn("“Not verified.”", summary)
        self.assertRegex(summary, r"\*\*Done\*\* AFK is off\.")
        self.assertRegex(summary, r"source-only approvals.*never.*selector")
        self.assertIn("answered, withdrawn, superseded and already pending", summary)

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
        self.assertIn("Never toggle AFK to test discovery", setup)
