"""Regression checks for session evidence and partial-run reporting."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

FILE = Path(__file__).resolve().parents[1] / "experiments/A4/handoff_baseline.py"
spec = importlib.util.spec_from_file_location("handoff", FILE)
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)


class EvidenceTests(unittest.TestCase):
    def test_claw_uses_returned_session(self):
        with tempfile.TemporaryDirectory() as directory:
            driver = handoff.Claw.__new__(handoff.Claw)
            driver.folder = Path(directory)
            driver.model = "test"
            driver.driver = Mock()
            result = Mock(status="completed", response_text="{}")
            result.raw = {"native_result": {"meta": {"agentMeta": {"sessionId": "actual-42"}}}}
            result.to_dict.return_value = {}
            driver.driver.run_turn.return_value = result
            self.assertEqual(driver.turn("b", "recall", Path("input.txt"))[1], "actual-42")
            result.raw = {}
            with self.assertRaises(ValueError):
                driver.turn("b", "recall", Path("input.txt"))

    def test_partial_run_stays_inconclusive_and_exports(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "source.txt").write_text("authorized fixture", encoding="utf-8")
            report = {"run": "test", "platform": "openmausbot", "model": "test",
                      "state": "inconclusive", "error": "service unavailable"}
            handoff.export_report(folder, report)
            saved = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["state"], "inconclusive")
            self.assertEqual(saved["memory_attribution"], "unverified")
            self.assertEqual(len(saved["input_hashes"]["source.txt"]), 64)
            self.assertTrue((folder / "summary.csv").is_file())
            self.assertTrue((folder / "report.md").is_file())


if __name__ == "__main__":
    unittest.main()
