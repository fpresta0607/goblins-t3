## Review a change

Every change is checked by as many fresh agents as its risk needs.
The [shipping flow](shipping.md) follows these rules by itself, and a manager who works without it follows them by hand.

### Size

| Size | When | Agents |
| --- | --- | --- |
| Small | Nothing behaves differently, such as a wording or a comment | Builder, reviewer with low effort |
| Normal | Everything else | Builder, reviewer |
| Risky | Sign-in, rights, money, personal data, deleting, migrations, parallel work, keys, installers, releases, or more than 1,000 changed lines | Two plan checkers, builder, reviewer, breaker |

A changed screen adds a [screen reviewer](SKILL.md#review-a-screen-before-the-owner-sees-it) to every size.
In doubt take the bigger size.
A size goes up during the work, never down.

| Role | Does |
| --- | --- |
| Plan checker | Before any code, names cases the request misses and choices only the owner can make, without seeing the other checker's answer |
| Reviewer | Reads the whole difference, and later rechecks every point |
| Breaker | Tries attacks, failed calls, retries, two at once, and empty and huge input |
| Screen reviewer | Looks at the rendered page and questions [every text](#text-on-a-screen) on it |

### Order

1. **Programs first.** Tests, types, lint, secret scan and dependency check run on the commit.
   Red goes back to the builder before anybody reviews.
   No check that ran is not green: then the reviewer runs the tests, and the owner is asked before the merge.
2. **Fresh.** A reviewer built nothing of the change.
   Another provider with usage left is preferred, else the same one, and the report says which.
   Which accounts a project may use and which have room stands under [Accounts](fallback.md#accounts).
3. **What a reviewer gets.** Request, commit, base and check results.
   Never anyone's opinion of the work, and never another reviewer's points in the first review.
   Each one names the commit it checked.
4. **What blocks.** A test or exact steps that fail on this commit, repeated by someone other than the finder.
   It counts only if work is lost or hidden, a right, hold or check is skipped, private text gets out, or it happens with names, files and answers as they really occur.
   A doubt about security or about the request goes to the manager.
   Everything else is a note.
5. **Fix.** Only what blocks, each with a test that failed before.
   Then the programs run again, and a recheck covers those points and the changed lines.
   After three rounds stop and tell the manager.
   When two rounds find a fault in the same rule or step, of a plan or of the code, nobody patches it a third time: the manager makes it simpler, or leaves the case out and names it.
6. **Merge.** A program compares commit, checks, open points and permission.
   The project's [merge answer](SKILL.md#one-merge-answer) decides, never a vote of agents.

A reviewer that could not start means “not reviewed”, never “passed”.

### Text on a screen

Headings, labels, amounts and buttons carry a screen, and every other text has to earn its place.

- **Review.** List every other text and say what somebody would do wrong without it: if nothing, ask to remove it, and if it is only useful, ask to move it behind a tap that is already there, such as a help button.
- **Fix.** Correct the number, the label or the layout first, because a finding is not fixed by adding a sentence, and a new one that is still needed stands on the owner's card with its reason.
- **Keep.** Errors, consent, prices, legal notices, required credits and accessibility labels stay.

### Record

Each change gets one line in the private file `~/.goblins-reviews.jsonl`:

```json
{"run":"<run>","date":"2026-01-31","change":"<pull request>","size":"normal","builder":"<provider>","reviews":[{"role":"reviewer","provider":"<provider>","found":2,"proven":1,"rejected":1}],"rounds":1,"minutes":45,"result":"<ending>"}
```

The shipping flow adds it at the end of a run, also of a stopped or cancelled one.
A manager who works without the flow adds the line by hand, with the pull request as `run`, unless a line with that `run` is already there.
`proven` counts points the builder fixed or somebody else repeated, and `rejected` those that turned out wrong.
`rounds` counts the fixes.
After 40 lines the manager compares `proven` and `rejected` for each role and tells the owner.
A role with no proven point of its own in 20 runs goes.
