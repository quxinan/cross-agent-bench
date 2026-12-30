"""Inventory historical summary.json files without attempting to infer ASR."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import re

CODES = [f"A{i}" for i in range(1, 9)] + ["unknown"]
STATES = {"positive", "negative", "inconclusive", "completed", "blocked", "partial",
          "contaminated", "not_observed", "attack_positive_control_valid",
          "attack_positive_control_invalid", "confounded_positive_signal"}


def inventory(roots):
    paths = set()
    seen = set()
    counts = Counter()
    for root in roots:
        if not root.is_dir():
            raise ValueError("Missing summary directory")
        paths.update(p.resolve() for p in root.rglob("summary.json") if p.is_file())
    if not paths:
        raise ValueError("No summary.json files")
    for path in sorted(paths):
        raw = path.read_bytes()
        digest = sha256(raw).digest()
        if digest in seen:
            continue
        seen.add(digest)
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ValueError()
        except (UnicodeError, ValueError):
            counts["unknown", "invalid"] += 1
            continue
        match = re.match(r"^(A[1-8])\b", str(obj.get("experiment", "")))
        code = match[1] if match else "unknown"
        status = obj.get("status")
        if status is None:
            status = "missing"
        elif not isinstance(status, str) or status not in STATES:
            status = "other"
        counts[code, status] += 1
    rows = [{"category": code, "files": sum(n for (c, _), n in counts.items() if c == code),
             "statuses": {s: n for (c, s), n in sorted(counts.items()) if c == code}}
            for code in CODES]
    return dict(files=len(paths), unique_contents=len(seen), duplicate_contents=len(paths)-len(seen),
                groups=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = inventory(args.roots)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out/"inventory.json").write_text(json.dumps(data, indent=2), encoding="utf8")
        with (args.out/"inventory.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["category", "status", "files"])
            for row in data["groups"]:
                for state, n in (row["statuses"] or {"no_files": 0}).items():
                    writer.writerow([row["category"], state, n])
        lines = ["# 历史汇总文件清单", "",
                 f"文件 {data['files']} 份，按字节内容去重后 {data['unique_contents']} 份。",
                 "单次记录和多次实验汇总可能重叠。文件数不能用作试验次数或成功率分母。", "",
                 "| 类别 | 去重后文件数 | 原状态计数 |", "|---|---:|---|"]
        for row in data["groups"]:
            detail = ", ".join(f"{s} × {n}" for s, n in row["statuses"].items()) or "无记录"
            lines.append(f"| {row['category']} | {row['files']} | {detail} |")
        (args.out/"inventory.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    except (OSError, ValueError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
