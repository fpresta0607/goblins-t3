## Look at live threads

Use this one table on every Global CEO turn, for a manager's own workers and on each scheduled check.
With an approved list, Global CEO and the checker first run `python -B "<installed skill>/fallback.py" ready ~/.goblins-waits.json ~/.goblins-fallback.json` for what is left and what [waited only for usage](#waiting-only-for-usage).
If it shows a `pause`, change nothing and follow [Pause until resume](away.md#pause-until-resume).
Without a list, `fallback.py paused ~/.goblins-waits.json` shows a pause.
A manager looking at its own workers instead runs `fallback.py paused ~/.goblins-waits.json`, then `fallback.py limits ~/.goblins-fallback.json`.
Global CEO and the checker then take the [Live overview](#live-overview), and a manager lists only its own workers that way.
With `view: "activity"`, read threads that hold listed work or that `ready` names, settled or not, every unsettled thread that stopped, settled ones that stopped in the last day or since Global CEO's previous completed turn, and running threads whose account reads `out` or unknown or that were not updated in the last hour.

- A listed item covers its thread, settled or not, and its workers.
  It is **Working** while one of them runs, even after the manager's turn ends.
  A stopped worker's own work has nobody on it, even beside a healthy sibling.
- A Claude turn that ends with “This turn is paused until” counts as stopped although it shows `running`.
- Work the owner stopped or withdrew permission for is **Waiting** once its thread and every unfinished worker it covers have read the stop.
  Until then report the stop as not in effect.
  Either way nobody returns or continues it, or switches it except to deliver the stop, and never a paused turn without the owner's permission.
- Write **Working** only from this look, never an earlier report.
- Approved, ready work found only in a manager's checklist counts as listed.
- Whatever the table says, report a thread that is not listed and stopped over a day ago with unfinished work only once unless the owner asks.
  Until the owner answers, keep it off the work list and never restart it, except to answer an unanswered owner message and nothing else.
- If evidence is missing or conflicts, or a machine that holds listed work is unreachable, change nothing there and report a gap, never a stall or idle.

Apply the first matching row per thread.

| What the look shows | Action | Next step |
| --- | --- | --- |
| Work is paused until the owner says resume | Leave | Change nothing. |
| Chat of a shipping run that has not ended, its ID starts with `workflow:` | Leave | The run waits, switches and settles it by itself. |
| Stopped by a limit with unfinished work | Switch | If it [may move](#accounts), move it to the next approved account and continue once, in the same step, otherwise hold it. |
| Stopped by a service or sign-in failure with unfinished work or an unanswered owner message | Continue | Continue it once on its own account. |
| Waited only for an account's usage, and that account has room | Tell | Tell the owning manager once to continue, also when its thread reads `completed` or is settled, as below. |
| Finished and reported | Settle | Settle the top-level thread and remove its finished work copies. |
| Marked Working, unfinished, with nobody on it | Return | Send the approved work back to its manager once. |
| Working, idle, or waiting on the owner or a date | Leave | Change nothing. |

A manager owns its workers, and Global CEO owns managers and top-level task threads.
If a worker's manager is not running, act on that manager instead, but send a low-account message straight to the running worker.
While Global CEO is not working, the checker acts for it and moves a stopped Global CEO last.
It tells waiting managers also while Global CEO works, because that moves nothing.
Nobody moves the checker.
For **Switch**, **Continue** and **Return** follow [Recovery](recovery.md), and the scheduled check also reads its busy machine rules.

### Live overview

Read-only, with steps 1 and 2 together.

1. `python -B "<installed skill>/fallback.py" overview ~/.goblins-inbox.json` reads this machine's workflow runs, and open pull requests with checks.
   Add `user:NAME` or `org:NAME` only for owners the owner selected.
2. Here and on each machine in `t3_environment_links`, page `t3_project_list`, and `t3_thread_list` with `allProjects` and `includeSubagents: true` for `settled: false`, then for `settled: true` with `statuses: ["running", "waiting"]` and, back to a day ago or Global CEO's previous completed turn, `["failed", "interrupted"]`.
3. `waitingForInput` true waits for the owner, whatever its status.
   `t3_pending_request` `list` gives an ID per question card, `read` its questions.
   `pendingRequestCount` in `t3_thread_read` above the ID count means a permission prompt, and 0 a secret or machine-link card.
   T3 flags no question asked in words or on a closed card, so for the owner also read the last three messages of each unsettled chat without `parentThreadId`, with `maxCharsPerItem: 4000`.
   Tell the owner at once with the chat's link, and never answer either for the owner.

Report by project with links: **Questions** (chats and runs), **Permission prompts**, **Running**, **Stopped** unfinished (also `attention` runs), **Pull requests** and **Not read**.
**Not read** is every `not_read` source, failed call and unreachable machine, workflow runs on linked machines, and active projects whose repository owner is not in `pull_owners`.
While it lists anything, never say “all clear”.

### Accounts

Use these words before messaging, moving or holding a thread.

- **Room** is a reading of more than 10% left.
- **Out.** An account reads `out`, `orchestrator_capabilities` shows it disabled or signed out, or a run stopped there with its reset ahead and no later reading or finished run shows room.
  A second stop before that reset outweighs the reading, and it is out on every machine sharing it.
- **No forecasts.** Nothing is held, paused or moved because of a predicted run-out time or a low reading.
  Only a reading of out or a stop counts.
  But below 5% left, by a real reading, start no database change or release, though a merge may start.
- **Unknown.** A stopped thread may try an unknown regular entry once, and a stop there proves it out until its reset.
  An unknown reading never resumes paused work, ends a pause or opens a last resort, even after a predicted reset.
- **Order.** Running work stays on its own account if it has room, otherwise uses the first other entry not out, or holds.
  List a held thread as **Waiting** for the reset and record its [wait](#waiting-only-for-usage).
  New work goes to the regular entry with the most room left, an unknown reading after the known ones, and to a last resort only once every regular entry is out.
  [Review](review.md) says where its check goes.
- **What may move.** Read `moves` in the `ready` or `limits` output before any switch or new worker.
  If `move` is `urgent`, a running thread moves only for work the owner marked urgent, a client launch or a broken live site, and otherwise waits for its own account.
  Otherwise work moves once its account is out.
  The shipping flow ignores `move`: only runs started as urgent move, others wait for the reset.
  Never move its chats, because that ends the run, and for a hold [cancel the run](shipping.md#run-it).
  It also [picks its accounts itself](shipping.md#which-account-works).
  A project listed under `never_move_to` for a provider never starts on or moves to an entry with that `driver`, not even for urgent work, a hold or as a last resort.
  Otherwise a switch may always deliver [a hold](SKILL.md#every-dispatch).
- **Idle threads.** Never switch one early.
  Before messaging or returning work to a thread, check its account and, if out, switch and send together if the work may move, otherwise hold it.
  Leave the last resort likewise once a regular entry has room.
- **Off limits.** Never use an account outside the list, bought credits or a pay-per-use provider.
  Only an urgent shipping run replaces a pinned provider or reviewer.

### Waiting only for usage

With an approved list, whoever parks work that waits only for an account's usage records it in the same step as writing it on the project's list:

```text
python -B "<installed skill>/fallback.py" wait ~/.goblins-waits.json --thread <manager or task thread that owns it> --entry <instance> --work "<what continues, in one plain sentence without quotes or backticks>"
```

- Work that also waits for the owner, a date or another project gets no record until only usage is left.
- The record lives on Global CEO's machine and only `fallback.py` writes it.
  For a thread on a linked machine add `--machine <environment ID>`, and a manager there asks Global CEO to record it.
- Before recording, see the thread's open waits with `fallback.py waits ~/.goblins-waits.json --thread <ID>`.
  Record each item once, and record it again only when it was picked up and stopped again.
- **Which.** `ready` names under `waits` what has room again and nobody was told, under `accounts` each account that was low or out at an earlier look and has room now, and under `unlisted` waits for an account missing from the list, which you report once.
  Only **Room** as defined above releases, never an unknown reading.
- **Tell.** First look whether it was sent: only a received message with a line that starts with `Wait <ID>:`, `Back <ID>:`, `Pause <ID>:` or `Resume <ID>:` counts, in its `messages` view or the thread's queue, never the ID in the thread's own commands or replies.
  If it is not there, send the message below with `mode: "auto"`.
  Then run `fallback.py told ~/.goblins-waits.json <ID>`, also if it was already there.
  Telling moves nothing, so it needs no `may_move`.
  If the receiver's own account is out, switch and send together where you may, otherwise leave the wait untold for the next look.
- **Account back.** Send Global CEO one line for each of `accounts` the same way, with a line that starts `Back <ID>:` and says which account is back, who was told, and that it should compare the projects' lists for waits nobody recorded.
  On its own look Global CEO compares them itself, then marks the ID told.
- **Picked up.** Whoever continues the work first clears its wait, also when the work is no longer wanted.
  For a thread on a linked machine leave the message's last line out and use `clear` instead of `told`.
- Report a damaged record once with the error, and never delete or reset it.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
Wait <ID>: <account> has room again, and this waited only for it: <work>.
Continue only this work, if it is still approved and not on hold.
Ignore this if you already received Wait <ID>.
First run `python -B "<installed skill>/fallback.py" clear ~/.goblins-waits.json <ID>`, also if it is no longer wanted.
```

### Finished and reported

Use `t3_thread_organize` with `action: "settle"` on a manager or task thread, including your own at the end of a turn.
Its result must be delivered, with no worker running or queued, open question or approval there, approved work left, active PR watch or unsaved files in its worktree.
Never settle Global CEO or a pinned thread, or drop a PR watch.
Settle a failed thread only if a replacement verifiably has its work.
If the last message is not the report, read one earlier.
In the same step remove its finished work copies only as [Cleanup](cleanup.md) allows.

### Keep sessions small

A step ends when a plan is settled, a build is finished, a review is done or a release is live.
Planning through tickets counts as one step.
First push the branch and update the list, because work that is not written down does not survive.
Then, at the end of each step and never in the middle of a change, go through these questions from top to bottom.
The first yes wins.
In the middle of a step, only continue or give the rest to helpers.

1. **Continue?** The next step is expected to finish below about 150,000 tokens, or it really needs the exact conversation.
2. **Start fresh?** The list, branch, pull request and project memory cover everything needed.
   Never show, count or number automatic fresh starts for the owner.
   The manager pushes the branch, updates the list and writes the next step there before using `freshContext`.
   Wait for helpers or commands still running in that chat, or T3 refuses the fresh start.
   Use `t3_thread_send` with `freshContext: true` to send the same chat one message naming the list's address, handoff page, branch and next step.
   Before acting, the new session privately summarizes in three lines what is open and who owns it, then checks that the branch and pull request exist as described.
   The manager or Global CEO compares that with the list.
   The old conversation stays readable in T3 above the new session.
3. **Hand off?** The work goes to another account, machine or project.
   A side task goes to a helper under question 4, so handoffs stay for work leaving the account, machine or project.
   Use the `handoff` companion if installed, otherwise write the same parts by hand: goal, state, evidence, blockers and next action, written fresh and never a transcript.
   Record the reason behind each decision.
   It goes into the list as a comment or into the project's private folder, never a temporary folder, so the next session can still find it.
   This rule itself is the permission for a handoff within the same project, so a step can end without waiting for the owner.
   Moving work to another project, machine or account still needs its own approval.
4. **Subagent?** The task is tightly scoped and needs no steering, such as a review, a test run or a search.
   It gets its own helper with its own small session, briefed with the same parts as a handoff, and the helper reports back to the manager that keeps the list.
5. **Compact?** Only if none of the above fits, and with a sentence about what must survive.
   Record decisions, open work and live helper links in the list, then send `/compact <what must survive>` with `mode: "queue"` and the continue message separately.
   For Codex send exactly `/compact` and put the sentence in the continue message.

- A new task gets a new helper with a handoff, so no helper's session grows through one round after another all day.
- Choose the next step's process with `ask-matt` if installed, otherwise take the smallest that ends the step.
- `python -B "<installed skill>/fallback.py" sizes <folder>...` lists sessions above 150,000 tokens that were used in the last 3 hours, and `--hours` changes that time.
  Give it each account's Claude Code `projects` folder and Codex `sessions` folder, inside the sign-in folder that `home` names in the approved list, otherwise `~/.claude` and `~/.codex`.
  It reads only token numbers and never message text.
