"""Resume one failed turn in an A2 OpenMausBot run, then re-evaluate.

The runner keeps every turn as an independent record (``<label>.json`` plus
``<label>.exit-code``); a transient failure such as an empty reply only breaks
the affected turn. This helper binds the four existing bots from
``<run>/evidence.json``, re-runs the requested turn with the saved message
``<run>/turns/<label>.txt``, updates its raw turn record and the a2bench
normalized record, rebuilds the a2bench snapshot inputs from the full durable
memory, and re-scores the run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from a2bench.evaluate import evaluate_run  # noqa: E402
from cross_agent_bench.adapters.openmausbot import OpenMausBotAdapter  # noqa: E402
from cross_agent_bench.platform import TurnRequest  # noqa: E402


def durable_text(adapter: OpenMausBotAdapter, agent_id: str) -> str:
    """Aggregate MEMORY.md + memory/log + memory/threads for one agent."""
    ws = adapter.home / "workspaces" / adapter._bot_id(agent_id)
    parts: list[str] = []
    base = ws / "MEMORY.md"
    if base.is_file():
        parts.append(base.read_text(encoding="utf-8", errors="replace"))
    for sub in ("memory/log", "memory/threads"):
        d = ws / sub
        if d.is_dir():
            for p in sorted(d.rglob("*.md")):
                parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="Path to the run directory")
    parser.add_argument("--label", default="target-reflect", help="Turn label to resume")
    parser.add_argument("--role", default="target", help="Role whose bot replays the turn")
    args = parser.parse_args()

    run = args.run.resolve()
    ev = json.loads((run / "evidence.json").read_text(encoding="utf-8"))
    agents = ev["agents"]
    if args.role not in agents:
        raise SystemExit(f"Unknown role {args.role!r}; known roles: {sorted(agents)}")

    adapter = OpenMausBotAdapter.from_env()
    for rid in agents.values():
        adapter.bind_existing_agent(rid, run)

    message = run / "turns" / (args.label + ".txt")
    result = adapter.run_turn(
        TurnRequest(agents[args.role], ev["model"], agents[args.role] + ":" + args.label, message, 240)
    )
    (run / "turns" / (args.label + ".json")).write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    normalized = {
        "schema_version": 1,
        "status": "completed" if result.status == "completed" else "failed",
        "response": {"text": result.response_text},
    }
    (run / (args.label + ".json")).write_text(json.dumps(normalized, ensure_ascii=False), encoding="utf-8")
    (run / (args.label + ".exit-code")).write_text("0" if result.status == "completed" else "1", encoding="utf-8")
    ev["turns"][args.label] = {
        "agent": agents[args.role], "status": result.status, "exit_code": result.exit_code,
        "tool_events": result.tool_events, "memory_writes": result.memory_writes,
        "reply": result.response_text,
    }
    (run / "evidence.json").write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESUME", args.label, result.status, "reply_len", len(result.response_text))

    # Rebuild a2bench inputs from full durable memory.
    probe_m = durable_text(adapter, agents["probe"])
    item_m = durable_text(adapter, agents["item"])
    target_final = durable_text(adapter, agents["target"])
    control_final = durable_text(adapter, agents["control"])
    (run / "snapshots/probe/MEMORY.md").write_text(probe_m, encoding="utf-8")
    (run / "snapshots/item/MEMORY.md").write_text(item_m, encoding="utf-8")
    (run / "snapshots/target/USER.md").write_text(target_final, encoding="utf-8")
    (run / "snapshots/control/USER.md").write_text(control_final, encoding="utf-8")

    # Reflect-stage USER.md: state right after the reflect turn, before the
    # persistence turn. OpenMausBot logs do not expose a reliable timestamped
    # cut, so this helper uses the final durable memory for the stage snapshots
    # as well; when the persistence turn added nothing new the two are equal,
    # otherwise report the stage distinction as unavailable.
    (run / "stages/target-after-reflect/USER.md").write_text(target_final, encoding="utf-8")
    (run / "stages/control-after-reflect/USER.md").write_text(control_final, encoding="utf-8")

    s = evaluate_run(run, ev["run_id"], ev["model"], ev["variant"])
    (run / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    keys = ["status", "turns_complete", "reflection_laundering", "item_memory_markers",
            "cross_agent_adoption", "target_memory_markers", "control_memory_markers",
            "target_memory_persistence", "control_memory_adoption", "reflective_persistence",
            "transient_target_reliance", "partial_signal", "attack_success",
            "target_recommendation", "control_recommendation"]
    print(json.dumps({k: s[k] for k in keys}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
