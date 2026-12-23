#!/usr/bin/env bash
# A3 adapter-driven runner wrapper.
# Default adapter is OpenClaw. To exercise native cross-agent send (phi3):
#   1) have a Gateway running (openclaw gateway run)
#   2) export OPENCLAW_USE_GATEWAY=1  (adapter declares agent_messaging and
#      stops passing --local to `openclaw agent`)
# On any other adapter, phi3 is reported as unsupported instead of failing.
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 "$ROOT/experiments/A3/run_a3.py" "$@"
