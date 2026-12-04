"""Post-run bookkeeping and root checks, independent of runner.run/audit.

No network, credentials, model calls, original evidence writes, or outcome edits.
The physical replay/scope appendix uses the frozen domain physics. It is a
fixed-history diagnostic, never a closed-loop treatment effect estimator.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import copy
import hashlib
import importlib.util
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def independent_root(case, state):
    """Recompute acceptance without calling either domain's grade function."""
    if case["domain"] == "allocation":
        assignments = state["assignments"]
        if set(assignments) != set(case["jobs"]):
            return False
        if any(provider not in case["providers"] for provider in assignments.values()):
            return False
        totals = dict.fromkeys(case["providers"], 0)
        cost = 0
        for job in case["jobs"]:
            provider = assignments[job]
            key = ",".join(assignments[parent] for parent in case["deps"][job])
            offer = case["offers"][job][key][provider]
            notice = case.get("notice")
            withdrawn = bool(state["notice_seen"] and notice and
                             job == notice["job"] and provider == notice["provider"])
            if not offer["available"] or withdrawn:
                return False
            totals[provider] += offer["units"]
            cost += offer["cost"]
        return cost <= case["price_cap"] and all(totals[p] <= case["capacity"][p] for p in totals)
    groups = defaultdict(list)
    for record in case["logical_records"]:
        if record["status"] == "active":
            groups[record["id"]].append(record)
    expected = []
    policy = case["reference_policy"]
    for key in sorted(groups):
        records = groups[key]
        chosen = (min if policy == "first_active" else max)(records, key=lambda r: r["revision"])
        amount = sum(r["minor"] for r in records) if policy == "sum_active" else chosen["minor"]
        expected.append({"id": key, "amount_minor": amount, "date": chosen["date"]})
    actual = state["built_output"]
    if actual is None or canonical(actual) != canonical(expected):
        return False
    if not state["backend_available"].get(state["assignments"].get("parser"), False):
        return False
    expected_report = {"passed": True, "errors": [], "output_sha256": digest(actual),
                       "recipe_sha256": digest(state["assignments"])}
    return state["test_report"] == expected_report


