# Agent 3: Quality & Patterns

Code smells and recurring patterns from past production issues. **Read BOTH this file and
`patterns-agent3-part2.md`.**

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table (one row per assigned file: `FLAGGED (n)` / `CLEAN` / `N/A: <reason>`). Classify every
finding **[CHANGED]** or **[PRE-EXISTING]**.

**Retired numbers:** 31, 32 and 33 were merged into item 19 on 2026-07-25 (they were five dialects of
one hazard, and two of them were both numbered 32). An older reference to any of them means item 19.

## Checklist

### Prose Claim Dialects

Detail for checklist item 19. Merged 2026-07-25 from former items 19, 31, 32, 32 and 33, which were
five dialects of one hazard; (f), (g) and (i) were added 2026-07-31. An older reference to any
retired number means item 19.

**(a) Documentation contradicting code.** Help text, comment or README describing behaviour opposite
to what the code does.

**(b) A load-bearing citation contradicted by its own source** (observed in a prior run). When a comment or
commit cites an issue, PR, spec or manual as the JUSTIFICATION for a decision, OPEN it and verify. A
future maintainer will trust it and not re-derive it. Flag claims that invert or overstate the
source, citations to a section that does not exist, and cases where an in-tree cross-reference would
be more durable than a rotting manual section number. Examples in part 2, "Load-Bearing Citations
Verified Against the Cited Source". Carve-out: uncontroversial pointers doing no justification work
(`see the linked issue for context`).

