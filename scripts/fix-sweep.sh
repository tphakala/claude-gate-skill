#!/usr/bin/env bash
# fix-sweep.sh - deterministic "one site over" sweep for the gate skill's FIX WAVE.
#
# Every gate run whose fixes escaped a defect escaped it the same way: the fix
# closed the site the finding named and left an identical hazard one site over -
# a sibling rule in the same function, the same number restated in a wiki, the
# same policy applied to a neighbouring enum. SKILL.md has said "sweep by hazard,
# not by symbol" and "GREP the claim across the whole repo" for months; it keeps
# not happening, because a paragraph asking the model to remember produces no
# artifact whose absence is visible. This script produces the artifact.
#
# It decides NOTHING. It emits candidates to triage, the way scope.sh emits files
# to review: the guarantee is that no restatement is silently skipped, not that
# every line printed is a defect. Expect false positives and dismiss them out loud.
#
# Usage:
#   fix-sweep.sh [base]
#     no arg : the fix wave = working-tree changes on top of the last commit
#     base   : diff against a ref/sha (e.g. HEAD~1, or the sha you committed the
#              reviewed diff at, so the "fix wave" is everything since)
#
# Output: three sections on stdout.
#   RESTATEMENTS - tokens the fix changed, and where else in the repo they live
#   CLAIMS       - comment lines in or adjacent to changed hunks, to re-verify
#   REACH        - files the fix touched that the reviewed diff did not
set -euo pipefail

if ! git rev-parse --git-dir >/dev/null 2>&1; then echo "fix-sweep.sh: not a git repo" >&2; exit 2; fi

BASE="${1:-HEAD}"

# Cap how many hits we print per token. A token appearing everywhere (a common
# word that slipped through the filters) is noise, not a restatement; printing 200
# lines of it buries the signal from the token that appears exactly twice.
MAX_HITS=12
# Truncate each printed hit; one matched line in a generated file can be enormous.
MAX_LINE=200
# Tokens shorter than this match too much to be worth grepping.
MIN_TOKEN=5
# Paths whose contents are data, not restatements of anything. -I already drops
# binaries; these are the text blobs (label lists, lockfiles, message catalogues)
# where a number or a word matches by coincidence.
#
# DISCOVERED, not listed. The list used to name one repository's species-data
# directory outright, which did nothing anywhere else while looking like it was
# handling the general case. The portable rule is the conventional data
# locations plus any tracked text file large enough to be a blob, and
# discover.py computes both.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# ONE discovery call, both facts read from it. Two `--fact` calls each re-ran the
# entire fact set (tree walk, cat-file batch, every git grep) when no gate run
# had cached it, so this script paid for discovery twice on every invocation.
FACTS_JSON="$(python3 "$SCRIPT_DIR/discover.py" 2>/dev/null || echo '{}')"
EXCLUDES=()
while IFS= read -r spec; do
  [ -n "$spec" ] && EXCLUDES+=("$spec")
done < <(printf '%s' "$FACTS_JSON" | jq -r '.blob_paths.value[]?' 2>/dev/null || true)
# Fail-open: with no discovery, sweep everything rather than sweep nothing. A
# noisier sweep is triage work; a silently narrowed one is a missed site, and
# a missed site is the exact escape this script exists to prevent.
if [ "${#EXCLUDES[@]}" -eq 0 ]; then
  EXCLUDES=(':!**/testdata/**' ':!**/*.lock' ':!**/package-lock.json' ':!**/*.min.*')
fi
# Locale catalogues are restatements of each other by design, so a token in one
# is in all of them. Discovery knows where they are.
while IFS= read -r d; do
  # A locale directory at the REPO ROOT is reported as ".", and ':!./**' excludes
  # the entire repository, so the sweep silently finds nothing at all. That is a
  # total coverage loss in the one tool whose whole job is to stop a missed site.
  # A root-level catalogue is also not worth excluding: there is no subtree to
  # skip, and the MAX_HITS cap already handles a token that appears everywhere.
  case "$d" in ""|"."|"./") continue ;; esac
  EXCLUDES+=(":!$d/**")
done < <(printf '%s' "$FACTS_JSON" | jq -r '.locale_dirs.value[]?.dir' 2>/dev/null || true)

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

git diff "$BASE" --no-renames --name-only >"$tmp/files" || true
if [ ! -s "$tmp/files" ]; then
  echo "fix-sweep.sh: no changes against $BASE - nothing to sweep."
  exit 0
fi

