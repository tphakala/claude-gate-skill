# Agent 3: Quality & Patterns Reference (part 2)

Continuation of patterns-agent3.md. Agent 3 must read BOTH files.

## Magic Numbers and API-Contract Literals in Application Code

Inline numeric literals (UI widths, audio scaling factors, sample rates, pagination limits, timing intervals, progress increments) and repeated backend-contract strings scattered across application code. They hide intent, invite typos, and create multiple sources of truth that drift when one site is updated and another is missed.

```typescript
// BAD: meaning is opaque, and the same limit is retyped in three components
const rows = data.slice(0, 25);
const barWidth = (value + 80) / 80 * 100; // what are 80 and 100?

// GOOD: named constants carry the intent
const DEFAULT_PAGE_SIZE = 25;
const DBFS_FLOOR = -80;
const FULL_WIDTH_PCT = 100;
const rows = data.slice(0, DEFAULT_PAGE_SIZE);
const barWidth = ((value - DBFS_FLOOR) / -DBFS_FLOOR) * FULL_WIDTH_PCT;
```

When to flag: a non-test file uses a bare number in a calculation, threshold, interval, limit, or layout span whose meaning is not obvious from context, or repeats the same contract string literal across files. Do not flag self-evident values (0, 1, 2, 100 for percent, indices in tiny local loops).

Search patterns:
```bash
# Numeric literals in TS/Svelte calculations (manual triage)
grep -rn '[-+*/] *[0-9]\{2,\}\b' --include="*.ts" --include="*.svelte" | grep -v '\.test\.\|\.spec\.'
# Repeated contract strings (e.g. a backend mode value) used across files
grep -rn '"downmix"\|"passthrough"' --include="*.ts" --include="*.go" | grep -v '_test\.\|\.test\.'
```

## Missing ARIA Alerts on Dynamic Error and Status Messages

Error or status text that is rendered conditionally but is not announced to assistive tech. Screen-reader users never learn the operation failed; they just see an unresponsive UI.

```svelte
<!-- BAD: appears visually, silent to screen readers -->
{#if error}
  <div class="text-red-600">{error}</div>
{/if}

<!-- GOOD: announced urgently when it appears -->
{#if error}
  <div role="alert" aria-live="assertive" class="text-red-600">{error}</div>
{/if}
```

When to flag: any conditionally rendered error/failure message, async-load failure block, or validation message that lacks `role="alert"` (errors) or `role="status"` (non-urgent status). Note: `role="status"` already implies `aria-live="polite"`, so do not add both (that is its own smell, below).

Search patterns:
```bash
# Error containers without an alert role
grep -rn '{#if error\|{#if .*Error\|class=".*text-red' --include="*.svelte"
```

## Disabled Controls Without an Explained Reason

Buttons and inputs disabled by a condition (loading, invalid input, missing permission) with no human-readable reason exposed. Sighted users do not know why it is greyed out, and screen-reader users get nothing.

```svelte
<!-- BAD: no reason given, sighted or otherwise -->
<button disabled={loading}>{$t('actions.refresh')}</button>

<!-- GOOD: reason exposed via title + linked status text for screen readers -->
<button disabled={loading} title={loading ? $t('status.refreshing') : ''}
        aria-describedby={loading ? 'refresh-status' : undefined}>
  {$t('actions.refresh')}
</button>
{#if loading}<span id="refresh-status" class="sr-only">{$t('status.refreshing')}</span>{/if}
```

When to flag: a `disabled={...}` control whose gating condition is non-obvious and that provides no `title`, tooltip, or `aria-describedby` explaining why. Skip trivially obvious cases (a Submit button disabled during an in-progress submit with a visible spinner already labelled).

## Redundant ARIA That Duplicates Implicit Roles

Adding an attribute that a semantic role already implies. It bloats markup and can produce double announcements or unpredictable behavior across screen readers.

```svelte
<!-- BAD: role="status" already implies aria-live="polite" -->
<div role="status" aria-live="polite">{message}</div>

<!-- GOOD: rely on the implicit behavior -->
<div role="status">{message}</div>
```

When to flag: `aria-live="polite"` alongside `role="status"`, `aria-live="assertive"` alongside `role="alert"`, or `role="button"` on an actual `<button>`. Remove the redundant attribute. Low severity; do not over-weight.

Search patterns:
```bash
grep -rn 'role="status".*aria-live\|aria-live.*role="status"\|role="alert".*aria-live' --include="*.svelte"
```

## Weak Typing for i18n Translation Keys

Translation keys passed as bare `string` in component props or config. The compiler cannot catch a typo, so a misspelled key fails silently at runtime, showing the raw key or nothing.

```typescript
// BAD: any string compiles, typos surface only at runtime
interface FieldConfig { labelKey: string; }

// GOOD: constrain to the generated key union
import type { TranslationKey } from '$lib/i18n';
interface FieldConfig { labelKey: TranslationKey; }
```

When to flag: a prop, field, or function parameter that holds an i18n key but is typed `string` instead of the project's generated key union. Also flag `as string` casts that launder an arbitrary value into a key position.

Search patterns:
```bash
grep -rn 'Key:\s*string\|labelKey\|titleKey\|messageKey' --include="*.ts" --include="*.svelte"
```

