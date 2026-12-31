from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_expanded as v
import import_hermes_choices as imp


class ArchiveChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        questions, _ = imp.paired.build(imp.paired.suite("expanded"))
        self.rows = [dict(id=k, session=str(i), model="fiction", answer=item["initial"],
                          prompt_sha256=sha256(imp.prompt(item).encode()).hexdigest(),
                          platform="OpenMausBot", version="fixture",
                          evidence=dict(source="usage", tools=0, isolated_bot=str(i),
                                        before=dict(memory_files=0, bootstrap=False)))
                     for i, (k, item) in enumerate(questions.items())]
        (self.folder / "answers.jsonl").write_bytes(imp.convert(self.rows))
        self.source = self.folder / "responses"
        self.source.mkdir()
        for i, row in enumerate(self.rows):
            (self.source / f"{i}.json").write_bytes(json.dumps(row).encode())

    def check(self):
        (self.source / "0.json").write_bytes(json.dumps(self.rows[0]).encode())
        return v.check_export(self.folder, "OpenMausBot")

    def test_valid(self):
        self.assertEqual(self.check()["unique_sessions"], 192)

    def test_fail_closed(self):
        for field, value in [("tools", 1), ("tools", False), ("isolated_bot", "shared"),
                             ("before", {"memory_files": 1, "bootstrap": False})]:
            with self.subTest(field=field):
                old = self.rows[0]["evidence"][field]
                self.rows[0]["evidence"][field] = value
                with self.assertRaises(ValueError):
                    self.check()
                self.rows[0]["evidence"][field] = old
        self.rows[0]["session"] = self.rows[1]["session"]
        with self.assertRaises(ValueError):
            self.check()
