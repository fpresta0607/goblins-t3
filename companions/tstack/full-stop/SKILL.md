---
name: full-stop
description: Prepare a change for human merge review by default when the user authorizes a push or PR. Exclude rhetorical emphasis and local-only work.
---

# Full Stop

Identify the repository, intended base, task branch and exact publication request.
A push alone permits no PR creation, and a request for a draft stays a draft.
For local-only work, stop after local verification before any push, PR or external write.

Inspect the complete scoped diff and isolate unrelated work.
Reproduce the intended behavior, retain regression coverage and run project checks.
Before publishing, verify the destination and ensure no automatic merge or queue could land the change.
If one is active or its state is uncertain, pause publication and report the risk without changing its settings.
Check for an existing PR before a normal task branch push or PR creation.
Never push to the default branch.
T3 `pull_request_create` can push the branch and links the PR, so verify both actions are authorized before calling it.
Use `pull_request_update` only for requested changes.
After pushing to an existing PR, immediately link its full URL with `link_pull_request`.
For a push alone with no PR, report the remote branch, verified SHA and checks and stop.

Read the live PR with `pull_request_read` and match its head SHA to the tested revision.
Check base currency, conflicts, draft status, required CI, approvals, human requests and bot findings.
Verify findings against the code and repeat proof after any authorized fix.
Recheck changed heads or bases before claiming readiness.
Verify that the PR remains open, unmerged and outside any queue with auto-merge off.
Treat incomplete checks or review data as gaps.
Report the link, SHA, readiness, verification gaps, migration impact, rollback and remaining approvals.
Leave the merge decision to the human.
Never merge, enqueue, enable automatic merging or delegate those actions.

Only the parent may use T3 `watch_pull_request` for an actual authorized wait on checks or reviews, then end the turn.
Use one watch per PR, with no polling or duplicate automation.
Use `unwatch_pull_request` before handback.
If unavailable, report the limitation.

Follow native permissions and project gates.
This workflow never authorizes overrides, bypasses, force-pushes, deployment, spending or migrations.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/full-stop/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

<details>
<summary>License</summary>

MIT License

Copyright (c) 2026 Theo Browne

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
