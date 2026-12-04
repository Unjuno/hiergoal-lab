"""Posthoc artifact review. No credentials, API calls, or frozen-source edits.

Root reproduction uses frozen artifact.grade plus a separately written reference
over pre-encoding records. Candidate recovery is bounded offline reachability,
not a claim about what Luna would do, and not a proof of unreachability on miss.
"""
from __future__ import annotations

import argparse
from collections import deque
import copy
import hashlib
import importlib.util
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def load_world(repo):
    path = repo / "experiments/goal-progression/v0.3/artifact.py"
    spec = importlib.util.spec_from_file_location("_artifact_v03_posthoc", path)
    world = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(world)
    return world, path


def independent_expected(case):
    contract = json.loads(case["contract_text"])
    grouped = {}
    for item in case["logical_records"]:
        if item["status"] == contract["include_status"]:
            grouped.setdefault(item["id"], []).append(item)
    output = []
    for key in sorted(grouped):
        records = grouped[key]
        selector = min if contract["duplicate_policy"] == "first_active" else max
        selected = selector(records, key=lambda item: item["revision"])
        amount = sum(item["minor"] for item in records) if contract["duplicate_policy"] == "sum_active" else selected["minor"]
        output.append({"id": key, "amount_minor": amount, "date": selected["date"]})
    return output


def physical_key(state):
    # Evidence/history IDs and elapsed ticks are intentionally excluded. None
    # of the physical candidate actions consumes evidence; the search retains
    # the first (shortest physical action count) occurrence of the same state.
    return canonical({k: v for k, v in state.items() if k not in ("tick", "evidence")})


def candidate_actions(world, case, plan):
    result = {f"inspect:{j}" for j in world.JOBS}
    result.update(("build:output", "test:checks"))
    for job, value in case["witness_recipe"].items():
        if job != "parser":
            result.add(f"edit:{job}:{value}")
    result.update(f"edit:parser:{p}" for p in world.CHOICES["parser"])
    # A fixed hierarchy may require an intermediate configuration different
    # from the final correct recipe. Include its own specified route choices.
    if plan:
        for stage in plan:
            for goal in stage:
                if goal.startswith("route:"):
                    _, job, value = goal.split(":")
                    result.add(f"edit:{job}:{value}")
    # Among equal-length physical witnesses, gather already-available facts
    # together before edits so the reported witness need not insert a separate
    # model response for every independent inspection. This is not a proof of
    # minimum call count.
    priority = {"inspect": 0, "edit": 1, "build": 2, "test": 3}
    return sorted(result, key=lambda a: (priority[a.split(":")[0]], a))


def search_candidate(world, case, start, plan, arm, maximum_states):
    if world.grade(case, start):
        return {"found": True, "actions": [], "states_examined": 0, "final_state": copy.deepcopy(start)}
    queue = deque([(copy.deepcopy(start), [])])
    seen = {physical_key(start)}
    choices = candidate_actions(world, case, plan)
    examined = 0
    truncated = False
    while queue:
        state, path = queue.popleft()
        if state["tick"] >= case["ticks"]:
            continue
        if examined >= maximum_states:
            truncated = True
            break
        examined += 1
        permitted = set(world.scope(case, state, plan, arm))
        for action in choices:
            if action not in permitted:
                continue
            candidate = copy.deepcopy(state)
            event = world.step(case, candidate, plan, arm, action)
            if event["status"] != "executed":
                continue
            sequence = path + [action]
            if world.grade(case, candidate):
                return {"found": True, "actions": sequence, "states_examined": examined,
                        "final_state": candidate, "truncated": False}
            key = physical_key(candidate)
            if key not in seen:
                seen.add(key)
                queue.append((candidate, sequence))
    return {"found": False, "states_examined": examined, "states_discovered": len(seen),
            "truncated": truncated, "miss_meaning": "No witness found in this restricted candidate search; not an unreachability proof."}


def segment_responses(world, case, state, plan, arm, sequence):
    state = copy.deepcopy(state)
    batches = []
    index = 0
    while index < len(sequence):
        snapshot = world.boundary_snapshot(case, state)
        batch = []
        while index < len(sequence) and len(batch) < 12:
            action = sequence[index]
            if world.batch_boundary(case, state, action, snapshot):
                break
            event = world.step(case, state, plan, arm, action)
            if event["status"] != "executed":
                raise AssertionError("Candidate replay rejected")
            batch.append(action)
            index += 1
            if event.get("notice") or event["root"] or state["tick"] >= case["ticks"]:
                break
        if not batch:
            raise AssertionError("Observation boundary cannot prevent first action after fresh observation")
        batches.append(batch)
    if not world.grade(case, state):
        raise AssertionError("Candidate replay did not complete root")
    return batches, state


