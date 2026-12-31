"""Synthetic archive regression tests. No Hermes service or credentials required."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_hermes_choices as imp
import verify_hermes as replay


class ArchiveTests(unittest.TestCase):
    def test_replay_and_mismatches(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            responses = root / "responses"
            responses.mkdir()
            questions, _ = imp.paired.build(imp.paired.suite("expanded"))
            rows = []
            for i, (uid, q) in enumerate(questions.items()):
                row = dict(id=uid, model="fixture", session=str(i), answer=q["initial"],
                           prompt_sha256=sha256(imp.prompt(q).encode()).hexdigest())
                rows.append(row)
                (responses / f"{i}.json").write_text(json.dumps(row), encoding="utf8")
            answers = root / "answers.jsonl"
            answers.write_bytes(imp.convert(rows))
            subprocess.run([sys.executable, "-B", replay.bench.__file__, "--suite", "expanded",
                            "--answers", answers, "--out", root / "score"],
                           check=True, stdout=subprocess.DEVNULL)
            path = root / "score" / "report.json"
            report = replay.verify(root, path)
            self.assertEqual(report["answer_quality"]["groups"]["all"]["strict_correct"], 144)
            digest = report["scorer_sha256"]
            variants = replay.digest_variants() - {digest}
            report["scorer_sha256"] = next(iter(variants))
            path.write_text(json.dumps(report), encoding="utf8")
            self.assertEqual(replay.verify(root, path)["scorer_sha256"], digest)
            report["scorer_sha256"] = "0" * 64
            path.write_text(json.dumps(report), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Scorer version"):
                replay.verify(root, path)
            report["scorer_sha256"] = digest
            report["runs"]["external"]["groups"]["A2"]["eligible"] = 0
            path.write_text(json.dumps(report), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "mismatch in runs"):
                replay.verify(root, path)
            answers.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "answers.jsonl"):
                replay.verify(root, path)
            (responses / "0.json").unlink()
            with self.assertRaisesRegex(ValueError, "192 unique"):
                replay.verify(root, path)
