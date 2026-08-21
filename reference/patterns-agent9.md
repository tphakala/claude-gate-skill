# Agent 9: Performance (Go lens)

Deep performance review of the changed code. **This file is the Go lens.** Rust files go to
`patterns-agent9-rust.md` and TS/JS/Svelte to `patterns-agent9-ts.md`; read only your language's
file. Several Go rules INVERT in JS (string `+=` in loops is fine there, array pre-sizing can
deoptimize, object pools are an anti-pattern), and the ones resting on escape analysis, `sync.Pool`
or GC pressure have no Rust analogue at all. Never apply one language's rules to the other.

Go scope: hot-path dispatch, heap allocations and escape analysis, bounds checks, goroutine and
channel overhead, `sync.Pool`, GC pressure, memory layout, SIMD kernel tails.

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table over the assigned files. Classify each finding **[CHANGED]** or **[PRE-EXISTING]**.

The category checklist with code examples, the hot/warm/cold path classification that MUST precede
any finding, the ecosystem-specific false-positive filters, the severity table and the verification
commands are in the sections below.

## Evidence requirement (unique to this agent)

Performance claims need ground truth.

- **Go:** corroborate dispatch, allocation and BCE findings with compiler output scoped to the
  changed packages (`go build -gcflags='-m -m'`,
  `go build -gcflags='-d=ssa/check_bce/debug=1'`), and run the package's existing benchmarks
  (`go test -bench=. -benchmem -run='^$'`) when they cover the touched code. **A finding the compiler
  output contradicts is a false positive: drop it.**
- **TS/Svelte:** run the covering `*.bench.*` Vitest bench when one exists, or a quick node
  micro-measurement for a pure function. Claims about JIT behaviour (deopts, megamorphic call sites)
  are unverifiable from source and stay heuristic and report-only.

Any finding tooling cannot confirm must be labeled heuristic.

**Benchmark validity.** Before quoting a number, confirm the benchmark's input actually reaches the
branch you changed: a benchmark whose input bypassed the optimised branch once reported a 44% win for
a change worth nothing. Run comparisons interleaved, not sequentially, or thermal drift alone
manufactures a claimed 2x regression. State the machine state (load, thermal, `-count`) with any
figure you publish.

## Fix policy (label EVERY finding `mechanical-fix` or `report-only`)

- **Mechanical, provably-safe fixes** go through normal triage and may be auto-fixed. Go: hoisting
  `regexp.MustCompile` out of a loop, pre-allocating with a known size, `strings.Builder` for loop
  concatenation, stopping a leaked `time.Ticker`. TS/Svelte: hoisting a constant `RegExp`, `Intl`
  formatter or collator out of a loop, building a `Set` for membership tests inside a loop, adding a
  missing rAF/interval cancel to effect cleanup, submodule imports for a heavy library.
- **Judgment or measurement-dependent changes are REPORT-ONLY.** Go: introducing `sync.Pool`, struct
  layout reordering, `unsafe` tricks, SIMD tail rework, buffer-reuse API changes. TS/Svelte:
  virtualization or windowing, memoization architecture, worker offloading, bundle splitting,
  streaming rewrites, any JIT or shape claim. Report each with its estimated impact plus the exact
  profiling command that would confirm it. **Optimizing without a measurement is how a perf nit
  becomes a correctness bug.** The maintainer decides.

## Severity

- **Critical**: unbounded allocation or goroutine growth, event-loop-blocking sync IO on a
  request/render path, O(n^2) on a hot path.
- **High**: per-element heap allocation, interface dispatch, or expensive-object construction in a
  tight loop; `$effect` fetch storms.
- **Medium**: suboptimal layout, avoidable copies, unthrottled high-frequency listeners.
- **Low**: minor BCE, style.

**When this agent runs, Agent 1 defers micro-performance (its item 11) to it** and keeps the
semantic-waste checks (N+1 fetches, missed parallelism, fetching for hidden UI).

---

## Detail Sections

Self-contained reference for the gate's Go performance lens: review categories with code examples, compiler-evidence commands, false-positive filters, and the profiling commands to attach to report-only findings. This file has no external skill dependencies.

> This is the GO lens. For TS/JS/Svelte files, read `patterns-agent9-ts.md` instead; do NOT apply these Go rules to JS (several invert there: string `+=` in loops is fine, array pre-sizing can deoptimize, object pools are an anti-pattern).

## Step 0: Establish the hot path before flagging anything

The single biggest false-positive source in performance review is flagging cold code. Before applying any category below, classify each changed function:

