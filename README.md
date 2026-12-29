# Goblins for T3 Code

**Talk to one agent. Ship with the team.**

![A goblin courier carrying a lantern through a forest](assets/lantern.webp)

Goblins turns your [T3 Code](https://t3.codes/) agents into a team.
Tell one agent what you want.
Managers split the work, named workers build in parallel, and you get back tested results and the few decisions that are really yours.

**[Install](#install)** · **[How it works](#how-it-works)** · **[Guide](GUIDE.md)** · **[Website](https://goblins.siqstack.com)** · **[Latest release](https://github.com/fpresta0607/goblins-t3/releases/latest)**

## Why Goblins

Starting five agents is easy.
Keeping up with them is the hard part.
One is waiting on a question you never saw, one stopped an hour ago, and one says “done” but never ran the tests.
Now you’re managing agents instead of shipping.

Goblins takes that job off your hands.

| On your own | With Goblins |
| --- | --- |
| You repeat the same context in every chat. | You ask once. Managers brief the right workers. |
| Questions hide in a dozen threads. | Decisions reach one private inbox, with a recommendation. |
| “Done” means an agent said so. | “Done” comes with links to the changes, the checks and what wasn’t tested. |
| A usage limit stops the night’s work. | Work moves to the next account you approved and carries on. |
| Stepping away stalls everything. | Say **autopilot**. Approved work continues, and Goblins decides only what is safe and can be undone. |

**You stay in charge.** Goblins merges, or puts a merge live, without asking only in a project where you said so. It always asks before a release or spending, and T3’s own approvals stay where they are.

It’s a [skill](goblins/SKILL.md) your agents read, so there’s no server to run and no new account to create.
One command installs it, and you can remove it whenever you like.

## Install

You’ll need T3 Code, a configured agent and [Python 3.10 or newer](https://www.python.org/downloads/).
A Mac with Apple silicon needs no Python: the installer brings its own.

**Windows · PowerShell**

```powershell
irm https://github.com/fpresta0607/goblins-t3/releases/download/v0.10.0/install.ps1 | iex
```

**macOS or Linux · Interactive terminal with curl and bash**

```sh
curl -fsSL https://github.com/fpresta0607/goblins-t3/releases/download/v0.10.0/install.sh | bash
```

If an earlier version stopped on your Mac with “Goblins download failed”, run this command again.

Check the detected providers, then choose `yes` to install or `details` to see the files first.
Your personal instructions are left alone.

Then open a private T3 thread and say

```text
Set up Goblins
```

Setup shows you a preview and applies only what you approve.
If your chats should also share what they know, say **“Set up Goblins with shared work”** instead. It’s [one question more](GUIDE.md#switch-it-on).
Start with one request, such as **“What’s blocking this project? Show me the checks and the decisions that need me.”**

<details>
<summary>What gets installed, and how to inspect it first</summary>

A new install offers 44 companion skills, an icon, a status template, three helpers and the program for [shared work](GUIDE.md#shared-work) alongside Goblins.
Shared work stays off until you switch it on.
The [design checklist](GUIDE.md#optional-design-checklist) is optional and installs only when you ask for it.
The commands run the [PowerShell](https://github.com/fpresta0607/goblins-t3/blob/v0.10.0/install.ps1) or [bash](https://github.com/fpresta0607/goblins-t3/blob/v0.10.0/install.sh) installer for **0.10.0**.
You can also [download and inspect the release](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.10.0) and [install it manually](GUIDE.md#preview-and-install).

</details>

## How it works

![You ask Goblins, managers assign named workers, results come back with tests, and one decision returns to you](assets/flow.svg)

1. **Ask.** Say what to ship and what Goblins may change. Small tasks stay in the thread where you started.
2. **Split.** A project manager gives named workers separate jobs and links you to each one.
3. **Check.** The manager brings the work together and reports what passed, what failed and what still needs review.
4. **Decide.** One question reaches you. Your answer goes back to the project that asked.

## Keep working when an account runs out

Approve a list of accounts, and Goblins moves a stopped chat to the next one and continues it once.
The conversation and your uncommitted edits stay.
You can keep one account as a last resort.

An optional checker looks every 15 minutes on an account you choose and, if you allow it, rescues stopped chats while you’re away.

Goblins never uses bought credits, pay-per-use providers or an account you didn’t list.
Without a list, stopped chats wait.
See [how switching works](GUIDE.md#switch-accounts-when-usage-runs-out), including what hasn’t been tried live yet.

## Make it yours

Everything below is optional, and [guided setup](GUIDE.md#what-setup-can-do) asks before each part.

- **Global CEO.** Pin one private thread for decisions across projects. Ask **“Show Global CEO”** to see what needs you and which pull requests are open.
- **Autopilot.** Say **autopilot** when you leave and **“I'm back”** to catch up. Money, client emails and anything final [wait for you](GUIDE.md#autopilot).
- **Daily briefing.** Get one private summary of decisions, changes and priorities.
- **Linked machines.** Send independent work to [another computer you approve](GUIDE.md#how-a-linked-machine-qualifies).
- **Shared work.** Let the chats of a project, also on a second Mac or Linux machine of yours, share [facts, tasks and handoffs](GUIDE.md#shared-work).
- **Routing rule.** Add a [short rule](goblins/routing.txt) that tells agents when to use Goblins. Setup leaves [shared or edited instructions](GUIDE.md#optional-routing-in-t3) for you to review.

## Providers

| Provider | Tested live in T3 | If your agent can’t find the skill |
| --- | --- | --- |
| Codex | Yes | Ask it to read `~/.agents/skills/goblins/SKILL.md` |
| Claude Code | Yes | Ask it to read `~/.claude/skills/goblins/SKILL.md` |
| Antigravity | Yes | Use the shared `~/.agents` path |
| Cursor, OpenCode, fx, Kiro, Muse, Pi | Not yet | Use the shared path if supported, or load the file yourself |

The live tests used an explicit skill path.
Automatic discovery depends on your CLI version, profile and T3 settings, so see [provider locations](GUIDE.md#provider-locations) if it’s missing.

## Update or remove

**Update:** say **“Update Goblins”** to review the changes before anything is installed, or run the [install command](#install) again.
The install command asks only for a fresh install, a new skill or a change to its own Python.
Ask **“Is Goblins up to date?”** for a read-only check.
From 0.2.2 or 0.2.3, use the install command.

**Remove:** tell T3 **“Undo my Goblins setup.”** to reverse setup choices.
If you use shared work, [switch it off](GUIDE.md#switch-it-off) before you remove the files.
To remove the files, open the [extracted release folder](GUIDE.md#remove-from-this-machine), review `python -B install.py --uninstall`, then run

```sh
python -B install.py --uninstall --apply
```

On macOS or Linux use `python3` if needed, or `~/.goblins-python/bin/python3` where the installer brought its own Python.
Your own skills, conversations, T3 settings and schedules stay.
The [upgrade guide](GUIDE.md#update-and-roll-back) covers manual installs and going back to an older version.

## Credits

Goblins is an independent, unofficial project for T3 Code, built by [SIQstack](https://siqstack.com).
The bundled [autopilot shortcut](companions/goblins/autopilot/SKILL.md) uses the same rules as Goblins.
The optional [Goblins design](companions/goblins/goblins-design/SKILL.md) checklist adapts guidance from Taste Skill, VoltAgent’s awesome-design-md, morluto’s REA, Damola Akinleye’s Interface Design, shadcn/ui and Vercel Labs’ Web Interface Guidelines for websites, apps and dashboards.
The other companion skills adapt [Matt Pocock’s planning and development tools](companions/pocock/CATALOG.md) and [Theo Browne’s tstack](companions/tstack/CATALOG.md).
See the [license](LICENSE) and the [guide](GUIDE.md) for attribution and the complete setup.
