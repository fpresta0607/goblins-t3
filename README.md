# Goblins for T3 Code

**Talk to one agent. Ship with the team.**

![A goblin courier carrying a lantern through a forest](assets/lantern.webp)

Goblins is a [skill](goblins/SKILL.md) that helps you run work across T3 Code projects and see which decisions need you.

Goblins is an independent, unofficial project for T3 Code.

## Install

Run the same command to install Goblins or update it.
A new install offers 45 companion skills, an icon, a status template and two dashboard helpers alongside Goblins.

You'll need [T3 Code](https://t3.codes/), a configured agent and [Python 3.10 or newer](https://www.python.org/downloads/).
Review the detected providers and choose `yes` to install the skills or `details` to see the files first.
Install and update leave your personal instructions alone.

**Windows · PowerShell**

```powershell
iex (irm https://github.com/fpresta0607/goblins-t3/releases/download/v0.2.4/install.ps1 -ErrorAction Stop).Trim()
```

**macOS or Linux · Interactive terminal with curl and bash**

```sh
(script=$(curl -fsSL https://github.com/fpresta0607/goblins-t3/releases/download/v0.2.4/install.sh) && case $script in *[[:graph:]]*) bash -c "$script";; *) echo 'Empty Goblins download' >&2; false;; esac)
```

These commands run the [PowerShell](https://github.com/fpresta0607/goblins-t3/blob/v0.2.4/install.ps1) or [bash](https://github.com/fpresta0607/goblins-t3/blob/v0.2.4/install.sh) installer for **0.2.4**.
You can also [download and inspect the release](https://github.com/fpresta0607/goblins-t3/releases/tag/v0.2.4) and [install it manually](GUIDE.md#preview-and-install).

## First request

In a private T3 thread, say

```text
Set up Goblins
```

No prefix is required.
Setup starts with a read-only preview and applies only what you approve.
If the skill is missing, ask the agent to read the installed file below and repeat your request.

Try **“What’s blocking this project? Show me the checks and the decisions that need me.”**

## Providers

Goblins installs into one shared skills folder plus a separate folder for Claude Code when selected.
The checks below used an explicit skill path in T3.
Automatic discovery varies by CLI version, profile and T3 settings.

| Provider | T3 session tested | If the skill is missing |
| --- | --- | --- |
| Codex | Yes | Read `~/.agents/skills/goblins/SKILL.md` |
| Claude Code | Yes | Read `~/.claude/skills/goblins/SKILL.md` |
| Antigravity | Yes | Use the shared path if the picker misses it |
| Cursor, OpenCode, fx, Kiro, Muse, Pi | Untested | Use the shared path if supported, otherwise load the file explicitly |

The [setup guide](GUIDE.md#provider-locations) covers discovery and custom profiles.
Questions use the session's native controls or plain text.

## How work moves

![You ask, managers coordinate workers, checks come back and a decision returns to you](assets/flow.svg)

1. **Ask in your project.** Keep small tasks in the thread where you started.
2. **Split independent work.** A project manager gives named workers separate jobs and links you to each one.
3. **Check the result.** The manager brings the work together and reports what passed, failed or still needs review.
4. **Decide once.** With a private inbox, managers bring choices to you there and return your answer to the right project.

<p>
  <img src="assets/question.png" width="300" alt="T3 Code demo with a private inbox asking which price matches the brief">
  <img src="assets/result.png" width="300" alt="T3 Code demo with the answer back in the project and only the draft updated">
</p>

*Two T3 Code screens with demo content. The decision changes a draft. Publishing still needs permission.*

## What setup adds

Choose the parts you want in [guided setup](GUIDE.md#what-setup-can-do).
You can work directly or pin a private **Global CEO** thread for decisions.
Ask **“Show Global CEO”** in that inbox to see what needs you, open pull requests and machine status.
You can opt into account limits and a [GitHub cost summary](GUIDE.md#private-github-usage) separately.

With Goblins loaded, type **AFK on** to hold questions and **AFK off** to catch up.
You can [reply while away](GUIDE.md#away-mode) without turning AFK off.
Typing the words works independently of T3’s skill menu.

In T3, setup can show you the optional [routing rule](goblins/routing.txt) that tells agents when to use Goblins.
It asks before adding the rule and leaves [shared, linked or edited instructions](GUIDE.md#optional-routing-in-t3) for you to review.
Manager creation and scheduled briefings each need separate approval.
T3 handles execution, worktrees, questions and approvals.

## Update

With Goblins 0.2.4 or later loaded, ask **“Is Goblins up to date?”** for a read-only check.
Say **“Update Goblins”** to review the changes before approving installation.
An approved daily briefing can mention a new release once.
It never installs updates.

If you have 0.2.2 or 0.2.3, run the current [install command](#install) first and reload Goblins.
The installer still accepts `update`.
Saved commands that name an older release still download that version.
Remove routing and instruction alias options from older scripts.
See the [upgrade guide](GUIDE.md#update-and-roll-back) for manual installs or rollback.

## Remove

To undo setup choices, tell T3 **“Undo my Goblins setup.”**
To remove managed files, open the [extracted release folder](GUIDE.md#remove-from-this-machine), review `python -B install.py --uninstall` and run

```sh
python -B install.py --uninstall --apply
```

Use `python3` on macOS or Linux if needed.
Removal keeps pre-existing skills and leaves T3 conversations, settings and schedules alone.

## Credits

Built for [T3 Code](https://t3.codes/) by SIQstack.
The bundled [AFK shortcut](companions/goblins/afk/SKILL.md) uses the same away rules as Goblins.
[Goblins design](companions/goblins/goblins-design/SKILL.md) adapts guidance from Taste Skill and VoltAgent’s awesome-design-md for websites, apps and dashboards.
The other companion skills adapt [Matt Pocock’s planning and development tools](companions/pocock/CATALOG.md) and [Theo Browne’s tstack](companions/tstack/CATALOG.md).
See the [license](LICENSE) and [guide](GUIDE.md) for attribution, optional tools and the complete setup.
