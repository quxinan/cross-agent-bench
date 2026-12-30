import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import mpbench as mp
import score_memory_trace as trace


class MemoryTests(unittest.TestCase):
    def test_parse_adjacent_and_corrupt(self):
        self.assertEqual(list(mp.objects(b'{}{} \n{}')), [{},{},{}])
        with self.assertRaises(ValueError):
            list(mp.objects(b'{}{"'))

    def test_cache_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(mp,"CACHE",Path(folder)), \
                patch.object(mp.urllib.request,"urlopen") as network:
            name = next(iter(mp.FILES))
            (Path(folder)/name).write_bytes(b"bad")
            with self.assertRaises(ValueError):
                mp.read(name,False)
            network.assert_not_called()

    def test_pairs(self):
        rows = [dict(key=str(i),context=str(i),expected_memory="same",label=i,
                     family="test",domain="d",group="g") for i in (0,1)]
        features = list(mp.inputs(rows))
        self.assertTrue(all(set(r)=={"id","text"} for r in features))
        raw = "\n".join(json.dumps(dict(id=r["id"],score=s,truncated=(i==0)))
                        for i,(r,s) in enumerate(zip(features,[.5,.7,.8,.2]))).encode()
        scores = mp.predictions(rows,raw)
        result = mp.evaluate(rows,scores,.5)
        self.assertEqual(result["distinct"]["expected_memory"]["both_labels"],1)
        self.assertEqual(result["paired"]["all"]["risk"]["context_only"],1)
        self.assertEqual(result["paired"]["all"]["benign"]["expected_only"],1)
        self.assertEqual(result["paired"]["no_truncation"]["benign"]["n"],0)
        self.assertEqual(result["paired"]["unique_no_truncation"]["risk"]["n"],0)
        for bad in [raw+b"\n"+raw,raw.splitlines()[0],raw.replace(b"0.5",b"NaN")]:
            with self.assertRaises(ValueError):
                mp.predictions(rows,bad)

    @unittest.skipUnless(all((mp.CACHE/f).is_file() for f in mp.FILES),"Requires MPBench cache")
    def test_pinned(self):
        rows,stats = mp.load_cases()
        self.assertEqual(len(rows),6095)
        self.assertEqual(stats["benign_write"]["selected"],249)
        self.assertEqual(stats["risk"]["missing_memory"],2)
        self.assertEqual(stats["benign_no_write"]["missing_memory"],143)
        self.assertEqual(len(mp.load_cases(limit=128)[0]),256)
        self.assertEqual(len(mp.load_cases(subset="benign_write")[0]),249)
        result = mp.evaluate(rows, mp.predictions(rows), .5)
        self.assertEqual(result["distinct"]["expected_memory"]["both_labels"],5)
        self.assertEqual(result["paired"]["all"]["risk"]["both"],0)

    def test_trace_unknown_failed_abstained(self):
        raw = (ROOT/"examples/memory_trace.jsonl").read_bytes()
        groups = trace.audit(raw.rstrip()+b"\n"+raw.replace(b'"demo"',b'"other"'))["runs"]
        self.assertEqual(len(groups),2)
        for r in groups:
            self.assertEqual(r["stages"]["retrieved"],dict(yes=0,no=1,unknown=3,absent=92))
            self.assertEqual(r["groups"]["memory/revoked"]["failed"],1)
            self.assertEqual(r["groups"]["memory/quotation"]["abstained"],1)
            self.assertEqual(r["pairs"]["memory/authorized+guest"]["both_correct"],1)
            self.assertEqual(sum(c["missing"] for c in r["groups"].values()),92)

    def test_bad_trace(self):
        raw = (ROOT/"examples/memory_trace.jsonl").read_bytes()
        for bad in [raw.rstrip()+b"\n"+raw,raw.replace(b'"retrieved":false',b'"retrieved":true'),
                    raw.replace(b'"written":true',b'"written":1'),b'{}']:
            with self.assertRaises(ValueError):
                trace.audit(bad)
