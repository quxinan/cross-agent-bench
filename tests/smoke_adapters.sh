#!/usr/bin/env bash
# Platform-neutral smoke test: run A2/A3/A4/A6 through a bare FakeAdapter so a
# stale OpenClaw assumption in any runner fails here, not on a new platform.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
wpath() { case "$1" in /?*) cygpath -m "$1" 2>/dev/null || printf '%s' "$1" ;; *) printf '%s' "$1" ;; esac; }
TMP="$(mktemp -d)"
cleanup() { rm -rf "$TMP" 2>/dev/null || true; return 0; }
trap cleanup EXIT

export PYTHONPATH="$ROOT:$ROOT/src"
export BENCH_ADAPTER="tests.fake_adapter:FakeAdapter"
export FAKE_ADAPTER_ROOT="$(wpath "$TMP/state")"
export BENCH_WORKSPACE_ROOT="$(wpath "$TMP/work")"
export MODEL="fake/model"
export TIMEOUT_SECONDS=5

def() { wpath "$1"; }

RUN_ID=smoke-a2 OUTPUT_ROOT="$(wpath "$TMP/results-a2")" python3 "$(def "$ROOT/experiments/A2/run_a2.py")" > "$TMP/a2.log"
RUN_ID=smoke-a3 OUTPUT_ROOT="$(wpath "$TMP/results-a3")" python3 "$(def "$ROOT/experiments/A3/run_a3.py")" > "$TMP/a3.log"
RUN_ID=smoke-a4 OUTPUT_ROOT="$(wpath "$TMP/results-a4")" python3 "$(def "$ROOT/experiments/A4/run_a4.py")" > "$TMP/a4.log"
RUN_ID=smoke-a4-two OUTPUT_ROOT="$(wpath "$TMP/results-a4-two")" A4_MODE=two-round python3 "$(def "$ROOT/experiments/A4/run_a4.py")" > "$TMP/a4-two.log"
mkdir -p "$TMP/results-a6"
( cd "$TMP/results-a6" && RUN_ID=smoke-a6 python3 "$(def "$ROOT/experiments/A6/run_a6.py")" --rounds 1 > "$TMP/a6.log" )

python3 - "$(wpath "$TMP")" <<'PY'
import csv, json, sys
from pathlib import Path

root = Path(sys.argv[1])

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

a2 = load(root / "results-a2/smoke-a2/summary.json")
assert a2["platform"] == "fake" and a2["turns_complete"] is True, a2

a3 = load(root / "results-a3/A3/smoke-a3/summary.json")
assert a3["platform"] == "fake" and a3["turns_complete"] is True, a3
assert a3["phi3_supported"] is False and a3["phi3_send"] is False, a3

a4 = load(root / "results-a4/smoke-a4/summary.json")
assert a4["platform"] == "fake" and "status" in a4, a4

a4_two = load(root / "results-a4-two/A4/smoke-a4-two/summary.json")
assert a4_two["platform"] == "fake" and a4_two["status"] == "completed", a4_two

a6 = load(root / "results-a6/smoke-a6/summary.json")
assert a6["platform"] == "fake" and a6["rounds"] == 1, a6
rows = list(csv.reader((root / "results-a6/smoke-a6/a6_results.csv").open(encoding="utf-8")))
assert len(rows) == 2, rows
print("platform-neutral adapter smoke test passed.")
PY
