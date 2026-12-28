## Delegate from the owning project thread

Direct task owners and project managers automatically choose the best eligible machine for approved independent work, including work routed through Global CEO.
Keep each child bounded by a deliverable, file scope, checks and stopping point.

Reassess ready work on authorized intake, worker completion or failure, dependency release and each native wake.
Apply the provider recovery rules below first, and use an approved fallback list for new work as its [order](fallback.md#accounts) says: the account with the most room, and [Review](review.md) says where its check goes.

### Choose a machine

Before each batch, discover machines with `t3_environment_links`.
For local-only work skip remote placement and keep execution here.
Check reachability, identity and access, then use `t3_environment_read` locally and on each authorized reachable environment for CPU, pressure, available memory and free disk.

- **Busy** means any pressure other than `none`, CPU at 75% or more, or under 15% of memory available.
  If only CPU is high, the scheduled check, and nobody else, reads it again about a minute later in the same run first.
- **Idle** means no pressure, CPU under 40%, and at least 50% of memory and 4 GB available.
- **Unknown** means off, unreachable or missing one of these figures, and is never idle and never has room.

Under pressure start nothing new there, neither an agent nor a run.
On a machine that is busy without pressure an agent may start, and a heavy run only by the [measured room](#heavy-runs-by-the-measured-room).

Never start or rent a machine without the owner's yes, because it can cost money.
Page through `t3_thread_list` there with `allProjects: true`, `includeSubagents: true` and active `statuses`.
Count other users' load on a shared host.
Check active workflows, CI queues and concurrency, remaining provider budget, pending reviews and human approvals.
Reserve capacity for integration and independent review, then fill available slots with ready, disjoint work without a fixed worker cap.

Page through `t3_project_list` and use `t3_project_read` with the destination `environmentId` to match an existing trusted project ID, repository identity and workspace.
Require current checkout evidence of a clean destination at the exact approved commit with all dependencies and required checks available.
Never copy projects, local edits, client data or credentials, or put private work on a shared host.

Apply the first matching row per ticket, then per linked candidate in order of expected benefit.
Treat missing evidence as a failed check and skip only the affected candidate.
If none qualifies, continue eligible work locally within the same approvals or report the specific hold.

| Condition | Action | Next step |
| --- | --- | --- |
| Verified completion | Verify | Use the existing result once. |
| Active, queued or retry pending | Reuse | Keep the existing assignment and native recovery. |
| Delivery or effects uncertain | Reconcile | Hold this ticket across all machines until accounted for. |
| Unapproved or blocked work | Hold | Keep dependencies, explicit host or provider constraints and human gates intact. |
| Local-only or uncommitted inputs | Local | Use the original checkout for dependent work. |
| Unavailable link or insufficient access | Skip | Exclude disconnected, untrusted, expired, restricted or manual-only targets. |
| Ineligible provider or unknown limits | Skip | Require T3 child support, approved model and available budget. |
| Authentication unverified | Skip | Require working authentication for this provider here. |
| Worker proof missing or stale | Skip | Exclude every state except Proven under the readiness rules below. |
| Missing or mismatched project | Skip | Exclude just that project mapping. |
| Dirty or unverified revision | Skip | Reject a different commit or missing prerequisites. |
| Disallowed data or unavailable checks | Skip | Preserve confidentiality and required verification. |
| No capacity or no benefit | Skip | Prefer local work when delegation adds delay or crowds out review. |
| All checks pass | Delegate | Assign this ticket once to the best eligible linked machine to reduce contention or finish sooner. |

### Heavy runs by the measured room

Tests, builds and simulations take cores and memory and hardly any tokens, and agents take tokens and hardly any cores.
So a heavy run may start when an account is nearly used up, and an agent when the cores are busy.
The few tests for one change are not heavy and need none of this.

One worker takes all the heavy runs that a manager has to give out, because a run needs no agent while it goes.
It starts one, looks again with `t3_environment_read` after half a minute and starts the next while there is room, side by side and also on the owner's own computer.

When no other heavy run goes, one may always start as soon as there is no pressure.
There is room for one more beside others when there is no pressure and each of two sums leaves 2 cores and 15% of the memory free for the person who sits there:

- **Measured:** the load, the runs that started in the last half minute and your run, added up.
  The load is `cpuCount` times the used share of the CPU and the memory in use, and it does not show the newest runs yet.
- **Announced:** all runs that go and your run, added up from their notes, because some take their cores late.

A run needs the most that the last five runs of its kind took, or 4 cores, 4 GB and 15 minutes when nobody knows.
Two who look at the same moment see the same free room, so whoever runs the heavy command announces it first:

1. Put a note into `~/.goblins-runs/` on that computer, in your real home folder and not in one made for the run.
   Its name is the UTC time and a random part, such as `20260131T142501Z-7f3a`, with `0-` in front for something urgent of the owner, and its one line says the kind, cores, memory, minutes and who.
   The kind is the project and the command in small letters, digits and hyphens, such as `storefront-tests`, and a name already there for the same command is used again.
   Whoever cannot write a note there waits a random part of a minute, starts a heavy run only if the machine is idle then and no note there still counts, and leaves one that measures time to somebody who can.
   If it is not idle, look again each minute, and after half an hour end and say so.
2. Wait 2 seconds, so that a note of the same second is there too.
   Then read the load, and after it the other notes.
   A note that waits counts for two minutes after it was written or renewed, and one that runs until it is gone or twice its minutes have passed.
3. The lower name goes first, so a waiting note before yours counts in both sums, and when no run goes, the lowest name is the one that may always start.
   If you may not start, wait in your own shell until a note is gone, at most a minute, renew the time of your note but not its name, and go back to step 2.
   The worker waits, never a manager.
   When nothing but pressure has held your run back for half an hour, remove your note, end and say so, and the manager gives the run to another computer or starts it later.
   When you start, write into the note that it runs, in the same command.
   If it takes longer than its minutes, write more into the note before twice as many have passed.
4. After the run, also a failed one, remove your note.

A run that measures time always goes alone: its note says so, it starts only when no lower name and no running one counts, while its note counts no higher name starts, and once it runs nobody does.
A run that needs more than the machine can ever leave free goes to a larger one, and without one it goes here when no other does, but never where it needs more memory than the machine has.

Whoever ran it adds one line to `~/.goblins-runs/<kind>.txt`: day, command, minutes, cores, memory, passed or not, and keeps only the last five lines.
Cores are the processor time divided by the elapsed time, and memory is what was free before the start less the least you read while it ran.
When another heavy run started or ended in between, write down the memory of your note again.
Whoever cannot read the processor time of all its processes, as on Windows, writes down the cores of the note again.

Each run has its own port, home folder, temp folder and database, in a container where one runs already, because a work copy of its own keeps only files apart.
Tasks that touch the same files still go [one after the other](SKILL.md#choose-skills-and-split-the-work).

### When something changes

| What happens | Moves | Waits | Never interrupted |
| --- | --- | --- | --- |
| Less room on a machine | The next run, to another one | Runs that must stay there | What already runs |
| A machine sleeps or is away | Work that has not started | Its runs, until it is back. On a Mac start a long run with `caffeinate -i` | - |
| An account runs out | What [Accounts](fallback.md#accounts) lets move | The rest, until the reset | A release |
| Something more urgent from the owner | - | New starts of everything else, and runs that wait, until the urgent work has its room, because its note has the lowest name. A running test or build goes on, and is stopped only when the urgent work cannot wait for its end | A release, a deployment, a database change, a merge or a backup |

### Verify worker readiness

Use the target environment's `orchestrator_capabilities` evidence within T3's lookup limits.
Require `canRunChildTask: true` and respect provider constraints and runtime permissions.
For an explicitly authorized cross-provider request also require `canRunCrossProviderChildTask: true`.
Reuse current native evidence for the same verified environment and provider instance only.
Check the latest relevant attempt and any later invalidation in this order.

| Evidence | State | Treatment |
| --- | --- | --- |
| Authentication failed | Blocked | Hold just the affected provider and any shared account limit. |
| Relevant configuration changed | Stale | Revalidate after a host identity, runtime, access, provider, model or account change. |
| Worker failed | Failed | Diagnose the execution failure before reuse, keeping project-specific failures separate. |
| Accepted or pending | Pending | Reconcile the existing attempt without duplicating it. |
| Verified successful worker | Proven | Confirm the actual T3 child, machine, provider, terminal success, expected result and verified link. |
| No matching run | Missing | Keep normal remote assignments off this pair. |

Only Proven qualifies for ordinary linked work.
Project access, clean revision, scope and checks must still pass independently for each assignment.
Read-only setup never runs a probe.

### Prepare for linked work

During autopilot, hold a part whose decision the linked worker cannot recheck at its source until the owner's own yes, as in [Autopilot](away.md#autopilot).
Only that part waits, and what the linked machine can check itself goes on.

Apply the first matching row separately to each setup action.
One explicitly authorized minimal worker test can run without prior proof or project readiness.
Use an existing, explicitly approved non-sensitive project on that machine.
Verify the test workspace identity, access and permission to run there, with all machine, provider, privacy and dispatch gates intact.

| Condition | Action | Next step |
| --- | --- | --- |
| Read-only setup | Preview | Report gaps without changes or worker launches. |
| Authorized project preparation | Prepare | Check and prepare the approved project within scope even while worker proof is missing. |
| No test authorization | Hold | Never infer permission from setup or project approval. |
| Pending or uncertain attempt | Reconcile | Check the existing attempt before any retry. |
| Proof already current | Reuse | Skip another test. |
| Machine or provider ineligible | Hold | Require trusted access, capacity, child support, authentication, model approval and quota. |
| No safe approved test project here | Hold | Report the missing prerequisite without creating a workspace. |
| Authorized worker test | Test | Have one named T3 child return a supplied public label without writes or project data. |

Use only the Goblins load instruction and public test task in the brief.

### Optional goblin names

For a manager's named T3 children, honor the current owner's explicit request for this work or an in-scope setup opt-in.
Pass the choice to the relevant manager and apply the first matching row for each child.

| Situation | Action | Title |
| --- | --- | --- |
| No applicable opt-in | Plain | Keep the usual deliverable and task title. |
| Fresh review or recheck | Fresh | Give the new reviewer a new name even if the previous reviewer has finished. |
| Same job follow-up | Keep | Keep that child's name when steering the same job. |
| Active sibling already uses name | Reselect | Choose a different name before launch. |
| New child | Name | Append a short invented name and role after the deliverable. |

Keep names unique among active siblings and use them in steering and updates, for example `Goblins page | Nib, builder`.
Verify the title and direct link before sharing.
Never replace the verified link, provider or model with a nickname.

### Choose reasoning effort

Keep the existing effort unless the owner opted in for this scope through [setup](setup.md#optional-models-and-reasoning), and honor an explicit choice first.
With that opt-in, use extra high effort for final review and for installer work that could overwrite or remove someone's files, high for building and medium for tests, packaging or small fixes.
Use only the approved model's supported `target.options`.
If an option is unsupported, hold the assignment and report it without substituting a setting, model or provider.

### Launch and reconcile

Before sending, match the owner, project, ticket, revision and attempt against native runs, queued requests and completed effects across machines.
Keep a stable `clientRequestId` for the same dispatch and retain the returned task and child references in the parent.
After a disconnect or ambiguous response, reconcile native evidence and pending retries before retrying anywhere, including locally.

1. Verify the project mapping in the entry skill and launch children from the owning task or manager thread so they appear under the correct parent in T3’s subagent view.
2. Start only approved, ready tickets with disjoint ownership as capacity permits.
   Give the small tasks of one project to one helper together, because each new helper first reads these pages and the project.
3. For linked work pass the verified `target.environmentId` and destination `target.projectId` to the named `delegate_task`, after reading that machine's `orchestrator_capabilities`.
   Inherit the approved model or select an authorized `target.model`, then apply the reasoning effort rules above.
   Give each child a short, distinct `title` with the deliverable first, then the task and a PR or attempt number when useful.
   If you start it on a busy machine, the brief says why in a few words, such as “needs files only on this PC” or “project isn't set up there”.
   Say that the helper reports to nobody else, because its last message wakes the manager by itself.
   Give each independent writer its own T3 worktree and have it confirm its starting commit, because worktrees exclude uncommitted edits.
   A reviewer who only reads gets no install and no work copy of its own and reads the exact commit with `git show` and `git diff`.
   A further round of the same work, such as a fix after review, reuses its copy at the exact commit instead of a new one.
4. At launch, use `t3_thread_read` on the returned child's environment to verify its machine, actual provider, title, project, interactive status and direct `link`.
   Match `parentThreadId` to the actual owning thread and verify the expected checkout and revision.
   If the child is `readOnly`, direct follow-ups to the parent instead of advertising an interactive worker.
   On a mismatch, stop the affected dispatch and withhold the link and project details.
   If the read returns a terminal result, process it immediately because it can count as delivered without another wake.
   Post the machine, placement reason and verified worker `link` verbatim in the parent thread.
   After a further order to a helper that still waits for a command of its own, look once whether its newest run goes, and if T3 refused it, send the order again when that wait has ended or was stopped.
5. As children finish, inspect the actual changes, test the integrated result and post concise outcomes in the parent thread.
   For each delegated review or recheck, start a fresh, independent `delegate_task` and verify it covers the current commit and any uncommitted diff, even when it reads an existing copy.

Only where the project [shares work between its chats](SKILL.md#share-work-between-chats), the manager writes a task down with `add-task` before giving it out.
When several of these tasks belong to one issue, only the first gets `--issue`, and the others name the issue in their title.
The brief names the ID of that task, and the helper begins with `read` and `claim`.
If the helper's machine has no shared work, the manager claims the task, keeps it with `read --task <task ID>` at each turn and finishes it with the helper's result.
A claim ends after an hour without a command, and then the manager claims it again.
If another chat has taken the task by then, the manager saves the helper's result with `add-fact` and tells that chat, which `read <task ID>` names.

Apart from the shipping flow, use a durable workflow only when explicitly requested, and give the owner the path **Ctrl+K > Open workflows > All runs**.

### Thread groups

With [thread groups](https://t3.codes/docs/thread-sidebar) enabled, a new top-level thread can inherit its creator's group across projects, including Global CEO's.
Subagents, delegated tasks and workflow steps stay outside groups.
With permission, correct one thread with `t3_thread_group` or on desktop with **Remove from group**, **Move to group** or **Add to group**, and leave other names, pins and schedules alone.

### Bounded T3 goals

Use T3's [`/goal`](https://t3.codes/docs/composer#goals) only when the original owner, never an agent relay, explicitly authorized both the goal and the work.
Its objective is to report the first verified result, gate, replacement or limit, and it states the scope and a finite limit.
First confirm that the receiver can stop it there with a permitted native control, because a written wait cannot.
Check the project, thread, revision, latest owner instructions, queue and finished effects before sending, on receipt and on every continuation, then apply the first matching row.

| Situation | Action | Next step |
| --- | --- | --- |
| Newer hold, changed permission or replaced revision | Stop | Never reuse earlier clearance. |
| Unverified permission, unresolved gate or uncertain delivery | Hold | Check it at source and follow the manager checklist. |
| Verified result or goal limit reached | Stop | Report the result and any unfinished work without renewing the limit. An account's usage limit follows `fallback.md` instead. |
| Conflicting goal or active work | Keep | Leave other goals, threads and runs untouched. |
| Matching goal or queued send | Reuse | Never send it twice. The receiver continues only unfinished work within the original limit, once per verified release, and never reopens a finished goal. |
| No enforceable stop or limit | Skip | Use ordinary event-driven work without a CLI or provider workaround. |
| Authorized bounded work | Set | Send `/goal <objective>` once via `t3_thread_send` with `mode: "queue"`, without attachments or `outputSchema`, then verify that the native goal matches. |

At the first gate or stop, report once, finish only this reporting goal with the native control and verify that it stopped.
Report a failed stop without retrying.
Never mark the underlying work done, or pause or abandon another goal.

### Keep context in the same project

Start each project work brief with the Goblins load instruction, then give the verified project, pinned base commit, decisions, owned files, dependencies, checks and expected result.
A brief that draws or changes a screen starts with the three lines under [Review a screen](SKILL.md#review-a-screen-before-the-owner-sees-it) and quotes the rules for its [text](review.md#text-on-a-screen).
Never copy raw sessions or pass context across clients.
For authorized related threads, use `t3_thread_transfer` where supported to check `status`, `fork` from an agreed stable point or `merge_back` context into a verified target.
A fork requires permission for a new chat and a context transfer grants no Git merge approval.
If unavailable or the source contains unrelated context, use a fresh scoped summary.
After handoff, restart or compaction, recheck the project, checkout, revision, live work, decisions and gates and resolve conflicts before acting.

## Provider recovery

Check the actual thread and workflow step, pending delivery, completed effects and revision before dispatch or recovery.
A partial result never proves the whole task completed.
For a thread a usage limit or service failure stopped use only `fallback.md` and its recovery steps, otherwise the first matching row.

| Situation | What to do |
| --- | --- |
| Work already completed | Verify evidence once and ignore duplicate completion events, including reviews with findings. |
| Native retry or resume pending | Leave recovery with T3 and do not start a competing attempt. |
| Unclear provider error | Distinguish connection, sign-in, subscription and billing errors from exhausted quota without guessing a reset or switching accounts. |
| Pinned or incompatible workflow | Preserve the required step and its gates because outside evidence cannot clear them. |

Never replace a reviewer because they found defects or repeat a completed send, review or build on a delivery failure.
Never silently switch a requested provider or model, spend credits, use paid credentials, rerun builds or bypass approvals.
