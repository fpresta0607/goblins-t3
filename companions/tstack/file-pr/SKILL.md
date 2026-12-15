---
name: file-pr
description: Draft or open a specific pull request when the user asks to prepare or file one. A push or a request for wording alone does not authorize publication.
---

# File PR

Verify the repository, source branch, head SHA, destination and requested draft status.
Use T3 `pull_request_list` and `pull_request_read` to check for an existing PR for that branch and base.
Report a match instead of creating a duplicate.
Editing an existing PR needs its own authorization.

Inspect the full diff against the intended base and distinguish committed changes from local edits.
Check project instructions, the PR template, required tests and evidence for the proposed head.
Use a short title that explains the outcome.
Start the body with the original problem and its impact, then explain the fix, verification, remaining gaps, risks and rollback.
Keep private details, transcripts and credentials out of the title, body and attachments.
Include only required, verified and authorized attribution.

For local-only work or a drafting request, return the proposed title and body in chat.
Before publication, confirm permission for the target PR and any push and verify all required pre-publication checks passed.
Never push to the default branch.
Pause if the branch moved, contains unrelated work or could land automatically through a queue or auto-merge.
Treat unknown publication risks as blockers.
Never force-push, bypass checks or change merge settings.

T3 `pull_request_create` can push and links the PR automatically.
Use it only with the verified head branch, base and requested draft state.
If it returns an existing PR or the outcome is uncertain, inspect the live state before doing anything else.
Read back the link, head SHA, base and draft status and report discrepancies.
Do not add comments, request reviews, merge or start monitoring just because a PR was created.

Original local guidance informed by [Theo Browne's tstack skill](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/skills/file-pr/SKILL.md) ([MIT license, copyright 2026 Theo Browne](https://github.com/t3dotgg/tstack/blob/b4260d887cf22bd26617cdf86847138577d46414/LICENSE)).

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
