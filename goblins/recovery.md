## Recover a stopped thread

Read this once the table under [Look at live threads](fallback.md#look-at-live-threads) says **Switch**, **Continue** or **Return**, or an account runs low.
[Accounts](fallback.md#accounts) says what room, out and unknown mean and which work may move.

### Stopped by a limit

The newest run failed with **Usage limit reached** and text naming a usage limit or quota, or a Claude turn is paused.
If the reset is within ten minutes, wait for it.
Report a sign-in failure once and leave that work until the sign-in works again, then continue it as a [service failure](#stopped-by-a-service-failure).

- **T3's own resume.** With a list, switch now if the work may move, which ends T3's pending resume.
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

- **Running low.** At 10% left, tell each running thread once “N% is left on <account> until <reset>. Go on as planned, and commit locally with a next-step note after every step. Below 5% left, start no database change or release.”
- **Once per event.** Sent messages are the only record.
  Before sending, check that thread, its queue and the inbox for the same kind of message, account and reset.
  Match a continue or return message only on its stopped run.
  If returned work fails the same way again, report it instead.
- **Tell the owner.** Global CEO, or the checker acting for it, says once when an account runs low or out or needs a sign-in, the last resort starts, no entry is usable, a limit stays unreadable after its reset so work stays paused, or the checker failed or last ran over 35 minutes ago.
  Name the account, its reset with time zone, where its work goes and whether the checker shares a last resort.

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
