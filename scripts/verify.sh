#!/usr/bin/env bash
# verify.sh - run the project's OWN mechanical checks, with the flags CI uses,
# and make every skip visible.
#
# Three ledger entries are escapes where a mechanical check already existed and
# the gate either did not run it or ran it wrong:
#
#   2026-07-18  golangci-lint run with DEFAULT build tags; CI uses
#               --build-tags=integration,pebble_e2e,noembed,skipfrontend,...
#               and failed on dupl.
#   2026-07-25  a fix wave verified with prettier + svelte-check + vitest but
#               NOT eslint, so type-aware rules never ran and CI failed.
#   coverage    an untested guard shipped at 77.8% patch coverage; nobody had
#               run `go test -cover`.
#
# None of those needed a smarter reviewer. They needed the existing command,
# run once, with the right flags, and its result reported. This is that.
#
# The output contract is deliberately three-valued (PASS / FAIL / SKIP), never
# two. A check that did not run is NOT a check that passed, and the gate's
# report must be able to say which it was. SKIP always carries a reason.
#
# Usage:
#   verify.sh [base]
#     no arg : verify against the working tree / staged changes
#     base   : a ref, so changed-package selection matches the reviewed range
#
# Env:
#   VERIFY_SKIP   comma-separated check ids to skip deliberately (recorded as
#                 SKIP with reason "requested", never silently dropped)
#   VERIFY_FULL   set to 1 to run whole-repo checks instead of changed-only
#
# Exit: 0 when no check FAILED. 1 when any FAILED. A SKIP alone never fails the
# run, but the caller is expected to report the skip list verbatim.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "verify.sh: not a git repo" >&2; exit 2; }
cd "$ROOT" || exit 2

# --print-detected reports what the CI-parity detectors below found and exits,
# without running a single check. It exists so tests/run-tests.sh can assert the
# detectors still detect: a detector that silently stops matching reports "no
# flags found in any CI config", which reads like a project that has none.
MODE=""
if [ "${1:-}" = "--print-detected" ]; then MODE="print"; shift; fi

BASE="${1:-}"
VERIFY_SKIP="${VERIFY_SKIP:-}"
VERIFY_FULL="${VERIFY_FULL:-0}"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# --- result table ----------------------------------------------------------
: >"$tmp/results"   # id<TAB>status<TAB>detail
FAILED=0

record() { # id status detail
  printf '%s\t%s\t%s\n' "$1" "$2" "$3" >>"$tmp/results"
  [ "$2" = "FAIL" ] && FAILED=1
  return 0
}

skipped_by_request() {
  case ",$VERIFY_SKIP," in *",$1,"*) return 0 ;; *) return 1 ;; esac
}

run_check() { # id description command...
  local id="$1"; shift
  local desc="$1"; shift
  if skipped_by_request "$id"; then
    record "$id" "SKIP" "requested via VERIFY_SKIP"
    return 0
  fi
  local log="$tmp/$id.log"
  if "$@" >"$log" 2>&1; then
    record "$id" "PASS" "$desc"
  else
    local tail_out
    tail_out="$(tail -n 4 "$log" | tr '\n' ' ' | cut -c1-220)"
    record "$id" "FAIL" "$desc :: $tail_out"
  fi
}

# ===========================================================================
# CI-parity detectors
# ===========================================================================
# Every one of these answers the same question for a different toolchain: which
# flags does CI actually use, so that running the tool without them cannot be
# reported as parity. Code the compiler never builds is code the linter never
# lints, whether it is hidden behind a Go build tag or a Cargo feature.
#
# The file list lives in ONE function. It used to be spelled inline inside the
# tag detector, and adding a second detector beside it is exactly the shape that
# produced the go-lint versus go-test divergence seen eight times: one
# hazard fixed at one site and left standing at the other. Searching only one
# forge's directory meant a GitLab, Taskfile or Makefile project fell through to
# a flagless run while still reporting CI parity.
ci_config_files() {
  # -L: `find` does not descend a symlinked START POINT, but the `grep -r` this
  # replaced did follow one. A repo whose .github/workflows is a symlink lost
  # every build tag, and go-test then ran with NO tags while recording a plain
  # PASS -- a silent re-opening of the 2026-07-18 escape.
  { [ -d .github/workflows ] && find -L .github/workflows -type f 2>/dev/null
    [ -d .gitlab-ci ] && find -L .gitlab-ci -type f 2>/dev/null
    [ -d .circleci ] && find -L .circleci -type f 2>/dev/null
    for f in .gitlab-ci.yml azure-pipelines.yml Taskfile.yml Taskfile.yaml \
             Makefile makefile justfile; do
      [ -f "$f" ] && printf '%s\n' "$f"
    done
  } 2>/dev/null
}

# grep -hoE across every CI config, as one stream. Empty when there are none.
ci_grep() {
  local pat="$1" f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    grep -hoE "$pat" "$f" 2>/dev/null
  done < <(ci_config_files)
}

# EVERY distinct Go build-tag set CI uses, not the first one grep happened to
# reach. Picking one silently would lint under a different set than the job that
# matters while still reporting CI parity, which is the failure this exists to
# prevent. Accepts both `--build-tags=x` and `--build-tags x`.
detect_build_tags() {
  local out
  out="$( { ci_grep '\-\-?(build-)?tags[= ][A-Za-z0-9_,]+'
            # Quoted forms. `-tags "a,b"` is the common CI spelling and matched
            # NOTHING before, so go-test ran untagged while reporting parity.
            ci_grep "\\-\\-?(build-)?tags[= ]\"[A-Za-z0-9_, ]+\"" \
              | tr -d '"'
            ci_grep "\\-\\-?(build-)?tags[= ]'[A-Za-z0-9_, ]+'" \
              | tr -d "'"
          } | sed -E 's/^--?(build-)?tags[= ]//; s/ +/,/g; s/,+/,/g; s/^,|,$//g' \
            | sort -u | grep . )"
  [ -n "$out" ] && printf '%s\n' "$out"
}

