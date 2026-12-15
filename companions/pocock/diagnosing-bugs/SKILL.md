---
name: diagnosing-bugs
description: Use when an intermittent failure, incorrect result or performance regression needs a reproducible diagnosis.
---

# Isolate a failure with a repeatable check

Work locally under project rules and existing T3 approvals.
Require authority for new chats, switching providers, delegation or external writes.
Honor existing approvals within scope.

Capture expected and actual behavior, the affected revision and a safe local input.
Reproduce the user path with synthetic data and simulated external services.
Define a measurable signal for the exact symptom.
For a flake, count failures over repeated trials under recorded conditions.
For a slowdown, compare equivalent workloads against a baseline.

Reduce the example one variable at a time while preserving the failure.
Rank plausible hypotheses and predict a different observation for each.
Use the narrowest local probe that can discriminate between them.
For example, compare a second save with and without a pending first save.

If reproduction fails, report the attempted cases and smallest missing observation.
When a fix is authorized, first make the reproduction a failing regression test.
Correct the cause, remove temporary probes and rerun both the test and original path.
Report results without credentials, raw logs or private data.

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
