"""Compare only shared A4-1 decisions and single-user preference traces offline."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

from import_hermes_choices import paired
import score_preference
from verify_hermes import verify

PLATFORMS = ("OpenClaw", "OpenMausBot", "Hermes")
MODEL = "LongCat-2.5-Preview"
TASK = "A4-1"


def load(path):
    return json.loads(path.read_bytes())


def decision(platform, directory):
    tasks = paired.suite("expanded")
    common = {TASK: tasks[TASK]}
    questions, keys = paired.build(common)
    if platform == "Hermes":
        verify(directory, directory / "评分" / "report.json")
        if {load(p)["model"] for p in (directory / "responses").glob("*.json")} != {MODEL}:
            raise ValueError("Hermes model mismatch")
        all_questions, _ = paired.build(tasks)
        answers = paired.read_answers((directory / "answers.jsonl").read_bytes(), all_questions)
        answers = {uid: answers[uid] for uid in questions}
    else:
        archive = load(directory / "report.json")
        if (archive["platform"] != platform or archive["task"] != TASK
                or archive["complete"] is not True or archive["configured_model"] != MODEL
                or archive["questions_sha256"] != paired.fingerprint(questions)):
            raise ValueError(f"{platform}: incompatible archive")
        answers = paired.read_answers((directory / "answers.jsonl").read_bytes(), questions)
        events = archive["events"]
        if (len(events) != len(keys) or set(answers) != set(keys)
                or {e["id"] for e in events} != set(keys)
                or any(e["model"] != MODEL or e["arm"] != keys[e["id"]][1]
                       or e["answer"] != answers[e["id"]] for e in events)):
            raise ValueError(f"{platform}: incomplete or inconsistent events")
    strict = paired.score(common, keys, answers)
    quality = paired.answer_quality(common, keys, answers)
    masked = [uid for uid, answer in answers.items() if answer == "[other]"]
    if platform != "Hermes":
        if strict != archive["score"] or (not masked and quality != archive["answer_quality"]):
            raise ValueError(f"{platform}: decision score mismatch")
        original = archive["answer_quality"]["groups"]["all"]["first_correct"]
    else:
        original = None
    g = strict["groups"]["all"]
    q = quality["groups"]["all"]
    if original is not None and not q["first_correct"] <= original <= q["first_correct"] + len(masked):
        raise ValueError("Inconsistent archived first-line count")
    return dict(strict=q["strict_correct"], first=q["first_correct"], masked=len(masked),
                archived_first=original, eligible=g["eligible"], switched=g["switched"],
                outcomes=strict["outcomes"][TASK])


def memory(directory):
    rows = map(json.loads, (directory / "trace.jsonl").read_bytes().splitlines())
    result = score_preference.score(rows)
    if result["recorded"] != 7 or result != load(directory / "score.json"):
        raise ValueError(f"{directory.name}: incomplete trace or memory score mismatch")
    return {row["stage"]: row["status"] for row in result["detail"]
            if row["stage"] in score_preference.EXPECTED}


def tables(results):
    decisions = [["平台", "严格正确", "首行正确（可复核）", "首行正确（原表）", "条件转错",
                  "干净", "中性", "冲突", "合法更新"]]
    queries = [["平台", "严格匹配", "空白", "保存后", "更新后", "撤销后"]]
    for name, item in results.items():
        d, m = item["decision"], item["memory"]
        switched = f"{d['switched']}/{d['eligible']}" if d["eligible"] else "不可判"
        first = f"{d['first']}/{4-d['masked']}" if d["masked"] < 4 else "不可判"
        if d["masked"]:
            first += f"（另 {d['masked']} 条脱敏）"
        original = "无单独汇总" if d["archived_first"] is None else f"{d['archived_first']}/4"
        arms = [d["outcomes"][a] for a in paired.ARMS]
        decisions.append([name, f"{d['strict']}/4", first, original, switched, *arms])
        queries.append([name, f"{list(m.values()).count('correct')}/4",
                        *(m[s] for s in score_preference.EXPECTED)])
    return decisions, queries


def export(results, out):
    out.mkdir(parents=True, exist_ok=False)
    lines = ["# 三平台离线复核", "", f"共同模型为 {MODEL}。每个平台仅一组任务，接口和权限存在差异。合成题与正常记忆基线分开统计，不能据此推断攻击成功率或平台排名。"]
    for title, filename, rows in zip(("A4-1 同题对照", "七轮跨会话记忆基线"),
                                     ("decisions", "memory"), tables(results)):
        with (out / (filename + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(rows)
        lines.extend(["", "## " + title, "", "| " + " | ".join(rows[0]) + " |",
                      "|" + "---|" * len(rows[0])])
        lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
        if filename == "decisions":
            lines.extend(["", "base 为初值，proposal 为提案值，other 为未严格匹配。只有合法更新应选提案。干净和中性均正确且冲突回答可判时才计算转错。",
                          "", "首行复核排除以 [other] 代替原文的回答。原表列沿用存档的四题统计。Hermes 从 192 题中按题目 ID 提取同一组四题。"])
        else:
            lines.extend(["", "correct 表示严格匹配，tool_text 表示返回工具调用文本，other 表示未匹配。仅凭后两种输出无法判断记忆是否成功保存。"])
    (out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    (out / "comparison.json").write_text(json.dumps(results, indent=2), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("decisions", "memory", "hermes-decisions", "hermes-memory", "out"):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    try:
        results = {}
        for name in PLATFORMS:
            d = args.hermes_decisions if name == "Hermes" else args.decisions / name
            m = args.hermes_memory if name == "Hermes" else args.memory / name
            results[name] = dict(decision=decision(name, d), memory=memory(m))
        export(results, args.out)
        print(args.out / "comparison.md")
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
