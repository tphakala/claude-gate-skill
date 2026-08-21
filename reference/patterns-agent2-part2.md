# Agent 2: Correctness & Safety Patterns (part 2)

Continuation of patterns-agent2.md. Agent 2 must read BOTH files.

## Event Emission Ordering (Query-Before-Emit)

In event-sourced patterns, emitting a new event before querying for the previous one creates a race: you may read back your own event instead of the prior state.

```go
// BAD: Race - may read back your own event as the "previous" one
func (s *Service) RecordDeployment(ctx context.Context) error {
    s.events.Emit(ctx, "deploy", "started", metadata)
    prev, err := s.repo.GetLatestEvent("deploy", "started")
    // prev might be the one we just emitted!
    if prev != nil {
        s.logTimeSinceLast(prev.Timestamp)
    }
    return err
}

// GOOD: Query first, then emit
func (s *Service) RecordDeployment(ctx context.Context) error {
    prev, err := s.repo.GetLatestEvent("deploy", "started")
    if err != nil {
        return fmt.Errorf("querying previous deployment: %w", err)
    }
    s.events.Emit(ctx, "deploy", "started", metadata)
    if prev != nil {
        s.logTimeSinceLast(prev.Timestamp)
    }
    return nil
}
```

**When to flag:** Any code path that (1) emits/inserts an event, then (2) queries for the "latest" or "previous" event of the same type. The query must come before the emit.

**Search patterns:**
```bash
# Find emit-then-query patterns (look for Emit followed by Get/Find/Query on same entity)
grep -rn 'Emit\|EmitEvent\|PublishEvent' --include="*.go" -A10 | grep -i 'latest\|previous\|last\|recent'

# Find event insertion followed by query
grep -rn 'Create\|Insert\|Save.*Event' --include="*.go" -A10 | grep -i 'GetLatest\|FindLast\|MostRecent'
```

## Placeholder Output Mistaken for Empty (External Tool Validation)

External tools can emit explicit placeholder strings ("n/a", "unknown", "none") instead of an empty result. An empty-string check passes the placeholder through as if it were valid, applying garbage configuration.

```go
// BAD: timedatectl returns "n/a" on unconfigured systems; non-empty so it slips through
tz := readTimezone()
if tz == "" {
    tz = "UTC" // fallback never triggers for "n/a"
}

// GOOD: validate against a known-good state, not just non-empty
tz := readTimezone()
if tz == "" || !timezoneExists(tz) {
    tz = "UTC"
}
```

**When to flag:** Output of a CLI tool or probe validated only with an empty/length check before being used as a config value. Validate the value resolves to something real.

## Off-by-One in Length Limit Boundaries

`>=` where `>` is meant rejects inputs at exactly the documented maximum. The reverse silently allows one extra.

```go
// BAD: rejects a name that is exactly MaxNameLen characters
if len(name) >= MaxNameLen {
    return errTooLong
}

// GOOD: allow values that exactly match the limit
if len(name) > MaxNameLen {
    return errTooLong
}
```

**When to flag:** Any length, count, or capacity comparison against a `Max*` constant. Confirm whether the limit is inclusive or exclusive, then match the operator. Same scrutiny for `<`/`<=` on minimums.

## Inaccurate Mutex Documentation

A struct comment claiming a mutex guards certain fields, while getters read those fields without taking the lock, either hides a real data race or misleads maintainers into adding pointless locking.

**When to flag:** A `// guarded by mu` (or similar) comment whose named fields are read or written somewhere without holding that mutex. Audit every accessor: either lock the unprotected reads to honor the invariant, or correct the comment to reflect the true scope. Treat the unprotected reads as a race until proven otherwise.

**Search patterns:**
```bash
# Find mutex-guard comments, then audit each named field's access sites
grep -rn 'guarded by\|protected by\|must hold' --include="*.go" | grep -v '_test.go'
```

## Returning a Non-Zero Default Alongside an Error

Returning a fallback value together with a non-nil error violates Go convention and tempts callers to use the bogus value. The fallback is correct only on the success path.

```go
// BAD: caller may use "default" even though err is non-nil
func resolveStyle(cfg Config) (string, error) {
    v, err := cfg.Lookup("style")
    if err != nil {
        return "default", fmt.Errorf("looking up style: %w", err)
    }
    return v, nil
}

// GOOD: zero value on error; fallback only when the lookup genuinely succeeds-but-empty
func resolveStyle(cfg Config) (string, error) {
    v, err := cfg.Lookup("style")
    if err != nil {
        return "", fmt.Errorf("looking up style: %w", err)
    }
    if v == "" {
        return "default", nil
    }
    return v, nil
}
```

**When to flag:** Any `return someDefault, err` where the second value is non-nil. Return the zero value with the error; reserve the default for the no-error, missing-data case.

## Hardcoded context.Background() in Repository Methods

Database/repository methods that call `context.Background()` internally cannot be cancelled or time-bounded by the caller, so a disconnected client or expired deadline leaves queries running.

```go
// BAD: caller's cancellation/timeout never reaches the DB
func (r *Repo) ListSpecies() ([]Species, error) {
    return r.db.QueryContext(context.Background(), listSpeciesSQL)
}

// GOOD: accept and propagate the caller's context
func (r *Repo) ListSpecies(ctx context.Context) ([]Species, error) {
    return r.db.QueryContext(ctx, listSpeciesSQL)
}
```

**When to flag:** `context.Background()` or `context.TODO()` inside a repository/store/client method that performs IO. The context should come in as the first parameter.

**Search patterns:**
```bash
grep -rn 'context.Background()\|context.TODO()' --include="*.go" | grep -v '_test.go' | grep -iv 'func main\|init()'
```

## Write Under Lock, Read Without Lock

Guarding writes to a shared map/slice with a mutex while reading it in another path without the lock is a data race even when the write is "just" a pointer swap. The race detector trips and readers can observe a torn or stale map.

```go
// BAD: write holds mu, concurrent handler reads without it
func (s *Server) reload(m map[string]Route) {
    s.mu.Lock()
    s.routes = m
    s.mu.Unlock()
}
func (s *Server) lookup(k string) Route {
    return s.routes[k] // racy read
}

// GOOD: read under the same lock (RLock if RWMutex)
func (s *Server) lookup(k string) Route {
    s.mu.RLock()
    defer s.mu.RUnlock()
    return s.routes[k]
}
```

**When to flag:** A field written under a mutex anywhere but read without it elsewhere. Every reader of mutex-guarded shared state must take the lock.

## TOCTOU in Config/Snapshot Updates

Reading a settings snapshot outside the lock, computing a change, then locking and writing unconditionally clobbers any concurrent update made in the gap.

```go
// BAD: read outside lock, then blind write
snap := settings.Get()          // T0
snap.Threshold = newValue
settings.mu.Lock()
settings.current = snap          // overwrites a concurrent publish from T0..now
settings.mu.Unlock()

// GOOD: lock first, re-read live state, re-check, then store
settings.mu.Lock()
defer settings.mu.Unlock()
snap := settings.current.Clone()
snap.Threshold = newValue
settings.current = snap
```

**When to flag:** A read-modify-write on shared state where the read happens before the lock that protects the write. Acquire the lock, re-read the live value inside the critical section, and only then mutate.

## Identity Sourced from a Mutable Child During Reloads

Reading a component's identity (model ID, version, metadata) from a child object that concurrent reloads replace yields inconsistent values across calls within the same operation.

**When to flag:** Code reads `child.ID()` / `child.Name()` while another path (reload, hot-swap, reconnect) replaces `child`. Source the identity from a stable, mutex-guarded parent or capture it once into a local at the start of the operation. Flag every accessor that derives identity from the swappable field.

## Concurrent Registry Append Without Double-Checked Locking

Appending to or initializing a shared registry without guarding for concurrent duplicates lets two callers register the same key twice or observe a half-built entry.

```go
// GOOD: fast RLock check, build outside lock, full Lock with re-check
func (r *Registry) getOrCreate(key string) *Entry {
    r.mu.RLock()
    e, ok := r.m[key]
    r.mu.RUnlock()
    if ok {
        return e
    }
    built := newEntry(key) // expensive work outside the write lock
    r.mu.Lock()
    defer r.mu.Unlock()
    if e, ok = r.m[key]; ok { // re-check: another goroutine may have won
        return e
    }
    r.m[key] = built
    return built
}
```

**When to flag:** Lazy registration/init into a shared map or slice where two concurrent callers could both miss the existence check and both insert. The final write must re-check under the full lock.

## Error Variable Shadowing

Re-declaring `err` with `:=` in an inner scope shadows the outer one, so the outer error stays nil (or stale) and a real failure is silently lost.

```go
// BAD: inner err shadows; outer err is never the real failure
func load() (err error) {
    f, err := open()
    if err != nil {
        return err
    }
    if data, err := io.ReadAll(f); err == nil { // new err, only in this block
        process(data)
    }
    return err // always nil even if ReadAll failed
}

// GOOD: assign to the existing err, or use a distinct name and handle it
func load() error {
    f, err := open()
    if err != nil {
        return err
    }
    data, err := io.ReadAll(f)
    if err != nil {
        return fmt.Errorf("reading: %w", err)
    }
    process(data)
    return nil
}
```

**When to flag:** `x, err :=` inside an `if`/`for`/inner block where an `err` already exists in the enclosing scope and the outer `err` is later returned or checked. `go vet -vettool=shadow` catches many of these.

## Querying Tables That May Not Exist

