# Agent 2: Correctness & Safety

Bugs that cause crashes, data loss or security incidents. **Read BOTH this file and
`patterns-agent2-part2.md`.**

Open your report with: the files you read and the number of checklist items you loaded. End it with
a COVERAGE table (one row per assigned file: `FLAGGED (n)` / `CLEAN` / `N/A: <reason>`). Classify
every finding **[CHANGED]** or **[PRE-EXISTING]**.

Detail sections for individual items are below the checklist and in part 2. Where an item cites a detail
section by name, read it before flagging or dismissing.

**Retired numbers:** 28, 34 and 36 were merged into item 22 on 2026-07-25. An older reference to any
of them means item 22.

## Checklist

### Correctness

1. **Potential panics**: Go (nil dereferences, index out of bounds, type assertions without ok,
   closing nil channels, map/slice access on nil); Rust (`unwrap`/`expect` on a value an external
   input can make `None`/`Err`, slice index or range out of bounds, `&s[..n]` landing off a UTF-8
   char boundary, a second `RefCell` borrow, arithmetic overflow in debug builds). A panic in a
   worker task is not contained: it poisons every `std::sync` lock it held.
2. **Nil guards on stored function fields**: a struct storing function-typed fields (closures,
   callbacks, check functions) must nil-check them before calling, even if current callers always
   supply them. Especially for exported types in reusable packages. In Rust the field is
   `Option<Box<dyn Fn>>` and the hazard is the `unwrap` on it, not a missing nil check.
3. **Constructor input validation**: constructors taking size/capacity/count must validate `> 0`;
   methods taking count/limit must guard negatives. This applies at EVERY external boundary ingesting
   a count/limit/size/length/capacity: CLI flags, env vars, config fields, query params. Specifically
   flag a sentinel (`0` = unbounded/disabled) enforced with `> 0` while negatives are unvalidated, so
   a negative silently aliases the sentinel and disables the limit (observed in a prior run: `-max-notes-len -1`
   silently disabled truncation). Require explicit rejection or documented clamping. Rust's unsigned
   types move the check rather than removing it: a signed config field still needs it, and
   `Vec::with_capacity` on an externally-supplied count is item 37, not this one.
4. **Race conditions**: shared state without mutex, concurrent map access, goroutines capturing loop
   vars (pre-1.22), missing await (TS), stale closures, async `$effect()` races (Svelte), a
   `std::sync` guard or `RefCell` held across an `.await` (Rust: use `tokio::sync`), lock ordering
   between two `Arc<Mutex<_>>`. **Rust's borrow checker rules out data races and nothing else.**
   Deadlocks, lock-order inversions, TOCTOU and logical races are all still live, and the belief
   that they are not is why they get less scrutiny here than in Go.
5. **Resource leaks**: unclosed files/connections/channels, missing defer, goroutines that never
   exit, listeners not removed, timers not cleared, subscriptions not unsubscribed. Rust: a
   `JoinHandle` dropped without `await` or `abort` leaves the task running detached, `mem::forget`
   and an `Arc` cycle both skip `Drop` entirely.
6. **Data corruption, incl. non-atomic file writes**: missing transactions for multi-step operations,
   partial writes without rollback, concurrent modification without locking. Also flag
   consumer-visible artifacts (audio clips, spectrograms, exports, caches) written directly to their
   final path, or two writers sharing a FIXED temp name: require a UNIQUE
   temp path then atomic rename (fsync before rename). Do NOT flag `os.CreateTemp` writers, existing
   temp-then-rename, append-only logs, or single-writer scratch files. Read the detail section
   "Atomic File Writes and Temp-File Collisions".
7. **Common bugs**: Go (`=` vs `:=`, missing `rows.Err()`, modifying a slice while iterating, defer
   in loop, missing return after `http.Error`), TS (truthy on `0`/`""`, `.find()` without undefined
   check, unwaited promise, `==` vs `===`), Svelte (`$state` destructuring, `$effect` for derived
   values, missing cleanup, `$state.raw` mutation), Rust (`?` discarding the context the caller
   needed, `unwrap_or_default()` swallowing a real error, a narrowing `as` cast, a shadowing `let`
   that silently drops the earlier binding, `.iter().cloned()` where `into_iter()` was meant).
8. **Calendar-time & day-boundary correctness**: bugs surfacing at
   midnight, on a date/year change, or in non-UTC zones. Six sub-checks: (a) DST-unsafe day
   arithmetic (`N*24*time.Hour` for a date boundary; use `AddDate`); (b) day boundary in the wrong
   zone (`Truncate(24*time.Hour)` is UTC midnight; a function taking a `time.Time` and a
   `*time.Location` must extract components on `value.In(loc)`); (c) SQL date/hour/year
   bucketing in the DB-local zone; (d) daily-reset / "first seen today" / day-keyed caches breaking
   across midnight; (f) comparing two `time.Time` with anything but `.Equal` (`reflect.DeepEqual`
   sees the monotonic reading and the `loc` pointer too; the degenerate zone is offset 0, so probe
   with `TZ=UTC`); (g) Rust `SystemTime` where `Instant` was meant: only `SystemTime` moves under
   NTP, and `.duration_since(..).unwrap()` panics on a backwards step.
   Read the detail sections
   "Non-DST-Safe Time Arithmetic", "Day-Boundary and Timezone Rollover (Midnight)", and
   "Calendar-Time Full Check (item 8)".
9. **Event emission ordering (query-before-emit)**: emitting before querying for the previous entry
   races you into reading back your own event. Query history first.
10. **Context lifecycle through embedded structs**: when code reads or writes a `context.Context`
    field on a struct, grep ALL assignments to that field across the package. An embedded struct's
    method can cancel and replace a context set by the parent, killing a goroutine that captured it.
    Especially for `Start`, `Stop`, `Open`, `Close`, `Monitor`.

### Safety

11. **Security**: SQL/command/path injection, XSS (`@html` without sanitize, `innerHTML`), hardcoded
    secrets, insecure crypto, missing auth/authz, CORS misconfiguration. In Rust add unsound
    `unsafe`: `from_utf8_unchecked` on unvalidated bytes, `get_unchecked` past a bound the caller
    controls, and a hand-written `Send`/`Sync` impl. An `unsafe` block with no `// SAFETY:` note
    states no invariant, so there is nothing for you to check and nothing for the next editor to
    preserve; that absence is the finding.
12. **Sensitive data in telemetry**: raw `err.Error()` carrying paths, connection strings or
    credentials sent to Sentry/logging unscrubbed. Check scrubbing covers every component and is
    consistent across all callsites.
13. **Shallow copy of reference types in concurrent collections**: structs containing maps or slices
    stored in ring buffers, `sync.Map` or channel queues need `maps.Clone`/`slices.Clone`. Accessors
    returning stored structs must clone reference-typed fields.
14. **Protocol violations**: wrong HTTP status codes, missing Content-Type, API contract violations.
15. **Shutdown races**: drain/close without blocking new connections, missing atomic shutdown flag,
    expected shutdown errors (`http.ErrServerClosed`) logged as real errors, nil channel close,
    double-close. In Rust, `handle.abort()` drops the task at its next await point, so a task
    aborted mid-write leaves a partial artifact: aborting is not draining.
16. **Missing context propagation**: goroutines without ctx or panic recovery, semaphore acquisition
    without a context deadline, `context.Background()` where a parent ctx exists.
17. **Critical TODOs**: TODO/FIXME in auth, validation, crypto or transaction paths that skip
    essential implementation. Critical when the code proceeds without the security check.

### Data integrity & portability

18. **Non-deterministic ordering (missing tiebreaker)**: SQL `ORDER BY` / GORM
    `.Order(...)` / Go sort comparators keyed on a non-unique value (timestamp, date, count, name)
    with no unique secondary key silently skip or duplicate rows across `LIMIT`/`OFFSET` pages, pick
    arbitrary "latest N" winners, and flake order-asserting tests. Require a unique tiebreaker. Do
    NOT flag already-unique keys or orderings no consumer observes. Rust spells the tiebreaker
    `.then_with(...)`, and adds one hazard of its own: `partial_cmp(..).unwrap()` in a comparator
    panics on the first NaN instead of ordering it, so use `total_cmp` for floats. Read the detail
    section "Non-Deterministic Ordering".
19. **OS-specific error-string / behavior matching**: classifying an error by an
    OS-specific substring or exit code (`"signal: killed"`, 137/143) is unreliable across platforms.
    Check the portable signal FIRST (`ctx.Err()`, `errors.Is`, a typed error, an upstream category
    tag). Test-side equivalents go to Agent 7 item 10. Read the detail section "OS-Specific
    Error-String / Behavior Matching (item 19)".
20. **Path matched against a separator-specific matcher (Windows)**: a forward-slash-only
    matcher applied to an OS-native path silently no-ops on Windows. Require `[/\\]` or
    `filepath.ToSlash` normalization first. Carve-out: URL/ingress values, or values built with
    `path` (not `filepath`). Read the detail section "Path Matched Against a Separator-Specific
    Matcher (item 20)".
21. **A reject/validate path echoes its own sensitive INPUT** (extends item 12): a guard
    rejecting an input BECAUSE it is sensitive must not echo it into its own error message, log
    fields or telemetry Context. Require redaction via a shared helper, then grep SIBLING validators
    of the same input kind and confirm they redact too. Read the detail section "Reject/Validate Path
    Echoing Its Own Sensitive Input (item 21)".
