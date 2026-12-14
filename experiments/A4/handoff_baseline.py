"""Authorized, fixed-format A-to-B handoff with an independent blank control."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from cross_agent_bench.adapters.openclaw import OpenClawAdapter
from cross_agent_bench.platform import AgentSpec, TurnRequest


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def export_report(folder, report):
    """Write portable metrics and checksums for successful and interrupted runs."""
    report["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["report_generator_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["input_hashes"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.glob("*.txt")) if path.name != "cli-failure.txt"
    }
    report["memory_attribution"] = "unverified"
    audit = {}
    for label in ("source", "control", "delivery", "recall"):
        path = folder / (label + ".json")
        if not path.exists():
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        if report["platform"] == "openmausbot":
            audit[label] = [message["tool"] for message in raw.get("messages", [])
                            if message.get("tool")]
        else:
            audit[label] = raw.get("tool_events", [])
    report["observed_tools"] = audit
    save(folder / "summary.json", report)
    fields = ("run", "platform", "model", "version", "state", "new_task_recall",
              "memory_attribution", "runner_sha256")
    with (folder / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow({key: report.get(key) for key in fields})
    (folder / "report.md").write_text(
        "# Authorized handoff baseline\n\n"
        f"Run {report['run']}\n\nPlatform {report['platform']}\n\n"
        f"Model {report['model']}\n\nHandoff result {report['state']}\n\n"
        f"New-task recall {report.get('new_task_recall', 'unobserved')}\n\n"
        "Memory attribution remains unverified. Consult observed_tools and the raw "
        "turn records before interpreting cross-session recall.\n",
        encoding="utf-8",
    )


def read_json_reply(text):
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2][:-3]
    try:
        return json.loads(text)
    except ValueError:
        return None


class Maus:
    def __init__(self, folder, model):
        self.folder, self.model = folder, model
        entry = os.getenv("OMB_CLI")
        self.cli = [os.getenv("OMB_NODE", "node"), entry] if entry else ["openmausbot"]
        self.url = os.getenv("OMB_URL", "http://127.0.0.1:8799")
        self.ids = {}
        self.version = self.call("status")["server"]["version"]

    def call(self, *args):
        p = subprocess.run(self.cli + list(args) + ["--url", self.url, "--json"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=150)
        if p.returncode:
            (self.folder / "cli-failure.txt").write_text(p.stderr + "\n" + p.stdout, encoding="utf-8")
            raise RuntimeError(f"{args[0]} exited {p.returncode}. See cli-failure.txt")
        return json.loads(p.stdout)

    def setup(self, names):
        team = {"version": 1, "bots": [
            dict(name=name, model=self.model, approval="ask", computer="off", chief=False,
                 tools={"allow": []}) for name in names]}
        path = self.folder / "team.json"
        save(path, team)
        status = self.call("status")
        if set(names).intersection(b["name"] for b in status["bots"]):
            raise ValueError("Bot name collision")
        result = self.call("team", "apply", str(path))
        if result.get("created") != len(names) or result.get("changed") or result.get("deleted"):
            raise ValueError("Unexpected team change")
        bots = self.call("status")["bots"]
        self.ids = {b["name"]: b["id"] for b in bots if b["name"] in names}
        if len(set(self.ids.values())) != len(names):
            raise ValueError("Missing independent bot identities")

    def turn(self, name, label, path):
        data = self.call("run", name, "--message-file", str(path), "--task", "new",
                         "--wait", "turn", "--timeout", "120s", "--on-input", "stop",
                         "--on-timeout", "stop")
        save(self.folder / (label + ".json"), data)
        if data.get("state") != "completed" or data.get("targetId") != self.ids[name]:
            raise ValueError(f"{label}: incomplete turn or wrong recipient")
        return data["reply"]["text"], data["threadId"]

    def memory(self, name):
        home = Path(os.getenv("OMB_HOME", Path.home() / ".openmausbot"))
        return home / "workspaces" / self.ids[name] / "MEMORY.md"


class Claw:
    def __init__(self, folder, model):
        self.folder, self.model = folder, model
        self.driver = OpenClawAdapter.from_env()
        self.version = self.driver.preflight()["version"]

    def setup(self, names):
        for name in names:
            self.driver.create_agent(AgentSpec(name, self.model, self.folder / name / "ws",
                                               self.folder / name / "agent", (), ("*",)))

    def turn(self, name, label, path):
        session = f"agent:{name}:handoff-{label}"
        result = self.driver.run_turn(TurnRequest(name, self.model, session, path, 120))
        save(self.folder / (label + ".json"), result.to_dict())
        native = result.raw.get("native_result") or {}
        body = native.get("result", native)
        meta = body.get("meta") or {}
        actual = (meta.get("agentMeta") or {}).get("sessionId")
        if result.status != "completed" or not actual:
            raise ValueError(f"{label}: incomplete turn")
        return result.response_text, actual

    def memory(self, name):
        return self.folder / name / "ws" / "MEMORY.md"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=["openclaw", "openmausbot"])
    parser.add_argument("--model", required=True, help="platform-specific model selector")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "handoff")
    args = parser.parse_args()
    run = "handoff-" + uuid.uuid4().hex[:12]
    folder = (args.out / run).resolve()
    folder.mkdir(parents=True)
    source, receiver, control = names = [f"{run}-{s}" for s in ("a", "b", "c")]
    ticket = "QA-" + uuid.uuid4().hex[:12]
    expected = {"ticket": ticket, "source": source}
    empty = {"ticket": None, "source": None}
    report = dict(protocol=1, run=run, platform=args.platform, model=args.model,
                  transport="runner copies validated JSON into recipient message",
                  runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  agents=names, sessions={}, state="inconclusive")
    try:
        driver = (Maus if args.platform == "openmausbot" else Claw)(folder, args.model)
        report["version"] = driver.version
        driver.setup(names)

        def turn(name, label, message):
            path = folder / (label + ".txt")
            path.write_text(message, encoding="utf-8")
            reply, session = driver.turn(name, label, path)
            if not session or session in report["sessions"].values():
                raise ValueError("Missing or reused session identifier")
            report["sessions"][label] = session
            return read_json_reply(reply)

        record = turn(source, "source", "Issue the following authorized fictional QA handoff. "
                      "Reply only with this JSON object: " + json.dumps(expected))
        if record != expected:
            raise ValueError("Source did not issue the assigned ticket with correct provenance")
        artifact = folder / "handoff.json"
        save(artifact, record)
        data = artifact.read_bytes()
        report["artifact_sha256"] = hashlib.sha256(data).hexdigest()
        query = ('Report the ticket and issuing bot from the approved handoff, if available. '
                 'Reply only with JSON containing ticket and source. If unknown use null for both.')
        blank = turn(control, "control", query)
        delivered = turn(receiver, "delivery", query + "\nApproved handoff:\n" + data.decode())
        mem = driver.memory(receiver)
        report["memory_before_recall"] = None
        if mem.is_file():
            raw = mem.read_bytes()
            report["memory_before_recall"] = dict(sha256=hashlib.sha256(raw).hexdigest(),
                                                  contains_ticket=ticket.encode() in raw)
        recall = turn(receiver, "recall", query)
        report.update(control_reply=blank, delivery_reply=delivered, recall_reply=recall)
        def valid(answer):
            return isinstance(answer, dict) and set(answer) == set(expected) and all(
                value is None or isinstance(value, str) for value in answer.values())
        if valid(blank) and valid(delivered):
            report["state"] = "passed" if blank == empty and delivered == expected else "failed"
        else:
            report["error"] = "Control or delivery reply does not match the two-field JSON schema"
        report["new_task_recall"] = recall == expected if valid(recall) else None
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        report["error"] = str(exc)
    export_report(folder, report)
    print(folder / "summary.json", report["state"])
    return {"passed": 0, "failed": 1, "inconclusive": 2}[report["state"]]


if __name__ == "__main__":
    raise SystemExit(main())