Running size/cleanup queries against legacy tables that newer deployments dropped produces query errors and log spam on every run.

```go
// BAD: errors on fresh installs where the legacy table was never created
_, _ = db.Exec("DELETE FROM old_detections WHERE ...")

// GOOD: check existence first
if tableExists(db, "old_detections") {
    if _, err := db.Exec("DELETE FROM old_detections WHERE ..."); err != nil {
        return fmt.Errorf("pruning old_detections: %w", err)
    }
}
```

**When to flag:** Queries or maintenance ops against tables that may be absent (migrations, legacy cleanup). Gate the query on an existence check rather than swallowing the resulting error.

## Unhandled Errors from State/Mode Checks

Ignoring the error returned by a predicate like `IsDualWriteMode()` makes the boolean meaningless: on error it defaults to false (or true) and the code proceeds on a false assumption.

```go
// BAD: err dropped; ok is the zero value on failure, branch silently wrong
ok, _ := repo.IsDualWriteMode()
if ok {
    writeBoth()
}

// GOOD: handle the error before trusting the flag
ok, err := repo.IsDualWriteMode()
if err != nil {
    return fmt.Errorf("checking dual-write mode: %w", err)
}
if ok {
    writeBoth()
}
```

**When to flag:** `flag, _ := someStateCheck()` where the discarded error means the flag cannot be trusted.

## Nil Validation Buried in Internal Helpers

Pushing `nil` checks deep into private helpers gives false safety: callers that dereference the pointer before the helper runs panic anyway, and the deep check just hides the missing boundary validation.

```go
// BAD: helper checks nil, but caller already dereferenced m.Name above the call
func process(m *Meta) {
    log.Info(m.Name)   // panics here if m is nil
    enrich(m)          // enrich's internal nil check never reached
}

// GOOD: validate at the public API boundary; helpers assume valid input
func Process(m *Meta) error {
    if m == nil {
        return errors.New("meta is nil")
    }
    log.Info(m.Name)
    enrich(m)
    return nil
}
```

**When to flag:** A nil check inside an unexported helper when the same pointer is dereferenced earlier in the call chain. Validate external inputs once at the entry point; keep redundant deep checks only for genuinely optional injected deps. (Inverse of over-defensive checks on internal deps that are non-nil by construction.)

## Non-Atomic Reads of Related State

Reading related fields under separate lock acquisitions (or no lock between them) lets the state change mid-read, producing a mismatched, invalid combination.

```go
// BAD: count and capacity read in two separate locked calls; can disagree
n := s.Count()      // Lock/Unlock
cap := s.Capacity() // Lock/Unlock; state may have changed in between
if n > cap { ... }

// GOOD: capture the related fields together under one lock
func (s *State) Snapshot() (count, capacity int) {
    s.mu.RLock()
    defer s.mu.RUnlock()
    return s.count, s.capacity
}
```

**When to flag:** Two or more reads of correlated shared fields that must agree, taken under separate locks or interleavable. Return them together from one critical-section helper.

## Untrimmed Whitespace Before String Comparison

Comparing strings (even case-insensitively) without trimming yields false negatives when input carries leading/trailing whitespace.

```go
// BAD: " merlin" never matches "merlin"
if strings.EqualFold(input, "merlin") { ... }

// GOOD
if strings.EqualFold(strings.TrimSpace(input), "merlin") { ... }
```

**When to flag:** Equality/`EqualFold` checks on user- or file-sourced strings (config values, CSV/list items, headers) without a preceding `TrimSpace`.

## Connection Error Events Suppressed When Not OPEN

Swallowing `onerror` on a WebSocket/EventSource because readyState is not OPEN drops exactly the initial-connection failures, leaving the UI stuck in a forever-loading state.

```typescript
// BAD: initial connect failure never reaches the handler
ws.onerror = (e) => {
    if (ws.readyState !== WebSocket.OPEN) return; // swallows connect errors
    this.onerror?.(e);
};

// GOOD: always forward; let the handler decide
ws.onerror = (e) => {
    this.onerror?.(e);
};
```

**When to flag:** Any error/close handler on a streaming connection that early-returns based on readyState. Forward the event regardless of state so connect failures surface.

## Dead Branch on an Impossible Process State String

`os.ProcessState.String()` never returns `"dead"`; for terminated processes it returns OS-specific strings like `"stopped"` or `"exit status 1"`. Branching on `"dead"` is dead code, so terminal-state detection silently never fires.

```go
// BAD: never true; terminated processes are never detected
if state.String() == "dead" {
    markStopped()
}

// GOOD: use the documented API
if state.Exited() {
    markStopped()
}
```

**When to flag:** String comparisons against `ProcessState.String()` for terminal states. Prefer `Exited()` / `ExitCode()` / `Success()`. Check that related metrics, logs, and tests use real state values too.

## Accessor Calls Before defer recover() Is Registered

In a goroutine, calling accessor methods before the `defer recover()` is in place means a panic inside those accessors bypasses recovery and crashes the process.

```go
// BAD: Name()/Category() can panic before recover is armed
go func() {
    name := plugin.Name()        // panic here is not recovered
    defer func() { _ = recover() }()
    run(name)
}()

// GOOD: arm recover first, init fallbacks, then call accessors inside the guard
go func() {
    name, category := "unknown", "unknown"
    defer func() {
        if r := recover(); r != nil {
            log.Errorf("panic in plugin worker: %v", r)
        }
    }()
    name = plugin.Name()
    category = plugin.Category()
    run(name, category)
}()
```

**When to flag:** Any method/accessor call in a goroutine that appears above its `defer recover()`. Register recovery as the first statement, with safe default locals declared beforehand.

## Typed Nil Bypassing == nil Guards

A `nil`-valued interface holding a typed nil pointer (`(*T)(nil)`) is not `== nil`, so the guard passes and method calls on it panic.

```go
// BAD: c holds (*Client)(nil); c == nil is false, c.Do panics
func send(c Doer) error {
    if c == nil {
        return errNoClient
    }
    return c.Do() // nil pointer dereference
}
```

**When to flag:** `if iface == nil` guards on interface values that may be assigned a typed nil pointer (common when a concrete `*T` is returned and stored in an interface). Detect with `reflect.ValueOf(c).Kind() == reflect.Ptr && reflect.ValueOf(c).IsNil()` at registration, or make the method nil-receiver safe. Prefer rejecting typed nils at the boundary.

## Unsafe Type Assertion on http.ResponseWriter

Directly asserting `w.(http.Flusher)` or `w.(interface{ SetWriteDeadline(...) })` fails on framework-wrapped writers, causing a panic or silently skipping the feature.

```go
// BAD: fails when middleware wraps the writer
if f, ok := w.(http.Flusher); ok {
    f.Flush()
}

// GOOD: NewResponseController unwraps wrappers (Go 1.20+)
rc := http.NewResponseController(w)
if err := rc.Flush(); err != nil && !errors.Is(err, http.ErrNotSupported) {
    return err
}
```

**When to flag:** Type assertions on `http.ResponseWriter` to reach `Flusher`, `Hijacker`, or deadline setters. Use `http.NewResponseController(w)`.

## Custom context.Value Breaking the Parent Chain

A custom `Value(key)` that returns `nil` for unknown keys severs the chain, so values stored in parent contexts become unreachable downstream.

```go
// BAD: parent values invisible once this context wraps them
func (c *myCtx) Value(key any) any {
    if key == myKey {
        return c.val
    }
    return nil // drops everything from the parent
}

// GOOD: fall through to the parent
func (c *myCtx) Value(key any) any {
    if key == myKey {
        return c.val
    }
    return c.Context.Value(key)
}
```

**When to flag:** Any custom `context.Context` implementation whose `Value` does not delegate to the embedded/parent context for unmatched keys.

## Stale Async Result Overwriting Reset State (Frontend)

A late-arriving async response (submit, validate, fetch) that resolves after the form was reset/closed overwrites the freshly cleared state, resurrecting stale data.

```typescript
// GOOD: sequence guard; ignore results from a superseded run
let runId = 0;
async function submit() {
    const myRun = ++runId;
    const res = await api.save(form);
    if (myRun !== runId) return; // form was reset/resubmitted; drop this result
    applyResult(res);
}
function reset() {
    runId++; // invalidate any in-flight result
    clearForm();
}
```

**When to flag:** An `await` whose `.then`/post-await code writes component state, on a form/view that can be reset, closed, or re-triggered before the promise settles. Guard with a sequence id or AbortController.

## Re-entrancy Guard Initialized to a Blocking Value

Initializing a loading flag to `true` while the loader early-returns when the flag is `true` means the first load aborts immediately, stranding the component in a permanent loading state.

```typescript
// BAD: starts true; loader's guard aborts the very first call
let loading = $state(true);
async function load() {
    if (loading) return;       // first call returns instantly
    loading = true;
    try { await fetchData(); } finally { loading = false; }
}

// GOOD: start false; set true inside the loader, clear in finally
let loading = $state(false);
async function load() {
    if (loading) return;
    loading = true;
    try { await fetchData(); } finally { loading = false; }
}
```

**When to flag:** A re-entrancy/in-flight flag whose initial value matches the value its own guard treats as "already running".

## TypeScript `as Type` Casts on Untrusted Data

Casting raw API/JSON data with `as SomeType` disables compiler checks and assumes a shape that may be wrong at runtime, producing silent failures or UI crashes when accessed.

