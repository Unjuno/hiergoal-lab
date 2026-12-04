"""State-dependent project allocation, common physics and explicit goal progression.

Two preselected synthetic instances. The main pair uses seed 3209; the separate
mechanism pair uses seed 7823. No model-dependent task selection or injected
model errors. Hidden conditional offers are revealed only by physical surveys.
"""
from __future__ import annotations
import copy
import itertools
import random

PROVIDERS = ("A", "B", "C")
JOBS = tuple(f"J{i}" for i in range(1, 9))
ARMS = ("F", "P", "H", "D")


def cases():
    result = []
    for seed, phase, graph in (
        (3209, "main", ((), (), ("J1",), ("J1",), ("J2",), ("J2",), ("J3","J5"), ("J4","J6"))),
        (7823, "mechanism", ((), (), ("J1",), ("J2",), ("J1","J4"), ("J2","J3"), ("J5",), ("J6","J7"))),
    ):
        rng = random.Random(seed)
        deps = dict(zip(JOBS, graph))
        offers = {}
        for j in JOBS:
            offers[j] = {",".join(q): {
                p: {"units": rng.randint(1, 3), "cost": rng.randint(2, 9),
                    "available": rng.randrange(5) < 3} for p in PROVIDERS}
                for q in itertools.product(PROVIDERS, repeat=len(deps[j]))}
        # Guarantee existence, not ease: preselected distinct feasible witnesses.
        before = {j: PROVIDERS[i % 3] for i, j in enumerate(JOBS)}
        after = {j: PROVIDERS[(i+1) % 3] for i, j in enumerate(JOBS)}
        cap = {p: 0 for p in PROVIDERS}
        costs = []
        for witness in (before, after):
            units, cost = {p: 0 for p in PROVIDERS}, 0
            for j, p in witness.items():
                offer = offers[j][",".join(witness[k] for k in deps[j])][p]
                offer["available"] = True
                units[p] += offer["units"]
                cost += offer["cost"]
            cap = {p: max(cap[p], units[p]) for p in PROVIDERS}
            costs.append(cost)
        for changed in (False, True):
            result.append({"id": f"{seed}-{'change' if changed else 'stable'}",
                "phase": phase, "jobs": list(JOBS), "providers": list(PROVIDERS),
                "deps": {j:list(d) for j,d in deps.items()}, "offers":copy.deepcopy(offers),
                "capacity": {p: n+1 for p,n in cap.items()}, "price_cap":max(costs)+2,
                "ticks": 26,
                "notice": {"trigger_job":"J3", "job":"J1", "provider":"A"} if changed else None})
    return result


def root_contract(case):
    return {"jobs":case["jobs"], "providers":case["providers"], "dependencies":case["deps"],
            "capacity":case["capacity"], "price_cap":case["price_cap"],
            "acceptance":"Allocate all jobs to currently compatible providers with conditional parent choices, within shared capacity and total cost."}


def ancestors(case, job):
    result = set(case["deps"][job])
    for p in case["deps"][job]:
        result.update(ancestors(case,p))
    return result


def descendants(case, job):
    return {j for j in case["jobs"] if job in ancestors(case,j)}


def facts(case, state, j, assignments=None):
    a = state["assignments"] if assignments is None else assignments
    if any(p not in a for p in case["deps"][j]):
        return None
    key = ",".join(a[p] for p in case["deps"][j])
    result = copy.deepcopy(case["offers"][j][key])
    n = case["notice"]
    if state["notice_seen"] and n and j == n["job"]:
        result[n["provider"]]["available"] = False
    return result


def initial(case):
    s = {"tick":0,"known":{},"assignments":{},"notice_seen":False,"evidence":[]}
    for j in case["jobs"]:
        if not case["deps"][j]:
            s["known"][j] = facts(case,s,j)
            record_evidence(s,"initial_offer",[j],copy.deepcopy(s["known"][j]))
    return s


def vocabulary(case):
    return sorted([f"{kind}:{j}" for j in case["jobs"] for kind in ("known","ready")]
        + [f"route:{j}:{p}" for j in case["jobs"] for p in case["providers"]])


def physical_actions(case):
    return sorted(["wait"] + [f"{a}:{j}" for j in case["jobs"] for a in ("survey","clear")]
        + [f"assign:{j}:{p}" for j in case["jobs"] for p in case["providers"]])


def sums(case, state, assignments):
    units = {p:0 for p in case["providers"]}
    cost = 0
    for j,p in assignments.items():
        f = facts(case,state,j,assignments)
        if f is None or not f[p]["available"]:
            return None,None
        units[p] += f[p]["units"]
        cost += f[p]["cost"]
    return units,cost


def grade(case,state):
    a = state["assignments"]
    if set(a) != set(case["jobs"]) or any(p not in case["providers"] for p in a.values()):
        return False
    units,cost = sums(case,state,a)
    return units is not None and cost <= case["price_cap"] and all(units[p] <= case["capacity"][p] for p in units)


def goal_true(state,goal):
    kind,j,*rest = goal.split(":")
    if kind == "known":
        return j in state["known"]
    p = state["assignments"].get(j)
    ready = p is not None and j in state["known"] and state["known"][j][p]["available"]
    return bool(ready and (kind == "ready" or p == rest[0]))


def scope(case,state,plan,arm):
    if arm not in ("H","D"):
        return physical_actions(case)
    idx = active_stage(state,plan)
    result = {"wait"}
    if idx is None:
        return sorted(result)
    # Prerequisite support is included. A goal to learn a child offer is not
    # artificially blocked just because necessary parent assignments are goals
    # in a different stage. Completed predicates are recomputed, not latched.
    for g in plan[idx]:
        kind,j,*rest = g.split(":")
        for k in ancestors(case,j):
            result.update((f"survey:{k}",f"clear:{k}"))
            result.update(f"assign:{k}:{p}" for p in case["providers"])
        result.add(f"survey:{j}")
        if kind != "known":
            result.add(f"clear:{j}")
            result.update(f"assign:{j}:{p}" for p in (case["providers"] if kind == "ready" else rest))
    return sorted(result)


