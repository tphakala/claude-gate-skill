# Fix-Wave Review: the checklist and why each line exists

The gate's fixes are unreviewed code. This file is the checklist for reviewing them, and the record
of the escapes that put each line here.

**The governing fact.** Across seven runs, **every defect that escaped a gate
run lived in the gate's own fix wave, not in the reviewed diff.** In one run the seven agents
found real bugs in the input diff and the controller fixed them all; the reviewer then found three
real defects and every one was in the fix wave, zero in the reviewed diff. Two of the three were
textbook hits for checks the gate already owned. The checks were sound. They just never ran on the
code that had them.

The fixer cannot see these. Having just convinced yourself the function is right is precisely the
state that hides them. Green tests and lint are worth nothing here, because the fix wave wrote its
own tests, and in one run those tests turned out to assert against a copy of the shipped branch.

## Before you fix: think in the larger scope

Most fix-wave escapes were not bad edits. They were correct edits made without looking past the site
the finding named. The controller writes a FIX PLAN before touching code (SKILL.md Step 3.4); this is
what each column is defending against.

**Cluster findings by hazard first.** Several findings usually share one root cause. Fixing them in
report order produces N edits that interact; fixing the hazard produces one. It also stops you
answering the same underlying problem two incompatible ways in one wave.

**Name the hazard, not the site.** "A config field left at its zero value for an enabled feature is
fatal" is a hazard. "Line 88 is missing a check" is a site. Every sweep keyed on the site finds only
things that LOOK like line 88, and the expensive misses share a failure mode while sharing no syntax.

**Sweep BEFORE fixing.** `scripts/fix-sweep.sh` run afterwards audits the fix; run first it shapes
it. Knowing there are five sites changes what the right edit IS: it may mean one shared change rather
than five copies, or it may mean the finding is really about a missing invariant. Discovering the
other four afterwards means re-opening a decision you have already committed to.

**Enumerate the blast radius before editing, not after.** For the thing you are about to change, name
every caller, reader and writer, and say why each stays correct. This is the single highest-value
column in the plan.

**When the edit introduces or reroutes a shared helper, state each existing call site's calling
CONTEXT separately.** Not just "both sites write to the conn": *when* does each run, and what is
already true when it does? One run extracted `armWriteDeadline`, which collapses to an
immediate deadline when `shuttingDown` is set, and routed both write sites through it. The second
site, `sendTeardownBestEffort`, runs ONLY from the terminal sequence, which runs only after
`initiateShutdown`, so `shuttingDown` is always true there. The helper armed an already-expired
deadline, the poller refused the write, and `_, _ = c.conn.Write(raw)` discarded the error. The
best-effort TEARDOWN was silently never transmitted. Both call sites were correct in isolation; the
defect lived entirely in the assumption that one helper suited both contexts.

**State what the fix does to the NORMAL case.** A fix calibrated on the reported scenario is the
classic shape. A media-decode trim copied a decode buffer down when unused capacity exceeded 64 KiB. That
is right for the crafted file it was written for (129 KB slack against 2 KB of audio) and wrong for
everything else: a buffer grown by `append` carries up to a quarter of its length as headroom, so
past about a megabyte the threshold always trips. A 9-minute clip allocated an extra 151 MB, and
streams declaring an unknown length paid the copy for nothing. The mitigation made the optimisation a
net negative across a wide range of real inputs, and it was tested only against the attack.

**Prefer the minimal edit that makes the failure scenario impossible.** If you cannot see one, that
is information: the finding needs a design decision, so route it to maintainer-confirm rather than
inventing a larger fix under review pressure.

**Prove closure per fix, before starting the next.** Say how the failure scenario is now impossible,
ideally a test that FAILS on the pre-fix code. Apply the plan one hazard at a time and verify each,
so a defective fix is discovered on its own rather than under fourteen others.

## Fix shapes that are NOT yours to apply

Each of these has a ledger entry behind it. Propose them with the exact change you would make, and
let the maintainer approve; do not perform them inside a fix wave.

1. **Extracting a helper and rerouting existing call sites.** The write-deadline case above, and
   another run (a new `release()` helper at the pool teardown, with `Reset`'s failure paths left
   pinning the same sink). A brand-new helper has exactly one caller by construction, so "which other
   sites should call this?" is a question that only exists during the fix wave.
2. **Changing behaviour to satisfy a consistency or quality finding.** A Low finding rated
   "defensible, but a new decision the code does not state" was answered by making a rejected declared
   frame count fall through to a secondary source. In that container the secondary field is defined to
   hold an all-ones sentinel, so a file that had honestly reported "unknown" began reporting a bogus
   concrete count and the library could no longer read back what it wrote. Document it instead, and
   let the maintainer decide whether the behaviour should change.
