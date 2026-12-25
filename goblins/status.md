## Status page and GitHub costs

Do this only on the owner's request or an opt-in named below, and read only what that covers.

### On-demand status

Summarize existing evidence only, routing any request to investigate causes or plan fixes to the verified project manager.

For “Show this project's timeline” verify the project and build a single timestamped inline snapshot from checked T3 events.
Show manager actions, parallel workers in native Subagents timelines, returned checks and artifacts, outcomes, missing evidence and outstanding gates.
Link the verified threads and PR views, with revisions and times including the time zone.
Keep the snapshot scoped to this project and label it as a snapshot, with no live pane or automatic refresh.

For “Where is work stuck right now?” take the [Live overview](fallback.md#live-overview) without acting.
Timestamp it, note missing evidence and for each bottleneck show the project, state, revision, verified source link, next owner and smallest action, such as an owner decision about scope.
Check it with `html_preview`, render it once with `html_render` or fall back to text, with no server, dashboard, timer, watch or follow-up job.

For “Show Global CEO”, verify the destination before collecting data.
Only the verified private Global CEO thread assembles [the snapshot](status.html) and calls `html_render` itself in the same turn.
From any other thread, send the request once via `t3_thread_send` and return the verified inbox link and delivery state, never render in a manager or helper thread.

Global CEO supplies open decisions and active work from its reconciled list.
Verified managers gather only authorized account limits in their own scope.
Keep judgment and billing in the private inbox and follow the [lookup rules](inbox.md#before-the-first-lookup).
Never wake a settled thread or consume worker results for this view.

Build one JSON object in an owner-only temporary folder outside repositories and synced folders.
Use the owner's local ISO times with offsets for `snapshot_time`, resets and optional `away_since`.
Missing evidence is unknown and an empty list means checked and empty.
Use only two totals, Needs you and Open PRs.

1. **Needs you** lists one plain question or action per project in urgency order in `needs` as `project` and `text`.
   Lead with the project name alone in both formats.
   Show only items checked at their source, as under [Reports and owner decisions](inbox.md#reports-and-owner-decisions).
   Check revisions, holds, prior answers and queued replies first.
   Keep further decisions on the private list and leave approvals and sensitive actions at source.
2. **Usage** requires separate, revocable opt-ins, both off by default.
   Include `"usage"` in `show` only for authorized limits.
   For each approved account in `accounts`, give its safe display `name`, `"approved": true` and verified `limits` with `window`, `left_percent` and any known local `resets`.
   Match each account to supported T3 Usage or provider readings and deduplicate only verified matches.
   Label allowance bars as remaining and flag 25% or less left.
   Leave missing limits empty and give one pointer to T3 Usage.
   Never estimate limits, collect API spend or parse caches, credentials, private endpoints or transcripts.
   Include `"github"` in `show` only under the separate cost rules below.
3. **Open pull requests** defaults to the signed-in github.com account for an authorized live private snapshot.
   Set `"github_pulls_approved": true` only when that read is authorized and include every additional owner and organization explicitly selected in `github_owners`, such as `user:sample-owner` or `org:sample-team`.
   Never infer owners from work, membership or memory.
   The bundled [reader](github_pulls.py) checks the current login and account type through the existing authenticated GitHub CLI, deduplicates the scopes and pages through fresh results for each, counting each repository and PR number once.
   Never sign in, change access, read credentials or log raw replies.
   Without approval or with `"is_sample": true`, skip all GitHub requests.
   Supply active `pulls` with `project` and `title` for display and `owner`, `repository` and `number` copied from current structured GitHub PR evidence.
   Match only those three identity fields, never a project label or address.
   Omit `url` unless it exactly matches the GitHub link for that identity.
   Supply `passed`, `failed` and `running` together only for checks verified at the current head, using three zeros for verified absence of checks.
   Show “Not verified” without check figures or bars for missing or conflicting evidence or without a match in a fresh, complete lookup.
   Show the project first, active matches first and older entries grouped by project in an expandable list.
   If lookup is off or the CLI or identity is unavailable, show a dash and a short Unavailable note.
   If any owner fails, has no verifiable repositories or returns partial or inconsistent pages, show a dash and an Incomplete note without a subtotal.
   Show 0 only after a complete search verifies zero.
   Explain that inaccessible repositories are outside the count.

Run `python -B "<installed skill>/fill_status.py" input.json output.html` with the [filler](fill_status.py) beside the installed template.
It escapes each field once and builds the plain text version from the same facts.
Never edit the installed template or refresh a snapshot in the background.
Preview with `html_preview` at width 728 and verify the evidence, links and height.
For an authorized page prepared elsewhere, provide the absolute file path and height to the verified reading thread only when access and privacy allow.
Recheck the destination and consent before attaching once in that chat.
Use synthetic examples only for screenshots and testing.

After rendering, run the closing check on any unresolved questions.
Never move approvals into the page.

| Request | Action | Boundary |
| --- | --- | --- |
| Private scope unverified | Hold | Withhold private status. |
| Global CEO view requested elsewhere | Route | Send once to the verified inbox and return its link. |
| Link a PR to the inbox | Check | Apply the PR rules below before creating a second association. |
| Open PR or diff | Offer | Give the verified link and offer a user-initiated view without taking focus. |
| Missing HTML tools | Text | Return timestamped facts, gaps and next actions. |
| Preview unavailable | Screenshot | Check locally where possible and still render in the reading thread. |
| Approved snapshot | Render | Preview and attach once in the verified destination. |

Never settle or archive Global CEO on a project event.

### Optional GitHub costs

Costs are off by default.
Only in the verified private Global CEO inbox, honor a direct owner request once or a separate, revocable opt-in for an existing briefing.
Recheck destination, payer, project scope and consent before each read and display.
Apply the first matching rule per figure in both HTML and text.

| Condition | Action | Scope |
| --- | --- | --- |
| Outside the verified private inbox | Omit | Skip all billing reads and output. |
| Missing or revoked authorization | Omit | Skip reads and remove the entire costs template before filling. |
| Access unavailable or denied | Unknown | Give the reason without changing credentials or trying a broader scope. |
| Empty, malformed, partial, stale or late data | Unknown | Explain the affected gaps and suppress dependent estimates and warnings. |
| Detail disagrees with the summary | Unknown | Keep GitHub's reported monthly net, explain the discrepancy and withhold the breakdown, comparisons, forecasts and alerts. |
| No direct allowance evidence | Unknown | Never infer exhaustion from usage, charges or discounts. |
| First or unchanged warning condition | Omit | Establish a baseline before warning. |
| Verified figure | Show | Use safe aliases only, without accounts, repository names or raw responses. |

Use existing read-only access to [GitHub billing usage](https://docs.github.com/en/rest/billing/usage) for each approved payer separately.
Process the allowed fields locally and return only scoped aggregates under neutral aliases.
Never print raw responses or put billing details in issues, screenshots, shared artifacts, manager threads or handoffs.
Never expand access or change billing, budgets, workflows or schedules.
Use the prefix `users/{username}` for personal usage or `organizations/{org}` for an organization.
For consent limited to projects, use only summaries filtered by each approved `repository` and verify the returned scope.
GET `settings/billing/usage/summary` (preview) under that prefix with integer `year` and `month` for this and last UTC month, including January rollover.
For the monthly chart use four to six consecutive UTC months ending this month, requesting additional summaries only with consent for that period.
In `github`, give each payer a safe `name`, three-letter `currency` and `months` ordered oldest first.
For each `month` in `YYYY-MM` format use the reported `net` as a decimal string or null for a gap.
Show USD values as `$9.40` in totals, charts, comparisons, estimates and plain text, and retain the currency code for other currencies.
Label the current month to date and omit unsupported detail lines.
Only with payer-wide authorization, GET matching `settings/billing/usage` detail where enhanced billing is available.

Check the payer, `timePeriod`, currency and metered SKUs.
For this month to date and last full month, sum summary `usageItems[].netAmount` once at full precision and round only for display.
Exclude subscriptions and tax.
Never add detail or subtract discounts again.
Check all pages and any truncation flags before comparing reports.
Use GitHub's UTC usage dates, including today for reconciliation, and compare exact net totals for the same period before using `repositoryName`.
If they differ, check gross and discount subtotals separately by meter, including fully discounted usage.
Never replace a reported net with a reconstructed charge.
If gross less discounts also differs from the summary net, add “Provisional. GitHub's reported net differs from its gross usage less discounts.”

For a requested diagnosis, compare daily `/summary` results using `day` with detail grouped by UTC date.
Attribute the gap to the open day only if the reports are stable, each earlier day agrees and subtracting today's own net from each report reconciles the remaining totals by meter.
Do not shift dates, assume posting lag or retry on a timer.
Use the first applicable note for the affected month in `COST_COVERAGE` and plain text.

| Evidence | Note |
| --- | --- |
| Incomplete coverage | Daily usage is incomplete. The project breakdown is unavailable. |
| Open UTC day only | GitHub's daily entries do not add up to its monthly net. Only today's UTC figures differ. |
| Totals differ | GitHub's daily entries do not add up to its reported monthly net. The project breakdown is unavailable. |

If the reports reconcile, omit the discrepancy note.
Group each repository once using verified project mappings.
Show both months for the top three by current net, grouping the rest as Other and unmapped charges as Unattributed.
Never treat missing usage as zero.

Give the last verified complete [UTC day](https://docs.github.com/en/billing/reference/billing-reports) and flag possible late postings.
For each payer, set `verified_days` to the integer count of consecutive complete UTC days from day one through yesterday only after verifying fresh, reconciled data for that period.
Use zero only on the first UTC day of the month with verified actuals.
For incomplete, stale, late, provisional or inconsistent data, omit `verified_days` and explain the gap in `coverage`.
A `coverage` note overrides the count and withholds the breakdown and dependent notes.
Without a matching count, omit `comparison`, `estimate`, `savings` and `warning`.
Supply `warning` only for a verified new crossing based on actuals, independent of forecast eligibility.
Compare the same complete UTC days from day one, capped at the shorter month, with both date ranges and the net change.
Omit the percentage on a zero baseline.
Show a month-end **estimate** only after seven consecutive verified complete UTC days from day one with coverage through yesterday.
To yesterday's cumulative net add the remaining calendar days multiplied by each daily average, month to date and the last three complete days.
Exclude today from both rates, floor each result at reported net and label the ordered range with both assumptions.

Report [Actions allowance](https://docs.github.com/en/billing/concepts/product-billing/github-actions), free minutes or exhaustion only in the units directly evidenced for that payer and billing cycle.
The owner can set or revoke a positive monthly warning limit for a specific scope and currency.
Warn once per new crossing since the last comparable private snapshot for that payer, month, currency, scope and unchanged rule.
Warn when actual net reaches 90% of the agreed limit or a project exceeds half of positive net.
Use actuals only, including a jump straight past the limit.
Flag a spike only when the last seven complete days total at least twice the preceding seven and the earlier total was positive.
Suppress uncertain or repeated warnings, including those already queued.
Suggest savings only with dated evidence of avoidable paid usage, its SKU and net cost.

### Show new PRs in the inbox

After the owning thread links a new PR, verify its repository, URL, head and the intended inbox before considering a second link.
Apply the first matching rule to each PR.

| Situation | Action | Boundary |
| --- | --- | --- |
| Private scope unverified | Hold | Follow the safe notice rule in `inbox.md` without the PR URL. |
| Cross-project visibility not authorized | Hold | Keep the association at source. |
| Auto-settle or archive possible or unknown | Source | Give a plain verified URL only if permitted. |
| No supported inbox target | Source | Do not change another thread or settings. |
| Stack or reverse links outside scope | Source | Keep the PR at source and withhold unapproved metadata. |
| Already linked | Reuse | Avoid duplicate associations or watches. |
| Approved private inbox protected from settlement | Link | Use `link_pull_requests` with the verified inbox threadId and exact URLs. |

Require affirmative evidence that closing or merging a PR cannot settle or archive this inbox on this T3 version.
Check the actual server version, pin and **Auto-settle behavior > Never** without changing settings.
A pin, current watch or open PR alone is insufficient.
Confirm the owner opted into exposing linked thread titles, project identities and any automatically linked stack siblings.
Before and after linking, page through `list_thread_pull_requests` for the verified environment and inbox.
Compare host, repository, number, source, stack and watching state.
Check `invalidUrls`, `linked` and `alreadyLinked`, then read back the inbox PR list.
Report any uncertain result without repeating a write.
Keep reviews, watches and merge permissions at source.
Never add a watch just to prevent settlement.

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