**(c) A doc comment that outlived its caller set** (observed in a prior run). When the diff refactors a body,
extracts a helper, or gives a function a SECOND caller, re-read its OWN doc comment. A doc comment
goes stale when the world around it changes, not when it is edited, and no diff line points at it.
Heuristic: a doc comment containing a concrete literal (a specific default, brand, size, or "the
writer passes X") is describing a CALLER, so a new caller invalidates it by default. Enumerate
callers with a grep before accepting it.

**(d) A comment asserts a distinction the code cannot make** (observed in a prior run). Prose states that an absence
or sentinel DISTINGUISHES two input states (unset vs empty, absent vs zero, nil vs empty slice) while
the value comes from an API that COLLAPSES them: `os.Getenv` (returns "" for unset AND
set-to-empty), a map index without comma-ok, `strconv` on "", a JSON field without a pointer,
`filepath.Base("")`. Identify the exact call and confirm from its documented return that the
distinction survives. If not, either the comment says so or the code switches to the distinguishing
form (`os.LookupEnv`, `v, ok := m[k]`, a `*T` field).

**(e) A numeric limit attributed to the wrong authority** (observed in a prior run). Every stated limit must
say which it is: a FORMAT limit (a field width, a spec, not ours to change) or a POLICY limit (this
implementation declines to go further, for a stated reason). Conflating them forecloses the only
interesting question. Verify per number: "what happens if a larger value goes on the wire?" "The
field cannot hold it" means format; "we would reject it" means policy. Highest risk in prose listing
SEVERAL limits together, and in a SUMMARY written after the detailed docs. Then grep EVERY
restatement, including error strings and test names.

**(f) One acceptance verb spanning two independent gates** (observed in a prior run). "accepts", "supports",
"allows", "rejects" or "validates" said of an input that passes a schema or enum check in-process AND
a downstream service. Such a sentence is true of one gate and false of the other, so every
is-it-supported check finds evidence and stops. Name the gate the sentence means, or state both.
Highest risk when the changeset's own subject is that the two gates DISAGREE, which is exactly when
the loose verb reads as settled context: three gate rounds rewrote that sentence, each adding
precision AROUND the verb, without questioning it.

**(g) A formatter's output misread as damage** (observed in a prior run). Before reporting that a character,
spacing or ordering in a formatted file is corrupt, run the formatter and see whether it PRODUCES
that output. Go 1.19+ gofmt reformats doc comments and rewrites a doubled single quote to a
typographic close-quote and a double backtick to an open-quote, including inside a backtick span, so
a comment about quote escaping shows a character its author never typed. Two reviewers independently
called it mojibake; both were wrong, and the literal fix was reverted by the next gofmt run.
Identifying the codepoint by byte inspection feels like verification but answers a different question
than how it got there. Any fix to a formatter-owned region must be shown to be a fixed point: apply
it, re-run the formatter, diff.

**(h) A blanket claim falsified by a later addition** (observed in a prior run). A quantifier ("none of the tests
here") is scoped to the FILE, not the diff, so it sits far from what breaks it. When the diff ADDS to
a category, grep touched files for `\b(none|all|every|each|only|no) `, and grep every symbol a
comment names. Part 2: "Blanket Claims Falsified by a Later Change".

**(i) A faithful citation restated into a false claim** (observed in a prior run). The inverse of (b) and
invisible to its check: the citation is real and the words are the source's own, while the sentence
built around them re-points the qualifier. A comment cited `os/tempfile.go:49` and the doc's own
"created with mode 0o600 (before umask)", then rendered it as "it does so BEFORE umask", turning a
qualifier about the MODE into a claim about the TIMING of creation. Locate each qualifier in the
source, say what it modifies, and confirm the comment attaches it to the same thing. Riskiest on
short trailing parentheticals ("(before umask)", "(if any)", "(may be nil)") and on prose the fix
wave wrote, since a reviewer has just supplied the fact and the paraphrase is written to order. Part
2: "A Faithful Citation Restated Into a False Claim".

**(j) A prose token that collides with an in-scope identifier** (observed in a prior run). A comment refers to
an external language, spec, or the reference implementation by a bare short token ("C", "M", "N", "R")
that is ALSO a parameter, receiver, field or local in the same scope, so the reader parses it as that
symbol. "where C marks both OPUS_RESTRICT" and "C writes MULT32_32_Q31" sat inside
`normaliseBands(..., C, M int)` where `C` is the channel count, so each read as a claim about that
variable rather than the libopus C source. The claim was TRUE, so an accuracy-only pass (dialects
a-i) sails past it: the defect is ambiguity, not falsity. Enumerate the identifiers in the enclosing
scope and flag any bare short token in added or reworded prose that matches one; prefer an
unambiguous referent ("the C source", "the C implementation", "libopus"). Highest risk in
verbatim-ported numeric code (celt/silk) where single-letter params (`C`, `M`, `N`, `LM`) and phrases
like "the C source" both appear. Report Low, fix in place (zero-risk wording).

### General quality

1. **Redundant state**: state duplicating existing state, cached values that could be derived,
   observers/effects replaceable with direct calls.
2. **Parameter sprawl**: adding parameters instead of generalizing or restructuring.
3. **Copy-paste with slight variation**: near-duplicate blocks that should be unified.
4. **Leaky abstractions**: exposing internal details, breaking abstraction boundaries.
5. **Stringly-typed code**: raw strings where constants, enums or branded types already exist.
6. **Nested conditionals**: ternary chains, nested if/else 3+ levels deep. Flatten with early
   returns, guard clauses, lookup tables, or if/else-if cascades.
7. **Unnecessary comments**: comments explaining WHAT (identifiers do that), narrating the change, or
   referencing the task/caller. Keep only non-obvious WHY.
8. **Swallowed errors**: `result, _ := riskyOp()`, returning nil on error instead of propagating,
   catching without logging or returning, functions returning nil where callers cannot distinguish
   "not found" from failure. Missing error context (`return err` instead of `fmt.Errorf("...: %w")`).
   Rust spells the same three: `let _ = risky();` and `.ok()` discard the error outright,
   `unwrap_or_default()` turns a failure into a plausible value the caller cannot tell apart from a
   real one, and a bare `?` propagates without the context `.with_context(...)` would have added.
9. **Dead code, magic numbers, commented-out code.**
10. **Logging quality**: logging in hot paths (per-element, per-frame, per-record) burns CPU and
    floods logs; batch or rate-limit. Errors logged *and* propagated (double-logging at every layer).
    Missing logging at terminal handlers where errors are consumed. Wrong levels: Info/Warn for
    debug-only diagnostics, Debug for production-critical failures. Missing structured context
    (operation name, entity ID, request context). Format-string overhead in disabled levels
    (`log.Debug(fmt.Sprintf(...))` always allocates; use `log.Debugf` or a level guard).

### Battle-tested patterns (from real PR reviews)

11. **Test-passing hacks**: hardcoded returns matching test assertions, environment detection,
    special-casing test inputs, OR conditions broadening acceptance. Red flags: comments mentioning
    "testing", suspiciously specific constants, algorithms handling exactly N cases where N is the
    test count.
12. **Sentinel cache entries treated as valid**: `.Get()` returning no error with a sentinel/negative
    entry while the caller only checks `err != nil`. Check ALL callsites consuming the cache.
13. **Wrong condition variable**: checking a pre-operation count instead of the post-operation
    result, total instead of remainder. Trace the variable to verify it represents the right state at
    the right time.
14. **Stale cache files**: a file cache storing new content under a different filename or extension
    without removing old variants.
15. **Incomplete multi-site fixes** (HIGH): a fix applied at one callsite while the same pattern
    exists at 3-5 others. This is the #1 source of review comments that result in actual fixes.
    **Sweep by HAZARD, not by symbol**: grepping what the fix edited only finds sites that LOOK
    alike, and the expensive misses share a failure mode while sharing no syntax. Name the hazard in
    one sentence, then enumerate every construct that can realise it, however spelled. Report how
    many sites you checked, not just how many were fixed. Corollary: when most sites in a file
    already use a safe local convention, a divergent site is evidence FOR a finding, so count the
    convention's usages before ruling a deviation deliberate. **A sibling is not only a callsite**;
    enumerate by ROLE: who else implements this for another language, tool, encoder or platform,
    and who else DESCRIBES it in prose. Read the detail section "Incomplete Multi-Site Fixes".
16. **Tests not exercising the fixed path**: test configuration bypasses the code path being fixed,
    so it would pass before the fix too. Verify the test would FAIL on the old code.
17. **Inconsistent guard patterns**: one function checks a guard (telemetry opt-in, shutdown flag,
    nil check) but siblings with the same contract do not.
    - **Report the asymmetry, do NOT prescribe copying the guard.** "These differ" does not say
      which one is wrong. State (a) what hazard the guard prevents at its original site and (b)
      whether the sibling's mutation can realise that hazard. If it cannot, the finding is that the
      sibling needs a COMMENT explaining the exemption, not the guard.
    - **A guard is a refusal to write**, so its cost is paid by every later reader of the field it
      suppresses. Observed in a prior run: copying a state-resurrection guard onto a function writing
      only the session id disabled the best-effort TEARDOWN, the second time in two PRs that an
      asymmetry finding broke that same feature.
    - **A new guard on a LOOP does not bound the function.** When a change adds a
      deadline/timeout/budget guard to a loop, enumerate every OTHER expensive operation in the SAME
      function OUTSIDE that loop (a subprocess, a second IO pass, a network or DB call, a large
      flush) and confirm each is bounded by the same guard (observed in a prior run). Carve-out: a trailing op
      provably bounded well under the safety margin.

    - **Widening a guard's INPUT SET silently weakens its positive control.** When a fix
      broadens what a guard covers (one file to a directory, one type to an interface, one
      route to a prefix), that is a quantifier change, and the control usually degrades from
      "THIS input must contain an offender" to "SOME input must", which is a much weaker claim
      a decoy anywhere can satisfy. State in words what the control now quantifies over before
      accepting the fix. Mutation-testing this is easy to get wrong: an `==` mutation adds an
      offender and reads clean, while the real weakening needed a `bytes.Equal` call
      expression, which adds none. This is "the fix wave is where defects live" applied to
      guards specifically.

    Read the detail section "Trailing Operations Outside a Newly-Guarded Loop (item 17)".

18. **API design smells**: Go (exported function returning an unexported type, `context.Context` not
    the first parameter, dead code branches where both paths produce the same result, `Get*` that
    mutates or `Set*` that does not); Rust (a `pub fn` taking `String` or `Vec<T>` where `&str` or
    `&[T]` would do and forcing every caller to clone, a `pub` type leaking a private one, a
    `pub enum` with no `#[non_exhaustive]` in a crate meant to stay semver-stable, `impl Trait` in
    a public return position that pins an implementation detail).
19. **Prose makes a claim the code does not support.** Comments, docs, help text, READMEs and
    commit messages are claims. Verify each against what it cites, especially after refactors and
    for prose the fix wave itself wrote. Nine dialects, detailed in the "Prose Claim Dialects" section
    of this file; expect new ones:
    - **(a) Documentation contradicting code.**
    - **(b) A load-bearing citation contradicted by its own source.** Open the cited issue, PR, spec
      or manual and verify it says what the prose claims.
    - **(c) A doc comment that outlived its caller set.** A second caller invalidates a doc naming a
      concrete default, brand or size; no diff line points at it.
    - **(d) A comment asserts a distinction the code cannot make.** Unset vs empty, absent vs zero,
      via an API that collapses them (`os.Getenv`, a map index without comma-ok).
    - **(e) A numeric limit attributed to the wrong authority.** FORMAT limit or POLICY limit; say
      which, per number.
    - **(f) One acceptance verb spanning two independent gates.** "accepts" said of an input that
      passes an in-process schema check AND a downstream service.
    - **(g) A formatter's output misread as damage.** Run the formatter before calling a character
      corrupt, and prove any fix is a fixed point.
    - **(h) A blanket claim falsified by a later addition.** A quantifier is scoped to the FILE, not
      the diff, so what breaks it sits far away.
    - **(i) A faithful citation restated into a false claim.** The cited line really says it; the
      sentence built around the quote re-points the qualifier.

    Severity Medium (High when the claim is the only justification offered, when it shapes how a
    support artefact is interpreted, or when the cited source is a spec that will be copied again).
    Carve-out: prose that describes without asserting.

20. **Stub/placeholder return values causing misleading status**: when wiring a stub, verify its
    return does not trigger a degraded/warning status in the consumer. Stubs should return "not
    available" / nil / skip signals, not "failure" signals that cause permanent warnings.
21. **Inconsistent error response patterns**: a new API handler returning errors must use the
    project's standardized error handler (e.g. `c.HandleError`) rather than ad-hoc `ctx.JSON`. Check
    sibling handlers for the pattern.

### Frontend-specific (only when .svelte or frontend .ts files changed)

22. **A component-library class with no component library**: `btn`, `card`, `modal`, `drawer`,
    `navbar`, `alert`, `badge`, `tooltip`, `dropdown`, `menu`, `tabs`, `toggle`, `avatar` and
    friends resolve to nothing when the repo declares no library that defines them and no stylesheet
    here defines them either. No build error, no runtime error, an unstyled element.
    `static-checks.sh` decides this from the manifest and the project's own CSS, and skips itself
    when a component library IS declared. Read the detail section "Frontend: Component-Library
    Classes With No Library".
23. **Malformed Tailwind CSS variable classes**: a suffix outside the brackets, e.g.
    `[var(--color-X)]-content` instead of `[var(--color-X-content)]`. Silent failure, no build error.
24. **Binding to read-only `$derived`**: `bind:checked`/`bind:value` on a `$derived` value throws at
    runtime on interaction.
25. **Invalid Svelte 5 reactivity**: destructuring `$state` (breaks tracking), `$effect` for derived
    values (use `$derived`), assigning `$state` to locals, mutating `$state.raw`, missing `$effect`
    cleanup, Svelte 4 `$:` syntax.
26. **Duplicate keys**: non-unique display fields (name, label, title) used as `{#each}` keys or
    `<option>` values when unique IDs exist. Causes an `each_key_duplicate` crash.
27. **Hardcoded user-facing strings**: all user-facing text must use the i18n library.
28. **Partial settings/config objects**: frontend deriving state from backend settings without
    merging over defaults. New fields on existing config objects will be undefined.
29. **Missing `type="button"` inside a form**: a `<button>` with no explicit type defaults to
    `submit`, so a helper button (Generate, Copy, Show password, Test connection, Add row) inside a
    `<form>` submits it on click. Flag any `<button>` inside a form-like panel with an `onclick` and
    no `type="button"`. Objective bug, fix it directly.
30. **Un-localized number / date / unit VALUES beside localized text** (the value half of i18n,
    a recurring miss): the label is translated with `t(...)` but the value keeps English conventions
    (`.toFixed()` always emits a `.` decimal; `toLocaleString`/`Intl.*` WITHOUT the app locale follow
    the browser locale; d3 or hardcoded chart tick formats stay English). This is a fixable
    correctness bug, not a report-only UX nicety (Agent 8 keeps the layout/overflow half). Fix via
    the project's own formatting helpers, or `Intl.*` seeded with the app's locale. Do NOT flag
    locale-neutral values (numbers in CSS/inline styles/SVG geometry, values serialized to the
    backend or query params, ISO/hex/version formats, unit tokens like `dB`, `Hz`, `%`). Read the
    detail sections "Frontend: Un-localized Numeric and Date Values" and "Un-localized Values: Full
    Check Text (item 30)".
31. *(retired, merged into item 19b)*
32. *(retired, merged into items 19c and 19d)*
33. *(retired, merged into item 19e)*

---

## Detail Sections

## Swallowed Errors

Errors that are silently discarded, masking failures and making debugging impossible.

**Blank identifier discard:**
```go
// BAD: Error silently ignored
result, _ := riskyOperation()

// GOOD: Handle or propagate
result, err := riskyOperation()
if err != nil {
    return fmt.Errorf("risky operation failed: %w", err)
}
```

**Returning nil instead of differentiating "not found" from real errors:**
```go
// BAD: Caller can't tell if species wasn't found or if the lookup had a real error
func tryLocalTaxonomy(name string) *Species {
    species, err := db.LookupSpecies(name)
    if err != nil {
        return nil  // Masks database errors, connection failures, etc.
    }
    return species
}

// GOOD: Return the error so callers can distinguish not-found from failure
func tryLocalTaxonomy(name string) (*Species, error) {
    species, err := db.LookupSpecies(name)
    if err != nil {
        if errors.Is(err, sql.ErrNoRows) {
            return nil, nil  // Not found, no error
        }
        return nil, fmt.Errorf("taxonomy lookup: %w", err)
    }
    return species, nil
}
```

**Missing error context:**
```go
// BAD: No context about what failed
if err != nil {
    return err
}

// GOOD: Wrap with context
if err != nil {
    return fmt.Errorf("loading config from %s: %w", path, err)
}
```

**Catch-and-ignore in error handlers:**
```go
// BAD: Error caught but never acted on
if err := flush(); err != nil {
    // silently continue
}

// GOOD: At minimum, log the error
if err := flush(); err != nil {
    log.Warnf("flush failed: %v", err)
}
```

**Search patterns:**
```bash
# Find blank identifier error discards
grep -rn ', _ :=\|, _ =' --include="*.go" | grep -v "_test.go"

# Find bare error returns without wrapping
grep -rn 'return err$' --include="*.go"

# Find empty error handling blocks
grep -rn 'if err != nil {' -A1 --include="*.go" | grep -P '^\s*(//.*)?$'
```

**Review action:** For every function that returns nil/zero on error, ask: "Can the caller distinguish between a legitimate empty result and a failure?" If not, the error is being swallowed.

## Logging Quality

Logging that hinders troubleshooting (missing or swallowed), wastes CPU (hot-path spam), or obscures real problems (wrong levels, double-logging).

### Hot-Path Logging

Logging inside per-element loops burns CPU on string formatting and I/O even when the log level is disabled, if the format string is eagerly evaluated.

```go
// BAD: Logs per audio frame in the analysis loop (thousands/sec)
func (a *Analyzer) processFrames(frames []float32) {
    for i, frame := range frames {
        log.Debugf("processing frame %d: value=%.4f", i, frame)
        result := a.analyze(frame)
        if result.Score > threshold {
            log.Infof("detection at frame %d: %s (%.2f)", i, result.Species, result.Score)
        }
    }
}

// GOOD: Log once per batch with summary; individual detections logged outside the hot loop
func (a *Analyzer) processFrames(frames []float32) {
    var detections []Detection
    for _, frame := range frames {
        result := a.analyze(frame)
        if result.Score > threshold {
            detections = append(detections, result)
        }
    }
    if len(detections) > 0 {
        log.Infof("processed %d frames, %d detections", len(frames), len(detections))
    }
}
```

```go
// BAD: Debug log inside HTTP middleware per request with fmt.Sprintf
func authMiddleware(next http.Handler) http.Handler {
    return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
        log.Debug(fmt.Sprintf("auth check for %s %s from %s", r.Method, r.URL.Path, r.RemoteAddr))
        // fmt.Sprintf allocates even when Debug level is off
        next.ServeHTTP(w, r)
    })
}

// GOOD: Use Debugf (lazy formatting) and only log meaningful events
func authMiddleware(next http.Handler) http.Handler {
    return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
        if !authorize(r) {
            log.Warnf("unauthorized request: %s %s", r.Method, r.URL.Path)
            http.Error(w, "unauthorized", http.StatusUnauthorized)
            return
        }
        next.ServeHTTP(w, r)
    })
}
```

**When to flag:** Any `log.*` call inside: `for/range` loops processing data, per-request middleware on every request, callback functions invoked at high frequency, ticker/timer handlers firing sub-second.

**When NOT to flag:** Logging inside loops bounded by small, fixed-size collections (config items, registered handlers). Logging per-request at Info level in API handlers (not middleware wrapping every route).

### Double-Logging

Error logged at the point of occurrence AND propagated to the caller who also logs it. Produces duplicate log lines that obscure the real error count and waste log storage.

```go
// BAD: Error logged here AND by every caller up the chain
func loadConfig(path string) (*Config, error) {
    data, err := os.ReadFile(path)
    if err != nil {
        log.Errorf("failed to read config: %v", err)  // Logged here
        return nil, fmt.Errorf("reading config: %w", err)  // AND propagated
    }
    return parseConfig(data)
}

func initialize() error {
    cfg, err := loadConfig("/etc/app.conf")
    if err != nil {
        log.Errorf("initialization failed: %v", err)  // Logged AGAIN
        return err
    }
    return nil
}

// GOOD: Log at the terminal handler only; intermediate functions just propagate
func loadConfig(path string) (*Config, error) {
    data, err := os.ReadFile(path)
    if err != nil {
        return nil, fmt.Errorf("reading config %s: %w", path, err)
    }
    return parseConfig(data)
}

func initialize() error {
    cfg, err := loadConfig("/etc/app.conf")
    if err != nil {
        log.Errorf("initialization failed: %v", err)  // Single log point
        return err
    }
    return nil
}
```

**Rule of thumb:** Either log or propagate, not both. Log at the boundary where the error is finally handled (returned to user, triggers retry, causes shutdown). Intermediate layers wrap with context via `fmt.Errorf("context: %w", err)`.

**Exception:** It is acceptable to log AND propagate when the caller is in a different failure domain (e.g., a background goroutine logging before sending error to a channel, since the receiver may not log it).

### Missing Error Logging at Terminal Handlers

Errors consumed without any record. The operation fails silently, making production debugging impossible.

```go
// BAD: Error consumed but never logged or reported
func (s *Server) cleanup() {
    if err := s.db.Close(); err != nil {
        // nothing - error vanishes
    }
    if err := s.cache.Flush(); err != nil {
        // also vanishes
    }
}

// GOOD: Log at the terminal point where errors are consumed
func (s *Server) cleanup() {
    if err := s.db.Close(); err != nil {
        log.Warnf("database close: %v", err)
    }
    if err := s.cache.Flush(); err != nil {
        log.Warnf("cache flush: %v", err)
    }
}
```

```go
// BAD: Goroutine error disappears
go func() {
    if err := processQueue(ctx); err != nil {
        return  // Error lost forever
    }
}()

// GOOD: Log before the goroutine exits
go func() {
    if err := processQueue(ctx); err != nil && !errors.Is(err, context.Canceled) {
        log.Errorf("queue processing failed: %v", err)
    }
}()
```

**Review action:** For every terminal error handler (goroutine exits, deferred cleanup, fire-and-forget operations), verify the error is either logged or reported. The exception is expected errors during shutdown (context.Canceled, http.ErrServerClosed) which should be suppressed.

### Wrong Log Levels

Log levels that mislead operators and break alerting thresholds.

```go
// BAD: Database connection failure at Debug level - operator will never see it
func connectDB(dsn string) (*sql.DB, error) {
    db, err := sql.Open("postgres", dsn)
    if err != nil {
        log.Debugf("database connection failed: %v", err)
        return nil, err
    }
    return db, nil
}

// BAD: Routine cache miss at Error level - triggers false alerts
func getFromCache(key string) ([]byte, error) {
    val, err := cache.Get(key)
    if err != nil {
        log.Errorf("cache miss for key %s: %v", key, err)  // This is normal operation
        return fetchFromDB(key)
    }
    return val, nil
}

// GOOD: Match severity to operational impact
func connectDB(dsn string) (*sql.DB, error) {
    db, err := sql.Open("postgres", dsn)
    if err != nil {
        log.Errorf("database connection failed: %v", err)  // Operator must act
        return nil, err
    }
    return db, nil
}

func getFromCache(key string) ([]byte, error) {
    val, err := cache.Get(key)
    if err != nil {
        log.Debugf("cache miss for %s, falling back to DB", key)  // Expected, low severity
        return fetchFromDB(key)
    }
    return val, nil
}
```

**Level guide:**
- **Error**: requires operator attention, something is broken (connection failures, data corruption, auth failures)
- **Warn**: degraded but operational (fallback activated, retry succeeded, threshold approached)
- **Info**: significant state transitions (server started, config loaded, connection established, graceful shutdown)
- **Debug**: diagnostic detail useful during troubleshooting (cache hits/misses, query timings, intermediate values)

### Format-String Overhead at Disabled Levels

```go
// BAD: fmt.Sprintf allocates even when Debug is disabled
log.Debug(fmt.Sprintf("processed %d items in %v", count, elapsed))

// BAD: String concatenation always runs
log.Debug("user " + user.ID + " performed " + action)

// GOOD: Use level-specific format function (formats only if level is enabled)
log.Debugf("processed %d items in %v", count, elapsed)

// GOOD: Guard expensive formatting
if log.IsDebugEnabled() {
    log.Debug(expensiveDebugString(state))
}
```

### Missing Structured Context

Error logs without enough context to identify which request, entity, or operation failed.

```go
// BAD: Which species? Which source? When?
func processDetection(d Detection) error {
    if err := validate(d); err != nil {
        log.Errorf("validation failed: %v", err)
        return err
    }
    return nil
}

// GOOD: Include identifying context
func processDetection(d Detection) error {
    if err := validate(d); err != nil {
        log.Errorf("validation failed for %s from %s at %s: %v",
            d.Species, d.Source, d.Timestamp.Format(time.RFC3339), err)
        return err
    }
    return nil
}
```

**Review action:** For every error log, ask: "If I saw this line in production logs at 3 AM, would I know which entity/request/operation failed without correlating other log lines?" If not, add identifying context.

**Search patterns:**
```bash
# Find logging inside for/range loops
grep -rn 'for.*range\|for.*:=.*;' --include="*.go" -A10 | grep 'log\.\(Debug\|Info\|Warn\|Error\)'

# Find fmt.Sprintf passed to log functions
grep -rn 'log\.\(Debug\|Info\|Warn\|Error\)(fmt\.Sprintf' --include="*.go"

# Find log-and-return patterns (potential double-logging)
grep -rn 'log\.\(Error\|Warn\)' --include="*.go" -A2 | grep 'return.*err'

# Find empty error handlers (errors consumed silently)
grep -rn 'if err != nil {' -A1 --include="*.go" | grep -P '^\s*(//.*)?$|^\s*return\s*$'

# Find string concatenation in log calls
grep -rn 'log\.\(Debug\|Info\|Warn\|Error\)("[^"]*" *+' --include="*.go"
```

## Test-Passing Hacks

Code designed to make tests pass rather than implementing correct behavior. The developer gamed the tests instead of solving the problem.

```go
// BAD: Hardcoded to pass test
func CalculateDiscount(amount float64) float64 {
    if amount == 100.0 {
        return 10.0 // Only handles the test case
    }
    if amount == 250.0 {
        return 25.0 // Another test case
    }
    return 0 // Everything else broken
}

// GOOD: Actual implementation
func CalculateDiscount(amount float64) float64 {
    if amount >= 200 {
        return amount * 0.10
    }
    if amount >= 100 {
        return amount * 0.05
    }
    return 0
}
```

```go
// BAD: Detects test environment
func ProcessPayment(amount float64) error {
    if os.Getenv("GO_TEST") != "" || testing.Testing() {
        return nil // Skip real logic in tests
    }
    // Actual implementation only runs in production
}
```

**Real-world example caught in review:**
```go
// BAD: Comment admits it's a test hack
func (t *Tracker) isCurrentYear(detectionTime time.Time) bool {
    detectionFiscalYear := t.getTrackingYear(detectionTime)
    // For testing purposes, when currentYear=2024...
    return detectionFiscalYear == t.currentYear || detectionFiscalYear == t.currentYear+1
}

// GOOD: Correct implementation
func (t *Tracker) isCurrentYear(detectionTime time.Time) bool {
    return t.getTrackingYear(detectionTime) == t.currentYear
}
```

**Red flags:**
1. Comments mentioning "testing" or "test purposes"
2. Suspiciously specific constants matching test assertions
3. Switch/if chains on values matching test data
4. Environment checks: `testing.Testing()`, `NODE_ENV === 'test'`, `GO_TEST`
5. Functions that only work for N inputs where N = test count
6. OR conditions that broaden acceptance (`|| extra condition`)

## Sentinel/Negative Cache Entries Treated as Valid

Cache lookups returning no error with a sentinel/negative entry, but caller only checks `err != nil`.

```go
// BAD: Negative cache entry has non-empty URL sentinel
img, err := cache.Get(name)
if err == nil && img.URL != "" {
    return "/api/v2/media/image/" + name  // Broken: sentinel URL passes
}

// GOOD: Check for negative entries explicitly
img, err := cache.Get(name)
if err == nil && !img.IsNegativeEntry() && img.URL != "" {
    return "/api/v2/media/image/" + name
}
```

**Review action:** Ask "What does a successful lookup with no real data look like?" Check ALL callsites.

## Wrong Condition Variable in Guards

```go
// BAD: Warning fires even when reconciliation cleared the backlog (21->0)
func report(totalDirty int64, reconciled int64) {
    if totalDirty >= 20 {
        log.Warn("elevated dirty count")  // Fires for 21->0 case
    }
}

// GOOD: Check the remaining count after reconciliation
func report(totalDirty int64, reconciled int64) {
    remaining := totalDirty - reconciled
    if remaining >= 20 {
        log.Warn("elevated dirty count")
    }
}
```

**Review action:** For every conditional/threshold, ask: "Am I checking the right variable at the right point in time?"

## Stale Cache Files Not Cleaned Up

```go
// BAD: Old .jpg stays on disk after re-caching as .png
func (fc *FileCache) Store(key string, data []byte, ext string) error {
    path := filepath.Join(fc.dir, key+ext)
    return os.WriteFile(path, data, 0644)
}

// GOOD: Remove old variants after storing new file
func (fc *FileCache) Store(key string, data []byte, ext string) error {
    path := filepath.Join(fc.dir, key+ext)
    if err := os.WriteFile(path, data, 0644); err != nil {
        return err
    }
    for _, oldExt := range knownExtensions {
        if oldExt != ext {
            os.Remove(filepath.Join(fc.dir, key+oldExt))
        }
    }
    return nil
}
```

## Incomplete Multi-Site Fixes

**"Callsite" is the word that makes this item miss.** It hit ten times in one branch (a prior run
adding Rust support) and not one instance was a callsite. Each was a SIBLING BY ROLE:

- **A parallel per-language block.** `rust-test` ran without the `--manifest-path` that `rust-lint`
  and `rust-fmt` twenty lines away both passed, so any crate not at the repo root failed. Twice:
  the fix for it then anchored on `head -1` of the roots while its two neighbours iterated them.
- **A parallel branch of one fact.** `.rs` was added to generated-artifact detection and not to
  drift-guard detection in the same file, so `drift_guards` was structurally always empty for Rust
  and the only fail-CLOSED suppression in the slicer fired on every Rust repo.
- **A parallel policy.** One script learned that Rust keeps unit tests inside the source file; two
  others kept the path-only rule and scanned test code as source.
- **A parallel doc.** Two of three performance-lens files were told the third existed.
- **A doc restating what the code does.** A feature was cut, `tooling.md` was updated to say so,
  and `README.md` was left advertising it, in the same commit that cut it.

So the sweep question is not "where else is this called". It is: **who else implements this for
another language, tool, encoder, platform or format, and who else describes it?** Build the list
before fixing, because after fixing, the sites you did not touch are the ones that still look
correct. A fix that introduces a shared definition is the highest-risk shape: enumerate by the OLD
spelling it replaced, never by grepping the new one, which finds only the sites already converted.



The #1 source of review comments that result in actual fixes. A fix is applied to one callsite but the same pattern exists at other callsites.

**Review action:** After finding/fixing any pattern, immediately search the entire codebase:

```bash
# After fixing one thumbnail URL site, find ALL thumbnail URL sites
grep -rn "media/image\|getThumbnailURL\|thumbnailURL" --include="*.go"

# After fixing one reportInitFailure callsite, find ALL callsites
grep -rn "reportInitFailure\|reportStartupError" --include="*.go"

# After adding a sentinel check, find ALL cache.Get consumers
grep -rn "\.Get(scientificName\|\.Get(species\|BirdImageCache\.Get" --include="*.go"
```

Flag as High when a fix is applied to fewer than all matching callsites.

## Tests Not Exercising the Fixed Code Path

```go
// BAD: DurationSec:0 takes the instant path, never exercises sustained logic
func TestMetricPathIsolation(t *testing.T) {
    rule := AlertRule{DurationSec: 0}  // Bypasses the fixed code path!
}

// GOOD: Use DurationSec that exercises the sustained evaluation path
func TestMetricPathIsolation_Sustained(t *testing.T) {
    rule := AlertRule{DurationSec: 60}  // Forces through metricBufferKey()
}
```

**Review action:** For every test added alongside a bug fix, verify: (1) would FAIL on old code, (2) exercises the exact fixed path, (3) name accurately describes what it verifies.

## Inconsistent Guard Patterns

```go
// BAD: Inconsistent - SetTag mutates scope even when telemetry is disabled
func ReportEvent(msg string) {
    if shouldSkipTelemetry() { return }  // Has guard
    sentry.CaptureMessage(msg)
}

func SetSchemaTag(version string) {
    // Missing guard! Mutates global scope even with telemetry off
    sentry.ConfigureScope(func(scope *sentry.Scope) {
        scope.SetTag("schema", version)
    })
}

// GOOD: Consistent guards across all public functions
func SetSchemaTag(version string) {
    if shouldSkipTelemetry() || version == "" { return }
    sentry.ConfigureScope(func(scope *sentry.Scope) {
        scope.SetTag("schema", version)
    })
}
```

**Review action:** When a function has a guard/precondition, check all siblings in the same file/package for the same guard.

## Go API Design Smells

**Exported function returning unexported type:**
```go
// BAD: External packages can't name or store the return type
func GetPushDispatcher() *pushDispatcher { return globalPushDispatcher }

// GOOD: Export the type, return an interface, or unexport the function
func GetPushDispatcher() *PushDispatcher { return globalPushDispatcher }
```

**Context not first parameter:**
```go
// BAD
func handleRequestError(err error, ctx context.Context) error {

// GOOD
func handleRequestError(ctx context.Context, err error) error {
```

**Dead code branches:**
```go
// BAD: debugMode check is dead - returns true either way
func shouldShowNotification(n Notification, debugMode bool) bool {
    if excludeToasts && isToast(n) {
        return false
    }
    if debugMode {
        return true  // Same as unconditional return below
    }
    return true
}
```

**Naming mismatches:**
```go
// BAD: "get" prefix but mutates a pointer parameter
func getUnixMetadata(metadata *FileMetadata, info os.FileInfo) {
    metadata.UID = int(stat.Uid)
}

// GOOD: Name reflects the mutation
func populateUnixMetadata(metadata *FileMetadata, info os.FileInfo) {
    metadata.UID = int(stat.Uid)
}
```

## Documentation Contradicting Code

```go
// BAD: Comment says the opposite of what the code does
// daylightFilterAll: when true, filter ALL species during daytime
// (but an empty species list actually means "filter nothing")
if len(config.DaylightFilter.Species) == 0 {
    return false // Doesn't filter anything - comment is wrong
}
```

```svelte
<!-- BAD: Help text contradicts actual behavior -->
<p class="help-text">{$t('settings.daylightFilter.addSpeciesHelp')}</p>
<!-- "An empty list filters ALL species during the day" -->
<!-- But backend: empty list = no filtering at all -->
```

**Review action:** For every user-facing help text, comment, or README, trace to the actual code path and verify the described behavior matches.

## Frontend: Partial Settings/Config Objects

```typescript
// BAD: Backend may not have all properties if config was created before this feature
let local = $derived($settings?.extendedCapture ?? {});
// local.maxDuration is undefined if backend only has { enabled: true }

// GOOD: Merge over complete defaults
const defaults = { enabled: false, maxDuration: 60, species: [] };
let local = $derived({
    ...defaults,
    ...($settings?.extendedCapture ?? {})
});

// GOOD: Validate array fields
let species = $derived(
    Array.isArray($settings?.extendedCapture?.species)
        ? $settings.extendedCapture.species
        : []
);
```

**Review action:** When new settings/config fields are added, verify the frontend handles existing saved configs missing the new fields.

## Stub/Placeholder Return Values Causing Misleading Status

When wiring stub or placeholder functions into a system that interprets return values as health/status signals, a stub returning "failure" causes permanent degraded status for users with that feature enabled. Stubs should signal "not available" or "skip", not "broken".

```go
// BAD: Stub returns false, which the health system interprets as "unhealthy"
func NewHealthChecker() *HealthChecker {
    hc := &HealthChecker{}
    // MQTT not yet wired up
    hc.mqttCheck = func() (bool, string) {
        return false, ""  // StatusWarning for every user with MQTT enabled
    }
    return hc
}

// GOOD: Stub signals "not available" so health system skips it
func NewHealthChecker() *HealthChecker {
    hc := &HealthChecker{}
    hc.mqttCheck = nil  // Health system nil-checks and skips
    return hc
}

// GOOD (alternative): Return a "not configured" status the consumer handles
func NewHealthChecker() *HealthChecker {
    hc := &HealthChecker{}
    hc.mqttCheck = func() (bool, string) {
        return true, "not configured"  // Healthy but unconfigured
    }
    return hc
}
```

**Review action:** When a new stub/placeholder function is wired into an existing system:
1. Trace the return value to its consumer
2. Ask: "What status does this return value map to?"
3. If it maps to warning/error/degraded, the stub is lying about system state

**Search patterns:**
```bash
# Find functions returning hardcoded false (potential misleading stubs)
grep -rn 'return false' --include="*.go" | grep -v '_test.go' | grep 'func\|check\|health\|status'

# Find placeholder/stub comments near return statements
grep -rn 'stub\|placeholder\|not yet\|TODO.*wire\|not implemented' -A3 --include="*.go" | grep 'return'
```

## Inconsistent Error Response Patterns

When a project has a standardized error handler (e.g., c.HandleError, respondWithError, writeError), new API handlers must use it instead of ad-hoc error responses. Inconsistent patterns break error middleware, monitoring, and client error parsing.

```go
// BAD: Ad-hoc JSON error response, bypasses standardized handler
func (h *Handler) GetDiagnostics(ctx echo.Context) error {
    report, err := h.service.GetReport()
    if err != nil {
        return ctx.JSON(http.StatusNotFound, map[string]string{
            "error": "report not available",
        })
    }
    return ctx.JSON(http.StatusOK, report)
}

// GOOD: Use the project's standardized error handler
func (h *Handler) GetDiagnostics(ctx echo.Context) error {
    report, err := h.service.GetReport()
    if err != nil {
        return h.HandleError(ctx, err, http.StatusNotFound, "report not available")
    }
    return ctx.JSON(http.StatusOK, report)
}
```

**Review action:** When reviewing a new API handler:
1. Find how sibling handlers in the same file/package return errors
2. If they use a shared error handler, the new handler must too
3. Search for the error handler function to understand the standard pattern

**Search patterns:**
```bash
# Find ad-hoc JSON error responses (may bypass standard handler)
grep -rn 'ctx.JSON.*Status\|c.JSON.*Error\|w.WriteHeader.*http.Status' --include="*.go" | grep -i 'error\|fail\|not.found'

# Find the project's standard error handler
grep -rn 'func.*HandleError\|func.*respondWithError\|func.*writeError' --include="*.go"

# Compare error patterns across handlers in the same package
grep -rn 'return.*JSON\|return.*HandleError\|return.*Error(' --include="*.go"
```

## Frontend: Component-Library Classes With No Library

Semantic component classes like `btn` and `card` come from a component library (daisyUI, Bootstrap,
Bulma and others all define them). They are not utility classes and no utility framework generates
them. Written in a project that depends on no such library, they style nothing: the build succeeds,
nothing warns, and the element renders unstyled.

**This is a correctness check, not a style preference.** Whether to USE a component library is the
project's choice and none of this agent's business. Whether a class the markup already uses
actually resolves is a defect either way.

Three inputs decide it, and `scripts/static-checks.sh` reads all three so you do not have to:

| Input | Effect |
|---|---|
| a component library in any `package.json` | check is SKIPPED; the library may define these names |
| the name defined in the repo's own CSS or a `<style>` block | that name is excluded |
| neither | the class resolves to nothing, so it is a finding |

**Names in the watch list:** `btn`, `card`, `modal`, `drawer`, `navbar`, `hero`, `alert`, `badge`,
`tooltip`, `dropdown`, `menu`, `tabs`, `toggle`, `avatar`, `indicator`, `mask`, `stack`, `divider`,
`glass`, `loading`, plus the `btn-*` and `alert-*` variants.

```svelte
<!-- BAD, in a repo with no component library and no .btn in its own CSS -->
<button class="btn btn-primary">Submit</button>

<!-- GOOD: utilities, which the configured framework does generate -->
<button class="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors">Submit</button>

<!-- ALSO GOOD: the project defines the class itself -->
<!-- app.css: @layer components { .btn { @apply px-4 py-2 rounded-lg; } } -->
<button class="btn">Submit</button>
```

**Before flagging by hand,** confirm the same three inputs the script does. A repo that defines
`.btn` in a `@layer components` block is using its own design system correctly, and flagging it
would send working markup to the fix wave.

**Search pattern:**
```bash
grep -rn "btn-\|card-body\|alert-\|badge\|modal\|drawer\|navbar\|tooltip\|dropdown\|menu\|tabs\|toggle\|avatar" --include="*.svelte"
```

## Frontend: Malformed Tailwind CSS Variable Classes

Automated find-and-replace of color tokens can produce broken classes. The suffix ends up outside the `[var(...)]` brackets, creating a class Tailwind silently ignores.

```svelte
<!-- BAD: Suffix outside brackets - element unstyled -->
<span class="text-[var(--color-neutral)]-content">Text</span>

<!-- GOOD: Suffix inside the CSS variable brackets -->
<span class="text-[var(--color-neutral-content)]">Text</span>
```

**Search pattern:**
```bash
grep -rn '\[var(--[^]]*)\]-' --include="*.svelte"
```

## Frontend: Binding to Read-Only $derived Values

`$derived` is read-only in Svelte 5. Writes throw runtime errors.

```svelte
<script>
// BAD: bind:checked on $derived - runtime error on toggle
let settings = $state({ enabled: true });
let enabled = $derived(settings.enabled);
</script>
<input type="checkbox" bind:checked={enabled} />
<!-- Runtime error: Cannot write to $derived -->

<script>
// GOOD: Bind to the source $state
let settings = $state({ enabled: true });
</script>
<input type="checkbox" bind:checked={settings.enabled} />
```

## Frontend: Invalid Svelte 5 Reactivity Patterns

**1. Destructuring $state breaks reactivity:**
```svelte
<script>
// BAD
let state = $state({ count: 0, name: 'test' });
let { count, name } = state; // count and name won't update!

// GOOD: Access through the object
</script>
<p>{state.count}</p>
```

**2. Using $effect for derived values:**
```svelte
<script>
// BAD: Creates unnecessary effect cycle
let count = $state(0);
let doubled = $state(0);
$effect(() => { doubled = count * 2; });

// GOOD
let count = $state(0);
let doubled = $derived(count * 2);
</script>
```

**3. Missing $effect cleanup:**
```svelte
<script>
// BAD: Memory leak
$effect(() => {
    const id = setInterval(() => console.log('tick'), 1000);
});

// GOOD
$effect(() => {
    const id = setInterval(() => console.log('tick'), 1000);
    return () => clearInterval(id);
});
</script>
```

**4. Svelte 4 $: syntax (not valid in Svelte 5):**
```svelte
<script>
// BAD
$: doubled = count * 2;

// GOOD
let doubled = $derived(count * 2);
</script>
```

**5. Mutating $state.raw:**
```svelte
<script>
// BAD: Won't trigger updates
let data = $state.raw({ nested: { value: 1 } });
data.nested.value = 2; // Silent failure

// GOOD: Reassign entire object
data = { nested: { value: 2 } };
</script>
```

**Search patterns:**
```bash
# Svelte 4 reactive statements
grep -rn '^\s*\$:' --include="*.svelte"

# Potential destructuring of state
grep -rn 'let.*{.*}.*=.*\$state\|const.*{.*}.*=.*\$state' --include="*.svelte"

# $effect used for assignments
grep -rn '\$effect.*=.*;' --include="*.svelte"
```

## Frontend: Duplicate Keys in Lists and Dropdowns

Non-unique display fields used as keys cause silent UI failures. Common with hardware enumeration (audio/video devices), users with same names, items sharing labels.

```svelte
<!-- BAD: name is not unique - each_key_duplicate crash, dropdown empty -->
<select bind:value={selectedDevice}>
    {#each devices as device (device.name)}
        <option value={device.name}>{device.name}</option>
    {/each}
</select>

<!-- GOOD: Use unique ID as key and value -->
<select bind:value={selectedDeviceId}>
    {#each devices as device (device.id)}
        <option value={device.id}>{device.name}</option>
    {/each}
</select>
```

```typescript
// BAD: Silently drops items with duplicate names
const byName = new Map(items.map(i => [i.name, i]));

// GOOD: Key by unique ID
const byId = new Map(items.map(i => [i.id, i]));
```

**Search patterns:**
```bash
# {#each} with potentially non-unique keys
grep -rn '{#each.*(\w\+\.\(name\|label\|title\|text\))' --include="*.svelte"

# <option> using name/label as value
grep -rn 'value={\w\+\.\(name\|label\|title\)}' --include="*.svelte"
```

## Frontend: Hardcoded User-Facing Strings

All user-facing text must use the i18n library. Flag: button labels, form labels/placeholders, error/success messages, headings, tooltips, modal content, empty states, confirmation dialogs.

```svelte
<!-- BAD -->
<button>Submit</button>
<label>Email Address</label>
<input placeholder="Enter your email" />

<!-- GOOD -->
<button>{$t('common.submit')}</button>
<label>{$t('form.email_label')}</label>
<input placeholder={$t('form.email_placeholder')} />
```

**Exceptions:** Brand/product names, technical identifiers, URLs, debug output, API-provided data.

**Search patterns:**
```bash
# Hardcoded strings in button/label elements
grep -rn '<button>[^{<]*[A-Za-z][^{<]*</button>\|<label>[^{<]*[A-Za-z]' --include="*.svelte"

# Hardcoded placeholder attributes
grep -rn 'placeholder="[^"$]*[A-Za-z]' --include="*.svelte"

# Hardcoded title/aria-label
grep -rn 'title="[^"$]*[A-Za-z]\|aria-label="[^"$]*[A-Za-z]' --include="*.svelte"
```

## Frontend: Un-localized Numeric and Date Values

The other half of i18n. The label is translated, but the value next to it keeps English conventions, so a German/Finnish user sees `1234.5` (should be `1 234,5`), `Jan 15` (should be `15. Jan.`), or an English month / AM-PM on a chart axis. The tell is a `.`-decimal in a localized screen, or a date/time built with a hardcoded format. `.toFixed()` always emits a `.`-decimal regardless of locale; `toLocaleString`/`Intl.*` *without* an explicit locale follow the **browser** locale, not the app's selected one. Route values through the project's own formatting helpers, or `Intl.*` seeded with the app's current locale. Find both before recommending either: grep for an existing formatter module and for however the project exposes the active locale, rather than assuming a module path or an import alias.

```svelte
<script lang="ts">
  import { formatPercentage, formatNumber } from '$lib/utils/formatters';
  import { getLocale } from '$lib/i18n';
</script>

<!-- BAD: translated label, English-formatted value -->
<span>{t('stats.confidence')}: {(score * 100).toFixed(1)}%</span>     <!-- "45.6%" in every locale -->
<span>{t('stats.count', { n: count })}</span>                         <!-- raw int, no grouping -->
{t('migration.done', { percent: progress.toFixed(1) })}              <!-- "." decimal in placeholder -->
<span>{date.toLocaleDateString()}</span>                              <!-- browser locale, not app locale -->

<!-- BAD: chart tick formatters hardcoded to English -->
timeFormat('%b %d')(d);        // d3-time-format -> "Jan 15" always
numberFormat('.0f')(value);    // d3-format -> "." decimal always

<!-- GOOD: locale-aware value, label still translated -->
<span>{t('stats.confidence')}: {formatPercentage(score, 1)}</span>
<span>{t('stats.count', { n: formatNumber(count) })}</span>
<span>{formatDate(date)}</span>
{@const month = new Intl.DateTimeFormat(getLocale(), { month: 'short' })}
<!-- chart tick: compose Intl parts so layout stays fixed, only names localize -->
{month.format(d)} {String(d.getDate()).padStart(2, '0')}
```

**When to flag:** raw `.toFixed(n)` rendered to the user or fed into a `t(...)` placeholder; raw `{count}`/`{value}` interpolation of a number that should be grouped/decimal-localized; `toLocaleString`/`toLocaleDateString`/`toLocaleTimeString`/`new Intl.*` with no locale argument; chart axis/tick formatters using `d3-format`, `d3-time-format`, or hardcoded tokens (`'%b %d'`, `%H:%M`, `'en-US'`). This is a fixable correctness bug (Agent 3 item 30); fix it, do not merely report it.

**When NOT to flag (must stay locale-neutral; localizing these is itself a bug):**
- Numbers written into CSS / inline styles / SVG geometry: `style:width="{p.toFixed(1)}%"`, `transform`, `viewBox`, `stroke-width`. CSS requires a `.` decimal; a comma breaks layout silently. This is the real trap, the same `progress.toFixed(1)` can be correct in `style:width` and wrong in the adjacent label.
- Values serialized to the backend / query params / `data-*` attributes / element `key`s / ids / sort comparisons.
- Standardized technical formats: ISO 6709 latitude/longitude, hex, semver/version strings, ports, ratios in IDs.
- The unit token itself (`dB`, `Hz`, `mph`, `%`, `ms`) is language-neutral, only the numeric value preceding it needs locale formatting (matches Agent 4's unit-abbreviation carve-out).

**Hotspots:** system/metrics strips (`MetricStrip.svelte`, `DatabaseMigrationProgress.svelte`), analytics cards and chart tick/axis utils (`charts/d3/utils/scales.ts`, `axes.ts`), settings threshold/coordinate fields, dashboard weather (`BannerCard.svelte`, `WeatherDetails.svelte`).

```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# .toFixed in display context (exclude obvious CSS/style lines by hand)
grep -rn '\.toFixed(' --include="*.svelte" $FE
# Locale-less browser-locale formatting (should pass getLocale())
grep -rnE '\.toLocale(String|DateString|TimeString)\(\)|new Intl\.[A-Za-z]+Format\(\)' --include="*.svelte" --include="*.ts" $FE
# d3 English-only tick formatters
grep -rnE "timeFormat\(|numberFormat\(|d3-time-format|d3-format" --include="*.ts" --include="*.svelte" $FE
```

> Continued in `patterns-agent3-part2.md` (further named quality patterns, plus the
> detail sections for items 15, 17, 19 and 30). Both files together are the Agent 3 reference.
