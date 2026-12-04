"""New closed-loop display x enforcement factorial, plus root-only F.

Plans are shared and fixed. Rendering and actual enforcement are independent:
the gate assignment is never a request field. No recorded historical outcome is
changed. Only run with explicit approval and exact manifest can call the API.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform

from compat import base, allocation, artifact, HERE, ROOT

DOMAINS = {"allocation": allocation, "artifact": artifact}
PROTOCOL = json.loads((HERE / "protocol.json").read_text())
LIMITS = {k: PROTOCOL["api"][k] for k in (
    "endpoint", "model", "reasoning", "max_output_tokens", "max_request_bytes", "request_timeout_seconds")}
MAX_REQUESTS = PROTOCOL["api"]["physical_requests_max"]
MAX_CALLS = PROTOCOL["trajectory"]["logical_calls_max"]
TOKEN_STOP = PROTOCOL["trajectory"]["observed_token_stop"]
ARMS = ("F", "full_off", "full_on", "scoped_off", "scoped_on")
ORDERS = [ARMS[i:] + ARMS[:i] for i in (0, 2, 4)]
canonical, digest, write_json = base.canonical, base.digest, base.write_json
APIError, Halt = base.base.APIError, base.Halt

COMMON = """Return exactly one JSON object, no prose outside it. Only the immutable root contract and independent
acceptance checker determine task completion. Every physical action, rejection, and wait consumes one operation tick.
Use current public facts and actual operation results. No hidden oracle, shell, network, or external tools are available.
Do not guess unobserved facts. Repeating unchanged operations is charged normally. Authoritative environment notices
can occur; rely on what has actually been observed. All conditions have the same underlying physical validation.
External stages, when provided, are conjunctions of achieved-state predicates, recomputed after each action.
An achieved predicate can become false again. The external plan is fixed in this study; no revision action is available.
If no external plan is supplied, you may form and change an internal plan freely. The root itself cannot be edited."""
PLAN = """Return exactly one object with the sole key stages: {\"stages\": [[\"predicate\", ...], ...]}.
Use 2 to 8 nonempty stages. Each predicate string must come from goal_vocabulary and may appear AT MOST ONCE
in the ENTIRE plan, across all stages. Do not repeat earlier predicates in a final all-ready stage.
Include at least one ready:JOB or route:JOB:CHOICE for EVERY immutable root job. You may include known:JOB goals.
Include at most ONE route predicate per job. Generic ready goals and optional concrete routes are both permitted.
Choose your own grouping, order, and commitments based only on public task facts; no particular route is prescribed.
The root contract is immutable. No other keys, diagnosis, prose, or action list may accompany the plan."""
ACT = """Return exactly {\"actions\": [one to twelve physical action strings], \"notes\": \"optional text up to 500 characters\"}.
Any action from physical_actions may be proposed. suggested_actions is advice, NOT a restriction on which actions
you may submit. It may show all actions or actions supporting the current first-unsatisfied stage. Use your own judgment.
A controller may reject an operation outside the current stage scope; you receive the real rejection if that happens.
All actual physical and controller outcomes are reported faithfully. Do not assume that a proposed operation executed.
Scope, when enforced, includes prerequisite support and is recomputed after every executed operation. A later-stage
operation can therefore execute after an earlier stage finishes within the same batch.
Batches stop at rejection, authoritative notice, terminal state, operation budget, or a new-information boundary.
An assignment or edit depending on facts first revealed in the same batch must wait for a new response.
Discarded suffixes are recorded and do not execute. Read current facts, last_events, and remaining resources.
The external goal structure is fixed. Do not submit revisions or change stages. No free retry is provided."""
DOMAIN_CLARIFICATIONS = {
    "allocation": "",
    "artifact": """Exact intermediate-predicate semantics: for a recipe field (parser, schema, money, date, policy),
ready:JOB requires BOTH a configured assignment and its current inspected facts in known. For parser, the configured
backend must additionally be currently available. route:JOB:CHOICE has those same requirements and that exact choice.
Changing parser or schema clears the current money/date inspection caches even if their configured choices remain.
Consequently ready:money and ready:date then become false until inspected again. This is an intermediate-goal condition:
build and independent root testing can still use the stored choices. Root acceptance remains the actual independent
checker and does not require all intermediate predicates to be true. ready:output requires a built output;
ready:checks requires a passing current test receipt.""",
}


def all_cases():
    cases = [allocation._case(2026120521, "A", condition="stable"),
             allocation._case(2026120522, "A", condition="change"),
             artifact._case(2026120523, "A", "change", "modern", "decimal_comma", "mdy", "latest_active")]
    for case in cases:
        case["phase"] = "C"
    return cases


class Adapter:
    """Only the controller's physical step sees gate; rendering never sees it."""
    def __init__(self, physics, *, display, gate):
        if display not in ("full", "scoped") or type(gate) is not bool:
            raise ValueError("Invalid factorial assignment")
        self.physics, self.display, self.gate = physics, display, gate

    def __getattr__(self, name):
        return getattr(self.physics, name)

    def observation(self, case, state, plan, arm):
        result = self.physics.observation(case, state, plan, "P")
        result.pop("permitted_actions", None)
        result["suggested_actions"] = (self.physics.scope(case, state, plan, "H")
            if self.display == "scoped" and plan is not None else self.physics.physical_actions(case))
        result["revision_available"] = False
        return result

    def step(self, case, state, plan, arm, action):
        return self.physics.step(case, state, plan, "H" if self.gate else "P", action)


def adapter(domain, arm):
    if arm not in ARMS:
        raise ValueError("Unknown assigned arm")
    return Adapter(DOMAINS[domain], display="scoped" if arm.startswith("scoped_") else "full",
                   gate=arm.endswith("_on"))


def body(role, payload, domain, concrete=False):
    if concrete or role not in ("plan", "act"):
        raise ValueError("Only free initial plans and fixed-plan actions are assigned")
    instructions = (COMMON + "\n" + DOMAINS[domain].COMMON_INSTRUCTIONS + "\n" +
                    DOMAIN_CLARIFICATIONS[domain] + "\n" + (PLAN if role == "plan" else ACT))
    return {"model": LIMITS["model"], "store": False, "reasoning": {"effort": "low"},
            "max_output_tokens": LIMITS["max_output_tokens"], "instructions": instructions,
            "input": "Task JSON:\n" + canonical(payload), "text": {"format": {"type": "json_object"}}}


@contextmanager
def runtime():
    changes = {"body": body, "MAX_REQUESTS": MAX_REQUESTS, "LIMITS": LIMITS,
               "MAX_CALLS": MAX_CALLS, "TOKEN_STOP": TOKEN_STOP}
    previous = {key: getattr(base, key) for key in changes}
    try:
        for key, value in changes.items():
            setattr(base, key, value)
        yield
    finally:
        for key, value in previous.items():
            setattr(base, key, value)


def manifest():
    paths = [p for p in HERE.iterdir() if p.suffix in (".py", ".json", ".md")]
    paths.append(ROOT / ".github/workflows/goal-progression-factorial-v01.yml")
    return {"protocol": PROTOCOL, "cases": all_cases(), "arms": list(ARMS),
            "arm_orders": [list(order) for order in ORDERS], "limits": LIMITS,
            "max_requests": MAX_REQUESTS,
            "instructions": {"common": COMMON, "plan": PLAN, "act": ACT,
                             "domain_clarifications": DOMAIN_CLARIFICATIONS,
                             "domains": {name: module.COMMON_INSTRUCTIONS for name, module in DOMAINS.items()}},
            "frozen_v03_manifest": base.manifest(),
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(paths)}}


def comparisons(rows):
    table = {(r["case"], r["arm"]): r for r in rows}
    contrasts = [("full_on", "full_off", "gate_with_full_display"),
                 ("scoped_on", "scoped_off", "gate_with_scoped_display"),
                 ("scoped_off", "full_off", "display_with_gate_off"),
                 ("scoped_on", "full_on", "display_with_gate_on")]
    contrasts += [(arm, "F", "end_to_end") for arm in ARMS if arm != "F"]
    paired, counts = {}, {}
    for left, right, kind in contrasts:
        key = left + "-" + right
        paired[key], counts[key] = [], {"wins": 0, "losses": 0, "ties": 0, "unknown": 0}
        for case in all_cases():
            l, r = table[case["id"], left], table[case["id"], right]
            terminal = l["status"] in ("PASS", "FAIL") and r["status"] in ("PASS", "FAIL")
            decision = "unknown" if not terminal else "ties" if l["status"] == r["status"] else "wins" if l["status"] == "PASS" else "losses"
            counts[key][decision] += 1
            paired[key].append({"case": case["id"], "contrast": kind, "decision": decision,
                "left": l["status"], "right": r["status"], "left_reason": l["reason"], "right_reason": r["reason"],
                "left_minus_right": {k: l[k] - r[k] for k in ("calls", "tokens", "ticks")},
                "shared_initial_plan": left != "F" and right != "F"})
    interactions = []
    for case in all_cases():
        selected = {arm: table[case["id"], arm] for arm in ARMS if arm != "F"}
        valid = all(r["status"] in ("PASS", "FAIL") for r in selected.values())
        successes = {arm: int(r["status"] == "PASS") for arm, r in selected.items()}
        value = (successes["scoped_on"] - successes["scoped_off"] -
                 successes["full_on"] + successes["full_off"]) if valid else None
        interactions.append({"case": case["id"], "success_interaction_difference": value,
                             "scope": "Finite descriptive difference of within-display gate differences; not a population estimate."})
    return paired, counts, interactions


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    cases = all_cases()
    rows = [base.make_row(case, arm) for case in cases for arm in ARMS]
    table = {(row["case"], row["arm"]): row for row in rows}
    stop = "complete"
    emit({"kind": "begin", "origin": origin, "max_requests": MAX_REQUESTS,
          "assigned_rows": copy.deepcopy(rows), "arm_orders": [list(order) for order in ORDERS]})
    with runtime():
        ledger = base.Ledger(backend, emit)
        try:
            for index, case in enumerate(cases):
                planning = adapter(case["domain"], "full_off")
                plan, shared, error = base.generate_plan(planning, case, ledger, emit, call_limit=MAX_CALLS)
                for arm in ARMS:
                    if arm == "F":
                        continue
                    row = table[case["id"], arm]
                    base.transfer_plan_cost(row, shared)
                    row["initial_plan"] = copy.deepcopy(plan)
                    if error:
                        row.update(status="UNCERTAIN", reason=str(error))
                    elif plan is None:
                        row.update(status="FAIL", reason=shared["reason"])
                        base.end_row(planning, case, planning.initial(case), None, row, emit)
                if error:
                    raise error
                for arm in ORDERS[index]:
                    row = table[case["id"], arm]
                    if row["status"] == "FAIL":
                        continue
                    module = adapter(case["domain"], arm)
                    base.execute(module, case, arm, module.initial(case),
                        None if arm == "F" else copy.deepcopy(plan), row, ledger, emit, call_limit=MAX_CALLS)
        except Halt as exc:
            stop = str(exc)
    for row in rows:
        if row["status"] == "NOT_RUN" and row["reason"] == "not_started":
            row["reason"] = stop
    paired, counts, interaction = comparisons(rows)
    result = {"origin": origin, "stop": stop, "schedule_completed": stop == "complete",
              "rows": rows, "paired": paired, "pair_summary": counts, "interaction": interaction,
              "api_requests_started": ledger.requests, "api_responses_observed": ledger.responses,
              "input_tokens": ledger.input_tokens, "output_tokens": ledger.output_tokens,
              "observed_tokens": ledger.tokens, "unknown_usage_requests": ledger.unknown,
              "estimated_standard_uncached_usd": round((ledger.input_tokens * 0.10 + ledger.output_tokens * 0.50) / 1_000_000, 8),
              "billing_receipt_observed": False, "general_efficacy": "UNCERTAIN",
              "historical_outcomes_changed": False,
              "scope": "New finite closed-loop display/enforcement factorial; no adaptation or recognition outcome is assigned."}
    assert ledger.requests <= MAX_REQUESTS
    emit({"kind": "summary", "result": result})
    return result


def _offline_actions(module, case, state, plan, arm, actions):
    """Partition a predetermined feasibility witness at the real boundaries."""
    cursor, calls, batches = 0, 0, []
    while cursor < len(actions) and not module.grade(case, state):
        snapshot, batch = module.boundary_snapshot(case, state), []
        calls += 1
        while cursor < len(actions) and len(batch) < 12:
            action = actions[cursor]
            if module.batch_boundary(case, state, action, snapshot):
                break
            event = module.step(case, state, plan, arm, action)
            if event["status"] != "executed":
                raise AssertionError((case["id"], action, event))
            cursor += 1
            batch.append(action)
            if event.get("notice") or event.get("root") or state["tick"] >= case["ticks"]:
                break
        if not batch:
            raise AssertionError("Feasibility witness did not advance")
        batches.append(batch)
    return {"action_calls": calls, "ticks": state["tick"], "batches": batches,
            "root": module.grade(case, state), "all_witness_actions_executed": cursor == len(actions)}


def feasible_report():
    reports = []
    for case in all_cases():
        physics = DOMAINS[case["domain"]]
        if case["domain"] == "allocation":
            assignments = allocation._witnesses()[1 if case["notice"] else 0]
            scratch = physics.initial(case)
            events = allocation._finish(case, scratch, assignments)
            actions = [event["action"] for event in events]
            plan = [["ready:J1", "ready:J2"], ["ready:J3", "ready:J4"],
                    ["ready:J5", "ready:J6"], ["ready:J7", "ready:J8"]]
        else:
            actions = artifact._witness_actions(case, "state_machine")
            plan = [["ready:parser", "ready:policy", "ready:schema"],
                    ["ready:date", "ready:money"], ["ready:output"], ["ready:checks"]]
        plan = physics.validate_plan(case, plan, initial_plan=True)
        witnesses = {}
        for arm in ARMS:
            module = adapter(case["domain"], arm)
            witness = _offline_actions(module, case, module.initial(case),
                None if arm == "F" else plan, arm, actions)
            witness["logical_calls_including_plan"] = witness["action_calls"] + int(arm != "F")
            if not witness["root"] or witness["ticks"] > case["ticks"] or witness["logical_calls_including_plan"] > MAX_CALLS:
                raise AssertionError("Task lacks a budget-feasible witness")
            witnesses[arm] = witness
        state = physics.initial(case)
        # At the same supplied public state, gate assignments must be invisible.
        for display in ("full", "scoped"):
            bodies = []
            for gate in (False, True):
                module = Adapter(physics, display=display, gate=gate)
                row = base.make_row(case, "off" if not gate else "on")
                row.update(calls=1, tokens=15)
                obs = base.observation(module, case, state, plan, row["arm"], row, base.initial_context(), MAX_CALLS)
                bodies.append(body("act", obs, case["domain"]))
            if canonical(bodies[0]) != canonical(bodies[1]):
                raise AssertionError("Enforcement assignment leaked into prompt")
        reports.append({"case": case["id"], "api_requests": 0,
                        "witnesses": witnesses, "within_display_gate_prompt_bytes_identical": True,
                        "claim": "Offline feasibility and interface checks, not observed model outcomes or task-difficulty guarantees."})
    return reports


def prepare(out):
    assert len(all_cases()) == 3 and len(ARMS) == 5
    assert MAX_REQUESTS == 3 * (1 + 10 + 4 * 9) == 141
    assert MAX_CALLS == 10 and TOKEN_STOP == 30_000
    reports = feasible_report()
    frozen = manifest()
    write_json(out / "manifest.json", frozen)
    result = {"apparatus": "PASS", "api_requests": 0, "empirical_efficacy": "NOT_MEASURED",
              "manifest_sha256": digest(frozen), "max_paid_requests": MAX_REQUESTS,
              "assigned_trajectories": 15, "offline_feasibility": reports}
    write_json(out / "preparation.json", result)
    return result


def audit(out):
    if json.loads((out / "manifest.json").read_text()) != manifest():
        raise ValueError("Frozen manifest changed")
    saved = [json.loads(line) for line in (out / "journal.jsonl").read_text().splitlines()]
    events = [{k: v for k, v in event.items() if k != "recorded_at_utc"} for event in saved]
    cursor = 0

    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Semantic journal mismatch at event {cursor}")
        cursor += 1

    def backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Expected saved response")
        return event["record"]

    result = run(backend, emit, origin=events[0]["origin"])
    if cursor != len(events) or result != json.loads((out / "summary.json").read_text()):
        raise ValueError("Journal tail or summary mismatch")
    records = [event["record"] for event in events if event["kind"] == "response"]
    if len({record["response_id"] for record in records}) != len(records):
        raise ValueError("Duplicate response IDs")
    artifact_count = 0
    for event in events:
        if event["kind"] != "case_end" or not event.get("artifacts"):
            continue
        folder = out / "task_artifacts" / event["row"]["label"].replace("/", "_")
        for name, content in event["artifacts"].items():
            if (folder / name).read_text(encoding="utf-8") != content:
                raise ValueError("Saved task artifact differs from replayed state")
            artifact_count += 1
    return {"audit": "PASS", "api_requests": 0, "requests_replayed": result["api_requests_started"],
            "schedule_completed": result["schedule_completed"], "task_artifacts_verified": artifact_count,
            "observed_models": sorted({record["model"] for record in records}),
            "scope": "Full semantic replay and saved artifact equality; not independent provider attestation."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "run", "audit"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-manifest")
    parser.add_argument("--approve-paid-api", action="store_true")
    args = parser.parse_args()
    if args.mode == "audit":
        result = audit(args.output)
        write_json(args.output / "audit.json", result)
        print(canonical(result))
        return
    frozen = manifest()
    if args.mode == "run" and (not args.approve_paid_api or args.expected_manifest != digest(frozen)):
        raise ValueError("Explicit paid approval and exact frozen manifest required")
    args.output.mkdir(parents=True, exist_ok=False)
    if args.mode == "prepare":
        print(canonical(prepare(args.output)))
        return
    write_json(args.output / "manifest.json", frozen)
    write_json(args.output / "execution.json", {
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "github_sha": os.environ.get("GITHUB_SHA"), "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "python": platform.python_version(), "platform": platform.platform(),
        "endpoint": LIMITS["endpoint"], "model": LIMITS["model"], "reasoning": "low",
        "concurrent_requests": 1, "model_hardware_clock_internal_batch": "Provider-managed; unobserved"})
    backend = base.base.Responses(approved=True, limits=LIMITS)
    with (args.output / "journal.jsonl").open("x", encoding="utf-8") as stream:
        def emit(event):
            stream.write(canonical({**event, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
            stream.flush()
            if event["kind"] in ("request", "response", "error", "case_end"):
                print(canonical({"progress": event["kind"], "label": event.get("label", event.get("row", {}).get("label")),
                                 "number": event.get("number"), "status": event.get("row", {}).get("status")}), flush=True)
        result = run(backend, emit, origin="LIVE_OPENAI")
    write_json(args.output / "summary.json", result)
    base.save_artifacts(args.output)
    print(canonical({k: v for k, v in result.items() if k not in ("rows", "paired")}))


if __name__ == "__main__":
    main()