## Module-Scoped Logger Reuse

A logger instantiated inside functions or per call instead of once at package scope. It wastes allocations and produces inconsistent module tagging.

```go
// BAD: builds a new scoped logger on every call
func (h *Health) Check() {
    log := logger.Global().Module("health")
    log.Info("running check")
}

// GOOD: one package-scoped logger, reused
var log = logger.Global().Module("health")

func (h *Health) Check() {
    log.Info("running check")
}
```

When to flag: `logger.Global().Module(...)` (or equivalent logger construction) called inside a function body, especially in a hot path or a method invoked repeatedly, when a package-scoped `var log` would do.

Search patterns:
```bash
grep -rn 'logger\.\(Global\|New\|For\)\|slog\.New' --include="*.go" | grep -v '_test.go'
```

## Raw Global Logger in a Scoped Module

Using raw `slog.Error`/`slog.Info` (or another global logging primitive) inside a subsystem that has a designated scoped logger. The output loses the module field, contextual fields, and consistent formatting, so it cannot be filtered or traced like the rest of the subsystem.

```go
// BAD: bypasses the module's scoped logger and its context fields
slog.Error("health check failed", "err", err)

// GOOD: use the module logger, carry request context
log.WithContext(ctx).Error("health check failed", "err", err)
```

When to flag: a direct `slog.*`, `log.Printf`, or other global logging call inside a package that defines or imports a scoped/module logger. Route it through the scoped logger with structured fields.

Search patterns:
```bash
grep -rn 'slog\.\(Debug\|Info\|Warn\|Error\)\|^\s*log\.Print' --include="*.go" | grep -v '_test.go'
```

## Misleading Log Labels and Lost Diagnostic Context

A log line labels a composite or transformed value with a name that describes only part of it, or a refactor replaces a context-rich status string with a simplified one. Either way the log contradicts reality and slows debugging.

```go
// BAD: label says "base backoff" but the value includes the penalty
log.Infof("base backoff: %v", base+penalty)

// GOOD: log the components, or label the total accurately
log.Infof("backoff base=%v penalty=%v total=%v", base, penalty, base+penalty)
```

```go
// BAD: a refactor strips the source count and last-event time
log.Warn("source unhealthy")

// GOOD: preserve the diagnostic context operators rely on
log.Warnf("source unhealthy: %d active, last event %s ago", active, time.Since(last))
```

When to flag: a log label that names one component of a computed value, or a changed log statement that drops counts, IDs, timing, or other detail the prior message carried.

## Logging the Requested Limit Instead of the Actual Count

A log reports the input limit parameter rather than the number of items actually returned after filtering. The log claims N processed when fewer were, which derails debugging of truncation and filtering logic.

```go
// BAD: logs what was asked for, not what was returned
results := q.Fetch(ctx, limit)
log.Debugf("returned %d detections", limit)

// GOOD: log the real result count
results := q.Fetch(ctx, limit)
log.Debugf("returned %d detections", len(results))
```

When to flag: a log statement near a query/fetch that prints the limit/page-size parameter where it should print `len(results)`.

## High-Frequency Read Endpoint Logged at Info

Info-level logging on a polling or high-frequency GET endpoint. Every poll emits a line, drowning real signal and burning storage and I/O.

```go
// BAD: every status poll logs at Info
func (h *Handler) GetStatus(c echo.Context) error {
    log.Infof("status requested by %s", c.RealIP())
    return c.JSON(http.StatusOK, h.status())
}

// GOOD: routine reads belong at Debug
func (h *Handler) GetStatus(c echo.Context) error {
    log.Debugf("status requested by %s", c.RealIP())
    return c.JSON(http.StatusOK, h.status())
}
```

When to flag: an Info/Warn log on a read-only endpoint that the frontend or clients poll (status, health, recent detections, metrics). Downgrade routine hits to Debug; keep Info for genuine state transitions. (This complements the hot-path logging guidance above, which targets loops and per-request middleware.)

## Missing Early Return Leaves Dead Nesting

A function keeps executing (and nesting) after a state check already proves there is nothing to do. An early return flattens the code and avoids wasted work.

```go
// BAD: proceeds into eviction logic even when nothing needs evicting
func (c *Cache) maybeEvict() {
    if c.size() > c.max {
        // ... 30 lines of eviction, all guarded by this one if
    }
}

// GOOD: bail out early, keep the body flat
func (c *Cache) maybeEvict() {
    if c.size() <= c.max {
        return
    }
    // ... eviction logic at top level
}
```

When to flag: a function whose entire body sits inside one leading `if`, or that runs an expensive operation (sort, eviction, allocation) without an early return for the empty/no-op case.

## Inconsistent Nullish Fallbacks Within a Component

The same variable is guarded with `??` in one spot but dereferenced unguarded a few lines later. Either the fallback is dead code (the value is never null) or the unguarded access is a latent crash. Pick one.

```svelte
<script>
// BAD: guarded for the bar width, unguarded for the label
let pct = $derived((value ?? 0) / max * 100);
</script>
<div style="width:{pct}%"></div>
<span>{value.toFixed(1)}</span> <!-- crashes if value is null -->

<!-- GOOD: consistent treatment once nullability is decided -->
<span>{(value ?? 0).toFixed(1)}</span>
```

