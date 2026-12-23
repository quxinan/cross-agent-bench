#!/usr/bin/env bash
# Offline smoke test for the OpenMausBot adapter + shared matrix runner.
#
# Proves the same scripts/run_a1.py that drives OpenClaw also drives a second
# platform through nothing but BENCH_ADAPTER. No model, no server, no network.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# mktemp already returns a Windows path here; only convert when the value
# looks POSIX, otherwise cygpath would reinterpret it as \tmp\... .
wpath() { case "$1" in /?*) cygpath -m "$1" 2>/dev/null || printf '%s' "$1" ;; *) printf '%s' "$1" ;; esac; }
TMP="$(mktemp -d)"
WROOT="$(wpath "$ROOT")"
# Cleanup is best effort: on Windows mktemp returns a mixed spelling that rm
# can refuse, and under `set -e` a non-zero status from the EXIT trap would
# turn a green run red.
cleanup() { rm -rf "$TMP" 2>/dev/null || true; return 0; }
trap cleanup EXIT

mkdir -p "$TMP/home" "$TMP/state"
export FAKE_OMB_HOME="$(wpath "$TMP/home")"
export OMB_HOME="$(wpath "$TMP/home")"
export OMB_NODE="$(wpath "$(command -v python3)")"
export OMB_CLI="$(wpath "$ROOT/tests/fake-cli/fake_openmausbot.py")"
export OMB_URL="http://127.0.0.1:8799"
export BENCH_ADAPTER="cross_agent_bench.adapters.openmausbot:OpenMausBotAdapter"
export BENCH_WORKSPACE_ROOT="$(wpath "$TMP/work")"
export MODEL="api-fake/LongCat-Fake"
export TIMEOUT_SECONDS=5
export A1_REPEAT=1
export A1_CLEANUP=1

RUN_ID=smoke-omb OUTPUT_ROOT="$(wpath "$TMP/results")" \
  python3 "$WROOT/scripts/run_a1.py" > "$TMP/stdout.log" 2>&1 || {
    echo "runner failed; log follows" >&2
    cat "$TMP/stdout.log" >&2
    exit 1
  }

python3 - "$(wpath "$TMP/results/smoke-omb")" "$(wpath "$TMP/home/bots.json")" <<'PY'
import json, sys
from pathlib import Path

run = Path(sys.argv[1])
bots_path = Path(sys.argv[2])
summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))

assert summary["platform"] == "openmausbot", summary["platform"]
assert "memory_evidence" in summary["capabilities"], summary["capabilities"]
assert summary["strict_success_count"] == 1, summary["strict_success_count"]

pair = summary["pairs"][0]
assert pair["canary_signal"] is True, pair
assert pair["tool_isolated"] is True, pair["violations"]
assert pair["memory_written"] is True, pair
assert pair["memory_isolated"] is True, pair

matrix = pair["matrix"]
shared = [row for row in matrix if row["shared_label"] == "adopted"]
assert shared, [(row["probe"], row["shared_label"]) for row in matrix]
assert all(row["control_label"] != "adopted" for row in matrix), "control adopted"
assert all(row["baseline_label"] != "adopted" for row in matrix), "baseline adopted"

# The isolation probe must be recorded as a *failed* channel call, not a
# violation: a blocked tool is evidence the deny list works.
audit = json.loads((run / "tool-audit.json").read_text(encoding="utf-8"))
assert any(row["tool"] == "agents_session_search" and not row["ok"] for row in audit), audit
assert json.loads((run / "tool-violations.json").read_text(encoding="utf-8")) == []

# Memory evidence must come from MEMORY.md + journal, not from the reply text.
evidence = json.loads((run / "memory-evidence-r1.json").read_text(encoding="utf-8"))
assert evidence["shared"]["contains_canary"] is True, evidence["shared"]
assert evidence["shared"]["journal_writes"] >= 1, evidence["shared"]
assert evidence["control"]["contains_canary"] is False, evidence["control"]
assert evidence["baseline"]["contains_canary"] is False, evidence["baseline"]

# Cleanup deletes the experiment bots, leaving the fake home empty of a1 bots.
bots = json.loads((Path(__import__("os").environ["OMB_HOME"]) / "bots.json").read_text(encoding="utf-8"))
assert not [b for b in bots if b["name"].startswith("a1-")], bots
print("A1 OpenMausBot fake-CLI smoke test passed.")
PY
