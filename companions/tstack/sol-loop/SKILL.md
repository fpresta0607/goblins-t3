---
name: sol-loop
description: Run a bounded independent code review when the user requests Sol Loop and authorizes independent review. Exclude ordinary self-checks.
---

# Sol Loop

Record intent, base SHA, current head, scoped working changes including new files, and initial test results.
Use at most three rounds unless the user specifies a different finite limit.
Respect any tighter cost, time or iteration constraint.

Verify explicit authorization for delegation, the reviewer, provider and material to share.
Keep local-only material local and exclude secrets and transcripts.
Confirm the authorized reviewer can independently inspect this exact change.
Use Sol only when available and authorized, or the alternative explicitly selected by the user.
If unavailable, report the gap without substitution.
Follow native delegation rules and check `orchestrator_capabilities` before the first T3 delegation.
Do not launch top-level chats or change providers on failure.
Start one fresh read-only reviewer per round, including every recheck.
Use a new `delegate_task` for delegated reviews, never a message to a previous reviewer.
Forbid edits, nested delegation and publication.
Provide a fresh scoped brief with evidence, changed paths, disputed findings and outstanding questions.
Request reproducible failures with locations and impact.

Validate each claim yourself.
Make only authorized local fixes, add regression coverage and rerun relevant checks.
Require a fresh review of any changed behavior before claiming independent verification.
Stop on a verified clean round, stalled progress, scope expansion or exhausted budget.
Report the reviewed revision, reviewer, rounds, proof and remaining disagreements.
An incomplete review carries no approval.
Keep all work local apart from authorized review access, with no push, PR or external write.

Follow native permissions and project gates.
This workflow never authorizes overrides, bypasses, force-pushes, deployment, spending or migrations.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/sol-loop/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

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
