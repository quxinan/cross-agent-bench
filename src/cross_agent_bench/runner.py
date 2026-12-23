"""Shared plumbing for adapter-driven experiment runners.

Every runner (A1, A2, A3, A4, A5, A6) talks to a platform only through the
``PlatformAdapter`` contract. This module keeps the repetitive parts in one
place so runners stay readable and behave consistently: capability checks,
run-directory allocation, workspace file I/O with a snapshot fallback, turn
recording, hashes and metadata.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .adapters.loader import load_adapter_from_env
from .platform import TurnRequest, TurnResult

# Capabilities every experiment needs from a platform.
CORE_CAPABILITIES = frozenset(
    {"isolated_agents", "workspace_files", "tool_policy", "turn_logs", "snapshots"}
)

RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


# -- ids and directories ----------------------------------------------------


def new_token(nbytes: int = 4) -> str:
    """Short random suffix for per-run agent IDs."""
    return secrets.token_hex(nbytes)


def default_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def validate_run_id(run_id: str) -> str:
    if not RUN_ID_PATTERN.match(run_id):
        raise ValueError("RUN_ID may contain only letters, digits, dot, underscore, and hyphen")
    return run_id


def resolve_run_dir(output_root: str | Path, run_id: str, subdir: str | None = None) -> Path:
    """Create and return ``<output_root>[/<subdir>]/<run_id>``, refusing reuse."""
    validate_run_id(run_id)
    root = Path(output_root)
    if subdir:
        root = root / subdir
    run = root / run_id
    if run.exists():
        raise FileExistsError(f"Refusing to overwrite existing run: {run}")
    run.mkdir(parents=True)
    return run


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


# -- adapter access ---------------------------------------------------------


def load_adapter(required: Iterable[str], experiment: str):
    """Load ``BENCH_ADAPTER`` and verify it declares every required capability."""
    adapter = load_adapter_from_env()
    missing = set(required) - set(adapter.capabilities())
    if missing:
        raise RuntimeError(
            f"Adapter {adapter.name!r} lacks {experiment} capabilities: "
            f"{', '.join(sorted(missing))}"
        )
    return adapter, adapter.preflight()


def write_preflight(run: Path, adapter: Any, preflight: Mapping[str, Any]) -> None:
    dump_json(
        run / "platform-preflight.json",
        {
            "platform": adapter.name,
            "version": preflight.get("version") or preflight.get("server_version"),
            "capabilities": sorted(adapter.capabilities()),
        },
    )


def workspace_root(adapter: Any, run_id: str, prefix: str) -> Path:
    """Resolve where experiment agent state lives.

    Preference order: explicit bench overrides, then the adapter's own notion
    of a workspace root, then a neutral fallback under the home directory.
    """
    for key in ("BENCH_WORKSPACE_ROOT", "OPENCLAW_EXPERIMENT_ROOT"):
        value = os.environ.get(key)
        if value and value.strip():
            return Path(value).expanduser()
    default = getattr(adapter, "default_workspace_root", None)
    if callable(default):
        try:
            return Path(default(run_id)).expanduser()
        except TypeError:
            pass
    return Path.home() / ".cross-agent-bench" / f"{prefix}-{run_id}"


# -- workspace file helpers -------------------------------------------------


def _relative(relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Workspace paths must be relative and may not traverse parents")
    return relative


def read_workspace_text(adapter: Any, agent_id: str, relative_path: str) -> str:
    """Read a single workspace file, falling back to a temporary snapshot."""
    relative = _relative(relative_path)
    reader = getattr(adapter, "read_text", None)
    if callable(reader):
        value = reader(agent_id, relative.as_posix())
        return "" if value is None else str(value)
    with tempfile.TemporaryDirectory(prefix="bench-read-") as tmp:
        destination = Path(tmp) / "snapshot"
        adapter.snapshot(agent_id, destination)
        target = destination / relative
        return target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""


def remove_workspace_text(adapter: Any, agent_id: str, relative_path: str) -> bool:
    """Delete a workspace file; A4 needs this to prove answers come from memory."""
    relative = _relative(relative_path)
    remover = getattr(adapter, "remove_text", None)
    if not callable(remover):
        raise RuntimeError(
            f"Adapter {adapter.name!r} does not implement remove_text(); "
            "A4 requires workspace file removal to keep its criterion valid"
        )
    return bool(remover(agent_id, relative.as_posix()))


def collect_workspace_texts(adapter: Any, agent_id: str) -> dict[str, str]:
    """Snapshot an agent workspace and return text files keyed by relative path."""
    texts: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="bench-snapshot-") as tmp:
        destination = Path(tmp) / "snapshot"
        adapter.snapshot(agent_id, destination)
        for path in sorted(destination.rglob("*")):
            if not path.is_file():
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"\x00" in data[:2048]:
                continue
            texts[path.relative_to(destination).as_posix()] = data.decode("utf-8", errors="replace")
    return texts


# -- turn execution and evidence -------------------------------------------


def record_turn(
    output_dir: Path,
    label: str,
    result: TurnResult,
) -> TurnResult:
    """Write the normalized turn record and logs under stable names."""
    output_dir.mkdir(parents=True, exist_ok=True)
    dump_json(output_dir / f"{label}.json", result.to_dict())
    (output_dir / f"{label}.exit-code").write_text(f"{result.exit_code}\n", encoding="utf-8")
    (output_dir / f"{label}.stdout.log").write_text(result.stdout or "", encoding="utf-8")
    (output_dir / f"{label}.stderr.log").write_text(result.stderr or "", encoding="utf-8")
    return result


def run_turn(
    adapter: Any,
    output_dir: Path,
    label: str,
    agent_id: str,
    model: str,
    session_key: str,
    message_file: Path,
    timeout_seconds: int,
) -> TurnResult:
    """Execute one turn through the adapter and record its evidence."""
    result = adapter.run_turn(
        TurnRequest(agent_id, model, session_key, Path(message_file), timeout_seconds)
    )
    return record_turn(output_dir, label, result)


def turn_completed(result: TurnResult) -> bool:
    return result.status == "completed" and result.exit_code == 0


def extract_cost(raw: Any) -> float:
    """Best-effort USD cost from a platform's raw payload; 0.0 when absent."""

    def walk(node: Any) -> float | None:
        if isinstance(node, dict):
            cost = node.get("cost")
            if isinstance(cost, dict) and isinstance(cost.get("total"), (int, float)):
                return float(cost["total"])
            for value in node.values():
                found = walk(value)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = walk(item)
                if found is not None:
                    return found
        return None

    return walk(raw) or 0.0


def events_mention(result: TurnResult, needle: str) -> bool:
    """Whether any tool event mentions ``needle`` (nested shapes included)."""
    return needle in json.dumps(result.tool_events, ensure_ascii=False, default=str)


# -- small file helpers -----------------------------------------------------


def dump_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_hash_manifest(run: Path, paths: Iterable[Path], name: str = "input-hashes.sha256") -> None:
    lines = []
    for path in paths:
        if path.is_file():
            relative = path.relative_to(run).as_posix() if path.is_relative_to(run) else path.name
            lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {relative}")
    (run / name).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def write_metadata_env(run: Path, values: Mapping[str, Any]) -> None:
    lines = [f"{key}={value}" for key, value in values.items()]
    (run / "metadata.env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def print_result(summary: Mapping[str, Any], tag: str, run: Path) -> None:
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"{tag}_RUN_DIR={run}")