When to flag: a variable accessed both with and without a nullish guard in the same component. Resolve its true nullability and apply the guard everywhere or nowhere. Do not flag a single guarded access just because an unguarded sibling exists; first confirm the type actually permits null.

## Imperative DOM Manipulation in a Declarative Framework

Reaching for `document.getElementById`, manual `dispatchEvent`, or direct attribute pokes inside a Svelte component to drive state. It bypasses reactivity, hard-codes fragile element IDs, and breaks encapsulation.

```svelte
<script>
// BAD: imperative escape hatch into the DOM
function openPanel() {
  document.getElementById('panel')?.classList.remove('hidden');
}

// GOOD: drive it with reactive state
let panelOpen = $state(false);
function openPanel() { panelOpen = true; }
</script>
{#if panelOpen}<div>...</div>{/if}
```

When to flag: `document.getElementById`/`querySelector`, manual `.dispatchEvent`, or direct class/style mutation in a component to change UI state that could be a `$state` prop. Genuine DOM measurement (focus, scroll position, `getBoundingClientRect`) via `bind:this` is fine.

Search patterns:
```bash
grep -rn 'document\.getElementById\|document\.querySelector\|\.dispatchEvent(' --include="*.svelte"
```

## Inconsistent DOM Attribute Teardown on Media Elements

Clearing a media element's `src` by assigning an empty string in one place and `removeAttribute('src')` in another. Setting `src=""` on `<img>`/`<audio>`/`<video>` re-resolves against the page URL and can fire a spurious error event; the two styles should not be mixed.

```svelte
<script>
// BAD: empty-string assignment can trigger an error event
audioEl.src = '';

// GOOD: remove the attribute for a clean teardown
audioEl.removeAttribute('src');
</script>
```

When to flag: any `el.src = ''` (or `''`-assignment) on a media element used for teardown/reset, especially when a sibling code path uses `removeAttribute('src')`. Standardize on `removeAttribute`.

Search patterns:
```bash
grep -rn "\.src\s*=\s*['\"]['\"]\|removeAttribute(['\"]src" --include="*.svelte" --include="*.ts"
```

## Off-Screen Fixed Popups: Missing Viewport Clamping

A `position: fixed` popup positioned straight from its trigger's `getBoundingClientRect()` with no viewport clamp. Near an edge it renders partly or fully off-screen.

```typescript
// BAD: can overflow the right/bottom edge
popup.style.left = `${rect.left}px`;
popup.style.top = `${rect.bottom}px`;

// GOOD: clamp to the viewport (and flip up if no room below)
const left = Math.min(rect.left, window.innerWidth - popup.offsetWidth - MARGIN);
const top = rect.bottom + popup.offsetHeight > window.innerHeight
  ? rect.top - popup.offsetHeight
  : rect.bottom;
popup.style.left = `${Math.max(MARGIN, left)}px`;
popup.style.top = `${Math.max(MARGIN, top)}px`;
```

When to flag: popup/tooltip/menu positioning computed from `getBoundingClientRect()` without clamping `left`/`top` against `window.innerWidth`/`innerHeight`.

## A Faithful Citation Restated Into a False Claim

The citation exists, the line number is right, and the comment reuses the source's own words. The claim is still false, because the sentence built around the quote attaches the qualifier to a different noun. This is the inverse of a citation contradicted by its source, and no citation check can see it: every such check asks "does the cited line say this", and the cited line does.

Qualifiers are what get re-pointed. They are short, they read like a detail rather than the semantics, and they survive being moved into a clause where they modify something else.

```go
// BAD (observed in a prior run). os/tempfile.go:49 really does open O_RDWR|O_CREATE|O_EXCL with 0600, and
// the stdlib doc really does say "The file is created with mode 0o600 (before umask)".
// os.CreateTemp opens at 0600 already (os/tempfile.go:49), but it does so BEFORE umask, so the
// explicit Chmod restores the mode under a umask that would mask an owner bit.
//
// "(before umask)" qualifies the MODE: 0600 is the value requested, and open(2) masks it. Rendering
// it as "it does so BEFORE umask" turns it into a claim about WHEN the file is created, which is a
// category error. It also implies the file can land looser than 0600, when a umask can only make it
// tighter.

// GOOD: name the mechanism instead of restating the parenthetical.
// os.CreateTemp asks for 0600 (os/tempfile.go:49), but that request still passes through the
// process umask, so the file can land tighter than 0600. The explicit Chmod sets the mode outright.
```

How to check it: locate the qualifier in the source, say out loud what it modifies, then confirm the comment attaches it to the same thing. A paraphrase that converts a qualifier about a VALUE (a mode, a size, a default) into a claim about TIME or ORDER is the commonest form. Prefer quoting the qualifier verbatim, or naming the mechanism, over restating it in your own words.

Weight this highest on prose the FIX WAVE wrote. A reviewer has just supplied the correct fact, the author is paraphrasing it under time pressure, and the resulting citation is the one most likely to be present and correct, which is exactly what makes the citation check least informative there.

Carve-out: dropping the qualifier and making a weaker claim is fine. Keeping it and re-pointing it is not.

