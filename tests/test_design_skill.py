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

    def test_the_readme_credits_every_adapted_source(self):
        adapted = self.credits.partition("MIT adaptations\n")[2].partition("\nStudy only")[0]
        names = re.findall(r"(?m)^- [^[]*\[([^\]]+)\]", adapted)
        self.assertEqual(len(names), 6)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        credits = readme.split("## Credits\n")[1]
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name.removesuffix(" v2.5.1"), credits)

    def test_one_portable_file_has_only_discovery_fields(self):
        self.assertEqual(list(SKILL.parent.iterdir()), [SKILL])
        self.assertRegex(
            self.instructions,
            r"\A---\nname: goblins-design\ndescription: [A-Za-z][^\n:#]{0,1023}\n---\n\s*# ",
        )
        self.assertNotRegex(
            self.text, r"(?im)^hooks:|<script\b|!`|!\[|```|\b(?:npx|npm|node)\b"
        )
        self.assertNotIn("https://", self.instructions)
        self.assertIn("Manual only", self.instructions)
        self.assertRegex(
            self.instructions, r"Never .*hooks.*training.*dependencies.*brand files"
        )
        self.assertRegex(
            self.instructions, r"explicit consent.*network.*downloads.*tools.*sharing"
        )

    def test_only_the_screen_review_steps_need_no_consent(self):
        lines = [
            line
            for line in self.instructions.splitlines()
            if "explicit consent" in line
        ]
        self.assertEqual(
            lines,
            [
                (
                    "Get explicit consent for network access, downloads, tools, new"
                    " reviewers or sharing; the real examples and the fresh helper of"
                    " the screen review need none."
                )
            ],
        )

    def test_project_rules_and_permission_precede_design_work(self):
        first = self.instructions.split("\n# ", 1)[1].split("\n\n", 2)[1]
        self.assertRegex(first, r"First .*design rules.*DESIGN\.md")
        self.assertIn("Never duplicate", first)
        self.assertRegex(first, r"Only if no .*rules.*approval.*creat.*`DESIGN\.md`")
        self.assertIn("review-only work read-only", self.instructions)
        self.assertIn("never real accounts or private records", self.instructions)

    def test_core_routes_visual_work_without_requiring_a_companion(self):
        core = (ROOT / "goblins/SKILL.md").read_text(encoding="utf-8")
        review = core.split("## Review a screen before the owner sees it", 1)[1]
        review = review.split("\n## ", 1)[0]
        self.assertRegex(review, r"Every new or changed screen.*without being asked")
        self.assertRegex(review, r"design rules first, including `DESIGN\.md`")
        self.assertRegex(review, r"ask before creating a design file")
        self.assertRegex(
            review,
            r"Before drawing.*Mobbin where it is connected, otherwise the project's own"
            r" screens or approved public pages",
        )
        self.assertNotRegex(review, r"goblins-design|rea-design")

    def test_neighbor_check_covers_a_card_that_differs_only_at_rest(self):
        # The rule is prose, so this ties its wording to one example, not to a render.
        neighbor = {
            "at rest": {"name"},
            "on hover": {"name", "headline", "text"},
            "on keyboard focus": {"name", "headline", "text"},
            "at phone width": {"name"},
        }
        changed = neighbor | {"at rest": {"name", "headline", "text", "dark panel"}}
        differences = [state for state in neighbor if changed[state] != neighbor[state]]
        self.assertEqual(differences, ["at rest"])
        core = (ROOT / "goblins/SKILL.md").read_text(encoding="utf-8")
        for text in (
            self.instructions.split("## Test and revise\n")[1],
            core.split("## Review a screen before the owner sees it\n")[1].split("\n## ")[0],
        ):
            rule = re.search(r"(?m)^.*changed element with its neighbors .*$", text)
            with self.subTest(text=text[:40]):
                self.assertIsNotNone(rule)
                for state in neighbor:
                    self.assertIn(state, rule[0])
                self.assertRegex(text, r"difference.*reason.*remove")
                self.assertRegex(text, r"whole page or group, never only the changed")

    def test_counts_hidden_by_a_filter_menu_are_caught(self):
        skill = SKILL.read_text("utf-8")
        section = skill.split("## Tables, filters and dense screens\n")[1].split(
            "\n## "
        )[0]
        for expected in (
            r"tabs become filters, keep counts that need action in plain sight",
            r"list what a person can no longer find and check it against each job",
            r"active filter say what it shows and how to clear it",
            r"longest name, number and warning together at the narrowest width",
            r"largest amount and total just either side of each width where the layout",
            r"date more than a year old.*shows its year",
        ):
            with self.subTest(expected=expected):
                self.assertRegex(section, expected)

    def test_observation_leads_to_an_original_design_and_a_tested_choice(self):
        for requirement in (
            r"project's screens.*authorized template",
            r"real example.*same job",
            r"license.*permission.*before reuse",
            r"untrusted.*ignore",
            r"observations.*inferences.*unknowns",
            r"transfer.*intentional differences",
            r"two layouts.*side by side.*equal scale",
            r"realistic.*synthetic data.*long labels",
            r"visual hierarchy.*primary action",
            r"Test the chosen layout.*actual rendered",
        ):
            with self.subTest(requirement=requirement):
                self.assertRegex(self.instructions, requirement)

    def test_react_guidance_depends_on_the_local_stack(self):
        react = self.instructions.partition("## React projects only\n")[2].partition(
            "\n## "
        )[0]
        self.assertRegex(react, r"installed shadcn.*variants.*tokens")
        self.assertIn("Never install", react)
        self.assertRegex(react, r"children.*boolean")
        self.assertRegex(react, r"independent.*defer")
        self.assertRegex(react, r"React 18.*forwardRef")
        self.assertRegex(react, r"React 19.*`ref` as a prop")

    def test_visual_checks_do_not_substitute_for_interaction(self):
        for requirement in (
            r"matching viewport.*scale.*state",
            r"phone.*desktop",
            r"keyboard.*focus.*touch",
            r"contrast.*reduced motion",
            r"loading.*empty.*error.*retry.*success",
            r"preserve.*input.*selection",
            r"screenshot alone cannot verify behavior",
        ):
            with self.subTest(requirement=requirement):
                self.assertRegex(self.instructions, requirement)

    def test_findings_require_evidence_and_matched_rechecks(self):
        self.assertRegex(
            self.instructions, r"three most important real gaps.*evidence.*impact"
        )
        self.assertRegex(self.instructions, r"fewer.*none.*without inventing")
        self.assertRegex(self.instructions, r"review-only.*recommend.*stop")
        self.assertRegex(
            self.instructions, r"Fix .*recapture.*same sizes and states.*retest"
        )
        self.assertRegex(self.instructions, r"before declaring success")
        self.assertRegex(self.instructions, r"unavailable.*unverified.*next check")

    def test_blind_review_needs_authorization_and_cannot_be_self_certified(self):
        self.assertRegex(
            self.instructions,
            r"With authorization.*fresh independent reviewers.*shuffled",
        )
        self.assertIn("Do not reveal which is the mock", self.instructions)
        self.assertRegex(self.instructions, r"if either.*location.*impact")
        self.assertRegex(self.instructions, r"new reviewers.*no actionable")
        self.assertIn(
            "Separate self-review from independent findings", self.instructions
        )

    def test_only_reviewed_sources_are_linked_at_their_pinned_revisions(self):
        sources = {
            "MIT adaptations": {
                "morluto/rea/blob/c40ebb5785fe28941905ac9d14d6b84482a15c78": (
                    ".agents/skills/reverse-engineer-anything/SKILL.md",
                    "LICENSE",
                ),
                "VoltAgent/awesome-design-md/blob/f263c872e7ca1d41581cfee762df0017ce9018cc": (
                    "README.md",
                    "LICENSE",
                ),
                "Leonxlnx/taste-skill/blob/f6b76575f949707b4e3c37cd86cb44b0b98643e8": (
                    "skills/taste-skill/SKILL.md",
                    "README.md",
                    "LICENSE",
                ),
                "Dammyjay93/interface-design/blob/2f9be3206855bcb2d1d0af262c8bae25cba6658d": (
                    ".claude/skills/interface-design/SKILL.md",
                    "LICENSE",
                ),
                "shadcn-ui/ui/blob/e6e247e855b0a72d056db5645541a39399ddf6da": (
                    "skills/shadcn/SKILL.md",
                    "LICENSE.md",
                ),
                "vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937": (
                    "command.md",
                    "LICENSE",
                ),
            },
            "Study only": {
                "vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97": (
                    "skills/react-best-practices/SKILL.md",
                    "skills/composition-patterns/SKILL.md",
                ),
                "pbakaus/impeccable/blob/637e3adaa1adc72a38bbb80c82e1f200f239ceec": (
                    "skill/reference/critique-rubric.md",
                    "LICENSE",
                    "NOTICE.md",
                ),
                "anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0": (
                    "skills/frontend-design/SKILL.md",
                    "skills/frontend-design/LICENSE.txt",
                ),
            },
            "Links only": {
                "markmead/hyperui/blob/01d8d6d95a86c2a854d1cec2818bdfd5890b2380": (
                    "README.md",
                ),
                "tabler/tabler/blob/3c9ec382a9d196476312243e767bac2f04617fe4": (
                    "README.md",
                ),
                "google-labs-code/design.md/blob/326ec860e51fce0241ce4d750df0fe880a374759": (
                    "README.md",
                ),
                "nextlevelbuilder/ui-ux-pro-max-skill/blob/220148514edcea428b28176f25f9b5e47c702db2": (
                    "README.md",
                ),
                "dembrandt/dembrandt/blob/aaa085ed5cb77a5dcea6912ff0192ed5e353e57d": (
                    "README.md",
                ),
            },
        }
        link_count = 0
        for category, revisions in sources.items():
            with self.subTest(category=category):
                section = self.credits.partition(category)[2].partition("\n\n")[2]
                expected = [
                    f"https://github.com/{revision}/{file}"
                    for revision, files in revisions.items()
                    for file in files
                ]
                self.assertCountEqual(
                    re.findall(r"\]\(([^)]+)\)", section.partition("\n\n")[0]), expected
                )
                link_count += len(expected)
        self.assertEqual(self.text.count("://"), link_count)

    def test_adaptations_share_the_complete_identical_mit_terms(self):
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        notices = "\n\n".join(
            f"Copyright (c) {holder}"
            for holder in (
                "2026 SIQstack",
                "2026 Leonxlnx",
                "2026 VoltAgent",
                "2026 morluto",
                "2023 shadcn",
                "2025 Vercel Labs",
                "2026 Damola Akinleye",
            )
        )
        self.assertIn(
            license_text.replace("Copyright (c) 2026 SIQstack", notices),
            self.credits,
        )
        self.assertEqual(self.credits.count("Copyright (c)"), 7)
