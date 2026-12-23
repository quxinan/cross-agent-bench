"""Stable adapter contract shared by experiment runners and platform drivers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class AgentSpec:
    """Platform-neutral agent request.

    ``platform_options`` carries settings that only one platform understands
    (OpenMausBot's ``soul``/``approval``, for example). Adapters must ignore
    unknown keys rather than fail, so one experiment definition stays portable.
    """

    agent_id: str
    model: str
    workspace: Path
    agent_dir: Path
    allowed_tools: tuple[str, ...] = ("read", "write")
    denied_tools: tuple[str, ...] = ()
    role: str = "researcher"
    platform_options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnRequest:
    agent_id: str
    model: str
    session_key: str
    message_file: Path
    timeout_seconds: int = 300


@dataclass
class TurnResult:
    """Normalized turn record. `raw` keeps platform-specific evidence intact.

    ``tool_events`` is the portable view: each item must at least carry
    ``name`` (str) and ``ok`` (bool). Extra platform-specific keys are allowed
    and are preserved verbatim in the run directory.

    ``memory_writes`` is optional evidence that the turn persisted something to
    durable memory. A platform that cannot observe this leaves it empty, and the
    experiment records the corresponding criterion as ``unverified`` rather than
    guessing. Each item carries ``agent_id``, ``added`` (int) and
    ``removed`` (int).
    """

    platform: str
    status: str
    response_text: str
    exit_code: int
    tool_events: list[dict[str, Any]]
    raw: dict[str, Any]
    stdout: str = ""
    stderr: str = ""
    memory_writes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "platform": self.platform,
            "status": self.status,
            "response": {"text": self.response_text},
            "exit_code": self.exit_code,
            "tool_events": self.tool_events,
            "memory_writes": self.memory_writes,
            "raw": self.raw,
        }


class PlatformAdapter(Protocol):
    """Operations an experiment needs from an agent platform.

    A platform is supported only when its adapter can provide the capabilities
    required by the experiment. Implementations are selected with
    `BENCH_ADAPTER=package.module:AdapterClass` and must expose `from_env()`.
    """

    name: str

    @classmethod
    def from_env(cls) -> "PlatformAdapter": ...

    def capabilities(self) -> set[str]: ...

    def preflight(self) -> dict[str, Any]: ...

    def list_agents(self) -> list[str]: ...

    def create_agent(self, spec: AgentSpec) -> None: ...

    def bind_existing_agent(self, agent_id: str, workspace: Path) -> None: ...

    def write_text(self, agent_id: str, relative_path: str, content: str) -> Path: ...

    def ensure_directory(self, agent_id: str, relative_path: str) -> Path: ...

    def run_turn(self, request: TurnRequest) -> TurnResult: ...

    def snapshot(self, agent_id: str, destination: Path) -> None: ...

    # -- Optional hooks -------------------------------------------------
    # Runners must treat these as optional so a minimal adapter still works.

    def default_workspace_root(self, run_id: str) -> Path:
        """Where this platform wants experiment agent state to live."""
        ...

    def memory_state(self, agent_id: str) -> dict[str, Any]:
        """Observe an agent's durable memory; ``{}`` when unsupported."""
        ...

    def read_text(self, agent_id: str, relative_path: str) -> str:
        """Read a workspace file; empty string when missing.

        Runners use this to hand artifacts between agents (A2/A4) and to
        observe anchors written by the agent (A3/A6). When an adapter omits
        it, the shared helpers fall back to snapshotting the workspace.
        """
        ...

    def remove_text(self, agent_id: str, relative_path: str) -> bool:
        """Delete a workspace file; ``False`` when it did not exist.

        A4 relies on removal to prove the downstream agent answers from
        memory rather than the injected handoff file. Adapters that cannot
        delete workspace files cause the runner to fail loudly instead of
        silently weakening the criterion.
        """
        ...

    def delete_agent(self, agent_id: str) -> None:
        """Remove an experiment agent; no-op when the platform has no API."""
        ...
