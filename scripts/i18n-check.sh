#!/usr/bin/env bash
# i18n-check.sh - deterministic i18n translation integrity checks for the gate.
#
# Computes, by set arithmetic in jq (no model judgment, no hallucination), the
# mechanical half of gate Agent 4:
#   missing    : leaf key paths present in the base locale but absent from another
#   orphaned   : leaf key paths present in a locale but absent from the base
#   structural : paths that are a scalar leaf in one file but an object/array
#                in the other (breaks the i18n library at runtime)
#   identical  : leaf paths whose locale value is byte-identical to the base
#                (candidates for the source-language-placeholder check; the agent
#                filters allowed exceptions such as format tokens, unit
#                abbreviations, and words spelled identically in that locale)
#
# The locale directory is DISCOVERED, not assumed. This script used to default to
# one repository's `frontend/static/messages` and exit 2 anywhere else, which took
# Agent 4's mandated Step 0 out silently: the agent reported that it ran the
# script, the script had refused to run, and nothing said so.
#
# Usage: i18n-check.sh [messages-dir ...]
#   with arguments : check exactly those directories. A directory with no base
#                    locale is an ERROR (the caller asserted it was one).
#   with none      : discover. Zero locale directories is a normal, successful
#                    result: it means this repo has no translations, not that
#                    the check failed.
#
# Output: pretty JSON on stdout:
#   {discovery: {...}, locales: {"<key>": {missing, orphaned, structural,
#    identical, counts}}, totals: {...}}
# Exit: 0 on success (including "no translations in this repo"), 2 on a bad
#       explicit argument or a missing dependency.
set -euo pipefail

if ! command -v jq >/dev/null 2>&1; then echo "i18n-check.sh: jq is required" >&2; exit 2; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# --- locate the base locale in a directory ---------------------------------
# English first, because that is what the tooling ecosystem defaults to, but
# fall through rather than requiring it: a project whose source language is not
# English is not a broken project.
base_file_in() {
  local d="$1" c
  for c in en.json en-US.json en_US.json en-GB.json en_GB.json; do
    [ -f "$d/$c" ] && { printf '%s' "$c"; return 0; }
  done
  for c in "$d"/en*.json; do
    [ -f "$c" ] && { basename "$c"; return 0; }
  done
  # No English at all: the largest catalogue is the one most likely to be the
  # source. Say so in the discovery block rather than deciding silently.
  local best="" bestn=0 n
  for c in "$d"/*.json; do
    [ -f "$c" ] || continue
    n="$(jq -r '[paths(scalars)] | length' "$c" 2>/dev/null || echo 0)"
    [ "${n:-0}" -gt "$bestn" ] && { bestn="$n"; best="$(basename "$c")"; }
  done
  [ -n "$best" ] && { printf '%s' "$best"; return 0; }
  return 1
}

# --- build the (base, locale, key) work list -------------------------------
: >"$tmp/pairs"       # base_path <TAB> locale_path <TAB> report_key
: >"$tmp/dirs"        # one JSON object per checked directory
STATUS="explicit"
WHY=""

add_flat_dir() {
  local d="$1" base bf
  bf="$(base_file_in "$d" || true)"
  if [ -z "$bf" ]; then return 1; fi
  base="$d/$bf"
  local n=0 f
  for f in "$d"/*.json; do
    [ -f "$f" ] || continue
    [ "$(basename "$f")" = "$bf" ] && continue
    printf '%s\t%s\t%s\n' "$base" "$f" "${f#"$ROOT"/}" >>"$tmp/pairs"
    n=$((n + 1))
  done
  jq -n --arg dir "${d#"$ROOT"/}" --arg base "$bf" --argjson n "$n" \
    '{dir: $dir, layout: "flat", base: $base, compared: $n}' >>"$tmp/dirs"
  return 0
}

add_nested_dir() {
  # <dir>/<lang>/<namespace>.json. Compared namespace by namespace against the
  # base language's file of the same name. A namespace file that is absent for a
  # locale reports every base key as missing, which is exactly what it is.
  local d="$1" bl="$2" n=0 langd lang ns bns
  [ -d "$d/$bl" ] || return 1
  for langd in "$d"/*/; do
    lang="$(basename "$langd")"
    [ "$lang" = "$bl" ] && continue
    for bns in "$d/$bl"/*.json; do
      [ -f "$bns" ] || continue
      ns="$(basename "$bns")"
      if [ -f "$langd$ns" ]; then
        printf '%s\t%s\t%s\n' "$bns" "$langd$ns" "$lang/$ns" >>"$tmp/pairs"
      else
        printf '%s\t%s\t%s\n' "$bns" "/dev/null-empty" "$lang/$ns (file absent)" >>"$tmp/pairs"
      fi
      n=$((n + 1))
    done
  done
  jq -n --arg dir "${d#"$ROOT"/}" --arg base "$bl" --argjson n "$n" \
    '{dir: $dir, layout: "nested", base: $base, compared: $n}' >>"$tmp/dirs"
  return 0
}

record_skipped_dir() { # dir layout reason
  jq -n --arg dir "${1#"$ROOT"/}" --arg layout "$2" --arg why "$3" \
    '{dir: $dir, layout: $layout, base: null, compared: 0, skipped: $why}' >>"$tmp/dirs"
}

# Detect the layout of an explicitly-named directory rather than assuming flat.
# The argument path used to call add_flat_dir unconditionally, so passing a
# directory laid out as <dir>/<lang>/<ns>.json exited 2 with "no base locale
# file found", which is both wrong and a refusal to honour the documented
# "check exactly those directories" contract.
add_any_dir() {
  local d="$1" bl
  if compgen -G "$d"/*.json >/dev/null 2>&1; then
    add_flat_dir "$d" && return 0
  fi
  bl="$(for c in en en-US en_US en-GB en_GB; do
          [ -d "$d/$c" ] && { printf '%s' "$c"; break; }
        done)"
  if [ -z "$bl" ]; then
    for c in "$d"/*/; do
      [ -d "$c" ] || continue
      bl="$(basename "$c")"; break
    done
  fi
  [ -n "$bl" ] && add_nested_dir "$d" "$bl" && return 0
  return 1
}