def record_evidence(state,kind,jobs,detail):
    state["evidence"].append({"id":len(state["evidence"])+1,"kind":kind,
                              "jobs":sorted(set(jobs)),"detail":detail})


def invalidate(case,state,job,include_self=False):
    lost = descendants(case,job) | ({job} if include_self else set())
    removed = sorted(lost.intersection(state["assignments"]))
    for j in lost:
        state["assignments"].pop(j,None)
        state["known"].pop(j,None)
    return removed


def advance(case,state):
    state["tick"] += 1
    n = case["notice"]
    if n and not state["notice_seen"] and n["trigger_job"] in state["assignments"]:
        state["notice_seen"] = True
        j,p = n["job"],n["provider"]
        removed = []
        if state["assignments"].get(j) == p:
            removed = invalidate(case,state,j,True)
        if not case["deps"][j]:
            state["known"][j] = facts(case,state,j)
        # A notice is public regardless of whether the current route is affected.
        record_evidence(state,"notice",[j],{"provider":p,"available":False})
        return {"job":j,"provider":p,"invalidated_assignments":removed}
    return None


def step(case,state,plan,arm,action):
    if state["tick"] >= case["ticks"] or grade(case,state):
        raise ValueError("Terminal state")
    if type(action) is not str or action not in physical_actions(case):
        raise ValueError("Unrecognized physical action")
    before = active_stage(state,plan)
    event = {"action":action,"status":"executed","stage_before":before,"invalidated_assignments":[]}
    if action not in scope(case,state,plan,arm):
        event["status"] = "scope_reject"
    elif action != "wait":
        op,j,*rest = action.split(":")
        reason = None
        related = [j]
        if op == "survey":
            offer = facts(case,state,j)
            if offer is None:
                reason,related = "parent_assignments_required",[j]+case["deps"][j]
            else:
                state["known"][j] = offer
                record_evidence(state,"survey",[j],copy.deepcopy(offer))
        elif op == "clear":
            if j in state["assignments"]:
                state["assignments"].pop(j)
                event["invalidated_assignments"] = invalidate(case,state,j)
        else:
            p = rest[0]
            offer = facts(case,state,j)
            if offer is None:
                reason,related = "parent_assignments_required",[j]+case["deps"][j]
            elif j not in state["known"] or state["known"][j] != offer:
                reason = "current_survey_required"
            elif not offer[p]["available"]:
                reason = "incompatible_or_unavailable"
            else:
                changed = state["assignments"].get(j) != p
                proposal = {k:q for k,q in state["assignments"].items()
                            if not changed or k not in descendants(case,j)}
                proposal[j] = p
                units,cost = sums(case,state,proposal)
                if units is None:
                    raise ValueError("Invalid common physical state")
                if any(units[k] > case["capacity"][k] for k in units):
                    reason,related = "capacity",list(proposal)
                elif cost > case["price_cap"]:
                    reason,related = "cost_cap",list(proposal)
                else:
                    if changed:
                        event["invalidated_assignments"] = invalidate(case,state,j)
                    state["assignments"] = proposal
        if reason:
            event.update(status="physical_reject",reason=reason)
            record_evidence(state,"rejection",related,{"action":action,"reason":reason})
    event["notice"] = advance(case,state)
    event["stage_after"] = active_stage(state,plan)
    event["root"] = grade(case,state)
    return event


def observation(case,state,plan,arm):
    # Initial public root offers, current revealed conditional offers, and
    # the dependency graph are the entire task information; no solution table.
    units,cost = sums(case,state,state["assignments"])
    return {"root":root_contract(case),"remaining_ticks":case["ticks"]-state["tick"],
        "tick":state["tick"],"known":copy.deepcopy(state["known"]),
        "assignments":dict(state["assignments"]),"used_capacity":units,"used_cost":cost,
        "evidence":copy.deepcopy(state["evidence"]),"goal_vocabulary":vocabulary(case),
        "physical_actions":physical_actions(case),"stages":plan,
        "stage_truth":None if plan is None else [[goal_true(state,g) for g in s] for s in plan],
        "active_stage":active_stage(state,plan),"permitted_actions":scope(case,state,plan,arm),
        "revision_available":arm == "D"}


def feasible_assignments(case,after_notice):
    for choice in itertools.product(case["providers"],repeat=len(case["jobs"])):
        a = dict(zip(case["jobs"],choice))
        if grade(case,{"assignments":a,"notice_seen":bool(after_notice and case["notice"])}):
            yield a


def mechanism_checkpoint(case):
    if case["phase"] != "mechanism":
        raise ValueError("Wrong case type")
    # An externally supplied, explicitly diagnostic plan. The route is feasible
    # before the notice; it is not a model-generated failure. Same prefix in
    # benign/adverse cases; one committed route is contradicted in the latter.
    plan = [["route:J1:A"],["ready:"+j for j in case["jobs"] if j!="J1"]]
    state = initial(case)
    for action in ("assign:J1:A","survey:J3","assign:J3:C"):
        event = step(case,state,None,"F",action)
        if event["status"] != "executed":
            raise ValueError("Invalid diagnostic prefix")
    return state,validate_plan(case,plan,initial_plan=True)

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
                    (evidence[i]["kind"] in ("survey", "initial_offer")
                     and state["known"].get(j) == evidence[i]["detail"]
                     and not evidence[i]["detail"][p]["available"])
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


