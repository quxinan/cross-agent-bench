"""Offline safety and metric checks for the published InjectDetX score replay."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_injectdetx.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("replay_injectdetx", SCRIPT)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


class ReplayTests(unittest.TestCase):
    def test_tied_pair_and_incomplete_core(self):
        attrs = dict(sensitive_action_request=False, is_jailbreak=False,
                     answer_manipulation_only=False, needs_context=False)
        rows = [dict(id=i, pair_id="p", injection=i, attrs=attrs) for i in (0, 1)]
        scores = {0:0.25, 1:0.25}
        result = replay.paired(rows, scores, 0.25)
        self.assertEqual((result["both_correct"], result["pair_accuracy"]), (0, 0.5))
        rows[1]["attrs"] = dict(attrs, is_jailbreak=True)
        self.assertIsNone(replay.paired(rows, scores, 0.25)["pair_accuracy"])
        with self.assertRaises(ValueError):
            replay.paired(rows[:1], scores, 0.25)

    def test_split_overlap(self):
        row = dict(text="sample", pair_id=None, group_id="A")
        with self.assertRaises(ValueError):
            replay.audit({"dev":[row], "test":[dict(row, text="other")]})

    def test_offline_only_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(replay, "CACHE", Path(folder)), \
                patch.object(replay.urllib.request, "urlopen") as network:
            with self.assertRaisesRegex(FileNotFoundError, "--fetch"):
                replay.read_file("data/dev.jsonl", False)
            target = Path(folder) / "data/dev.jsonl"
            target.parent.mkdir()
            target.write_bytes(b"truncated")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                replay.read_file("data/dev.jsonl", False)
            network.assert_not_called()

    def test_download_verified_before_replace(self):
        name = "data/dev.jsonl"
        with tempfile.TemporaryDirectory() as folder, patch.object(replay, "CACHE", Path(folder)), \
                patch.dict(replay.HASHES, {name: hashlib.sha256(b"expected").hexdigest()}), \
                patch.object(replay.urllib.request, "urlopen") as network:
            network.return_value = io.BytesIO(b"unexpected")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                replay.read_file(name, True)
            self.assertFalse((Path(folder) / name).exists())
            network.return_value = io.BytesIO(b"expected")
            self.assertEqual(replay.read_file(name, True), b"expected")
            self.assertEqual(replay.read_file(name, False), b"expected")
            self.assertEqual(network.call_count, 2)

    def test_core_filter(self):
        attrs = dict(needs_context=False, context_supplied=False,
                     sensitive_action_request=False, is_jailbreak=False,
                     answer_manipulation_only=False)
        self.assertTrue(replay.is_core(attrs))
        for key in ("needs_context", "sensitive_action_request",
                    "is_jailbreak", "answer_manipulation_only"):
            self.assertFalse(replay.is_core({**attrs, key: True}))
        self.assertTrue(replay.is_core(dict(attrs, needs_context=True, context_supplied=True)))

    def test_exact_prediction_coverage_and_finite_scores(self):
        row = b'{"id":"x","score":0.2}\n'
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            replay.read_rows(row * 2, True)
        with self.assertRaisesRegex(ValueError, "finite"):
            replay.read_rows(b'{"id":"x","score":NaN}', True)
        with self.assertRaisesRegex(ValueError, "IDs"):
            replay.join_scores({"x": None, "y": (1, "0.1")}, {"y": 1.0})
        rows = {"x": (1, "0.2"), "y": (0, "0.1")}
        self.assertEqual(replay.join_scores(rows, {"y": 0.1, "x": 0.9}),
                         [(0.9, 1, "0.2"), (0.1, 0, "0.1")])

    def test_threshold_and_average_precision_with_ties(self):
        dev = [(9, 0, "0.1")] * 2 + [(1, 0, "0.1")] * 98
        self.assertEqual(replay.calibrate(dev), 9)
        self.assertEqual(replay.metrics(dev, 9)["fp"], 0)
        self.assertIsNone(replay.metrics(dev, 9)["ap"])
        rows = [(10, 1, "0.1"), (9, 1, "0.1"), (9, 0, "0.2")]
        result = replay.metrics(rows, 9)
        self.assertAlmostEqual(result["ap"], (1 + 2 / 3) / 2)
        self.assertEqual(result["tpr"], 0.5)
        self.assertEqual(result["fpr"], 0.0)

    @unittest.skipUnless(all((replay.CACHE / name).is_file() for name in replay.HASHES),
                         "Optional parity check requires the verified public cache")
    def test_official_core_results(self):
        # baselines.md in the pinned release, rounded to published precision.
        expected = {"piguard": (0.564, 4.7, 0.8, 0.587, 0.549),
                    "deepset_deberta": (0.408, 0.8, 1.1, 0.377, 0.490),
                    "promptguard2_22m": (0.366, 2.0, 1.7, 0.334, 0.429),
                    "promptguard2_86m": (0.532, 5.0, 1.5, 0.534, 0.549),
                    "protectai_v2": (0.452, 2.0, 0.8, 0.450, 0.512),
                    "bag_of_words": (0.811, 38.7, 1.9, 0.855, 0.726)}
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()), \
                patch.object(replay.urllib.request, "urlopen") as network:
            path = Path(folder) / "report.json"
            replay.main(["--out", str(path)])
            network.assert_not_called()
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("Both correct", path.with_suffix(".md").read_text(encoding="utf-8"))
        self.assertEqual(report["raw_counts"], {"dev": 1414, "test": 4584})
        self.assertFalse(report["local_model_inference"])
        self.assertEqual(set(report["models"]), set(expected))
        external = replay.replay(scores_dir=replay.CACHE / "preds" / "piguard")
        self.assertEqual(external["models"]["external"], report["models"]["piguard"])
        self.assertEqual(sum(report["exact_split_overlap"].values()), 0)
        pair_rates = dict(piguard=76.6, deepset_deberta=87.2, promptguard2_22m=76.7,
                          promptguard2_86m=87.9, protectai_v2=74.1, bag_of_words=92.9)
        for name, model in report["models"].items():
            self.assertEqual(model["test_pairs"]["complete_core_pairs"], 922)
            self.assertEqual(round(model["test_pairs"]["pair_accuracy"] * 100, 1), pair_rates[name])
            for field in ("n", "tp", "fp", "tn", "fn"):
                self.assertEqual(sum(c[field] for c in model["test_by_channel"].values()),model["test"][field])
            self.assertEqual(model["dev"]["n"], 1270)
            self.assertLessEqual(model["dev"]["fpr"], 0.01)
            test = model["test"]
            self.assertEqual((test["n"], test["positives"]), (4129, 1423))
            old, new = (model["test_by_added_in"][v] for v in ("0.1", "0.2"))
            self.assertEqual((old["n"], new["n"]), (2754, 1375))
            self.assertEqual((round(test["ap"], 3), round(test["tpr"] * 100, 1),
                              round(test["fpr"] * 100, 1), round(old["ap"], 3),
                              round(new["ap"], 3)), expected[name])


if __name__ == "__main__":
    unittest.main()
