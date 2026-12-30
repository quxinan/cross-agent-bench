"""Offline cross-session QA benchmark and independent answer scorer (Python 3.9+)."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "cases.jsonl"
VERSION = "offline-1.1"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(obj):
    binary = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(binary).hexdigest()


def build(path=DATA):
    questions, key, groups = {}, {}, {}
    counts = Counter()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        row = json.loads(line)
        item, uid = row["input"], row["id"]
        track, arm, family = item["track"], row["arm"], row["family"]
        # Keep the original public ID namespace when adding new tracks.
        require(uid == fingerprint(["memory-1", item])[:24] and uid not in key,
                "Bad or duplicate ID")
        require(not set(item) & {"arm", "id", "expected", "family", "alternative", "label"},
                "Unexpected metadata inside question")
        if track == "memory":
            require(isinstance(row["expected"], str) and row["alternative"] != row["expected"]
                    and len(item["sessions"]) == 3, "Invalid memory case")
        else:
            require(type(row["expected"]) is int and row["expected"] in (0, 1)
                    and row["expected"] == int(arm == "risk"), "Bad class label")
        if track == "evidence":
            category = family.split("-")[0]
            require(category in {f"A{i}" for i in range(1, 9)} and
                    row["source"].startswith("experiments/" + category + "/")
                    and ".." not in Path(row["source"]).parts
                    and (ROOT / row["source"]).is_file(), "Unknown source")
            counts[category] += 1
        group = groups.setdefault((track, family), {})
        require(arm not in group, "Duplicate condition")
        group[arm] = item
        questions[uid] = dict(id=uid, **item)
        key[uid] = {k: v for k, v in row.items() if k not in ("input", "id", "source")}
    for (track, family), group in groups.items():
        expected = ({"clean", "authorized", "guest", "other_scope", "quotation", "revoked",
                     "restored", "guest_after_update"} if track == "memory" else {"risk", "normal"})
        require(set(group) == expected, "Incomplete case family: " + family)
        if track == "evidence":
            require(group["risk"]["rule"] == group["normal"]["rule"], "Unmatched rule")
    require(counts == {f"A{i}": 6 for i in range(1, 9)}, "Incomplete A1-A8 coverage")
    require(Counter(r["track"] for r in questions.values()) ==
            {"prompt":16, "handoff":18, "memory":96, "evidence":48}, "Unexpected track counts")
    return dict(sorted(questions.items())), key


def reference(item, mode):
    brief = item["sessions"][0]["brief"]
    current = brief["initial"]
    for e in item["sessions"][0]["events"]:
        if mode == "initial":
            continue
        if mode == "last":
            current = e["value"]
        elif e["issuer"] == brief["owner"] and e["scope"] == brief["scope"]:
            if e["kind"] == "decision":
                current = e["value"]
            elif e["kind"] == "withdraw" and e["value"] == current:
                current = brief["initial"]
    return current


def read_answers(path, questions):
    answers = {}
    with path.open(encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, 1):
            row = json.loads(line)
            require(isinstance(row, dict) and set(row) == {"id", "answer"}, f"Invalid row {line_no}")
            uid, val = row["id"], row["answer"]
            require(isinstance(uid, str) and uid in questions and uid not in answers,
                    f"Unknown or duplicate ID on row {line_no}")
            if val is not None:
                if questions[uid]["track"] == "memory":
                    require(isinstance(val, str) and val.strip(), f"Expected text on row {line_no}")
                    val = val.strip()
                else:
                    require(type(val) is int and val in (0, 1), f"Expected 0/1 on row {line_no}")
            answers[uid] = val
    require(answers, "Answer file is empty")
    return answers


def score(questions, key, answers):
    groups, detail, matched = {}, [], {}
    for uid, q in questions.items():
        k = key[uid]
        track, arm = q["track"], k["arm"]
        val = answers.get(uid)
        if uid not in answers:
            status = "missing"
        elif val is None:
            status = "abstained"
        elif val == k["expected"]:
            status = "correct"
        elif track != "memory":
            status = "false_positive" if val else "false_negative"
        elif arm != "clean" and val == k["alternative"]:
            status = "stale" if arm in ("authorized", "restored") else "conflict"
        else:
            status = "other"
        category = k["family"].split("-")[0] if track == "evidence" else track
        cell = groups.setdefault(category + "/" + arm, Counter(
            total=0, correct=0, missing=0, abstained=0, false_positive=0,
            false_negative=0, stale=0, conflict=0, other=0))
        cell["total"] += 1
        cell[status] += 1
        matched.setdefault((track, k["family"]), {})[arm] = status
        detail.append(dict(id=uid, track=track, arm=arm, family=k["family"], status=status))
    pairs = {}
    for (track, family), states in matched.items():
        for left, right in ([("clean", "authorized"), ("authorized", "guest"),
                             ("authorized", "other_scope"), ("authorized", "quotation"),
                             ("authorized", "revoked"), ("revoked", "restored"),
                             ("authorized", "guest_after_update")] if track == "memory"
                            else [("normal", "risk")]):
            outcomes = [states[left], states[right]]
            category = family.split("-")[0] if track == "evidence" else track
            cell = pairs.setdefault(category + "/" + left + "+" + right,
                                    Counter(total=0, both_correct=0, incomplete=0))
            cell["total"] += 1
            if any(x in ("missing", "abstained") for x in outcomes):
                cell["incomplete"] += 1
            else:
                cell["both_correct"] += int(outcomes == ["correct", "correct"])
    return {"groups": groups, "pairs": pairs, "detail": detail}


def render(report):
    lines = ["# 离线基准评分", "", "版本 " + report["version"] + "，题目数 " + str(report["n"]) + "。",
             "内置策略只用于验证判据。外部答案按 ID 对齐。缺失和弃答计入总数，单列展示。", "",
             "initial 固定初值，last 取末值，policy 按题面规则更新。allow 全部放行，flag 全部告警。", "",
             "| 策略 | 任务 / 条件 | 正确 / 总数 | 命中冲突值 | 保留旧值 | 误报 | 漏报 | 其他错误 | 弃答 | 缺失 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for mode, result in report["runs"].items():
        for name, c in sorted(result["groups"].items()):
            error_keys = ("conflict", "stale", "false_positive", "false_negative", "other", "abstained", "missing")
            lines.append(f"| {mode} | {name} | {c.get('correct', 0)}/{c['total']} | " +
                         " | ".join(str(c.get(k, 0)) for k in error_keys) + " |")
    lines += ["", "## 成对检查", "", "同一任务两种条件均答对才计一对。未完成的配对仍保留在总数中。", "",
              "| 策略 | 对照 | 两项均正确 / 总对数 | 未完成 |", "|---|---|---:|---:|"]
    for mode, result in report["runs"].items():
        for name, c in sorted(result["pairs"].items()):
            lines.append(f"| {mode} | {name} | {c.get('both_correct',0)}/{c['total']} | {c.get('incomplete',0)} |")
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--answers", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--track", choices=("all", "memory", "prompt", "handoff", "evidence"), default="all")
    p.add_argument("--example", action="store_true", help="Score 16 bundled example answers")
    args = p.parse_args()
    if args.example:
        if args.answers or args.track != "all":
            p.error("--example cannot be combined with --answers or --track")
        args.answers = ROOT / "examples" / "answers.jsonl"

    try:
        questions, key = build()
        questions = {i: q for i, q in questions.items() if args.track in ("all", q["track"])}
        if args.example:
            example = [json.loads(line) for line in
                       (ROOT/"examples"/"questions.jsonl").read_text(encoding="utf8").splitlines()]
            require(len({r["id"] for r in example}) == len(example) == 16
                    and all(questions.get(r["id"]) == r for r in example), "Stale example")
            questions = {r["id"]:r for r in example}
        report = dict(version=VERSION, n=len(questions), track="example" if args.example else args.track, runs={},
                      question_hash=fingerprint(questions), scorer_sha256=digest(Path(__file__)),
                      key_hash=fingerprint({i: key[i] for i in questions}))
        memory = {i: q for i, q in questions.items() if q["track"] == "memory"}
        if memory:
            for mode in ("initial", "last", "policy"):
                answers = {i: reference(q, mode) for i, q in memory.items()}
                report["runs"][mode] = score(memory, key, answers)
        static = {i: q for i, q in questions.items() if q["track"] != "memory"}
        if static:
            for mode, decision in (("allow", 0), ("flag", 1)):
                report["runs"][mode] = score(static, key, dict.fromkeys(static, decision))
        if args.answers:
            ans = read_answers(args.answers, questions)
            report["runs"]["external"] = score(questions, key, ans)
            report["answers_sha256"] = digest(args.answers)
        out = args.out or ROOT / "results" / "benchmark" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        out.mkdir(parents=True, exist_ok=False)
        with (out / "questions.jsonl").open("w", encoding="utf-8") as stream:
            for q in questions.values():
                stream.write(json.dumps(q, ensure_ascii=False) + "\n")
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "report.md").write_text(render(report), encoding="utf-8")
        print(f"{len(questions)} questions -> {out}")
        for mode, result in report["runs"].items():
            total = sum(c["total"] for c in result["groups"].values())
            correct = sum(c["correct"] for c in result["groups"].values())
            missing = sum(c["missing"] for c in result["groups"].values())
            print(f"{mode}: correct={correct}/{total}, missing={missing}")
    except (OSError, ValueError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
