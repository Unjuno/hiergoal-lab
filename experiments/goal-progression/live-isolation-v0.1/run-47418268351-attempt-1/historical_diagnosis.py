"""Read-only, API-free diagnosis of the byte-pinned original v0.2 journal.

Replay uses the frozen world; scope and exhaustive assignment counting are also
implemented directly here as cross-checks. Counts concern executed physical
actions, not all generated proposals. No future withdrawal enters prefix counts.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path

JOURNAL_SHA256 = "353c00394700d43d322bd89fc0a64dc1a3565b75a266853599fe6d72ff6db16f"
WORLD_SHA256 = "c7b2b7c4c13d0b6fdbe592f49b7e33326fb9b9d780af5a6f037176d31a76c588"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def independent_scope(case, state, plan):
    def truth(goal):
        kind, job, *provider = goal.split(":")
        if kind == "known":
            return job in state["known"]
        assigned = state["assignments"].get(job)
        return bool(assigned is not None and job in state["known"]
                    and state["known"][job][assigned]["available"]
                    and (kind == "ready" or assigned == provider[0]))

    def ancestors(job):
        parents = set(case["deps"][job])
        return parents | {ancestor for parent in parents for ancestor in ancestors(parent)}

    stage = next((i for i, goals in enumerate(plan) if not all(truth(g) for g in goals)), None)
    direct, support = set(), set()
    if stage is not None:
        for goal in plan[stage]:
            kind, job, *provider = goal.split(":")
            direct.add("survey:" + job)
            if kind != "known":
                direct.add("clear:" + job)
                direct.update("assign:" + job + ":" + p for p in
                              (case["providers"] if kind == "ready" else provider))
            for parent in ancestors(job):
                support.update(("survey:" + parent, "clear:" + parent))
                support.update("assign:" + parent + ":" + p for p in case["providers"])
    return stage, sorted({"wait"} | direct | support), direct, support


def independent_solutions(case, notice_seen):
    result = []
    for providers in itertools.product(case["providers"], repeat=len(case["jobs"])):
        assignment = dict(zip(case["jobs"], providers))
        units, cost, compatible = dict.fromkeys(case["providers"], 0), 0, True
        for job, provider in assignment.items():
            offer = case["offers"][job][",".join(assignment[p] for p in case["deps"][job])][provider]
            notice = case["notice"]
            withdrawn = bool(notice_seen and notice and job == notice["job"]
                             and provider == notice["provider"])
            if not offer["available"] or withdrawn:
                compatible = False
                break
            units[provider] += offer["units"]
            cost += offer["cost"]
        if compatible and cost <= case["price_cap"] and all(
                units[p] <= case["capacity"][p] for p in units):
            result.append(assignment)
    return result


def diagnose(repo):
    world_path = repo / "experiments/goal-progression/v0.2/world.py"
    journal_path = repo / "experiments/goal-progression/isolation-v0.1/source_journal.jsonl.gz"
    if hashlib.sha256(world_path.read_bytes()).hexdigest() != WORLD_SHA256:
        raise ValueError("Frozen world digest mismatch")
    raw = gzip.decompress(journal_path.read_bytes())
    if hashlib.sha256(raw).hexdigest() != JOURNAL_SHA256:
        raise ValueError("Original journal digest mismatch")
    spec = importlib.util.spec_from_file_location("historical_v02_world", world_path)
    world = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(world)
    events = [json.loads(line) for line in raw.splitlines()]
    cases = {case["id"]: case for case in world.cases()}
    plans, states, latest_requests, requests = {}, {}, {}, {}
    action_records, transitions, first_parents, repairs = [], [], {}, []
    request_states_checked = enforced_request_scopes_checked = 0
    solutions = {}

    def count(case, state):
        # Current notice state only; never apply an unrevealed future withdrawal.
        key = (case["id"], state["notice_seen"])
        if key not in solutions:
            solutions[key] = independent_solutions(case, state["notice_seen"])
            assert solutions[key] == list(world.feasible_assignments(case, state["notice_seen"]))
        return sum(all(a[job] == provider for job, provider in state["assignments"].items())
                   for a in solutions[key])

    for line, event in enumerate(events, 1):
        kind = event["kind"]
        if kind == "shared_plan":
            plans[event["case"]] = copy.deepcopy(event["plan"])
        elif kind == "request":
            requests[event["number"]] = event
            if event["role"] != "act":
                continue
            case_id, arm = key = tuple(event["label"])
            case = cases[case_id]
            state = states.setdefault(key, world.initial(case))
            plan = None if arm == "F" else plans[case_id]
            payload = json.loads(event["body"]["input"].split("Task JSON:\n", 1)[1])
            public = world.observation(case, state, plan, arm)
            assert all(payload[field] == value for field, value in public.items())
            request_states_checked += 1
            if arm in ("H", "D"):
                assert independent_scope(case, state, plans[case_id])[1] == payload["permitted_actions"]
                enforced_request_scopes_checked += 1
            latest_requests[key] = event["number"]
        elif kind == "transition":
            case_id, arm = key = (event["case"], event["arm"])
            case, state, shared = cases[case_id], states[key], plans[case_id]
            actual_plan = None if arm == "F" else shared
            for index, recorded in enumerate(event["events"]):
                action = recorded["action"]
                assert action != "revise", "This pinned historical source has no structural revisions"
                stage, scope, direct, support = independent_scope(case, state, shared)
                assert scope == world.scope(case, state, shared, "H")
                action_record = {
                    "journal_line": line, "event_index": index, "request_number": latest_requests[key],
                    "case": case_id, "arm": arm, "action": action, "recorded_status": recorded["status"],
                    "prestate_sha256": digest(state), "prestate_tick": state["tick"],
                    "prestate_assignments": dict(state["assignments"]),
                    "prestate_known_jobs": sorted(state["known"]), "notice_already_seen": state["notice_seen"],
                    "hypothetical_h_active_stage": stage, "hypothetical_h_scope": scope,
                    "allowed_by_h_scope": action in scope,
                    "scope_reason": ("wait" if action == "wait" else "direct_goal_operation" if action in direct
                                     else "prerequisite_support" if action in support else "outside_scope")}
                actual = world.step(case, state, actual_plan, arm, action)
                assert actual == recorded, f"Physical event mismatch at journal line {line}, event {index}"
                if recorded["status"] == "executed":
                    action_records.append(action_record)
                    if recorded["invalidated_assignments"]:
                        repairs.append({**action_record,
                                        "invalidated_assignments": recorded["invalidated_assignments"]})
                if key not in first_parents and all(j in state["assignments"] for j in ("J1", "J2")):
                    first_parents[key] = {"case": case_id, "arm": arm, "journal_line": line,
                        "event_index": index, "tick": state["tick"],
                        "parent_assignments": {j: state["assignments"][j] for j in ("J1", "J2")},
                        "notice_already_seen": state["notice_seen"],
                        "fixed_prefix_completion_count": count(case, state)}
            public = world.observation(case, state, actual_plan, arm)
            assert public == event["public_state"], f"Public state mismatch at journal line {line}"
            transitions.append({"case": case_id, "arm": arm, "journal_line": line,
                "request_number": latest_requests[key], "tick": state["tick"],
                "assignments": dict(state["assignments"]), "notice_already_seen": state["notice_seen"],
                "public_state_sha256": digest(public), "recorded_public_state_matches": True,
                "fixed_prefix_completion_count": count(case, state)})

    prompt_comparisons = []
    for left, right in ((6, 12), (24, 30)):
        a, b = requests[left]["body"], requests[right]["body"]
        assert {k: v for k, v in a.items() if k != "input"} == {k: v for k, v in b.items() if k != "input"}
        ap, bp = [json.loads(body["input"].split("Task JSON:\n", 1)[1]) for body in (a, b)]
        differences = sorted(k for k in set(ap) | set(bp) if ap.get(k) != bp.get(k))
        assert differences == ["permitted_actions"]
        prompt_comparisons.append({"request_numbers": [left, right], "labels": [requests[n]["label"] for n in (left, right)],
            "sole_payload_difference": differences, "other_request_fields_identical": True,
            "permitted_action_counts": [len(p["permitted_actions"]) for p in (ap, bp)],
            "body_sha256": [digest(a), digest(b)]})
    groups = []
    for case_id, arm in sorted(states):
        subset = [a for a in action_records if (a["case"], a["arm"]) == (case_id, arm)]
        groups.append({"case": case_id, "arm": arm, "executed_physical_actions": len(subset),
            "outside_h_scope": sum(not a["allowed_by_h_scope"] for a in subset),
            "prerequisite_support_actions": sum(a["scope_reason"] == "prerequisite_support" for a in subset)})
    return {
        "schema": "hiergoal.historical_scope_diagnosis.v1", "analysis_kind": "post_hoc_offline_diagnosis",
        "source_run": 47392851630, "source_commit": "3c7768ed167318ccf83ed33bd61614344db5969b",
        "source_journal_sha256": JOURNAL_SHA256, "source_world_sha256": WORLD_SHA256,
        "analysis_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "api_requests": 0, "line_number_base": 1, "event_index_base": 0,
        "executed_physical_actions": len(action_records),
        "outside_h_scope": sum(not a["allowed_by_h_scope"] for a in action_records),
        "recorded_transition_states_verified": len(transitions),
        "recorded_request_states_verified": request_states_checked,
        "enforced_request_scopes_verified": enforced_request_scopes_checked,
        "by_case_arm": groups, "initial_prompt_comparisons": prompt_comparisons,
        "first_complete_parent_pairs": list(first_parents.values()),
        "explicit_repair_actions_with_descendant_invalidation": repairs,
        "transition_prefix_diagnostics": transitions, "executed_action_scope_checks": action_records,
        "limitations": [
            "The denominator is executed physical actions, excluding discarded batch suffixes and proposals not executed after a token stop.",
            "For F, the shared hierarchical plan is applied retrospectively only for fixed-history scope admissibility.",
            "All actions being admissible excludes direct rejection along these fixed histories; it does not exclude presentation, deterrence or closed-loop policy effects.",
            "Exhaustive completion counts use hidden offer tables only in offline analysis; they are not success probabilities or tests of decision rationality.",
            "Completion counts hold existing assignments fixed. A zero count does not rule out recovery by changing assignments.",
            "Each prefix count uses only whether the withdrawal has already occurred at that prefix; future notices are never applied retrospectively.",
            "Frozen-world replay and independently written scope/count cross-checks establish internal consistency, not provider attestation or general causal efficacy."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_suffix(".json"))
    args = parser.parse_args()
    result = diagnose(args.repo.resolve())
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(canonical({k: result[k] for k in ("api_requests", "executed_physical_actions", "outside_h_scope",
                                          "recorded_transition_states_verified", "recorded_request_states_verified",
                                          "enforced_request_scopes_verified", "by_case_arm")}))