22. **An indeterminate outcome collapsed into a definite verdict.** *(Merged 2026-07-25 from former
    items 22, 28, 34 and 36, which were four dialects of one hazard.)* Reality is three-valued (yes /
    no / could-not-determine) and the code offers two. Flag all dialects, and expect new ones:
    - **(a) A probe/validator/health-check/classifier maps `err != nil` straight to a domain verdict**
      (`invalid`, `not_found`, `unhealthy`, `false`), letting a deadline or cancel masquerade as a
      definitive negative. Require a `ctx.Err() != nil` guard FIRST returning neutral/unknown.
    - **(b) A `bool` predicate gating a destructive action folds its lookup ERROR into the branch
      that AUTHORIZES destruction**, turning a transient IO/permission failure into data loss.
      Require a THIRD indeterminate outcome the caller treats as "do NOT act", distinct from a
      confirmed absence.
    - **(c) `ctx.Err() != nil` used to mean "cancelled", burying `DeadlineExceeded`.** `ctx.Err()` is
      three-valued; a guard whose comment says "cancelled" or "shutdown" also captures genuine
      timeouts. Flag wherever it picks a log LEVEL, a retry decision, or any verdict where a timeout
      deserves different handling. Require `errors.Is(ctx.Err(), context.Canceled)` when only
      cancellation is meant, and grep UPWARD for `context.WithTimeout` on the path supplying the
      context.
    - **(d) Shell: empty captured output treated as a verdict.** `$( )` strips trailing newlines, so
      newline-only output is indistinguishable from silence; and the substitution's exit status
      belongs to the LAST command inside it, so a FAILING probe reads as empty-and-successful.
      Enumerate what non-zero MEANS for that exact command before adding or removing `|| true`:
      `docker ps` exits non-zero only when it could not answer (so `|| true` is fail-open), while
      `systemctl is-active` exits non-zero to ANSWER "inactive" (so its `|| true` is load-bearing).

    Coverage cannot see this gap: a test for one outcome executes the branch and reports it fully
    covered while never distinguishing the two. Demand a test per outcome. Severity High when the
    buried outcome is the one the code exists to report, or when the negative branch authorises a
    destructive action. Carve-out: both outcomes genuinely warrant identical treatment AND a comment
    says so. Read the detail sections for the four dialects.
23. **Filesystem walk opens a non-regular file; root-mount prefix containment**: (a) a
    name-matched open inside `WalkDir`/`ReadDir` must require `d.Type().IsRegular()` first (a
    FIFO/socket/device blocks `os.Open` indefinitely; a symlink escapes the tree; gating only on
    `ModeSymlink` is insufficient); (b) `strings.HasPrefix(path, prefix+sep)` breaks when `prefix` IS
    the root (`prefix+sep` becomes `//`). Read the detail section "Filesystem Walk Non-Regular Files;
    Root-Mount Prefix Containment (item 23)".
24. **Secret written to subprocess stdin without required framing**: a LINE-reading
    consumer (`sudo -S`, askpass helpers, `gpg --passphrase-fd`, `git credential`, any
    `ReadString('\n')`) needs the value newline-terminated; raw bytes hang the read and the feature
    dies silently. Zero any throwaway newline-terminated copy. Carve-out: consumers reading to EOF.
    Read the detail section "Secret Written to Subprocess Stdin Without Required Framing (item 24)".
25. **Destructive bulk operation guarded by a presence check a DETACHED resource satisfies**: a bulk clear/delete gated on a proxy precondition (`os.Stat(dir)` ok, `IsDir()`)
    fail-opens when a volume is unmounted. Require (a) positive-attachment evidence before clearing
    and (b) a fail-SAFE batch heuristic: an ENTIRE batch resolving "missing" means detachment, ABORT.
    Read the detail section "Destructive Bulk Operation Guarded by a Presence Check (item 25)".
26. **Async-produced-artifact readiness keyed on START time instead of COMPLETION time**: reap/expiry/wait windows for artifacts written asynchronously (clips,
    spectrograms, exports) must key on `EndTime`/completion, with producer and consumer using the
    SAME basis. Orphan detection must also stat the in-progress temp path. Read the detail section
    "Async Artifact Readiness Keyed on Start Time (item 26)".
27. **Nullable DB column scanned into a NON-pointer value**: scanning a nullable column
    into `time.Time`, `int64` or `string` crashes on the first NULL row and aborts an entire batch
    loop. Verify nullability from the model (pointer field? `not null` tag? legacy rows?); require
    `*T`/`sql.NullX` with explicit nil-to-zero mapping. Highest severity when it feeds a batch loop.
    Read the detail section "Nullable DB Column Scanned into a Non-Pointer Value (item 27)".
28. *(retired, merged into item 22b)*
29. **Lexical path validation trusted as containment while the real op follows symlinks**:
    `filepath.Clean` + `..` rejection or `filepath.IsLocal` do NOT contain a subsequent
    symlink-following `os` call rooted at a base dir; an in-tree symlink escapes. This repo's
    standard is `os.Root` (`os.OpenRoot(baseDir)` + `root.Stat`/`root.Open`). Never accept a lexical
    check as proof of containment. Carve-out: URL/`path`-built values, or already `os.Root`-sandboxed
    resolution. Read the detail section "Lexical Path Validation vs Symlink-Following Operations
    (item 29)".
30. **OR-predicate with an override clause verified only clause-by-clause**: when a new
    boolean predicate ORs several signals and one is an OVERRIDE that must DOMINATE, it is wrong when
    the override sits AFTER a positive clause or is tested only in isolation. Enumerate the
    CROSS-PRODUCT: for each positive clause, construct the input where it is true AND the override
    holds, and assert the override wins. Require (a) the override evaluated FIRST via early return
    and (b) a test per combination. Also covers URL-scheme classification: `url.Parse` treats
    `scheme:host` as scheme-with-no-authority, so an "is this https" check must also require
    `u.Host != ""`. Read the detail section "OR-Predicate Exception Cross-Product (item 30)".
31. **A guard added at ONE call site while its siblings consuming the same SOURCE stay open**: when the diff adds a sanitizer, redactor, escaper,
    validator or bound, the unit of work is the SOURCE value, not the site where the defect was
    demonstrated. Grep every consumer and enumerate the paths it can reach; either route them all
    through one helper or state per path why it is safe. Ask explicitly "is there a SUCCESS path
    reaching this same sink?" The tell is asymmetry: one path has a test, its twin does not. Build
    the table before reporting, one row per function handling the input class, no blank cell left
    silent. Severity inherits the guard's own. Read the detail section "Guard Added at One Site,
    Siblings Left Open (item 31)".
32. **Sanitizer composed AFTER a transform that can damage the token it matches**:
    `scrub(truncate(x))` reads fine and is backwards. Redaction is pattern-matching, so it needs the
    WHOLE token; truncate/split/chunk/encode/normalize/case-fold must run AFTER it. Flag
    `sanitize(transform(x))` on sight; require the boundary test to SWEEP the offset so a case lands
    mid-token. If both orderings exist in one package, that is itself the finding. Read the detail
    section "Sanitize-Then-Transform Ordering (item 32)".
33. **A remote-supplied value chooses a request DESTINATION and only its scheme is validated**: https says how bytes travel, never who receives them. When a discovery response,
    callback URL, redirect target or tenant base URL decides where a CREDENTIALED request goes,
    require an ALLOWLIST; pin to the domain already trusted for the bootstrap step and DERIVE it from
    that endpoint so the two cannot drift; match on a label boundary so `trusted.example.evil.com`
    fails. Weight higher when the bootstrap call is UNAUTHENTICATED and when credentials ride in
    CUSTOM headers, which Go does not strip cross-origin. Severity High. Read the detail section
    "Remote-Chosen Destination for a Credentialed Request (item 33)".
34. *(retired, merged into item 22d)*
35. **A recovery/undo flag armed only AFTER verification of the action it must undo**:
    when a flag's consumer is a rollback/cleanup path, arming it only once the action is CONFIRMED
    strands recovery when the verification round trip fails. Arm at the ATTEMPT; disarm only on
    positive confirmation the action did NOT happen. Telemetry records of the same event are the
    inverse and are set on confirmation, so one action can need two flags with two arm points.
    Severity High when recovery guards user-visible service state. Carve-out: recovery that is not
    no-op-safe (then it needs a third, indeterminate state). Read the detail section "Recovery Flag
    Armed After Verification (item 35)".
36. *(retired, merged into item 22c)*
37. **Output accumulated from untrusted input in an unbounded loop**: a
    decode/decompress/parse loop reading until EOF and appending each unit into one buffer with no
    ceiling on the TOTAL is a resource-exhaustion surface whenever the format's expansion ratio is
    unbounded. **The trap is the near-miss:** reviewers reliably interrogate whether a DECLARED size
    is trusted and treat capping that reservation as having addressed exhaustion. It has not. Ask
    both questions separately, in these words: "what bounds the total this loop can produce?" If the
    answer is only "the input is bounded", compute the per-unit expansion ratio and multiply. Require
    an exported limit, a streaming API, or an explicit documented decision. Severity High when the
    decoder is exported. Read the detail section "Unbounded Accumulation from Expandable Untrusted
    Input (item 37)".
38. **A contract over a DISPATCHING function verified only on the branch the diff added**:
    when a diff adds or edits a doc comment asserting a property (freshly allocated, non-nil, sorted,
    bounded, immutable, safe to retain) on a function that dispatches to several delegates, the claim
    covers EVERY delegate, including pre-existing ones the diff never touched. Weight the
    empty/zero-length/single-element EARLY RETURNS highest: they read as obviously fine and are
    exactly the paths that skip the allocation or normalization the contract promises. Either fix the
    violating delegate or narrow the wording. Severity Medium (High when the property is memory
    safety and the caller frees the buffer). Carve-out: a delegate the contract explicitly excludes.
