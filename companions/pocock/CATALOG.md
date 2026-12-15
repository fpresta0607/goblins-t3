# Pocock companion skills

These 33 standalone adaptations draw on [Matt Pocock's skills at 665a2d04a818b88e57e5f535f958794134857c25](https://github.com/mattpocock/skills/tree/665a2d04a818b88e57e5f535f958794134857c25/skills).
The [upstream license](LICENSE) is MIT, copyright (c) 2026 Matt Pocock.
The license is the only verbatim upstream file.
All skill instructions are newly written, including the pull request checklist, which omits the third-party examples credited upstream.

Inspect and copy only the named folders you want to your agent's skills directory.
Check for an existing skill of the same name first and retain the license with redistributed copies.
Each folder needs only a reader for `SKILL.md` with YAML name and description fields.
No sibling skill, plugin, tracker, script or setup step is required.
Provider-specific invocation settings are omitted, so discovery depends on the host.

Work stays local under project rules and existing T3 approvals.
Drafts stay in chat unless a write is requested.
New chats, delegation, provider changes and external writes require explicit permission.
These companions leave routing and permissions alone.

## Planning and delivery

| Skill | Start with | Result |
| --- | --- | --- |
| [ask-matt](ask-matt/SKILL.md) | Goal and current obstacle | Smallest useful next step |
| [grilling](grilling/SKILL.md) | Open decision | Questions in dependency order |
| [grill-with-docs](grill-with-docs/SKILL.md) | Project evidence and design choice | Recommendation and checks |
| [domain-modeling](domain-modeling/SKILL.md) | Disputed terms or rules | Definitions and decision rationale |
| [to-spec](to-spec/SKILL.md) | Agreed outcome | Scenarios and acceptance checks |
| [to-tickets](to-tickets/SKILL.md) | Agreed scope | Verifiable tickets and blockers |
| [implement-spec](implement-spec/SKILL.md) | Approved specification, checkout and project checks | Integrated local changes and evidence |
| [handoff](handoff/SKILL.md) | Current state and audience | Dated, scoped transfer draft |
| [pr](pr/SKILL.md) | Diff, base and results | Pull request draft with rollback risk |
| [retro](retro/SKILL.md) | Task evidence | One process improvement to test |

## More opt-in skills

Together these two groups cover all 27 entries in the [pinned plugin manifest](https://github.com/mattpocock/skills/blob/665a2d04a818b88e57e5f535f958794134857c25/.claude-plugin/plugin.json).

| Skill | Start with | Result |
| --- | --- | --- |
| [code-review](code-review/SKILL.md) | Base, diff and requirements | Separate findings for standards and behavior |
| [codebase-design](codebase-design/SKILL.md) | Real caller and use case | Interface alternatives |
| [diagnosing-bugs](diagnosing-bugs/SKILL.md) | Symptom and local reproduction path | Diagnosis and regression check |
| [implement](implement/SKILL.md) | One approved change and checkout | Tested local change |
| [improve-codebase-architecture](improve-codebase-architecture/SKILL.md) | Code and recurring maintenance cost | Ranked refactor candidates |
| [prototype](prototype/SKILL.md) | Design question and example data | Small local comparison |
| [research](research/SKILL.md) | Question and accessible sources | Cited answer and gaps |
| [setup-matt-pocock-skills](setup-matt-pocock-skills/SKILL.md) | Project conventions | Read-only readiness report |
| [tdd](tdd/SKILL.md) | Approved behavior and local test runner | Test-first implementation |
| [triage](triage/SKILL.md) | Incoming report and project scope | Readiness recommendation |
| [wayfinder](wayfinder/SKILL.md) | Large planning goal | Map of dependent decisions |
| [wizard](wizard/SKILL.md) | Verified manual procedure | In-chat checklist without scripts or secret collection |
| [grill-me](grill-me/SKILL.md) | Idea without a project | Conversational challenge |
| [teach](teach/SKILL.md) | Learning goal and trusted material | Guided exercise and feedback |
| [to-questionnaire](to-questionnaire/SKILL.md) | Recipient and information gaps | Unsent questions |
| [wait-what](wait-what/SKILL.md) | Unclear explanation | Plain-language clarification |
| [writing-for-agents](writing-for-agents/SKILL.md) | Agent task and failure case | Testable instruction draft |

## Opt-in adaptations from upstream beta

| Skill | Start with | Result |
| --- | --- | --- |
| [loop-me](loop-me/SKILL.md) | Repeated activity | Workflow specification |
| [perfect-docs](perfect-docs/SKILL.md) | Library source and documentation | Coverage and usability audit |
| [software-factory](software-factory/SKILL.md) | Development bottleneck | Automation design and review gates |
| [writing-beats](writing-beats/SKILL.md) | Notes and intended reader | Choices for the next narrative move |
| [writing-fragments](writing-fragments/SKILL.md) | Topic and observations | Unstructured writing material |
| [writing-shape](writing-shape/SKILL.md) | Source notes and intended reader | Paragraph-by-paragraph draft |

## Six omissions from the 39 upstream skills

| Upstream name | Reason |
| --- | --- |
| `chief-of-staff` | Assumes background delegation and a persistent shared wiki |
| `claude-handoff` | Starts a provider-specific background session |
| `setup-ts-deep-modules` | Installs dependency-cruiser and rewires project checks |
| `git-guardrails-claude-code` | Installs a shell hook and changes provider settings |
| `migrate-to-shoehorn` | Requires a specific TypeScript test dependency |
| `scaffold-exercises` | Assumes a particular course layout, internal linter and commit workflow |