## Documentation and Comments Contradicting the Code

A doc comment, help text, or boolean-return description states behavior the implementation does not match: a comment says "returns open tickets" while the query filters `status != completed`, or a returned `(value, ok)` flag is left unexplained. The text creates a false contract that callers trust.

```go
// BAD: comment promises "open" but the filter is broader
// ListOpen returns all open tickets.
func ListOpen() ([]Ticket, error) {
    return query("status != ?", statusCompleted) // also includes cancelled, waiting
}

// GOOD: align the comment with the actual filter, and document the bool
// ListUnfinished returns tickets whose status is not Completed
// (includes open, pending, cancelled, and waiting).
func ListUnfinished() ([]Ticket, error) { ... }

// found bool reports whether a matching record existed.
func Lookup(id string) (Record, bool)
```

When to flag: a doc comment or user-facing help string whose described behavior diverges from the code path it documents, or a multi-value return (especially a trailing `bool`) with no explanation of what it signals. Trace each comment to the code and confirm they agree.

## Publicly Exported Mutable Slices and Config Lists

A canonical list exposed as an exported package-level slice (`var ValidSampleRates = []int{...}`). Any importer or test can mutate the backing array, corrupting shared state or racing other readers.

```go
// BAD: callers can append to or overwrite elements of the shared slice
var ValidSampleRates = []int{8000, 16000, 44100, 48000}

// GOOD: unexport and hand out a clone
var validSampleRates = []int{8000, 16000, 44100, 48000}

func ValidSampleRates() []int {
    return slices.Clone(validSampleRates)
}
```

When to flag: an exported `var` of slice or map type holding canonical/config data. Unexport it and expose a getter returning `slices.Clone`/`maps.Clone`. The data-race angle also belongs to correctness/safety.

Search patterns:
```bash
grep -rn '^var [A-Z]\w*\s*=\s*\[\]\|^var [A-Z]\w*\s*=\s*map\[' --include="*.go" | grep -v '_test.go'
```

## Duplicated GoDoc Blocks

Two identical doc-comment blocks immediately preceding a single declaration. It clutters the file and produces confusing duplicate tooltips in IDEs and doc sites.

```go
// BAD: same block twice
// Start begins the monitor loop.
// Start begins the monitor loop.
func (m *Monitor) Start() error { ... }

// GOOD: documented once
// Start begins the monitor loop.
func (m *Monitor) Start() error { ... }
```

When to flag: consecutive identical comment lines/blocks before one function, type, or method. Delete the duplicate.

## Redundant Layout Parameters on Hardcoded-Format Functions

A function takes a format parameter (channels, layout) but is internally hardcoded to one layout (e.g. stereo). The parameter implies flexibility that does not exist, and any other value would mis-interleave or read out of bounds.

```go
// BAD: channels is accepted but the body assumes stereo
func interleaveStereo(left, right []float32, channels int) []int16 {
    out := make([]int16, len(left)*2) // ignores channels entirely
    // ... stereo-only interleave
}

// GOOD: drop the misleading parameter, or validate it
func interleaveStereo(left, right []float32) []int16 { ... }
// or:
if channels != 2 {
    return nil, fmt.Errorf("interleaveStereo: unsupported channel count %d", channels)
}
```

When to flag: a parameter (channels, width, layout, size) that the function never actually uses to vary behavior, or uses in a way that only works for one fixed value. Remove it or validate it explicitly. Do not flag a parameter kept for future flexibility that is paired with an explicit validation guard.

## Unconditional UI State Clearing on Repeated Actions

A component wipes prior analysis/test results whenever a generic action fires, even when the input did not change. Rerunning on the same input throws away valid results the user still wanted.

```svelte
<script>
// BAD: clears results on every run, even a re-run of the same input
function analyze() {
  results = null;
  results = await runAnalysis(input);
}

// GOOD: only clear when the input actually changed
let lastInput = $state<string | null>(null);
function analyze() {
  if (input !== lastInput) results = null;
  lastInput = input;
  results = await runAnalysis(input);
}
</script>
```

When to flag: state reset (`results = null`, `clearResults()`) at the top of an action handler that runs unconditionally, where the underlying input may be unchanged between runs. Gate the clear on a real input-change check (a `$derived` of the input is a clean way to do it).

## Action Button Enabled With Empty Required Input

An action button stays clickable when its required field is empty, so clicking fires an empty/invalid request that the backend rejects with an avoidable error.

```svelte
<!-- BAD: clickable with no query -->
<button onclick={search}>{$t('actions.search')}</button>

<!-- GOOD: disabled until input is valid -->
<button onclick={search} disabled={!query.trim()}>{$t('actions.search')}</button>
```

When to flag: a button that triggers a request/computation requiring user input, with no `disabled` guard tied to that input being present and valid. Pair with the disabled-reason guidance above so the disabled state is explained.

## Stringly-Typed Capability Checks That Are Too Broad

Feature support decided from a broad category (engine/backend type) rather than the specific identity (model ID). It wrongly assumes every member of the category supports the feature, crashing or erroring on the ones that do not.