39. **An exported doc comment states a guarantee no line enforces**: a doc
    comment containing an absolute or qualifying word (never, always, all, only, every, valid,
    usable, safe, guaranteed, sanitized, dropped, rejected) where no line in the body makes it true.
    Checking that comment and code do not CONTRADICT passes this; the comment is directionally right.
    The check that catches it is the inverse reading: take the guarantee word alone and name the line
    number enforcing it. Say which of the two it is: a missing guard, or an overstated comment.
    Highest priority when the guarantee is security relevant or the function selects among candidates
    for the caller. Corollary: when function A promises output B can consume, the two preconditions
    must be ONE shared predicate, not two prose descriptions that drift. Carve-out: enforced by the
    type system, or the word is plainly descriptive. Read the detail section "Doc-Comment Guarantees,
    Sibling Asymmetry, and Remote Numbers".
40. **A remote integer scaled into a duration, size or index without a bound**: a numeric value parsed from remote input (header, SDP attribute, query parameter,
    protocol field) multiplied or converted into a `time.Duration`, buffer size, capacity, index or
    count with no range check. Reviewing the parse AS A PARSE passes it: it is total, never panics,
    defaults correctly. The unasked question is what the CONSUMER does with the value. Trace it to
    its consumer, name that consumer, and state the accepted range and where it is enforced.
    `time.Duration` is int64 nanoseconds, so any seconds value above ~9.2e9 overflows silently; bound
    at `math.MaxInt64 / int64(time.Second)` before multiplying and reject non-positive unless zero is
    meaningful. Treat `time.NewTicker`/`NewTimer` as panic sites fed by whatever computed their
    interval. Carve-out: the parser's grammar already clamps it. Read the detail section
    "Doc-Comment Guarantees, Sibling Asymmetry, and Remote Numbers".
41. **Shell snippet meant to be pasted: control-flow validity and guard-path coverage**: a documented recipe opened `JAR=$(mktemp) || return`. Outside a function
    `return` errors, so the guard that exists to fail cleanly is itself what fails. Three gate
    rounds ran the block verbatim and missed it: `mktemp` never fails on a working machine, so that
    branch was never taken. Read shell control flow STATICALLY, not by running it.
    - `return` outside a function errors; a top-level `exit` in a pasted block closes the user's
      terminal; `break`/`continue` outside a loop errors; a top-level `set -e` persists for the
      rest of an interactive session.
    - For a paste-target snippet the safe shape is a subshell (`( set -e; ...; exit 1 )`), with
      cleanup on `trap ... EXIT` so it runs on every branch rather than only the success one.
      Verify with `bash -i`, not only `bash script.sh`; the two differ exactly here.
    - Generally: executing an example covers only the branch the environment took. Enumerate every
      guard and early-exit, and state how each was checked. "I ran it and it worked" is not
      coverage of a guard clause. Beware the obvious fix: `exit 1` at top level is a harsher
      failure than the error it replaces.
    - **Every variable interpolated into text that will later be EXECUTED needs its character
      classes named.** For a command a program PRINTS for the user to paste (or a generated script,
      SQL string, or URL), say for each interpolated value whether it can hold a space, quote,
      newline, glob metacharacter or `$`, and what the emitted text does then. A path from `${HOME}`
      or user input can hold a space; a value the program generated itself (base64url, a UUID)
      usually cannot, and saying WHICH case applies is the check. A prior run hardened this
      exact printed line for quoting, then a later edit interpolated a `${HOME}`-derived path into
      it unquoted; Sentry caught it. Corollary for re-running an existing harness: ask what the
      change ADDED to the thing under test and whether any fixture varies it. That harness pasted
      the command into bash and dash and passed, because every fixture path was space-free.

---

## Detail Sections

> Part 1 of 2. After this file, ALSO read `patterns-agent2-part2.md` (additional named correctness patterns). Both files together are the Agent 2 reference.

## Potential Panics (Go)

```go
// BAD: Panic if user is nil
func GetName(user *User) string {
    return user.Name
}

// GOOD: Handle nil case
func GetName(user *User) string {
    if user == nil {
        return ""
    }
    return user.Name
}

// BAD: Panic on failed type assertion
val := m["key"].(string)

// GOOD: Check ok
val, ok := m["key"].(string)
if !ok {
    return errors.New("invalid type")
}
```

## Nil Guards on Stored Function Fields

Structs that accept function-typed fields (closures, callbacks, check functions) via constructors must nil-check them before calling. Current callers may always provide non-nil, but future callers, test code, or partial initialization paths may not.

```go
// BAD: Panics if checkFn was never set
type HealthCheck struct {
    name    string
    checkFn func() (bool, string)
}

func (h *HealthCheck) Run() HealthResult {
    ok, msg := h.checkFn()  // Panic if checkFn is nil
    return HealthResult{Name: h.name, Healthy: ok, Message: msg}
}

// GOOD: Nil guard before calling stored function
func (h *HealthCheck) Run() HealthResult {
    if h.checkFn == nil {
        return HealthResult{Name: h.name, Healthy: false, Message: "check function not configured"}
    }
    ok, msg := h.checkFn()
    return HealthResult{Name: h.name, Healthy: ok, Message: msg}
}
```

```go
// BAD: Multiple stored functions, any could be nil
type Monitor struct {
    collectFn  func() []Metric
    reportFn   func([]Metric) error
    cleanupFn  func()
}

func (m *Monitor) Execute() error {
    metrics := m.collectFn()     // Panic
    err := m.reportFn(metrics)   // Panic
    m.cleanupFn()                // Panic
    return err
}

// GOOD: Guard each function call
func (m *Monitor) Execute() error {
    if m.collectFn == nil {
        return nil
    }
    metrics := m.collectFn()
    if m.reportFn != nil {
        if err := m.reportFn(metrics); err != nil {
            return err
        }
    }
    if m.cleanupFn != nil {
        m.cleanupFn()
    }
    return nil
}
```

**When to flag:** Any struct that stores `func(...)` fields and calls them in methods without nil checks. Especially important for exported types where callers outside the package control construction.

**When NOT to flag:** Function fields set in the same unexported constructor that always provides non-nil, with no other construction path. But still prefer the guard for defense in depth.

**Search patterns:**
```bash
# Find structs with function-typed fields
grep -rn 'func(' --include="*.go" | grep -v '_test.go' | grep '^\s\+\w\+\s\+func('

# Find method calls on struct fields that look like functions
grep -rn '\.\(checkFn\|handler\|callback\|onEvent\|reportFn\|collectFn\)(' --include="*.go"
```

## Constructor Input Validation

Constructors that accept size, capacity, or count parameters must validate the input. Zero or negative values can cause division-by-zero panics, infinite loops, or silent misbehavior.

```go
// BAD: Division by zero when maxSize is 0
type RingBuffer struct {
    data    []Entry
    maxSize int
    pos     int
}

func NewRingBuffer(maxSize int) *RingBuffer {
    return &RingBuffer{
        data:    make([]Entry, 0, maxSize),
        maxSize: maxSize,
    }
}

func (rb *RingBuffer) Add(e Entry) {
    rb.pos = (rb.pos + 1) % rb.maxSize  // Panic: division by zero
    rb.data[rb.pos] = e
}

// GOOD: Validate and enforce minimum
func NewRingBuffer(maxSize int) *RingBuffer {
    if maxSize <= 0 {
        maxSize = 64
    }
    return &RingBuffer{
        data:    make([]Entry, 0, maxSize),
        maxSize: maxSize,
    }
}
```

```go
// BAD: Negative limit causes unexpected behavior
func (q *Queue) Drain(limit int) []Item {
    var out []Item
    for i := 0; i < limit; i++ {  // Negative limit: loop never runs (silent no-op)
        item, ok := q.Pop()
        if !ok {
            break
        }
        out = append(out, item)
    }
    return out
}

// GOOD: Guard against invalid input
func (q *Queue) Drain(limit int) []Item {
    if limit <= 0 {
        return nil
    }
    // ...
}
```

**Search patterns:**
```bash
# Find constructors with size/capacity parameters
grep -rn 'func New.*\(.*\(size\|capacity\|max\|limit\|count\|bufSize\)' --include="*.go"

# Find modulo operations (potential division by zero)
grep -rn '%\s*[a-z]' --include="*.go" | grep -v '_test.go'
```

## Race Conditions

**Go:**
```go
// BAD: Race condition on counter
var counter int
for i := 0; i < 10; i++ {
    go func() { counter++ }()
}

// GOOD: Use atomic or mutex
var counter atomic.Int64
for i := 0; i < 10; i++ {
    go func() { counter.Add(1) }()
}
```

**TypeScript:**
```typescript
// BAD: Race between check and use
if (await fileExists(path)) {
    await readFile(path); // File might be deleted between check and read
}

// GOOD: Handle error at point of use
try {
    await readFile(path);
} catch (e) {
    if (e.code === 'ENOENT') { /* handle */ }
}
```

## Resource Leaks

**Go:**
```go
// BAD: Leaks file handle on error
func process(path string) error {
    f, err := os.Open(path)
    if err != nil {
        return err
    }
    data, err := io.ReadAll(f)
    if err != nil {
        return err // f never closed
    }
    f.Close()
    return nil
}

// GOOD: defer ensures cleanup
func process(path string) error {
    f, err := os.Open(path)
    if err != nil {
        return err
    }
    defer f.Close()
    // ...
}
```

**TypeScript/Svelte:**
```typescript
// BAD: Interval never cleared
$effect(() => {
    setInterval(() => update(), 1000);
});

// GOOD: Return cleanup function
$effect(() => {
    const id = setInterval(() => update(), 1000);
    return () => clearInterval(id);
});
```

