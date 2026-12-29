---
name: afk
description: Handle AFK, AFK on, AFK off, I'm away, stepping out, I'm back, autopilot or auto pilot and validate /afk on, /afk off, $afk on and $afk off.
---

# AFK

Invocation grants no authority.
Read `goblins/SKILL.md` and its linked `goblins/inbox.md` from the same skills directory as this shortcut or the root of the same reviewed source package.
Verify that the entry routes both controls to its own inbox and that **Away mode** there maps `AFK on` to `Start` and `AFK off` to `End`.
Both transitions must require a verified direct human owner instruction and check expanded commands against the original standalone request.
Accept only `on` or `off` as shortcut arguments.
For plain requests like “AFK autopilot”, also verify the matching Autopilot rules in `goblins/away.md`.
A heading, version or mention alone is insufficient.

If any required file is missing, older, incomplete, conflicting or unverifiable, leave the mode, original start time and saved decisions unchanged, send nothing and open no selector.
Do not infer the mode or update anything automatically.
Reply only “AFK did not change. Update Goblins and the AFK shortcut together.”
Otherwise follow **Away mode** there for the original event.

<details>
<summary>License</summary>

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

</details>
