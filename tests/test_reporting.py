"""Exercise the public form and the retro decision table without contacting GitHub."""

import re
import unittest
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
FORM = ROOT / ".github/ISSUE_TEMPLATE/goblins.yml"
RETRO = ROOT / "companions/pocock/retro/SKILL.md"
ISSUES = "https://github.com/fpresta0607/goblins-t3/issues"


class ReportingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = RETRO.read_text(encoding="utf-8").split(
            "## Report a Goblins issue\n"
        )[1]
        cls.rules = re.findall(
            r"^\| ([^|\n]+) \| (\w+) \| (\w+) \|$", cls.policy, re.MULTILINE
        )
        cls.form = FORM.read_text(encoding="utf-8")
        cls.fields = re.findall(r"^    id: ([\w-]+)$", cls.form, re.MULTILINE)
        cls.required = [
            field.splitlines()[0]
            for field in cls.form.split("    id: ")[1:]
            if "required: true" in field
        ]

    def actions(self, *conditions):
        return next(
            (match, new)
            for condition, match, new in self.rules
            if condition in conditions or condition == "Otherwise"
        )

    def test_form_collects_only_generic_facts(self):
        allowed = [
            "happened",
            "expected",
            "steps",
            "goblins-version",
            "t3-version",
            "os",
            "provider",
        ]
        instructions = self.policy.partition("\n\n")[0]
        self.assertEqual(re.findall(r"\(`([\w-]+)`\)", instructions), allowed)
        self.assertEqual(self.fields, allowed)
        self.assertEqual(
            re.findall(r"^  - type: (.+)$", self.form, re.MULTILINE),
            [
                "markdown",
                "textarea",
                "textarea",
                "textarea",
                "input",
                "input",
                "input",
                "input",
            ],
        )
        self.assertEqual(self.required, ["happened", "expected", "steps"])
        self.assertIn(f"({ISSUES}?q=is%3Aissue%20is%3Aopen)", self.form)
        for term in (
            "project",
            "client",
            "code",
            "paths",
            "thread links",
            "transcripts",
            "accounts",
            "secrets",
            "attachments",
        ):
            with self.subTest(term=term):
                self.assertRegex(self.form.lower(), rf"\b{term}\b")
                self.assertRegex(self.policy.lower(), rf"\b{term}\b")
        self.assertIn("titles, bodies, searches, comments and links", self.policy)

    def test_private_details_in_allowed_fields_require_safe_reconstruction(self):
        draft = {
            "happened": "The inbox requested a typed reply.",
            "expected": "Show a selector.",
            "steps": "Open the private path /example/private.",
        }
        for steps, expected in (
            (None, "Refuse"),
            ("Request an inbox decision.", "Rebuild"),
        ):
            with self.subTest(safe_steps=steps):
                generic = {**draft, "steps": steps}
                conditions = {"Private details present", "Setup opt-in in scope"}
                if any(not generic[field] for field in self.required):
                    conditions.add("No safe reproduction")
                self.assertEqual(self.actions(*conditions), (expected, expected))

    def test_rebuild_discards_private_context_before_prefilling(self):
        facts = {
            "happened": "The inbox requested a typed reply.",
            "expected": "Offer choices such as Review & edit or Hold + retry.",
            "steps": "Enable native questions.\nRequest a choice.",
        }
        context = {
            **facts,
            "title": "Private project",
            "client": "Example client",
            "path": "/example/private",
            "account": "person@example.invalid",
            "transcript": "Private conversation",
            "secret": "Private marker",
        }
        self.assertEqual(
            self.actions("Private details present", "No writer"), ("Rebuild", "Rebuild")
        )
        title = "Use a selector for inbox choices"
        fields = {key: context[key] for key in self.fields if key in context}
        base = re.search(r"`(https://[^`]+/issues/new\?template=[^`]+)`", self.policy)[
            1
        ]
        link = urlsplit(base + "&" + urlencode({"title": title, **fields}))

        self.assertEqual(link._replace(query="").geturl(), f"{ISSUES}/new")
        self.assertEqual(
            parse_qsl(link.query),
            [("template", FORM.name), ("title", title), *facts.items()],
        )

    def test_matching_issue_only_gets_new_facts(self):
        self.assertIn("| Condition | Open match | Verified no match |", self.policy)
        search = next(
            line
            for line in self.policy.splitlines()
            if line.startswith("Search open issues")
        )
        self.assertIn("generic", search)
        criteria = re.findall(r"`([\w-]+)`", search)
        self.assertEqual(criteria, ["happened", "steps"])
        report = {
            "title": "Typed answer",
            "happened": "No selector",
            "steps": "Request a choice",
        }
        self.assertEqual(self.actions("No writer"), ("Draft", "Prefill"))
        for approval in ("Exact approval", "Setup opt-in in scope"):
            for issue, expected in (
                ({**report, "title": "Missing buttons"}, "Comment"),
                ({**report, "happened": "No manager"}, "Create"),
            ):
                with self.subTest(approval=approval, issue=issue):
                    has_match = all(report[key] == issue[key] for key in criteria)
                    match, new = self.actions(approval)
                    self.assertEqual(match if has_match else new, expected)
            self.assertEqual(self.actions(approval, "Nothing new to add")[0], "Stop")

    def test_refusal_and_gates_override_approval_and_manual_links(self):
        for condition, expected in (
            ("No safe reproduction", "Refuse"),
            ("Private details present", "Rebuild"),
            ("Local only or declined", "Stop"),
            ("Search incomplete or ambiguous", "Hold"),
            ("Native gate blocked", "Hold"),
            ("Delivery uncertain", "Reconcile"),
        ):
            for permission in ("Exact approval", "Setup opt-in in scope", "No writer"):
                with self.subTest(condition=condition, permission=permission):
                    self.assertEqual(
                        self.actions(permission, condition), (expected, expected)
                    )

    def test_default_requires_review_of_the_exact_report(self):
        self.assertEqual(self.actions(), ("Ask", "Ask"))
        self.assertRegex(
            self.policy, r"exact sanitized title and body.*ask before posting"
        )
        self.assertRegex(self.policy, r"explicit.*setup.*opt-in")
        self.assertRegex(self.policy, r"native issue tools.*authorized.*signed-in `gh`")
        self.assertIn(
            "Changed text or destination invalidates one-time approval", self.policy
        )


if __name__ == "__main__":
    unittest.main()