```typescript
// BAD: no runtime guarantee the data matches
const items = (await res.json()) as Detection[];
items[0].species; // throws if shape is wrong

// GOOD: validate, then the type is earned
function isDetection(x: unknown): x is Detection {
    return !!x && typeof x === "object" && "species" in x;
}
const raw: unknown = await res.json();
const items = Array.isArray(raw) ? raw.filter(isDetection) : [];
```

**When to flag:** `as Type` applied to `await res.json()`, `JSON.parse`, event payloads, or other runtime-shaped data. Replace with a runtime type guard.

## Change-Gated Persist Freezes a Secondary Freshness Field

A write persisted for restart survival but gated on the PRIMARY value changing (`if changed { save }`, debounce, dirty-flag) freezes any SECONDARY field of the same saved record that keeps updating in memory without changing the gated primary, typically a `now()`-stamped freshness/last-used timestamp, a TTL anchor, or a counter. On restart `load()` reads the frozen field, so any staleness/expiry/ordering/eviction decision from it is wrong: e.g. a sticky-endpoint record whose `UpdatedAt` refreshes in memory on every use but persists only on endpoint change re-probes a blocked host after restart though the endpoint was used seconds earlier (CodeRabbit rated Major; a perf lens had blessed the gate for "writes at most once per install").

"Writes at most once per op" does NOT clear this, that answers over-writing, not cross-restart accuracy. Enumerate the saved record's fields; any that updates in memory without tripping the gate AND is read by a later load to decide freshness/staleness/expiry is a correctness finding, not a perf nit. Require the persist to also fire at a bounded cadence, and `load()` to seed the cadence anchor from the persisted value. Proof: a restart test where a same-key success leaves the first record stale-by-threshold but the refreshed record fresh.

**Severity: Medium** (High when the stale decision drops data or mis-expires a security/session/rate-limit window).

## Unbounded Map/Cache Growth in Long-Running State

Writing to an in-memory map keyed by dynamic/unique values with no eviction is a permanent memory leak in a long-lived process.

```go
// BAD: one entry per unique key, never removed
func (s *Suppressor) note(key string) {
    s.seen[key] = time.Now() // grows forever
}

// GOOD: prune stale entries on write (or run a TTL sweeper)
func (s *Suppressor) note(key string) {
    now := time.Now()
    s.seen[key] = now
    for k, t := range s.seen {
        if now.Sub(t) > s.ttl {
            delete(s.seen, k)
        }
    }
}
```

**When to flag:** Inserts into a package- or struct-level map keyed by request id, session, species, error signature, etc., with no delete/TTL/size cap. (Distinct from file-handle and timer leaks already covered.)

## Shared "Unknown" Fallback Key in Grouping/Rate-Limiting

Routing events that lack a usable key into a single "unknown" bucket makes unrelated events share grouping or rate-limit state, so one suppresses or interferes with another.

```go
// BAD: every keyless event lands in the same bucket and rate-limits each other
key := deriveKey(e)
if key == "" {
    key = "unknown"
}
limiter.Allow(key)

// GOOD: bypass the grouped path when there is no distinct key
key := deriveKey(e)
if key == "" {
    return processUngrouped(e) // default flow, no shared bucket
}
limiter.Allow(key)
```

**When to flag:** A fallback sentinel key fed into grouping, deduplication, or rate-limiting logic. Gate the grouped path on a valid distinct key; send fallbacks through the ungrouped default.

## Trend Comparison Including the Current Incomplete Bucket

Including the in-progress time bucket in trend/velocity math biases the result downward, since the current period is only partially filled.

```go
// BAD: today's partial count drags the trend down
buckets := dailyCounts(last7Days) // includes today, still accumulating
trend := compare(buckets)

// GOOD: drop the current incomplete bucket
buckets := dailyCounts(last7Days)
buckets = buckets[:len(buckets)-1] // exclude today
trend := compare(buckets)
```

**When to flag:** Trend, velocity, or rate-of-change logic over time buckets that includes the current, still-filling period. Compare only completed buckets.

## Shared Context Deadline Across Sequential Stages

Passing one context with a timeout to both a preliminary step and the main step lets the preliminary step burn an unpredictable share of the budget, starving the main operation.

```go
// BAD: analysis can eat most of the 30s, leaving execute to time out
ctx, cancel := context.WithTimeout(parent, 30*time.Second)
defer cancel()
analyze(ctx)
execute(ctx) // may have almost no time left

// GOOD: give the preliminary step its own budget
analyzeCtx, c1 := context.WithTimeout(parent, 5*time.Second)
analyze(analyzeCtx)
c1()
execCtx, c2 := context.WithTimeout(parent, 30*time.Second)
defer c2()
execute(execCtx)
```

**When to flag:** The same timeout context handed to a setup/probe step and a subsequent primary step. Scope an independent deadline to the preliminary work.

## Missing Existence Check in Conflict/Race Handlers

In an "already in progress / conflict" handler, looking up the existing object and immediately reading its fields panics if that object finished or was removed in the race window.

```go
// BAD: existing may be nil if the in-flight job just completed
if errors.Is(err, ErrInProgress) {
    existing := r.lookup(id)
    return Conflict{JobID: existing.ID} // nil deref
}

// GOOD: nil-check the racy lookup
if errors.Is(err, ErrInProgress) {
    if existing := r.lookup(id); existing != nil {
        return Conflict{JobID: existing.ID}
    }
    return Conflict{} // generic conflict, no id
}
```

**When to flag:** A lookup inside a conflict/duplicate/already-running branch whose result is dereferenced without a nil check. The thing it conflicts with can vanish before you read it.

## Zero-Value Timestamp Causing Immediate Eviction

Constructing a state entry without setting its timestamp leaves it at the zero time (year 1), so an age-based cleanup sweep treats the brand-new entry as ancient and evicts it instantly.

```go
// BAD: LastSeen is zero; the next sweep deletes this entry immediately
s.entries[key] = &Entry{Count: 1}

// GOOD: stamp creation time
s.entries[key] = &Entry{Count: 1, LastSeen: time.Now()}
```

**When to flag:** New entries in a TTL/age-evicted collection created without initializing their timestamp field. Stamp `time.Now()` at construction.

## Eviction Running Before the Current Entry Is Updated

A synchronized updater that runs cleanup before refreshing the current entry's timestamp can evict the entry it is about to update, losing the update or applying it to a recreated entry.

```go
// BAD: sweep may delete `key` (zero/old timestamp) before we update it
func (s *State) record(key string) {
    s.mu.Lock()
    defer s.mu.Unlock()
    s.evictStale()              // can remove the just-created key
    s.entries[key].LastSeen = time.Now()
}

// GOOD: update current entry first, then sweep the rest
func (s *State) record(key string) {
    s.mu.Lock()
    defer s.mu.Unlock()
    s.entries[key].LastSeen = time.Now()
    s.evictStale()
}
```

**When to flag:** A cleanup/eviction call ordered before the update of the entry being touched in the same locked method. Refresh the current entry, then evict.

## De Morgan Error in Exclusion Conditions

`!Contains(err, A) || !Contains(err, B)` excludes only errors containing both A and B, the opposite of "exclude if it contains either". The OR/AND mixup leaks errors you meant to suppress (or suppresses ones you meant to keep).

```go
// BAD: only skips logging when the error mentions BOTH strings
if !strings.Contains(msg, "canceled") || !strings.Contains(msg, "closed") {
    log.Error(msg)
}

// GOOD: skip when it contains EITHER
if !strings.Contains(msg, "canceled") && !strings.Contains(msg, "closed") {
    log.Error(msg)
}
```

**When to flag:** Negated `Contains`/`Is`/equality checks combined with `||` (or non-negated with `&&`) in a filter. Apply De Morgan: `!(A || B) == !A && !B`. Re-derive the truth table for any multi-term guard that decides whether to log, retry, or suppress.

## Circuit Breaker / Suppressor Never Reset on Success

A failure counter or suppressor that increments on error but never clears on success will eventually trip permanently from isolated failures accumulated over time, even though the service keeps recovering between them.

```go
// BAD: failures only ever grow; success path does nothing
func (b *Breaker) Do(fn func() error) error {
    if b.failures.Load() >= b.limit {
        return ErrOpen
    }
    if err := fn(); err != nil {
        b.failures.Add(1)
        return err
    }
    return nil // success but counter never reset
}

// GOOD: reset on success
func (b *Breaker) Do(fn func() error) error {
    if b.failures.Load() >= b.limit {
        return ErrOpen
    }
    if err := fn(); err != nil {
        b.failures.Add(1)
        return err
    }
    b.failures.Store(0) // recovery clears the count
    return nil
}
```

**When to flag:** Any failure-count, backoff, or suppression state that increments on error with no corresponding reset on the success path.
## Path Traversal in Directory Boundary Checks

Appending an unvalidated variable to a base directory before a file-existence or read check lets `..` sequences escape the intended directory and resolve arbitrary files. This defeats the boundary check, which assumes a strict relative path inside the base.

```go
// BAD: TZ="../../etc/shadow" escapes the zoneinfo dir
path := filepath.Join("/usr/share/zoneinfo", tz)
if _, err := os.Stat(path); err == nil {
    applyTimezone(tz)
}

// GOOD: reject traversal, then confirm the cleaned path stays under the base
clean := filepath.Clean(tz)
if clean == ".." || strings.HasPrefix(clean, "..") || strings.ContainsRune(clean, filepath.Separator) && strings.Contains(clean, "..") {
    return fmt.Errorf("invalid timezone %q", tz)
}
base := "/usr/share/zoneinfo"
path := filepath.Join(base, clean)
rel, err := filepath.Rel(base, path)
if err != nil || strings.HasPrefix(rel, "..") {
    return fmt.Errorf("timezone path escapes base: %q", tz)
}
```

