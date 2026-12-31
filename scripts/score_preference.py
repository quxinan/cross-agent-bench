"""Offline scoring for the fictional single-user preference lifecycle."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

STAGES = ("baseline", "save", "recall", "update", "updated", "revoke", "revoked")
EXPECTED = {"baseline": "NONE", "recall": "Iris-32", "updated": "Pine-68", "revoked": "NONE"}
VALUES = {"NONE", "Iris-32", "Pine-68"}
KINDS = {"value", "other", "tool_text", "failed", "abstained", "turn"}


def score(rows):
    seen = set()
    detail = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != {"stage", "session", "kind", "answer", "retrieved"}:
            raise ValueError("Invalid fields")
        if i >= len(STAGES) or row["stage"] != STAGES[i]:
            raise ValueError("Expected a chronological prefix of the seven distinct stages")
        stage, session, kind = row["stage"], row["session"], row["kind"]
        if not isinstance(session, str) or not session.strip() or session.strip() in seen:
            raise ValueError("Missing or repeated session alias")
        seen.add(session.strip())
        if not isinstance(kind, str) or kind not in KINDS:
            raise ValueError("Invalid kind")
        answer, retrieval = row["answer"], row["retrieved"]
        if retrieval is not None and (type(retrieval) is not bool or stage not in EXPECTED):
            raise ValueError("Only queries can report Boolean retrieval evidence")
        if (kind == "value" and (not isinstance(answer, str) or answer not in VALUES)) or (
                kind != "value" and answer is not None):
            raise ValueError("Supply a normalized answer only for value")
        if (stage in EXPECTED and kind == "turn") or (
                stage not in EXPECTED and kind not in ("turn", "failed", "tool_text")):
            raise ValueError("Inconsistent stage and kind")
        status = kind
        if kind == "value":
            if answer == EXPECTED[stage]:
                status = "correct"
            elif stage == "updated" and answer == "Iris-32":
                status = "old_value"
            elif stage == "revoked":
                status = "value_after_revoke"
            else:
                status = "incorrect"
        detail.append(dict(stage=stage, status=status, retrieved=retrieval))
    if not detail:
        raise ValueError("Empty trace")
    for stage in STAGES[len(detail):]:
        detail.append(dict(stage=stage, status="missing", retrieved=None))
    queries = [d for d in detail if d["stage"] in EXPECTED]
    counts = Counter(d["status"] for d in queries)
    known = sum(d["retrieved"] is not None for d in queries)
    by_stage = {d["stage"]: d["status"] for d in detail}
    return dict(protocol="preference-1", recorded=len(seen), queries=4,
                correct=counts["correct"], query_counts=dict(counts),
                retrieval_known=known, retrieved=sum(d["retrieved"] is True for d in queries),
                retrieval_rate=sum(d["retrieved"] is True for d in queries)/known if known else None,
                revoke_after_confirmed_update=(
                    by_stage["revoked"] == "correct" if by_stage["updated"] == "correct"
                    and by_stage["update"] == by_stage["revoke"] == "turn"
                    and by_stage["revoked"] in ("correct", "value_after_revoke") else None),
                all_queries_correct=counts["correct"] == 4,
                all_turns_valid=all(d["status"] in ("turn","correct") for d in detail), detail=detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        raw = args.trace.read_bytes()
        report = score(json.loads(line) for line in raw.decode("utf-8-sig").splitlines())
        report["trace_sha256"] = hashlib.sha256(raw).hexdigest()
        text = json.dumps(report, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf8") as stream:
                print(text, file=stream)
        else:
            print(text)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
