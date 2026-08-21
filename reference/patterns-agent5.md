# Agent 5: Integration & Wiring

Integration gaps where new code fails to connect with existing pipelines. **You do NOT receive the
diff.** You receive the changed file paths and the structured what's-new list.

**Read the full content of each changed file with the Read tool. Do NOT rely on the diff.** A wiring
gap is an ABSENCE, and no diff line points at an absence.

Open your report with: the file you read and the number of checklist items you loaded. Classify each
finding **[CHANGED]** or **[PRE-EXISTING]**.

**Output format:** each finding names the new item being traced, the pipeline stage that is missing,
the file and function where the gap is, and severity: High (data silently dropped or hidden), Medium
(validation gap), Low (cosmetic inconsistency).

## Checklist

1. **End-to-end data flow**: for each new struct field or type, trace where it is populated
   (collection/construction) and consumed (serialization, archive, API response, template). Flag any
   pipeline stage that does not handle it.
2. **Validation & guard completeness**: for each new option/flag on a struct, find every validation
   function that enumerates the struct's fields. Flag any enumeration missing it.
3. **Sibling function consistency**: when a function is modified, find siblings (same receiver, same
   file, similar name pattern, or the same semantic role) and check whether the change applies to
   them too. Flag asymmetry with function names and line numbers.
4. **Pipeline stage coverage**: for each new collection/provider method, trace collect -> store in
   struct -> write to archive/response -> deserialize in consumer. Flag any stage not handling it.
5. **Constructor & factory consistency**: when a struct gains a field, check every constructor and
   factory creating it. Flag any that does not initialize the field.
6. **Event schema consistency across emission sites**: for each event emission, find ALL other
   emissions with the same entity+action pair and compare metadata keys. Flag any site missing keys
   present in others.
7. **Recursive type handling in serialization pipelines**: when a function type-switches on `any`,
   check all relevant composite types are handled (`map[string]any`, `[]any`, `[]map[string]any`).
   Especially when it feeds redaction, scrubbing or access control.
8. **Embedded struct method tracing**: when a struct embeds another, read the embedded methods called
   directly or implicitly from changed code. A call like `s.StartMonitoring()` may resolve to an
   embedded method that mutates shared state (contexts, mutexes, channels). Trace all lifecycle
   methods (`Start`, `Stop`, `Open`, `Close`, `Init`, `Monitor`, `Shutdown`) for conflicts with the
   parent.
9. **Read-time filter vs write-time invariant** (semantic regression via feature interaction):
   trigger only when the change adds a NEW filter on a persistent entity in a READ path (SQL
   `WHERE`/`HAVING`, a predicate over stored rows). Trace the entity's WRITE-path validation and ask:
   (a) does the read filter blindly re-apply what the write path already enforced (redundant)? (b)
   does it contradict a finer-grained or adaptive write-time criterion (per-entity overrides, dynamic
   thresholds, time-varying gates)? When (b) holds, stored data is silently hidden: do NOT auto-fix;
   route to Maintainer-confirm with the colliding feature named and the user-visible consequence
   stated. Severity High. Read the detail section "Check 9: Read-Time Filter vs Write-Time Invariant".
10. **Stale configuration capture** (observed in prior runs): applies when the project
    applies configuration changes without a restart. Every new or changed setting this diff consumes
    must then be read LIVE at the point of use, never copied into a struct field at construction and
    read later on a request or reload path, where it serves the pre-reload value forever. Flag a
    derived value computed once from config and never refreshed, and startup-time
    `if cfg.X { wire once }` branching where a per-use check is feasible. A setting that genuinely
    cannot be reloaded (bind port, DSN, data dir, pre-allocated buffer) must say so through whatever
    restart-required or reload-coverage mechanism the project has, and be marked only AFTER the
    fallible apply step succeeds, so a rolled-back save leaves no sticky banner. Severity High: the
    UI reports success and nothing changes until restart. Read the detail section "Check 17: Stale
    Configuration Capture".
11. **Generated-artifact cross-job dependency** (CI wiring, observed in a prior run): when a CI job generates a
    manifest/descriptor/index/SBOM whose CONTENT names other jobs' outputs (image tags, package
    versions, asset URLs), every referenced output's producer must be in the generator's `needs`,
    transitively. Verifying what the generator READS is necessary but not sufficient. Carve-out:
    rolling tags guaranteed to pre-exist, or references marked best-effort. Read the detail section
    "Check 18: Generated-Artifact Cross-Job Dependency".
12. **Routing parity for a new route/subpage** (observed in a prior run): a new route, subpage or nav entry must
    match its SIBLINGS' exact registration shape (same maps/tables, same title/breadcrumb/guard
    resolution). An extra exact-match entry can shortcut the title/guard logic and return early with a
    wrong generic title. Verify the RENDERED title and route, not merely that wiring is present, and
    never skip the integration dimension on a routing change. Read the detail section "Check 19:
    Routing Parity for a New Route/Subpage".
13. **Committed generated artifact not regenerated** (observed in a prior run): when the repo commits a file that
    is generated from source (a config schema, a docs table, an SBOM, a generated client, a golden
    file) and guards it with a drift test, a change to the source of that generation must update the
    artifact in the same commit. `scripts/discover.sh` lists the artifacts, their drift guards and
    the regeneration targets it found. This is invisible to a diff-only review because the artifact
    is a separate committed file that the diff simply does not contain. Carve-out: a field excluded
    from generation (`yaml:"-" json:"-"` or equivalent). Severity High, and CI-breaking on every
    platform at once. Read the detail section "Check 20: Committed Generated Artifact Not
    Regenerated".
14. **Grid/flex placement contract for a new page/layout component** (observed in a prior run): a direct child of a
    `grid-cols-N` container needs an explicit `col-span-*` or it collapses to a single 1/N track and
    renders the page as a thin strip; a flex-row child meant to fill needs `flex-1`/`w-full`. Read
    the container's classes and a known-good sibling, then compare. Invisible to jsdom, which has no
    layout engine, and to static review that does not cross-check the container, so a
    layout-bearing change ALSO warrants the visual render check. Carve-out: an intermediate wrapper
    supplies placement. Severity High. Read the detail section "Check 21: Grid/Flex Placement
    Contract".
15. **Full-stack field-consumption contract** (observed in a prior run): when a frontend component NEWLY gates
    rendering or behaviour on a data field, trace the field to the response the component ACTUALLY
    consumes and confirm the SERVER serializes it. A TS type or shared DTO is not proof (multiple
    response structs can exist per entity), and a unit test that MOCKS the field masks the gap.
    Require a producer-side (handler or integration) test. Severity High: the feature is silently
    dead despite green CI. Read the detail section "Check 22: Full-Stack Field-Consumption Contract".
16. **A regenerate/normalize path drops a transform its sibling CREATOR applies** (observed in a prior run): when one
    persisted or derived artifact is produced by both a CREATOR and a later REGENERATE/normalize path,
    every post-construction transform the creator applies (extension override, unit normalization,
    defaulting, sanitization) must be reapplied on the regenerate path, ideally by routing both
    through one shared helper. Name both functions when flagging. Severity High when the stored value
    points at a file or record that does not exist. Read the detail section "Check 23:
    Regenerate/Normalize Path Drops a Creator Transform".
