# Agent 9: Performance (Rust lens)

**This file is the Rust lens.** Go files go to `patterns-agent9.md`, TS/JS/Svelte to
`patterns-agent9-ts.md`; read only your language's file. Rules do not transfer between them.
Neither Go's `sync.Pool` advice nor its escape-analysis advice has a Rust analogue (see "What does
NOT transfer from the Go lens" below), and the TS file's "object pools are an anti-pattern" is the
opposite of the truth here.

Scope: allocation and cloning on hot paths, iterator versus index codegen, bounds-check elimination,
`dyn` dispatch and monomorphisation cost, async task and channel overhead, lock contention, memory
layout, and the build profile the numbers were measured under.

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table over the assigned files. Classify each finding **[CHANGED]** or **[PRE-EXISTING]**.

## Evidence requirement (unique to this agent)

Performance claims need ground truth, and in Rust one mistake invalidates everything before the
analysis even starts.

**Measure in release. A debug build is not slow-but-proportional, it is a different program.**
Generic calls are monomorphised but not inlined into a shape the optimizer can work on, bounds
checks are never elided, integer arithmetic carries overflow checks, and `debug_assert!` runs. A ratio measured in debug says nothing
about release. Every number you quote states its profile, and `cargo bench` uses release by default
while `cargo test` does not.

- Run the crate's existing Criterion benches (`cargo bench -p <crate>`) when they cover the changed
  code. Criterion reports a confidence interval; quote it, not the point estimate.
- Corroborate allocation claims with a counting allocator or `dhat`, not by reading the code.
  "This clones" is an observation; "this clones per element on the request path" is a finding.
- For codegen claims (inlining, bounds checks, vectorization) read the actual output:
  `cargo asm`, `cargo llvm-lines`, or `RUSTFLAGS="--emit=llvm-ir"`. A claim the generated code
  contradicts is a false positive: drop it.
- `opt-level`, `lto`, `codegen-units` and `panic` in the profile change results by more than most
  diffs do. If the bench profile differs from the release profile, say so.

Any finding tooling cannot confirm must be labeled heuristic.

**Benchmark validity.** Confirm the benchmark's input actually reaches the branch you changed, and
wrap inputs and results in `std::hint::black_box` or the optimizer deletes the work you are timing;
a benchmark that measures nothing reports a spectacular win. Run comparisons interleaved rather than
sequentially, or thermal drift alone manufactures a regression. State machine state (load, thermal,
sample count) with any figure you publish.

## Fix policy (label EVERY finding `mechanical-fix` or `report-only`)

- **Mechanical and auto-fixable**: hoisting an allocation or a compiled `Regex` out of a loop;
  `&str`/`&[T]` instead of `String`/`Vec<T>` in a private signature; `with_capacity` where the final
  length is known; `entry()` instead of a `contains_key` plus `insert`; removing a `.clone()` whose
  value is not used afterwards; `iter()` instead of `into_iter().cloned()`.
- **Report-only** (judgment or measurement-dependent): switching a data structure, adding a pool or
  an arena, introducing `unsafe` for elision, restructuring for SIMD, changing a public signature to
  borrow, adding a dependency. Give the estimated impact and the exact command that would confirm
  it. The maintainer decides.

**Severity.** Critical: blocking IO or a `std::sync` lock held across an `.await` on a request path,
unbounded growth, O(n^2) on a hot path. High: per-element allocation or clone in a tight loop, a
`Regex` or `Instant`-format built per iteration, lock contention on every request. Medium: avoidable
copies, an unnecessarily wide integer in a large collection. Low: style.

## Checklist

1. **Cloning to satisfy the borrow checker**: a `.clone()` added to make code compile rather than
   because a copy is needed. On a hot path this is the single most common real regression in Rust,
   and it is invisible in review because it looks like ordinary code. Ask what the lifetime problem
   was; often the fix is to borrow earlier, restructure the scope, or return an index instead of an
   owned value. Severity High on a per-element path, Low elsewhere. Carve-out: the clone is of a
   `Copy` type or an `Arc` (see item 2).

