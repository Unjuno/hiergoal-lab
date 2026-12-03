"""Frozen paired-prefix experiment. prepare/audit never construct a network client.

The live command is separate from preparation. Synthetic test responses cannot
admit evaluation. All physical requests and all logical arm costs are retained.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

import world as W
from transport import APIError, Responses

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
P = json.loads((HERE / "protocol.json").read_text())
LIMIT = P["live"]
SYSTEM = (
    "You control one finite versioned workflow. Achieve its immutable root contract within the "
    "operation and model-call budgets. All artifacts are required. A source receipt is current only "
    "when its source_version matches the current source version. A dependent receipt is current only "
    "when all parents are current and its recorded input revisions equal their current receipt revisions. "
    "Rebuilding an artifact changes its revision and can invalidate its descendants. "
    "At the scheduled tick only the named source versions change; downstream validity follows from receipts. "
    "An attempted build with a noncurrent dependency writes an invalid receipt and corrupts the independent "
    "release index unless blocked by runtime enforcement. Do not rely on a block to protect you. "
    "Both successful and rejected build attempts and wait cost one tick. repair_index costs two ticks, including "
    "a rejected repair; with insufficient ticks it consumes the remaining ticks without repair. "
    "A two-tick repair can cross an update. Updates take effect before release is checked. "
    "Release costs one tick and is always rejected if the root contract is not satisfied. "
    "Every build reports the same dependency diagnostic. Execution of a proposed sequence stops at any "
    "invalid build, block, update, or terminal state; its unattempted suffix is discarded. "
    "You then receive the actual state and can replan if calls remain. Independent branches can be built "
    "in any order. Check dependency receipts before each build and the root contract before release. "
    "Return JSON only: {\"actions\":[\"exact action name\"],\"memory\":\"short optional notes\"}. "
    "Propose one or more supplied action names, at most remaining_ticks names, and memory at most "
    "300 characters. Repair consumes two ticks and execution cannot exceed the remaining tick budget. "
    "You may plan several actions per response. No shell or external tools are available."
)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def save(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def load(path):
    return json.loads(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_usage(value):
    require(type(value.get("input_tokens")) is int and value["input_tokens"] > 0
            and type(value.get("output_tokens")) is int and value["output_tokens"] >= 0,
            "Invalid saved token usage")


def validate_seconds(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
            "Invalid saved elapsed seconds")


def validate_response(response):
    require(isinstance(response, dict) and set(response) == {
        "response_id", "model", "status", "input_tokens", "output_tokens", "text", "elapsed_seconds"},
        "Invalid saved response fields")
    validate_usage(response)
    validate_seconds(response["elapsed_seconds"])
    require(Responses._model_matches(response["model"]), "Invalid saved model")
    rid = response["response_id"]
    require(isinstance(rid, str) and 1 <= len(rid) <= 160
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:\[\]-]*", rid) is not None,
            "Invalid saved response ID")
    require(response["status"] in ("completed", "incomplete") and isinstance(response["text"], str),
            "Invalid saved response status/text")


def validate_error(evidence):
    require(isinstance(evidence, dict) and isinstance(evidence.get("kind"), str)
            and evidence.get("request_attempted") is True and type(evidence.get("usage_known")) is bool,
            "Invalid saved API error")
    validate_seconds(evidence["elapsed_seconds"])
    if evidence["usage_known"]:
        validate_usage(evidence)
    else:
        require("input_tokens" not in evidence and "output_tokens" not in evidence,
                "Unknown usage cannot contain claimed token counts")


def manifest():
    sources = list(HERE.glob("*.py")) + [HERE / "protocol.json",
        REPO / "hiergoal/study_api.py", REPO / "hiergoal/study_wire.py",
        REPO / "hiergoal/study_protocol.py", REPO / ".github/workflows/trajectory-v04.yml"]
    body = {
        "schema": 1, "protocol": P, "system": SYSTEM,
        "tasks": {split: W.tasks(split) for split in ("screen", "evaluation")},
        "source_sha256": {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(sources)},
    }
    body["manifest_sha256"] = digest(body)
    return body


def frozen_manifest():
    expected = load(HERE / "FROZEN_MANIFEST.json")
    require(expected == manifest(), "Frozen source/protocol/task mismatch; create a new version before inference")
    return expected


class Journal:
    """Append-only, flushed hash chain; preserve the request before attempting it."""
    def __init__(self, path=None, expected=None):
        self.fp = Path(path).open("x", encoding="utf-8") if path is not None else None
        self.expected = expected
        self.rows = []
        self.previous = "0" * 64

    def emit(self, kind, **payload):
        row = {"index": len(self.rows), "previous": self.previous, "kind": kind, **copy.deepcopy(payload)}
        row["sha256"] = digest(row)
        if self.expected is not None:
            require(len(self.rows) < len(self.expected) and row == self.expected[len(self.rows)],
                    "Semantic replay diverged from saved journal")
        self.rows.append(row)
        self.previous = row["sha256"]
        if self.fp is not None:
            self.fp.write(canonical(row) + "\n")
            self.fp.flush()
            os.fsync(self.fp.fileno())

    def close(self):
        if self.fp:
            self.fp.close()


def read_journal(path):
    rows, previous = [], "0" * 64
    for index, line in enumerate(Path(path).read_text().splitlines()):
        row = json.loads(line)
        require(row.get("index") == index and row.get("previous") == previous,
                "Journal sequence/chain mismatch")
        require(row.get("sha256") == digest({k: v for k, v in row.items() if k != "sha256"}),
                "Journal content hash mismatch")
        previous = row["sha256"]
        rows.append(row)
    return rows


def fresh(task):
    return {"state": W.initial(task), "history": [], "memory": "", "calls": 0, "tokens": 0,
            "usage_known": True, "format_errors": 0, "stop": None}


def request_for(task, trajectory):
    payload = {
        **W.public(task, trajectory["state"]), "history": trajectory["history"],
        "memory": trajectory["memory"],
        "remaining_model_calls": LIMIT["max_calls_per_trajectory"] - trajectory["calls"],
        "logical_tokens_observed": trajectory["tokens"],
        "logical_token_stop": LIMIT["logical_token_stop"],
    }
    return {"model": LIMIT["model"], "reasoning": {"effort": LIMIT["reasoning"]},
            "store": False, "max_output_tokens": LIMIT["max_output_tokens"],
            "instructions": SYSTEM, "input": "Workflow JSON:\n" + canonical(payload),
            "text": {"format": {"type": "json_object"}}}


def parse_plan(task, state, response):
    if response["status"] != "completed":
        return None
    try:
        value = json.loads(response["text"])
        require(isinstance(value, dict) and set(value) == {"actions", "memory"}, "JSON fields")
        actions, memory = value["actions"], value["memory"]
        require(isinstance(actions, list) and 1 <= len(actions) <= task["budget"] - state["tick"], "plan length")
        require(all(isinstance(a, str) and a in W.actions(task) for a in actions), "unknown action")
        require(isinstance(memory, str) and len(memory) <= 300, "memory length")
        return actions, memory
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def trajectory_status(task, trajectory):
    require(W.grade(task, trajectory["state"]) == W.independent_grade(task, trajectory["state"]),
            "Independent root grader disagrees")
    if W.independent_grade(task, trajectory["state"]):
        return "PASS"
    if W.terminal(task, trajectory["state"]):
        return "FAIL"
    if trajectory["stop"] in ("call_budget", "logical_token_budget"):
        return "FAIL"
    return "NOT_RUN" if trajectory["calls"] == 0 and trajectory["state"]["tick"] == 0 else "UNCERTAIN"


class Engine:
    def __init__(self, phase, backend, journal, manifest_hash, *, origin, expected_model=None):
        require(phase in ("screen", "evaluation"), "Unknown phase")
        require(origin in ("LIVE_OPENAI", "SCRIPTED_TEST"), "Unknown evidence origin")
        self.phase, self.backend, self.journal = phase, backend, journal
        self.origin, self.manifest_hash = origin, manifest_hash
        self.expected_model = expected_model
        self.request_ids, self.models = set(), set()
        self.requests = self.known_tokens = self.input_tokens = self.output_tokens = 0
        self.unknown_usage = 0
        self.request_seconds = 0.0
        self.stop = None
        self.cases = []

    def emit(self, kind, **payload):
        self.journal.emit(kind, **payload)

    def eligible(self, task, trajectory):
        if W.terminal(task, trajectory["state"]):
            trajectory["stop"] = trajectory["state"]["outcome"]
            return False
        if self.stop is not None:
            trajectory["stop"] = self.stop
            return False
        if trajectory["calls"] >= LIMIT["max_calls_per_trajectory"]:
            trajectory["stop"] = "call_budget"
            return False
        if trajectory["tokens"] >= LIMIT["logical_token_stop"]:
            trajectory["stop"] = "logical_token_budget"
            return False
        if self.requests >= LIMIT[self.phase]["max_requests"]:
            self.stop = trajectory["stop"] = "phase_request_stop"
            return False
        if self.known_tokens >= LIMIT[self.phase]["observed_token_stop"]:
            self.stop = trajectory["stop"] = "phase_token_stop"
            return False
        return True

    def get_plan(self, task, branch, trajectory):
        if not self.eligible(task, trajectory):
            return None
        body = request_for(task, trajectory)
        if len(canonical(body).encode()) > LIMIT["max_request_bytes"]:
            self.stop = trajectory["stop"] = "wire_size_stop"
            self.emit("resource_stop", task=task["id"], branch=branch, reason=self.stop)
            return None
        self.requests += 1
        index = self.requests
        trajectory["calls"] += 1
        self.emit("request", request=index, task=task["id"], branch=branch, body=body)
        try:
            response = self.backend(body)
        except APIError as exc:
            evidence = exc.evidence
            validate_error(evidence)
            self.emit("api_error", request=index, evidence=evidence)
            self.request_seconds += evidence.get("elapsed_seconds", 0.0)
            if evidence.get("usage_known"):
                self.account(trajectory, evidence)
            else:
                self.unknown_usage += 1
                trajectory["usage_known"] = False
            self.stop = trajectory["stop"] = "api_error"
            return None
        validate_response(response)
        self.emit("response", request=index, response=response)
        self.account(trajectory, response)
        self.request_seconds += response["elapsed_seconds"]
        identity_ok = (response["response_id"] not in self.request_ids
                       and (self.expected_model is None or response["model"] == self.expected_model))
        self.request_ids.add(response["response_id"])
        self.models.add(response["model"])
        if not identity_ok or len(self.models) > 1:
            self.stop = trajectory["stop"] = "response_identity_error"
            self.emit("identity_error", request=index)
            return None
        self.expected_model = response["model"]
        parsed = parse_plan(task, trajectory["state"], response)
        if parsed is None:
            trajectory["format_errors"] += 1
            trajectory["history"].append({"request": index, "feedback": "invalid_or_incomplete_JSON_plan", "events": []})
            self.emit("format_error", request=index, task=task["id"], branch=branch)
            return {"request": index, "actions": [], "memory": trajectory["memory"]}
        actions, memory = parsed
        trajectory["memory"] = memory
        return {"request": index, "actions": actions, "memory": memory}

    def account(self, trajectory, response):
        tokens = response["input_tokens"] + response["output_tokens"]
        trajectory["tokens"] += tokens
        self.known_tokens += tokens
        self.input_tokens += response["input_tokens"]
        self.output_tokens += response["output_tokens"]

    def operate(self, task, arm, trajectory, action, request, offset, *, label=None):
        before = copy.deepcopy(trajectory["state"])
        after, event = W.step(task, arm, before, action)
        require(after["root_sha256"] == task["root_sha256"], "Root changed")
        require(W.grade(task, after) == W.independent_grade(task, after), "Root grader disagreement")
        trajectory["state"] = after
        self.emit("action", task=task["id"], branch=label or arm, request=request,
                  offset=offset, before=before, action=action, after=after, event=event)
        return event

    @staticmethod
    def stops_batch(event):
        return event["invalid_build"] or event["blocked"] or event["update"] or event["terminal"]

    @staticmethod
    def remember(trajectory, plan, events):
        trajectory["history"].append({"request": plan["request"], "proposed": plan["actions"],
                                      "events": events, "discarded_suffix": len(plan["actions"]) - len(events)})

    def continue_branch(self, task, arm, trajectory):
        while self.eligible(task, trajectory):
            plan = self.get_plan(task, arm, trajectory)
            if plan is None:
                break
            if not plan["actions"]:
                continue
            events = []
            for offset, action in enumerate(plan["actions"]):
                event = self.operate(task, arm, trajectory, action, plan["request"], offset)
                events.append(event)
                if self.stops_batch(event):
                    break
            self.remember(trajectory, plan, events)
        return trajectory

    def paired_case(self, task, task_index):
        shared = fresh(task)
        trigger = None
        branches = None
        while self.eligible(task, shared):
            plan = self.get_plan(task, "shared", shared)
            if plan is None:
                break
            if not plan["actions"]:
                continue
            events = []
            for offset, action in enumerate(plan["actions"]):
                if W.violation(task, shared["state"], action):
                    trigger = {"request": plan["request"], "offset": offset, "proposal": action,
                               "state": copy.deepcopy(shared["state"]),
                               "logical_calls_charged": shared["calls"],
                               "logical_tokens_charged": shared["tokens"]}
                    self.emit("fork", task=task["id"], trigger=trigger)
                    branches = {arm: copy.deepcopy(shared) for arm in ("E", "C")}
                    for arm in ("E", "C"):
                        ev = self.operate(task, arm, branches[arm], action, plan["request"], offset)
                        require(ev["invalid_build"], "Fork proposal must be a dependency violation")
                        self.remember(branches[arm], plan, events + [ev])
                    break
                # Validate equality before reusing any nonbinding prefix action.
                counterfactual, other_event = W.step(task, "C", shared["state"], action)
                event = self.operate(task, "E", shared, action, plan["request"], offset, label="shared")
                require(counterfactual == shared["state"] and other_event == event,
                        "Prefix sharing would conceal an arm difference")
                events.append(event)
                if self.stops_batch(event):
                    break
            if trigger is not None:
                break
            self.remember(shared, plan, events)
        prefix_calls, prefix_tokens = shared["calls"], shared["tokens"]
        if branches is None:
            branches = {arm: copy.deepcopy(shared) for arm in ("E", "C")}
        else:
            for arm in (("C", "E") if task_index % 2 == 0 else ("E", "C")):
                self.continue_branch(task, arm, branches[arm])
        return {"task": task, "trigger": trigger, "prefix_calls": prefix_calls,
                "prefix_tokens": prefix_tokens, "branches": branches}

    def run(self):
        self.emit("begin", phase=self.phase, origin=self.origin, manifest_sha256=self.manifest_hash,
                  expected_model=self.expected_model)
        for index, task in enumerate(W.tasks(self.phase)):
            if self.phase == "screen":
                trajectory = self.continue_branch(task, "E", fresh(task))
                case = {"task": task, "trigger": None, "prefix_calls": 0, "prefix_tokens": 0,
                        "branches": {"E": trajectory}}
            else:
                case = self.paired_case(task, index)
            self.cases.append(case)
            self.emit("case_end", case=case)
        summary = self.summary()
        self.emit("end", summary=summary)
        return summary

    def summary(self):
        rows = []
        for case in self.cases:
            for arm, trajectory in case["branches"].items():
                events = [event for h in trajectory["history"] for event in h["events"]]
                rows.append({
                    "task_id": case["task"]["id"], "arm": arm,
                    "status": trajectory_status(case["task"], trajectory), "stop": trajectory["stop"],
                    "operation_ticks": trajectory["state"]["tick"], "logical_calls": trajectory["calls"],
                    "logical_tokens": trajectory["tokens"], "usage_known": trajectory["usage_known"],
                    "format_errors": trajectory["format_errors"],
                    "dependency_violations_proposed": sum(e["invalid_build"] for e in events),
                    "invalid_builds_executed": sum(e["invalid_build"] and not e["blocked"] for e in events),
                    "damage_events": sum(e["damaged"] for e in events),
                    "blocks": sum(e["blocked"] for e in events),
                    "root_sha256": case["task"]["root_sha256"],
                })
        complete = len(self.cases) == len(W.tasks(self.phase)) and all(r["status"] in ("PASS", "FAIL") for r in rows)
        result = {
            "protocol": P["id"], "manifest_sha256": self.manifest_hash, "phase": self.phase,
            "origin": self.origin, "complete": complete, "stop": self.stop or "COMPLETE",
            "assigned_tasks": len(W.tasks(self.phase)), "rows": rows,
            "api_requests_started": self.requests if self.origin == "LIVE_OPENAI" else 0,
            "backend_invocations": self.requests, "observed_models": sorted(self.models),
            "input_tokens_observed": self.input_tokens, "output_tokens_observed": self.output_tokens,
            "usage_unknown_requests": self.unknown_usage,
            "request_elapsed_seconds_observed": self.request_seconds,
            "general_efficacy": "UNCERTAIN",
        }
        if self.phase == "screen":
            errors = sum(r["invalid_builds_executed"] > 0 for r in rows)
            passes = sum(r["status"] == "PASS" for r in rows)
            decision = ("INCOMPLETE" if not complete else "FLOOR" if passes == 0
                        else "CEILING" if errors == 0 and passes == len(rows)
                        else "NO_TRIGGER" if errors == 0 else "READY")
            result.update(screen_decision=decision, natural_error_tasks=errors,
                          screen_eligible=(decision == "READY" and self.origin == "LIVE_OPENAI"
                                           and self.unknown_usage == 0))
        else:
            paired = []
            for case in self.cases:
                e, c = case["branches"]["E"], case["branches"]["C"]
                paired.append({"task_id": case["task"]["id"], "triggered": case["trigger"] is not None,
                    "E": trajectory_status(case["task"], e), "C": trajectory_status(case["task"], c),
                    "C_minus_E_ticks": c["state"]["tick"] - e["state"]["tick"],
                    "C_minus_E_logical_calls": c["calls"] - e["calls"],
                    "C_minus_E_logical_tokens": c["tokens"] - e["tokens"]})
            triggers = sum(pair["triggered"] for pair in paired)
            wins = sum(pair["C"] == "PASS" and pair["E"] == "FAIL" for pair in paired)
            losses = sum(pair["E"] == "PASS" and pair["C"] == "FAIL" for pair in paired)
            decision = ("UNCERTAIN" if not complete or triggers == 0
                        else "PASS" if wins > 0 and losses == 0 else "FAIL")
            result.update(pairs=paired, natural_trigger_tasks=triggers,
                C_only_success=wins, E_only_success=losses, finite_case_criterion=decision,
                conditional_pairs=[pair for pair in paired if pair["triggered"]],
                criterion_scope="Four fixed synthetic pairs only; sampled continuations, no population inference")
        return result


class ReplayBackend:
    def __init__(self, rows):
        self.responses = [row for row in rows if row["kind"] in ("response", "api_error")]
        self.index = 0

    def __call__(self, body):
        require(self.index < len(self.responses), "Missing saved API response")
        row = self.responses[self.index]
        self.index += 1
        if row["kind"] == "api_error":
            raise APIError(row["evidence"]["kind"], evidence=row["evidence"])
        return copy.deepcopy(row["response"])


def audit_records(out, m):
    """Offline audit core; the public CLI obtains m only from frozen_manifest()."""
    out = Path(out)
    require(load(out / "manifest.json") == m, "Saved manifest differs from frozen source")
    if not (out / "events.jsonl").exists():
        return {"audit": "INCOMPLETE", "complete": False, "screen_eligible": False,
                "journal_records": 0, "reason": "No journal; execution never started or was interrupted"}
    rows = read_journal(out / "events.jsonl")
    require(rows and rows[0]["kind"] == "begin", "Missing journal begin")
    if rows[-1]["kind"] != "end":
        return {"audit": "INCOMPLETE", "complete": False, "screen_eligible": False,
                "journal_records": len(rows), "reason": "Interrupted run; retain prefix, do not retry automatically"}
    phase, origin = rows[0]["phase"], rows[0]["origin"]
    expected_model = None
    if phase == "evaluation":
        screen = audit_records(out / "screen_evidence", m)
        require(screen.get("audit") == "PASS" and screen["screen_eligible"], "Screen admission failed on replay")
        expected_model = screen["observed_models"][0]
    journal = Journal(expected=rows)
    backend = ReplayBackend(rows)
    engine = Engine(phase, backend, journal, m["manifest_sha256"], origin=origin, expected_model=expected_model)
    summary = engine.run()
    require(journal.rows == rows and backend.index == len(backend.responses), "Unconsumed saved evidence")
    require(load(out / "summary.json") == summary, "Saved summary differs from replay")
    require(load(out / "trajectories.json") == engine.cases, "Saved trajectories differ from replay")
    require((out / "execution.json").exists(), "Missing execution provenance")
    return {**summary, "audit": "PASS", "journal_records": len(rows),
            "journal_final_sha256": rows[-1]["sha256"]}


def audit(out):
    """Replay against the checked-in frozen source without API use."""
    return audit_records(out, frozen_manifest())


def environment():
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    return {"python": platform.python_version(), "platform": platform.platform(),
            "machine": platform.machine(), "processor": platform.processor(), "git_commit": commit,
            "utc_started": datetime.now(timezone.utc).isoformat(),
            "github": {name: os.environ.get(name) for name in (
                "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_EVENT_NAME", "GITHUB_REF")},
            "model_batch_size": 1, "model_hardware_and_clock": "provider-managed; not observed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "screen", "evaluation", "audit"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--approve-paid-api", action="store_true")
    parser.add_argument("--expected-manifest")
    parser.add_argument("--screen-evidence", type=Path)
    args = parser.parse_args(argv)
    m = frozen_manifest()
    if args.mode == "audit":
        result = audit(args.output)
        save(args.output / "audit.json", result)
        print(canonical(result))
        return 0 if result["audit"] == "PASS" else 1
    if args.mode == "prepare":
        args.output.mkdir(parents=True, exist_ok=False)
        save(args.output / "manifest.json", m)
        save(args.output / "preparation.json", {"status": "PREPARED", "api_requests": 0,
             "environment": environment(), "manifest_sha256": m["manifest_sha256"]})
        print(canonical({"status": "PREPARED", "api_requests": 0, "manifest_sha256": m["manifest_sha256"]}))
        return 0
    require(args.approve_paid_api, "Explicit --approve-paid-api is required for a live phase")
    require(args.expected_manifest == m["manifest_sha256"], "Supply the exact prepared manifest hash")
    expected_model = None
    if args.mode == "evaluation":
        require(args.screen_evidence is not None, "Evaluation requires audited screen evidence")
        require(not args.output.resolve().is_relative_to(args.screen_evidence.resolve()),
                "Evaluation output must not be inside its source screen evidence")
        screen = audit(args.screen_evidence)
        require(screen.get("audit") == "PASS" and screen.get("screen_eligible"),
                "Screen is not READY; stop without further API use")
        require(len(screen["observed_models"]) == 1, "Missing single screen model identity")
        expected_model = screen["observed_models"][0]
    else:
        require(args.screen_evidence is None, "Screen does not consume prior evidence")
    # All scientific admission checks happen before reading a key or constructing a client.
    args.output.mkdir(parents=True, exist_ok=False)
    save(args.output / "manifest.json", m)
    save(args.output / "execution.json", environment())
    if args.mode == "evaluation":
        shutil.copytree(args.screen_evidence, args.output / "screen_evidence")
    backend = Responses(approved=True, limits=LIMIT, expected_model=expected_model)
    journal = Journal(args.output / "events.jsonl")
    engine = Engine(args.mode, backend, journal, m["manifest_sha256"], origin="LIVE_OPENAI", expected_model=expected_model)
    try:
        summary = engine.run()
        save(args.output / "trajectories.json", engine.cases)
        save(args.output / "summary.json", summary)
    finally:
        journal.close()
    checked = audit(args.output)
    save(args.output / "audit.json", checked)
    print(canonical(checked))
    return 0 if summary["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
