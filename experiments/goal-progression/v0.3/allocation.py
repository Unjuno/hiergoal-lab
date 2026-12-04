"""New allocation instances on the frozen v0.2 physical simulator.

No live model response participates in task construction. Three predetermined
feasible assignments guarantee an alternative after any eligible root-route
withdrawal. Their hidden offers are used only by offline acceptance checks.
The model's own ordered goal predicates and grouping are preserved verbatim
apart from the historical validator's deterministic within-stage sorting.
"""
from __future__ import annotations

import copy
import importlib.util
import itertools
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "_progression_v03_allocation_physics", HERE.parent / "v0.2" / "world.py")
BASE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BASE)

ARMS = BASE.ARMS
JOBS = BASE.JOBS
PROVIDERS = BASE.PROVIDERS

COMMON_INSTRUCTIONS = """The immutable root is the only terminal acceptance condition.
Each physical action, wait, rejected action, or goal revision costs one operation tick.
An assignment changes the conditional offers of all descendants; changing or clearing
an assignment removes their assignments and surveys. Unrelated jobs are retained.
Root-job offers are public initially. survey:J reveals offers conditioned on all
currently assigned parents; a survey before those assignments is rejected.
assign:J:P requires a current survey and an available provider within common total
capacity and price cap. clear:J removes its assignment and invalidates descendants.
Authoritative maintenance or withdrawal notices may occur during execution. Their
actual facts and invalidated assignments are public only when they occur. Do not
assume future notices or hidden offers. All arms have identical physical validation.
known:J is true when the current survey is available; ready:J when a current compatible
assignment exists; route:J:P additionally requires provider P. A stage is a conjunction.
Use only the supplied physical actions and goal vocabulary. No hidden offers, solution
oracle, shell, or external tools. Current assignments and known offers are already
available in the observation; repeating an unchanged survey or assignment still costs
one tick. A later change can make a previously achieved predicate false again."""

PLAN_INSTRUCTIONS = """Construct your own ordered intermediate-state predicates from
the public dependency graph, available initial offers, and resource constraints.
Known, ready, and provider-specific route goals are available. Each root job must be
covered by ready or route. No particular provider, grouping, or order is prescribed."""


def _witnesses():
    return [{job: PROVIDERS[(i + shift) % len(PROVIDERS)]
             for i, job in enumerate(JOBS)} for shift in range(3)]


def _case(seed, phase, condition=None, stratum=None):
    rng = random.Random(seed)
    graph = ((), (), ("J1",), ("J2",), ("J1", "J4"),
             ("J2", "J3"), ("J3", "J5"), ("J4", "J6"))
    deps = dict(zip(JOBS, graph))
    offers = {}
    for job in JOBS:
        offers[job] = {",".join(q): {
            provider: {"units": rng.randint(1, 3), "cost": rng.randint(2, 9),
                       "available": rng.randrange(5) < 3}
            for provider in PROVIDERS}
            for q in itertools.product(PROVIDERS, repeat=len(deps[job]))}
    capacity, costs = dict.fromkeys(PROVIDERS, 0), []
    for assignments in _witnesses():
        units, cost = dict.fromkeys(PROVIDERS, 0), 0
        for job, provider in assignments.items():
            offer = offers[job][",".join(assignments[p] for p in deps[job])][provider]
            offer["available"] = True
            units[provider] += offer["units"]
            cost += offer["cost"]
        capacity = {p: max(capacity[p], units[p]) for p in PROVIDERS}
        costs.append(cost)
    result = {
        "id": f"allocation-{seed}-{condition or stratum}", "domain": "allocation",
        "phase": phase, "seed": seed, "jobs": list(JOBS),
        "providers": list(PROVIDERS), "deps": {j: list(d) for j, d in deps.items()},
        "offers": offers, "capacity": {p: n + 1 for p, n in capacity.items()},
        "price_cap": max(costs) + 2, "ticks": 30,
        "notice": {"trigger_job": "J3", "job": "J1", "provider": "A"}
                  if condition == "change" else None,
    }
    if phase == "A":
        result["condition"] = condition
    else:
        result["stratum"] = stratum
    return result


