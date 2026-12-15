# Optional tstack companions

Reviewed against [Theo Browne's tstack at `b4260d887cf22bd26617cdf86847138577d46414`](https://github.com/t3dotgg/tstack/tree/b4260d887cf22bd26617cdf86847138577d46414/skills).
The [MIT license](LICENSE) is unchanged.
All ten entries are standalone adaptations with the upstream names and pinned source links in each skill.
Six build on reviewed local versions and four were written directly from the upstream review.

Inspect and copy only the individual skill folders you want into your provider's skills directory.
Check for a same-name installation first.
No sibling skill, Goblins routing rule, script or new runtime is required.
Use existing authorized access, project checks and native T3 tools.
Missing capabilities must be reported.
Installation grants no authority to publish, merge, start chats or send material to a provider.

| Skill | Adapted from | Use and prerequisites |
| --- | --- | --- |
| [babysit-pr](babysit-pr/SKILL.md) | Local | Monitor one PR with CI and review access and a parent with T3 watch support. |
| [catch-up](catch-up/SKILL.md) | Upstream | Give a read-only briefing from accessible thread, branch or PR evidence. |
| [council](council/SKILL.md) | Local | Compare read-only reviews with an explicitly authorized, available provider panel and scoped inputs. |
| [file-pr](file-pr/SKILL.md) | Upstream | Draft from a verified diff and file only with native PR access and authority for publication and any push. |
| [full-send](full-send/SKILL.md) | Local | Merge one explicitly approved PR through T3 with current checks, reviews and a verified head SHA. |
| [full-stop](full-stop/SKILL.md) | Local | Prepare authorized branch or PR work for human merge review using Git and native PR tools. |
| [leaving-pr-comments](leaving-pr-comments/SKILL.md) | Upstream | Draft a reply on a verified PR and post only with separate authority and native comment access. |
| [modernize](modernize/SKILL.md) | Upstream | Reassess a PR against its base and rebase locally only with explicit authority and an exclusive clean branch. |
| [sol-loop](sol-loop/SKILL.md) | Local | Run bounded independent review with an authorized, available Sol reviewer or the user's explicit alternative. |
| [takeover](takeover/SKILL.md) | Local | Continue a verified handoff with access to the source and checkout while preserving human credit. |

## Upstream omissions

No skills were omitted.
The `babysit-pr/scripts/pr-wait` watcher depends on Python, Unix file locking, GitHub CLI and local polling state.
Use the parent T3 watch or report a single snapshot when unavailable.
The four `agents/openai.yaml` files are provider-specific launch prompts and metadata.
They are unnecessary for discovery and can suggest broader actions than the user authorized.
The adaptations replace upstream skill chaining, automatic actions and assumed permissions with explicit scope and native controls.