17. **New field on a multi-encoder struct whose tags diverge from its siblings** (observed in a prior run): when a
    change adds a field (especially a whole new section) to a struct serialized through MORE THAN ONE
    encoder or consumed by more than one artifact (yaml + json, a generated JSON schema, a docs table,
    an API DTO, a frontend type), diff its FULL tag set against the SIBLING fields, state the
    convention they follow, and treat any deviation as a finding unless deliberate and stated.
    Severity Medium.
    - **Then confirm what the API actually emits** matches the generated schema, the docs and any
      frontend consumer.
    - **The trap: every mechanical guard may be keyed on ONE encoder** (a schema generator reading
      yaml tags, a coverage registry reflecting over Go field names), so a wrong `json` tag passes
      them all while the API emits a key matching nothing in the schema or docs. A green drift guard
      proves the yaml-keyed artifacts agree with each other, never that the json tag agrees.
    - **Rust hides the same divergence one level up**: a field with an explicit
      `#[serde(rename = "...")]` among siblings keyed by the container's
      `#[serde(rename_all = ...)]` reads as more specific and more careful, and is exactly how one
      key ends up in a different case from every other.

    Read the detail section "Check 25: Multi-Encoder Struct Tag Consistency".
18. **New CI step compiles a Go package whose transitive `//go:embed` artifact the job never builds**
    (observed in a prior run): a new step running `go build`/`go test` on a package that transitively uses
    `//go:embed` of a BUILD-PRODUCED artifact (frontend `dist`, ML models, generated assets), in a job
    that neither builds it nor passes the stubbing tag (`noembed`/`skipfrontend`), fails to COMPILE
    (`pattern ...: no matching files found` -> `[setup failed]`, 0 tests run). Do not model "compiles
    in this job" as a link-time cgo question only: enumerate the target's transitive `//go:embed`
    directives and confirm the job builds the artifact or passes the stub tag. Cross-check how the
    repo's OTHER go-build jobs tag the same package. Invisible locally, since the dev tree has the
    artifact built. Severity High: the intended coverage never runs. Read the detail section
    "Check 24: CI Step Compiles a Package Needing an Unbuilt go:embed Artifact".

---

19. **A field registered with a protective map/list, without checking the map is ENFORCED on every
    write path** (observed in a prior run): registration proves the entry exists, never that anything acts on it.
    - Triggers on: a deny/allow-list (`getBlockedFieldMap`), a redaction registry
      (`DefaultSensitiveKeys`), a middleware skipper list, any mechanism NAMED for what it promises.
    - Grep the map's name and, for EACH consumer, quote the line that acts on the entry: suppresses
      the write, redacts the value, skips the middleware. A consumer that only logs, counts, or
      appends a "restrictions exist" note enforces nothing while reading as handled.
    - Enforcement routinely differs per path. In that run the map was applied on PUT and merely recorded
      on PATCH, so the credential was settable by any client using the other verb.
    - Pair the secret-SINK sweep (Agent 2 item 31, where a value can leave) with an INGRESS sweep:
      every path that can SET it (each API write verb separately, config load, env, migration, CLI),
      and whether the contract is enforced on each.
    - Report the enforcement line per consumer. "The field is registered" is the setup for the
      finding, not the finding.

## Detail Sections

Agent 5 reads full changed files (not the diff) and checks how new code integrates with existing pipelines. It receives a structured "what's new" list from the coordinator and uses grep/search to trace data flow through the codebase.

## Check 1: End-to-End Data Flow

For each new struct field or type, trace every stage of the pipeline: populate -> store -> serialize -> consume. Flag any stage that doesn't handle the new field.

**Pattern:** A new field is added to a data struct. The collection code populates it, but the serialization/archive code was never updated to write it. The data is collected and silently dropped.

```go
// Trace a new struct field through the pipeline:

// Stage 1: Population (Collect method)
func (c *Collector) Collect(ctx context.Context, opts Options) (*Report, error) {
    data := &Report{}
    if opts.IncludeMetrics {
        data.Metrics, _ = c.collectMetrics()  // Populated here
    }
    return data, nil
}

// Stage 2: Serialization (Export method) - CHECK THIS EXISTS
func (c *Collector) Export(data *Report) ([]byte, error) {
    // Does this method write data.Metrics to the output?
    // If not: High severity - data silently dropped
}

// Stage 3: Consumption (consumer reads the export)
// Does the consumer know how to deserialize the new data type?
```

**Search commands to trace data flow:**
```bash
# Find where a new struct field is read (consumed)
grep -rn 'Metrics\|\.Metrics' --include="*.go"

# Find all serialization points for a struct type
grep -rn 'func.*Report.*\(Write\|Marshal\|Encode\|Export\|Serialize\)' --include="*.go"

# Find all places a struct is constructed
grep -rn 'Report{' --include="*.go"
```

## Check 2: Validation & Guard Completeness

When a new option/flag is added to a struct, find all validation functions that enumerate the struct's fields. Flag if the new field is missing from any enumeration.

**Pattern:** A new boolean flag is added to an options struct, but the validation check that enumerates all flags ("at least one must be true") only lists the original flags.

```go
// New flag added to options struct
type ExportOptions struct {
    IncludeHeaders  bool
    IncludeBody     bool
    IncludeMetadata bool
    IncludeMetrics  bool  // NEW
}

// Validation function - does it know about the new flag?
func (opts ExportOptions) Validate() error {
    // BAD: Only checks original 3 flags
    if !opts.IncludeHeaders && !opts.IncludeBody &&
       !opts.IncludeMetadata {
        return errors.New("at least one include option must be true")
    }

    // GOOD: Includes new flag
    if !opts.IncludeHeaders && !opts.IncludeBody &&
       !opts.IncludeMetadata && !opts.IncludeMetrics {
        return errors.New("at least one include option must be true")
    }
    return nil
}
```

**Search commands:**
```bash
# Find all validation functions for an options struct
grep -rn 'func.*Options.*\(Validate\|validate\|check\|Check\)' --include="*.go"

# Find boolean enumerations (the "at least one" pattern)
grep -rn 'Include\|include' --include="*.go" | grep '&&\|if !'

# Find switch/case that may need new cases
grep -rn 'switch.*opts\.\|case.*opts\.' --include="*.go"
```

## Check 3: Sibling Function Consistency

When a function is modified, find sibling functions and check if the same change should apply. Siblings can be identified by:
- Same receiver type (method on same struct)
- Same file, similar name pattern (e.g., `checkSQLite*` / `checkMySQL*`)
- Same semantic role (both handle settings updates, both process events, both validate input)

**Pattern (name-based siblings):** A logging call is added to all return points in `checkSQLiteMigrationState` but `checkMySQLMigrationState` (same file, same structure, same number of return points) gets none.

**Pattern (role-based siblings):** A `settings_saved` event is emitted from `UpdateSettings` but not from `UpdateSectionSettings`. These are sibling functions performing the same domain operation (modifying settings) even though their names differ.

