---
name: tdd
description: Use when an approved feature or bug fix should be developed test-first through observable behavior.
---

# Build one behavior at a time

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Find the public interface that a real caller uses and the nearest project test pattern.
Identify an expected result from an agreed example or requirement.
For example, an empty search returns no matches and leaves existing filters intact.

1. **Red**. Write one focused test with known input and an independent expected result.
   Run it and confirm it fails on the missing behavior.
   Investigate an unexpected pass or setup failure before changing production code.
2. **Green**. Implement only what the example requires.
   Rerun the test and related checks.
3. **Review**. Simplify within scope while the checks pass.
   Add the next meaningful boundary or failure case.

Simulate external dependencies using their documented behavior.
Avoid assertions on private calls or internal storage.
Finish with the applicable project checks and report what remains untested.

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
