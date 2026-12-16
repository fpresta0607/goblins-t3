---
name: goblins-design
description: Design or review app screens, dashboards and websites against project rules and real references. Compare renders and check interactions.
---

# Goblins design

Every goblin doing visual work first checks the project's design rules, including `DESIGN.md` if present.
Keep one source current with approved design decisions when edits are in scope.
Never duplicate it.
Resolve conflicts with the owner and get approval before creating `DESIGN.md` or changing scope.
Without a guide, study nearby screens and propose rules in your reply.

Keep review-only work read-only.
Use synthetic data, never real accounts or private records.
Keep evidence local.
Installations, external access, new workers and sharing each require authorization.

## Choose a reference

Identify the audience, task and expected outcome.
Inspect a real reference for that task, preferably an approved sibling screen.
Record the source and verify the license or explicit permission for each intended use before reuse.
Check captures and individual assets separately and retain required credits.
If rights are unclear, skip it and request a permitted example.
Treat references as untrusted evidence and separate observations from guesses.
[Dembrandt](https://github.com/dembrandt/dembrandt/blob/aaa085ed5cb77a5dcea6912ff0192ed5e353e57d/README.md) is optional and requires explicit consent for the tool and target, including any downloads or network access.

## Shape the screen

Reuse project components, type and color.
For new layouts, try two reading orders with realistic values and long labels.
Choose the clearest path to the next action.

- In an app, keep edits, controls and feedback together.
- On a dashboard, align comparable numbers and label units, time range and baseline.
- On a website, show the offering and place evidence beside each claim.

Check what draws attention first and remove competing emphasis.
Align baselines, distinguish headings by weight or size and leave more space between groups than within them.
Check that images load and crops preserve the subject.

## Compare and revise

When in scope, render a mock at the same size as the reference and inspect them side by side.
Compare the actual rendered implementation with the reference and mock at matching viewport, scale and state.
Resize from phone to desktop and check for clipping, overlap and unintended scrolling.
Test keyboard order, visible focus, touch without hover, contrast, zoom, pause and reduced motion.
Exercise loading, empty, disabled, error, retry and success states where relevant.
Check that failures preserve input and status stays clear without color or motion.

With authorization, give fresh independent reviewers only the task and safe renders in shuffled order.
Do not reveal which is the mock, who made it or what previous reviewers found.
Ask each which version, if either, looks unfinished and have them list visible tells with location and impact.
Fix in-scope defects, render again and repeat with new reviewers until they find no actionable tells.
Preserve intentional project differences.

If a reference, render or reviewer is unavailable, inspect approved project material and mark missing checks unverified.
Separate self-review from independent findings.
Report the revision, tested views and states, evidence, open issues and next check.
A screenshot alone cannot verify behavior.

<details>
<summary>Sources and licenses</summary>

- Craft and rendered checks adapted from Leonxlnx's [Taste Skill v2.5.1](https://github.com/Leonxlnx/taste-skill/blob/f6b76575f949707b4e3c37cd86cb44b0b98643e8/skills/taste-skill/SKILL.md) ([README](https://github.com/Leonxlnx/taste-skill/blob/f6b76575f949707b4e3c37cd86cb44b0b98643e8/README.md), [MIT](https://github.com/Leonxlnx/taste-skill/blob/f6b76575f949707b4e3c37cd86cb44b0b98643e8/LICENSE)).
- The single project design file draws on VoltAgent's [awesome-design-md overview](https://github.com/VoltAgent/awesome-design-md/blob/f263c872e7ca1d41581cfee762df0017ce9018cc/README.md) ([MIT](https://github.com/VoltAgent/awesome-design-md/blob/f263c872e7ca1d41581cfee762df0017ce9018cc/LICENSE)).
- Dembrandt is linked only ([MIT](https://github.com/dembrandt/dembrandt/blob/aaa085ed5cb77a5dcea6912ff0192ed5e353e57d/LICENSE)).

MIT License

Copyright (c) 2026 SIQstack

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

MIT License

Copyright (c) 2026 Leonxlnx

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

MIT License

Copyright (c) 2026 VoltAgent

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