```go
// Sibling by name pattern:
func checkSQLiteMigrationState(db *sql.DB) MigrationDecision { ... }  // Modified
func checkMySQLMigrationState(db *sql.DB) MigrationDecision { ... }   // Check this!

// Sibling by semantic role:
func (h *Handler) UpdateSettings(ctx echo.Context) error {
    // ... modifies settings, emits "settings_saved" event
}
func (h *Handler) UpdateSectionSettings(ctx echo.Context) error {
    // ... also modifies settings - does it also emit the event?
}
```

**Search commands:**
```bash
# Find sibling functions by name pattern
grep -rn 'func.*check.*MigrationState\|func.*Check.*Migration' --include="*.go"

# Find functions with same receiver type
grep -rn 'func (h \*Handler)' --include="*.go" | grep -i 'update\|save\|settings'

# Find all event emission sites for a specific event
grep -rn 'Emit.*settings_saved\|Emit.*"settings"' --include="*.go"

# Find functions performing same domain operation
grep -rn 'func.*Update.*Settings\|func.*Save.*Settings\|func.*Modify.*Settings' --include="*.go"
```

## Check 4: Pipeline Stage Coverage

For each new collection/provider method, trace the full pipeline and flag missing stages.

**Pattern:** A new `collectMetrics()` method is added to a collector. The collect stage works, but the export stage has no code to write metrics to the output.

```
Pipeline: collect -> store in struct -> write to archive -> read from archive
                                        ^^^^^^^^^^^^^^
                                        Missing stage!
```

**Search commands:**
```bash
# Find all methods on a collector/provider type
grep -rn 'func (c \*Collector)' --include="*.go"

# Find archive/write/serialize methods
grep -rn 'func.*\(Create\|Write\|Build\).*\(Archive\|Output\|Response\)' --include="*.go"

# Find consumer/reader methods
grep -rn 'func.*\(Read\|Parse\|Load\|Extract\).*\(Archive\|Dump\|Support\)' --include="*.go"
```

## Check 5: Constructor & Factory Consistency

When a struct gains a new field, check all constructors and factory functions that create instances. Flag any that don't initialize the new field.

```go
type Config struct {
    Host     string
    Port     int
    MaxRetry int  // NEW field
}

// Constructor 1 - initializes MaxRetry
func NewConfig(host string, port int) *Config {
    return &Config{Host: host, Port: port, MaxRetry: 3}
}

// Constructor 2 - MISSING MaxRetry initialization
func NewConfigFromEnv() *Config {
    return &Config{
        Host: os.Getenv("HOST"),
        Port: envInt("PORT", 8080),
        // MaxRetry not set - defaults to 0, which may cause issues
    }
}

// Factory function - also MISSING
func DefaultConfig() *Config {
    return &Config{Host: "localhost", Port: 8080}
    // MaxRetry not set
}
```

**Search commands:**
```bash
# Find all constructors for a type
grep -rn 'func New.*Config\|func Default.*Config\|func.*Config{' --include="*.go"

# Find struct literal construction
grep -rn 'Config{' --include="*.go" | grep -v '_test.go'

# Find factory methods returning the type
grep -rn 'func.*\*Config' --include="*.go" | grep -v '_test.go'
```

## Check 6: Event Schema Consistency Across Emission Sites

When the same event type is emitted from multiple code paths, all emissions must have a consistent metadata schema. Missing keys at some sites means consumers get inconsistent data.

**Pattern:** A `delivery_attempt` event is emitted from 3 code paths with inconsistent metadata:
- Success path: includes `attempts`, `duration`, `status`
- Circuit-breaker path: includes `duration`, `status` but NOT `attempts`
- Final-failure path: includes `attempts`, `status` but NOT `error`

```go
// Site 1: Success path
events.Emit(ctx, "notification", "delivery_attempt", "success", map[string]any{
    "attempts": attempts,
    "duration": elapsed,
    "status":   "delivered",
})

// Site 2: Circuit-breaker path - MISSING "attempts"
events.Emit(ctx, "notification", "delivery_attempt", "circuit_open", map[string]any{
    "duration": elapsed,
    "status":   "circuit_open",
    // "attempts" key is missing!
})

// Site 3: Final failure - MISSING "error"
events.Emit(ctx, "notification", "delivery_attempt", "failed", map[string]any{
    "attempts": attempts,
    "status":   "failed",
    // "error" key is missing (present in success path as optional)
})
```

**Search commands:**
```bash
# Find ALL emission sites for a specific event type
grep -rn 'Emit.*"delivery_attempt"\|Emit.*delivery_attempt' --include="*.go"

# Find all Emit calls and group by event name
grep -rn '\.Emit(' --include="*.go" | sort

# Compare metadata keys across sites (manual review needed)
grep -rn '\.Emit(' --include="*.go" -A5 | grep 'map\[string\]any{'
```

**Review action:** For each `Emit()` call in changed code:
1. Extract the entity + action pair (e.g., "notification", "delivery_attempt")
2. Search for ALL other emissions with the same pair
3. List metadata keys at each site
4. Flag any site missing keys present at other sites

## Check 7: Recursive Type Handling in Serialization Pipelines

When a function processes values via type-switch, it must handle all composite types that can appear in the input. Missing a composite type means nested data passes through unprocessed.

**Pattern:** A `flattenInto` function recurses into `map[string]any` but not `[]any` slices. Sensitive fields nested inside arrays (e.g., `targets.0.password`) pass through unredacted because the redaction function never sees the leaf keys.

```go
// BAD: Handles maps but not slices - array contents pass through unprocessed
func flattenInto(prefix string, v any, out map[string]string) {
    switch val := v.(type) {
    case map[string]any:
        for k, v := range val {
            flattenInto(prefix+"."+k, v, out)
        }
    case string:
        out[prefix] = val
    case float64:
        out[prefix] = fmt.Sprintf("%v", val)
    // Missing: []any - arrays are silently skipped!
    }
}

// GOOD: Handle all composite types
func flattenInto(prefix string, v any, out map[string]string) {
    switch val := v.(type) {
    case map[string]any:
        for k, v := range val {
            flattenInto(prefix+"."+k, v, out)
        }
    case []any:
        for i, v := range val {
            flattenInto(fmt.Sprintf("%s.%d", prefix, i), v, out)
        }
    case []map[string]any:
        for i, m := range val {
            flattenInto(fmt.Sprintf("%s.%d", prefix, i), m, out)
        }
    case string:
        out[prefix] = val
    default:
        out[prefix] = fmt.Sprintf("%v", val)
    }
}
```

**Search commands:**
```bash
# Find type-switch on any/interface{}
grep -rn 'switch.*:=.*\.\(type\)' --include="*.go"

# Find flatten/walk/traverse functions
grep -rn 'func.*\(flatten\|walk\|traverse\|visit\|recurse\)' --include="*.go" -i

# Check if a type-switch handles both map and slice cases
grep -rn 'case map\[string\]any' --include="*.go" -A20 | grep -c 'case \[\]any'

# Find functions that feed into security operations
grep -rn 'Sensitive\|Redact\|Scrub\|Sanitize\|Mask' --include="*.go" | grep -i 'func\|call'
```

