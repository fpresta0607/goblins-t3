## Look at live threads

Use this one table on every Global CEO turn, for a manager's own workers and on each scheduled check.
With an approved list, Global CEO and the checker first run `python -B "<installed skill>/fallback.py" ready ~/.goblins-waits.json ~/.goblins-fallback.json` for what is left, the likely run-out and what [waited only for usage](#waiting-only-for-usage).
If it shows a `pause`, change nothing and follow [Pause until resume](inbox.md#pause-until-resume).
Without a list, `fallback.py paused ~/.goblins-waits.json` shows a pause.
A manager looking at its own workers instead runs `fallback.py paused ~/.goblins-waits.json`, then `fallback.py limits ~/.goblins-fallback.json`.
Page `t3_thread_list` with `includeSubagents: true` for `settled: false`, then for `settled: true` with `statuses: ["failed", "interrupted"]`, here and on each linked machine that holds listed work.
With `view: "activity"`, read threads that hold listed work or that `ready` names, settled or not, every unsettled thread that stopped, settled ones that stopped in the last day or since Global CEO's previous completed turn, and running threads whose account reads `out` or unknown or that were not updated in the last hour.

- A listed item covers its thread, settled or not, and its workers.
  It is **Working** while one of them runs, even after the manager's turn ends.
  A stopped worker's own work has nobody on it, even beside a healthy sibling.
- A Claude turn that ends with “This turn is paused until” counts as stopped although it shows `running`.
- A running thread with `waitingForInput` true and no pending request in `t3_pending_request` has an approval prompt waiting there, because that list leaves approvals out.
  Tell the owner at once with that chat's link, and never answer an approval for the owner.
- Work the owner stopped or withdrew permission for is **Waiting** once its thread and every unfinished worker it covers have read the stop.
  Until then report the stop as not in effect.
  Either way nobody returns or continues it, or switches it except to deliver the stop, and never a paused turn without the owner's permission.
- Write **Working** only from this look, never an earlier report.
- Approved, ready work found only in a manager's checklist counts as listed.
- Whatever the table says, report a thread that is not listed and stopped over a day ago with unfinished work only once.
  Until the owner answers, keep it off the work list and never restart it, except to answer an unanswered owner message and nothing else.
- If evidence is missing or conflicts, or a machine that holds listed work is unreachable, change nothing there and report a gap, never a stall or idle.

Apply the first matching row per thread.

| What the look shows | Action | Next step |
| --- | --- | --- |
| Work is paused until the owner says resume | Leave | Change nothing. |
| Stopped by a limit with unfinished work | Switch | Move it to the next approved account and continue once, in the same step. |
| Stopped by a service or sign-in failure with unfinished work or an unanswered owner message | Continue | Continue it once on its own account, as below. |
| Waited only for an account's usage, and that account has room | Tell | Tell the owning manager once to continue, also when its thread reads `completed` or is settled, as below. |
| Finished and reported | Settle | Settle the top-level thread and remove its finished work copies. |
| Marked Working, unfinished, with nobody on it | Return | Send the approved work back to its manager once. |
| Working, idle, or waiting on the owner or a date | Leave | Change nothing. |

Only a thread's owner acts on it.
A manager owns its workers, and Global CEO owns managers and top-level task threads.
If a worker's manager is not running, act on that manager instead, but send a low-account message straight to the running worker.
While Global CEO is not working, the checker acts for it and moves a stopped Global CEO last.
It tells waiting managers also while Global CEO works, because that moves nothing.
Nobody moves the checker.

### Stopped by a limit

The newest run failed with **Usage limit reached** and text naming a usage limit or quota, or a Claude turn is paused.
If the reset is within ten minutes, wait for it.
Report a sign-in failure once and leave that work until the sign-in works again, then continue it as a [service failure](#stopped-by-a-service-failure).

- **Room** means a reading shows more than 10% left.
- **Out.** An account reads `out`, `orchestrator_capabilities` shows it disabled or signed out, or a run stopped there with its reset ahead and no later reading or finished run shows room.
  A second stop before that reset outweighs the reading.
  Hold it on every machine sharing it.
- **Unknown.** A stopped thread may try an unknown regular entry once, and a stop there proves it out until its reset.
  An unknown reading never resumes paused work, ends a pause or opens a last resort, even after a predicted reset.
- **Order.** Stay on its own account if that has room again, otherwise use the first other entry that is not out, or hold.
  List a held thread as **Waiting** for the reset.
- **T3's own resume.** With a list, switch now, which ends T3's pending resume.
  After the reset time, read the thread first and leave it if T3 already woke it.
  Without a list, leave it to T3.

1. For a paused turn, use `t3_thread_interrupt` without `stop`, which would also end its workers.
   For a delegate, save the text of its `t3_queue` and use `task_cancel`.
2. Read the thread again.
   If a newer run or a verified replacement has the work, stop.
3. Set the entry with `t3_thread_configure`, once no turn is active.
4. Send this message at once, also used to return work, with `mode: "auto"`, then read back the new run.
   If the reply is lost, read before any retry.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
Run <run ID> stopped because <reason> and you run on <entry>. Ignore this if that run's work already continued.
First check git status, live workers, sent messages and finished effects. Messages queued before a move stay tied to the old account, so read each in your own `t3_queue`, cancel it, then handle it.
Look at your own stopped workers, then finish only unfinished work.
```

- **Idle threads.** Never switch one ahead of time.
  Before messaging or returning work to a thread, check its account and switch and send together if it is out.
  Switch the same way when leaving the last resort for a regular entry with room.
- **Running low.** At 10% left, tell each running thread “N% is left on <account> until <reset>. Commit locally and leave a next-step note after every step. Below 5%, start nothing that cannot be cut off, such as a merge, database change or release.”
  With `move` set to `early` and room on a regular entry, also ask it to end its turn at the next safe point, then switch it.
- **Last account low.** If every other entry is out, say instead “N% is left on <account> until <reset>. Stop at a safe step, commit locally, note what is done, next and where it lives, then end your turn.”
  Whatever the order above, start or move nothing onto it, and list paused items as **Waiting** for that reset and record each [wait](#waiting-only-for-usage).
  Once it has room, those waits release them in the order they were recorded, so never return the same work a second time.
- **Once per event.** Sent messages are the only record.
  Before sending, check that thread, its queue and the inbox for the same kind of message, account and reset.
  Match a continue or return message only on its stopped run.
  If returned work fails the same way again, report it instead.
- **Tell the owner.** Global CEO, or the checker acting for it, says once when an account runs low or out or needs a sign-in, the last resort starts, no entry is usable, a limit stays unreadable after its reset so work stays paused, or the checker failed or last ran over 35 minutes ago.
  Name the account, likely run-out or reset with time zone and where its work goes.
  In the last-resort notice, say if the checker shares that account.
  The checker replies visibly in its own thread and also tells the inbox if Global CEO's account has room.
- **Limits of permission.** Never use an account outside the list, bought credits or a pay-per-use provider, or replace a pinned provider or reviewer.

### Waiting only for usage

A list entry alone wakes nobody, so with an approved list whoever parks work that waits only for an account's usage records it in the same step as writing it on the project's list:

```text
python -B "<installed skill>/fallback.py" wait ~/.goblins-waits.json --thread <manager or task thread that owns it> --entry <instance> --work "<what continues, in one plain sentence without quotes or backticks>"
```

- Work that also waits for the owner, a date or another project gets no record until only usage is left.
- The record lives on Global CEO's machine and only `fallback.py` writes it.
  For a thread on a linked machine add `--machine <environment ID>`, and a manager there asks Global CEO to record it.
- Before recording, see the thread's open waits with `fallback.py waits ~/.goblins-waits.json --thread <ID>`.
  Record each item once, and record it again only when it was picked up and stopped again.
- **Which.** `ready` names under `waits` what has room again and nobody was told, under `accounts` each account that was low or out at an earlier look and has room now, and under `unlisted` waits for an account missing from the list, which you report once.
  Only **Room** as defined above releases, early or days late, never an unknown reading.
- **Tell.** First look whether it was sent: only a received message with a line that starts with `Wait <ID>:`, `Back <ID>:`, `Pause <ID>:` or `Resume <ID>:` counts, in its `messages` view or the thread's queue, never the ID in the thread's own commands or replies.
  If it is not there, send the message below with `mode: "auto"`.
  Then run `fallback.py told ~/.goblins-waits.json <ID>`, also if it was already there.
  Telling moves nothing, so it needs no `may_move`.
  If the receiver's own account is out, switch and send together where you may, otherwise leave the wait untold for the next look.
- **Account back.** Send Global CEO one line for each of `accounts` the same way, with a line that starts `Back <ID>:` and says which account is back, who was told, and that it should compare the projects' lists for waits nobody recorded.
  Global CEO does that comparison itself on its own look, then marks the ID told.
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

### Stopped by a service failure

The newest run failed because the network, API server or provider was down, for example “Can't reach the API server (ENOTFOUND)”, or because its account's sign-in failed or was changing.
Apply the first matching row.

| What the stopped thread shows | Action | Next step |
| --- | --- | --- |
| Owner's stop, declined permission or usage limit | Skip | That is neither failure, so follow its own rule. |
| Newer run, or T3 is retrying | Leave | The work already goes on. |
| Failed the same way on its continued run | Report | Say so once and leave it. A stop for another reason is a new stop with its own row. |
| Checker without `may_move` | Report | Say once what stopped and that nobody restarted it. |
| Service or sign-in not shown to work again | Wait | Report it once, never retry and look again next time. |
| Service or sign-in works again | Continue | Send the message once. |

- **Proof.** The checker's own run proves its own provider works on its machine.
  Another provider or machine needs its own proof from after the failure: a run that got a reply or, for a network error only, a fresh limit reading.
  A sign-in needs proof for that same account from after the failure: a fresh limit reading or a run there that got a reply.
- **Order.** First a thread with an unanswered owner message, then Global CEO, managers and other top-level threads.
  If you cannot tell who wrote a queued message, count it as the owner's for this order only, never as a reason to restart an old thread that is not listed.
  A limit moves Global CEO last because the checker acts only until it works, but here the checker finishes its list anyway.
- **Sending.** T3 holds what the owner queued before a failure, and an agent's message does not release it.
  A held message is not a newer run, also when an agent sent it, and does not mean someone is on the work.
  Follow steps 2 and 4 above, but replace the message's sentence about queued messages with the text below.
  For a thread kept off the work list, also replace its last line with “Then stop and do nothing else.”
  If its account is out by now, follow the limit rules instead.
- **Reports.** While Global CEO is stopped and may not be continued, send it nothing, because any message would restart it, and reply visibly in your own thread.

```text
First answer the owner's unanswered messages, once each, then handle other queued messages once. If one is still in your `t3_queue`, use `promote_to_steer` into this run and never copy or cancel it. Then read the queue again, and if it is still there, leave it and tell the owner to press Resume. Never answer an open question for the owner.
```

### Finished and reported

Use `t3_thread_organize` with `action: "settle"` on a manager or task thread, including your own at the end of a turn.
Its result must be delivered, with no worker running or queued, open question or approval there, approved work left, active PR watch or unsaved files in its worktree.
Never settle Global CEO or a pinned thread, or drop a PR watch.
Settle a failed thread only if a replacement verifiably has its work.
A message or child result reopens a settled thread.
If the last message is not the report, read one earlier.

In the same step, once the result is delivered and its pull request merged or rejected, the manager removes its own finished work copies.
Take the path of its own threads and workers, and of every running or waiting thread, from `worktreePath` in `t3_thread_read`, because `t3_thread_list` does not return it.
Run `python -B "<installed skill>/fallback.py" leftovers ~/.goblins-inbox.json <project folder> --copy <own copy> --busy <path in use>`, repeating `--copy` and `--busy` as needed.
It removes a copy only when `cleanup` is true in that record and the copy is clean with no hidden changes or submodules, every commit at its head, in its history and in its own refs is on a live GitHub ref, no chat or program works in it or holds a file open there, and its ignored files are only rebuildable output such as `node_modules` or `.next` with no secrets inside.
Such a copy goes even when its work is not live or unclear, because its branch on GitHub holds the work and `unshipped` keeps listing it, while anything not on GitHub keeps the copy.
`unshipped` lists only local branches, so a copy no local branch points at goes only when its work is live.
It looks again just before removing and reads GitHub's refs again just before each removal, so a copy that changed or whose branch left GitHub since the plan stays.
Where other users' programs could not be checked, the plan says so.
An uncommitted link inside the copy to a folder outside it goes first, only the link and never its target, then `git worktree remove`, never `--force`.
Anything in doubt stays, named with its reason, and with `cleanup` off the check only lists.
If git could remove a copy only in part, the check says so with its path, so report it for removal by hand.
Never delete a work copy any other way.
The harness's own session temp folders, such as `/tmp/claude-<uid>` on Linux, are never removed: the daily briefing names their size in one line per machine where helpers ran, measured read-only by a helper on that machine, and removing them comes in a later release.
End the report with one line: freed, skipped and why, such as “Cleanup: freed 2.1 GB from 2 copies, kept 1 with unsaved changes.”

### Built, not live

`python -B "<installed skill>/fallback.py" unshipped <project folder>` gives each local branch tip one of three answers.
It changes no branch, file or setting, and its merge test leaves only temporary git objects that nothing points to, which git's own cleanup removes.

| Answer | When |
| --- | --- |
| Live | The tip is in the default branch, is exactly the head of a merged pull request, or merging it into the default branch would change nothing. |
| Not live | It merges cleanly and would change something. |
| Unclear | It conflicts, has commits after its merged pull request's head, or cannot be checked. |

A tip in or under an open pull request's head counts as in that pull request, and a branch name never counts.
Only pull requests into the default branch count, so a stacked one into another branch changes no answer.
Not live names whether the tip is only on this machine or pushed to GitHub on no train.
Unclear is never called live and never called forgotten, and stays listed until the owner says it landed as a commit or was replaced, recorded for exactly that tip with `fallback.py mark <project folder> <tip> landed as <commit>` or `replaced by <what>`.
A landed as commit must be on this machine and in the default branch.
A tip that moves is unclear again.
A repository with SHA-256 commit IDs cannot be marked, so its unclear branches stay listed.
It also lists stashes, tags not on GitHub and work copies with uncommitted or untracked files or commits on no branch, reads pull requests with the GitHub CLI and says when it could not.
Report what it lists as “built, not live”, never as done, and keep every one of them until it is live or the owner drops it.

### What stays and for how long

| What | Kept | Then |
| --- | --- | --- |
| Work copy | Until its result is delivered and merged or rejected | Its manager removes it when settling, as above. |
| Build output, test browsers and scratch | Until the worker's final report | The worker removes its own before reporting. |
| Proof and screenshots | Until the decision plus 7 days | Remove only proof you made that no open review points at. |
| Raw files of a project with its own storage | Move them there | Delete the local copy only after `fallback.py compare <local folder> <storage folder>` reports every file the same, which it refuses for two names of one folder. |

If the compare check lists a missing or changed file, keep the local copy and report it.
Never touch chats, transcripts, memory, client files, backups, credentials, unsaved work or work only on this machine.
Chat history follows T3's and the provider's own limits.
T3's 7 days is settling, which deletes nothing.

### Busy machine beside an idle one

Only the scheduled check runs this, using `t3_environment_read` here and on each linked machine in `machines` in `~/.goblins-inbox.json`.
Without that list, allow none.
Judge the readings by the limits under [Choose a machine](placement.md#choose-a-machine).
Apply the first matching row to each pair of machines and each item of approved work.

| What the readings show | Action | Next step |
| --- | --- | --- |
| Machine the owner did not allow | Skip | Never read or suggest it. |
| Machine off or unreadable | Skip | Unknown is never idle, so send nothing for this check. |
| No approved unstarted work that could move | Skip | Keep every placement limit, and leave running work and work whose brief says why it stays. |
| Owning manager already told | Skip | Look for this work and busy machine in its messages and queue. |
| One machine busy and an allowed one idle | Tell | Send the thread that owns the work one line per run, covering all its items and naming both machines. |

Start no worker and move nothing, because the owner of the work decides under `placement.md`.
This notice needs no `may_move`, but hold it while the receiver's account is out.

### Keep sessions small

A step ends when a plan is settled, a build is finished, a review is done or a release is live.
Planning through tickets counts as one step, because the tickets are what the next session needs.
Work that is not written down does not survive, so first push the branch and update the list.
Then, at the end of each step and never in the middle of a change, go through these questions from top to bottom.
The first yes wins.
In the middle of a step, only continue or give the rest to helpers.

1. **Continue?** The next step is expected to finish below about 150,000 tokens, or it really needs the exact conversation.
2. **Start fresh?** Everything that matters is written down: the list, the branch, the pull request and the project's memory.
   The manager pushes the branch, updates the list and writes the next step there before using `freshContext`.
   While helpers or commands of that chat are still running, T3 refuses a fresh start because it would end them, so wait until they have reported or give the remaining work to a new helper first.
   Then send the same chat one message with `t3_thread_send` and `freshContext: true` that names the list's address, the branch and the next step.
   Before doing anything, the new session says in three lines what is open and who is on it, and checks that the named branch and pull request exist as described.
   The manager or Global CEO compares that with the list.
   If something is missing, the old conversation stays readable in T3 above the new session, so copy it from there into the list.
3. **Hand off?** The work goes to another account, machine or project.
   A side task goes to a helper under question 4, so handoffs stay for work leaving the account, machine or project.
   Use the `handoff` companion if installed, otherwise write the same parts by hand: goal, state, evidence, blockers and next action, written fresh and never a transcript.
   Record the reason behind each decision, so the next session does not reopen it.
   It goes into the list as a comment or into the project's private folder, never a temporary folder, so the manager and the next session can still find it.
   `handoff` waits for a request, and this rule itself is the permission for a handoff within the same project, so a step can end without waiting for the owner.
   Moving work to another project, machine or account still needs the approval that move needs.
4. **Subagent?** The task is tightly scoped and needs no steering, such as a review, a test run or a search.
   It gets its own helper with its own small session, briefed with the same parts as a handoff, and the helper reports back to the manager that keeps the list.
5. **Compact?** Only if none of the above fits, and with a sentence about what must survive.
   Record decisions, open work and live helper links in the list, then send `/compact <what must survive>` with `mode: "queue"` and the continue message separately.
   Claude Code reads the sentence after `/compact` as the focus of its summary.
   Codex documents no such sentence, so send exactly `/compact` there and put the sentence in the continue message.

- A new task gets a new helper with a handoff, so no helper's session grows through one round after another all day.
- To choose the process for the next step, use `ask-matt` if installed, otherwise take the smallest process that ends the step.
- At the end of a step, `python -B "<installed skill>/fallback.py" sizes <folder>...` lists sessions above 150,000 tokens that were used in the last 3 hours, largest first, and `--hours` changes that time.
  Give it each account's Claude Code `projects` folder and Codex `sessions` folder, inside the sign-in folder that `home` names in the approved list, otherwise `~/.claude` and `~/.codex`.
  It reads only the token numbers of each session's newest request and never message text, and it prints only those numbers, the file and folder name and when the session was last used.
  The file name is the provider's session ID, so match it to its chat by project and last-used time.
- Automatic compaction is only the safety net for sessions that missed a step's end, and [setup](setup.md#keep-sessions-small) offers to start it earlier.
