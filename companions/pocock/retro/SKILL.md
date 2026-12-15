---
name: retro
description: Use when a completed task or observed failure warrants a retrospective on the development process.
---

# Choose one improvement from evidence

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Use the current task and authorized project evidence.
Avoid session archives, private logs and unrelated work.
Compare the expected path to what happened and locate the first avoidable delay, missed check or misunderstanding.

Inspect the existing checks, project guidance and review process before proposing additions.
For mechanical mistakes prefer a reliable check.
For a judgment problem identify the missing decision rule.
For discovery problems point to the authoritative source.

Recommend one improvement with the observed cost, likely cause, smallest change and a way to prove it works.
For example, if a broken example passed review, test whether the existing docs check actually includes that example.
If the evidence is inconclusive, name what would distinguish the possibilities.
Keep recommendations here by default and leave instructions, automation and permissions unchanged.

## Report a Goblins issue

During a run, retro or update, offer a public report to `fpresta0607/goblins-t3` only for a defect or clear improvement in Goblins itself.
Keep local-only work and declined reports offline.
Write from safe generic facts only, never by editing a transcript.
Describe what happened (`happened`), expected behavior (`expected`) and reproduction steps (`steps`).
The only optional facts are Goblins version (`goblins-version`), T3 version (`t3-version`), OS (`os`) and provider (`provider`).
Omit unknown versions and use only public product names.
Exclude project and client names, code, paths, thread links, logs, transcripts, accounts, secrets and attachments from titles, bodies, searches, comments and links.
If a safe description or reproduction is impossible, refuse before any search, link or post.

Prefer native issue tools scoped to the verified public repository, then authorized, signed-in `gh` targeting it explicitly.
Search open issues first using generic terms and compare symptoms (`happened`) and reproduction (`steps`) even when titles differ.
If search is unavailable, require a manual duplicate check.
Apply the first matching row before each action.

| Condition | Open match | Verified no match |
| --- | --- | --- |
| Local only or declined | Stop | Stop |
| No safe reproduction | Refuse | Refuse |
| Private details present | Rebuild | Rebuild |
| Delivery uncertain | Reconcile | Reconcile |
| Search incomplete or ambiguous | Hold | Hold |
| Nothing new to add | Stop | Stop |
| Native gate blocked | Hold | Hold |
| No writer | Draft | Prefill |
| Exact approval | Comment | Create |
| Setup opt-in in scope | Comment | Create |
| Otherwise | Ask | Ask |

By default show the destination and exact sanitized title and body or proposed comment and ask before posting.
Only a current, explicit Goblins setup opt-in for safe reports in scope can replace that question.
Recheck the match, authorization and all native gates before writing.
Changed text or destination invalidates one-time approval.
Add only new facts to a match and verify delivery before any retry.
Without a writer, offer the draft comment for the match or a prefilled form for a verified new issue.
Append `title` and the field IDs above to `https://github.com/fpresta0607/goblins-t3/issues/new?template=goblins.yml`, URL-encoding each value separately.
If that form is unavailable, use the new-issue URL without a template and encode only the safe title and body.
Check the decoded values against the safe draft and leave submission to the owner.

Adapted from [Matt Pocock’s skills](https://github.com/mattpocock/skills/tree/665a2d04a818b88e57e5f535f958794134857c25/skills).

<details>
<summary>License</summary>

MIT License

Copyright (c) 2026 Matt Pocock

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
