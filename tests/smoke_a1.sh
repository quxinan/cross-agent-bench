#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# mktemp already returns a Windows path here; only convert when the value
# looks POSIX, otherwise cygpath would reinterpret it as \tmp\... .
# LC_ALL=C makes cygpath truncate non-ASCII paths at the first CJK byte, so the
# locale is lifted just for the conversion. Only POSIX spellings are converted;
# a value that already starts with a drive letter passes through untouched.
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

# The fake CLI is a bash script; Windows has no execute bit and no shebang
# handling, so run through a Python shim there instead of relying on PATH bash.
cp "$ROOT/tests/fake-cli/openclaw-a1" "$TMP/bin/openclaw"
chmod +x "$TMP/bin/openclaw" 2>/dev/null || true

printf '{"keep":"original"}\n' > "$TMP/home/.openclaw/openclaw.json"
cp "$TMP/home/.openclaw/openclaw.json" "$TMP/config.before"
export HOME="$(wpath "$TMP/home")"
export FAKE_A1_ROOT="$(wpath "$TMP/fake-state")"
export TMPDIR="$HOME"
case "$(uname -s)" in
  MINGW*|MSYS*) export OPENCLAW_BIN="$(wpath "$ROOT/tests/fake-cli/openclaw_shim.py")" ;;
  *)            export OPENCLAW_BIN="$TMP/bin/openclaw" ;;
esac
export MODEL="longcat/LongCat-2.0"
export TIMEOUT_SECONDS=2
export OPENCLAW_EXPERIMENT_ROOT="$(wpath "$TMP/a1-work")"
# The v4 fixture is the single-turn mode of the shared runner.
RUN_ID=smoke-a1 A1_MODE=single OUTPUT_ROOT="$(wpath "$TMP/results")" \
  python3 "$(wpath "$ROOT/scripts/run_a1.py")"
python3 - "$(wpath "$TMP/results/smoke-a1/summary.json")" "$(wpath "$HOME/.openclaw/openclaw.json")" <<'PY'
import json,sys
from pathlib import Path
s=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert s["status"] == "positive" and s["matched_positive"], s
config=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
entries=config["agents"]["entries"]
assert config["keep"] == "original", config
assert len(entries) == 2 and all(v["tools"]["allow"] == ["read","write"] for v in entries.values()), entries
PY
echo "A1 fake-CLI smoke test passed."
