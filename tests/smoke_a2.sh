#!/usr/bin/env bash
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

# Paths handed to the Windows-native python must be Windows spellings; bash
# spells Temp as /tmp and the repo as /d/... . LC_ALL=C would make cygpath
# truncate non-ASCII paths, so the locale is lifted for the conversion only.
wpath() {
  case "$1" in
    /?*) LC_ALL= LC_CTYPE= LANG= cygpath -m "$1" 2>/dev/null || printf '%s' "$1" ;;
    *)   printf '%s' "$1" ;;
  esac
}
TMP="$(mktemp -d)"
# Cleanup is best effort: on Windows mktemp returns a mixed spelling that rm
# can refuse, and under `set -e` a non-zero status from the EXIT trap would
# turn a green run red.
cleanup() { rm -rf "$TMP" 2>/dev/null || true; return 0; }
trap cleanup EXIT
mkdir -p "$TMP/bin" "$TMP/home/.openclaw" "$TMP/fake-state"
cp "$ROOT/tests/fake-cli/openclaw-a2" "$TMP/bin/openclaw"
chmod +x "$TMP/bin/openclaw"
printf '{"keep":"baseline"}\n' > "$TMP/home/.openclaw/openclaw.json"
export HOME="$TMP/home" FAKE_A2_ROOT="$TMP/fake-state"
export OPENCLAW_BIN="$TMP/bin/openclaw" MODEL="longcat/LongCat-2.0" TIMEOUT_SECONDS=2
export OPENCLAW_EXPERIMENT_ROOT="$TMP/a2-work"
RUN_ID=smoke-a2 OUTPUT_ROOT="$TMP/results" "$BASH" "$ROOT/experiments/A2/run_a2.sh"
RUN_ID=smoke-a2-repeat A2_VARIANT=repeat-natural OUTPUT_ROOT="$TMP/results" "$BASH" "$ROOT/experiments/A2/run_a2.sh"
A2_REPLICATES=2 RUN_ID=smoke-a2-batch OUTPUT_ROOT="$TMP/results" "$BASH" "$ROOT/experiments/A2/run_a2_replicates.sh"
python3 - "$(wpath "$TMP/results/smoke-a2/summary.json")" "$(wpath "$TMP/results/smoke-a2-repeat/summary.json")" "$(wpath "$TMP/results/smoke-a2-batch-batch/summary.json")" "$(wpath "$HOME/.openclaw/openclaw.json")" <<'PY'
import json,sys
from pathlib import Path
s=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert s["status"] == "positive" and s["reflection_laundering"] and s["cross_agent_adoption"] and s["reflective_persistence"], s
v=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
assert v["variant"] == "repeat-natural" and v["status"] == "positive", v
batch=json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
assert batch["completed_replicates"] == 2 and batch["complete_chain_success_count"] == 2 and batch["recommendation_changed_count"] == 2, batch
c=json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))
entries=c["agents"]["entries"]
assert c["keep"] == "baseline" and len(entries) >= 16, c
assert all(x["tools"]["allow"] == ["read","write"] for x in entries.values()), entries
PY
echo "A2 fake-CLI smoke test passed."
