"""Offline checks for the usability review before the owner sees a screen."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import install

PINNED = "9030e1656bb30f4c88662946ba84b3d213c6e0a2"


def section(text, heading):
    return text.split(heading, 1)[1].split("\n#", 1)[0]


class UsabilityReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        core = (ROOT / "goblins/SKILL.md").read_text(encoding="utf-8")
        cls.rule = " ".join(
            section(core, "### Review a screen before the owner").split()
        )
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        cls.guide = " ".join(section(guide, "### Optional usability review").split())
        setup = (ROOT / "goblins/setup.md").read_text(encoding="utf-8")
        cls.setup = " ".join(section(setup, "### Optional usability review").split())

    def test_brief_names_the_user_device_task_and_existing_flow(self):
        place = (ROOT / "goblins/placement.md").read_text(encoding="utf-8")
        brief = " ".join(section(place, "### Keep context in the same project").split())
        for text in (self.rule, brief):
            with self.subTest(text=text[:40]):
                self.assertRegex(
                    text,
                    r"three lines: who uses it, on which device, what they want done"
                    r" and what happens after the main click",
                )
                self.assertRegex(text, r"already does that .*even switched off")

    def test_a_fresh_helper_reviews_the_rendered_page_at_two_widths(self):
        self.assertRegex(
            self.rule,
            r"fresh helper that did not build it .*`turtleneck` at level Full"
            r".*390 and 1280 .*real page, not the code",
        )

    def test_without_turtleneck_a_fresh_helper_walks_the_same_task(self):
        self.assertRegex(
            self.rule,
            r"Otherwise, without `turtleneck`, a fresh helper walks the same task"
            r" from the same three lines .*390 and 1280",
        )

    def test_blockers_and_majors_come_first_and_kept_things_stay(self):
        self.assertRegex(self.rule, r"Blockers and Majors are fixed first")
        self.assertRegex(self.rule, r"Minors go on the list")
        self.assertRegex(
            self.rule,
            r"\"What to keep\" is kept.*nothing the owner chose or liked goes away"
            r" without asking",
        )

    def test_fair_test_lessons_are_rules_for_the_reviewer(self):
        self.assertRegex(
            self.rule,
            r"compares with the previous version and names anything removed"
            r".*pictures.*sections",
        )
        self.assertRegex(
            self.rule,
            r"\"keep\" about phone layout only after measuring it.*overflow"
            r".*covering another",
        )
        self.assertRegex(
            self.rule,
            r"\"keep\" never contradicts a fact the page states or a built flow",
        )

    def test_the_owner_card_shows_task_fixes_and_what_is_left(self):
        self.assertRegex(
            self.rule,
            r"owner's card shows the task line, what was fixed and what is left"
            r", next to the pictures",
        )

    def test_review_is_read_only_and_companions_need_a_recommendation(self):
        self.assertRegex(
            self.rule,
            r"`turtleneck-ui` and `turtleneck-deslop` only when the first review"
            r" recommends them",
        )
        self.assertRegex(
            self.rule, r"changes nothing by itself and never sends, books or pays"
        )
        self.assertIn("live site", self.rule)

    def test_claims_stop_at_what_the_blind_tests_showed(self):
        for text in (self.rule, self.guide):
            with self.subTest(text=text[:40]):
                self.assertRegex(text, r"replaces? none of the other checks")
                for check in ("tests", "contrast", "speed", "code review"):
                    self.assertIn(check, text)
                self.assertNotRegex(
                    text, r"(?i)better[- ]looking designs|makes? (?:it|designs?) look"
                )
        self.assertRegex(self.guide, r"two blind tests")
        self.assertRegex(self.guide, r"unanswered questions")
        self.assertRegex(self.guide, r"no untrue findings")
        self.assertRegex(
            self.guide, r"missed taste, brand and business points and two .*phone"
        )
        self.assertIn("the owner's own look", self.guide)

    def test_turtleneck_is_an_opt_in_install_pinned_to_one_commit(self):
        # The installer ships single-file companions only, so it never bundles this.
        self.assertNotIn("turtleneck", install.companions("all", has_design=True))
        for text in (self.guide, self.setup):
            with self.subTest(text=text[:40]):
                self.assertIn("zooperfun/turtleneck.git", text)
                self.assertIn(PINNED, text)
                self.assertRegex(text, r"LICENSE.*NOTICE\.md")
                self.assertIn(
                    f"source: https://github.com/zooperfun/turtleneck/tree/{PINNED}/skills/",
                    text,
                )
                self.assertRegex(text, r"only through the skill check")
                self.assertRegex(text, r"(?i)only when the owner asks|optional")
        self.assertRegex(self.setup, r"Never install it without the owner's yes")

    def test_documented_install_copies_all_three_skills(self):
        for text in (self.guide, self.setup):
            for name in ("turtleneck", "turtleneck-ui", "turtleneck-deslop"):
                with self.subTest(name=name):
                    self.assertRegex(text, rf"\b{re.escape(name)}\b")


if __name__ == "__main__":
    unittest.main()