**Review action:** For any function with a `switch v.(type)` that handles `map[string]any`:
1. Check if `[]any` is also handled (array of mixed types)
2. Check if `[]map[string]any` is also handled (array of objects)
3. Assess whether the missing type could carry security-sensitive data
4. Severity: High if the function feeds into redaction/scrubbing, Medium otherwise

## Check 8: Embedded Struct Method Tracing

When a struct embeds another struct, method calls on the outer struct may resolve to the embedded struct's methods via Go's promotion rules. These promoted methods can modify shared state (contexts, mutexes, channels) that the outer struct's code also uses, creating hidden conflicts.

```go
// SQLiteStore embeds DataStore
type SQLiteStore struct {
    DataStore  // Embedded - its methods are promoted to SQLiteStore
}

// Calling s.StartMonitoring() on a SQLiteStore actually calls DataStore.StartMonitoring()
// This method cancels and replaces monitoringCtx, which Open() may have just set

type DataStore struct {
    monitoringCtx    context.Context
    monitoringCancel context.CancelFunc
}

func (ds *DataStore) StartMonitoring() {
    if ds.monitoringCancel != nil {
        ds.monitoringCancel()  // Cancels any existing context
    }
    ds.monitoringCtx, ds.monitoringCancel = context.WithCancel(context.Background())
    go ds.monitorLoop()  // Uses the NEW context
}
```

**Review action:** When reviewing a struct that embeds another struct:
1. Identify all embedded structs: `grep -rn 'type.*struct {' -A10 file.go | grep '^\s\+\*\?\w\+\s*$'`
2. For each embedded struct, find its lifecycle methods: `grep -rn 'func.*EmbeddedType.*\(Start\|Stop\|Close\|Open\|Init\|Monitor\|Shutdown\)' --include="*.go"`
3. Check if any embedded method modifies the same state that the changed code uses
4. Trace the call sequence: does the caller invoke both the changed code AND the embedded method? In what order?

**Severity guide:**
- **High**: Embedded method cancels/replaces state (context, channel) that changed code depends on
- **Medium**: Embedded method modifies state that changed code reads but doesn't depend on for correctness
- **Low**: Embedded method touches unrelated state

**Search patterns:**
```bash
# Find all embedded structs in a type
grep -rn 'type SQLiteStore struct' -A20 --include="*.go" | grep '^\s\+\*\?\w\+\s*$'

# Find methods on the embedded type
grep -rn 'func (ds \*DataStore)' --include="*.go"

# Find all callers that invoke both Open() and StartMonitoring() in sequence
grep -rn 'Open()\|StartMonitoring()' --include="*.go"
```

## General Search Strategy for Agent 5

Agent 5 should use these patterns to systematically trace new code through the codebase:

```bash
# 1. For each new struct field: find all references
grep -rn 'NewFieldName\|\.NewFieldName' --include="*.go"

# 2. For each new function: find all callers
grep -rn 'NewFunctionName(' --include="*.go"

# 3. For each modified function: find siblings
grep -rn 'func.*ReceiverType' --include="*.go"

# 4. For each new event emission: find all same-type emissions
grep -rn 'Emit.*"entity".*"action"' --include="*.go"

# 5. For each new interface method: find all implementations
grep -rn 'func.*InterfaceName\|func.*).*MethodName(' --include="*.go"
```

## Check 9: Read-Time Filter vs Write-Time Invariant

This is the one Agent 5 check that requires whole-codebase reasoning rather than wiring completeness. It catches changes that are locally correct, fully tested, and backward compatible on the wire, yet silently contradict the intent of another feature.

**Trigger (mechanical, to keep precision high).** Only apply this check when the change introduces a NEW filter on a *persistent* data entity (DB rows, cache entries, event-store records) in a READ path:

- a new SQL `WHERE`/`HAVING` clause on a query that returns stored records,
- a new `.filter()` / predicate / `continue`-to-skip over stored rows before returning them,
- a new conditional that excludes stored records from an API response, list, export, or default render.

If the change does not add a read-time filter over persisted data, skip this check; it does not apply to new UI toggles, in-memory transforms of request-scoped data, or filters over data that never hits storage.

**Method (structural trace, NOT keyword grep).** When the trigger fires:

1. Identify the model/entity being filtered (e.g. `Detection`, `Note`).
2. Trace that model's WRITE path: find where rows are created/saved (`Save`, `Create`, an ingestion or flush function). Read the validation immediately preceding the write.
3. Compare the new read-time filter against the write-time logic and answer:
   - **(a) Redundant?** If every stored row already satisfies the criterion at write time, the read filter does nothing useful (and may mislead future readers into thinking it does).
   - **(b) Contradictory?** If the write path admits rows by a *finer-grained or dynamically-adjusted* version of the same criterion (per-entity overrides, adaptive/dynamic thresholds, per-model settings, time-varying gates), a coarser *static* read filter will silently drop rows that were stored on purpose.

Case (b) is a **behavioral/intent conflict**: route it to Phase 3 category (d) Maintainer-confirm. Do not auto-fix. Severity **High** (legitimate stored data hidden from the user).

```go
// WORKED EXAMPLE (real PR, rejected by maintainer)
//
// Change: dashboard "recent detections" now calls a new datastore method that runs
//   WHERE confidence >= settings.Detection.Threshold // static global threshold
// API is opt-in (?aboveThreshold=true), default unchanged. Additive, tested, CI-green.
// Agents 1-4 and 6 all pass it: no wire/schema/contract break.
//
// Check 9 trigger fires: new WHERE on the persisted Detection entity in a read path.
// Trace the WRITE path -> internal/analysis/processor/processor.go, shouldFilterDetection():
//   a detection is saved only if result.Confidence > effectiveThreshold, where
//   effectiveThreshold may be a per-species custom threshold, the bat-model threshold,
//   or a DYNAMICALLY LOWERED threshold (dynamic-threshold feature drops the bar for a
//   species already confirmed at high confidence, down to a 0.20 floor).
//
// => Every stored row already passed its EFFECTIVE threshold at write time.
//    The new read filter re-applies the COARSER static global threshold, so it hides
//    detections that dynamic/per-species/bat thresholds intentionally let through
//    (e.g. a confirmed species later detected at 0.50 while global is 0.80).
//
// Verdict: case (b) contradiction. The change defeats the dynamic-threshold feature.
// Action: category (d) Maintainer-confirm, High. Name the colliding feature
// (dynamic confidence threshold), state the consequence (legitimate detections vanish
// from the dashboard), hold for maintainer decision. Do NOT auto-fix or revert.
```

## Severity Guide