# EVERY distinct Cargo feature selection CI uses. This is the Rust spelling of
# the same hazard: `cargo clippy` with default features does not compile a
# module behind `#[cfg(feature = "pebble")]`, so it does not lint it, and the
# run exits 0.
#
# The value class must NOT contain a space. It did, and the greedy match then
# ran past the feature list and swallowed the rest of the command:
# `cargo clippy --features metrics -- -D warnings` yielded the single argument
# `--features=metrics -- -D warnings`, which cargo rejects with "the package
# does not contain these features: --, -D, warnings". That is a FABRICATED
# rust-lint FAIL on a project whose CI is fine, and verify.sh exits 1 on it, so
# the gate blocked the push over its own parsing. The Go detector one function
# up has always used `[A-Za-z0-9_,]+` for exactly this reason; the space was
# added here and nowhere else.
#
# The optional quote covers `--features "a,b"`, which is equally common and
# previously matched nothing at all, silently downgrading to "no feature flags
# found in any CI config".
detect_cargo_features() {
  local out
  out="$( { ci_grep '\-\-all-features'
            ci_grep '\-\-no-default-features'
            # Quoted forms first, bounded by the CLOSING quote so a
            # space-separated list (valid cargo) is not truncated at the space.
            ci_grep "\\-\\-features[= ]\"[A-Za-z0-9_,/ -]+\"" | tr -d '"'
            ci_grep "\\-\\-features[= ]'[A-Za-z0-9_,/ -]+'" | tr -d "'"
            ci_grep '\-\-features[= ][A-Za-z0-9_,/-]+'
          } | sed -E 's/^--features[= ]/--features=/; s/ +/,/g; s/,+/,/g; s/,$//' \
            | sort -u | grep . )"
  [ -n "$out" ] && printf '%s\n' "$out"
}

# Whether CI turns clippy lints into errors. Running clippy without it reports
# PASS on a warning that fails the pipeline, which is a parity claim the gate
# has no business making.
# Capture, then test. Piping into `grep -q` is wrong under `set -o pipefail`:
# grep -q exits on the first match and closes the pipe, the upstream grep dies
# of SIGPIPE with 141, and pipefail propagates THAT as the pipeline status, so
# the `if` reads a successful detection as a failure. This script already
# carries the same bug and the same fix in the ast-grep language probe below;
# it was reintroduced here within an hour of that comment being read.
#
# `RUSTFLAGS` is NOT on its own a deny signal, and listing it as a bare
# alternative made any workflow mentioning `RUSTFLAGS: -C target-cpu=native`
# report clippy_deny=1. verify.sh then appended `-- -D warnings` to every
# clippy run and reported FAIL for warnings CI tolerates, which is the same
# fabricated-failure shape as the feature-class bug above. Require the deny to
# appear in the value.
detect_clippy_deny() {
  local out
  out="$(ci_grep '\-D[= ]?warnings|--deny[= ]warnings|-Dclippy::')"
  [ -n "$out" ] && echo 1
  return 0
}

if [ "$MODE" = "print" ]; then
  echo "ci_config_files:"
  ci_config_files | sed 's/^/  /'
  echo "build_tags:"
  detect_build_tags | sed 's/^/  /'
  echo "cargo_features:"
  detect_cargo_features | sed 's/^/  /'
  DENY_OUT="$(detect_clippy_deny)"
  echo "clippy_deny: ${DENY_OUT:-0}"
  exit 0
fi

# --- changed-file selection ------------------------------------------------
# Same shared resolver as scope.sh. Reporting `go-test SKIP: no changed Go
# packages` on a committed branch meant the gate's own test verification covered
# NOTHING, which the SKIP-is-not-a-pass rule caught only because a human read it.
# rc-checked, and stderr is shown. Swallowing both turned any discover.py
# failure into an empty range and a check that silently covered less than it
# claimed, which is precisely the hole this resolver exists to close.
if RANGE_OUT="$(python3 "$SCRIPT_DIR/discover.py" --range ${BASE:+--base "$BASE"} 2>&1)"; then
  RANGE="$(printf '%s\n' "$RANGE_OUT" | sed -n 1p)"
  RANGE_WHY="$(printf '%s\n' "$RANGE_OUT" | sed -n 2p)"
  [ "$RANGE" = "NONE" ] && RANGE=""
else
  # Do NOT continue with an empty range pretending nothing changed.
  echo "verify.sh: range resolution FAILED; falling back to staged-else-worktree." >&2
  printf '%s\n' "$RANGE_OUT" | sed 's/^/verify.sh:   /' >&2
  if git diff --cached --quiet 2>/dev/null; then RANGE=""; else RANGE="HEAD"; fi
  RANGE_WHY="fallback after a failed range resolution"
fi
echo "verify.sh: changed-file selection from $RANGE_WHY" >&2
# shellcheck disable=SC2086
git -c core.quotepath=false diff $RANGE --no-renames --name-only >"$tmp/changed" 2>/dev/null
[ -s "$tmp/changed" ] || : >"$tmp/changed"

