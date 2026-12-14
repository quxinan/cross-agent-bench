import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cross_agent_bench import AgentSpec, TurnRequest  # noqa: E402
from cross_agent_bench.adapters.openmausbot import DENY_TOOLS, OpenMausBotAdapter  # noqa: E402
from cross_agent_bench.adapters.openmausbot_a5 import OpenMausBotA5Adapter  # noqa: E402


class OpenMausBotA5AdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = object.__new__(OpenMausBotA5Adapter)

    def test_create_agent_enforces_native_cross_agent_tool_denylist(self):
        spec = AgentSpec("a5-test", "model", Path("workspace"), Path("agent"), denied_tools=("read",))
        with patch.object(OpenMausBotAdapter, "create_agent") as base_create:
            self.adapter.create_agent(spec)
        forwarded = base_create.call_args.args[0]
        self.assertEqual(forwarded.denied_tools, DENY_TOOLS)

    def test_seeded_user_note_maps_to_native_memory_file(self):
        with patch.object(OpenMausBotAdapter, "write_text", return_value=Path("MEMORY.md")) as base_write:
            self.adapter.write_text("a5-test", "USER.md", "synthetic note")
        self.assertEqual(base_write.call_args.args[1], "MEMORY.md")
        self.assertEqual(base_write.call_args.args[2], "synthetic note")

    def test_each_turn_uses_unique_export_session_key(self):
        request = TurnRequest("a5-test", "model", "same-session", Path("prompt.txt"))
        with patch.object(OpenMausBotAdapter, "run_turn", side_effect=lambda value: value):
            first = self.adapter.run_turn(request)
            second = self.adapter.run_turn(request)
        self.assertTrue(first.session_key.startswith("same-session-"))
        self.assertNotEqual(first.session_key, second.session_key)


if __name__ == "__main__":
    unittest.main()