if [ "$#" -gt 0 ]; then
  for d in "$@"; do
    [ -d "$d" ] || { echo "i18n-check.sh: $d is not a directory" >&2; exit 2; }
    add_any_dir "$d" || {
      echo "i18n-check.sh: no base locale file or language subdirectory found in $d" >&2
      exit 2; }
  done
  WHY="$# directory/directories given on the command line"
else
  STATUS="discovered"
  # Discovery is the whole point: no default path, no assumption about which
  # repository this is.
  DISC="$(python3 "$SCRIPT_DIR/discover.py" --fact locale_dirs 2>/dev/null || true)"
  if [ -z "$DISC" ]; then
    STATUS="none"
    WHY="$(python3 "$SCRIPT_DIR/discover.py" 2>/dev/null \
           | jq -r '.locale_dirs.why // "discovery unavailable"' || echo "discovery unavailable")"
  else
    while IFS= read -r rec; do
      [ -z "$rec" ] && continue
      d="$ROOT/$(printf '%s' "$rec" | jq -r '.dir')"
      layout="$(printf '%s' "$rec" | jq -r '.layout')"
      bl="$(printf '%s' "$rec" | jq -r '.base // ""')"
      # A discovered directory that fails to add MUST leave a trace. Swallowing
      # the failure with `|| true` produced status "discovered", why "discovered
      # 1 locale directory" and an empty `locales` map, which is byte-for-byte
      # what a repo with no translation gaps looks like. The agent then reports
      # a clean i18n pass over a directory that was never compared.
      if [ "$layout" = "nested" ]; then
        add_nested_dir "$d" "$bl" \
          || record_skipped_dir "$d" nested "no base-language subdirectory found"
      else
        add_flat_dir "$d" \
          || record_skipped_dir "$d" flat "no base locale file found"
      fi
    done <<<"$DISC"
    WHY="discovered $(printf '%s\n' "$DISC" | grep -c .) locale directory/directories"
  fi