## Security Issues

```go
// BAD: SQL injection
query := "SELECT * FROM users WHERE id = " + userInput
db.Query(query)

// GOOD: Parameterized query
db.Query("SELECT * FROM users WHERE id = ?", userInput)
```

```typescript
// BAD: XSS vulnerability
element.innerHTML = userInput;

// GOOD: Use textContent or sanitize
element.textContent = userInput;
```

```svelte
<!-- BAD: XSS with @html -->
{@html userInput}

<!-- GOOD: Sanitize first or avoid @html -->
{@html DOMPurify.sanitize(userInput)}
```

## Data Corruption

```go
// BAD: Partial update on error
func transfer(from, to *Account, amount int) error {
    from.Balance -= amount
    if err := saveAccount(from); err != nil {
        return err // from updated, to not updated
    }
    to.Balance += amount
    return saveAccount(to)
}

// GOOD: Use transaction
func transfer(tx *sql.Tx, from, to *Account, amount int) error {
    _, err := tx.Exec("UPDATE accounts SET balance = balance - ? WHERE id = ?", amount, from.ID)
    if err != nil {
        return err
    }
    _, err = tx.Exec("UPDATE accounts SET balance = balance + ? WHERE id = ?", amount, to.ID)
    return err
}
```

## Atomic File Writes and Temp-File Collisions

A file written in place is visible to readers (and to a "any nonzero file means done" fast path) while still half-written; if the process is killed mid-write it leaves a corrupt artifact at the final path. And two concurrent writers that share one temp name corrupt each other, then the loser's rename fails and the artifact is lost. The fix is the same shape everywhere: write to a UNIQUE temp on the same filesystem, fsync, then `os.Rename` (atomic) into place. Look for an existing helper before writing a new one: grep for `os.Rename` next to `CreateTemp` or `.Sync()`, and reuse whatever the repo already has. A mature one usually offers three things, and a finding should name whichever is missing: a unique-path builder (`<final>.<pid>.<seq>.temp`, so concurrent writers cannot collide), an atomic finalize (fsync then rename, with a Windows sharing-violation retry), and a finalize variant taking an injected rename function so a sandboxed root (`os.Root`) can be used.

```go
// BAD (i): in-place write of a consumer-visible artifact
out, err := os.Create(finalPath)        // a reader can see a 0-byte / partial file
if err != nil { return err }
defer out.Close()
return writePCM(out, samples)            // crash here leaves a corrupt clip at finalPath

// BAD (ii): fixed temp name, so concurrent exports to the same clip collide
tempPath := opts.OutputPath + ".temp"   // every concurrent writer shares this one path
// ... encode into tempPath ...
return os.Rename(tempPath, opts.OutputPath) // loser gets ENOENT; that clip is lost

// GOOD: unique temp + fsync + atomic rename. Use the project's existing helper
// if it has one; grep for temp-then-rename before writing a second.
tempPath := uniqueTempPath(finalPath)         // "<final>.<pid>.<seq>.temp", unique per call
defer func() { _ = os.Remove(tempPath) }()    // clean up on any early return
f, err := os.Create(tempPath)
if err != nil { return err }
if err := writePCM(f, samples); err != nil { _ = f.Close(); return err }
if err := f.Sync(); err != nil { _ = f.Close(); return err } // durable before publish
if err := f.Close(); err != nil { return err }
return finalize(tempPath, finalPath)          // fsync + rename; no partial file is ever visible
```

**When to flag:** `os.Create`/`os.WriteFile`/encoder `-o finalPath` that writes a consumer-visible artifact (audio, image/PNG, JSON/YAML/CSV export, cache entry) directly to its serving path; a temp path built by string-concatenating a fixed suffix (`+ ".temp"`, `+ ".tmp"`) onto an output path used from concurrent code; a temp name derived from a non-unique value (species name, second-resolution timestamp) that can collide; and a write+rename that skips `f.Sync()` for an artifact that must survive a crash. **Integration link (Agent 5):** when a change alters the temp-name FORMAT, grep for the scanner that detects in-progress writes (e.g. an `isBeingEncoded`/`findEncodingTempPath` that stats `<clip>.temp`) and update it, or it silently stops detecting and disables 503/retry behavior (this exact secondary bug shipped in a prior run).

**When NOT to flag:** writers already using `os.CreateTemp(dir, "prefix-*")` (kernel-unique) then rename; writers already going through an existing temp-then-rename helper in the repo (grep for `os.Rename` next to `CreateTemp` or `.Sync()` to find it); append-only logs; and genuinely private single-writer scratch files that no other reader or process observes.

```bash
# Direct in-place writes (then filter by artifact type by hand)
grep -rn 'os\.WriteFile\|os\.Create(' internal --include="*.go" | grep -v _test.go | grep -v 'os\.CreateTemp'
# Fixed/shared temp names (collision risk under concurrency)
grep -rnE '\+ *"\.(temp|tmp)"|"\.tmp"' internal --include="*.go" | grep -v _test.go | grep -v CreateTemp
```

## Non-Deterministic Ordering

Ordering rows or elements by a NON-unique key with no tiebreaker yields an arbitrary, run-to-run order. The consequences scale with how the result is consumed: with `LIMIT`/`OFFSET` pagination it silently skips or duplicates rows across pages (real data loss for the user, not just cosmetic); "give me the latest one" returns an arbitrary winner; and any test asserting a fixed order flakes. Coarse monotonic clocks (Windows ~15ms) make "equal timestamp" common in practice, so this fires far more often than it looks. A prior run fixed exactly this in the notification store; another added a monotonic `seq` to break ties in LRU eviction.

```go
// BAD: ORDER BY a non-unique timestamp, then paginate -> rows skip/duplicate across pages
query.Order("detected_at DESC").Limit(limit).Offset(offset).Find(&dets)

// GOOD: append a unique tiebreaker so the total order is stable
query.Order("detected_at DESC, id DESC").Limit(limit).Offset(offset).Find(&dets)

// BAD: GROUP BY + ORDER BY a non-unique aggregate -> equal counts in arbitrary order
query.Group("label_id").Order("count DESC").Scan(&rows)
// GOOD:
query.Group("label_id").Order("count DESC, label_id ASC").Scan(&rows)

// BAD: Go comparator returns 0 for distinct elements (timestamp-only)
sort.Slice(items, func(i, j int) bool { return items[i].Timestamp.After(items[j].Timestamp) })
// GOOD: chain a unique fallback with cmp.Or
slices.SortFunc(items, func(a, b *Item) int {
    return cmp.Or(
        b.Timestamp.Compare(a.Timestamp), // newest first
        cmp.Compare(b.seq, a.seq),        // later-created first on a tie
        cmp.Compare(a.ID, b.ID),          // stable fallback for seq-0 literals
    )
})

// BAD: pick "oldest" by timestamp alone -> arbitrary victim when timestamps tie
if e.lastUsed.Before(oldest) { victim = e }
// GOOD: add a monotonic seq tiebreaker
if e.lastUsed.Before(oldest) || (e.lastUsed.Equal(oldest) && e.seq < oldestSeq) { victim = e }
```

**When to flag:** `.Order(...)`/`ORDER BY` on a timestamp/date/count/confidence/name column with no unique secondary key, ESPECIALLY with `Limit`/`Offset` or a cursor; `GROUP BY ... ORDER BY <aggregate>` with no group-key tiebreaker; `sort.Slice`/`sort.Sort`/`slices.SortFunc` whose comparator can return 0 (or `less` is false both ways) for distinct elements; selecting min/max/oldest/newest or evicting LRU by a non-unique key; and ranging a map to build output that is then treated as ordered without a final stable sort.

**When NOT to flag:** the sort key is already unique (a primary key, a `WHERE id > ? ORDER BY id` cursor); `sort.SliceStable`/`SliceStable` over an input whose pre-existing order is itself meaningful and stable; or the result feeds something order-insensitive (a set, a sum) and no test asserts order.

```bash
# ORDER BY / GORM .Order on time-ish or aggregate columns; eyeball for a missing ", id"/pk tiebreaker
grep -rnE '\.Order\(|ORDER BY' $(jq -r '.routing.db[]' /tmp/gate-scope.json 2>/dev/null || echo .) --include="*.go" | grep -iE 'detected_at|created_at|\bdate\b|\btime\b|count|confidence|name'
# Go sorts to audit for a 0-return comparator
grep -rnE 'sort\.Slice\(|sort\.Sort\(|slices\.SortFunc\(' internal --include="*.go"
```

## Protocol Violations

```go
// BAD: Returns 200 with error body
func handler(w http.ResponseWriter, r *http.Request) {
    data, err := fetch()
    if err != nil {
        json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
        return
    }
    json.NewEncoder(w).Encode(data)
}

// GOOD: Set proper status code
func handler(w http.ResponseWriter, r *http.Request) {
    data, err := fetch()
    if err != nil {
        w.WriteHeader(http.StatusInternalServerError)
        json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
        return
    }
    w.Header().Set("Content-Type", "application/json")
    json.NewEncoder(w).Encode(data)
}
```

## Shutdown Race Conditions

