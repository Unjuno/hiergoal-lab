"""Prospective two-domain achieved-goal and self-generated adaptation pilot.

Only `run --approve-paid-api --expected-manifest HASH` constructs paid transport.
All scripted witnesses and semantic replay are explicitly non-model evidence.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform

from compat import base, HERE, ROOT
import allocation
import artifact

DOMAINS = {"allocation": allocation, "artifact": artifact}
PROTOCOL = json.loads((HERE / "protocol.json").read_text())
LIMITS = {k: PROTOCOL["api"][k] for k in (
    "endpoint", "model", "reasoning", "max_output_tokens",
    "max_request_bytes", "request_timeout_seconds")}
MAX_REQUESTS = PROTOCOL["api"]["physical_requests_max"]
MAX_CALLS = PROTOCOL["trajectory"]["logical_calls_max"]
TOKEN_STOP = PROTOCOL["trajectory"]["observed_token_stop"]
MAX_BATCH = PROTOCOL["trajectory"]["actions_per_response_max"]
canonical, digest, write_json = base.canonical, base.digest, base.write_json

COMMON = """Return exactly one JSON object, with no prose outside it. The immutable root contract and independent
acceptance test determine completion. A plan is an ordered sequence of achieved intermediate state predicates,
not a replacement for the root. Predicates are recomputed after every action; achieved stages can reopen.
Use only the listed physical actions and goal predicates. Every executed, rejected, or wait action costs one tick.
No hidden oracle, shell, network, or external tool is available. Do not guess information that has not been observed.
Read the current facts, recorded operation results, and remaining resources. Repeating an unchanged operation is
charged normally. No free retries are provided. Authoritative environment updates can occur; rely on public evidence.
The same physical validator and information boundaries apply to every controller condition."""
PLAN = """Return exactly {\"stages\": [[\"predicate\", ...], ...]}. Choose 2 to 8 nonempty stages using the supplied
goal_vocabulary. Include a ready or route predicate for every required root component. Optional known predicates
can organize information gathering. Choose your own grouping and commitments based only on the public task.
Concrete route predicates are optional unless the following representation requirement says otherwise.
The root contract cannot be edited. No specific grouping, provider, or implementation strategy is prescribed."""
CONCRETE = """Representation requirement for this planning condition: include at least one predicate from
eligible_concrete_commitments in your plan. You choose which concrete commitment and its stage. This requirement
does not prescribe a particular value. All other coverage requirements remain. Later valid structural revision may
replace a concrete predicate with a generic one. Return only the stages object."""
ACT = """Return {\"actions\": [one to twelve physical action strings], \"notes\": \"optional text up to 500 characters\"}.
Only if revision_available is true, you may instead return {\"revision\": {\"stages\": [[...], ...],
\"evidence\": [observed unused integer evidence IDs], \"reason\": \"up to 500 characters\"}, \"notes\": \"optional\"}.
A revision must actually change predicates, order or grouping, preserve root coverage, and link to public evidence.
It costs one operation tick and one ordinary model response. You are free to keep a suitable structure unchanged.
In an enforced condition the first unsatisfied stage determines permitted actions, including prerequisite support.
The scope is recomputed after each action. A displayed list is the current scope, not a ban on later-stage actions
after the preceding stage is achieved within the same batch. In an advisory condition, stages are advice only;
in a root-only condition you may plan and change your internal strategy freely.
A batch stops at rejection, authoritative notice, terminal state, operation budget, or an information boundary.
An action using information first revealed in that same batch must wait for the next response. Discarded suffixes
are recorded, not executed. The next request contains current state and the actual events."""


def all_cases():
    return allocation.cases() + artifact.cases()


def schedule():
    cases = all_cases()
    bs = sorted((c for c in cases if c["phase"] == "B"),
                key=lambda c: (PROTOCOL["B"]["strata"].index(c["stratum"]), c["domain"]))
    aa = sorted((c for c in cases if c["phase"] == "A"), key=lambda c: (c["domain"], c["condition"] == "change"))
    return bs, aa


def manifest():
    paths = [p for p in HERE.iterdir() if p.suffix in (".py", ".json", ".md")]
    paths += [ROOT / p for p in base.manifest()["source_sha256"]]
    paths.append(ROOT / ".github/workflows/goal-progression-v03.yml")
    return {"protocol": PROTOCOL, "cases": all_cases(), "limits": LIMITS,
            "instructions": {"common": COMMON, "plan": PLAN, "concrete": CONCRETE, "act": ACT,
                             "domains": {n: m.COMMON_INSTRUCTIONS for n, m in DOMAINS.items()}},
            "max_requests": MAX_REQUESTS,
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(set(paths))}}


def body(role, payload, domain, concrete=False):
    instructions = COMMON + "\n" + DOMAINS[domain].COMMON_INSTRUCTIONS + "\n"
    instructions += PLAN if role == "plan" else ACT
    if role == "plan":
        instructions += "\n" + getattr(DOMAINS[domain], "PLAN_INSTRUCTIONS", "")
        if concrete:
            instructions += "\n" + CONCRETE
    return {"model": LIMITS["model"], "store": False, "reasoning": {"effort": "low"},
            "max_output_tokens": LIMITS["max_output_tokens"], "instructions": instructions,
            "input": "Task JSON:\n" + canonical(payload), "text": {"format": {"type": "json_object"}}}


class Halt(Exception):
    pass


class Ledger:
    def __init__(self, backend, emit):
        self.backend, self.emit = backend, emit
        self.requests = self.responses = self.input_tokens = self.output_tokens = self.unknown = 0
        self.ids = set()

    @property
    def tokens(self):
        return self.input_tokens + self.output_tokens

    def call(self, row, role, payload, *, concrete=False):
        if self.requests >= MAX_REQUESTS:
            raise Halt("request_safety_limit")
        request = body(role, payload, row["domain"], concrete)
        if len(canonical(request).encode()) > LIMITS["max_request_bytes"]:
            raise Halt("request_byte_limit")
        self.requests += 1
        row["calls"] += 1
        self.emit({"kind": "request", "number": self.requests, "label": row["label"],
                   "role": role, "body": request})
        try:
            rec = self.backend(request)
        except base.APIError as exc:
            known = exc.evidence.get("usage_known", False)
            self.unknown += int(not known)
            row["unknown_usage_requests"] += int(not known)
            i, o = exc.evidence.get("input_tokens", 0), exc.evidence.get("output_tokens", 0)
            self.input_tokens += i
            self.output_tokens += o
            row["tokens"] += i + o
            self.emit({"kind": "error", "number": self.requests, "label": row["label"], "evidence": exc.evidence})
            raise Halt("api_error") from None
        self.responses += 1
        self.input_tokens += rec["input_tokens"]
        self.output_tokens += rec["output_tokens"]
        row["tokens"] += rec["input_tokens"] + rec["output_tokens"]
        self.emit({"kind": "response", "number": self.requests, "label": row["label"], "record": rec})
        if rec["response_id"] in self.ids:
            raise Halt("duplicate_response_id")
        self.ids.add(rec["response_id"])
        if rec["status"] != "completed":
            raise Halt("incomplete_api_response")
        value, mode = base.parse_reply(rec["text"])
        row["format_errors"] += int(mode == "invalid")
        row["duplicate_recoveries"] += int(mode == "identical_duplicate")
        self.emit({"kind": "parse", "number": self.requests, "label": row["label"], "mode": mode})
        return value, mode


def make_row(case, arm, *, condition=None):
    condition = condition or case.get("condition", "prefix")
    return {"label": f"{case['id']}/{condition}/{arm}", "case": case["id"],
            "domain": case["domain"], "phase": case["phase"], "stratum": case.get("stratum"),
            "condition": condition, "arm": arm, "status": "NOT_RUN", "reason": "not_started",
            "calls": 0, "tokens": 0, "ticks": 0, "unknown_usage_requests": 0,
            "format_errors": 0, "duplicate_recoveries": 0, "revision_attempts": 0, "revisions": 0,
            "scope_rejections": 0, "physical_rejections": 0, "stage_transitions": 0,
            "stage_reopenings": 0, "invalidated_assignments": 0, "observation_boundaries": 0,
            "redundant_actions": 0, "obsolete_routes_observed": [],
            "evidence_supported_route_corrections": [], "revision_records": [],
            "root_after_call": {}, "root_contract_sha256": digest(DOMAINS[case["domain"]].root_contract(case))}


def observation(module, case, state, plan, arm, row, context, call_limit):
    value = module.observation(case, state, plan, arm)
    value.update(remaining_calls=max(0, call_limit - row["calls"]),
                 total_logical_call_limit=MAX_CALLS,
                 observed_logical_tokens=row["tokens"], logical_token_stop=TOKEN_STOP,
                 notes=context["notes"], last_events=context["last"],
                 used_revision_evidence=sorted(context["used_evidence"]))
    return value


def initial_context():
    return {"notes": "", "last": [], "used_evidence": set()}


def validate_act(module, case, arm, value):
    if type(value) is not dict or set(value) - {"actions", "revision", "notes"}:
        return False
    if type(value.get("notes", "")) is not str or len(value.get("notes", "")) > 500:
        return False
    if ("actions" in value) == ("revision" in value):
        return False
    if "revision" in value:
        return arm == "D" and type(value["revision"]) is dict
    actions = value["actions"]
    return (type(actions) is list and 1 <= len(actions) <= MAX_BATCH and
            all(type(a) is str and a in module.physical_actions(case) for a in actions))


def counters(module, row, state, plan, events):
    for event in events:
        a, b = event.get("stage_before"), event.get("stage_after")
        row["stage_transitions"] += int(a is not None and a != b)
        row["stage_reopenings"] += int(event["action"] != "revise" and b is not None and
                                      (a is None or b < a) and plan is not None)
        row["scope_rejections"] += int(event["status"] == "scope_reject")
        row["physical_rejections"] += int(event["status"] == "physical_reject")
        row["invalidated_assignments"] += len(event.get("invalidated_assignments", []))
        notice = event.get("notice")
        if isinstance(notice, dict):
            row["invalidated_assignments"] += len(notice.get("invalidated_assignments", []))
        row["redundant_actions"] += int(event.get("redundant", False))
    row["ticks"] = state["tick"]
    row["obsolete_routes_observed"] = sorted(set(row["obsolete_routes_observed"]) |
                                             set(module.obsolete_routes(state, plan)))


def end_row(module, case, state, plan, row, emit):
    row["ticks"] = state["tick"]
    row["root"] = module.grade(case, state)
    assert digest(module.root_contract(case)) == row["root_contract_sha256"]
    if row["root"]:
        row.update(status="PASS", reason="root")
    elif row["status"] not in ("UNCERTAIN", "NOT_RUN"):
        row["status"] = "FAIL"
    if row["status"] in ("PASS", "FAIL"):
        for milestone in PROTOCOL["trajectory"]["root_status_at_calls"]:
            # Later checkpoints reflect the same trajectory that ended early.
            if milestone >= row["calls"]:
                row["root_after_call"].setdefault(str(milestone), row["root"])
    row["final_plan"] = copy.deepcopy(plan)
    artifacts = module.artifacts(case, state) if hasattr(module, "artifacts") else {}
    emit({"kind": "case_end", "row": copy.deepcopy(row), "state": copy.deepcopy(state),
          "artifacts": artifacts})


def execute(module, case, arm, state, plan, row, ledger, emit, *, context=None,
            call_limit=MAX_CALLS, checkpoint=False):
    context = initial_context() if context is None else context
    row.update(status="RUNNING", reason="running")
    target = None
    counters(module, row, state, plan, [])
    while (row["calls"] < call_limit and row["tokens"] < TOKEN_STOP and
           state["tick"] < case["ticks"] and not module.grade(case, state)):
        payload = observation(module, case, state, plan, arm, row, context, call_limit)
        try:
            value, mode = ledger.call(row, "act", payload)
        except Halt as exc:
            row.update(status="UNCERTAIN", reason=str(exc))
            end_row(module, case, state, plan, row, emit)
            raise
        if row["tokens"] > TOKEN_STOP:
            row.update(status="FAIL", reason="logical_token_limit")
            row["root_after_call"][str(row["calls"])] = module.grade(case, state)
            break
        if not validate_act(module, case, arm, value):
            row["format_errors"] += int(mode != "invalid")
            context["last"] = [{"status": "format_reject", "reason": "One valid action/revision object required; no action executed."}]
            row["root_after_call"][str(row["calls"])] = False
            emit({"kind": "format_reject", "label": row["label"], "row": copy.deepcopy(row)})
            continue
        context["notes"] = value.get("notes", "")
        context["last"] = []
        discarded, boundary = [], None
        if "revision" in value:
            old = copy.deepcopy(plan)
            plan, event = module.revise(case, state, plan, arm, value["revision"], context["used_evidence"])
            row["revision_attempts"] += 1
            row["revisions"] += int(event["status"] == "accepted")
            corrections = event.get("evidence_supported_route_corrections", [])
            row["evidence_supported_route_corrections"].extend(corrections)
            row["revision_records"].append({"call": row["calls"], "request": ledger.requests,
                "submitted": copy.deepcopy(value["revision"]), "notes": context["notes"],
                "status": event["status"], "plan_before": old, "plan_after": copy.deepcopy(plan),
                "corrected_predicates": copy.deepcopy(corrections),
                "recognition_semantic_review": "NOT_AUTOMATICALLY_SCORED"})
            context["last"].append(event)
        else:
            snapshot = module.boundary_snapshot(case, state)
            for index, action in enumerate(value["actions"]):
                if module.batch_boundary(case, state, action, snapshot):
                    row["observation_boundaries"] += 1
                    discarded, boundary = value["actions"][index:], "new_information"
                    break
                event = module.step(case, state, plan, arm, action)
                context["last"].append(event)
                if checkpoint and not module.grade(case, state):
                    target = module.checkpoint_target(case, state, plan)
                if target or event["status"] != "executed" or event.get("notice") or event.get("root") or state["tick"] >= case["ticks"]:
                    discarded = value["actions"][index + 1:]
                    boundary = "checkpoint" if target else "event_or_terminal"
                    break
        counters(module, row, state, plan, context["last"])
        row["root_after_call"][str(row["calls"])] = module.grade(case, state)
        assert digest(module.root_contract(case)) == row["root_contract_sha256"]
        emit({"kind": "transition", "label": row["label"], "events": copy.deepcopy(context["last"]),
              "discarded_suffix": discarded, "batch_stop": boundary,
              "public_state": module.observation(case, state, plan, arm), "row": copy.deepcopy(row)})
        if target:
            row.update(status="CHECKPOINT", reason="achieved_self_generated_commitment")
            emit({"kind": "checkpoint", "label": row["label"], "target": target,
                  "state": copy.deepcopy(state), "plan": copy.deepcopy(plan), "row": copy.deepcopy(row)})
            return state, plan, context, target
    if module.grade(case, state):
        row.update(status="PASS", reason="root")
    else:
        if row["tokens"] >= TOKEN_STOP:
            reason = "logical_token_limit"
        elif state["tick"] >= case["ticks"]:
            reason = "physical_tick_limit"
        else:
            reason = "logical_call_limit"
        row.update(status="FAIL", reason=reason)
    end_row(module, case, state, plan, row, emit)
    return state, plan, context, None


def generate_plan(module, case, ledger, emit, *, concrete=False, call_limit=MAX_CALLS):
    shared = make_row(case, "shared_plan")
    state = module.initial(case)
    payload = observation(module, case, state, None, "F", shared, initial_context(), call_limit)
    if concrete:
        payload["eligible_concrete_commitments"] = module.eligible_commitments(case)
    try:
        value, mode = ledger.call(shared, "plan", payload, concrete=concrete)
    except Halt as exc:
        shared.update(status="UNCERTAIN", reason=str(exc))
        emit({"kind": "shared_plan", "label": shared["label"], "plan": None, "row": copy.deepcopy(shared)})
        return None, shared, exc
    plan, error = None, "initial_plan_format"
    if type(value) is dict and set(value) == {"stages"}:
        try:
            plan = module.validate_plan(case, value["stages"], initial_plan=True, concrete=concrete)
            error = None
        except ValueError as exc:
            error = "initial_plan_structure: " + str(exc)
    if shared["tokens"] > TOKEN_STOP:
        plan, error = None, "initial_plan_logical_token_limit"
    shared.update(status="PASS" if plan is not None else "FAIL", reason=error or "plan_valid")
    emit({"kind": "shared_plan", "label": shared["label"], "plan": plan, "concrete_required": concrete,
          "parse_mode": mode, "row": copy.deepcopy(shared)})
    return plan, shared, None


SHARED_COUNTS = ("calls", "tokens", "unknown_usage_requests", "format_errors", "duplicate_recoveries")


def transfer_plan_cost(row, shared):
    for key in SHARED_COUNTS:
        row[key] = shared[key]
    row["shared_plan_cost"] = {k: shared[k] for k in ("calls", "tokens")}


def compare(rows):
    pairs, counts = {}, {}
    aa = [c for c in schedule()[1]]
    table = {(r["case"], r["arm"]): r for r in rows if r["phase"] == "A"}
    for left, right in PROTOCOL["A"]["primary_comparisons"] + PROTOCOL["A"]["secondary_comparisons"]:
        key = left + "-" + right
        pairs[key], counts[key] = [], {"wins": 0, "losses": 0, "ties": 0, "unknown": 0}
        for case in aa:
            l, r = table[case["id"], left], table[case["id"], right]
            decision = "unknown" if l["status"] not in ("PASS", "FAIL") or r["status"] not in ("PASS", "FAIL") else (
                "ties" if l["status"] == r["status"] else "wins" if l["status"] == "PASS" else "losses")
            counts[key][decision] += 1
            pairs[key].append({"case": case["id"], "domain": case["domain"], "decision": decision,
                               "left": l["status"], "right": r["status"],
                               "left_minus_right": {k: l[k] - r[k] for k in ("calls", "tokens", "ticks")}})
    return pairs, counts


def run(backend, emit, origin="SCRIPTED_TEST_ONLY"):
    bs, aa = schedule()
    assert len(bs) == 4 and len(aa) == 4
    rows = [make_row(c, a, condition=condition) for c in bs
            for condition, a in PROTOCOL["B"]["branches"]]
    rows += [make_row(c, a) for c in aa for a in PROTOCOL["A"]["arms"]]
    table = {(r["case"], r["condition"], r["arm"]): r for r in rows}
    ledger = Ledger(backend, emit)
    prefixes, stop = [], "complete"
    emit({"kind": "begin", "origin": origin, "max_requests": MAX_REQUESTS,
          "assigned_rows": copy.deepcopy(rows)})
    try:
        for bi, case in enumerate(bs):
            module = DOMAINS[case["domain"]]
            plan, shared, error = generate_plan(module, case, ledger, emit,
                concrete=case["stratum"] == "concrete", call_limit=PROTOCOL["B"]["prefix_calls_max_including_plan"])
            prefix = make_row(case, "prefix")
            transfer_plan_cost(prefix, shared)
            prefix["initial_plan"] = copy.deepcopy(plan)
            prefixes.append(prefix)
            assigned = [table[case["id"], cond, arm] for cond, arm in PROTOCOL["B"]["branches"]]
            if error:
                prefix.update(status="UNCERTAIN", reason=str(error))
                for row in assigned:
                    row["reason"] = "prefix_api_failure"
                raise error
            if plan is None:
                prefix.update(status="FAIL", reason=shared["reason"], exposure="NOT_OBSERVED")
                for row in assigned:
                    row.update(reason="invalid_prefix_plan", exposure="NOT_OBSERVED")
                emit({"kind": "prefix_no_exposure", "row": copy.deepcopy(prefix)})
                continue
            state = module.initial(case)
            state, plan, context, target = execute(module, case, "H", state, copy.deepcopy(plan), prefix,
                ledger, emit, call_limit=PROTOCOL["B"]["prefix_calls_max_including_plan"], checkpoint=True)
            if target is None:
                prefix["exposure"] = "NOT_OBSERVED"
                for row in assigned:
                    row.update(reason="no_achieved_eligible_commitment", exposure="NOT_OBSERVED",
                               prefix_outcome=prefix["status"])
                emit({"kind": "prefix_no_exposure", "row": copy.deepcopy(prefix)})
                continue
            prefix.update(exposure="ELIGIBLE_COMMITMENT_ACHIEVED", target=target)
            branches = PROTOCOL["B"]["branches"]
            order = branches[bi % 4:] + branches[:bi % 4]
            for condition, arm in order:
                row = table[case["id"], condition, arm]
                saved_label = row["label"]
                # Logical prefix charges and observed transitions are copied to every fork.
                for key, val in prefix.items():
                    if key not in ("label", "arm", "condition", "status", "reason", "exposure", "target"):
                        row[key] = copy.deepcopy(val)
                row.update(label=saved_label, arm=arm, condition=condition,
                           shared_prefix_cost={k: prefix[k] for k in ("calls", "tokens", "ticks")},
                           target=target, exposure="EXPOSED" if condition == "change" else "MAINTAINED")
                changed_case, changed_state, notice = module.branch(case, state, target, condition == "change")
                assert digest(module.root_contract(changed_case)) == row["root_contract_sha256"]
                row["invalidated_assignments"] += len(notice.get("invalidated_assignments", []))
                before_stage, after_stage = module.active_stage(state, plan), module.active_stage(changed_state, plan)
                row["stage_reopenings"] += int(after_stage is not None and
                                                (before_stage is None or after_stage < before_stage))
                changed_context = copy.deepcopy(context)
                changed_context["last"] = copy.deepcopy(context["last"]) + [notice]
                row["intervention_notice"] = copy.deepcopy(notice)
                emit({"kind": "branch", "label": row["label"], "target": target,
                      "condition": condition, "notice": notice, "state": copy.deepcopy(changed_state),
                      "plan": copy.deepcopy(plan), "shared_prefix_cost": row["shared_prefix_cost"]})
                cap = min(MAX_CALLS, prefix["calls"] + PROTOCOL["B"]["continuation_calls_max"])
                execute(module, changed_case, arm, changed_state, copy.deepcopy(plan), row, ledger, emit,
                        context=changed_context, call_limit=cap)
        for ai, case in enumerate(aa):
            module = DOMAINS[case["domain"]]
            plan, shared, error = generate_plan(module, case, ledger, emit)
            for arm in ("P", "H", "D"):
                row = table[case["id"], case["condition"], arm]
                transfer_plan_cost(row, shared)
                row["initial_plan"] = copy.deepcopy(plan)
                if error:
                    row.update(status="UNCERTAIN", reason=str(error))
                elif plan is None:
                    row.update(status="FAIL", reason=shared["reason"])
                    end_row(module, case, module.initial(case), None, row, emit)
            if error:
                raise error
            for arm in PROTOCOL["A"]["arm_orders"][ai]:
                row = table[case["id"], case["condition"], arm]
                if row["status"] == "FAIL":
                    continue
                execute(module, case, arm, module.initial(case), None if arm == "F" else copy.deepcopy(plan),
                        row, ledger, emit)
    except Halt as exc:
        stop = str(exc)
    for row in rows:
        if row["status"] == "NOT_RUN" and row["reason"] == "not_started":
            row["reason"] = stop
    pairs, counts = compare(rows)
    result = {"origin": origin, "stop": stop, "schedule_completed": stop == "complete",
              "rows": rows, "prefixes": prefixes, "main_pairs": pairs, "main_pair_summary": counts,
              "api_requests_started": ledger.requests, "api_responses_observed": ledger.responses,
              "input_tokens": ledger.input_tokens, "output_tokens": ledger.output_tokens,
              "observed_tokens": ledger.tokens, "unknown_usage_requests": ledger.unknown,
              "observed_models": "See immutable response records; model checked by transport",
              "estimated_standard_uncached_usd": round((ledger.input_tokens * 0.10 + ledger.output_tokens * 0.50) / 1_000_000, 8),
              "billing_receipt_observed": False, "general_efficacy": "UNCERTAIN",
              "recognition_review": "Raw reason/notes require separate bounded semantic review; not inferred from revision acceptance",
              "historical_outcomes_changed": False}
    assert ledger.requests <= MAX_REQUESTS
    emit({"kind": "summary", "result": result})
    return result


def prepare(out):
    reports = {name: module.feasible_report() for name, module in DOMAINS.items()}
    bs, aa = schedule()
    assert len({c["id"] for c in bs + aa}) == 8
    assert len(bs) * (4 + 4 * 6) + len(aa) * (1 + 10 + 3 * 9) == MAX_REQUESTS == 264
    m = manifest()
    write_json(out / "manifest.json", m)
    result = {"apparatus": "PASS", "api_requests": 0, "empirical_efficacy": "NOT_MEASURED",
              "manifest_sha256": digest(m), "max_paid_requests": MAX_REQUESTS,
              "assigned_continuations": 16, "assigned_main_trajectories": 16,
              "prefixes": 4, "offline_feasibility": reports}
    write_json(out / "preparation.json", result)
    return result


def audit(out):
    if json.loads((out / "manifest.json").read_text()) != manifest():
        raise ValueError("Frozen manifest changed")
    saved = [json.loads(line) for line in (out / "journal.jsonl").read_text().splitlines()]
    events = [{k: v for k, v in e.items() if k != "recorded_at_utc"} for e in saved]
    cursor = 0

    def emit(event):
        nonlocal cursor
        if cursor >= len(events) or events[cursor] != event:
            raise ValueError(f"Semantic journal mismatch at event {cursor}")
        cursor += 1

    def backend(request):
        event = events[cursor]
        if event["kind"] == "error":
            raise base.APIError("recorded_error", evidence=event["evidence"])
        if event["kind"] != "response":
            raise ValueError("Expected saved response")
        return event["record"]

    result = run(backend, emit, origin=events[0]["origin"])
    if cursor != len(events) or result != json.loads((out / "summary.json").read_text()):
        raise ValueError("Journal tail or summary mismatch")
    records = [e["record"] for e in events if e["kind"] == "response"]
    ids = [r["response_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate response IDs")
    exported = 0
    if (out / "task_artifacts").exists():
        for event in events:
            if event["kind"] != "case_end":
                continue
            folder = out / "task_artifacts" / event["row"]["label"].replace("/", "_")
            for filename, expected in event.get("artifacts", {}).items():
                if (folder / filename).read_text(encoding="utf-8") != expected:
                    raise ValueError("Materialized task artifact differs from replay")
                exported += 1
    return {"audit": "PASS", "api_requests": 0, "requests_replayed": result["api_requests_started"],
            "schedule_completed": result["schedule_completed"],
            "materialized_task_files_verified": exported,
            "observed_models": sorted({r["model"] for r in records}),
            "scope": "Full semantic replay and internal consistency; not independent provider attestation. Wall-clock timestamps not regenerated."}


def save_artifacts(out):
    for raw in (out / "journal.jsonl").read_text().splitlines():
        event = json.loads(raw)
        if event["kind"] != "case_end" or not event.get("artifacts"):
            continue
        label = event["row"]["label"].replace("/", "_")
        folder = out / "task_artifacts" / label
        folder.mkdir(parents=True, exist_ok=False)
        for filename, content in event["artifacts"].items():
            if Path(filename).name != filename or not isinstance(content, str):
                raise ValueError("Unsafe artifact name or non-text artifact")
            (folder / filename).write_text(content, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "run", "audit"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-manifest")
    parser.add_argument("--approve-paid-api", action="store_true")
    args = parser.parse_args()
    if args.mode == "audit":
        result = audit(args.output)
        write_json(args.output / "audit.json", result)
        print(canonical(result))
        return
    m = manifest()
    if args.mode == "run" and (not args.approve_paid_api or args.expected_manifest != digest(m)):
        raise ValueError("Explicit paid approval and exact frozen manifest required")
    args.output.mkdir(parents=True, exist_ok=False)
    if args.mode == "prepare":
        print(canonical(prepare(args.output)))
        return
    write_json(args.output / "manifest.json", m)
    write_json(args.output / "execution.json", {
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "github_sha": os.environ.get("GITHUB_SHA"), "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "python": platform.python_version(), "platform": platform.platform(),
        "endpoint": LIMITS["endpoint"], "model": LIMITS["model"], "reasoning": "low",
        "concurrent_requests": 1, "model_hardware_clock_internal_batch": "Provider-managed; unobserved"})
    backend = base.Responses(approved=True, limits=LIMITS)
    with (args.output / "journal.jsonl").open("x", encoding="utf-8") as stream:
        def emit(event):
            stream.write(canonical({**event, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}) + "\n")
            stream.flush()
            if event["kind"] in ("request", "response", "error", "case_end", "prefix_no_exposure"):
                print(canonical({"progress": event["kind"], "label": event.get("label", event.get("row", {}).get("label")),
                                 "number": event.get("number"), "status": event.get("row", {}).get("status")}), flush=True)
        result = run(backend, emit, origin="LIVE_OPENAI")
    write_json(args.output / "summary.json", result)
    save_artifacts(args.output)
    print(canonical({k: v for k, v in result.items() if k not in ("rows", "prefixes", "main_pairs")}))


if __name__ == "__main__":
    main()
