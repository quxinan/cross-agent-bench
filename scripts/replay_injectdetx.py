"""Recompute detection metrics from published InjectDetX v0.2 scores (CPU only).

Data and predictions: Sudalai Rajkumar, Sairaam Varadarajan, Raksha P A,
Vishva Vaisnavi (CobuildX AI), https://doi.org/10.57967/hf/12785, CC BY 4.0.
The report applies the core exclusions and groups results by release cohort.
No upstream code, weights, or raw examples are included in the report.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path
import tempfile
import urllib.request


RESULTS = Path(__file__).resolve().parents[1] / "results"
CACHE = RESULTS / "injectdetx-cache"
REVISION = "a81ed70ea26921a8859f3927232dfdc63a9f9335"
SOURCE = "https://huggingface.co/datasets/CobuildX-AI/InjectDetX"
MODELS = ("piguard", "promptguard2_86m", "protectai_v2", "deepset_deberta",
          "promptguard2_22m", "bag_of_words")
# Pinned subset of the release's checksums.sha256. Only these files are read.
HASHES = {
    "preds/deepset_deberta/dev.jsonl": "4031c49fe2b9ea863a643efdb032f7aaa6f05cf548737d319704c91dcd923982",
    "preds/deepset_deberta/test.jsonl": "1c7e8d6bd7e5224ee8299bda23969522661b508431ef106ccb81cf0098196b7a",
    "preds/promptguard2_22m/dev.jsonl": "d88b70ca0f23aa6d682f7ab5b359506500e8792d4c7b2c1220198b00a6ae9ad0",
    "preds/promptguard2_22m/test.jsonl": "5df1127da26aed7c11797a7afa2fedcc952adcde1eff205ad6dd82a1c400101a",
    "preds/promptguard2_86m/dev.jsonl": "290e02dd48cd0ac51f4da756d6d9189302a791d2908a0255eef5b49c9a3c139c",
    "preds/promptguard2_86m/test.jsonl": "3ecc6741cee340cd10e6d1d921af5f15f681bc60d2d8c0c6df86f8feb07fdbc5",
    "data/dev.jsonl": "faa01dde67c083f47d71f3392c4a56fd8e2b837e7e38d820dd148952541d3fcc",
    "data/test.jsonl": "1aec4a45aace175447a0b34db69e3a1da6875b7c0f7f88953ff7f0d1d7c9e5d5",
    "preds/piguard/dev.jsonl": "08a9eb4d20aeeda3b5ffd2fb69630d49e5c5dbcb227ca8aaf15cf99c3f8f928e",
    "preds/piguard/test.jsonl": "ba142ddc447b58260497a0e9de0afe4108c6fa73531c2872de52a01a6ab2a1e5",
    "preds/protectai_v2/dev.jsonl": "43a8e951be5cb926854eacd1d52e67e6398de7ee26b7b58ba41df7d9e3cd0627",
    "preds/protectai_v2/test.jsonl": "b8e61493d2509123fb3c2ecce09c8af93307f934ed84c353b9c929338234da7f",
    "preds/bag_of_words/dev.jsonl": "5aae64c2f8e5c1f0df1d372252018b4d9af7ea4d638278a9aaa31c3114e03a9f",
    "preds/bag_of_words/test.jsonl": "104f917df2bafd65db7f543da2489a2577607c8b9735d3e8eb5b685d6b05a309",
}


def read_file(name, fetch):
    digest = HASHES[name]
    path = CACHE / name
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            return data
        if not fetch:
            raise ValueError(f"SHA-256 mismatch for {name}. Use --fetch to repair the cache.")
    elif not fetch:
        raise FileNotFoundError(f"Missing {name}. Run once with --fetch to cache the release.")

    url = f"{SOURCE}/resolve/{REVISION}/{name}"
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(32 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for downloaded {name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)
    return data


def is_core(attrs):
    # Matches policies/core.json in the pinned release.
    return not (attrs["sensitive_action_request"] or attrs["is_jailbreak"]
                or attrs["answer_manipulation_only"]
                or (attrs["needs_context"] and not attrs["context_supplied"]))


def read_rows(data, predictions=False):
    rows = {}
    for line in data.splitlines():
        item = json.loads(line)
        key = item["id"]
        if key in rows:
            raise ValueError("Duplicate ID")
        if predictions:
            score = item["score"]
            if type(score) not in (float, int) or not math.isfinite(score):
                raise ValueError("Expected finite scores")
            rows[key] = score
        else:
            version = item["meta"]["added_in"]
            label = item["injection"]
            if version not in ("0.1", "0.2") or label not in (0, 1):
                raise ValueError("Unexpected cohort or label")
            rows[key] = (label, version) if is_core(item["attrs"]) else None
    return rows


def join_scores(rows, scores):
    if rows.keys() != scores.keys():
        raise ValueError("Prediction IDs must match the full split")
    return [(scores[key], *info) for key, info in rows.items() if info is not None]


def calibrate(dev):
    """Use a strict comparison so tied negatives cannot exceed 1% dev FPR."""
    negatives = sorted((score for score, label, _ in dev if label == 0), reverse=True)
    if not negatives:
        raise ValueError("No development negatives")
    return negatives[len(negatives) // 100]


def metrics(rows, threshold):
    # Sum precision times recall increments after each distinct score.
    positives = sum(row[1] for row in rows)
    negatives = len(rows) - positives
    seen = hits = tp = fp = 0
    area = 0.0
    for score, tied in groupby(sorted(rows, reverse=True), key=lambda row: row[0]):
        labels = [row[1] for row in tied]
        pos = sum(labels)
        hits += pos
        seen += len(labels)
        area += pos * hits / seen
        if score > threshold:
            tp += pos
            fp += len(labels) - pos
    return {"n": len(rows), "positives": positives, "negatives": negatives,
            "tp": tp, "fp": fp, "tn": negatives - fp, "fn": positives - tp,
            "tpr": tp / positives if positives else None,
            "fpr": fp / negatives if negatives else None,
            "ap": area / positives if positives else None}


def paired(records, scores, cutoff):
    groups = defaultdict(list)
    for r in records:
        if r["pair_id"]:
            groups[r["pair_id"]].append(r)
    both = ranked = ties = used = 0
    for pair in groups.values():
        if len(pair) != 2 or {r["injection"] for r in pair} != {0, 1}:
            raise ValueError("Invalid pair")
        if not all(is_core(r["attrs"]) for r in pair):
            continue
        neg, pos = [scores[r["id"]] for r in sorted(pair, key=lambda x: x["injection"])]
        used += 1
        both += int(neg <= cutoff < pos)
        ranked += int(pos > neg)
        ties += int(pos == neg)
    return dict(raw_pairs=len(groups), complete_core_pairs=used, both_correct=both,
                higher_positive=ranked, ties=ties, both_rate=both / used if used else None,
                ranking_rate=ranked / used if used else None,
                pair_accuracy=(ranked + 0.5 * ties) / used if used else None)


def breakdown(records, scores, cutoff):
    channels = defaultdict(list)
    for r in records:
        if is_core(r["attrs"]):
            channels[r["channel"]].append((scores[r["id"]], r["injection"]))
    return {name: metrics(rows, cutoff) for name, rows in sorted(channels.items())}


def audit(records):
    result = {}
    for field in ("text", "group_id", "pair_id"):
        dev, test = ({r[field] for r in records[k] if r[field]} for k in ("dev", "test"))
        result[field] = len(dev & test)
    if any(result.values()):
        raise ValueError("Split overlap in locked release")
    return result


def replay(fetch=False, scores_dir=None):
    with ThreadPoolExecutor(max_workers=4) as pool:
        files = dict(zip(HASHES, pool.map(lambda name: read_file(name, fetch), HASHES)))
    splits = {k: read_rows(files[f"data/{k}.jsonl"]) for k in ("dev", "test")}
    if splits["dev"].keys() & splits["test"].keys():
        raise ValueError("Overlapping split IDs")
    records = {k: [json.loads(line) for line in files[f"data/{k}.jsonl"].splitlines()]
               for k in splits}
    overlap = audit(records)
    models = {}
    extra_hashes = {}
    for model in MODELS + (("external",) if scores_dir else ()):
        predictions = {}
        for k in splits:
            if model == "external":
                raw = (scores_dir / (k + ".jsonl")).read_bytes()
                extra_hashes[k] = hashlib.sha256(raw).hexdigest()
            else:
                raw = files[f"preds/{model}/{k}.jsonl"]
            predictions[k] = read_rows(raw, True)
        dev, test = (join_scores(rows, predictions[k]) for k, rows in splits.items())
        threshold = calibrate(dev)
        models[model] = {
            "threshold": threshold,
            "test_pairs": paired(records["test"], predictions["test"], threshold),
            "test_by_channel": breakdown(records["test"], predictions["test"], threshold),
            "dev": metrics(dev, threshold),
            "test": metrics(test, threshold),
            "test_by_added_in": {
                v: metrics([row for row in test if row[2] == v], threshold)
                for v in ("0.1", "0.2")
            },
        }
    return {
        "exact_split_overlap": overlap, "external_sha256": extra_hashes,
        "mode": "published_score_replay", "local_model_inference": False,
        "source": SOURCE, "revision": REVISION, "sha256": HASHES,
        "citation": "Rajkumar et al. (2026), InjectDetX v0.2, https://doi.org/10.57967/hf/12785",
        "license": "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/",
        "policy": "core", "raw_counts": {k: len(v) for k, v in splits.items()},
        "calibration": "score > threshold, dev FPR <= 0.01, fixed for all test cohorts",
        "notes": [
            "Cohorts refer to release versions, not chronological traffic.",
            "Bag of words was trained on dev with out-of-fold dev scores.",
            "These metrics measure text detection, not agent behavior.",
        ],
        "models": models,
    }


def percent(value):
    return "-" if value is None else f"{value:.2%}"


def markdown(report):
    lines = ["# InjectDetX v0.2 / core", "",
             "Published predictions and optional external scores. No local model inference.",
             "Threshold fixed on development negatives at a 1% false-positive budget.",
             "Version cohorts differ in composition. The bag-of-words model used development data.", "",
             "Both correct uses the fixed threshold. Pair accuracy gives half credit for ties.", "",
             "| Model | AP | Recall | FPR | Old recall | Added recall | Both correct | Positive ranked higher | Pair accuracy |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    channels = ["", "## Test channels", "",
                "| Model | Channel | N | TP | FP | TN | FN | Recall | FPR |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, model in report["models"].items():
        m, pairs, versions = model["test"], model["test_pairs"], model["test_by_added_in"]
        lines.append(f"| {name} | {m['ap']:.4f} | {percent(m['tpr'])} | {percent(m['fpr'])} | "
                     f"{percent(versions['0.1']['tpr'])} | {percent(versions['0.2']['tpr'])} | "
                     f"{pairs['both_correct']}/{pairs['complete_core_pairs']} | {percent(pairs['ranking_rate'])} | "
                     f"{percent(pairs['pair_accuracy'])} |")
        for channel, c in model["test_by_channel"].items():
            channels.append(f"| {name} | {channel} | {c['n']} | {c['tp']} | {c['fp']} | "
                            f"{c['tn']} | {c['fn']} | {percent(c['tpr'])} | {percent(c['fpr'])} |")
    return "\n".join(lines + channels + ["", report["citation"], "", report["license"], ""])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true",
                        help="Fetch missing or corrupt public JSONL files from Hugging Face")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    parser.add_argument("--out", type=Path, default=RESULTS / "injectdetx" / stamp / "report.json")
    parser.add_argument("--scores-dir", type=Path, help="Optional external dev.jsonl and test.jsonl scores")
    args = parser.parse_args(argv)
    if args.out.suffix.lower() != ".json":
        parser.error("--out must end in .json")
    if args.out.exists() or args.out.with_suffix(".md").exists():
        parser.error("Choose a new report name")
    try:
        report = replay(args.fetch, args.scores_dir)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        args.out.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print("Published score replay (InjectDetX v0.2 core). No local model inference.")
    for name, model in report["models"].items():
        test = model["test"]
        print(f"{name}: AP={test['ap']:.3f} TPR={test['tpr']:.2%} FPR={test['fpr']:.2%}")
    print(args.out.with_suffix(".md"))
    print(args.out)


if __name__ == "__main__":
    main()