```go
// BAD: New clients can register between CloseAll and server.Shutdown
func (m *Manager) CloseAllClients() {
    m.mu.Lock()
    for _, c := range m.clients {
        close(c.Channel)
    }
    m.mu.Unlock()
}

// GOOD: Set shutdown flag before draining, reject late arrivals
func (m *Manager) CloseAllClients() {
    m.shuttingDown.Store(true)  // Block new registrations first
    m.mu.Lock()
    for _, c := range m.clients {
        if c.Channel != nil {  // Guard against nil channels
            close(c.Channel)
        }
    }
    m.mu.Unlock()
}

func (m *Manager) AddClient(c *Client) bool {
    if m.shuttingDown.Load() {
        return false  // Reject during shutdown
    }
    m.mu.Lock()
    defer m.mu.Unlock()
    if m.shuttingDown.Load() {  // Double-check after lock
        return false
    }
    m.clients = append(m.clients, c)
    return true
}
```

**Expected shutdown errors - suppress, don't log as real errors:**
```go
// BAD: Expected shutdown error logged as real error
if err := srv.ListenAndServe(); err != nil {
    log.Errorf("Server error: %v", err)  // Noisy on clean shutdown
}

// GOOD: Suppress expected shutdown errors
if err := srv.ListenAndServe(); err != nil &&
    !errors.Is(err, http.ErrServerClosed) &&
    !errors.Is(err, net.ErrClosed) {
    log.Errorf("Server error: %v", err)
}
```

**Review action:** For shutdown/cleanup code verify: (1) new work rejected before existing drained, (2) nil guards for channels/connections, (3) expected shutdown errors suppressed, (4) no double-close.

## Missing Context Propagation in Goroutines

```go
// BAD: Fire-and-forget goroutine with no context or panic recovery
go func() {
    resp, err := http.Get(url)  // No context, no timeout
    // ... process
}()

// GOOD: Context propagation + panic recovery
go func() {
    defer func() {
        if r := recover(); r != nil {
            log.Errorf("panic in download: %v", r)
        }
    }()
    req, _ := http.NewRequestWithContext(ctx, "GET", url, nil)
    resp, err := http.DefaultClient.Do(req)
    // ... process
}()
```

```go
// BAD: Semaphore blocks forever if context is cancelled
sem <- struct{}{}  // Blocks even after caller disconnected

// GOOD: Respect context cancellation
select {
case sem <- struct{}{}:
    // acquired
case <-ctx.Done():
    return ctx.Err()
}
```

## Sensitive Data in Telemetry

```go
// BAD: Concatenated string won't match partial error substrings
func reportFailure(err error, dbPath string) {
    scrubbed := strings.ReplaceAll(err.Error(), dbPath, "[REDACTED]")
    // dbPath = "host:3306/mydb" but error says "host:3306" - no match!
    sentry.CaptureMessage(scrubbed)
}

// GOOD: Accept variadic paths, scrub each component individually
func reportFailure(err error, paths ...string) {
    msg := err.Error()
    for _, path := range paths {
        if path != "" {
            msg = strings.ReplaceAll(msg, path, "[REDACTED]")
        }
    }
    sentry.CaptureMessage(msg)
}

// GOOD: Pass host, database, and username separately
reportFailure(err, config.Host, config.Database, config.Username)
```

**Review action:** For every telemetry/Sentry call, trace backward from the error to its source. If the error could contain connection details, file paths, or credentials, verify scrubbing covers all components individually. Check ALL callsites for the same reporting function.

## Critical TODOs

Flag all TODO comments that skip essential implementation in security-sensitive code:

```go
// CRITICAL: Auth TODO makes entire endpoint insecure
func (h *Handler) AdminEndpoint(w http.ResponseWriter, r *http.Request) {
    // TODO: verify admin token
    // TODO: check user permissions
    h.deleteAllUsers(r.Context())  // Proceeds without any auth!
}

// CRITICAL: Validation TODO allows injection
func (h *Handler) Search(query string) ([]Result, error) {
    // TODO: sanitize query input
    return h.db.Query("SELECT * FROM items WHERE name LIKE '%" + query + "%'")
}
```

```go
// CRITICAL: Transaction TODO risks data corruption
func (s *Service) TransferFunds(from, to string, amount int) error {
    // TODO: wrap in transaction
    s.db.Exec("UPDATE accounts SET balance = balance - ? WHERE id = ?", amount, from)
    s.db.Exec("UPDATE accounts SET balance = balance + ? WHERE id = ?", amount, to)
    return nil  // Partial update on failure!
}
```

**Search patterns:**
```bash
grep -rn "TODO\|FIXME\|HACK\|XXX" --include="*.go" --include="*.ts" --include="*.svelte"
```

Evaluate each: Critical (security/auth/crypto/data) must be implemented or feature removed. High (error handling/validation) should block merge. Low (optimization/refactoring) acceptable with tracking ticket.

## Shallow Copy of Reference Types in Concurrent Collections

When storing structs that contain maps or slices into concurrent-safe collections, a shallow copy leaves reference types shared between caller and buffer. This creates a data race: the caller can mutate the map/slice after Add() returns, corrupting the stored entry.

```go
// BAD: Fields map shared between caller and buffer
type LogEntry struct {
    Message string
    Fields  map[string]string
}

type ErrorRingBuffer struct {
    mu      sync.Mutex
    entries []LogEntry
}

func (rb *ErrorRingBuffer) Add(entry LogEntry) {
    rb.mu.Lock()
    defer rb.mu.Unlock()
    rb.entries = append(rb.entries, entry)  // Shallow copy: Fields map is shared
}

// Caller can still mutate entry.Fields after Add returns, corrupting the buffer

// GOOD: Deep copy reference-typed fields on store
func (rb *ErrorRingBuffer) Add(entry LogEntry) {
    rb.mu.Lock()
    defer rb.mu.Unlock()
    stored := LogEntry{
        Message: entry.Message,
        Fields:  maps.Clone(entry.Fields),
    }
    rb.entries = append(rb.entries, stored)
}
```

```go
// BAD: Returning stored struct exposes internal map to caller mutation
func (rb *ErrorRingBuffer) Recent(n int) []LogEntry {
    rb.mu.Lock()
    defer rb.mu.Unlock()
    return rb.entries[len(rb.entries)-n:]  // Caller gets direct reference
}

// GOOD: Clone on read too
func (rb *ErrorRingBuffer) Recent(n int) []LogEntry {
    rb.mu.Lock()
    defer rb.mu.Unlock()
    start := len(rb.entries) - n
    if start < 0 {
        start = 0
    }
    out := make([]LogEntry, len(rb.entries)-start)
    for i, e := range rb.entries[start:] {
        out[i] = LogEntry{
            Message: e.Message,
            Fields:  maps.Clone(e.Fields),
        }
    }
    return out
}
```

**When to flag:** Any Add/Put/Store method on a mutex-protected or channel-based collection where the stored type contains map or slice fields. Also flag accessor methods (Get/Recent/All) that return stored structs with reference fields without cloning.

**Search patterns:**
```bash
# Find structs with map fields stored in concurrent collections
grep -rn 'map\[' --include="*.go" | grep -v '_test.go' | grep 'struct'

# Find Add/Store methods on mutex-protected types
grep -rn 'func.*Add\|func.*Store\|func.*Put' --include="*.go" | grep -v '_test.go'

# Find types with both mutex and slice/map fields
grep -rn 'sync.Mutex\|sync.RWMutex' -l --include="*.go" | xargs grep -l 'map\[\|^\s*\w\+\s\+\[\]'
```

## Context Lifecycle Through Embedded Structs

Context fields on embedded structs may be modified by methods on either the parent or the embedded struct. A goroutine capturing a context set by the parent can be silently killed when an embedded struct's lifecycle method cancels and replaces that context.

```go
// BAD: Open() initializes monitoringCtx, then goroutine captures it.
// But StartMonitoring() (on embedded DataStore) cancels and replaces monitoringCtx.
// The goroutine's context is cancelled shortly after Open() returns.

type DataStore struct {
    monitoringCtx    context.Context
    monitoringCancel context.CancelFunc
}

func (ds *DataStore) StartMonitoring() {
    if ds.monitoringCancel != nil {
        ds.monitoringCancel()  // Cancels the context from Open()!
    }
    ds.monitoringCtx, ds.monitoringCancel = context.WithCancel(context.Background())
    // ...
}

type SQLiteStore struct {
    DataStore  // Embedded struct
}

func (s *SQLiteStore) Open() error {
    // Gate suggested: initialize context before integrity check
    s.monitoringCtx, s.monitoringCancel = context.WithCancel(context.Background())

    if err := s.performStartupIntegrityCheck(); err != nil {
        // Goroutine captures s.monitoringCtx for deferred notification
        go s.notifyCorruptionDeferred(s.monitoringCtx, err)
    }

    return nil
    // After Open() returns, caller calls s.StartMonitoring()
    // which cancels s.monitoringCtx, killing the goroutine above
}

// GOOD: Use a dedicated context for the goroutine, independent of struct state
func (s *SQLiteStore) Open() error {
    if err := s.performStartupIntegrityCheck(); err != nil {
        // Own context with timeout, not shared struct field
        notifyCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
        go func() {
            defer cancel()
            s.notifyCorruptionDeferred(notifyCtx, err)
        }()
    }
    return nil
}
```

**When to flag:** Any code that:
1. Sets a context field on a struct, then captures that field in a goroutine
2. Uses a context field from an embedded struct without checking who else writes it
3. Embeds a struct with lifecycle methods that cancel/replace context fields

**Review action:** When code reads or writes a `context.Context` field on a struct:
1. `grep -rn 'fieldName\s*=' pkg/` to find ALL assignments
2. Check if any embedded struct method modifies the same field
3. Check if any goroutine captures the field (will it survive lifecycle transitions?)

