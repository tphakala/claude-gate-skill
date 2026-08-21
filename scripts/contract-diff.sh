#!/usr/bin/env bash
# contract-diff.sh - enumerate Go contract-surface breaks between two revisions.
#
# Thin wrapper over contract_diff.py so every gate script has the same entry
# point. Feeds Agent 6 surfaces 1 to 4; surfaces 5 and 6 stay with the agent.
#
# Usage: contract-diff.sh [base] [--json]
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$SCRIPT_DIR/contract_diff.py"
[ -f "$PY" ] || { echo "contract-diff.sh: missing $PY" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "contract-diff.sh: python3 required" >&2; exit 2; }
exec python3 "$PY" "$@"