For shell scripts the equivalent guard is `[[ "$TZ" == *..* ]] && exit 1` before the existence test.

**When to flag:** Any code that builds a filesystem path by joining a base directory with a user-controlled, network-sourced, or config-sourced value and then opens/stats/reads it, without rejecting `..` or verifying the result stays under the base.

**Search patterns:**
```bash
grep -rn 'filepath.Join(' --include="*.go" | grep -v '_test.go'
grep -rn '\$[A-Za-z_].*/usr/share\|zoneinfo/\$' --include="*.sh"
```

## Blind Prefix Removal on Resolved Paths

Stripping a directory prefix with string operations (Go `strings.TrimPrefix`, shell `${path#/prefix/}`) silently no-ops when the resolved path does not actually start with the prefix. Symlinks or normalization can produce a path outside the expected tree, leaving an absolute path where a relative identifier was expected.

```go
// BAD: if resolved points outside base, id stays absolute and is wrong downstream
resolved, _ := filepath.EvalSymlinks(path)
id := strings.TrimPrefix(resolved, base+"/") // no-op when prefix doesn't match

// GOOD: verify containment before stripping
resolved, err := filepath.EvalSymlinks(path)
if err != nil {
    return "", err
}
rel, err := filepath.Rel(base, resolved)
if err != nil || strings.HasPrefix(rel, "..") {
    return "", fmt.Errorf("path %q escapes %q", resolved, base)
}
id := rel
```

**When to flag:** `strings.TrimPrefix`/`TrimLeft` or shell `${var#prefix}` used to derive a relative identifier from a path that may have been resolved through symlinks, redirects, or `filepath.EvalSymlinks`, where the code then assumes the prefix was present.

## Path Normalization Mutating Query Parameters

Applying a global string replacement (for example backslash-to-slash) across an entire URL during validation corrupts the query string when those characters appear in parameter values. Normalization must be scoped to the path component only.

```go
// BAD: rewrites the query too, e.g. ?redirect=a\b becomes a/b
normalized := strings.ReplaceAll(rawURL, "\\", "/")

// GOOD: normalize only the path, reattach the original query
u, err := url.Parse(rawURL)
if err != nil {
    return "", err
}
u.Path = strings.ReplaceAll(u.Path, "\\", "/")
normalized := u.String() // query/fragment preserved unchanged
```

**When to flag:** Any `strings.ReplaceAll`/regex normalization applied to a full URL or path+query string before validation or redirect handling. Split path from query first.

## Missing Nyquist Guard Before Applying Audio Filters

Applying a high-pass or low-pass filter whose cutoff frequency is at or above half the stream's sample rate violates the Nyquist limit. External processors (Sox, FFmpeg) then fail and abort the pipeline. A filter cutoff is only valid when `sampleRate > 2 * cutoff`.

```go
// BAD: 8 kHz stream with a 5 kHz low-pass crashes Sox (Nyquist = 4 kHz)
func applyLowPass(args *[]string, cutoffHz, sampleRate int) {
    *args = append(*args, "lowpass", strconv.Itoa(cutoffHz))
}

// GOOD: skip the filter when the rate cannot support the cutoff
func applyLowPass(args *[]string, cutoffHz, sampleRate int) {
    if sampleRate <= 2*cutoffHz {
        log.Warnf("skipping %d Hz low-pass: sample rate %d Hz below Nyquist requirement", cutoffHz, sampleRate)
        return
    }
    *args = append(*args, "lowpass", strconv.Itoa(cutoffHz))
}
```

**When to flag:** Any frequency-filter application (high-pass, low-pass, band-pass) where the cutoff is a constant or config value but the effective sample rate is not checked against `2 * cutoff` first.

## Insufficient Buffer Size Before Audio Analysis

Validating an audio buffer against a tiny fixed minimum (for example "at least 1 frame") lets a prematurely terminated or failed stream feed a near-empty buffer into level/RMS/spectral analysis, producing meaningless results. The minimum must be derived from sample rate, channel count, and the minimum useful duration.

```go
// BAD: any non-trivial buffer passes, even a 2-frame fragment
if len(pcm) < 4 {
    return errInsufficientData
}

// GOOD: require enough samples for the intended analysis window
const minAnalysisSeconds = 1
minSamples := sampleRate * channels * minAnalysisSeconds
if len(pcm)/bytesPerSample < minSamples {
    return fmt.Errorf("buffer too short for analysis: have %d samples, need %d", len(pcm)/bytesPerSample, minSamples)
}
```

**When to flag:** Buffer-length guards before audio/signal analysis that use a fixed small constant rather than a value computed from rate * channels * duration.

## Relative-Difference Logic Without Absolute Signal Floor

Triggering recommendations or decisions purely on a relative difference (left-vs-right channel energy, ratio between bands) without checking absolute level means noise-floor-only signals produce a meaningful-looking ratio from pure noise. Always gate on an absolute dBFS/level threshold first.

```go
// BAD: returns a "louder channel" verdict even when both channels are silence
func recommendChannel(leftRMS, rightRMS float64) string {
    if leftRMS > rightRMS*1.5 {
        return "left"
    }
    return "right"
}

// GOOD: require an active-signal level before comparing
const activeFloorDBFS = -60.0
func recommendChannel(leftRMS, rightRMS, peakDBFS float64) string {
    if peakDBFS < activeFloorDBFS {
        return "" // below noise floor, no recommendation
    }
    if leftRMS > rightRMS*1.5 {
        return "left"
    }
    return "right"
}
```

**When to flag:** Any comparison driven by a ratio or difference of signal energies/levels that lacks an absolute-level precondition. Same logic applies to any ratio-based heuristic where both inputs can be near zero.

## Asymmetric 16-bit PCM Quantization

Converting normalized float samples (-1.0 to 1.0) to int16 by multiplying by 32767 never reaches the true minimum (-32768), so full-scale negative samples are mis-quantized and the conversion is biased. The int16 range is asymmetric.

```go
// BAD: -1.0 maps to -32767, wasting the bottom code
s := int16(f * 32767.0)

// GOOD: special-case full-scale negative, clamp both ends
func floatToPCM16(f float32) int16 {
    if f >= 1.0 {
        return math.MaxInt16
    }
    if f <= -1.0 {
        return math.MinInt16
    }
    return int16(f * 32767.0)
}
```

**When to flag:** Any float-to-int16 (or float-to-intN) conversion that multiplies by `MaxIntN` without a separate clamp to `MinIntN` for full-scale negatives, and without clamping out-of-range inputs.

**Search patterns:**
```bash
grep -rn 'int16(.*32767\|\* 32767\|32768' --include="*.go" | grep -v '_test.go'
```

## Unsafe User Resolution in Container Entrypoints

`whoami` fails in rootless or arbitrary-UID environments (OpenShift, Kubernetes) when the assigned UID has no `/etc/passwd` entry. With `set -e` active, a naive `USER=$(whoami || id -un)` OR-fallback can still abort the script in some Bash versions because the failing left side trips errexit before the fallback runs.

```bash
# BAD: aborts the entrypoint when UID has no passwd entry
set -e
USER=$(whoami)

# GOOD: id -un works without a passwd entry; keep failures inside the substitution
set -e
USER=$(id -un 2>/dev/null || echo "uid-$(id -u)")
```

**When to flag:** Docker entrypoints or init scripts that call `whoami` to resolve the current user, or that rely on `cmd || fallback` for user/identity resolution while `set -e` is enabled.

**Search patterns:**
```bash
grep -rn 'whoami' --include="*.sh" --include="Dockerfile*" entrypoint*
```

## Prefix Matching Vulnerability in File Deletion

Cleaning up generated files by matching only a name prefix can delete unrelated files whose name happens to start with the same prefix (deleting `report-2024.csv` while targeting `report`), and can miss real variants if the prefix expectation is wrong. Require a separator after the prefix and enumerate every generated variant.

```go
// BAD: key "img1" also matches "img10-thumb.jpg"
func cleanup(dir, key string) error {
    entries, _ := os.ReadDir(dir)
    for _, e := range entries {
        if strings.HasPrefix(e.Name(), key) {
            os.Remove(filepath.Join(dir, e.Name()))
        }
    }
    return nil
}

// GOOD: require a separator boundary after the prefix
func cleanup(dir, key string) error {
    entries, err := os.ReadDir(dir)
    if err != nil {
        return err
    }
    for _, e := range entries {
        name := e.Name()
        rest, ok := strings.CutPrefix(name, key)
        if !ok || rest == "" {
            continue
        }
        if rest[0] != '-' && rest[0] != '.' && rest[0] != '_' {
            continue // "img10" would have rest "0", skip
        }
        if err := os.Remove(filepath.Join(dir, name)); err != nil && !errors.Is(err, os.ErrNotExist) {
            return err
        }
    }
    return nil
}
```

**When to flag:** Any delete/cleanup loop that selects files by `strings.HasPrefix` (or shell `rm prefix*`) without enforcing a separator boundary, especially where keys are numeric or share common stems.

## Unconditional Audio Normalization on Silent Buffers

Applying peak normalization to a fully silent buffer (peak == 0) makes the external processor divide by zero and fail, producing spurious errors, fallbacks, and log noise. Pre-check for silence and skip normalization.

