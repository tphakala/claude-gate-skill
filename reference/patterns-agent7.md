# Agent 7: Test Quality

Review the CHANGED TEST FILES only (Go `_test.go`, `*.test.ts`/`*.spec.ts`, Playwright specs,
fixtures and helpers) for whether the tests would actually catch a regression.

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table over the assigned test files. Classify each finding **[CHANGED]** or
**[PRE-EXISTING]**.

This agent reviews test files only. Production-code defects you notice belong to Agents 1-3: note
them, do not fix here.

## Step 0 (deterministic, BEFORE the semantic checks): measure coverage of the changed lines

Run the language's coverage tool over the changed packages and map uncovered lines back to the diff
(Go: `go test -coverprofile=/tmp/cov.out ./pkg/ && go tool cover -func=/tmp/cov.out`; TS/JS:
`vitest run --coverage`). Report every changed non-test line the suite never executes.

This is a floor, not a ceiling: coverage proves a line ran, never that an assertion would fail, so it
PRECEDES the mutation-style analysis rather than replacing it. Triage each uncovered line rather than
auto-fixing; sometimes the answer is a test, sometimes deletion of genuinely dead code.

Watch specifically for **a guard duplicated at two layers**, where a public entry point's check makes
an internal helper's identical check unreachable from every test going through the front door. That
is real code with no test, and it is invisible to mutation testing aimed at the public API. Escaped
in a prior run: seven agents including a mutation-testing pass shipped an untested guard in
`xcorrLags`, and codecov caught it post-push at 77.8% patch coverage. Nobody had run `go test -cover`.

**Constraint check first**: the coverage run only counts if the changed files actually
COMPILE into it. When a changed file carries a `//go:build` tag or a `_GOOS`/`_GOARCH` filename
suffix excluding the local platform, a local run silently measures the OTHER platform's code path.
Run coverage under `GOOS`/`GOARCH` matching the changed files' constraints, and state in the report
which constraints the run used. Applies to any language with conditional compilation or a build
matrix.

## Mutation testing

If you mutation-test, follow the protocol in `reference/fix-wave.md` ("Mutation-testing protocol").
It has two silent failure modes that both misreport in the dangerous direction, plus a restore step
that has previously destroyed the controller's uncommitted fixes. Do not improvise it.

## Checklist

1. **Trivially passing assertions**: interactions behind `if (await x.isVisible())`, truthy-only
   state-change checks, length-only array comparisons, loose prefix matches instead of exact keys,
   counter assertions a warm-up already satisfies, `assert.NotEmpty`/truthy where a content or delta
   assertion is needed.
2. **Tests that do not exercise the path**: asserting an absence without first proving the
   precondition state, missing negative/default-branch assertions, missing variant/edge/multibyte
   coverage, boundary inputs that never reach the boundary branch, integration tests stopping before
   the callback's final observable result.
   - **An exported entry point orphaned by its own refactor.** When a diff extracts an
     unexported helper that an exported function now merely delegates to, AND the tests move to
     the helper, ask what still covers the exported one. Gut its body and re-run: if the suite
     stays green, the entry point is untested whatever the coverage number says. A private twin
     can be exhaustively tested while its public wrapper is dead, because the wrapper's only
     remaining job is a binding no test exercises (observed in a prior run: moving a rate limiter left `Run`,
     the sole place the interval binds to the loop, with zero callers, and gutting it kept
     three packages green).
   - **A structural guard that selects its inputs by literal filename.** A test that enforces a
     property by parsing or walking source (`parser.ParseFile`, `os.ReadDir`, `go/packages`)
     must select inputs by directory walk with an explicit exemption list and a stale-exemption
     check. A literal filename stops covering the package the moment the package grows, and the
     guard's own defect class reappears one level up: adding `token.go` with a
     non-constant-time compare left a credential guard green. Verify by ADDING a violating file
     and confirming the guard fails. A guard you have not seen fail is a guard you have not
     tested.
   - **Unchecked SETUP is the same hazard one step earlier.** When a fixture builder runs commands
     whose return codes it ignores (`subprocess.run` with no `check`, a shell helper with no `set -e`,
     an ignored `err` from a seed/insert/mkdir), a setup that FAILED leaves an empty fixture, and
     every absence assertion then passes for entirely the wrong reason. Flag an unchecked setup step
     in any test whose assertions are absences or counts, and require a positive control: assert the
     fixture contains what it declared before asserting anything about behaviour. Found in this
     skill's own suite, where a fixture whose `git add` failed left files on disk but
     untracked, so discovery correctly reported "nothing found" and the case asserting exactly that
     went green.
3. **Flaky/non-deterministic tests**: magic sleeps and fixed timeouts (use auto-wait or
   wait-for-response), `setTimeout` inside `page.evaluate`, in-memory SQLite without
   `SetMaxOpenConns(1)`, subprocess calls without timeout or stderr capture, and in Rust a
   `#[tokio::test]` that sleeps to sequence two tasks rather than awaiting a notify or channel.
4. **Magic literals in tests and fixtures**: hardcoded contract strings, defaults and tuning numbers
   that should reference exported constants or shared helpers; hardcoded values in mock expectations.
5. **Mock cleanup and isolation**: missing `vi.clearAllMocks()`/`restoreAllMocks()` or custom-state
   reset between tests; mocked work whose invocation is never verified.
6. **E2E scope and spy effectiveness**: page-global selectors when multiple component instances
   exist, final-value assertions where a setter-call count is required.
7. **Other**: tests re-implementing production logic instead of calling the shared helper, unsafe DOM
   property access in assertions (`.trim()` on possibly-null `textContent`), non-fatal `assert.Len`
   before indexing, missing HTTP status assertion before decoding, `defer` instead of `b.Cleanup` in
   benchmarks, missing `t.Parallel()` in independent table subtests.
8. **Missing differential/property test for a parser/encoder/format change**: such a change needs
   (a) a differential test against the reference implementation it replaced or must stay consistent
   with, and (b) a property/fuzz test asserting invariants over generated input (never-panic,
   round-trip, dial-safe output). Example tables alone are exactly how the `ws://host/path`
   regression and the stray-`]` parse bug escaped. Severity Medium even when the tables look
   thorough. **A fuzz target asserting only "does not panic" finds nothing** (observed in a prior run:
   thirteen such targets, and a clean fuzz run was accepted as evidence of correctness it cannot
   provide). Require a real invariant. Read the detail section "Differential and Property Tests for
   Parser Changes (item 8)".