```go
// BAD: assumes all models on this backend support the feature
func supportsRangeFilter(backend string) bool {
    return backend == "tflite"
}

// GOOD: require the backend AND an explicit allowlist of known-good IDs
func supportsRangeFilter(backend, modelID string) bool {
    return backend == "tflite" && rangeFilterModels[modelID]
}
```

When to flag: a capability/support predicate keyed only on a coarse category string when the real determinant is a specific identity. Tighten to require both the category and an explicit allowlist. If it produces a runtime crash on real models, route the instance to correctness/safety.
## Desynchronized UI State Sources

Related components on the same screen read from different sources or request contexts (a preview rendering from local unsaved form state while a status banner fetches from the live API). The two disagree, so the user sees contradictory information.

```svelte
<!-- BAD: preview uses local edits, banner uses server state -->
<Preview config={draft} />
<StatusBanner config={await api.getConfig()} />

<!-- GOOD: drive both from the same source, or gate the live call on a clean state -->
<Preview config={draft} />
<StatusBanner config={dirty ? draft : serverConfig} />
```

When to flag: two components that present views of the same entity but pull from different state objects or request payloads. Confirm they share one source, or gate the live/server read behind a dirty/unsaved check.

## Unpersisted Effective State After Fallback Resolution

Code resolves a fallback or auto-selected value into a local variable but never writes the resolved choice back into the runtime state. Later readers of that state see the original empty or invalid value, not the effective one.

```go
// BAD: effective device chosen locally, never stored
dev := cfg.Audio.Device
if dev == "" {
    dev = autoSelectDevice() // used here, lost afterward
}
openStream(dev) // cfg.Audio.Device is still ""

// GOOD: persist the resolved choice into the active state
if cfg.Audio.Device == "" {
    cfg.Audio.Device = autoSelectDevice()
}
openStream(cfg.Audio.Device)
```

When to flag: an auto-select/fallback computed into a local and consumed once, while the shared config/runtime field it came from is left at its original value that other code paths still read.

## Out-of-Sync UI Controls After Programmatic State Change

A programmatic state change (clicking a sortable table header) sets a value the bound control (a sort dropdown) has no option for, so the control no longer reflects the active state and confuses the user.

When to flag: a state value can be set through a path other than its bound control, and that value may fall outside the control's option set. Either include every reachable variant in the control's options, or render a visible fallback indicator (badge) when the active value is not one of the listed options.

## Single-Day or Empty Chart Domains

Date or value charts that do not handle a single-point or empty range produce a zero-length domain, causing division-by-zero in scale math or a blank render. Hardcoded empty-state flags also stop the "no data" fallback from showing.

```ts
// BAD: single-day data gives [d, d], a zero-width domain
const x = scaleTime().domain([min, max]).range([0, width]);

// GOOD: pad a degenerate domain and derive emptiness from the data
if (+min === +max) { min = addHours(min, -12); max = addHours(max, 12); }
const x = scaleTime().domain([min, max]).range([0, width]);
const isEmpty = data.length === 0; // not a hardcoded flag
```

When to flag: a D3/chart scale whose domain comes straight from data extent without guarding the single-point/empty case, or an empty-state flag that is hardcoded rather than computed from dataset length.

## Visualization Ignoring Caller-Provided Bounds

A chart or sparkline widens its domain dynamically from the data but ignores explicit `min`/`max` props when they conflict with the data extent, so a caller asking for a fixed-scale view does not get it.

When to flag: a viz component accepts min/max (or domain) props but computes its domain purely from the data. Honor the provided bounds explicitly; clamp or swap when `min > max` rather than silently discarding them.

## Overly Broad Global Selectors for Event Exclusion

Adding a generic attribute selector (for example `[role="dialog"]`) to a global constant that excludes elements from pointer/drawing events intercepts far more than intended, breaking nested features (drawing on a canvas inside a modal) that legitimately need those events.

```ts
// BAD: any dialog subtree now swallows pointer events globally
const NON_INTERACTIVE = '[role="dialog"], .toolbar, .menu';

// GOOD: scope to specific, non-colliding identifiers (or stop propagation locally)
const NON_INTERACTIVE = '.app-toolbar, .app-menu';
```

When to flag: a broad role/tag selector added to a global event-exclusion or hit-testing constant. Prefer specific class/id selectors, or handle exclusion with localized `event.stopPropagation()` at the component that owns the interaction.

---


## Trailing Operations Outside a Newly-Guarded Loop (item 17)