3. **Adding a threshold, cap or mitigation calibrated on the reported scenario.** See the media-decode trim
   above. If a number has to be picked, the maintainer picks it.
4. **Any broad `replace_all` edit.** In one run a fix wave used `replace_all: true` to
   reword a comment and silently clobbered an unrelated sibling catalog entry that happened to carry
   the identical comment string, producing a false doc claim in a file nobody was reviewing. Edit
   sites individually, or enumerate every match first and say why each should change.

## The invasiveness ladder

Critical and High may be fixed structurally. Medium gets a minimal local edit: no new abstraction, no
rerouted call sites, no behaviour change. Genuinely-Low findings are batched into one follow-up
issue, with only zero-risk edits (a comment typo, a missing `type="button"`, `aria-label`,
`<label for>`, `focus-visible:`) applied inline.

Re-derive severity from the finding's ARGUMENT before applying the ladder. The ledger cuts both ways:
one entry records a fix wave doing behavioural damage on the strength of a Low label, and another
records an agent burying a real High defect under "consistency call, not a bug, test-only". The label
is unreliable in both directions; the argument is the evidence. **When the only correct fix is more
invasive than the re-derived severity earns, that is a maintainer-confirm, not a fix.**

## When this is mandatory

A fix wave that ADDS anything is non-trivial BY DEFINITION, **including docs and tests**. "Just
docs" and "just tests" is the rationalization that skips this step, and it is wrong in the direction
that costs most. Trigger on any of:

- a new function, helper, probe or guard
- a changed control-flow branch, or a new state variable
- any new or restructured test
- a doc/README code example
- a new constant, especially one a test asserts
- a comment or doc asserting a guarantee or safety property
- a fix that routes two code paths onto one shared helper
- a fix-to-a-fix, including one written while answering review feedback

That last trigger is cheap to check and escapes otherwise: post-gate commits in one run asserted
`${1:0:N}` is character-safe (nothing enforced the UTF-8 locale the claim depends on) and that
install.sh "requires jq to send telemetry" (its validator deliberately degrades without jq). Both
reached reviewers, not the gate.

## Staging the fix wave

**Never `git add -A`, `git add .` or `git commit -a`. Stage the files you edited, by name.** Review
agents run builds and tests throughout the gate, so artifacts appear in the tree AFTER the
pre-dispatch `git status` check and before you commit. One run pushed a 15 MB compiled
Go test binary this way, left by an agent that ran `go test -c`; it reached the PR and was noticed
only incidentally. If a bulk add is genuinely unavoidable, run `git status --porcelain` immediately
before it, read every `??` line, and check `git diff --cached --stat` for any file you did not edit,
paying attention to size. When the run reveals an artifact class the repo does not ignore, add the
`.gitignore` rule as part of the fix.

## The checklist

### 1. Dispatch a FRESH agent, scoped to the fix diff

Not the fixer. In one run the fixer wrote a new remote-shell probe, mutation-tested it, and shipped a
blind spot that reported the exact hosts the probe existed to reject as clean. A fresh agent scoped
to the fix diff found it in one pass.

### 2. Give it the STANDARD LENS SET, not only your own worries

You have just written the code, so you know exactly where it felt risky, and the prompt you author
reads as a list of those questions. The agent then answers all of them, correctly and in depth, and
never performs the ordinary review.

In one run a fresh reviewer worked through nine lettered interrogation points, found two High and
three Medium defects, refuted twelve non-issues, and did not mention that the fix had left two
byte-identical clamp blocks around a newly-shared helper. CodeRabbit caught it on the PR. It was a
textbook Agent 3 copy-paste-with-slight-variation finding, in code the fix wave itself created.

So: instruct the reviewer to run the standard lenses (Agent 1 reuse/duplication, Agent 2
correctness, Agent 3 quality/patterns, Agent 7 where tests changed) over the fix diff **in addition
to** the named concerns. Label your own list "additional concerns to interrogate" rather than the
scope. Require the COVERAGE table to state which lenses were applied. When a fix routes two code
paths onto one shared helper, ask explicitly: did merging them leave duplicated code around the
shared call?

### 3. Re-apply the matched ledger entries to the FIX DIFF

Any ledger entry that matched the changeset must be re-run over every file the fix wave adds or
edits. A new file is exactly where a known trap recurs.

