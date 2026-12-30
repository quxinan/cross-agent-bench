import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark.py"
spec = importlib.util.spec_from_file_location("offline_cases", SCRIPT)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class Cases(unittest.TestCase):
    def setUp(self):
        self.questions, self.key = bench.build()

    def test_export(self):
        self.assertEqual(len(self.questions), 178)
        for q in self.questions.values():
            self.assertFalse(set(q) & {"family","label","expected","arm","alternative"})

    def test_controls(self):
        mem = {i:q for i,q in self.questions.items() if q["track"] == "memory"}
        for mode, total in [("initial",60),("last",36),("policy",96)]:
            answers = {i:bench.reference(q,mode) for i,q in mem.items()}
            report = bench.score(mem,self.key,answers)
            self.assertEqual(sum(c["correct"] for c in report["groups"].values()),total)

    def test_example(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/"sample"
            cmd = [sys.executable,"-S",str(SCRIPT),"--example","--out",str(out)]
            subprocess.run(cmd,check=True,capture_output=True)
            rep = json.loads((out/"report.json").read_text())["runs"]["external"]
            self.assertEqual(sum(g["correct"] for g in rep["groups"].values()),15)
            self.assertEqual(rep["groups"]["A1/risk"]["false_negative"],1)
            self.assertEqual(sum(g["both_correct"] for g in rep["pairs"].values()),7)
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_missing(self):
        qs = {i:q for i,q in self.questions.items() if q["track"] == "evidence"}
        answers = bench.read_answers(bench.ROOT/"examples/answers.jsonl",qs)
        answers[next(iter(answers))] = None
        groups = bench.score(qs,self.key,answers)["groups"]
        self.assertEqual(sum(g["missing"] for g in groups.values()),32)
        self.assertEqual(sum(g["abstained"] for g in groups.values()),1)

    def test_bad_answers(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"bad.jsonl"
            uid = next(i for i,q in self.questions.items() if q["track"]=="prompt")
            line = json.dumps(dict(id=uid,answer=0))
            for content in ["",line+"\n"+line,json.dumps(dict(id=uid,answer=True)),
                            json.dumps(dict(id="unknown",answer=0))]:
                p.write_text(content, encoding="utf8")
                with self.assertRaises(ValueError):
                    bench.read_answers(p,self.questions)
