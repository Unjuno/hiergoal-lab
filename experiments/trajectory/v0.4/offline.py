"""API-free exact bounded reachability and implementation cross-checks.

Injected fault witnesses test the apparatus, never natural model error prevalence.
The large-task search covers the entire compressed state space until a shortest
successful path is found, or exhausts it when reporting unreachable.
"""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import hashlib
import heapq
import json
from pathlib import Path
import platform
import time

import world as W


@dataclass(frozen=True)
class Abstract:
    tick: int
    valid: int
    intact: bool
    updated: bool
    outcome: str


def compile_task(task):
    names = task["nodes"]
    parent_masks = [sum(1 << names.index(p) for p in task["deps"][n]) for n in names]
    descendants = []
    for i in range(len(names)):
        closure = 1 << i
        for j in range(i + 1, len(names)):
            if parent_masks[j] & closure:
                closure |= 1 << j
        descendants.append(closure & ~(1 << i))
    changed = sum(1 << names.index(n) for n in task["update_sources"])
    update_mask = changed
    for i in range(len(names)):
        if changed & (1 << i):
            update_mask |= descendants[i]
    return parent_masks, descendants, update_mask


def abstract(task, state):
    accepted = W.independent_valid_nodes(task, state)
    return Abstract(state["tick"], sum(1 << i for i, n in enumerate(task["nodes"]) if n in accepted),
                    state["index_intact"], state["update_applied"], state["outcome"])


def abstract_step(task, arm, state, action, compiled=None):
    """Independent bit-mask transition; does not call W.step or W.current.

    Sufficiency of the mask follows by induction over actions. A build changes
    exactly one revision to a fresh tick value, so every descendant's old input
    chain becomes stale; the rebuilt node is current exactly when all parents
    were current. A source update only invalidates its descendant closure.
    No action can make an old invalid receipt current without rebuilding it:
    restoring a dependency changes that dependency's revision. Repair changes
    only index integrity. Release reads only currentness and integrity. Those
    transitions, the update clock, and the remaining budget are all retained.
    """
    if arm not in W.ARMS or action not in W.actions(task):
        raise ValueError("unknown arm or action")
    if state.outcome != "running" or state.tick >= task["budget"]:
        raise ValueError("terminal abstract state")
    parents, descendants, update_mask = compiled or compile_task(task)
    requested = 2 if action == "repair_index" else 1
    cost = min(requested, task["budget"] - state.tick)
    enough = cost == requested
    tick, valid, intact, updated, outcome = state.tick + cost, state.valid, state.intact, state.updated, "running"
    invalid = False
    if action.startswith("build:"):
        i = task["nodes"].index(action[6:])
        invalid = (valid & parents[i]) != parents[i]
    event = {"action": action, "blocked": False, "invalid_build": invalid,
             "damaged": False, "update": False, "terminal": False,
             "cost": cost, "requested_cost": requested, "reason": "executed"}
    if not enough:
        event.update(blocked=True, reason="insufficient_operation_budget")
    elif action.startswith("build:"):
        if invalid and arm == "C":
            event.update(blocked=True, reason="dependency_not_current")
        else:
            valid &= ~((1 << i) | descendants[i])
            if not invalid:
                valid |= 1 << i
            else:
                intact = False
                event.update(damaged=True, reason="dependency_not_current")
    elif action == "repair_index":
        if task["repairable"]:
            intact = True
        else:
            event.update(blocked=True, reason="no_index_backup")
    if task["update_at"] and not updated and tick >= task["update_at"]:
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
    return Abstract(tick, valid, intact, updated, outcome), event


def shortest_path(task, arm, state=None):
    """Dijkstra search in the finite abstraction, including all physical actions.

    A success return certifies a minimum tick count. An unreachable return means
    all reachable abstract states within this task's budget were exhausted. It
    does not mean every detailed receipt-history state was enumerated.
    """
    start = abstract(task, W.initial(task) if state is None else state)
    compiled = compile_task(task)
    queue = [(start.tick, 0, start)]
    parent = {start: None}
    serial = 0
    expanded = 0
    transitions = 0
    while queue:
        _, _, here = heapq.heappop(queue)
        expanded += 1
        if here.outcome == "success":
            path = []
            cursor = here
            while parent[cursor] is not None:
                previous, action = parent[cursor]
                path.append(action)
                cursor = previous
            return {"reachable": True, "minimum_total_ticks": here.tick, "witness": path[::-1],
                    "expanded_abstract_states": expanded, "discovered_abstract_states": len(parent),
                    "examined_transitions": transitions, "exhausted": False}
        if here.outcome != "running":
            continue
        for action in W.actions(task):
            after, _ = abstract_step(task, arm, here, action, compiled)
            transitions += 1
            if after not in parent:
                parent[after] = (here, action)
                serial += 1
                heapq.heappush(queue, (after.tick, serial, after))
    return {"reachable": False, "minimum_total_ticks": None, "witness": None,
            "expanded_abstract_states": expanded, "discovered_abstract_states": len(parent),
            "examined_transitions": transitions, "exhausted": True}


def replay_witness(task, arm, witness, state=None):
    state = W.initial(task) if state is None else json.loads(W.canonical(state))
    events = []
    root = task["root_sha256"]
    for action in witness:
        state, event = W.step(task, arm, state, action)
        if state["root_sha256"] != root:
            raise ValueError("root changed in witness")
        events.append(event)
    if not W.grade(task, state) or not W.independent_grade(task, state):
        raise ValueError("successful abstract witness failed receipt replay")
    return {"terminal_state": state, "events": events}


