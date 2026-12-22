# Shipping

The `goblins-ship` workflow takes one change from brief to live for any project.
It builds, waits for the GitHub checks, has a fresh chat review the work, asks for the owner's yes where the settings require it, merges exactly the reviewed commit, deploys and checks the live result.
Project facts belong in the settings file or the brief, never in the workflow file.

## Settings

`~/.goblins-ship.json` holds one block per project.
Write it only with the owner's yes.

```json
{
  "accounts": [{ "instanceId": "<provider id>", "model": "<model>" }],
  "projects": {
    "example-shop": {
      "folder": "<project folder>",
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
| `accounts` | The accounts in order. The first allowed one builds and reviews. |
| `builder`, `reviewer` | Optional account for that role, written like an entry of `accounts`. |
| `never` | Provider ids the project must never use, for example `["codex"]`. |
| `base` | Branch to merge into, `main` when left out. |
| `merge` | `"allowed"` merges after a passed review. Anything else asks for each commit. |
| `deploy` | `"automatic"` when a merge publishes by itself, `"release"` when it waits for a release, or the exact deploy instructions. |
| `live.page` | Public site to open and photograph at phone and desktop width. |
| `live.commit` | Public address whose answer names the merged commit or the deployed version. |

Without `live`, a run ends as "Merged, not proven live".

## Install, update or remove

Ask the owner first, and say that step chats run with full access.
Workflows must be on under **Settings > Labs > Workflows**, and `gh` must be signed in.
Copy `workflows/goblins-ship.ts` from this skill's folder into `~/.t3/workflows/`.
To update, wait until no `goblins-ship`, `goblins-ship-tell` or `goblins-ship-watch` run is unfinished, then replace the copy.
To remove it, wait the same way, then delete the copy and, with the owner's yes, the settings file.

## Run it

Use the program path in `T3CODE_CLI_PATH` where these examples say `t3`.
Add `--json` for output you read yourself.

| Task | Command |
| --- | --- |
| Start | `t3 workflow start goblins-ship --key <new key> --input '{"project":"example-shop","title":"<public title>","brief":"<ask and checks>","files":["app/cart"]}'` |
| Read | `t3 workflow show <run>` |
| Answer | `t3 workflow signal '{"choice":"Merge"}' --run <run> --wait <question>` |
| Cancel | `t3 workflow cancel <run> --reason "<why>"` |

Read the run once right after the start, because broken settings stop it before it can reach you.
The title and the builder's summary become public with the pull request.
`files` lists files and folders the run may change.
An empty list means the whole repository, and runs with shared files take turns.
Add `"branch":"<name>"` to go on with an existing branch, and `"urgent":true` only for a client launch or a broken live site.
An urgent run takes the next allowed account when one runs out.
Any other run waits for the reset and continues the same chat, so start nothing in its place.

Every ending and every wait for a yes, a decision, usage or files sends you one message.
Take a merge question to the owner as a card and pass on the answer for that commit only.
**Change** sends a new ask back to the builder.
**Hold** ends the run and keeps its branch.
Decide a disagreement between builder and reviewer yourself with **Fix**, **Accept** or **Stop**.
To change the ask earlier, cancel the run and start one with the amended brief and the same `branch`.
At the end, save the unsaved work the message names, then settle the chats it lists with `t3_thread_organize`.
A paused run sends nothing, so the recovery check looks for paused runs.
