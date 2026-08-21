#!/usr/bin/env bash
# scope.sh - deterministic scope manifest for the gate skill.
#
# Emits a JSON manifest describing the current changeset: every changed file with
# churn and area classification, routing lists by area (plus routing.perf, the
# perf-sensitivity list for Agent 9), a small/large size class,
# and review bundles (each <= caps) for fan-out. This is the "must not go wrong"
# part of gate: which files exist and how they are grouped is computed by code,
# not by the model, so no file is silently skipped.
#
# Usage:
#   scope.sh [base]
#     no arg : staged changes if any (git diff HEAD), else working tree (git diff)
#     base   : diff against a ref/sha/branch (e.g. origin/main, HEAD~1)
#
# Output: pretty JSON manifest on stdout. Requires git, awk, jq.
set -euo pipefail

# --- tunables --------------------------------------------------------------
MAX_SMALL_FILES=12      # at or below this file count ...
MAX_SMALL_LINES=600     # ... and this changed-line count => "small"
BUNDLE_FILES=8          # max files per review bundle (base)
BUNDLE_LINES=500        # max changed lines per review bundle (base)
MAX_BUNDLES=6           # soft cap: caps grow proportionally if exceeded
# ---------------------------------------------------------------------------

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v jq >/dev/null 2>&1; then echo "scope.sh: jq is required" >&2; exit 2; fi
# Checked up front and loudly. Area classification reads file CONTENT, which
# needs python3, and a silent degradation to path guessing is precisely the
# failure this script was rewritten to remove.
if ! command -v python3 >/dev/null 2>&1; then echo "scope.sh: python3 is required" >&2; exit 2; fi
if ! git rev-parse --git-dir >/dev/null 2>&1; then echo "scope.sh: not a git repo" >&2; exit 2; fi

# Resolve the diff range, mirroring gate Phase 1 semantics.
# Resolved by discover.py so every script agrees, and PRINTED so the choice is
# auditable. A clean tree means "this branch's commits since its base", which is
# how a pre-push gate is actually run; the old local logic returned an empty
# range there and produced a manifest of nothing.
RANGE_OUT="$(python3 "$SCRIPT_DIR/discover.py" --range ${1:+--base "$1"} 2>/dev/null)"
RANGE="$(printf '%s\n' "$RANGE_OUT" | sed -n 1p)"
RANGE_WHY="$(printf '%s\n' "$RANGE_OUT" | sed -n 2p)"
RANGE_FROM="$(printf '%s\n' "$RANGE_OUT" | sed -n 3p)"
if [ "$RANGE" = "NONE" ]; then
  echo "scope.sh: $RANGE_WHY" >&2
  exit 3
fi
echo "scope.sh: reviewing $RANGE_WHY" >&2

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
ns="$tmp/ns"; num="$tmp/num"; rev="$tmp/rev"; revs="$tmp/revs"; meta="$tmp/meta"

# --no-renames: a rename becomes delete+add, so the new file is reviewed in full
# and we never have to parse git's rename path syntax.
git -c core.quotepath=false diff $RANGE --no-renames --name-status >"$ns" || true
git -c core.quotepath=false diff $RANGE --no-renames --numstat     >"$num" || true

