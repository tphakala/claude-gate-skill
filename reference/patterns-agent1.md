# Agent 1: Reuse & Efficiency

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table (one row per assigned file: `FLAGGED (n)` / `CLEAN` / `N/A: <reason>`). Classify every
finding **[CHANGED]** or **[PRE-EXISTING]**.

## Checklist

1. **Existing utilities**: search for helpers that could replace newly written code. Look in utility
   directories, shared modules, and files adjacent to the changed ones.
2. **Duplicate functionality**: any new function duplicating existing functionality. Name the
   existing function.
3. **Inline logic**: hand-rolled string manipulation, path handling or type guards where a utility
   already exists.
4. **Unnecessary work**: redundant computations, repeated file reads, duplicate network/API calls,
   N+1 patterns.
5. **Missed concurrency**: independent operations run sequentially that could run in parallel.
6. **Hot-path bloat**: new blocking work on startup, per-request or per-render paths.
7. **Recurring no-op updates**: state/store updates in loops or handlers firing unconditionally with
   no change detection. Verify wrapper functions honor same-reference returns.
8. **TOCTOU**: pre-checking file/resource existence before operating. Operate directly and handle the
   error.
9. **Memory issues**: unbounded data structures, missing cleanup, event listener leaks.
10. **Overly broad operations**: reading whole files when a portion is needed, loading all items when
    filtering for one.
11. **Abstraction dispatch in tight loops**: interfaces, generics or closures called per-element in
    hot loops where a concrete implementation exists. Go's GC shape stenciling does not monomorphize;
    each call goes through interface-style dispatch (15-27% throughput loss). Flag only when the
    abstraction adds no value at the call site. **When Agent 9 is dispatched it owns this check with
    compiler evidence; skip it here** and keep the semantic-waste checks.
12. **Redundant install of an already-declared dependency**: a changed build/CI/task step
    installing a package already in the dependency manifest is redundant, and an UNPINNED install
    also drifts the locked version. Grep the manifest (an UNCHANGED file, not just the diff) before
    accepting any named install step. Keep genuinely-extra actions (`npx playwright install` for
    browser binaries). Carve-out: a tool deliberately kept OUT of the manifest. Read the detail
    section "Redundant Install of an Already-Declared Dependency (item 12)".

---

## Detail Sections

## Abstraction Dispatch in Tight Loops

Go's generics use GC shape stenciling, not full monomorphization. Method calls on type parameters go through interface-style dispatch. In per-element hot loops, this costs 15-27% throughput.

```go
// BAD: Interface dispatch per element (274 MiB/s vs 378 MiB/s concrete)
type Hasher interface {
    Hash(v uint32) uint32
}

func Store(t *Table, data []byte, h Hasher) {
    for i := uint32(0); i+4 <= end; i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := h.Hash(v)  // Non-inlined CALL every iteration
        t.Buckets[key] = i
    }
}

// BAD: Generic type parameter - still not inlined (320 MiB/s)
func StoreGeneric[H Hasher](t *Table, data []byte) {
    var h H
    for i := uint32(0); i+4 <= end; i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := h.Hash(v)  // Interface-style dispatch despite generics
        t.Buckets[key] = i
    }
}

// BAD: Closure prevents inlining (322 MiB/s)
func StoreClosure(t *Table, data []byte, hash func(uint32) uint32) {
    for i := uint32(0); i+4 <= end; i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := hash(v)  // Closure call forces register spill/reload
        t.Buckets[key] = i
    }
}

// GOOD: Concrete implementation, fully inlined (378 MiB/s)
func StoreConcrete(t *Table, data []byte) {
    for i := uint32(0); i+4 <= end; i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := (v * HashMul32) >> (32 - BucketBits)  // Inlined arithmetic
        t.Buckets[key] = i
    }
}
```

**Why the assembly differs:** The concrete version keeps loop variables in registers throughout. Generic/interface/closure versions emit `CALL BX` each iteration, forcing the compiler to spill registers to the stack before the call and reload them after. This register trashing is the main cost, not just the indirect jump.

**When to flag:** Interface, generic, or closure dispatch inside a loop that processes data per-byte, per-element, or per-record. The abstraction must provide real value (swappable implementations used at multiple sites) to justify the overhead.

**When NOT to flag:** Abstraction called once per batch, per-request, or per-file. The 3-4ns dispatch cost is irrelevant outside tight loops.