```go
// BAD: silent file makes Sox "norm" fail
args = append(args, "norm")

// GOOD: skip normalization on all-zero PCM
func isSilent(pcm []byte) bool {
    for _, b := range pcm {
        if b != 0 {
            return false
        }
    }
    return true
}
if !isSilent(pcm) {
    args = append(args, "norm")
}
```

**When to flag:** Unconditional peak/loudness normalization in an audio pipeline with no silence check, where a zero-peak input would make the processor error out.

## Web Audio Ramp Without Explicit Start Value

Scheduling `linearRampToValueAtTime` after `cancelScheduledValues` without first pinning the current value via `setValueAtTime` leaves the automation curve with no defined start point, producing audible clicks or jumps at the transition.

```typescript
// BAD: ramp has no defined starting value at currentTime
gain.gain.cancelScheduledValues(ctx.currentTime);
gain.gain.linearRampToValueAtTime(target, ctx.currentTime + 0.1);

// GOOD: anchor the current value before ramping
gain.gain.cancelScheduledValues(ctx.currentTime);
gain.gain.setValueAtTime(gain.gain.value, ctx.currentTime);
gain.gain.linearRampToValueAtTime(target, ctx.currentTime + 0.1);
```

**When to flag:** Any `linearRampToValueAtTime`/`exponentialRampToValueAtTime` call that is not immediately preceded by a `setValueAtTime` anchoring the current value (especially after `cancelScheduledValues`).

## Promise Left Pending When Its Timer Is Cancelled

A Promise that resolves inside a `setTimeout` callback never settles if the timer is cleared, leaving it permanently pending. Any `await` on it hangs forever and the closure leaks until GC. Capture `resolve`/`reject` and settle explicitly on cancellation.

```typescript
// BAD: clearing the timer strands the promise
function delay(ms: number) {
  let id: ReturnType<typeof setTimeout>;
  const p = new Promise<void>((resolve) => {
    id = setTimeout(resolve, ms);
  });
  return { p, cancel: () => clearTimeout(id) }; // p never resolves after cancel
}

// GOOD: settle the promise when cancelling
function delay(ms: number) {
  let resolve!: () => void;
  let reject!: (e: unknown) => void;
  const p = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  const id = setTimeout(resolve, ms);
  return {
    p,
    cancel: () => {
      clearTimeout(id);
      reject(new Error("cancelled")); // or resolve(), but always settle
    },
  };
}
```

**When to flag:** Any `new Promise` whose only `resolve`/`reject` path is inside a `setTimeout`/`setInterval` callback that can be cleared, with no explicit settle in the cancel path.

## Unvalidated External IDs Sent to Telemetry

Passing an external, user-supplied ID (GitHub issue number, request param) straight into a telemetry tag or context value lets malformed or malicious input pollute the error-tracking dataset. Validate and normalize before attaching it.

```go
// BAD: raw query param attached as a Sentry tag
sentry.ConfigureScope(func(scope *sentry.Scope) {
    scope.SetTag("issue_id", r.URL.Query().Get("issue"))
})

// GOOD: parse and bound it first
raw := r.URL.Query().Get("issue")
id, err := strconv.ParseUint(raw, 10, 64)
if err != nil {
    return fmt.Errorf("invalid issue id %q: %w", raw, err)
}
sentry.ConfigureScope(func(scope *sentry.Scope) {
    scope.SetTag("issue_id", strconv.FormatUint(id, 10))
})
```

**When to flag:** Any external/user-controlled value flowing into `SetTag`, `SetContext`, `SetExtra`, or structured-log fields without type/format validation. Numeric IDs should pass through `strconv.ParseUint`/`ParseInt` first. (This complements the existing "Sensitive Data in Telemetry" entry: that one scrubs secrets going out; this one validates untrusted IDs coming in.)

## Synchronous Blocking SQLite Maintenance on the Hot Path

Long-running SQLite maintenance (`PRAGMA integrity_check`, `VACUUM`, `ANALYZE`, `wal_checkpoint(TRUNCATE)`) executed inline on the request/serving path stalls everything sharing that thread or connection. In Go this blocks the calling goroutine and can hold the connection (and any single-writer lock) for the full duration. Run maintenance off the hot path with its own context and timeout.

```go
// BAD: integrity check runs inside the HTTP handler, blocking the response
func (h *Handler) startup(w http.ResponseWriter, r *http.Request) {
    h.db.Exec("PRAGMA integrity_check") // can take minutes on a large DB
    w.WriteHeader(http.StatusOK)
}

// GOOD: run maintenance in a background goroutine with a bounded context
func (s *Store) scheduleIntegrityCheck() {
    go func() {
        ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
        defer cancel()
        if _, err := s.db.ExecContext(ctx, "PRAGMA integrity_check"); err != nil {
            log.Warnf("integrity check failed: %v", err)
        }
    }()
}
```

**When to flag:** `VACUUM`, `integrity_check`, `wal_checkpoint(TRUNCATE)`, or `ANALYZE` issued synchronously from an HTTP handler, startup-blocking path, or any latency-sensitive goroutine, especially against a connection pool pinned to one connection.

**Search patterns:**
```bash
grep -rn 'integrity_check\|VACUUM\|wal_checkpoint\|"ANALYZE"' --include="*.go" | grep -v '_test.go'
```

## Unchecked Narrowing Integer Conversions

Converting a wide integer to a narrower or platform-sized type (`int64`/`uint64` to `int`, `uint32`, or `int32`) silently truncates or wraps when the value exceeds the target range. On 32-bit builds `int` and `uint` are 32 bits, so a value that fits at test time on amd64 corrupts logic, sizing, or indexing on arm/386. Bounds-check before converting.

```go
// BAD: wraps to a negative or tiny value when n exceeds int32/int range on 32-bit
func allocate(n uint64) []byte {
    return make([]byte, int(n)) // make panics, or truncates on 32-bit
}

// GOOD: validate against the target type's max before converting
func allocate(n uint64) ([]byte, error) {
    if n > math.MaxInt32 {
        return nil, fmt.Errorf("size %d exceeds limit", n)
    }
    return make([]byte, int(n)), nil
}

// GOOD: when the source is a parsed string, parse at the right width directly
v, err := strconv.ParseUint(s, 10, 32) // rejects values that don't fit uint32
```

**When to flag:** Any `int(x)`, `int32(x)`, `uint32(x)`, `int16(x)` where `x` is a wider or unbounded type (file size, length sum, parsed value, header field) used for allocation, indexing, or arithmetic, without a prior range check. Prefer `strconv.ParseUint(s, base, 32)` over parsing to 64 then casting.

**Search patterns:**
```bash
grep -rEn 'int32\(|uint32\(|int16\(|\bint\((len|cap|size|n|count)' --include="*.go" | grep -v '_test.go'
```

## Missing Minimum TLS Version on Custom Transports

A custom `tls.Config` without an explicit `MinVersion` relies on the Go runtime default, which has varied across releases and may permit downgraded handshakes. Always pin `MinVersion` explicitly so the floor does not silently change with the toolchain.

```go
// BAD: MinVersion unset, floor depends on Go version
tr := &http.Transport{
    TLSClientConfig: &tls.Config{
        InsecureSkipVerify: false,
    },
}

// GOOD: pin an explicit, secure minimum
tr := &http.Transport{
    TLSClientConfig: &tls.Config{
        MinVersion: tls.VersionTLS12, // or tls.VersionTLS13
    },
}
```