META_PROG='
function jesc(s){ gsub(/\\/,"\\\\",s); gsub(/"/,"\\\"",s); gsub(/\t/,"\\t",s); return s }
function classify(p){ return (p in AREA) ? AREA[p] : "other" }
# is_test means the file is WHOLLY a test. has_tests means it CONTAINS test
# code. Go, TS and Python put unit tests in their own file, so the two coincide
# and a path is enough to tell. Rust does not: the dominant idiom is a
# `#[cfg(test)] mod tests` at the bottom of the source file it tests, so a
# path-only rule counted zero tests for a Rust changeset that added many, and
# `totals.tests > 0` is what dispatches Agent 7 at all.
#
# They stay separate fields rather than merging, because is_test also excludes a
# file from perf routing. Collapsing them would drop every hot Rust file that
# happens to carry a test module out of the performance pass.
function istest(p){
  if(p ~ /_test\.go$/) return 1;
  if(p ~ /\.(test|spec)\.(js|jsx|ts|tsx|mjs|cjs)$/) return 1;
  if(p ~ /\.e2e\.(ts|js|tsx|jsx)$/) return 1;
  if(p ~ /(^|\/)(__tests__|__mocks__|e2e)\//) return 1;
  if(p ~ /(^|\/)tests?\//) return 1;
  if(p ~ /_test\.py$/ || p ~ /(^|\/)test_[^\/]*\.py$/) return 1;
  if(p ~ /_spec\.rb$/) return 1;
  if(p ~ /_test\.(sh|bash)$/ || p ~ /(^|\/)test_[^\/]*\.sh$/ || p ~ /\.bats$/) return 1;
  return 0;
}
function reviewable(p,kind,add){
  if(kind=="D") return 0;
  if(add=="-") return 0;
  if(p ~ /(^|\/)(vendor|node_modules|\.git)\//) return 0;
  # Build output at the REPO ROOT, and ONLY in a repo whose build system puts it
  # there. `target/` means build output to cargo and maven; to everyone else it
  # is an ordinary directory (deployment targets, a `target` package), and an
  # unconditional rule silently dropped real Go and TS files from review. TGT is
  # set by the caller from a root Cargo.toml / pom.xml, so the exclusion is a
  # discovered fact rather than a guess about a directory name.
  if(TGT == 1 && p ~ /^target\//) return 0;
  if(p ~ /\/generated\//) return 0;
  if(p ~ /(\.pb\.go|_gen\.go|\.gen\.go|_templ\.go)$/) return 0;
  if(p ~ /\.min\.(js|css)$/) return 0;
  if(p ~ /(^|\/)(go\.sum|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|Cargo\.lock|poetry\.lock)$/) return 0;
  return 1;
}
FILENAME==AREAF { if(NF>=2){ AREA[$1]=$2 } next }
FILENAME==HTF   { if(NF>=1 && $1!=""){ HAS[$1]=1 } next }
FILENAME==NSF   { if(NF>=2){ k[$2]=$1 } next }
{
  add=$1; del=$2; path=$3;
  if(path=="") next;
  F++;
  addn=(add=="-")?0:add+0; deln=(del=="-")?0:del+0;
  A+=addn; D+=deln;
  kind=(path in k)?k[path]:"M";
  area=classify(path);
  t=istest(path);
  ht=(path in HAS)?1:0;
  rev=reviewable(path,kind,add);
  if(rev){
    R++; RA+=addn; RD+=deln; if(t||ht) T++;
    routing[area]=routing[area] (routing[area]==""?"":",") "\"" jesc(path) "\"";
    dir=path; sub(/\/[^\/]*$/,"",dir); if(dir==path) dir=".";
    base=path; sub(/.*\//,"",base); stem=base; sub(/\.[^.]*$/,"",stem);
    print area "\t" dir "\t" stem "\t" (addn+deln) "\t" path > TSV;
  }
  fobj="{\"path\":\"" jesc(path) "\",\"area\":\"" area "\",\"kind\":\"" kind "\",\"added\":" addn ",\"deleted\":" deln ",\"reviewable\":" (rev?"true":"false") ",\"is_test\":" (t?"true":"false") ",\"has_tests\":" ((t||ht)?"true":"false") "}";
  files=files (files==""?"":",") fobj;
}
END{
  n=split("go rust frontend i18n config db api other", areas, " ");
  rj="";
  for(i=1;i<=n;i++){ a=areas[i]; arr=(a in routing)?routing[a]:""; rj=rj (rj==""?"":",") "\"" a "\":[" arr "]"; }
  printf "{\"totals\":{\"files\":%d,\"added\":%d,\"deleted\":%d,\"reviewable\":%d,\"reviewable_lines\":%d,\"tests\":%d},\"files\":[%s],\"routing\":{%s}}\n", F+0,A+0,D+0,R+0,RA+RD+0,T+0, files, rj;
}'

# Area classification, by file CONTENT, before the manifest pass. Every changed
# path gets exactly one row; classify_areas.py is written so that even an
# unreadable file yields a row rather than vanishing, because a path missing
# from this table would be classified "other" and silently mis-bundled.
areas="$tmp/areas"
ROOT_ABS="$(git rev-parse --show-toplevel)"
awk -F'\t' 'NF>=2 { print $2 }' "$ns" | sort -u \
  | python3 "$SCRIPT_DIR/classify_areas.py" --root "$ROOT_ABS" >"$areas" || {
      echo "scope.sh: area classification failed" >&2; exit 2; }

# Files that CONTAIN test code without being a test file. Rust only, because
# Rust is the language whose unit tests live inside the file under test; every
# other language the gate handles gives a test its own path, which istest()
# already reads. Content, not path, because there is no path to read.
hastests="$tmp/hastests"
: >"$hastests"
awk -F'\t' 'NF>=2 && $2 ~ /\.rs$/ { print $2 }' "$ns" | while IFS= read -r f; do
  [ -n "$f" ] || continue
  [ -f "$ROOT_ABS/$f" ] || continue
  if grep -qE '^[[:space:]]*#\[(cfg\(test\)|test\]|tokio::test|rstest|test_case)' \
       "$ROOT_ABS/$f" 2>/dev/null; then
    printf '%s\n' "$f"
  fi
done >>"$hastests"

# Does THIS repo's build system own `target/`? Cargo and maven do; nothing else
# does, so nothing else gets the exclusion.
TGT=0
if [ -f "$ROOT_ABS/Cargo.toml" ] || [ -f "$ROOT_ABS/pom.xml" ]; then TGT=1; fi

awk -F'\t' -v TSV="$rev" -v AREAF="$areas" -v HTF="$hastests" -v NSF="$ns" -v TGT="$TGT" \
    "$META_PROG" "$areas" "$hastests" "$ns" "$num" >"$meta"
[ -f "$rev" ] || : >"$rev"
LC_ALL=C sort -t"$(printf '\t')" -k1,1 -k2,2 -k3,3 -k5,5 "$rev" >"$revs" 2>/dev/null || : >"$revs"

# Restricted to REVIEWABLE files. Measuring churn over the whole diff let a
# lockfile or a vendored blob flip size_class to `large`, which contradicts both
# the manifest contract and SKILL.md's claim that they cannot inflate sizing.
# `$rev` column 5 is the reviewable path list the META pass already produced, so
# "reviewable" keeps exactly one definition.
cut -f5 "$rev" | LC_ALL=C sort -u >"$tmp/revpaths"
# Parsed in python3, not awk: `awk -v RS='\0'` does NOT work (BSD awk cannot use
# NUL as a record separator, and silently reads the whole stream as one record),
# which collapsed this to 0 for every repo. -z is still required, because with
# -M a rename's numstat path is printed as `a/{b => c}/d` in text mode.
# A rename emits three NUL records: "add<TAB>del<TAB>", then old path, then new.
TRUE_LINES="$(git -c core.quotepath=false diff $RANGE -M --numstat -z 2>/dev/null \
  | python3 -c '
import sys
keep = set(open(sys.argv[1], encoding="utf-8").read().split("\n")) - {""}
recs = sys.stdin.buffer.read().decode("utf-8", "replace").split("\0")
total, i = 0, 0
while i < len(recs):
    r = recs[i]
    if not r:
        i += 1
        continue
    parts = r.split("\t")
    if len(parts) >= 3 and parts[2] == "" and i + 2 < len(recs):
        a, d, newp = parts[0], parts[1], recs[i + 2]   # rename: old=i+1, new=i+2
        if a != "-" and d != "-" and newp in keep:
            total += int(a) + int(d)
        i += 3
        continue
    if len(parts) >= 3 and parts[0] != "-" and parts[1] != "-" and parts[2] in keep:
        total += int(parts[0]) + int(parts[1])
    i += 1
print(total)
' "$tmp/revpaths")"
RENAMES="$(git -c core.quotepath=false diff $RANGE -M --diff-filter=R --name-only 2>/dev/null | grep -c . || true)"

# Pass 1: count bundles at base caps to decide a scale factor (bounds bundle count).
COUNT_PROG='
function flush(){ if(open){n++; open=0} }
{
  area=$1; lines=$4+0;
  if(lines>lc){ flush(); n++; next }
  if(open && (area!=ca || cf+1>fc || cl+lines>lc)) flush();
  if(!open){ open=1; ca=area; cf=0; cl=0 }
  cf++; cl+=lines;
}
END{ flush(); print n+0 }'
# --- true churn, with rename detection ------------------------------------
# The file list above uses --no-renames ON PURPOSE, so a moved file is reviewed
# in full as an addition. But the same choice counts a pure move as
# add+delete, which DOUBLES the line count that decides size_class. In the
# field a move measuring 424 insertions / 156 deletions with -M was scored as
# 1356 reviewable lines, tripping `large` and a 15-way fan-out for a modest
# change; sharding a move across bundles also blinds each shard to the other
# half of it.
#
# So: keep --no-renames for COVERAGE, and measure SIZE with -M.

naive="$(awk -F'\t' -v fc="$BUNDLE_FILES" -v lc="$BUNDLE_LINES" "$COUNT_PROG" "$revs")"
scale=1
if [ "$naive" -gt "$MAX_BUNDLES" ]; then
  scale=$(( (naive + MAX_BUNDLES - 1) / MAX_BUNDLES ))
fi
fc=$(( BUNDLE_FILES * scale ))
lc=$(( BUNDLE_LINES * scale ))

# Pass 2: emit bundles JSON at the (possibly scaled) caps.
EMIT_PROG='
function jesc(s){ gsub(/\\/,"\\\\",s); gsub(/"/,"\\\"",s); gsub(/\t/,"\\t",s); return s }
function flush(  obj){
  if(!open) return;
  bid++;
  obj="{\"id\":\"b" bid "\",\"area\":\"" ca "\",\"lines\":" cl ",\"oversized\":" (oversz?"true":"false") ",\"files\":[" cfiles "]}";
  out=out (out==""?"":",") obj;
  open=0; cf=0; cl=0; ca=""; cfiles=""; oversz=0;
}
{
  area=$1; lines=$4+0; path=$5;
  if(lines>lc){ flush(); open=1; ca=area; cl=lines; cf=1; cfiles="\"" jesc(path) "\""; oversz=1; flush(); next }
  if(open && (area!=ca || cf+1>fc || cl+lines>lc)) flush();
  if(!open){ open=1; ca=area; cf=0; cl=0; cfiles=""; oversz=0 }
  cf++; cl+=lines; cfiles=cfiles (cfiles==""?"":",") "\"" jesc(path) "\"";
}
END{ flush(); print "[" out "]" }'
bundles="$(awk -F'\t' -v fc="$fc" -v lc="$lc" "$EMIT_PROG" "$revs")"

# Pass 3: perf-sensitivity signal (drives gate Agent 9, Performance).
# A changed non-test source file is perf-flagged when a benchmark for its
# language covers it: Go = a Benchmark func in *_test.go or a .s assembly file
# in the same directory; TS/JS/Svelte = a Vitest *.bench.* file beside it;
# Rust = a `benches/` directory in its CRATE. A deterministic "someone
# benchmarked this code, it is hot" signal.
#
# Rust is scoped to the crate, not the directory, because that is where cargo
# requires benchmarks to live: `src/engine/mixer.rs` is benchmarked from
# `benches/`, several directories up and never beside it. Applying the
# same-directory rule would have returned an empty perf list for every Rust
# project that benchmarks anything, which is the shape of the assembly-only
# miss below rather than a new one.
#
# Exception: a changed .s/.S file is perf-flagged unconditionally. Hand-written
# assembly exists only for performance, so the file type itself is the signal;
# the benchmark-directory proxy once returned an empty perf list for an
# assembly-only SIMD changeset, so the performance reviewer was never dispatched.
ROOT="$(git rev-parse --show-toplevel)"
perf="[]"
src_files="$(jq -r '.files[] | select(.reviewable and (.is_test | not) and ((.path | endswith(".go")) or (.path | endswith(".rs")) or (.path | test("\\.[sS]$")) or (.path | test("\\.(ts|tsx|js|jsx|mjs|cjs|svelte)$")))) | .path' "$meta")"

# Nearest ancestor directory holding a Cargo.toml: a Rust file's crate root.
crate_root_of() {
  local d="$1"
  while :; do
    if [ -f "$ROOT/${d#./}/Cargo.toml" ] || { [ "$d" = "." ] && [ -f "$ROOT/Cargo.toml" ]; }; then
      printf '%s\n' "$d"
      return 0
    fi
    [ "$d" = "." ] && return 1
    case "$d" in
      */*) d="${d%/*}" ;;
      *)   d="." ;;
    esac
  done
}

if [ -n "$src_files" ]; then
  declare -A perf_dir=()
  perf_list=""
  while IFS= read -r f; do
    d="${f%/*}"; [ "$d" = "$f" ] && d="."
    case "$f" in
      *.s|*.S) perf_list="${perf_list}${f}"$'\n'; continue ;;  # assembly: always perf
      *.go) kind="go" ;;
      *.rs) kind="rust" ;;
      *)    kind="js" ;;
    esac
    key="$d|$kind"
    if [ -z "${perf_dir[$key]:-}" ]; then
      hit="no"
      if [ "$kind" = "go" ]; then
        if compgen -G "$ROOT/$d/*.s" >/dev/null 2>&1; then
          hit="yes"
        elif grep -lsq '^func Benchmark' "$ROOT/$d"/*_test.go 2>/dev/null; then
          hit="yes"
        fi
      elif [ "$kind" = "rust" ]; then
        if croot="$(crate_root_of "$d")"; then
          bdir="$ROOT/${croot#./}/benches"
          [ "$croot" = "." ] && bdir="$ROOT/benches"
          if compgen -G "$bdir/*.rs" >/dev/null 2>&1; then
            hit="yes"
          fi
        fi
      else
        if compgen -G "$ROOT/$d/*.bench.*" >/dev/null 2>&1; then
          hit="yes"
        fi
      fi
      perf_dir[$key]="$hit"
    fi
    if [ "${perf_dir[$key]}" = "yes" ]; then
      perf_list="${perf_list}${f}"$'\n'
    fi
  done <<< "$src_files"
  if [ -n "$perf_list" ]; then
    perf="$(printf '%s' "$perf_list" | jq -R -s 'split("\n") | map(select(length > 0))')"
  fi
fi

jq -n \
  --argjson meta "$(cat "$meta")" \
  --argjson bundles "$bundles" \
  --argjson perf "$perf" \
  --argjson mf "$MAX_SMALL_FILES" \
  --argjson ml "$MAX_SMALL_LINES" \
  --argjson tl "${TRUE_LINES:-0}" \
  --argjson rn "${RENAMES:-0}" \
  --arg rng "${RANGE:-(working tree)}" \
  --arg rwhy "$RANGE_WHY" \
  --arg rfrom "${RANGE_FROM:-unknown}" \
  '$meta + {
     bundles: $bundles,
     renamed_files: $rn,
     review_range: {range: $rng, resolved_from: $rfrom, why: $rwhy},
     size_class: (if ($meta.totals.reviewable <= $mf and $tl <= $ml)
                  then "small" else "large" end)
   }
   | .totals.churn_lines = $tl
   | .routing.perf = $perf'
