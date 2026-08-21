# Gate Tooling

The scripts, what each one decides, and what it deliberately leaves to an agent.
SKILL.md carries the invocations; this file carries the reasoning.

## The dividing line

A check belongs in a script when a matcher can settle it without reading
surrounding code. Everything else stays with an agent. Getting that line wrong
is expensive in both directions: a script that guesses manufactures false
positives for the fix wave to act on, and the ledger already attributes 23% of
escaped defects to fix-wave damage. A script that only emits candidates moves
the reading cost around without removing it.

So every mechanical finding carries a confidence:

- **decided**: the construct IS the defect. Fix it. `outline-none` with no
  `focus-visible:` replacement is not a judgment call.
- **candidate**: the construct is where the defect lives WHEN it is one. An
  `os.Create` to a final path is a defect for a consumer-visible artifact and
  correct for a scratch file, and only reading tells you which.

This is the split `i18n-check.sh` already used: `missing` / `orphaned` /
`structural` are computed and exact, `identical` is a candidate list the agent
filters. The newer scripts follow it rather than inventing a second convention.

## Fail-open, always

`scope.sh` guarantees no file is silently skipped. `triggers.py` extends the same
guarantee to checklist items, and it matters more there because a suppressed item
looks exactly like an item that found nothing.

- An item is suppressed only when explicitly classified `gated` in
  `triggers.json` AND none of its patterns appear in the bundle.
- An unclassified item is always live.
- Any error yields the unsliced file.

The one exception is the `requires` clause, and it is confined on purpose. It gates a hazard that is
only real under a precondition, which is what lets such a hazard stay in a portable checklist rather
than being deleted: "configuration captured at construction goes stale" is a High-severity defect in
a repo that reloads config at runtime and a non-issue in one that does not. It suppresses on a KNOWN
discovered value that contradicts the requirement and on nothing else. Unknown, absent, malformed
and discovery-failed all leave the item live, and every suppression prints its reason in the slice
header, so a wrong gate is visible in the agent's report rather than silent.

`triggers.py --audit` rejects a `requires` path that `discover.py` does not define. A typo would
resolve to missing, fail open, and leave the item permanently live: the safe direction, and an
invisible bug. Separating those two is what the audit is for.

During development, running the slicer with `--files` from the wrong working
directory made every file unreadable, so the blob was empty, so every content
trigger missed, so 28 of 41 items were suppressed. It printed a 43% saving and
was a coverage hole. Zero readable files now refuses to slice. Expect that shape
of bug and design against it: a tool that fails toward "nothing to report" is
indistinguishable from a clean run.

## discover.sh

Everything else in this directory used to assume one repository's layout. Those assumptions were
invisible when wrong: `i18n-check.sh` defaulted to `frontend/static/messages` and exited 2 anywhere
else, so Agent 4's mandated Step 0 could not run and the agent still reported having run it;
`verify.sh` searched a fixed list of frontend directory names, so a repo whose frontend lives
elsewhere got "no package.json found", which reads exactly like a repo with no frontend;
`fix-sweep.sh` excluded one project's species-data directory by name and nothing anywhere else.

Discovery replaces those defaults, and it gets an artifact for the same reason every other check
here does. **A guess with no evidence is indistinguishable from a finding.** So every fact carries
`value` and `why`, `why` is the evidence or the reason nothing was found, and there is no fallback
default anywhere: an undeterminable fact is null with its reason stated.

The direction of that choice matters. A wrong `unknown` costs tokens. A wrong confident value costs
coverage, and coverage loss is the failure this whole skill exists to make impossible.

| Fact | Consumers |
|---|---|
| `frontend_roots` dir, package manager, aggregate script, i18n scripts | `verify.sh`, `static_checks.py`, agents 4 and 8 |
| `locale_dirs` dir, layout, base locale, count | `i18n-check.sh`, `classify_areas.py`, agent 4 |
| `css` framework, declared component libs, locally-defined classes | `static_checks.py`, agents 3 and 8 |
| `generated_artifacts` files, drift guards, regeneration targets | `verify.sh`, agent 5 item 13 |
| `config_reload` present, with evidence | agent 5 item 10 |
| `issue_tracker` kind, host, create command | the controller, triage category (c) |
| `blob_paths` pathspecs | `fix-sweep.sh` |

