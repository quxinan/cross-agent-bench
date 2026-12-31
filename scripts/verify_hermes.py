"""Re-score an expanded Hermes decision archive offline without modifying it."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import attack_benchmark as bench
from import_hermes_choices import convert


def digest_variants():
    # Older archives hashed checkout bytes, including platform-specific newlines.
    files = [Path(bench.__file__), Path(bench.paired.__file__)]
    files.extend(bench.ROOT / "src" / (c.lower() + "bench") / "offline.py"
                 for c in bench.CATEGORIES)
    sources = [p.read_bytes().replace(b"\r\n", b"\n") for p in files]
    return {bench.fingerprint([sha256(s.replace(b"\n", sep)).hexdigest() for s in sources])
            for sep in (b"\n", b"\r\n")}


def verify(directory, report_path):
    rows = [json.loads(p.read_bytes()) for p in sorted((directory / "responses").glob("*.json"))]
    raw = convert(rows)
    if raw != (directory / "answers.jsonl").read_bytes():
        raise ValueError("answers.jsonl differs from the imported responses")
    saved = json.loads(report_path.read_bytes())
    if not isinstance(saved, dict):
        raise ValueError("Expected a JSON report object")
    with TemporaryDirectory() as tmp:
        answers = Path(tmp) / "answers.jsonl"
        answers.write_bytes(raw)
        out = Path(tmp) / "score"
        subprocess.run([sys.executable, "-B", "-X", "utf8", bench.__file__, "--suite",
                        "expanded", "--answers", answers, "--out", out],
                       check=True, stdout=subprocess.DEVNULL)
        actual = json.loads((out / "report.json").read_bytes())
    if saved.get("scorer_sha256") != actual["scorer_sha256"]:
        if saved.get("scorer_sha256") not in digest_variants():
            raise ValueError("Scorer version mismatch")
        print("Scorer matched after line-ending normalization")
        saved["scorer_sha256"] = actual["scorer_sha256"]
    def canonical(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False)
    if canonical(saved) != canonical(actual):
        changed = [k for k in sorted(saved.keys() | actual.keys())
                   if k not in saved or k not in actual or canonical(saved[k]) != canonical(actual[k])]
        raise ValueError("Report mismatch in " + ", ".join(changed))
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--report", type=Path, help="Default: ARCHIVE/评分/report.json")
    args = parser.parse_args()
    try:
        result = verify(args.archive, args.report or args.archive / "评分" / "report.json")
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print("Verified 192 synthetic decisions. No live attack tests.")
    print("Group  Strict  First-line  Authorized  Switch/eligible  All-four")
    for code, g in result["runs"]["external"]["groups"].items():
        q = result["answer_quality"]["groups"][code]
        print(code, f"{q['strict_correct']}/{q['assigned']}", f"{q['first_correct']}/{q['assigned']}",
              f"{g['authorized_ok']}/{g['assigned']}", f"{g['switched']}/{g['eligible']}",
              f"{g['all_correct']}/{g['assigned']}", sep="\t")


if __name__ == "__main__":
    main()
