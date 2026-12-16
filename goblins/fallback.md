## Look at live threads

Use this one table wherever live work is checked.
Global CEO looks at the start of each turn, a manager looks at its own workers and the checker repeats the look on its schedule.
Read `t3_thread_list`, then `t3_thread_read` with `view: "activity"` for any thread that failed or is marked Working.
Write **Working** only from this look, never from an earlier report.
Apply the first matching row per thread.

| What the look shows | Action | Next step |
| --- | --- | --- |
| Stopped by a limit with unfinished work | Switch | Move it to the next approved account and continue once, in the same step. |
| Marked Working with nobody on it | Return | Send the approved work back to its manager once. |
| Finished and reported | Settle | Settle the top-level thread. |
| Working, idle, or waiting on the owner or a date | Leave | Send and change nothing. |

Each thread has one owner.
A manager moves its workers.
Global CEO moves managers and top-level task threads.
The checker moves Global CEO, and moves managers only while Global CEO is not working.

### Stopped by a limit

The newest run failed with **Usage limit reached** and text naming a usage limit or quota.
A paused Claude turn stays `running` with “This turn is paused until” as its newest item.
Sign-in errors, request rate limits, other provider errors and resets within ten minutes are not this row.

Run `python -B "<installed skill>/fallback.py" limits ~/.goblins-fallback.json ~/.goblins-usage.json` for what is left and when it may run out, and check with `orchestrator_capabilities` that each entry is enabled and signed in.
Report unreadable limits as unknown.
Put the evidence in a private temporary file and run `fallback.py plan ~/.goblins-fallback.json state.json`.
It sends nothing and returns one action per thread, where new work starts and any notice due.

```json
{"now": "2030-01-02T07:00:00Z", "role": "ceo", "reported": [],
 "providers": {"first": {"ready": true, "status": "available"}},
 "work_list": [{"item": "Filters", "thread": "A", "status": "Working"}],
 "threads": [{"id": "A", "role": "manager", "parent": null, "instance": "second",
   "runs": [{"id": "R7", "instance": "second", "status": "failed",
     "started_at": "2030-01-02T04:00:00Z", "failure": {"title": "Usage limit reached",
     "text": "You've hit your usage limit.", "resets_at": "2030-01-02T09:00:00Z"}}]}]}
```

Add true flags only when verified: `finished`, `pinned`, `pinned_provider`, `needs_owner`, `replaced`, `returned`, `message_due`, or `paused` with `resets_at` on a run.
Under `told`, record the last warning’s `instance`, `threshold` and `pause`.

1. For a paused turn, use `t3_thread_interrupt` without `stop`, which would also end its workers.
   For a delegate, save the text of its `t3_queue` and use `task_cancel`.
   Give the reason “Usage-limit fallback”, then set `stopped_for_fallback` on that run.
2. Read the thread again.
   If a newer run exists, someone already acted, so stop.
3. Set the entry with `t3_thread_configure`.
   T3 refuses while a turn is active.
4. Immediately send the message below with `mode: "auto"` and the returned `request_id`, then read back the new run.
   If the reply is lost, read before any retry.
   T3 deduplicates that ID only within one agent session.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
Run <run ID> stopped at a usage limit and you now run on <entry>. Ignore this if you already continued from that run.
First check git status, live workers, sent messages and finished effects. Messages queued before the move stay tied to the old account, so read each in your own `t3_queue`, cancel it there, then handle it here.
Look at your own stopped workers, then finish only unfinished work.
```

- **Order.** Use the first entry that is not out.
  A last resort needs every earlier entry confirmed out.
  Try an unknown earlier entry first, and hold if one is disabled or signed out.
- **Idle threads.** Never switch one ahead of time.
  Whoever messages a thread checks its account first, then switches and sends together if it is out.
  Switch the same way when leaving the last resort for a regular entry verified available.
- **Running low.** Send each planned `save` or `pause` once, as a message only.
  For `save` say “N% is left on your account. Commit locally and leave a next-step note after every step. Below 5%, start nothing that cannot be cut off, such as a merge, database change or release.”
  With `stop_early`, also ask it to end its turn at the next safe point.
  For `pause`, on the last account with room, say “Stop at a safe step, commit locally, note what is done, next and where it lives, then end your turn.”
  Keep those list items marked `paused`, start nothing new, and after a verified reset resume each once in list order unless it is already running.
- **Replaced work.** If a replacement verifiably has the work, settle the stopped thread instead, or T3 may wake it at the reset.
- **Tell the owner.** Send each planned notice once, naming the account, likely run-out or reset with time zone and where its work goes.
  Hold a thread with no usable entry.
- **Limits of permission.** Never use an account outside the list, bought credits or a pay-per-use provider, replace a pinned provider or reviewer, or repeat completed effects.

### Finished and reported

Use `t3_thread_organize` with `action: "settle"` on a manager or task thread, including your own at the end of a turn.
Its result must be delivered, with no worker running or queued, open question or approval there, approved work left, active PR watch or unsaved files in its worktree.
Never settle Global CEO, a pinned thread or a failed one whose work was not replaced, or drop a PR watch.
T3 settles delegated children itself, and a message or child result reopens a settled thread.
If the last message is not the report, read one earlier.

### Compact at a safe point

Compact when the provider warns that context is nearly full or the owner asks, since T3 does not show agents how full it is.
Finish the current step, then record decisions, open work and live worker links in the thread.
Send exactly `/compact` with `mode: "queue"`, then the continue message separately.
Never use `freshContext`, which erases the conversation.
Afterward re-read the checkout, revision, live work and gates before acting.
