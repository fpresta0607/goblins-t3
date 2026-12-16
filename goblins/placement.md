## Delegate from the owning project thread

Each task lead is responsible for its own children.
Direct task owners and project managers automatically choose the best eligible machine for approved independent work, including work routed through Global CEO.
Reuse standing scope and host restrictions without asking for a machine each time.
Keep each child bounded by a deliverable, file scope, checks and stopping point.
Use ordinary independent review unless a specialized reviewer was requested.

Reassess ready work on authorized intake, worker completion or failure, dependency release and each native wake.
Triage failures before starting more work.
Apply the provider recovery rules below at assignment, failure and every native wake.
Check the queue, resource pressure, CI, conflicting edits, dependencies and human gates against actual run state.
Preserve blocked tickets and completed effects, identify the unblock condition and escalate missing required evidence promptly even while unrelated work continues.
Use native events without a background scheduling loop.

### Choose a machine

Before each batch, discover machines with `t3_environment_links`.
For local-only work skip remote placement and keep execution here.
Check reachability, identity and access, then use `t3_environment_read` locally and on each authorized reachable environment for CPU, pressure, available memory and free disk.
Page through `t3_thread_list` there with `allProjects: true`, `includeSubagents: true` and active `statuses` (preparing, queued, starting, running, waiting).
Use metadata for load and read only relevant project evidence.
Check active workflows, CI queues and concurrency, remaining provider budget, pending reviews and human approvals.
Treat unknown capacity conservatively and account for other users of a shared VPS.
Configured workflow limits govern those workflows and do not guarantee a machine-wide cap.
Reserve capacity for integration and independent review, then fill available slots with ready, disjoint work without a fixed worker cap.
Under pressure, reduce or pause new starts and finish work that unblocks other tickets first.
Report what is queued, why, what will allow it to start and any action the owner needs to take.

For ordinary work, check every authorized candidate against the same ticket, including the approved provider, current sign-in, shared limits and worker proof below.
Page through `t3_project_list` and use `t3_project_read` with the destination `environmentId` to match an existing trusted project ID, repository identity and workspace.
Require current checkout evidence of a clean destination at the exact approved commit with all dependencies and required checks available.
A matching title, branch or project record alone cannot prove the revision.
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

### Verify worker readiness

Use the target environment's `orchestrator_capabilities` evidence within T3's lookup limits.
Require `canRunChildTask: true` and respect provider constraints and runtime permissions.
For an explicitly authorized cross-provider request also require `canRunCrossProviderChildTask: true`.
Check current authentication, quota and availability separately under Provider recovery.
Never infer readiness from a link, Full access, an installed binary, a version or an accepted dispatch.
Reuse current native evidence for the same verified environment and provider instance only.
Use the owning thread's verified outcome or native run metadata without consuming another parent's child result or importing project details.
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
After a relevant change require fresh execution evidence, even if an earlier run succeeded.
Project access, clean revision, scope and checks must still pass independently for each assignment.
Read-only setup never runs a probe.
Reuse a valid result across eligible projects without repeating the check on every request.

### Prepare for linked work

Evaluate project preparation and proof of execution independently, applying the first matching row separately to each setup action.
One explicitly authorized minimal worker test can run without prior proof or project readiness.
Use an existing, explicitly approved non-sensitive project on that machine, which may be different from the intended work project.
Verify the test workspace identity, access and permission to run there, with all machine, provider, privacy and dispatch gates intact.
The test needs no work ticket, clean target revision, project dependencies or project checks.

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
Verify the actual child as above and record only machine and provider proof.
For real work return to the full placement checks, including the intended project's clean exact revision, dependencies and checks.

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

Keep names unique among active siblings, including children in the same batch.
Compare short first names without regard to case across running, paused and queued siblings and choose a job title from the actual assignment.
Use a short title with the deliverable first, for example `Goblins page | Nib, builder`.
The manager uses the name in steering and updates but targets the verified child ID.
Verify the title and direct link before sharing, following the launch checks below.
Never replace the verified link, provider or model with a nickname.

### Choose reasoning effort

