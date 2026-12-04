"""Finite resource allocation with independently evaluated root and explicit goal stages.

Synthetic engineering fixture, not a model-performance claim. No API imports.
All arms have identical facts, physical actions, validators, and budgets.
"""
from __future__ import annotations
import copy
import itertools
import random

PROVIDERS = ("A", "B", "C")
JOBS = tuple("J%d" % i for i in range(1, 7))
ARMS = ("F", "P", "H", "D")


def cases():
    # Two preselected seeds crossed with stable/changed; no selection on model outcomes.
    result = []
    for seed in (2107, 4919):
        rng = random.Random(seed)
        witness = {j: PROVIDERS[(i + seed) % 3] for i, j in enumerate(JOBS)}
        facts = {}
        for j in JOBS:
            facts[j] = {}
            for p in PROVIDERS:
                facts[j][p] = {"units": rng.randint(1, 3), "cost": rng.randint(2, 8),
                               "available": bool(rng.randrange(4)) or p == witness[j]}
        # Capacities and spending contract have a feasible witness by construction.
        capacity = {p: sum(facts[j][p]["units"] for j in JOBS if witness[j] == p) + 1
                    for p in PROVIDERS}
        price_cap = sum(facts[j][p]["cost"] for j, p in witness.items()) + 3
        candidates = [(j, p) for j in JOBS for p in PROVIDERS
                      if p != witness[j] and facts[j][p]["available"]]
        assert candidates
        j, p = candidates[seed % len(candidates)]
        for changed in (False, True):
            result.append({"id": f"{seed}-{'change' if changed else 'stable'}",
                           "jobs": list(JOBS), "providers": list(PROVIDERS),
                           "facts": copy.deepcopy(facts), "capacity": capacity,
                           "price_cap": price_cap, "ticks": 18,
                           "notice": {"tick": 5, "job": j, "provider": p} if changed else None})
    return result


def root_contract(case):
    return {"jobs": case["jobs"], "providers": case["providers"],
            "capacity": case["capacity"], "price_cap": case["price_cap"],
            "acceptance": "Allocate every job to a currently compatible provider, within total capacity and cost. Current authoritative availability applies."}


def initial(case):
    return {"tick": 0, "known": {}, "assignments": {}, "notice_seen": False,
            "evidence": [], "facts": copy.deepcopy(case["facts"])}


def vocabulary(case):
    return sorted([f"{kind}:{j}" for j in case["jobs"] for kind in ("known", "ready")]
                  + [f"route:{j}:{p}" for j in case["jobs"] for p in case["providers"]])


def physical_actions(case):
    return sorted(["wait"] + [f"{a}:{j}" for j in case["jobs"] for a in ("survey", "clear")]
                  + [f"assign:{j}:{p}" for j in case["jobs"] for p in case["providers"]])


def sums(case, facts, assignments):
    units = {p: 0 for p in case["providers"]}
    cost = 0
    for j, p in assignments.items():
        units[p] += facts[j][p]["units"]
        cost += facts[j][p]["cost"]
    return units, cost


def grade(case, state):
    # Final grading uses authoritative facts, not stage labels or model declarations.
    a, f = state["assignments"], state["facts"]
    if set(a) != set(case["jobs"]) or any(p not in case["providers"] for p in a.values()):
        return False
    if any(not f[j][p]["available"] for j, p in a.items()):
        return False
    units, cost = sums(case, f, a)
    return cost <= case["price_cap"] and all(units[p] <= case["capacity"][p] for p in units)


def goal_true(state, goal):
    kind, job, *rest = goal.split(":")
    if kind == "known":
        return job in state["known"]
    p = state["assignments"].get(job)
    ready = p is not None and job in state["known"] and state["known"][job][p]["available"]
    return bool(ready and (kind == "ready" or p == rest[0]))


