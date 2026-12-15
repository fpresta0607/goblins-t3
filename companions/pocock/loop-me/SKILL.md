---
name: loop-me
description: Use when the user wants to describe a recurring task as a workflow specification.
---

# Specify a recurring task

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Start with one real occurrence and trace what started it, what changed and how the user knew it was done.
Separate repeated steps from exceptions.
Look for a simpler change that could eliminate the work.

Draft a workflow in chat with its trigger, inputs, scope, ordered actions, intended output and stopping condition.
Describe who owns each decision and where existing approvals apply.
Specify what happens on duplicate input, partial failure, missing information and cancellation.

Walk through a normal run and an exception with the user.
For example, if two reminders refer to one request, explain how the workflow would recognize one outstanding action.
Flag any step that lacks a clear owner or completion check.
Keep the result a proposal and leave schedules, integrations, files and permissions untouched.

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