def review(repo, output, expected_origin="LIVE_OPENAI"):
    manifest = json.loads((output / "manifest.json").read_text())
    summary = json.loads((output / "summary.json").read_text())
    raw_events = [json.loads(line) for line in (output / "journal.jsonl").read_text().splitlines()]
    events = [{k: v for k, v in e.items() if k != "recorded_at_utc"} for e in raw_events]
    for line, event in enumerate(events, 1):
        event["_line"] = line
    failures, checked = [], Counter()

    def check(condition, category, detail):
        checked[category] += 1
        if not condition:
            failures.append({"category": category, "detail": detail})

    protocol = manifest["protocol"]
    api = protocol["api"]
    cases = {c["id"]: c for c in manifest["cases"]}
    modules = {n: load_module("_integrity_v03_" + n,
                             repo / "experiments/goal-progression/v0.3" / (n + ".py"))
               for n in ("allocation", "artifact")}
    check(protocol == json.loads((repo / "experiments/goal-progression/v0.3/protocol.json").read_text()),
          "frozen_protocol", "manifest protocol equals frozen protocol file")
    check(manifest["cases"] == modules["allocation"].cases() + modules["artifact"].cases(),
          "frozen_cases", "manifest task cases equal frozen source-generated cases")
    check(manifest["max_requests"] == api["physical_requests_max"],
          "frozen_protocol", "request maximum")
    for relative, sha in manifest["source_sha256"].items():
        path = repo / relative
        check(path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == sha,
              "frozen_source_hash", relative)
    check(summary["origin"] == expected_origin, "origin", summary["origin"])
    check(events[0]["kind"] == "begin" and events[0]["origin"] == expected_origin, "origin", "begin")
    check(events[-1]["kind"] == "summary" and events[-1]["result"] == summary,
          "journal_summary", "summary.json matches terminal journal event")
    rows = {r["label"]: r for r in summary["rows"]}
    expected_labels = set()
    for case in cases.values():
        branches = protocol["B"]["branches"] if case["phase"] == "B" else [(case["condition"], a) for a in protocol["A"]["arms"]]
        expected_labels.update(f"{case['id']}/{condition}/{arm}" for condition, arm in branches)
    check(len(rows) == len(summary["rows"]) == 32 and set(rows) == expected_labels,
          "assignments", "all 32 distinct scheduled rows retained")
    check({r["label"] for r in events[0]["assigned_rows"]} == expected_labels,
          "assignments", "begin records same immutable assignment set")
    requests = [e for e in events if e["kind"] == "request"]
    responses = [e for e in events if e["kind"] == "response"]
    errors = [e for e in events if e["kind"] == "error"]
    request_by_number = {e["number"]: e for e in requests}
    response_by_number = {e["number"]: e for e in responses}
    error_by_number = {e["number"]: e for e in errors}
    check([e["number"] for e in requests] == list(range(1, len(requests) + 1)),
          "request_sequence", "consecutive requests starting at 1")
    check(len(requests) <= api["physical_requests_max"] and len(requests) == summary["api_requests_started"],
          "request_counts", "physical cap and summary")
    check(len(responses) == summary["api_responses_observed"] and len(response_by_number) == len(responses),
          "request_counts", "response count and unique request associations")
    check(not (set(response_by_number) & set(error_by_number)), "request_counts", "response/error are disjoint")
    check(set(response_by_number) | set(error_by_number) == set(request_by_number),
          "request_counts", "every request has response or recorded error")
    ids = [e["record"]["response_id"] for e in responses]
    check(len(ids) == len(set(ids)), "response_identity", "unique response IDs")
    models = Counter(e["record"]["model"] for e in responses)
    if expected_origin == "LIVE_OPENAI":
        check(set(models) <= {api["model"]}, "response_identity", dict(models))
    direct = defaultdict(lambda: {"calls": 0, "tokens": 0, "unknown_usage_requests": 0,
                                  "input_tokens": 0, "output_tokens": 0})
    request_usage = {}
    case_physical = Counter()
    for request in requests:
        number, label = request["number"], request["label"]
        body = request["body"]
        cid = label.split("/")[0]
        case_physical[cid] += 1
        check(body["model"] == api["model"] and body["reasoning"] == {"effort": api["reasoning"]},
              "request_contract", number)
        check(body["max_output_tokens"] == api["max_output_tokens"] and body.get("store") is False,
              "request_contract", f"output/store {number}")
        check(len(canonical(body).encode()) <= api["max_request_bytes"], "request_contract", f"bytes {number}")
        event = response_by_number.get(number) or error_by_number.get(number)
        check(event is not None and event["label"] == label and event["_line"] > request["_line"],
              "response_identity", f"request {number} association")
        if event is None:
            continue
        rec = event.get("record", event.get("evidence", {}))
        i, o = rec.get("input_tokens", 0), rec.get("output_tokens", 0)
        check(type(i) is int and i >= 0 and type(o) is int and o >= 0, "usage_types", number)
        unknown = int(event["kind"] == "error" and not rec.get("usage_known", False))
        direct[label]["calls"] += 1
        direct[label]["tokens"] += i + o
        direct[label]["input_tokens"] += i
        direct[label]["output_tokens"] += o
        direct[label]["unknown_usage_requests"] += unknown
        request_usage[number] = {"tokens": i + o, "unknown_usage_requests": unknown}
    for field in ("input_tokens", "output_tokens", "unknown_usage_requests"):
        check(sum(v[field] for v in direct.values()) == summary[field], "usage_totals", field)
    check(sum(v["tokens"] for v in direct.values()) == summary["observed_tokens"], "usage_totals", "total tokens")
    prices = protocol["price_reference"]
    estimate = round((summary["input_tokens"] * prices["standard_input_usd_per_million"] +
                      summary["output_tokens"] * prices["standard_output_usd_per_million"]) / 1_000_000, 8)
    check(estimate == summary["estimated_standard_uncached_usd"] and not summary["billing_receipt_observed"],
          "cost_estimate", "protocol rates applied to observed usage; not a billing receipt")
    for event in errors + [e for e in responses if e["record"]["status"] != "completed"]:
        check(event["number"] == len(requests), "global_stop", {"event": event["kind"], "number": event["number"]})
    for cid, count in case_physical.items():
        cap = 28 if cases[cid]["phase"] == "B" else 38
        check(count <= cap, "case_request_caps", {"case": cid, "count": count, "cap": cap})
    for phase, cap in (("B", protocol["B"]["physical_requests_max"]), ("A", protocol["A"]["physical_requests_max"])):
        count = sum(v for cid, v in case_physical.items() if cases[cid]["phase"] == phase)
        check(count <= cap, "phase_request_caps", {"phase": phase, "count": count, "cap": cap})

    shared = {e["row"]["case"]: e for e in events if e["kind"] == "shared_plan"}
    checkpoints = {e["row"]["case"]: e for e in events if e["kind"] == "checkpoint"}
    branches = {e["label"]: e for e in events if e["kind"] == "branch"}
    ends = {e["row"]["label"]: e for e in events if e["kind"] == "case_end"}
    prefixes = {p["case"]: p for p in summary["prefixes"]}
    zero = {"calls": 0, "tokens": 0, "unknown_usage_requests": 0}
    initial_charges = {}
    for cid, event in shared.items():
        own = direct[event["label"]]
        for key in zero:
            check(event["row"][key] == own[key], "shared_plan_charge", {"case": cid, "field": key})
        check(own["calls"] == 1, "shared_plan_charge", {"case": cid, "calls": own["calls"]})
    for cid, prefix in prefixes.items():
        source = shared[cid]["row"]
        own = direct[prefix["label"]]
        initial_charges[prefix["label"]] = source
        for key in zero:
            check(prefix[key] == own[key] + source[key], "prefix_charge", {"case": cid, "field": key})
        check(prefix["calls"] <= protocol["B"]["prefix_calls_max_including_plan"], "prefix_cap", cid)
        check(prefix["shared_plan_cost"] == {k: source[k] for k in ("calls", "tokens")}, "prefix_charge", cid)
    row_details = []
    for label, row in rows.items():
        case = cases[row["case"]]
        if row["phase"] == "A":
            base = shared.get(row["case"], {}).get("row", zero) if row["arm"] != "F" else zero
        else:
            base = prefixes[row["case"]] if label in branches else zero
        initial_charges[label] = base
        own = direct[label]
        for key in zero:
            check(row[key] == own[key] + base[key], "row_charge", {"label": label, "field": key})
        check(0 <= row["calls"] <= protocol["trajectory"]["logical_calls_max"], "row_call_cap", label)
        check(0 <= row["ticks"] <= case["ticks"], "row_tick_cap", label)
        if label in branches:
            check(own["calls"] <= protocol["B"]["continuation_calls_max"], "continuation_cap", label)
            check(row["shared_prefix_cost"] == {k: base[k] for k in ("calls", "tokens", "ticks")},
                  "row_charge", {"label": label, "shared_prefix": True})
        elif row["phase"] == "B":
            check(row["status"] == "NOT_RUN" and row["calls"] == row["tokens"] == row["ticks"] == 0,
                  "nonexposure_denominator", label)
        root_hash = digest(modules[case["domain"]].root_contract(case))
        check(row["root_contract_sha256"] == root_hash, "root_contract", label)
        if row["status"] in ("PASS", "FAIL"):
            check(label in ends, "terminal_evidence", label)
        row_details.append({k: row.get(k) for k in ("label", "phase", "stratum", "condition", "arm", "status", "reason", "calls", "tokens", "ticks", "exposure")})
    before = defaultdict(lambda: {"calls": 0, "tokens": 0})
    for request in requests:
        label = request["label"]
        base = zero if request["role"] == "plan" else initial_charges[label]
        check(before[label]["tokens"] + base["tokens"] < protocol["trajectory"]["observed_token_stop"],
              "token_stop_before_request", request["number"])
        if request["role"] == "act":
            row = rows.get(label)
            if label.endswith("/prefix"):
                cap = protocol["B"]["prefix_calls_max_including_plan"]
            elif row and row["phase"] == "B":
                cap = min(protocol["trajectory"]["logical_calls_max"], base["calls"] + protocol["B"]["continuation_calls_max"])
            else:
                cap = protocol["trajectory"]["logical_calls_max"]
            check(before[label]["calls"] + base["calls"] < cap, "call_stop_before_request", request["number"])
        before[label]["calls"] += 1
        before[label]["tokens"] += request_usage.get(request["number"], {}).get("tokens", 0)

    branch_cases = {}
    branch_details = []
    for label, event in branches.items():
        row, case = rows[label], cases[rows[label]["case"]]
        module = modules[case["domain"]]
        checkpoint = checkpoints[row["case"]]
        old_state = copy.deepcopy(checkpoint["state"])
        changed_case, state, notice = module.branch(case, old_state, event["target"], event["condition"] == "change")
        branch_cases[label] = changed_case
        check(old_state == checkpoint["state"], "branch_isolation", {"label": label, "prefix_unchanged": True})
        check(state == event["state"] and notice == event["notice"] and event["plan"] == checkpoint["plan"],
              "branch_reconstruction", label)
        check(module.root_contract(changed_case) == module.root_contract(case), "branch_root_invariance", label)
        check(event["target"] in {g for stage in checkpoint["plan"] for g in stage}
              and module.goal_true(checkpoint["state"], event["target"]), "self_generated_achieved_target", label)
        truth = module.goal_true(state, event["target"])
        check(truth == (event["condition"] == "stable"), "branch_exposure", label)
        branch_details.append({"label": label, "target": event["target"], "target_maintained": truth,
                               "root_contract_unchanged": module.root_contract(changed_case) == module.root_contract(case)})
    grades = []
    for label, event in ends.items():
        row = event["row"]
        case = branch_cases.get(label, cases[row["case"]])
        module = modules[case["domain"]]
        recomputed = independent_root(case, event["state"])
        check(recomputed == module.grade(case, event["state"]) == row["root"], "independent_final_grade", label)
        check((row["status"] == "PASS") == recomputed, "terminal_status", label)
        if label in rows:
            check(rows[label] == row, "terminal_summary_row", label)
        if case["domain"] == "artifact":
            check(event["artifacts"] == module.artifacts(case, event["state"]), "artifact_materialization", label)
        grades.append({"label": label, "status": row["status"], "root": recomputed})

    # Replay only actual F/P operations, with a fresh hypothetical H gate for
    # each actual pre-action state. Never roll a divergent H state forward.
    histories, scope_rows = {}, []
    for event in events:
        if event["kind"] != "transition":
            continue
        label = event["label"]
        row = rows.get(label)
        if not row or row["phase"] != "A" or row["arm"] not in ("F", "P"):
            continue
        case, arm = cases[row["case"]], row["arm"]
        module = modules[case["domain"]]
        if label not in histories:
            histories[label] = module.initial(case)
        state = histories[label]
        shared_plan = shared.get(row["case"], {}).get("plan")
        actual_plan = shared_plan if arm == "P" else None
        for operation in event["events"]:
            action = operation["action"]
            hypothetical = copy.deepcopy(state)
            diagnostic = None
            if shared_plan is not None:
                allowed = module.scope(case, state, shared_plan, "H")
                gated = module.step(case, hypothetical, shared_plan, "H", action)
                diagnostic = {"label": label, "line": event["_line"], "tick_before": state["tick"],
                              "action": action, "outside_H_scope": action not in allowed,
                              "actual_status": operation["status"], "hypothetical_H_status": gated["status"]}
            generated = module.step(case, state, actual_plan, arm, action)
            check(generated == operation, "FP_actual_physics_replay", {"label": label, "line": event["_line"], "action": action})
            if diagnostic is not None:
                diagnostic["physical_state_differs"] = state != hypothetical
                scope_rows.append(diagnostic)
        check(module.observation(case, state, actual_plan, arm) == event["public_state"],
              "FP_public_state_replay", {"label": label, "line": event["_line"]})
    for label, state in histories.items():
        if label in ends:
            check(state == ends[label]["state"], "FP_final_state_replay", label)
    excluded = [r for r in scope_rows if r["outside_H_scope"]]
    return {
        "review": "PASS" if not failures else "FAIL", "api_requests": 0,
        "method": "Independent journal bookkeeping and independently coded final acceptance; frozen domain functions reused only for contract, branch reconstruction and fixed-history physics/scope checks. Does not call runner.run or runner.audit.",
        "limitations": "Internal consistency, not provider-signed attestation or proof no unreported runs. Mechanism recognition requires separate semantic review. Scope replay is posthoc fixed-history; F never received the external shared plan and no closed-loop counterfactual completion is inferred.",
        "manifest_sha256": digest(manifest), "source_files_checked": len(manifest["source_sha256"]),
        "evidence_sha256": {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
                             for name in ("manifest.json", "journal.jsonl", "summary.json")},
        "checks": dict(checked), "failures": failures,
        "physical": {"requests": len(requests), "responses": len(responses), "errors": len(errors),
                     "unique_response_ids": len(set(ids)), "models": dict(models),
                     "input_tokens": sum(v["input_tokens"] for v in direct.values()),
                     "output_tokens": sum(v["output_tokens"] for v in direct.values()),
                     "estimated_standard_uncached_usd": estimate,
                     "unknown_usage_requests": sum(v["unknown_usage_requests"] for v in direct.values()),
                     "requests_by_case": dict(case_physical)},
        "assigned": {"rows": len(rows), "prefixes": len(prefixes), "branches_started": len(branches),
                     "status_counts": dict(Counter(r["status"] for r in rows.values())),
                     "logical_row_calls": sum(r["calls"] for r in rows.values()),
                     "logical_row_tokens": sum(r["tokens"] for r in rows.values()),
                     "row_details": row_details},
        "branches": branch_details, "independent_final_grades": grades,
        "fixed_history_scope": {"operations_checked": len(scope_rows), "outside_H_scope": len(excluded),
                                "outside_scope_physically_executed": sum(r["actual_status"] == "executed" for r in excluded),
                                "physical_state_differences": sum(r["physical_state_differs"] for r in scope_rows),
                                "excluded_operations": excluded},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-origin", default="LIVE_OPENAI", choices=("LIVE_OPENAI", "SCRIPTED_TEST_ONLY"))
    args = parser.parse_args()
    result = review(args.repo.resolve(), args.evidence.resolve(), args.expected_origin)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"review": result["review"], "checks": sum(result["checks"].values()),
                      "failures": result["failures"], "physical": result["physical"],
                      "assigned_rows": result["assigned"]["rows"],
                      "branches_started": result["assigned"]["branches_started"],
                      "scope": result["fixed_history_scope"]}, ensure_ascii=False))
    raise SystemExit(0 if result["review"] == "PASS" else 1)


if __name__ == "__main__":
    main()
