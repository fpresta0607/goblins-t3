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
        cls.away = cls.inbox.split("### Away mode\n")[1].split("\n### ")[0]
        cls.rules = re.findall(r"^\| ([^|\n]+) \| (\w+) \|", cls.away, re.MULTILINE)

    def action(self, *events):
        return next((action for event, action in self.rules if event in events), None)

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
            for control in ("AFK", "AFK on", "AFK off", "I'm back"):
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
            (("I'll be back at 3", "I'm back"), "Keep"),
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
        self.assertRegex(self.away, r"suspend all selectors.*all typed questions")
        self.assertIn("Leave existing automations unchanged", self.away)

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
        ready = "Approved, ready and unassigned"
        self.assertEqual(self.action(ready), "Return")
        for event, expected in (
            ("Unverified status", "Hold"),
            ("Completed or superseded", "Skip"),
            ("Worker assigned", "Skip"),
            ("Follow-up sent or queued", "Skip"),
            ("Newer hold", "Hold"),
            ("Planned wait", "Hold"),
            ("Missing permission", "Hold"),
            ("Blocked dependency", "Hold"),
        ):
            with self.subTest(event=event):
                self.assertEqual(self.action(event, ready), expected)
        self.assertRegex(
            self.away, r"When a manager finishes.*approved unfinished work"
        )
        self.assertRegex(self.away, r"Working.*Waiting")
        self.assertRegex(self.away, r"Follow-up sent or queued.*same item and revision")
        self.assertRegex(self.away, r"verified manager once.*steering")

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
