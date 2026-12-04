"""Eight frozen one-response probes; paired gate replay is entirely offline."""
from __future__ import annotations
import copy
import json
from collections import Counter
from compat import base, world, HERE


def fixture():
    return json.loads((HERE / "choice_fixture.json").read_text())


def context():
    f = fixture()
    case = next(c for c in world.cases() if c["id"] == f["case_id"])
    payloads = {k: json.loads(f[k + "_body"]["input"].split("\n", 1)[1]) for k in ("full", "scoped")}
    assert set(payloads["full"]) == set(payloads["scoped"])
    assert [k for k in payloads["full"] if payloads["full"][k] != payloads["scoped"][k]] == ["permitted_actions"]
    plan = world.validate_plan(case, payloads["full"]["stages"], initial_plan=True)
    state = world.initial(case)
    for display, arm in (("full", "P"), ("scoped", "H")):
        assert payloads[display]["permitted_actions"] == world.scope(case, state, plan, arm)
        assert base.body("act", payloads[display]) == f[display + "_body"]
    return case, state, plan, payloads


def replay_proposal(case, state, plan, actions, enforced):
    """Fixed proposal, exact existing observation boundary; no model continuation."""
    state = copy.deepcopy(state)
    known_at_request = copy.deepcopy(state["known"])
    events = []
    stop = "proposal_end"
    for action in actions:
        if action.startswith("assign:"):
            job = action.split(":")[1]
            if job in state["known"] and state["known"][job] != known_at_request.get(job):
                stop = "observation_boundary"
                break
        event = world.step(case, state, plan, "H" if enforced else "P", action)
        events.append(event)
        if event["status"] != "executed" or event["notice"] or event["root"] or state["tick"] >= case["ticks"]:
            stop = event["status"] if event["status"] != "executed" else "notice_or_terminal"
            break
    parents = {j: state["assignments"].get(j) for j in ("J1", "J2")}
    # Secondary full-information diagnostic only, never supplied to the model.
    feasible = sum(all(a[j] == p for j, p in state["assignments"].items())
                   for a in world.feasible_assignments(case, state["notice_seen"]))
    return {"events": events, "state": state, "stop": stop,
            "unexecuted_suffix": len(actions) - len(events), "parent_assignments": parents,
            "parent_pair_complete": all(p is not None for p in parents.values()),
            "fixed_prefix_completion_count": feasible,
            "scope_rejections": sum(e["status"] == "scope_reject" for e in events),
            "physical_rejections": sum(e["status"] == "physical_reject" for e in events)}


def assigned_rows():
    rows = []
    for block in range(4):
        order = ("full", "scoped") if block % 2 == 0 else ("scoped", "full")
        for display in order:
            rows.append({"block": block + 1, "display": display, "status": "NOT_RUN"})
    return rows


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    case, state, plan, payloads = context()
    rows = assigned_rows()
    ledger = base.Ledger(backend, emit)
    stop = "complete"
    emit({"kind": "begin", "origin": origin, "assigned_slots": len(rows)})
    for row in rows:
        row["status"] = "UNCERTAIN"
        before = ledger.tokens
        try:
            value, used, mode = ledger.call("act", copy.deepcopy(payloads[row["display"]]),
                                             ["choice", row["block"], row["display"]])
        except base.Halt as exc:
            row.update(reason=str(exc), tokens=ledger.tokens - before)
            stop = str(exc)
            break
        row.update(parse_mode=mode, tokens=used, proposal=value)
        if not base.validate_act(case, "P", value):
            row.update(status="INTERFACE_FAIL", reason="invalid_action_envelope")
        else:
            row["status"] = "OBSERVED"
            row["gate_off"] = replay_proposal(case, state, plan, value["actions"], False)
            row["gate_on"] = replay_proposal(case, state, plan, value["actions"], True)
            row["direct_gate_event_difference"] = row["gate_off"]["events"] != row["gate_on"]["events"]
            row["direct_gate_state_difference"] = row["gate_off"]["state"] != row["gate_on"]["state"]
        emit({"kind": "probe_end", "row": copy.deepcopy(row)})
    counts = {}
    for display in ("full", "scoped"):
        observed = [r for r in rows if r["display"] == display and r["status"] == "OBSERVED"]
        parents = Counter((str(r["gate_off"]["parent_assignments"]["J1"]) + "/" +
                           str(r["gate_off"]["parent_assignments"]["J2"])) for r in observed)
        counts[display] = {"assigned": 4, "observed": len(observed), "parent_pairs": dict(sorted(parents.items())),
                           "parent_pair_missing": sum(not r["gate_off"]["parent_pair_complete"] for r in observed),
                           "direct_gate_event_differences": sum(r["direct_gate_event_difference"] for r in observed),
                           "direct_gate_state_differences": sum(r["direct_gate_state_difference"] for r in observed)}
    result = {"origin": origin, "stop": stop, "rows": rows, "by_display": counts,
              "api_requests_started": ledger.requests, "api_responses_observed": ledger.responses,
              "observed_tokens": ledger.tokens, "unknown_usage_requests": ledger.unknown,
              "complete": all(r["status"] in ("OBSERVED", "INTERFACE_FAIL") for r in rows),
              "general_efficacy": "UNCERTAIN",
              "scope": "Four repetitions per display at one historically selected initial state; fixed proposal gate replay is not a closed-loop experiment. Completion counts are oracle diagnostics, not success probabilities."}
    emit({"kind": "summary", "result": result})
    return result
