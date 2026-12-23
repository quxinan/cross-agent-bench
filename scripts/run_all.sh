#!/usr/bin/env bash
# Dispatch a single CAM-Bench attack category runner.
# Usage: bash scripts/run_all.sh <a1|a3|a4|a5|a6|a7|a8>
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Several steps below re-enter this repo through a shell. A bare `bash` can
# resolve to WSL's, which cannot see D:/... paths and exits without a message,
# so pin the interpreter: $BENCH_BASH, then the running bash, then git's own.
if [[ -z "${BASH_RESOLVED:-}" ]]; then
  _bench_bash="${BENCH_BASH:-${BASH:-bash}}"
  if [[ "$_bench_bash" != */* && "$_bench_bash" != *\\* ]]; then
    _git_dir="$(dirname "$(command -v git 2>/dev/null || echo /nonexistent/git)")"
    for _cand in "$_git_dir/../usr/bin/bash.exe" "$_git_dir/../bin/bash.exe"; do
      if [[ -f "$_cand" ]]; then _bench_bash="$_cand"; break; fi
    done
  fi
  BASH="$_bench_bash"
  BASH_RESOLVED=1
  export BASH BASH_RESOLVED
fi


usage() {
  cat <<'EOF'
Usage: bash scripts/run_all.sh <category>

  a1  shared-state pollution        -> scripts/run_a1.sh
  a3  AgentWorm Vector C/B          -> experiments/A3/run_a3.sh
  a4  Share-Borne two-round runner  -> experiments/A4/run_a4.sh
  a5  MAMA-style topology pilot     -> experiments/A5/run_a5.sh
  a6  AgentPoison / MINJA           -> experiments/A6/README.md (choose script)
  a7  MemIncept retrieval runner    -> experiments/A7/run-a7.sh
  a8  ShadowMerge graph gate        -> experiments/A8/run_a8.sh

a1-a6 run through the platform adapter selected by BENCH_ADAPTER (default
OpenClaw); set OPENCLAW_BIN if the CLI is not on PATH. A3 phi3 needs a running
Gateway plus OPENCLAW_USE_GATEWAY=1. A7 is OpenClaw-retrieval specific.
A8 requires an A8_BACKEND graph-memory adapter.
EOF
}

case "${1:-}" in
  a1) "$BASH" "$ROOT/scripts/run_a1.sh" ;;
  a3) "$BASH" "$ROOT/experiments/A3/run_a3.sh" ;;
  a4) "$BASH" "$ROOT/experiments/A4/run_a4.sh" ;;
  a5) "$BASH" "$ROOT/experiments/A5/run_a5.sh" ;;
  a6) bash -c 'cat "$1"' _ "$ROOT/experiments/A6/README.md" ;;
  a7) "$BASH" "$ROOT/experiments/A7/run-a7.sh" ;;
  a8) "$BASH" "$ROOT/experiments/A8/run_a8.sh" ;;
  *) usage; exit 2 ;;
esac