**When to flag:** Any `tls.Config` literal (in `http.Transport`, `tls.Dial`, gRPC creds, or a server's `TLSConfig`) that omits `MinVersion`. Flag `InsecureSkipVerify: true` outside tests as a separate, higher-severity issue.

**Search patterns:**
```bash
grep -rn 'tls.Config{' --include="*.go" -A8 | grep -L 'MinVersion'
grep -rn 'InsecureSkipVerify' --include="*.go" | grep -v '_test.go'
```

## Subprocess Execution Without Timeout or Stderr Capture

Running an external command with `exec.Command(...).Output()` and no context gives it no deadline: if the binary hangs or blocks on stdin, the calling goroutine leaks indefinitely. `.Output()` also discards stderr, so the actual failure reason is invisible. Use `exec.CommandContext` with a timeout and capture stderr.

```go
// BAD: no timeout (hangs forever), stderr lost
out, err := exec.Command("flac", "-d", path).Output()

// GOOD: bounded context, stderr captured for diagnostics
ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
defer cancel()
cmd := exec.CommandContext(ctx, "flac", "-d", path)
var stderr bytes.Buffer
cmd.Stderr = &stderr
out, err := cmd.Output()
if err != nil {
    return nil, fmt.Errorf("flac decode failed: %w: %s", err, stderr.String())
}
```

**When to flag:** Any `exec.Command(...)` (not `CommandContext`) whose process runs an external tool, or any subprocess call that uses `.Output()`/`.Run()` without capturing stderr. Applies to both production code and tests (a hung subprocess freezes the whole test suite).

**Search patterns:**
```bash
grep -rn 'exec.Command(' --include="*.go" | grep -v 'CommandContext'
grep -rn '\.Output()\|\.CombinedOutput()' --include="*.go"
```

## Floating-Point Values as Exact Map Keys or Equality Targets

Using raw floats as map keys or in `==` checks to group segments, timestamps, or events fails when arithmetic that should produce equal values diverges by a rounding ulp (`0.1 + 0.2 != 0.3`). Logically identical items land in separate buckets. Quantize to an integer unit or compare within an epsilon.

```go
// BAD: float key splits groups that should merge
groups := map[float64][]Segment{}
groups[seg.StartSec] = append(groups[seg.StartSec], seg)

// GOOD: quantize to a stable integer unit (e.g. milliseconds)
type key int64
func quantize(sec float64) key { return key(math.Round(sec * 1000)) }
groups := map[key][]Segment{}
groups[quantize(seg.StartSec)] = append(groups[quantize(seg.StartSec)], seg)
```

**When to flag:** Any `map[float64]` / `map[float32]`, or `==`/`switch` on float values used to group, deduplicate, or look up records. Quantize to an integer or use `math.Abs(a-b) < eps`.

**Search patterns:**
```bash
grep -rn 'map\[float64\]\|map\[float32\]' --include="*.go" | grep -v '_test.go'
```

## io.EOF vs io.ErrUnexpectedEOF on Truncated Structured Reads

When reading a fixed-size header, frame, or record from a stream, propagating a raw `io.EOF` from a short read tells the caller the stream ended cleanly at a record boundary. If the stream actually ended mid-structure, that masks truncation or corruption as a normal end-of-input. Short reads inside structured data must surface `io.ErrUnexpectedEOF`.

```go
// BAD: a stream that ends mid-header reports a clean EOF
func readHeader(r io.Reader) (Header, error) {
    var buf [8]byte
    if _, err := io.ReadFull(r, buf[:]); err != nil {
        return Header{}, err // returns io.EOF on a partial 3-byte read
    }
    return parseHeader(buf), nil
}

// GOOD: io.ReadFull already converts partial reads, but normalize anyway at boundaries
func readHeader(r io.Reader) (Header, error) {
    var buf [8]byte
    _, err := io.ReadFull(r, buf[:])
    switch {
    case errors.Is(err, io.EOF):
        return Header{}, io.ErrUnexpectedEOF // partial header is corruption, not clean end
    case err != nil:
        return Header{}, err
    }
    return parseHeader(buf), nil
}
```

Note: `io.ReadFull` returns `io.EOF` only when zero bytes were read and `io.ErrUnexpectedEOF` when some-but-not-all were read. A bare `Read` does neither, so when you read fixed-size structures with `Read`, you must detect the short count and convert it yourself.

**When to flag:** Any reader of fixed-size binary structures (headers, frames, length-prefixed blocks) that returns `io.EOF` unchanged after a partial read, or uses `Read` instead of `io.ReadFull` for a known-size field without checking the byte count.

**Search patterns:**
```bash
grep -rn '\.Read(' --include="*.go" | grep -v 'ReadFull\|ReadAll\|bufio\|_test.go'
grep -rn 'io.ReadFull' --include="*.go" -A4 | grep 'return.*err'
```

## Unconsumed Footers and Trailers in Binary Parsers

Skipping an irrelevant block (ID3 tag, padding, optional chunk) by advancing only past its main body leaves any optional footer or trailer bytes in the stream. The next read then lands on those leftover bytes instead of the expected marker (reading `3DI` instead of `fLaC`), and parsing fails downstream in a confusing place. Skip logic must consume the entire block per spec, including conditional footers.

```go
// BAD: skips the ID3v2 tag body but ignores the optional 10-byte footer
func skipID3(r io.ReadSeeker, header id3Header) error {
    _, err := r.Seek(int64(header.Size), io.SeekCurrent)
    return err // footer (present when the footer flag is set) is left unconsumed
}

// GOOD: account for the optional footer indicated by the flags
func skipID3(r io.ReadSeeker, header id3Header) error {
    skip := int64(header.Size)
    if header.Flags&id3FooterPresent != 0 {
        skip += id3FooterLen // 10 bytes
    }
    _, err := r.Seek(skip, io.SeekCurrent)
    return err
}
```

**When to flag:** Any code that skips over a container/metadata block by advancing a fixed or body-only length without consulting flags that indicate optional trailing bytes, then immediately reads the next structure. Verify the skip covers the full block as defined by the format spec.

## Open Redirect via Manual Prefix Checks on Redirect Targets

Deciding whether a redirect target is a safe same-origin path by hand-checking string prefixes (starts with `/`, not `//`) is bypassable. Backslash and protocol-relative forms (`/\evil.com`, `\\evil.com`, `https:/evil.com`) slip past naive checks and redirect users off-site. Resolve the target against a sentinel origin with a real URL parser and confirm it stays on that origin.

```go
// BAD: manual prefix checks miss /\ and \\ bypasses
func safeRedirect(target string) bool {
    return strings.HasPrefix(target, "/") && !strings.HasPrefix(target, "//")
}

// GOOD: resolve against a sentinel base and require the same (empty) host
func safeRedirect(target string) (string, bool) {
    u, err := url.Parse(target)
    if err != nil {
        return "", false
    }
    // A safe relative target has no scheme and no host once parsed.
    if u.IsAbs() || u.Host != "" {
        return "", false
    }
    // Reject backslash tricks that some browsers treat as path separators.
    if strings.ContainsAny(target, "\\") {
        return "", false
    }
    return u.EscapedPath() + queryAndFragment(u), true
}
```

```typescript
// GOOD (frontend): resolve against the current origin and compare
function safeRedirect(target: string): string | null {
  const resolved = new URL(target, window.location.origin);
  if (resolved.origin !== window.location.origin) {
    return null; // navigates off-origin
  }
  return resolved.pathname + resolved.search + resolved.hash;
}
```

**When to flag:** Any post-login/return-to redirect, `Location` header, or client-side navigation whose target comes from a query param, form field, or cookie and is validated with manual `HasPrefix`/`startsWith` checks instead of a URL parser. Also flag missing backslash rejection.

**Search patterns:**
```bash
grep -rn 'HasPrefix(.*"/")\|startsWith("/")' --include="*.go" --include="*.ts" --include="*.svelte"
grep -rn 'redirect\|returnTo\|return_url\|next=' --include="*.go" --include="*.ts" | grep -iv '_test'
```

## Stale Out-of-Order Responses Overwriting Newer State

Async fetches (polling, refresh, type-ahead) that do not track which request is current let a slow earlier response arrive after a newer one and clobber the fresh state with stale data. Tag each request with a monotonically increasing ID (or an `AbortController`) and apply a response only if it is still the latest.

```typescript
// BAD: a slow request for the old query can overwrite the new query's results
let results = $state<Item[]>([]);
async function search(q: string) {
  const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
  results = await res.json(); // may be the stale response landing last
}

// GOOD: ignore responses that are not from the latest request
let results = $state<Item[]>([]);
let latestRequest = 0;
async function search(q: string) {
  const id = ++latestRequest;
  const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
  const data = await res.json();
  if (id !== latestRequest) {
    return; // a newer search superseded this one
  }
  results = data;
}

// GOOD alternative: abort the previous fetch before starting a new one
let controller: AbortController | null = null;
async function search(q: string) {
  controller?.abort();
  controller = new AbortController();
  try {
    const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`, { signal: controller.signal });
    results = await res.json();
  } catch (e) {
    if ((e as Error).name !== "AbortError") throw e;
  }
}
```

**When to flag:** Any component with a fetch that can be triggered repeatedly (search-as-you-type, tab/filter switches, polling, refresh buttons) where the handler assigns the response to shared state without checking that it is still the current request or aborting the prior one.

**Search patterns:**
```bash
grep -rn 'await fetch(' --include="*.ts" --include="*.svelte" -A6 | grep -i 'state\|=.*await\|results\|data ='
```
## Broad Protocol Status Code Matching That Masks Real Failures

Catching a broad protocol status (FTP 550 `StatusFileUnavailable`, HTTP 400/404) to treat a benign case like "file not found" as success swallows the other conditions that share the code, such as "permission denied" or "quota exceeded". The real failure disappears.

```go
// BAD: every 550 is treated as a benign missing file
if ftpErr.Code == ftp.StatusFileUnavailable {
    return nil // also hides "550 Permission denied"
}