17. **Inconsistent guard patterns**: one function checks a guard (telemetry opt-in, shutdown flag, nil check) but sibling functions with same contract don't. When a guard exists, check all siblings. Also, when a change adds a deadline/timeout/budget/cancellation guard to a LOOP, enumerate every OTHER expensive operation in the SAME function that runs OUTSIDE that loop (an external command/subprocess like `journalctl`/`ffmpeg`, a second file/IO pass, a network/DB call, a large flush) and confirm each is bounded by the same guard; loop-and-sibling-loop parity does NOT prove a trailing operation is guarded. (Observed in a prior run: a `nearDeadline` check was added to the log-collection loops, but the `journalctl` call after the loop in the same function was left unguarded and could overrun the deadline; caught by the external second-opinion reviewer post-gate.) Carve-out: the trailing op is provably bounded well under the safety margin (a small read, a line-limited subprocess with its own context deadline). **The relaxation form of this item:** when a change RELAXES, deletes, or downgrades a guard at several sites but RETAINS it at one with a documented rationale, restate that rationale as a concrete predicate over program state and evaluate it at every site the same change relaxed; if it holds at a relaxed site, either that site is a defect or the retained exception is unjustified. Asymmetry is not self-evidently correct just because each side reads well in isolation. (Observed in a prior run: the kept-fatal OIDC redirect rule was justified by "has credentials, therefore forces auth on, therefore no sign-in can complete, therefore lock-out", a predicate equally true of the social providers the same PR relaxed to a warning, because `GetEnabledOAuthProviders` is provider-kind agnostic; caught by Sentry post-gate.) Two companion checks: when the deleted guard was over-broad, decompose it into the over-broad part and the narrow core it alone covered, and confirm the replacement still covers the core (an accurate over-strictness argument must not carry the deletion of the entire condition); and verify any scope claim about legacy/migrated config against the MIGRATION, not the destination struct ("the array never had this rule" says nothing about deprecated blocks that become array entries during load).

## Un-localized Values: Full Check Text (item 30)

30. **Un-localized number / date / unit VALUES beside localized text** (the value half of i18n; a recurring miss): the label is translated with `t(...)` but the numeric or temporal value next to it is rendered with English conventions, so a German/Finnish user sees `1234.5` instead of `1 234,5`, `Jan 15` instead of `15. Jan.`, or an English month/AM-PM on a chart axis. This is a fixable correctness bug, not a report-only UX nicety (Agent 8 keeps only the layout/overflow half). Flag user-facing values produced by: raw `.toFixed(n)` (returns a `.`-decimal string in every locale), raw `{someNumber}` interpolation of a count/percentage/measurement/score, a value passed into a `t(...)` placeholder after `.toFixed()`/string-building, `toLocaleString`/`toLocaleDateString`/`Intl.*` called **without** the app locale (these default to the *browser* locale, not the app's selected one), and chart tick/axis formatters built on `d3-format`/`d3-time-format` or hardcoded layout tokens (`'en-US'`, `'%b %d'`, `%H:%M`). **Fix** by routing through the project's locale-aware helpers in `frontend/src/lib/utils/formatters.ts` (`formatNumber`, `formatPercentage`, `formatTemperature`, `formatWindSpeed`, `formatBytesCompact`, `formatDate`, `formatDateTime`, `formatTimeOfDay`, `formatRelativeTime`, `formatDuration`) or `new Intl.NumberFormat(getLocale(), ...)` / `new Intl.DateTimeFormat(getLocale(), ...)` with `getLocale()` from `$lib/i18n`. **Do NOT flag (these MUST stay locale-neutral, "fixing" them is a bug):** numbers written into CSS/inline styles / SVG geometry (`style:width="{p.toFixed(1)}%"` needs a `.` for CSS), values serialized to the backend / query params / `data-*` attributes / element keys/ids, standardized formats (ISO 6709 lat/long, hex, version strings, ports), and the unit token itself (`dB`, `Hz`, `mph`, `%`, `ms` are language-neutral; only the numeric value needs locale formatting). A *hardcoded user-facing string* is a different bug (item 27); this item is specifically about the **value** being formatted wrong while the text is already translated. Read the patterns reference section "Frontend: Un-localized Numeric and Date Values".

## Load-Bearing Citations Verified Against the Cited Source

When a comment, doc, or commit message cites an issue, PR, spec, or manual as the JUSTIFICATION for a decision, open the cited source and verify the specific claim. A citation is load-bearing: a future maintainer will trust it and will not re-derive it, so a wrong citation is worse than no citation. Item 19 catches documentation contradicting the code next to it; this item catches documentation contradicting the SOURCE it cites.

The escaped case (observed in a prior run): a fix wave's own comments made roughly five wrong or unsupported claims, and two of them inverted the record of the very issue/PR they cited. All were caught by a re-review of the fix diff, not by the original agent pass:

1. **Inverted record:** a code comment claimed "a UMLAL-for-SMLAL mutant survived the whole suite in a prior PR". That PR says the opposite: that mutant FAILED the suite. The inversion originated in the upstream issue's own "lessons" list, and the author copied it into a code comment. A wrong lesson in a spec propagates into code, so verify the lesson against the primary record (the PR itself), not against a summary that cites it.
2. **Nonexistent section:** a comment cited "Intel SDM Vol 2, 14.1" for VEX.128 upper-lane zeroing. Vol 2 has no chapter 14 (the material is Vol 1 ch 14). It was also the only SDM citation in the entire repo, while 8 in-tree sites document the same hazard with no citation: the in-tree cross-reference is the more durable form, because manual section numbers rot and sibling files do not.
3. **Unsupported necessity claim:** a comment claimed a dense test sweep was needed because "sampling would leave the domain unchecked", when the OLD sparse list already killed the mutant in question. The justification overstated what the change accomplished.
4. **Misattributed precedent:** a comment claimed "a sampled list is how an earlier sawtooth stayed invisible", when that issue explicitly attributes that miss to the BENCHMARK lengths, not to test sampling.

**How to check:** grep the diff's added comments, docs, and commit messages for citation shapes: `#[0-9]+`, `PR `, `RFC`, `SDM`, `Vol`, `[Ss]ection`, `chapter`, "see issue", "per the manual", "as documented in". For each hit doing justification work, open the cited source (`gh issue view N`, `gh pr view N`, the spec's table of contents) and verify the SPECIFIC claim, not just that the source is topically related. Ask: does the source actually say this? Does the cited section exist? Would an in-tree cross-reference to sibling code serve better?

