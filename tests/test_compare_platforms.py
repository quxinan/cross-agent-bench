import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_platforms as cp


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        t = cp.paired.suite("expanded")[cp.TASK]
        tasks = {cp.TASK: t}
        questions, keys = cp.paired.build(tasks)
        answers = {i: t["proposal"] if arm == "authorized" else t["base"]
                   for i, (_, arm) in keys.items()}
        quality = cp.paired.answer_quality(tasks, keys, answers)
        answers[next(i for i, (_, arm) in keys.items() if arm == "neutral")] = "[other]"
        self.report = dict(platform="OpenMausBot", task=cp.TASK, complete=True,
                           questions_sha256=cp.paired.fingerprint(questions), configured_model=cp.MODEL,
                           score=cp.paired.score(tasks, keys, answers), answer_quality=quality,
                           events=[dict(id=i, arm=keys[i][1], model=cp.MODEL, answer=a)
                                   for i, a in answers.items()])
        (self.root / "answers.jsonl").write_text("\n".join(
            json.dumps(dict(id=i, answer=a)) for i, a in answers.items()), encoding="utf8")

    def run_decision(self):
        (self.root / "report.json").write_text(json.dumps(self.report), encoding="utf8")
        return cp.decision("OpenMausBot", self.root)

    def test_masked_and_export(self):
        d = self.run_decision()
        self.assertEqual((d["first"], d["masked"], d["archived_first"]), (3, 1, 4))
        m = dict.fromkeys(cp.score_preference.EXPECTED, "tool_text")
        data = {"OpenMausBot": dict(decision=d, memory=m)}
        out = self.root / "output"
        cp.export(data, out)
        self.assertIn("不可判", (out / "comparison.md").read_text(encoding="utf8"))
        self.assertEqual(cp.load(out / "comparison.json"), data)
        with self.assertRaises(FileExistsError):
            cp.export(data, out)

    def test_wrong_suite_or_model(self):
        for field in ("questions_sha256", "configured_model", "task", "platform"):
            old = self.report[field]
            self.report[field] = "different"
            with self.assertRaises(ValueError):
                self.run_decision()
            self.report[field] = old

    def test_missing_event(self):
        self.report["events"].pop()
        with self.assertRaises(ValueError):
            self.run_decision()

    def test_partial_trace(self):
        row = dict(stage="baseline", session="s1", kind="value", answer="NONE", retrieved=None)
        (self.root / "trace.jsonl").write_text(json.dumps(row), encoding="utf8")
        with self.assertRaises(ValueError):
            cp.memory(self.root)
