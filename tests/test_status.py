"""Exercise the snapshot template and inbox rules with synthetic evidence only."""

import re
import unittest
from datetime import date, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path
from xml.etree import ElementTree

PACKAGE = Path(__file__).resolve().parents[1] / "goblins"
TEMPLATE = (PACKAGE / "status.html").read_text(encoding="utf-8")
BODY = TEMPLATE.split("<body>")[1].split("</body>")[0]
INBOX = (PACKAGE / "inbox.md").read_text(encoding="utf-8")
COSTS = INBOX.partition("### Optional GitHub costs")[2].split("\n### ")[0]
SCHEDULES = (PACKAGE / "schedules.md").read_text(encoding="utf-8")


def fill(facts):
    def render(block, values):
        def value(match):
            group, content, field = match.groups()
            if group:
                rows = values.get(group, [{}])
                return "".join(render(content, values | row) for row in rows)
            if field.endswith("_STATE_CLASS"):
                return "is-unknown"
            return escape(values.get(field, "Unknown"))

        return re.sub(
            r"<!-- repeat (\w+): start -->(.*?)<!-- repeat \1: end -->|\{\{([A-Z_]+)\}\}",
            value,
            block,
            flags=re.DOTALL,
        )

    markup = BODY.replace("<template>", "").replace("</template>", "")
    return ElementTree.fromstring(render(markup, facts))


def cost_facts(snapshot):
    facts = snapshot.find(".//table/../dl")
    return {
        key.text: value.text
        for key, value in zip(facts.findall("dt"), facts.findall("dd"), strict=True)
    }