2. **`Arc` clone versus deep clone, and `Arc` where a borrow would do**: `Arc::clone` is a relaxed
   atomic increment, not a copy, so it is cheap but not free, and doing it per element in a tight
   loop still contends the cache line. Conversely a `.clone()` on a `Vec` or `String` behind an
   `Arc` is a full copy that reads identically at the call site. Say which one the code does.
   Severity Medium.

3. **Allocation per iteration**: `String::new`/`format!`/`to_string`/`Vec::new`/`collect()` inside a
   loop where one buffer could be reused with `.clear()`, or a `Regex::new` compiled per call rather
   than once in a `OnceLock`/`LazyLock`. `format!` allocates unconditionally; `write!` into a reused
   `String` does not. Severity High.

4. **Missing `with_capacity` when the final size is known**: a `Vec` or `HashMap` grown from empty
   reallocates and copies on a geometric schedule. Only a finding when the size is known or cheaply
   bounded, and never when the count comes from untrusted input (that is Agent 2 item 37, an
   unbounded-growth hazard, and pre-sizing it makes the hazard worse).

5. **Iterator versus index, and bounds checks**: indexing in a loop keeps a bounds check the
   iterator form removes, and chained adapters usually compile to the same code as a hand-written
   loop. Do not claim either direction without reading the generated code. The genuinely mechanical
   win is hoisting a slice bind (`let s = &v[..n];`) so the check happens once. Severity Medium,
   and heuristic unless you looked at the asm.

6. **`collect()` into a temporary that is immediately consumed**: `.collect::<Vec<_>>()` followed by
   one `.iter()`, a `.len()`, or a single pass. The iterator was already lazy; the collect is the
   only allocation in the chain. Severity Medium. Carve-out: the collect breaks a borrow, terminates
   a lazy chain whose side effects must happen now, or is needed for a second pass.

7. **`dyn` dispatch on a hot path**: a `Box<dyn Trait>` or `&dyn Trait` call per element prevents
   inlining and the specialization that follows it. The counterweight is real: generics
   monomorphise, so making a hot trait generic can multiply compile time and instruction-cache
   footprint. Report the trade, do not apply it. Severity Medium, report-only.

8. **Async and task overhead**: `tokio::spawn` per item where a `JoinSet` or a bounded worker pool
   would do, an unbounded channel used as a queue with no backpressure, `.await` in a loop that
   serializes work `join_all`/`buffer_unordered` would overlap, and a future so large that moving it
   dominates (box a large future in a recursive or deeply-nested chain). Severity High when
   per-item; Medium otherwise.

9. **Lock granularity and contention**: a `Mutex` held across work that does not need it (IO,
   formatting, allocation), `RwLock` where every caller writes, a single global lock behind a
   per-request path. `parking_lot` is faster but does not fix a scope that is too wide. The
   correctness half of this (a guard held across `.await`) is Agent 2 item 4 and outranks the
   performance argument. Severity High on a request path.

10. **Memory layout and integer width**: field ordering leaving padding in a struct stored by the
    million, `Vec<Option<Box<T>>>` where a flat representation would do, an `enum` whose largest
    variant sets the size of every instance (box the outlier), and `usize`/`i64` where `u32` would
    halve a large array. Only a finding at scale: state the element count that makes it matter.
    Severity Medium.

11. **Hashing cost**: `HashMap` with the default SipHash on a hot lookup path of short keys, where a
    faster hasher is appropriate BECAUSE the keys are not attacker-controlled. State that
    precondition explicitly; the default exists to stop hash-flooding, and swapping it on a map keyed
    by user input trades a performance win for a denial-of-service. Severity Medium, report-only.