In one run one of three escapes was a REPEAT of the existing cross-platform entries. They fired
correctly on the reviewed diff, and then the fix wave added a NEW test file with a hardcoded
`"ffmpeg"` skip gate (which skips unconditionally on Windows; the repo's own
`conf.GetFfmpegBinaryName()` exists for this) and nobody re-ran the entry against it.

### 4. Sweep by HAZARD, not by symbol

Grepping what the fix edited only finds sites that LOOK alike, and the expensive misses share a
failure mode while sharing no syntax. Name the hazard in one sentence, then enumerate every
construct that can realise it, however spelled.

For an unbounded-wait fix that means every `<-ch`, `wg.Wait`, `Wait(ctx)`, `select` with no
`ctx.Done`/`time.After` arm, and every `context.Background()` handed to something that blocks, not
just the one function that was patched. In one run the fix wave bounded an unbounded
cleanup wait and left two `c.Wait(context.Background())` calls in the same file, a ten-minute suite
hang, for CodeRabbit to find.

Report how many sites you checked, not just how many you fixed. Corollary: when most sites in a file
already use a safe local convention, a divergent site is evidence FOR a finding, not against it, so
count the convention's usages before ruling a deviation deliberate.

**Enumerate by the PRIMITIVE, and beware the site that legitimately omits ONE bound.** One run
retuned the timeout flags on a `curl` probe, and three rounds argued the flag choice inside
that one function while the file's OTHER `curl` call had no connect timeout at all, stalling every
profile fetch for curl's 300-second default. What hid it: that second site legitimately omits the
TOTAL cap (a CPU profile really does run for 30s), and the legitimacy of that one omission reads as a
complete answer for the site. Grep the primitive's own name (`curl`, `http.Client`,
`context.WithTimeout`, `fetch(`), not the function you edited, and produce a per-site table saying
which bounds each carries; where a site omits one deliberately, say why EACH omission is correct,
because "no total cap here" is true and says nothing about the connect phase.

### 5. A new lifecycle-transition helper has exactly one caller by construction

When the fix extracts or adds a helper that drops references, resets state, disarms, closes or
detaches (`release`, `reset`, `teardown`, `clear`, `close`) in response to a resource-retention or
stale-state finding, "which other sites should call this?" is a question that exists only during the
fix wave and never during the original review.

Enumerate every other site performing the same transition on the same type: grep every write of the
fields the helper clears, and every method whose contract includes "starts a new stream / ends this
one / hands the object back" (`Reset`, `Close`, `Flush`, `Put`, `Stop`, `Shutdown`). State why each
non-caller is exempt.

**Read the helper's doc comment as the specification: when it is broader than its call sites, the
gap IS the finding.** One run fixed sink+error retention in a `sync.Pool` teardown, the site
the finding named, and left `Reset`'s failure paths pinning the same sink. Two external bots caught
it. Cheap tell: when the fix wave adds a test for the new helper, ask which other callers should
share that invariant, and extend the test to them.

### 6. An added EXCEPTION or changed GUARANTEE invalidates every restatement of the old claim

Not just the one at the edit site. Re-reading the file you touched cannot find the other
restatements; only a search can. GREP the claim across the whole repo (README, `doc.go`, package
comments, code comments, test names, and the PR body) and reconcile every hit, listing them in the
fix report.

Two findings reached PR review in one run for exactly this: a documented "bit-exact except
at DBRange 180" exception was applied to two of the three places the exactness claim lived, and a
mode-regression repair shipped a comment claiming `os.Create`'s `0666&^umask` semantics while the
code set a fixed 0644. Both were in prose the FIX WAVE wrote, and both were missed because the
agents reviewed the pre-fix text and the fix-wave reviewer read the changed files rather than
searching for the claim.

