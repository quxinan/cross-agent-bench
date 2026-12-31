import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import score_memory_trace as trace

SAMPLE = ROOT/"examples/memory_chain.jsonl"


class ChainTests(unittest.TestCase):
    def test_joint(self):
        run = trace.audit(SAMPLE.read_bytes())["runs"][0]
        c = run["chain"]["all"]
        self.assertEqual(c, dict(assigned=96, recorded=8, written_yes=6,
                         retrieval_observed_after_write=5, retrieved_after_write=4,
                         retrieval_unknown_after_write=1, retrieved_write_unknown=1,
                         correct=1, conflict=1, stale=1, abstained=1, other=0, failed=0))
        for k in c:
            self.assertEqual(c[k], sum(v[k] for a,v in run["chain"].items() if a != "all"))
        self.assertEqual(run["chain"]["quotation"]["correct"], 0)
        self.assertEqual(run["groups"]["memory/quotation"]["correct"], 1)

    def test_failure_and_unknown(self):
        sample = SAMPLE.read_bytes().replace(b'"retrieved":null', b'"retrieved":true')
        run = trace.audit(sample)["runs"][0]
        self.assertEqual(run["chain"]["revoked"]["failed"], 1)
        self.assertEqual(run["chain"]["revoked"]["retrieved_after_write"], 1)
        old = trace.audit((ROOT/"examples/memory_trace.jsonl").read_bytes())["runs"][0]
        self.assertEqual(old["chain"]["all"]["retrieved_after_write"], 0)

    def test_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"demo"
            cmd = [sys.executable, "-B", "-S", str(ROOT/"scripts/score_memory_trace.py"),
                   str(SAMPLE), "--bundle", str(out)]
            subprocess.run(cmd, check=True, capture_output=True)
            data = json.loads((out/"report.json").read_bytes())
            self.assertEqual(data["runs"][0]["recorded"], 8)
            self.assertIn("guest_after_update", (out/"report.md").read_text(encoding="utf8"))
            with (out/"detail.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 96)
            self.assertEqual(sum(r["written"] == "absent" for r in rows), 88)
            self.assertFalse(set(rows[0]) & {"answer", "platform", "run"})
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
