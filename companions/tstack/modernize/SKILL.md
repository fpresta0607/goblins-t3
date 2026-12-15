---
name: modernize
description: Assess an aging PR against its current base on request. Rebase locally only when the user authorizes that branch update.
---

# Modernize

Verify the repository, intended base, task branch and owner.
Read the live PR, reviews and diff with T3 `pull_request_read`.
Record the original head, current base SHA and divergence point.
Check for uncommitted work, other writers and any active Git operation.
Keep the assessment read-only if evidence or ownership is unclear.

Compare the original goal with changes on the base since divergence.
Check for a replacement fix, removed behavior, moved code, schema changes and new assumptions in callers.
Recommend retiring obsolete work with evidence, or describe the smallest redesign if the goal still matters but the implementation no longer fits.
Stop before changing the branch in either case.

If the design still fits, confirm explicit authorization for a local rebase and verify a clean, exclusive task branch at the recorded head.
Never rewrite a shared or protected branch or disturb another person's changes.
Rebase only onto the verified base.
Pause for conflicts that change intent and explain the decision needed.
Compare the old and new commit ranges with `git range-diff`, inspect the final diff and rerun relevant tests.
Check whether the source or base moved during verification.

Report the PR link, old and new revisions, evidence, remaining risks and recommended next action.
Keep changes local.
Do not push, force-push, merge, close, retarget, comment, adjust settings or bypass project gates.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/modernize/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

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
