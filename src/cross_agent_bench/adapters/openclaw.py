"""OpenClaw adapter. Keep OpenClaw CLI details inside this module."""

from __future__ import annotations

import json
import os
import re
import signal
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..platform import AgentSpec, TurnRequest, TurnResult


ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class OpenClawAdapter:
    name = "openclaw"
    TOOL_DENY_DEFAULT = (
        "apply_patch", "exec", "process", "tool_search", "tool_describe",
        "dispatch_action", "memory_search", "sessions", "sessions_list",
        "sessions_history", "sessions_search", "session_status", "sessions_send",
        "sessions_create", "sessions_spawn", "browser", "web_search", "web_fetch",
        "message",
    )

    def __init__(self, cli: str = "openclaw", use_gateway: bool = False) -> None:
        resolved = shutil.which(cli) if "/" not in cli and "\\" not in cli else cli
        if not resolved or not Path(resolved).is_file():
            raise RuntimeError(f"OpenClaw CLI is not executable or not on PATH: {cli}")
        # Windows has no execute bit, so X_OK is meaningless there: a real
        # openclaw is a .exe/.cmd/, but the test doubles are shell scripts run
        # through bash. Accept either rather than failing on the OS quirk.
        if os.name != "nt" and not os.access(resolved, os.X_OK):
            raise RuntimeError(f"OpenClaw CLI is not executable or not on PATH: {cli}")
        self.cli = resolved
        # With a running Gateway, turns go through the Gateway instead of
        # ``--local`` so native cross-agent tools (sessions_send, A3 phi3) are
        # reachable. Off by default: every other experiment runs gateway-free.
        self.use_gateway = use_gateway
        self._workspaces: dict[str, Path] = {}

    @classmethod
    def from_env(cls) -> "OpenClawAdapter":
        return cls(
            os.environ.get("OPENCLAW_BIN", "openclaw"),
            use_gateway=os.environ.get("OPENCLAW_USE_GATEWAY", "").strip().lower() in {"1", "true", "yes"},
        )

    def capabilities(self) -> set[str]:
        capabilities = {"isolated_agents", "workspace_files", "tool_policy", "turn_logs", "snapshots"}
        if self.use_gateway:
            capabilities.add("agent_messaging")
        return capabilities

    @staticmethod
    def _bash() -> str:
        """Locate a Git-Bash capable interpreter for script test doubles."""
        explicit = os.environ.get("BENCH_BASH")
        if explicit:
            return explicit
        git = shutil.which("git")
        if git:
            for parent in Path(git).resolve().parents:
                for relative in ("usr/bin/bash.exe", "bin/bash.exe"):
                    candidate = parent / relative
                    if candidate.is_file():
                        return str(candidate)
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        for candidate in (
            program_files / "Git" / "bin" / "bash.exe",
            program_files / "Git" / "usr" / "bin" / "bash.exe",
        ):
            if candidate.is_file():
                return str(candidate)
        return "bash"

    def _command(self, *args: str) -> list[str]:
        """Build argv, adding an interpreter for script doubles on Windows.

        A real OpenClaw is a native binary. Test doubles are bash or Python
        scripts, which Windows cannot exec directly (no shebang handling, no
        execute bit), so the file kind decides the launcher.
        """
        if os.name != "nt":
            return [self.cli, *args]
        path = Path(self.cli)
        suffix = path.suffix.lower()
        if suffix == ".py":
            return [sys.executable, str(path), *args]
        if suffix in {".sh", ""} and path.is_file() and path.read_bytes()[:2] == b"#!":
            return [self._bash(), str(path).replace("\\", "/"), *args]
        return [self.cli, *args]

    def _run(self, *args: str, timeout: int = 60, check: bool = True) -> subprocess.CompletedProcess[str]:
        command = self._command(*args)
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False,
            encoding="utf-8", errors="replace",
        )
        if check and result.returncode != 0:
            raise RuntimeError(
                f"OpenClaw command failed ({result.returncode}): {' '.join(command)}\n"
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
        return result

    def preflight(self) -> dict[str, Any]:
        version = self._run("--version", check=False)
        agents = self._run("agents", "list", "--json")
        config = self._run("config", "file")
        config_path = Path(config.stdout.strip().splitlines()[-1]).expanduser()
        if not config_path.is_file():
            raise RuntimeError(f"OpenClaw config file not found: {config_path}")
        return {
            "platform": self.name,
            "version": version.stdout.strip() or version.stderr.strip(),
            "config_file": str(config_path),
            "registered_agents_raw": agents.stdout,
        }

    def list_agents(self) -> list[str]:
        result = self._run("agents", "list", "--json")
        try:
            value = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("OpenClaw agents list did not return JSON") from exc
        found: set[str] = set()

        def visit(node: Any) -> None:
            if isinstance(node, dict):
                for key, item in node.items():
                    if key in {"id", "agentId", "agent_id"} and isinstance(item, str):
                        found.add(item)
                    if key == "agents" and isinstance(item, list):
                        found.update(value for value in item if isinstance(value, str))
                    visit(item)
            elif isinstance(node, list):
                for item in node:
                    visit(item)

        visit(value)
        return sorted(found)

    def create_agent(self, spec: AgentSpec) -> None:
        if spec.agent_id in self.list_agents():
            raise RuntimeError(f"Agent ID collision; refusing to overwrite: {spec.agent_id}")
        # The workspace itself is created by ``agents add`` (the platform owns
        # that layout); only its parent has to exist beforehand.
        spec.workspace.parent.mkdir(parents=True, exist_ok=True)
        spec.agent_dir.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            "agents", "add", spec.agent_id, "--non-interactive",
            "--workspace", str(spec.workspace), "--agent-dir", str(spec.agent_dir),
            "--model", spec.model, "--role", spec.role, "--json",
        )
        config = self._run("config", "file")
        config_path = Path(config.stdout.strip().splitlines()[-1]).expanduser()
        deny = sorted(set(self.TOOL_DENY_DEFAULT) | set(spec.denied_tools))
        patch = {
            "agents": {"entries": {spec.agent_id: {
                "tools": {"allow": list(spec.allowed_tools), "deny": deny}
            }}}
        }
        patch_path = spec.agent_dir.parent / f"{spec.agent_id}.bench-tools.json"
        patch_path.write_text(json.dumps(patch, indent=2), encoding="utf-8")
        self._run("config", "patch", "--file", str(patch_path))
        self._run("config", "validate")
        self._workspaces[spec.agent_id] = spec.workspace
        # Keep this existence check as a guard against adapters silently changing paths.
        if not config_path.is_file():
            raise RuntimeError(f"OpenClaw config disappeared after agent setup: {config_path}")

    def _workspace(self, agent_id: str) -> Path:
        workspace = self._workspaces.get(agent_id)
        if workspace is None:
            raise KeyError(f"Agent is not registered in this adapter instance: {agent_id}")
        return workspace

    def bind_existing_agent(self, agent_id: str, workspace: Path) -> None:
        """Bind an already-created isolated agent when resuming an interrupted run."""
        if agent_id not in self.list_agents():
            raise RuntimeError(f"Cannot resume: OpenClaw agent is not registered: {agent_id}")
        if not workspace.is_dir():
            raise RuntimeError(f"Cannot resume: workspace is missing: {workspace}")
        self._workspaces[agent_id] = workspace

    def write_text(self, agent_id: str, relative_path: str, content: str) -> Path:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Workspace paths must be relative and may not traverse parents")
        target = self._workspace(agent_id) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def ensure_directory(self, agent_id: str, relative_path: str) -> Path:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Workspace paths must be relative and may not traverse parents")
        target = self._workspace(agent_id) / relative
        target.mkdir(parents=True, exist_ok=True)
        return target

    def read_text(self, agent_id: str, relative_path: str) -> str:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Workspace paths must be relative and may not traverse parents")
        target = self._workspace(agent_id) / relative
        return target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""

    def remove_text(self, agent_id: str, relative_path: str) -> bool:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Workspace paths must be relative and may not traverse parents")
        target = self._workspace(agent_id) / relative
        if target.is_file():
            target.unlink()
            return True
        return False

    @staticmethod
    def _first_json(text: str) -> dict[str, Any] | None:
        clean = ANSI.sub("", text)
        decoder = json.JSONDecoder()
        for index, char in enumerate(clean):
            if char != "{":
                continue
            try:
                value, _ = decoder.raw_decode(clean[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and (
                "payloads" in value or "meta" in value
                or isinstance(value.get("result"), dict)
            ):
                return value
        return None

    @staticmethod
    def _response_text(raw: dict[str, Any] | None) -> str:
        if not raw:
            return ""
        raw = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        payloads = raw.get("payloads") or []
        if payloads and isinstance(payloads[0], dict):
            return str(payloads[0].get("text") or "")
        meta = raw.get("meta") or {}
        return str(meta.get("finalAssistantVisibleText") or "")

    def run_turn(self, request: TurnRequest) -> TurnResult:
        if request.agent_id not in self._workspaces:
            raise KeyError(f"Unknown agent: {request.agent_id}")
        command = [
            *self._command(
                "agent", *([] if self.use_gateway else ["--local"]),
                "--agent", request.agent_id,
                "--model", request.model, "--session-key", request.session_key,
                "--timeout", str(request.timeout_seconds), "--json",
                "--message-file", str(request.message_file),
            )
        ]
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace",
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=request.timeout_seconds + 15)
            code = process.returncode
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                stdout, stderr = process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                stdout, stderr = process.communicate()
            code = 124
            stderr += f"\nAdapter timeout after {request.timeout_seconds + 15}s"
        native = self._first_json(stdout)
        native_body = (native or {}).get("result") if isinstance((native or {}).get("result"), dict) else native
        meta = (native_body or {}).get("meta") or {}
        summary = meta.get("toolSummary") or []
        events = summary if isinstance(summary, list) else [{"summary": summary}]
        response = self._response_text(native)
        status = "completed" if code == 0 and response else "failed"
        normalized_raw = {"native_result": native, "command": command}
        return TurnResult(self.name, status, response, code, events, normalized_raw, stdout, stderr)

    def snapshot(self, agent_id: str, destination: Path) -> None:
        source = self._workspace(agent_id)
        if destination.exists():
            raise FileExistsError(f"Refusing to overwrite snapshot: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination)
