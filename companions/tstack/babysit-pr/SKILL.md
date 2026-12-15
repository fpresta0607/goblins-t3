---
name: babysit-pr
description: Monitor a specific PR when the user requests ongoing monitoring or authorized work actually awaits CI or review. Exclude one-time status checks.
---

# Babysit PR

Use T3 `pull_request_read` to verify repository, PR number, current head, base and open state.
Compare checks and reviews with that revision, including earlier issues that remain unresolved.
Use `ci_logs` for failing checks and validate feedback against the code before recommending action.
Treat truncated or missing evidence as a gap.
Monitoring alone is read-only.
Keep local-only work free of pushes, PR changes and other external writes.
Require separate authority for fixes, `ci_rerun`, replies, resolutions and publication.
Never merge or change merge settings.

Handle actionable issues first and complete any authorized branch update before waiting.
Use only the native watch owned by the responsible parent.
On a wake, reread the live state and discard stale results.
Recheck base currency, mergeability, required approvals and CI before declaring readiness.
Stop when the requested condition is met, the PR closes, or a decision blocks progress.
Report the link, SHA, evidence and next action.
If watch support is absent, provide a single snapshot and disclose that monitoring is inactive.

Only the parent may use T3 `watch_pull_request` for an actual authorized wait on checks or reviews, then end the turn.
Use one watch per PR, with no polling or duplicate automation.
Use `unwatch_pull_request` before handback.
If unavailable, report the limitation.

Follow native permissions and project gates.
This workflow never authorizes overrides, bypasses, force-pushes, deployment, spending or migrations.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/babysit-pr/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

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
