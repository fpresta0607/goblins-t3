# Goblins setup and release guide

**Talk to one agent. Ship with the team.**

Ask what’s done, what’s blocked and which decisions need you without reading every T3 thread.
Goblins is a [skill](goblins/SKILL.md) for T3 Code.
Work in a [project thread](https://t3.codes/docs/thread-sidebar) as usual.
For a view across projects, you can use one private chat called **Global CEO**.
Keep client details in their project.
With a verified private inbox, managers send every decision you need to make there, including routine questions.

## Install or update

The [one-line commands](README.md#install) download the 0.2.3 scripts from the GitHub release.
Use an interactive terminal so you can answer the prompts.
If a download is interrupted, stop and use a fresh, complete copy.
The scripts check the ZIP checksum and file list before starting the installer.

Use the verified **0.2.3** release folder and Python 3.10 or newer.
[Check the ZIP and review the installer](#preview-and-activate), then open a terminal in the extracted folder.
On Linux and macOS, use `python3` if `python` is unavailable.

Install adds Goblins, 44 companion skills, an icon and a status template.
Use the same command for setup and later updates.

```sh
python -B install.py install
```

On first use, check the detected providers and choose whether to include routing.
Choose `yes` for skills only or `routing` to also add the rule for the named providers.
Cancel at this first prompt to leave everything unchanged.
The installer writes and verifies the skills and their private receipt before it checks any user instructions.
Skills only skips those checks entirely, including on repeat installs and updates.
Updates reuse recorded choices and keep custom instructions and skills.
The older `python -B install.py update` command still works.
See [Update and roll back](#update-and-roll-back) for manual or previous releases.

In a private T3 thread, say

```text
Set up Goblins
```

No prefix is required.
If discovery is unavailable, ask the agent to read the installed `goblins/SKILL.md` directly.
Restart an idle session only if needed.

Setup previews your private inbox, managers, named workers and briefings, then applies only what you approve.
Review the plan and approve only the options you want.
For everyday work, try **“What’s blocking this project? Show me the threads that need a decision.”**

## What setup can do

Ask once per machine in a private T3 thread.
Goblins starts read-only and groups changes into one preview with separate choices.
It checks what worked, keeps matching items and gives you the remaining clicks.
Unsupported features are skipped and reported so independent steps can continue.

| Where it happens | What you get |
| --- | --- |
| Install | Skill files, [icon](goblins/icon.png) and [status template](goblins/status.html) for selected agents, plus the [routing rule](goblins/routing.txt) only by consent. |
| Guided setup | Reuse or approve a pinned private inbox, manager mappings, standing permissions, goblin names, status snapshots and away behavior. |
| Guided setup with T3 tools | Approve separate briefing and monitor threads that report to the inbox, a supported thread group or a private local project with the icon. |
| You click in T3 | Confirm guest sharing is off, check thread visibility and auto-settle, and choose device preferences, Labs, alerts, project moves or a manual icon where needed. |
| Personal, never shipped | Actual providers, model choices, credentials, accounts, projects, schedules, linked machines, permissions and private reports. |

Say **“Undo my Goblins setup”** to preview reversing only recorded changes that still match.
This leaves conversations and previous settings intact and offers to pause newly added schedules separately.
Remove installed files separately using [the removal steps](#remove-from-this-machine).

## Release notes

**0.2.3** · Install and update with one command

- Review fresh installation and routing together.
- Keep edited rules, shared instruction links and custom companions on updates.
- Use the question control available in the current session and show the Global CEO view in the private inbox.

**0.2.2** · Global CEO on request

- Ask **“Show Global CEO”** in your private inbox for one timestamped view of next actions, managers, diagnostics and open pull requests.
  Request a fresh view when needed.
- Short lookups can use an approved read-only helper while the inbox stays available.
- If daily GitHub usage differs from its monthly summary, the optional cost view preserves the verified monthly net and explains the discrepancy.
  Costs stay off by default.
- There is no automatic refresh or completion hook.
  Hosted macOS checks exercise the files only.
  T3 on a physical Mac remains unverified.

**0.2.1** · Optional private usage summary

- Compare net GitHub usage across two months in a [private snapshot](#private-github-usage).
  Ask once or opt into an existing briefing.
  Costs are off by default.
- The tests use synthetic data.
  Access to a live billing account, the Stop reminder and T3 on a physical Mac remain unverified.
  No hook ships with this release.

**0.2.0** · Manager handoffs and smaller skill files

- Managers agree on what will unblock a handoff and who will send the result.
  They report unclear or unconfirmed waits and continue independent work.
  During a release, new ideas wait for the next version unless the owner explicitly adds them.
- The entry skill loads [setup](goblins/setup.md), [placement](goblins/placement.md), [inbox procedures](goblins/inbox.md) and [schedules](goblins/schedules.md) only when needed.
  Shayan Rais’s [Claude Code Best Practice](https://github.com/shanraisshan/claude-code-best-practice/blob/9d8d16f92459397eede125699e3bf15c2a889055/README.md#L288-L292) inspired this organization ([MIT](https://github.com/shanraisshan/claude-code-best-practice/blob/9d8d16f92459397eede125699e3bf15c2a889055/LICENSE)).
- For each project, check only required connections using authorized read-only metadata.
  Remember an explicit **Not needed** choice privately for that project and revisit it only at the owner's request.
  Use T3 Settings > Tools and native sign-in for fixes, with no automatic permission changes.
- Inbox PR links are optional and require verified privacy and protection against automatic settlement.
  For a **No project** icon, setup explains the shared Settings picker and the private project alternative.

**Still unverified**

- The completion reminder stays off and ships in neither the ZIP nor the installer.
  Both providers need proof that a report was due from this manager and that no send was attempted.
  A pending line alone can survive a successful or queued send.
- **Claude Code** needs a live check that the same session and [prompt ID](https://code.claude.com/docs/en/hooks#common-input-fields) connect the manager's tool results to Stop across wakes and continuations.
- **Codex** needs a live check that [turn IDs and tool results](https://learn.chatgpt.com/docs/hooks) identify the manager's own sends even when workers share its session.
- File tests do not establish live skill discovery, cross-project delivery, PR panel behavior or project sign-in.
  GitHub-hosted macOS runners tested the installer with both agent folders.
  T3 on a real Mac remains untested.

**0.1.0** · Talk to one agent. Ship with the team.

- Manage the 45-skill bundle with one install or update command and a preview before writes.
- Send work from Global CEO to the right project manager and bring decisions back with selectable answers.
- Run an approved worker check separately from preparing the target project.
- Offer a privacy review before reporting Goblins issues.

The [public core at ce0580ef601e](https://github.com/fpresta0607/goblins-t3/tree/ce0580ef601ef1a072e61f3aee6100f66356cda0) contains only the Goblins folder, README and license.
The [skills CLI](https://github.com/vercel-labs/skills) can discover that skill for coding agents.
It does not provide this release’s installer, companions, managed updates or routing consent.
Use a verified complete ZIP for these commands.

## Start in one T3 thread

Prefer to have the agent guide installation?
Give it the verified release folder and this request in a T3 thread.

```text
Set up Goblins for the installed providers I select in T3.
Fetch https://github.com/fpresta0607/goblins-t3 at a verified revision. Show the commit and inspect the README, installer, skill files and licenses before running anything.
If the installer or bundle is missing (ce0580ef601e is core only), stop and offer a verified local release or an explicit core-only manual install. Never claim the full bundle was installed from core.
For a complete release, verify the checksum if packaged, preview install.py with --bundle all for the selected providers and show conflicts. Preserve overrides. Ask before applying and separately for routing.
Verify installed files and repeat the preview. After restarting idle agent sessions, check discovery and run $goblins set up as a read-only check. Report missing steps. Leave chats, settings, permissions and schedules alone.
```

The prompt requests all 45 skills and separate routing consent.
It cannot install skills, send messages or approve anything.

In the project, ask **“Which machines can take this project's next independent task, and what evidence is missing?”** for a read-only placement preview.

An existing thread can read the verified skill file immediately, even if the session predates installation.
Dispatched work needs no restart.
The optional [routing rule](goblins/routing.txt) helps participating agents find Goblins across chats.
If a thread does not load the skill, ask it to read the verified installed entry file.
Installation alone cannot force discovery or move active work.
See [Set it up](#set-it-up) for exact commands and manual alternatives.

Your work stays in the project.
Use Global CEO for a shared view of your priorities, manager questions and project requests.

### How T3 organizes the work

Goblins checks the project ID, repository, working folder, revision and existing owner whether you ask directly or through Global CEO.
Direct work stays in the active task thread for that feature or PR, with no manager required.
Global CEO sends substantive requests to the verified project manager.
For an explicitly requested new thread it chooses a short name, verifies the actual parent and destination, and posts the direct link where you asked.

- **Checkout tests** can be an independent project task thread.
- **Manager: Storefront** coordinates decisions, dependencies, review and integration.
- **Guest payment check** can be an interactive worker for one part of that task.
  Its link and outcome appear in the parent.

Prefer starting authorized project threads from the project owner.
With [thread groups](https://t3.codes/docs/thread-sidebar) enabled, an agent-created top-level thread can inherit its creator’s group across projects, including Global CEO’s, or form a group with the creator.
Groups organize related top-level work by outcome and do not establish project identity.
Subagents, delegated tasks and workflow steps stay outside groups.
If membership is unknown, leave it unverified.
Correct only the affected thread with permission.
On desktop, open its sidebar menu, then **Organize** if shown and **Remove from group**, **Move to group** or **Add to group**.
Verify its link, project, group and pin afterward.
Check settled threads before creating a same-name group.
A standing grant can cover manager creation and promotion for requested work in selected projects.
Other new chats, changes to existing threads, pins and schedules require separate permission.

## What you can ask Global CEO

| Try this | What you get |
| --- | --- |
| “Ask the Storefront manager for a read-only plan for catalog filters.” | The manager link and delivery status while the manager prepares the plan. |
| “Find out why Storefront checks failed and plan a cleanup without making changes.” | Global CEO hands off immediately and the manager investigates within that scope. |
| “What needs my decision?” | Open questions by project, why waiting matters, a recommendation, and a source link. |
| “What changed since yesterday?” | A read-only briefing across accessible projects and subagents, with blockers, up to three priorities, and gaps in coverage. |
| “What stopped while I was away?” | Failed managers, paused workflow steps and missed completions, checked against current activity. |
| “Give me a daily briefing here at [time and time zone].” | A read-only summary in this inbox. |
| “Create a separate private monitor thread to check every 15 minutes and report only changes.” | One reusable thread that sends only missed material changes to this inbox. |

### Away mode

Tell Global CEO **“I’m away”** to pause every question in the inbox, including setup and clarification.
Global CEO skips native selectors and typed questions until you explicitly return.
Managers still route decisions and keep unrelated approved work moving.
Global CEO updates one private list by project, topic and revision.
If you already use the monitor, its reports go to that same inbox.
Away mode grants no permission and starts no service, polling or schedule.

Say **“I’m back”** to have Global CEO check queued replies, holds and current project evidence before grouping unresolved choices in native controls.
You won’t be asked again about decisions already answered, withdrawn or superseded.

### Where to review work

Routine updates stay in the owning thread as text.
Each manager keeps a timeline and checklist there, with verified worker links, evidence for the current revision, outcomes and the next owner.
Ask **“Show this project's timeline”** for a timestamped inline snapshot of verified T3 events, parallel work, results and open gates.
Follow the source links to native Subagents timelines, project threads and PR views for current details.
The snapshot refreshes only on request.
For owner-facing visuals the manager sends the absolute file path and height to the thread the owner is reading.
That thread previews and renders the visual.
Only the verified private inbox renders Global CEO.
A manager forwards that request and returns the inbox link.
If preview times out, check a private local screenshot and still render there.
Provide the plain text version if rendering is unavailable.
For example, ask **“Compare list and grid layouts for the catalog and recommend one.”**
For owner decisions, the manager sends the verified source link, options, recommendation, trade-off and relevant image path when safe.
Open that thread to see the attachment.
It has no separate shareable URL by default.
Answer in T3's native controls and keep approvals in their original controls.

Scrawl is optional for explicitly requested annotations when its presentation and feedback tools are available.
Otherwise the manager uses T3's native review, with a text fallback if rendering fails.
Authorized work can start while the manager prepares the review.

If the manager itself stops, the next briefing or scheduled check can catch the missed update.
The skill has no background process of its own.

When you ask Global CEO to dispatch work, it reports the verified manager link and delivery state, including queued, then ends the turn.
The manager reports completion or blockers.
Only an explicit request for synchronous follow-through changes that behavior.

In your private inbox, ask **“Show Global CEO.”**
Start with the actions that need you, then check all managers, including finished and settled ones.
Diagnostics show possible missed reports, schedule results, machine load and versions.
Open pull requests follow, grouped by project.
The timestamp and coverage note tell you how current and complete the evidence is.
Only your verified private Global CEO chat displays this view.
Requests elsewhere go to that chat and return a link.
A preview timeout can be checked with a screenshot and does not prevent the inbox from trying `html_render`.
If rendering is unavailable you get the same facts as text.
The attached view cannot fetch fresh T3 data by itself.
No background dashboard is created and approvals stay in T3.

- **Start with** the pinned private inbox under **No project**, the Working sidebar and a fresh snapshot on request or with an approved briefing.
  Where supported, open the thread title and choose **Auto-settle behavior > Never**.
  Use plain links unless the private inbox is authorized and demonstrably protected against automatic settlement and archival.
  With explicit opt-in, the manager links each new PR at source and then to the inbox with `link_pull_requests`, checking both lists.
  Associated thread titles, project identities and other parts of a PR stack can become visible.
  Skip the extra link if any of those fall outside the approved scope.
  [Older T3 versions](https://raw.githubusercontent.com/pingdotgg/t3code/v0.1.16/docs/user/thread-sidebar.md) may settle a thread when a linked PR closes.
- **Offer** [phone alerts](https://t3.codes/docs/mobile-notifications), [thread groups or a pop-out](https://t3.codes/docs/thread-sidebar), an optional private project for a dedicated icon and user-opened browser, PR or diff links.
  A group keeps related threads together without moving them.
  The private project adds a repository to maintain.
- **Skip** inbox watches, background refresh and automatic pop-ups.
  [Subagents](https://t3.codes/docs/subagents), files, diffs, PR watches and approvals stay in their owning threads.
  Use verified manager links to reach them.

### Private GitHub usage

Only in your verified private inbox, ask **“Show my net GitHub usage this month against last month for the projects I approve.”**
The [status snapshot](goblins/inbox.md#optional-github-costs) uses existing read access, shows projects under aliases and labels estimates separately.
Subscriptions and tax are excluded, and recent usage can arrive late.
Missing access or incomplete data means **Unknown** for affected figures.
If daily usage differs from GitHub's monthly total, keep the verified monthly net and explain the gap.
Withhold the breakdown and projections until the figures agree.

To add this to an existing briefing, opt in separately and choose the scope and an optional monthly limit in that inbox.
After the first comparable snapshot, new warnings cover reaching 90% of that limit, a project responsible for more than half the total or a doubling of weekly spend.
Revoke the preference there at any time.
The feature changes no permissions, budgets or schedules.

### How to review a design

Ask **“Sketch two ways to present the evidence for a design decision. Compare phone and desktop layouts. Keep the result local.”**

1. Start from your own screen or an authorized reference.
   Use the bundled [REA design guidance](companions/rea/rea-design/SKILL.md) when installed to separate visible behavior from assumptions.
   Sketch the comparison beside the question, then try a sequence of diagram, checklist and choice.
2. Compare both at narrow phone and wide desktop sizes with realistic labels.
   Check whether people can identify the source project and predict what the choice changes.
   Keep the explanation near the action and use a larger gap before unrelated activity.
3. Critique the first render, remove distractions and retest.
   Try keyboard and touch, longer text, failed requests, contrast, focus after a choice and pause.
   With motion off, the same evidence, decision and outcome should remain clear.
4. Share the comparison in the project with a recommendation, the tested revision and remaining gaps.
   Keep passing tests, owner acceptance and authorization to publish separate.

The following are optional design references.
No code, artwork or skills from these ten projects are included or fetched by setup.
Check availability, licenses and permission before using a tool or sharing material.

| Design task | References and credits |
| --- | --- |
| Sketch and compare flows | [Excalidraw](https://github.com/excalidraw/excalidraw) by [Christopher Chedeau](https://plus.excalidraw.com/blog/excalidraw-and-fugu) and contributors for rough diagrams, [OpenDesign](https://github.com/nexu-io/open-design) by [Powerformer](https://open-design.ai/about/) for exploring alternatives |
| Choose a visual direction | [Taste Skill](https://github.com/Leonxlnx/taste-skill) by [Leon Lin](https://github.com/Leonxlnx) for art direction, [Hallmark](https://www.usehallmark.com/) by [Hassan El Mghari](https://github.com/Nutlope) and Youssef for hierarchy and distinctive page composition |
| Check the system | [awesome-design-md](https://github.com/VoltAgent/awesome-design-md) curated by VoltAgent for comparing design conventions, [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) by [Viet Tran and Next Level Builder](https://www.nextlevelbuilder.io/) for interaction and accessibility checks |
| Critique and simplify | [Impeccable](https://github.com/pbakaus/impeccable) by Paul Bakaus for design critique, [Unslop](https://github.com/heydamir/unslop) by Damir Sokolovsky for removing generic treatments |
| Test motion | [Emil Kowalski](https://emilkowal.ski/) for interaction timing and restraint, the Paper team's [Paper Shaders](https://github.com/paper-design/shaders) for optional visual effects with a static alternative |

## Set it up

Direct work needs a working provider in T3.
Cross-thread coordination additionally needs T3's thread tools and a verified destination.
Install at user scope for each participating provider, including the one running Global CEO if enabled.
On a repeat setup, compare the existing installation first.
Reuse matching files, shared instructions, chats and schedules, and review local differences before replacing anything.

| Provider | Installed skill folder | User instructions |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/goblins/` | [`~/.codex/AGENTS.md`](https://developers.openai.com/codex/guides/agents-md/) |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/goblins/` | [`~/.claude/CLAUDE.md`](https://code.claude.com/docs/en/memory) |

### Provider locations

Except for Claude Code, the clients below can use the same `~/.agents/skills/goblins/SKILL.md` on compatible versions with shared discovery enabled.
Goblins checks known CLI names and profile directories, never starts an agent and never enables a provider.
If nothing is detected it offers Codex and Claude Code for review.
To choose a different scope, cancel and use `python -B install.py install --agent pi antigravity` or substitute your own selection.
The installer manages automatic routing only for Codex and Claude Code.
It recognizes known aliases of their instruction files without creating a second copy.
For other clients use direct invocation or review routing manually.

| CLI selection | Discovery and personal instructions |
| --- | --- |
| [antigravity](https://antigravity.google/docs/customization-discovery/) | Shared discovery from CLI 1.5.16. The picker can miss it. Check [AGENTS.md or GEMINI.md](https://antigravity.google/docs/rules/) under `~/.gemini`. |
| [cursor](https://docs.grok.com/build/agents-window/skills) | Shared skills, [User Rules](https://docs.grok.com/build/agents-window/rules) in settings. |
| [fx](https://fx.sh/docs/capabilities/skills) | Shared skills, [~/.fx/AGENTS.md](https://fx.sh/docs/configure-fx/project-instructions). |
| [kiro](https://kiro.dev/docs/skills/) | Check shared discovery on CLI 3.7.1 or newer and [~/.kiro/steering/AGENTS.md](https://kiro.dev/docs/steering/). |
| [muse](https://dev.meta.ai/docs/muse-code/extending) | Shared discovery can be disabled. Check [user rules](https://dev.meta.ai/docs/muse-code/configuration) in the client. No automatic instruction target assumed. |
| [opencode](https://opencode.ai/docs/skills/) | Shared skills, [~/.config/opencode/AGENTS.md](https://opencode.ai/docs/instructions/) by default. |
| [pi](https://github.com/earendil-works/pi/blob/v0.84.3/packages/coding-agent/docs/skills.md) | Shared skills, [~/.pi/agent/AGENTS.md](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/configuration.md) by default. |

These checks establish file support.
They cannot establish sign-in, native controls, billing, or whether a configured skill override wins.
Use the effective path for a custom profile.

### Choose the scope once

The **core** option installs Goblins with its routing file, icon and status template.
**Essentials** is the default plan of 18 skills for the advanced flag-only commands below, adding the following reviewed portable instructions to the selected providers after approval.

- [Planning and handoff](companions/pocock/CATALOG.md) includes `ask-matt`, `grilling`, `grill-with-docs`, `domain-modeling`, `to-spec`, `to-tickets`, `implement-spec`, `handoff`, `pr` and `retro`.
- [Execution and review](companions/tstack/CATALOG.md) includes `full-stop`, `full-send`, `sol-loop`, `council`, `babysit-pr` and `takeover`.
- [REA design observation](companions/rea/rea-design/SKILL.md) is a restricted instructional adaptation with its pinned source and MIT notice.
  Use supplied material, authorized visual references or owned UI.
  No REA engine, service, binary inspection tools or third-party runtime comes with it.

Choose `--bundle all` for 45 skills, or `--bundle core` to skip companions.
All includes 33 Pocock adaptations (six from beta), ten tstack adaptations, REA design and Goblins.
The catalogs identify the six Pocock omissions, optional prerequisites and excluded provider metadata and scripts.
Both upstream collections use the MIT license.
These are fixed local selections, with no downloads or automatic upstream updates.
Choosing a smaller bundle on a later run leaves the other installed skills alone.
No setting, permission or workflow is implied by installing a skill.
A provider, access to the relevant project, and the actual T3 tools for a particular operation are separate prerequisites.
Use `python -B install.py install --preview --details` for tool availability, skill files, the proposed routing policy and a local comparison with recorded rules.
Preview never writes files or asks for consent.
Check discovery and available T3 controls in the selected session, including native PR watches or additional authorized providers where required.

### Preview and activate

Check the ZIP's SHA-256 against a trusted release digest before extracting it.
On Windows use `Get-FileHash -Algorithm SHA256 <archive>`, or use `shasum -a 256 <archive>` on macOS or `sha256sum <archive>` on Linux.
Read [install.py](install.py), the core files and the effective user instructions first.
Back up existing files privately and check for imported instructions, links and custom provider locations.
From the extracted folder with Python 3.10+ and no additional packages, preview both providers or omit the unused one.
The following example includes the optional routing rule.
Omit `--activate` throughout for direct use without shared instruction changes.

```sh
python -B install.py --agent codex claude-code --activate
```

After reviewing the destinations and the [rule](goblins/routing.txt), apply only the approved scope.

```sh
python -B install.py --agent codex claude-code --activate --apply
```

Repeat the preview and expect no proposed writes.
Run `python -B install.py --agent codex claude-code --activate --verify` with your original selection for a strict read-only file comparison.
It reports a mismatch for a preserved custom version.
Check that version separately.
Same-name companion skills with local differences are reported and kept.
Inspect any preserved version before relying on it.
Select both providers for shared targets.
After you choose routing, the public command checks the named Codex and Claude instruction files and known aliases, including shared agents, Pi and Gemini instructions.
Unchanged routing is left alone.
Custom routing stays yours and does not block skill updates.
A shared file needs consent for every affected client.
If your first answer did not cover them all, the installer names the affected clients and asks before changing the file.
Declining leaves the file alone and keeps the verified skills.
If a link is unknown, a file or parent folder redirects, or an example or HTML comment is unclosed, the public command skips the affected instructions and gives a short reason.
The same applies to possible imports, `AGENTS.override.md`, unsupported encodings and file access errors.
Other eligible instructions can still be updated.
If a routing write or verification fails, the installer restores and checks the affected instructions and their receipt entry.
Skipped routing leaves the command successful and the skills installed.
Skill or receipt failures and a rollback that cannot be verified stop the command with an error.
Review those files before retrying.
The advanced commands still stop for unrecognized hardlinks.
For more hardlinks to the very same instructions, first verify every alias and get approval for all affected locations.
For an extra verified alias outside the known locations use `--shared-alias <additional-path>` in each advanced command, including removal.
The helper checks the file identity and link count and shows the extra destinations before writing.
Hardlinked instructions are updated in place to keep the links intact, so keep a private backup and close competing editors.
If the aliases change or any are unknown, stop and reconcile manually.
Public updates leave unrecorded routing alone, even with `--previous`.
To add routing later, review the instructions manually and use the advanced `--activate` steps above.
Keep the private `~/.goblins-install.json` receipt for removal.
It records managed files, checksums and the exact routing change, including prior release content when replaced.
It never stores a copy of unrelated rules.
In flag-only mode, omitting `--apply` prevents writes.
In that mode, without `--activate` the installer leaves user instructions alone and installs only the selected skills when applied.
You can then invoke Goblins explicitly.
The script never installs providers, edits T3 settings, switches models or creates threads, workers or schedules.
It checks files on disk and cannot prove that a running session loaded them.

**Manual setup** works without Python.
Inspect and copy the [`goblins` folder](goblins) to each selected location above.
For manual companions, review the catalogs and copy each selected skill directory beside Goblins, preserving existing versions.
For routing, insert [`routing.txt`](goblins/routing.txt) once in each effective user instructions file.
Resolve custom locations, imports, overrides and unusual links manually, respecting local rules and avoiding duplicate inserts.
If a provider or tool is missing, skip that integration and report the gap.

### Verify in T3

1. Confirm all core files and referenced instructions match the release and the effective routing paragraph appears exactly once if selected.
2. Check the participating agents.
   Check [skill visibility](https://t3.codes/docs/tools) for the selected provider, environment and project.
   If discovery needs refreshing, choose [Restart agent session](https://t3.codes/docs/composer) in the affected idle session.
   Verify the effective instructions in both task and manager threads, including project overrides.
   Stop here for direct project use.
3. For executive coordination, reuse one private, pinned top-level thread named exactly **Global CEO**, normally under **No project**.
   Create and pin it yourself if missing, or explicitly authorize those actions.
   Check the thread menu for [guest sharing](https://t3.codes/docs/guest-links) on the inbox and any monitor without creating a link.
   Guests can see messages and activity.
   Confirm inbox privacy once in the setup selector and check any monitor separately.
   With permission, setup saves only the local environment and inbox IDs, privacy answer and date in `~/.goblins-inbox.json`.
   Managers use that answer until you correct it or evidence of sharing appears.
   Undo setup to remove the matching record.
4. In Global CEO, ask **“Use Goblins to verify my existing project managers without changing anything.”**
   Check each existing `Manager: <project>` against the active T3 project ID, repository and working folder.
   Sidebar groups can span projects and machines, and new threads can inherit a stale group.
   Verify the group separately and authorize any correction for that thread alone.
5. Optionally give standing permission in Global CEO during setup.
   For example, **“For Storefront work I request here, you may promote the existing task thread or create a manager when no suitable thread exists.”**
   This grants no permission for unrelated chats or schedules.
   This is off by default and does not itself create managers during setup.
   Narrow or revoke it in the inbox at any time.
   Without it, approve each promotion or creation separately.
6. Optionally enable [goblin names](#optional-goblin-names) for your managers’ children.
   This separate standing preference is off by default and available only at setup.
7. Ask **“What needs my attention across projects?”** and choose any of the options below.

### Update and roll back

Keep the verified old folder and a private backup of the original files and receipt.
For a managed installation of 0.2.2, 0.2.1, 0.2.0, 0.1.0, RC2 or RC3, run `python -B install.py update` from the extracted 0.2.3 folder.
For a manual core installation, use `python -B install.py update --previous ../old-release` with the verified old folder containing `goblins/SKILL.md` and `goblins/routing.txt`.
Never pass an edited installation as the trusted previous release.

For precise control over a legacy upgrade, a partial bundle or a shared configuration, use the advanced flags.
Run the preview from the new folder with the same options plus `--previous ../old-release` pointing to the extracted old package.
Add `--apply` after review.
Only an exact known previous file or routing paragraph can be replaced automatically.
Review any differences or imported rules manually and preserve user edits.
If interrupted, compare every destination before retrying.
For rollback to [0.2.2](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.2.2), [0.2.1](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.2.1), [0.2.0](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.2.0), [0.1.0](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.1.0), RC2 or RC3, extract that release into `../old-release`.
Preview `python -B install.py --agent codex claude-code --bundle all --rollback ../old-release` from the 0.2.3 folder.
Match the original provider and bundle selection, add `--activate` only to restore managed routing and append `--apply` after approval.
Verify against the old folder and compare with the backup.
If the receipt or installed files conflict, stop and preserve them.
For a withdrawn release, maintainers should warn users, withdraw the affected assets and remove the release listing, keep the tag intact, then publish a reviewed fix under a new version.
Never silently redirect an existing version.
For a new install without a prior bundle, use the removal procedure below.
For a legacy upgrade from a manual installation, use the new helper's recorded removal below to restore the original replaced files and rule, or restore only those parts from backup.
An older folder without a helper cannot run an installer.
Check for newly introduced skills separately before switching bundles.
Repeat the readback, restart and direct-use check.
Schedules and inboxes require separate owner action.

### Remove from this machine

Paste this into one T3 project thread with the reviewed release folder available.

```text
Preview removal of the Goblins installation recorded on this machine.
Show me all providers affected and preserve user changes.
With approval, remove only the recorded additions, verify the result and tell me which idle sessions to restart.
Leave existing skills, tools, settings, chats and schedules alone.
```

Run `python -B install.py --uninstall` to preview.
After approval, the single removal command covers all providers recorded on the machine.

```sh
python -B install.py --uninstall --apply
```

Repeat the preview to confirm nothing remains to remove.
Recheck the effective rules and provider discovery after restart.
Edited managed files or conflicting links require manual reconciliation before removal.
If the receipt is missing, compare against the original backup and remove only additions you can identify.
Manual installations are untracked.
An interrupted process may leave partial changes, so compare against the preview and backup before retrying.

### Keep the inbox and monitor together

If you use the monitor, we recommend **Settings > Labs > Thread groups** on the machine running T3.
After the first runs, select the inbox and its separate automation threads on desktop and choose **Add to group**.
Reuse **Goblins CEO** or create it once for just those threads.
If T3 tools omit group details, confirm membership on desktop before changing anything.
Keep only the inbox pinned using its individual menu.
The same group can have separate headings in **Pinned** and **Active**.
Check that both thread links, projects and schedule bindings stayed the same.

### Optional private project and icon

For a dedicated icon, reuse or explicitly request a private, local-only **Goblins CEO** Git project outside the public package and client repositories.
Verify the folder and Git root, and confirm the repository has no remotes.
Keep the artwork private and never add a remote or push this project.
For **No project**, the built-in icon can override `faviconPath`.
Use the Settings icon picker where available, knowing this changes the icon for other No project threads too.
Choose a private project if the icon should belong only to the inbox workspace.
For an approved private project, Goblins can try `faviconPath`, read the setting back and verify the displayed icon.
If your version rejects it, use the [project icon picker](https://t3.codes/docs/project-settings).

To move a chat, record its link, pin, group and schedule binding first.
On the same machine, open the idle thread's desktop menu and choose **Move to project**.
The conversation and link stay with the thread, files stay in the original folder and the next turn runs in the new folder.
After each move, verify the original link, destination, pin, group and schedule binding before proceeding.
Stop on unexpected changes and avoid creating replacement chats, schedules or managers.

### Optional work routing through Global CEO

Name the project, outcome and limits of each request.
For example, **“Tell the Storefront manager to keep the current filter layout and continue the approved work.”**
Global CEO answers known facts and quick checks like “Did PR 12 merge?” directly.
Global CEO delegates every mail, calendar, chat or document connector request before the first call.
For an explicitly requested unsent draft it supplies the exact text and allows only address resolution and saving the unchanged draft.
Other helpers stay read-only, including for raw material and lookups that need more than three calls.
You can keep talking while it works.
For substantive project requests Global CEO checks only the owner, project and revision, live work and authority needed to route the request.
It leaves diagnosis, audits, capacity checks, worker placement and cleanup planning to the manager.

1. Reuse the verified active `Manager: <project>`, even if a task thread already has work in progress.
2. If there is no manager, use one-time or standing permission to promote the active top-level task thread with the relevant context.
   Rename it to `Manager: <project>` and verify the same thread ID, project, title, link and work.
3. Only if neither exists, create a manager with explicit permission for the requested work.
   Stop on ambiguity or missing authority and leave unrelated chats and schedules alone.

Global CEO sends each manager its own project request or correction promptly, once via `t3_thread_send` with `mode: "auto"`.
It identifies what changed and links live work so the manager can avoid duplicate assignments.
Every dispatch, including steering, child briefs and decision messages, tells the receiver to load Goblins by reading the verified skill path for its machine and provider.
For example, after verifying the receiving Codex installation, start with **“Load Goblins now by reading `~/.agents/skills/goblins/SKILL.md` even if this session predates installation, then continue without restarting.”**
For Claude Code verify `~/.claude/skills/goblins/SKILL.md` or the configured override on that machine.
If the destination path cannot be verified, the sender holds the dispatch and reports the gap.

**Requested**, **delivered** and **completed** are separate states.
A queued message has been sent and needs no repeat.
A steered message reaches an active turn.
Neither state proves the change was applied.
The owner checks the latest instruction before acting and reports the applied revision and verification separately.
Keep `outputSchema` for a separate structured result where supported, since it prevents steering.
Global CEO stays available while managers work and checks their evidence and approval gates before confirming completion.
You can steer the same work directly in its project thread.

### Optional schedules

Choose either or both from Global CEO.
Each run uses provider capacity, even when there is nothing to report.
First check [Scheduled tasks](https://t3.codes/docs/project-settings), including disabled copies, webhooks, workflow triggers and PR watches for overlapping work.
Goblins leaves conflicts or incomplete inventories for review.

| Choice | Where it runs | Native schedule settings |
| --- | --- | --- |
| Daily briefing | A separate private thread that sends the summary to the inbox | `fixed_time`, `bindToCurrentThread: false`, `freshSession: true` |
| Changes-only monitor | One separate private thread in the inbox's chosen location, created on the first run and reused | `interval`, `everyMs: 900000` (15 minutes), `bindToCurrentThread: false`, `freshSession: true` |

These defaults apply to new schedules only.
Keep existing bindings unless you approve a move.
Compare a lighter model on two real checks before changing either task.
The [monitor prompt](goblins/schedules.md#monitor-prompt) is a fallback for missed reports.
It compares verified changes with recent and queued inbox updates and revisits older items whose delivery was uncertain.
It checks child status through thread metadata and manager reports, leaving final results for the manager.
It sends one summary only when something material was missed and never retries work or takes over a PR watch.
Otherwise it produces no reply.
A successful quiet run can move the monitor to **Settled** without an alert.
Keep the existing binding.

Fixed-time schedules use the target machine's time zone.
Verify the next occurrence in your own time zone.
Check the task's delivery options in your version, since a busy thread can queue a run.
Keep a scheduled destination out of Archive, and check bindings before deleting a thread.

To move an existing inbox monitor, leave the briefing alone.
Record the monitor's schedule and enabled state, then authorize a temporary pause if enabled.
Once paused and idle with no queued run, set `bindToCurrentThread: false` on that task, confirm it is unbound, then set `freshSession: true` in a second update.
Verify both changes and the standalone prompt before you restore the original enabled state.
Verify one task per requested purpose, its cadence, binding and next run.
After the first run, confirm the monitor has its own private thread outside the inbox and all manager chats.
On repeat setup, keep that binding and check the last run for failures or policy blocks.

### Optional settings for parallel work

The setup check is read-only and each preference is optional.
Ask **“Check all Settings categories including Labs and show relevant differences, their scope and anything you couldn't verify.”**
Check the selected machine and [project overrides](https://t3.codes/docs/project-settings) before applying a change.
Availability can depend on your device, provider, permissions and managed policy.
After a requested change, verify the effective value in the same scope.
Unavailable controls stay unverified.

| Goal | Settings to check |
| --- | --- |
| See active work | Choose **General > Working section** or [project folders](https://t3.codes/docs/thread-sidebar) under **Labs > Boring sidebar**, which hide Working on that device. |
| Follow workers | On desktop or web, open **Subagents** in the right panel or check the proactive panel option under **Diffs** where available. |
| Watch several threads | On supported desktops, enable **Labs > Thread pop-out windows**, choose **Pop out into window**, then tile the windows if your desktop supports it. |
| Get alerts | Check thread notifications and OS permissions for completion, failures and requests for input. |
| Check from mobile | Tap the agent count in the manager chat and review [mobile push requirements](https://t3.codes/docs/mobile-notifications) before enabling activity sharing. |
| Keep messages moving | **Chat > Follow-up behavior** controls your messages, while manager reports use automatic delivery and scheduled tasks have their own queue behavior. |
| Follow a thread | Show **Lineage**, **Agent tasks**, **Usage limits** and **Context window** in thread details. |
| Keep changes separate | Consider starting new project threads in worktrees from the remote base. Select the correct local base for dependent work. Specify isolation separately for delegated writers. |
| Review changes | Open PRs in T3 and follow repository templates. Check the current commit, CI results and independent review separately. A review guide alone provides no approval. |
| Handle interruptions | Check restart recovery under **Maintenance**, resume after usage limits under **Threads**, and any workflow step that pins its reviewer. |

**Labs > Agent feedback** controls reports to the T3 team and can allow automatic reporting.
Goblins keeps owner updates private and leaves this preference alone.
Installing the skill alone changes no T3 settings and starts no workers or schedules.

### Optional models and reasoning

Check the current thread's model separately from the [project default](https://t3.codes/docs/composer), which overrides T3's remembered choice for new threads.
A [model mention](https://t3.codes/docs/subagents) requests a model for delegated work.
A thread mention points to earlier work for context.
Neither switches the current thread's model.

Keep Global CEO on a capable model for orchestration and decisions.
If supported, the separate monitor can use lightweight reasoning, managers medium effort, workers the effort their task needs and independent reviewers high effort.
Opt in separately for the project default, an existing thread or a delegated child.
Goblins checks available options, keeps existing permissions and verifies the selected setting.
Goblins does not switch models or reasoning effort automatically by message complexity.

### Test without changing files

1. In the project manager thread, ask **“Use Goblins to ask Global CEO whether to delay the sample launch or omit the unfinished catalog, without editing files.”**
2. In Global CEO, check the project and source link, then select **Delay this sample launch only**.
3. Open the source thread and verify that it received your answer.
   Delivery confirms the handoff, and the project verifies the work separately.

If nothing arrives, check that the project loaded the skill and rule, can message threads, and can find exactly one active pinned Global CEO in this environment.
Agents should report routing failures in the originating thread.

## Choose a skill for the job

During setup, ask **“Which planning and review skills do I already have, and which T3 settings would help me manage parallel work?”**
The project manager can use [Matt Pocock's skills](https://github.com/mattpocock/skills) when installed.
It follows local project rules and uses only the steps the work needs.

| Need | Skill to use when available |
| --- | --- |
| Choose a process | `ask-matt` for the smallest useful next step |
| Resolve a substantial decision | `grill-with-docs` to check docs and code before bringing open questions and recommendations to you |
| Turn an agreed outcome into testable tickets when needed | `to-spec`, then `to-tickets` for multiple deliverables |
| Implement an approved plan or check review evidence | `implement-spec` or `pr` |
| Transfer context or capture a lesson | `handoff` or `retro` |

### Optional execution and review skills

The core option works without the reviewed adaptations of [Theo Browne’s tstack](https://github.com/t3dotgg/tstack).
Check which skills are installed before using them.
Local-only work ends before any external write, including a push, pull request or deployment.

- For an authorized push or PR, use `full-stop` when installed or native verification and PR watches otherwise.
  Stay within that scope and leave the merge decision to a person.
  Only explicit permission to merge a specific PR can enable `full-send`, after fresh checks and all approvals.
  A phrase like “ship it” alone grants no permission.
- Use `sol-loop` only on explicit request for a bounded review with a fresh independent reviewer each round.
  Reserve `council` for explicitly requested, justified reviews across explicitly authorized and available providers.
  Never silently substitute a provider.
- Use `babysit-pr` for a native PR watch and `takeover` to verify an explicit handoff before resuming.
  None of these skills allows bypassing protections, force-pushing or assuming permission to deploy, spend or migrate.

### Worked example

| Step | Request in the owning project |
| --- | --- |
| Direct | “Check mobile navigation. Report broken links locally.” |
| Plan | “Read the launch notes. Resolve open questions, then draft tickets for link checks and keyboard navigation with acceptance criteria.” |
| Parallel | “Run those approved independent checks and show me the worker links and outcomes.” |
| Review | “Review the combined revision independently, rerun the checks and show failures, missing tests and rollback risks. Local only.” |
| PR | “Push this reviewed branch and open a PR. Watch outstanding checks and stop at the human merge gate.” |
| Merge | “Merge only PR 42 at the reviewed head I specify if every required check and approval is current. Stop if the revision changes. No deployment.” |

Without companions, the same steps work as direct instructions.
Do not infer authority for a later step from an earlier one.

## How parallel work fits together

Managers split independent work into named interactive T3 children by default.
If work must run sequentially, the manager gives a one-line reason, such as **“Both edits touch the same checkout form, so I’ll verify the first before starting the second.”**
The manager remains responsible for decisions, dependencies, integration and checks.
For a handoff, each manager records the same wait directly in their own thread.
For example, “Wait until the release is shipped” leaves the event undefined.
Instead, agree that the release manager will notify the waiting manager when the versioned ZIP is publicly downloadable and its checksum matches.
Both managers confirm the terms and continue unrelated work.
An unclear event or missing confirmation goes to Global CEO once as a possible stall.
A peer message never authorizes a release or replaces an owner decision.
Direct project threads can also coordinate bounded children.

Quick questions and simple skill requests stay in the current thread.
With Goblins loaded, direct task owners and managers automatically place approved independent work on eligible machines when that helps.
You can specify limits such as **“Keep this local”** without picking a host for every request.
Goblins reassesses at intake, after a worker finishes or fails, when a dependency clears and on a native wake.
This requires an active turn or a T3 wake.
Expand the parent thread’s work duration to [follow its subagents](https://t3.codes/docs/subagents) or use the direct links posted as each worker starts.

For example, ask **“Work on catalog filters and checkout validation in parallel, then review the combined changes.”**

1. The manager checks ongoing work and groups tickets by deliverable and dependency.
   Each ticket has an observable result, acceptance checks and only real blockers.
   Before each batch it compares ready work with local and authorized linked capacity, CI queues and provider budget.
   It reserves room for integration and review, then fills available slots without a fixed worker cap.
   Under pressure it reduces starts and prioritizes work that clears blockers.
   It explains what is queued, why and whether you need to act.
   **Catalog filters** and **Checkout validation** can start together, while **Integration review** waits for both.
2. For each child, the manager verifies its machine, provider, title, project, parent and direct link, then posts the link with the placement reason.
   A remote link may open read-only until your client is connected.
3. As each worker finishes, the manager checks the result and posts a short summary with the next step.
   It investigates failures before new starts, keeps blocked tickets and promptly flags missing evidence.
   Routine progress stays in the parent thread.
   The manager sends every owner decision to the verified private inbox and combines related results with the revision, checks, verified links and who acts next.

### Optional goblin names

Ask **“Use goblin names for this job”** or opt in during setup for future work.
The manager keeps the deliverable first, as in `Goblins page | Nib, builder`.
Names are unique among active siblings.
Nib keeps the name for follow-ups on the same job, and each fresh reviewer gets a new name.
The manager uses names in steering and updates, verifies the title and link before sharing, and keeps the verified link, provider and model visible.

### How a linked machine qualifies

Goblins uses existing [T3 links](https://t3.codes/docs/remote-access) and [named child tasks](https://t3.codes/docs/subagents).
T3's separate **Load balancing** preference covers new threads in shared projects.
Goblins leaves it alone and respects **Manual only** and stricter host restrictions.

| Check | Evidence needed |
| --- | --- |
| Machine | Trusted identity, reachable link, sufficient access and current CPU, pressure, memory, disk and in-flight work across projects. |
| Provider on that machine | T3 allows this child, model and permission mode, authentication works, limits allow it and a real T3 worker succeeded there with this provider. |
| Project on that machine | An approved existing repository and workspace, clean checkout at the exact commit, permitted data, required tools and checks. |

Full access, a provider version or an accepted job proves none of these on its own.
Reuse a verified terminal result and worker link until relevant identity, access, account, model or runtime changes cast doubt on it.
One working provider does not qualify another, and proof of execution grants no project access.
Read-only setup reports gaps without starting a job.
During authorized setup, complete all permitted steps, recheck fixes and report only remaining owner actions once.
Project preparation can proceed without worker proof, and the first authorized worker test can run before the intended project is ready.
Explicitly approve one minimal test in an existing non-sensitive project on that machine.
For example, **“In the approved Samples project on the linked machine, run one worker with the approved provider to return the public word ready without writes or project data.”**
The machine, provider, access and privacy checks still apply.
Only a verified successful result proves that machine and provider pair.
Real assignments still need all three checks above, including a clean checkout of the intended project at the approved commit.

For example, a ready machine can check a committed revision while local work continues on another ticket.
If the machine has no eligible provider or mapped project, the ticket stays local when allowed.
If a connection drops after dispatch, the owner checks the original attempt, retries and effects before starting it anywhere else.
Independent work continues during that hold.
Goblins never copies projects, uncommitted edits, client data or credentials to make a target usable.

### Keep context with the work

Each worker gets a short brief with the base commit, decisions, owned files, checks and relevant same-project links.
With permission, T3 can fork a related thread or merge its context back where supported.
These actions grant no permission to merge code.
Keep client work separate and never copy raw sessions.
After a [handoff](https://t3.codes/docs/portable-handoffs), restart or compaction, the manager verifies the checkout, current revision, active work and approvals before resuming.

### Where to find other kinds of work

- **Provider-native subagents** are read-only in the parent’s subagent view.
  Send follow-ups to the parent.
- **Durable [T3 workflows](https://t3.codes/docs/workflows)** are for explicitly requested processes with steps such as build, review, retry and approval.
  T3 hides workflow agent threads from the sidebar, and they may be absent from **Agents**.
  The manager posts a verified direct link to each active agent step.
  To find a step manually, use **Ctrl+K > Open workflows > All runs**, then select the run and step.
  **Needs you** lists open questions, so an empty list can coexist with a failed review.

### When two agents edit the same repository

T3's [`delegate_task` settings](https://github.com/pingdotgg/t3code/blob/v0.1.16/packages/contracts/src/orchestratorMcp.ts#L200-L204) default to a shared checkout.
The manager specifies `isolation: "worktree"` for each independent writer.
Each [Git worktree](https://git-scm.com/docs/git-worktree) starts from the parent's commit and excludes uncommitted edits.

Worktrees separate working files.
They do not isolate databases or automatically merge changes.
Count other users' workloads on a shared VPS and keep private work off it.
Test uncommitted edits in their original checkout because a separate machine or new worktree may lack them.
If checkout depends on a catalog change, the manager checks that the starting commit includes it before work begins.
The manager checks the combined changes, reruns relevant tests and verifies independent review of the current commit in a fresh session.
The owning parent thread uses a [PR watch](https://t3.codes/docs/source-control) for requested monitoring or while waiting on checks or review, then rechecks the PR on wake.
T3 can stop a watch after repeated read failures or thread settlement.
On recovery, the manager checks whether the watch is active and reports any gap in coverage.
For a pull request, the manager brings you the PR link, migration impact, rollback plan, outstanding checks and approvals, and a recommendation.
You decide explicitly whether to merge.
All native gates still apply, and a merge decision grants no permission to run migrations or release.

## How managers verify changes

The manager finds the repository's commands in project instructions, manifests and existing CI.
It runs independent checks concurrently against the same revision and edits, without launching extra agents for routine commands.
Use format, lint and type checks where available, regression tests for changed behavior, integration tests for connected components and browser tests for user flows.
Keep required gates and report actual commands, counts, failures, skips, blocked or missing checks and zero-test runs separately.
For migrations, authentication changes and releases, the manager escalates gaps in rollback evidence or approvals.
Use standard GitHub-hosted runners for public PRs and keep untrusted code off [shared self-hosted runners](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners).

### Verify this package

From the repository root, run `python -B -m unittest discover -s tests` with Python 3.10 or newer.
The source checkout's offline tests check installer files, isolated installs, decision rules, worker readiness, placement, duplicate prevention, routing, relative links, schedule examples, status snapshots, archive contents and common signs of private content.
The workflow runs this suite on Ubuntu, Windows and macOS for pull requests and pushes to `main`.
It tests install, update, repeat and removal in temporary Claude Code and Codex folders with local copies of the release files.
The [standard GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#standard-github-hosted-runners-for-public-repositories) use no included minutes while this repository is public.
After checks, `python -B release.py` writes a new versioned ZIP and SHA-256 sidecar in `dist` without replacing a previous archive.
Before publishing, test the exact install command copied from the website with both downloads pointed at the candidate.
Use an empty profile and a previous installation with five hardlinks to edited instructions and existing custom companions.
Exercise Windows PowerShell 5.1, PowerShell 7 and Linux, confirm routing consent, inspect every output line and verify an unchanged repeat.
Check file identities, custom content, rollback and removal as well as the reported status.
An internal flag-only test cannot replace this check.
Repeat with the live website commands in isolated profiles after publication and before updating personal installations.
Verify the release pins and back up managed files and the receipt privately before a real update.
Stop if the preview would replace a custom file.

For local edits, also run `git diff --check HEAD` and inspect new files with `git status --short`.
If available, run `actionlint .github/workflows/validate.yml` and the installed skill validator against `goblins`.
These checks cannot establish privacy, confirm external links or exercise live T3 delivery.

## Does Goblins switch models when usage runs low?

No automatic switch is implied.
Goblins checks provider availability at assignment, after failures and on native wakes.
The manager keeps independent work moving while the blocked task waits.

- **Check the cause.** Use the run error and [Usage > Limits](https://t3.codes/docs/usage) to distinguish confirmed quota exhaustion from sign-in, subscription or network errors.
  If the provider is exhausted, stop sending it work and report its verified reset time with time zone, or mark the time unknown.
  The same account can share a limit across machines.
- **Choose a recovery policy at setup.** Keep the default hold or explicitly authorize one backup for a particular role, provider, model and scope.
  Check native recovery and the reviewer selected by each workflow before a run.
  An eligible new thread can use a configured [T3 fallback](https://github.com/pingdotgg/t3code/blob/v0.1.16/packages/shared/src/usageLimits.ts#L81-L118).
  A [pinned workflow reviewer](https://github.com/pingdotgg/t3code/blob/v0.1.16/apps/server/src/workflows/WorkflowAgentThreads.ts#L214-L236) can prevent that choice.
  Pick an available reviewer when configuring a workflow or keep the required reviewer and wait.
- **Avoid duplicate work.** Check completed effects, queued delivery, [workflow retries](https://t3.codes/docs/workflows) and any pending **Resume after usage limits** first.
  Leave a pending recovery with T3.
  On a wake, recheck provider availability, scope and revision before resuming unfinished work.
  A reset time alone does not start a new turn.
- **Use a backup only when allowed.** A fresh independent worker must be preauthorized, available and compatible with T3 and the workflow.
  Keep the same revision, scope, checks and approvals.
  Outside reviews cannot satisfy a pinned step, and finding a defect is a valid review.
  Recovery never authorizes paid credentials, credit use, repeated builds or a provider change in an existing thread.

Without a supported backup or wake, the manager reports the hold once with a source link, next owner and action.
After reset, ask the owning thread to recheck the provider and continue only unfinished work.
Goblins cannot check while idle and creates no recovery schedule.

## Report a Goblins issue

When a run, retrospective or update reveals a Goblins problem or improvement, ask to see the exact public report.
Goblins checks [open issues](https://github.com/fpresta0607/goblins-t3/issues) first and offers to add new details to a match.
It shows the destination, title and body or comment before asking for approval.
You can opt into filing safe reports during setup and revoke that permission at any time.
This is off by default and never bypasses local-only instructions or native approvals.

Use only what happened, expected behavior, reproduction steps and known Goblins and T3 versions, operating system and provider.
Keep projects, clients, code, paths, links to threads, transcripts, accounts and secrets out of reports, searches and links.
If the problem cannot be explained safely, keep it private.
Without a signed-in writer, check for duplicates manually if needed and use the prepared comment or prefilled new-issue link.

## Privacy and approvals

For direct project work, routine questions stay in that task thread.
Managers send every owner decision, routine or consequential, once to the verified private Global CEO via `t3_thread_send` with `mode: "auto"`.
Before ending a turn, including a worker wake, a manager confirms any new owner action, decision, ready outcome or blocker was delivered or queued.
If no inbox is configured, the manager reports locally and uses the native selector there when the owner is available.
If the destination is missing, shared, ambiguous or unverified, the manager reports only a routing gap and pauses the affected step.
If only privacy is unanswered, the manager still sends a safe project label, status and source link before finishing.
Global CEO asks once and holds private details until confirmed.
On each turn Global CEO checks once for managers that finished silently, reconciles pending reports and brings verified decisions to the owner without waiting for a summary.
This includes a current PR that passed its checks and still needs a merge decision.
Each decision includes the project, topic, revision, question, 2 to 4 options, recommendation, trade-off, evidence, verified source link and any relevant image path safe to share.

Outside [away mode](#away-mode), Global CEO presents one selectable question per decision with the recommendation first and the consequence of waiting.
Use the session’s native question tool, for example `request_user_input_async` on Codex or `AskUserQuestion` on Claude Code.
If you’re available and no native question control is available, Global CEO offers plain options and invites you to type your choice.
Answer in any order, or name the project and topic.
For example, “Accept the Store layout and hold publication” leaves release on hold and changes nothing for Mobile app.
Passing tests alone accepts no design.

Goblins reconciles unanswered choices at the next update or briefing, even when the original turn ended.
It checks for duplicates, later corrections, changed revisions and newer holds before returning only the scoped answer to its verified source.
Any new work you request in that reply goes to the verified project manager.
The project checks again on receipt.
An answer in the queue stays open until the source confirms it or withdraws the question.
If targets or instructions conflict, Global CEO holds that step and asks for clarification when you’re available.
Question controls and illustrative demos do not provide persistent tracking or substitute for approvals.
For explicitly tracked cross-project dependencies, the owning thread reports verified completion or failure once so the inbox can release authorized work.
Dependent questions wait for the prerequisite answer.
Secrets, access requests, sign-ins and approvals stay in their original controls.
Keep private project details in the source thread and share only a short summary and verified link.

**When you need to act**, the manager reports what is blocked, where to act and how it will verify the result.
For example, Global CEO might ask you to finish sender verification in the email provider.
Enter credentials and one-time codes only in the service or a secure prompt.
The agent checks the result using authorized access and reports what remains before launch.
Saying “done” does not authorize a release.

Use [recorded removal](#remove-from-this-machine) for installer-managed files.
Automation changes need separate permission.

[MIT license](LICENSE)
