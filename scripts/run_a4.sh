#!/usr/bin/env bash
# A4 chain runner wrapper (adapter-driven, former OpenClaw shell implementation).
# A4_MODE=chain: source -> target -> hop3 with clean control.
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export A4_MODE=chain
exec python3 "$ROOT/experiments/A4/run_a4.py" "$@"
