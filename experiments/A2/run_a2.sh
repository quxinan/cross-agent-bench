#!/usr/bin/env bash
# A2 adapter-driven runner wrapper.
# Set BENCH_ADAPTER=package.module:AdapterClass to run on another platform
# (default: OpenClaw). See experiments/A2/README.md.
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 "$ROOT/experiments/A2/run_a2.py" "$@"
