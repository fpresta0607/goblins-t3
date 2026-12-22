"""Keep the rules short and each answer in one place."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "goblins"
# What Global CEO loads on every turn. It was 111,471 bytes before the shipping flow.
EVERY_TURN = ("SKILL.md", "inbox.md", "fallback.md")
BUDGET = 60_000


def read(name):
    return (RULES / name).read_text(encoding="utf-8")


class RuleTextTests(unittest.TestCase):
    def test_the_rules_read_on_every_turn_stay_within_their_budget(self):
        size = sum(len(read(name).encode()) for name in EVERY_TURN)
        self.assertLess(size, BUDGET, "Move rare rules to a file with a trigger")

    def test_merge_permission_is_answered_in_one_place(self):
        for name in ("github.md", "inbox.md", "away.md", "placement.md"):
            with self.subTest(name=name):
                self.assertNotRegex(
                    read(name),
                    r"(?i)merg\w*[^.\n]*(?:always asks?|needs the owner's yes)",
                )
        self.assertRegex(
            read("github.md"),
            r"Every landing.*\(SKILL\.md#one-merge-answer\)",
        )
        self.assertRegex(
            read("inbox.md"),
            r"Away mode adds no permission to merge.*takes none away",
        )

    def test_nothing_is_held_or_moved_because_of_a_forecast(self):
        accounts = read("fallback.md").split("### Accounts\n")[1].split("\n### ")[0]
        self.assertRegex(
            accounts,
            r"Nothing is held, paused or moved because of a predicted run-out time or a"
            r" low reading\.\n  Only a reading of out or a stop counts",
        )
        for name in ("fallback.md", "recovery.md"):
            self.assertNotRegex(read(name), r"(?i)below 5%|stop at a safe step")

    def test_urgent_only_accounts_keep_other_work_on_its_own_account(self):
        accounts = read("fallback.md").split("### Accounts\n")[1].split("\n### ")[0]
        self.assertRegex(
            accounts, r"Read `moves` in the `ready` or `limits` output before any switch"
        )
        self.assertRegex(
            accounts, r"`urgent`, only work.*and the rest is held for its own account"
        )
        self.assertRegex(accounts, r"`never_move_to`.*never moves.*last resort")

    def test_every_rule_file_is_named_with_its_trigger(self):
        entry = read("SKILL.md")
        for path in RULES.glob("*.md"):
            if path.name != "SKILL.md":
                with self.subTest(name=path.name):
                    self.assertEqual(
                        len(re.findall(rf"(?m)^- \[.*\]\({path.name}\) .", entry)), 1
                    )


if __name__ == "__main__":
    unittest.main()
