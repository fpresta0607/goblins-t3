# Shipping

The `goblins-ship` workflow takes one change from brief to live for any project.
It builds, waits for the GitHub checks, has the fresh chats review the work that [Review](review.md) asks for, asks for the owner's yes where the settings require it, merges exactly the reviewed commit, deploys and checks the live result.
Right before the merge it reads everything from GitHub again and merges only a reviewed commit with green checks and permission.
Check for a project go-live hold and apply any [autopilot](away.md#autopilot) limits before starting or continuing a run that can merge or deploy on its own.
Hold if the run cannot enforce the limits or stop before a blocked step.
Never turn an autopilot decision into the owner's merge signal.
Project facts belong in the settings file or the brief, never in the workflow file.

## Settings

`~/.goblins-ship.json` holds one block per project.
Write it only with the owner's yes.
A project's block also allows the flow to push that project's work branch, named `work/<topic>`, and open its pull request, so say so when asking for that yes.

```json
{
  "accounts": [{ "instanceId": "<provider id>", "model": "<model>", "small": "<cheapest model>" }],
  "projects": {
    "example-shop": {
      "folder": "<T3 project id or folder>",
      "repository": "owner/example-shop",
      "manager": "<manager thread id>",
      "merge": "ask",
      "deploy": "automatic",
      "live": { "page": "https://shop.example/" }
    }
  }
}
```

| Setting | Meaning |
| --- | --- |
| `accounts` | The accounts the flow may use, [chosen by usage](#which-account-works). |
| `folder` | The project's T3 id, or its folder exactly as T3 lists it. |
| `builder`, `reviewer` | Optional account for that role, written like an entry of `accounts` and used as given. An urgent run can still move it. |
| `never` | Providers, such as `["codex"]`, or accounts by ID that the project must never use, on top of what `never_move_to` in `~/.goblins-fallback.json` keeps it off, which the flow always follows. The ID `work` also covers `work_mail`. A run stops if nothing says which provider an account is on: give its `driver` in that file. |
| `base` | Branch to merge into, `main` when left out. |
| `merge` | `"allowed"` merges after a passed review. Otherwise, or when no GitHub check ran, each commit needs a yes. |
| `deploy` | `"automatic"` when a merge publishes by itself, `"release"` when it waits for a release, or the exact deploy instructions. |
| `live.page` | Public site to open and photograph at phone and desktop width. |
| `live.commit` | Public address returning the current commit or version. |

The address can return one identifier as plain text or a JSON string, or a JSON object with a top-level `commit` or `version` string.
For example, `{"version":"1.4.0","pendingVersion":"1.5.0"}` still means 1.4.0 is live.
Use 7 to 40 hexadecimal digits for a commit.
The version must match the deploy's report exactly and can contain letters, digits, dots, underscores, plus signs and hyphens.
Use the `version` field if the version looks like a commit.
A version alone proves a change only if the address showed a different version before the merge.
When both fields are present, they must agree with the merge and any version the deploy reported.
Keep the answer within 20,000 characters.
Without `live`, a run ends as "Merged, not proven live".

### Which account works

A named `builder` or `reviewer` is used as given.
Otherwise the account with the most room at the start of a run builds, chosen as in [Order](fallback.md#accounts).
The reviewer's account is chosen when the review opens, with the usage of that moment, because a build can take hours.
An account with room of a provider the builder has not worked on comes first, then the one with the most room, also of the same provider.
Only when none has room does the review go to another provider and wait for the reset there if needed.
Usage is read once for each choice, by `fallback.py` in `~/.agents/skills/goblins` or else `~/.claude/skills/goblins`, and an account it cannot read counts as unknown.
A last resort it cannot read is chosen only if the project has no regular account it may use.
An account `~/.goblins-fallback.json` does not name with its `driver` is chosen only if it names none of them, and without that file the first one does both.
The question for the merge says when builder and reviewer worked on one provider.
Never move a chat of a run by hand, also not to an account the project may use, because that ends the run.
Before each message the run reads the rules again and then looks where the chat is, and after each turn, also one that broke off, it looks there once more.
An urgent run also looks there right before each move of its own.
After a move of its own that T3 confirmed too late it looks once more, goes on if the chat arrived and tries the next account if it did not.
It ends if the project may no longer use the account, if the chat was moved or if one of the two cannot be read.
A deploy that was done by then is named as done.
The command it uses shows where a chat is now, not on which account a turn ran, so nobody notices a chat that was moved and moved back between two looks.
The look is seconds old when the message or the move goes out, and a move or a new rule after it counts only from the next look.
A message to you waits instead while `never_move_to` keeps the project off your own chat's provider, or while the run cannot tell, so have the owner move your chat or repair the list.
The chats are settled at the end on the first allowed account with room, with its `small` model.

### Who checks a run

Each role is a chat of its own, and they work one after the other, never at the same time.
None sees another's points before the first fix.

| Role | When | Account |
| --- | --- | --- |
| Plan checkers | Two, before any code, only in a run that starts as risky | The reviewer's and the builder's |
| Reviewer | Every run, and later the recheck of every point and every changed line | As above |
| Breaker | A risky run, also one that became risky by its size | The builder's |
| Screen reviewer | The builder or the reviewer says that a person sees the change on a screen | The reviewer's |
| Proof checker | A disputed point with a failing case is about to come to you | The builder's |

What the plan checkers find missing goes into the builder's brief.
A choice only the owner can make comes to you as a question before the build.
Answer **Go on** with the answer to each choice as the reason, or **Stop**, and ask the owner first where the choice is the owner's.
A result counts only if it names all 40 characters of the commit it was asked to check, and a chat that names another or shorter one is asked once more.
The proof checker repeats the steps, and the question about the point tells you what it saw or that nobody repeated them.
If a plan checker, reviewer, breaker or screen reviewer cannot work or did not check the right commit when asked twice, the run stops as “Not reviewed” with the points found so far.
After **Change** every needed role reviews again.
The question for the merge and the ending name each role with its provider.
At the end the flow adds one line about the run to `~/.goblins-reviews.jsonl`, described under [Record](review.md#record), and tells you if it could not.

## Install, update or remove

Ask the owner first, and say that step chats run with full access.
Workflows must be on under **Settings > Labs > Workflows**, and `gh` must be signed in.
For a first install, copy `workflows/goblins-ship.ts` from this skill's folder into `~/.t3/workflows/`.
To update, wait for all `goblins-ship` and `goblins-ship-tell` runs to finish.
Before replacing the copy, compare it with the original from the previously installed release to check for local edits.
If you find local edits or are unsure, stop and keep the copy.
Then resolve any differences with the owner before replacing it.
To remove it, wait the same way, then delete the copy and, with the owner's yes, the settings file.

## Run it

Use the program path in `T3CODE_CLI_PATH` where these examples say `t3`.
Add `--json` for output you read yourself.

| Task | Command |
| --- | --- |
| Start | `t3 workflow start goblins-ship --key <new key> --input '{"project":"example-shop","title":"<public title>","brief":"<ask and checks>","files":["app/cart"]}'` |
| Read | `t3 workflow show <run>` |
| Answer | `t3 workflow signal '{"choice":"Merge"}' --run <run> --wait <question>`, with `"reason":"<words>"` beside the choice for **Change** and **Go on** |
| Cancel | `t3 workflow cancel <run> --reason "<why>"` |

Broken settings refuse the start with the reason, and the manager gets it as a message when the file still names one.
If T3 finds no project with a chat for the project's `folder`, that message names only the entry to repair.
Only the title and the builder's first summary become public with the pull request.
One with a private path is left out whole, and such a title becomes "Update".
The flow cannot recognize a client's name, so keep names out of the title and the brief.
An open security point belongs in the brief, never in the title.
For a screen the brief starts with the three lines under [Review a screen](SKILL.md#review-a-screen-before-the-owner-sees-it) and quotes the rules for its [text](review.md#text-on-a-screen), because the flow does not contain them.
The notes of the reviewers and the test results come to you only.
`files` lists files and folders the run may change.
An empty list means the whole repository, and runs with shared files take turns.
Add `"branch":"<name>"` to go on with an existing branch, and `"urgent":true` only for a client launch or a broken live site.
An urgent run takes the next allowed account when one runs out, a last resort after the others and even if it cannot be read.
It never moves a chat that a person moved first, and ends instead.
A builder and a reviewer that started on different providers never move to one the other has used, as far as `~/.goblins-fallback.json` or the account ID names the provider.
Any other run waits for the reset and continues the same chat, so start nothing in its place.
Add `"size":"small"`, `"normal"` or `"risky"` as [Review](review.md) describes, and any other word refuses the start.
Without it a run is normal.
An installed copy of the flow that does not contain the word `risky` is older, ignores the size without a word and has only one reviewer.
Then update it first, or bring in the missing roles by hand.
In a small run the reviewer works with low effort if its account names an effort.
Before each review the flow counts the changed lines on GitHub, and more than 1,000 make the run risky from then on.
Put a design the owner has not chosen yet on a card before the run starts, because a run builds a chosen design and never asks about it.

Every ending and every wait for a yes, a decision, usage, files or its turn to merge or deploy sends you one message.
Route a merge question through [Away mode](inbox.md#away-mode) while away, otherwise show the owner a card.
Pass on the owner's answer for that commit only.
**Change** sends a new ask back to the builder.
**Hold** ends the run and keeps its branch.
An ending because the builder ended early names the branch with anything it pushed.
A problem the deploy named although it was done stands in the ending too.
During autopilot, choose only **Fix** or **Stop** for a blocking finding, even one without a failing case.
Autopilot also requires a fresh independent pass on the exact head before merging or deploying if a manager already overruled a blocker.
Each point has a number and the role that found it.
The builder rejects a point by its number with the reason, and one the reviewer does not mention in a recheck stays open.
A point of the breaker or the screen reviewer that the reviewer calls wrong, or calls solved although the builder rejected it, comes to you.
Outside autopilot, decide a disagreement between them yourself with **Fix**, **Accept** or **Stop**.
Never accept a point about removing something the owner chose on your own: ask the owner first.
What you accept holds for that commit only, so after a new commit a point that still applies comes to you again.
A question about open points or the merge is sent only once GitHub says that its pull request is open, and closes by itself when that is merged or closed elsewhere.
A question about a pull request waits for that without a limit, also when your chat is gone.
While a message cannot reach you, the title of its `goblins-ship-tell` run changes to “Not delivered yet” after about an hour and says why and what to do, so look there when a run stays silent.
The owner's question names each point you accepted, and a conflict or a failed check must clear whatever you answer.
A blocking point without a failing case, such as a security worry, comes to you as its own question, and nothing merges until you answer each one.
The reviewer's other notes come to you too and stop nothing.
To change the ask earlier, cancel the run and start one with the amended brief and the same `branch`.
At the end the flow settles its own chats and keeps the run's files reserved until that is done.
Save the unsaved work the message names, and check any chat it could not read.
A paused run sends nothing, so the recovery check looks for paused runs.
