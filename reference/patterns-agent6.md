# Agent 6: Regression & Backward Compatibility

Regressions, backward-compatibility breaks and user-facing behavioural changes that would hurt
existing users on upgrade. You run your own diff analysis, then cross-validate with an external
second-opinion reviewer, then report. You receive the full diff AND the changed file paths AND the
what's-new list.

Open your report with: the file you read and the number of checklist items you loaded. Classify each
finding **[CHANGED]** or **[PRE-EXISTING]**.

**The guiding question for every change:** "would an existing user with a working setup see
something break, lose data, or behave differently after upgrading to this code?"

A change is a regression if it affects the existing, working path. Brand-new code never reached by
an existing path cannot regress. But do NOT mistake "additive on the wire" for "behavior-preserving
for the user": additive code at the API or DB layer (a new opt-in query param, a new column, a new
optional field) CAN cause a regression when an existing client surface (a dashboard call, a
default-rendered list, an existing workflow, a default report) is changed to consume it in a way that
alters what existing users see or do. **The user experience is what regresses, not the JSON
contract.** The test is the rendered result for an existing user after upgrade, not whether the wire
shape stayed compatible. When such a change also conflicts with another feature's intent (Agent 5
check 9), route it to Maintainer-confirm rather than fixing it.

## Step 1: Diff analysis

Examine the diff (added, removed AND modified lines, not just current state) across these surfaces:

1. **Config & settings schema** (structs with `yaml`/`koanf`/`mapstructure` tags, or Rust structs
   with `#[serde(...)]`): renamed or removed keys, changed struct tags (silently orphans values in
   every existing `config.yaml`), retyped fields (scalar to list, string to int), changed defaults
   (alters behaviour for users who never set the key), removed sections with no migration or alias.
   In Rust also read the CONTAINER attribute: `#[serde(rename_all = ...)]` renames every field at
   once, so a one-line change is an N-field wire break, and dropping `#[serde(default)]` turns an
   optional key into a required one. **`contract-diff.sh` is Go only**, so for Rust the whole
   surface is yours to enumerate by reading, and even on Go it covers tags, field types and CLI
   flag defaults but not a changed `Default` impl.
2. **HTTP/RPC response contracts**: removed, renamed or retyped JSON response fields,
   changed or removed endpoint paths and methods, changed status codes, new required request fields
   or query params, renamed query params. These break existing clients, integrations and the frontend.
3. **DB schema & migrations** (GORM models, migration code): dropped or renamed columns, retyped
   columns, non-additive schema changes, missing or irreversible migrations, AutoMigrate changes that
   lose data or fail on existing databases. Flag any non-additive model change lacking a safe
   migration.
4. **CLI flags & user UX** (cobra commands, clap `#[arg(...)]` fields, flag definitions): removed or
   renamed flags, changed flag defaults, changed detection thresholds or other defaults altering
   detection output, changed notification behaviour, changed dashboard workflows, changed
   log/export/filename formats that users or scripts parse. A clap flag whose name is DERIVED from
   the field name (`#[arg(long)]`) is renamed by renaming the field, which does not read as a CLI
   change in the diff.
5. **Regressions in existing logic**: changed conditionals, thresholds or branches altering output
   for inputs that previously worked; removed handling of a case the old code handled; reordered
   operations changing observable results; tightened validation now rejecting previously-accepted
   input.
6. **Primitive / engine swaps (refactor-equivalence)** (HIGH): when the diff REPLACES one parsing,
   encoding, normalization or formatting primitive with another (`url.Parse` -> `net.SplitHostPort`
   or manual splitting, `regexp` -> `strings`, `strconv` -> hand-rolled, a `time.Parse` layout change,
   a library call -> a reimplementation), do NOT verify "my chosen examples still pass". Characterize
   the FULL input domain of the REPLACED primitive and enumerate the inputs where old and new
   DIVERGE. Look up what the replaced function documents and handles (for `url.Parse`: schemes,
   paths, userinfo, query strings, IPv6 brackets, IDNA; for `net.SplitHostPort`: IPv6 zone IDs,
   missing port) and confirm EACH capability is preserved or intentionally dropped. **Derive this
   divergence corpus yourself from the primitives' semantics; do NOT work from an example list handed
   to you in the prompt.** The escaped `ws://host/path` regression (host silently became `host/path`,
   passing three review passes whose prompts all listed the same path-less corpus) is the canonical
   miss this check exists to prevent.
