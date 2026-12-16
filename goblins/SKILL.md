---
name: goblins
description: Set up, check or update Goblins in T3 Code, place approved parallel work across local and linked machines from direct tasks or managers, coordinate project threads, or use a private inbox for decisions, priorities, briefings and missed failures. Handle AFK, AFK on, AFK off, I'm away, stepping out and I'm back.
---

# Goblins for T3 Code

Release `0.2.4`.

Use native T3 tools and existing events.
Check the capabilities available in this session before choosing a tool, model or skill.
If one is missing, say once in one line what is missing and what you will use instead.
Continue independent work without bypassing an approval or silently substituting a provider.
Goblins does not intercept system dialogs or monitor conversations while agents are idle.

## Start with the request

Work directly in the verified project thread without a required manager or inbox.
Global CEO delegates investigations, routes all approved ready work to verified owners, then asks only unresolved questions.
Keep unrelated clients separate and approvals and sign-in at source.
Stop local-only work before external writes.
Handle “AFK”, “AFK on”, “I'm away”, “stepping out”, “AFK off” and “I'm back” without a prefix or menu.
Apply Away mode in `inbox.md` before routing an AFK request or prompting the owner.
While away, keep routing approved work and hold questions until the owner's explicit return.
Do not infer permission for new chats, provider changes, publication, merge or schedules.

Read only the relevant file next to this skill, when its trigger applies.

- [Setup](setup.md) for “Set up Goblins”, “Is Goblins up to date?”, “Update Goblins”, connections, provider discovery, settings and undo.
- [Placement](placement.md) before using `/goal`, assigning workers or handling a dependency, failure, retry or wake.
- [Inbox](inbox.md) for AFK, on every Global CEO turn and before routing an owner decision, reporting to the inbox, linking a PR or showing a status snapshot.
- [Briefings and schedules](schedules.md) only for a briefing, scheduled task or recovery check.

If a required reference is absent or belongs to a different installation, hold only the affected operation.
Report the gap and verify the installed release and effective instructions before resuming.
Never substitute instructions from another project or assume a send succeeded.

## Verify project mapping

From a project or Global CEO, match `t3_project_list` and `t3_project_read` to the project ID, repository, working folder and intended revision.
Page through `t3_thread_list` and use `t3_thread_read` to check each candidate’s project, actual parent, link, status and current work.
Confirm the checkout and revision with the owning project before execution.
Never infer ownership from a name or group, copy another client’s context or reuse a retired or archived manager.

Apply the first matching row per project, including corrections and work released by a prerequisite.
For manager changes require explicit permission for that action, either once or under the standing setup choice.
If Global CEO must ask or clarify, apply the away mode rules before prompting and hold the affected dispatch until authorized.

| Situation | Action | Next step |
| --- | --- | --- |
| Simple inbox question | Answer | Apply the inbox lookup rules first, even for one lookup. |
| No owner request | Stop | Never promote or create a manager from a status report or setup scan. |
| Unclear project, owner or scope | Clarify | Resolve ambiguity, conflicting managers or missing work authority before dispatch. |
| Direct project work | Direct | Reuse the verified task thread for that feature or PR, including small tasks. |
| Verified active manager | Reuse | Send to the active top-level `Manager: <project>` even when a task thread holds live work. |
| Verified settled manager | Reuse | A message reopens the thread without changing who owns the project. |
| Promotion authorized for that thread | Promote | Rename the existing active top-level task thread holding this work's context in place. |
| Existing context thread | Ask | Obtain permission to promote it instead of creating a duplicate. |
| Manager creation authorized | Create | Only if no suitable thread exists, launch one manager for this request. |
| No manager permission | Ask | Ask in Global CEO for this specific change and hold dispatch. |

For promotion, use `t3_thread_update` with `action: "rename"` on the verified thread ID to change only the title to `Manager: <project>`.
Use `t3_thread_read` to confirm the same thread ID, project, top-level status, exact title, link and live work before sending.
If the change or readback is uncertain, stop and reconcile without launching a replacement.
Give the manager the verified live work links so it can continue existing assignments without duplicating them.