A fact exists only when a consumer needs it. Discovery runs once per gate: Phase 0 writes it to
`GATE_DISCOVER_JSON` and every script reads that instead of re-discovering. That env var is also the
override hatch for when discovery is wrong, which is why the facts are not a config file: nothing
to keep in sync, nothing to go stale, and a wrong answer is visible in the artifact.

Two signal-tuning decisions worth keeping, because they point opposite ways on purpose:

- **`config_reload` is deliberately loose** (it matches `.Watch(`, which also matches things that
  watch other things). It gates a checklist item, and the error directions are asymmetric: a false
  positive leaves the item live and costs tokens, a false negative suppresses it and costs coverage.
- **The drift-guard regex is deliberately tight.** `verify.sh` RUNS whatever it matches. Including
  `Snapshot` pulled twelve unrelated state-snapshot tests into one repo's drift-guard row, and an
  unrelated failure reported as a drift-guard failure is worse than no row at all.

## verify.sh

Runs the project's own mechanical checks with the flags CI uses, and reports
PASS / FAIL / **SKIP**. Three-valued deliberately: a check that did not run is
not a check that passed, and the Phase 3 summary must be able to say which.

Four ledger entries are escapes where the check already existed:

| Entry | What went wrong |
|---|---|
| 2026-07-18 | golangci-lint run with default build tags; CI uses `--build-tags=integration,pebble_e2e,noembed,skipfrontend,...` and failed on `dupl` |
| 2026-07-25 | a fix wave verified with prettier + svelte-check + vitest but not eslint, the only one running type-aware rules |
| coverage | an untested guard shipped at 77.8% patch coverage; nobody had run `go test -cover` |
| A5 items 10, 13 | hot-reload wiring and schema drift are already asserted by tests in the repo |

Build tags are extracted from `.github/workflows/` rather than configured here,
so CI parity survives a CI change. When no tags are found the check reports that
CI parity is UNVERIFIED instead of implying the default run is equivalent.

### When verify.sh and the project's own command disagree

Reported from the field: `verify.sh` said `go-lint PASS` while the project's own `task lint`
returned 169 issues, all of them pointing into a directory that exists but is empty. The cause was
a stale `golangci-lint` cache, and `golangci-lint cache clean` resolved it. `verify.sh` was right
and the project's command was wrong.

Worth knowing because the instinct is the opposite. A disagreement between the two looks like the
gate is broken, or worse like the change broke the repo, and it costs real time before anyone
suspects a cache. When they disagree:

1. Check whether the reported paths still exist. Findings in a path that is absent or empty are a
   cache artifact, not a finding.
2. `golangci-lint cache clean` (or the equivalent for whichever tool disagrees) and re-run.
3. Only then treat it as a real discrepancy.

Neither tool can detect this for you: both are faithfully reporting what their inputs say.

### The ast-grep positive control

Auditing one project found `frontend/rules/*.yml` declaring 63 rules of which
`npm run ast:all` executes **zero**. The files are shaped as project configs
(`ruleDirs: []` plus an inline `rules:` list) and passed with `--config`, so
ast-grep loads the config, finds `ruleDirs` empty, loads no rules, scans nothing
and exits 0. Measured: a rule matching 187 times reports 0 through that path.

Separately, 34 of those 63 rules declare `language: svelte`, which ast-grep
0.45 does not support at all.

`verify.sh` detects the config shape statically and fails. Fixing the rules
themselves belongs to the project under review, not to this skill.

## static-checks.sh

37 checks a matcher can settle, scoped to changed files. Measured on a real
73-file changeset: 44 findings in seconds, including 18 `ORDER BY`
calls with no unique tiebreaker (A2 item 18) and 7 collapsed `ctx.Err()`
branches (A2 item 22c, itself an escaped defect).