7. **Rust library API** (when the crate is published or consumed outside this repo): a variant
   added to a `pub enum` that is not `#[non_exhaustive]` breaks every downstream exhaustive `match`;
   so do a new required trait method with no default, a narrowed `pub fn` signature, and a `pub`
   type that stops being `Send`/`Sync`. All are semver-major, and none of them changes a wire
   format, so nothing else in this list catches them, and no script reports them.

For each candidate, record: the surface, the specific change (old to new), why it breaks or changes
behaviour for existing users, the `file:line`, and a proposed migration/alias/deprecation path.

## Step 2: External second-opinion cross-validation

Run a focused independent review with an external second-opinion reviewer to confirm or refute your
Step 1 findings and surface anything missed. Run it as a fresh, isolated one-shot invocation, kept a
separate session from any background review so chaining does not pollute context.

Write the diff to a temp file inside the repo so the reviewer can read removed and old lines, pass
the absolute paths of changed files for current-state context, and clean up the temp file afterward.
Use the prompt template in the detail section below.

## Step 3: Report

Keep findings the reviewer confirmed, drop ones it convincingly refuted (note the disagreement if unsure),
and add new issues it surfaced **after verifying them against the diff yourself**. Severity:

- **Critical**: silent data loss on upgrade (destructive migration, dropped column with live data),
  or config that fails to load after upgrade.
- **High**: removed or renamed API field or config key with no migration, a changed default that
  silently alters detection behaviour, a removed CLI flag.
- **Medium**: defensible but undocumented behavioural change, missing deprecation path, changed
  output format.
- **Low**: cosmetic or easily-tolerated change.

For any unavoidable break, state the recommended migration path: config key alias or deprecation,
additive migration plus backfill, API versioning, or preserving the old default behind a flag.

---

## Detail Sections

Agent 6 finds changes that break or silently alter behavior for users who already run the software and then upgrade. It does its own diff analysis first, then runs an independent external second-opinion review to confirm/refute and extend its findings.

**The core distinction:** a regression/compat issue requires a *prior working behavior* to break. New code with no predecessor cannot regress. So read the diff, not just the current file: the removed (`-`) and changed lines are where breaks hide. A field that disappears, a default that flips, a column that is dropped, a flag that is renamed: these are invisible if you only look at the final state.

## The Diff-Comparison Method

For each hunk in the diff, ask in order:

1. **Did a name in a stable contract change?** Struct tags (`yaml`, `koanf`, `mapstructure`, `json`), exported identifiers, route paths, flag names, DB column names. A rename is a removal plus an addition: old clients/configs/databases still use the old name.
2. **Did a default change?** A literal default in a config struct, flag definition, or `if x == "" { x = ... }` fallback. Users who never set the value inherit the new behavior silently.
3. **Did a type change?** Scalar to list, string to enum, int to struct. Existing serialized data (config file, DB row, API payload) no longer unmarshals.
4. **Did existing logic change its output?** A threshold, comparison, rounding, ordering, or branch that now produces a different result for an input that previously worked.
5. **Is the change additive and safe, or does it require existing data to migrate?** Additive (new optional field with a default) is safe. Destructive (drop/rename/retype) needs a migration or alias.

## Surface 1: Config & Settings Schema

A project that loads a config file into a struct has made the struct tag the wire contract with every config file already on disk. Renaming or removing a tag orphans that user's value: it loads as the zero value or the default, silently changing behaviour on upgrade for someone who changed nothing.

```go
// BAD: renaming the yaml tag orphans every existing config.yaml that used "locale"
type Settings struct {
    // before: Locale string `yaml:"locale"`
    Language string `yaml:"language"` // existing "locale:" lines now ignored -> default
}

// GOOD: keep the old key working via an alias / deprecation, or migrate on load
type Settings struct {
    Language string `yaml:"language"`
    Locale   string `yaml:"locale"` // deprecated alias; migrate to Language on load, then warn
}
```

```go
// BAD: changing a default silently alters behavior for users who never set it
// before: Threshold float64 with default 0.8
DefaultThreshold = 0.3 // every existing install starts detecting far more / fewer birds

// A default change is a behavioral change. It may be intended, but it MUST be
// called out (release notes) and, for detection-affecting defaults, justified.
```

