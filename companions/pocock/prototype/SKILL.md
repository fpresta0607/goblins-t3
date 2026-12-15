---
name: prototype
description: Use when a design question needs a small experiment to compare behavior, states or interface variants.
---

# Answer one question with a prototype

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

State the question, competing answers and observation that would settle it.
If a worked example is sufficient, show it in chat.
Otherwise use only an authorized local workspace and existing tools.
Keep the experiment clearly separate from production behavior.

For logic, start with synthetic state and show the input and resulting state after each action.
For an interface, compare variants on the same task and data, including a failure or empty state.
For example, try recovering a removed item with immediate undo and with a confirmation step.

Keep changes in memory where possible and avoid real services, persistence and new dependencies.
Check that the comparison is repeatable.
Report the observation, limits and decision still needed.
Leave shipping, deleting or integrating the prototype to separate instructions.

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