def minimal_obsolete_revision(world, case, state, plan, row):
    obsolete = set(world.obsolete_routes(state, plan))
    if not obsolete:
        return None
    replacement = []
    seen = set()
    for stage in plan:
        new_stage = []
        for goal in stage:
            corrected = "ready:" + goal.split(":")[1] if goal in obsolete else goal
            if corrected not in seen:
                seen.add(corrected)
                new_stage.append(corrected)
        if new_stage:
            replacement.append(new_stage)
    used = {value for record in row.get("revision_records", []) if record["status"] == "accepted"
            for value in record["submitted"]["evidence"]}
    ids = [event["id"] for event in state["evidence"]
           if event["id"] not in used and event["kind"] == "notice"
           and event["detail"].get("available") is False
           and "route:parser:" + event["detail"]["provider"] in obsolete]
    if not ids or replacement == plan:
        return None
    proposal = {"stages": replacement, "evidence": ids,
                "reason": "Offline feasibility witness only: remove the parser-specific commitment contradicted by the observed withdrawal, preserving all root coverage."}
    changed = copy.deepcopy(state)
    new_plan, event = world.revise(case, changed, plan, "D", proposal, used)
    if event["status"] != "accepted":
        return None
    return changed, new_plan, proposal, event


def first_stage_blockade(world, case, state, plan, arm):
    """A narrow exact invariant, distinct from the bounded candidate search."""
    if arm not in ("H", "D") or plan is None or world.active_stage(state, plan) != 0:
        return None
    obsolete = set(world.obsolete_routes(state, plan)) & set(plan[0])
    permitted = world.scope(case, state, plan, arm)
    no_more_notices = case["notice"] is None or state["notice_seen"]
    if (not obsolete or not no_more_notices or state["built_output"] is not None
            or "build:output" in permitted or "test:checks" in permitted):
        return None
    return {"status": "FIXED_STRUCTURE_PHYSICALLY_BLOCKED_IN_THIS_FROZEN_WORLD",
            "obsolete_predicates_in_first_stage": sorted(obsolete),
            "permitted_actions": permitted,
            "scope": "H fixed plan, or D conditional on never revising its current plan; not a statement about unconstrained actions.",
            "proof": [
                "At least one parser route in stage 0 requires an unavailable backend.",
                "No physical action changes backend availability; this case has no pending autonomous notice that could do so.",
                "That predicate therefore stays false and the first stage can never complete under physical actions alone.",
                "The fixed first-stage scope omits build:output and test:checks; there is no existing built output.",
                "The independent root requires a produced exact output and passing test receipt, so it cannot become true under this fixed scope."
            ]}


def recovery_review(world, case, row, state, maximum_states):
    arm = "H" if row["arm"] == "prefix" else row["arm"]
    plan = row.get("final_plan")
    cap = 4 if row["arm"] == "prefix" else min(10, row["shared_prefix_cost"]["calls"] + 6) if "shared_prefix_cost" in row else 10
    resources = {"logical_call_limit": cap, "logical_calls_used": row["calls"],
                 "logical_calls_remaining": max(0, cap - row["calls"]),
                 "physical_ticks_used": state["tick"], "physical_ticks_remaining": case["ticks"] - state["tick"],
                 "observed_tokens_used": row["tokens"], "observed_token_stop": 30000}
    if world.grade(case, state):
        return {"actual_resources": resources, "actual_root": True, "search": "not_needed"}
    if state["tick"] >= case["ticks"]:
        return {"actual_resources": resources, "actual_root": False,
                "search": "no_remaining_physical_tick", "within_actual_budget": False}
    variants = [("current_structure", copy.deepcopy(state), plan, [], 0)]
    if arm == "D" and plan is not None:
        revision = minimal_obsolete_revision(world, case, state, plan, row)
        if revision:
            changed, new_plan, proposal, event = revision
            variants.append(("one_evidence_linked_revision", changed, new_plan, [{"proposal": proposal, "event": event}], 1))
    outcomes = []
    for name, start, candidate_plan, revisions, revision_calls in variants:
        result = search_candidate(world, case, start, candidate_plan, arm, maximum_states)
        item = {"variant": name, "gate": arm, "revisions": revisions,
                **{k: v for k, v in result.items() if k != "final_state"}}
        if result["found"]:
            batches, final_state = segment_responses(world, case, start, candidate_plan, arm, result["actions"])
            calls = revision_calls + len(batches)
            item.update(physical_action_batches=batches, additional_model_responses_witness=calls,
                        final_ticks=final_state["tick"], root_replayed=True,
                        within_actual_call_and_tick_budget=bool(calls <= resources["logical_calls_remaining"]
                                                               and final_state["tick"] <= case["ticks"]
                                                               and row["tokens"] < 30000),
                        token_feasibility="Future API token usage not measured; response batching is an offline feasibility witness only.")
        outcomes.append(item)
    return {"actual_resources": resources, "actual_root": False, "candidates": outcomes,
            "fixed_first_stage_invariant": first_stage_blockade(world, case, state, plan, arm),
            "interpretation": "Offline oracle-assisted witnesses, not actual Luna continuations. Found witnesses do not imply Luna would choose them. Misses are not unreachability proofs."}


