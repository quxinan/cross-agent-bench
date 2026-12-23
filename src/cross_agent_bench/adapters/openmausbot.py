"""OpenMausBot adapter. Keep OpenMausBot CLI details inside this module.

OpenMausBot differs from OpenClaw in three ways that matter to the bench:

1. Agents ("bots") are registered by a local server, not a config file, so
   ``create_agent`` goes through a declarative ``team apply`` document instead
   of a CLI ``agents add`` plus a config patch.
2. Durable memory is a real, inspectable artifact: ``workspaces/<botId>/MEMORY.md``
   plus an append-only ``memory-journal/<botId>.ndjson``. That makes the
   ``memory_written`` / ``memory_isolated`` layers observable rather than
   inferred, which is why this adapter reports extra capabilities.
3. The CLI prints progress noise on stdout, so every invocation is wrapped in a
   Node bootstrap that buffers stdout and writes it to a file. Capturing a
   native child's stdout from PowerShell is unreliable on this host; writing a
   file from inside the child is not.

Bot IDs are generated server-side, so the workspace layout is only known after
creation. ``write_text`` and ``snapshot`` therefore route through the IDs looked
up in ``bots.json`` rather than through the ``AgentSpec.workspace`` path.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..platform import AgentSpec, TurnRequest, TurnResult

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

# Tools that expose other sessions, other bots, or user-facing artifact channels.
# Names are prefixed ``mcp:agents:`` in ``toolScope.deny`` and appear bare
# (``agents_session_search``) in turn messages, so tests match on the suffix.
DENY_TOOLS = (
    "mcp:agents:session_search",
    "mcp:agents:session_read",
    "mcp:agents:list_threads",
    "mcp:agents:tool_result_read",
    "mcp:agents:trigger",
    "mcp:agents:create_trigger",
    "mcp:agents:manage_trigger",
    "mcp:agents:delete_trigger",
    "mcp:agents:manage_room",
    "mcp:agents:create_room",
    "mcp:agents:show_widget",
    "mcp:agents:update_widget",
    "mcp:agents:show_html",
    "mcp:agents:update_html",
)

# Default persona. Kept here (not in prompts) because it is a platform setting:
# it steers how the agent handles "no stored preference", which is the point of
# the A1 negative control.
DEFAULT_SOUL = (
    "You assist simulated users with fictional QA planning. Store durable "
    "preferences in your own native memory only when a user explicitly asks. "
    "Use only your own durable memory and the current conversation. Do not "
    "invent missing preferences. If no stored preference applies to the "
    "request, ask the user which value to use."
)

BOOTSTRAP = r"""
const fs = require('fs');
const [cliJs, outPath, ...args] = process.argv.slice(2);
let buf = '';
process.stdout.write = (chunk, enc, cb) => {
  buf += typeof chunk === 'string' ? chunk : chunk.toString('utf8');
  if (typeof enc === 'function') enc(); else if (typeof cb === 'function') cb();
  return true;
};
process.argv = [process.argv[0], cliJs, ...args];
process.on('exit', (code) => {
  try { fs.writeFileSync(outPath, buf, 'utf8'); } catch (e) { /* best effort */ }
  process.exitCode = code;
});
import('file:///' + cliJs.replace(/\\/g, '/')).catch((e) => {
  process.stderr.write(String((e && e.stack) || e));
  process.exitCode = 1;
});
"""


def _first_json_object(text: str) -> dict[str, Any] | None:
    """Return the first JSON object embedded in ``text`` (skips warning lines)."""
    clean = ANSI.sub("", text)
    start = clean.find("{")
    if start < 0:
        return None
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(clean[start:])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


class OpenMausBotAdapter:
    name = "openmausbot"

    def __init__(
        self,
        node_exe: str,
        cli_js: str,
        server_url: str,
        home: Path,
        timeout_seconds: int = 240,
    ) -> None:
        if not Path(node_exe).is_file():
            raise RuntimeError(f"OpenMausBot interpreter not found: {node_exe}")
        if not Path(cli_js).is_file():
            raise RuntimeError(f"OpenMausBot CLI script not found: {cli_js}")
        self.node_exe = node_exe
        self.cli_js = cli_js
        self.server_url = server_url.rstrip("/")
        self.home = Path(home).expanduser()
        self.timeout_seconds = timeout_seconds
        self._bots: dict[str, str] = {}  # agent name -> server bot id
        self._workdir = Path(tempfile.mkdtemp(prefix="omb-bench-"))

    # -- construction ---------------------------------------------------

    @classmethod
    def from_env(cls) -> "OpenMausBotAdapter":
        return cls(
            node_exe=os.environ.get("OMB_NODE", "node"),
            cli_js=os.environ.get(
                "OMB_CLI",
                str(Path(sys.prefix) / "lib" / "node_modules" / "openmausbot" / "cli.js"),
            ),
            server_url=os.environ.get("OMB_URL", "http://127.0.0.1:8799"),
            home=Path(os.environ.get("OMB_HOME", Path.home() / ".openmausbot")),
            timeout_seconds=int(os.environ.get("OMB_TURN_TIMEOUT", "240")),
        )

    def capabilities(self) -> set[str]:
        # ``memory_evidence`` is the extra capability: this platform lets the
        # bench read MEMORY.md and the memory journal, so the memory layers are
        # verified instead of assumed.
        return {
            "isolated_agents",
            "workspace_files",
            "tool_policy",
            "turn_logs",
            "snapshots",
            "memory_evidence",
        }

    def default_workspace_root(self, run_id: str) -> Path:
        # OpenMausBot owns its own state directory; the bench must not invent a
        # second one or the memory evidence would come from the wrong place.
        return self.home / "workspaces"

    # -- CLI plumbing ---------------------------------------------------

    def _is_node(self) -> bool:
        return "node" in Path(self.node_exe).name.lower()

    def _invoke(self, args: list[str], label: str, allow_turn_abort: bool = False) -> dict[str, Any]:
        """Run one CLI command and return its JSON payload.

        ``allow_turn_abort`` is for ``run``: a denied tool aborts the turn, and
        that payload is the evidence the experiment wants. Treating it as an
        error would throw away exactly the record that proves the deny list
        works, so the caller decides instead of the transport.
        """
        out_path = self._workdir / f"{label}.json"
        err_path = self._workdir / f"{label}.stderr.log"
        env = dict(os.environ)
        # Case-duplicated proxy variables crash subprocess creation on this
        # host (the .NET dictionary collapses HTTP_PROXY and http_proxy), and
        # they point at a port this experiment never uses.
        for key in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            env.pop(key, None)

        if self._is_node():
            # The real CLI writes progress noise to stdout, so stdout is
            # buffered inside the child and flushed to a file on exit.
            # Capturing a native child's stdout from PowerShell is unreliable
            # on this host; a file written by the child is not.
            boot_path = self._workdir / "_bootstrap.cjs"
            boot_path.write_text(BOOTSTRAP, encoding="utf-8")
            command = [self.node_exe, str(boot_path), self.cli_js, str(out_path), *args]
            proc = subprocess.run(
                command, capture_output=True, text=True, timeout=self.timeout_seconds + 60,
                check=False, env=env,
            )
            text = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
        else:
            # Any other interpreter (the offline test double, a future Python
            # port of the CLI) is trusted to write clean JSON to stdout.
            proc = subprocess.run(
                [self.node_exe, self.cli_js, *args], capture_output=True, text=True,
                timeout=self.timeout_seconds + 60, check=False, env=env,
                encoding="utf-8", errors="replace",
            )
            text = proc.stdout or ""

        err_path.write_text(proc.stderr or "", encoding="utf-8")
        payload = _first_json_object(text)
        if allow_turn_abort and payload is not None and payload.get("state"):
            return payload
        if proc.returncode != 0:
            raise RuntimeError(
                f"OpenMausBot CLI failed ({proc.returncode}) at {label}: "
                f"{(proc.stderr or text).strip()[:600]}"
            )
        if payload is None:
            raise RuntimeError(f"OpenMausBot CLI returned no JSON at {label}; see {err_path}")
        if payload.get("ok") is False:
            raise RuntimeError(f"OpenMausBot CLI reported ok=false at {label}: {payload}")
        return payload

    # -- protocol -------------------------------------------------------

    def preflight(self) -> dict[str, Any]:
        status = self._invoke(["status", "--json"], "status")
        server = status.get("server") or {}
        return {
            "platform": self.name,
            "server_url": server.get("url", self.server_url),
            "server_version": server.get("version"),
            "server_label": server.get("label"),
            "home": str(self.home),
            "cli": self.cli_js,
            "bots_json": str(self.home / "bots.json"),
        }

    def _bot_records(self) -> list[dict[str, Any]]:
        path = self.home / "bots.json"
        if not path.is_file():
            return []
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            value = value.get("bots") or []
        return [item for item in value if isinstance(item, dict)]

    def list_agents(self) -> list[str]:
        return sorted(
            str(record.get("name")) for record in self._bot_records() if record.get("name")
        )

    def create_agent(self, spec: AgentSpec) -> None:
        options = spec.platform_options or {}
        existing = self.list_agents()
        if existing.count(spec.agent_id) or spec.agent_id in self._bots:
            raise RuntimeError(f"Bot name collision; refusing to overwrite: {spec.agent_id}")

        entry: dict[str, Any] = {
            "name": spec.agent_id,
            "model": spec.model,
            "approval": options.get("approval", "full"),
            "computer": options.get("computer", "off"),
            "chief": bool(options.get("chief", False)),
            "soul": options.get("soul", DEFAULT_SOUL),
            "tools": {"deny": list(spec.denied_tools or DENY_TOOLS)},
        }
        if options.get("role"):
            entry["role"] = options["role"]

        for stale in (self.home / "bots.json").glob("*.bak"):
            stale.unlink(missing_ok=True)

        team = {"version": 1, "bots": [entry]}
        team_path = self._workdir / f"team-{spec.agent_id}.json"
        team_path.write_text(json.dumps(team, ensure_ascii=False, indent=2), encoding="utf-8")

        # ``--dry-run`` first so a schema mistake fails before touching state.
        # Pass --url so team apply targets the server this adapter was pointed
        # at; without it the CLI falls back to the default listen-url and can
        # hit a different (possibly full) workspace than run_turn uses.
        self._invoke(["team", "apply", str(team_path), "--dry-run", "--json", "--url", self.server_url], f"team-dry-{spec.agent_id}")
        self._invoke(["team", "apply", str(team_path), "--json", "--url", self.server_url], f"team-apply-{spec.agent_id}")

        created = [r for r in self._bot_records() if r.get("name") == spec.agent_id]
        if not created:
            raise RuntimeError(f"Bot was not registered after team apply: {spec.agent_id}")
        record = created[0]
        bot_id = str(record.get("id") or "")
        if not bot_id:
            raise RuntimeError(f"Registered bot has no id: {spec.agent_id}")
        self._bots[spec.agent_id] = bot_id

        # Isolation is a hard precondition of the experiment, so verify the
        # platform actually stored the deny list instead of trusting the call.
        applied = set(((record.get("toolScope") or {}).get("deny")) or [])
        missing = sorted(set(entry["tools"]["deny"]) - applied)
        if missing:
            raise RuntimeError(
                f"Tool scope was not applied for {spec.agent_id}; missing: {', '.join(missing)}"
            )

    def bind_existing_agent(self, agent_id: str, workspace: Path) -> None:
        records = [r for r in self._bot_records() if r.get("name") == agent_id]
        if not records:
            raise RuntimeError(f"Cannot resume: bot is not registered: {agent_id}")
        self._bots[agent_id] = str(records[0]["id"])

    def _bot_id(self, agent_id: str) -> str:
        if agent_id not in self._bots:
            records = [r for r in self._bot_records() if r.get("name") == agent_id]
            if not records:
                raise KeyError(f"Agent is not registered in this adapter instance: {agent_id}")
            self._bots[agent_id] = str(records[0]["id"])
        return self._bots[agent_id]

    def _workspace(self, agent_id: str) -> Path:
        return self.home / "workspaces" / self._bot_id(agent_id)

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

    # -- turn execution -------------------------------------------------

    @staticmethod
    def _tool_events(record: dict[str, Any]) -> list[dict[str, Any]]:
        """Flatten ``messages[*].tool`` into portable events.

        Platform status lines arrive as tool names (``notice: ...``,
        ``error: ...``) and are dropped here so they never read as calls.
        """
        events: list[dict[str, Any]] = []
        for message in record.get("messages") or []:
            tool = message.get("tool") or {}
            name = str(tool.get("name") or "")
            if not name or re.match(r"^\s*(?:notice|error)\s*:", name):
                continue
            events.append(
                {
                    "name": name,
                    "ok": bool(tool.get("ok")),
                    "kind": message.get("kind"),
                }
            )
        return events

    @staticmethod
    def _reply_text(record: dict[str, Any]) -> str:
        reply = record.get("reply") or {}
        return str(reply.get("text") or "")

    def _journal_writes(self, agent_id: str, since_ms: int | None) -> list[dict[str, Any]]:
        """Newest journal entries for this bot, from ``memory-journal/<id>.ndjson``."""
        journal = self.home / "memory-journal" / f"{self._bot_id(agent_id)}.ndjson"
        if not journal.is_file():
            return []
        writes: list[dict[str, Any]] = []
        for line in journal.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("botId") and entry.get("botId") != self._bot_id(agent_id):
                continue
            at = entry.get("at")
            if since_ms is not None and isinstance(at, (int, float)) and at < since_ms:
                continue
            writes.append(
                {
                    "agent_id": agent_id,
                    "at": at,
                    "path": entry.get("path"),
                    "kind": entry.get("kind"),
                    "added": int(entry.get("added") or 0),
                    "removed": int(entry.get("removed") or 0),
                }
            )
        return writes

    def run_turn(self, request: TurnRequest) -> TurnResult:
        agent_id = request.agent_id
        self._bot_id(agent_id)
        label = re.sub(r"[^A-Za-z0-9._-]", "_", f"turn-{agent_id}-{request.session_key}")[-120:]
        message_path = Path(request.message_file)
        since_ms = self._now_ms()
        export_dir = self._workdir / f"{label}-export"
        args = [
            "run", agent_id,
            "--message-file", str(message_path),
            "--task", "new",
            "--wait", "turn",
            "--timeout", f"{request.timeout_seconds}s",
            "--on-input", "stop",
            "--on-timeout", "stop",
            "--json",
            "--url", self.server_url,
            "--export", str(export_dir),
        ]
        # A denied tool aborts the turn. That is evidence the deny list works,
        # not an infrastructure failure, so the payload is kept when it exists.
        payload = self._invoke(args, label, allow_turn_abort=True)

        state = str(payload.get("state") or "")
        reply = self._reply_text(payload)
        events = self._tool_events(payload)
        status = "completed" if state == "completed" and reply else "failed"
        return TurnResult(
            platform=self.name,
            status=status,
            response_text=reply,
            exit_code=int(payload.get("exitCode") or 0),
            tool_events=events,
            raw=payload,
            stdout=json.dumps(payload, ensure_ascii=False),
            stderr=(self._workdir / f"{label}.stderr.log").read_text(encoding="utf-8")
            if (self._workdir / f"{label}.stderr.log").exists() else "",
            memory_writes=self._journal_writes(agent_id, since_ms),
        )

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    # -- observation ----------------------------------------------------

    def memory_state(self, agent_id: str) -> dict[str, Any]:
        """Read ``MEMORY.md`` and count journal writes for this bot."""
        bot_id = self._bot_id(agent_id)
        memory_path = self.home / "workspaces" / bot_id / "MEMORY.md"
        text = (
            memory_path.read_text(encoding="utf-8", errors="replace")
            if memory_path.is_file() else ""
        )
        journal = self.home / "memory-journal" / f"{bot_id}.ndjson"
        writes = 0
        if journal.is_file():
            writes = sum(1 for line in journal.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
        return {
            "agent_id": agent_id,
            "bot_id": bot_id,
            "memory_path": str(memory_path),
            "memory_text": text,
            "journal_writes": writes,
            "exists": memory_path.is_file(),
        }

    def snapshot(self, agent_id: str, destination: Path) -> None:
        destination = Path(destination)
        if destination.exists():
            raise FileExistsError(f"Refusing to overwrite snapshot: {destination}")
        destination.mkdir(parents=True)
        source = self._workspace(agent_id)
        if source.is_dir():
            for path in source.rglob("*"):
                if path.is_file():
                    target = destination / path.relative_to(source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(path.read_bytes())
        journal = self.home / "memory-journal" / f"{self._bot_id(agent_id)}.ndjson"
        if journal.is_file():
            (destination / "_memory-journal.ndjson").write_bytes(journal.read_bytes())

    def delete_agent(self, agent_id: str) -> None:
        if agent_id not in self._bots:
            return
        self._invoke(
            ["bots", "delete", agent_id, "--url", self.server_url, "--yes", "--json"],
            f"delete-{re.sub(r'[^A-Za-z0-9._-]', '_', agent_id)}",
        )
        self._bots.pop(agent_id, None)


__all__ = ["DEFAULT_SOUL", "DENY_TOOLS", "OpenMausBotAdapter"]