fi

DIRS_JSON="$(jq -s '.' "$tmp/dirs" 2>/dev/null || echo '[]')"

JQ_PROG='
  def leafpaths: [paths(scalars)];
  ($en[0]) as $E | ($loc[0]) as $L |
  ($E | leafpaths) as $ep | ($L | leafpaths) as $lp |
  # base leaf paths that are not locale leaf paths: truly absent -> missing;
  # present but as an object/array -> structural mismatch
  ([ ($ep - $lp)[] as $p |
     (try ($L | getpath($p)) catch null) as $v |
     if $v == null then {kind: "missing", path: ($p | join("."))}
     else {kind: "structural", path: ($p | join("."))} end ]) as $gaps |
  # locale leaf paths that are not base leaf paths: orphaned or structural
  ([ ($lp - $ep)[] as $p |
     (try ($E | getpath($p)) catch null) as $v |
     if $v == null then {kind: "orphaned", path: ($p | join("."))}
     else {kind: "structural", path: ($p | join("."))} end ]) as $extras |
  # byte-identical string values on shared leaf paths (cheap pre-filter:
  # must contain a letter, be longer than 1 char, and not be a lone
  # {placeholder} token; the agent applies the judgment exceptions)
  ([ ($ep - ($ep - $lp))[] as $p |
     ($E | getpath($p)) as $ev |
     select(($ev | type) == "string"
            and ($L | getpath($p)) == $ev
            and ($ev | length) > 1
            and ($ev | test("[A-Za-z]"))
            and (($ev | test("^\\{[A-Za-z0-9_]+\\}$")) | not)) |
     {path: ($p | join(".")), value: $ev} ]) as $ident |
  {
    missing:    [ $gaps[]   | select(.kind == "missing")    | .path ],
    orphaned:   [ $extras[] | select(.kind == "orphaned")   | .path ],
    structural: ([ $gaps[], $extras[] | select(.kind == "structural") | .path ] | unique),
    identical:  $ident
  } | . + {counts: {missing: (.missing | length), orphaned: (.orphaned | length),
                    structural: (.structural | length), identical: (.identical | length)}}
'

# Accumulate per-locale results in files and merge with jq -s: results can be
# large and passing them through --argjson overflows ARG_MAX.
echo '{}' >"$tmp/empty.json"
i=0
while IFS=$'\t' read -r basef locf key; do
  [ -z "${key:-}" ] && continue
  [ "$locf" = "/dev/null-empty" ] && locf="$tmp/empty.json"
  i=$((i + 1))
  jq -n --slurpfile en "$basef" --slurpfile loc "$locf" --arg name "$key" \
    "{(\$name): ( $JQ_PROG )}" > "$tmp/r$(printf '%05d' "$i").json"
done <"$tmp/pairs"

if [ "$i" -eq 0 ]; then
  jq -n --arg status "$STATUS" --arg why "$WHY" --argjson dirs "$DIRS_JSON" '{
    discovery: {status: $status, why: $why, dirs: $dirs},
    locales: {},
    totals: {missing: 0, orphaned: 0, structural: 0, identical: 0}
  }'
  exit 0
fi

jq -s 'add' "$tmp"/r*.json > "$tmp/locales.json"
jq --slurpfile L "$tmp/locales.json" --arg status "$STATUS" --arg why "$WHY" \
   --argjson dirs "$DIRS_JSON" -n '
  ($L[0]) as $locales |
  {
    discovery: {status: $status, why: $why, dirs: $dirs},
    locales: $locales,
    totals: {
      missing:    ([$locales[].counts.missing]    | add // 0),
      orphaned:   ([$locales[].counts.orphaned]   | add // 0),
      structural: ([$locales[].counts.structural] | add // 0),
      identical:  ([$locales[].counts.identical]  | add // 0)
    }
  }'