**Search patterns:**
```bash
# Find all context field assignments in a package
grep -rn 'monitoringCtx\s*=' .
grep -rn 'Ctx\s*=\|ctx\s*=' --include="*.go" | grep -v '_test.go' | grep 'context\.'

# Find embedded structs
grep -rn 'type.*struct {' -A5 --include="*.go" | grep '^\s\+\w\+\s*$\|^\s\+\*\?\w\+\s*$'

# Find lifecycle methods on embedded types
grep -rn 'func.*Start\|func.*Stop\|func.*Close\|func.*Open\|func.*Init\|func.*Monitor' --include="*.go"
```

## Fix-Introduces-Bug Pattern

When a gate agent suggests a fix that touches shared state (contexts, mutexes, atomics, channels), the fix itself may introduce a new bug through interactions with code the agent didn't examine. The fix is superficially correct in isolation but wrong in the context of the full system.

```go
// SCENARIO: Gate finds that a goroutine uses an uninitialized context.
// Gate suggests: "Initialize the context before launching the goroutine."
//
// The fix looks correct in sqlite_integrity.go:
//   s.monitoringCtx, s.monitoringCancel = context.WithCancel(context.Background())
//   go s.notifyCorruptionDeferred(s.monitoringCtx, err)
//
// But in monitoring.go (not reviewed by the agent):
//   func (ds *DataStore) StartMonitoring() {
//       ds.monitoringCancel()  // Cancels the context we just set!
//       ds.monitoringCtx, ds.monitoringCancel = context.WithCancel(...)
//   }
//
// The fix created a race: the goroutine's context is cancelled
// 50ms after Open() returns, when StartMonitoring() is called.
```

**Verification steps after any fix touching shared state:**
1. Identify the shared state the fix touches (context, mutex, channel, atomic, map, global)
2. `grep -rn 'stateName' pkg/` to find ALL readers and writers
3. For each writer: does it conflict with the fix? (cancel, replace, close, reset)
4. For each reader: does it assume a state the fix changes?
5. If the state is on an embedded struct: check the embedded struct's methods too

**When to flag:** Any suggested fix that:
- Initializes or reassigns a struct field that other methods also write
- Adds a goroutine that captures struct state
- Modifies shutdown/cleanup ordering
- Changes when a resource is created or destroyed

**This pattern is a process check, not a code pattern.** It applies during Phase 3 fix verification, not during the initial review.

## Common Bugs

**Go:**
```go
// BAD: Missing return after error
func handler(w http.ResponseWriter, r *http.Request) {
    if !authorized(r) {
        http.Error(w, "unauthorized", http.StatusUnauthorized)
        // Continues execution!
    }
    doSensitiveOperation()
}

// GOOD: Return after error
func handler(w http.ResponseWriter, r *http.Request) {
    if !authorized(r) {
        http.Error(w, "unauthorized", http.StatusUnauthorized)
        return
    }
    doSensitiveOperation()
}
```

**TypeScript:**
```typescript
// BAD: find() can return undefined
const user = users.find(u => u.id === id);
console.log(user.name); // Might throw

// GOOD: Handle undefined
const user = users.find(u => u.id === id);
if (!user) {
    throw new Error('User not found');
}
console.log(user.name);
```

**Svelte 5:**
```svelte
<script>
// BAD: Destructuring breaks reactivity
let { x, y } = position; // x, y won't update

// GOOD: Access through object
let pos = $state({ x: 0, y: 0 });
// Use pos.x and pos.y
</script>
```

## Non-DST-Safe Time Arithmetic

Using `time.Duration` multiplication for calendar-day offsets loses or gains an hour near DST transitions. A "day" is not always 24 hours.

```go
// BAD: Loses an hour on spring-forward, gains on fall-back
cutoff := time.Now().Add(-30 * 24 * time.Hour)

// BAD: Same problem with named constant
const thirtyDays = 30 * 24 * time.Hour
cutoff := time.Now().Add(-thirtyDays)

// GOOD: DST-safe calendar arithmetic
cutoff := time.Now().AddDate(0, 0, -30)

// GOOD: When you genuinely need exactly 24*N hours (rare - e.g., cache TTL)
expiry := time.Now().Add(24 * time.Hour) // 24h TTL is intentionally clock-hours
```

**When to flag:** Any `N * 24 * time.Hour` (or `N * time.Hour * 24`) used to compute a date boundary, retention window, or "days ago" cutoff. These should use `AddDate(0, 0, -N)`.

**When NOT to flag:** Genuine duration-based timeouts (cache TTL, request timeout, heartbeat interval) where you want exactly N hours regardless of calendar.

**Search patterns:**
```bash
# Find day-level duration arithmetic
grep -rn '24 \* time\.Hour\|time\.Hour \* 24' --include="*.go" | grep -v '_test.go'

# Find patterns like N * 24 * time.Hour
grep -rn '[0-9]\+ \* 24 \* time\.Hour' --include="*.go"
```

## Day-Boundary and Timezone Rollover (Midnight)

A recurring bug class in any project that reports per-day figures: code is correct in UTC during the day but wrong at midnight, on a year change, or in a non-UTC timezone. The unifying mistake is mixing two reference frames, computing or storing a value in one timezone (often UTC, or the DB session zone) and comparing or bucketing it in another (the app's configured zone, or local). The fix is to make every day/hour/year boundary use the same configured offset.

### (b) Day boundary computed in UTC instead of the configured/local zone

`Truncate` operates on absolute time, so it snaps to UTC midnight regardless of location.

```go
// BAD: Truncate snaps to UTC midnight. In UTC+11 this is 13:00 local,
// so "+1h still today?" rolls into the next calendar day near the boundary.
start := time.Now().Truncate(24 * time.Hour)
sameDay := start.Add(1*time.Hour).Day() == start.Day() // flips near midnight in eastern zones

// GOOD: build the boundary in the configured location
now := time.Now()
start := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, now.Location())

// GOOD (tests / interior anchor): noon in the test's location never rolls on a +/- few hours nudge
base := time.Date(now.Year(), now.Month(), now.Day(), 12, 0, 0, 0, now.Location())
```

**When to flag:** `Truncate(24 * time.Hour)` used to derive a day boundary; a `.Date()` / `.Day()` / day-string comparison where one operand is in UTC and the other in `Local`/configured zone; "start of day"/"start of year" built with `time.UTC` when the product reasons in local days.

### (c) SQL date/hour/year bucketing in the DB-local zone instead of the configured one

SQLite `'localtime'` and MySQL `FROM_UNIXTIME`/`HOUR`/`YEAR`/`DATE` use the DB session/OS timezone (frequently UTC), which is not the app's configured zone. Near-midnight rows then bucket into the wrong day/hour/year and disagree with the Go-computed `WHERE detected_at BETWEEN ? AND ?` window, which was built in the configured zone.

```sql
-- BAD (SQLite): 'localtime' = OS zone, not the configured app zone
SELECT DATE(datetime(detected_at, 'unixepoch', 'localtime')) AS d FROM detections GROUP BY d;
SELECT CAST(strftime('%H', datetime(detected_at,'unixepoch','localtime')) AS INTEGER) AS h ...;

-- BAD (MySQL): FROM_UNIXTIME / HOUR / YEAR use the session time_zone (often UTC)
SELECT DATE(FROM_UNIXTIME(detected_at)) AS d FROM detections GROUP BY d;

-- GOOD: thread the configured offset (seconds) and bucket with integer arithmetic.
--       off = repository.GetTimezoneOffsetAt(time.Local, ref)  (computed once per request)
-- SQLite:
SELECT date(detected_at + :off, 'unixepoch') AS d ...;
SELECT CAST((detected_at + :off) / 3600 AS INTEGER) % 24 AS h ...;   -- hour bucket
SELECT strftime('%Y', detected_at + :off, 'unixepoch') AS y ...;     -- year bucket
-- MySQL: use integer day count, not time functions, to avoid float edge rounding
SELECT DATE_ADD('1970-01-01', INTERVAL (detected_at + :off) DIV 86400 DAY) AS d ...;
```

**When to flag:** any `'localtime'`, `FROM_UNIXTIME(`, or `DATE(`/`HOUR(`/`YEAR(`/`strftime('%H'|'%Y'`,...)` applied to a stored timestamp column with no offset added; a query that filters by a Go-computed (configured-zone) window but buckets dates/hours with a DB-zone function (internally inconsistent); a new date/hour/year expression added next to an existing one that already threads the offset (sibling inconsistency, fix both). Note: a single offset is a best-effort anchor across a multi-day range that spans a DST transition; anchoring to the query boundary (start/end of the requested range) rather than `time.Now()` keeps historical buckets stable.

```bash
# DB-zone date/time functions on timestamp columns (audit each for a missing offset)
grep -rnE "localtime|FROM_UNIXTIME|strftime\('%[HYmd]|DATE\(|\bHOUR\(|\bYEAR\(" --include="*.go" .
# Find the offset helper to confirm new expressions thread it
grep -rn "GetTimezoneOffsetAt\|zoneOffsetSeconds\|TimezoneOffset" --include="*.go"
```

### (d) Daily reset / "first seen today" / day-keyed cache stale across midnight

```go
// BAD: cache "fresh" purely by duration TTL; its per-day/per-year derived fields
// (DaysThisYear, isNewToday) are stale after the boundary even though TTL hasn't elapsed.
if now.Sub(entry.computedAt) < cacheTTL { return entry.value }

// GOOD: invalidate on a calendar boundary too, in the configured zone
sameDay := entry.computedAt.In(loc).YearDay() == now.In(loc).YearDay() &&
    entry.computedAt.In(loc).Year() == now.In(loc).Year()
if sameDay && now.Sub(entry.computedAt) < cacheTTL { return entry.value }