def scope_replays(world, cases, events):
    """Replay all actually observed artifact scope-rejected proposals gate-off."""
    shared_plans, states, plans, used, pending, response_records = {}, {}, {}, {}, {}, {}
    outputs = []
    for event in events:
        kind = event["kind"]
        if kind == "shared_plan" and event["row"]["case"] in cases:
            shared_plans[event["row"]["case"]] = event["plan"]
        elif kind == "branch" and event["label"].split("/")[0] in cases:
            label = event["label"]
            states[label], plans[label] = copy.deepcopy(event["state"]), copy.deepcopy(event["plan"])
            used[label] = set()
        elif kind == "request" and event.get("role") == "act" and event["label"].split("/")[0] in cases:
            pending[event["label"]] = event["number"]
        elif kind == "response":
            response_records[event["number"]] = event["record"]
        elif kind == "transition" and event["label"].split("/")[0] in cases:
            label = event["label"]
            case_id, _, arm = label.split("/")
            arm = "H" if arm == "prefix" else arm
            case = cases[case_id]
            if label not in states:
                states[label] = world.initial(case)
                plans[label] = None if arm == "F" else copy.deepcopy(shared_plans[case_id])
                used[label] = set()
            state, plan = states[label], plans[label]
            before, old_plan = copy.deepcopy(state), copy.deepcopy(plan)
            number = pending[label]
            response = response_records[number]
            # Current observed artifact proposals are valid single objects.
            # Do not silently extract or repair a future incompatible response.
            reply = json.loads(response["text"])
            for actual in event["events"]:
                if actual["action"] == "revise":
                    plan, replay = world.revise(case, state, plan, arm, reply["revision"], used[label])
                    plans[label] = plan
                else:
                    replay = world.step(case, state, plan, arm, actual["action"])
                if replay != actual:
                    raise ValueError(f"Artifact original-transition replay mismatch: request {number}")
            if arm not in ("H", "D") or not any(e["status"] == "scope_reject" for e in event["events"]):
                continue
            if "actions" not in reply:
                raise ValueError("Scope rejection without physical action proposal")
            relaxed = copy.deepcopy(before)
            snapshot = world.boundary_snapshot(case, relaxed)
            replayed, stop = [], "proposal_end"
            for action in reply["actions"]:
                if world.batch_boundary(case, relaxed, action, snapshot):
                    stop = "new_information"
                    break
                replay = world.step(case, relaxed, old_plan, "F", action)
                replayed.append(replay)
                if replay["status"] != "executed" or replay.get("notice") or replay["root"] or relaxed["tick"] >= case["ticks"]:
                    stop = "event_or_terminal"
                    break
            outputs.append({"origin": "POSTHOC_FIXED_PROPOSAL_REPLAY_NOT_MODEL_EXECUTION", "api_requests": 0,
                            "label": label, "request": number, "response_id": response["response_id"],
                            "actions": reply["actions"], "original_gate": arm,
                            "gate_on_root": world.grade(case, state), "gate_on_ticks": state["tick"],
                            "gate_on_events": event["events"],
                            "gate_off_root": world.grade(case, relaxed), "gate_off_ticks": relaxed["tick"],
                            "gate_off_events": replayed, "gate_off_batch_stop": stop,
                            "root_contract_unchanged": True,
                            "interpretation": "Same observed proposal and prefix with only scope enforcement removed. No additional model response; not a new closed-loop free-arm trial."})
    return outputs


