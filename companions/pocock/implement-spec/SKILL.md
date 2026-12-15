---
name: implement-spec
description: Use when the user requests implementation of an approved specification spanning related outcomes or tickets.
---

# Implement a specification in dependency order

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Verify the project, current revision, local changes, requested scope and approved specification.
Read applicable instructions and checks.
Map each acceptance criterion to work, prerequisites and a way to demonstrate it.
When there are no tickets, derive the smallest useful sequence in chat.

1. Select an outcome with satisfied prerequisites.
   Flag missing inputs, dependency cycles or conflicts and continue unblocked work.
2. Work in the current checkout by default.
   For explicitly authorized parallel work, follow the existing T3 workflow and verify distinct ownership, isolated worktrees and starting revisions.
3. Exercise the public behavior with a failing check, make the smallest scoped change and rerun it.
   Verify the combined result before unblocking dependent work.
4. Review the final diff against both the requirements and project standards.
   Run the project's required tests and checks on the integrated revision.

Report each outcome with evidence, remaining gaps and the status of required independent review.
A passing build does not grant approval.
Leave commits, merges, tracker changes, publication and cleanup outside this process unless separately authorized.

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