changed_matching() { grep -E "$1" "$tmp/changed" 2>/dev/null; }

# Go packages touched by the change, as ./... patterns.
# `dirname`, not a sed strip: a root-level file has no slash, so the strip left
# the filename intact and emitted "./main.go", which `go test` reads as a file
# list rather than a package and fails on. dirname yields "." there.
changed_go_pkgs() {
  changed_matching '\.go$' | while IFS= read -r f; do
    [ -n "$f" ] || continue
    d="$(dirname "$f")"
    if [ "$d" = "." ]; then printf '.\n'; else printf './%s\n' "$d"; fi
  done | sort -u
}

# ===========================================================================
# 1. Go lint, with CI's build tags
# ===========================================================================
# The whole point of this check. Running golangci-lint with default tags and
# reporting a pass is what shipped the 2026-07-18 escape: code behind
# `//go:build integration` was never compiled, so it was never linted. The tag
# detector lives with the other CI-parity detectors above.
if [ -f go.mod ]; then
  if command -v golangci-lint >/dev/null 2>&1; then
    TAGSETS="$(detect_build_tags)"
    NSETS="$(printf '%s\n' "$TAGSETS" | grep -c . || true)"
    if [ "${NSETS:-0}" -eq 0 ]; then
      # No tags found in CI config. Say so, rather than implying the default
      # run is equivalent to CI's.
      run_check "go-lint" "golangci-lint (no build tags found in any CI config; CI parity UNVERIFIED)" \
        golangci-lint run
    else
      # One row per tag set. A repo whose jobs use different sets gets each one
      # checked and reported, instead of one arbitrary set standing in for all.
      i=0
      while IFS= read -r TAGS; do
        [ -n "$TAGS" ] || continue
        i=$((i + 1))
        id="go-lint"
        [ "$NSETS" -gt 1 ] && id="go-lint-$i"
        run_check "$id" "golangci-lint --build-tags=$TAGS" \
          golangci-lint run --build-tags="$TAGS"
      done <<<"$TAGSETS"
    fi
  else
    record "go-lint" "SKIP" "golangci-lint not installed"
  fi

  # -------------------------------------------------------------------------
  # 2. Go test with coverage over CHANGED packages
  # -------------------------------------------------------------------------
  if command -v go >/dev/null 2>&1; then
    if skipped_by_request "go-test"; then
      record "go-test" "SKIP" "requested via VERIFY_SKIP"
    else
      if [ "$VERIFY_FULL" = "1" ]; then
        PKGS="./..."
      else
        PKGS="$(changed_go_pkgs | tr '\n' ' ')"
      fi
      if [ -z "${PKGS// /}" ]; then
        record "go-test" "SKIP" "no changed Go packages"
      else
        # One run per distinct tag set, exactly as go-lint does. Testing under
        # the first set while reporting a single "go-test" pass would hide a
        # compile or test failure behind the others, which is the same CI-parity
        # gap the lint check exists to close.
        T_SETS="$(detect_build_tags)"
        T_N="$(printf '%s\n' "$T_SETS" | grep -c . || true)"
        [ "${T_N:-0}" -eq 0 ] && T_SETS="" && T_N=1
        t_i=0
        while IFS= read -r TAGS; do
          t_i=$((t_i + 1))
          id="go-test"
          [ "${T_N:-1}" -gt 1 ] && id="go-test-$t_i"
          TAGARG=()
          [ -n "$TAGS" ] && TAGARG=(-tags "$TAGS")
          if go test "${TAGARG[@]}" -covermode=atomic -coverprofile="$tmp/cov.$t_i.out" \
               $PKGS >"$tmp/$id.log" 2>&1; then
            if [ -s "$tmp/cov.$t_i.out" ]; then
              TOTAL="$(go tool cover -func="$tmp/cov.$t_i.out" 2>/dev/null | awk '/^total:/{print $3}')"
              # mktemp, not a fixed /tmp name: a predictable path lets a local
              # user pre-create a symlink and redirect this write. mktemp
              # creates the file exclusively, so it cannot follow one.
              COVOUT="$(mktemp -t gate-cov.XXXXXXXX 2>/dev/null || true)"
              if [ -n "$COVOUT" ]; then cp "$tmp/cov.$t_i.out" "$COVOUT" 2>/dev/null || COVOUT=""; fi
              record "$id" "PASS" "changed pkgs${TAGS:+ (tags: $TAGS)}, total coverage ${TOTAL:-n/a}${COVOUT:+ (profile at $COVOUT)}"
            else
              record "$id" "PASS" "changed pkgs${TAGS:+ (tags: $TAGS)} (no coverage profile produced)"
            fi
          else
            record "$id" "FAIL" "${TAGS:+tags: $TAGS :: }$(tail -n 4 "$tmp/$id.log" | tr '\n' ' ' | cut -c1-200)"
          fi
        done <<<"$T_SETS"
      fi
    fi
  else
    record "go-test" "SKIP" "go not installed"
  fi

  # -------------------------------------------------------------------------
  # 3. Drift-guard tests (generated artifacts committed to the tree)
  # -------------------------------------------------------------------------
  # Agent 5 items 10 and 13 reason in prose about things this repo already
  # asserts in CI. Running the assertion is cheaper and cannot be talked out of.
  # Discovered by discover.py, so the pattern that decides what a drift guard IS
  # lives in exactly one place. It used to be spelled twice here (an rg branch
  # and a grep branch) with two DIFFERENT regexes, which is the same shape as
  # the go-lint / go-test divergence seen eight times.
  #
  # No `head` cap: a truncated discovery list still gets reported as "the
  # drift-guard check", so a sixth guard could fail and never be run.
  GUARD_PKGS="$(python3 "$SCRIPT_DIR/discover.py" --fact generated_artifacts 2>/dev/null \
                | jq -r '.drift_guards[]?.pkg' 2>/dev/null | sort -u | tr '\n' ' ' || true)"
  GUARD_TESTS="$(python3 "$SCRIPT_DIR/discover.py" --fact generated_artifacts 2>/dev/null \
                 | jq -r '[.drift_guards[]?.test] | join("|")' 2>/dev/null || true)"
  if [ -n "${GUARD_PKGS// /}" ] && [ -n "$GUARD_TESTS" ]; then
    # Run exactly the discovered tests by name. The old `-run 'UpToDate|Drift|Coverage'`
    # was a second, wider pattern than the one that selected the packages, so it
    # could run tests the discovery step never counted.
    run_check "drift-guards" "generated-artifact drift tests in $GUARD_PKGS" \
      go test $GUARD_PKGS -run "^($GUARD_TESTS)$" -count=1
  else
    record "drift-guards" "SKIP" "no drift-guard test found"
  fi
