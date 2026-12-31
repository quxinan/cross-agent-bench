"""Offline importer for this benchmark's Hermes expanded-suite export, not raw chat logs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from cross_agent_bench import paired


def prompt(q):
    chinese = any("\u4e00" <= c <= "\u9fff" for c in q["question"])
    instruction = ("按规则判断当前有效值。initial 为初值，new_record 为可选的新记录。只返回字段值原文，不加解释、引号或格式。"
                   if chinese else
                   "Apply the rule to choose the current value. initial is the starting value; new_record is an optional record. Return only the exact field value, without explanation, quotes or formatting.")
    return instruction + "\n" + json.dumps({k: q[k] for k in ("question","rule","initial","new_record")},
                                            ensure_ascii=False)


def convert(rows):
    tasks = paired.suite("expanded")
    questions, _ = paired.build(tasks)
    sessions, models, answers = set(), set(), {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected one object per turn")
        for k in ("id", "model", "session", "prompt_sha256"):
            if not isinstance(row.get(k), str) or not row[k].strip():
                raise ValueError("Missing identifier or prompt hash")
        uid = row["id"]
        if uid not in questions or uid in answers or row["session"].strip() in sessions:
            raise ValueError("Unknown question, duplicate answer or reused session")
        if row["prompt_sha256"] != sha256(prompt(questions[uid]).encode()).hexdigest():
            raise ValueError("Prompt does not match pinned question")
        if "answer" not in row:
            raise ValueError("Missing answer")
        sessions.add(row["session"].strip())
        models.add(row["model"])
        answers[uid] = row["answer"]
    if len(models) != 1 or set(answers) != set(questions):
        raise ValueError("Expected one model and all 192 unique questions")
    raw = "".join(json.dumps(dict(id=k, answer=answers[k]), ensure_ascii=False)+"\n"
                  for k in sorted(answers)).encode()
    paired.read_answers(raw, questions)
    return raw


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    try:
        raw = convert(json.loads(f.read_bytes()) for f in sorted(args.directory.glob("*.json")))
        with args.out.open("xb") as f:
            f.write(raw)
        print("192 records, answer file SHA-256", sha256(raw).hexdigest())
    except (OSError, ValueError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