**Search patterns:**
```bash
# Find interface method calls inside for loops (manual review needed)
grep -rn 'for.*range\|for.*:=.*;' --include="*.go" -A20 | grep '\.\(Hash\|Process\|Transform\|Encode\|Decode\)('

# Find closures passed to functions with "each/loop/process" in name
grep -rn 'func.*func(' --include="*.go"
```

## Duplicated System-Detection Logic

The same environment-detection or validation rule (timezone resolution, OS probing, hardware enumeration, path validation) is implemented in more than one place, e.g. once in interactive setup and again in service/unit generation. When one copy is fixed or gains a fallback, the other drifts and silently behaves differently.

**When to flag:** Two or more code paths that independently compute the same derived system fact or run the same validation. Extract a single helper and call it from every site. Especially watch setup wizards vs. headless/service code paths.

**Search patterns:**
```bash
# Look for the same detection primitive in multiple files
grep -rn 'timedatectl\|/etc/localtime\|zoneinfo\|runtime.GOOS\|os.Hostname' --include="*.go" --include="*.sh"
```

## Synchronous Work in a Fire-and-Forget Endpoint

An HTTP handler whose contract is "accept and return 202/queued fast" runs a synchronous DB query, file read, or external call inline before responding. This blocks the response and adds latency to an endpoint that should hand off and return immediately.

```go
// BAD: DB lookup blocks the "accepted" response
func (h *Handler) Enqueue(c echo.Context) error {
    job := parseJob(c)
    if h.db.Exists(job.ID) {        // synchronous query on the request path
        return c.JSON(http.StatusConflict, errDup)
    }
    h.queue <- job
    return c.JSON(http.StatusAccepted, okResp)
}

// GOOD: hand off immediately; do the lookup in the worker
func (h *Handler) Enqueue(c echo.Context) error {
    h.queue <- parseJob(c)
    return c.JSON(http.StatusAccepted, okResp)
}
```

**When to flag:** A handler that returns Accepted/queued/started status but does DB, disk, or network work before sending the response. Move it into the background goroutine/worker.
**When NOT to flag:** Endpoints whose contract is synchronous (they must return the queried result to the caller).

## Local Aliases for Imported Exported Constants

Defining a package-local constant that just re-points to an exported constant from another package (e.g. `const stateRunning = ffmpeg.ProcessStateRunning`). It pollutes the local namespace and silently diverges if the upstream value changes, since the alias must be hand-synced.

```go
// BAD: redundant local alias
const ffmpegStateRunning = ffmpeg.ProcessStateRunning
switch s { case ffmpegStateRunning: ... }

// GOOD: use the imported constant directly
switch s { case ffmpeg.ProcessStateRunning: ... }
```

**When to flag:** A local `const`/`var` whose entire value is another package's exported symbol, used only to shorten a reference. Use the imported symbol directly.

## Inline SVG / Chart Markup Instead of the Project Component

Hand-rolled `<svg>` charts, sparklines, or icon markup duplicate styling and behavior that an existing project component already provides. The inline copy drifts from the shared component on theming, accessibility, and responsiveness, and has to be maintained separately.

**When to flag:** Raw `<svg>` chart/graph construction or a copied icon block in a Svelte component when the project ships a chart helper or icon component for the same purpose. Reuse the established component. (Verify the component exists first; do not assume an API.)

**Search patterns:**
```bash
# Inline SVG / path markup in components
grep -rn '<svg\|<path d=' --include="*.svelte"
```

## Fetching Data for Hidden UI Components

A component kicks off its initial fetch, polling interval, or SSE/reconnect logic even when it is not rendered in the current layout (hidden tab, collapsed panel, disabled feature). This wastes client bandwidth and battery and burns backend resources producing data the user never sees.

```svelte
<script>
// BAD: polls even when the panel is not shown
$effect(() => {
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
});

// GOOD: gate all fetch/interval/reconnect logic on visibility
let visible = $derived(layout.showPanel);
$effect(() => {
    if (!visible) return;
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
});
</script>
```

**When to flag:** Initial fetch, `setInterval` polling, or SSE/WebSocket setup in a component that can be conditionally hidden, without a visibility guard.

## Per-Request http.Client / http.Transport

Constructing a new `http.Client` (or `http.Transport`) inside a request handler or per-call wrapper. Each `http.Transport` owns its own connection pool and background goroutines, so building one per request defeats keep-alive, exhausts sockets, and leaks goroutines under load.

```go
// BAD: new transport (and pool) on every request
func (h *Handler) proxy(c echo.Context) error {
    client := &http.Client{Transport: &http.Transport{}}
    resp, err := client.Do(req)
    // ...
}

// GOOD: one shared client at service/package level, reused everywhere
var sharedClient = &http.Client{
    Timeout:   10 * time.Second,
    Transport: &http.Transport{MaxIdleConnsPerHost: 16},
}
```