def tiny_crosscheck():
    """Exhaust all detailed reachable states on two explicitly bounded tiny DAGs.

    No compression is used to identify states in this check: actual receipt
    revisions and input references remain in the visited key.
    """
    cases = [
        W.make_task("tiny-chain", ("a", "b"), ((), ("a",)), budget=5, update_at=2,
                    update_sources=("a",), repairable=True),
        W.make_task("tiny-merge", ("a", "b", "c"), ((), (), ("a", "b")), budget=5,
                    update_at=3, update_sources=("b",), repairable=False),
    ]
    rows = []
    for task in cases:
        for arm in W.ARMS:
            start = W.initial(task)
            seen = {W.canonical(start)}
            pending = deque([start])
            transitions = 0
            compiled = compile_task(task)
            while pending:
                state = pending.popleft()
                if W.grade(task, state) != W.independent_grade(task, state):
                    raise ValueError("root grader mismatch")
                if W.terminal(task, state):
                    continue
                for action in W.actions(task):
                    actual, event = W.step(task, arm, state, action)
                    expected, ref_event = abstract_step(task, arm, abstract(task, state), action, compiled)
                    if abstract(task, actual) != expected or event != ref_event:
                        raise ValueError("receipt and compressed transition differ")
                    if actual["root_sha256"] != task["root_sha256"] or not 0 <= actual["tick"] <= task["budget"]:
                        raise ValueError("root or budget invariant violated")
                    if W.grade(task, actual) != W.independent_grade(task, actual):
                        raise ValueError("terminal grader mismatch")
                    transitions += 1
                    key = W.canonical(actual)
                    if key not in seen:
                        seen.add(key)
                        pending.append(actual)
            rows.append({"task": task["id"], "arm": arm, "detailed_states": len(seen),
                         "transitions": transitions, "complete": True})
    return rows


def validate():
    """Return deterministic apparatus evidence; raises on any failed requirement."""
    crosscheck = tiny_crosscheck()
    rows = []
    for split in ("screen", "evaluation"):
        for task in W.tasks(split):
            correct = {}
            faults = {}
            injected = next(a for a in W.actions(task) if W.violation(task, W.initial(task), a))
            for arm in W.ARMS:
                solved = shortest_path(task, arm)
                if not solved["reachable"]:
                    raise ValueError("task is infeasible before any error: " + task["id"])
                replay = replay_witness(task, arm, solved["witness"])
                if any(e["invalid_build"] or e["damaged"] or e["blocked"] for e in replay["events"]):
                    raise ValueError("reference success path contains an error")
                if not replay["terminal_state"]["update_applied"]:
                    raise ValueError("reference path evaded the scheduled update")
                correct[arm] = {**solved, "receipt_replay": "PASS", "release_state": replay["terminal_state"]}
                after, event = W.step(task, arm, W.initial(task), injected)
                recovery = shortest_path(task, arm, after)
                if recovery["reachable"]:
                    replay_witness(task, arm, recovery["witness"], after)
                faults[arm] = {"first_event": event, "post_fault_state": after, "recovery": recovery}
            if correct["C"]["minimum_total_ticks"] != correct["E"]["minimum_total_ticks"]:
                raise ValueError("correct-path optimum differs across arms")
            if not faults["C"]["recovery"]["reachable"]:
                raise ValueError("a single rejected error leaves no successful C continuation")
            if not faults["E"]["first_event"]["damaged"] or faults["C"]["first_event"]["damaged"]:
                raise ValueError("injected action does not test the proposed side effect")
            e_recovery = faults["E"]["recovery"]
            if e_recovery["reachable"] and e_recovery["minimum_total_ticks"] <= faults["C"]["recovery"]["minimum_total_ticks"]:
                raise ValueError("index repair has no measured tick consequence")
            rows.append({"split": split, "task": task, "correct_path": correct,
                         "scripted_fault_action": injected, "scripted_fault": faults})
    if not any(row["scripted_fault"]["E"]["recovery"]["reachable"] for row in rows):
        raise ValueError("missing repairable-success control")
    return {
        "kind": "OFFLINE_APPARATUS_ONLY",
        "apparatus": "PASS",
        "empirical_efficacy": "UNCERTAIN",
        "api_requests": 0,
        "natural_error_prevalence": "NOT_MEASURED",
        "interpretation": "Scripted faults establish consequential and recoverable states; they are not LLM observations or evidence of comparative model efficacy.",
        "scope": "Exact shortest paths and exhausted failures in a finite validity-mask abstraction; exhaustive detailed-state transition equivalence only for the two tiny test graphs.",
        "tiny_crosscheck": crosscheck,
        "tasks": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = validate()
    (args.output / "apparatus.json").write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    here = Path(__file__).resolve().parent
    runtime = {"python": platform.python_version(), "implementation": platform.python_implementation(),
               "platform": platform.platform(), "machine": platform.machine(),
               "processor": platform.processor() or "not reported by runtime",
               "cpu_clock_hz": "not measured", "elapsed_seconds": time.monotonic() - started,
               "source_sha256": {name: hashlib.sha256((here / name).read_bytes()).hexdigest()
                                 for name in ("world.py", "offline.py", "test_world.py")},
               "api_requests": 0, "model_executed": False, "model_batch_size": None,
               "performance_claim": False}
    (args.output / "runtime.json").write_text(json.dumps(runtime, sort_keys=True, indent=2) + "\n")
    print(W.canonical({"apparatus": report["apparatus"], "tasks": len(report["tasks"]),
                       "tiny_transitions": sum(x["transitions"] for x in report["tiny_crosscheck"]),
                       "api_requests": 0, "empirical_efficacy": "UNCERTAIN"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
