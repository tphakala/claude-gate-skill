# Agent 9: Performance (TS / Node / Svelte lens)

**This file is the TS/JS/Svelte lens.** Go files go to `patterns-agent9.md` and Rust files to
`patterns-agent9-rust.md`; read only your language's file. Several Go performance rules INVERT
here: string `+=` in loops is fine, array pre-sizing can deoptimize, and object pools are an
anti-pattern. The Rust lens inverts that last one back again, since pooling and arenas are a real
technique there. Never apply one language's rules to another.

Scope: event-loop blocking and accidental O(n^2), per-item construction of expensive objects (`Intl`
formatters, `RegExp`), allocation churn, timer and listener leaks that burn CPU, Svelte reactivity
cost, DOM and layout thrash, bundle size, and Node server hot paths.

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table over the assigned files. Classify each finding **[CHANGED]** or **[PRE-EXISTING]**.

**Evidence requirement.** Run the covering `*.bench.*` Vitest bench when one exists, or a quick node
micro-measurement for a pure function. Claims about JIT behaviour (deopts, megamorphic call sites)
are unverifiable from source and stay heuristic and report-only. Label any unconfirmed finding
heuristic.

**Fix policy: label EVERY finding `mechanical-fix` or `report-only`.**
- Mechanical and auto-fixable: hoisting a constant `RegExp`, `Intl` formatter or collator out of a
  loop; building a `Set` for membership tests inside a loop; adding a missing rAF or interval cancel
  to effect cleanup; submodule imports for a heavy library.
- Report-only (judgment or measurement-dependent): virtualization or windowing, memoization
  architecture, worker offloading, bundle splitting, streaming rewrites, any JIT or shape claim.
  Give the estimated impact and the exact profiling command that would confirm it. The maintainer
  decides.

**Severity.** Critical: event-loop-blocking sync IO on a request or render path, O(n^2) on a hot
path, unbounded growth. High: expensive-object construction in a tight loop, `$effect` fetch storms.
Medium: avoidable copies, unthrottled high-frequency listeners. Low: style.

---

## Detail Sections

Self-contained reference for the gate's performance lens over TS/JS/Svelte files. Written from this ecosystem's actual failure modes; it is NOT a translation of the Go lens, and several Go rules invert here (see the false-positive filters, which exist mostly to stop Go-brained advice).

## Step 0: Establish the hot path before flagging anything

Flagging cold code is the #1 false-positive source. Classify each changed function/component first:

