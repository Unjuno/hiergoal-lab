"""Independent factual audit of the frozen factorial-v0.1 run; zero API calls.

Reads original evidence without editing it. Bookkeeping, final grading, and
first-request equality do not call runner.run/audit. Frozen domain modules are
used only to reconstruct task cases and root contracts, not to grade outcomes.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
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
    if case["domain"] == "allocation":
        assignments = state["assignments"]
        if set(assignments) != set(case["jobs"]) or any(p not in case["providers"] for p in assignments.values()):
            return False
        totals, cost = dict.fromkeys(case["providers"], 0), 0
        for job in case["jobs"]:
            provider = assignments[job]
            key = ",".join(assignments[parent] for parent in case["deps"][job])
            offer = case["offers"][job][key][provider]
            notice = case.get("notice")
            withdrawn = bool(state["notice_seen"] and notice and job == notice["job"] and provider == notice["provider"])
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
    return state["test_report"] == {"passed": True, "errors": [], "output_sha256": digest(actual),
                                    "recipe_sha256": digest(state["assignments"])}


def review(repo, evidence, expected_origin="LIVE_OPENAI"):
    missing = [name for name in ("manifest.json", "journal.jsonl", "summary.json") if not (evidence / name).is_file()]
    if missing:
        return {"review": "UNCERTAIN", "api_requests": 0, "missing_evidence": missing,
                "failures": [], "checks": {}, "reason": "Required original evidence unavailable; no completion or outcome inferred."}
    manifest = json.loads((evidence / "manifest.json").read_text())
    summary = json.loads((evidence / "summary.json").read_text())
    events = [json.loads(line) for line in (evidence / "journal.jsonl").read_text().splitlines()]
    failures, checks = [], Counter()

    def check(ok, kind, detail):
        checks[kind] += 1
        if not ok:
            failures.append({"kind": kind, "detail": detail})

    protocol, api = manifest["protocol"], manifest["protocol"]["api"]
    cases = {c["id"]: c for c in manifest["cases"]}
    arms = protocol["C"]["arms"]
    source_hashes = {}
    nested_manifests = []

    def source_tree(value, label):
        nested_manifests.append({"label": label, "manifest_sha256": digest(value)})
        for relative, expected in value.get("source_sha256", {}).items():
            if relative in source_hashes:
                check(source_hashes[relative] == expected, "source_hash_consistency", relative)
            source_hashes[relative] = expected
        for key, child in value.items():
            if key.endswith("_manifest") and isinstance(child, dict):
                source_tree(child, label + "/" + key)

    source_tree(manifest, "factorial")
    for relative, expected in source_hashes.items():
        file = repo / relative
        check(file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest() == expected, "source_hash", relative)
    check(protocol == json.loads((repo / "experiments/goal-progression/factorial-v0.1/protocol.json").read_text()),
          "protocol", "saved protocol matches frozen source")
    check(manifest["arms"] == arms and manifest["arm_orders"] == protocol["C"]["arm_orders"], "schedule", "arms/order")
    check(manifest["max_requests"] == api["physical_requests_max"] == 141, "protocol", "request maximum")
    modules = {n: load_module("_factorial_review_" + n, repo / "experiments/goal-progression/v0.3" / (n + ".py"))
               for n in ("allocation", "artifact")}
    regenerated = []
    for spec in protocol["C"]["cases"]:
        if spec["domain"] == "allocation":
            case = modules["allocation"]._case(spec["seed"], "A", condition=spec["condition"])
        else:
            case = modules["artifact"]._case(spec["seed"], "A", spec["condition"], spec["schema"],
                                             spec["money"], spec["dates"], spec["policy"])
        case["phase"] = "C"
        regenerated.append(case)
    check(regenerated == manifest["cases"], "task_cases", "fixed task cases regenerate")
    check(summary.get("origin") == expected_origin, "origin", summary.get("origin"))
    check(bool(events) and events[0].get("kind") == "begin" and events[0].get("origin") == expected_origin,
          "origin", "begin event")
    check(bool(events) and events[-1].get("kind") == "summary" and events[-1].get("result") == summary,
          "journal_summary", "terminal summary and file agree")
    rows = {r["label"]: r for r in summary.get("rows", [])}
    expected_labels = {f"{c['id']}/{c['condition']}/{arm}" for c in cases.values() for arm in arms}
    check(len(rows) == len(summary.get("rows", [])) == 15 and set(rows) == expected_labels,
          "all_assignments", "15 distinct fixed assignments retained")
    check({r["label"] for r in events[0].get("assigned_rows", [])} == expected_labels,
          "all_assignments", "begin assignment set")
    requests = [e for e in events if e["kind"] == "request"]
    responses = [e for e in events if e["kind"] == "response"]
    errors = [e for e in events if e["kind"] == "error"]
    request_map = {e["number"]: e for e in requests}
    response_map = {e["number"]: e for e in responses}
    error_map = {e["number"]: e for e in errors}
    positions = {id(e): i for i, e in enumerate(events)}
    check([e["number"] for e in requests] == list(range(1, len(requests) + 1)), "request_sequence", "contiguous request numbers")
    check(len(requests) <= 141 and len(requests) == summary["api_requests_started"], "physical_requests", "count/cap")
    check(len(responses) == len(response_map) == summary["api_responses_observed"], "physical_responses", "count/associations")
    check(set(response_map).isdisjoint(error_map), "request_association", "response and error disjoint")
    check(set(response_map) | set(error_map) == set(request_map), "request_association", "each request resolved or explicit error")
    ids = [e["record"]["response_id"] for e in responses]
    models = Counter(e["record"]["model"] for e in responses)
    check(len(ids) == len(set(ids)), "response_id", "unique IDs")
    if expected_origin == "LIVE_OPENAI":
        check(set(models) <= {api["model"]}, "observed_model", dict(models))
    direct = defaultdict(lambda: {"calls": 0, "tokens": 0, "input_tokens": 0, "output_tokens": 0, "unknown_usage_requests": 0})
    usage_by_request, physical_by_case, first_act = {}, Counter(), {}
    for request in requests:
        n, label, body = request["number"], request["label"], request["body"]
        physical_by_case[label.split("/")[0]] += 1
        if request["role"] == "act":
            first_act.setdefault(label, request)
        check(body["model"] == api["model"] and body["reasoning"] == {"effort": api["reasoning"]}, "request_settings", n)
        check(body.get("store") is False and body["max_output_tokens"] == api["max_output_tokens"], "request_settings", f"store/output {n}")
        check(len(canonical(body).encode()) <= api["max_request_bytes"], "request_bytes", n)
        event = response_map.get(n) or error_map.get(n)
        check(event is not None and event["label"] == label and positions[id(event)] > positions[id(request)], "request_association", n)
        if event is None:
            continue
        record = event.get("record", event.get("evidence", {}))
        i, o = record.get("input_tokens", 0), record.get("output_tokens", 0)
        check(type(i) is int and type(o) is int and i >= 0 and o >= 0, "token_types", n)
        unknown = int(event["kind"] == "error" and not record.get("usage_known", False))
        direct[label]["calls"] += 1
        direct[label]["input_tokens"] += i
        direct[label]["output_tokens"] += o
        direct[label]["tokens"] += i + o
        direct[label]["unknown_usage_requests"] += unknown
        usage_by_request[n] = i + o
    for key in ("input_tokens", "output_tokens", "unknown_usage_requests"):
        check(sum(v[key] for v in direct.values()) == summary[key], "usage_totals", key)
    check(sum(v["tokens"] for v in direct.values()) == summary["observed_tokens"], "usage_totals", "tokens")
    for cid, n in physical_by_case.items():
        check(n <= 47, "per_case_request_cap", {"case": cid, "requests": n})
    for event in errors + [e for e in responses if e["record"]["status"] != "completed"]:
        check(event["number"] == len(requests), "stop_no_retry", event["number"])
    shared = {e["row"]["case"]: e for e in events if e["kind"] == "shared_plan"}
    ends = {e["row"]["label"]: e for e in events if e["kind"] == "case_end"}
    operations_by_row = defaultdict(list)
    for event in events:
        if event["kind"] == "transition":
            operations_by_row[event["label"]].extend(event["events"])
    operation_statuses = Counter(op["status"] for values in operations_by_row.values() for op in values)
    zero = {"calls": 0, "tokens": 0, "unknown_usage_requests": 0}
    base_costs = {}
    for cid, event in shared.items():
        for key in zero:
            check(event["row"][key] == direct[event["label"]][key], "plan_usage", {"case": cid, "field": key})
        check(direct[event["label"]]["calls"] == 1, "one_shared_plan", cid)
    root_results, artifacts_checked = [], 0
    for label, row in rows.items():
        case = cases.get(row["case"])
        check(case is not None and row["arm"] in arms, "row_identity", label)
        if case is None:
            continue
        base = zero if row["arm"] == "F" else shared.get(row["case"], {}).get("row", zero)
        base_costs[label] = base
        for key in zero:
            check(row[key] == direct[label][key] + base[key], "logical_usage", {"label": label, "field": key})
        if row["arm"] != "F" and row["case"] in shared:
            check(row.get("shared_plan_cost") == {k: base[k] for k in ("calls", "tokens")}, "plan_shared_four_times", label)
        check(0 <= row["calls"] <= protocol["trajectory"]["logical_calls_max"], "logical_call_cap", label)
        check(0 <= row["ticks"] <= case["ticks"], "operation_tick_cap", label)
        for counter, status in (("scope_rejections", "scope_reject"), ("physical_rejections", "physical_reject")):
            check(row[counter] == sum(op["status"] == status for op in operations_by_row[label]), "operation_rejection_counts", {"label": label, "counter": counter})
        check(row["root_contract_sha256"] == digest(modules[case["domain"]].root_contract(case)), "root_contract", label)
        if row["status"] in ("PASS", "FAIL"):
            check(label in ends, "terminal_evidence", label)
        if label not in ends:
            root_results.append({"label": label, "status": row["status"], "independent_root": "UNAVAILABLE"})
            continue
        event = ends[label]
        check(event["row"] == row, "terminal_row", label)
        root = independent_root(case, event["state"])
        check(root == row["root"] and root == (row["status"] == "PASS"), "independent_final_grade", label)
        root_results.append({"label": label, "status": row["status"], "independent_root": root})
        for name, content in event.get("artifacts", {}).items():
            file = evidence / "task_artifacts" / label.replace("/", "_") / name
            check(file.is_file() and file.read_text(encoding="utf-8") == content, "saved_artifact_bytes", str(file.relative_to(evidence)))
            artifacts_checked += 1
    before = defaultdict(lambda: {"calls": 0, "tokens": 0})
    for request in requests:
        label = request["label"]
        base = zero if request["role"] == "plan" else base_costs.get(label, zero)
        check(before[label]["tokens"] + base["tokens"] < protocol["trajectory"]["observed_token_stop"], "token_stop", request["number"])
        check(before[label]["calls"] + base["calls"] < protocol["trajectory"]["logical_calls_max"], "call_stop", request["number"])
        before[label]["calls"] += 1
        before[label]["tokens"] += usage_by_request.get(request["number"], 0)

    prompt_pairs = []
    for case in cases.values():
        for display in ("full", "scoped"):
            labels = [f"{case['id']}/{case['condition']}/{display}_{gate}" for gate in ("off", "on")]
            pair = [first_act.get(label) for label in labels]
            if any(e is None for e in pair):
                prompt_pairs.append({"case": case["id"], "display": display, "status": "UNAVAILABLE",
                                     "missing_first_act_labels": [label for label, e in zip(labels, pair) if e is None],
                                     "assigned_statuses": [rows.get(label, {}).get("status", "MISSING_ROW") for label in labels]})
                continue
            left, right = (e["body"] for e in pair)
            equal = canonical(left) == canonical(right)
            check(equal, "within_display_first_prompt_identity", {"case": case["id"], "display": display})
            obs = [json.loads(body["input"].split("Task JSON:\n", 1)[1]) for body in (left, right)]
            changed_fields = [k for k in sorted(set(obs[0]) | set(obs[1])) if obs[0].get(k) != obs[1].get(k)]
            for payload in obs:
                check(not (set(payload) & {"arm", "gate", "display"}), "gate_assignment_not_input_field", {"case": case["id"], "display": display})
            prompt_pairs.append({"case": case["id"], "display": display, "status": "PASS" if equal else "MISMATCH",
                                 "request_numbers": [e["number"] for e in pair],
                                 "canonical_body_sha256": [digest(body) for body in (left, right)],
                                 "canonical_body_exactly_equal": equal, "differing_payload_fields": changed_fields,
                                 "remaining_calls": [payload["remaining_calls"] for payload in obs],
                                 "logical_tokens": [payload["observed_logical_tokens"] for payload in obs]})
    # Recalculate every predeclared paired outcome; task block remains the unit.
    recomputed_pairs = {}
    for left, right in protocol["C"]["primary_contrasts"] + protocol["C"]["free_baseline_contrasts"]:
        key = left + "-" + right
        counts = dict.fromkeys(("wins", "losses", "ties", "unknown"), 0)
        for case in cases.values():
            l = rows.get(f"{case['id']}/{case['condition']}/{left}", {})
            r = rows.get(f"{case['id']}/{case['condition']}/{right}", {})
            ls, rs = l.get("status"), r.get("status")
            decision = "unknown" if ls not in ("PASS", "FAIL") or rs not in ("PASS", "FAIL") else "ties" if ls == rs else "wins" if ls == "PASS" else "losses"
            counts[decision] += 1
        recomputed_pairs[key] = counts
        check(counts == summary.get("pair_summary", {}).get(key), "paired_counts", key)
    price = protocol["price_reference"]
    estimate = round((summary["input_tokens"] * price["standard_input_usd_per_million"] +
                      summary["output_tokens"] * price["standard_output_usd_per_million"]) / 1_000_000, 8)
    check(estimate == summary["estimated_standard_uncached_usd"] and summary["billing_receipt_observed"] is False,
          "cost_estimate", "Observed usage at frozen standard rates; not billed amount")
    return {"review": "PASS" if not failures else "FAIL", "api_requests": 0,
            "method": "Independent request/usage bookkeeping, independently coded root grading, exact initial body comparison and paired-outcome reconstruction; runner.run/audit not called.",
            "limitations": "Internal consistency, not provider attestation or proof no unreported runs. Initial prompt equality does not pair model randomness; later histories can diverge. Unknown/missing outcomes remain unknown.",
            "checks": dict(checks), "failures": failures, "manifest_sha256": digest(manifest),
            "source_files_checked": len(source_hashes), "nested_manifests": nested_manifests,
            "evidence_sha256": {name: hashlib.sha256((evidence / name).read_bytes()).hexdigest() for name in ("manifest.json", "journal.jsonl", "summary.json")},
            "physical": {"requests": len(requests), "responses": len(responses), "errors": len(errors),
                         "unique_response_ids": len(set(ids)), "models": dict(models),
                         "input_tokens": sum(v["input_tokens"] for v in direct.values()),
                         "output_tokens": sum(v["output_tokens"] for v in direct.values()),
                         "unknown_usage_requests": sum(v["unknown_usage_requests"] for v in direct.values()),
                         "requests_by_case": dict(physical_by_case), "estimated_standard_uncached_usd": estimate},
            "assigned": {"rows": len(rows), "status_counts": dict(Counter(r["status"] for r in rows.values())),
                         "shared_plan_requests": len(shared), "logical_calls": sum(r["calls"] for r in rows.values()),
                         "logical_tokens": sum(r["tokens"] for r in rows.values())},
            "independent_root_results": root_results, "task_artifacts_checked": artifacts_checked,
            "recorded_operation_status_counts": dict(operation_statuses),
            "first_act_prompt_pairs": prompt_pairs, "recomputed_pairs": recomputed_pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-origin", choices=("LIVE_OPENAI", "SCRIPTED_TEST_ONLY"), default="LIVE_OPENAI")
    args = parser.parse_args()
    result = review(args.repo.resolve(), args.evidence.resolve(), args.expected_origin)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("review", "failures", "physical", "assigned", "first_act_prompt_pairs") if k in result}, ensure_ascii=False))
    raise SystemExit(0 if result["review"] == "PASS" else 1)


if __name__ == "__main__":
    main()
