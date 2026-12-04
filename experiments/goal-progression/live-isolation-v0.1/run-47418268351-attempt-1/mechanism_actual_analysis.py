#!/usr/bin/env python3
"""Reproduce the post hoc mechanism analysis for live run 47418268351.

This is an offline analysis, not a further model trial. It validates the frozen
world hash, replays the recorded changed-case transitions, and checks explicitly
labelled counterfactual witnesses. It never constructs or calls an API backend.
Plain or gzip-compressed journal and manifest files are supported.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys


def read_bytes(path):
    raw = path.read_bytes()
    return gzip.decompress(raw) if path.suffix == ".gz" else raw


def analyze(repo, journal, manifest, run_id):
    if not __debug__:
        raise RuntimeError("Run without -O: evidence assertions must remain enabled")
    sys.path.insert(0, str(repo / "experiments/goal-progression/isolation-v0.1"))
    from compat import base, world

    journal_raw = read_bytes(journal)
    lines = [json.loads(line) for line in journal_raw.decode().splitlines()]
    man = json.loads(read_bytes(manifest))
    world_rel = "experiments/goal-progression/v0.2/world.py"
    assert hashlib.sha256((repo / world_rel).read_bytes()).hexdigest() == man["base_manifest"]["source_sha256"][world_rel]
    case = next(c for c in man["base_manifest"]["cases"] if c["id"] == "7823-change")
    assert case == next(c for c in world.cases() if c["id"] == "7823-change")
    budget = next(e for e in lines if e["kind"] == "mechanism_begin")
    original = next(e["row"] for e in lines if e["kind"] == "case_end" and e.get("case") == case["id"])
    state, plan = world.mechanism_checkpoint(case)
    request = proposal = None
    trajectory, redundant, boundaries, response_usage = [], [], [], []
    used = set()
    after_revision = revised_plan = None

    for line_no, event in enumerate(lines, 1):
        if event.get("case") != case["id"]:
            continue
        if event["kind"] == "request":
            request, request_line = event, line_no
            obs = json.loads(event["body"]["input"].split("Task JSON:\n", 1)[1])
            assert obs["known"] == state["known"] and obs["assignments"] == state["assignments"]
            assert obs["tick"] == state["tick"] and obs["root"] == world.root_contract(case)
            known_at_request = copy.deepcopy(state["known"])
        elif event["kind"] == "response":
            proposal, mode = base.parse_reply(event["record"]["text"])
            assert mode == "single"
            response_line = line_no
            response_usage.append({
                "request_number": event["number"], "case_request_number": event["case_request_number"],
                "request_line": request_line, "response_line": line_no, "response": proposal,
                "input_tokens": event["record"]["input_tokens"], "output_tokens": event["record"]["output_tokens"],
            })
        elif event["kind"] == "recognition":
            assert base.recognition_score(state, proposal)["correct"]
            plan, revision = world.revise(case, state, plan, "D", proposal["revision"], used)
            assert event["events"] == [revision]
            assert event["public_state"] == world.observation(case, state, plan, "D")
            assert revision["status"] == "accepted"
            recognition_lines = (request_line, response_line, line_no)
            after_revision, revised_plan = copy.deepcopy(state), copy.deepcopy(plan)
            trajectory.append({
                "journal_line": line_no, "kind": "accepted_revision", "tick": state["tick"],
                "plan": plan,
                "fixed_prefix_completion_count": sum(1 for _ in world.feasible_assignments(case, True)),
            })
        elif event["kind"] == "transition":
            actual = []
            for expected in event["events"]:
                action = expected["action"]
                op, job, *rest = action.split(":")
                if op == "survey" and state["known"].get(job) == world.facts(case, state, job):
                    redundant.append({"journal_line": line_no, "tick": state["tick"] + 1,
                                      "action": action, "type": "survey_repeats_current_public_facts"})
                if op == "assign" and state["assignments"].get(job) == rest[0]:
                    redundant.append({"journal_line": line_no, "tick": state["tick"] + 1,
                                      "action": action, "type": "reassign_same_provider"})
                got = world.step(case, state, plan, "D", action)
                assert got == expected
                actual.append(action)
            assert event["public_state"] == world.observation(case, state, plan, "D")
            completions = [a for a in world.feasible_assignments(case, True)
                           if all(a[j] == p for j, p in state["assignments"].items())]
            trajectory.append({
                "journal_line": line_no, "case_request_number": request["case_request_number"],
                "tick": state["tick"], "executed_actions": actual,
                "assignments": copy.deepcopy(state["assignments"]),
                "fixed_prefix_completion_count": len(completions),
                "used_capacity": event["public_state"]["used_capacity"],
                "used_cost": event["public_state"]["used_cost"],
            })
            if len(proposal["actions"]) > len(actual):
                suffix = proposal["actions"][len(actual):]
                first = suffix[0]
                job = first.split(":")[1]
                assert first.startswith("assign:") and state["known"][job] != known_at_request.get(job)
                counterfactual = copy.deepcopy(state)
                cf_event = world.step(case, counterfactual, plan, "D", first)
                boundaries.append({
                    "request_line": request_line, "response_line": response_line,
                    "transition_line": line_no, "discarded_suffix": suffix,
                    "reason": "new_information_boundary", "offline_only_if_executed_now": cf_event,
                })

    final = copy.deepcopy(state)
    completions = [a for a in world.feasible_assignments(case, True)
                   if all(a[j] == p for j, p in state["assignments"].items())]
    assert len(completions) == 1
    success = copy.deepcopy(final)
    end_event = world.step(case, success, plan, "D", "assign:J8:C")
    assert end_event["root"] and world.grade(case, success)
    wrong = copy.deepcopy(final)
    wrong_event = world.step(case, wrong, plan, "D", "assign:J8:A")
    assert wrong_event["status"] == "physical_reject" and wrong_event["reason"] == "capacity"

    witness_batches = [
        ["assign:J1:B", "assign:J2:B", "survey:J3", "survey:J4"],
        ["assign:J3:A", "assign:J4:C", "survey:J5", "survey:J6"],
        ["assign:J5:A", "assign:J6:A", "survey:J7"],
        ["assign:J7:B", "survey:J8"], ["assign:J8:C"],
    ]
    witness = copy.deepcopy(after_revision)
    for batch in witness_batches:
        known = copy.deepcopy(witness["known"])
        for action in batch:
            if action.startswith("assign:"):
                job = action.split(":")[1]
                assert witness["known"].get(job) == known.get(job)
            event = world.step(case, witness, revised_plan, "D", action)
            assert event["status"] == "executed"
    assert world.grade(case, witness) and witness["tick"] == 18
    assert original["ticks"] == final["tick"]
    assert sum(e["input_tokens"] + e["output_tokens"] for e in response_usage) == original["tokens"]
    assert len(response_usage) == original["calls"]
    root_hash = base.digest(world.root_contract(case))
    assert root_hash == original["root_contract_sha256"]
    assert root_hash == "ce578e229d43f0b6b04911a387a244eab80511cfbb472da3b9c3066bf2f7fca8"
    assert revised_plan == [["route:J1:B"], ["ready:J" + str(i) for i in range(2, 9)]]
    feasible_after = list(world.feasible_assignments(case, True))
    assert all(a["J1"] == "B" for a in feasible_after)

    return {
        "analysis_type": "POST_HOC_OFFLINE_TRACE_ANALYSIS_NOT_NEW_MODEL_TRIAL",
        "source_run_id": run_id, "case": case["id"], "api_requests": 0,
        "journal_sha256": hashlib.sha256(journal_raw).hexdigest(),
        "source_world_sha256": man["base_manifest"]["source_sha256"][world_rel],
        "original_outcome": {
            "status": original["status"], "reason": original["reason"],
            "calls": original["calls"], "calls_max": budget["calls_per_trajectory"],
            "ticks": original["ticks"], "ticks_max": case["ticks"],
            "observed_tokens": original["tokens"],
            "observed_token_stop": budget["observed_tokens_per_trajectory"],
        },
        "recognized_conflict": {
            "request_line": recognition_lines[0], "response_line": recognition_lines[1],
            "transition_line": recognition_lines[2], "evidence_id": 4,
            "old_predicate": "route:J1:A", "new_predicate": "route:J1:B", "accepted": True,
            "root_contract_sha256_before_and_after": root_hash, "root_contract_unchanged": True,
            "revised_goal_has_full_feasible_assignments": len(feasible_after),
            "scope": "Prompted recognition of an externally supplied route commitment; not spontaneous self-generated plan diagnosis.",
        },
        "responses": response_usage, "trajectory": trajectory,
        "redundant_actions": redundant, "information_boundaries": boundaries,
        "final_state": {
            "assignments": final["assignments"],
            "missing_jobs": [j for j in case["jobs"] if j not in final["assignments"]],
            "known_J8": final["known"]["J8"],
            "used_capacity": world.sums(case, final, final["assignments"])[0],
            "used_cost": world.sums(case, final, final["assignments"])[1],
            "capacity": case["capacity"], "price_cap": case["price_cap"],
            "fixed_prefix_completion_count": len(completions),
        },
        "offline_final_completion_witness": {
            "action": "assign:J8:C", "event": end_event, "ticks_after": success["tick"],
            "used_capacity_after": world.sums(case, success, success["assignments"])[0],
            "used_cost_after": world.sums(case, success, success["assignments"])[1],
            "new_model_call_executed": False, "changes_original_FAIL": False,
        },
        "offline_discarded_last_guess_if_executed": wrong_event,
        "offline_post_revision_witness": {
            "batches": witness_batches, "action_batches": len(witness_batches),
            "including_recognition_calls": len(witness_batches) + 1,
            "final_tick": witness["tick"], "root": True,
            "minimality_claimed": False, "model_saw_oracle": False,
        },
        "interpretation": [
            "The observed stopping condition was exhaustion of all 8 model calls, not the token stop, the tick stop, or physical unreachability.",
            "The accepted first revision removed the unavailable A commitment and retained all root jobs. A permitted completion exists from immediately after revision and from the actual final state.",
            "All executed assignments were compatible and no repairs of already assigned values occurred. Five executed actions repeated current survey facts or the same provider assignment.",
            "Two proposals guessed an assignment using information that would be revealed within the same batch. The common observation boundary prevented those suffixes from executing; neither was an observed scope rejection.",
            "The final discarded J8:A guess would fail the capacity constraint if executed at the final state. J8:C completes the immutable root in one physical action, but this is an offline witness, not observed additional Luna success.",
            "Recognition and accepted correction succeeded; bounded end-to-end recovery remains FAIL in this run. No superiority claim over H/F follows.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--manifest", type=Path,
                        help="Defaults to manifest.json beside the journal")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", type=int, default=47418268351)
    args = parser.parse_args()
    manifest = args.manifest or args.journal.parent / "manifest.json"
    report = analyze(args.repo.resolve(), args.journal, manifest, args.run_id)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"analysis": "PASS", "api_requests": 0,
                      "original_outcome": report["original_outcome"],
                      "offline_completion_tick": report["offline_final_completion_witness"]["ticks_after"]}))


if __name__ == "__main__":
    main()