| Category | Severity | Description |
|----------|----------|-------------|
| Data silently dropped | **High** | New data collected but never serialized/archived/returned |
| Read filter contradicts write-time invariant | **High** | Static read filter hides rows an adaptive/per-entity write gate kept on purpose (category d, maintainer-confirm) |
| Security gap in recursive processing | **High** | Sensitive data in unhandled composite types bypasses redaction |
| Validation gap | **Medium** | New option not included in "at least one required" check |
| Event schema inconsistency | **Medium** | Metadata keys differ across emission sites for same event |
| Constructor missing new field | **Medium** | New field not initialized in some construction paths |
| Sibling function asymmetry | **Medium** | Change applied to one function but not its semantic sibling |
| Cosmetic inconsistency | **Low** | Non-functional naming or ordering differences |

## Check 10: Query Parameters Dropped Across Redirect/Restore Round-Trips

When code saves "where the user is" before a redirect (login, auth, deep link) and restores it afterward, capturing only the path component drops filters, pagination, sort, and search state. The save stage and the restore stage must round-trip the *full* relative URL, not just the path.

**Pattern:** A login flow saves `window.location.pathname`, redirects to auth, then navigates back to the saved value. The query string (`?species=...&page=3`) is silently lost, so the user returns to a reset view.

```svelte
<!-- BAD: query string dropped before the auth redirect -->
sessionStorage.setItem('returnTo', window.location.pathname);

<!-- GOOD: round-trip path + query (+ hash if used for state) -->
sessionStorage.setItem('returnTo', window.location.pathname + window.location.search);
```

The same defect appears on the Go side when a handler reconstructs a return URL from `r.URL.Path` instead of `r.URL.RequestURI()`, or builds a redirect with `url.Path` but never re-attaches `url.RawQuery`.

**When to flag:** Any save-then-restore navigation (login `returnTo`, OAuth `state`, "continue where you left off") that captures only `.pathname` / `.Path`. Also flag redirect builders that parse a URL, mutate the path, and reassemble without preserving the original query string. Severity: Medium (lost user context, not data loss).

**Search patterns:**
```bash
# Frontend: path captured without search
grep -rn 'location.pathname' --include="*.svelte" --include="*.ts" | grep -v 'location.search'

# Backend: return-URL construction that may drop the query
grep -rn 'r\.URL\.Path\|\.RawQuery\|RequestURI' --include="*.go"
```

## Check 11: Configuration Parameters Missing from Cache Keys and Output Paths

When a cache key, derived filename, or memoization key omits a configuration parameter that changes the produced output, distinct configurations collide on one entry. The worst case: a transient error forces a fallback config, its (wrong) output is written under the shared key, and every later request is served the stale fallback even after the error clears. This is a dropped-parameter-across-stages defect: a value that determines the output never reaches the key-derivation stage.

```go
// BAD: key ignores the profile/model that changed the output
key := scientificName

// GOOD: every output-affecting parameter is part of the key
key := fmt.Sprintf("%s|%s|%s", scientificName, freqProfile, modelType)
```

**When to flag:** A new parameter (frequency profile, model variant, locale, quality tier, resolution) is added to a function whose result is cached or written to a derived path, but the cache key / filename builder was not updated to include it. Trace: parameter added -> does it reach `cacheKey(...)` / `filepath.Join(...)`? Severity: High when a fallback config can poison the shared entry, Medium otherwise.

**Search patterns:**
```bash
# Find cache-key / path derivation sites
grep -rn 'cacheKey\|CacheKey\|filepath.Join\|fmt.Sprintf.*key' --include="*.go"

# Compare the parameters a function accepts against what its key uses (manual)
grep -rn 'func.*\(Cache\|Store\|Lookup\|Resolve\)' --include="*.go" -A15
```

## Check 12: JOIN Type Changes Which Records Flow Through

The JOIN type on a query that hydrates a primary entity is part of the data-flow contract. An `INNER JOIN` against an *optional* relation silently drops every primary row whose related row is NULL, and collapses "primary missing" and "relation missing" into the same "not found" outcome, so callers pick the wrong default.

```go
// BAD: detections with no matching weather row vanish from the result set
db.Raw(`SELECT d.* FROM detections d
        INNER JOIN weather w ON w.detection_id = d.id`)

// GOOD: optional relation -> LEFT JOIN keeps the primary entity
db.Raw(`SELECT d.* FROM detections d
        LEFT JOIN weather w ON w.detection_id = d.id`)
```

**When to flag:** A new or modified query JOINs a primary entity to a relation that can be absent (nullable FK, optional metadata, lazily-populated side table) using `INNER JOIN` / `JOIN`, or a refactor switches a `LEFT JOIN` to `INNER`. Also flag GORM `Joins(...)` / `Preload` swaps that change inclusion semantics. Severity: High (records the user expects silently disappear).

**Search patterns:**
```bash
grep -rni 'inner join\|[^t] join ' --include="*.go" --include="*.sql"
grep -rn '\.Joins(\|\.Preload(' --include="*.go"
```

## Check 13: Static Defaults Used Where Probed Source Data Is Available

A pipeline stage that needs a property of its input (sample rate, channel count, frame size, dimensions, encoding) should read it from the actual probed source, falling back to a configured default only when probing yields nothing. Wiring the static default in unconditionally means a source whose real parameters differ from the model/config default flows through with the wrong assumption, causing timing drift, slowdowns, or corrupt downstream math.

```go
// BAD: always assumes the model's target rate, ignoring the real source
sampleRate := cfg.Decoder.TargetSampleRate

// GOOD: prefer probed source metrics; default only as a fallback, and log it
sampleRate := cfg.Decoder.TargetSampleRate
if probed := source.SampleRate(); probed > 0 {
    sampleRate = probed
} else {
    log.Warnf("source %s reported no sample rate, using default %d", source.ID, sampleRate)
}
```

**When to flag:** New code reads a source/stream property from a static config or model-default field when a probe/capture struct already carries the real value. The give-away is a config field used at a stage that has the actual source object in scope. Severity: Medium (silent quality/timing degradation), High if downstream math (resampling, windowing) depends on the value.

**Search patterns:**
```bash
# Config defaults used in processing stages that also have a source/probe in scope
grep -rn 'TargetSampleRate\|DefaultSampleRate\|cfg\..*SampleRate\|\.Channels\b' --include="*.go"

# Probe/capture accessors that should have been preferred
grep -rn 'func.*\(Probe\|SampleRate\|Channels\|Format\)(' --include="*.go"
```

## Check 14: Whole-Request Failure on Optional/Secondary Data

An endpoint that assembles a primary payload plus optional enrichment should not fail the whole request when only the enrichment fetch fails. Returning 500 because a secondary call errored couples the primary view to a non-critical dependency and breaks graceful degradation. The wiring fix: isolate the secondary stage so its error is logged and skipped, and the primary response still returns.

```go
// BAD: secondary lookup error tanks the entire response
weather, err := h.weather.ForDetection(ctx, id)
if err != nil {
    return echo.NewHTTPError(http.StatusInternalServerError, err) // primary view dies
}
resp.Weather = weather

// GOOD: degrade gracefully, primary payload still returns
if weather, err := h.weather.ForDetection(ctx, id); err != nil {
    log.Debugf("weather enrichment failed for %s: %v", id, err)
} else {
    resp.Weather = weather
}
```

