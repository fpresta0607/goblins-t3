---
name: codebase-design
description: Use when a module interface leaks complexity, callers duplicate rules or a behavior is hard to test.
---

# Design an interface around a real caller

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Trace one important use case from the caller to the result.
List everything the caller must know, including ordering, configuration, failure modes and invariants.
Imagine removing the module and identify which decisions would spread across callers and which would disappear.

Sketch two possible interfaces around the same behavior.
Compare caller effort, location of changes, error handling and what a test can observe.
For example, let a booking operation own capacity checks and reservation instead of making each caller coordinate both.
Show how a competing booking would fail through that interface.

Keep implementation details private.
Introduce a replaceable dependency only for a concrete variation.
Recommend the simpler option that contains the rule, identify a migration risk and state how to test it.
Stay at design level unless implementation was requested.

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
