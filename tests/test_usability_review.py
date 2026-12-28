"""Offline checks for the usability review before the owner sees a screen."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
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
            section(core, "\n## Review a screen before the owner").split()
        )
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        cls.guide = " ".join(section(guide, "### Optional usability review").split())
        setup = (ROOT / "goblins/setup.md").read_text(encoding="utf-8")
        cls.setup = " ".join(section(setup, "### Optional usability review").split())

    def test_brief_names_the_user_device_task_and_existing_flow(self):
        place = (ROOT / "goblins/placement.md").read_text(encoding="utf-8")
        brief = " ".join(section(place, "### Keep context in the same project").split())
        self.assertRegex(
            self.rule,
            r"three lines: who uses it, on which device, what they want done"
            r" and what happens after the main click",
        )
        self.assertRegex(self.rule, r"already does that .*even switched off")
        # One wording, so the worker brief points at the rule.
        self.assertRegex(
            brief,
            r"screen starts with the three lines under \[Review a screen\]"
            r"\(SKILL\.md#review-a-screen-before-the-owner-sees-it\)",
        )

    def test_a_fresh_helper_reviews_the_rendered_page_at_two_widths(self):
        self.assertRegex(
            self.rule,
            r"fresh helper that did not build it reviews the rendered page, not the"
            r" code, at 390 and 1280 wide.*`turtleneck` at level Full for the task,"
            r" then `turtleneck-ui` for spacing",
        )

    def test_without_turtleneck_a_fresh_helper_walks_the_same_task(self):
        self.assertRegex(
            self.rule,
            r"If one is missing, say so and do the same walk by hand",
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
            r"names anything removed since the previous version.*pictures.*sections",
        )
        self.assertRegex(
            self.rule,
            r"about phone layout needs a measurement for overflow.*covering another",
        )
        self.assertRegex(
            self.rule,
            r"\"keep\" never contradicts a fact the page states or a built flow",
        )

    def test_a_text_that_nobody_needs_goes_and_a_sentence_fixes_nothing(self):
        review = (ROOT / "goblins/review.md").read_text(encoding="utf-8")
        text = " ".join(section(review, "### Text on a screen").split())
        design = (ROOT / "companions/goblins/goblins-design/SKILL.md").read_text(
            encoding="utf-8"
        )
        words = " ".join(section(design, "## Text on the screen").split())
        place = (ROOT / "goblins/placement.md").read_text(encoding="utf-8")
        brief = " ".join(section(place, "### Keep context in the same project").split())

        self.assertRegex(
            self.rule,
            r"3\. \*\*Two reviews\..*It asks to remove every \[text nobody needs\]"
            r"\(review\.md#text-on-a-screen\)\. 4\. \*\*Fix\.",
        )
        self.assertRegex(self.rule, r"A new sentence is the last resort\..*5\. ")
        self.assertRegex(
            review, r"Screen reviewer \|.*\[every text\]\(#text-on-a-screen\)"
        )
        for rule in (text, words):
            with self.subTest(rule=rule[:40]):
                self.assertRegex(rule, r"Headings, labels, amounts and buttons")
                self.assertRegex(
                    rule, r"List every other text and say what somebody would do wrong"
                )
                self.assertRegex(rule, r"only useful.*behind a tap that is already there")
                self.assertRegex(rule, r"the number, the label or the layout")
                self.assertRegex(rule, r"not (?:fixed )?by adding a sentence")
                self.assertRegex(
                    rule,
                    r"Errors, consent, prices, legal notices, required credits and"
                    r" accessibility labels stay",
                )
        self.assertRegex(text, r"a new one that is still needed stands on the owner's card with its reason")
        self.assertRegex(
            self.guide, r"each text that is no heading, label, amount or button.*nobody needs goes"
        )
        # The shipping flow gets this rule only with its brief.
        for page in (brief, (ROOT / "goblins/shipping.md").read_text(encoding="utf-8")):
            with self.subTest(page=page[:40]):
                self.assertRegex(
                    page,
                    r"brief.* starts with the three lines.*rules for its"
                    r" \[text\]\(review\.md#text-on-a-screen\)",
                )

    def test_the_owner_card_shows_task_fixes_and_what_is_left(self):
        self.assertRegex(
            self.rule,
            r"owner's card shows the task line, what was fixed and what is left"
            r", next to the pictures",
        )

    def test_review_is_read_only(self):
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
                self.assertRegex(text, r"(?s)turtleneck.s changes.*manual reinstall")
                self.assertRegex(text, r"(?i)only when the owner asks|optional")
        self.assertRegex(self.setup, r"Never install them without the owner's yes")

    def test_install_text_names_both_skill_folders_and_how_to_choose(self):
        for text in (self.guide, self.setup):
            with self.subTest(text=text[:40]):
                self.assertRegex(
                    text, r"`~/\.agents/skills`.*`~/\.claude/skills` for Claude Code"
                )

    def test_install_never_overwrites_and_gives_the_source_line_command(self):
        for text in (self.guide, self.setup):
            with self.subTest(text=text[:40]):
                self.assertRegex(text, r"(?i)never overwrites?")
        self.assertIn(
            f"printf '\\nsource: https://github.com/zooperfun/turtleneck/tree/{PINNED}"
            "/skills/turtleneck\\n' >> ~/.agents/skills/turtleneck/SKILL.md",
            self.guide,
        )
        self.assertIn(
            '[IO.File]::AppendAllText("$HOME/.agents/skills/turtleneck/SKILL.md", '
            f'"`nsource: https://github.com/zooperfun/turtleneck/tree/{PINNED}'
            '/skills/turtleneck`n")',
            self.guide,
        )

    def test_install_checks_every_skill_folder_before_creating_anything(self):
        self.assertRegex(
            self.setup,
            r"stop before creating anything if any of the three `skills/` folders"
            r" is missing",
        )
        self.assertRegex(
            self.setup, r"folder without `SKILL\.md`, say it is incomplete"
        )
        self.assertRegex(self.guide, r"lacks one of the three skills")
        self.assertRegex(self.guide, r"incomplete when it has no `SKILL\.md`")

    def test_review_runs_on_every_screen_and_needs_no_extra_consent(self):
        self.assertNotIn("asks for that review", self.setup)
        self.assertRegex(
            self.setup,
            r"installed only when the owner asks for them\. Without them a fresh"
            r" helper does the same walk by hand",
        )
        self.assertNotRegex(self.setup, r", otherwise the review")
        self.assertRegex(self.rule, r"needs no extra consent")

    def test_guide_claims_only_unanswered_questions(self):
        self.assertNotIn("fair share", self.guide)
        self.assertIn("it found unanswered questions on a screen", self.guide)

    def test_documented_install_copies_all_three_skills(self):
        for text in (self.guide, self.setup):
            for name in ("turtleneck", "turtleneck-ui", "turtleneck-deslop"):
                with self.subTest(name=name):
                    self.assertRegex(text, rf"\b{re.escape(name)}\b")


def block(text, language, marker):
    blocks = re.findall(rf"```{language}\n(.*?)```", text, re.DOTALL)
    found = [code for code in blocks if marker in code]
    assert len(found) == 1, f"one {language} block with {marker!r}"
    return found[0]


def tree(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


class DocumentedInstallRunTests(unittest.TestCase):
    """Run the GUIDE's install commands against a local fake upstream."""

    NAMES = ("turtleneck", "turtleneck-ui", "turtleneck-deslop")
    URL = "https://github.com/zooperfun/turtleneck.git"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(os.path.realpath(temporary.name))
        self.home = self.base / "home"
        self.home.mkdir()
        self.temp = self.base / "temp"
        self.temp.mkdir()
        config = self.base / "gitconfig"
        config.write_text("", encoding="utf-8")
        upstream = self.base / "upstream"
        self.environment = dict(
            os.environ,
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            INSTALL_TEST_HOME=str(self.home),
            TMPDIR=str(self.temp),
            TEMP=str(self.temp),
            TMP=str(self.temp),
            # A first pwsh run takes a named mutex for its telemetry id, and .NET
            # backs that mutex with a .dotnet folder in the temp folder.
            POWERSHELL_TELEMETRY_OPTOUT="1",
            GIT_CONFIG_GLOBAL=str(config),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.com",
            # Send the clone to the fake upstream and refuse any other https fetch.
            GIT_CONFIG_COUNT="2",
            GIT_CONFIG_KEY_0=f"url.{upstream.as_posix()}.insteadOf",
            GIT_CONFIG_VALUE_0=self.URL,
            GIT_CONFIG_KEY_1="protocol.https.allow",
            GIT_CONFIG_VALUE_1="never",
        )
        self.expected = self.make_upstream(upstream)
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        self.guide = section(guide, "### Optional usability review")
        self.skills = self.home / ".agents/skills"

    def git(self, folder, *arguments):
        return subprocess.run(
            ["git", "-C", str(folder), *arguments],
            env=self.environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout.strip()

    def make_upstream(self, upstream):
        files = {
            "LICENSE": b"MIT License\n",
            "NOTICE.md": b"# Notice\n",
            "README.md": b"# Fake upstream\n",
            "skills/turtleneck/references/levels.md": b"Levels\n",
            "skills/turtleneck/scripts/measure.js": b"// never run\n",
        }
        for name in self.NAMES:
            files[f"skills/{name}/SKILL.md"] = (
                f"---\nname: {name}\ndescription: Fake.\n---\n\nReview.\n".encode()
            )
        for name, content in files.items():
            path = upstream / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.git(upstream.parent, "init", "--quiet", "-b", "main", str(upstream))
        self.git(upstream, "add", ".")
        self.git(upstream, "commit", "--quiet", "-m", "pinned")
        self.pin = self.git(upstream, "rev-parse", "HEAD")
        # The branch moves on, so only an exact checkout gives the pinned files.
        (upstream / "skills/turtleneck/SKILL.md").write_bytes(b"later\n")
        self.git(upstream, "commit", "--quiet", "-am", "later")
        expected = {}
        for name in self.NAMES:
            prefix = f"skills/{name}/"
            for path, content in files.items():
                if path.startswith(prefix):
                    expected[f"{name}/{path[len(prefix) :]}"] = content
            expected[f"{name}/LICENSE"] = files["LICENSE"]
            expected[f"{name}/NOTICE.md"] = files["NOTICE.md"]
            expected[f"{name}/SKILL.md"] += self.source_line(name)
        return expected

    def source_line(self, name):
        return (
            "\nsource: https://github.com/zooperfun/turtleneck/tree/"
            f"{self.pin}/skills/{name}\n"
        ).encode()

    def shells(self):
        bash = shutil.which("bash")
        if bash:
            yield "bash", bash
        powershell = shutil.which(os.environ.get("TEST_POWERSHELL", "pwsh"))
        if powershell:
            yield "powershell", powershell

    def run_code(self, kind, shell, code):
        if kind == "bash":
            command = [shell, "-c", code]
        else:
            # PowerShell reads $HOME from the profile, so point it at the throwaway home.
            command = [
                shell,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Set-Variable -Name HOME -Value $env:INSTALL_TEST_HOME -Force\n" + code,
            ]
        return subprocess.run(
            command,
            cwd=self.base,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def install(self, kind, shell, pin=None):
        code = block(self.guide, "sh" if kind == "bash" else "powershell", "git clone")
        self.assertEqual(code.count(PINNED), 1, "the pin is written once")
        self.assertNotIn(f"tree/{PINNED}", code)
        return self.run_code(kind, shell, code.replace(PINNED, pin or self.pin))

    def assert_clean_temp(self):
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_fresh_install_creates_the_folder_and_rerun_stops(self):
        shells = list(self.shells())
        if not shells:
            self.skipTest("no bash or PowerShell")
        for kind, shell in shells:
            with self.subTest(shell=kind):
                shutil.rmtree(self.home / ".agents", ignore_errors=True)

                first = self.install(kind, shell)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                self.assertEqual(tree(self.skills), self.expected)
                self.assertFalse(
                    any(b"\r" in data for data in tree(self.skills).values())
                )
                self.assert_clean_temp()

                edited = self.skills / "turtleneck/references/levels.md"
                edited.write_bytes(b"My own edit\n")
                before = tree(self.skills)
                again = self.install(kind, shell)
                output = again.stdout + again.stderr
                self.assertNotEqual(again.returncode, 0, output)
                self.assertIn("nothing was installed or overwritten", output)
                self.assertNotIn("Add its source line", output)
                self.assertEqual(tree(self.skills), before)
                self.assert_clean_temp()

                # A folder installed earlier without the line gets the printed command.
                skill = self.skills / "turtleneck-ui/SKILL.md"
                original = self.expected["turtleneck-ui/SKILL.md"]
                skill.write_bytes(original[: -len(self.source_line("turtleneck-ui"))])
                stopped = self.install(kind, shell)
                self.assertNotEqual(stopped.returncode, 0)
                lines = [
                    line.split("Add its source line: ", 1)[1]
                    for line in (stopped.stdout + stopped.stderr).splitlines()
                    if "Add its source line: " in line
                ]
                self.assertEqual(len(lines), 1, stopped.stdout + stopped.stderr)
                added = self.run_code(kind, shell, lines[0])
                self.assertEqual(added.returncode, 0, added.stdout + added.stderr)
                self.assertEqual(skill.read_bytes(), original)

    def test_guide_one_line_command_adds_the_source_line(self):
        shells = list(self.shells())
        if not shells:
            self.skipTest("no bash or PowerShell")
        for kind, shell in shells:
            with self.subTest(shell=kind):
                skill = self.skills / "turtleneck/SKILL.md"
                skill.parent.mkdir(parents=True, exist_ok=True)
                skill.write_bytes(b"---\nname: turtleneck\n---\n")
                code = block(
                    self.guide,
                    "sh" if kind == "bash" else "powershell",
                    "turtleneck/SKILL.md",
                )
                result = self.run_code(kind, shell, code)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(
                    skill.read_bytes(),
                    b"---\nname: turtleneck\n---\n\nsource: "
                    b"https://github.com/zooperfun/turtleneck/tree/"
                    + PINNED.encode()
                    + b"/skills/turtleneck\n",
                )

    def test_wrong_commit_is_refused_and_installs_nothing(self):
        shells = list(self.shells())
        if not shells:
            self.skipTest("no bash or PowerShell")
        for kind, shell in shells:
            for label, pin in (
                ("unknown", "0" * 40),
                ("abbreviated", self.pin[:12]),
            ):
                with self.subTest(shell=kind, pin=label):
                    shutil.rmtree(self.skills, ignore_errors=True)
                    result = self.install(kind, shell, pin=pin)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(self.skills.exists())
                    self.assert_clean_temp()
                    if label == "unknown":
                        self.assertIn(
                            f"Commit {pin} was not found, so nothing was installed.",
                            result.stdout + result.stderr,
                        )

    def test_commit_missing_a_skill_folder_installs_nothing(self):
        shells = list(self.shells())
        if not shells:
            self.skipTest("no bash or PowerShell")
        upstream = self.base / "upstream"
        self.git(upstream, "rm", "--quiet", "-r", "skills/turtleneck-deslop")
        self.git(upstream, "commit", "--quiet", "-m", "no deslop")
        pin = self.git(upstream, "rev-parse", "HEAD")
        for kind, shell in shells:
            with self.subTest(shell=kind):
                result = self.install(kind, shell, pin=pin)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertIn(
                    f"Commit {pin} has no skills/turtleneck-deslop, so nothing was"
                    " installed.",
                    output,
                )
                self.assertFalse(self.skills.exists())
                self.assert_clean_temp()

    def test_existing_folder_without_skill_file_is_reported_incomplete(self):
        shells = list(self.shells())
        if not shells:
            self.skipTest("no bash or PowerShell")
        folder = self.skills / "turtleneck-ui"
        folder.mkdir(parents=True)
        for kind, shell in shells:
            with self.subTest(shell=kind):
                result = self.install(kind, shell)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertIn(
                    "turtleneck-ui has no SKILL.md, so it is incomplete.", output
                )
                self.assertNotIn("Add its source line", output)
                self.assertEqual(list(self.skills.iterdir()), [folder])
                self.assertEqual(list(folder.iterdir()), [])
                self.assert_clean_temp()


if __name__ == "__main__":
    unittest.main()