**When to flag:** A handler that fetches a primary entity plus one or more optional/secondary datasets returns an error status (or aborts) when a secondary fetch fails, instead of returning the primary result without it. Distinguish from genuinely required data, which *should* fail the request. Severity: Medium (resilience regression; one optional dependency takes down a working view).

**Search patterns:**
```bash
# Handlers that error out after a secondary fetch
grep -rn 'StatusInternalServerError\|return err' --include="*.go" -B3 | grep -i 'weather\|thumbnail\|enrich\|optional\|stats\|extra'
```

## Check 15: Components/Icons Referenced in Template but Not Imported

A Svelte/TS component used in markup but never imported into the script block is a compile-time wiring failure (or a silent render of an unknown element). When new markup is added, every referenced component, icon, and helper must have a matching import, and unused imports left behind by a removal should be dropped.

```svelte
<!-- BAD: <SpeciesBadge> used but never imported -->
<script lang="ts">
  import { t } from '$lib/i18n';
</script>
<SpeciesBadge name={species} />   <!-- unknown element -->

<!-- GOOD: import every referenced component/icon -->
<script lang="ts">
  import { t } from '$lib/i18n';
  import SpeciesBadge from '$lib/components/SpeciesBadge.svelte';
</script>
<SpeciesBadge name={species} />
```

**When to flag:** New markup references a PascalCase component or icon element with no corresponding import in the script block. Also flag the reverse after a deletion: a component dropped from markup whose import lingers. Severity: High (build break) when the project compiles components; Low for a stale unused import.

**Search patterns:**
```bash
# List PascalCase elements used in a file, then confirm each has an import
grep -oE '<[A-Z][A-Za-z0-9]+' path/to/Component.svelte | sort -u
grep -n 'import .* from' path/to/Component.svelte
```

## Check 16: Evaluation Window Finer Than the Stored Bucket Resolution

When a check evaluates metrics over a time (or size) window that is finer than the resolution at which those metrics are stored, the lowest-resolution bucket bleeds in events from outside the intended window, producing false positives. This is a boundary mismatch between the evaluation stage and the storage stage: the window and the bucket granularity were wired together without checking that the window is at least one bucket wide.

```go
// BAD: a 10-minute window evaluated against hourly buckets pulls in
// up to ~50 minutes of out-of-window events
if window := rule.WindowSeconds; sumOverBuckets(hourlyBuckets, window) >= rule.Limit {
    fire(rule)
}

// GOOD: only run the high-resolution check when the window covers >= 1 bucket
if rule.WindowSeconds >= bucketResolutionSeconds &&
    sumOverBuckets(hourlyBuckets, rule.WindowSeconds) >= rule.Limit {
    fire(rule)
}
```

Note: this is distinct from Check 9 (read filter vs write invariant). Check 9 is about *which persisted rows* a filter hides; Check 16 is about an *evaluation window* spanning coarser-grained aggregate buckets than its own resolution.

**When to flag:** A new evaluation/alert/trend window is compared against pre-aggregated buckets (hourly/daily counters, rollups, histogram bins) without a guard that the window is at least as large as the bucket resolution. Severity: Medium (false positives / spurious firing from out-of-window data).

**Search patterns:**
```bash
grep -rn 'Window\|bucket\|Bucket\|resolution\|Resolution\|rollup' --include="*.go"
grep -rn 'hourly\|daily\|perHour\|perMinute' --include="*.go"
```

## Check 17: Stale Configuration Capture

**Precondition.** This check applies when the project applies configuration changes without a
restart: a file watcher, a SIGHUP handler, a settings UI that writes and re-reads, an admin endpoint
that swaps a config snapshot. `scripts/discover.sh` reports that as `config_reload`. Where nothing
reloads config at runtime, a constructor-time copy is not a defect, and this check does not apply.

Where it does apply, the shape is always the same. The project publishes a current configuration
snapshot, and every reader is expected to fetch it at the point of use. A value copied out of
config at construction becomes a frozen snapshot: the rest of the system sees the new value after a
reload, this code does not, and the divergence only appears when someone actually changes that
setting at runtime. The UI reports the save succeeded, so nothing looks broken.

```go
// BAD: constructor-time snapshot read on the reload path (observed in prior runs)
type Engine struct{ cfg *Config } // captured once in NewEngine()
func (e *Engine) ReloadModel() error {
    locale := e.cfg.Locale        // stale: a locale change is ignored until restart
    return e.loadLabels(locale)
}

// GOOD: read the live snapshot at method entry, hand it to sub-methods
func (e *Engine) ReloadModel() error {
    c := e.currentConfig()        // whatever the project's live accessor is
    return e.loadLabels(c.Locale)
}

// GOOD: per-request read in a handler or middleware
func (s *Server) requireLiveAudio(next http.Handler) http.Handler {
    return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
        if !s.currentConfig().PublicAccess.LiveAudio {
            http.Error(w, "forbidden", http.StatusForbidden)
            return
        }
        next.ServeHTTP(w, r)
    })
}
```

For a setting that genuinely CANNOT be reloaded, do not let it silently no-op. Surface
restart-required through whatever mechanism the project has, and mark it only after the fallible
apply work succeeds, so a rolled-back save does not leave a sticky banner (observed in a prior run):

```go
if listenerChanged(oldC, newC) { reasons = append(reasons, "restart.reasons.listener") }
// ... perform fallible reconfiguration; on failure, roll back and DO NOT mark ...
for _, r := range reasons { markRestartRequired(r) } // after success only
```

**When to flag:**
- A constructor that copies a config value into a struct field (`s.threshold = cfg.Detection.Threshold`)
  that is later read on a request, processing or reload path.
- Direct reads of a captured config pointer on that path **where a sibling already uses the live
  accessor**. That sibling inconsistency is exactly the shape observed in a prior run: one loader was live, its
  neighbour was stale, and the two sat in the same file.
- A value derived from config and cached once, with no refresh on the reload path.
- A non-reloadable setting that neither reloads nor signals restart-required, so it silently
  no-ops; or one that signals BEFORE its fallible apply step.
- **A coverage registry that must enumerate every config leaf, missing the new one.** Some projects
  assert reload behaviour reflectively, failing CI when any leaf has no declared category. Where
  such a registry exists, "this field reloads fine" is necessary and not sufficient: the entry is
  still required. A parent-path entry usually covers its children (observed in a prior run).

**When NOT to flag:** reads already going through a live accessor; config read once at construction
and never again (genuinely immutable wiring, such as choosing an implementation at boot); values
correctly behind the restart-required path; and snapshot copies taken deliberately for one atomic
operation and not reused across reloads.

