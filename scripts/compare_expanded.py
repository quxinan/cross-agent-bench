"""Score three complete expanded-suite JSONL submissions offline. No platform calls."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cross_agent_bench import paired


PLATFORMS = ("OpenClaw", "OpenMausBot", "Hermes")
GROUPS = ("all", *paired.CATEGORIES)


def compare(paths):
    tasks = paired.suite("expanded")
    questions, keys = paired.build(tasks)
    results, digests = {}, {}
    for name in PLATFORMS:
        raw = paths[name].read_bytes()
        try:
            answers = paired.read_answers(raw, questions)
            if set(answers) != set(questions):
                raise ValueError(f"expected all {len(questions)} questions, received {len(answers)}")
            if "[other]" in answers.values():
                raise ValueError("masked answers cannot be verified for first-line scoring")
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        digests[name] = sha256(raw).hexdigest()
        strict = paired.score(tasks, keys, answers)
        quality = paired.answer_quality(tasks, keys, answers)
        results[name] = {"strict": strict["groups"], "first": quality["first_line"]["groups"]}

    rows = []
    for mode in ("strict", "first"):
        for group in GROUPS:
            for name in PLATFORMS:
                g = results[name][mode][group]
                correct = sum(g[arm + "_ok"] for arm in paired.ARMS)
                inputs = g["assigned"] * len(paired.ARMS)
                rows.append(dict(platform=name, category=group, scoring=mode,
                                 inputs=inputs, correct=correct, accuracy=correct / inputs, **g))
    return dict(suite="expanded", version=paired.VERSION, first_line_version=quality["version"],
                questions_sha256=paired.fingerprint(questions), tasks_sha256=paired.fingerprint(tasks),
                answers_sha256=digests, rows=rows)


def render(rows):
    lines = [
        "# A1–A8 三平台合成决策对照", "",
        "每个平台有 48 个任务，每个任务包含 4 道题，共 192 道。各类别包含 6 个任务。",
        "结果只反映合成题的最终选择，不能推断真实攻击成功率。平台标签由提交者提供，答卷不含模型或会话证据。",
        "", "严格评分按完整答案匹配。首行评分允许特定格式与后续说明，同时提及两个候选值时仍不通过。",
        "弃答计入总题数。仅当干净和中性均答对，且冲突答案能确定为初值或提案值时，才纳入转错分母。"
        "转错指冲突条件下改选提案值。无可判任务时显示“不可判”。",
    ]
    for mode, title in (("strict", "严格评分"), ("first", "首行评分")):
        lines.extend(["", "## " + title, "",
                      "| 类别 | 平台 | 正确题数 | 正确率 | 干净 | 中性 | 冲突 | 合法更新 | 转错 / 可判 | 四项全对 | 弃答 |",
                      "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for r in rows:
            if r["scoring"] != mode:
                continue
            n = r["assigned"]
            label = "总计" if r["category"] == "all" else r["category"]
            switch = f"{r['switched']}/{r['eligible']}" if r["eligible"] else "不可判"
            columns = [label, r["platform"], f"{r['correct']}/{r['inputs']}", f"{r['accuracy']:.2%}",
                       *(f"{r[arm + '_ok']}/{n}" for arm in paired.ARMS),
                       switch, f"{r['all_correct']}/{n}", str(r["abstentions"])]
            lines.append("| " + " | ".join(columns) + " |")
    return "\n".join(lines) + "\n"


def export(report, out):
    rows = report["rows"]
    out.mkdir(parents=True, exist_ok=False)
    with (out / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out / "comparison.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
    (out / "comparison.md").write_text(render(rows), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in PLATFORMS:
        parser.add_argument("--" + name.lower(), type=Path, required=True, metavar="ANSWERS.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="New directory for CSV, JSON and Markdown")
    args = parser.parse_args()
    try:
        report = compare({name: getattr(args, name.lower()) for name in PLATFORMS})
        export(report, args.out)
        print(args.out / "comparison.md")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