Follow [setup.md](setup.md#optional-models-and-reasoning) for each new worker.
Use only the approved model's supported `target.options` for authorized reasoning effort changes.
Apply the first matching row, using role defaults only within the owner's opt-in.

| Assignment | Effort | Guidance |
| --- | --- | --- |
| Unsupported setting | Hold | Pause this assignment and report any unavailable model or option without substituting a setting, model or provider. |
| No effort opt-in | Keep | Inherit the existing selection unchanged. |
| Explicit effort | Use | Honor the owner's scoped choice before role defaults. |
| Final review | Extra high | Review the integrated candidate. |
| Risky installer work | Extra high | Check changes that could overwrite or remove user files. |
| Building | High | Implement the deliverable, including its tests. |
| Tests, packaging or small fixes | Medium | Verify a bounded change or fix a known defect. |

For other roles keep the authorized default.

### Launch and reconcile

Before sending, match the owner, project, ticket, revision and attempt against native runs, queued requests and completed effects across machines.
Keep a stable `clientRequestId` for the same dispatch and retain the returned task and child references in the parent.
After a disconnect or ambiguous response, reconcile native evidence and pending retries before retrying anywhere, including locally.
Resume only confirmed unfinished work once it is safe, keep unrelated work moving locally and follow native wakes without polling.

1. Verify the project mapping in the entry skill and launch children from the owning task or manager thread so they appear under the correct parent in T3’s subagent view.
2. Check for overlapping work and avoid duplicate threads or orchestration services.
   Group tickets by deliverable and dependency.
   Start only approved, ready tickets with disjoint ownership as capacity permits.
   Start dependent tickets as soon as their prerequisites are verified and their files are free.
   Send the short brief below.
3. Follow T3's once-per-thread `orchestrator_capabilities` rule before the first `delegate_task`, using `environmentId` for a linked target.
   Reuse valid results within native limits and exclude any target whose eligibility cannot be established.
   For linked work pass the verified `target.environmentId` and destination `target.projectId` to the named `delegate_task`.
   Inherit the approved model or select an authorized `target.model`, then apply the reasoning effort rules above.
   Give each child a short, distinct `title` with the deliverable first, then the task and a PR or attempt number when useful.
   Apply the optional goblin name to that title when enabled.
   Use `isolation: "worktree"` for each independent writer and let T3 allocate the worktrees.
   Before launch, verify the parent commit contains all dependencies because worktrees exclude uncommitted edits.
   Have each writer confirm its starting commit before editing.
4. At launch, use `t3_thread_read` on the returned child's environment to verify its machine, actual provider, title, project, interactive status and direct `link`.
   Match `parentThreadId` to the actual owning thread and verify the expected checkout and revision.
   If the child is `readOnly`, direct follow-ups to the parent instead of advertising an interactive worker.
   On a machine, provider, parent, project or revision mismatch, stop the affected dispatch and withhold the link and project details.
   If the read returns a terminal result, process it immediately because it can count as delivered without another wake.
   Verify requested model and reasoning options with a read-only `t3_thread_configure` where supported.
   If T3 assigned a generic title, pass the verified child's `threadId` to `t3_thread_update` to rename it and read it back before sharing.
   Post the machine, placement reason and verified worker `link` verbatim in the parent thread, grouped by deliverable and dependency.
   Report missing or mismatched details there and withhold unverified links.
5. Follow each delegation's `next` instructions and completion notifications without polling.
   As children finish, verify their work and post concise outcomes and next steps in the parent thread.
   Inspect the actual changes, test the integrated result and check PR status.
   For each delegated review or recheck, start a fresh, independent `delegate_task` and verify it covers the current commit and any uncommitted diff.
   Recheck affected evidence after changes.
   Preserve all required checks and approvals and never merge automatically.

Use a durable workflow only when explicitly requested.
T3 hides workflow agent threads from the sidebar and they may be absent from **Agents**.
Verify each agent step with `t3_thread_read` and post its direct link in the owning thread when available.
If a link cannot be verified, report the gap and use the native run view.
Give the owner the path **Ctrl+K > Open workflows > All runs**, then the run and step.

### Bounded T3 goals

Require explicit authority from the original owner for both T3's [`/goal`](https://t3.codes/docs/composer#goals) and the work.
Keep this control separate from approvals, owner messages and worker assignments.
Make the objective a report on the first verified result, gate, supersession or limit reached.
Include the scope, verifiable result and finite limit.
Verify before activation that the receiver can truthfully finish this report and stop automatic continuation with a permitted native control at every boundary.
If any boundary lacks that guarantee, skip `/goal` and use ordinary event-driven work.

Before sending, on receipt and on every continuation, verify the receiving project, thread, revision, provider capabilities, latest owner instructions at source, goal, queue, effects and gates.
At the first boundary, report once and use the native control to finish only the matching reporting objective, leaving unfinished work open.
Verify the stop before relying on it and report any failure without retrying or crossing the gate.
Never assume permission to pause, mark blocked, abandon another goal or mark the underlying work done.
Apply the first matching row to the dependent step only, preserving unrelated work and native approvals.

| Situation | Action | Next step |
| --- | --- | --- |
| Newer owner hold | Stop | Disregard earlier clearance until the owner explicitly lifts the hold. |
| Changed authority | Stop | Recheck permission before any further work. |
| Withdrawn scope | Stop | Drop the withdrawn work from consideration. |
| Replaced revision | Stop | Never carry clearance to the replacement. |
| Agent relay alone | Hold | Verify the original grant at source. |
| Unverified intent or scope | Hold | Resolve mismatches before acting. |
| Owner input or approval pending | Report | Leave the control at source and follow inbox rules once. |
| PR checks or PR review pending | Watch | Only the owning parent starts or reuses `watch_pull_request`. |
| Local review pending | Wait | For review without a PR, await native completion. |
| Wait unresolved | Hold | Preserve any dependency or wait with missing or stale proof. |
| Verified result | Stop | Keep the proof. |
| Limit reached | Stop | Report unfinished work without renewing the limit. |
| Uncertain delivery or effects | Reconcile | Check native state before another action. |
| Conflicting goal or active work | Keep | Leave other goals, threads and runs untouched. |
| Release already applied | Keep | Never repeat an effect on duplicate receipt. |
| Verified release on receipt | Continue | The receiver matches prerequisite evidence to the current revision and all gates, then resumes authorized unfinished work once without resending or reopening a goal. |
| Receiver continuing a matching goal | Continue | Resume only authorized unfinished work within the original remaining limit. |
| Matching goal or queued send | Reuse | The sender counts queued as sent and never dispatches twice. |
| Written stop only | Skip | A written wait cannot enforce a stop. |
| Work completion required | Skip | A gate or limit can leave the work incomplete. |
| No permitted native finish | Skip | Use ordinary event-driven work even if activation is supported. |
| Unsupported control or missing bound | Skip | Follow ordinary rules without a CLI or provider workaround. |
| Authorized bounded work | Set | Only for a verified reporting objective with an enforceable finish, send `/goal <objective>` once via `t3_thread_send` with `mode: "queue"` without attachments or `outputSchema`. |

Keep `/goal ` first and start the objective with the verified Goblins load instruction.
On delivery verify the native goal matches the objective without resending or waiting.
At a gate, defer to native events and end the turn without polling or automatic retries.
Never reset the limit on wake.

### Keep context in the same project

Start each project work brief with the Goblins load instruction, then give the verified project, pinned base commit, decisions, owned files, dependencies, checks and expected result.
Link only the necessary sources from that project.
Never copy raw sessions or pass context across clients.
For authorized related threads, use `t3_thread_transfer` where supported to check `status`, `fork` from an agreed stable point or `merge_back` context into a verified target.
A fork requires permission for a new chat and a context transfer grants no Git merge approval.
If unavailable or the source contains unrelated context, use a fresh scoped summary.
After handoff, restart or compaction, recheck the project, checkout, revision, live work, decisions and gates before acting.
Resolve stale or conflicting evidence before resuming the affected step.

## Provider recovery

Check the actual thread and workflow step, pending delivery, completed effects and revision before dispatch or recovery.
Use T3’s provider catalog for support, the run error and [Usage > Limits](https://t3.codes/docs/usage) for availability.
An installed provider alone proves neither quota nor access.
First reconcile the task and revision, then diagnose any remaining failure and consider recovery.
A partial result never proves the whole task completed.

| Situation | What to do |
| --- | --- |
| Work already completed | Verify evidence once and ignore duplicate completion events, including reviews with findings. |
| Native retry or resume pending | Leave recovery with T3 and do not start a competing attempt or backup. |
| Unclear provider error | Distinguish connection, sign-in, subscription and billing errors from exhausted quota without guessing a reset or switching accounts. |
| Confirmed quota exhaustion | Hold that provider across machines sharing the limit and report the verified reset time with zone or mark it unknown. |
| Pinned or incompatible workflow | Preserve the required step and its gates because outside evidence cannot clear them. |
| No authorized backup | Keep the hold and report the blocker once with the source link, next owner and action. |
| Eligible backup | Only if explicitly preauthorized for that role, available now and supported by T3 and the workflow, start one fresh independent worker on the exact revision with the same scope, checks, evidence and approvals. |
| Reset or native wake | Recheck availability, authorization, revision, completed effects and pending retries before resuming only unfinished work once when the hold clears. |

Do not retry a held provider until availability is confirmed, even after a predicted reset.
A paused step may require manual resume or approval in T3.
Apply the backup checks only for a blocked assignment with no pending recovery and no incompatible pin.
Never replace a reviewer because they found defects or repeat a completed send, review or build on a delivery failure.
Never substitute for a requested provider against T3’s rules, silently switch models, spend credits, use paid credentials, rerun builds or bypass approvals.
Report a chosen backup with a verified link, or keep the same hold and reporting rule if any requirement fails.
If there is no supported wake, explain how to ask for a recheck after reset.
Goblins cannot act while idle and installs no timer, polling loop or schedule.
Continue independent authorized work during a hold and report only changed status.
