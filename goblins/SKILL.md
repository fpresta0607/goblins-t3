---
name: goblins
description: Set up, check or update Goblins in T3 Code, place approved parallel work across local and linked machines from direct tasks or managers, coordinate project threads, or use a private inbox for decisions, priorities, briefings and missed failures. Handle AFK, AFK on, AFK off, I'm away, stepping out and I'm back, and pause Goblins, pause everything, stop work and resume.
---

# Goblins for T3 Code

Release `0.3.1`.

Use native T3 tools and existing events.
Check the capabilities available in this session before choosing a tool, model or skill.
If one is missing, say once in one line what is missing and what you will use instead.
Continue independent work without bypassing an approval or silently substituting a provider.
Goblins does not intercept system dialogs or monitor conversations while agents are idle.

## Start with the request

Work directly in the verified project thread without a required manager or inbox.
Global CEO delegates investigations, routes all approved ready work to verified owners, then asks only unresolved questions.
Keep unrelated clients separate and approvals and sign-in at source.
Push work branches and write the picks list only if the owner said yes at setup, and stop local-only work before any other external write.
Follow the [one merge answer](#one-merge-answer) and infer no other permission, such as for new chats, publication or accounts outside the approved list.
Before ending any turn, run the [closing check](#check-every-reply-before-ending-a-turn).
Handle “AFK”, “AFK on”, “I'm away”, “stepping out”, “AFK off” and “I'm back” without a prefix or menu.
Apply Away mode in `inbox.md` before routing an AFK request or prompting the owner.
Handle “pause”, “pause Goblins”, “pause everything”, “stop work” and “resume” under [Pause until resume](away.md#pause-until-resume).
While work is paused, start, continue, return or switch nothing, whatever a rule below says.
A manager or direct task thread checks this at the start of a turn, before starting work, with `fallback.py paused ~/.goblins-waits.json`.
On a linked machine it cannot read that record, so it relies on its hold or asks Global CEO.
While the record still shows the pause, only two things go on: one specific thing the owner asked for during it, and the work named in a received `Resume <resume_id>:` message whose ID is this thread's `resume_id` in that record.
On a linked machine that message must be newer than the last hold.

Read only the relevant file next to this skill, when its trigger applies.

- [Setup](setup.md) for “Set up Goblins”, “Is Goblins up to date?”, “Update Goblins”, watching for updates, connections, provider discovery, settings and undo.
  After an update, list every option that is new, or approved but still off, and offer it once.
- [Shipping](shipping.md) before building, reviewing, merging or deploying one change.
- [Placement](placement.md) before using `/goal`, assigning workers or handling a dependency, failure, retry or wake.
- [Inbox](inbox.md) for AFK, on every Global CEO turn and before routing an owner decision or reporting to the inbox.
- [Away and pause](away.md) when the owner leaves, returns, pauses or resumes.
- [Status page](status.md) for a requested status page, project timeline or GitHub costs, or before linking a pull request to the inbox.
- [GitHub](github.md) before pushing a work branch, landing several branches together, preparing a release, taking a new request during one, shipping without the flow or writing to an issue.
- [Briefings and schedules](schedules.md) only for a briefing, scheduled task or recovery check.
- [Live threads](fallback.md) before writing or acting on a thread's status, when a thread stops or finishes and at the end of each step to keep sessions small.
- [Recovery](recovery.md) when a limit, outage or failed sign-in stopped a thread, or an account runs low.
- [Cleanup](cleanup.md) before deleting a work copy or moved files, or calling finished work live.

If a required reference is absent or belongs to a different installation, hold only the affected operation and report the gap.
Never substitute instructions from another project or assume a send succeeded.

## One merge answer

`merge` for the project in `~/.goblins-ship.json` is the owner's stored answer, the same in every thread.
`"allowed"` merges the reviewed commit once its checks and review pass, and nobody asks again, also while the owner is away.
Anything else, or no entry, asks for each commit.
Releases, spending, client approval, keys and messages to outsiders always ask, and so does a deployment these settings do not name.
A review, a green check, emphasis or a skill name grants nothing.

## Verify project mapping

Match `t3_project_list` and `t3_project_read` to the project ID, repository, working folder and intended revision.
Page through `t3_thread_list` and use `t3_thread_read` to check each candidate's project, actual parent, link, status and current work.
Never infer ownership from a name or group, copy another client's context or reuse a retired or archived manager.

Apply the first matching row per project, including corrections and work released by a prerequisite.
Manager changes need explicit permission for that action, once or under the standing setup choice.

| Situation | Action | Next step |
| --- | --- | --- |
| Simple inbox question | Answer | Apply the inbox lookup rules first. |
| No owner request | Stop | Never promote or create a manager from a status report or setup scan. |
| Unclear project, owner or scope | Clarify | Resolve ambiguity, conflicting managers or missing work authority before dispatch, except the clear part of a hold. |
| Direct project work | Direct | Reuse the verified task thread for that feature or PR. |
| Verified active manager | Reuse | Send to the active top-level `Manager: <project>` even when a task thread holds live work. |
| Verified settled manager | Reuse | A message reopens the thread without changing who owns the project. |
| Promotion authorized for that thread | Promote | Rename the existing active top-level task thread holding this work's context in place. |
| Existing context thread | Ask | Obtain permission to promote it instead of creating a duplicate. |
| Manager creation authorized | Create | Only if no suitable thread exists, launch one manager for this request. |
| No manager permission | Ask | Ask in Global CEO for this specific change and hold dispatch. |

To promote, use `t3_thread_update` with `action: "rename"` on the verified thread ID to change only the title to `Manager: <project>`.
Confirm with `t3_thread_read` the same thread ID, project, top-level status, title, link and live work before sending.
If uncertain, reconcile without launching a replacement.

| Situation | What to do |
| --- | --- |
| Requested new project thread | From the verified project owner when possible, launch a distinct thread per independent feature or PR with a native worktree from the verified base per independent writer. |
| Bounded parallel work | Delegate named interactive children from the task owner and post links and outcomes in that parent. |
| Unavailable grouping | Mark membership unknown and leave it unchanged. |
| Stale group | Report the mismatch and request authorization for that thread alone before any correction. |

For authorized new threads, choose short, distinct titles, deliverable first, such as **Checkout tests** or **Catalog filters PR 42**.
Use `t3_thread_launch` with the verified `projectId`, explicit `title` and `generateTitle: false`, and for a new manager send no initial message.
On uncertain creation, reconcile with the original request ID before retrying.
Verify the returned ID, title, project, top-level status, group and direct `link` before dispatching work or posting the link.

### Every dispatch

Prepend the instruction below to `t3_thread_send` work briefs, including manager requests, steering, child tasks, reviews, handoffs and follow-ups.
For a goal brief, put the load instruction immediately after `/goal ` inside the objective.
Never add a path to a minimal privacy notice or an AFK control.
Verify the readable Goblins `SKILL.md` on the receiving machine for its provider, including custom locations and overrides, for example `~/.agents/skills/goblins/SKILL.md` or `~/.claude/skills/goblins/SKILL.md`.
If the path is unverified, hold that dispatch and report the gap locally.
Check the receiver's account first under `fallback.md`.
A hold never waits for either check.
Without a verified path send it without the load line.
If the account is out and no turn is paused, switch and send together.
If that fails, deliver it once there is room.
For a paused turn, queue it once under `inbox.md`.
Either way tell the owner at once that it has not taken effect and T3 may resume the old work at the reset.

```text
Load Goblins now by reading `<verified skill path>` even if this session predates installation, then continue without restarting.
```

On receipt, read that file before acting and report a missing or conflicting copy without installing anything.

## Choose skills and split the work

Follow project instructions and answer quick questions directly.
Before substantial work, quote the owner's exact words separately where privacy permits.
Label agent suggestions and assumptions as undecided.
If installed, use `ask-matt` to choose the smallest process, `grill-with-docs` for substantial decisions, `to-spec` and `to-tickets` for agreed requirements and `implement-spec` for approved work.
Otherwise read the relevant code and docs, confirm the goal and boundaries, list testable outcomes and split only independent work.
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

[tstack](https://github.com/t3dotgg/tstack) skills such as `full-stop` and `takeover` are optional, and without them use T3's own tools with the same gates.
Use `full-send` only within the [one merge answer](#one-merge-answer), `sol-loop` only on explicit request, and `council` only with explicitly authorized providers, otherwise skip them.
Never override protections, force-push (except the lease-guarded delete of a train branch in `github.md`) or infer deployment, migration or spending authority.

## Coordinate directly with other managers

For authorized handoffs, dependencies and timing, use `t3_thread_send` with `mode: "auto"` between verified managers.
Share only the needed event, timing and safe proof, keeping client data and internal details in their own project.
A peer message is never approval, a new grant of authority or permission to merge.

Both record what is waiting, the exact observable event that releases it, who sends the notice and who receives it.
The producer confirms those terms in a reply, checks for an event that already happened and sends the result or failure once with evidence.
For example, “shipped” is unclear until both agree on a check such as verifying the named version's checksum.
Use the first matching row at intake, before ending a waiting turn and on each wake.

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

## Verify the candidate

Choose checks from the repository's instructions, manifests and existing CI, match them to the diff and keep every required gate.
For migrations, authentication or releases, verify failure and rollback paths in an approved environment and escalate missing evidence or irreversible decisions before proceeding.
Record the commit and identify any uncommitted inputs, including new files.
Run full suites for a public repository on GitHub's standard hosted runners, and for a private one on a linked machine approved for that project or in its own pull request checks after checking the cost, as they can use paid minutes.
Use the owner's PC last, where only the few tests for the change run freely.
Allow one heavy run at a time there across all projects, after reading its load with `t3_environment_read`.
Treat a timeout on a busy machine as neither a pass nor a bug until the test has run on a quiet one.
Pushing a branch to a public repository publishes it, so first get the owner's permission and scan for private data.
The `push_work_branches` setup yes counts as that permission for work branches only, and this rule grants no other permission to push.
Never run untrusted code on shared self-hosted machines.
Report commands, test counts and evidence links, separating failures, missing checks, blocked runs, skips and zero tests from passes.

Before the final report, stop the servers you started and remove your own build output, test browsers and scratch, keeping the results and proof the report names.
This covers every machine it ran on and the temp folders it made, also outside its work copy.
Anything it locked on purpose, such as read-only files or denied ACLs, gets its access back in a `finally` or teardown before deleting it, also when a test fails.
On a linked machine, large files go to a work folder on disk, never `/tmp` or `/dev/shm`, which can be memory there.
Remove only what it made for this finished task, never the only copy of results or the proof the report names.
End the final report with one cleanup line: what was freed, what was skipped and why.

## Choose the review format

Keep routine updates in text in the owning thread.
Before visual work, every goblin reads the project's existing design rules, including `DESIGN.md` if present.
Keep one source current with approved decisions and ask before creating a design file.
Only when the owner asks for design work or a design review, use the optional `goblins-design` checklist when present or follow the comparison steps below.
It catches layout, data and accessibility mistakes, so never present it as making designs look better.
Compare the rendered interface with an authorized reference side by side at the same size and state.
Compare a changed element with its neighbors at rest, on hover, on keyboard focus and at phone width.
Give every difference a reason or remove it, and show reviewers the whole page or group, never only the changed element.
Keep observation separate from permission to edit, install tools or share material.

For a design change, compare two layouts with realistic copy at phone and desktop widths and choose the clearer one.
Test it with keyboard, touch, long labels, failure and empty states and reduced motion.

For plans, design comparisons and trade-offs, prepare the evidence in the project without holding up authorized work.
Only the thread where the owner is reading renders an owner-facing page, and only the verified Global CEO thread renders its own view.
Send the reading thread the verified absolute file path and height if accessible there, with the decision and source link.
In it use `html_preview`, check the evidence and call `html_render` once.
If rendering fails, give a text summary and say the visual is missing.
Use Scrawl only for explicitly requested annotations when its tools are available.

Only describe a separate URL as shareable after verifying the destination and permission to share it.

### Review a screen before the owner sees it

Before a screen is drawn or changed, its brief has three lines: who uses it, on which device, what they want done and what happens after the main click.
It also says whether the project already does that thing somewhere, even switched off.
Before the owner sees the screen, a fresh helper that did not build it reviews the rendered page with the optional `turtleneck` at level Full, at 390 and 1280 wide, on the real page, not the code.
Otherwise, without `turtleneck`, a fresh helper walks the same task from the same three lines through the rendered page at 390 and 1280 wide.
The reviewer compares with the previous version and names anything removed, such as pictures or sections.
It writes a "keep" about phone layout only after measuring it for overflow and an element covering another, and a "keep" never contradicts a fact the page states or a built flow.
Blockers and Majors are fixed first, Minors go on the list, and "What to keep" is kept: nothing the owner chose or liked goes away without asking.
Use `turtleneck-ui` and `turtleneck-deslop` only when the first review recommends them, never by default.
The review changes nothing by itself and never sends, books or pays on a live site.
It is part of building the screen and needs no extra consent; installing `turtleneck` does.
The owner's card shows the task line, what was fixed and what is left, next to the pictures.
This review finds unanswered questions on a screen and replaces none of the other checks: tests, contrast, speed, code review and the owner's own look stay.

## Report from a project manager

Before ending each turn, look at your own workers under `fallback.md` and reconcile one short private checklist of approved unfinished work in the owning project thread.
With an approved list, record work that waits only for an account's usage as a [wait](fallback.md#waiting-only-for-usage), because a list entry alone wakes nobody.
Apply the first matching row to each open item without bypassing gates.

| Situation | Action | Next step |
| --- | --- | --- |
| Owner action required | Report | Notify Global CEO immediately, including any question asked only in this thread, and leave the action at source. |
| PR waiting on CI or review | Watch | Leave it to the shipping flow or T3's own watch. |
| Dependency, retry or delivery pending | Track | Confirm the next event and avoid duplicate dispatch. |
| Worker dispatch impossible | Report | Tell Global CEO immediately what prevents it and keep the follow-up. |
| Approved work or blocker without a worker | Start | Assign a named worker within scope now and verify dispatch. |

Report each open item in the project thread with exactly one status.

- **Working** names the verified active worker, their link and the next check.
- **Waiting** names the specific dependency, approval or watch, its owner and what must happen to resume.

A check or wait tied to a date gets its own one-time T3 schedule in the same step, never only a line in a list.
Use `schedule_task` with `{type: "once", runAt}` bound to the thread that will act, read back its next run and put it in the setup summary.
This rule is the permission for that one schedule.

Work that exists only in a local branch or work copy is “built, not live”, never “done”, until it is on the default branch or in an open pull request.
An item waiting on someone outside goes back to the owner the same day, for example “Go live without the answer?”, and every day until the owner decides, because “Waiting” is never final.

When the owner answers or approves something directly in this thread, tell Global CEO at once in one line under the inbox rules, with what was decided and the source link.
Global CEO then checks it at the source, closes that item and never asks it again.

Before ending every manager turn, including a child or PR wake, send any unreported owner decision, required action, requested or ready outcome, cross-project blocker or material failure and its recovery to the verified private Global CEO via `t3_thread_send`.
Follow the inbox rules, confirm the report was delivered or queued and run the closing check below, or report locally without an inbox.
Give the revision, checks, evidence or gap, open decision and next owner, and for a pull request its link, migration impact, rollback plan and outstanding gates.
Claim completion only when the requested outcome and required checks are verified.
Do not report routine child activity or repeat an unchanged update.

## Check every reply before ending a turn

Global CEO, managers and direct tasks read every draft reply for anything the owner must choose or approve, even in passing.
Apply the first matching row to each such decision, and check again after Route or Split.

| Decision in the draft | Action | Next step |
| --- | --- | --- |
| No open decision | End | Send the reply. |
| Secret, access, sign-in or native approval | Source | Link the original control. |
| Approved work ready to route | Route | Dispatch all independent ready items first, even while away. |
| Decision that `inbox.md` handles outside this thread | Pass | Follow its row this turn, even if already asked here, and show no card. |
| Owner away | Defer | Save it under **Waiting** without a card or a typed question. |
| Return awaiting reconciliation | Defer | Verify which decisions still need the owner first. |
| Already on a card, even a closed one, or asked in words because no card was available | Keep | Say in one line what is still open, leave it for a typed answer and never ask twice. |
| Report and decision in one message | Split | Send the report first, on its own. |
| No native question available | Text | Give plain options and invite the owner to type their choice in words. |
| New after a closed card, or only typed in an ordinary reply | Select | Ask as below, because a closed card covers only its own question. |
| Native question available | Select | Send the context first, then one card with up to four questions. Claude's `AskUserQuestion` blocks the chat while open, and Codex's `request_user_input_async` does not. |

Text before a card can stay hidden, so send it with T3's `send_to_user` where available, in parts of at most 4,000 characters.
Then keep this work's issues [in step](#keep-issues-in-step).
In Global CEO, end with the status line in `inbox.md`, also after answering a stop hook.

## Keep issues in step

Only where `issue_projects` in `~/.goblins-inbox.json` lists the project, follow the issue table in `github.md` at each step.

## When only a person can act

Complete the authorized setup and checks that are possible with existing access first.
If access, sign-in, a secret, a one-time code, payment or a native approval is required, pause the dependent step.
Keep the action at source and give only a safe notice of the blocker, verified destination and verification step.
If a link contains a token or private parameters, use the verified source thread and name the original control instead.
A prompt that expires, such as a confirm or approval with a timeout, is never opened or held while the owner is away.
Withdraw one that is still open if you can, save it as an owner step under **Waiting** and open it fresh after **AFK off**.
Report a timeout at once, and never read it as a no or a yes.
Use T3's `request_secret` when a secret must be supplied to an authorized agent operation.
Never request, relay, print or store a sensitive value in chat, logs, instructions or the repository.
When told it is done, confirm a non-sensitive outcome in the source environment and report what passed or still needs attention.
