---
name: writing-for-agents
description: Use when the user asks to write or review an agent skill, project instructions or a reference for agents.
---

# Write instructions an agent can verify

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Identify the task, a concrete failure to prevent and a result the reader can check.
Read existing instructions first.
Place durable project facts in the narrowest relevant location and keep optional detail behind a clear trigger.

For a skill, use the host's supported name and description fields.
Describe when to use it and distinguish it from neighboring skills.
Order actions by dependency and give each consequential step a completion check.
For example, require a test that fails on the reported symptom before describing a fix.

Walk through a normal request, a missing prerequisite and a similar request that should not trigger the instructions.
Check references from the intended installation location.
Remove duplicated rules, stale assumptions and steps that grant themselves authority.
Draft in chat unless editing was requested.
Leave routing, approvals, permissions and installed skills unchanged.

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
