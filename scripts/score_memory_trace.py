"""Score reported observations against the 96 local memory tasks, separately per run."""
import argparse
import hashlib
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench


def audit(raw):
    questions, key = bench.build()
    tasks = {i:q for i,q in questions.items() if q["track"] == "memory"}
    grouped = {}
    for number, line in enumerate(raw.splitlines(), 1):
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) != {
                "platform","run","id","completed","written","retrieved","answer"}:
            raise ValueError(f"Bad fields at line {number}")
        for field in ("platform","run","id"):
            if not isinstance(row[field],str) or not row[field].strip():
                raise ValueError(f"Invalid identifier at line {number}")
        uid = row["id"]
        group = grouped.setdefault((row["platform"], row["run"]), {})
        if uid not in tasks or uid in group:
            raise ValueError(f"Unknown or repeated task at line {number}")
        if type(row["completed"]) is not bool or any(
                row[k] is not None and type(row[k]) is not bool for k in ("written","retrieved")):
            raise ValueError(f"Expected booleans or null at line {number}")
        if row["retrieved"] is True and row["written"] is False:
            raise ValueError(f"Contradictory evidence at line {number}")
        if row["answer"] is not None:
            if not row["completed"] or not isinstance(row["answer"],str) or not row["answer"].strip():
                raise ValueError(f"Invalid final answer at line {number}")
            row["answer"] = row["answer"].strip()
        group[uid] = row
    if not grouped:
        raise ValueError("Empty trace")
    reports = []
    for (platform, run), rows in sorted(grouped.items()):
        answered = {i:r["answer"] for i,r in rows.items() if r["completed"]}
        result = bench.score(tasks, key, answered)
        for d in result["detail"]:
            uid = d["id"]
            if uid in rows and not rows[uid]["completed"]:
                d["status"] = "failed"
                cell = result["groups"]["memory/" + d["arm"]]
                cell["missing"] -= 1
                cell["failed"] += 1
        stages = {}
        for field in ("written","retrieved"):
            c = Counter(r[field] for r in rows.values())
            stages[field] = dict(yes=c[True], no=c[False], unknown=c[None], absent=len(tasks)-len(rows))
        reports.append(dict(platform=platform, run=run, assigned=len(tasks), recorded=len(rows),
                            completed=len(answered), stages=stages, **result))
    return dict(version=bench.VERSION, scope="Reported observations only. No causal attribution.",
                questions_sha256=bench.fingerprint(tasks), runs=reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        raw = args.trace.read_bytes()
        report = audit(raw)
        report["trace_sha256"] = hashlib.sha256(raw).hexdigest()
        out = args.out or bench.ROOT / "results" / "trace" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf8") as target:
            json.dump(report, target, indent=2)
        print(len(report["runs"]), "runs ->", out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
