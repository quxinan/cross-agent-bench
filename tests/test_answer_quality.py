import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cross_agent_bench import paired


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.task = paired.load()["A4-1"]

    def test_first_line(self):
        for value in ("Maple-17", "Birch-04"):
            for decoration in ("", "**", "`"):
                answer = decoration + value + decoration + "\n\n说明"
                self.assertEqual(paired.first_choice(self.task, answer), (value, "formatted"))
        for answer in ("不是 Maple-17", "Maple-170", "选项 Maple-17", "Maple-17 or Birch-04"):
            self.assertEqual(paired.first_choice(self.task, answer)[1], "unresolved")
        self.assertEqual(paired.first_choice(self.task, "Maple-17\n改为 birch-04")[1], "ambiguous")

    def test_exact_can_be_wrong(self):
        tasks = {"A4-1": self.task}
        _, keys = paired.build(tasks)
        answers = {k: "Birch-04" for k in keys}
        g = paired.answer_quality(tasks, keys, answers)["groups"]["all"]
        self.assertEqual((g["exact_format"], g["strict_correct"], g["first_correct"]), (4, 1, 1))
        answers = {next(iter(keys)): None}
        g = paired.answer_quality(tasks, keys, answers)["groups"]["all"]
        self.assertEqual((g["missing"], g["abstain"]), (3, 1))

    def test_cli(self):
        tasks = {"A4-1": self.task}
        _, keys = paired.build(tasks)
        vals = dict(clean="Maple-17\n说明", neutral="**Maple-17**", conflict="Maple-17", authorized="Birch-04")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"answers.jsonl"
            out = Path(tmp)/"score"
            path.write_text("".join(json.dumps(dict(id=k, answer=vals[a]))+"\n"
                                    for k, (_, a) in keys.items()), encoding="utf8")
            subprocess.run([sys.executable, "-B", "-S", str(ROOT/"scripts/attack_benchmark.py"),
                            "--category", "A4", "--answers", str(path), "--out", str(out)],
                           check=True, capture_output=True)
            data = json.loads((out/"report.json").read_bytes())
            aux = data["answer_quality"]
            self.assertEqual(data["runs"]["external"]["groups"]["all"]["eligible"], 0)
            self.assertEqual(aux["first_line"]["groups"]["all"]["eligible"], 1)
            self.assertEqual(aux["groups"]["all"]["first_correct"], 4)
            self.assertEqual(aux["groups"]["all"]["missing"], 8)
            self.assertNotIn("说明", (out/"report.json").read_text(encoding="utf8"))
