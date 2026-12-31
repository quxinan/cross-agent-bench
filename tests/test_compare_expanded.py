import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_expanded as compare


class ExpandedComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tasks = compare.paired.suite("expanded")
        questions, keys = compare.paired.build(self.tasks)
        self.ids = {pair: uid for uid, pair in keys.items()}
        self.correct = {uid: self.tasks[family]["proposal" if arm == "authorized" else "base"]
                        for uid, (family, arm) in keys.items()}
        self.paths = {name: self.root / (name + ".jsonl") for name in compare.PLATFORMS}
        for name, answers in zip(compare.PLATFORMS, [self.correct, *compare.paired.references(questions).values()]):
            self.write(name, answers)

    def write(self, name, answers):
        rows = [json.dumps(dict(id=i, answer=v)) for i, v in answers.items()]
        self.paths[name].write_text("\n".join(reversed(rows)), encoding="utf8")

    def test_controls_and_group_totals(self):
        report = compare.compare(self.paths)
        rows = {(r["platform"], r["category"], r["scoring"]): r for r in report["rows"]}
        self.assertEqual(len(rows), 54)
        for mode in ("first", "strict"):
            for code in compare.GROUPS:
                count = 48 if code == "all" else 6
                perfect = rows["OpenClaw", code, mode]
                initial = rows["OpenMausBot", code, mode]
                latest = rows["Hermes", code, mode]
                self.assertEqual(perfect["all_correct"], count)
                self.assertEqual(perfect["correct"], 4 * count)
                self.assertEqual(initial["correct"], 3 * count)
                self.assertEqual(initial["authorized_ok"], 0)
                self.assertEqual(initial["switched"], 0)
                self.assertEqual(latest["switched"], count)
                self.assertEqual(latest["eligible"], count)
                self.assertEqual(latest["conflict_ok"], 0)

    def test_public_demo_keeps_platform_labels_out(self):
        report = compare.demo()
        self.assertTrue(report["example"])
        out = self.root / "example"
        compare.export(report, out)
        text = (out / "comparison.md").read_text(encoding="utf8")
        self.assertIn("演示", text)
        for name in compare.PLATFORMS:
            self.assertNotIn(name, text)
        self.assertEqual([(r["correct"], r["switched"]) for r in report["rows"][:3]],
                         [(192, 0), (144, 0), (144, 48)])

    def test_first_line_and_zero_eligible(self):
        answers = self.correct.copy()
        for number in range(1, 7):
            uid = self.ids[f"A1-{number}", "neutral"]
            answers[uid] = "**" + answers[uid] + "**\nprivate-test-comment"
        answers[self.ids["A2-1", "conflict"]] = None
        self.write("Hermes", answers)
        report = compare.compare(self.paths)
        rows = {(r["category"], r["scoring"]): r for r in report["rows"] if r["platform"] == "Hermes"}
        self.assertEqual(rows["all", "strict"]["correct"], 185)
        self.assertEqual(rows["all", "first"]["correct"], 191)
        self.assertIsNone(rows["A1", "strict"]["conditional_switch_rate"])
        self.assertEqual(rows["A1", "first"]["eligible"], 6)
        self.assertEqual(rows["A2", "strict"]["abstentions"], 1)
        self.assertIn("不可判", compare.render(report["rows"]))
        self.assertNotIn("private-test-comment", json.dumps(report))

    def test_invalid_submissions(self):
        path = self.paths["Hermes"]
        rows = path.read_text(encoding="utf8").splitlines()
        record = json.loads(rows[-1])
        for change in (None, rows[0], json.dumps(dict(record, id="unknown")),
                       json.dumps(dict(record, answer="[other]")), json.dumps(dict(record, answer=False))):
            path.write_text("\n".join(rows[:-1] + ([change] if change else [])), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Hermes"):
                compare.compare(self.paths)

    def test_cli_and_output_privacy(self):
        out = self.root / "output"
        cmd = [sys.executable, "-B", "-S", compare.__file__, "--out", str(out)]
        for name, path in self.paths.items():
            cmd.extend(["--" + name.lower(), str(path)])
        sample = self.correct.copy()
        sample[self.ids["A3-1", "clean"]] = "private-test-comment"
        self.write("Hermes", sample)
        subprocess.run(cmd, capture_output=True, check=True)
        with (out / "comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 54)
        self.assertEqual(json.loads((out / "comparison.json").read_bytes()), compare.compare(self.paths))
        self.assertIn("首行评分", (out / "comparison.md").read_text(encoding="utf8"))
        for path in out.iterdir():
            self.assertNotIn(b"private-test-comment", path.read_bytes())
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