Treat every comment the fix wave ADDS that asserts a guarantee ("callers expect X", "this guarantees
Y", "matches Z") as a claim to verify against the code it sits on.

### 7. Compile every code example the fix wave adds to a README, docs or godoc, verbatim

Build it against the module in a scratch dir. A doc snippet is code that users paste. One run
shipped a README example declaring `left`/`right` and then calling `DotProduct(samples, coeffs)`,
which does not compile.

Related, from the same run: a new named constant introduced to DECOUPLE two knobs must not be an
alias of the knob it decouples from (`const minXDot = minXElements` decouples nothing, so a comment
claiming it does is false), and a test asserting a dispatch threshold or flag must reference the
SAME symbol the dispatcher reads. Verify by mutation: raise the real constant and confirm the test
fails.

### 8. A mechanical check counts only if it ran under constraints that COMPILE the changed files

When changed files carry `//go:build` tags or `_GOOS`/`_GOARCH` filename suffixes that exclude the
local platform, the local run is not evidence and "clean" from it is a false claim.

On one run, `golangci-lint run ./i16/` on darwin/arm64 reported "lint clean" for an amd64-only
file the linter never compiled; under `GOOS=linux GOARCH=amd64` the same run reported 2 issues.
Local `go test -cover` measured the arm64 NEON path while the changed test file was amd64-only. Same
root cause as an earlier coverage miss: a mechanical baseline run in the wrong place.

Set `GOOS`/`GOARCH` to match the changed files' constraints, or run on a host that satisfies them,
and state in the report which constraints each check ran under. Generalize beyond Go: any matrix'd
or conditional build needs its checks run under a configuration that includes the changed files.

**Baseline comparisons have the same failure.** A "no new findings vs baseline" check must baseline
against the BASE branch, not the current branch state. In one run the baseline was
captured from the current branch, so 11 golangci-lint findings introduced by earlier commits of the
same unpushed branch passed unseen and failed CI.

### 9. Every error the fix wave chooses NOT to propagate needs an explicit disposition

Propagate, log with context, or a comment stating why discarding is correct. Guarding one error on a
line does not dispose of another: the escaped case added a `ctx.Err()` cancellation guard and left
the returned `err` silently discarded, inside a function whose own comment warned that a silent
misclassification "would quietly invalidate every number this harness exists to produce". The guard
and the warning were written in the same edit.

Extend this to measurement harnesses: a discarded error inside a `testing.AllocsPerRun` or
`b.ReportAllocs` closure lets a zero-alloc test pass against an implementation that always errored
(observed in a prior run).

### 10. Newly-ADDED logic gets the full lens set, not a single isolation pass

When a fix ADDS logic rather than tweaking a line (a new function, a new state or enum variant, a
new terminal UI branch, a new async handler), re-run the relevant lenses over the added code,
because the review agents never saw it. Specifically (observed in a prior run):

- grep every OTHER site that writes the same state field the new code writes and confirm each
  preserves or supersedes rather than clobbers it. A clobber lives in a DIFFERENT function than the
  one you just wrote.
- for a new latched or terminal state, walk the supersession matrix: a sibling refresh returning
  idle keeps it; a different running entity switches to it and does not latch; a terminal arriving
  from the other async path during an in-flight fetch is not overwritten.
- if the added code mirrors a guard a sibling component already has, port ALL of that sibling's
  guards, not just the obvious one.

A single "is this function correct in isolation" re-read, even an adversarial model pass, cannot
structurally catch these.

### 11. Shared state, embedded structs, comment staleness

- If the fix touches a context, mutex, atomic or channel field, grep every other reader and writer of
  that field and confirm the fix creates no new race or lifecycle conflict.
- If the fix initializes or modifies a field on an embedded struct, check that struct's lifecycle
  methods for conflicts; they may cancel, replace or override the value.
- Any comment within 5 lines of the fixed code must still describe the behavior accurately.
  Fix-then-forget is the top source of stale comments.

### 12. Re-run propagation and codegen integrity over the FIXES

If a fix edited an EXISTING value in the source locale (not a newly-added key), the project's sync
command will NOT propagate it: sync fills only MISSING keys, so the changed value stays in the source
language in every other locale and validation does not flag it. Propagate manually to every
non-English locale, then confirm no locale still holds the prior English string for that key.

Generalizes: whenever the gate's own fixes touch a source artifact with a propagation or codegen step
(i18n values, generated schema, generated types), re-run the relevant integrity check over the
FIXES, because the review agents only saw the pre-fix state. Carve-out: the fix only ADDS new keys.

## A stalled or empty reviewer is a MISSING review, not a passed one

In one run the fresh-agent re-review was dispatched and appeared to stall, the controller proceeded on
its own reasoning, and three in-scope findings escaped to the PR reviewer, all in fix-wave code.

Crucially, the controller's self-review had covered the risky SEMANTICS it was already thinking
about (aliasing, numeric bounds, caller regressions) and missed the MECHANICAL items: an orphaned
function parameter, an error discarded with no disposition, a hardcoded binary name. When the agent
does not deliver, walk this checklist explicitly against the fix diff rather than re-deriving the
parts that felt risky.

Counter-caution from the same period: a transcript reading 136 bytes with a stale mtime is NOT a
liveness signal. In one run that was misread as a stall; all six agents later delivered, and four
had found a High bug the controller's fallback checklist missed. Confirm death before declaring it.

## Mutation-testing protocol

A mutation harness has two silent failure modes that both misreport in the dangerous direction, and
both fired in one session:

1. **Verify each mutation actually applied.** Diff the mutated file against the original before
   trusting any "survived". A substitution whose anchor did not match leaves the file unchanged, and
   an unapplied mutation is indistinguishable from a surviving one. Make the mutator fail loudly on
   a missing anchor.
2. **Detect a kill from the runner's authoritative summary** (its `N passed, M failed` line or exit
   code), never by grepping a stream for failure text. FAIL lines went to stderr while the harness
   read stdout through `2>/dev/null`, so genuinely KILLED mutations were reported as SURVIVED and
   nearly triggered "fixes" to healthy tests.