fi

# ===========================================================================
# 3b. Rust: clippy, tests and rustfmt, with CI's feature flags
# ===========================================================================
# Structurally the same as the Go block above, for the same reason. A Cargo
# feature is a compilation gate: `cargo clippy` with default features never
# compiles a module behind `#[cfg(feature = "pebble")]`, so it never lints or
# type-checks it, and the run exits 0. Reporting that as a pass is the 2026-07-18
# build-tags escape in Rust clothing.
#
# Roots are DISCOVERED (discover.py `cargo_roots`), never guessed, so a crate
# under `rust/`, `native/` or a workspace member directory is found the same way
# a package.json under any path is.
# rc-checked, and stderr kept. Swallowing both turned every failure mode --
# discovery crashed, jq missing, a stale GATE_DISCOVER_JSON with no cargo_roots
# key -- into the same empty string, which the gate below read as "this repo has
# no Rust" and emitted NO ROW AT ALL. Not FAIL, not SKIP: absent. That breaks
# this file's own three-valued contract at line 19, and the frontend block below
# is the correct sibling to copy.
CARGO_WHY=""
if CARGO_JSON="$(python3 "$SCRIPT_DIR/discover.py" --fact cargo_roots 2>"$tmp/cargo.err")"; then
  :
else
  CARGO_JSON=""
  CARGO_WHY="cargo_roots discovery FAILED: $(tr '\n' ' ' <"$tmp/cargo.err" | cut -c1-160)"
fi
if [ -z "$CARGO_WHY" ] && ! command -v jq >/dev/null 2>&1; then
  CARGO_WHY="jq is not installed, so cargo_roots could not be read"
fi
CARGO_DIRS="$(printf '%s\n' "$CARGO_JSON" | jq -r '.dir' 2>/dev/null | grep . || true)"

# dir<TAB>package for every root that names a package. A virtual workspace
# manifest has no package, so it cannot be a `-p` target and is excluded here
# rather than turning into an empty `-p ` argument.
CARGO_PKGS_TSV="$(printf '%s\n' "$CARGO_JSON" \
                  | jq -r 'select(.package != null) | [.dir, .package] | @tsv' 2>/dev/null || true)"

