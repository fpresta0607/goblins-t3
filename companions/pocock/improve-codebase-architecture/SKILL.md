---
name: improve-codebase-architecture
description: Use when the user requests an architecture review or wants to find costly changes across modules.
---

# Find a refactor worth doing

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Start with the named area or inspect local history for a repeated change.
Read relevant decisions and trace one concrete behavior through callers, modules and tests.
Collect evidence where a single rule spreads across files or callers must coordinate hidden details.

For each candidate show the current path, a simpler proposed path and what becomes easier to verify.
For example, compare three screens computing their own totals with three screens reading one pricing result.
Ask what removing a layer would shift onto callers.
Flag tradeoffs, migration cost and conflicts with prior decisions.

Rank by recurring cost, confidence and ability to preserve behavior.
Recommend one candidate with a public behavior test, or explain why the current design is reasonable.
Present the comparison here and wait for a choice before planning edits.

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
