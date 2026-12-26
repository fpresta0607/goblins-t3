## Remove finished work copies

Once the result is delivered and its pull request merged or rejected, the manager removes its own finished work copies in the same step as settling.
Take the path of its own threads and workers, and of every running or waiting thread, from `worktreePath` in `t3_thread_read`, because `t3_thread_list` does not return it.
Run `python -B "<installed skill>/fallback.py" leftovers ~/.goblins-inbox.json <project folder> --copy <own copy> --busy <path in use>`, repeating `--copy` and `--busy` as needed.
It removes a copy only when `cleanup` is true in that record and the copy is clean with no hidden changes or submodules, every commit at its head, in its history and in its own refs is on a live GitHub ref, no chat or program works in it or holds a file open there, and its ignored files are only rebuildable output such as `node_modules` or `.next` with no secrets inside.
Such a copy goes even when its work is not live or unclear, because its branch on GitHub holds the work and `unshipped` keeps listing it, while anything not on GitHub keeps the copy.
`unshipped` lists only local branches, so a copy no local branch points at goes only when its work is live.
It looks again just before removing and reads GitHub's refs again just before each removal, so a copy that changed or whose branch left GitHub since the plan stays.
Where other users' programs could not be checked, the plan says so.
An uncommitted link inside the copy to a folder outside it goes first, only the link and never its target, then `git worktree remove`, never `--force`.
Anything in doubt stays, named with its reason, and with `cleanup` off the check only lists.
If git could remove a copy only in part, the check says so with its path, so report it for removal by hand.
Never delete a work copy any other way.
The harness's own session temp folders, such as `/tmp/claude-<uid>` on Linux, are never removed: the daily briefing names their size in one line per machine where helpers ran, measured read-only by a helper on that machine, and removing them comes in a later release.
End the report with one line: freed, skipped and why, such as “Cleanup: freed 2.1 GB from 2 copies, kept 1 with unsaved changes.”

### Built, not live

`python -B "<installed skill>/fallback.py" unshipped <project folder>` gives each local branch tip one of three answers.
It changes no branch, file or setting, and its merge test leaves only temporary git objects that nothing points to, which git's own cleanup removes.

| Answer | When |
| --- | --- |
| Live | The tip is in the default branch, is exactly the head of a merged pull request, or merging it into the default branch would change nothing. |
| Not live | It merges cleanly and would change something. |
| Unclear | It conflicts, has commits after its merged pull request's head, or cannot be checked. |

A tip in or under an open pull request's head counts as in that pull request, and a branch name never counts.
Only pull requests into the default branch count, so a stacked one into another branch changes no answer.
Not live names whether the tip is only on this machine or pushed to GitHub on no train.
Unclear is never called live and never called forgotten, and stays listed until the owner says it landed as a commit or was replaced, recorded for exactly that tip with `fallback.py mark <project folder> <tip> landed as <commit>` or `replaced by <what>`.
A landed as commit must be on this machine and in the default branch.
A tip that moves is unclear again.
A repository with SHA-256 commit IDs cannot be marked, so its unclear branches stay listed.
It also lists stashes, tags not on GitHub and work copies with uncommitted or untracked files or commits on no branch, reads pull requests with the GitHub CLI and says when it could not.
Report what it lists as “built, not live”, never as done, and keep every one of them until it is live or the owner drops it.

### What stays and for how long

| What | Kept | Then |
| --- | --- | --- |
| Work copy | Until its result is delivered and merged or rejected | Its manager removes it when settling, as above. |
| Build output, test browsers and scratch | Until the worker's final report | The worker removes its own before reporting, with the `.pytest_cache`, `.ruff_cache` and `.mypy_cache` its own tools made in its own work copy during this task. One that was there before, or where it is not sure, stays and is named in its result. |
| Proof and screenshots | Until the decision plus 7 days | Remove only proof you made that no open review points at. |
| Raw files of a project with its own storage | Move them there | Delete the local copy only after `fallback.py compare <local folder> <storage folder>` reports every file the same, which it refuses for two names of one folder. |

If the compare check lists a missing or changed file, keep the local copy and report it.
Never touch chats, transcripts, memory, client files, backups, credentials, unsaved work or work only on this machine.
Chat history follows T3's and the provider's own limits.
T3's 7 days is settling, which deletes nothing.