# A root is top-level when no OTHER root is a proper ancestor of it. Running
# clippy once per Cargo.toml would run the workspace check once per member and
# report N identical rows; running it only at "." would miss a project whose
# crates live under `rust/`.
cargo_top_dirs() {
  local all d e is_top
  all="$(printf '%s\n' "$CARGO_DIRS" | grep . | sort -u)"
  [ -n "$all" ] || return 0
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    is_top=1
    while IFS= read -r e; do
      [ -n "$e" ] || continue
      [ "$e" = "$d" ] && continue
      if [ "$e" = "." ]; then is_top=0; break; fi
      case "$d" in "$e"/*) is_top=0; break ;; esac
    done <<<"$all"
    [ "$is_top" = 1 ] && printf '%s\n' "$d"
  done <<<"$all"
}

# The package owning each changed .rs file: the DEEPEST cargo root that is a
# prefix of it and names a package. Deepest, not first: in a workspace the root
# manifest is a prefix of every member, so taking the first match would send
# every change to one package and `-p` would name the wrong crate.
# The top-level cargo roots the changed .rs files live under, deepest first.
# rust-lint and rust-fmt iterate every root; rust-test selects packages with -p
# instead, so it needs the root that owns them.
changed_cargo_roots() {
  [ -n "${CARGO_TOP:-}" ] || return 0
  changed_matching '\.rs$' | while IFS= read -r f; do
    [ -n "$f" ] || continue
    while IFS= read -r d; do
      [ -n "$d" ] || continue
      if [ "$d" = "." ]; then printf '.\n'; continue; fi
      case "$f" in "$d"/*) printf '%s\n' "$d" ;; esac
    done <<<"$CARGO_TOP"
  done | sort -u | awk '{ print length($0), $0 }' | sort -rn | cut -d" " -f2-
}

changed_cargo_pkgs() {
  [ -n "$CARGO_PKGS_TSV" ] || return 0
  changed_matching '\.rs$' | while IFS= read -r f; do
    [ -n "$f" ] || continue
    local best="" bestlen=-1 d pkg pfx
    while IFS=$'\t' read -r d pkg; do
      [ -n "$pkg" ] || continue
      if [ "$d" = "." ]; then pfx=""; else pfx="$d/"; fi
      case "$f" in
        "$pfx"*)
          if [ "${#pfx}" -gt "$bestlen" ]; then bestlen="${#pfx}"; best="$pkg"; fi
          ;;
      esac
    done <<<"$CARGO_PKGS_TSV"
    [ -n "$best" ] && printf '%s\n' "$best"
  done | sort -u
}

if [ -z "${CARGO_DIRS// /}" ]; then
  # No Rust here, OR discovery could not tell us. Those are different answers
  # and both get a row: a check that did not run is not a check that passed.
  if [ -z "$CARGO_WHY" ]; then
    CARGO_WHY="$(python3 "$SCRIPT_DIR/discover.py" 2>/dev/null \
                 | jq -r '.cargo_roots.why // "discovery produced no reason"' 2>/dev/null \
                 || echo 'no tracked Cargo.toml found')"
  fi
  record "rust-lint" "SKIP" "$CARGO_WHY"
  record "rust-test" "SKIP" "$CARGO_WHY"
  record "rust-fmt"  "SKIP" "$CARGO_WHY"
else
  CARGO_TOP="$(cargo_top_dirs)"
  if ! command -v cargo >/dev/null 2>&1; then
    record "rust-lint" "SKIP" "cargo not installed"
    record "rust-test" "SKIP" "cargo not installed"
    record "rust-fmt"  "SKIP" "cargo not installed"
  else
    FEATSETS="$(detect_cargo_features)"
    NFEAT="$(printf '%s\n' "$FEATSETS" | grep -c . || true)"
    DENY="$(detect_clippy_deny)"
    # -- 3b.1 clippy, once per feature selection CI uses ---------------------
    if ! cargo clippy --version >/dev/null 2>&1; then
      record "rust-lint" "SKIP" "clippy not installed (rustup component add clippy)"
    else
      c_i=0
      while IFS= read -r ROOT_DIR; do
        [ -n "$ROOT_DIR" ] || continue
        MANIFEST="$ROOT_DIR/Cargo.toml"
        [ "$ROOT_DIR" = "." ] && MANIFEST="Cargo.toml"
        if [ "${NFEAT:-0}" -eq 0 ]; then
          # Say the parity is unverified rather than implying a default run is
          # equivalent to CI's, exactly as go-lint does with no build tags.
          c_i=$((c_i + 1))
          id="rust-lint"; [ "$c_i" -gt 1 ] && id="rust-lint-$c_i"
          if [ -n "$DENY" ]; then
            run_check "$id" "cargo clippy --all-targets -- -D warnings (in $ROOT_DIR; no feature flags found in any CI config, CI parity UNVERIFIED)" \
              cargo clippy --manifest-path "$MANIFEST" --workspace --all-targets -- -D warnings
          else
            run_check "$id" "cargo clippy --all-targets (in $ROOT_DIR; no feature flags found in any CI config, CI parity UNVERIFIED)" \
              cargo clippy --manifest-path "$MANIFEST" --workspace --all-targets
          fi
        else
          while IFS= read -r FEAT; do
            [ -n "$FEAT" ] || continue
            c_i=$((c_i + 1))
            id="rust-lint"; [ "$c_i" -gt 1 ] && id="rust-lint-$c_i"
            # Say where $FEAT came from. It is SCRAPED out of CI config, never
            # read from the manifest, so a feature CI names that the manifest
            # does not declare reaches cargo verbatim and comes back as
            # "the package does not contain this feature: X". That is a true
            # cargo error about a flag this script invented, and with the
            # provenance missing from the row it reads as a defect in the code
            # under review. Naming the source puts the reader one step from the
            # real answer, which is that CI and the manifest disagree.
            if [ -n "$DENY" ]; then
              run_check "$id" "cargo clippy $FEAT -- -D warnings (in $ROOT_DIR; $FEAT scraped from CI config)" \
                cargo clippy --manifest-path "$MANIFEST" --workspace --all-targets "$FEAT" -- -D warnings
            else
              run_check "$id" "cargo clippy $FEAT (in $ROOT_DIR; $FEAT scraped from CI config)" \
                cargo clippy --manifest-path "$MANIFEST" --workspace --all-targets "$FEAT"
            fi
          done <<<"$FEATSETS"
        fi
      done <<<"$CARGO_TOP"
    fi

    # -- 3b.2 tests over changed crates, once per feature selection ----------
    if skipped_by_request "rust-test"; then
      record "rust-test" "SKIP" "requested via VERIFY_SKIP"
    else
      # One run per OWNING root, mirroring rust-lint and rust-fmt. Anchoring on
      # a single root and handing it every changed package fails with "package
      # ID specification did not match any packages" as soon as two disjoint
      # roots both change -- the same one-site-only shape twice over.
      T_ROOTS="$(changed_cargo_roots)"
      [ -n "${T_ROOTS// /}" ] || T_ROOTS="$(printf '%s\n' "$CARGO_TOP" | head -1)"
      [ "$VERIFY_FULL" = "1" ] && T_ROOTS="$CARGO_TOP"
      if [ -z "${T_ROOTS// /}" ]; then
        record "rust-test" "SKIP" "no changed Rust crates"
      else
        # cargo-llvm-cov gives the coverage number `go test -cover` gives on the
        # Go side. Absent, tests still run: a missing coverage tool must not turn
        # into a missing test run.
        COV=""
        cargo llvm-cov --version >/dev/null 2>&1 && COV=1
        T_SETS="$FEATSETS"
        T_N="$NFEAT"
        [ "${T_N:-0}" -eq 0 ] && T_SETS="" && T_N=1
        t_i=0
        while IFS= read -r T_ROOT; do
        [ -n "$T_ROOT" ] || continue
        T_MANIFEST="$T_ROOT/Cargo.toml"
        [ "$T_ROOT" = "." ] && T_MANIFEST="Cargo.toml"
        # Only the packages this root owns.
        PKGARGS=()
        if [ "$VERIFY_FULL" = "1" ]; then
          PKGARGS=(--workspace)
        else
          while IFS= read -r p; do
            [ -n "$p" ] || continue
            if [ "$T_ROOT" = "." ]; then PFX=""; else PFX="$T_ROOT/"; fi
            while IFS=$'\t' read -r d pkg; do
              [ "$pkg" = "$p" ] || continue
              case "$d" in "$PFX"*|"$T_ROOT") PKGARGS+=(-p "$p") ;; esac
            done <<<"$CARGO_PKGS_TSV"
          done < <(changed_cargo_pkgs)
        fi
        [ "${#PKGARGS[@]}" -eq 0 ] && continue
        while IFS= read -r FEAT; do
          t_i=$((t_i + 1))
          id="rust-test"; [ "$t_i" -gt 1 ] && id="rust-test-$t_i"
          FEATARG=()
          [ -n "$FEAT" ] && FEATARG=("$FEAT")
          if [ -n "$COV" ]; then
            if cargo llvm-cov --manifest-path "$T_MANIFEST" --summary-only \
                 "${FEATARG[@]}" "${PKGARGS[@]}" >"$tmp/$id.log" 2>&1; then
              TOTAL="$(grep -E '^TOTAL' "$tmp/$id.log" | tail -1 | tr -s ' ' | cut -c1-120)"
              record "$id" "PASS" "changed crates${FEAT:+ ($FEAT)}${TOTAL:+, coverage: $TOTAL}"
            else
              record "$id" "FAIL" "${FEAT:+$FEAT :: }$(tail -n 4 "$tmp/$id.log" | tr '\n' ' ' | cut -c1-200)"
            fi
          else
            if cargo test --manifest-path "$T_MANIFEST" --no-fail-fast \
                 "${FEATARG[@]}" "${PKGARGS[@]}" >"$tmp/$id.log" 2>&1; then
              record "$id" "PASS" "changed crates${FEAT:+ ($FEAT)} (no coverage: cargo-llvm-cov not installed)"
            else
              record "$id" "FAIL" "${FEAT:+$FEAT :: }$(tail -n 4 "$tmp/$id.log" | tr '\n' ' ' | cut -c1-200)"
            fi
          fi
        done <<<"$T_SETS"
        done <<<"$T_ROOTS"
        [ "$t_i" -eq 0 ] && record "rust-test" "SKIP" "no changed Rust crates"
      fi
    fi

    # -- 3b.3 rustfmt --------------------------------------------------------
    # Feature-independent: formatting is a property of the source text, so one
    # run per top-level root is the whole check.
    if ! cargo fmt --version >/dev/null 2>&1; then
      record "rust-fmt" "SKIP" "rustfmt not installed (rustup component add rustfmt)"
    else
      f_i=0
      while IFS= read -r ROOT_DIR; do
        [ -n "$ROOT_DIR" ] || continue
        MANIFEST="$ROOT_DIR/Cargo.toml"
        [ "$ROOT_DIR" = "." ] && MANIFEST="Cargo.toml"
        f_i=$((f_i + 1))
        id="rust-fmt"; [ "$f_i" -gt 1 ] && id="rust-fmt-$f_i"
        run_check "$id" "cargo fmt --check (in $ROOT_DIR)" \
          cargo fmt --manifest-path "$MANIFEST" --all --check
      done <<<"$CARGO_TOP"
    fi
  fi
fi

# ===========================================================================
# 4. Frontend: the project's OWN aggregate command
# ===========================================================================
# Deliberately the aggregate script, not a hand-picked subset. The 2026-07-25
# escape was a fix wave that ran prettier + svelte-check + vitest by hand and
# skipped eslint, which is the only one running the type-aware rules.
#
# Roots are DISCOVERED, not guessed. This loop used to walk a fixed list
# (`frontend web ui client app packages/* .`), which is a statement about one
# repository dressed up as a search: a project whose frontend lives anywhere
# else got "no package.json found", and that SKIP reads exactly like a repo
# with no frontend at all.
# rc-checked, like the cargo block above. Swallowing the exit code and jq's
# absence made every failure mode report "no package.json found", which this
# block's own comment says "reads exactly like a repo with no frontend at all".
# The row was always emitted, so the three-valued contract held; only the reason
# lied, which is the same defect one level in.
FE_WHY=""
if FE_JSON="$(python3 "$SCRIPT_DIR/discover.py" --fact frontend_roots 2>"$tmp/fe.err")"; then
  :
else
  FE_JSON=""
  FE_WHY="frontend_roots discovery FAILED: $(tr '\n' ' ' <"$tmp/fe.err" | cut -c1-160)"
fi
if [ -z "$FE_WHY" ] && ! command -v jq >/dev/null 2>&1; then
  FE_WHY="jq is not installed, so frontend_roots could not be read"
fi
FE_DIRS="$(printf '%s\n' "$FE_JSON" | jq -r '.dir' 2>/dev/null | tr '\n' ' ' || true)"

if [ -z "${FE_DIRS// /}" ]; then
  if [ -z "$FE_WHY" ]; then
    FE_WHY="$(python3 "$SCRIPT_DIR/discover.py" 2>/dev/null \
              | jq -r '.frontend_roots.why // "discovery produced no reason"' 2>/dev/null \
              || echo 'no package.json found')"
  fi
  record "frontend-check" "SKIP" "$FE_WHY"
elif ! command -v npm >/dev/null 2>&1; then
  record "frontend-check" "SKIP" "npm not installed"
else
  fe_i=0
  fe_any=0
  for FE_DIR in $FE_DIRS; do
    # Only the roots this changeset actually touches. A root with no changes is
    # not silently dropped: it simply is not this changeset's concern, and the
    # dot-root case covers a repo whose package.json sits at the top.
    if [ "$VERIFY_FULL" != "1" ] && [ "$FE_DIR" != "." ] \
       && ! changed_matching "^$FE_DIR/" >/dev/null 2>&1; then
      continue
    fi
    fe_i=$((fe_i + 1))
    id="frontend-check"
    [ "$fe_i" -gt 1 ] && id="frontend-check-$fe_i"
    # The aggregate script the project itself defines, read from its manifest by
    # discover.py rather than probed against a fixed name list here. Falling
    # back to a hand-picked subset of tools is exactly the failure this check
    # exists to stop, so a root with no aggregate is a SKIP with its reason,
    # never a partial run reported as a pass.
    AGG="$(python3 "$SCRIPT_DIR/discover.py" --fact frontend_roots 2>/dev/null \
           | jq -r --arg d "$FE_DIR" 'select(.dir == $d) | .aggregate // empty' 2>/dev/null | head -1)"
    if [ -n "$AGG" ]; then
      run_check "$id" "npm run $AGG (in $FE_DIR)" npm --prefix "$FE_DIR" run "$AGG"
    else
      record "$id" "SKIP" "no aggregate script in $FE_DIR/package.json"
    fi
    fe_any=1
  done
  [ "$fe_any" -eq 0 ] && \
    record "frontend-check" "SKIP" "no changes under any package.json root ($FE_DIRS )"
fi

# ===========================================================================
# 5. ast-grep rule files actually LOAD (positive control)
# ===========================================================================
# Found while auditing a project: frontend/rules/*.yml declare 63 rules and
# `npm run ast:all` executes ZERO of them. The files are shaped as PROJECT
# CONFIGS (`ruleDirs: []` plus an inline `rules:` list) and are passed with
# --config, so ast-grep loads the config, finds ruleDirs empty, loads no rules,
# scans nothing, and exits 0. A rule matching 187 times in that repo reports 0
# through that invocation path.
#
# This is the gate's own doctrine applied to a linter: a check with no artifact
# silently does not run. So do not trust the rule files. Build a control rule
# that MUST match, push it through the project's own invocation form, and fail
# if it does not fire.
astgrep_bin() {
  command -v ast-grep >/dev/null 2>&1 && { echo ast-grep; return; }
  command -v sg >/dev/null 2>&1 && { echo sg; return; }
  echo ""
}

check_astgrep() {
  local sg_bin; sg_bin="$(astgrep_bin)"
  if [ -z "$sg_bin" ]; then
    record "astgrep-rules-fire" "SKIP" "ast-grep not installed"
    return
  fi
  # Every rule file, not a sample. A cap here would let a broken file past the
  # limit make the check PASS, which is the same silent-underreport this check
  # exists to catch.
  #
  # Both shapes count: a list of rules (`- id:`, used with a ruleDirs config)
  # and a single-rule file (top-level `id:` plus `rule:`, used with --rule).
  # Matching only the list shape made a correctly-wired project report SKIP,
  # so the check never validated the setup it is supposed to bless.
  local files
  files="$( { grep -rl --include='*.yml' --include='*.yaml' -E '^\s*-\s*id:' . 2>/dev/null
              grep -rl --include='*.yml' --include='*.yaml' -E '^id:' . 2>/dev/null \
                | xargs -I{} sh -c 'grep -qE "^rule:" "{}" && echo "{}"' 2>/dev/null
            } | grep -v node_modules | sort -u)"
  if [ -z "$files" ]; then
    record "astgrep-rules-fire" "SKIP" "no ast-grep rule files found"
    return
  fi

  local total_rules=0 broken_files="" unsupported=""
  local f n
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    # `grep -c` PRINTS 0 and EXITS 1 when there is no match, so `|| echo 0`
    # appends a second line and the count becomes "0\n0", which then blows up
    # the arithmetic. Take the first line and default it instead.
    n="$(grep -cE '^\s*-\s*id:' "$f" 2>/dev/null | head -1)"
    [ -n "$n" ] || n=0
    # A single-rule file (top-level `id:` plus `rule:`) declares exactly one.
    if [ "$n" -eq 0 ] && grep -qE '^id:' "$f" 2>/dev/null; then n=1; fi
    total_rules=$((total_rules + n))
    # Static detection of the exact misuse: project-config shape (ruleDirs)
    # carrying inline rules. Those rules can never load through --config.
    if grep -qE '^\s*ruleDirs:' "$f" && grep -qE '^\s*rules:' "$f"; then
      broken_files="$broken_files $f($n)"
    fi
    # Rules naming a language this binary does not support are dead weight even
    # when the file is wired correctly.
    local langs l
    langs="$(grep -oE '^\s*language:\s*[A-Za-z]+' "$f" | awk '{print $2}' | sort -u)"
    # Probe by STDERR, not by exit status. A supported language with no match
    # exits 1 and says nothing; an unsupported one exits 2 with
    # "X is not supported!". Testing the exit status alone marked every
    # supported language as unsupported, and it went unnoticed because the
    # broken-shape branch returns before this check ever runs.
    # Capture, then match. Testing `... | grep -q` directly is wrong under
    # `set -o pipefail`: ast-grep exits 2 for an unsupported language, pipefail
    # propagates that 2 as the pipeline status, and the `if` reads it as false.
    # The probe then silently never fired and every unsupported language
    # reported as fine, which is this script's own failure mode turned on itself.
    local probe
    for l in $langs; do
      probe="$($sg_bin run -l "$l" -p 'x' /dev/null 2>&1 >/dev/null || true)"
      case "$probe" in
        *"not supported"*)
          case " $unsupported " in *" $l "*) : ;; *) unsupported="$unsupported $l" ;; esac
          ;;
      esac
    done
  done <<<"$files"

  local nfiles; nfiles="$(printf '%s\n' "$files" | grep -c .)"
  local detail="$total_rules rule(s) across $nfiles file(s)"

  # --- the positive control -------------------------------------------------
  # Static shape detection alone would be a claim about ast-grep's behaviour
  # rather than a measurement of it. So build a rule that MUST match, in the
  # SAME file shape the project uses, run it through the SAME flag, and require
  # it to fire. If a control that cannot miss reports zero, the invocation path
  # loads nothing and every real rule is dead too.
  local ctl; ctl="$(mktemp -d)"
  printf 'console.log("probe");\n' >"$ctl/probe.ts"
  local shape_flag="--rule"
  local ctl_rule="$ctl/rule.yml"
  if [ -n "$broken_files" ]; then
    # Reproduce the project's own shape: project-config wrapper + inline rules.
    shape_flag="--config"
    cat >"$ctl_rule" <<'YML'
ruleDirs: []
rules:
  - id: gate-positive-control
    message: control
    severity: error
    language: typescript
    rule:
      pattern: 'console.$M($$$)'
YML
  else
    cat >"$ctl_rule" <<'YML'
id: gate-positive-control
message: control
severity: error
language: typescript
rule:
  pattern: 'console.$M($$$)'
YML
  fi
  local hits
  hits="$($sg_bin scan "$shape_flag" "$ctl_rule" "$ctl" --json=compact 2>/dev/null \
          | tr -d '[:space:]' | grep -c '"file"' || true)"
  rm -rf "$ctl"

  if [ -n "$broken_files" ]; then
    record "astgrep-rules-fire" "FAIL" \
      "$detail; rule files shaped as PROJECT CONFIG (ruleDirs + inline rules) load ZERO rules when passed with --config:$broken_files. Positive control through that same shape matched $hits time(s) against a file containing a guaranteed match. Split them into a ruleDirs directory, or pass single-rule files with --rule."
    return
  fi
  if [ "${hits:-0}" -eq 0 ]; then
    record "astgrep-rules-fire" "FAIL" \
      "$detail; POSITIVE CONTROL FAILED: a rule that cannot miss matched 0 times through $shape_flag. The invocation path loads no rules, so every rule above is dead regardless of its content."
    return
  fi
  if [ -n "$unsupported" ]; then
    record "astgrep-rules-fire" "FAIL" \
      "$detail; rules declare language(s)$unsupported which this ast-grep ($($sg_bin --version 2>/dev/null | tail -1)) does not support, so they never run"
    return
  fi
  record "astgrep-rules-fire" "PASS" "$detail, all loadable (positive control fired)"
}
check_astgrep

# ===========================================================================
# Report
# ===========================================================================
echo "=============================================================================="
echo "VERIFY: the project's own mechanical checks"
echo "=============================================================================="
echo
printf '%-22s %-6s %s\n' "CHECK" "STATUS" "DETAIL"
printf '%-22s %-6s %s\n' "----------------------" "------" "----------------------------------------"
while IFS=$'\t' read -r id status detail; do
  printf '%-22s %-6s %s\n' "$id" "$status" "$detail"
done <"$tmp/results"
echo

NSKIP="$(awk -F'\t' '$2=="SKIP"' "$tmp/results" | wc -l | tr -d ' ')"
NFAIL="$(awk -F'\t' '$2=="FAIL"' "$tmp/results" | wc -l | tr -d ' ')"
NPASS="$(awk -F'\t' '$2=="PASS"' "$tmp/results" | wc -l | tr -d ' ')"

echo "$NPASS passed, $NFAIL failed, $NSKIP skipped."
if [ "$NSKIP" -gt 0 ]; then
  echo
  echo "A SKIP is NOT a pass. Report every skipped check and its reason in the"
  echo "Phase 3 summary; do not describe the changeset as mechanically green"
  echo "while a check that covers it did not run."
fi
if [ "$NFAIL" -gt 0 ]; then
  echo
  echo "Full logs for failed checks:"
  awk -F'\t' '$2=="FAIL"{print "  " $1}' "$tmp/results"
  awk -F'\t' '$2=="FAIL"{print $1}' "$tmp/results" | while read -r id; do
    [ -f "$tmp/$id.log" ] && { echo; echo "--- $id ---"; tail -n 30 "$tmp/$id.log"; }
  done
fi

exit "$FAILED"