- **Hot**: called per-element, per-sample, per-frame, per-request, or per-detection; inside a loop over data; or covered by a `Benchmark*` function in its package (the manifest's `routing.perf` signal). Apply every category.
- **Warm**: called per-batch or per-connection. Apply categories 2, 4, 5, 7 only for per-iteration costs inside it.
- **Cold**: startup, config loading, shutdown, rare error paths, CLI plumbing. Do NOT flag allocation/dispatch nits here at all.

When unsure, trace one call chain upward; if you cannot show the function is reached from a loop or a high-frequency entry point, treat it as cold.

## 1. Hot-Path Dispatch Overhead

Interfaces, generics, and closures prevent inlining inside tight loops. Go's GC shape stenciling does NOT monomorphize generics; type-parameter method calls use interface-style dispatch.

**Check for:**
- Interface method calls inside per-element loops (measured 15-27% throughput loss)
- Generic type-parameter dispatch in tight loops (~15% loss)
- Closures passed into hot loops (~15% loss from register spilling)
- Functions exceeding the inlining cost budget (~80 units), especially when called in loops
- Cold-path logic (logging, error formatting) mixed into hot functions, inflating their inlining cost

```go
// BAD: Interface dispatch per element (274 MiB/s, -27% vs concrete)
func Store(t *Table, data []byte, h Hasher) {
    for i := uint32(0); i+4 <= uint32(len(data)); i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := h.Hash(v)  // CALL through itab every iteration
        t.Buckets[key] = i
    }
}

// GOOD: Concrete implementation, fully inlined (378 MiB/s)
func StoreConcrete(t *Table, data []byte) {
    for i := uint32(0); i+4 <= uint32(len(data)); i++ {
        v := binary.LittleEndian.Uint32(data[i:])
        key := (v * HashMul32) >> (32 - BucketBits)  // Inlined: IMULL + SHRL
        t.Buckets[key] = i
    }
}
```

The interface version spills loop variables to the stack around every `CALL`; the concrete version keeps them in registers. Same failure mode for `StoreGeneric[H Hasher]` (dictionary dispatch) and for a `hash func(uint32) uint32` parameter.

```go
// GOOD: Extract cold paths to keep the hot function under the inlining budget
func processRecord(r *Record, cfg *Config) error {
    if r.Name == "" {
        return errEmptyName  // Pre-allocated error, no fmt.Errorf
    }
    // ... hot logic only ...
    if cfg.Debug {
        logProcessed(r)  // Cold path in a separate (optionally //go:noinline) function
    }
    return nil
}
```

**Evidence:** `go build -gcflags='-m -m' ./<changed-pkg>/ 2>&1 | grep 'cannot inline\|inlining call'`

## 2. Heap Allocations in Hot Paths

Every heap allocation adds GC pressure; in hot paths small allocations compound.

**Check for:**
- Pointer returns from functions called in loops (forces heap escape)
- `fmt.Sprintf` / `fmt.Errorf` in hot paths (~80ns + 2 allocs; prefer `strings.Builder`/`strconv.Append*` or pre-allocated errors)
- Slice/map literals inside loops (reallocate each iteration)
- Interface boxing of value types (`any` parameters called with `int`/`float64` in loops)
- `append()` without pre-allocated capacity when the final size is known (`make([]T, 0, n)`)
- Returning `[]byte` that could be written into a caller-provided buffer
- `string(byteSlice)` conversions in loops (allocates a copy each time; the compiler elides it ONLY for direct map-lookup keys)

```go
// BAD: heap allocation per iteration (pointer return escapes)
for _, item := range items {
    r := newResult()  // func newResult() *Result { r := Result{...}; return &r }
    r.Process(item)
}

// GOOD: caller owns one stack value, reused
var r Result
for _, item := range items {
    r.Reset()
    r.Process(item)
}
```

**Evidence:** `go build -gcflags='-m -m' ./<changed-pkg>/ 2>&1 | grep 'escapes to heap\|moved to heap'`. Output guide: `moved to heap: x` = local heap-allocated; `leaking param: p` = parameter outlives the call; `does not escape` = fine.

## 3. Bounds Check Elimination (BCE)

Every slice/array access gets a bounds check unless the compiler proves safety; extra checks cost instructions and block optimizer transformations.

**Check for:**
- Multiple accesses `data[i]`, `data[i+1]`, `data[i+2]` without a hint load of the highest index first (`_ = data[i+3]` proves the whole range)
- Shift operations where the compiler cannot prove the amount is < 64 (add a semantically-no-op `& 63` mask)
- Loop bounds via a separate `length := len(data)` variable (can break the proof chain; use `len(data)` directly in the condition)
- Manual index arithmetic that obscures the index/length relationship

**Evidence:** `go build -gcflags='-d=ssa/check_bce/debug=1' ./<changed-pkg>/ 2>&1 | grep 'Found IsInBounds'`. Only flag checks inside loops the code actually runs hot.

## 4. Goroutine & Channel Overhead

**Check for:**
- Goroutine-per-item when a bounded worker pool / `errgroup.SetLimit` would batch work (10k items must not mean 10k goroutines)
- Unbuffered channels used as mutexes (`sync.Mutex` is ~5x cheaper)
- Channel sends in tight loops (~50-100ns each; batch into slices per send)
- `go func()` without size-bounded concurrency (goroutine explosion under load)
- `select` with many cases in a hot loop (linear scan)
- Goroutine launches inside `for range` without rate limiting

```go
// GOOD: bounded worker pool
g, ctx := errgroup.WithContext(context.Background())
g.SetLimit(runtime.GOMAXPROCS(0))
for _, item := range items {
    g.Go(func() error { return process(ctx, item) })
}
return g.Wait()
```

**Evidence:** goroutine profile via pprof, or `runtime.NumGoroutine()` instrumentation; for review purposes, the unbounded-launch shape is flaggable statically.

## 5. String & Slice Allocation Patterns

**Check for:**
- `+`/`+=` string concatenation in loops (O(n^2); use `strings.Builder` with `Grow`)
- Chained `strings.Replace`/`ReplaceAll` calls (each allocates a full copy)
- `append()` in loops without `make([]T, 0, expectedCap)`
- Repeated `strings.Split` on the same input
- `json.Marshal`/`Unmarshal` in hot paths (reflection-heavy; prefer a streaming `json.NewEncoder`, or code-generated marshalers where it matters)
- `regexp.Compile`/`MustCompile` inside loops or per-call function bodies (compile once at package level)

```go
// BAD: compiles the regex every iteration (~1us + allocs)
for _, line := range lines {
    re := regexp.MustCompile(`\d+`)
    results = append(results, re.FindString(line))
}

// GOOD: package-level compile, pre-allocated results
var reDigits = regexp.MustCompile(`\d+`)
results := make([]string, 0, len(lines))
```

## 6. sync.Pool Usage

**Check for:**
- Pool of pointers to small values (pointer overhead exceeds the object)
- Missing `Put()` on error/early-return paths (pool starves silently)
- Objects not fully reset before `Put()` (data leaks between uses; for slices, `Put(buf[:0])`)
- Pool access in code that runs infrequently (pool drains between GC cycles; pointless)
- Pool for types with finalizers (undefined interaction)

```go
// GOOD: pool with guaranteed reset + Put on all paths
buf := bufPool.Get().(*bytes.Buffer)
defer func() { buf.Reset(); bufPool.Put(buf) }()
```

## 7. GC Pressure & Object Layout

**Check for:**
- Pointer-heavy structs in large collections (every pointer is a GC root to scan): `map[K]*V` where `map[K]V` works, `[]*T` where `[]T` works, `*string` fields
- Finalizers on frequently allocated objects
- Large long-lived maps that grow but never shrink (`delete()` does not shrink the bucket array; consider periodic rebuild into a right-sized map)
- `time.Timer`/`time.Ticker` never stopped (uncollectable until fired/stopped)

**Evidence:** `GODEBUG=gctrace=1 ./binary`; red flags are GC CPU consistently > 5%, unbounded heap growth, or > 1 GC/second under steady load.

## 8. Memory Layout & Cache Efficiency

**Check for:**
- Struct fields ordered without regard to size (padding waste: group 8-byte, then 4-, 2-, 1-byte fields) or access pattern (hot fields scattered across cache lines)
- False sharing: two goroutines writing adjacent fields in one struct (pad to 64-byte cache lines or split the struct)
- Array-of-structs where struct-of-arrays would serve column-wise access (iterating positions should not drag velocities through cache)
- Large structs passed by value in hot calls (copies) vs small structs passed by pointer (forced escapes); both directions are wrong somewhere

**Evidence:** `go vet -fieldalignment ./<changed-pkg>/` for padding; benchmarks for the rest (report-only class).

## 9. Compiler Hints & Assembly Patterns

**Check for:**
- Cold-path helpers called from hot functions without `//go:noinline` (they inflate the caller's inlining budget)
- `//go:linkname` usage (fragile across Go versions)
- Assembly files (`.s`) without a portable Go fallback (build-tag pairing: `hash_amd64.s` + `hash.go` with `!amd64`)
- `unsafe.Pointer` arithmetic without justification
- Single-instruction helpers wrapped in Go calling convention (the call costs more than it saves; whole hot loops go in assembly, not fragments)

**Evidence:** `go tool objdump -s 'pkg.Func' binary`; in the disassembly, `CALL` inside a loop = not inlined, `MOVQ` to/from `(SP)` around it = spill overhead, `runtime.newobject` = heap alloc, `runtime.convT` = interface boxing.

## 10. SIMD / Vectorized Kernel Tails

A hand-vectorized kernel (assembly or archsimd) processing fixed-width blocks splits into a vector body plus a scalar remainder for `dim % width` trailing elements. That remainder is the easiest part to get wrong and the easiest to miss in benchmarks.

**Check for:**
- **Tail never benchmarked.** Benchmarks sizing every input as a width multiple never execute the scalar remainder. ALWAYS require a benchmark shape with `dim % width != 0` and one with `dim < width` (all-scalar). Real case: a 3x3 depthwise AVX2 kernel measured ~12x at width-aligned `wOut=64` but only 2.1x at `wOut=14` because 6 of 14 columns fell to the scalar tail; the aligned-only benchmark would have shipped the slow path silently.
- **Scalar remainder where an overlapping vector block would do.** For a PURE kernel (output depends only on input, no cross-call accumulation), reprocess the last `width` elements as one more vector block starting at `dim-width`, overlapping the aligned region: idempotent, correct, and keeps every element on the SIMD path (lifted the `wOut=14` shape above from 2.1x to 9.4x). Verify the overlapping load stays in bounds (`dim-width >= 0`).
- **Bounds checks in an unavoidable scalar tail.** Pre-slice the operand once and reference the highest index first so the per-element `IsInBounds` is elided.

**Evidence:** benchmark at width-multiple, non-multiple, and sub-width `dim`, compare per-element ns/op; BCE debug flag to count tail bounds checks.

## Severity Classification

| Severity | Criteria |
|----------|----------|
| **Critical** | Unbounded allocation/goroutine growth; O(n^2) introduced on a hot path |
| **High** | Heap allocation per element in a tight loop; interface dispatch in a hot loop; missing pre-allocation with known size on a hot path |
| **Medium** | Suboptimal struct layout; avoidable string copies; sync.Pool misuse; unstopped tickers |
| **Low** | Minor BCE opportunity; style preference (`strings.Builder` vs `bytes.Buffer`) |

## False Positive Filters (apply BEFORE reporting)

Do NOT flag:

- **Anything on a cold path** (see Step 0). Startup, config loading, error formatting on rare paths.
- **Interface dispatch outside tight loops**: per-request or per-batch dispatch is fine; 3-4ns is irrelevant when the loop body does microseconds of work.
- **Intentional code duplication for inlining**: giant functions and hand-specialized variants in CPU-bound paths are deliberate here (see the gate's static false-positive list); `//go:noinline` markers, build-tagged assembly, or inlining comments are the signal.
- **`math/rand` for non-security use**: jitter, backoff, load distribution.
- **`sync.Pool` absence for infrequently allocated types**: pools only help when allocation rate is high relative to GC cycles.
- **Value receiver on a large struct used once per request** (< 1KB: the copy is fine).
- **A finding the compiler evidence contradicts**: if `-m -m` shows the value does not escape, or the call IS inlined, the finding is wrong; drop it.

## Verification Commands (attach to every report-only finding)

| Finding class | Command |
|---------------|---------|
| Heap escapes | `go build -gcflags='-m -m' ./pkg/ 2>&1 \| grep 'escapes to heap\|moved to heap'` |
| Inlining failures | `go build -gcflags='-m -m' ./pkg/ 2>&1 \| grep 'cannot inline'` |
| Remaining bounds checks | `go build -gcflags='-d=ssa/check_bce/debug=1' ./pkg/ 2>&1 \| grep IsInBounds` |
| CPU hotspots | `go test -bench=X -cpuprofile=cpu.prof ./pkg/` then `go tool pprof -top cpu.prof` |
| Allocation hotspots | `go test -bench=X -memprofile=mem.prof ./pkg/` then `go tool pprof -alloc_objects mem.prof` |
| GC pressure | `GODEBUG=gctrace=1 ./binary` (flag GC CPU > 5%) |
| Struct padding | `go vet -fieldalignment ./pkg/` |
| Before/after | `go test -bench=. -benchmem -count=6 ./pkg/ > old.txt` (repeat after) then `benchstat old.txt new.txt`; treat < 3% as noise |

Benchmark conventions when running or proposing one: `-count=6` minimum for benchstat validity, `b.ReportAllocs()`, `b.SetBytes(n)` for throughput, `b.Loop()` (Go 1.24+), reset the timer after setup.

## Report Format

For each finding:

```
### [Severity] Category: short description  [CHANGED|PRE-EXISTING]  [mechanical-fix|report-only]

**File:** path/to/file.go:42
**Pattern:** what was found
**Evidence:** compiler/benchmark output that corroborates it (or "heuristic" for layout/pool/architecture findings)
**Impact:** estimated cost (allocs/op, ns/op, or qualitative)
**Fix:** concrete suggestion
**Verify:** the profiling command that confirms the fix
```

End with the standard COVERAGE table over the assigned Go files (FLAGGED (n) / CLEAN / N/A per file) and a summary: findings by severity plus the top 3 highest-ROI fixes.