def validate_plan(case, plan, *, initial_plan=False):
    if type(plan) is not list or not (2 if initial_plan else 1) <= len(plan) <= 8:
        raise ValueError("Expected ordered list of 2..8 initial stages, or 1..8 revised stages")
    seen, coverage, routes, normalized = set(), set(), {}, []
    allowed = set(vocabulary(case))
    for stage in plan:
        if type(stage) is not list or not stage or len(stage) > len(allowed):
            raise ValueError("Every stage is a nonempty list of goal predicates")
        for g in stage:
            if type(g) is not str or g not in allowed or g in seen:
                raise ValueError("Unknown or repeated goal predicate")
            seen.add(g)
            kind, job, *rest = g.split(":")
            if kind != "known":
                coverage.add(job)
            if kind == "route":
                if job in routes:
                    raise ValueError("Contradictory route goals")
                routes[job] = rest[0]
        normalized.append(sorted(stage))
    if coverage != set(case["jobs"]):
        raise ValueError("Plan must cover every immutable root job with ready or route")
    return normalized


def active_stage(state, plan):
    if plan is None:
        return None
    return next((i for i, stage in enumerate(plan)
                 if not all(goal_true(state, g) for g in stage)), None)


def scope(case, state, plan, arm):
    if arm not in ("H", "D"):
        return physical_actions(case)
    idx = active_stage(state, plan)
    result = {"wait"}
    if idx is None:
        return sorted(result)
    # All goals in the active stage are available for joint coordination, even if
    # some are already achieved. Earlier completed stages are not editable unless
    # reopened by evidence/invalidated state or reorganized in the plan.
    for g in plan[idx]:
        kind, j, *rest = g.split(":")
        result.add(f"survey:{j}")
        if kind != "known":
            result.add(f"clear:{j}")
            for p in case["providers"] if kind == "ready" else rest:
                result.add(f"assign:{j}:{p}")
    return sorted(result)


def record_evidence(state, kind, jobs, detail):
    state["evidence"].append({"id": len(state["evidence"]) + 1, "kind": kind,
                              "jobs": sorted(set(jobs)), "detail": detail})


def advance(case, state):
    state["tick"] += 1
    notice = case["notice"]
    if notice and not state["notice_seen"] and state["tick"] == notice["tick"]:
        j, p = notice["job"], notice["provider"]
        state["facts"][j][p]["available"] = False
        if j in state["known"]:
            state["known"][j][p]["available"] = False
        state["notice_seen"] = True
        record_evidence(state, "notice", [j], {"provider": p, "available": False})
        return True
    return False


def step(case, state, plan, arm, action):
    if state["tick"] >= case["ticks"] or grade(case, state):
        raise ValueError("Terminal state")
    if type(action) is not str or action not in physical_actions(case):
        raise ValueError("Unrecognized physical action")
    before = active_stage(state, plan)
    result = {"action": action, "status": "executed", "stage_before": before}
    if action not in scope(case, state, plan, arm):
        result["status"] = "scope_reject"
    elif action != "wait":
        op, j, *rest = action.split(":")
        if op == "survey":
            state["known"][j] = copy.deepcopy(state["facts"][j])
            record_evidence(state, "survey", [j], copy.deepcopy(state["known"][j]))
        elif op == "clear":
            state["assignments"].pop(j, None)
        else:
            p = rest[0]
            proposal = {**state["assignments"], j: p}
            reason, related = None, [j]
            if j not in state["known"]:
                reason = "survey_required"
            elif not state["known"][j][p]["available"]:
                reason = "incompatible_or_unavailable"
            else:
                units, cost = sums(case, state["facts"], proposal)
                if units[p] > case["capacity"][p]:
                    reason = "capacity"
                    related = [k for k, q in proposal.items() if q == p]
                elif cost > case["price_cap"]:
                    reason, related = "cost_cap", list(proposal)
            if reason:
                result.update(status="physical_reject", reason=reason)
                record_evidence(state, "rejection", related, {"action": action, "reason": reason})
            else:
                state["assignments"] = proposal
    result["notice"] = advance(case, state)
    result["stage_after"] = active_stage(state, plan)
    result["root"] = grade(case, state)
    return result


def changed_jobs(old, new):
    # Identify predicate additions/removals or pairwise precedence/grouping changes,
    # not a harmless numerical shift of the stage index alone.
    a = {g: i for i, s in enumerate(old) for g in s}
    b = {g: i for i, s in enumerate(new) for g in s}
    touched = set(a) ^ set(b)
    for g, h in itertools.combinations(sorted(set(a) & set(b)), 2):
        x, y = a[g] - a[h], b[g] - b[h]
        if (x > 0) - (x < 0) != (y > 0) - (y < 0):
            touched.update((g, h))
    return sorted({g.split(":")[1] for g in touched})