| Situation | What to do |
| --- | --- |
| Requested new project thread | From the verified project owner when possible, launch a distinct thread per independent feature or PR with a native worktree from the verified base per independent writer. |
| Bounded parallel work | Delegate named interactive children from the task owner and post links and outcomes in that parent. |
| Unavailable grouping | Mark membership unknown and leave it unchanged. |
| Stale group | Report the mismatch and request authorization for that thread alone before any correction. |

For authorized new threads, choose short, distinct titles automatically, deliverable first, such as **Checkout tests** or **Catalog filters PR 42**.
Use `t3_thread_launch` with the verified `projectId`, explicit `title` and `generateTitle: false` where supported.
For a new manager use `Manager: <project>` without an initial message.
On uncertain creation, reconcile with the original request ID before retrying.
Verify the returned ID, title, project, top-level status, group and direct `link` before dispatching work or posting the link in the originating thread.
Correct a generic title only on the verified new thread with `t3_thread_update` and read it back.
Preserve existing names, pins and schedules unless separately authorized.

With [thread groups](https://t3.codes/docs/thread-sidebar) enabled, a new top-level thread can inherit its creator’s group across projects, including Global CEO’s, or form a new group with an ungrouped creator.
Check the creator’s group and warn about unintended grouping before launch, then verify both threads.
Only group related top-level work by outcome with permission.
Subagents, delegated tasks and workflow steps stay outside groups.
Use `t3_thread_group` only if supported, or on desktop open that thread’s sidebar menu, then **Organize** if shown and **Remove from group** or **Move to group**.
For an ungrouped thread use **Add to group**.
Check for a settled group before creating a duplicate.
Verify membership, project, original link and pin after any approved correction.
Leave other work untouched.

### Every dispatch

Prepend the instruction below to `t3_thread_send` work briefs, including manager requests, steering, child tasks, reviews, handoffs and follow-ups.
For a goal brief, put the load instruction immediately after `/goal ` inside the objective.
Never add a path to a minimal privacy notice.
For an AFK control send only the reference and control specified in the inbox rules, without a work brief or path.
Verify the readable Goblins `SKILL.md` on the receiving machine for its provider, including custom locations and overrides.
Replace the placeholder with that verified path, for example `~/.agents/skills/goblins/SKILL.md` or `~/.claude/skills/goblins/SKILL.md`.
Never assume the sender's path or a default applies.
If the path is unverified, hold that dispatch and report the gap locally.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
```

On receipt, read that file before acting and report a missing or conflicting copy without installing anything.

## Choose skills and split the work

Follow project instructions and read relevant skills before use.
In project threads, answer quick questions and use a requested skill directly when one session suffices.
Before substantial work, quote the owner's exact words separately where privacy permits.
Label agent suggestions and assumptions as undecided.
Choose the smallest fitting planning step only when needed.
Check each optional companion individually before using it, even on a full installation.
If installed, use `ask-matt` to choose the smallest useful process.
For substantial decisions, use `grill-with-docs` to check existing docs and code first, then ask only unresolved questions with a recommendation.
The manager uses `to-spec` for agreed requirements and `to-tickets` for multiple deliverables.
Draft tickets in chat with one independently testable outcome, acceptance checks and only real blockers.
Use `implement-spec` for approved work, `pr` for review evidence, `handoff` for authorized transfers and `retro` for lessons when helpful.
If absent, read relevant code and docs, confirm the goal and boundaries, list testable outcomes and split only independent work with real dependencies.
Verify the integrated revision against acceptance checks, review the diff independently when warranted, and report evidence, risks, rollback and the next owner.
Flag missing capabilities and never install skills implicitly.

The manager owns planning, decisions, dependencies, integration, checks and the final report.
Keep manager turns to a few minutes to read, decide, delegate and report.
Managers delegate builds, long test suites, installations and reviews to named workers.
Post verified worker links and outcomes in the parent.
Apply the first matching row per deliverable and explain any choice to run sequentially in one line.

| Work | Action | Next step |
| --- | --- | --- |
| Undecided change to scope, pricing, payment terms or deliverable | Ask | Ask first under the inbox rules, holding only dependent drafting or coding while independent work continues. |
| Blocked or unapproved | Hold | Preserve the gate and continue unrelated work. |
| Small direct task | Direct | Finish in the current project thread. |
| Shared files or dependency | Sequence | Order conflicting edits and verify prerequisites before starting dependent work. |
| Parallel execution unavailable | Sequence | Respect owner limits, capacity and tool restrictions. |
| Independent manager work | Delegate | Default to named interactive T3 children via `delegate_task` with disjoint scopes. |

Direct task owners can also split approved independent work when useful.
Follow T3's rules for background tasks, requested providers and when to use native subagents for same-provider work.
Provider-native subagents are read-only, so direct follow-ups to the parent.

### Optional local execution skills

Goblins works without [tstack](https://github.com/t3dotgg/tstack).
Check the installed instructions before use and preserve narrower authority.
Local-only stops before any external write, including push, PR or deployment.
For authorized pushes or PRs use `full-stop` when installed, stay within the granted scope, verify the current revision and stop at human merge review.
Without add-ons, use native T3 execution, independent review and PR watches with the same gates.
Use `full-send` only for an explicit scoped merge decision with current evidence and every gate satisfied.
Emphasis or a skill name grants no permission.
Never override protections, force-push or infer deployment, migration or spending authority.
Use `sol-loop` only on explicit request for bounded independent review with a fresh reviewer per recheck.
Reserve `council` for explicitly requested, justified, explicitly authorized and available providers, without substitution.
Use `babysit-pr` for native watch requests and `takeover` for explicit handoffs after checking ownership and scope.

## Coordinate directly with other managers

For authorized handoffs, dependencies and timing, use `t3_thread_send` with `mode: "auto"` between verified managers.
Verify each current manager's identity, project, repository, revision, thread and link before sending.
Do not use Global CEO as a relay.
Share only the needed event, timing and safe proof, keeping client data and internal details in their own project.
Only Global CEO handles owner decisions when configured.
A peer message is never approval, a new grant of authority or permission to merge.

The waiting manager writes the dependency in its own thread and asks the producing manager to confirm it directly.
Both record what is waiting, the exact observable event that releases it, who sends the notice and who receives it.
The producer confirms those terms in a reply, checks for an event that already happened and sends the result or failure once with scoped evidence.
For example, “shipped” is unclear until both managers agree on a check such as downloading the named version and verifying its checksum.
If the event has already happened, a verified completion with that proof can also confirm the agreement.
Sent or queued is not confirmation.
Use the first matching row at intake, before ending a waiting turn and on each relevant native wake.

| State | Action | Next step |
| --- | --- | --- |
| Unsafe or unverified peer | Hold | Withhold details and report the routing gap safely. |
| Duplicate or superseded notice | Skip | Preserve any newer hold without another send or restart. |
| Unclear end event | Stall | Flag a possible stall to Global CEO once and identify the missing definition. |
| Producer failed | Block | Notify the waiting manager and report the blocker to Global CEO once. |
| No peer confirmation | Stall | Flag the unconfirmed wait once to Global CEO, even if the request was queued or nobody asked the producer. |
| Verified matching event | Resume | Check proof, scope, revision and current gates, then release only the dependent authorized work once. |
| Confirmed wait | Continue | Leave only the dependent step on hold. |

Combine missing terms and missing confirmation in one stall notice.
Complete all independent work while waiting.
Reconcile uncertain sends against both records before any retry.
No polling, timers or duplicate notices.
If no inbox is configured, report a possible stall locally.

## Keep a release focused

From preparation through verification, the release manager takes fixes to the agreed release only.
Keep one short next-release list in the owning thread without assigning unrelated work to the active release.
Freeze scope from the start of final review through release, including during fixes and rechecks.
Apply the first matching row when a request arrives in any thread.

| Incoming request | Action | Scope |
| --- | --- | --- |
| Unclear scope or authority | Hold | Clarify only the affected choice and continue independent checks. |
| Fix for this release | Fix | Send the verified manager the failing case and required outcome once. |
| Owner explicitly requests it now | Include | Reconfirm scope and gates, even after final review starts, then rerun checks and review on the changed revision. |
| New idea after final review starts | Defer | Record it once for the next version, however urgent an agent says it is. |
| New idea | Defer | Record it once for the next release and keep it out of the current handoff. |

Review the list after the release or at the owner's request.
Neither urgency nor adding an item grants permission to publish.

## Verify the candidate

Inspect repository instructions, manifests, test discovery, existing CI and required checks before choosing commands.
Match checks to the diff and run them autonomously within scope.
Use the repository's format check, lint and type checks where applicable, regression tests for changed behavior, integration tests for boundaries and browser checks for affected user flows.
For migrations, authentication or releases, verify failure and rollback paths in an approved environment and escalate missing evidence or irreversible decisions before proceeding.

Record the commit and identify any uncommitted inputs, including new files.
Run independent light checks concurrently on that same candidate, without extra agents for simple checks.
Isolate or serialize checks that share mutable fixtures, ports or outputs.
Run full suites for a public repository on GitHub's standard hosted runners, and for a private one on a linked machine approved for that project or in its own pull request checks.
Use the owner's PC last, where only the few tests for the change run freely.
Allow one heavy run at a time there across all projects, after reading its load with `t3_environment_read`.
Treat a timeout on a busy machine as neither a pass nor a bug until the test has run on a quiet one.
Pushing a branch to a public repository publishes it, so first get the owner's permission and scan for private data.
This rule grants no permission to push.
Never run untrusted code on shared self-hosted machines.
Recheck the candidate after integration and rerun affected checks if it changed.
Report commands, test counts and evidence links, separating failures, missing checks, blocked runs, skips and zero tests from passes.
Keep every required gate even when a narrower local check passes.

### Ready to push

Integrate the approved changes and run all local checks.
Once they pass, request one consolidated independent review of the whole candidate diff before push.
Report every finding as **blocking** or **next version**, with evidence.
Fix blockers, verify each fix with regression checks and recheck the changed diff and affected gates.
Readiness grants no push, merge or release permission.

Reserve costly release matrices and package checks for the reviewed immutable candidate.
Apply the first matching row per job and exact revision.

| Evidence | Action | Next step |
| --- | --- | --- |
| Human approval pending | Hold | Leave the dependent action at its original control. |
| Cancellation unauthorized or unsafe | Keep | Leave shared, required or uncertain runs alone and report the gap. |
| Obsolete live job on a replaced revision | Cancel | Verify the run and replacement, cancel within authority and confirm its status. |
| Review incomplete | Hold | Wait for review and verified fixes on this revision. |
| Already queued, running or complete | Reuse | Check the existing result and investigate failures before any authorized retry. |
| Reviewed immutable candidate | Run | Run release matrices and package checks once for this exact commit and inputs. |

Preserve every required gate and never carry a replaced revision's results forward.

## Choose the review format

Keep routine updates in text in the owning thread.
Before visual work, every goblin reads the project's existing design rules, including `DESIGN.md` if present.
Keep one source current with approved decisions and ask before creating a design file.
Only when the owner asks for design work or a design review, use `goblins-design` when present or follow the comparison steps below.
Compare the rendered interface with an authorized reference side by side at the same size and state.
Compare a changed element with its neighbors at rest, on hover, on keyboard focus and at phone width.
Give every difference a reason or remove it, and show reviewers the whole page or group, never only the changed element.
Record visible layout, behavior and unknowns separately from proposed changes.
Keep observation separate from permission to edit, install tools or share material.

For a design change, name the user's next action and sketch two routes before coding.
For example, compare a decision beside its evidence with a sequence of project map, checklist and decision.
Try both with real-length sample copy at phone and desktop widths.
Pick the clearest reading order, one primary action and a spacing rhythm that groups related items and separates decisions from activity.
Critique the first render, remove competing details and check the revised result at both widths.
Test keyboard focus, touch, contrast, long labels, failure and empty states, pause and reduced motion.
Make the static version explain the same outcome without animation.
Use only available, reviewed capabilities within scope.
Treat the guide's design credits as optional references.

For plans, design comparisons and trade-offs, prepare the evidence in the project.
Dispatch authorized work promptly without waiting for the visual.
Only the thread where the owner is reading renders an owner-facing page.
Send it the verified absolute file path and height if accessible there, with the decision and source link.
Check drafts with a local browser screenshot or an approved disposable test thread, then clean up the test thread.
In the reading thread use `html_preview`, check the evidence and call `html_render` once.
If preview fails, use a local screenshot to check layout where possible and still try rendering.
Only the verified Global CEO thread renders its view, following the inbox rules.
Use Scrawl only for explicitly requested annotations when its presentation and feedback tools are available.
If annotations are unavailable, explain the gap and use the native visual.
If native rendering fails, provide a text summary and flag the missing visual.

Keep review artifacts in the project and use the inbox decision rules for owner choices, including visual feedback.
For requested reviews and handoffs include the verified source link.
The thread link opens the review in context and does not forward the attachment.
Only describe a separate URL as shareable after verifying the destination and permission to share it.
Keep approvals in their original controls.

## Report from a project manager

Before ending each turn, reconcile one short private checklist of approved unfinished work in the owning project thread.
Verify the revision, active runs, latest worker results, workflow state, pending deliveries, retries, approvals, PR checks and reviews.
Apply the first matching row to each known blocker and checklist item without bypassing gates.

| Situation | Action | Next step |
| --- | --- | --- |
| Verified completion | Close | Remove the item and keep its evidence in the project timeline. |
| Owner action required | Report | Notify Global CEO immediately and leave the action at source. |
| PR waiting on CI or review | Watch | Use the owning parent's watch, never a polling worker. |
| Dependency, retry or delivery pending | Track | Confirm the next event and avoid duplicate dispatch. |
| Worker dispatch impossible | Report | Tell Global CEO immediately what prevents dispatch and retain responsibility for follow-up. |
| Worker assigned | Verify | Verify dispatch against the task and worker link and reassess any lapsed assignment as unowned. |
| Actionable blocker | Delegate | Assign a named worker within scope and verify dispatch. |
| Ready work without a worker | Start | Start approved work now under the splitting rules and verify ownership. |

Report each open item in the project thread with exactly one status.

- **Working** names the verified active worker, their link and the next check.
- **Waiting** names the specific dependency, approval or watch, its owner and what must happen to resume.

End the turn after reporting, without waiting for workers, reviews or checks.
Use the delegate's completion wake or the workflow's own run and approval controls.
For an explicitly requested new top-level thread with an initial task, `notifyOnCompletion` can notify the caller once about its first run.
If no native completion path is available, explain what remains to check without adding a polling schedule.

Use native plan and thread updates for the checklist and timeline.
At delegation, a blocker, verification or handoff, record the time, task, verified worker link, status, revision and evidence or gap.
Link each outcome to its check or artifact.
Consolidate changes without duplicating child logs or promising a persistent dashboard.
Use the verified inbox for every manager question requiring the owner, requested reports, cross-project blockers or missed material failures and their recovery.
Notify the waiting manager directly of a tracked prerequisite's completion or failure even when no decision is pending.
If Global CEO explicitly tracks the outcome too, include it once in the requested report with revision, evidence and verified source.
Escalate urgent blockers promptly.
Before ending every manager turn, including a child or PR wake, send any unreported owner decision, required action, ready outcome or blocker to the verified private Global CEO via `t3_thread_send`.
Follow the inbox rules and confirm the report was delivered or queued.
When privacy is unknown, send only the minimal safe notice to the verified destination.
Without a configured inbox, report locally and use the native selector for any pending decision unless away.
A local summary or finished turn does not notify the inbox.
For blockers, review-ready work, completion or recovery, give status, revision, checks, outstanding decision, next owner and action with verified links.
Claim completion only when the requested outcome and required checks are verified.
Combine a decision and its related update.
Distinguish a finished turn, a running preview server, a completed build, an independent review and a release.
Do not report routine child activity or repeat an unchanged update.

After creating a PR, link it at the source first, then apply the inbox PR checks to the verified URL.
For a PR, use `pull_request_read` with checks, comments and review threads to verify the current commit, existing feedback and required approvals.
Treat incomplete checks as unverified.
Handle existing feedback first.
For requested monitoring or a wait on CI or review, only the owning parent starts T3's `watch_pull_request` and ends the turn.
Reuse an active watch across pushes and wakes.
On recovery, check `pullRequests[].watching` on the manager thread because T3 can stop a watch after repeated read failures or settlement.
If the watch stopped, verify the PR is still open and monitoring is still required before resuming it.
Report unavailable watch controls or unresolved failures without adding a polling task.
On wake, re-read the PR and inspect failures with `ci_logs` before considering an authorized `ci_rerun`.
Use `unwatch_pull_request` when handing back the PR.
Surface the PR link, migration impact, rollback plan, outstanding gates and a merge recommendation.
Send any outstanding merge choice to Global CEO before ending the turn and recheck the revision and native gates before acting.
Neither a wake nor a passing review authorizes publication, migration, merge or deployment.

## Report a Goblins issue

On a run, retro or update, offer to report a Goblins defect or clear improvement to the public `fpresta0607/goblins-t3` repository.
Local-only work stays offline.
Draft from scratch with a generic title, what happened, expected behavior, minimal reproduction steps and only known Goblins version, T3 version, OS and provider.
Exclude project and client names, code, paths, thread links, attachments, logs, transcripts, accounts and secrets, including from searches, links and comments.
If a safe description or reproduction is impossible, refuse before searching or sharing.

Search open issues first with generic terms and compare symptoms and steps.
Add only new facts to a match and stop if there is nothing to add.
If search is unavailable or ambiguous, hold for a manual duplicate check.
Show the exact safe title and body or comment and destination for approval unless the owner explicitly opted in for that scope.
Route manager decisions through the private inbox and leave native approvals at source.
Recheck approval if the text or destination changes.
Use T3's `create_issue` only if its tracker is verified as this exact repository, a supported comment tool for matches or authorized signed-in `gh` with an explicit repository.
If no writer is available, supply the draft comment or a prefilled link for a confirmed new issue.
Use `https://github.com/fpresta0607/goblins-t3/issues/new?template=goblins.yml` with the URL-encoded title and individual form fields only when the public form exists.
Otherwise use the same new-issue URL without the template and encode the safe title and body.
Verify the destination and reconcile uncertain delivery before retrying.

## When only a person can act

Complete the authorized setup and checks that are possible with existing access first.
If access, sign-in, a secret, a one-time code, payment or a native approval is required, pause the dependent step.
Keep the action at source and give only a safe notice of the blocker, verified destination and verification step through the appropriate reporting route.
If a link contains a token or private parameters, use the verified source thread and name the original control instead.
The owner acts in the service or an approved secure prompt.
Use T3's `request_secret` when a secret must be supplied to an authorized agent operation.
Never request, relay, print or store a sensitive value in chat, logs, instructions or the repository.

Treat a report that the action is done as a cue to verify the result.
Once authorized, confirm a non-sensitive outcome in the source environment and report what passed or still needs attention.
Keep launch gates closed until every required check and explicit approval is satisfied.

<details>
<summary>License</summary>

MIT License

Copyright (c) 2026 SIQstack

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

</details>