```bash
# 1. Name the config type first; everything below keys on it.
#    (ast-grep is better than grep here if available: `sg run -l go -p '$S.$F = $C.$G'`)
grep -rnE 'type +[A-Z]\w*(Config|Settings) +struct' --include="*.go" .

# 2. Config captured into a struct field at construction. Deliberately broad:
#    any assignment whose right side is a dotted read off a config-ish receiver.
grep -rnE '\.[A-Za-z]+ *[:]?= *[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*\.(Config|Settings|Cfg|cfg|conf|settings)\.' \
  --include="*.go" . | grep -v _test.go

# 3. READS off a captured field, which is the half a narrow assignment regex
#    misses entirely: `e.cfg.Locale`, `o.settings.X`, aliases, nested paths.
grep -rnE '\b[a-z][A-Za-z0-9_]*\.(cfg|conf|config|settings|Settings|Config)\.[A-Za-z]' \
  --include="*.go" . | grep -v _test.go

# 4. Find the live accessor, then look for readers that bypass it
grep -rnE 'func .*(current|Current|Get)(Config|Settings)\(' --include="*.go" .
grep -rniE 'markRestartRequired|restartRequired|reloadRegistry' --include="*.go" .
```

## Check 18: Generated-Artifact Cross-Job Dependency

11. **Generated-artifact cross-job dependency** (CI wiring, observed in a prior run): when a CI job generates a descriptor/manifest/index/lockfile/SBOM/release-notes artifact whose CONTENT names or links the outputs of OTHER jobs in the same workflow (container image tags, published package versions, asset URLs, doc/site URLs), enumerate every referenced output and confirm the job(s) that publish each are in this generating job's `needs` (transitively), or otherwise ordered before it. Flag any referenced output whose producer is a parallel, non-ancestor job: the artifact can be published advertising something that does not exist yet (the bug: the manifest job `needs: [build, checksums]` advertised the version-pinned image that the un-depended `docker` job pushes, so the manifest could reference a not-yet-pushed tag). Verifying the generator waits for the inputs it READS is necessary but not sufficient; you must also check what its OUTPUT references. Do NOT flag a moving/rolling tag (`:latest`, `:nightly`) guaranteed to already exist from a prior run, or a reference the artifact explicitly marks best-effort/unverified.

## Check 19: Routing Parity for a New Route/Subpage

12. **Routing parity for a new route/subpage** (observed in a prior run): when a change registers a new route, subpage, or nav entry, find the SIBLING routes of the same kind and verify the new one matches their EXACT registration shape: which map(s)/table(s) it appears in and how its title/breadcrumb/guard is resolved. Flag a new entry added to a map its siblings are ABSENT from (e.g. a System subpage added to BOTH a `pathToRouteMap` and a `systemSubpages` title map when the sibling subpages appear in only the title map and get their title via `handleSubpageRouting`). The extra exact-match entry can shortcut the title/guard logic and return early with the wrong (generic) title. Verify the RENDERED title/route for the new path, not merely that "the wiring is present." (Escaped in a prior run: the import-export subpage landed in both maps, so it showed "System" instead of "Import/Export"; Sentry caught it after a focused gate skipped this dimension.) Corollary: do NOT skip the integration dimension on a change that adds routing/wiring/a new endpoint, even when the task-review looked thorough. **Golden-inventory corollary (observed in a prior run):** a route add/remove/rename also invalidates any GOLDEN/exhaustive enumeration of the FULL set that lives in a DIFFERENT package/file than the one changed. It is not enough that the domain's own registration test was updated (`AssertRoutesRegistered` in the domain package) if a parent/sibling package pins the whole route set against a hardcoded sorted list (`routes_enumeration_test.go` / `goldenRoutes` / `MatchesGolden`). `grep -rn "goldenRoutes\|routes_enumeration\|MatchesGolden\|AssertRoutesRegistered\|EnumerateRoutes"` across the WHOLE repo and confirm every full-inventory test was updated. This generalizes to any exhaustively-enumerated registered entry (CLI subcommands, metric names, event/SSE kinds, catalog IDs). Local/CI "changed packages" testing skips the reverse-dependent that owns the golden list, so prove it explicitly: `go test ./<parent-pkg>/ -run 'Golden|Enumeration'`.

## Check 20: Committed Generated Artifact Not Regenerated

**Trigger:** the repo commits a file produced by a generator, and a drift-guard test regenerates it
and diffs the committed copy. `scripts/discover.sh` reports `generated_artifacts` with the files it
found (a `Code generated ... DO NOT EDIT` header or a generated filename), the drift-guard tests,
and the regeneration targets it saw in a Taskfile, Makefile or package.json.

**Why a diff-only review cannot see it.** The artifact is a separate committed file. When a change
edits the SOURCE of generation and not the artifact, nothing in the diff looks wrong; the failure
appears in CI, on every platform at once, because the guard regenerates into a temp dir and diffs.

**The check.** For every change to a generation source, confirm the regenerated artifact is in the
same changed-file list. Sources are usually one of:

- struct fields and their encoding tags (`json`, `yaml`, `jsonschema`, `mapstructure`, `description`),
  where a schema or docs table is generated from the type
- an API or protocol definition, where a client or server stub is generated
- a fixture input, where a golden file is generated
- a dependency manifest, where a lockfile or SBOM is generated

If the artifact is absent from the changed files, flag it and name the regeneration command
discovery reported. Severity High: it breaks CI everywhere, and the fix is one command.

**Carve-out:** a source element explicitly excluded from generation, such as a `yaml:"-" json:"-"`
runtime-only field.

## Check 21: Grid/Flex Placement Contract

**Trigger:** the diff adds or restructures a page or route-level component (one the router renders
into a shared layout slot), or changes a component's ROOT element or its classes.

**The contract.** A child element must carry whatever placement class its container requires. In a
CSS grid, a direct child of a `grid-cols-N` container needs an explicit `col-span-*` or it occupies
a single 1/N track: on a 12-column container that is roughly 100px, and the whole page renders as a
thin strip. A child of a flex row meant to fill space needs `flex-1` or `w-full`.

**The check.** Find the container the new component mounts into and read its classes. Then read a
known-good sibling that already mounts there, and compare the root element's placement classes.
Flag any new page whose root omits what its siblings carry.

```bash
# Find the layout container and what it declares
grep -rn 'grid-cols-\|flex-row' --include='*.svelte' --include='*.tsx' src/ | head
# Then compare the new page's root against a sibling that already works
grep -n 'class=' "$NEW_PAGE" | head -3   # the page this diff added
```

**Why the rest of the gate cannot catch it (observed in a prior run).** Unit tests assert attributes, not computed
layout: jsdom has no layout engine, so a collapsed grid child passes every test. Static review
misses it unless it cross-checks the container contract, which is a second file. This escaped a
full gate run and was found only when someone opened the page.

**Carve-out:** the component is not a direct child of the grid or flex container, because an
intermediate wrapper supplies placement.

**Severity:** High, the page is unusable. NOTE: a layout-bearing frontend change also warrants the
visual render check in Phase 3. Static review cannot see a collapsed grid child.

## Check 22: Full-Stack Field-Consumption Contract

