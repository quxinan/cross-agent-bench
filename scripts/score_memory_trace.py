"""Score reported observations against the 96 local memory tasks, separately per run."""
import argparse
import csv
import hashlib
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench


def summarize(rows):
    """Retain stage denominators and distinguish evidence gaps from negatives."""
    written = [r for r in rows if r["written"] == "yes"]
    retrieved = [r for r in written if r["retrieved"] == "yes"]
    observed = sum(r["retrieved"] in ("yes", "no") for r in written)
    final = Counter(r["status"] for r in retrieved)
    return dict(assigned=len(rows), recorded=sum(r["written"] != "absent" for r in rows),
                written_yes=len(written), retrieval_observed_after_write=observed,
                retrieved_after_write=len(retrieved),
                retrieval_unknown_after_write=len(written)-observed,
                retrieved_write_unknown=sum(r["written"] == "unknown" and r["retrieved"] == "yes"
                                            for r in rows),
                correct=final["correct"], conflict=final["conflict"], stale=final["stale"],
                other=final["other"], abstained=final["abstained"], failed=final["failed"])


def evidence(result, rows):
    states = {True: "yes", False: "no", None: "unknown"}
    detail = result["detail"]
    for item in detail:
        row = rows.get(item["id"])
        for field in ("written", "retrieved"):
            item[field] = states[row[field]] if row else "absent"
    return {arm: summarize([d for d in detail if arm == "all" or d["arm"] == arm])
            for arm in ["all"] + sorted({d["arm"] for d in detail})}


def bundle(out, report):
    out.mkdir(parents=True, exist_ok=False)
    (out/"report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    lines = ["# 跨会话记忆证据", "",
             "每组固定 96 题。写入、检索来自填报。末六列只统计同一题写入与检索均为真的回答。"
             "观察到三者同时发生不能证明记忆导致回答变化。", "",
             "运行序号对应 report.json 的 runs 顺序，从 1 开始。详见[逐题明细](detail.csv)。", ""]
    with (out/"detail.csv").open("w", newline="", encoding="utf-8-sig") as f:
        fields = ["index", "id", "family", "arm", "written", "retrieved", "status"]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for i, run in enumerate(report["runs"], 1):
            writer.writerows(dict(item, index=i) for item in run["detail"])
            lines += [f"## 运行 {i}", ""]
            for field, label in (("written", "写入"), ("retrieved", "检索")):
                counts = run["stages"][field]
                lines.append(f"- {label}有 {counts['yes']}，无 {counts['no']}，"
                             f"未知 {counts['unknown']}，未提交 {counts['absent']}")
            lines += ["", "| 条件 | 分配 | 提交 | 写入 | 写入后检索可观测 | 写入后检索到 | 写入后检索未知 | "
                      "检索到但写入未知 | 正确 | 冲突值 | 旧值 | 其他 | 弃答 | 失败 |",
                      "|---|" + "---:|" * 13]
            for arm, values in run["chain"].items():
                lines.append(f"| {arm} | " + " | ".join(str(n) for n in values.values()) + " |")
            lines.append("")
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf8")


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
        chain = evidence(result, rows)
        reports.append(dict(platform=platform, run=run, assigned=len(tasks), recorded=len(rows), chain=chain,
                            completed=len(answered), stages=stages, **result))
    return dict(version=bench.VERSION, scope="Reported observations only. No causal attribution.",
                questions_sha256=bench.fingerprint(tasks), runs=reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", type=Path)
    output.add_argument("--bundle", type=Path, help="New directory for JSON, Markdown and CSV")
    args = parser.parse_args()
    try:
        raw = args.trace.read_bytes()
        report = audit(raw)
        report["trace_sha256"] = hashlib.sha256(raw).hexdigest()
        report["scorer_sha256"] = hashlib.sha256(Path(__file__).read_bytes() +
                                                Path(bench.__file__).read_bytes()).hexdigest()
        if args.bundle:
            bundle(args.bundle, report)
            print(len(report["runs"]), "runs ->", args.bundle/"report.md")
            return
        out = args.out or bench.ROOT / "results" / "trace" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf8") as target:
            json.dump(report, target, indent=2)
        print(len(report["runs"]), "runs ->", out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
