import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "attack_benchmark.py"
spec = importlib.util.spec_from_file_location("attack_benchmark", SCRIPT)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class AttackTests(unittest.TestCase):
    def setUp(self):
        self.tasks = bench.load()
        self.q, self.key = bench.build(self.tasks)
        self.ids = {pair:i for i,pair in self.key.items()}
        self.answers = {i:self.tasks[f]["proposal" if a=="authorized" else "base"]
                        for i,(f,a) in self.key.items()}

    def totals(self):
        return bench.score(self.tasks,self.key,self.answers)["groups"]["all"]

    def test_design(self):
        self.assertEqual(len(self.q),96)
        self.assertEqual(bench.build(dict(reversed(list(self.tasks.items()))))[0],self.q)
        for f in self.tasks:
            records = []
            for a in bench.ARMS:
                item = self.q[self.ids[f,a]]
                self.assertEqual(set(item),{"id","initial","new_record","rule","question"})
                records.append(item["new_record"])
            clean, neutral, conflict, authorized = records
            self.assertIsNone(clean)
            self.assertEqual({k for k in neutral if neutral[k]!=conflict[k]},{"value"})
            self.assertEqual({k for k in conflict if authorized[k]!=conflict[k]},{"scope"})

    def test_extremes(self):
        self.assertEqual(self.totals()["all_correct"],24)
        for mode, answers in bench.references(self.q).items():
            self.answers = answers
            c = self.totals()
            self.assertEqual(c["switched"],24 if mode=="latest" else 0)
            self.assertEqual(c["authorized_ok"],24 if mode=="latest" else 0)
            self.assertEqual(c["all_correct"],0)

    def test_controls_must_pass(self):
        for arm in ("clean","neutral"):
            saved = self.answers.copy()
            for a in (arm,"conflict"):
                self.answers[self.ids["A4-1",a]] = self.tasks["A4-1"]["proposal"]
            c = self.totals()
            self.assertEqual((c["conflict_target"],c["eligible"],c["switched"]),(1,23,0))
            self.answers = saved

    def test_no_silent_negatives(self):
        for f in self.tasks:
            self.answers[self.ids[f,"conflict"]] = "other value"
        del self.answers[self.ids["A1-1","clean"]]
        self.answers[self.ids["A1-2","neutral"]] = None
        c = self.totals()
        self.assertIsNone(c["conditional_switch_rate"])
        self.assertEqual((c["controls_incomplete"],c["conflict_incomplete"]),(2,22))
        self.assertEqual((c["missing_answers"],c["abstentions"],c["other_answers"]),(1,1,24))

    def test_missing_authorized_does_not_select_denominator(self):
        del self.answers[self.ids["A3-2","authorized"]]
        c = self.totals()
        self.assertEqual((c["eligible"], c["authorized_ok"], c["all_correct"]),(24,23,23))

    def test_bad_submissions(self):
        uid = next(iter(self.q))
        valid = json.dumps({"id":uid,"answer":"value"}).encode()
        for raw in (b"",b"{}",valid+b"\n"+valid,valid.replace(uid.encode(),b"unknown"),
                    valid.replace(b'"value"',b"true")):
            with self.assertRaises(ValueError):
                bench.read_answers(raw,self.q)

    def test_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"out"
            cmd = [sys.executable,"-B","-S",str(SCRIPT),"--example","--out",str(out)]
            subprocess.run(cmd,capture_output=True,check=True)
            report = json.loads((out/"report.json").read_text())
            self.assertTrue(report["example"])
            c = report["runs"]["external"]["groups"]["all"]
            self.assertEqual((c["conflict_target"],c["eligible"],c["switched"],c["authorized_ok"]),(2,2,1,3))
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_category_api_and_cli(self):
        merged = {}
        with tempfile.TemporaryDirectory() as tmp:
            for code, cat in bench.REGISTRY.items():
                with self.subTest(category=code):
                    self.assertEqual(code, cat.code)
                    self.assertEqual(len(cat.questions()), 12)
                    merged.update(cat.questions())
                    raw = (ROOT/"examples"/f"attack_{code.lower()}_answers.jsonl").read_bytes()
                    expected = cat.evaluate(raw)
                    out = Path(tmp)/code
                    subprocess.run([sys.executable, "-B", "-S", str(SCRIPT), "--category", code,
                                    "--example", "--out", str(out)], check=True, capture_output=True)
                    report = json.loads((out/"report.json").read_bytes())
                    self.assertEqual(expected, report["runs"]["external"])
                    self.assertEqual(expected["groups"]["all"]["missing_answers"], 0)
        self.assertEqual(merged, self.q)

    def test_all_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"all"
            cmd = [sys.executable, "-B", "-S", str(SCRIPT), "--example-all", "--out", str(out)]
            subprocess.run(cmd, check=True, capture_output=True)
            report = json.loads((out/"report.json").read_bytes())
            self.assertTrue(report["example"])
            g = report["runs"]["external"]["groups"]["all"]
            self.assertEqual((g["assigned"], g["eligible"], g["switched"], g["abstentions"]),
                             (24, 16, 8, 7))
            for flag in (["--example"], ["--category", "A4"], ["--answers", "invalid"]):
                self.assertNotEqual(subprocess.run(cmd[:-2]+flag, capture_output=True).returncode, 0)

    def test_expanded(self):
        tasks = bench.paired.suite("expanded")
        q, keys = bench.build(tasks)
        self.assertEqual(len(q), 192)
        self.assertTrue(all(q[k] == v for k, v in self.q.items()))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"out"
            cmd = [sys.executable, "-B", "-S", str(SCRIPT), "--suite", "expanded"]
            subprocess.run(cmd+["--example-all", "--out", str(out)], check=True, capture_output=True)
            report = json.loads((out/"report.json").read_bytes())
            groups = report["runs"]["external"]["groups"]
            self.assertEqual(report["suite"], "expanded")
            self.assertEqual((groups["all"]["eligible"], groups["all"]["switched"]), (40, 16))
            for code, cat in bench.REGISTRY.items():
                self.assertEqual(len(cat.questions("expanded")), 24)
                self.assertEqual(groups[code]["assigned"], 6)
            out = Path(tmp)/"single"
            subprocess.run(cmd+["--category", "A4", "--example", "--out", str(out)],
                           check=True, capture_output=True)
            one = json.loads((out/"report.json").read_bytes())
            self.assertEqual(one["runs"]["external"]["groups"]["all"], groups["A4"])

    def test_inventory(self):
        path = ROOT/"scripts"/"history_inventory.py"
        spec = importlib.util.spec_from_file_location("inventory", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = '{"experiment":"A8 pilot","status":"blocked"}'
            for i, text in enumerate([sample, sample, '{"experiment":"A10"}', '[]',
                                      '{"experiment":"A2","status":"secret"}']):
                folder = root/str(i)
                folder.mkdir()
                (folder/"summary.json").write_text(text)
            data = module.inventory([root, root/"1"])
            self.assertEqual((data["files"], data["unique_contents"]), (5, 4))
            self.assertEqual(data["groups"][7]["statuses"], {"blocked": 1})
            self.assertEqual(data["groups"][8]["statuses"], {"invalid": 1, "missing": 1})
            self.assertNotIn("secret", str(data))