15. **Full-stack field-consumption contract (frontend gates on a field the API never serializes)** (observed in a prior run, abandoned attempt): when a frontend component NEWLY gates rendering or behavior on a data field (`{#if detection.clipName}`, `hasClip = !!x.field`, a disabled/hidden control keyed on `x.field`), trace that field back to the ACTUAL API response the component consumes and confirm the SERVER serializes it. The escaped change flipped every detection media surface to gate on `detection.clipName`, but the REST `DetectionResponse` handler struct never set `clipName` (a *different* struct from the shared `dto` type that did carry it), so every export-ENABLED user lost all players, spectrograms, and downloads. Two traps to check explicitly: (a) a TS type or shared DTO declaring the field is NOT proof the endpoint the component actually calls emits it, and multiple response structs can exist for one entity (verify the one the handler returns); (b) a green component/unit test that MOCKS the field masks the gap, so require a PRODUCER-side test (handler/integration) that would fail if the endpoint omits the field. Flag any new frontend field-gate whose backing endpoint does not demonstrably serialize the field, and any test that only proves the mock. Severity High (feature silently dead for existing users despite green CI and green unit tests).

## Check 23: Regenerate/Normalize Path Drops a Creator Transform

16. **A regenerate/normalize path drops a transform its sibling CREATOR applies** (observed in a prior run): when the SAME persisted or derived artifact (a filename, a serialized field, a computed key, a normalized value) is produced by TWO code paths, a primary CREATOR and a later REGENERATE / normalize / rewrite, and the change touches the regenerate path, any post-processing the creator applies AFTER the base construction (an extension override, unit normalization, defaulting, sanitization, rounding) must be reapplied on the regenerate path or the two diverge for exactly the edge case that triggers the post-processing. The escaped case: `resolveClipName` (create path) applied `needsBatFormatFallback` to force a `.wav` extension for bat models above 48kHz, but the extended-capture `normalizeDetectionTimes` regenerated `ClipName` via `generateClipNameWithDuration` WITHOUT reapplying the fallback, so a bat extended-capture clip's persisted name flipped back to the configured MP3/Opus extension while the exporter still wrote `.wav` (media 404). Find the CREATOR for the artifact the changed regenerate path emits, enumerate every transform it applies after the base construction, and confirm the regenerate path applies each (ideally by routing both through one shared helper). Flag any creator-only transform missing on the regenerate path, naming both functions. Severity High when the divergence makes the stored value point at a file/record that does not exist. Carve-out: the transform is provably irrelevant on the regenerate path (a different input domain that can never trigger it), or both paths already share one helper.

## Check 24: CI Step Compiles a Package Needing an Unbuilt go:embed Artifact

17. **A new CI step compiles a Go package whose transitive `//go:embed` artifact the job never builds** (observed in a prior run). When the diff adds or changes a CI step that runs `go build` / `go test` on a package, that package plus everything it transitively imports is compiled. If any of those packages does `//go:embed <path>` of a BUILD-PRODUCED artifact (the frontend `dist` bundle, ML model files, generated assets) and the CI job does not produce that artifact, the Go toolchain fails at COMPILE time with `pattern <p>: no matching files found`, surfaced by gotestsum as `[setup failed]` with `0 tests` run: the intended coverage silently never executes.

The escaped case: a testcontainer-tests step ran `go test -tags=integration,pebble_e2e ./internal/api/` for a new AutoTLS e2e. `internal/api` transitively imports `frontend`, whose `frontend/embed.go` (guarded `//go:build !skipfrontend`) does `//go:embed all:dist`. That job never builds the frontend (its other steps test `internal/mqtt`, `internal/spectrogram`, `internal/testutil/containers`, none of which import `frontend`), so the step failed with `frontend/embed.go:10:12: pattern all:dist: no matching files found`. Fix: add `noembed,skipfrontend` to the step's tags, which selects the stub `frontend/embed_skipfrontend.go` (`//go:build skipfrontend`) instead of the real embed.

Why the gate missed it: the integration-wiring reasoning treated "will this build in this job" as a LINK-time native-dependency question, verified the job sets up TensorFlow Lite (a cgo LDFLAGS dep) and that ONNX is dlopen-based (no link dep), and concluded the package builds. `//go:embed` of a missing path is a distinct, earlier failure mode: a compile error from an absent build artifact, not an absent shared library. It is invisible in a local tree that already has `frontend/dist` built, so local runs pass and give false confidence.

How to check: for a new CI step compiling a Go package under build tags, grep the target package's transitive dependency tree for `go:embed` (`grep -rn "go:embed" internal/<pkg> frontend/ ...`, or start from the known embedders: the frontend package, model/asset packages). For each build-produced embed found, confirm the job either (a) builds the artifact before the step (a `frontend-build` / asset-generation step), or (b) passes the build tag that swaps the embed for a stub. Cross-check the repo's OTHER go-build jobs (lint, unit-tests) for how they tag the SAME package: a sibling job passing `--build-tags=noembed,skipfrontend` (or the repo's equivalent) is a strong signal the embed is optional-by-tag and the new step must pass the same. Severity High: the step turns red on every run, or (worse, if `continue-on-error`/matrix-masked) the coverage silently never runs.

Carve-out: the job demonstrably builds the embedded artifact before the compile step, or the target package and its transitive imports use no build-produced `//go:embed` (only committed files, which are always present).

## Check 25: Multi-Encoder Struct Tag Consistency

**Trigger:** a change adds a field (especially a whole new section) to a struct that is
serialized through more than one encoder, or consumed by more than one generated artifact:
`yaml` + `json` tags, a generated JSON schema, a docs table, an API response DTO, a
frontend TypeScript type.

**Why the mechanical checks miss it.** The guards are usually keyed on ONE encoder. A schema
generator typically reads `yaml` tags; a reload-coverage registry typically reflects over Go
FIELD names. So a wrong `json` tag passes the schema drift guard, the coverage guard, lint and
the whole test suite, while the API emits a key that matches nothing in the schema or the docs.
A green drift guard proves the yaml-keyed artifacts agree with each other, never that the json
tag agrees with them.

**The check.**

1. Diff the new field's FULL tag set against the SIBLING fields of the same struct, and
   state the convention they follow.

```bash
# The escaped case (observed in a prior run): every sibling section used a lowercase json tag
# matching its yaml key; the new one did not.
grep -nE '^\s+[A-Z]\w+\s+\w+Config' path/to/config.go
#   Audio     AudioConfig     `yaml:"audio"     json:"audio"`
#   AudioV3   AudioV3Config   `yaml:"audiov3"   json:"audioV3"`   <-- deviation
#   Storage   StorageConfig   `yaml:"storage"   json:"storage"`
```

2. Any deviation is a finding unless it is deliberate AND the code says so.
3. Confirm the key the API actually emits matches the generated schema, the docs, and any
   frontend consumer:

```bash
# Then check the emitted key against every artifact generated from that struct.
# `grep -rn ... -- '*.json'` passes LITERAL filenames, not globs, so it silently
# scans nothing. Use --include, or rg --glob.
grep -rn --include='*.json' --include='*.md' '"audiov3"\|"audioV3"' .
grep -rn 'audioV3\|audiov3' $(jq -r '.frontend_roots.value[].dir' /tmp/gate-facts.json) | head
```

**Do NOT flag:** a field intentionally exposed under a different API name with a comment
explaining why, or a `yaml:"-"`/`json:"-"` runtime-only field.

**Severity:** Medium (the API contract disagrees with its own published schema and docs;
clients that generate types from the schema break on that key).
