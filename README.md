# Goblins for T3 Code

Use one pinned **Global CEO** chat to see what needs your attention across projects.
Goblins checks open questions, groups duplicates, and brings you a recommendation with a link to the work.
When you answer, it verifies the source and returns just that decision to the project that asked.

**Goblins coordinates decisions and briefings.**
Project managers coordinate the work, and T3 Code runs the agents.
The [skill](goblins/SKILL.md) and [routing rule](goblins/routing.txt) work in T3's standard interface.

## What you can ask Global CEO

| Try this | What you get |
| --- | --- |
| “What needs my decision?” | Open questions by project, why waiting matters, a recommendation, and a source link. |
| “What changed since yesterday?” | A read-only briefing across accessible projects and subagents, with blockers, up to three priorities, and gaps in coverage. |
| “Give me a daily briefing here at 8 AM Eastern.” | The agent checks for an existing schedule, sets up a T3 task in this chat, and verifies the next run. |

**For mockups, plans, architecture decisions, and pull requests**, ask the project agent to include a private review link and the specific choice it needs.
Goblins runs when participating agents work or a scheduled briefing starts.
It cannot monitor idle threads or collect every finished artifact automatically.

## Set it up

Your agents need access to T3's thread tools.
Install both files for each participating provider, including the one running Global CEO.

| Provider | Installed skill folder | User instructions |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/goblins/` | [`~/.codex/AGENTS.md`](https://developers.openai.com/codex/guides/agents-md/) |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/goblins/` | [`~/.claude/CLAUDE.md`](https://code.claude.com/docs/en/memory) |

1. Inspect and copy the [`goblins` folder](goblins) to the location above.
2. Append [`routing.txt`](goblins/routing.txt) to the provider's user instructions once, preserving existing rules.
3. Under **No project**, create or reuse one private, top-level thread named exactly **Global CEO** and pin it.
4. Start a fresh turn there and ask **“Use Goblins to show me what needs my attention across projects.”**

### Test without changing files

1. In a project, ask **“Use Goblins to ask Global CEO whether the sample catalog should use a list or a grid, without editing files.”**
2. In Global CEO, check the project and source link, then reply **“Grid for this sample only.”**
3. Open the source thread and verify that it received your answer.
   Delivery confirms the handoff, and the project verifies the work separately.

If nothing arrives, check that the project loaded the skill and rule, can message threads, and can find exactly one active pinned Global CEO in this environment.
Agents should report routing failures in the originating thread.

## How parallel work fits together

Suppose one agent is building a catalog and another is working on checkout.
While the catalog agent waits for your layout decision in Global CEO, the checkout agent can keep working.

- **Project manager.** Choose a project thread to divide work, track dependencies, and verify results.
  Ask for an independent review against the latest commit when needed.
- **Subagents and swarms.** A swarm is a group of agents working in parallel.
  A provider can start its own subagents, or T3 can delegate to a child thread with a specific model or provider.
  Open **Agents** in the parent thread to [follow their work](https://t3.codes/docs/subagents).
  Installing Goblins starts no workers.
- **Workflows.** A [T3 workflow](https://t3.codes/docs/workflows) can define build, review, retry, and approval steps with its own model and workspace choices.
  Inspect those steps in the workflow run, since they can be hidden from the project sidebar.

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

Check [Usage → Limits](https://t3.codes/docs/usage) or enter `/usage-limits` where supported.
You can [switch providers in T3](https://t3.codes/docs/portable-handoffs) or choose a different model for a new child.
T3 [does not rotate accounts automatically](https://t3.codes/docs/faq).
If a reviewer runs out of capacity, the review stays open until an authorized reviewer completes it.

## Privacy and approvals

Global CEO can relay your exact answer to an ordinary open question.
Permissions, sign-ins, and workflow approvals stay in their original controls.
Keep private project details in the source thread and share only a short summary and verified link.

To uninstall, remove the routing paragraph and skill folder from each provider and disable any briefing you scheduled.

[MIT license](LICENSE)