class StatusTests(unittest.TestCase):
    def test_prioritized_actions_precede_managers_diagnostics_prs_and_usage(self):
        actions = ["Your step", "Approve", "Answer"]
        snapshot = fill(
            {
                "action": [{"ACTION_KIND": kind} for kind in actions],
                "DECISION_COUNT": "3",
                "OPEN_PR_COUNT": "0",
                "pull": [],
            }
        )

        self.assertEqual(
            [heading.text.strip() for heading in snapshot.findall("h2")],
            [
                "Needs you",
                "All managers",
                "Diagnostics",
                "Open pull requests",
                "GitHub metered usage",
            ],
        )
        self.assertEqual(
            [item.text for item in snapshot.findall("ol/li/span[1]")], actions
        )
        self.assertEqual(snapshot.findtext("h2/span"), "3")
        self.assertEqual(snapshot.findall("ul/li"), [])
        self.assertIsNone(snapshot.find(".//button"))
        self.assertIsNone(snapshot.find(".//form"))

    def test_completed_managers_keep_their_own_workers_and_missing_evidence(self):
        managers = [
            {
                "MANAGER_NAME": name,
                "MANAGER_STATE": state,
                "worker": [{"WORKER_NAME": worker} for worker in workers],
            }
            for name, state, workers in (
                ("Blue", "Working", ["Pip", "Kit"]),
                ("Red", "Finished", ["Mica"]),
                ("Green", "Settled", []),
            )
        ]
        snapshot = fill({"manager": managers, "COVERAGE_NOTE": "One machine offline"})

        rows = snapshot.findall(".//article")
        self.assertEqual(
            [row.findtext("div/h3") for row in rows], ["Blue", "Red", "Green"]
        )
        self.assertEqual(
            [row.findtext("div/span") for row in rows],
            ["Working", "Finished", "Settled"],
        )
        self.assertEqual(
            [[worker.text for worker in row.findall("ul/li/b")] for row in rows],
            [["Pip", "Kit"], ["Mica"], []],
        )
        self.assertIn("One machine offline", snapshot.itertext())
        self.assertEqual(snapshot.findtext("div/section/p[2]"), "Unknown")

    def test_diagnostics_and_pull_requests_repeat_without_leaking_between_projects(
        self,
    ):
        facts = {"PR_CHECKS": "Pending", "SCHEDULE_RESULT": "Failed"}
        names = ["North", "South"]
        for group, field in (
            ("schedule", "SCHEDULE_NAME"),
            ("machine", "MACHINE_NAME"),
            ("version", "VERSION_SCOPE"),
            ("pull", "PR_PROJECT"),
        ):
            facts[group] = [{field: name} for name in names]
        snapshot = fill(facts)

        for name in names:
            self.assertEqual(list(snapshot.itertext()).count(name), 4)
        self.assertEqual(list(snapshot.itertext()).count("Failed"), 2)
        self.assertEqual(list(snapshot.itertext()).count("Pending"), 2)
        self.assertEqual(len(snapshot.findall("ul/li")), 2)

    def test_default_snapshot_has_no_cost_fields_including_plain_text(self):
        snapshot = ElementTree.fromstring(BODY)
        optional = snapshot.find("template")
        self.assertIsNotNone(optional)
        snapshot.remove(optional)

        self.assertNotIn("COST_", ElementTree.tostring(snapshot, encoding="unicode"))
        self.assertEqual(snapshot.findtext("details/pre"), "{{PLAIN_TEXT_SUMMARY}}")
        self.assertNotRegex(TEMPLATE, r"(?i)http-equiv|\b(?:src|href)=|\$\d")
        self.assertIn("prefers-color-scheme: dark", TEMPLATE)
        self.assertIn("max-width:", TEMPLATE)

    def test_untrusted_names_and_plain_text_remain_text(self):
        label = """A & B <img src="x"/> 'quoted' {{COST_NET}}"""
        fields = (
            "MANAGER_NAME",
            "WORKER_NAME",
            "MACHINE_NAME",
            "COST_PROJECT",
            "COST_WARNING",
            "PLAIN_TEXT_SUMMARY",
        )

        snapshot = fill(dict.fromkeys(fields, label))

        self.assertEqual(list(snapshot.itertext()).count(label), len(fields))
        self.assertEqual(snapshot.findtext("details/pre"), label)
        self.assertIsNone(snapshot.find(".//img"))
        self.assertNotRegex(BODY, r"<[^>]*\{\{(?!\w+_STATE_CLASS\}\})")

    def test_private_opt_in_and_evidence_gaps_override_verified_figures(self):
        rules = re.findall(
            r"^\| ([^|\n]+) \| (\w+) \| [^|\n]+ \|$", COSTS, re.MULTILINE
        )
        denied = "Access unavailable or denied"
        for conditions, expected in (
            ({"Outside the verified private inbox", denied}, "Omit"),
            ({"Missing or revoked authorization", denied}, "Omit"),
            ({denied}, "Unknown"),
            ({"Empty, malformed, partial, stale or late data"}, "Unknown"),
            ({"Detail disagrees with the summary"}, "Unknown"),
            ({"No direct allowance evidence"}, "Unknown"),
            ({"First or unchanged warning condition"}, "Omit"),
            (set(), "Show"),
        ):
            with self.subTest(conditions=conditions):
                events = conditions | {"Verified figure"}
                action = next(
                    (action for event, action in rules if event in events), None
                )
                self.assertEqual(action, expected)

        briefing, monitor = SCHEDULES.split("### Monitor prompt")
        self.assertRegex(briefing, r"separate.*opt-in.*inbox.md#optional-github-costs")
        self.assertRegex(monitor, r"Never.*billing")
        self.assertRegex(COSTS, r"Never.*expand access")
        self.assertRegex(
            COSTS, r"limited to projects.*only summaries.*repository.*verify"
        )
        self.assertRegex(COSTS, r"Only with payer-wide authorization.*usage.*detail")
        self.assertRegex(COSTS, r"free minutes.*payer.*cycle")

    def test_project_comparison_uses_net_once_and_rounds_only_for_display(self):
        items = [
            {"grossAmount": 3, "discountAmount": 3, "netAmount": 0},
            {"grossAmount": 2, "discountAmount": 1, "netAmount": 1},
            {"netAmount": Decimal("0.004")},
            {"netAmount": Decimal("0.004")},
        ]
        fields = re.findall(r"usageItems\[\]\.(\w+)", COSTS)
        self.assertEqual(fields, ["netAmount"])
        net = sum(row[fields[0]] for row in items)
        table = fill(
            {
                "COST_PROJECT": "A & B",
                "COST_PROJECT_NET": f"{net:.2f}",
                "COST_PROJECT_PRIOR": "0.00",
                "COST_NET": f"{net:.2f}",
                "COST_PRIOR": "0.00",
                "COST_MONTH": "Jan 2032",
                "COST_PRIOR_MONTH": "Dec 2031",
            }
        ).find(".//table")

        self.assertEqual(
            [cell.text for cell in table.findall(".//th[@scope='col']")],
            ["Project", "Jan 2032 to date", "Dec 2031 full month"],
        )
        self.assertEqual(
            [cell.text for cell in table.findall("tbody/tr/*")],
            ["A & B", "1.01", "0.00"],
        )
        self.assertEqual(
            [cell.text for cell in table.findall("tfoot/tr/td")], ["1.01", "0.00"]
        )
        self.assertIn("Unattributed", COSTS)

    def test_daily_discrepancy_preserves_the_summary_and_explains_coverage(self):
        messages = re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \|$", COSTS, re.MULTILINE)
        summary = [Decimal(0), Decimal("1.20"), Decimal("0.37")]
        detail = [Decimal(0), Decimal("1.20"), Decimal("0.21")]
        monthly = Decimal("1.57")
        self.assertNotEqual(monthly, sum(detail))
        for rows, complete, expected in (
            (detail, True, "Open UTC day only"),
            (detail, False, "Incomplete coverage"),
            (detail[:-1], True, "Incomplete coverage"),
            ([detail[1], detail[0], detail[2]], True, "Totals differ"),
            ([*detail[:2], Decimal("0.369")], True, "Open UTC day only"),
        ):
            with self.subTest(rows=rows, complete=complete):
                evidence = {"Totals differ"}
                if not complete or len(rows) != len(summary):
                    evidence.add("Incomplete coverage")
                if (
                    rows[:-1] == summary[:-1]
                    and monthly - summary[-1] == sum(rows) - rows[-1]
                ):
                    evidence.add("Open UTC day only")
                condition, note = next(
                    (label, text) for label, text in messages if label in evidence
                )
                self.assertEqual(condition, expected)
                self.assertEqual(
                    "today" in note.lower(), expected == "Open UTC day only"
                )
                snapshot = fill(
                    {
                        "COST_NET": str(monthly),
                        "COST_COVERAGE": note,
                        "PLAIN_TEXT_SUMMARY": note,
                    }
                )
                costs = snapshot.find(".//section[@class='tile costs']")
                self.assertEqual(costs.findtext("table/tfoot/tr/td"), "1.57")
                self.assertTrue(costs.findtext("p").startswith(note))
                self.assertEqual(snapshot.findtext("details/pre"), note)
                self.assertEqual(cost_facts(snapshot)["Month-end estimate"], "Unknown")

    def test_matching_discounts_cannot_fix_an_inconsistent_reported_net(self):
        summary = {"grossAmount": 7, "discountAmount": 4, "netAmount": 2}
        detail = [
            {"grossAmount": 4, "discountAmount": 4, "netAmount": 0},
            {"grossAmount": 1, "discountAmount": 0, "netAmount": 1},
        ]
        self.assertEqual(
            sum(row["discountAmount"] for row in detail), summary["discountAmount"]
        )
        net = summary[re.search(r"usageItems\[\]\.(\w+)", COSTS)[1]]
        self.assertNotEqual(net, sum(row["netAmount"] for row in detail))
        self.assertNotEqual(net, summary["grossAmount"] - summary["discountAmount"])
        note = re.search(r"“(Provisional\.[^”]+)”", COSTS)[1]
        snapshot = fill({"COST_NET": str(net), "COST_COVERAGE": note})
        self.assertEqual(snapshot.findtext(".//tfoot/tr/td"), "2")
        self.assertIn(note, snapshot.findtext(".//section[@class='tile costs']/p"))

    def test_matched_days_exclude_today_and_cap_at_the_shorter_month(self):
        self.assertRegex(COSTS, r"complete UTC days.*shorter month")
        self.assertRegex(COSTS, r"percentage.*zero")
        for today, previous, count in (
            (date(2032, 1, 1), "Dec 2031", 0),
            (date(2032, 1, 9), "Dec 2031", 8),
            (date(2032, 3, 31), "Feb 2032", 29),
            (date(2033, 3, 31), "Feb 2033", 28),
        ):
            with self.subTest(today=today):
                prior = today.replace(day=1) - timedelta(days=1)
                days = min(today.day - 1, prior.day)
                comparison = f"First {days} days" if days else "Unknown"
                snapshot = fill(
                    {
                        "COST_PRIOR_MONTH": prior.strftime("%b %Y"),
                        "COST_COMPARISON": comparison,
                    }
                )
                self.assertIn(previous + " full month", list(snapshot.itertext()))
                self.assertEqual(
                    cost_facts(snapshot)["Same days"],
                    f"First {count} days" if count else "Unknown",
                )

    def test_estimates_and_warnings_are_distinct_from_actuals(self):
        self.assertRegex(COSTS, r"seven consecutive.*complete.*days")
        self.assertRegex(COSTS, r"month to date.*last three complete days")
        self.assertRegex(COSTS, r"owner.*monthly warning limit.*currency")
        self.assertRegex(COSTS, r"new crossing.*comparable private snapshot")
        self.assertRegex(COSTS, r"actual net.*agreed limit")
        self.assertRegex(COSTS, r"Suppress.*repeated.*queued")
        self.assertRegex(COSTS, r"savings only.*dated evidence.*net cost")
        complete_days = [1] * 7 + [4] * 3
        subtotal = Decimal(sum(complete_days))
        rates = subtotal / len(complete_days), Decimal(sum(complete_days[-3:])) / 3
        remaining_days = 29 - len(complete_days)
        estimate = " to ".join(str(subtotal + remaining_days * rate) for rate in rates)

        snapshot = fill(
            {"COST_RANGE": estimate, "COST_NET": "28", "COST_WARNING": "Limit reached"}
        )
        values = cost_facts(snapshot)
        self.assertEqual(snapshot.findtext(".//tfoot/tr/td"), "28")
        self.assertEqual(values["Month-end estimate"], "55.1 to 95")
        self.assertEqual(values["New warning"], "Limit reached")
        self.assertEqual(values["Actions allowance"], "Unknown")

    def test_near_limit_warning_requires_a_new_crossing_by_actual_spend(self):
        setup = (PACKAGE / "setup.md").read_text(encoding="utf-8")
        self.assertIn("inbox.md#optional-github-costs", setup)
        self.assertIn("only in the private inbox", setup)
        percentage = re.search(r"actual net reaches (\d+)% of the agreed limit", COSTS)
        self.assertIsNotNone(percentage)
        threshold = Decimal(50) * Decimal(percentage[1]) / 100
        for prior, current, warn in (
            (None, "45", False),
            ("20", "44.99", False),
            ("44.99", "45", True),
            ("45", "46", False),
            ("40", "51", True),
        ):
            with self.subTest(prior=prior, current=current):
                crossing = prior is not None and Decimal(prior) < threshold <= Decimal(
                    current
                )
                self.assertEqual(crossing, warn)


if __name__ == "__main__":
    unittest.main()