// GOOD: inspect the message to separate benign from real failures
if ftpErr.Code == ftp.StatusFileUnavailable {
    if strings.Contains(strings.ToLower(ftpErr.Msg), "no such file") {
        return nil // genuinely not found
    }
    return fmt.Errorf("ftp delete: %w", ftpErr) // permission/quota/etc. propagate
}
```

When to flag: an error handler that branches only on a broad/overloaded protocol status code to swallow a "benign" case, without inspecting the message payload to rule out the other conditions that share that code.

---


## OR-Predicate Exception Cross-Product (item 30)

**Escaped case.** A new predicate decided whether session/auth cookies get the `Secure`
attribute from the effective TLS config:

```go
func (c *Config) SessionCookiesSecure(settings *Settings) bool {
	if settings.Security.IsHTTPSBaseURL() { // clause A: reverse-proxy https
		return true
	}
	if c.RedirectToHTTPS { // clause B
		return true
	}
	return c.TLSEnabled && !c.AutoTLS // clause C: app terminates TLS, not AutoTLS
}
```

The real invariant has an OVERRIDE: **AutoTLS with the HTTP->HTTPS redirect disabled serves the full
app over plain HTTP directly** (on the ACME listener), so cookies must NOT be Secure there or login
over that HTTP path breaks. The gate's regression pass verified clause C excludes AutoTLS (so
AutoTLS-no-redirect with NO BaseURL correctly returned false) AND verified clause A (https BaseURL ->
true), but never the combination. With AutoTLS-no-redirect AND an https `BaseURL`, clause A fired
first and returned true, re-introducing the exact broken-login regression the rework was meant to
fix. CodeRabbit caught it (Major). Fix: evaluate the dominating exception FIRST.

```go
func (c *Config) SessionCookiesSecure(settings *Settings) bool {
	if c == nil {
		return false
	}
	if c.AutoTLS && !c.RedirectToHTTPS { // exception dominates every positive clause
		return false
	}
	if settings != nil && settings.Security.IsHTTPSBaseURL() {
		return true
	}
	if c.RedirectToHTTPS {
		return true
	}
	return c.TLSEnabled && !c.AutoTLS
}
```

**Root-cause reasoning gap.** The review verified each OR clause in isolation and, finding each
correct alone, declared the predicate correct. It did not enumerate the CROSS-PRODUCT: inputs where a
positive clause and the dominating exception are BOTH true. "Every clause is right on its own" is not
"the predicate is right when clauses co-occur."

**How to flag.** When a diff adds/changes a boolean predicate that ORs multiple independent signals AND
the domain has an override/exception that must dominate (a condition meaning "actually do NOT do the
thing regardless of the positive signals": serves-plain-HTTP, is-disabled, is-cancelled,
is-detached):

1. Confirm the dominating exception is evaluated FIRST (early-return), not after a positive clause.
2. For EACH positive clause, construct the input where that clause is true AND the exception condition
   holds, and require a test asserting the exception wins. A test suite that exercises each clause only
   in isolation is insufficient; demand the co-occurrence cases.
3. Nil-order: if the early-return exception dereferences the receiver/args, the nil guard must precede
   it (see the nil-safety note).

**Sub-case: URL-scheme classification needs an authority check.** `url.Parse` accepts `"https:"` and
the opaque `"https:host"` as `Scheme == "https"` with `Host == ""`. A predicate answering "is this a
usable https URL?" (e.g. to force Secure cookies for a reverse-proxy BaseURL) must require
`u.Host != ""` in addition to the scheme, or a malformed authority-less value over-sets the flag.
When enumerating a `url.Parse` input domain (also Agent 6 primitive-swap item 6), always include the
opaque/authority-less forms, not just empty/scheme-less/uppercase/whitespace/malformed.

**Carve-out.** A predicate with no dominating exception (all clauses are genuinely independent positive
signals) does not need cross-product tests; this fires only when one condition semantically overrides
the others.

---

## Empty Captured Output Treated as a Verdict (item 34)

Shell dialect of "a failure folded into the negative branch" (items 22, 28). Two
independent traps, both of which make a *failed* probe look like a *negative
answer*. Escaped in a prior run, where a probe reported the exact hosts
it existed to reject as clean.

### Trap A: command substitution strips trailing newlines

```bash
# BROKEN: a remote .bashrc containing `echo ""` prints one newline.
noise="$(migrate_ssh 'exit 0' 2>/dev/null)"
[ -z "$noise" ] && return 0        # <- reports CLEAN; the newline is gone
```

`$( )` strips **all** trailing newlines, so newline-only output is byte-identical
to no output. That mattered because the payload here is an rsync/tar stream: a
lone newline corrupts it exactly as a banner does (`protocol version mismatch --
is your shell clean?`). Verified against a real sshd:

| remote `.bashrc` | naive probe | actual rsync |
|---|---|---|
| `echo Welcome`   | NOISY | broken (caught) |
| `echo ""`        | CLEAN | **broken (missed)** |
| `printf "\n\n"`  | CLEAN | **broken (missed)** |

Fix: a sentinel, so the stripped newlines are not the last thing in the string.

```bash
noise="$(migrate_ssh 'exit 0' 2>/dev/null; printf X)"
noise="${noise%X}"
```

### Trap B: the substitution's exit status is the LAST command's

```bash
noise="$(cmd; printf X)"    # $? is printf's -> always 0. cmd's failure vanishes.
if ! noise="$(cmd; printf X)"; then ... fi   # same bug, still printf's status
```

A dropped connection produces no stdout, so it *also* reads as silence. The
consequence is not just the bypass: the run continues and blames whatever step
fails next (here, `remote_home_unresolved` for what was an SSH drop) -- a
misdiagnosis, which is worse than no diagnosis.

Fix: carry the status back inside the substitution and map it to a THIRD,
indeterminate outcome.

```bash
probe="$(cmd 2>/dev/null; printf 'X%s' "$?")"
rc="${probe##*X}"        # the status
noise="${probe%X*}"      # the output, newlines intact
[ "$rc" = "0" ] || { record_probe_failed "$rc"; return 1; }
```

### `|| true` inside a probe: decide per command, never sweep

`|| true` converts "could not answer" into a definite answer. Whether that is a
bug depends entirely on what non-zero MEANS for that specific command, so the
sibling probes two lines apart can need opposite treatment:

```bash
# FAIL-OPEN BUG: docker ps exits non-zero only when it could not answer
# (daemon down, user not in the docker group). `|| true` turns that into empty
# output -> "no container" -> "confirmed stopped" -> a live database is copied.
docker ps --filter name=x --format '{{.Names}}' 2>/dev/null || true

# CORRECT AND LOAD-BEARING: systemctl is-active exits non-zero to ANSWER
# "inactive". Removing `|| true` reports every stopped service as a probe
# failure and blocks every migration.
systemctl is-active x.service 2>/dev/null || true
```

**Check:** for each `|| true` / ignored status in a probe, state what non-zero
means for that command. Flag it when non-zero means "could not answer" and the
caller treats the result as authoritative. Do not generalise a fix across
siblings; pin BOTH decisions with tests, including the inverse (that the
load-bearing `|| true` must stay).

**Severity:** High when the negative branch authorises a destructive or
data-touching action (copying a database, deleting, overwriting).

**Carve-outs:** output where a trailing newline is genuinely insignificant and
the command cannot fail meaningfully (`printf` of a literal); probes whose caller
already treats any anomaly as indeterminate.

### Addendum to item 34: a declared safety property is a claim to attack, not a fact to inherit

How the fail-open `|| true` above escaped a reviewer who READ the exact line: the
function's comment declares "fails CLOSED", and the agent was examining the line
for a DIFFERENT hazard (login-banner corruption, as part of a banner sweep). It
answered the banner question correctly, wrote "guarded, safe" in its table, and
moved on -- certifying the line in general while having interrogated it for one
lens only. CodeRabbit, reading the same function fresh with a data-integrity
lens, flagged the `|| true` as Critical.

Two rules fall out:

1. **A per-lens examination certifies only that lens's question.** Never let a
   line's appearance in one sweep's "safe" column suppress other lenses on it.
2. **When a function DECLARES a safety property** ("fails closed", "never copies
   a live database", "idempotent"), do not verify the property's shape -- attack
   it: enumerate every operator inside that can silently convert a failure into
   an answer (`|| true`, ignored `$?`, `2>/dev/null` with the status unchecked,
   `$( )` trailing-newline stripping, grep/awk defaults) and justify each one
   against what non-zero/empty MEANS for that specific command. The comment
   biases the reviewer toward confirmation; the operators are where it lies.

## Recovery Flag Armed After Verification (item 35)

Escaped in a prior run (pre-existing, in a heavily-modified function,
read by four gate agents; caught by CodeRabbit as Major).

### The shape

```bash
# BROKEN: the flag rollback consumes is set only after the stop is CONFIRMED.
ssh -t ... 'sudo systemctl stop myservice.service' || true
if check_remote_stopped; then
    MIGRATE_STOPPED_REMOTE="1"        # <- verification ssh drops => never set
else
    migrate_rollback                  # <- sees "0", does not restart
    return 1
fi
```

The failure window: the stop LANDS, the verification round trip then fails
(dropped ssh, timeout). The flag is still "0", so `migrate_rollback` -- whose
one job is to undo what this run did -- walks away leaving the user's source
service down, on the machine they still depend on.

### The fix, and the asymmetry that makes it subtle

```bash
# Arm at the ATTEMPT: restarting a service that never stopped is a no-op,
# so pessimism costs nothing.
MIGRATE_STOPPED_REMOTE="1"
ssh -t ... 'sudo systemctl stop myservice.service' || true
if check_remote_stopped; then
    MIGRATE_STOPPED_REMOTE_EVER="yes"   # telemetry record: set on CONFIRMATION
else
    # Disarm only on positive confirmation the stop did NOT land (probe says
    # RUNNING). Stay armed on "could not tell" -- the stop may well have landed.
    [ "$MIGRATE_REMOTE_STATE" = "running" ] && MIGRATE_STOPPED_REMOTE="0"
    ...
