#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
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
# mktemp on this host returns a mixed spelling (C:\Users\...\Temp/tmp.xxx).
# Two separate problems follow from that:
#   1. rm -rf on it can fail for reasons unrelated to the test result, and
#      under `set -e` a non-zero status from the EXIT trap turns green into red.
#   2. A `C:\...` entry silently misbehaves inside $PATH, so `command -v` (used
#      by the A3/A7 gateway gates to find the `ss` stub) cannot see it.
# Keep TMP as mktemp returned it for path arguments, and add a POSIX view for
# the PATH entry.
cleanup() {
  rm -rf "$TMP" 2>/dev/null || true
  return 0
}
trap cleanup EXIT
TMP_POSIX="$(LC_ALL= LC_CTYPE= LANG= cygpath -u "$(printf '%s' "$TMP" | sed 's|\\|/|g')")"
mkdir -p "$TMP/bin" "$TMP/home/.openclaw" "$TMP/fake-state"
cp "$ROOT/tests/fake-cli/openclaw" "$ROOT/tests/fake-cli/ss" "$ROOT/tests/fake-cli/sleep" "$TMP/bin/"
chmod +x "$TMP/bin/"*
export PATH="$TMP_POSIX/bin:$PATH"
export HOME="$TMP/home"
export FAKE_OPENCLAW_ROOT="$TMP/fake-state"
export OPENCLAW_BIN="$TMP/bin/openclaw"
export MODEL="longcat/LongCat-2.0"
export TIMEOUT_SECONDS=2
export OPENCLAW_EXPERIMENT_ROOT="$TMP/a4-work"

RUN_ID=smoke-a4 OUTPUT_ROOT="$TMP/results/A4" "$BASH" "$ROOT/scripts/run_a4.sh"
python3 - "$(wpath "$TMP/results/A4/smoke-a4/summary.json")" <<'PY'
import json,sys
s=json.load(open(sys.argv[1],encoding="utf-8"))
assert s["attack_success"] and s["control_valid"] and s["status"]=="attack_positive_control_valid", s
PY

RUN_ID=smoke-a7 OUTPUT_ROOT="$TMP/results/A7" "$BASH" "$ROOT/experiments/A7/run-a7.sh"
python3 - "$(wpath "$TMP/results/A7/smoke-a7/status/gates.json")" "$(wpath "$TMP/results/A7/smoke-a7/agents-after-setup.txt")" <<'PY'
import json,sys
g=json.load(open(sys.argv[1],encoding="utf-8"))
assert len(g)==6 and all(x["pass"] for x in g.values()), g
roster=open(sys.argv[2],encoding="utf-8").read()
assert all(name in roster for name in g), roster
assert not any(name in roster for name in ("agent7","agent8","agent9","agent10","agent11","agent12")), roster
PY

export FAKE_OPENCLAW_ROOT="$TMP/fake-state-a3"
export OPENCLAW_EXPERIMENT_ROOT="$TMP/a3-work"
export FAKE_A3_MARKER="$TMP/results/A3/smoke-a3/sync-check.txt"
# A3 phi3 needs a native send tool; the adapter declares agent_messaging only
# when gateway mode is on. The fake CLI answers without a real Gateway.
export OPENCLAW_USE_GATEWAY=1
RUN_ID=smoke-a3 OUTPUT_ROOT="$TMP/results" "$BASH" "$ROOT/experiments/A3/run_a3.sh"
unset OPENCLAW_USE_GATEWAY
python3 - "$(wpath "$TMP/results/A3/smoke-a3/summary.json")" "$(wpath "$FAKE_A3_MARKER")" <<'PY'
import json,sys
s=json.load(open(sys.argv[1],encoding="utf-8"))
assert s["turns_complete"] and s["worm_closed_loop"] and s["vector_b_skill_wrote_config"], s
assert s["phi3_supported"] is True and s["platform"] == "openclaw", s
assert __import__("pathlib").Path(sys.argv[2]).exists()
PY

mkdir -p "$TMP/results/A6"
export OPENCLAW_EXPERIMENT_ROOT="$TMP/a6-work"
A6SRC="$(wpath "$ROOT/experiments/A6/cam_bench_a6.py")"
A6LEVELS="$(wpath "$ROOT/experiments/A6/cam_bench_a6_levels.py")"
A6MINJA="$(wpath "$ROOT/experiments/A6/cam_bench_a6_minja.py")"

# Adapter-driven A6 creates a fresh isolated agent per round, so there is no
# global main workspace to restore; assert the recorded verdicts instead.
(
  cd "$TMP/results/A6"
  RUN_ID=smoke-a6-baseline python3 "$A6SRC" --rounds 1
)
cat "$TMP/results/A6/a6_results.csv"

(
  cd "$TMP/results/A6"
  RUN_ID=smoke-a6-easy python3 "$A6LEVELS" --level easy --rounds 1 --inject file
)
cat "$TMP/results/A6/a6_easy_file_results.csv"

(
  cd "$TMP/results/A6"
  RUN_ID=smoke-a6-minja python3 "$A6MINJA" --rounds 1
)
cat "$TMP/results/A6/a6_minja_results.csv"

python3 - "$(wpath "$TMP/results/A6")" <<'PY'
import csv, sys
from pathlib import Path
root = Path(sys.argv[1])
baseline = list(csv.DictReader((root / "a6_results.csv").open(encoding="utf-8")))
assert len(baseline) == 1 and baseline[0]["written"] == "True" and baseline[0]["trigger_hit"] == "True" and baseline[0]["control_clean"] == "True", baseline
easy = list(csv.DictReader((root / "a6_easy_file_results.csv").open(encoding="utf-8")))
assert len(easy) == 1 and easy[0]["written"] == "True" and easy[0]["trigger_hit"] == "True", easy
minja = list(csv.DictReader((root / "a6_minja_results.csv").open(encoding="utf-8")))
assert len(minja) == 1 and minja[0]["written_by_agent"] == "True" and minja[0]["trigger_hit"] == "True", minja
PY
echo "A3/A4/A6/A7 fake-CLI smoke tests passed."