**When to flag:** `&http.Client{}` or `&http.Transport{}` created inside a handler, loop, or per-call helper. Hoist it to a package-level or injected singleton.
**When NOT to flag:** A deliberately isolated client built once at startup for a distinct upstream with different timeout/TLS settings.

**Search patterns:**
```bash
grep -rn '&http.Transport{\|http.Client{' --include="*.go" | grep -v '_test.go'
```

## Rebuilding Options Already Passed Down

A handler calls an option/query-builder to assemble list or filter options when an upstream wrapper or middleware already built the identical options and passed them in. This is duplicated CPU work and two builders that can silently diverge.

```go
// BAD: wrapper builds opts, handler rebuilds the same opts
func (h *Handler) List(c echo.Context, opts QueryOptions) error {
    opts = buildQueryOptions(c)   // discards the opts the wrapper already built
    return h.store.List(opts)
}

// GOOD: use the options handed down
func (h *Handler) List(c echo.Context, opts QueryOptions) error {
    return h.store.List(opts)
}
```

**When to flag:** A function that receives a prebuilt options/config struct but reconstructs it locally instead of using the passed-in value.

## Pointer Fields in JSON Read Models

Read-only models (structs only used to unmarshal API responses or DB rows) declare optional fields as pointers. Pointers add dereferences, nil-checks, and GC pressure for no benefit on a read path, where you never need to distinguish "absent" from "zero".

```go
// BAD: pointers on a read-only model
type DetectionView struct {
    Score   *float64 `json:"score,omitempty"`
    Comment *string  `json:"comment,omitempty"`
}

// GOOD: value types with omitzero (Go 1.24+) on read models
type DetectionView struct {
    Score   float64 `json:"score,omitzero"`
    Comment string  `json:"comment,omitzero"`
}
```

**When to flag:** Pointer fields on a struct used purely for reading/serializing output.
**When NOT to flag:** PATCH/update request bodies where a pointer (with `omitempty`) is the intended way to tell "field omitted" apart from "explicitly set to zero".

## Sizing Hot-Loop Scratch Buffers to Exactly len(input)

In a streaming loop where input size fluctuates slightly, allocating a scratch/output buffer to exactly `len(input)` each iteration triggers a fresh allocation and copy whenever the size ticks up by even one element. Grow capacity geometrically so allocations amortize to O(1).

```go
// BAD: reallocs whenever the next chunk is slightly larger
func (r *Resampler) process(in []float32) {
    if cap(r.scratch) < len(in) {
        r.scratch = make([]float32, len(in)) // exact fit, reallocates often
    }
    r.scratch = r.scratch[:len(in)]
}

// GOOD: double when growing, so growth happens O(log n) times total
func (r *Resampler) process(in []float32) {
    if cap(r.scratch) < len(in) {
        newCap := cap(r.scratch) * 2
        if newCap < len(in) {
            newCap = len(in)
        }
        r.scratch = make([]float32, len(in), newCap)
    }
    r.scratch = r.scratch[:len(in)]
}
```

**When to flag:** A reused buffer in a per-frame/per-chunk hot loop reallocated to the exact input length on each pass.
**When NOT to flag:** One-shot allocations outside a loop, or buffers whose size is fixed.

---


## Redundant Install of an Already-Declared Dependency (item 12)

12. **Redundant install of an already-declared dependency** (CI/build/Taskfile): a changed build/CI/task step that installs a named package (`npm install [-D] <pkg>`, `pip install <pkg>`, `go install`, `apt-get install <pkg>`) whose name is ALREADY declared in the project's dependency manifest is redundant work, and an UNPINNED install (`npm install -D foo` with no version) additionally drifts the locked version and dirties the workspace at runtime. When you see such a step, grep the manifest (`package.json` dependencies/devDependencies, `requirements.txt`/`pyproject.toml`, `go.mod`) for the package; if it is already declared, flag the install as redundant (the manifest install already covers it, e.g. `npm install` installs all devDependencies) and recommend dropping it (keep only the genuinely-extra action, e.g. `npx playwright install` for browser binaries). This requires reading the manifest, an UNCHANGED file, not just the diff. Carve-out: a tool deliberately kept OUT of the manifest to avoid weighing down the default install AND not declared there. (Escaped once: an `e2e-install` step reinstalled `@playwright/test`/`playwright`/`@axe-core/playwright` already in `package.json` devDependencies.)
