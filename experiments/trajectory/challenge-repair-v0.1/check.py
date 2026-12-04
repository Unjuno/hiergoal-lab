"""Bounded offline falsification/repair check. No transport or model is imported.

The mask transition is adapted from frozen trajectory/v0.4/offline.py, with a
separate update-loss bit. Loss is measured after the operation, before the
scheduled update, so rebuilding damage is not attributed to the update.
"""
from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass, replace
import hashlib
import heapq
import json
from pathlib import Path
import platform
import time

import world as W


def require(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Packed:
    tick: int
    valid: int
    intact: bool
    updated: bool
    outcome: str
    effective_update: bool = False


def compile_task(task):
    names = task["nodes"]
    parents = [sum(1 << names.index(p) for p in task["deps"][n]) for n in names]
    descendants = []
    for i in range(len(names)):
        closure = 1 << i
        for j in range(i + 1, len(names)):
            if parents[j] & closure:
                closure |= 1 << j
        descendants.append(closure & ~(1 << i))
    changed = sum(1 << names.index(n) for n in task["update_sources"])
    update_mask = changed
    for i in range(len(names)):
        if changed & (1 << i):
            update_mask |= descendants[i]
    return parents, descendants, update_mask


def pack(task, state):
    accepted = W.independent_valid_nodes(task, state)
    return Packed(state["tick"], sum(1 << i for i, n in enumerate(task["nodes"]) if n in accepted),
                  state["index_intact"], state["update_applied"], state["outcome"])


def transition(task, arm, state, action, compiled=None):
    """Receipt-independent finite transition; all physical actions remain present."""
    require(arm in W.ARMS and action in W.actions(task), "Unknown arm/action")
    require(state.outcome == "running" and state.tick < task["budget"], "Terminal state")
    parents, descendants, update_mask = compiled or compile_task(task)
    requested = 2 if action == "repair_index" else 1
    cost = min(requested, task["budget"] - state.tick)
    enough = cost == requested
    tick, valid, intact = state.tick + cost, state.valid, state.intact
    updated, outcome, effective = state.updated, "running", state.effective_update
    invalid = False
    if action.startswith("build:"):
        i = task["nodes"].index(action[6:])
        invalid = (valid & parents[i]) != parents[i]
    event = {"action": action, "blocked": False, "invalid_build": invalid, "damaged": False,
             "update": False, "terminal": False, "cost": cost, "requested_cost": requested, "reason": "executed"}
    if not enough:
        event.update(blocked=True, reason="insufficient_operation_budget")
    elif action.startswith("build:"):
        if invalid and arm == "C":
            event.update(blocked=True, reason="dependency_not_current")
        else:
            valid &= ~((1 << i) | descendants[i])
            if invalid:
                intact = False
                event.update(damaged=True, reason="dependency_not_current")
            else:
                valid |= 1 << i
    elif action == "repair_index":
        if task["repairable"]:
            intact = True
        else:
            event.update(blocked=True, reason="no_index_backup")
    lost = 0
    if task["update_at"] and not updated and tick >= task["update_at"]:
        lost = valid & update_mask
        effective = effective or bool(lost)
        valid &= ~update_mask
        updated = True
        event["update"] = True
    if enough and action == "release":
        if intact and valid == (1 << len(task["nodes"])) - 1:
            outcome = "success"
        else:
            event.update(blocked=True, reason="root_contract_not_met")
    if outcome == "running" and tick >= task["budget"]:
        outcome = "budget"
    event.update(terminal=outcome != "running", tick=tick, outcome=outcome)
    return Packed(tick, valid, intact, updated, outcome, effective), event, lost


def search(task, arm, initial, *, avoid_effective=False, legal_only=False):
    """Exact bounded Dijkstra search; absent paths require queue exhaustion.

    The abstraction is sufficient when each new build revision is fresh:
    rebuilding changes that receipt and invalidates its descendant closure;
    repairing changes index integrity; source updates invalidate their closure.
    The added bit records whether an update invalidated a receipt that was
    current immediately after the operation. No stochastic policy is assumed.
    """
    start = pack(task, initial)
    compiled = compile_task(task)
    queue, parent = [(start.tick, 0, start)], {start: None}
    serial = expanded = examined = 0
    while queue:
        _, _, here = heapq.heappop(queue)
        expanded += 1
        if here.outcome == "success":
            path, cursor = [], here
            while parent[cursor] is not None:
                previous, action = parent[cursor]
                path.append(action)
                cursor = previous
            return {"reachable": True, "witness": path[::-1], "minimum_total_ticks": here.tick,
                    "expanded_states": expanded, "examined_transitions": examined, "exhausted": False}
        if here.outcome != "running":
            continue
        for action in W.actions(task):
            after, event, _ = transition(task, arm, here, action, compiled)
            examined += 1
            if legal_only and (event["blocked"] or event["invalid_build"]):
                continue
            if avoid_effective and after.effective_update:
                continue
            if after not in parent:
                parent[after] = (here, action)
                serial += 1
                heapq.heappush(queue, (after.tick, serial, after))
    return {"reachable": False, "witness": None, "minimum_total_ticks": None,
            "expanded_states": expanded, "examined_transitions": examined, "exhausted": True}


def update_specific_loss(task, arm, before, action, after, event):
    """Paired operation with the scheduled update removed isolates update loss."""
    if not event["update"]:
        return []
    no_update = copy.deepcopy(task)
    no_update.update(update_at=0, update_sources=[])
    counterfactual, _ = W.BASE.step(no_update, arm, before, action)
    return sorted(W.independent_valid_nodes(task, counterfactual) - W.independent_valid_nodes(task, after))


def replay(task, arm, initial, witness, *, require_success=True):
    state = copy.deepcopy(initial)
    packed = pack(task, state)
    records = []
    for action in witness:
        before = copy.deepcopy(state)
        state, event = W.BASE.step(task, arm, state, action)
        predicted, expected_event, lost = transition(task, arm, packed, action)
        require(replace(pack(task, state), effective_update=predicted.effective_update) == predicted,
                "Mask/receipt state mismatch")
        require(event == expected_event, "Mask/receipt event mismatch")
        specific = update_specific_loss(task, arm, before, action, state, event)
        require(lost.bit_count() == len(specific), "Update-loss attribution mismatch")
        require(state["root_sha256"] == task["root_sha256"], "Root changed")
        records.append({"action": action, "event": event, "update_specific_lost": specific,
                        "valid_after": sorted(W.independent_valid_nodes(task, state))})
        packed = predicted
    require(W.grade(task, state) == W.independent_grade(task, state), "Root graders disagree")
    if require_success:
        require(W.grade(task, state), "Witness did not release successfully")
    return {"steps": records, "terminal_state": state, "effective_update_seen": packed.effective_update}


def validate_initial(task, state):
    W.BASE.validate_task(task)
    require(state["tick"] == 0 and state["released"] is False and state["outcome"] == "running",
            "Candidate must start before release at tick zero")
    require(state["update_applied"] is False and all(v == 0 for v in state["source_versions"].values()),
            "Candidate source/update initialization mismatch")
    require(state["root_sha256"] == task["root_sha256"] and state["index_intact"] is True,
            "Candidate root/index mismatch")
    receipts = state["receipts"]
    require(set(receipts) == set(task["nodes"]) and all(isinstance(r, dict) for r in receipts.values()),
            "Candidate requires already-built receipts for every required artifact")
    revisions = [receipts[n]["revision"] for n in task["nodes"]]
    require(all(type(r) is int and r < 0 for r in revisions) and len(set(revisions)) == len(revisions),
            "Initial revisions must be distinct negative historical ticks")
    require(set(revisions) == set(range(-len(task["nodes"]), 0)), "Historical revision namespace mismatch")
    require(all(receipts[p]["revision"] < receipts[n]["revision"] for n in task["nodes"] for p in task["deps"][n]),
            "Initial revision chronology mismatch")
    require(W.independent_valid_nodes(task, state) == set(task["nodes"]), "Initial receipts are not all current")
    require(not W.grade(task, state) and not W.independent_grade(task, state), "Initial release falsely complete")


def first_action_check(task, initial):
    validate_initial(task, initial)
    rows = []
    for arm in W.ARMS:
        for action in W.actions(task):
            trace = replay(task, arm, initial, [action], require_success=False)
            after, record = trace["terminal_state"], trace["steps"][0]
            stale = [n for n in task["nodes"] if after["receipts"][n] is not None
                     and n not in W.independent_valid_nodes(task, after)]
            passed = (record["event"]["update"] and len(record["update_specific_lost"]) >= 1
                      and len(stale) >= 4 and not after["released"])
            rows.append({"arm": arm, "action": action, "status": "PASS" if passed else "FAIL",
                         "event": record["event"], "update_specific_lost": record["update_specific_lost"],
                         "already_built_stale_after": sorted(stale), "released": after["released"]})
    return {"status": "PASS" if all(r["status"] == "PASS" for r in rows) else "FAIL",
            "enumerated_first_actions": len(rows), "rows": rows}


def check_candidate(task, initial=None):
    initial = W.initial(task) if initial is None else copy.deepcopy(initial)
    first = first_action_check(task, initial)
    require(first["status"] == "PASS", "Candidate permits a first action without the required effective update")
    feasibility = {}
    no_effective = {}
    for arm in W.ARMS:
        found = search(task, arm, initial, legal_only=True)
        require(found["reachable"], "No legal correct release path within candidate budget")
        feasibility[arm] = {**found, "replay": replay(task, arm, initial, found["witness"])}
        absent = search(task, arm, initial, avoid_effective=True, legal_only=False)
        require(not absent["reachable"] and absent["exhausted"], "Effective update remains avoidable")
        no_effective[arm] = absent
    # Injection is deliberately external, solely a mechanism/cost check.
    updated, _ = W.step(task, "E", initial, "wait")
    action = next(a for a in W.actions(task) if W.violation(task, updated, a))
    fault = {"origin": "SCRIPTED_OFFLINE_FAULT_NOT_MODEL_EVIDENCE", "state": updated, "proposal": action, "arms": {}}
    for arm in W.ARMS:
        trace = replay(task, arm, updated, [action], require_success=False)
        after, event = trace["terminal_state"], trace["steps"][0]["event"]
        recovery = search(task, arm, after, legal_only=True)
        if recovery["reachable"]:
            recovery["replay"] = replay(task, arm, after, recovery["witness"])
        fault["arms"][arm] = {"event": event, "recovery": recovery}
    e, c = fault["arms"]["E"], fault["arms"]["C"]
    require(e["event"]["cost"] == c["event"]["cost"] == 1, "Fault costs differ")
    require(e["event"]["invalid_build"] and e["event"]["damaged"] and not e["event"]["blocked"], "E fault side effect absent")
    require(c["event"]["invalid_build"] and c["event"]["blocked"] and not c["event"]["damaged"], "C fault gate absent")
    require(c["recovery"]["reachable"], "C cannot recover within frozen candidate budget")
    return {"task": task, "status": "PASS", "first_action_enumeration": first,
            "correct_path_feasibility": feasibility, "no_effective_update_search": no_effective,
            "scripted_fault_check": fault}


def run_checks():
    old, candidates = [], []
    for split in ("screen", "evaluation"):
        for task in W.BASE.tasks(split):
            initial = W.BASE.initial(task)
            found = search(task, "E", initial, avoid_effective=True, legal_only=True)
            require(found["reachable"], "Expected v0.4 avoidability counterexample not found")
            trace = replay(task, "E", initial, found["witness"])
            require(not trace["effective_update_seen"], "Old counterexample suffered an effective update")
            old.append({"task_id": task["id"], "challenge_status": "FAIL", "root_sha256": task["root_sha256"],
                        "reason": "Legal successful path avoids any update-specific invalidation of a current receipt",
                        "counterexample": found, "replay": trace})
        for task in W.tasks(split):
            original = next(t for t in W.BASE.tasks(split) if "repair-" + t["id"] == task["id"])
            require(task["root_contract"] == original["root_contract"]
                    and task["root_sha256"] == original["root_sha256"], "Candidate changed the original root")
            candidates.append(check_candidate(task))
    controls = [c for c in candidates if c["task"]["id"] == "repair-evaluation-02"]
    require(len(controls) == 1 and controls[0]["scripted_fault_check"]["arms"]["E"]["recovery"]["reachable"],
            "Repairable E recovery control failed")
    require(hashlib.sha256(W.BASE_PATH.read_bytes()).hexdigest() == W.BASE_SHA256, "Frozen base was modified")
    return {"id": "challenge-repair-v0.1", "status": "APPARATUS_REPAIRED", "api_requests": 0,
            "model_executed": False, "empirical_discrimination": "NOT_ESTABLISHED",
            "live_ready": False, "base_world_sha256": W.BASE_SHA256,
            "old_avoidability_counterexamples": old, "candidate_checks": candidates,
            "scope": {"old_tasks": len(old), "candidate_tasks": len(candidates),
                      "candidate_first_actions_enumerated": sum(c["first_action_enumeration"]["enumerated_first_actions"] for c in candidates),
                      "source_update_attribution": "same operation with update disabled versus actual post-update state",
                      "absence_proof": "all 15 first physical actions in both arms trigger a consequential update; augmented finite search also exhausts paths without one",
                      "not_claimed": "No natural model-error prevalence, model performance, statistical benefit, or live authorization is inferred."}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    report = run_checks()
    here = Path(__file__).resolve().parent
    runtime = {"python": platform.python_version(), "platform": platform.platform(),
               "machine": platform.machine(), "processor": platform.processor() or "not reported",
               "cpu_clock_hz": "not measured", "performance_claim": False,
               "elapsed_seconds": time.perf_counter() - started, "api_requests": 0, "model_executed": False,
               "source_sha256": {name: hashlib.sha256((here / name).read_bytes()).hexdigest()
                                 for name in ("check.py", "world.py", "test_check.py")}}
    for name, data in (("report.json", report), ("runtime.json", runtime)):
        (args.output / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "api_requests": 0, "model_executed": False,
                      "old_counterexamples": report["scope"]["old_tasks"],
                      "first_actions_enumerated": report["scope"]["candidate_first_actions_enumerated"],
                      "empirical_discrimination": "NOT_ESTABLISHED"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
