# Goblins for T3 Code

Use one pinned **Global CEO** chat to see what needs your attention across projects.
Goblins collects decisions, blockers and completed work from participating project managers.
It groups duplicates and brings you a recommendation with a link to the work.
When you answer, it verifies the source and returns just that decision to the project that asked.

**Goblins coordinates updates, decisions and briefings.**
Project managers coordinate the work, and T3 Code runs the agents.
The [skill](goblins/SKILL.md) and [routing rule](goblins/routing.txt) work in T3's standard interface.

## What you can ask Global CEO

| Try this | What you get |
| --- | --- |
| “What needs my decision?” | Open questions by project, why waiting matters, a recommendation, and a source link. |
| “What changed since yesterday?” | A read-only briefing across accessible projects and subagents, with blockers, up to three priorities, and gaps in coverage. |
| “What stopped while I was away?” | Failed managers, paused workflow steps and missed completions, checked against current activity. |
| “Check for missed updates every 15 minutes and only report changes.” | A separate read-only T3 schedule in this chat. Each check uses a run, even if there is nothing to report. |
| “Give me a daily briefing here at 8 AM Eastern.” | The agent checks for an existing schedule, sets up a T3 task in this chat, and verifies the next run. |

**Managers report material changes.**
When a plan, mockup or pull request is ready for review, the manager sends a private link and the next action.
Architecture decisions include a recommendation.
For example, a manager can report “Catalog build passed. Independent review is paused. The reviewer needs to sign in.”
If the manager itself stops, the next briefing or scheduled check can catch the missed update.
The skill has no background process of its own.

## Set it up

Your agents need access to T3's thread tools.
Install both files for each participating provider, including the one running Global CEO.