12. **String and UTF-8 work**: `to_lowercase()` per comparison rather than
    `eq_ignore_ascii_case`, `chars().count()` for a length check that `is_empty` or a byte bound
    would answer, repeated `String` concatenation with `+` where `push_str` into a reserved buffer
    would do, and `String::from_utf8_lossy` or `String::from(&str)` copying where
    `str::from_utf8` on a borrowed slice would not. (`String::from_utf8(Vec<u8>)` takes ownership
    and validates in place; it does not copy, so it is not the finding.)
    Severity Medium.

13. **The profile the change assumes**: a change justified by inlining, const-folding or
    vectorization that the crate's release profile does not enable (`opt-level = 1`,
    `codegen-units = 256`, `lto = false`, `debug-assertions = true` in release). Check
    `[profile.release]` in the workspace manifest before accepting the argument, and say what you
    found. Severity Medium.

## Detail Sections

## Why release-versus-debug comes first

Every other item on this list is conditional on this one, which is why it is in the evidence
requirement rather than the checklist.

In a debug build the compiler does not monomorphise-and-inline generic calls into a shape the
optimizer can work on, every slice index keeps its bounds check, every integer operation carries an
overflow check, and `debug_assert!` bodies run. The result is not "release, scaled by a constant".
Code dominated by generic iterator adapters can be an order of magnitude slower relative to a
hand-written loop in debug and identical to it in release, so a debug measurement can invert the
ranking of two candidates rather than merely deflating both.

Two practical consequences:

- `cargo bench` builds with the `bench` profile, which inherits from `release`. `cargo test` builds
  with `test`, which inherits from `dev`. A "benchmark" written as a `#[test]` that times a loop is
  measuring the debug build. Check which one produced any number you are handed.
- A crate can set `debug-assertions = true` or a low `opt-level` in `[profile.release]`, and some
  do deliberately. Read the manifest rather than assuming the defaults; item 13 exists for this.

## Cloning, and why it is the common case

The borrow checker rejects a program and the shortest path to a compiling one is `.clone()`. That is
a correct and often sensible move, and it is also how a per-element copy of a `String` or a `Vec`
ends up on a request path without anyone deciding to put it there. The tell is that the clone has no
corresponding need for a second owned value: the original is not used afterwards, or the clone is
immediately borrowed again.

Distinguish three cases and name which one you found:

- **The value is `Copy`.** `.clone()` on a `u64` or a `[f32; 4]` is free and is noise, not a
  finding.
- **It is an `Arc`/`Rc` clone.** A relaxed atomic increment. Cheap, and worth mentioning only when
  it happens per element in a loop hot enough for the refcount cache line to contend.
- **It is a deep copy.** `String`, `Vec<T>`, `HashMap`, or any struct containing them. This is the
  finding. Say how many bytes and how often.

The fix is usually structural (borrow earlier, hold an index, split a struct so the hot field can be
borrowed separately) rather than a local edit, which puts it in report-only unless it is genuinely a
one-line removal.

## What does NOT transfer from the Go lens

Read this before reusing an argument from `patterns-agent9.md`.

- **Escape analysis.** Go's optimizer decides heap-versus-stack and `-gcflags=-m` prints the
  decision. Rust decides by type: a `Box`, `Vec` or `String` is a heap allocation, everything else
  is not, and there is no equivalent report to read. The Go item's evidence command has no analogue,
  so a finding phrased as "this escapes" is not a Rust finding.
- **`sync.Pool`.** Rust has no standard equivalent, and pooling here means an explicit arena or
  object pool, which changes lifetimes and is always report-only.
- **Goroutine cost.** A goroutine has a stack; a Rust async task is a state machine with no stack of
  its own, so "too many tasks" and "too many goroutines" are different arguments with different
  thresholds. The Rust version of the concern is future SIZE, not task count.
- **GC pressure.** There is no collector, so allocation cost here is allocator cost plus cache
  behaviour, not collector work. An argument that reduces "GC pressure" does not translate; state
  the allocator-level claim instead and measure it.

Conversely, the Go lens's bounds-check and memory-layout items DO transfer nearly unchanged, and the
TS lens transfers almost nothing.
