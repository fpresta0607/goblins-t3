"""Work spreads by the measured room, and every result is reported once."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def part(name, heading):
    level = heading.split(" ")[0]
    text = f"\n{read(name)}".split(f"\n{heading}\n", 1)[1]
    return re.split(rf"(?m)^#{{1,{len(level)}}} ", text)[0]


def table(text, header):
    """The rows below a header line, by their first cell."""
    lines = text.split(f"{header}\n", 1)[1].splitlines()[1:]
    rows = {}
    for line in lines:
        if not line.startswith("|"):
            break
        first, *rest = [cell.strip() for cell in line.strip("|").split("|")]
        rows[first] = rest
    return rows


class MeasuredRoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rule = part("goblins/placement.md", "### Heavy runs by the measured room")
        cls.machines = part("goblins/placement.md", "### Choose a machine")

    def assert_rules(self, text, rules):
        for rule in rules:
            with self.subTest(rule=rule):
                self.assertRegex(text, rule)

    def test_runs_and_agents_draw_from_two_purses(self):
        self.assert_rules(
            self.rule,
            (
                r"[Tt]ests, builds and simulations take cores and memory and hardly any tokens",
                r"agents take tokens and hardly any cores",
                r"an agent when the cores are busy",
                r"heavy run may start when an account is nearly used up",
            ),
        )

    def test_a_busy_machine_takes_agents_but_nothing_new_under_pressure(self):
        self.assert_rules(
            self.machines,
            (
                r"\*\*Unknown\*\*.*never idle and never has room",
                r"Under pressure start nothing new there, neither an agent nor a run",
                r"busy without pressure.*agent may start.*heavy run.*"
                r"\(#heavy-runs-by-the-measured-room\)",
            ),
        )
        self.assertNotRegex(self.machines, r"only if it is urgent")

    def test_the_next_run_starts_only_into_free_room(self):
        # Read the published numbers instead of repeating them here.
        reserve = re.search(
            r"each of two sums leaves (\d+) cores and (\d+)% of the memory free", self.rule
        )
        unknown = re.search(
            r"or (\d+) cores, (\d+) GB and (\d+) minutes when nobody"
            r" knows",
            self.rule,
        )
        self.assertEqual(reserve.groups(), ("2", "15"))
        self.assertEqual(unknown.groups(), ("4", "4", "15"))
        self.assert_rules(
            self.rule,
            (
                r"\*\*Measured:\*\* the load, the runs that started in the last half minute and"
                r" your run, added up",
                r"load is `cpuCount` times the used share of the CPU and the memory in use",
                r"\*\*Announced:\*\* all runs that go and your run, added up from their notes,"
                r" because some take their cores late",
            ),
        )

        def may_start(used, free_memory, need=None, going=(), newest=(), pressure="none"):
            count, total = 10, 32
            if pressure != "none":
                return False
            if not going:
                return True
            cores, memory = need or map(int, unknown.groups()[:2])
            measured = [count * used / 100 + cores, total - free_memory + memory]
            announced = [cores, memory]
            for run in newest:
                measured = [measured[0] + run[0], measured[1] + run[1]]
            for run in going:
                announced = [announced[0] + run[0], announced[1] + run[1]]
            most = (count - int(reserve[1]), total * (100 - int(reserve[2])) / 100)
            return all(
                one <= most[0] and other <= most[1] for one, other in (measured, announced)
            )

        small = (2, 2)
        for case, answer, expected in (
            ("quiet", may_start(10, 20, going=[small]), True),
            ("just enough cores", may_start(40, 20, going=[small]), True),
            ("a core too few", may_start(50, 20, going=[small]), False),
            ("memory of the person", may_start(10, 8, going=[small]), False),
            ("small known need", may_start(60, 20, need=(2, 1), going=[small]), True),
            ("large known need", may_start(10, 20, need=(8, 4), going=[small]), False),
            ("not in the load yet", may_start(30, 20, going=[small], newest=[small]), False),
            ("takes its cores late", may_start(20, 20, going=[(5, 4)]), False),
            ("pressure", may_start(10, 20, going=[small], pressure="some"), False),
            # The first one goes also on a small or busy computer, so nobody waits for ever.
            ("nothing else goes", may_start(70, 3), True),
            ("nothing else goes, pressure", may_start(70, 3, pressure="some"), False),
        ):
            with self.subTest(case=case):
                self.assertEqual(answer, expected)

    def test_several_runs_go_side_by_side_also_on_the_owners_computer(self):
        self.assertRegex(
            self.rule,
            r"One worker takes all the heavy runs that a manager has to give out.*\n"
            r"It starts one, looks again.*after half a minute.*starts the next while there"
            r" is room.*side by side.*owner's own computer",
        )
        for name in ("goblins/SKILL.md", "goblins/placement.md"):
            with self.subTest(name=name):
                self.assertNotRegex(read(name), r"owner's PC last|one heavy run at a time")

    def test_a_run_that_measures_time_goes_alone(self):
        self.assert_rules(
            self.rule,
            (
                r"measures time always goes alone",
                r"one that runs until it is gone or twice its minutes have passed",
                r"takes longer than its minutes, write more into the note before twice as many"
                r" have passed",
            ),
        )

    def test_nobody_waits_without_an_end(self):
        self.assert_rules(
            self.rule,
            (
                r"When no other heavy run goes, one may always start as soon as there is no"
                r" pressure",
                r"when no run goes, the lowest name is the one that may always start",
                r"nothing but pressure has held your run back for half an hour, remove your"
                r" note, end and say so, and the manager gives the run to another computer or"
                r" starts it later",
                r"not idle, look again each minute, and after half an hour end and say so",
            ),
        )

    def test_a_run_too_big_for_the_reserve_goes_to_a_larger_machine_or_alone(self):
        self.assert_rules(
            self.rule,
            (
                r"needs more than the machine can ever leave free goes to a larger one, and"
                r" without one it goes here when no other does",
                r"never where it needs more memory than the machine has",
            ),
        )

    def test_a_run_that_goes_alone_and_a_later_one_never_wait_for_each_other(self):
        self.assertRegex(
            self.rule,
            r"starts only when no lower name and no running one counts, while its note"
            r" counts no higher name starts, and once it runs nobody does",
        )
        # A lower name can only leave a run alone when it can see that it goes.
        self.assertRegex(
            self.rule, r"When you start, write into the note that it runs, in the same command"
        )

    def test_an_urgent_run_goes_first_by_its_name(self):
        self.assert_rules(
            self.rule,
            (
                r"`20260131T142501Z-7f3a`, with `0-` in front for something urgent of the owner",
                r"lower name goes first, so a waiting note before yours counts in both sums",
            ),
        )
        self.assertNotRegex(self.rule, r"new `0-` note a minute")
        example = re.search(r"such as `(\d{8}T\d{6}Z-\w+)`", self.rule)[1]
        self.assertLess(f"0-{example}", example)

    def test_the_few_tests_for_a_change_start_without_a_note(self):
        self.assertRegex(self.rule, r"few tests for one change are not heavy")

    def test_a_run_is_announced_before_the_look(self):
        steps = re.findall(r"(?m)^\d\. (.*(?:\n   .*)*)", self.rule)
        self.assertEqual(len(steps), 4)
        for step, rule in zip(
            steps,
            (
                r"note into `~/\.goblins-runs/`(?s:.*)UTC time and a random part"
                r"(?s:.*)kind, cores, memory, minutes and who(?s:.*)project and the command",
                r"(?s:.*)Then read the load, and after it the other notes",
                r"lower name goes first(?s:.*)wait in your own shell until a note is gone, at"
                r" most a minute(?s:.*)step 2(?s:.*)worker waits, never a manager",
                r"After the run.*failed.*remove your note",
            ),
        ):
            with self.subTest(rule=rule):
                self.assertRegex(step, rule)

    def test_a_run_never_counts_twice_in_one_sum(self):
        # T3 shows a new run within seconds. A longer count kept a third run waiting beside
        # two that left room for it.
        self.assert_rules(
            self.rule,
            (
                r"runs that started in the last half minute.*added up",
                r"does not show the newest runs yet",
                r"note that waits counts for two minutes after it was written or renewed",
            ),
        )

    def test_a_note_of_the_same_second_is_seen_before_the_look(self):
        self.assertRegex(
            self.rule, r"(?m)^2\. Wait 2 seconds.*same second.*\n   Then read the load"
        )

    def test_the_note_lies_where_every_run_of_the_person_sees_it(self):
        self.assert_rules(
            self.rule,
            (
                r"in your real home folder.*not in one made for the run",
                r"cannot write a note there waits a random part of a minute, starts a heavy run"
                r" only if the machine is idle then and no note there still counts, and leaves one that measures time to"
                r" somebody who can",
            ),
        )

    def test_only_the_scheduled_check_waits_for_a_second_look(self):
        self.assertRegex(
            self.machines, r"only CPU is high, the scheduled check, and nobody else, reads it again"
        )

    def test_the_same_command_keeps_one_kind(self):
        self.assertRegex(
            self.rule,
            r"kind is the project and the command in small letters, digits and hyphens.*name"
            r" already there for the same command is used again",
        )

    def test_a_disturbed_memory_figure_is_not_recorded(self):
        self.assertRegex(
            self.rule,
            r"another heavy run started or ended in between, write down the memory of your"
            r" note again",
        )

    def test_cores_that_nobody_can_measure_are_not_guessed(self):
        self.assertRegex(
            self.rule,
            r"cannot read the processor time of all its processes, as on Windows, writes"
            r" down the cores of the note again",
        )

    def test_a_waiting_run_keeps_its_place_in_the_line(self):
        self.assertRegex(self.rule, r"renew the time of your note but not its name")

    def test_the_need_comes_from_the_last_five_runs_of_the_kind(self):
        self.assert_rules(
            self.rule,
            (
                r"most that the last five runs of its kind took",
                r"`~/\.goblins-runs/<kind>\.txt`.*day, command, minutes, cores, memory, passed or not",
                r"only the last five lines",
                r"processor time divided by the elapsed time",
                r"free before the start less the least you read while it ran",
            ),
        )

    def test_only_separate_runs_go_side_by_side(self):
        self.assertRegex(
            self.rule,
            r"own port, home folder, temp folder and database.*container.*one runs"
            r" already.*work copy.*only files apart",
        )
        self.assertIn(
            "| Shared files or dependency | Sequence |",
            part("goblins/SKILL.md", "## Choose skills and split the work"),
        )

    def test_a_change_says_what_moves_waits_and_is_never_interrupted(self):
        rows = table(
            part("goblins/placement.md", "### When something changes"),
            "| What happens | Moves | Waits | Never interrupted |",
        )
        for event, cells in {
            "Less room on a machine": (
                "next run.*another",
                "must stay there",
                "already runs",
            ),
            "A machine sleeps or is away": (
                "not started",
                "until it is back.*`caffeinate -i`",
                "-",
            ),
            "An account runs out": (r"\(fallback\.md#accounts\)", "reset", "release"),
            "Something more urgent from the owner": (
                "-",
                "[Nn]ew starts of everything else, and runs that wait, until the urgent work has"
                " its room, because its note has the lowest name.*running test or build goes on.*stopped only"
                " when the urgent work cannot wait for its end",
                "release, a deployment, a database change, a merge or a backup",
            ),
        }.items():
            for cell, expected in zip(rows[event], cells):
                with self.subTest(event=event, cell=cell):
                    self.assertRegex(cell, expected)

    def test_whoever_starts_a_heavy_run_is_led_to_the_rule(self):
        trigger = re.search(
            r"(?m)^- \[Placement\]\(placement\.md\) (.*)$", read("goblins/SKILL.md")
        )[1]
        self.assertIn("heavy run", trigger)
        self.assertIn(
            "(placement.md#heavy-runs-by-the-measured-room)",
            part("goblins/SKILL.md", "## Verify the candidate"),
        )


class ManagerTurnTests(unittest.TestCase):
    def test_running_work_leaves_its_account_only_when_that_is_out(self):
        accounts = part("goblins/fallback.md", "### Accounts")
        self.assertRegex(
            accounts,
            r"Running work stays on its own account until that is out, then uses the first"
            r" other entry not out, or holds",
        )
        self.assertNotRegex(accounts, r"own account if it has room")

    def test_a_manager_never_waits_inside_a_turn(self):
        self.assertRegex(
            part("goblins/SKILL.md", "## Choose skills and split the work"),
            r"to named workers, several side by side, and end the turn without waiting,"
            r" because a wait blocks messages",
        )

    def test_whatever_waits_names_its_reason_or_starts(self):
        self.assertRegex(
            part("goblins/SKILL.md", "## Report from a project manager"),
            r"\*\*Waiting\*\* names.*a merge, an owner's answer or room.*\n"
            r".*[Aa]pproved work that cannot name one starts now",
        )

    def test_a_lost_wake_up_is_found_at_the_start_of_the_next_turn(self):
        self.assertRegex(
            part("goblins/SKILL.md", "## Report from a project manager"),
            r"At the start of each turn.*once.*`t3_thread_list`.*`includeSubagents: true`"
            r".*each machine.*\n.*result of each.*ended.*still open on the checklist.*restart.*never poll",
        )

    def test_a_fresh_start_is_left_for_a_later_turn_and_never_waited_for(self):
        self.assertRegex(
            part("goblins/fallback.md", "### Keep sessions small"),
            r"T3 refuses it while helpers or commands run in that chat, so leave it for a"
            r" later turn",
        )

    def test_a_question_saved_while_away_keeps_its_recommendation(self):
        self.assertRegex(
            part("goblins/SKILL.md", "## Check every reply before ending a turn"),
            r"\| Owner away \| Defer \| Save it with its recommendation under \*\*Waiting\*\*",
        )

    def test_small_tasks_share_one_helper(self):
        self.assertRegex(
            part("goblins/placement.md", "### Launch and reconcile"),
            r"(?m)^   Give the small tasks of one project to one helper together, because each"
            r" new helper first reads these pages and the project\.$",
        )

    def test_an_order_to_a_helper_that_waits_is_checked_once(self):
        self.assertRegex(
            part("goblins/placement.md", "### Launch and reconcile"),
            r"further order to a helper that still waits for a command of its own, look once"
            r" whether its newest run goes, and if T3 refused it, send the order again when that wait has"
            r" ended or was stopped",
        )


class OneReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = part("goblins/inbox.md", "### One report, once")
        cls.prompt = read("goblins/schedules.md").split("### Monitor prompt\n")[1]

    def test_every_kind_of_report_has_one_form_of_name(self):
        rows = table(self.names, "| About | Name |")
        self.assertEqual(
            {about: name for about, (name,) in rows.items()},
            {
                "Pull request": "project, number, state, commit: the head, or once merged"
                " the merge commit",
                "Task": "project, ID, state",
                "Release or deployment": "project, version or deployment ID, state",
                "Helper": "project, thread or task ID, finished",
                "Failure": "project, ID of the failing run, failed or recovered",
                "Question or risk": "project, its point in a few words, revision, open or"
                " settled",
            },
        )
        self.assertRegex(
            self.names,
            r"Every report item but the minimal notice starts with its name.*proof follows",
        )

    def test_the_notice_to_an_unconfirmed_inbox_never_names_the_question(self):
        self.assertRegex(
            read("goblins/inbox.md"),
            r"Unknown privacy.*send the minimal notice and omit questions",
        )
        self.assertRegex(
            part("GUIDE.md", "## Privacy and approvals"),
            r"except the short notice to an inbox you have not confirmed as private",
        )

    def test_project_work_still_goes_to_its_manager_at_once(self):
        inbox = read("goblins/inbox.md")
        self.assertRegex(inbox, r"needed to route it, then hand off at once\.")
        self.assertRegex(inbox, r"\| Project work \| Manager \|.*to its verified manager")

    def test_a_report_goes_only_to_the_one_inbox_here_and_never_to_the_sender(self):
        inbox = (ROOT / "goblins/inbox.md").read_text(encoding="utf-8")
        self.assertRegex(
            inbox,
            r"Require one active pinned top-level thread titled exactly Global CEO in this environment",
        )
        self.assertIn("  Never send to yourself.\n", inbox)

    def test_a_second_report_with_the_same_name_is_dropped(self):
        self.assertRegex(
            self.names, r"Drop.*without a word.*its name came before, unless its source has"
            r" left that state since and is back in it"
        )

    def test_the_names_survive_a_restart_and_a_handoff(self):
        self.assertRegex(
            self.names,
            r"Global CEO keeps names for seven days in its private list, also of closed"
            r" items\.\nAfter a fresh start or a handoff it reads them once from the old messages",
        )

    def test_a_helper_reports_to_its_manager_alone(self):
        self.assertRegex(
            part("goblins/placement.md", "### Launch and reconcile"),
            r"helper reports to nobody else.*last message wakes the manager by itself",
        )

    def test_the_monitor_reports_only_what_nobody_has_reported(self):
        for rule in (
            r"[Ff]or previously unreported.*chats that stand still, red checks with nobody"
            r" on them or finished helpers whose manager cannot be woken only, send one",
            r"`t3_thread_list` as in step 2 of the Live overview.*completed in the last day,"
            r" settled ones too.*manager of each helper by `parentThreadId` or `delegatedFrom`",
            r"skip a manager on a machine that is not linked here",
            r"manager's last turn completed and since the helper finished neither a turn began"
            r" there nor the result came, a `notification` in `view: \"activity\"`, wake it once"
            r" with one line that names the helper",
            r"need no `may_move`",
            r"Never read a child's final result or acknowledge its delivery",
            r"name.*“One report, once” in `inbox\.md`",
        ):
            with self.subTest(rule=rule):
                self.assertRegex(self.prompt, rule)


class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = read("GUIDE.md")

    def test_the_guide_describes_todays_rule_and_leaves_the_history(self):
        today = self.guide.split("## Start in one T3 thread\n")[1]
        history = self.guide.split("## Start in one T3 thread\n")[0]
        self.assertNotRegex(today, r"PC comes last|PC last|one heavy run at a time")
        self.assertIn("with your PC last and one heavy run at a time", history)
        self.assertRegex(
            today.split("## How managers verify changes\n")[1].split("\n### ")[0],
            r"also your own, heavy runs go \[side by side while there is room\].*\n"
            r"One may always go unless.*pressure.*each further one.*2 cores and"
            r" 15% of the memory free.*\n"
            r"A run that measures time goes alone\.",
        )

    def test_the_guide_names_the_folder_of_the_notes_and_when_it_can_go(self):
        self.assertRegex(
            part("GUIDE.md", "## How managers verify changes"),
            r"Notes about these runs and their last measurements lie in `~/\.goblins-runs`",
        )
        self.assertRegex(
            part("GUIDE.md", "### Remove from this machine"),
            r"notes and measurements of heavy runs stay in `~/\.goblins-runs`.*delete that"
            r" folder when no heavy run is going",
        )

    def test_the_guide_says_that_nothing_new_starts_under_pressure(self):
        work = part("GUIDE.md", "## How parallel work fits together")
        self.assertRegex(work, r"Under pressure nothing new starts")

    def test_the_guide_says_that_a_manager_ends_its_turn_and_looks_again(self):
        self.assertRegex(
            part("GUIDE.md", "## How parallel work fits together"),
            r"ends its turn instead of waiting for them\.\n.*start of its next turn it looks"
            r" once for helpers that ended without waking it",
        )

    def test_the_guide_says_how_a_result_is_reported_once(self):
        self.assertRegex(
            part("GUIDE.md", "## Privacy and approvals"),
            r"starts with its name.*seven days.*drops a second one with the same name"
            r", unless its source has left that state and is back in it",
        )
        self.assertRegex(
            part("GUIDE.md", "### Optional schedules"),
            r"reports only what nobody has reported.*\n.*helper finished unnoticed.*wakes that"
            r" helper's manager.*reports it only when that fails",
        )


if __name__ == "__main__":
    unittest.main()