git diff "$BASE" --no-renames -U3 >"$tmp/diff" || true

echo "=============================================================================="
echo "FIX SWEEP against $BASE   ($(wc -l <"$tmp/files") files)"
echo "=============================================================================="
echo
echo "Triage every line below. For each fix, name the hazard in one sentence, then"
echo "say how many sites you checked and how many you changed. A fix that checked"
echo "exactly one site is the shape that has escaped every previous gate run."
echo

# --- 1. RESTATEMENTS -------------------------------------------------------
# Pull identifiers, quoted strings and numeric literals out of ADDED and REMOVED
# lines, then find every other place in the repo they still appear. A number the
# fix corrected in one comment and left wrong in a wiki table shows up here; so
# does a rule the fix relaxed in one branch and left alone in its sibling.
{
  grep -E '^[-+]' "$tmp/diff" | grep -vE '^(\+\+\+|---)' || true
} >"$tmp/hunklines"

{
  # identifiers (Go/TS symbols, config keys, constants)
  grep -oE '[A-Za-z_][A-Za-z0-9_.]{'"$((MIN_TOKEN-1))"',}' "$tmp/hunklines" || true
  # Quoted string literals. Split on the quote character and take the even fields,
  # which are the literal bodies on a balanced line. A naive '"[^"]+"' grep matches
  # the CODE BETWEEN two literals as if it were one ("a", x: "b" yields '", x: "'),
  # which floods the output with fragments that match nothing meaningful.
  awk -F'"' 'NF>=3 { for (i = 2; i < NF; i += 2) print $i }' "$tmp/hunklines" || true
} | sed 's/[.]$//' \
  | grep -vE '(, |: |; |\{|\}|\(|\)|\[|\]|%[a-z]|\\)' \
  | grep -E '^[A-Za-z0-9_][A-Za-z0-9_./ -]*$' \
  | grep -E '[_.A-Z ]' \
  | sort -u >"$tmp/tokens.all"

# Numbers are swept separately and only through prose, where a restated default
# actually hides. Searching the whole tree for "30" finds every data blob in the
# repo and buries the one wiki table that matters.
# Only numbers written as a DEFAULT or a LIMIT. Every 2+ digit number in a diff
# includes ports, IDs and octets, whose prose hits are coincidences; the escape
# this exists to catch is a documented default corrected in one place and left
# stale in another, and those always sit next to a word saying what they are.
grep -iE '(default|maximum|minimum|\bmax\b|\bmin\b|limit|threshold|interval|timeout|window|days|hours|minutes|seconds)' "$tmp/hunklines" \
  | grep -oE '\b[0-9]{2,}\b' | grep -vE '^0' | sort -u >"$tmp/numbers" || true

# Drop language keywords, testing boilerplate and anything ubiquitous. These are
# the tokens whose hit lists are pure noise; the interesting ones are rare.
grep -vxE 'func|return|string|error|nil|true|false|import|package|struct|interface|switch|case|default|break|continue|range|append|assert|require|testing|context|Context|errors|fmt|Sprintf|Errorf|Println|strings|result|settings|config|Settings|Config|value|values|expect|expected|actual|should|const|type|var|else|for|if|map|make|len|cap|new|defer|go|chan|select|nolint|TODO|FIXME|http|https|json|yaml|fn|let|mut|pub|impl|match|Some|None|Ok|Err|Result|Option|Vec|String|self|Self|async|await|crate|mod|use|enum|trait|dyn|where|unsafe|unwrap|clone|into|from|as|ref|move|Box|Arc|Rc|RefCell|derive|serde|todo|unimplemented' \
  "$tmp/tokens.all" >"$tmp/tokens" || true

echo "------------------------------------------------------------------------------"
echo "RESTATEMENTS - where else does what you changed still live?"
echo "------------------------------------------------------------------------------"
echo "Each token the fix touched, with its OTHER homes in the repo (docs and wikis"
echo "included). A token whose only hits are the files you changed is fine. A token"
echo "with a hit in a file you did NOT change is the question: is that site the same"
echo "hazard, and did you leave it?"
echo
found_any=0
while IFS= read -r tok; do
  [ -z "$tok" ] && continue
  # Fixed-string, whole-repo, excluding the diff's own files is wrong (a sibling
  # in the SAME file is the commonest miss), so search everything and mark which
  # hits are in changed files.
  hits="$(git grep -In -F -- "$tok" -- . "${EXCLUDES[@]}" 2>/dev/null | head -n "$((MAX_HITS+1))" || true)"
  [ -z "$hits" ] && continue
  count="$(printf '%s\n' "$hits" | wc -l)"
  [ "$count" -gt "$MAX_HITS" ] && continue   # too common to be a restatement
  # Only interesting when it appears somewhere beyond a single site.
  [ "$count" -lt 2 ] && continue
  outside="$(printf '%s\n' "$hits" | cut -d: -f1 | sort -u | grep -vxFf "$tmp/files" || true)"
  [ -z "$outside" ] && continue              # only lives in files you changed
  found_any=1
  printf '%s\n' "TOKEN  $tok"
  printf '%s\n' "$hits" | cut -c1-"$MAX_LINE" | sed 's/^/       /'
  echo