- **Hot**: per-frame work (`requestAnimationFrame`, canvas/spectrogram drawing, Web Audio / audio-worklet processing), per-item work in large lists (all-detections tables, chart series), per-message SSE/WebSocket handlers, per-keystroke/mousemove/scroll handlers, per-request Node/server middleware, reactive computations that re-run on high-frequency state. A `*.bench.*` Vitest bench in the directory (the manifest's `routing.perf` signal) also marks the code hot.
- **Warm**: per-navigation, per-fetch, per-dialog-open. Flag only per-iteration costs inside them.
- **Cold**: `onMount`-once setup, settings screens, startup config, error paths. Do NOT flag allocation or micro-dispatch nits here.

When unsure, trace one call chain upward; if you cannot show the code runs per frame, per item of a large collection, per message, or per request, treat it as cold.

## 1. Event-Loop Blocking & Accidental O(n^2)

The event loop is the scarce resource; blocking it freezes every request (Node) or the whole UI (browser).

**Check for:**
- Synchronous IO on a request/render path: `fs.readFileSync`, `execSync`, sync crypto (`pbkdf2Sync`) inside handlers or component code
- `JSON.parse`/`JSON.stringify` of large payloads on the main thread per message/request (consider streaming, workers, or parsing once and caching)
- Long uninterrupted loops over data-scale inputs in UI code (yield with `requestIdleCallback`/chunking, or move to a worker)
- **Membership test inside a loop over the same collection**: `arr.includes(x)`/`indexOf`/`find` inside a loop over another array is O(n*m); build a `Set`/`Map` once outside the loop
- Repeated `.filter().map().reduce()` chains over the SAME large array in one hot function (each link allocates a full intermediate array; merge into one pass when the array is large and the path is hot; leave small/cold chains alone, they are idiomatic)

```ts
// BAD: O(n*m) on data-scale inputs
const newOnes = detections.filter(d => !existing.includes(d.id));

// GOOD: O(n+m)
const existingIds = new Set(existing);
const newOnes = detections.filter(d => !existingIds.has(d.id));
```

## 2. Per-Item Construction of Expensive Objects

Constructing a parser/formatter per element is the ecosystem's `regexp.MustCompile`-in-loop.

**Check for:**
- `new Intl.NumberFormat(...)` / `new Intl.DateTimeFormat(...)` / `new Intl.RelativeTimeFormat(...)` inside a loop, a per-item formatter callback, or a chart tick formatter (construction costs microseconds; `.format` costs nanoseconds; hoist and reuse, keyed by locale). This project's `frontend/src/lib/utils/formatters.ts` is the right home; check it does not already cache one.
- `new RegExp(pattern)` in a loop when the pattern is constant (hoist to module scope as a literal)
- `new Date(...)` parsing of the same string repeatedly per item; date-library round-trips per item
- Schema validators/parsers (zod `.parse` building schemas inline, `JSON.parse` of a constant) constructed per call

```ts
// BAD: constructs a collator per comparison, O(n log n) constructions per sort
detections.sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }));

// GOOD: one collator, reused
const collator = new Intl.Collator(locale, { sensitivity: "base" });
detections.sort((a, b) => collator.compare(a.name, b.name));
```

## 3. Allocation Churn in Hot Loops

GC pressure shows up as jank (dropped frames) rather than throughput loss.

**Check for:**
- Object/array literals created per frame or per item where a reused buffer works (particle/waveform/spectrogram data: prefer preallocated `Float32Array`/`Uint8Array` reused across frames)
- Spread-clone chains per item: `{...acc, [k]: v}` inside a `reduce` is O(n^2) allocation; mutate a local accumulator or use `Map`
- Closures allocated per element in hot paths when a hoisted function works
- Converting between typed arrays and regular arrays per frame (`Array.from(float32Array)` in a draw loop)

## 4. Timers, Listeners, Observers (perf angle: leaks that burn CPU)

**Check for:**
- `requestAnimationFrame` loops or `setInterval` not cancelled on component destroy (a leaked rAF loop redraws forever; in Svelte, the `$effect` must return the cancel function)
- `scroll`/`resize`/`mousemove`/`pointermove` listeners doing real work unthrottled (debounce/throttle, or `{ passive: true }` for scroll)
- `ResizeObserver`/`MutationObserver` callbacks that mutate what they observe (feedback loop)
- Multiple components each attaching their own window-level listener where one shared store works

## 5. Svelte Reactivity Hot Paths

Correctness of runes belongs to Agents 2/3 (invalid reactivity, missing cleanup). This lens takes the cost side:

**Check for:**
- Expensive work (`filter`/`sort` of large arrays, formatting) in a `$derived`/`$derived.by` whose dependencies are broader than its inputs, so it recomputes on unrelated state changes; narrow the dependencies or split the derived
- `fetch` inside an `$effect` with broad dependencies (a request storm: every unrelated state tick refires the fetch); key the effect on exactly the params the request uses
- An `$effect` that writes state it also reads (retrigger loop; shows up as CPU burn, not a crash)
- Large `{#each}` blocks (hundreds+ rows) without windowing/virtualization or pagination (report-only; virtualization is an architecture decision)
- New object/array/inline-closure props created per render passed to memoized/pure children (defeats their caching)
- Work in component top-level that belongs in `$derived` (runs once per instance vs on every dependency change: know which one you are flagging)

## 6. DOM & Layout Thrash (browser)

**Check for:**
- Interleaved layout reads and writes in a loop (`offsetWidth`/`getBoundingClientRect` then style writes, repeated): forces synchronous layout per iteration; batch reads, then writes
- Per-item inline style mutation where a class toggle or CSS variable works
- Canvas: gradients/patterns/paths reconstructed per frame instead of cached; missing offscreen canvas for static layers (spectrogram background vs moving cursor)
- Animating layout properties (`top`/`left`/`width`) where `transform`/`opacity` (compositor-only) works

## 7. Network & Data Shape on Hot Paths

Boundary: semantic waste (N+1 fetches, missed parallelism of independent awaits, fetching for hidden UI) is Agent 1's; do not duplicate it. This lens takes the per-render/per-tick mechanics:

**Check for:**
- Refetching on every reactive tick (see check 5's `$effect` fetch storm)
- Pulling an entire table into memory to render a page (missing `limit`/pagination on the API call feeding a list)
- Re-parsing/re-sorting a large response on every render instead of once at fetch time

## 8. Bundle & Startup Cost (report-only)

**Check for:**
- Importing a heavy library for one function (`import _ from "lodash"` for one `debounce`; full `d3` where `d3-scale` suffices; moment.js at all)
- A heavy, route-specific dependency imported statically into a shared chunk (candidate for dynamic `import()`)
- Large constant JSON inlined into the bundle instead of fetched/lazy-loaded

Evidence: build output sizes (`npm run build`, then compare dist asset sizes), or a bundle visualizer when configured. Never guess sizes.

## 9. Node Server Hot Paths

**Check for:**
- Unbounded `Promise.all(items.map(expensive))` fan-out on request paths (memory/socket spike; bound with a limiter)
- Building a full response array in memory where streaming works (`res.write` per chunk vs one giant `JSON.stringify`)
- Middleware doing per-request work that is request-invariant (compile/parse/read once at startup, close over it)

## Severity Classification

| Severity | Criteria |
|----------|----------|
| **Critical** | Sync IO blocking the event loop on a request/render path; leaked rAF/interval loop that runs forever; O(n^2) on data-scale inputs |
| **High** | Per-frame or per-item allocation/construction in rAF, audio, or large-list paths; `Intl`/`RegExp`/parser construction per element; `$effect` fetch storm |
| **Medium** | Intermediate-array chains over large arrays on warm paths; unthrottled high-frequency listeners; heavy import for one function |
| **Low** | Micro-optimizations; style preferences |

## False Positive Filters (apply BEFORE reporting; several Go rules INVERT here)

Do NOT flag:

- **String `+=` concatenation in loops.** V8 uses ropes; this is fine in JS, and `Array.join` is often slower. (Direct inversion of the Go rule.)
- **Missing array pre-allocation.** Do not recommend `new Array(n)`: it creates a holey array and can deoptimize the function. Plain `push` into `[]` is the fast path. (Inversion of Go's `make([]T, 0, n)` rule.)
- **Object pooling.** Modern GC nurseries make pools an anti-pattern for ordinary objects; only large `TypedArray`/`ArrayBuffer`/`AudioBuffer` reuse is legitimate. (No `sync.Pool` analogue.)
- **`.map().filter()` chains on small or cold arrays.** Idiomatic and readable; only flag on large arrays in hot paths.
- **Function references, small closures, and dynamic dispatch outside hot loops.** Idiomatic JS; the JIT inlines monomorphic sites.
- **JIT internals without a profile.** Claims about deopts, megamorphic call sites, or hidden-class churn are unverifiable from source alone; if you suspect one, label it heuristic, attach the profiling command, and keep it report-only.
- **Framework internals.** Svelte's compiled output and keyed-each diffing are efficient; flag user-code patterns only.
- **Anything on a cold path** (see Step 0).

## Evidence & Verification Commands

There is no compiler oracle like Go's escape analysis; the bar is:
(a) run an existing `*.bench.*` Vitest bench when one covers the touched code; (b) for a pure function, run a quick micro-measurement with node; (c) otherwise label the finding heuristic and attach the command below.

| Finding class | Command |
|---------------|---------|
| Existing bench | `npx vitest bench --run <file>.bench.ts` (compare before/after) |
| Pure-function micro-measure | `node --cpu-prof script.mjs` then inspect the `.cpuprofile` in DevTools, or bracket with `performance.now()` over enough iterations to exceed 100ms |
| Node request path | `node --cpu-prof server.mjs` under load, or `console.time`/`timeEnd` around the suspect stage |
| Browser render/jank | Chrome DevTools Performance recording of the interaction; long tasks > 50ms and forced-reflow markers are the signal |
| Memory churn | DevTools Memory allocation timeline, or `process.memoryUsage()` deltas in Node |
| Bundle size | `npm run build` and diff the dist asset sizes before/after |

## Fix Policy Labels

- **mechanical-fix** (safe without measurement): hoist a constant `RegExp`/`Intl` formatter/collator out of a loop; build a `Set` for membership tests in a loop; add the missing rAF/interval cancel to the effect cleanup; `{ passive: true }` on scroll listeners; replace a full-library import with the submodule import.
- **report-only** (needs measurement or product judgment): virtualization/windowing, memoization architecture, worker offloading, TypedArray/SoA refactors, bundle splitting, any JIT/shape claim, streaming rewrites.

## Report Format

Identical to the Go lens: per finding `[Severity] Category: description [CHANGED|PRE-EXISTING] [mechanical-fix|report-only]` with File, Pattern, Evidence (or "heuristic"), Impact, Fix, Verify; end with the COVERAGE table over assigned files and a summary with the top 3 highest-ROI fixes.