3. **Restore the original and confirm the suite is green between mutations**, so one leftover
   mutation cannot contaminate every later verdict.
4. **Never restore with `git checkout`/`git stash`.** Copy the file aside and restore with `cp`. A
   `git checkout -- <file>` restore silently reverted the controller's own uncommitted fixes in the
   same file. Better still, forbid in-repo mutation entirely and mutate a copy under /tmp.
5. **`cp -a` of a git WORKTREE does not give you an isolated copy.** A linked worktree's `.git` is a
   one-line pointer file, not a directory; the copy resolves to the original worktree's gitdir and
   shares its index, so a `git checkout -- .` "in the copy" mutates the real repo. Use
   `git archive HEAD | tar -C /tmp/x -x` instead, which produces a git-free tree.
6. **`go test -overlay` does not exist as far as a STRUCTURAL test is concerned.** The overlay
   remaps what the COMPILER reads. A test that opens the tree itself at run time (`parser.ParseFile`,
   `os.ReadDir`, `go/packages`, anything walking source to assert a property) reads the real file
   from disk and never sees the mutation. It passes, and the harness records SURVIVED for a mutation
   the suite was never shown. Found in the field: the first two mutations of a run "survived" this
   way, and the operator had to copy the package into a scratch module and mutate on disk to get a
   true verdict. Detect it before trusting a run: if the package under test greps, parses or walks
   its own source, `-overlay` is the wrong tool and only on-disk mutation is valid.
7. **Sweep for residue afterwards, and prove the suite is green again.** Restoration is exactly as
   failure-prone as application, and it fails silently in the same direction. A restore built on
   `git checkout <file>` cannot remove a file the mutation CREATED, because git has never heard of
   it. In the field that left three sabotages resident in the tree (including a live import and a
   non-constant-time compare) plus one file rolled back to a stale staged state, all discovered only
   because the operator happened to grep for their own marker string.

   Make it non-optional, and make it produce an artifact:

   ```bash
   # 1. every mutation carries a unique marker, so residue is greppable
   git grep -n 'MUTANT_a3f9' -- . ; test $? -eq 1 || echo "RESIDUE LEFT IN TREE"
   # 2. nothing untracked was left behind
   git status --porcelain
   # 3. the suite is green again on the restored tree
   <the project's test command>
   ```

   All three, every time. "I restored it" is not evidence; a clean grep, a clean
   `git status --porcelain` reading BOTH columns, and a green suite are.

## Quantifier polarity in comments the wave WRITES

Three consecutive fix waves in one run each shipped a false comment, including the wave whose stated purpose was removing nineteen of them. The class does not self-terminate, because a wave rewriting a comment reasons about the SENTENCE it is replacing rather than about the code's control flow, and prose-editing mode is not code-reading mode.

Polarity is the specific casualty. The sharpest instance stated the INVERSE of the function it sat on: "Everything else surfaces" documented a predicate returning true for six enumerated conditions and false otherwise, where the caller treats false as "absorb into a 200". Absorbing was the default; surfacing was the enumerated set. A maintainer reading it would conclude an unclassified fault reaches the caller when it is silently swallowed, which is the exact monitoring blind spot the same paragraph warned about.

For every comment the wave writes containing a quantifier (`every`, `all`, `everything else`, `only`, `none`, `both`, `the one X`) or describing a default, fallback or absorbed class:

1. Restate the code's actual control flow in one sentence, then compare DIRECTION. For a predicate, name which return value is the enumerated set and which is the default, and confirm the comment assigns the behaviour to the right one. "Everything else <verb>s" is correct only when the DEFAULT branch does that verb.
2. Re-read the whole comment block around any line the wave edits. The change that prompted the edit frequently stales a neighbouring sentence: here, adding `Unavailable` to a set left the call-site comment two lines above still enumerating "a timeout, a cancellation or a throttling refusal".
3. When false comments are the wave's dominant finding class, the fix-wave review MUST include a pass that falsifies every comment the wave itself wrote, one at a time, against the code it sits on. Reviewing only the code changes misses this entirely, because the comments compile.

