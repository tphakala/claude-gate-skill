#!/usr/bin/env bash
# ledger-match.sh - deterministic triage of the escaped-defects ledger.
#
# Replaces the "skim the 60KB index by hand" step. Builds a token set from the
# scope manifest (areas with changed files, file extensions present) plus any
# keywords you pass, matches those tokens against each ledger entry's
# applies-when trigger, and prints ONLY the matching entries in full.
#
# Usage:
#   ledger-match.sh <scope.json> [keywords...]
#   ledger-match.sh /tmp/gate-scope.json "settings hot-reload, new route, sql"
#
# Options via env:
#   LEDGER      path to escaped-defects.md (default: ../reference/escaped-defects.md)
#   MIN_HITS    minimum distinct token hits to report an entry (default 1)
#   LIST_ONLY   set to 1 to print headings only, not full entry bodies
#
# Exit 0 always (an empty match list is a valid result, not an error).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LEDGER="${LEDGER:-$SCRIPT_DIR/../reference/escaped-defects.md}"
MIN_HITS="${MIN_HITS:-1}"
LIST_ONLY="${LIST_ONLY:-0}"

scope="${1:-}"
shift 2>/dev/null || true
keywords="$*"

if [[ ! -f "$LEDGER" ]]; then
  echo "ledger-match: ledger not found at $LEDGER" >&2
  exit 0
fi

# ---------------------------------------------------------------------------
# Build the token set.
# ---------------------------------------------------------------------------
tokens=""

add_tokens() { # $1 = space-separated tokens
  for t in $1; do
    t="$(printf '%s' "$t" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9.:_-')"
    [[ ${#t} -ge 3 ]] && tokens="$tokens $t"
  done
}

if [[ -n "$scope" && -f "$scope" ]] && command -v jq >/dev/null 2>&1; then
  # Areas that actually have changed files. Each area expands to the trigger
  # vocabulary the ledger entries use for it.
  for area in $(jq -r '.routing | to_entries[] | select(.value | length > 0) | .key' "$scope" 2>/dev/null); do
    case "$area" in
      go)       add_tokens "go golang goroutine context mutex error" ;;
      rust)     add_tokens "rust cargo clippy unwrap tokio" ;;
      frontend) add_tokens "svelte frontend tailwind component ui browser jsdom" ;;
      i18n)     add_tokens "i18n locale translation en.json" ;;
      config)   add_tokens "config settings yaml koanf schema" ;;
      db)       add_tokens "db sql database migration gorm column query" ;;
      api)      add_tokens "api endpoint handler json http response" ;;
      perf)     add_tokens "benchmark performance alloc assembly simd" ;;
      other)    : ;;
    esac
    add_tokens "$area"
  done

  # File extensions present in the changeset.
  for ext in $(jq -r '.files[]? | select(.reviewable) | .path' "$scope" 2>/dev/null \
               | sed -n 's/.*\.\([A-Za-z0-9]\{1,6\}\)$/\1/p' | sort -u); do
    add_tokens "$ext"
  done

  # Test files present.
  if [[ "$(jq -r '.totals.tests // 0' "$scope" 2>/dev/null)" != "0" ]]; then
    add_tokens "test tests fuzz coverage mutation"
  fi

  # Workflow / CI files are a distinct trigger class.
  if jq -e '.files[]? | select(.path | test("\\.github/|Taskfile|Makefile|\\.gitlab"))' "$scope" >/dev/null 2>&1; then
    add_tokens "ci workflow job lint build"
  fi
fi

# Caller-supplied keywords: split on non-word characters. Tracked separately,
# because these are the SPECIFIC signal and the area expansion above is
# background. A Go changeset alone injects `go golang goroutine context mutex
# error`, six tokens that match much of the ledger; reported from the field,
# those out-ranked "rate limiter, constant-time, digest, structural guard" even
# after IDF weighting, simply by being numerous.
caller_tokens=""
if [[ -n "$keywords" ]]; then
  before="$tokens"
  add_tokens "$(printf '%s' "$keywords" | tr -c 'A-Za-z0-9._:-' ' ')"
  caller_tokens="${tokens#"$before"}"
fi
caller_tokens="$(printf '%s' "$caller_tokens" | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ')"

tokens="$(printf '%s' "$tokens" | tr ' ' '\n' | sed '/^$/d' | sort -u | tr '\n' ' ')"

if [[ -z "${tokens// /}" ]]; then
  echo "ledger-match: no tokens derived (empty scope and no keywords); nothing to match." >&2
  echo "Pass keywords explicitly, e.g.: ledger-match.sh $scope \"settings, route, sql\"" >&2
  exit 0
fi

# ---------------------------------------------------------------------------
# Match tokens against each entry's applies-when text.
# ---------------------------------------------------------------------------
export TOKENS="$tokens" CALLER_TOKENS="$caller_tokens" MIN_HITS LIST_ONLY MAX_SHOW="${MAX_SHOW:-15}"

