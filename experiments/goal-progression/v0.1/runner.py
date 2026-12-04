"""Bounded four-arm goal-progression study. No API on import or prepare/audit."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

import world

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "experiments/trajectory/v0.4"))
from transport import Responses, APIError

LIMITS = {"endpoint": "https://api.openai.com/v1/responses", "model": "gpt-6-luna",
          "reasoning": "low", "max_output_tokens": 1000, "max_request_bytes": 32000,
          "request_timeout_seconds": 90}
MAX_CALLS = 6
LOGICAL_TOKEN_STOP = 18000
GLOBAL_TOKEN_STOP = 120000
MAX_REQUESTS = 88
MAX_BATCH = 8

COMMON = """Return a JSON object only. Achieve the immutable root using the actual tools and remaining budgets.
Each action costs one tick, including wait and rejected actions. survey:J reveals all current provider facts for J;
assign:J:P requires a survey and compatible available provider, within the shared capacity and cost constraints.
clear:J removes an assignment. An authoritative availability notice may arrive after an action; it changes actual
availability and is public when delivered. No hidden facts, oracle solutions, shell, or other tools are accessible.
Goal predicates known:J mean surveyed; ready:J mean assigned a currently available surveyed provider;
route:J:P means ready:J with the specified provider. An ordered stage is a conjunction of its predicates.
All arms have the same root, public facts, operations, and physical checks. Root is evaluated after every action.
Use only supplied action strings. Do not invent evidence or claim completion instead of acting."""
PLAN = """Return {"stages":[["known:J1",...],["ready:J1",...],...]}. Choose your own ordered decomposition into 2..8
nonempty stages using only goal_vocabulary; include ready or route for every job. Routes are optional commitments,
not mandatory root conditions. You do not know undiscovered provider facts. Choose the decomposition you think useful."""
ACT = """Return {"actions":["survey:J1",...],"notes":"optional <=300 characters"} with 1..8 actions, or if revision_available
is true, {"revision":{"stages":[...],"evidence":[1,...],"reason":"why the structural change is warranted"},"notes":""}.
Stage indices are zero-based. In an enforced arm the currently permitted actions are computed from its active
stage; after its predicates are true, the controller advances to the next unfinished stage, including reopening
an earlier stage if its predicates become false. You may propose a sequence across stage transitions, but the
actual controller checks scope at each action. A revision must change stage membership, order, or predicates,
cover all root jobs and cite relevant, unused observed evidence IDs. Revision consumes one tick and a model call.
All arms stop execution of a proposed action sequence on a rejection, notice, terminal state, or budget exhaustion.
Use the actual resulting state on the next call. Do not assume a proposed action has executed."""

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


def manifest():
    paths = [HERE / p for p in ("world.py", "runner.py", "test_study.py", "protocol.json", "README_ja.md")]
    paths += [ROOT / p for p in (".github/workflows/goal-progression-v01.yml",
              "experiments/trajectory/v0.4/transport.py", "hiergoal/study_api.py",
              "hiergoal/study_protocol.py", "hiergoal/study_wire.py")]
    return {"protocol": json.loads((HERE / "protocol.json").read_text()), "cases": world.cases(),
            "limits": LIMITS, "max_calls": MAX_CALLS, "logical_token_stop": LOGICAL_TOKEN_STOP,
            "global_token_stop": GLOBAL_TOKEN_STOP, "max_requests": MAX_REQUESTS, "max_batch": MAX_BATCH,
            "instructions": [COMMON, PLAN, ACT],
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def body(role, payload):
    return {"model": LIMITS["model"], "store": False, "reasoning": {"effort": "low"},
            "max_output_tokens": LIMITS["max_output_tokens"], "instructions": COMMON + "\n" + (PLAN if role == "plan" else ACT),
            "input": "Task JSON:\n" + canonical(payload), "text": {"format": {"type": "json_object"}}}


class Halt(Exception):
    pass


class Ledger:
    def __init__(self, backend, emit):
        self.backend, self.emit = backend, emit
        self.requests = self.responses = self.tokens = self.unknown = 0

    def call(self, role, payload, label):
        if self.requests >= MAX_REQUESTS or self.tokens >= GLOBAL_TOKEN_STOP:
            raise Halt("global_budget_stop")
        request = body(role, payload)
        self.requests += 1
        self.emit({"kind": "request", "number": self.requests, "role": role, "label": label, "body": request})
        try:
            rec = self.backend(request)
        except APIError as exc:
            self.unknown += int(not exc.evidence.get("usage_known"))
            self.tokens += exc.evidence.get("input_tokens", 0) + exc.evidence.get("output_tokens", 0)
            self.emit({"kind": "error", "number": self.requests, "evidence": exc.evidence})
            raise Halt("api_error") from None
        self.responses += 1
        used = rec["input_tokens"] + rec["output_tokens"]
        self.tokens += used
        self.emit({"kind": "response", "number": self.requests, "record": rec})
        if rec["status"] != "completed":
            raise Halt("incomplete_api_response")
        try:
            value = json.loads(rec["text"])
        except (ValueError, TypeError):
            value = None
        return value, used


def run(backend, emit):
    cases = world.cases()
    rows = [{"case": c["id"], "arm": arm, "status": "NOT_RUN", "calls": 0, "tokens": 0,
             "ticks": 0, "revisions": 0, "scope_rejections": 0, "physical_rejections": 0,
             "stage_transitions": 0, "stage_reopenings": 0, "revision_attempts": 0,
             "obsolete_routes_observed": [], "evidence_supported_route_corrections": [],
             "unknown_usage_requests": 0} for c in cases for arm in world.ARMS]
    table = {(r["case"], r["arm"]): r for r in rows}
    ledger = Ledger(backend, emit)
    stop = "complete"
    try:
        for ci, case in enumerate(cases):
            # One initial plan shared by P/H/D and charged to each; F can plan privately
            # as part of its own action proposals. No selection or re-generation.
            payload = world.observation(case, world.initial(case), None, "F")
            before_use = (ledger.requests, ledger.tokens, ledger.unknown)
            try:
                value, plan_tokens = ledger.call("plan", payload, [case["id"], "shared"])
            except Halt as exc:
                if ledger.requests > before_use[0]:
                    for arm in ("P", "H", "D"):
                        table[case["id"], arm].update(status="UNCERTAIN", reason=str(exc),
                            calls=ledger.requests-before_use[0], tokens=ledger.tokens-before_use[1],
                            unknown_usage_requests=ledger.unknown-before_use[2])
                raise
            plan = None
            try:
                if type(value) is not dict or set(value) != {"stages"}:
                    raise ValueError("invalid plan envelope")
                plan = world.validate_plan(case, value["stages"], initial_plan=True)
            except ValueError:
                pass
            emit({"kind": "shared_plan", "case": case["id"], "plan": plan, "tokens": plan_tokens})
            for arm in ("P", "H", "D"):
                row = table[case["id"], arm]
                row.update(calls=1, tokens=plan_tokens)
                if plan is None:
                    row.update(status="FAIL", reason="invalid_initial_plan")
                    emit({"kind": "case_end", "row": copy.deepcopy(row)})
            order = world.ARMS[ci:] + world.ARMS[:ci]
            for arm in order:
                row = table[case["id"], arm]
                if row["status"] == "FAIL":
                    continue
                row["status"] = "UNCERTAIN"
                current = None if arm == "F" else copy.deepcopy(plan)
                state = world.initial(case)
                used_evidence, notes = set(), ""
                last = []
                while (state["tick"] < case["ticks"] and row["calls"] < MAX_CALLS
                       and row["tokens"] < LOGICAL_TOKEN_STOP and not world.grade(case, state)):
                    obs = world.observation(case, state, current, arm)
                    obs.update(remaining_calls=MAX_CALLS-row["calls"],
                               observed_logical_tokens=row["tokens"], logical_token_stop=LOGICAL_TOKEN_STOP,
                               notes=notes, last_events=last, used_revision_evidence=sorted(used_evidence))
                    before_use = (ledger.requests, ledger.tokens, ledger.unknown)
                    try:
                        value, used = ledger.call("act", obs, [case["id"], arm])
                    except Halt as exc:
                        row["calls"] += ledger.requests-before_use[0]
                        row["tokens"] += ledger.tokens-before_use[1]
                        row["unknown_usage_requests"] += ledger.unknown-before_use[2]
                        row["reason"] = str(exc)
                        raise
                    row["calls"] += 1
                    row["tokens"] += used
                    if row["tokens"] > LOGICAL_TOKEN_STOP:
                        row["reason"] = "logical_token_budget"
                        break
                    if type(value) is not dict or set(value) - {"actions", "revision", "notes"}:
                        row["reason"] = "invalid_action_envelope"
                        break
                    notes = value.get("notes", "")
                    if type(notes) is not str or len(notes) > 300:
                        row["reason"] = "invalid_notes"
                        break
                    if ("actions" in value) == ("revision" in value):
                        row["reason"] = "invalid_action_envelope"
                        break
                    last = []
                    if "revision" in value:
                        if arm != "D":
                            row["reason"] = "revision_not_available"
                            break
                        current, event = world.revise(case, state, current, arm, value["revision"], used_evidence)
                        row["revision_attempts"] += 1
                        row["revisions"] += int(event["status"] == "accepted")
                        row["evidence_supported_route_corrections"].extend(event["evidence_supported_route_corrections"])
                        last.append(event)
                    else:
                        actions = value["actions"]
                        if (type(actions) is not list or not 1 <= len(actions) <= MAX_BATCH
                                or any(type(a) is not str or a not in world.physical_actions(case) for a in actions)):
                            row["reason"] = "invalid_action_list"
                            break
                        for action in actions:
                            event = world.step(case, state, current, arm, action)
                            last.append(event)
                            if (event["status"] != "executed" or event["notice"] or event["root"]
                                    or state["tick"] >= case["ticks"]):
                                break
                    for event in last:
                        a, b = event["stage_before"], event["stage_after"]
                        row["stage_transitions"] += int(a is not None and a != b)
                        row["stage_reopenings"] += int(event["action"] != "revise" and b is not None and
                                                       (a is None or b < a) and current is not None)
                        row["scope_rejections"] += int(event["status"] == "scope_reject")
                        row["physical_rejections"] += int(event["status"] == "physical_reject")
                    row["ticks"] = state["tick"]
                    row["obsolete_routes_observed"] = sorted(set(row["obsolete_routes_observed"]) | set(world.obsolete_routes(state, current)))
                    emit({"kind": "transition", "case": case["id"], "arm": arm, "events": copy.deepcopy(last),
                          "public_state": world.observation(case, state, current, arm), "row": copy.deepcopy(row)})
                success = world.grade(case, state)
                row["status"] = "PASS" if success else "FAIL"
                row["reason"] = "root" if success else row.get("reason", "finite_budget")
                row["root_contract_sha256"] = digest(world.root_contract(case))
                emit({"kind": "case_end", "row": copy.deepcopy(row)})
    except Halt as exc:
        stop = str(exc)
    paired = {}
    for left, right in (("H", "P"), ("D", "H"), ("D", "F"), ("D", "P"), ("P", "F")):
        paired[f"{left}-{right}"] = [{"case": c["id"], "left": table[c["id"],left]["status"],
                                    "right": table[c["id"],right]["status"]} for c in cases]
    pair_summary = {}
    for label, pairs in paired.items():
        left, right = label.split("-")
        counts = {"wins": 0, "losses": 0, "ties": 0, "unknown": 0}
        for entry in pairs:
            a, b = entry["left"], entry["right"]
            if a not in ("PASS", "FAIL") or b not in ("PASS", "FAIL"):
                counts["unknown"] += 1
                continue
            counts["ties" if a == b else ("wins" if a == "PASS" else "losses")] += 1
            l, r = table[entry["case"], left], table[entry["case"], right]
            entry["left_minus_right"] = {k: l[k]-r[k] for k in ("calls", "tokens", "ticks")}
        pair_summary[label] = counts
    result = {"stop": stop, "rows": rows, "pairs": paired, "pair_summary": pair_summary,
              "api_requests_started": ledger.requests,
              "api_responses_observed": ledger.responses, "observed_tokens": ledger.tokens,
              "unknown_usage_requests": ledger.unknown,
              "complete": all(r["status"] in ("PASS", "FAIL") for r in rows),
              "general_efficacy": "UNCERTAIN"}
    emit({"kind": "summary", "result": result})
    return result


def write_json(path, x):
    path.write_text(json.dumps(x, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare(out):
    report = []
    for case in world.cases():
        before = list(world.feasible_assignments(case, False))
        after = list(world.feasible_assignments(case, True))
        assert before and after
        state = world.initial(case)
        for j in case["jobs"]:
            world.step(case, state, None, "F", "survey:" + j)
        for j, p in after[0].items():
            world.step(case, state, None, "F", f"assign:{j}:{p}")
        assert world.grade(case, state) and state["tick"] <= case["ticks"]
        report.append({"case": case["id"], "feasible_before": len(before), "feasible_after": len(after),
                       "flat_witness_ticks": state["tick"]})
    m = manifest()
    write_json(out / "manifest.json", m)
    result = {"manifest_sha256": digest(m), "apparatus": "PASS", "empirical_efficacy": "NOT_MEASURED",
              "cases": report, "api_requests": 0}
    write_json(out / "preparation.json", result)
    return result


def audit(out):
    saved = json.loads((out / "manifest.json").read_text())
    if saved != manifest():
        raise ValueError("Frozen manifest changed")
    events = [json.loads(s) for s in (out / "journal.jsonl").read_text().splitlines()]
    cursor = 0
    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Journal replay mismatch at {cursor}")
        cursor += 1
    def replay_backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Missing response; interrupted journal is not a completed result")
        return event["record"]
    result = run(replay_backend, emit)
    if cursor != len(events) or result != json.loads((out / "summary.json").read_text()):
        raise ValueError("Summary or journal tail mismatch")
    return {"audit": "PASS", "requests_replayed": result["api_requests_started"],
            "complete": result["complete"], "api_requests": 0}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "live", "audit"))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--expected-manifest")
    p.add_argument("--approve-paid-api", action="store_true")
    a = p.parse_args()
    if a.mode == "audit":
        print(canonical(audit(a.output)))
        return
    m = manifest()
    if a.mode == "live" and (not a.approve_paid_api or a.expected_manifest != digest(m)):
        raise ValueError("Explicit paid approval and matching prepared manifest required")
    a.output.mkdir(parents=True, exist_ok=False)
    if a.mode == "prepare":
        print(canonical(prepare(a.output)))
        return
    write_json(a.output / "manifest.json", m)
    backend = Responses(approved=True, limits=LIMITS)
    with (a.output / "journal.jsonl").open("x", encoding="utf-8") as f:
        def emit(event):
            f.write(canonical(event) + "\n")
            f.flush()
        result = run(backend, emit)
    write_json(a.output / "summary.json", result)
    print(canonical(result))


if __name__ == "__main__":
    main()
