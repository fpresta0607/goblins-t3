---
name: pr
description: Use when a pull request description or review needs evidence, a test plan and a rollback assessment.
---

# Draft a pull request for reviewers

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Check the intended base, current revision, actual diff and project template.
Distinguish changes in the proposed revision from local work still outside it.
Draft a short title and body in chat using the repository's format.

- **Purpose**. State the user impact and the behavior that changed.
- **Evidence**. Pair the before and after observations with the same input, test or demonstration.
  Mark missing observations and checks that have not run.
- **Test plan**. Give reproducible steps, expected results and relevant failure cases.
- **Risk and rollback**. Identify affected users and systems, reversibility, recovery steps and residual effects.

For example, reverting an email template only affects future messages.
Identify any separate recovery needed for messages already delivered.
Use only verified, shareable references and exclude private data or logs.
Report CI, independent review and approval separately for the current revision.
Do not push, open, edit, approve or merge a request as part of drafting.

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