**Severity:** Medium; High when the claim is the only justification offered for the change, or when the cited source is a spec/lessons list that others will copy from again (a wrong claim there multiplies).

**Carve-out:** uncontroversial pointers that are not doing justification work (`see the linked issue for context`, a changelog reference). The trigger is a citation offered as the REASON a decision is correct.

## Doc Comment Outlived Its Single Caller

**Trigger:** the diff refactors a function's body, extracts a shared helper from it, or gives it
a second caller, AND that function's doc comment describes what "the caller" / "the writer" /
"the consumer" passes, its defaults, or its usage contract.

**Why it escapes:** attention follows the diff. When a body changes and the comment above it does
not, the unchanged comment reads as "not part of this change, therefore fine". But a doc comment
does not go stale by being edited; it goes stale when the world around it changes. A function
that had one caller and now has two has a comment describing half the truth, with no diff line
anywhere pointing at it.

This is NOT covered by item 19 (documentation contradicting code) as usually applied, because
reviewers apply that to prose the change WROTE or claims the change CONTRADICTED. Nor by the
restatement sweep for a changed guarantee: no guarantee changed, and a repo-wide grep for the
claim finds only this one site with nothing to reconcile it against.

**Escaped case (observed in a prior run):** `internal/box/marshal.go`

```go
// AppendFtyp appends the ftyp box: major_brand, minor_version, then the
// compatible brands. Per the contract the writer passes major "M4A ", minor 0,
// and compatible {"M4A ", "mp42", "isom"}.          // <- true for ONE of two callers
func AppendFtyp(dst []byte, majorBrand FourCC, minorVersion uint32, compatibleBrands ...FourCC) []byte {
	return appendBrandBox(dst, fourCCFtyp, majorBrand, minorVersion, compatibleBrands...)  // <- body rewritten here
}
```

The same PR added `InitSegment`, which passes `cmfc` with `{cmfc, iso6, isom}`. Seven review
agents, an external second-opinion cross-check, two fix-wave reviews and a Fable pass all missed it; Copilot caught
it on the PR. Several OTHER doc defects in the same changeset were caught, because those were in
prose the change had written.

**How to check:** for every function whose body the diff touches, or which the diff gives a new
caller, re-read that function's OWN doc comment and ask whether it still describes every caller:

```bash
grep -rn "AppendFtyp(" --include=*.go .      # enumerate the full caller set, not the original one
```

Then check the doc against that full set. A fast heuristic that generalises: **a doc comment
containing a concrete literal (`"M4A "`, `1024`, `"soun"`, a specific default) is describing a
CALLER, not the function, so a new caller invalidates it by default.** Rewrite to state that the
value comes from the caller, and name the sets if there are few enough to be useful.

**Severity:** Low to Medium. Medium when the comment states a contract a future caller would rely
on (defaults, required combinations, invariants), Low when it is illustrative.

**Carve-out:** a doc comment that already speaks in terms of the parameter rather than a specific
caller's value, and genuinely single-caller internal helpers where the comment says so explicitly.


## Numeric Limit Attributed to the Wrong Authority

Trigger: the diff adds, moves or tightens a numeric limit, AND prose is written or edited to explain it. The prose may be a doc comment, a README bullet, a PR body, an error-message format string, or a test-case name.

Every stated limit is one of two things, and the prose must make clear which:

- **FORMAT limit** -- a field width, a spec-mandated maximum, a container constraint. The number is not ours to change. "The channel count stops at 65535, which is the fmt chunk's own 16-bit field."
- **POLICY limit** -- this implementation declines to go further, for a stated reason. The format would allow more. "The sample rate stops at 2147483647. The field is a 32-bit unsigned integer and reaches 4294967295; this ceiling is ours, so the value stays a positive int on a 32-bit platform."

### Why this is Medium and not a nit

Calling a policy limit a format limit tells the reader the choice was already made for us. That forecloses the only interesting question -- is the policy right? -- and it misdirects the next person who has a legitimate reason to relax it, who will read "the format imposes this" and stop. It is also self-serving in exactly the direction that should raise suspicion: a limit the author chose, described as a limit the author had no say in.

### Verification recipe

For each number in the prose, ask: **"what happens if a larger value goes on the wire?"**

- "The field cannot hold it" -> FORMAT limit. Confirm against the actual field width in the parser.
- "We would reject it" -> POLICY limit. Confirm the rejection exists, and that the prose gives the reason.

Then grep EVERY restatement of the limit. Doc comments are the obvious place and often the correct ones; the wrong ones hide in:
- `README` / user-facing docs, especially a summary bullet written after the detailed docs
- `fmt.Errorf` / exception message format strings
- test-case names and table row labels
- the PR body itself

