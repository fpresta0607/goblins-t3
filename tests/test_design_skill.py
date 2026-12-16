"""Offline checks for the standalone design companion."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "companions/goblins/goblins-design/SKILL.md"


class DesignSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SKILL.read_text(encoding="utf-8")
        cls.instructions, _, cls.credits = cls.text.partition("<details>")

    def test_one_portable_file_has_only_discovery_fields(self):
        self.assertEqual(list(SKILL.parent.iterdir()), [SKILL])
        self.assertRegex(
            self.instructions,
            r"\A---\nname: goblins-design\ndescription: [A-Za-z][^\n:#]{0,1023}\n---\n\s*# ",
        )
        self.assertNotRegex(
            self.text, r"(?im)^hooks:|<script\b|```|\b(?:npx|npm|node)\b"
        )

    def test_project_rules_and_permission_precede_design_work(self):
        first = self.instructions.split("\n# ", 1)[1].split("\n\n", 2)[1]
        self.assertRegex(first, r"Every goblin .*first .*design rules.*DESIGN\.md")
        self.assertIn("Never duplicate", first)
        self.assertRegex(
            first, r"approval before creating `DESIGN\.md` or changing scope"
        )
        self.assertIn("review-only work read-only", self.instructions)
        self.assertIn("never real accounts or private records", self.instructions)
        self.assertRegex(self.instructions, r"Dembrandt.*optional.*explicit consent")

    def test_core_routes_visual_work_without_requiring_a_companion(self):
        core = (ROOT / "goblins/SKILL.md").read_text(encoding="utf-8")
        review = core.split("## Choose the review format", 1)[1].split("\n## ", 1)[0]
        self.assertIn("DESIGN.md", review)
        self.assertRegex(review, r"goblins-design.*when present or")
        self.assertNotIn("rea-design", review)

    def test_comparison_covers_the_rendered_interface_and_its_states(self):
        for requirement in (
            r"real reference",
            r"license.*permission.*before reuse",
            r"synthetic data",
            r"mock.*same size.*side by side",
            r"actual rendered.*viewport.*state",
            r"phone.*desktop",
            r"keyboard.*focus.*touch.*reduced motion",
            r"loading.*empty.*error.*retry.*success",
        ):
            with self.subTest(requirement=requirement):
                self.assertRegex(self.instructions, requirement)

    def test_blind_review_needs_authorization_and_cannot_be_self_certified(self):
        self.assertRegex(
            self.instructions, r"With authorization.*fresh independent reviewers"
        )
        self.assertIn("Do not reveal which is the mock", self.instructions)
        self.assertRegex(self.instructions, r"list .*tells.*location")
        self.assertRegex(
            self.instructions, r"render again.*new reviewers until .*no .*tells"
        )
        self.assertIn("mark missing checks unverified", self.instructions)
        self.assertIn(
            "Separate self-review from independent findings", self.instructions
        )

    def test_only_reviewed_sources_are_linked_at_their_pinned_revisions(self):
        sources = {
            "Leonxlnx/taste-skill": "f6b76575f949707b4e3c37cd86cb44b0b98643e8",
            "VoltAgent/awesome-design-md": "f263c872e7ca1d41581cfee762df0017ce9018cc",
            "dembrandt/dembrandt": "aaa085ed5cb77a5dcea6912ff0192ed5e353e57d",
        }
        expected = {
            f"https://github.com/{repository}/blob/{revision}/{file}"
            for repository, revision in sources.items()
            for file in ("README.md", "LICENSE")
        }
        expected.add(
            f"https://github.com/Leonxlnx/taste-skill/blob/{sources['Leonxlnx/taste-skill']}"
            "/skills/taste-skill/SKILL.md"
        )
        self.assertIn("Taste Skill v2.5.1", self.credits)
        self.assertCountEqual(re.findall(r"\]\(([^)]+)\)", self.text), expected)

    def test_project_and_adapted_sources_keep_complete_mit_notices(self):
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        for holder in ("SIQstack", "Leonxlnx", "VoltAgent"):
            with self.subTest(holder=holder):
                self.assertEqual(
                    self.credits.count(license_text.replace("SIQstack", holder)), 1
                )
