"""Keep the rules short and each answer in one place."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "goblins"
# What each role loads on every turn. Global CEO's share was 111,471 bytes before the
# shipping flow. The live overview added about 1,400 bytes to both, the free choice of
# accounts about 460, the last-call rule for a question card about 120, leaving a
# shipping run's chats alone about 240, shared work between chats about 320 and the
# Python of a Mac about 100.
BUDGETS = {
    "Global CEO": (("SKILL.md", "inbox.md", "fallback.md"), 59_020),
    "manager": (("SKILL.md", "fallback.md"), 40_050),
}


def read(name):
    return (RULES / name).read_text(encoding="utf-8")


def part(name, heading):
    level = heading.split(" ")[0]
    text = f"\n{read(name)}".split(f"\n{heading}\n", 1)[1]
    return re.split(rf"(?m)^#{{1,{len(level)}}} ", text)[0]


class RuleTextTests(unittest.TestCase):
    def test_the_rules_read_on_every_turn_stay_within_their_budget(self):
        for role, (names, budget) in BUDGETS.items():
            with self.subTest(role=role):
                size = sum(len(read(name).encode()) for name in names)
                self.assertLess(
                    size, budget, "Move rare rules to a file with a trigger"
                )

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

    def test_a_manager_writes_shared_work_down_before_a_helper_gets_it(self):
        launch = part("placement.md", "### Launch and reconcile")
        self.assertRegex(
            launch,
            r"Only where the project.*SKILL\.md#share-work-between-chats"
            r".*`add-task` before giving it out",
        )
        self.assertRegex(
            launch,
            r"several of these tasks belong to one issue, only the first gets `--issue`.*others name"
            r" the issue in their title",
        )
        self.assertRegex(
            launch, r"brief names the ID.*helper begins with `read` and `claim`"
        )

    def test_a_task_stays_taken_when_its_helper_cannot_claim_it(self):
        self.assertRegex(
            part("placement.md", "### Launch and reconcile"),
            r"helper's machine has no shared work, the manager claims the task, keeps it with"
            r" `read --task <task ID>` at each turn and finishes it with the helper's result\.\n"
            r"A claim ends after an hour without a command, and then the manager claims it again\.\n"
            r"If another chat has taken the task by then, the manager saves the helper's result with"
            r" `add-fact` and tells that chat",
        )

    def test_the_way_back_to_the_release_before_the_new_database_is_named(self):
        rows = {
            cells[0]: cells[1:]
            for line in part("setup.md", "### Shared work").splitlines()
            if line.startswith("| ")
            for cells in [[cell.strip() for cell in line.strip("|").split("|")]]
        }
        action, step = rows["Goblins goes back to 0.9.0"]
        self.assertEqual(action, "Ask once")
        self.assertRegex(
            step,
            r"what was saved since the update goes and that every held task becomes free\."
            r" After a yes.*`restore` from the folder of"
            r" 0\.9\.0.*`~/\.goblins-shared/data/backups`.*`-form-1\.db`.*never `on` before it"
            r".*window.*stops it before",
        )
        update = rows["Goblins was updated and `~/.goblins-shared/shared.pyz` exists"][1]
        self.assertRegex(
            update, r"first one after 0\.9\.0 changes the database once.*name the way back.*before"
        )

    def test_the_guide_says_where_the_backup_for_the_way_back_lies(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        self.assertRegex(
            guide.split("\n### Update, and go back\n")[1].split("\n### ")[0],
            r"among your backups in `~/\.goblins-shared/data/backups`, with `-form-1` at the end",
        )
        self.assertRegex(
            guide.split("\n### Update and roll back\n")[1].split("\n### ")[0],
            r"Before going back to 0\.9\.0.*shared work.*backup from before the update"
            r"\]\(#update-and-go-back\).*cannot read the changed database",
        )

    def test_shipping_updates_protect_local_edits(self):
        install = part("shipping.md", "## Install, update or remove")
        self.assertRegex(install, r"wait.*`goblins-ship`.*`goblins-ship-tell`")
        self.assertRegex(
            install, r"Before replacing.*compare.*original.*installed release.*local edits"
        )
        self.assertRegex(install, r"local edits.*or.*unsure.*stop.*keep the copy")
        self.assertRegex(install, r"resolve.*with the owner.*before replacing")

    def test_removing_what_the_owner_chose_is_never_accepted_without_asking(self):
        self.assertRegex(
            read("shipping.md"),
            r"Never accept a point about removing something the owner chose on your"
            r" own: ask the owner first\.",
        )

    def test_nothing_is_held_or_moved_because_of_a_forecast(self):
        accounts = read("fallback.md").split("### Accounts\n")[1].split("\n### ")[0]
        self.assertRegex(
            accounts,
            r"Nothing is held, paused or moved because of a predicted run-out time or a"
            r" low reading\.\n  Only a reading of out or a stop counts",
        )
        for name in ("fallback.md", "recovery.md"):
            self.assertNotRegex(
                read(name), r"(?i)predicted[^.\n]*5%|stop at a safe step"
            )

    def test_below_five_percent_by_a_reading_nothing_uncuttable_starts(self):
        self.assertRegex(
            part("fallback.md", "### Accounts"),
            r"below 5% left, by a real reading, start no database change or release,"
            r" though a merge may start",
        )
        self.assertRegex(
            part("recovery.md", "### Stopped by a limit"),
            r"Go on as planned.*Below 5% left, start no database change or release",
        )

    def test_urgent_only_accounts_keep_other_work_on_its_own_account(self):
        accounts = read("fallback.md").split("### Accounts\n")[1].split("\n### ")[0]
        self.assertRegex(
            accounts,
            r"Read `moves` in the `ready` or `limits` output before any switch or new"
            r" worker",
        )
        self.assertRegex(
            accounts,
            r"`urgent`, a running thread moves only for work.*and otherwise waits for"
            r" its own account\.",
        )
        self.assertNotRegex(accounts, r"new work too")

    def test_new_work_takes_the_most_room_and_its_check_another_provider(self):
        self.assertRegex(
            part("fallback.md", "### Accounts"),
            r"New work goes to the regular entry with the most room left, an unknown"
            r" reading after the known ones.*last resort only once every regular entry"
            r" is out\.\n.*\[Review\]\(review\.md\) says where its check goes\.",
        )
        for name, text in (
            ("placement.md", read("placement.md")),
            ("setup.md", part("setup.md", "### Fallback accounts")),
        ):
            with self.subTest(name=name):
                self.assertRegex(
                    text, r"most room, and \[Review\]\(review\.md\) says where its check goes\."
                )
                self.assertNotRegex(text, r"new work too|new work that isn't urgent")
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        self.assertNotRegex(
            guide.split("## Switch accounts when usage runs out\n")[1],
            r"new work too|new work that isn't urgent",
        )

    def test_the_shipping_flow_prefers_another_provider_but_never_waits_beside_room(self):
        self.assertRegex(
            part("shipping.md", "### Which account works"),
            r"chosen when the review opens[^\n]*usage of that moment[^\n]*\n[^\n]*with"
            r" room of a provider the builder has not worked on comes first[^\n]*also of"
            r" the same provider\.\nOnly when none has room[^\n]*wait for the reset",
        )

    def test_what_only_the_shipping_flow_may_do_is_in_one_place(self):
        choice = part("shipping.md", "### Which account works")
        self.assertRegex(choice, r"named `builder` or `reviewer` is used as given")
        self.assertRegex(
            choice, r"cannot read is chosen only if the project has no regular account"
        )
        for name in ("fallback.md", "setup.md"):
            with self.subTest(name=name):
                self.assertIn("(shipping.md#which-account-works)", read(name))

    def test_the_shipping_flow_switches_accounts_only_for_urgent_runs(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        switching = guide.split("## Switch accounts when usage runs out\n")[1]
        for name, text in (
            ("fallback.md", part("fallback.md", "### Accounts")),
            ("GUIDE.md", switching.split("\n## ")[0]),
        ):
            with self.subTest(name=name):
                self.assertRegex(
                    text,
                    r"shipping flow[^.\n]*only runs started as urgent[^.\n]*others wait"
                    r" for the reset",
                )

    def test_nobody_else_touches_a_chat_of_an_open_shipping_run(self):
        table = part("fallback.md", "## Look at live threads").split("\n### ")[0]
        actions = re.findall(r"(?m)^\| (.+?) \| (\w+) \| .+ \|$", table)[1:]
        self.assertEqual(
            actions[:2],
            [
                ("Work is paused until the owner says resume", "Leave"),
                (
                    "Chat of a shipping run that has not ended, its ID starts with"
                    " `workflow:`",
                    "Leave",
                ),
            ],
        )
        self.assertIn("Switch", [action for _, action in actions[2:]])
        self.assertIn(
            "Never move its chats, because that ends the run, and for a hold [cancel the"
            " run](shipping.md#run-it).",
            part("fallback.md", "### Accounts"),
        )
        self.assertRegex(
            part("shipping.md", "### Which account works"),
            r"Never move a chat of a run by hand[^\n]*may use, because that ends the run",
        )

    def test_a_project_never_lands_on_a_provider_it_may_not_use(self):
        self.assertRegex(
            part("fallback.md", "### Accounts"),
            r"`never_move_to`.*never starts on or moves to.*urgent work, a hold or as a"
            r" last resort",
        )
        # Every place that picks another account leads back to that one rule.
        for name, heading, choice in (
            ("SKILL.md", "### Every dispatch", "switch and send together"),
            (
                "placement.md",
                "## Delegate from the owning project thread",
                "fallback list for new work",
            ),
            ("fallback.md", "## Look at live threads", "| Switch |"),
        ):
            with self.subTest(name=name):
                lines = [x for x in part(name, heading).splitlines() if choice in x]
                self.assertTrue(lines)
                for line in lines:
                    self.assertIn("#accounts)", line)
        self.assertRegex(
            part("SKILL.md", "### Every dispatch"),
            r"(?s)never to a provider.*If no switch is possible, deliver it once there is"
            r" room.*tell the owner at once that it has not taken effect",
        )

    def test_a_worker_clears_only_the_caches_its_own_tools_made(self):
        self.assertRegex(
            part("cleanup.md", "### What stays and for how long"),
            r"The worker removes its own before reporting, with the `\.pytest_cache`,"
            r" `\.ruff_cache` and `\.mypy_cache` its own tools made in its own work copy"
            r" during this task\. One that was there before, or where it is not sure,"
            r" stays and is named in its result\.",
        )

    def test_the_review_rules_are_in_one_short_file(self):
        review = read("review.md")
        self.assertLessEqual(len(review.splitlines()), 70)
        for rule in (
            r"\| Small \|.*\| Builder, reviewer with low effort \|",
            r"\| Normal \|.*\| Builder, reviewer \|",
            r"\| Risky \|.*more than 1,000 changed lines \| Two plan checkers, builder,"
            r" reviewer, breaker \|",
            r"goes up during the work, never down",
            r"Red goes back to the builder before anybody reviews",
            r"No check that ran is not green",
            r"Another provider with usage left is preferred, else the same one, and the"
            r" report says which",
            r"never another reviewer's points in the first review",
            r"repeated by someone other than the finder",
            r"It counts only if work is lost or hidden, a right, hold or check is skipped,"
            r" private text gets out, or it happens with names, files and answers as they"
            r" really occur",
            r"After three rounds stop and tell the manager",
            r"nobody patches it a third time: the manager makes it simpler, or leaves the"
            r" case out and names it",
            r"never a vote of agents",
            r"“not reviewed”, never “passed”",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(review, rule)

    def test_a_change_without_the_flow_gets_the_same_line_in_the_record(self):
        record = part("review.md", "### Record")
        line = json.loads(re.search(r"(?m)^\{.*\}$", record)[0])
        self.assertEqual(
            list(line),
            ["run", "date", "change", "size", "builder", "reviews", "rounds", "minutes"]
            + ["result"],
        )
        self.assertEqual(
            list(line["reviews"][0]),
            ["role", "provider", "found", "proven", "rejected"],
        )
        self.assertRegex(record, r"without the flow.*by hand.*pull request as `run`")
        flow = (RULES / "workflows/goblins-ship.ts").read_text(encoding="utf-8")
        self.assertIn(re.search(r"`~/(\S+)`", record)[1], flow)

    def test_the_record_shows_after_forty_changes_which_role_is_not_worth_it(self):
        self.assertRegex(
            part("review.md", "### Record"),
            r"After 40 lines the manager compares `proven` and `rejected` for each role"
            r".*\n.*no proven point of its own in 20 runs",
        )

    def test_the_shipping_rules_name_every_role_and_question_of_the_flow(self):
        roles = part("shipping.md", "### Who checks a run")
        for role in ("Plan checkers", "Reviewer", "Breaker", "Screen reviewer", "Proof checker"):
            with self.subTest(role=role):
                self.assertRegex(roles, rf"(?m)^\| {role} \|")
        for rule in (
            r"one after the other",
            r"“Not reviewed” with the points found so far",
            r"Answer \*\*Go on\*\* with the answer to each choice as the reason, or"
            r" \*\*Stop\*\*",
            r"After \*\*Change\*\* every needed role reviews again",
            r"`~/\.goblins-reviews\.jsonl`",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(roles, rule)

    def test_the_shipping_rules_say_when_a_run_looks_where_its_chats_are(self):
        choice = part("shipping.md", "### Which account works")
        run = part("shipping.md", "## Run it")
        for rule in (
            r"Before each message.*looks where the chat is",
            r"looks there right before each move of its own",
            r"move of its own that T3 confirmed too late.*looks once more.*goes on",
            r"The look is seconds old when the message or the move goes out",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(choice, rule)
        self.assertNotIn("half a minute", choice)
        self.assertRegex(run, r"never moves a chat that a person moved first")

    def test_the_shipping_rules_say_where_a_waiting_message_shows(self):
        run = part("shipping.md", "## Run it")
        flow = (RULES / "workflows/goblins-ship.ts").read_text(encoding="utf-8")
        self.assertIn("`Not delivered yet:", flow)
        self.assertRegex(
            run, r"`goblins-ship-tell`.*“Not delivered yet”.*about an hour.*why"
        )
        self.assertRegex(run, r"question about a pull request.*without a limit")

    def test_the_shipping_rules_ask_a_check_for_the_whole_commit(self):
        roles = part("shipping.md", "### Who checks a run")
        self.assertRegex(roles, r"names all 40 characters of the commit")
        self.assertRegex(roles, r"other or shorter one.*asked once more")

    def test_the_shipping_rules_name_what_an_early_ending_tells(self):
        run = part("shipping.md", "## Run it")
        self.assertRegex(run, r"builder ended early.*branch.*pushed")
        self.assertRegex(run, r"problem the deploy named.*ending")

    def test_a_size_is_never_given_to_an_older_flow_that_ignores_it(self):
        flow = (RULES / "workflows/goblins-ship.ts").read_text(encoding="utf-8")
        self.assertIn('"risky"', flow)
        self.assertRegex(
            part("shipping.md", "## Run it"),
            r"copy of the flow that does not contain the word `risky` is older, ignores"
            r" the size without a word and has only one reviewer\.\nThen update it first,"
            r" or bring in the missing roles by hand\.",
        )

    def test_the_guide_tells_the_owner_who_checks_a_change(self):
        guide = (ROOT / "GUIDE.md").read_text(encoding="utf-8")
        checks = guide.split("### Who checks a change\n")[1].split("\n### ")[0]
        for rule in (
            r"\| Risky,.*more than 1,000 changed lines \|.*two agents.*reviewer.*breaker",
            r"another provider if one has room, otherwise from the same one",
            r"only with a test or exact steps",
            r"After three rounds",
            r"`~/\.goblins-reviews\.jsonl`",
            r"\(goblins/review\.md\)",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(checks, rule)

    def test_every_other_rule_leads_to_the_review_file(self):
        for name in ("SKILL.md", "fallback.md", "placement.md", "setup.md", "shipping.md"):
            with self.subTest(name=name):
                self.assertIn("(review.md)", read(name))
        for name in ("fallback.md", "placement.md", "setup.md"):
            with self.subTest(name=name):
                self.assertNotRegex(read(name), r"(?i)fresh thread of the same one checks")

    def test_a_dated_check_gets_its_own_schedule(self):
        report = read("SKILL.md").split("## Report from a project manager\n")[1]
        self.assertRegex(
            report,
            r"tied to a date gets its own one-time T3 schedule in the same step, never"
            r" only a line in a list",
        )
        self.assertRegex(report, r"\{type: \"once\", runAt\}.*read back its next run")
        self.assertRegex(report, r"a repeating one still needs a yes")

    def test_no_other_rule_forbids_the_schedule_for_a_dated_check(self):
        schedules = part("schedules.md", "## Optional schedules")
        self.assertRegex(
            schedules,
            r"^\n?The one-time schedule for a \[dated check\]"
            r"\(SKILL\.md#report-from-a-project-manager\) of approved work needs no"
            r" request.*\nEverything below is for repeating schedules",
        )
        routing = read("routing.txt")
        self.assertRegex(
            routing,
            r"explicit approval for other new chats and schedules, except a one-time"
            r" schedule on the acting thread for a dated check of already approved work",
        )
        self.assertRegex(
            part("setup.md", "### Optional routing in T3"),
            r"This release requires one change.*one-time schedule for a dated check.*\n"
            r"Offer that line on its own",
        )

    def test_the_routing_rule_names_the_pause_words(self):
        routing = read("routing.txt")
        for words in ("pause", "pause Goblins", "pause everything", "stop work", "resume"):
            self.assertIn(f'"{words}"', routing)
        self.assertIn("Pause until resume in `goblins/away.md`", routing)

    def test_a_screen_is_reviewed_before_its_merge_in_both_ways_of_working(self):
        review = part("SKILL.md", "## Review a screen before the owner sees it")
        self.assertRegex(
            review,
            r"Both reviews finish before the merge, also in the shipping flow, whose own"
            r" screen reviewer does them",
        )
        self.assertRegex(
            review,
            r"design the owner has not chosen yet goes on a card before the build or run"
            r" starts",
        )
        self.assertRegex(review, r"owner's own look where the merge still asks")

    def test_a_stored_merge_answer_covers_a_reviewed_screen(self):
        self.assertRegex(
            part("SKILL.md", "## One merge answer"),
            r"covers a screen once both \[reviews\].*are done, but removing something the"
            r" owner chose always asks",
        )

    def test_the_handoff_is_one_page_that_is_never_appended(self):
        page = read("inbox.md").split("### One handoff page\n")[1].split("\n### ")[0]
        self.assertRegex(page, r"whole page new each time and never append")
        self.assertRegex(page, r'fallback\.py" handoff .*more than 10,000 characters')
        self.assertRegex(
            page,
            r"private folder, never in a repository, and a new session reads it first",
        )

    def test_a_handoff_to_another_account_still_needs_its_approval(self):
        self.assertRegex(
            read("fallback.md"),
            r"another project, machine or account still needs its own approval",
        )

    def test_an_update_offers_every_option_that_is_still_off(self):
        self.assertRegex(
            read("SKILL.md"),
            r"After an update, list every option that is new, or approved but still off",
        )

    def test_launch_gates_and_ambiguous_recipients_stop_work(self):
        self.assertRegex(
            part("SKILL.md", "## When only a person can act"),
            r"launch gates closed until every required check and approval",
        )
        self.assertRegex(
            read("inbox.md"),
            r"\| Draft \| Helper \|.*address, stopping if it is ambiguous",
        )

    def test_triggers_name_the_moments_that_need_the_file(self):
        entry = read("SKILL.md")
        for name, moments in (
            ("cleanup.md", ("branch", "stash", "screenshot", "backup")),
            ("status.md", ("Where is work stuck?",)),
        ):
            trigger = re.search(rf"(?m)^- \[.*\]\({name}\) (.*)$", entry)[1]
            for moment in moments:
                with self.subTest(name=name, moment=moment):
                    self.assertIn(moment, trigger)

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