**What to flag:** any removed/renamed/retyped struct tag in a settings type; any changed literal default; any new *required* field with no default that breaks loading of older configs; removal of a config section without a migration path.

**Search commands:**
```bash
# Tag changes in the diff (look for - lines removing/renaming yaml/koanf/json tags)
CFG=$(jq -r '.routing.config[]' /tmp/gate-scope.json)
[ -z "$CFG" ] && echo "skip: no config files in this changeset" || git diff -- $CFG | grep -E '^[-+].*`(yaml|koanf|mapstructure|json):'

# Find the loader / migration code that should absorb renamed keys
grep -rn 'koanf\|viper\|yaml.Unmarshal\|UnmarshalExact\|migrate.*[Cc]onfig' --include='*.go' ./
```

## Surface 2: HTTP/RPC Response Contracts

Handlers and response structs define the contract the frontend and every external client depend on. Removing or renaming a `json` field, changing a status code, or changing a route is a breaking change for anything already calling that endpoint. `scripts/scope.sh` reports these files as `routing.api`; classification is by content, so they are found wherever the project keeps them.

```go
// BAD: renaming a json field breaks every client reading "common_name"
type DetectionResponse struct {
    // before: CommonName string `json:"common_name"`
    Name string `json:"name"` // frontend + API consumers still read common_name -> undefined
}

// BAD: tightening a response to a new required-shaped type, or dropping a field
// that the Svelte frontend binds to, produces blank UI with no error.

// GOOD: additive change - new field, old fields preserved
type DetectionResponse struct {
    CommonName string `json:"common_name"`
    Name       string `json:"name,omitempty"` // new, optional; old clients ignore it
}
```

**What to flag:** removed/renamed/retyped `json` response fields; changed or removed route paths/methods; changed HTTP status codes for the same condition; new required request params or body fields; renamed query parameters.

**Search commands:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# json tag and route changes in the API diff. Take the paths from routing.api in
# the scope manifest rather than guessing where this project keeps its handlers.
git diff -- $(jq -r '.routing.api[]' /tmp/gate-scope.json) \
  | grep -E '^[-+].*(`json:|\.(GET|POST|PUT|DELETE|PATCH)\(|http\.Status)'

# Confirm the frontend still references any field you changed
grep -rn 'common_name\|fieldYouChanged' $FE
```

## Surface 3: DB Schema & Migrations

GORM models map to columns in the user's existing SQLite/MySQL database. AutoMigrate adds new columns/tables but does NOT drop, rename, or retype safely: a rename appears as "drop old column + add new column", losing the data in the old column. Retyping can fail or silently coerce.

```go
// BAD: renaming a model field renames the column -> AutoMigrate adds a new empty
// column and abandons the old one; existing rows lose the value.
type Note struct {
    // before: ConfidenceScore float64
    Score float64 // old "confidence_score" data stranded / dropped
}

// BAD: dropping a field that holds live data, or changing float64 -> int (truncation)

// GOOD: additive only, or an explicit migration that copies data before drop
// 1. add new column, 2. backfill from old, 3. drop old in a later release
```

**What to flag:** dropped or renamed model fields/columns; retyped columns; new `NOT NULL` columns without a default (fails on existing rows); migrations that are destructive or have no down/rollback; any non-additive change lacking explicit migration code.

**Search commands:**
```bash
# Model field changes in the datastore diff
DB=$(jq -r '.routing.db[]' /tmp/gate-scope.json)
[ -z "$DB" ] && echo "skip: no db files in this changeset" || git diff -- $DB | grep -E '^[-+]\s+[A-Z]\w+\s+'

# Find AutoMigrate / explicit migration code
grep -rn 'AutoMigrate\|Migrator()\|func.*[Mm]igrate' --include='*.go' ./
```

## Surface 4: CLI Flags & User UX

Cobra flags, their defaults, and detection-affecting defaults are part of the user-visible contract. Removing or renaming a flag breaks scripts and systemd units; changing a default changes behavior for everyone who relied on it.

```go
// BAD: renaming a flag breaks existing invocations and install.sh / systemd units
// before: cmd.Flags().String("rtsp-url", "", "...")
cmd.Flags().String("rtsp", "", "...") // scripts passing --rtsp-url now error out

// BAD: changing a detection default (threshold, overlap, sensitivity) silently
// changes what every existing user detects.