| Provider | Installed skill folder | User instructions |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/goblins/` | [`~/.codex/AGENTS.md`](https://developers.openai.com/codex/guides/agents-md/) |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/goblins/` | [`~/.claude/CLAUDE.md`](https://code.claude.com/docs/en/memory) |

1. Inspect and copy the [`goblins` folder](goblins) to the location above.
2. Add [`routing.txt`](goblins/routing.txt) to the provider's user instructions once.
   On upgrade, replace the previous Goblins paragraph and keep the other rules.
3. Under **No project**, create or reuse one private, top-level thread named exactly **Global CEO** and pin it.
4. Start a fresh turn there and ask **“Use Goblins to check my T3 settings for parallel work. Show what matches, what you recommend and what you couldn't verify.”**
5. Ask **“What needs my attention across projects?”**

### Optional settings for parallel work

The setup check is read-only.
Anyone can adopt these preferences selectively.
Ask for the changes you want, then have the agent verify what took effect.

| Goal | Settings to check |
| --- | --- |
| See active work | Use the standard sidebar with **Working section** enabled. The Labs option **Boring sidebar (group by project)** hides that section. |
| Keep messages moving | Check **Chat → Follow-up behavior** for your own messages. Goblins uses T3's automatic delivery for manager reports. Scheduled runs can still wait for a busy chat. |
| Follow a thread | Show **Lineage**, **Agent tasks**, **Usage limits** and **Context window** in thread details. Enable proactive panels if you want them to open automatically. |
| Keep changes separate | Consider starting new project threads in worktrees from the remote base. Select the correct local base for dependent work. Specify isolation separately for delegated writers. |
| Review changes | Open PRs in T3 and follow repository templates. Check the current commit, CI results and independent review separately. A review guide alone provides no approval. |
| Handle interruptions | Check the default and fallback models, resume after usage limits, and any workflow step that pins its reviewer. |

Check [project overrides](https://t3.codes/docs/project-settings) and preferences on each device.
Keep accounts, model selections and project exceptions local.
Installing the skill alone changes no T3 settings and starts no schedules.

### Test without changing files

1. In a project, ask **“Use Goblins to ask Global CEO whether the sample catalog should use a list or a grid, without editing files.”**
2. In Global CEO, check the project and source link, then reply **“Grid for this sample only.”**
3. Open the source thread and verify that it received your answer.
   Delivery confirms the handoff, and the project verifies the work separately.

If nothing arrives, check that the project loaded the skill and rule, can message threads, and can find exactly one active pinned Global CEO in this environment.
Agents should report routing failures in the originating thread.

## Choose a skill for the job

During setup, ask **“Which planning and review skills do I already have, and which T3 settings would help me manage parallel work?”**
Goblins can use [Matt Pocock's skills](https://github.com/mattpocock/skills) when installed.
It follows local project rules and uses the relevant steps for the job.

| Need | Skill to use when available |
| --- | --- |
| Choose a process or resolve a design question | `ask-matt` or `grill-with-docs` |
| Define an agreed outcome or split independent tasks | `to-spec` or `to-tickets` |
| Implement an approved plan or check review evidence | `implement-spec` or `pr` |
| Transfer context or capture a lesson | `handoff` or `retro` |

## How parallel work fits together

Suppose one agent is building a catalog and another is working on checkout.
While the catalog agent waits for your layout decision in Global CEO, the checkout agent can keep working.
Ask the manager **“Split catalog and checkout into independent T3 workers in separate worktrees. Link both here. Review the combined result against the latest commit.”**
The manager checks for existing work, names the files and checks each worker owns, and waits for dependencies before integration.

- **Project manager.** Choose a project thread to divide work, track dependencies, and verify results.
  Ask for an independent review against the latest commit when needed.
- **Subagents and swarms.** A swarm is a group of agents working in parallel.
  A provider can start its own subagents, or T3 can delegate to a child thread with a specific model or provider.
  Open **Agents** in the parent thread to [follow their work](https://t3.codes/docs/subagents).
  Provider-native workers have read-only timelines in T3.
  T3-delegated workers have their own composer and can run in separate worktrees.
  Keep worker links and progress in the project manager chat.
  Send time-sensitive decisions to Global CEO immediately and combine related results in one update.
  Installing Goblins starts no workers.
- **Workflows.** A [T3 workflow](https://t3.codes/docs/workflows) can define build, review, retry, and approval steps with its own model and workspace choices.
  On desktop or web, choose **Open workflows** in the command palette, then **All runs**, the run and its agent step.
  A paused step can be hidden from the sidebar and absent from the manager's Agents panel.
  **Needs you** lists open questions, so an empty list can coexist with a failed review.

### When two agents edit the same repository

T3's [`delegate_task` settings](https://github.com/pingdotgg/t3code/blob/v0.1.16/packages/contracts/src/orchestratorMcp.ts#L200-L204) default to a shared checkout.
Ask the project manager to use `isolation: "worktree"` for each independent writer.
Each [Git worktree](https://git-scm.com/docs/git-worktree) starts from the parent's commit and excludes uncommitted edits.

Worktrees separate working files.
They do not isolate databases or automatically merge changes.
If checkout needs a catalog change, verify that its starting commit contains that change first.

## Does Goblins switch models when usage runs low?

**No.**
Goblins leaves the project manager, harness, model, and account in place.
A harness such as Codex or Claude Code runs the agent using the selected model.

- **Low or exhausted usage.** Check [Usage → Limits](https://t3.codes/docs/usage).
  T3 can use a configured [fallback model](https://github.com/pingdotgg/t3code/blob/v0.1.16/packages/shared/src/usageLimits.ts#L81-L118) for an eligible new thread when the default provider reports an exhausted limit.
  Explicit model choices, including [pinned workflow steps](https://github.com/pingdotgg/t3code/blob/v0.1.16/apps/server/src/workflows/WorkflowAgentThreads.ts#L214-L236), bypass that selection.
  Resume after usage limits can retry eligible threads after reset.
- **Provider failure.** Check the error and any retry already in progress.
  A network failure, sign-in problem or billing issue needs separate handling.
  You can [switch providers in T3](https://t3.codes/docs/portable-handoffs) where supported.
- **Blocked review.** A manager can use an authorized, independent backup reviewer if the workflow supports it.
  The replacement reviews the same revision with the same checks and approval gates.
  A reviewer who finds a defect has completed a review and cannot be replaced just to obtain a pass.
  A scheduled status check only reports what it finds.

## Privacy and approvals

Global CEO can relay your exact answer to an ordinary open question.
Permissions, sign-ins, and workflow approvals stay in their original controls.
Keep private project details in the source thread and share only a short summary and verified link.

**When you need to act**, the manager reports what is blocked, where to act and how it will verify the result.
For example, Global CEO might ask you to finish sender verification in the email provider.
Enter credentials and one-time codes only in the service or a secure prompt.
The agent checks the result using authorized access and reports what remains before launch.
Saying “done” does not authorize a release.

To uninstall, remove the routing paragraph and skill folder from each provider and disable any Goblins schedules you created.

[MIT license](LICENSE)
