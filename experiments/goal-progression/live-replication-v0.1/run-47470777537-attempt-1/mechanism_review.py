#!/usr/bin/env python3
"""Offline, post hoc descriptive process review of replication-v0.1 evidence.

Usage: python replication_mechanism_review.py --evidence-dir LIVE_DIRECTORY --output REVIEW.json

Reads the frozen manifest, assignments, summaries and per-case journals. It does
not import the experiment runner, construct an API client, infer additional
endpoints, or change any observed outcome. Plain and gzip-compressed inputs are
accepted. The output is a descriptive companion to the separate primary analysis.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import statistics


ARMS = ("F", "full_off", "scoped_off")
ROW_METRICS = (
    "calls", "tokens", "ticks", "unknown_usage_requests", "format_errors",
    "duplicate_recoveries", "revision_attempts", "revisions", "scope_rejections",
    "physical_rejections", "stage_transitions", "stage_reopenings",
    "invalidated_assignments", "observation_boundaries", "redundant_actions",
    "incomplete_model_responses",
)
PROCESS_COUNTS = (
    "action_requests", "action_responses", "action_api_errors", "processed_batches",
    "proposed_actions_in_processed_batches", "attempted_operations", "executed_operations",
    "physical_reject_operations", "scope_reject_operations", "redundant_operations",
    "wait_operations", "revision_operations", "stage_transition_operations",
    "stage_reopening_operations", "discarded_suffix_actions", "notice_operations",
    "outside_visible_suggestions_attempted", "outside_visible_suggestions_executed",
    "outside_visible_suggestions_discarded", "operations_with_unobserved_suggestions",
    "request_denials", "format_rejected_responses", "incomplete_response_events",
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def distribution(values):
    """Median/range and totals; missing values remain explicitly counted."""
    values = list(values)
    valid = [v for v in values if type(v) in (int, float)]
    return {
        "n": len(valid), "missing": len(values) - len(valid),
        "sum": sum(valid) if valid else None,
        "min": min(valid) if valid else None,
        "median": statistics.median(valid) if valid else None,
        "max": max(valid) if valid else None,
        "mean": statistics.mean(valid) if valid else None,
    }


def count(values):
    return dict(sorted(Counter(str(value) for value in values).items()))


class Evidence:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.files = {}
        self.issues = []

    def read(self, relative, *, required=False):
        path = self.root / relative
        if not path.is_file():
            path = Path(str(path) + ".gz")
        if not path.is_file():
            if required:
                raise FileNotFoundError(str(self.root / relative))
            return None
        raw = path.read_bytes()
        content = gzip.decompress(raw) if path.suffix == ".gz" else raw
        self.files[str(path.relative_to(self.root))] = {
            "file_sha256": sha(raw), "decoded_sha256": sha(content), "bytes": len(raw),
        }
        return content.decode("utf-8")

    def json(self, relative, *, required=False):
        text = self.read(relative, required=required)
        return None if text is None else json.loads(text)

    def journal(self, relative):
        text = self.read(relative)
        if text is None:
            return None
        lines, events = text.splitlines(), []
        for number, line in enumerate(lines, 1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if number == len(lines):
                    self.issues.append({"file": relative, "line": number,
                                        "issue": "Unparseable final journal line; retained file hash, excluded incomplete record."})
                    break
                raise ValueError(f"Malformed journal before its tail: {relative}:{number}") from None
            if not isinstance(event, dict):
                raise ValueError(f"Non-object journal event: {relative}:{number}")
            events.append((number, event))
        return events


def empty_process(journal_present):
    return {
        "journal_present": journal_present,
        **{name: 0 for name in PROCESS_COUNTS},
        "batch_stop_reasons": Counter(), "response_status_counts": Counter(),
        "physical_rejection_reasons": Counter(), "operation_status_counts": Counter(),
        "operation_names": Counter(), "parse_modes": Counter(),
        "attempted_operations_per_observed_action_response": [],
        "executed_operations_per_observed_action_response": [],
        "proposed_actions_per_processed_batch": [],
        "discarded_actions_per_processed_batch": [],
        "visible_suggestion_sizes_per_action_request": [],
        "initial_display": None, "outside_visible_suggestions_examples": [],
    }


def scan_case(case, events, evidence):
    case_id = case["id"]
    processes = {arm: empty_process(events is not None) for arm in ARMS}
    requests, latest, shared_events, ended = {}, {}, [], {}
    origins = set()
    shared_requests, shared_responses, shared_errors = 0, 0, 0
    for line, event in events or []:
        kind, label = event.get("kind"), event.get("label", "")
        arm = label.rsplit("/", 1)[-1]
        process = processes.get(arm)
        if kind == "begin":
            origins.add(event.get("origin", "UNOBSERVED"))
        elif kind == "shared_plan":
            shared_events.append((line, event))
        elif kind == "case_end":
            row = event["row"]
            ended[row["arm"]] = row
        elif kind == "request":
            role, number = event["role"], event["number"]
            if number in requests:
                raise ValueError(f"Duplicate case request number: {case_id}:{number}")
            try:
                body = event["body"]
                if not body["input"].startswith("Task JSON:\n"):
                    raise ValueError("Unexpected payload prefix")
                payload = json.loads(body["input"].split("Task JSON:\n", 1)[1])
            except (ValueError, KeyError, TypeError):
                evidence.issues.append({"case": case_id, "line": line, "issue": "Request payload unavailable for display-membership analysis."})
                payload = {}
            suggested = payload.get("suggested_actions")
            request = {"role": role, "arm": arm, "line": line, "number": number,
                       "suggested": set(suggested) if isinstance(suggested, list) and all(isinstance(a, str) for a in suggested) else None,
                       "attempted": 0, "executed": 0, "transition_seen": False, "responded": False}
            requests[number] = request
            latest[label] = request
            if role == "plan":
                shared_requests += 1
            elif role == "act" and process is not None:
                process["action_requests"] += 1
                process["visible_suggestion_sizes_per_action_request"].append(len(suggested) if request["suggested"] is not None else None)
                physical = payload.get("physical_actions")
                display = {
                    "request_line": line, "request_number": number,
                    "physical_action_count": len(physical) if isinstance(physical, list) else None,
                    "suggested_action_count": len(suggested) if request["suggested"] is not None else None,
                    "suggested_unique_count": len(request["suggested"]) if request["suggested"] is not None else None,
                    "active_stage": payload.get("active_stage"),
                    "payload_without_suggestions_sha256": sha(canonical({k: v for k, v in payload.items() if k != "suggested_actions"}).encode()),
                }
                if process["initial_display"] is None:
                    process["initial_display"] = display
        elif kind in ("response", "error", "parse"):
            request = requests.get(event.get("number"))
            if request is None:
                evidence.issues.append({"case": case_id, "line": line, "issue": "Response/error/parse without a recorded request."})
                continue
            if request["role"] == "plan":
                shared_responses += int(kind == "response")
                shared_errors += int(kind == "error")
                continue
            process = processes[request["arm"]]
            if kind == "response":
                request["responded"] = True
                process["action_responses"] += 1
                process["response_status_counts"][event["record"].get("status", "UNOBSERVED")] += 1
            elif kind == "error":
                process["action_api_errors"] += 1
            else:
                process["parse_modes"][event.get("mode", "UNOBSERVED")] += 1
        elif process is not None and kind == "transition":
            request = latest.get(label)
            if request is None or request["role"] != "act":
                raise ValueError(f"Transition without preceding action request: {case_id}:{line}")
            if request["transition_seen"]:
                raise ValueError(f"Multiple transitions for one response: {case_id}:{line}")
            request["transition_seen"] = True
            operations, discarded = event["events"], event.get("discarded_suffix", [])
            request["attempted"] = len(operations)
            request["executed"] = sum(op.get("status") == "executed" for op in operations)
            process["processed_batches"] += 1
            process["proposed_actions_in_processed_batches"] += len(operations) + len(discarded)
            process["proposed_actions_per_processed_batch"].append(len(operations) + len(discarded))
            process["discarded_actions_per_processed_batch"].append(len(discarded))
            process["discarded_suffix_actions"] += len(discarded)
            process["batch_stop_reasons"][event.get("batch_stop") or "batch_exhausted"] += 1
            process["attempted_operations"] += len(operations)
            process["executed_operations"] += request["executed"]
            if request["suggested"] is not None:
                process["outside_visible_suggestions_discarded"] += sum(a not in request["suggested"] for a in discarded)
            for index, operation in enumerate(operations):
                action, status = operation["action"], operation["status"]
                process["operation_status_counts"][status] += 1
                process["operation_names"][action.split(":", 1)[0]] += 1
                process["physical_reject_operations"] += int(status == "physical_reject")
                process["scope_reject_operations"] += int(status == "scope_reject")
                process["redundant_operations"] += int(bool(operation.get("redundant")))
                process["wait_operations"] += int(action == "wait")
                process["revision_operations"] += int(action == "revise")
                process["notice_operations"] += int(bool(operation.get("notice")))
                before, after = operation.get("stage_before"), operation.get("stage_after")
                process["stage_transition_operations"] += int(before is not None and before != after)
                has_plan = event.get("public_state", {}).get("stages") is not None
                process["stage_reopening_operations"] += int(action != "revise" and after is not None and
                                                              (before is None or after < before) and has_plan)
                if status == "physical_reject":
                    process["physical_rejection_reasons"][operation.get("reason", "UNOBSERVED")] += 1
                if request["suggested"] is None:
                    process["operations_with_unobserved_suggestions"] += 1
                elif action not in request["suggested"]:
                    process["outside_visible_suggestions_attempted"] += 1
                    process["outside_visible_suggestions_executed"] += int(status == "executed")
                    if len(process["outside_visible_suggestions_examples"]) < 5:
                        process["outside_visible_suggestions_examples"].append({
                            "request_line": request["line"], "transition_line": line,
                            "operation_position_in_batch": index + 1, "action": action,
                            "status": status, "stage_before": before, "stage_after": after,
                        })
        elif process is not None:
            target = {"request_not_started": "request_denials", "format_reject": "format_rejected_responses",
                      "incomplete_model_response": "incomplete_response_events"}.get(kind)
            if target:
                process[target] += 1
    for request in requests.values():
        if request["role"] == "act" and request["responded"]:
            process = processes[request["arm"]]
            process["attempted_operations_per_observed_action_response"].append(request["attempted"])
            process["executed_operations_per_observed_action_response"].append(request["executed"])
    if len(shared_events) > 1:
        evidence.issues.append({"case": case_id, "issue": "Multiple shared-plan terminal records."})
    shared = shared_events[-1][1] if shared_events else None
    shared_row = shared.get("row", {}) if shared else {}
    plan = shared.get("plan") if shared else None
    plan_record = {
        "case": case_id, "domain": case["domain"], "condition": case["condition"],
        "journal_present": events is not None, "record_present": shared is not None,
        "status": shared_row.get("status", "UNOBSERVED"),
        "reason": shared_row.get("reason", "shared_plan_terminal_record_missing"),
        "plan_valid": True if plan is not None else (False if shared_row.get("status") == "FAIL" else None),
        "parse_mode": shared.get("parse_mode", "UNOBSERVED") if shared else "UNOBSERVED",
        "stage_count": len(plan) if isinstance(plan, list) else None,
        "predicate_count": sum(map(len, plan)) if isinstance(plan, list) else None,
        "calls": shared_row.get("calls"), "tokens": shared_row.get("tokens"),
        "physical_requests": shared_requests, "physical_responses": shared_responses,
        "api_errors": shared_errors, "journal_line": shared_events[-1][0] if shared_events else None,
    }
    return processes, plan_record, ended, origins


def group_summary(rows, key):
    all_known = [r for r in rows if r["outcome_record_present"]]
    attempted = [r for r in all_known if (r["recorded"].get("calls") or 0) > 0]
    observed = [r for r in rows if r["process"]["journal_present"]]
    reason_by_status = defaultdict(Counter)
    for row in rows:
        reason_by_status[row["recorded"]["status"]][row["recorded"].get("reason", "UNOBSERVED")] += 1
    metrics = {}
    for name in ROW_METRICS:
        metrics[name] = {
            "all_assigned_recorded_values": distribution(r["recorded"].get(name) for r in rows),
            "rows_with_outcome_record": distribution(r["recorded"].get(name) for r in all_known),
            "attempted_rows_with_outcome_record": distribution(r["recorded"].get(name) for r in attempted),
        }
    totals = {name: sum(r["process"][name] for r in observed) for name in PROCESS_COUNTS}
    batch_stats = {
        name: distribution(value for r in observed for value in r["process"][name])
        for name in ("attempted_operations_per_observed_action_response",
                     "executed_operations_per_observed_action_response", "proposed_actions_per_processed_batch",
                     "discarded_actions_per_processed_batch", "visible_suggestion_sizes_per_action_request")
    }
    counters = {}
    for name in ("batch_stop_reasons", "response_status_counts", "physical_rejection_reasons",
                 "operation_status_counts", "operation_names", "parse_modes"):
        values = Counter()
        for row in observed:
            values.update(row["process"][name])
        counters[name] = dict(sorted(values.items()))
    return {
        **key, "assigned_rows": len(rows), "rows_with_outcome_record": len(all_known),
        "attempted_rows_with_outcome_record": len(attempted), "rows_with_journal": len(observed),
        "recorded_status_counts": count(r["recorded"]["status"] for r in rows),
        "outcome_source_counts": count(r["outcome_source"] for r in rows),
        "reasons_by_recorded_status": {k: dict(sorted(v.items())) for k, v in sorted(reason_by_status.items())},
        "recorded_metric_distributions": metrics, "observed_process_totals": totals,
        "batch_distributions": batch_stats, **counters,
    }


def grouped(rows, fields):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[field] for field in fields)].append(row)
    return [group_summary(items, dict(zip(fields, key))) for key, items in sorted(groups.items())]


def analyze(evidence_dir):
    evidence = Evidence(evidence_dir)
    manifest = evidence.json("manifest.json", required=True)
    assignments = evidence.json("assignments.json", required=True)
    aggregate = evidence.json("summary.json")
    cases = manifest["cases"]
    if manifest["arms"] != list(ARMS) or len(cases) != 160 or len(assignments) != 480:
        raise ValueError("This descriptive script requires the replication-v0.1 160-case, three-arm assignment.")
    original = {r["label"]: r for r in assignments}
    global_rows = {r["label"]: r for r in aggregate.get("rows", [])} if aggregate else {}
    duplicate_assignments = len(original) != len(assignments)
    duplicate_global_rows = aggregate is not None and len(global_rows) != len(aggregate.get("rows", []))
    if duplicate_assignments or duplicate_global_rows:
        raise ValueError("Duplicate assigned or aggregate row labels")
    if set(global_rows) - set(original):
        raise ValueError("Unassigned row labels in aggregate summary")
    trajectories, plans, displays, origins = [], [], [], set()
    if aggregate:
        origins.add(aggregate.get("origin", "UNOBSERVED"))
    for case in cases:
        folder = f"cases/{case['id']}"
        events = evidence.journal(folder + "/journal.jsonl")
        case_summary = evidence.json(folder + "/summary.json")
        local_rows = {r["label"]: r for r in case_summary.get("rows", [])} if case_summary else {}
        processes, shared, ended, case_origins = scan_case(case, events, evidence)
        origins.update(case_origins)
        plans.append(shared)
        for arm in ARMS:
            label = f"{case['id']}/{case['condition']}/{arm}"
            if label not in original:
                raise ValueError(f"Missing assigned row: {label}")
            if label in global_rows:
                row, source = global_rows[label], "aggregate_summary"
            elif label in local_rows:
                row, source = local_rows[label], "case_summary"
            elif arm in ended:
                row, source = ended[arm], "terminal_case_end"
            else:
                row, source = original[label], "assignment_only_not_an_observed_final_outcome"
            for alternative in (local_rows.get(label), ended.get(arm)):
                if alternative is not None and alternative != row:
                    evidence.issues.append({"case": case["id"], "arm": arm, "issue": "Recorded row sources disagree; summary row retained, no reclassification."})
            process = processes[arm]
            if arm in ended and events is not None:
                for metric, field in (("physical_rejections", "physical_reject_operations"),
                                      ("scope_rejections", "scope_reject_operations"),
                                      ("redundant_actions", "redundant_operations"),
                                      ("stage_transitions", "stage_transition_operations"),
                                      ("stage_reopenings", "stage_reopening_operations")):
                    if row.get(metric) != process[field]:
                        evidence.issues.append({"case": case["id"], "arm": arm, "metric": metric,
                                                "recorded": row.get(metric), "journal_derived": process[field],
                                                "issue": "Recorded versus journal-derived counter mismatch."})
            trajectories.append({"case": case["id"], "domain": case["domain"], "condition": case["condition"],
                                 "arm": arm, "label": label, "outcome_source": source,
                                 "outcome_record_present": source != "assignment_only_not_an_observed_final_outcome",
                                 "recorded": {k: row.get(k) for k in ("status", "reason", "root", *ROW_METRICS)},
                                 "process": process})
        full, scoped = processes["full_off"]["initial_display"], processes["scoped_off"]["initial_display"]
        displays.append({
            "case": case["id"], "domain": case["domain"], "condition": case["condition"],
            "shared_plan_valid": shared["plan_valid"], "full": full, "scoped": scoped,
            "both_first_action_requests_observed": full is not None and scoped is not None,
            "other_payload_fields_identical": full["payload_without_suggestions_sha256"] == scoped["payload_without_suggestions_sha256"] if full and scoped else None,
            "full_minus_scoped_suggestions": full["suggested_action_count"] - scoped["suggested_action_count"]
                if full and scoped and full["suggested_action_count"] is not None and scoped["suggested_action_count"] is not None else None,
        })
    plan_groups = []
    for domain in ("allocation", "artifact"):
        for condition in ("stable", "change"):
            items = [p for p in plans if p["domain"] == domain and p["condition"] == condition]
            plan_groups.append({"domain": domain, "condition": condition, "assigned_case_blocks": len(items),
                                "recorded_status_counts": count(p["status"] for p in items),
                                "reason_counts": count(p["reason"] for p in items),
                                "parse_mode_counts": count(p["parse_mode"] for p in items),
                                "valid_plans": sum(p["plan_valid"] is True for p in items),
                                "invalid_plans": sum(p["plan_valid"] is False for p in items),
                                "validity_unresolved": sum(p["plan_valid"] is None for p in items),
                                "unobserved_plan_terminal_records": sum(not p["record_present"] for p in items),
                                "stage_count_among_valid_plans": distribution(p["stage_count"] for p in items if p["plan_valid"]),
                                "tokens_per_observed_plan_record": distribution(p["tokens"] for p in items if p["record_present"])})
    display_groups = []
    for domain in ("allocation", "artifact"):
        items = [p for p in displays if p["domain"] == domain]
        paired = [p for p in items if p["both_first_action_requests_observed"]]
        display_groups.append({"domain": domain, "assigned_case_blocks": len(items), "both_displays_observed": len(paired),
                               "other_payload_fields_identical": sum(p["other_payload_fields_identical"] is True for p in paired),
                               "full_initial_suggestions": distribution(p["full"]["suggested_action_count"] if p["full"] else None for p in items),
                               "scoped_initial_suggestions": distribution(p["scoped"]["suggested_action_count"] if p["scoped"] else None for p in items),
                               "full_minus_scoped_suggestions": distribution(p["full_minus_scoped_suggestions"] for p in paired)})
    return {
        "analysis_type": "POST_HOC_DESCRIPTIVE_PROCESS_REVIEW_NOT_AN_ADDITIONAL_INFERENTIAL_ENDPOINT",
        "api_requests": 0, "outcomes_reclassified": False, "causal_effects_inferred": False,
        "source": {"evidence_dir": str(evidence.root), "origin_labels": sorted(origins),
                   "schedule_completed": aggregate.get("schedule_completed") if aggregate else None,
                   "recorded_global_stop": aggregate.get("stop") if aggregate else None,
                   "manifest_decoded_sha256": evidence.files[next(k for k in evidence.files if k in ("manifest.json", "manifest.json.gz"))]["decoded_sha256"]},
        "definitions": {
            "outcomes": "Reported row statuses and reasons are copied unchanged. Assignment-only NOT_RUN records are not final outcomes.",
            "counts": "Shared plan is one physical request per case, logically charged to both advice arms. Summing row calls/tokens therefore double-counts the shared physical plan.",
            "scope": "All three assigned arms have the hierarchical execution gate off. Zero scope rejections and zero revisions are design checks, not estimated treatment effects.",
            "outside_visible_suggestions": "Membership is compared with the exact list visible in the preceding action request. Later operations in one batch may change stages; this does not measure recomputed intermediate scope.",
            "operations": "Attempted operations include physical/scope rejection events; executed_operations counts only status executed. Discarded suffixes never execute. Wait is counted separately and excluded from the frozen redundant flag.",
            "batching": "Operations per action response includes zero-operation observed responses, including incomplete or format-rejected responses. API errors lacking a response are separate. Proposed batch sizes describe processed transition batches only.",
            "initial_displays": "Sizes are observed in the first action request of each arm. A missing action request is missing evidence, not a zero-size display.",
            "distributions": "All-assigned values include recorded NOT_RUN zeros; attempted/outcome-record views have explicit denominators. Observed tokens are logical token counts, not a billing receipt.",
            "interpretation": "All process comparisons are descriptive and post hoc. No success-only causal contrasts, extra hypothesis tests, claims of mediation, repairs, counterfactual successes, or changes to the primary decision are made.",
            "missing_evidence": "Journal-derived totals cover recorded journal prefixes. Missing and truncated records are reported; lower observed process counts are not evidence of absent behavior.",
        },
        "overall": group_summary(trajectories, {}),
        "by_domain_arm_condition": grouped(trajectories, ("domain", "arm", "condition")),
        "by_domain_arm": grouped(trajectories, ("domain", "arm")),
        "shared_plan_review": {"groups": plan_groups, "cases": plans},
        "initial_display_review": {"groups": display_groups, "cases": displays},
        "trajectories": trajectories, "consistency_issues": evidence.issues,
        "input_files": evidence.files,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = analyze(args.evidence_dir)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
        print(canonical({"output": str(args.output.resolve()), "analysis_type": report["analysis_type"],
                         "api_requests": 0, "assigned_rows": report["overall"]["assigned_rows"],
                         "rows_with_outcome_record": report["overall"]["rows_with_outcome_record"],
                         "recorded_status_counts": report["overall"]["recorded_status_counts"],
                         "consistency_issues": len(report["consistency_issues"])}))
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
