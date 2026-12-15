---
name: wizard
description: Use when the user needs a manual checklist for a procedure with human-only steps or approvals.
---

# Guide a manual procedure in chat

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Provide guidance only.
Establish the goal, starting state and observable end condition.
Use verified instructions for the relevant version and flag uncertain steps.
Keep authentication, secret entry and decisions in their original controls.

Number the stages in dependency order.
For each stage identify the responsible person, action, expected non-sensitive result and what to do if the result differs.
Call out any irreversible effect before the action and describe a safe stopping point.
For example, verify the target workspace name before asking the owner to review a change.

When walking through the procedure interactively, wait for each required confirmation.
Accept status only and never request secret values, private screenshots or logs.
Finish with verified and outstanding steps.
Do not generate or run scripts, change settings, provision services or grant approvals.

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