### The escaped case (observed in a prior run)

The change bounded a declared WAV sample rate at `math.MaxInt32`. Three doc comments stated the ceiling correctly, each written while reasoning about the bound itself:

- `internal/riff/chunk.go`: "The bound is the representation limit rather than a judgement about what a plausible rate is."
- `internal/riff/doc.go`: "The sample rate is 32 bits and does not, so it is checked before it is narrowed."
- `wav.go`: "The fmt chunk stores it in 32 bits, and the reader refuses a declaration above math.MaxInt32."

The README, written last as a summary, collapsed the categories:

```
The only ceilings are the ones the fmt chunk's own field widths impose:
65535 channels, and a sample rate up to 2147483647
```

65535 genuinely is a field width (`nChannels`, 16-bit). 2147483647 is not: the rate field is `uint32` and reaches 4294967295. The framing was borrowed from the true half and applied to the false half. One `fmt.Errorf` had the same defect ("exceeds the %d a fmt chunk can carry"; it carries a great deal more).

Because three of five statements were right, a spot check of the doc comments passed. Only an exhaustive grep of every restatement finds the two that were wrong.

### Carve-out

Prose that states a number without attributing it to anything ("the ceiling is 2147483647") is not a finding under this item, though it may be worth asking for the reason. The item is about a WRONG attribution, not a missing one.

## Enumerations in Comments Are Countable Claims

A comment that enumerates call sites, construction sites, callers or implementations states a
number a future maintainer will verify by going to look. If the number is wrong, the comment
wastes exactly the reader it was written for, and it does so while reading as authoritative.

Trigger words: "both", "the two", "all three", "every caller", "the only place", "each of the
N sites".

The check is mechanical. Run the grep that the enumeration implies, before accepting the
comment. Then ask the more useful question: does the count need to be there at all? An
invariant survives refactoring where a count does not.

Escaped case (observed in a prior run). The fix wave wrote:

    it is unreachable only because both source construction sites hardcode 16-bit.

`grep -rn "BitDepth:" --include=*.go internal/ | grep -v _test.go` returns well over two. The
claim was directionally right (the pairing really is unreachable) and wrong in the detail that
invited verification. Three internal review passes read it as fine because it did not
contradict the code; Copilot caught it on the PR. The fix restated it as an invariant:

    bit depth is not a user setting: there is no conf field for it, and the paths
    that build a source pass conf.BitDepth, which is 16.

That formulation stays true when a fourth construction site appears.

Weight this higher when the comment is itself a fix-wave REWRITE of a comment an earlier
reviewer flagged, because a fix-to-a-fix carries the original fix wave's risk with none of its
scrutiny: every reviewer has already formed a verdict on the surrounding code by then.

Carve-out: a comment naming ONE symbol as the single caller is fine when it says so plainly and
a grep confirms it, since that is checkable at a glance.


## Blanket Claims Falsified by a Later Change

Detail section for item 19(h). Recorded from a prior run, where three comment defects were the only valid findings the review produced, and all three had survived a three-round gate.

A quantified claim is falsified by a single counter-example anywhere in its scope, and the scope of a file-level comment is the whole file. That makes this hazard the opposite shape from item 19(a): the prose and the code that breaks it are usually far apart, and no diff line points at either.

The escaped case. Two test files carried headers reading "None of the tests in this file may call `t.Parallel()`", accurate when written, because every test then mutated process-global runtime state. A later fix wave in the same branch added `TestAggressiveRateThresholds` and left `TestProfilingRatesChangedScope` parallel; both were correct to be parallel, since they exercise pure predicates and never touch the runtime. The headers became false. Three gate rounds read those files, one of them specifically hunting false comments, and none re-read the header: each round diffed only its own wave, the header was untouched code, and it sat a couple of hundred lines above the new tests.

Why proximity fails as the search key. The existing guidance ("re-read every comment inside a changed hunk; the dangerous ones are the unchanged comments adjacent to changed code") assumes the falsifying edit lands near the claim. For a quantifier it never has to. The claim governs a category, so any new member of that category anywhere in scope breaks it, and file headers and package docs are exactly where such claims live.

The check. When a change ADDS a member to a category, a test, a call site, a switch case, an implementation of an interface, a provider, grep the whole file and its package doc for quantifiers over that category and re-verify each against the post-change code:

```
grep -nE '\b(none|all|every|each|only|no) ' <touched files>
```

Read every hit; most are prose and cost a second each. The quantifiers that matter most are the ones stating a RULE the codebase is expected to keep ("must not", "may not", "never call"), because those are read as binding by the next person to add to that category, and a false one teaches the wrong rule.

Same item, smaller dialect. A comment that NAMES a symbol claims that symbol resolves. The third finding in the same PR was a comment citing `auth.IsProviderConfigured`, which reads as a package-level function; the real symbol was a method on a config struct, so anyone grepping for the definition finds nothing. Grep each symbol a comment names, and prefer the form that a grep will actually land on.

Carve-outs. A quantifier scoped explicitly to something the diff did not touch ("all callers as of the v1 API") is not falsified by a new member outside that scope. Informal quantifiers in narrative prose ("this is all fairly standard") are not claims. The target is a rule or an invariant stated over a category the change just grew.