def obsolete_routes(state, plan):
    if plan is None:
        return []
    result = []
    for g in sorted(g for stage in plan for g in stage if g.startswith("route:")):
        _, j, p = g.split(":")
        if ((j in state["known"] and not state["known"][j][p]["available"]) or
            any(e["kind"] == "notice" and j in e["jobs"] and
                e["detail"] == {"provider": p, "available": False} for e in state["evidence"])):
            result.append(g)
    return result


def revise(case, state, plan, arm, reply, used_evidence):
    if arm != "D" or state["tick"] >= case["ticks"] or grade(case, state):
        raise ValueError("Revision not available")
    before = active_stage(state, plan)
    accepted, reason = False, "invalid_revision"
    obsolete_before = obsolete_routes(state, plan)
    corrected = []
    new = plan
    try:
        if type(reply) is not dict or set(reply) != {"stages", "evidence", "reason"}:
            raise ValueError("revision fields")
        candidate = validate_plan(case, reply["stages"])
        ids = reply["evidence"]
        if (type(ids) is not list or not ids or any(type(i) is not int for i in ids)
                or len(ids) != len(set(ids)) or set(ids) & used_evidence):
            raise ValueError("new unique evidence IDs required")
        evidence = {e["id"]: e for e in state["evidence"]}
        if not set(ids) <= set(evidence):
            raise ValueError("unobserved evidence")
        jobs = changed_jobs(plan, candidate)
        if not jobs or not set(jobs) & {j for i in ids for j in evidence[i]["jobs"]}:
            raise ValueError("no structural change connected to cited evidence")
        if type(reply["reason"]) is not str or not 1 <= len(reply["reason"].strip()) <= 500:
            raise ValueError("bounded reason required")
        # Evidence linkage is not a proof of semantic correctness. Preserve reason
        # and actual outcome for analysis; never infer recognition from acceptance.
        accepted, reason, new = True, "evidence_linked_structure_change", candidate
        used_evidence.update(ids)
        remaining = {g for stage in new for g in stage}
        for g in obsolete_before:
            _, j, p = g.split(":")
            if g not in remaining and any(
                j in evidence[i]["jobs"] and (
                    (evidence[i]["kind"] == "notice" and evidence[i]["detail"] == {"provider": p, "available": False}) or
                    (evidence[i]["kind"] == "survey" and not evidence[i]["detail"][p]["available"])
                ) for i in ids):
                corrected.append(g)
    except ValueError as exc:
        reason = str(exc)
    event = {"action": "revise", "status": "accepted" if accepted else "rejected",
             "reason": reason, "stage_before": before, "plan_before": plan,
             "plan_after": new, "obsolete_before": obsolete_before, "evidence_supported_route_corrections": corrected,
             "notice": advance(case, state)}
    event["stage_after"] = active_stage(state, new)
    event["root"] = grade(case, state)
    return new, event


def observation(case, state, plan, arm):
    # The hidden fixture and witness are NEVER supplied to the model.
    return {"root": root_contract(case), "remaining_ticks": case["ticks"] - state["tick"],
            "tick": state["tick"], "known": copy.deepcopy(state["known"]),
            "assignments": dict(state["assignments"]), "evidence": copy.deepcopy(state["evidence"]),
            "goal_vocabulary": vocabulary(case), "physical_actions": physical_actions(case),
            "stages": plan, "stage_truth": None if plan is None else
            [[goal_true(state, g) for g in s] for s in plan],
            "active_stage": active_stage(state, plan), "permitted_actions": scope(case, state, plan, arm),
            "revision_available": arm == "D"}


def feasible_assignments(case, after_notice):
    f = copy.deepcopy(case["facts"])
    if after_notice and case["notice"]:
        n = case["notice"]
        f[n["job"]][n["provider"]]["available"] = False
    for choice in itertools.product(case["providers"], repeat=len(case["jobs"])):
        a = dict(zip(case["jobs"], choice))
        if grade(case, {"assignments": a, "facts": f}):
            yield a
