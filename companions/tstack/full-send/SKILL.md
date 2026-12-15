---
name: full-send
description: Merge a specific PR only with explicit user authorization covering that target and all required gates. A slogan or general shipping request is insufficient.
---

# Full Send

Bind the human decision to the repository, PR, destination, reviewed scope and any revision limits.
If local-only, stop before any push, PR or external write.
Without a matching merge decision, report readiness and leave the PR open.
Honor any required separate approval step.
Merge permission alone grants no edits, push, PR creation or review disposition.

Use T3 `pull_request_read` to inspect the live diff, head and base against the approved change.
Check all pages of checks and feedback and confirm required approvals independently of CI.
Confirm the PR is open, ready for review, current with its base and mergeable.
Require proof of intended behavior, all required checks passing, completed required reviews and approvals, and no outstanding requested changes or unresolved blocking findings.
Check migration impact, rollback feasibility and external effects before proceeding.
Stop for incomplete evidence, unexpected effects, scope drift, auto-merge or a required or active merge queue.
Refresh all evidence after changes and obtain renewed approval if the decision no longer covers the revision.

Immediately reread the target and gates.
Use T3 `pull_request_merge` for that PR alone with `expectedHeadSha` set to the verified head and the repository's permitted merge method.
Leave `auto` and `stack` off.
Do not enable auto-merge, enqueue or merge a stack.
On mismatch or refusal, reassess without retrying blindly.
Confirm the merged state and resulting commit from the host before reporting success with the link and proof.

Only the parent may use T3 `watch_pull_request` for an actual authorized wait on checks or reviews, then end the turn.
Use one watch per PR, with no polling or duplicate automation.
Use `unwatch_pull_request` before handback.
If unavailable, report the limitation.

Follow native permissions and project gates.
This workflow never authorizes overrides, bypasses, force-pushes, deployment, spending or migrations.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/full-send/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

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
