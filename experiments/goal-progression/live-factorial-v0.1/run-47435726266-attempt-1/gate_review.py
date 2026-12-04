"""Independent posthoc gate audit of the frozen factorial experiment.

No credentials or API calls. All counterfactual outputs are fixed-proposal
offline replays, never new LLM samples or closed-loop policy evaluations.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_physics(repo, manifest):
    root = repo / "experiments/goal-progression/v0.3"
    sources = manifest["frozen_v03_manifest"]["source_sha256"]
    for rel, expected in sources.items():
        if hashlib.sha256((repo / rel).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen domain source mismatch: {rel}")
    modules = {domain: load_module("_gate_review_" + domain, root / (domain + ".py"))
               for domain in ("allocation", "artifact")}
    old = load_module("_gate_review_legacy_compat", root / "compat.py")
    return modules, old.base.parse_reply


def execute_proposal(module, case, state, plan, gate, reply):
    """Replay the exact recorded action list, respecting real batch boundaries."""
    original = copy.deepcopy(state)
    state = copy.deepcopy(state)
    if module.grade(case, state):
        return state, {"stop": "already_root", "events": [], "discarded": []}
    if state["tick"] >= case["ticks"]:
        return state, {"stop": "physical_tick_limit", "events": [], "discarded": []}
    if (type(reply) is not dict or set(reply) - {"actions", "notes"}
            or type(reply.get("actions")) is not list or not 1 <= len(reply["actions"]) <= 12
            or type(reply.get("notes", "")) is not str or len(reply.get("notes", "")) > 500
            or any(type(a) is not str or a not in module.physical_actions(case) for a in reply["actions"])):
        return state, {"stop": "format_reject", "events": [], "discarded": []}
    snapshot, emitted = module.boundary_snapshot(case, state), []
    stop, discarded = "proposal_end", []
    for i, action in enumerate(reply["actions"]):
        if module.batch_boundary(case, state, action, snapshot):
            stop, discarded = "new_information", reply["actions"][i:]
            break
        event = module.step(case, state, plan, "H" if gate else "P", action)
        emitted.append(event)
        if event["status"] != "executed" or event.get("notice") or event["root"] or state["tick"] >= case["ticks"]:
            stop, discarded = "event_or_terminal", reply["actions"][i + 1:]
            break
    return state, {"stop": stop, "events": emitted, "discarded": discarded,
                   "root": module.grade(case, state), "ticks": state["tick"],
                   "before_state_sha256": sha(original), "after_state_sha256": sha(state)}


def render(module, case, state, plan, arm):
    public = module.observation(case, state, plan, "P")
    public.pop("permitted_actions", None)
    public["suggested_actions"] = module.scope(case, state, plan, "H") if arm.startswith("scoped_") and plan is not None else module.physical_actions(case)
    public["revision_available"] = False
    return public


def audit(folder, repo):
    manifest = json.loads((folder / "manifest.json").read_text())
    summary = json.loads((folder / "summary.json").read_text())
    modules, parse_reply = load_physics(repo, manifest)
    cases = {case["id"]: case for case in manifest["cases"]}
    journal = folder / "journal.jsonl"
    events = [json.loads(line) for line in journal.read_text().splitlines()]
    shared = {e["row"]["case"]: e for e in events if e["kind"] == "shared_plan"}
    requests = {e["number"]: e for e in events if e["kind"] == "request"}
    responses = {e["number"]: e["record"] for e in events if e["kind"] == "response"}
    transition_by_request, latest = {}, {}
    for event in events:
        if event["kind"] == "request":
            latest[event["label"]] = event["number"]
        elif event["kind"] == "transition":
            transition_by_request[latest[event["label"]]] = event
    ends = {e["row"]["label"]: e for e in events if e["kind"] == "case_end"}
    rejections, trajectories, off_opportunities = [], [], []
    for row in summary["rows"]:
        case = cases[row["case"]]
        module = modules[case["domain"]]
        arm, label = row["arm"], row["label"]
        gate = arm.endswith("_on")
        plan = None if arm == "F" else shared[case["id"]]["plan"]
        actual = module.initial(case)
        off = module.initial(case)
        selected = sorted((number, request) for number, request in requests.items()
                          if request["label"] == label and request["role"] == "act")
        logical_tokens = 0 if arm == "F" else shared[case["id"]]["row"]["tokens"]
        physical_equality = True
        first_divergence = None
        response_trace = []
        stopped_off = None
        original_transitions_verified = 0
        for number, request in selected:
            if number not in responses:
                stopped_off = stopped_off or "unobserved_response"
                break
            response = responses[number]
            logical_tokens += response["input_tokens"] + response["output_tokens"]
            if response["status"] != "completed":
                stopped_off = stopped_off or "incomplete_observed_response"
                break
            reply, parse_mode = parse_reply(response["text"])
            if logical_tokens > 30000:
                if number in transition_by_request:
                    raise ValueError("Observed token-limit response unexpectedly executed")
                stopped_off = stopped_off or "same_recorded_token_limit"
                break
            before_actual = copy.deepcopy(actual)
            actual, on_detail = execute_proposal(module, case, actual, plan, gate, reply)
            recorded = transition_by_request.get(number)
            if recorded is not None:
                if on_detail["events"] != recorded["events"] or on_detail["discarded"] != recorded["discarded_suffix"]:
                    raise ValueError(f"Original event replay mismatch at request {number}")
                if canonical(render(module, case, actual, plan, arm)) != canonical(recorded["public_state"]):
                    raise ValueError(f"Original public state mismatch at request {number}")
                original_transitions_verified += 1
            elif on_detail["stop"] != "format_reject":
                raise ValueError(f"Unrecorded executed transition at request {number}")
            if arm in ("full_off", "scoped_off"):
                off_prefix = copy.deepcopy(before_actual)
                for actual_event in on_detail["events"]:
                    if actual_event["action"] not in module.scope(case, off_prefix, plan, "H"):
                        off_opportunities.append({"label": label, "request": number,
                            "response_id": response["response_id"], "action": actual_event["action"],
                            "actual_physical_status": actual_event["status"],
                            "active_stage": module.active_stage(off_prefix, plan),
                            "origin": "POSTHOC_SCOPE_CHECK_OF_ACTUAL_GATE_OFF_OPERATION",
                            "interpretation": "This operation would lie outside the fixed H scope at its actual OFF-prefix state; this is not an observed ON-arm rejection."})
                    module.step(case, off_prefix, plan, "P", actual_event["action"])
            if gate and any(e["status"] == "scope_reject" for e in on_detail["events"]):
                relaxed, off_local = execute_proposal(module, case, before_actual, plan, False, reply)
                # Examine the rejected operation's direct physical status from
                # its actual pre-action state, separately from the full suffix.
                prefix = copy.deepcopy(before_actual)
                rejected_action = None
                for actual_event in on_detail["events"]:
                    if actual_event["status"] == "scope_reject":
                        rejected_action = actual_event["action"]
                        physical_event = module.step(case, copy.deepcopy(prefix), plan, "P", rejected_action)
                        break
                    module.step(case, prefix, plan, "H", actual_event["action"])
                rejections.append({"label": label, "case": case["id"], "request": number,
                    "response_id": response["response_id"], "recorded_proposal": reply,
                    "rejected_action": rejected_action, "physical_status_if_gate_removed": physical_event["status"],
                    "physical_event_if_gate_removed": physical_event,
                    "gate_on": on_detail, "gate_off_same_prefix_and_proposal": off_local,
                    "same_prefix_root_difference": int(module.grade(case, relaxed)) - int(module.grade(case, actual)),
                    "origin": "OFFLINE_FIXED_PROPOSAL_REPLAY_NOT_NEW_MODEL_EXECUTION"})
            if gate:
                off_detail = {"stop": stopped_off or "not_executed", "events": [], "discarded": []}
                if stopped_off is None:
                    if module.grade(case, off):
                        stopped_off = "root_before_next_recorded_response"
                    elif off["tick"] >= case["ticks"]:
                        stopped_off = "physical_tick_limit_before_next_recorded_response"
                    else:
                        off, off_detail = execute_proposal(module, case, off, plan, False, reply)
                if stopped_off is not None:
                    off_detail = {"stop": stopped_off, "events": [], "discarded": []}
                equal = canonical(actual) == canonical(off)
                physical_equality = physical_equality and equal
                if not equal and first_divergence is None:
                    first_divergence = number
                response_trace.append({"request": number, "response_id": response["response_id"],
                    "parse_mode": parse_mode, "actual_root": module.grade(case, actual),
                    "fixed_proposal_gate_off_root": module.grade(case, off), "states_identical": equal,
                    "actual_ticks": actual["tick"], "gate_off_ticks": off["tick"],
                    "actual_events": on_detail["events"], "gate_off_events": off_detail["events"]})
        if label in ends:
            if canonical(actual) != canonical(ends[label]["state"]):
                raise ValueError(f"Final actual state mismatch: {label}")
            if module.grade(case, actual) != ends[label]["row"]["root"]:
                raise ValueError(f"Final actual root mismatch: {label}")
        if gate:
            trajectories.append({"label": label, "case": case["id"], "domain": case["domain"],
                "actual_status": row["status"], "original_root": module.grade(case, actual),
                "observed_action_responses": len(selected), "original_transitions_verified": original_transitions_verified,
                "all_replayed_physical_states_identical": physical_equality,
                "first_divergent_request": first_divergence,
                "fixed_proposal_gate_off_final_root": module.grade(case, off),
                "fixed_proposal_gate_off_final_ticks": off["tick"],
                "stopped_off": stopped_off, "response_trace": response_trace,
                "origin": "OFFLINE_ENTIRE_RECORDED_PROPOSAL_SEQUENCE_REPLAY",
                "interpretation": "Later proposals were generated from actual gate-ON feedback, not the counterfactual state. This is not a new adaptive gate-OFF LLM trajectory. Recorded usage thresholds are retained; new token usage is not estimated."})
    return {"audit": "PASS", "api_requests": 0, "origin": "POSTHOC_OFFLINE_GATE_REVIEW",
            "journal_sha256": hashlib.sha256(journal.read_bytes()).hexdigest(),
            "all_original_physical_transitions_and_final_states_verified": True,
            "scope_rejection_count": len(rejections), "all_scope_rejection_replays": rejections,
            "gate_off_outside_scope_operation_count": len(off_opportunities),
            "actual_gate_off_scope_opportunities": off_opportunities,
            "gate_on_trajectory_count": len(trajectories), "gate_on_whole_fixed_proposal_replays": trajectories,
            "claim_limit": "Actual model outcomes are unchanged. Offline fixed-proposal effects are distinct from closed-loop policy effects, random model variation, and population efficacy."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.evidence, args.repo)
    args.output.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    print(canonical({k: v for k, v in result.items() if k not in ("all_scope_rejection_replays", "gate_on_whole_fixed_proposal_replays", "actual_gate_off_scope_opportunities")}))


if __name__ == "__main__":
    main()