Go patterns run through ast-grep. Frontend markup runs through a brace-aware
tag scanner rather than ast-grep, because ast-grep 0.45 has no Svelte parser.

Two implementation traps worth remembering, both caught by the fixtures:

1. **A bare Go expression does not parse standalone.** tree-sitter-go needs a
   statement context, so `$T.Truncate(24 * time.Hour)` parses to an ERROR node
   and matches nothing, forever, silently. Use the `context` + `selector` rule
   form (`sg_rule()`), and confirm the pattern fires on a fixture.
2. **`<[^>]*>` truncates a Svelte tag** at the first `>` inside `{() => fn()}`,
   so every attribute after the first arrow handler is invisible. That turned a
   correctly-written control into a false positive.

## triggers.sh

Slices each agent's patterns file to what the bundle can hit. Slice **per
bundle**, not per changeset: the union of every changed file gives each Tier A
shard the union of every area's checklist, which is barely a slice at all
(8-15% versus 12-36%).

Measured on one project's bundles, agents 1, 2, 3, 5 and 7 combined:

| Bundle | Before | After | Saved |
|---|---|---|---|
| db, 1 file | 370k | 239k | ~33k tokens |
| frontend, 2 files | 370k | 162k | ~53k tokens |
| go, 14 files | 370k | 294k | ~19k tokens |

That is 21-56%. Agent 2 saves least on Go bundles, and that is correct: for Go
code its Go patterns are the applicable checklist.

These figures are post-review. The first measurement said 12-36%, because a
`-part2` continuation file has no `## Checklist` of its own and `split_file`
returned it as pure preamble, silently exempting 77KB of agent 2 and 43KB of
agent 3 from slicing entirely. A review bot caught it once. Every reported
saving had come from part 1 alone.

Detail sections are sliced by three rules, all computed from the section itself
so there is no second table to drift: dropped when cited exclusively by
suppressed items, when the fenced-example languages are absent from the bundle,
or when the section has a narrow vocabulary of which nothing appears. A section
cited by a live item is kept unconditionally, since the item asked for it by
name and that outranks any heuristic.

Each slice carries a header naming what was suppressed and why, so the agent's
mandated checklist-loaded line stays auditable. Agents are told to report a
suppression that looks wrong; that is a trigger-table bug and it must be visible
rather than worked around.

## contract-diff.sh

Enumerates Agent 6 surfaces 1 to 4 (config and settings schema, REST response
fields, DB columns, CLI flags) by parsing struct tags and flag registrations at
base and head and taking the difference. Reports removed and renamed wire keys,
retyped fields, changed tag options, removed flags and changed defaults.

It also covers Agent 5 item 17: an added field whose tag casing diverges from
its siblings. That is the 2026-07-24 escape, where a new settings section
shipped a camelCase `json` tag while its own yaml key, the generated schema, the
docs and every sibling used lowercase. Because every mechanical guard in that
repo keys on the yaml tag, the wrong json tag passed all of them.

It decides nothing. Whether a removed key has an alias, whether a rename ships a
migration, and whether an additive change still regresses the user experience
are judgment, and **surfaces 5 and 6 are not covered at all**. Surface 6, the
primitive-swap class that produced the `ws://host/path` regression, is the one
Agent 6 exists for and no diff tool can find it.

## Triage on the argument, not the label

SKILL.md Step 3.3's first rule. The detail behind it:

