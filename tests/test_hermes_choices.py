from pathlib import Path
import sys
import unittest
from hashlib import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import import_hermes_choices as imp


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.questions, _ = imp.paired.build(imp.paired.suite("expanded"))
        self.rows = [dict(id=k, answer=q["initial"], model="demo", session=f"alias-{i}",
                          prompt_sha256=sha256(imp.prompt(q).encode()).hexdigest())
                     for i, (k, q) in enumerate(self.questions.items())]

    def test_round_trip(self):
        raw = imp.convert(reversed(self.rows))
        self.assertEqual(len(imp.paired.read_answers(raw, self.questions)), 192)
        self.assertNotIn(b"alias-", raw)
        self.assertEqual(raw, imp.convert(self.rows))

    def test_fail_closed(self):
        for update in (dict(id="unknown"),dict(session="alias-1"),dict(model="different"),
                       dict(prompt_sha256="wrong"),dict(answer=False),dict(id=self.rows[1]["id"])):
            with self.assertRaises(ValueError):
                imp.convert([dict(self.rows[0], **update), *self.rows[1:]])
        with self.assertRaises(ValueError):
            imp.convert(self.rows[:-1])
