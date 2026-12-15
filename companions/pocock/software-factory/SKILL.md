---
name: software-factory
description: Use when the user wants to design or evaluate an automated development workflow across tickets, code and review.
---

# Design a development workflow on paper

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Start with one bottleneck and the observable improvement that would justify automation.
Map the existing sources of work, ticket tracker, repository, orchestrator, runner and place to inspect results.
Identify which system owns each durable fact and what a fresh runner would need.

For each task describe its trigger, inputs, allowed reads and writes, result, next event and stop conditions.
Specify how to recognize duplicates, bound retries and surface failures to a human.
For example, two notifications for the same revision should produce one review decision.

Walk through a normal run, a failure and a changed revision.
Keep automated checks, independent review and required human approvals distinct.
Recommend the smallest trial, its success measure and a way to stop it.
Keep the design in chat without enabling triggers, selecting new providers or deploying anything.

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