9. **Wall-clock / day-boundary flakiness**: a test deriving its expected day/date/"today"
   from `time.Now()` flakes across midnight and in eastern timezones (`Truncate(24*time.Hour)` is UTC
   midnight). Require a fixed injected clock or an interior anchor (noon in the test's location).
   Also flag tests asserting stdlib timezone behaviour instead of the production save/query contract.
   A fixture that MODELS a serialization round trip must perform the real `json.Marshal`/`Unmarshal`,
   never approximate it (`Round(0)` drops the monotonic reading but keeps `loc`, which is exactly the
   field a round trip rewrites). When the diff compares or formats time, state which `TZ` the suite
   ran under and include `TZ=UTC`; a green run in one zone is not evidence.
   Severity Medium. Read the detail section "Wall-Clock / Day-Boundary Flakiness (item 9)".
10. **Cross-platform test assumptions (Windows/macOS)**: a test green on Linux CI that fails elsewhere because it bakes in a Unix assumption:
    hardcoded `/` paths, file modes/chmod, symlink-create privilege, coarse clocks, signals, macOS
    `/private` symlinked temp dirs, `filepath.Join`-built paths fed to forward-slash matchers (pairs
    with Agent 2 item 20). Also flag a hardcoded binary name in a skip gate where the repo has a
    platform-aware helper (`conf.GetFfmpegBinaryName()`), which skips unconditionally on Windows.
    Apply this lens to EVERY path/symlink test in the file, not only the first one noticed. Do NOT
    flag code already guarded by a build tag, `runtime.GOOS` check, or an OS-reasoned `t.Skip`.
    This is the axis of VALUES the test reads; item 18 below carries the other two, what the machine
    must have INSTALLED and what it must be able to REACH.
    Severity Medium. Read the detail sections "Cross-Platform Test Assumptions" and its full-item
    text.
11. **Cancellation/timeout test that never asserts the cancellation was observed**:
    success must be a POSITIVE assertion that the signal was seen (callee returned
    `context.Canceled`, a cancel hook fired, status went Cancelled), not merely that `Stop()`/
    `Cancel()` returned. Also flag the blocks-on-unrelated-channel-plus-fallback-timer shape as a
    goroutine leak. Carve-out: a stop-returns-within-timeout test whose sibling covers the
    observed-cancellation contract. Severity Medium. Read the detail section "Cancellation Test Never
    Asserting Observation (item 11)".
12. **Absolute wall-clock duration upper-bound assertion on the code under test**:
    `assert.Less(elapsed, budget)` around a direct call measures the runner (CPU load, `-race`,
    syscall cost), not correctness. Assert the RESULT or downgrade to `t.Logf`. Carve-out: deliberate
    timing tests with an injected fake clock, or a generous CI-safe bound with a documented why.
    Severity Medium. Read the detail section "Absolute Duration Upper-Bound Assertions (item 12)".
13. **Discarded or ABSENT teardown in a test `defer`/`t.Cleanup`**:
    `_ = x.Close()` in cleanup masks handle/lock/fd leaks that surface as flakiness; require
    `assert.NoError(t, x.Close())` inside the cleanup (assert, not require, so it does not
    `runtime.Goexit` from the cleanup goroutine). **Also flag the ABSENT teardown, not only the
    discarded one:** a helper constructing a closable resource (logger, DB handle, server, temp root)
    that never calls Close/Stop/Shutdown at all slips past a check phrased around "discarded error",
    because there is no error to discard. When one diff adds two or more helpers of the SAME shape,
    diff them against each other: a cleanup step present in one and missing in another is the tell.
    Rust gets most of this from `Drop`; the residue is what `Drop` cannot express: a
    `#[should_panic]` with no `expected = "..."` passes on ANY panic, and a spawned task the test
    never awaits outlives it. Severity Minor. Read the detail section "Discarded Teardown Errors in Tests (item 13)".
14. **Test asserts a `runtime.GOOS`-gated function's active-OS branch with no matching skip**: the platform dependence lives in the CALLEE (its body or a `_GOOS.go` sibling), so
    the test reads clean yet fails on macOS/Windows runners. For each production symbol a changed
    test calls, check for GOOS gating and require a `t.Skip`, a matching build tag, or an OS-invariant
    assertion. Severity Medium. Read the detail section "GOOS-Gated Callee Asserted Without a Skip
    (item 14)".
15. **A test that re-implements the branch it is testing, or asserts via `grep` on the source**: copying a production condition into the test body and asserting on the copy proves
    only that the copy works, so reversing the SHIPPED condition leaves the suite green. Two other
    costumes: a `grep` for a slug or constant proves the string exists, not that the right branch
    reaches it; a `grep` for an assignment at a given indentation proves nothing about whether it runs
    after the operation it claims to record. Flag any test whose setup contains an `if`/`case`
    mirroring one in the code under test, or that asserts by grepping the source. The fix is to load
    the real function and stub its collaborators so the shipped branch decides the outcome. **Verify
    by REVERSING the production condition: if the suite stays green, the test is a re-implementation.**
    Severity Medium (High when the branch is the diff's whole point). Read the detail section "Tests
    That Re-implement the Branch They Test (item 15)".
16. **An assertion placed where its property holds by construction**: an assertion
    that cannot fail proves nothing and lets the fix it guards be reverted with the suite green.
    Check that the asserted property is actually contingent at that point. Also flag a concurrency
    test whose goroutines all use the SAME input, which cannot detect shared state. Item 19 below
    carries the harder dialects, where the check LOOKS derived and its mechanism still cannot
    distinguish the states its name claims to.
17. **A discarded error inside a measurement closure**: an error dropped
    inside a `testing.AllocsPerRun` or `b.ReportAllocs` closure lets a zero-alloc test pass against
    an implementation that always errored. The swallowed-error lens is usually applied to teardown
    and assertion sites but not to the measured closure of an allocation or timing harness, where an
    early error return is exactly what makes the measurement look good. Severity Medium.

18. **A test whose verdict the MACHINE decides rather than the code**: environment coupling gets read as *what values does this test READ*
    (umask, `$TMPDIR`, `TZ`, locale), which is one axis of three, and the other two survive that
    lens however carefully it is applied. Mutation testing cannot see any of them, since every
    mutant needs the artifact too. Two shapes:
    - **A test that REQUIRES an artifact**: a subprocess (`Command::new`, `exec.Command`,
      `subprocess.run`, `spawn`, a shell pipeline in a fixture) or a needed binary, service, font or
      certificate store, which FAILS rather than skips when absent. Flag it even when the binary is
      ubiquitous. Require an in-process API, or a stated environment contract: skip loudly where the
      artifact is absent by design, FAIL where a supported image promises it.
    - **A test that asserts a STAGE beyond the behaviour under test**, whose reachability the
      machine decides. Assert a POSITIVE boundary signal that step N completed, not merely the
      absence of step N's failure, which a branch that never ran also satisfies.

    Sweep the CLASS, not the named instance. Severity Medium, High on the default CI path. Read the
    detail section "A Test Whose Verdict the Machine Decides (item 18)".
19. **A check whose own mechanism cannot distinguish the states its name claims to**: it reads as thorough, both operands look derived, and it passes
    precisely the input it exists to reject. Three dialects:
    - **The expectation derived from a VALUE rather than what DECLARES the shape**, so a field the
      fixture leaves unset is outside the guard and `omitempty` removes it from both sides.
    - **The production rule RE-IMPLEMENTED rather than called.** A check over a SECONDARY artifact
      must call production; a test of the PREDICATE ITSELF must not, or it is a tautology.
    - **A sweep whose varied dimension does not move the value** (input length against a prefix cut).

    One verification covers all three: perturb what the check claims to pin and require the suite to
    go red. Severity High when the check is the only guard on a contract. Read the detail section
    "A Check That Cannot Distinguish the States It Names (item 19)".
20. **A test that violates the very contract it demonstrates, which no mutation can catch**: a value obtained from an API documenting a validity window ("valid only until the next
    call", "the slice aliases the buffer", "invalid after Reset/Close/Next") read AFTER the call that
    invalidates it. Mutation is blind here by construction, since mutant and original both satisfy
    the contract or both violate it. The tell is a value captured before a mutating or advancing
    call and dereferenced after it. Severity Medium, High when the test is the contract's only
    guard. Read the detail section "A Test That Breaks the Contract It Demonstrates (item 20)".

---

## Detail Sections

This agent reviews ONLY changed test files (Go `_test.go`, `*.test.ts` / `*.spec.ts`, Playwright E2E specs, and test fixtures/helpers). It runs only when the changeset includes at least one test file; if no tests changed, skip this agent entirely. The focus is whether the tests would actually catch a regression: do they exercise the real path, assert something meaningful, and stay deterministic. For tests that game production code or skip the fixed path, see "Test-Passing Hacks" and "Tests Not Exercising the Fixed Code Path" in the Agent 3 section.

## Flaky and Non-Deterministic Tests

Tests that pass or fail based on timing, environment speed, or connection-pool behavior rather than on the code under test. These erode trust in CI and waste time.

### Magic Sleeps and Fixed Timeouts in E2E

Hardcoded waits race the system: too short and slow CI fails falsely, too long and the suite drags. Worse, a `setTimeout` inside `page.evaluate()` lets the test proceed (and pass) before the awaited state ever exists.

```ts
// BAD: fixed sleep, flaky on slow runners, wasteful on fast ones
await button.click();
await page.waitForTimeout(300);
await expect(panel).toContainText('Saved');

// GOOD: let Playwright auto-wait on the real condition
await button.click();
await expect(panel).toContainText('Saved');

// BAD: setTimeout inside page.evaluate, no guarantee the element appeared
await page.evaluate(() => new Promise((r) => setTimeout(r, 500)));

// GOOD: wait for the actual DOM state or network response
await page.waitForResponse((res) => res.url().includes('/api/v2/settings') && res.ok());
```

When to flag: any `page.waitForTimeout(...)`, `setTimeout` inside `page.evaluate()`, or fixed `sleep`/`time.Sleep` used to "let things settle" instead of waiting on a concrete condition or response.

### In-Memory SQLite Connection Flakiness (Go)

An in-memory SQLite database lives on a single connection. If the `database/sql` pool opens a second connection, the query hits a fresh empty database and the test fails intermittently.

```go
// GOOD: pin the pool to one connection so all queries see the same DB
sqlDB, err := gormDB.DB()
require.NoError(t, err)
sqlDB.SetMaxOpenConns(1)
t.Cleanup(func() { _ = sqlDB.Close() })
```

When to flag: a test opens an in-memory SQLite database (`:memory:` or `file::memory:`) without `SetMaxOpenConns(1)` and an explicit close in cleanup.

### Subprocess Execution Without Timeout or Stderr

Running an external binary in a test with `.Output()` can hang the whole suite if the binary blocks, and it discards stderr, hiding why a failure happened.

```go
// BAD: can hang forever, stderr lost
out, err := exec.Command("flac", "-d", path).Output()

// GOOD: bounded by context, stderr captured for diagnostics
ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
defer cancel()
out, err := exec.CommandContext(ctx, "flac", "-d", path).CombinedOutput()
```

When to flag: any `exec.Command(...).Output()` (or `.Run()`) in a test without `context.WithTimeout` + `exec.CommandContext`, or that drops stderr.

### Wall-Clock and Day-Boundary Flakiness (Go)

A test that anchors its expected day/date on `time.Now()` passes almost always and fails for a few seconds around midnight, or in CI runners set to an eastern timezone. These slip code review because the assertion looks reasonable and the local run is green.

```go
// BAD: Truncate is UTC midnight; in UTC+11 the +1h nudge rolls to the next calendar day,
// so the "same day" assertion fails for runners started after ~13:00 UTC.
now := time.Now().Truncate(24 * time.Hour)
isNew, _ := tracker.CheckAndUpdateSpecies("Turdus merula", now.Add(1*time.Hour))
assert.False(t, isNew) // flaky near the boundary in eastern zones

// BAD: two independent time.Now() reads compared by day flip across midnight
tracker.CheckAndUpdateSpecies(sp, time.Now())
isNew, _ := tracker.CheckAndUpdateSpecies(sp, time.Now()) // different day if midnight passed

// GOOD: pin an interior anchor (noon) in an explicit location; never rolls on a small nudge
loc := time.Local
now := time.Now()
base := time.Date(now.Year(), now.Month(), now.Day(), 12, 0, 0, 0, loc)
isNew, _ := tracker.CheckAndUpdateSpecies("Turdus merula", base.Add(1*time.Hour))
assert.False(t, isNew)

// GOOD: inject a fixed clock so the test is deterministic regardless of when/where it runs
clk := clock.NewMock(); clk.Set(time.Date(2026, 6, 15, 12, 0, 0, 0, time.UTC))
```

**When to flag:** a test that derives an expected day/date/"today" from `time.Now()` (alone or `time.Now().Truncate(24*time.Hour)`), compares two `time.Now()` reads by day, or builds a day boundary from `time.Now()` without pinning to a fixed or noon-anchored time. Also flag a "timezone test" that only asserts stdlib behavior (`time.In` preserves the instant, `Format` matches a layout) instead of the production save/query contract; rewrite it to drive the real save/read path with a non-UTC input and assert what is stored vs. displayed.

```bash
# Tests building day expectations off the wall clock
grep -rnE "time\.Now\(\)\.(Truncate|Round)\(|time\.Now\(\)\.Date\(\)" --include="*_test.go"
```

## Assertions That Pass Trivially

The most dangerous test smell: the test runs green even when the behavior it claims to check is broken. Each of these weakens an assertion until it proves almost nothing.

### Conditional Interaction and Masked Assertions in E2E

Wrapping an action or assertion in `if (await locator.isVisible())` means a UI regression that removes the element makes the condition false, the block is skipped, and the test passes silently.

```ts
// BAD: regression hides the element -> branch skipped -> green
if (await saveButton.isVisible()) {
  await saveButton.click();
  await expect(toast).toContainText('Saved');
}

// GOOD: assert visibility, then act unconditionally so a missing element fails
await expect(saveButton).toBeVisible();
await saveButton.click();
await expect(toast).toContainText('Saved');
```

When to flag: `if (await x.isVisible())` (or `.count() > 0`) guarding a click or assertion for an element that should always be present.

### Truthy-Only and Ineffective State-Change Assertions

Asserting a value is merely truthy does not prove it changed. If the action silently failed and the UI still shows the prior value or a placeholder, a truthy check still passes.

```ts
// BAD: stale value or placeholder is still truthy
const updated = await field.textContent();
expect(updated).toBeTruthy();

// GOOD: capture the baseline and assert it actually changed
const before = await field.textContent();
await triggerUpdate();
await expect(field).not.toHaveText(before ?? '');
```

When to flag: `expect(x).toBeTruthy()` (or non-empty checks) used to prove a state transition, instead of comparing against the captured pre-action value.

### Length-Only and Incomplete Array Verification

Comparing only the length of a slice or array passes even when the contents are wrong, masking sorting, mapping, or filtering regressions.

```go
// BAD: passes as long as counts match, contents ignored
assert.Len(t, got, 3)

// GOOD: assert contents, order-insensitive or exact as the case requires
assert.ElementsMatch(t, []string{"a", "b", "c"}, got)
// or, when order matters:
assert.Equal(t, []string{"a", "b", "c"}, got)
```

When to flag: `assert.Len` / `expect(arr).toHaveLength(n)` used as the only check on a collection whose contents or order matter.

### Loose Prefix Matches Instead of Exact Keys

Asserting that "some key starts with prefix X" produces a false positive when an unrelated key shares the prefix, hiding the fact that the expected key was never created.

```go
// BAD: passes if ANY key has the prefix, even an unrelated one
found := false
for k := range store {
    if strings.HasPrefix(k, "rate_limit:") {
        found = true
    }
}
assert.True(t, found)

// GOOD: assert the exact keys you expect to exist
_, ok := store["rate_limit:192.0.2.1"]
assert.True(t, ok)
```

When to flag: presence checks by prefix/substring over a map or set when the specific expected key is known and should be asserted directly.

### Flawed Counter Assertions (greater-than-zero after warm-up)

A test that makes warm-up calls (which bump a counter) then asserts the counter is simply `> 0` passes even if the phase under test never ran, because the warm-up calls alone satisfy it.

```go
// BAD: warm-up already pushed the counter above zero
warmUp(engine)
runPhaseUnderTest(engine)
assert.Greater(t, engine.calls.Load(), int64(0)) // trivially true

// GOOD: snapshot after warm-up, assert strictly more afterward
warmUp(engine)
before := engine.calls.Load()
runPhaseUnderTest(engine)
assert.Greater(t, engine.calls.Load(), before)
```

When to flag: a mock/atomic counter asserted as `> 0` (or non-nil) when earlier setup could have incremented it; require a snapshot-and-delta comparison instead. Related: "Unverified Side-Effects in Tests" below.

### Unverified Side-Effects in Tests

A test runs concurrent or mocked code but discards the results without confirming the mocked dependency or critical path was actually hit, so it passes even when the core logic is bypassed.

```go
// GOOD: instrument the mock and assert it was exercised
var processed atomic.Int64
mock.ProcessFn = func(d Detection) { processed.Add(1); /* ... */ }

runWorkers(t, mock)
require.Equal(t, int64(wantCount), processed.Load())
```

When to flag: a test that invokes work through a mock or goroutines but never asserts the mock was called or the path executed (no counters, no verification hooks).

### Missing HTTP Status Assertion Before Decoding

Decoding a response body without first asserting the status code masks the real failure: a 500 returning HTML makes the JSON decoder fail with a confusing syntax error instead of pointing at the bad status.

```go
// GOOD: assert status first, then decode
require.Equal(t, http.StatusOK, rec.Code)
var resp DetectionResponse
require.NoError(t, json.NewDecoder(rec.Body).Decode(&resp))
```

When to flag: a test decodes/unmarshals an HTTP response body before asserting the expected status code.

### Non-Fatal Length Assertions Before Indexing

Using a non-fatal `assert.Len` and then indexing the slice lets the test continue past a failed length check and panic with an out-of-bounds access, crashing the suite instead of failing the case cleanly.

```go
// BAD: assert.Len is non-fatal; the next line panics if empty
assert.Len(t, results, 2)
require.Equal(t, "expected", results[0].Name)

// GOOD: require.Len aborts the test before indexing
require.Len(t, results, 2)
require.Equal(t, "expected", results[0].Name)
```

When to flag: `assert.Len` / `assert.NotEmpty` immediately before indexing a slice or map; use `require.*` so the test stops on failure.

### Unsafe DOM Property Access in Assertions

Calling string methods like `.trim()` directly on a possibly-null DOM property (`textContent`) crashes the test with a TypeError when the element is empty or missing, rather than failing the assertion cleanly.

```ts
// BAD: textContent can be null -> "Cannot read properties of null"
const text = el.textContent.trim();
expect(text).toBe('Ready');

// GOOD: optional chaining + nullish fallback
const text = el.textContent?.trim() ?? '';
expect(text).toBe('Ready');
```

When to flag: `.trim()`, `.toLowerCase()`, `.length`, etc. called directly on `textContent`, `getAttribute(...)`, or other nullable DOM results inside an assertion.

## Tests That Do Not Exercise the Path

A test can be green and still verify nothing because the scenario it sets up never reaches the code in question. See also Agent 3's "Tests Not Exercising the Fixed Code Path" for the bug-fix-specific variant.

### Trivially Passing Preconditions

A regression test that asserts an unwanted side effect does NOT happen passes vacuously if the feature is disabled, hidden, or never entered the relevant mode. The test must first prove the environment is in the state where the side effect could occur.

```ts
// GOOD: confirm the prerequisite state before asserting the absence
await expect(advancedModeToggle).toBeChecked();      // feature is actually on
await page.getByRole('button', { name: 'Apply' }).click();
await expect(page.getByText('Unexpected dialog')).toHaveCount(0);
```

When to flag: a test asserting "X does not happen" without first asserting the precondition that would make X possible (mode enabled, element rendered, data seeded).

### Misaligned Boundary Conditions

Test inputs that do not actually hit the boundary the test claims to protect. The math passes but the edge case it names is never executed.

```go
// BAD: comment says "exactly at the limit" but inputs never reach it
// partition==0 branch in production is never taken here
cfg := Config{PredictorOrder: 0, Partitions: 1} // order==0 => adjustment skipped

// GOOD: choose inputs that force execution into the adjustment branch
cfg := Config{PredictorOrder: 4, Partitions: 1} // partition==0 path now runs
```

When to flag: a subtest named for a boundary or edge case (zero, max, off-by-one) whose configured inputs do not make the boundary branch execute.

### Missing Negative Assertions for Default States

Testing only the positive case (condition true => output populated) leaves the false branch unverified, so an unintended fallthrough that wrongly populates the output when the condition is false goes undetected.

```go
// GOOD: assert both the populated and the empty/default branches
got := buildMapping(true)
assert.NotEmpty(t, got)

gotDefault := buildMapping(false)
assert.Empty(t, gotDefault) // catches accidental default population
```

When to flag: a mapping/config/visibility test that only asserts the "on" case and never asserts the "off"/default case yields the expected empty or fallback result.

### Missing Variant, Edge-Case, and Multi-Byte Coverage

Testing one branch of a tagged union or switch (or only the single-byte path of a variable-length encoding) leaves whole decode/process branches unexercised. Happy-path-only evaluator tests miss case-insensitivity, alternate delimiters, surrounding whitespace, empty items, and consecutive delimiters.

```go
// GOOD: table-driven cases that cross variant and encoding boundaries
tests := []struct {
    name string
    in   string
    want []string
}{
    {"single byte", "a,b", []string{"a", "b"}},
    {"semicolon delimiter", "a;b", []string{"a", "b"}},
    {"surrounding whitespace", " a , b ", []string{"a", "b"}},
    {"consecutive delimiters", "a,,b", []string{"a", "b"}}, // empty item dropped
    {"multibyte value", "café,naïve", []string{"café", "naïve"}},
}
for _, tt := range tests {
    t.Run(tt.name, func(t *testing.T) {
        t.Parallel()
        assert.Equal(t, tt.want, splitList(tt.in))
    })
}
```

When to flag: a switch/union with untested variants; variable-length encoders tested only on the single-byte path; list/string evaluators with only basic positive/negative cases.

### Mathematical Edge-Case Coverage

Logic with conditional adjustments (`if partition == 0 { length -= order }`) stays untested when inputs are too simple to reach the branch. Construct parameters that force the adjustment.

When to flag: a test for code containing edge-case arithmetic where the chosen inputs never trigger the special-case branch (off-by-one, full-scale negative, zero-length domain).

### Incomplete End-to-End / Callback Coverage

An integration test that verifies an intermediate value (a redirect URL parameter) but stops short of executing the actual callback proves the setup, not the flow. A later regression in the callback's validation or final `Location` header goes uncaught.

When to flag: an integration test that asserts an intermediate redirect/setup value but does not drive the callback/handler through to its final observable result (status, `Location` header, persisted record).

### Incomplete Template Function Testing

Verifying only that a custom template function is registered in the `FuncMap` proves nothing about its behavior. Registration does not mean it escapes quotes, handles non-strings, or renders correctly.

```go
// GOOD: execute the template with tricky inputs and assert rendered output
tmpl := template.Must(template.New("t").Funcs(funcMap).Parse(`{{ jsEscape . }}`))
var buf bytes.Buffer
require.NoError(t, tmpl.Execute(&buf, `he said "hi"`))
assert.Equal(t, `he said \"hi\"`, buf.String())
```

When to flag: a template-function test that only checks `funcMap["name"] != nil` without executing the function through a rendered template.

### Incomplete File-Cleanup Variant Coverage

Testing deletion logic against a hardcoded list of filenames that omits permutations the app actually generates (localized names, varied dimensions, parameter suffixes) lets leaks slip through, since the test only deletes the subset it knows about.

When to flag: a cleanup/deletion test whose fixture filenames do not cover all permutations the production code generates.

## Magic Literals in Tests and Fixtures

Hardcoded strings and numbers scattered through tests obscure intent, drift from production constants, and break for the wrong reasons. Note the counter-pattern in "When NOT to flag" below.

### Hardcoded Strings, Numbers, and Default Values

Repeating contract strings, env var names, path prefixes, species names, thresholds, limits, or default-value literals across cases makes tests fragile and bypasses compiler typo checks. Reference the package's exported constants so a contract change fails the build, not a string compare.

```go
// BAD: literal duplicates the production contract value
req := ResampleRequest{Mode: "downmix"}
cfg := Config{Style: "default"}

// GOOD: reference the exported constants
req := ResampleRequest{Mode: audio.ModeDownmix}
cfg := Config{Style: conf.SpectrogramStyleDefault}

// GOOD: hoist repeated fixture literals into named constants
const testScientificName = "Turdus merula"
```

When to flag: a test hardcodes a string/number that has (or should have) a corresponding exported constant in production, especially a contract value, a default, or a repeated fixture literal.

### Hardcoded Values in Mock Expectations

Mock expectations using raw magic numbers instead of the shared constants or tuning helpers the production logic uses become tightly coupled to specific tuning values and fail spuriously when those values change.

```go
// BAD: hardcoded tuning value duplicated in the mock expectation
mock.On("Backoff", 2500*time.Millisecond).Return(nil)

// GOOD: reference the same constant/helper the production code uses
mock.On("Backoff", retry.DefaultBackoff).Return(nil)
```

When to flag: mock expectations or fixtures embedding tuning numbers that production reads from shared constants/config, instead of referencing those same sources.

When NOT to flag: extracting every DOM selector into a constant in a small, self-contained test file (under ~150 lines). Inline selectors there keep the DOM coupling direct and readable; over-abstraction adds indirection without reducing maintenance.

## Mock Cleanup and Isolation

Mocks and spies whose state survives between tests cause order-dependent, flaky failures. Custom resets must be paired with the framework's native mock clearing.

```ts
// GOOD: clear call history before each test, restore implementations after
beforeEach(() => {
  myCustomMockArray.length = 0; // custom state reset
  vi.clearAllMocks();          // framework call history
});
afterEach(() => {
  vi.restoreAllMocks();        // restore spied-on originals
});
```

When to flag: tests that set up `vi.fn()` / `vi.spyOn` mocks (or reset custom mock arrays) without `vi.clearAllMocks()` in `beforeEach` and `vi.restoreAllMocks()` (or `cleanup()`) in `afterEach`.

## E2E Scope and Spy Effectiveness

Playwright tests that match too broadly, or that assert on a final value rather than the event, pass while the specific instance or behavior under test is broken.

### Scope Collisions Across Component Instances

Querying a generic class when multiple instances of a component exist on the page passes as long as any instance is in the expected state, missing regressions where the specific instance under test failed.

```ts
// BAD: matches ANY open dropdown on the page
await expect(page.locator('.dropdown-menu')).toBeVisible();

// GOOD: scope to the specific component instance
const widget = page.getByTestId('species-filter');
await widget.getByRole('button').click();
await expect(widget.locator('.dropdown-menu')).toBeVisible();
```

When to flag: an E2E assertion using a page-global selector for an element type that appears multiple times, without scoping to the instance being tested (via a wrapper locator or `.nth(...)`).

### Spying on Property Setters (counting, not final value)

Asserting the final value of `window.location.href` cannot prove a redirect fired exactly once; a concurrent-redirect-guard regression that triggers it twice still lands on the same final value.

```ts
// GOOD: spy the setter and assert the call count
const hrefSpy = vi.fn();
Object.defineProperty(window, 'location', {
  value: { set href(v: string) { hrefSpy(v); } },
});
await resolveConcurrentRequests();
expect(hrefSpy).toHaveBeenCalledTimes(1);
```

When to flag: a test that proves "happened once" / "did not loop" by checking a final value rather than spying on the setter or action and asserting the invocation count.

## Tests Re-implementing Production Logic

A test that rebuilds the expected output by duplicating the production algorithm inline (manual string concatenation, hand-rolled data structures) only proves the two copies agree today. They drift independently, giving false confidence or breaking for unrelated reasons.

```go
// BAD: test re-derives the key format that production also computes
want := "metric:" + ruleID + ":" + strconv.Itoa(window) // duplicated logic
assert.Equal(t, want, got)

// GOOD: call the shared helper both sides use, or assert a fixed literal
assert.Equal(t, metricBufferKey(ruleID, window), got)
// or pin the contract explicitly:
assert.Equal(t, "metric:rule-1:60", got)
```

When to flag: a test that reconstructs expected output by re-running the production algorithm inline instead of calling the shared helper or asserting against a fixed, reviewed literal.

## Test Lifecycle Hygiene (Go)

### Deferred Cleanup in Benchmarks

`defer` is tied to function scope and may not run on `b.Fatal`, and in sub-benchmarks or loops it delays teardown, leaking resources. Use `b.Cleanup` for reliable teardown at the right lifecycle point.

```go
// BAD: defer may not run on b.Fatal and lingers across sub-benchmarks
f := setup(b)
defer f.Close()

// GOOD: b.Cleanup runs reliably at the correct point
f := setup(b)
b.Cleanup(func() { _ = f.Close() })
```

When to flag: `defer` used for resource cleanup inside `Benchmark*` functions; prefer `b.Cleanup` (and `t.Cleanup` in tests for the same reliability).

### Missing Concurrency in Independent Table Subtests

Table-driven subtests that build fresh, isolated state but omit `t.Parallel()` serialize needlessly, slowing the suite with no safety benefit.

```go
for _, tt := range tests {
    t.Run(tt.name, func(t *testing.T) {
        t.Parallel() // safe: each case owns its state
        // ...
    })
}
```

When to flag: `t.Run` table subtests that initialize independent per-case state and share no mutable data but do not call `t.Parallel()`. Do not flag when subtests share mutable state or ordering matters.

## Cross-Platform Test Assumptions

A test that is green on Linux CI can fail on Windows or macOS because it bakes in a Unix assumption. The repo fixed these in batches, so they recur; flag them with the portable fix.

| Assumption that breaks | Buggy | Portable fix |
|---|---|---|
| Hardcoded Unix path / separator in a comparison | `assert.Equal(t, "/base/dir1", got)` | build expected with `filepath.Dir`/`filepath.Join`, or compare `filepath.ToSlash(got)` |
| Absolute-path test input | `cfg.Model = "/path/to/model"` (not absolute on Windows: no drive) | `filepath.Join(t.TempDir(), "model")` |
| `embed.FS` path built with `filepath` | `filepath.Join("V2.4", name)` -> `V2.4\name` on Windows | `path.Join("V2.4", name)` (embed always uses `/`) |
| Asserting file mode / permission bits | `assert.Equal(t, 0o600, info.Mode().Perm())` | guard `if runtime.GOOS == "windows" { return }` (NTFS reports `0o666`/`0o777`) |
| `os.Chmod` to make a dir unwritable | `os.Chmod(dir, 0); // expect write to fail` | `t.Skip` on Windows (chmod can't drop owner-write there) |
| Comparing a symlink target | `assert.Equal(t, "/etc/passwd", target)` | `assert.Equal(t, "/etc/passwd", filepath.ToSlash(target))` |
| Coarse-clock timing | `assert.Greater(t, elapsed, 0)` / two `time.Now()` differ | inject a fake clock (`testing/synctest`), back-date the first sample, or guard on Windows |
| Signal delivery | `proc.Signal(os.Interrupt)` | `t.Skip` on Windows (only `os.Kill`) |
| Open handle across `t.TempDir()` cleanup | leave `os.Root`/`*sql.DB`/`SecureFS` open | `t.Cleanup(func(){ _ = h.Close() })` BEFORE the dir is removed (Windows `RemoveAll` fails on open handles) |
| `os.Getenv("GOOS")` | always `""` | `runtime.GOOS` (build constant) |
| macOS `t.TempDir()` under `/var -> /private/var` symlink | compare against raw `t.TempDir()` | `filepath.EvalSymlinks(t.TempDir())` first |
| Hardcoded `/usr/bin/ffmpeg` (macOS uses Homebrew) | `os.Stat("/usr/bin/ffmpeg")` | `exec.LookPath(conf.GetFfmpegBinaryName())` |

```go
// BAD: forward-slash literal won't match production output on Windows
assert.Equal(t, "data/store_v2.db", deriveV2Path(cfg))
// GOOD: normalize separators before comparing structure
assert.Equal(t, "data/store_v2.db", filepath.ToSlash(deriveV2Path(cfg)))
```

**Production sibling (Agent 2 item 19):** the same portability mistake in non-test code. Classifying a context-killed exec by `"signal: killed"` or exit 137/143 is Unix-only; Windows `TerminateProcess` exits 1 with no `signal:` text. Check the portable signal first:

```go
// GOOD: ctx.Err() is reliable on every platform; fall back to exit-code heuristics only after
func isOperationalExecError(ctx context.Context, err error) bool {
    if ctx != nil && ctx.Err() != nil { return true } // cancelled/timed-out on all OSes
    return matchesSignalKilledOrExitCode(err)          // Unix-only heuristic, last resort
}
```

**When NOT to flag:** code already guarded by a build tag (`//go:build linux`) or a `runtime.GOOS` check; a `t.Skip` that already names an OS reason; intentionally Unix-flavored fixtures whose *comparison* is normalized (e.g. `/etc/passwd` in a symlink-escape test that compares via `ToSlash`).

```bash
# Hardcoded Unix absolute paths in tests
grep -rnE '"/(usr|var|etc|tmp|opt)/' internal --include="*_test.go"
# Permission / chmod / signal / GOOS-env assumptions without a guard
grep -rnE 'Mode\(\)\.Perm\(\)|os\.Chmod|os\.Interrupt|os\.Getenv\("GOOS"\)' internal --include="*_test.go"
# embed paths built with filepath instead of path
grep -rnE 'filepath\.Join\([^)]*(V2\.4|embed|Labels)' internal --include="*.go"
```

---


## Differential and Property Tests for Parser Changes (item 8)

8. **Missing differential/property test for a parser/encoder/format change**: when the change touches a parser, encoder, serializer, normalizer, or any function with a large structured input domain, flag the ABSENCE of (a) a **differential test** against the reference implementation it replaced or must stay consistent with (e.g. assert the new broker parser matches `url.Parse` / the library it mirrors across `scheme x host x port x path`), and (b) a **property/fuzz test** asserting invariants over generated input (Go `func FuzzX(f *testing.F)`: never-panic, round-trip, dial-safe output). Example-table tests alone cannot cover an engine swap; they only prove the hand-picked rows, which is precisely how the `ws://host/path` regression and the stray-`]` parse bug both escaped table tests but were caught instantly by a differential test and a fuzz target. Severity Medium, even when the example tables look thorough.

## Wall-Clock / Day-Boundary Flakiness (item 9)

9. **Wall-clock / day-boundary flakiness (flakes near midnight)**: a test that derives its expected day, date, or "today" from `time.Now()` (or `time.Now()` plus a small offset) flakes when the run crosses midnight or runs in a timezone where the chosen anchor rolls to the next calendar day. `time.Now().Truncate(24*time.Hour)` is UTC midnight, so adding a few hours rolls the day in eastern zones (this exact bug deflaked `TestCheckAndUpdateSpecies`). Flag tests that call `time.Now()` twice and compare the resulting days, or build a day boundary from `time.Now()` without pinning. Require a fixed injected clock, or an interior anchor like `time.Date(y, m, d, 12, 0, 0, 0, loc)` (noon, in the test's location) so the assertion holds regardless of when or where the suite runs. Also flag tests that merely assert stdlib timezone behavior (that `time.In` preserves the instant, that `Format` matches a regex) instead of the production save/query contract (the weather timezone tests were rewritten for exactly this reason). Severity Medium.

## Cross-Platform Test Assumptions: full text

10. **Cross-platform test assumptions (Windows/macOS)**: a test green on Linux CI that fails on Windows or macOS because it bakes in a Unix assumption (this project ran several cleanup batches). Flag, each with its portable fix: hardcoded Unix path literals or `/`-built paths in comparisons (use `filepath.Join` / `t.TempDir()` / `filepath.ToSlash` / `filepath.FromSlash`; an absolute-path test input must be drive-absolute on Windows, so build it from `t.TempDir()`, not `/usr/bin/...`); `filepath.Join` on `embed.FS` paths (embed always uses `/`, use `path.Join`); asserting file modes/permissions (NTFS reports `0o666`/`0o777`; guard `runtime.GOOS != "windows"`) or `os.Chmod` to make a dir unwritable (no-op for the owner on Windows; skip with reason); comparing symlink targets without `filepath.ToSlash`; timing assertions like `elapsed > 0` or distinct back-to-back timestamps (coarse Windows/macOS clocks; inject a fake clock, back-date, or guard); delivering signals (`os.Interrupt`/SIGTERM) on Windows (only `os.Kill` works; skip with reason); leaving an `os.Root` / `*sql.DB` / `SecureFS` handle open across `t.TempDir()` cleanup (Windows `RemoveAll` fails on open handles; register `t.Cleanup` to close first); and `os.Getenv("GOOS")` (always empty, use `runtime.GOOS`). On macOS, `t.TempDir()` is under a `/var -> /private/var` symlink, so resolve with `filepath.EvalSymlinks` before comparing, and binaries live off `/usr/bin` (resolve via `exec.LookPath`); concretely, when the code under test resolves a path (anything calling `filepath.EvalSymlinks` or a symlink-following `os.Stat`), the EXPECTED side of the assertion must also be `filepath.EvalSymlinks(root)`, never a raw `t.TempDir()`/`os.TempDir()` path (it is off by the `/private` prefix on macOS otherwise). Also flag a bare `require.NoError(t, os.Symlink(...))` (or `os.Link`/`os.Readlink`) in test setup: Windows CI runners lack the symlink-create privilege so `os.Symlink` returns an error there; guard the symlink-dependent cases by skipping when creation fails (`if err := os.Symlink(...); err != nil { t.Skipf(...) }`) and keep any platform-independent assertions OUTSIDE the guarded block. Apply this whole lens to EVERY path/symlink test in the changed file, not only the first one noticed (escaped in a prior run: the absolute-path traversal test was flagged but its sibling symlink-escape test, carrying both the macOS path-compare and the Windows `os.Symlink`-privilege failures, slipped through). Also flag a test that builds an input path with `filepath.Join` (or `t.TempDir()` + native joins) and then feeds it to a matcher that hard-codes `/` (a forward-slash regex, `strings.Contains(p, "/x/")`): on Windows the `\`-separated path never matches and the test fails only on `windows-amd64` (escaped in a prior run: a contaminated-path test built with `filepath.Join` did not match the forward-slash regex). Fix by building the path with `filepath.ToSlash` (Go's `os` accepts forward slashes on Windows, so file creation still works) or by asserting the production matcher is separator-agnostic; pairs with Agent 2 item 20. Read the patterns section "Cross-Platform Test Assumptions". Do NOT flag code already guarded by a build tag or a `runtime.GOOS` check, or a `t.Skip` with an explicit OS reason. Severity Medium.

## Cancellation Test Never Asserting Observation (item 11)

11. **Cancellation/timeout test that never asserts the cancellation was observed (false coverage)**: a test named for or claiming to test cancellation / timeout / shutdown / deadline propagation whose success path is merely that `Stop()` / `Cancel()` / the call RETURNED, not that the code under test actually observed the signal. The escaped case (observed in a prior run): the action blocked on an unrelated never-closed channel with a 10s fallback timer and never selected on `ctx.Done()`, so `StopWithTimeout` returned via the executor's own select even if cancellation never reached the job (and the action goroutine leaked on the 10s timer). The test passed regardless of whether cancellation worked. Flag when: the action/handler/goroutine under test does NOT block on the cancellation signal (`<-ctx.Done()`, a stop channel), OR the test asserts only that the stop/cancel call returned without a positive assertion that the cancellation was seen (callee returned `context.Canceled` / a cancel error, a cancel hook fired, status went `Cancelled`, a "cancelled" counter incremented). Also flag the blocks-on-unrelated-channel-plus-fixed-fallback-timer shape as a goroutine leak. Fix: make the code under test observe the signal and assert the observed outcome. Carve-out: a test that explicitly only asserts stop-returns-within-timeout AND a sibling test already covers the observed-cancellation contract. Severity Medium.

## Absolute Duration Upper-Bound Assertions (item 12)

12. **Absolute wall-clock duration upper-bound assertion on the code under test (flaky on slow/-race CI)**: an assertion that elapsed / response / processing time is BELOW some fixed budget, e.g. `assert.Less(responseTime.Milliseconds(), int64(100))` or `assert.Less(elapsed, 2*time.Second)` measured around a call to the code under test. The escaped case (observed in a prior run): `HealthCheck` gathers system metrics via gopsutil (`mem.VirtualMemory`, `disk.Usage`), whose syscalls are environment-dependent and exceed 100ms on a loaded, coarse-timer windows-amd64 runner under `-race`; it failed only on Windows CI. Elapsed time of a directly-invoked function measures the runner (CPU load, `-race` overhead, OS syscall cost), not correctness, so the upper bound is inherently flaky across platforms/load. This is distinct from item 3 (magic sleeps) and item 9 (day-boundary). Fix: remove it (assert the RESULT, not the latency) or downgrade to a `t.Logf` observation. Carve-out: a test deliberately validating timing behavior (debounce/throttle/rate-limit interval) with an injected fake clock, or a generous CI-safe bound with a documented why. Severity Medium.

## Discarded Teardown Errors in Tests (item 13)

13. **Discarded error from a Close/teardown call in a test `defer` or `t.Cleanup`**: a changed test that ignores the error from a resource-teardown call, e.g. `defer x.Close()`, `defer func() { _ = x.Close() }()`, or `t.Cleanup(func() { _ = x.Close() })`. This project's coding guideline requires checking errors returned from cleanup operations: a silent Close failure masks DB-handle / lock / file-descriptor leaks that surface later as flakiness. The escaped case: eight `t.Cleanup(func() { _ = src.Close() })` in the import-engine tests; the test-quality and quality passes both saw `_ = src.Close()` and treated it as idiomatic, but CodeRabbit flagged it against the project guideline. Flag a discarded Close/Stop/Shutdown/teardown error in a test and require it be asserted: `assert.NoError(t, x.Close())` inside `t.Cleanup`/`defer` (use `assert`, not `require`, in a cleanup func so it does not call `runtime.Goexit` from the cleanup goroutine). Carve-out: a teardown whose error is genuinely irrelevant AND explicitly commented as such, or a double-close where an error is expected. Severity Minor.

## GOOS-Gated Callee Asserted Without a Skip (item 14)

14. **Test asserts a `runtime.GOOS`-gated function's active-OS branch with no matching skip (green on Linux CI, red on macOS/Windows)**: a changed test that calls a production function whose behavior is gated on `runtime.GOOS` (or backed by an OS-specific `_linux.go`/`_windows.go` build-tagged file) and asserts the result of one OS's branch, with no `runtime.GOOS`-based `t.Skip` (or matching build tag), passes on the Linux dev box and Linux CI but FAILS on the macos/windows runners even though the implementation is correct there (the escaped case: `SelectProvider`/`BuildGuidance` return empty/nil off Linux, but the tests asserted the populated Linux result unconditionally). The test itself has no platform-specific construct, so it reads clean; the platform dependence lives in the callee. For each production symbol a changed test calls, check whether its body or a sibling `_GOOS.go` file branches on `runtime.GOOS`; if so, require the test to guard with `if runtime.GOOS != "<os>" { t.Skip(...) }`, carry a matching build tag, or assert only OS-invariant output. Severity Medium. Carve-out: the asserted output is identical on every OS, or the test already skips/build-tags.

## Tests That Re-implement the Branch They Test (item 15)

A test can be green, non-trivial, and prove nothing, because it asserts against a
**copy** of the logic instead of running the shipped logic. Escaped in a prior run and caught by CodeRabbit, not by the gate.

### The shape

Production (install.sh) picks a slug from a probe's recorded state:

```bash
if [ "$MIGRATE_REMOTE_STATE" = "running" ]; then
    migrate_fail remote_running_silent
else
    migrate_fail remote_state_unknown_silent
fi
```

The test "covering" it:

```bash
# VACUOUS: this is a re-implementation, not the shipped branch.
MIGRATE_REMOTE_STATE="running"
if [ "$MIGRATE_REMOTE_STATE" = "running" ]; then migrate_fail remote_running_silent
else migrate_fail remote_state_unknown_silent; fi
assert_eq "..." "remote_running_silent" "$MIGRATE_FAIL_STEP"
```

Reversing the **production** condition (`=` to `!=`) leaves the suite green at
202/0. The test never touched install.sh's branch.

### Two other costumes for the same hollowness

```bash
# Proves the string EXISTS, not that the right branch reaches it.
assert_eq "both slugs are wired in" "2" \
    "$(grep -cE 'migrate_fail (remote_running_silent|remote_state_unknown_silent)$' "$INSTALL_SH")"

# Proves a line exists at an indent. Says NOTHING about ordering: hoisting the
# assignment above the mv it claims to record still passes.
assert_eq "backup_taken is set after the mv" "1" \
    "$(grep -cE '^        MIGRATE_BACKUP_TAKEN="yes"$' "$INSTALL_SH")"
```

Both survive the mutations they exist to catch. A grep over the source is a
structural assertion wearing a behavioural label.

### The fix: drive the real thing

Load the orchestrator, stub its collaborators, let the shipped branch decide:

```bash
load_fn migrate_from_remote_host
migrate_flow_setup() {
    reset_migration_state
    HOME="${WORK}/flow"; rm -rf "$HOME"; mkdir -p "$HOME"
    open_ssh_master() { return 0; }
    resolve_remote_app() { MIGRATE_REMOTE_APP="/x"; return 0; }
    check_remote_stopped() { MIGRATE_REMOTE_STATE="$STUB_REMOTE_STATE"; [ "$STUB_REMOTE_STATE" = "stopped" ]; }
    migrate_rollback() { :; }
}
migrate_flow_setup; STUB_REMOTE_STATE="running"
migrate_from_remote_host
assert_eq "..." "remote_running_silent" "$MIGRATE_FAIL_STEP"   # now reversal fails
```

This also buys assertions the greps could never make: drive `mv` to fail and
prove the slug is `backup_move_failed` AND that no backup evidence is claimed;
drive rsync to exit 23 and prove the real exit code, the transfer method, and
that the evidence survives the rollback that wipes the live state.

**Detection:** flag any test whose setup contains an `if`/`case` mirroring one in
the code under test, or that asserts via `grep` on a source file.

**Verification (do this, do not reason):** reverse the production condition. If
the suite stays green, the test is a re-implementation. Equally: move an
assignment above the operation it records; if green, the ordering claim is
unpinned.

**Severity:** Medium; High when the branch is the change's whole point (as here:
the slug split WAS the feature).

**Carve-out:** a structural grep is legitimate when the property IS structural
and is stated as such (e.g. "no `|| true` on this probe"), and when a behavioural
test also covers the branch.

## Mutation-Testing Protocol (Agent 7)

Mutation testing is the gate's strongest tool for proving tests have teeth, and
its harness is itself untested code. Both of its silent failure modes misreport
in the dangerous direction -- they hide holes or invent them -- and both fired
in one session.

### Trap 1: the unapplied mutation (false survivor)

```bash
# The anchor has a quoting/whitespace mismatch -> replace() is a no-op.
perl -0pi -e "s/\Qmigrate_ssh 'printf %s \"\$HOME\"' | tail -n 1\E/.../" install.sh
bash run_tests.sh   # green, of course: the file never changed
# -> recorded as "MUTATION SURVIVED": a hole that does not exist
```

An unapplied mutation is byte-for-byte indistinguishable from a surviving one.
In one run this produced two phantom survivors whose "vacuous tests" were fine;
the wasted investigation only stopped because the file was diffed on suspicion.

**Rule:** the mutator must fail loudly when its anchor is absent, and the
harness must confirm the file CHANGED before running the suite:

```python
if old not in src: sys.exit("MUTATION TARGET NOT FOUND")   # never silently no-op
```
```bash
cmp -s mutated.sh original.sh && { echo "FILE UNCHANGED (vacuous)"; exit 3; }
```

### Trap 2: reading the wrong stream (false survivor, inverted evidence)

```bash
# FAIL lines go to stderr; 2>/dev/null discards them; grep sees nothing.
out="$(bash run_tests.sh 2>/dev/null | grep -E '^FAIL')"
[ -z "$out" ] && echo "SURVIVED"     # the run actually failed 2 assertions
```

In one run the summary line said `165 passed, 1 failed` while the harness printed
`**SURVIVED**` above it -- genuinely KILLED mutations reported as survivors,
one step from "fixing" healthy tests.

**Rule:** parse the runner's authoritative signal -- its summary counters or
exit code -- never a text grep over one stream:

```bash
n="$(bash run_tests.sh 2>/dev/null | sed -n 's/.*passed, \([0-9]*\) failed/\1/p')"
[ "${n:-0}" -gt 0 ] && echo "KILLED ($n)" || echo "SURVIVED"
```

### Trap 3: contamination between mutations

Restore the pristine file and re-run green after EVERY mutation. A leftover
mutation poisons every later verdict, and a "restore" that itself failed looks
exactly like a rash of new survivors.

### Reading results

- A SURVIVED verdict is a claim requiring the same verification as a finding:
  confirm the mutation applied, confirm the detection read the right signal,
  and only then treat it as a coverage hole.
- A mutation that survives because the mutated behavior is genuinely
  equivalent (e.g. a guard made redundant by an earlier fix) is a pass, not a
  hole -- say so explicitly rather than adding a vacuous test to "kill" it.

## Fuzz Targets That Only Assert "Does Not Panic" (item 16)

16. **A fuzz target whose only invariant is survival**: a `f.Fuzz` body that calls the function under test, discards the result (`_ = result`), and asserts nothing, so it can only fail on a panic. A clean run of such a target is evidence of not crashing, NOT evidence of correctness, and the gap between those two claims is the entire postcondition of the function. Reviewing a fuzz target means reviewing its ASSERTIONS. The escaped case: a package shipped thirteen fuzz targets, all panic-only, and the milestone was recorded "fuzz top-ups clean", which read as strong evidence. Adding one round-trip invariant to `FuzzResolveControlURL` (a successful result must itself parse) failed on the SEED CORPUS in under a second, before fuzzing began: `ResolveControlURL("0", "rtsp:")` returned `"://"`, which is not a URL. That was a second, distinct bug in a function the existing target had fuzzed for two minutes without complaint, because `"://"` does not panic. Rich corpus, worthless harness, confident green. Flag any target with no assertion beyond survival, and reach for the postcondition the function's own doc comment already promises, which is usually free: a function returning a URL, path, or header, assert the successful result parses with the same parser the caller will use; a parser paired with a serializer, assert `parse(serialize(x))` round-trips; a redactor or sanitizer, assert the forbidden substring is absent from the output; an idempotent transform, assert `f(f(x)) == f(x)`. Assert on the SUCCESS path specifically, since a target exercising only inputs that error out tests the guard rather than the function. Severity Medium, raised to High when the function's output is fed to a protocol write or a filesystem call. Carve-out: the function genuinely returns nothing observable and the panic-freedom IS the contract (a pure state mutator with no accessible postcondition), stated explicitly in the target's comment.

17. **A test fixture built with a production initialiser is a global-state write, and the whole package pays for it**: a changed test that constructs its fixture by calling a production constructor (`New*`, `Init*`, `Create*`, `Setup*`) rather than assembling a struct literal, in a package whose other tests install process-global state (settings, registries, singletons, env, `time.Local`). The escaped case: a new test built its cache with `imageprovider.InitCache(...)`, which reads `conf.Setting()`; on an unpopulated global that accessor LAZY-LOADS settings from disk and publishes them, overwriting what sibling tests had installed via `conftest.SetTestSettings`. Twelve unrelated tests in the package failed, and CI caught it after this agent had reviewed the file in depth and produced a fourteen-finding report about its assertions. The reasoning gap is treating SETUP as inert scaffolding: a package's tests share one process, and a lazily-initialising global accessor is a WRITE disguised as a read. For every changed test, trace what its fixture construction transitively touches, not only what it asserts; flag a production initialiser used purely as scaffolding when the test does not exercise that initialiser itself, and require either a struct literal carrying only the fields under test, or an explicit install-and-restore of the global through the package's own helper plus `t.Cleanup`. **Verify by running the WHOLE package, never `-run TheNewTest` alone**: a single-test run passes precisely because the interference needs the siblings present, so a green targeted run is the signature of this bug rather than evidence against it. Severity High (it fails tests that the change did not touch, and reads as unrelated flakiness). Carve-out: the initialiser is itself the subject under test, or the package demonstrably has no global-state-dependent tests.

## A Test Whose Verdict the Machine Decides (item 18)

(observed in a prior run): environment coupling is habitually read as *what values does this test READ* (umask, `$TMPDIR`, `TZ`, locale, a device node), and that is one axis of three. The second is what the machine must have INSTALLED, the third is what it must be able to REACH, and neither is visible to the reading lens however carefully it is applied. **Mutation testing cannot see any of them by construction**: every mutant and the original alike need the artifact, so the dependency is never what changes. Two shapes to check separately.

    **A test that REQUIRES an artifact** constructs a subprocess (`Command::new`, `exec.Command`, `subprocess.run`, `child_process.spawn`, a shell pipeline in a fixture) or otherwise needs a binary, service, font or certificate store present, and FAILS rather than skips when it is absent, so a minimal container turns the suite red for a correct build. Flag it even when the binary is ubiquitous (`mkfifo`, `git`, `openssl`, `curl`, `bash`, `docker`), because ubiquity is exactly what stops anyone questioning it: the escaped case was `Command::new("mkfifo")` with `.expect("mkfifo must be runnable")`, in coreutils and therefore on every stock CI image. Require an explicit decision between (a) an in-process API that removes the dependency, and (b) a stated environment contract, which is NOT the same as skipping unconditionally. The contract names where the artifact is promised: skip loudly where it is not, and FAIL where it is, because a CI image that was supposed to ship the tool and does not is a broken image, and a test that skips there has silently removed the coverage it was written for. Distinguish "could not spawn it" from "it ran and failed" in either case, the latter always being a real failure, and say which CI images were checked. Skipping is the SAFE direction only for the absent-by-design environment; everywhere else it is this file's item 10 hazard, a precondition that silently does not hold turning an assertion into a no-op that reports green. Carve-out: a test whose SUBJECT is the external tool legitimately requires it, and still owes the same contract.

    **A test that asserts a STAGE beyond the behaviour under test** proves the program got PAST step N by asserting step N+1's outcome appeared, and whether N+1 is reachable is decided by the machine: a dynamically loaded library, network reachability, a GPU, an installed binary, wall clock or timezone. Name the LAST line of code under test that must execute for the assertion to hold; if anything between that line and the asserted outcome can fail environmentally, assert the BOUNDARY instead of the downstream stage. The escaped case asserted a run reached `no model specified` to prove it had cleared config validation, and a shared library initialises BETWEEN those two stages. **The boundary assertion is not merely the ABSENCE of step N's failure**, which an early return, an empty result or a branch that never ran satisfies just as well, and which is the fail-open hole the escaped case's author was correcting when the over-correction was introduced. It is a POSITIVE signal that step N completed, chosen so that the machine cannot decide it: a returned status, a collaborator call, a marker the code under test writes. Keep any genuinely machine-dependent assertion as a separate, separately-gated check rather than folding it into the boundary one. Watch specifically for a fix wave converting an absence assertion into a positive one to close a fail-open hole: that move is what creates this, and the resolution is to keep the absence check while making every string it matches a SHARED constant a sibling asserts positively, so a reword fails loudly instead of silently disabling it.

    **Treat it as a CLASS, never an instance.** In the sharpest escaped case a reviewer flagged one instance (a test needing the network), the author fixed exactly that one, and shipped a sibling two functions away in the same file. Another survived eleven findings about the new tests, a rewrite by a fresh reviewer and a standalone mutation probe, none of which asked what the test needs INSTALLED. Grep every added test for subprocess construction and for assertions on downstream stages before calling the class closed. Ask a dispatched agent for the MACHINE assumptions separately from the CODE assumptions: merged under one word, the machine half rides on whichever example the prompt happened to give. Severity Medium, High on the default CI path. Carve-out: the dependency is itself under test, or a fixture guarantees it.

## A Check That Cannot Distinguish the States It Names (item 19)

(observed in a prior run): the check reads as thorough, both operands look derived, and it passes precisely the input it exists to reject. Three dialects, one verification.

    **The expectation derived from a VALUE rather than from the TYPE.** A completeness guard ("every field / every key / every case is covered") that builds its expected set by marshalling a fixture, reflecting over a populated value, or iterating a hand-written composite literal only tracks what the fixture happens to SET. In the escaped case the expected set came from `json.Marshal(populatedSnapshot())`: adding a field to the source struct never breaks a keyed composite literal, so the new field stayed zero, `omitempty`/`omitzero` then removed a zero field from the JSON entirely, both key sets agreed, and the API silently stopped serving the field with the suite green. Require derivation from whatever DECLARES the shape being pinned: `reflect.VisibleFields` plus a tag parse, a generated list, or a compiler-checked exhaustive switch. Confirm that thing is actually the wire contract before trusting it, since a custom marshaller, an `interface{}` field or an intermediate DTO means the struct's fields are no longer what goes on the wire. Where the type is not the direct wire model, the oracle must come from OUTSIDE the code under test: a published schema, a golden file, or enumerated expected cases. Deriving it from the serializer that produces the response is the original hazard one level up, since a field the marshaller drops vanishes from the expected set and the actual one alike and the comparison agrees on the omission. Serializer output is usable only when that serializer is a separate trusted artifact, not the one being pinned. A fixture comment promising "EVERY field set to a distinctive non-zero value" is prose, not enforcement. Watch too for the SECOND PROJECTION: when data crosses two mappings and only the first is guarded, the guard is satisfiable while the field is dropped at the second, and the tell is a comment on stage one claiming "dropping a field here would drop it from the response" with a mapper sitting in between.

    **The production rule RE-IMPLEMENTED instead of called.** Ask first WHAT the test asserts, because the correct answer inverts between two cases that look alike. When the test asserts that a SECONDARY artifact agrees with production (a validator over a table, a fixture set or another test's expectations, a helper named `*IsWellFormed`/`validate*`/`check*`, or any `ContainsFunc`, regex, `switch` or string compare that paraphrases a production rule in order to classify rows), it must CALL the production predicate; if it is unexported and the test shares the package, that is free. A copy hardcoding one spelling of a flag, path separator or format (`--flag value` vs `--flag=value`, `/` vs `\\`) silently disagrees with code that accepts both, which is what escaped here: the validator passed exactly the rows it existed to reject. When the test asserts the PREDICATE ITSELF, calling it is the opposite error, a tautology that any production regression satisfies; its expectations must come from an independent source, meaning enumerated cases or the specification, never the implementation. The tell for which case you are in is what fails when production changes: the secondary artifact should follow it, the predicate's own test should catch it. Where a secondary-artifact check genuinely cannot call production, say so and enumerate every input spelling production accepts, confirming the copy accepts the identical set. Pairs with item 15, the same hazard where the copied rule is a control-flow branch rather than a predicate.

    **The swept dimension does not move the value.** A boundary test that varies INPUT LENGTH to walk a cut point across offsets must first establish which END the boundary is measured from. A prefix cut (`s[:n]`, `head`, `Truncate`) is unaffected by bytes appended AFTER it; only PREPENDED padding shifts the content under a fixed cut, and a suffix cut (`s[n:]`, `tail`) is the mirror. The escaped case appended padding across 2-, 3- and 4-byte runes under the comment "varying the length walks the cut through every offset within a rune"; measured, all eight iterations produced ONE distinct prefix per rune and only one width ever landed mid-rune, so the repair path the sweep existed to exercise stayed unexercised. Applies equally to sweeps over alignment, page boundaries, chunk splits and buffer refills.

    **One verification covers all three: perturb the thing the check claims to pin, and require the suite to go red.** Add a field to the source type without touching the fixture; add the second spelling production accepts; collect the swept results in a set and require more than one element. **Mutation testing does not cover the duplicated-rule dialect**: mutating production makes both copies disagree, the table still fails, and the mutant dies while the drift survives. Severity High when the check is the only thing preventing a silent contract break, Medium otherwise. Carve-out: the fixture is itself generated from the type, or the swept property genuinely holds for every input and the sweep is belt-and-braces.

## A Test That Breaks the Contract It Demonstrates (item 20)

(observed in a prior run): a new test obtains a value from an API documenting a validity window ("valid only until the next call", "the returned slice aliases the buffer", "invalid after Reset/Close/Next"), then reads that value AFTER making the call that invalidates it. The escaped case compared the first line's contents after calling `readLine` a second time, in the test written specifically to demonstrate that `readLine`'s result is valid only until the next call. It was deterministic rather than racy (both short lines landed in one buffer fill, so the reader never triggered the repack that would have overwritten them), which is what let it pass every run and read as correct. **Mutation testing cannot find this class by construction**: mutate the code under test and both the mutant and the original either satisfy the contract or violate it together, so the assertion's own illegality never shows up as a survivor. It took a human-shaped reader, and it reached a PR bot because the gate's final fix wave had been verified by mutation alone. For every new test, list the values it holds across a call boundary and check each against the producing API's documented lifetime; the tell is a value captured before a mutating or advancing call (`Next`, `Read`, `Scan`, `Reset`, `Close`, `Commit`, `Rollback`, a second call to the same producer) and dereferenced after it. The fix is to capture what is asserted at the moment it is valid. Carve-out, and state it explicitly because a reviewer will otherwise re-flag it: fields of a value the test owns its own copy of stay valid and may be read late, such as a slice header's `len` and `cap` when the bytes behind it are gone. Applies equally to lifetime's siblings, aliasing and ordering contracts, which are invisible to mutation for the same reason. Severity Medium, High when the test is the only guard on the contract it breaks.