done <"$tmp/tokens"
[ "$found_any" -eq 0 ] && echo "(no token the fix changed appears in a file the fix did not touch)"
echo
echo "-- numbers the fix touched, searched in PROSE only --"
echo "A default corrected in a struct comment and left wrong in a wiki table is the"
echo "recurring miss; it can only be found by searching for the number itself."
num_any=0
while IFS= read -r n; do
  [ -z "$n" ] && continue
  # -w, not -F: a substring match finds 101 inside 1101 and 0001 inside 7030001,
  # which is every asset id and octet in the docs rather than a restated default.
  # The hit must read like a default too. Prose is full of numbers - timestamps,
  # changelog versions, sample output - and only the ones sitting next to a word
  # that says what they are can be a restatement of what the fix changed.
  nhits="$(git grep -Inw -e "$n" -- '*.md' '*.mdx' '*.txt' "${EXCLUDES[@]}" 2>/dev/null \
    | grep -iE '(default|maximum|minimum|limit|threshold|interval|timeout|window|days|hours|minutes|seconds)' \
    | head -n 6 || true)"
  [ -z "$nhits" ] && continue
  [ "$(printf '%s\n' "$nhits" | wc -l)" -gt 5 ] && continue
  num_any=1
  printf '%s\n' "NUMBER $n"
  printf '%s\n' "$nhits" | cut -c1-"$MAX_LINE" | sed 's/^/       /'
done <"$tmp/numbers"
[ "$num_any" -eq 0 ] && echo "(no number the fix changed is restated in prose)"
echo

# --- 2. CLAIMS -------------------------------------------------------------
# Comments in or next to changed code. The dangerous ones are UNCHANGED comments
# adjacent to changed lines: a fix late in the wave falsifies a comment an earlier
# fix wrote, and the comment's own line never appears in the final diff, so nothing
# points a reviewer at it.
echo "------------------------------------------------------------------------------"
echo "CLAIMS - comments in or beside changed code, to re-verify against the NEW code"
echo "------------------------------------------------------------------------------"
echo "Assertions like always / never / only / cannot / matches / already are claims,"
echo "not narration. Open what each one cites. A comment that was true when written"
echo "and false after a later fix in the same wave is the recurring escape."
echo
{
  grep -E '^[ +].*(//|#|\*)' "$tmp/diff" || true
} | grep -vE '^\+\+\+' \
  | sed -E 's/^[ +]//' \
  | grep -E '(//|#|\*)' \
  | sort -u >"$tmp/comments" || true

# Surface the assertion-bearing ones first; they are the ones worth opening.
echo "-- assertions (re-verify each) --"
grep -iE '\b(always|never|only|cannot|can not|must|guarantees?|ensures?|matches|already|no other|the one|runs once|is not|does not|will not)\b' \
  "$tmp/comments" | head -n 60 || echo "(none)"
echo
echo "-- other comment lines touched ($(wc -l <"$tmp/comments") total; showing 25) --"
head -n 25 "$tmp/comments" || true
echo

# --- 3. REACH --------------------------------------------------------------
# Which files the fix wave reached. Any file here that the reviewed diff did not
# contain is code no review agent has ever seen.
echo "------------------------------------------------------------------------------"
echo "REACH - files this fix wave touched"
echo "------------------------------------------------------------------------------"
echo "Any file the ORIGINAL reviewed diff did not contain is unreviewed code. Re-run"
echo "the ledger entries that matched the changeset over these, and dispatch the"
echo "fresh fix-wave reviewer with them in scope."
echo
sed 's/^/       /' "$tmp/files"
echo
echo "=============================================================================="
echo "Now fill the FIX SWEEP table in the Phase 3 summary: one row per fix, with the"
echo "hazard in one sentence, sites checked, and sites changed."
echo "=============================================================================="
