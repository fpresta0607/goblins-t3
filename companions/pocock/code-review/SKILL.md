---
name: code-review
description: Use when the user wants a diff, branch or work in progress reviewed against requirements and project standards.
---

# Review the change from two perspectives

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Identify the base, exact revision and whether local changes are in scope.
Check the comparison and include relevant new files.
Resolve an ambiguous base before judging the diff.
State when the diff is empty or evidence is unavailable.

Review the same change twice.

- **Specification**. Trace each requested behavior to the changed path and a check.
  Look for missing cases, regressions and unrequested behavior.
  If no specification is available, identify the limits of this pass.
- **Standards**. Compare the change with project rules, surrounding interfaces and test conventions.
  Distinguish documented violations from matters of judgment.

Report concrete findings by impact with the affected location, triggering condition, consequence and suggested verification.
For example, an early return might skip cleanup only on a second attempt.
State remaining coverage gaps even when no defects surface.
Keep the review read-only and distinguish self-review from independent approval.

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
