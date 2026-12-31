from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from score_preference import score


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in
                     (ROOT/"examples/preference.jsonl").read_bytes().splitlines()]

    def test_stale(self):
        result = score(self.rows)
        self.assertEqual(result["correct"], 3)
        self.assertEqual(result["query_counts"]["old_value"], 1)
        self.assertIsNone(result["revoke_after_confirmed_update"])
        self.assertEqual(result["retrieval_known"], 2)

    def test_revoked(self):
        self.rows[4]["answer"] = "Pine-68"
        self.assertTrue(score(self.rows)["revoke_after_confirmed_update"])
        self.rows[6]["answer"] = "Pine-68"
        result = score(self.rows)
        self.assertFalse(result["revoke_after_confirmed_update"])
        self.assertEqual(result["query_counts"]["value_after_revoke"], 1)

    def test_unknown(self):
        result = score(self.rows[:2])
        self.assertEqual(result["query_counts"]["missing"], 3)
        self.assertIsNone(result["retrieval_rate"])
        self.rows[2].update(kind="tool_text", answer=None, retrieved=None)
        self.assertEqual(score(self.rows)["query_counts"]["tool_text"], 1)

    def test_invalid(self):
        for change in (dict(session="demo-1"), dict(answer="x"), dict(retrieved=1),
                       dict(kind="turn"), dict(stage="updated")):
            rows = self.rows.copy()
            rows[2] = dict(rows[2], **change)
            with self.assertRaises(ValueError):
                score(rows)
        with self.assertRaises(ValueError):
            score([])
