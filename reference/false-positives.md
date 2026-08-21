# Static Analysis False Positive Patterns

Known-benign patterns. Filter findings against this list during Phase 3 triage, before any
project-specific memory suppression. Do NOT flag these as issues.

Filter these during Phase 3. Do NOT flag:

- **`math/rand` for non-security purposes**: jitter, backoff, load distribution are correct. Only
  flag for tokens, session IDs, CSRF nonces, or crypto.
- **`template.HTML()` on hardcoded constants**: compile-time constants are safe. Only flag when input
  comes from user data, DB fields, or HTTP params.
- **`os.Exit` in unrecoverable startup**: acceptable when the app genuinely cannot continue. Flag in
  request handlers or background goroutines.
- **Short variable names in domain math**: `r`, `g`, `b` in color math, `s` in sRGB linearization,
  `t` in PRNG state are standard.
- **Empty slice literals in tests**: `[]T{}` vs `var s []T` is intentional for JSON serialization and
  `assert.Equal`.
- **Cyclomatic complexity in config validation**: inherently branchy. Expected, not a design problem.
- **Intentional duplication in CPU-bound hot paths**: Go's inlining budget (cost < 80) means
  splitting hot loops into helpers forces non-inlined calls with register spilling. Giant functions,
  duplicated loops and hand-specialized variants are correct for per-byte/per-element processing. Do
  not flag function size, duplication, or "extract a helper" there. Signals of deliberate
  optimization: `//go:noinline` markers, build-tagged assembly, comments referencing inlining.
- **Intentionally swallowed non-critical cleanup errors during shutdown**: WAL checkpoint, cache
  flush, best-effort temp removal may be logged as a warning and discarded. Only flag a silent
  discard with NO log, or swallowing an error that leaves data corrupted.
- **Missing nil checks on internal dependencies that are non-nil by construction**: a dependency
  always set by the type's only constructor does not need a guard at every use. Reserve nil-guard
  findings for exported APIs and genuinely optional or externally-injected dependencies (typed nils
  included). **NOTE: this suppresses INTERNAL non-nil-by-construction deps only. It is NOT
  a licence to skip nil-safety on a NEWLY-ADDED EXPORTED function.** When the diff adds an exported
  symbol whose receiver or pointer argument is dereferenced and can plausibly be nil at some call
  site (e.g. it traces to a nullable global like a settings atomic pointer), Agents 2 and 3 SHOULD
  flag missing nil-safety as a real finding. External reviewers reliably flag this class.
- **Multiple `%w` verbs in a single `fmt.Errorf`**: legal and non-panicking since **Go 1.20** (it
  builds an error whose `Unwrap() []error` returns all of them; `errors.Is`/`As` still match each).
  Do NOT flag it as a panic or a broken sentinel when the module's `go` directive is 1.20+ (a
  review bot twice claimed this panics; it does not, and the author declined both). Only flag it
  when `go.mod` targets 1.19 or earlier. `%w` with a non-error argument is still a real error.
