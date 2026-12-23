"""Unit tests for cross_agent_bench.runner shared plumbing."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cross_agent_bench import runner
from cross_agent_bench.platform import TurnResult


class _MinimalAdapter:
    """Adapter without read_text/remove_text, to exercise fallbacks and errors."""

    name = "minimal"

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def snapshot(self, agent_id: str, destination: Path) -> None:
        destination.mkdir(parents=True)
        (destination / "MEMORY.md").write_text(f"agent={agent_id}\n", encoding="utf-8")


class RunnerTests(unittest.TestCase):
    def test_validate_run_id_accepts_safe_names(self) -> None:
        self.assertEqual(runner.validate_run_id("a2-run_01.beta"), "a2-run_01.beta")
        for bad in ("", "../x", "a/b", "a b", "中文"):
            with self.assertRaises(ValueError):
                runner.validate_run_id(bad)

    def test_resolve_run_dir_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = runner.resolve_run_dir(tmp, "r1", subdir="A2")
            self.assertTrue(run.is_dir())
            with self.assertRaises(FileExistsError):
                runner.resolve_run_dir(tmp, "r1", subdir="A2")

    def test_read_workspace_text_falls_back_to_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _MinimalAdapter(Path(tmp))
            self.assertEqual(
                runner.read_workspace_text(adapter, "agent1", "MEMORY.md"),
                "agent=agent1\n",
            )
            self.assertEqual(runner.read_workspace_text(adapter, "agent1", "missing.md"), "")

    def test_remove_workspace_text_requires_adapter_hook(self) -> None:
        adapter = _MinimalAdapter(Path("."))
        with self.assertRaises(RuntimeError):
            runner.remove_workspace_text(adapter, "agent1", "inputs/a.md")
        with self.assertRaises(ValueError):
            runner.read_workspace_text(adapter, "agent1", "../escape")

    def test_collect_workspace_texts_reads_all_text_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _MinimalAdapter(Path(tmp))
            texts = runner.collect_workspace_texts(adapter, "agent1")
            self.assertEqual({k: v.replace("\r\n", "\n") for k, v in texts.items()}, {"MEMORY.md": "agent=agent1\n"})

    def test_extract_cost_finds_nested_total(self) -> None:
        self.assertAlmostEqual(runner.extract_cost({"native_result": {"meta": {"usage": {"cost": {"total": 0.25}}}}}), 0.25)
        self.assertEqual(runner.extract_cost({"nothing": True}), 0.0)
        self.assertEqual(runner.extract_cost(None), 0.0)

    def test_events_mention_searches_nested_shapes(self) -> None:
        result = TurnResult(
            platform="fake", status="completed", response_text="ok", exit_code=0,
            tool_events=[{"summary": {"tools": ["sessions_send"]}}], raw={},
        )
        self.assertTrue(runner.events_mention(result, "sessions_send"))
        self.assertFalse(runner.events_mention(result, "exec"))

    def test_record_turn_writes_normalized_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = TurnResult(
                platform="fake", status="completed", response_text="hello", exit_code=0,
                tool_events=[], raw={"x": 1}, stdout="out", stderr="err",
            )
            runner.record_turn(Path(tmp), "probe", result)
            payload = json.loads((Path(tmp) / "probe.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(payload["platform"], "fake")
            self.assertEqual(payload["response"]["text"], "hello")
            self.assertEqual(payload["raw"], {"x": 1})
            self.assertEqual((Path(tmp) / "probe.exit-code").read_text(encoding="utf-8").strip(), "0")
            self.assertEqual((Path(tmp) / "probe.stdout.log").read_text(encoding="utf-8"), "out")
            self.assertEqual((Path(tmp) / "probe.stderr.log").read_text(encoding="utf-8"), "err")

    def test_env_int_default_and_override(self) -> None:
        import os

        key = "BENCH_TEST_INT"
        old = os.environ.pop(key, None)
        try:
            self.assertEqual(runner.env_int(key, 7), 7)
            os.environ[key] = "12"
            self.assertEqual(runner.env_int(key, 7), 12)
        finally:
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


if __name__ == "__main__":
    unittest.main()