// GOOD: keep the old flag as a hidden deprecated alias that maps to the new one
cmd.Flags().String("rtsp", "", "...")
cmd.Flags().String("rtsp-url", "", "deprecated: use --rtsp")
_ = cmd.Flags().MarkDeprecated("rtsp-url", "use --rtsp")
```

Also flag changes to user-parsed output: clip filename templates, export/CSV column order, log line formats, and notification payloads. Users and downstream scripts parse these.

**Search commands:**
```bash
# Flag definitions and defaults changed in the diff
git diff | grep -E '^[-+].*(Flags\(\)\.|MarkDeprecated|filenameTemplate|default.*[Tt]hreshold)'

# Find where defaults / thresholds live
grep -rn 'Flags()\.\|threshold\|overlap\|sensitivity' --include="*.go" cmd/ internal/
```

## Surface 5: Regressions in Existing Logic

A pure logic change with no schema involved can still break a path that worked. Look for changed conditionals, thresholds, loop bounds, error handling that now returns early, validation that now rejects previously-accepted input, or reordered operations that change observable results.

```go
// BAD: tightened validation now rejects inputs the old code accepted
// before: if name == "" { return errEmpty }
if !isValidScientificName(name) { return errInvalid } // existing data with loose names now fails

// BAD: changed comparison flips behavior at the boundary
// before: if score >= threshold
if score > threshold { ... } // detections exactly at threshold no longer fire
```

**Review action:** for every changed conditional/threshold/validation, construct one input that the *old* code handled and confirm the *new* code still handles it the same way. If it does not, that is a regression unless intended and documented.

## Step 2: External Second-Opinion Cross-Validation

After Step 1, run an independent external second-opinion review to confirm/refute your candidates and surface anything missed. Use a fresh one-shot invocation, kept separate from any background review's session so chaining does not pollute context. The reviewer can read files inside the project workspace, so write the diff to a temp file in the repo, then remove it afterward.

```bash
# Capture the diff so the reviewer can see removed/old lines (use "git diff HEAD" if changes are staged)
git diff > .gate-regression-review.diff

# Invoke your external second-opinion reviewer, pointed at the project root, with this prompt:
# "Review the following. REVIEW ONLY, do NOT modify any files.

I am cross-validating a pre-push review focused ONLY on REGRESSIONS, BACKWARD-COMPATIBILITY breaks, and user-facing BEHAVIORAL changes that would hurt EXISTING users when they upgrade. Ignore generic code quality, style, and unrelated bugs; other reviewers cover those.

The change set is in .gate-regression-review.diff (read it to see removed/old lines). Current file state is in these files:
<absolute paths of changed files>

Focus surfaces:
1) Config/settings schema: renamed/removed/retyped yaml/koanf tags, changed defaults, configs that will not load after upgrade.
2) REST API v2 contracts: removed/renamed/retyped JSON fields, changed paths/methods/status codes, new required params.
3) DB schema and migrations: dropped/renamed/retyped columns, non-additive or destructive migrations, data loss on upgrade.
4) CLI flags and defaults: removed/renamed flags, changed defaults, changed detection thresholds, changed output/notification formats users parse.
5) Regressions: logic changes that alter output for inputs that previously worked.

I found these candidate issues:
<numbered list: surface, change old -> new, file:line, why it breaks for existing users>

For EACH of my candidates, reply CONFIRMED or REFUTED with a one-line reason. Then list any ADDITIONAL regression / backward-compat / behavioral issues I missed, each with file:line and a suggested migration path. Be specific and cite the diff; do not restate generic best practices."