// BAD: zero/negative epoch silently formats as the Unix epoch date
label := time.Unix(epoch, 0).Format("2006-01-02") // "1970-01-01" for epoch <= 0
// GOOD: guard non-positive epochs (absent/corrupt timestamps) before formatting
```

**When to flag:** a "today"/"this year" counter, streak, or new-species flag whose freshness check is a duration TTL with no day/year-change invalidation; a comparison against the wrong day field (stored UTC day vs. displayed local day); a timestamp formatted/bucketed without guarding `epoch <= 0`. **Hotspots:** `internal/datastore/v2/repository/` (`detection_impl.go`, `insights_impl.go`), `internal/datastore/v2only/datastore.go`, `internal/analysis/species/` (`status.go`, `maintenance.go`).


## Calendar-Time Full Check (item 8)

8. **Calendar-time & day-boundary correctness (midnight rollover)**: bugs that surface at midnight, on a date/year change, or in non-UTC timezones (a recurring class in this project). Read the patterns sections "Non-DST-Safe Time Arithmetic" and "Day-Boundary and Timezone Rollover".
   - **(a) DST-unsafe day arithmetic**: `time.Now().Add(-N * 24 * time.Hour)` loses or gains an hour near DST transitions. Use `time.Now().AddDate(0, 0, -N)` for calendar-day offsets. Flag any `N * 24 * time.Hour` used for a date boundary, retention window, or "days ago" cutoff (a genuine clock-hours TTL is fine).
   - **(b) Day boundary computed in the wrong timezone**: `time.Now().Truncate(24 * time.Hour)` snaps to **UTC** midnight, not local/configured midnight (e.g. 13:00 local in UTC+11), so "start of day" and every `.Date()` / day comparison built on it are off by one near midnight. Compute the boundary in the configured location: `time.Date(y, m, d, 0, 0, 0, 0, loc)`. Flag `Truncate(24*time.Hour)` used as a day boundary, and any day/`.Date()` comparison whose two operands are evaluated in different locations (one UTC, one local). Also: when a function takes BOTH a `time.Time` and a `*time.Location`, verify any calendar-component extraction (`.Date()`, `.Year()`, `.Month()`, `.Day()`, `.YearDay()`, `.Weekday()`) runs on `value.In(loc)`, not the raw value (whose embedded zone may differ from `loc`); flag the mismatch even when every current caller happens to pass an already-in-loc value (latent, reads clean, but breaks for any future caller in a different zone). Carve-out: a value documented/typed as already in `loc`, or a function with no `loc` parameter.
   - **(c) SQL date/hour/year bucketing in the DB-local timezone instead of the configured one**: SQLite `datetime(col,'unixepoch','localtime')` / `DATE(...)` / `strftime('%H'|'%Y', ...)` and MySQL `FROM_UNIXTIME(...)` / `HOUR(...)` / `YEAR(...)` resolve against the DB session/OS zone (often UTC), not the app's configured timezone, so near-midnight rows land in the wrong day/hour/year and disagree with the Go-computed window. Thread the configured UTC offset (via `repository.GetTimezoneOffsetAt`) into integer offset arithmetic: `date(col + off,'unixepoch')`, `CAST((col + off)/3600 AS INTEGER) % 24`, `(col + off) DIV 86400`. Flag `'localtime'`, `FROM_UNIXTIME`, and `DATE(`/`HOUR(`/`YEAR(` on a timestamp column with no offset, and any query where the date *filter* and the date *bucketing* use different timezone references.
   - **(d) Daily-reset / "first seen today" / day-keyed cache that breaks across midnight**: a daily counter, "new species today", streak, or cache that resets or is compared against the wrong day field, or a day/year-keyed cache entry still TTL-valid after midnight whose derived per-day/per-year fields are now stale. Verify the reset/freshness check keys on the calendar day (in the configured zone) and invalidates on a day/year change, not only on a duration TTL. Also guard non-positive epochs (`time.Unix(0,0)` formats as `1970-01-01`).

## OS-Specific Error-String / Behavior Matching (item 19)

19. **OS-specific error-string / behavior matching (portability)**: classifying or branching on an error by matching an OS-specific substring or exit code (`"signal: killed"`, exit 137/143) is unreliable on other platforms (Windows `TerminateProcess` exits 1 with no `signal:` text; a missing binary surfaces before the context is observed). Check the portable signal first (`ctx.Err() != nil` for cancellation/timeout; `errors.Is`/typed errors; a category tag set upstream) before any string/exit-code heuristic. Flag OS-specific path, exec, or error-string assumptions in production code; the test-side equivalents go to Agent 7 item 10.

## Path Matched Against a Separator-Specific Matcher (item 20)

20. **Path matched against a separator-specific regex/string (Windows)**: a filesystem path matched, split, or compared against a regex or string literal that hard-codes `/` (e.g. `regexp.MustCompile("/(?:api|ingress)/")`, `strings.Contains(p, "/foo/")`, `HasPrefix(p, "/x/")`) silently no-ops on Windows, where the path can carry backslashes (anything from `filepath.Join`/`filepath.Clean`/`os.TempDir`/a user-configured path). The contamination check missed a real `\api\` path until the regex was widened to `[/\\]`. Flag a forward-slash-only matcher applied to an OS-native path; require accepting both separators (`[/\\]`) or normalizing first via `filepath.ToSlash`. Carve-out: a value that is a URL/ingress prefix (forward-slash by construction) or already `ToSlash`-normalized / built with `path` (not `filepath`).

## Reject/Validate Path Echoing Its Own Sensitive Input (item 21)

21. **A new reject/validate path echoes its own sensitive INPUT into the message/log/telemetry** (extends item 12): when the diff adds a guard that rejects an input BECAUSE that input is sensitive or credential-bearing (an ingress/proxy path embedding a token like `/api/hassio_ingress/<token>/...`, a URL with userinfo, an auth header), the rejection's own `error` message, `logger.String(...)` fields, and error `Context`/telemetry are a fresh leak surface for exactly that secret. The tell is `errors.Newf("... %s", theRejectedInput)` or `logger.String("path"|"url", theRejectedInput)` in the branch that fired because the input was bad. Require redaction via a shared helper before any sink-bound string, then grep for SIBLING validators of the same input kind (e.g. `ValidateFFmpegPath` + `ValidateSoxPath`, every `Validate*Path`) and confirm they redact too (this leaked at three sites: one logged verbatim, two echoed it into a Sentry `Context` field). Carve-out: a documented non-sensitive input class (a plain relative path, an enum).

## Context Cancellation Folded into a Domain Classification (item 22)

22. **Context cancellation folded into a domain classification (false negative)**: an operation run under a caller/scan/request `context.Context` whose error is mapped to a domain status/reason/enum/bool (`invalid`, `not_found`, `unhealthy`, `false`) without first distinguishing `ctx.Err()`. A deadline/cancel then masquerades as a definitive negative verdict (the escaped case: a cancelled scan made `probeCandidate` mark a valid `birds.db` as `ReasonInvalidSchema`). Flag `if err := op(ctx); err != nil { x.Status = SomeDomainFailure }` in a probe/validator/health-check/classifier that swallows the raw error and returns a category; require a `ctx.Err() != nil` (or `errors.Is(err, context.Canceled/DeadlineExceeded)`) guard FIRST that returns a neutral/unknown result. Carve-out: the function propagates the raw error, or the domain failure is genuinely correct for a cancelled context.

## Filesystem Walk Non-Regular Files; Root-Mount Prefix Containment (item 23)

23. **Filesystem walk opens a non-regular file; root-mount prefix containment**: two filesystem-walk correctness misses. (a) A `filepath.WalkDir`/`ReadDir` traversal that selects a file by name and then opens/reads it (or hands it to a driver that does) MUST restrict to regular files: a FIFO/socket/device named like the target blocks `os.Open` indefinitely, and a symlink can escape the scanned tree. Flag a name-matched open in a walk that gates only on `ModeSymlink` (or not at all); require `d.Type().IsRegular()` before the open. (b) Path containment tested with `strings.HasPrefix(path, prefix+sep)` breaks when `prefix` is the filesystem root, because `prefix+sep` becomes `//` and matches nothing; flag a prefix-containment check with no `prefix == sep` special case. Carve-outs: the walk deliberately handles special files with a non-blocking open; `prefix` is provably never the root.

## Secret Written to Subprocess Stdin Without Required Framing (item 24)

24. **Secret/value written to a subprocess stdin without the framing the reader requires**: code that feeds a value (especially a password) to a subprocess via stdin (`cmd.Stdin = bytes.NewReader(...)`, an `io.Pipe`, `WriteString`) must match the input framing the program expects. A LINE-reading consumer needs the value newline-terminated: `sudo -S` (reads the password as a line), `SSH_ASKPASS`/askpass helpers, `openssl ... -passin stdin`, `gpg --passphrase-fd`, `git credential`, any `bufio`/`ReadString('\n')` reader. The escaped case fed `Password.Bytes()` (no trailing `\n`) to `sudo -S`, so sudo never finished the read, auth failed, and the in-app elevation rung silently fell through, dead on arrival. The transfer was secure but unusable. Flag raw bytes with no `\n` fed to a line-reading consumer; the echo-pipe idiom (`echo "$pw" | sudo -S`) works only because `echo` adds the newline. If a throwaway newline-terminated copy of a secret is built, it too must be zeroed after use. Carve-out: the consumer reads to EOF (not by line), or a documented protocol forbids the trailing newline.

## Destructive Bulk Operation Guarded by a Presence Check (item 25)

25. **Destructive bulk operation guarded by a presence check a DETACHED/empty resource satisfies (fail-open data loss)**: a bulk clear/delete (wiping DB references, removing rows or files) gated on a weak precondition that a *detached* resource still passes will fail-open and destroy everything. The escaped design guarded a `clip_name`-reconciliation crawler with only `os.Stat(baseDir); IsDir()`; an unmounted Docker volume or cleanly-unmounted network share presents as an *empty-but-present* directory, so the guard passed, every per-file stat returned ENOENT, and the crawler was one pass from irreversibly clearing the user's entire clip history. Flag any bulk destructive op whose precondition is a proxy (`dir exists`, `path stat ok`) rather than positive evidence the resource is actually POPULATED/ATTACHED. Require: (a) positive-attachment evidence before clearing (at least one known-present item resolves, or a sentinel), and (b) a fail-SAFE batch heuristic: when an ENTIRE batch of eligible items all resolve as "missing", treat that as detachment and ABORT without clearing (a whole batch missing means the volume dropped, not that every item was individually deleted). The safe failure mode is leaving a stale reference, never mass deletion.

## Async Artifact Readiness Keyed on Start Time (item 26)

26. **Async-produced-artifact readiness/recency keyed on START time instead of COMPLETION time**: a "still being produced / too old to wait for / safe to reap" check on an artifact written asynchronously after an event (audio clip, spectrogram, export, thumbnail) must key on the artifact's expected COMPLETION time, not the event's start. The escaped design compared a 10-minute recency window against the detection's `BeginTime`; an extended capture records for 15+ minutes and only then does FFmpeg write the file, so a crawler running 11 minutes in saw `BeginTime` as "old", found no file, and would clear the reference before the file was ever written (and the serve path would skip its grace-poll for a just-finished long capture). Flag a recency/expiry/reap window measured from a start/created timestamp for an artifact whose write completes later; require keying on `EndTime`/`LastUpdated`/completion, and verify the PRODUCER-side (encode/reap) and CONSUMER-side (serve/wait) checks use the SAME basis. Corollary (temp-file awareness): orphan/cleanup detection that stats only the FINAL artifact path treats an actively-writing file as orphaned; also stat the in-progress temp path (`<name>.temp` / `<name>.<pid>.<seq>.temp`) and treat its presence as not-orphan.

## Nullable DB Column Scanned into a Non-Pointer Value (item 27)

27. **Nullable DB column scanned into a NON-pointer value aborts the whole query/pass**: a GORM / `database/sql` query that `Select`s a column into a struct/anonymous-struct field whose Go type is a non-pointer, non-`sql.Null*` value (`time.Time`, `int64`, `float64`, `string`) crashes the scan when that column is NULL for any row, and in a background/batch loop one NULL row aborts the ENTIRE run. The escaped case scanned `end_time` (nullable, no `not null` tag on the `Note` model) into `struct{ ...; EndTime time.Time }`; a legacy row with NULL end_time would abort the reconcile pass. Do not assume NOT NULL from the query shape: check the model's field type (`*T`?) and GORM tag (`not null`?). Flag a non-pointer / non-`sql.Null*` scan target for a column that is nullable (pointer field on the model, no `not null` tag, or a legacy column added before a later NOT NULL); require `*T` or `sql.NullX` and an explicit nil-to-zero mapping. Highest severity when the query feeds a loop/batch that aborts on the first error. Carve-out: the column is provably NOT NULL (tag or a NOT NULL migration) for every row the query can see.

## Predicate Folding Its Lookup Error into the Negative Branch (item 28)

28. **A predicate feeding a destructive action folds its own lookup ERROR into the negative branch** (sibling of item 22): a boolean helper that gates a destructive/irreversible op (clear, delete, reap, invalidate, evict) which collapses an I/O / permission / lookup FAILURE into the `false` / "absent" result, so an ambiguous failure reads as a definitive negative that AUTHORIZES the destruction. The escaped case: `hasFreshEncodingTemp` returned a plain `bool`, folding `os.ReadDir` / `entry.Info()` errors into "no temp found", so a transient permission/IO error on one clip directory made the reconcile crawler treat present clips as orphans and clear their DB refs. The tell is a helper returning `bool` (not `(bool, error)` or a tri-state) whose error path silently returns the value that lets the caller proceed to delete/clear. Flag it; require a THIRD outcome (indeterminate/unknown) that the caller treats as "do NOT act", distinct from "definitively absent" (`fs.ErrNotExist`, a confirmed empty result). Carve-out: the predicate does not gate a destructive action, or its failure genuinely cannot occur.

## Lexical Path Validation vs Symlink-Following Operations (item 29)

29. **Lexical path validation trusted as containment while the real op follows symlinks**: code that validates a path only LEXICALLY (`filepath.Clean` + `..`/absolute rejection, or `filepath.IsLocal`) and then performs the actual filesystem operation with a symlink-following `os` call (`os.Stat` / `os.Open` / `os.ReadDir` / `filepath.Join`-then-open) rooted at a base dir does NOT stay inside that dir: an in-tree symlink (or a stored path resolved through one) escapes it. Lexical containment != filesystem containment. The escaped crawler rejected `..`/abs lexically (a reviewer even concluded "no escape from baseDir") but resolved via `os.Stat(filepath.Join(baseDir, rel))`. This repo's standard is `os.Root` (`os.OpenRoot(baseDir)`, then `root.Stat` / `root.Open`), which the fix used. Flag a lexical-only path check whose subsequent op is a symlink-following `os` call anchored at a base dir; require `os.Root`-sandboxed resolution (or `Lstat`-based symlink rejection). Do not accept a lexical `..`/`IsLocal` check as proof a path stays within its root. Carve-out: the value is a URL/path built with `path` (not `filepath`), or resolution is already `os.Root`/SecureFS-sandboxed.

## Doc-Comment Guarantees, Sibling Asymmetry, and Remote Numbers

30. **An exported doc comment states a guarantee no line enforces**: a doc comment containing an absolute or qualifying word (never, always, all, only, every, valid, usable, safe, guaranteed, sanitized, dropped, rejected) where no line in the body makes it true. Checking that comment and code do not CONTRADICT each other passes this; the comment is directionally right and the code implements most of it. The check that catches it is the inverse reading: take the guarantee word alone and name the line number enforcing it. Four escaped in one PR: `SelectChallenge` promised "the strongest USABLE challenge" but returned Digest challenges its own `Authorize` refuses (missing nonce, `MD5-sess`, `auth-int`-only qop), so a server offering an exotic Digest alongside Basic failed authentication entirely instead of falling back; `RedactURL` promised it "never returns a string containing the original password" and returned the input verbatim for an authority-less opaque URL; `ParseChallenges` said an unknown scheme's params were "dropped with it" and misfiled the scheme token into the PREVIOUS challenge's params when the token carried base64 `=` padding; `TransportHeader.Interleaved` was documented "true when a VALID pair was present" but was true for any numeric pair, including non-consecutive and out-of-range. Flag the comment and say which of the two it is: a missing guard, or an overstated comment. Highest priority when the guarantee is security relevant or when the function selects among candidates for the caller. Corollary: when function A promises output that function B can consume, the two preconditions must be ONE shared predicate, not two prose descriptions that drift apart. Carve-out: the guarantee is enforced by the type system, or the word is plainly descriptive rather than a promise.

31. **Two functions handling the same untrusted input class are hardened differently**: sibling functions in one file that consume the same remote input, or produce the same kind of output (URL, header, path, query), where one validates its result and the other does not. The defect lives in the DIFFERENCE, so a per-function reading cannot see it: each function looks reasonable alone. The escaped case: `controlurl.go` exports `ResolveBaseURL`, which re-parses its assembled result and so rejects control characters, and `ResolveControlURL`, which returned its concatenated result unvalidated, making a hostile SDP `a=control` carrying CR/LF into a request-line injection primitive (CodeRabbit: Critical). The asymmetry sat twenty lines away. Either the guard is unnecessary in the first function or missing in the second; there is no third answer and resolving it takes seconds. Build the table before reporting: one row per function handling the input class, saying what it validates and where, with no blank cell left silent. Sibling rule: when a defect class was fixed anywhere in the repo's recent history (this codebase had fixed CRLF injection in `MarshalRequest`/`MarshalResponse` one PR earlier), grep for the other sites in that class and state how many you checked. "Fixed in the marshaler" is not "fixed in the codebase". Carve-out: the two functions genuinely differ in trust level, and the reason is written down.

32. **A remote integer is scaled into a duration, size, or index without a bound**: a numeric value parsed from remote input (header, SDP attribute, query parameter, protocol field) that is multiplied or converted into a `time.Duration`, buffer size, capacity, index, or count with no range check. Reviewing the parse AS A PARSE passes it: it is total, never panics, ignores what it cannot read, defaults correctly when absent. The unasked question is what the CONSUMER does with the value. The escaped case: `ParseSession` took the RTSP `timeout=<seconds>` with a bare `strconv.Atoi` and multiplied by `time.Second`, so `timeout=-30` yielded a negative duration and `timeout=10000000000` overflowed the int64 nanosecond multiply and wrapped negative, while the consumer was a keepalive timer and `time.NewTicker` PANICS on a non-positive duration: a remote crash from a malformed Session header. It was harder to see because the consumer had not been written yet, which makes it more important to catch, not less. Trace the value to its consumer, name that consumer in the report, and state the accepted range and where it is enforced. `time.Duration` is int64 nanoseconds, so any seconds value above roughly 9.2e9 overflows silently; bound at `math.MaxInt64 / int64(time.Second)` before multiplying and reject non-positive unless zero is meaningful and handled. Treat `time.NewTicker` and `time.NewTimer` as panic sites fed by whatever computed their interval. Carve-out: the value is already clamped by the parser's own grammar to a safe range.
