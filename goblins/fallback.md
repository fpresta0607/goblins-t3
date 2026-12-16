## Look at live threads

Use this one table on every Global CEO turn, for a manager's own workers and on each scheduled check.
Page `t3_thread_list` with `includeSubagents: true` for `settled: false`, then for `settled: true` with `statuses: ["failed", "interrupted"]`.
Read threads that stopped or hold listed work with `view: "activity"`.

- A listed item covers its thread, settled or not, and every worker under it.
  It is **Working** while any of them runs, even after the manager's turn ends.
  Nobody is on it only when all have stopped, for any reason.
- Write **Working** only from this look, never an earlier report.
- Approved, ready work in a manager's checklist but missing from the list counts as listed.
- If evidence is missing or conflicts, change nothing there and report the gap, never idle.

Apply the first matching row per thread.

| What the look shows | Action | Next step |
| --- | --- | --- |
| Stopped by a limit with unfinished work | Switch | Move it to the next approved account and continue once, in the same step. |
| Marked Working with nobody on it | Return | Send the approved work back to its manager once. |
| Finished and reported | Settle | Settle the top-level thread. |
| Working, idle, or waiting on the owner or a date | Leave | Send and change nothing. |

Only a thread's owner acts on it.
A manager owns its workers, and Global CEO owns managers and top-level task threads.
If a worker's manager is not running, act on that manager instead.
While Global CEO is not working, the checker acts for it and moves a stopped Global CEO last.
Nobody moves the checker.

### Stopped by a limit

The newest run failed with **Usage limit reached** and text naming a usage limit or quota.
A paused Claude turn stays `running` and ends with “This turn is paused until”.
Sign-in, rate-limit and other provider errors and resets within ten minutes are not this row.

Run `python -B "<installed skill>/fallback.py" limits ~/.goblins-fallback.json` for what is left and when it may run out.

- **Out.** An account reads `out`, `orchestrator_capabilities` shows it disabled or signed out, or a run stopped there with its reset ahead and no later reading or finished run shows room.
  A second stop before that reset outweighs the reading.
  Hold it on every machine sharing it.
- **Unknown.** An unknown reading never resumes work, ends a pause or opens a last resort, even after a predicted reset.
- **Order.** Stay on the thread's own account if a reading shows room again, otherwise use the first other entry that is not out, or hold.
- **T3's own resume.** With an approved list switch now, which ends T3's pending resume.
  After the reset time, read the thread first and leave it if T3 already woke it.
  Without a list, leave it to T3.

1. For a paused turn, use `t3_thread_interrupt` without `stop`, which would also end its workers.
   For a delegate, save the text of its `t3_queue` and use `task_cancel`.
2. Read the thread again.
   If a newer run or a verified replacement has the work, stop.
3. Set the entry with `t3_thread_configure`, once no turn is active.
4. Immediately send this message with `mode: "auto"`, then read back the new run.
   If the reply is lost, read before any retry.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
Run <run ID> stopped at a usage limit and you now run on <entry>. Ignore this if you already continued from that run.
First check git status, live workers, sent messages and finished effects. Messages queued before the move stay tied to the old account, so read each in your own `t3_queue`, cancel it, then handle it.
Look at your own stopped workers, then finish only unfinished work.
```

- **Idle threads.** Never switch one ahead of time.
  Before messaging or returning work to a thread, check its account and switch and send together if it is out.
  Switch the same way when leaving the last resort for a regular entry with room.
- **Running low.** At 10% left, tell each running thread you own “N% is left on <account> until <reset>. Commit locally and leave a next-step note after every step. Below 5%, start nothing that cannot be cut off, such as a merge, database change or release.”
  With `move` set to `early` and room on a regular entry, also ask it to end its turn at the next safe point, then switch it.
- **Last account with room.** At 10% left, say instead “N% is left on <account> until <reset>. Stop at a safe step, commit locally, note what is done, next and where it lives, then end your turn.”
  Start or move nothing onto it and list paused items as **Waiting** for that reset.
  Once a reading shows room, return them in list order.
- **Once per event.** Sent messages are the only record.
  Before any message, check that thread, its queue and the inbox for the same account and reset, or the same stopped run.
  If returned work fails the same way again, report it instead.
- **Tell the owner.** Global CEO, or the checker acting for it, says once when an account runs low or out, the last resort starts, nothing has room or the checker failed or last ran over 35 minutes ago.
  Name the account, likely run-out or reset with time zone and where its work goes.
- **Limits of permission.** Never use an account outside the list, bought credits or a pay-per-use provider, or replace a pinned provider or reviewer.

### Finished and reported

Use `t3_thread_organize` with `action: "settle"` on a manager or task thread, including your own at the end of a turn.
Its result must be delivered, with no worker running or queued, open question or approval there, approved work left, active PR watch or unsaved files in its worktree.
Never settle Global CEO or a pinned thread, or drop a PR watch.
Settle a failed thread only if a replacement verifiably has its work.
T3 settles delegated children itself, and a message or child result reopens a settled thread.
If the last message is not the report, read one earlier.

### Compact at a safe point

Compact when the provider warns that context is nearly full or the owner asks.
Finish the current step, then record decisions, open work and live worker links.
Send exactly `/compact` with `mode: "queue"`, then the continue message separately.
Never use `freshContext`, which erases the conversation.