An agent's severity is its opinion; the finding's body is the evidence. Agents routinely self-limit
a correct finding with a defensible hedge ("consistency call, not a bug", "test-only", "the comment
is accurate"), and that label then performs the triage instead of the controller.

"Test-only" is the one that most reliably works, and it is not a defence: a test fake is used by
every future test written against it. The escaped case was filed as a nit by the
gate and then rated High four separate times by an external reviewer; the fix was correct and
cheap, and the only thing standing between the two verdicts was the word the agent chose.

## The deferral test

SKILL.md Step 3.3 says to defer against the CHEAPEST fix that closes the hazard, not the first one
that comes to mind. This is the detail behind that line.

Once a finding is mentally filed under "the fix changes a durable shape", the invasiveness ladder
correctly says do not apply it, and triage stops there. Nobody asks whether the hazard could be
closed WITHOUT touching the durable shape. That is the ladder working as designed on a premise
nobody checked, which is why it feels like correct discipline while producing a deferral a reviewer
overturns in minutes.

A finding in a DERIVED or read-only view -- a projection, a serializer, a status or summary
surface, any computed view of durable state -- can almost always be corrected in the derivation
alone. A durable-state fix is usually not needed and usually not the cheapest.

The escaped case: the gate found a workflow query projecting a status verbatim, so
an entity whose lifecycle objects were already closed answered "open". Triage read the fix as
"project a `closed` field and bump SchemaVersion", judged that a wire-contract decision for a later
wave, and filed it. A review bot flagged the identical defect on its first pass. The fix that landed
was six lines: a report-only status value computed in the projection, never written to carried
state, so no new value had to survive the resume comparison and no version bump was needed.

Before deferring on invasiveness grounds, state the cheapest fix that closes the hazard and reject
it for a stated reason. Only then is deferring a choice rather than an omission.

## Rust

The Rust surface is deliberately narrower than the Go one, and the gaps are
stated rather than left to be discovered.

- `verify.sh` runs `rust-lint` (clippy), `rust-test` and `rust-fmt`. Clippy runs
  once per feature selection found in CI config, with `-D warnings` only when CI
  itself denies warnings; a repo whose CI names no features gets one run labelled
  "CI parity UNVERIFIED" rather than a run implying parity. Tests select changed
  crates via the deepest `cargo_roots` prefix. Coverage needs `cargo-llvm-cov`;
  its absence is reported, never silently folded into the pass.
- `discover.py` exposes `cargo_roots` (dir, package, workspace, members,
  features, default_features). Drift-guard detection is still Go-only, so A5
  item 13's `requires` clause suppresses on a Rust repo. That is a known hole,
  not a verdict about the repo.
- `static_checks.py` has nine `rust-*` matchers. Rust test code is excluded by
  PATH only, so a `#[cfg(test)] mod tests` inside a source file is scanned as
  source; `scope.sh`'s `has_tests` knows better and the two have not been
  reconciled.
- `contract-diff.sh` is **Go only**. Rust serde/clap contract diffing was cut
  before merge: a hand-rolled line parser reported fabricated High wire breaks
  on ordinary reformatting (a multi-line attribute, an empty braced struct), and
  a false break from a tool whose output drives fixes is worse than no tool.

## Memory bank

**Optional accelerator: a cross-project memory bank.** This step is entirely optional. If you have a
persistent memory or recall tool available (any store you can query by tag and text), query it for
lessons that semantically match this changeset. This ranks the most relevant few rather than
everything the trigger matched. A useful project tag is the repo basename,
`project:$(basename "$(git rev-parse --show-toplevel)")`.

Query shape (adapt to whatever recall tool you have):

```text
recall: "<changeset signature: areas, swapped primitives, new settings, routes, SQL, time or
async logic>", tagged to this project and to universal-scope lessons.
```

If your tool can synthesize instead of returning raw facts, ask it which historically-escaped defect
classes apply to this changeset and which lenses to weight hardest.

Skip this silently if you have no such tool. Memory NEVER decides which files are reviewed (that is
`scope.sh`'s deterministic job) and never relaxes the coverage contract. It only prioritizes lenses
and surfaces past misses.

## Background: external second-opinion review (optional, pluggable)

This whole section is optional. It pays off when you can dispatch the changeset to an external
reviewer, a capable non-Claude model reached over a CLI or an MCP tool, that reasons independently of
the in-process agents. If you have no such reviewer, skip it; the gate still runs on its own agents.

Wire it to whatever you have. Launch it in the background at dispatch time (an async job you can
collect later is ideal) with the working directory set to the repo root, and reconcile it in Phase 3
before the gate reports. Every backgrounded run must be reconciled before the gate reports.

**Two model profiles catch disjoint issue classes.** A fast-reasoning model is the cheapest default
cross-validator and is well-calibrated on severity. But a fast-reasoning pass and an empirical pass
catch largely DISJOINT issue classes, so for a HIGH-RISK changeset (auth/crypto, file-write or
data-loss paths, concurrency, a stdlib/third-party parse/encode call replaced by a reimplementation,
or a large refactor) ALSO run an empirical model that actually runs the suite (tests, build,
cross-compile, lint, typecheck) and traces call graphs, then fold the union; it catches breadth and
premise errors a reasoning-only pass infers past, at a few times the cost. This does NOT relax the
coverage contract: in practice both profiles can miss a platform-masking test-coverage gap that only
a dedicated coverage lens catches, so the Tier A coverage check stays mandatory regardless of what
the external reviewer returns.

```text
Review the following files for: 1) potential panics/crashes, 2) race conditions, 3) security
vulnerabilities, 4) resource leaks, 5) code smells. Provide specific line numbers and fixes. If the
diff REPLACES a standard-library or third-party parsing/encoding/normalization call with a
reimplementation (e.g. url.Parse -> manual splitting), ALSO enumerate every input the replaced
function handled that the new code might not (paths, userinfo, IPv6 brackets and zone IDs,
encodings, empty/edge cases) and flag any divergence. Do NOT modify any files.

Files:
<absolute paths of changed files>
```

If your external reviewer is a `-p`/print-mode CLI that reads stdin, redirect stdin from `/dev/null`
so it does not block forever on an open pipe, and give it a generous timeout.

**Concurrency:** if your reviewer tool serializes runs that share a working directory, and this run
already claims the repo root for its duration, launch any second reviewer pass as a one-shot CLI
invocation rather than a second concurrent job in the same directory, or the two will conflict. Agent
6's own cross-validation follows the same rule.

**Its findings are LEADS, not findings.** Reproduce each claim against the actual code before acting
or reporting it. In a documented case all three of an external reviewer's contested claims were
false, including a described `case` statement that did not exist in the file, while its one useful
suggestion carried a wrong rationale and a patch that would not have fixed the stated problem. The
cross-check still earns its place, but only through verify-first discipline. The tell for a
fabricated premise is a hedge like "likely calls X" where the call does not exist. This applies to
external review bots in a push-review cycle too.

## The `name` parameter destroys the fan-out (case history)

SKILL.md carries the rule; this is the evidence behind it, root-caused
2026-07-20 after three consecutive runs in which every dispatched agent
returned nothing.

`name` switches the agent to `taskKind: "in_process_teammate"`. The
`SendMessage` tool documents the consequence outright: *"Your plain text output
is NOT visible to other agents."* Do not try to recover by messaging the agents
afterwards; a teammate must originate the message itself, and two runs proved
re-asking just discards the text again.

Cost of getting it wrong: five named agents did 18-50 tool calls each
and produced ~143,000 characters of report text, every byte dropped, including a
correct diagnosis of the exact defect CodeRabbit later caught. The fan-out did
not fail to find the bug; the gate failed to collect it.

## Maintaining the tooling

The recommended way to keep `static_checks.py` honest is a fixture suite: assert that every check
defined in `static_checks.py` fires on a fixture, or is explicitly listed as intentionally
fixtureless with a reason, so adding a check without a fixture fails the suite. That harness is not
shipped with this skill; if you extend the static checks, add one. This is the same principle as the
COVERAGE table and the FIX SWEEP table: a check with no artifact silently does not run, and a matcher
that stops matching reads exactly like a clean changeset.

`triggers.py --audit` validates that every item number in `triggers.json` still
exists in its patterns file, so renumbering an item cannot silently gate a
different one.
