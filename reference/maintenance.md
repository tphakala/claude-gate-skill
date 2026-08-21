# Maintaining the Gate

How to record a lesson and how to keep this skill from regrowing. Read this when you are EDITING
the skill, not when running it. The run-time loop is Step 1.3 (consult) and Step 3.7 (close).

The gate is only as good as its checklist, and every escaped defect is a hole in it. Improving the
gate is part of running it.

**Ledger:** `reference/escaped-defects.md` records every defect the gate PASSED but a later layer
caught. One entry per miss: date, what escaped, the root cause (the *reasoning gap*, not the bug),
an applies-when trigger, and the check that now prevents recurrence. If you keep an optional memory
bank (Step 1.3), it can hold the same learnings as searchable memories; the ledger stays canonical. A
useful tag schema: `project:<name>`, `scope:universal` (drop when the lesson is project-bound),
`memory_type:` (escaped-defect | false-positive | process-rule | recurring-class), plus
`area:`/`defect_class:` and free `caught-by:`, `severity:`, and a source reference.

**1. Consult at scope time.** Step 1.3, already wired.

**2. Record a miss the moment one surfaces.** Append the ledger entry BEFORE moving on, AND add its
one-line index row. Capture the root cause, not only the symptom. Then, if you keep a memory bank,
retain the same entry there with a stable id so a re-run upserts rather than duplicates. Store the
full ledger-entry markdown as the content, note the originating project as context, and attach the
tag schema above (`project:`, `scope:`, `memory_type:escaped-defect`, `area:`, `defect_class:`,
`caught-by:`, `severity:`). The exact API is whatever your memory tool exposes.

**3. Codify the lesson into a durable check.** A miss that produces only a ledger note has not been
learned.
- A missing *check* goes into the relevant agent's `reference/patterns-agent<N>.md`: a compact
  numbered checklist item (trigger, what to flag, severity, carve-out gist) plus a detail section
  below it holding the worked example and search commands.
- A flaw in *how the gate is run* (prompt authoring, dispatch, coverage, triage) edits this file.

**Before adding an item, try to merge it into an existing one.** A merged item is strictly more
general: it fires on a dialect no specific item anticipated. Four separate items for
"an indeterminate outcome collapsed into a definite verdict" caught four dialects; one item catches
the fifth. Prefer widening a hazard class over appending a sibling.

**Merging has its own hazard, so pay it in advance.** Widening drops the case detail and keeps the
rule, which is exactly how a rule loses the scope that made it true; a consolidation pass over this
ledger drew 8 review findings, all in its own new prose and four of them from this one mechanism
(see the 2026-08-01 widening on the 2026-07-27 entry). Before widening, name a case the NEW wording
covers that the old one did not and give the rule's answer for it. Where the answer INVERTS between
two cases, keep both in the sentence with the tell for telling them apart; a merged rule that
silently picks one is worse than the two items it replaced.

**Put a new item in the Checklist, not below `## Detail Sections`.** `scripts/triggers.py` slices
only the checklist region and `gate-lint` budgets only that region, so an item parked below the
divider is never gated, never measured, and invisible to an agent scanning the checklist, while
still reading like an item. Repeating an item's full text under its own detail heading is the
convention and stays fine; a number down there with no checklist entry is the defect, and gate-lint
now fails on it.

**4. Budget (this is why the file is this size).** SKILL.md grew 101KB to 144KB in eight days
because every lesson was appended here as a full case history, duplicating the patterns file it
pointed at. The 2026-07-25 compaction cut it to ~30KB by moving every check into the per-agent
files. The constraints that keep it there:
- **SKILL.md stays under 32KB.** It is the controller's runbook, not a checklist. The number is the
  post-compaction size plus about 2KB of headroom, deliberately tight: it is a budget, not a target.
- **Item budgets:** a plain checklist item under 1400 bytes, a merged hazard class under 4000, and
  any item's opening statement under 1100. Trigger, what to flag, severity, carve-out gist; the
  narrative goes in the detail section below the item, in the same file.
- If an addition would breach either, **merge into an existing hazard class instead of appending.**
  A new lesson is nearly always a dialect of one already here.

```bash
bash {SKILL_DIR}/scripts/gate-lint.sh
```

Run it after every edit to this skill. It enforces the budget, checks that every
detail-section citation resolves, that item numbering has no duplicates, that every ledger
entry has exactly one index row, that no numbered item is parked below `## Detail Sections` without a
checklist entry, and that no em dashes crept in. The Agent 3 duplicate item 32, the
three dangling patterns references, and the six unindexed ledger entries found in the 2026-07-25
audit would each have been caught on the day they were introduced.

**5. Close the loop in the summary.** Note which ledger entries applied and whether they fired.

