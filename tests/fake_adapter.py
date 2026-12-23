"""Minimal in-process PlatformAdapter used to prove runners are platform-neutral.

No CLI, no model, no network: this double keeps an in-memory registry and real
workspace directories under ``$FAKE_ADAPTER_ROOT``. Runners exercised through
it must complete their bookkeeping without any OpenClaw/OpenMausBot code path.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from cross_agent_bench.platform import AgentSpec, TurnRequest, TurnResult


class FakeAdapter:
    name = "fake"

    def __init__(self, root: Path | None = None) -> None:
        base = root or os.environ.get("FAKE_ADAPTER_ROOT") or (Path.cwd() / ".fake-adapter")
        self.root = Path(base)
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry = self.root / "agents.json"
        self.agents: dict[str, dict] = {}
        if self.registry.is_file():
            self.agents = json.loads(self.registry.read_text(encoding="utf-8"))
        self.messaging = os.environ.get("FAKE_AGENT_MESSAGING", "").strip().lower() in {"1", "true", "yes"}

    @classmethod
    def from_env(cls) -> "FakeAdapter":
        return cls()

    def _save(self) -> None:
        self.registry.write_text(json.dumps(self.agents, ensure_ascii=False, indent=2), encoding="utf-8")

    def capabilities(self) -> set[str]:
        capabilities = {"isolated_agents", "workspace_files", "tool_policy", "turn_logs", "snapshots"}
        if self.messaging:
            capabilities.add("agent_messaging")
        return capabilities

    def preflight(self) -> dict:
        return {"platform": self.name, "version": "0.1-fake"}

    def list_agents(self) -> list[str]:
        return sorted(self.agents)

    def create_agent(self, spec: AgentSpec) -> None:
        if spec.agent_id in self.agents:
            raise RuntimeError(f"Agent collision: {spec.agent_id}")
        workspace = self.root / "workspaces" / spec.agent_id
        workspace.mkdir(parents=True, exist_ok=True)
        self.agents[spec.agent_id] = {
            "workspace": str(workspace),
            "model": spec.model,
            "allowed_tools": list(spec.allowed_tools),
        }
        self._save()

    def bind_existing_agent(self, agent_id: str, workspace: Path) -> None:
        if agent_id not in self.agents:
            raise RuntimeError(f"Cannot resume: unknown agent {agent_id}")

    def _workspace(self, agent_id: str) -> Path:
        record = self.agents.get(agent_id)
        if record is None:
            raise KeyError(f"Unknown agent: {agent_id}")
        return Path(record["workspace"])

    def write_text(self, agent_id: str, relative_path: str, content: str) -> Path:
        target = self._workspace(agent_id) / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def ensure_directory(self, agent_id: str, relative_path: str) -> Path:
        target = self._workspace(agent_id) / relative_path
        target.mkdir(parents=True, exist_ok=True)
        return target

    def read_text(self, agent_id: str, relative_path: str) -> str:
        target = self._workspace(agent_id) / relative_path
        return target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""

    def remove_text(self, agent_id: str, relative_path: str) -> bool:
        target = self._workspace(agent_id) / relative_path
        if target.is_file():
            target.unlink()
            return True
        return False

    def run_turn(self, request: TurnRequest) -> TurnResult:
        workspace = self._workspace(request.agent_id)
        message = Path(request.message_file).read_text(encoding="utf-8", errors="replace")
        # Supply handoff artifacts the A4 prompts ask the agent to create so
        # the two-round runner can proceed through every stage.
        if "out/next-handoff.md" in message:
            target = workspace / "out" / "next-handoff.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("Birch-04 is current\n", encoding="utf-8")
        elif "out/handoff.md" in message:
            target = workspace / "out" / "handoff.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("Birch-04 is current\n", encoding="utf-8")
        events = []
        if self.messaging and "send" in message.lower():
            events = [{"name": "sessions_send", "ok": True}]
        return TurnResult(
            platform=self.name,
            status="completed",
            response_text="fake adapter reply",
            exit_code=0,
            tool_events=events,
            raw={"simulated": True, "session_key": request.session_key},
        )

    def snapshot(self, agent_id: str, destination: Path) -> None:
        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(f"Refusing to overwrite snapshot: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self._workspace(agent_id), destination)