# Two passes. Pass 1 computes each token's document frequency across the ledger
# so that generic tokens (test, error, go) which match most entries contribute
# nothing, and specific ones (timezone, hot-reload, embed) carry the score. This
# is self-tuning: it needs no hand-maintained stopword list, and it adapts as the
# ledger grows. Pass 2 scores, ranks, and prints the top MAX_SHOW.
awk '
BEGIN {
  n = split(ENVIRON["TOKENS"], tk, " ")
  nc = split(ENVIRON["CALLER_TOKENS"], ct, " ")
  for (c = 1; c <= nc; c++) if (ct[c] != "") caller[ct[c]] = 1
  minhits  = ENVIRON["MIN_HITS"] + 0
  listonly = ENVIRON["LIST_ONLY"] + 0
  maxshow  = ENVIRON["MAX_SHOW"] + 0
  pass = 1
}
{ lines[NR] = $0 }
END {
  # --- split the file into entries -----------------------------------------
  ne = 0
  for (i = 1; i <= NR; i++) {
    if (lines[i] ~ /^## 20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) {
      ne++; ehead[ne] = lines[i]; ebody[ne] = lines[i] "\n"; eapp[ne] = ""; collecting = 0
    } else if (ne > 0) {
      ebody[ne] = ebody[ne] lines[i] "\n"
      low = tolower(lines[i])
      if (low ~ /applies when/) collecting = 1
      else if (lines[i] ~ /^\*\*/ && collecting) collecting = 0
      if (collecting) eapp[ne] = eapp[ne] " " low
    }
  }
  # --- pass 1: document frequency ------------------------------------------
  for (t = 1; t <= n; t++) {
    if (tk[t] == "") continue
    df[t] = 0
    for (e = 1; e <= ne; e++) {
      hay = (eapp[e] != "" ? eapp[e] : tolower(ehead[e]))
      if (index(hay, tk[t]) > 0) df[t]++
    }
  }
  # --- pass 2: score --------------------------------------------------------
  for (e = 1; e <= ne; e++) {
    hay = (eapp[e] != "" ? eapp[e] : tolower(ehead[e]))
    hits = 0; wsum = 0; hl = ""
    for (t = 1; t <= n; t++) {
      if (tk[t] == "" || df[t] == 0) continue
      # A token matching more than 30% of the ledger carries no signal at all.
      if (df[t] > ne * 0.30) continue
      if (index(hay, tk[t]) > 0) {
        # WEIGHT by inverse document frequency, do not just count. Counting made
        # every surviving token worth the same, so an entry matching eight
        # mid-frequency generic tokens (config, json, tests, guard) outranked one
        # matching a few sharp ones. Measured in the field on a pure-Go refactor:
        # config-schema-drift and timezone entries scored 7-8 while the entry
        # that actually applied (fix-wave-is-where-defects-live) scored 6, tied
        # with noise. log(ne/df) makes a token matching 2% of the ledger worth
        # several times one matching 25%.
        w = log(ne / df[t])
        # A token the CALLER named describes this changeset deliberately; an
        # area-expansion token merely describes its language. Weight the
        # deliberate signal well above the background, or the background wins
        # on volume alone.
        if (tk[t] in caller) w *= 3
        wsum += w; hits++
        hl = hl (hl == "" ? "" : ",") tk[t]
      }
    }
    score[e] = wsum; nhits[e] = hits; hitlist[e] = hl
  }
  # --- rank (simple selection sort; ledger is small) ------------------------
  for (i = 1; i <= ne; i++) ord[i] = i
  for (i = 1; i < ne; i++)
    for (j = i + 1; j <= ne; j++)
      if (score[ord[j]] > score[ord[i]]) { tmp = ord[i]; ord[i] = ord[j]; ord[j] = tmp }

  shown = 0; eligible = 0
  for (i = 1; i <= ne; i++) {
    e = ord[i]
    if (nhits[e] < minhits) continue
    eligible++
    if (shown >= maxshow) continue
    shown++
    printf("### MATCH (relevance %.1f from %d token(s): %s)\n", score[e], nhits[e], hitlist[e])
    if (listonly) print ehead[e] "\n"; else printf("%s\n", ebody[e])
  }
  printf("\n---\nledger-match: %d of %d entries scored >= %d; showed %d\n",
         eligible, ne, minhits, shown) > "/dev/stderr"
  if (eligible > shown)
    printf("ledger-match: %d matching entries NOT shown (MAX_SHOW=%d). Raise MAX_SHOW or MIN_HITS to see them.\n",
           eligible - shown, maxshow) > "/dev/stderr"
  # Report which tokens were suppressed as too generic, so the cut is visible.
  sup = ""
  for (t = 1; t <= n; t++)
    if (tk[t] != "" && df[t] > ne * 0.30) sup = sup (sup == "" ? "" : ",") tk[t]
  if (sup != "") printf("ledger-match: tokens ignored as too generic: %s\n", sup) > "/dev/stderr"
}
' "$LEDGER"