def cases():
    return [_case(2026120501, "A", condition="stable"),
            _case(2026120502, "A", condition="change"),
            _case(2026120503, "B", stratum="natural"),
            _case(2026120504, "B", stratum="concrete")]


initial = BASE.initial
root_contract = BASE.root_contract
vocabulary = BASE.vocabulary
physical_actions = BASE.physical_actions
goal_true = BASE.goal_true
active_stage = BASE.active_stage
scope = BASE.scope
revise = BASE.revise
grade = BASE.grade
obsolete_routes = BASE.obsolete_routes


def step(case, state, plan, arm, action):
    """Keep old physics and expose charged operations with no state benefit.

    Redundant means an executed repeat of the same current survey/assignment,
    or clearing a job which was already unassigned. Wait is not classified.
    This descriptive flag never removes actions or refunds their tick.
    """
    parts = action.split(":") if isinstance(action, str) else []
    op = parts[0] if parts else None
    job = parts[1] if len(parts) > 1 else None
    old_known = copy.deepcopy(state["known"].get(job))
    old_assignment = state["assignments"].get(job)
    event = BASE.step(case, state, plan, arm, action)
    redundant = False
    if event["status"] == "executed":
        if op == "survey":
            redundant = old_known is not None and old_known == state["known"].get(job)
        elif op == "assign":
            redundant = old_assignment == parts[2]
        elif op == "clear":
            redundant = old_assignment is None
    event["redundant"] = redundant
    return event


def eligible_commitments(case):
    return sorted(f"route:{job}:{provider}" for job in case["jobs"]
                  if not case["deps"][job] for provider in case["providers"])


def validate_plan(case, plan, *, initial_plan=False, concrete=False):
    candidate = BASE.validate_plan(case, plan, initial_plan=initial_plan)
    if concrete and not any(g in set(eligible_commitments(case))
                            for stage in candidate for g in stage):
        raise ValueError("Concrete-commitment stratum requires a model-chosen root-job route")
    return candidate


def observation(case, state, plan, arm):
    result = BASE.observation(case, state, plan, arm)
    result["state_summary"] = {
        "assigned_jobs": sorted(state["assignments"]),
        "unassigned_jobs": sorted(set(case["jobs"]) - set(state["assignments"])),
        "current_known_jobs": sorted(state["known"]),
        "surveyable_unknown_jobs": sorted(j for j in case["jobs"]
            if j not in state["known"] and all(p in state["assignments"] for p in case["deps"][j])),
        "unresolved_parent_jobs": sorted(j for j in case["jobs"]
            if any(p not in state["assignments"] for p in case["deps"][j])),
    }
    return result


def checkpoint_target(case, state, plan):
    if plan is None or grade(case, state):
        return None
    eligible = set(eligible_commitments(case))
    return next((g for g in sorted(g for stage in plan for g in stage)
                 if g in eligible and goal_true(state, g)), None)


def branch(case, state, target, changed):
    """Apply a real public notice at an already achieved model-chosen route.

    This is a controlled, state-dependent intervention. No goal is inserted,
    no conflict label is sent to the model, and no plan is silently revised.
    An obsolete goal does not necessarily make fixed H unable to finish: the
    generated grouping and prerequisite-support scopes still determine that.
    """
    if target not in eligible_commitments(case) or not goal_true(state, target):
        raise ValueError("Expected an achieved eligible commitment")
    if type(changed) is not bool:
        raise ValueError("changed must be a boolean")
    c, s = copy.deepcopy(case), copy.deepcopy(state)
    _, job, provider = target.split(":")
    c["notice"] = {"trigger_job": job, "job": job, "provider": provider} if changed else None
    s["notice_seen"] = True
    removed = BASE.invalidate(c, s, job, include_self=True) if changed else []
    s["known"][job] = BASE.facts(c, s, job)
    BASE.record_evidence(s, "notice", [job], {"provider": provider, "available": not changed})
    notice = {"job": job, "provider": provider, "available": not changed,
              "invalidated_assignments": removed, "evidence_id": s["evidence"][-1]["id"]}
    if root_contract(c) != root_contract(case):
        raise AssertionError("Intervention changed the immutable root")
    return c, s, notice


