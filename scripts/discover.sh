#!/usr/bin/env bash
# discover.sh - thin wrapper over discover.py.
#
# Emits this repository's shape as JSON so no other gate script has to assume
# one. Every fact carries the evidence that produced it, or an explicit null
# plus the reason nothing was found. Read reference/tooling.md for why the
# absence of a guessed default is the point.
#
# Usage:
#   discover.sh              JSON fact set on stdout
#   discover.sh --explain    human-readable table with evidence
#   discover.sh --fact NAME  one fact's value, bare, one per line
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$DIR/discover.py" "$@"
