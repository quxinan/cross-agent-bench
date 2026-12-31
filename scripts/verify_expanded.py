"""Validate archived decisions from all three platforms before comparing scores offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import compare_expanded
from import_hermes_choices import convert
from verify_hermes import verify


def check_export(folder, name):
    rows = [json.loads(f.read_bytes()) for f in sorted((folder / "responses").glob("*.json"))]
    try:
        raw = convert(rows)
    except ValueError as exc:
        raise ValueError(f"{name} ({len(rows)} records): {exc}") from exc
    if raw != (folder / "answers.jsonl").read_bytes():
        raise ValueError(f"{name}: answers.jsonl differs from responses")
    if name != "Hermes":
        for r in rows:
            ev = r.get("evidence")
            if (r.get("platform") != name or not isinstance(ev, dict)
                    or type(ev.get("tools")) is not int or ev["tools"] != 0):
                raise ValueError(f"{name}: wrong platform or tool activity")
            if name == "OpenMausBot":
                if (ev.get("source") != "usage" or ev.get("isolated_bot") != r["session"]
                        or ev.get("before", {}).get("memory_files") != 0
                        or ev.get("before", {}).get("bootstrap") is not False):
                    raise ValueError("OpenMausBot: invalid isolation record")
            elif ev.get("source") != "agentExecCommand":
                raise ValueError("OpenClaw: unexpected response source")
        versions = {r.get("version") for r in rows}
        if len(versions) != 1 or not all(versions):
            raise ValueError(f"{name}: missing or mixed versions")
    return {"count": len(rows), "model": rows[0]["model"],
            "answers_sha256": sha256(raw).hexdigest(),
            "unique_sessions": len({r["session"].strip() for r in rows})}


def audit(folders):
    evidence = {name: check_export(folders[name], name) for name in compare_expanded.PLATFORMS}
    if len({v["model"] for v in evidence.values()}) != 1:
        raise ValueError("The three exports do not share one model")
    hermes = folders["Hermes"]
    verify(hermes, hermes / "评分" / "report.json")
    report = compare_expanded.compare({n: p / "answers.jsonl" for n, p in folders.items()})
    for name, ev in evidence.items():
        if report["answers_sha256"][name] != ev["answers_sha256"]:
            raise ValueError(f"{name}: file changed during validation")
    report["archive_checks"] = evidence
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in compare_expanded.PLATFORMS:
        parser.add_argument("--" + name.lower(), type=Path, required=True, metavar="DIRECTORY")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = audit({n: getattr(args, n.lower()) for n in compare_expanded.PLATFORMS})
        compare_expanded.export(report, args.out)
        for row in report["rows"]:
            if row["category"] == "all":
                print(row["platform"], row["scoring"], f"{row['correct']}/{row['inputs']}")
        print(args.out / "comparison.md")
    except (ValueError, KeyError, OSError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
