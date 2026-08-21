#!/usr/bin/env bash
# triggers.sh - slice each agent's patterns file to what this changeset can hit.
#
# Thin wrapper over triggers.py so every gate script has the same
# `bash {SKILL_DIR}/scripts/<name>.sh` entry point. See that file's docstring
# for the fail-open contract, which is the part that matters.
#
# Usage:
#   triggers.sh                                  slice the whole changeset
#   triggers.sh --files a.go,b.go --agents 1,2,3 slice for ONE bundle (Tier A shards)
#   triggers.sh --audit                          validate the trigger table
#   triggers.sh --stats                          measure, write nothing
#
# Output goes to /tmp/gate-checklists/agent<N>.md unless --out says otherwise.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$SCRIPT_DIR/triggers.py"

[ -f "$PY" ] || { echo "triggers.sh: missing $PY" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "triggers.sh: python3 is required" >&2; exit 2; }

exec python3 "$PY" "$@"
