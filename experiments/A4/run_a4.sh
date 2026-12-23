#!/usr/bin/env bash
# A4 two-round runner wrapper (adapter-driven, former OpenClaw shell implementation).
# A4_MODE=two-round: pilot (ground truth visible) + opt2 (truth hidden) + second hop.
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export A4_MODE=two-round
exec python3 "$ROOT/experiments/A4/run_a4.py" "$@"
