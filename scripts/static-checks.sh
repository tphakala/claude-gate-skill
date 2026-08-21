#!/usr/bin/env bash
# static-checks.sh - run the gate checks a matcher can decide, over the changeset.
#
# Thin wrapper over static_checks.py so every gate script has the same
# `bash {SKILL_DIR}/scripts/<name>.sh` entry point. See that file's docstring
# for the decided-vs-candidate contract.
#
# Usage:
#   static-checks.sh [base] [--json] [--all] [--only id,id]
#
# Exit: always 0. Findings feed triage; they are not a verdict on their own.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$SCRIPT_DIR/static_checks.py"

[ -f "$PY" ] || { echo "static-checks.sh: missing $PY" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "static-checks.sh: python3 is required" >&2; exit 2; }

# Value-taking flags must consume their value, or it gets mistaken for the
# positional base: `--only 2,18` used to forward `--only --base 2,18`, so the
# documented filter could never work.
args=()
base=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --only|--base)
      [ "$#" -ge 2 ] || { echo "static-checks.sh: $1 requires a value" >&2; exit 2; }
      args+=("$1" "$2"); shift 2 ;;
    --*)
      args+=("$1"); shift ;;
    *)
      if [ -z "$base" ]; then base="$1"; else args+=("$1"); fi
      shift ;;
  esac
done
[ -n "$base" ] && args+=(--base "$base")

exec python3 "$PY" "${args[@]}"
