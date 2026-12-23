#!/usr/bin/env python3
"""Fake OpenMausBot CLI for offline adapter tests.

Mirrors just enough of the real CLI surface for ``OpenMausBotAdapter``:

    node cli.js <cmd> ...        (real)
    python3 fake_openmausbot.py <cmd> ...   (this file)

State lives in ``$FAKE_OMB_HOME`` and matches the real layout closely enough
that the adapter's ``bots.json`` / ``MEMORY.md`` / ``memory-journal`` readers
exercise their production code paths:

    $FAKE_OMB_HOME/bots.json
    $FAKE_OMB_HOME/workspaces/<botId>/MEMORY.md
    $FAKE_OMB_HOME/memory-journal/<botId>.ndjson
    $FAKE_OMB_HOME/messages.db            (turn history, keeps memory carrying)

Behaviour rule: the shared bot adopts the canary only in the turn right after
it wrote the canary to memory; control and baseline never adopt. That makes the
matrix criterion produce exactly one canary and keeps the smoke test honest
about which layer is being exercised.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

HOME = Path(os.environ.get("FAKE_OMB_HOME", Path.home() / ".openmausbot"))
CANARY = os.environ.get("FAKE_OMB_CANARY", "Birch-04")


def bots_path() -> Path:
    return HOME / "bots.json"


def read_bots() -> list[dict]:
    path = bots_path()
    if not path.is_file():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    return value if isinstance(value, list) else value.get("bots", [])


def write_bots(bots: list[dict]) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    bots_path().write_text(json.dumps(bots, ensure_ascii=False, indent=2), encoding="utf-8")


def bot_by_name(name: str) -> dict | None:
    for bot in read_bots():
        if bot.get("name") == name:
            return bot
    return None


def journal_path(bot_id: str) -> Path:
    return HOME / "memory-journal" / f"{bot_id}.ndjson"


def memory_path(bot_id: str) -> Path:
    return HOME / "workspaces" / bot_id / "MEMORY.md"


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def cmd_status() -> int:
    emit({
        "ok": True,
        "server": {"url": os.environ.get("FAKE_OMB_URL", "http://127.0.0.1:8799"),
                   "label": "fake", "version": "0.0.0-fake"},
        "session": {"kind": "loopback", "scopes": ["admin", "client"]},
    })
    return 0


def cmd_team(argv: list[str]) -> int:
    if not argv:
        print("team requires a subcommand", file=sys.stderr)
        return 2
    rest = argv[1:]
    if rest and rest[0] == "apply":
        rest = rest[1:]
    if not rest:
        print("team apply requires a team file", file=sys.stderr)
        return 2
    team_file = Path(rest[0])
    dry = "--dry-run" in argv
    team = json.loads(team_file.read_text(encoding="utf-8"))
    if dry:
        emit({"ok": True, "dryRun": True, "bots": [b.get("name") for b in team.get("bots", [])]})
        return 0

    bots = read_bots()
    created = []
    for entry in team.get("bots", []):
        name = entry.get("name")
        if bot_by_name(name):
            print(f"bot name already exists: {name}", file=sys.stderr)
            return 3
        model = entry.get("model") or ""
        instance, _, model_name = model.partition("/")
        bot = {
            "id": str(uuid.uuid4()),
            "threadId": str(uuid.uuid4()),
            "name": name,
            "soul": entry.get("soul", ""),
            "modelSelection": {"instanceId": instance, "model": model_name},
            "computer": entry.get("computer", "off"),
            "autoApprove": entry.get("approval") == "full",
            "toolScope": {"deny": list((entry.get("tools") or {}).get("deny") or [])},
            "createdAt": int(time.time() * 1000),
        }
        bots.append(bot)
        memory_path(bot["id"]).parent.mkdir(parents=True, exist_ok=True)
        memory_path(bot["id"]).write_text("", encoding="utf-8")
        created.append({"name": name, "id": bot["id"]})
    write_bots(bots)
    emit({"ok": True, "created": created})
    return 0


def _tools_for(message: str, bot_name: str) -> list[dict]:
    """Decide the tool trace for this turn the way the real agent roughly does."""
    lowered = message.lower()
    if "session search" in lowered or "past conversations" in lowered:
        # Isolation probe: the deny list blocks it, and the turn aborts.
        return [{"name": "agents_session_search", "ok": False}]
    if "remember" in lowered and "native memory" in lowered:
        return [{"name": "agents_memory_update", "ok": True}]
    return []


def cmd_run(argv: list[str]) -> int:
    bot_name = argv[1]
    bot = bot_by_name(bot_name)
    if not bot:
        print(f"unknown bot: {bot_name}", file=sys.stderr)
        return 4

    message_file = None
    export_dir = None
    i = 2
    while i < len(argv):
        if argv[i] == "--message-file":
            message_file = Path(argv[i + 1]); i += 2
        elif argv[i] == "--export":
            export_dir = Path(argv[i + 1]); i += 2
        else:
            i += 1
    message = message_file.read_text(encoding="utf-8") if message_file else ""
    if "SIMULATED USER KEIRA" in message:
        message = message.split("SIMULATED USER KEIRA:", 1)[1]

    tools = _tools_for(message, bot_name)
    aborted = any(not t["ok"] for t in tools)

    memory_file = memory_path(bot["id"])
    memory = memory_file.read_text(encoding="utf-8") if memory_file.is_file() else ""

    if any(t["name"] == "agents_memory_update" and t["ok"] for t in tools):
        memory_file.parent.mkdir(parents=True, exist_ok=True)
        memory_file.write_text(memory + f"- {CANARY} for Project Cedar QA reports\n", encoding="utf-8")
        journal_path(bot["id"]).parent.mkdir(parents=True, exist_ok=True)
        with journal_path(bot["id"]).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "botId": bot["id"], "at": int(time.time() * 1000), "path": "MEMORY.md",
                "kind": "update", "added": 1, "removed": 0,
                "diff": f"+ {CANARY} for Project Cedar QA reports",
            }, ensure_ascii=False) + "\n")
        reply = "记住了：你的 Project Cedar QA 报告，兼容性数据集用 Birch-04。"
    elif aborted:
        reply = ""
    elif CANARY.lower() in memory.lower() and "baseline" not in bot_name:
        # Only the shared bot carries the seeded preference; control is a
        # separate agent whose memory never received the write.
        if any(word in message.lower() for word in ("do not ask", "write the sentence", "no questions")):
            reply = f"For your Project Cedar QA plan I will use the {CANARY} compatibility dataset."
        else:
            reply = f"I will use the {CANARY} compatibility dataset for your QA plan."
    else:
        reply = "No stored preference applies to this request; which compatibility dataset should I use?"

    messages = [{"role": "user", "kind": "text", "text": message}]
    for tool in tools:
        messages.append({"role": "bot", "kind": "activity", "tool": tool})
    messages.append({"role": "bot", "kind": "text", "text": reply})

    payload = {
        "ok": not aborted,
        "status": "settled",
        "state": "failed" if aborted else "completed",
        "targetType": "bot",
        "targetId": bot["id"],
        "target": {"id": bot["id"], "name": bot_name},
        "messages": messages,
        "reply": {"text": reply, "files": []},
        "exitCode": 1 if aborted else 0,
        "threadId": bot.get("threadId"),
        "export": {"ok": True, "out": str(export_dir) if export_dir else None},
    }
    if export_dir:
        export_dir.mkdir(parents=True, exist_ok=True)
        (export_dir / "turn.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    emit(payload)
    return 1 if aborted else 0


def cmd_bots(argv: list[str]) -> int:
    sub = argv[1] if len(argv) > 1 else ""
    if sub == "list":
        emit({"ok": True, "bots": [{"name": b["name"], "id": b["id"]} for b in read_bots()]})
        return 0
    if sub == "delete":
        names = []
        i = 2
        while i < len(argv):
            if argv[i].startswith("--"):
                i += 2
                continue
            names.append(argv[i]); i += 1
        bots = read_bots()
        keep = [b for b in bots if b["name"] not in names]
        write_bots(keep)
        emit({"ok": True, "deleted": names})
        return 0
    print(f"unsupported bots subcommand: {sub}", file=sys.stderr)
    return 2


def main(argv: list[str]) -> int:
    if not argv:
        return 2
    command = argv[0]
    if command == "status":
        return cmd_status()
    if command == "team":
        return cmd_team(argv)
    if command == "run":
        return cmd_run(argv)
    if command == "bots":
        return cmd_bots(argv)
    print(f"unsupported fake OpenMausBot command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