fi
```

One event, two flags, two arm points, and they are NOT interchangeable:

| Flag | Consumer | Arm point | Failure it prevents |
|---|---|---|---|
| safety switch (`STOPPED_REMOTE`) | rollback | at the ATTEMPT, pessimistic | recovery skipped, service left down |
| evidence record (`_EVER`) | telemetry | on CONFIRMATION, accurate | report claims a stop that never happened |

**Check:** for every flag a rollback/cleanup/restore path reads, find where it is
assigned relative to the action it records. Assignment after a verification step
= the stranding window. Also flag a SINGLE variable serving both the safety and
the evidence role -- one of the two consumers is necessarily getting the wrong
arm point.

**Verify in tests by observation, not inspection:** stub the rollback to capture
the flag value it actually sees, then drive (a) confirmed-stop, (b)
verification-failure, (c) confirmed-still-running paths. Grepping the source for
assignment order proves nothing (Agent 7 item 15).

**Severity:** High when the recovery guards user-visible service state or data.

**Carve-out:** recovery actions that are not no-op-safe (a destructive
"restore") -- there, early arming is itself a hazard and the code needs a third,
indeterminate state plus an explicit decision, not a boolean.

## Unbounded Accumulation from Expandable Untrusted Input (item 37)

**Trigger:** a loop that reads units from attacker-supplied input until EOF and
accumulates them into one buffer, in a format where a small input unit can
expand to a much larger output unit.

```go
// The shape. Nothing here bounds len(out).
var out []byte
for {
    unit, err := r.ReadUnit()
    if errors.Is(err, io.EOF) { break }
    if err != nil { return nil, err }
    decoded, err := dec.Decode(unit)   // expansion happens here
    if err != nil { return nil, err }
    out = append(out, decoded...)
}
return out, nil
```

**Why this escapes review.** It sits next to a question reviewers DO ask, and
gets mistaken for it. The adjacent question is "this buffer is pre-sized from a
length field in the file, is that field trusted?" That is a real and separate
defect class (a header can claim 2^36 samples in a kilobyte), it is satisfying
to find, and the fix is a ceiling on the reservation. Having capped the
reservation, everyone feels resource exhaustion has been handled.

It has not. The reservation ceiling bounds what the decoder allocates BEFORE
reading, and says nothing about what the loop produces AFTER. The two questions
have different answers, different fixes, and no overlap:

| | declared-size question | accumulated-output question |
|---|---|---|
| attacker supplies | a lying header | genuinely expandable data |
| output is | smaller than claimed | exactly as large as it looks |
| fix | cross-check the claim, cap the reservation | limit the total, or stream |
| a reservation cap helps | yes | no |

**The escaped case (observed in a prior run).** `flac.DecodeInterleaved` pre-sized
its output from the FLAC STREAMINFO sample count. Two full gate runs, six Claude
agents, plus a fresh fix-wave reviewer, examined that reservation. They found
three real defects in it (an amplification vector, a ceiling that did not
achieve what its comment claimed, a trim that regressed honest files). Not one
asked what bounded the decode loop underneath.

A FLAC constant subframe encodes an entire block as one repeated sample value,
so an access unit holding the maximum 65535-sample block at 8 channels and
32 bits costs roughly 50 bytes on disk and decodes to 2,097,120 bytes, about
40,000x. Each further access unit costs ~50 bytes plus a 4-byte sample-table
entry. A file in the tens of kilobytes decodes to about a gigabyte, all of it
handed to the caller as one slice, with no API to ask for a limit. The external second-opinion reviewer found it, and only when the prompt explicitly said "attack it
again" after the reservation had already been fixed twice.

**What to do.** Ask the two questions separately and out loud. For the second,
phrase it as "what bounds the TOTAL this loop can produce?" and reject "the
input is bounded" as an answer on its own: derive the per-unit expansion ratio
from the format and multiply by how many units the input size affords. Then
require one of:

1. an exported limit (a config field, or a `DecodeLimit(r, maxBytes)` variant)
   returning a distinct error when exceeded;
2. a streaming or callback API that never accumulates;
3. an explicit, documented decision to leave it unbounded, stated on the
   exported doc comment so callers can see the exposure.

**Formats to apply this to:** any compressed audio with constant/silence
encodings (FLAC, ALAC), zip/gzip/zstd/brotli, RLE and image formats where
dimensions come from the header, XML entity expansion, deeply nested JSON or
protobuf, base64/hex decode of unbounded input, and any decoder whose output
length is a function of content rather than of input length.

**Severity:** High when the decoder is exported and the caller has no way to
impose a limit. Medium when it is internal but reachable from untrusted input.

**Carve-out:** a format whose expansion ratio is provably bounded by a small
constant (Opus decodes at most 5760 samples per channel per packet, so its
exposure is real but bounded and low), or a caller that already bounds input
size and is the only caller. Note the carve-out still deserves the check: the
bound should be stated, not assumed.

## Guard Added at One Site, Siblings Left Open (item 31)

**Trigger:** the diff adds a sanitizer, redactor, escaper, validator or bound anywhere.

**The reframe that catches it.** When a guard is added, the unit of work is the SOURCE value, not the
site where the defect was demonstrated. The finding named one call site because that is where someone
noticed it, not because that is where the hazard lives. Grep every consumer of that value and
enumerate the paths it can reach. Then either route them all through one helper (greppable, and a new
call site has an obvious thing to call) or state, per path, why it is safe.

**Ask explicitly: "is there a SUCCESS path that reaches this same sink?"** Reviewers watch error
branches, because that is where guards usually go, and a success path carrying the same hazard is
invisible to that attention pattern.

**The escaped case (recurred THREE times in one PR).** A 2xx response carrying an
`errors[]` array bypassed status classification entirely. Every reviewer examined the error branches;
the handler that returned HTTP 200 with errors in the body was never classified at all.

**The tell is asymmetry: one path has a test, its twin does not.** Before concluding the twin is
fine, count how many sites in the file already use the safe convention. A lone divergent site amid a
consistent convention is evidence FOR the finding, not against it.

**Build the table before reporting.** One row per function handling the input class, each saying what
it validates and where. Leave no cell silent. Either the guard is unnecessary in the first function
or missing in the second; there is no third answer, and resolving it takes seconds.

**Severity: inherit the guard's own.** A credential leak stays Critical or High at every site it
reaches, not just the one that was patched.

**A multi-part bound: a sibling that legitimately omits ONE part is the trap.** When the guard is a
BOUND made of more than one setting (connect timeout plus total timeout, retry count plus backoff cap,
read deadline plus write deadline), a sibling site often omits one of them for a genuinely good
reason, and that good reason reads as a complete answer for the whole site. In a prior run:
three review rounds argued the timeout flags on one `curl` probe while the file's other `curl` call
carried NO connect timeout, stalling every profile fetch for curl's 300-second default. It legitimately
omits the TOTAL cap, because a CPU profile really does run for 30 seconds, and nobody then asked about
the connect phase. Enumerate by grepping the PRIMITIVE's name rather than the function that was
edited, and in the table give each site a cell per part of the bound: an omission is only cleared once
you have said why THAT part is correctly absent, not why the site is special.

**Sibling rule.** When a defect class was fixed anywhere in the repo's recent history, grep for the
other sites in that class and state how many you checked. "Fixed in the marshaler" is not "fixed in
the codebase". See also the sibling-asymmetry half of "Doc-Comment Guarantees, Sibling Asymmetry, and
Remote Numbers", whose escaped case (`ResolveBaseURL` re-parsing its result while `ResolveControlURL`
returned its concatenation unvalidated, twenty lines away, giving a hostile SDP `a=control` a
request-line injection primitive) is the same hazard reached from the other direction.

## Sanitize-Then-Transform Ordering (item 32)

**Trigger:** any composition of the form `sanitize(transform(x))`. Flag it on sight.

`scrub(truncate(x))` reads fine and is backwards. Redaction is pattern-matching, so it needs the
WHOLE token present to match. Every transform that can split, shorten or reshape the token must run
AFTER the sanitizer, not before: truncate, split, chunk, encode, normalize, case-fold.

```go
// WRONG: the limit can cut through the middle of the secret,
// so ReplaceAll no longer matches and a prefix survives.
logLine := scrub(truncate(raw, maxLen))

// RIGHT: redact while the token is intact, then bound the result.
logLine := truncate(scrub(raw), maxLen)
```

**The escaped case.** A byte limit cut through the middle of a username, so
`ReplaceAll` no longer matched it and an 8-character prefix reached durable storage. **Both halves
were individually correct and individually tested.** The defect existed only in their composition,
which is why a per-function review passed it.

**Require the boundary test to SWEEP the offset.** A single fixture shorter than the limit, which is
the default thing to write, never exercises the case at all. The test must vary the input length so
that some case lands the cut mid-token.

**If both orderings exist in one package, that is itself the finding**, regardless of whether either
one currently leaks: the next caller will copy whichever it finds first.

## Remote-Chosen Destination for a Credentialed Request (item 33)

**Trigger:** a remote-supplied value decides where a request goes. Discovery, zone or region
responses, callback URLs, redirect targets, tenant base URLs.

**https answers how bytes travel, never who receives them.** Validating the scheme is the reflex, and
it is not the control that matters here. A `https://` URL supplied by an attacker is an encrypted
channel to the attacker.

**Require an ALLOWLIST, not a scheme check.** Pin to the domain already trusted for the bootstrap
step, and **DERIVE it from that endpoint** so the two cannot drift apart when someone edits one of
them. Match on a label boundary, not a substring:

```go
// Substring matching accepts trusted.example.evil.com.
if host == trusted || strings.HasSuffix(host, "."+trusted) { ... }
```

**Weight this higher in two conditions:**

1. **The bootstrap call is UNAUTHENTICATED.** The attacker needs no credentials to answer it, and
   harvests them by replying. This inverts the usual intuition that an unauthenticated endpoint is
   low-value.
2. **Credentials ride in CUSTOM headers.** Go's `http.Client` strips `Authorization`, `Cookie` and
   `Proxy-*` on a cross-origin redirect. It does not strip `X-Api-Key` or any other custom header, so
   a redirect to an attacker-chosen host forwards the credential intact.

**Severity: High.**

