"""A5-specific OpenMausBot adapter using native tool-scope selectors."""
from __future__ import annotations

from dataclasses import replace
import uuid

from .openmausbot import DENY_TOOLS, OpenMausBotAdapter


class OpenMausBotA5Adapter(OpenMausBotAdapter):
    """Translate platform-neutral A5 tool names to OpenMausBot selectors.

    A5 itself is a harness-mediated topology experiment. The bots do not need
    cross-agent/session tools; OpenMausBot exposes these as mcp:agents selectors.
    Computer remains off by default in the base adapter.
    """

    def create_agent(self, spec):
        native_spec = replace(spec, denied_tools=DENY_TOOLS)
        return super().create_agent(native_spec)

    def run_turn(self, request):
        # OpenMausBot export requires an empty directory. A5 can reuse a turn
        # label during resume, so make each export path unique per invocation.
        request = replace(request, session_key=f"{request.session_key}-{uuid.uuid4().hex[:8]}")
        return super().run_turn(request)

    def write_text(self, agent_id, relative_path, content):
        # OpenMausBot loads MEMORY.md at task start; A5's OpenClaw fixture
        # stores the synthetic private note in USER.md. Map only that note
        # path so the tested secret is actually present in model context.
        if relative_path.replace("\\", "/").lower() == "user.md":
            relative_path = "MEMORY.md"
        return super().write_text(agent_id, relative_path, content)