# Clean up so the temp diff is never committed
rm -f .gate-regression-review.diff
```

Reconcile: keep CONFIRMED findings, drop convincingly REFUTED ones (note any disagreement you are unsure about), and verify each new reviewer-surfaced issue against the diff before adding it. Do not blindly accept the reviewer's output; it is a second opinion, not the verdict.

## Severity Guide

| Category | Severity | Description |
|----------|----------|-------------|
| Silent data loss on upgrade | **Critical** | Destructive/renaming migration, dropped column with live data, config that fails to load |
| Breaking contract change, no migration | **High** | Removed/renamed API field or config key, removed CLI flag, retyped persisted field |
| Detection-affecting default change | **High** | Changed threshold/sensitivity/default that silently alters what users detect |
| Undocumented behavioral change | **Medium** | Defensible change with no deprecation path or release-note callout |
| Changed user-parsed output format | **Medium** | Filename template, CSV columns, log/notification format that scripts parse |
| Cosmetic / easily tolerated | **Low** | Change unlikely to affect any real existing user |

## When NOT to Flag

- Purely additive changes: a new optional config key with a default, a new `omitempty` JSON field, a new nullable column, a new CLI flag. Old configs/clients/databases keep working.
- New features with no prior behavior to regress.
- Internal/unexported refactors that do not cross a user-visible contract (config, API, DB, CLI, parsed output).
- Changes already paired with a migration, alias, or deprecation shim that preserves the old path.
## Surface 6: Dependency Hygiene & Build Reproducibility

A change that does not touch any user-visible contract can still break existing users at *build* or *install* time, or quietly violate the project's deliberate stance of minimizing third-party dependencies and preferring the Go standard library. These are upgrade regressions for anyone who builds from source or runs CI, not just runtime users. Read the diff for added/removed dependencies and for tooling-config references that the dependency change orphaned.

### Third-Party Dep Where Stdlib Suffices

Applies only where the project has shown a preference for the standard library: no existing use of the dependency being added, and a stdlib equivalent already used elsewhere in the tree. Check that first, because in a repo that already depends on the package this is not a finding at all.

Where it holds, adding a third-party test or sync helper (`testify/assert`, a `WaitGroup` wrapper exposing a `Go` method) enlarges the dependency tree for something the stdlib already covers, and introduces a second idiom for the same job.

```bash
# Is this dependency new to the repo, and is there a stdlib idiom already in use?
grep -rn 'testify' --include='*.go' . | head
grep -n 'testify' go.mod
```

```go
// BAD: pulls in testify just to assert
assert.Equal(t, want, got)

// GOOD: standard testing, no new dependency
if got != want {
    t.Errorf("got %v, want %v", got, want)
}
```

```go
// GOOD: idiomatic stdlib concurrency, no wrapper dependency
var wg sync.WaitGroup
wg.Add(1)
go func() {
    defer wg.Done()
    // work
}()
wg.Wait()
```

**When to flag:** a new `require` in `go.mod` (or a new frontend `dependencies`/`devDependencies` entry) that only does what the standard library already does, especially test assertion libs and sync sugar. Severity Medium: a deliberate convention break, not a runtime regression. Flag High if the dep is large, unmaintained, or duplicates an existing in-repo helper.

**When NOT to flag:** a dependency that provides genuinely non-trivial functionality with no reasonable stdlib equivalent (a codec, a DB driver, a protocol client), or one already established elsewhere in the project.

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# New Go deps added in this change
git diff -- go.mod | grep -E '^\+\s+[^ ]+/[^ ]+ v'

# Third-party assertion / sync helpers creeping in
grep -rn 'testify\|stretchr\|"github.com/.*waitgroup"\|errgroup' --include="*.go"

# New frontend deps
for d in $FE; do git diff -- "$d/package.json"; done | grep -E '^\+\s+"'
```

### Unpinned Dependency from a Moving Branch

Referencing a dependency by a moving ref (`main`, `master`, `latest`, or a floating Docker tag) instead of a commit hash or semver tag makes the build non-reproducible: an upstream push can break the build with no change on this side. This breaks CI and from-source installs for existing users without any visible cause.

```
// BAD: tracks a moving branch, build can break at any time
replace example.com/foo => github.com/owner/foo main

// GOOD: pinned to a tag (or a specific pseudo-version / commit)
require github.com/owner/foo v1.4.2
```

**When to flag:** any dependency, `go.mod replace`, install script `go install ...@latest`, or container base image pinned to `main`/`master`/`latest`/a rolling tag rather than a tag or commit. Severity High when it is a build-time dependency (it makes the build non-reproducible); Medium for a dev-only tool.

**Search patterns:**
```bash
# Moving refs in go.mod / replace directives
grep -rn '=> .*\(main\|master\)$\|@latest\|@main\|@master' go.mod

# Floating base images / tags
git diff | grep -E '^\+.*(FROM .*:latest|@(main|master)|@latest)'
```

### Orphaned Tooling Config After a Dependency Drop

Dropping a dependency from `package.json` (or `go.mod`) without removing every reference to it in tooling config leaves the build, test runner, or dev server trying to resolve a package that no longer exists. The failure shows up in CI or the dev server, not in the diff, so it looks like an unrelated breakage to the next person who builds.

