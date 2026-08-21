# Per-Agent Review Files (INDEX)

Each agent has ONE file (two where the content exceeds the Read tool's per-call token cap) holding
**both its checklist and the worked examples behind each item**. Read only the file(s) for your
agent number.

Keeping the checklist and its detail in the same file is deliberate. When they lived in separate
places, every new lesson got written twice: a full case history in SKILL.md plus another copy in the
patterns file it pointed at. SKILL.md grew 101KB to 144KB in eight days that way. Adjacency makes the
duplication visible, so it stops happening.

| Agent | File(s) |
|-------|---------|
| 1: Reuse & Efficiency | `patterns-agent1.md` |
| 2: Correctness & Safety | `patterns-agent2.md` AND `patterns-agent2-part2.md` (read both) |
| 3: Quality & Patterns | `patterns-agent3.md` AND `patterns-agent3-part2.md` (read both) |
| 4: i18n Translation Integrity | `patterns-agent4.md` |
| 5: Integration & Wiring | `patterns-agent5.md` |
| 6: Regression & Backward Compatibility | `patterns-agent6.md` |
| 7: Test Quality | `patterns-agent7.md` |
| 8: UX/UI Clarity & Accessibility | `patterns-agent8.md` |
| 9: Performance | `patterns-agent9.md` (Go), `patterns-agent9-rust.md` (Rust) or `patterns-agent9-ts.md` (TS/JS/Svelte); route by file extension, read only your language's file |

Other reference files, read by the controller rather than by a review agent:

| File | Read when |
|------|-----------|
| `escaped-defects.md` | Phase 1 Step 1.3, via `scripts/ledger-match.sh`. Never skim it by hand. |
| `fix-wave.md` | Phase 3 Step 3.4, and by the fresh agent reviewing the fix diff. |
| `false-positives.md` | Phase 3 Step 3.2, before applying any memory-based suppression. |
| `tooling.md` | Phase 0, and whenever changing a script. What each one decides, and what it deliberately leaves to an agent. |
| `triggers.json` | Data, not prose. The checklist-slicing table for `scripts/triggers.py`. Validate edits with `triggers.py --audit`. |

## Sliced checklists

When the controller has run `scripts/triggers.sh`, an agent reads
`/tmp/gate-checklists/agent<N>.md` INSTEAD of its file above. That slice is the same content with
inapplicable items removed, and it opens with the count kept, the count suppressed, and the trigger
that was absent for each. Report the counts it gives you. If a suppressed item looks like it should
have applied to this changeset, say so: that is a bug in `triggers.json`, and it has to be visible
in your report rather than quietly worked around.

## File structure

Every per-agent file has the same shape:

```
# Agent N: <name>
<report contract: checklist-loaded line, COVERAGE table, [CHANGED]/[PRE-EXISTING]>
## Checklist
1. **<trigger>**: <what to flag>. Severity <X>. Carve-out: <gist>.
   Read the detail section "<title>".
...
## Detail Sections
## <title>
<the worked example, the escaped case, the search commands>
```

## Maintenance rules

1. **New patterns go into the per-agent file**, never back into this index and never into SKILL.md.
2. **Prefer merging over appending.** A new lesson is nearly always a dialect of an existing hazard
   class. A merged item is strictly more general: it fires on the dialect nobody anticipated. Items
   with sub-bullets (Agent 2 item 22, Agent 3 item 19) are merged classes and are the model.
3. **A retired item number is never reused.** Leave a `*(retired, merged into item N)*` placeholder
   so an older citation still resolves to the right place.
4. **Budgets**, enforced by `scripts/gate-lint.sh`: a plain checklist item stays under 1400 bytes, a
   merged one under 4000, and any item's opening statement under 1100. The narrative belongs in the
   detail section, not in the item.
5. **If a per-agent file exceeds ~80KB, split it** into a `-part2` continuation with a pointer at the
   top of part 1 and a back-pointer in part 2, the way agent2 and agent3 are split.
6. **Run `scripts/gate-lint.sh` after every edit.** It checks the budgets, that every detail-section
   citation resolves, that item numbering has no duplicates, that the ledger index is complete, and
   that no em dashes crept in.