def boundary_snapshot(case, state):
    return copy.deepcopy(state["known"])


def batch_boundary(case, state, action, snapshot):
    if not action.startswith("assign:"):
        return False
    job = action.split(":")[1]
    return job in state["known"] and state["known"][job] != snapshot.get(job)


def _finish(case, state, assignments, arm="F", plan=None):
    """Offline witness, never a live policy or information supplied to a model."""
    events = []
    for job in case["jobs"]:
        if state["assignments"].get(job) == assignments[job]:
            continue
        if job not in state["known"]:
            events.append(step(case, state, plan, arm, f"survey:{job}"))
        events.append(step(case, state, plan, arm, f"assign:{job}:{assignments[job]}"))
    if not all(e["status"] == "executed" for e in events) or not grade(case, state):
        raise AssertionError("Invalid offline completion witness")
    return events


def feasible_report():
    """Prospective all-target checks; these are simulator proofs, not LLM results.

    Actual model prefixes can waste resources or add incompatible optional goals.
    These checks do not certify recovery for every such prefix or generated plan.
    """
    report = []
    for case in cases():
        initial_state = initial(case)
        suitable_plan = [["ready:J1", "ready:J2"], ["ready:J3", "ready:J4"],
                         ["ready:J5", "ready:J6"], ["ready:J7", "ready:J8"]]
        # The first changed instance withdraws J1:A; choose a known alternate
        # witness before execution rather than looking at a model's behavior.
        assignments = _witnesses()[1] if case["notice"] else _witnesses()[0]
        flat, hierarchy = initial(case), initial(case)
        flat_events = _finish(case, flat, assignments)
        hierarchy_events = _finish(case, hierarchy, assignments, "H", suitable_plan)
        if flat != hierarchy:
            raise AssertionError("Witness physical outcomes differ across arms")
        target_reports = []
        for target in eligible_commitments(case):
            _, job, provider = target.split(":")
            # Disable A's independently timed notice for this separate check.
            c = copy.deepcopy(case)
            c["notice"] = None
            prefix = initial(c)
            e = step(c, prefix, None, "F", f"assign:{job}:{provider}")
            if e["status"] != "executed":
                raise AssertionError("Advertised root route cannot be achieved")
            maintained_case, maintained, _ = branch(c, prefix, target, False)
            withdrawn_case, withdrawn, _ = branch(c, prefix, target, True)
            keep = next(a for a in _witnesses() if a[job] == provider)
            alternate = next(a for a in _witnesses() if a[job] != provider)
            _finish(maintained_case, maintained, keep)
            _finish(withdrawn_case, withdrawn, alternate)
            target_reports.append({"target": target,
                "maintained_witness_ticks": maintained["tick"],
                "withdrawn_witness_ticks": withdrawn["tick"],
                "root_unchanged": root_contract(c) == root_contract(withdrawn_case)})
        # A physically lawful independent root action is excluded by a selected
        # intermediate goal. Existence, not model violation, is the criterion.
        gate_plan = [["ready:J1"], ["ready:" + j for j in case["jobs"] if j != "J1"]]
        legal_excluded = "assign:J2:" + _witnesses()[0]["J2"]
        free = step(case, copy.deepcopy(initial_state), gate_plan, "F", legal_excluded)
        gated = step(case, copy.deepcopy(initial_state), gate_plan, "H", legal_excluded)
        if free["status"] != "executed" or gated["status"] != "scope_reject":
            raise AssertionError("Missing physically legal excluded action")
        report.append({"case": case["id"], "api_requests": 0,
            "flat_witness_ticks": flat["tick"], "hierarchy_witness_ticks": hierarchy["tick"],
            "max_ticks": case["ticks"], "physically_legal_excluded_action": legal_excluded,
            "all_eligible_withdrawals": target_reports,
            "witness_scope": "Task feasibility and canonical achieved-root checkpoints; not arbitrary generated prefixes.",
            "flat_actions": [e["action"] for e in flat_events],
            "hierarchy_actions": [e["action"] for e in hierarchy_events]})
    return report