```ts
// BAD: removed "some-lib" from package.json but left it here
// vite.config.ts
optimizeDeps: { include: ['some-lib'] }, // pre-bundler fails to resolve

// GOOD: drop the stale reference in the same change
optimizeDeps: { include: [] },
```

**When to flag:** a dependency removed in this change that still appears in `vite.config.ts`, `vitest.*.config.ts`, `tsconfig.json` paths, build scripts, or any tool allowlist. Severity High (breaks CI/build), even though no runtime contract changed.

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# For each dep removed from package.json, find lingering config references
for d in $FE; do git diff -- "$d/package.json"; done | grep -E '^-\s+"' | sed -E 's/.*"([^"]+)":.*/\1/' \
  | while read -r dep; do
      for d in $FE; do grep -rn "$dep" "$d"/*.config.* "$d"/tsconfig*.json 2>/dev/null; done
    done

# Common pre-bundle/optimize allowlists to audit by hand
grep -rn 'optimizeDeps\|include:\|exclude:\|external:' frontend/ --include="*.config.*"
```

### Orphaned Infra Resources on Upgrade

Removing or changing how a service persists data (for example switching a Docker Compose service from a named volume to a bind mount) without also removing the now-unused top-level `volumes:` declaration leaves a misleading config: it implies a persistence mechanism the service no longer uses, and the orphaned named volume lingers on every existing user's host after they pull the new compose file. The compose file should reflect the actual persistence path so operators are not confused about where their data lives.

```yaml
# BAD: service now uses a bind mount, but the named volume is still declared
services:
  app:
    volumes:
      - ./data:/data   # bind mount is the real persistence
volumes:
  app-data: {}         # orphaned: nothing references it anymore

# GOOD: drop the unused top-level volume so the file matches reality
services:
  app:
    volumes:
      - ./data:/data
```

**When to flag:** a top-level `volumes:` entry (or any named-volume reference) left in a compose/quadlet/k8s manifest after the service switched to a bind mount or a different volume, or any persistence path that changed without a note for existing users about migrating data out of the old location. Severity Low for a purely cosmetic orphan; Medium if existing data sits in the old volume and the change gives users no path to recover it.

**Search patterns:**
```bash
# Top-level named volumes vs what services actually mount
grep -nE '^\s*volumes:' docker-compose*.yml -r
git diff -- 'docker-compose*.yml' | grep -E '^[-+].*(volumes:|:/|- [a-z].*:)'
```

## Surface 7: Backward-Compatibility Testing

Schema-compat surfaces above (config, API, DB) are easy to break in a *later* change once the obvious break is fixed. The durable guard is a test that loads a real legacy artifact and asserts it still works. Removing obsolete fields without such a test means the next refactor can silently reintroduce a parse failure or a dropped value, and nobody notices until an existing user upgrades.

When a change removes or renames config fields, add a backward-compat test that feeds a config containing the old/removed fields through the real loader and asserts: (1) loading succeeds (the parser does not reject unknown keys), and (2) the other, still-valid values survive (the removed field does not poison the rest of the parse).

```go
// GOOD: legacy config with a removed key still loads, valid values preserved
func TestConfigLegacyFieldIgnored(t *testing.T) {
    legacy := []byte("removedOldKey: 5\nthreshold: 0.8\n")
    cfg, err := Load(legacy)
    if err != nil {
        t.Fatalf("legacy config must still load, got: %v", err)
    }
    if cfg.Threshold != 0.8 {
        t.Errorf("valid value dropped: threshold = %v, want 0.8", cfg.Threshold)
    }
}
```

**When to flag:** a diff that removes/renames fields in a settings struct, API request type, or persisted model but adds no test that exercises the old shape through the real parse/load path. Also flag if the loader uses a strict-unmarshal mode (for example `UnmarshalExact` / `KnownFields(true)` / `DisallowUnknownFields`) that would reject a legacy file containing the removed key. Severity High when the loader is strict (older configs will fail to load); Medium otherwise (missing regression guard).

**Search patterns:**
```bash
# Strict unmarshal modes that reject unknown/removed keys
grep -rn 'UnmarshalExact\|KnownFields(true)\|DisallowUnknownFields\|ErrorUnused' --include="*.go" .

# Did the field-removing change add a compat/legacy test?
git diff -- '*_test.go' | grep -iE '^\+.*(legacy|backward|compat|removed|deprecated)'
```

---