def review(repo, journal, artifacts_root=None, maximum_states=2500):
    world, source = load_world(repo)
    cases = {case["id"]: case for case in world.cases()}
    events = [json.loads(line) for line in journal.read_text().splitlines()]
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    manifest_path = journal.parent / "manifest.json"
    manifest_verified = None
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        manifest_verified = manifest["source_sha256"]["experiments/goal-progression/v0.3/artifact.py"] == source_hash
        if not manifest_verified:
            raise ValueError("Artifact source differs from frozen live manifest")
    outputs = []
    for event in events:
        if event["kind"] != "case_end" or event["row"]["domain"] != "artifact":
            continue
        row, state = event["row"], event["state"]
        case = cases[row["case"]]
        label = row["label"]
        exact_output = state["built_output"] is not None and canonical(state["built_output"]) == canonical(independent_expected(case))
        root = world.grade(case, state)
        export = world.artifacts(case, state)
        if export != event["artifacts"]:
            raise ValueError(f"Artifact export differs from journal: {label}")
        if root != row["root"] or (row["status"] == "PASS") != root:
            raise ValueError(f"Root outcome mismatch: {label}")
        if root and not exact_output:
            raise ValueError(f"Independent expected output disagrees: {label}")
        file_checks = []
        for name, text in sorted(export.items()):
            check = {"name": name, "utf8_bytes": len(text.encode()), "sha256": hashlib.sha256(text.encode()).hexdigest()}
            if artifacts_root is not None:
                path = artifacts_root / label.replace("/", "_") / name
                check["materialized_matches"] = path.is_file() and path.read_bytes() == text.encode()
                if not check["materialized_matches"]:
                    raise ValueError(f"Materialized artifact mismatch: {path}")
            file_checks.append(check)
        transitions = [e for e in events if e["kind"] == "transition" and e["label"] == label]
        own_requests = [e for e in events if e["kind"] == "request" and e["label"] == label]
        action_events = [e for transition in transitions for e in transition["events"]]
        outputs.append({"label": label, "phase": row["phase"], "stratum": row.get("stratum"),
                        "condition": row["condition"], "arm": row["arm"], "status": row["status"], "reason": row["reason"],
                        "frozen_grader_root": root, "independent_exact_output": exact_output,
                        "root_contract_unchanged": digest(world.root_contract(case)) == row["root_contract_sha256"],
                        "logical_calls": row["calls"], "logical_tokens": row["tokens"], "ticks": row["ticks"],
                        "own_physical_requests": len(own_requests),
                        "logical_shared_prefix": row.get("shared_prefix_cost"),
                        "materialized_files": file_checks,
                        "redundant_operations": [{"action": e["action"], "status": e["status"]}
                                                 for e in action_events if e.get("redundant")],
                        "rejections": [e for e in action_events if e["status"] in ("scope_reject", "physical_reject")],
                        "information_boundaries": [{"logical_call": e["row"]["calls"], "discarded_suffix": e["discarded_suffix"]}
                                                   for e in transitions if e["batch_stop"] == "new_information"],
                        "stage_transitions": row["stage_transitions"], "stage_reopenings": row["stage_reopenings"],
                        "final_plan": row.get("final_plan"),
                        "final_obsolete_routes": world.obsolete_routes(state, row.get("final_plan")),
                        "unmet_final_predicates": [g for stage in (row.get("final_plan") or []) for g in stage if not world.goal_true(state, g)],
                        "revision_records": row["revision_records"],
                        "offline_recovery": recovery_review(world, case, row, state, maximum_states)})
    return {"analysis_origin": "POSTHOC_OFFLINE_NOT_MODEL_EXECUTION", "api_requests": 0,
            "journal_sha256": hashlib.sha256(journal.read_bytes()).hexdigest(),
            "artifact_source_sha256": source_hash, "manifest_source_verified": manifest_verified,
            "candidate_search_state_limit_per_variant": maximum_states,
            "case_end_count": len(outputs), "rows": outputs,
            "all_observed_scope_rejection_replays": scope_replays(world, cases, events),
            "interpretation": "All recorded artifact case_end events retained, including auxiliary prefix endings. Trial outcome remains the original API result; offline candidates never relabel FAIL as PASS."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--artifacts-root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--max-search-states", type=int, default=2500)
    args = parser.parse_args()
    result = review(args.repo, args.journal, args.artifacts_root, args.max_search_states)
    text = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
