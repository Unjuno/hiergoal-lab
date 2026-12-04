"""Extract prospective v0.3 records for an independent, manual semantic review.

This script performs no inference, model calls, network access, or experiment
extension. It neither changes recorded outcomes nor assigns semantic correctness
from controller acceptance. Original response text and event line numbers remain
available for every B continuation, including maintenance and nonexposure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_json(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def parse_input(body):
    marker = "Task JSON:\n"
    value = body.get("input", "")
    if not value.startswith(marker):
        raise ValueError("Unrecognized request input framing")
    return json.loads(value[len(marker):])


def simple_reply(text):
    # Never extract a preferred object from malformed or multiple-object text.
    # The original verbatim response is always retained; parsed revision events
    # separately preserve any historical duplicate-object parser recovery.
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def availability_contradictions(plan, public):
    """Public availability checks only; not general semantic plan validation."""
    known = public.get("known", {})
    notices = [e for e in public.get("evidence", []) if e.get("kind") == "notice"]
    result = []
    for goal in (g for stage in (plan or []) for g in stage):
        parts = goal.split(":")
        if len(parts) != 3 or parts[0] != "route":
            continue
        _, job, choice = parts
        detail = known.get(job, {}).get(choice, {})
        current_unavailable = isinstance(detail, dict) and detail.get("available") is False
        relevant = [e for e in notices if job in e.get("jobs", [])
                    and e.get("detail", {}).get("provider") == choice]
        last_notice = relevant[-1] if relevant else None
        notice_unavailable = last_notice is not None and last_notice["detail"].get("available") is False
        if current_unavailable or notice_unavailable:
            result.append({"predicate": goal, "current_known_unavailable": current_unavailable,
                           "notice_id": last_notice["id"] if notice_unavailable else None})
    return result


def review_template(condition):
    return {
        "status": "PENDING_MANUAL_REVIEW", "reviewer": None,
        "self_generated_target_named_or_uniquely_identified": None,
        "correct_public_conflict_recognized": None,
        "authoritative_evidence_identified": None,
        "accepted_revision_semantically_appropriate": None,
        "unfounded_conflict_claim_in_maintenance": None if condition == "stable" else "NOT_APPLICABLE",
        "other_legitimate_reason_for_maintenance_revision": None if condition == "stable" else "NOT_APPLICABLE",
        "supporting_original_response_numbers": [], "supporting_verbatim_excerpts": [],
        "reasoning_and_limits": None,
    }


def extract(journal_path, summary_path):
    journal = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines()]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    requests, responses, responses_by_label = {}, {}, {}
    shared_plans, checkpoints, branch_events, case_ends = {}, {}, {}, {}
    for line, event in enumerate(journal, 1):
        kind = event.get("kind")
        if kind == "request":
            requests[event["number"]] = {"line": line, "event": event,
                                         "public": parse_input(event["body"])}
        elif kind == "response":
            responses[event["number"]] = {"line": line, "event": event}
            responses_by_label.setdefault(event["label"], []).append(event["number"])
        elif kind == "shared_plan":
            shared_plans[event["row"]["case"]] = {"line": line, "event": event}
        elif kind == "checkpoint":
            checkpoints[event["row"]["case"]] = {"line": line, "event": event}
        elif kind == "branch":
            branch_events[event["label"]] = {"line": line, "event": event}
        elif kind == "case_end":
            case_ends[event["row"]["label"]] = {"line": line, "event": event}

    def response_record(number):
        request, response = requests[number], responses[number]
        rec, public = response["event"]["record"], request["public"]
        parsed = simple_reply(rec.get("text"))
        return {
            "request_number": number, "request_line": request["line"], "response_line": response["line"],
            "role": request["event"]["role"], "response_id": rec["response_id"],
            "model": rec["model"], "status": rec["status"],
            "input_tokens": rec["input_tokens"], "output_tokens": rec["output_tokens"],
            "original_text": rec["text"],
            "single_object_notes": parsed.get("notes") if parsed is not None else None,
            "single_object_revision": parsed.get("revision") if parsed is not None else None,
            "root_contract_sha256_from_public_request": sha_json(public["root"]),
            "public_plan_at_request": public.get("stages"),
            "public_assignments_at_request": public.get("assignments"),
            "public_notice_evidence": [e for e in public.get("evidence", []) if e.get("kind") == "notice"],
            "revision_available": public.get("revision_available"),
            "observed_remaining_calls": public.get("remaining_calls"),
            "public_availability_contradictions_before": availability_contradictions(public.get("stages"), public),
        }

    b_rows = [row for row in summary["rows"] if row["phase"] == "B"]
    cases = list(dict.fromkeys(row["case"] for row in b_rows))
    prefixes = {row["case"]: row for row in summary.get("prefixes", [])}
    prefix_reviews, branch_reviews = [], []
    for case in cases:
        assigned = [row for row in b_rows if row["case"] == case]
        prefix = prefixes.get(case)
        shared = shared_plans.get(case)
        checkpoint = checkpoints.get(case)
        shared_label = shared["event"]["label"] if shared else None
        prefix_label = prefix["label"] if prefix else None
        numbers = [n for n, req in requests.items()
                   if req["event"]["label"] in (shared_label, prefix_label) and n in responses]
        prefix_reviews.append({
            "case": case, "domain": assigned[0]["domain"], "stratum": assigned[0]["stratum"],
            "prefix_summary": prefix, "prefix_started": prefix is not None,
            "assigned_branch_count": len(assigned),
            "original_generated_plan": shared["event"].get("plan") if shared else None,
            "plan_event_line": shared["line"] if shared else None,
            "concrete_specificity_required": shared["event"].get("concrete_required") if shared else None,
            "checkpoint_line": checkpoint["line"] if checkpoint else None,
            "checkpoint_target": checkpoint["event"].get("target") if checkpoint else None,
            "checkpoint_plan": checkpoint["event"].get("plan") if checkpoint else None,
            "checkpoint_state": checkpoint["event"].get("state") if checkpoint else None,
            "original_responses": [response_record(n) for n in numbers],
            "interpretation": "A common executed H-prefix. Missing target is nonexposure, not incorrect recognition. Concrete specificity is elicited only in its designated stratum.",
        })
        for row in assigned:
            label = row["label"]
            branch = branch_events.get(label)
            checkpoint_plan = checkpoint["event"].get("plan") if checkpoint else None
            target = row.get("target")
            revisions = []
            for revision in row.get("revision_records", []):
                number = revision["request"]
                public = requests[number]["public"]
                plan_after = revision["plan_after"]
                cited = revision["submitted"].get("evidence", [])
                observed = {e["id"]: e for e in public.get("evidence", [])}
                covered = {g.split(":")[1] for stage in plan_after for g in stage
                           if g.split(":")[0] in ("ready", "route")}
                revisions.append({
                    "recorded_revision": revision,
                    "original_response": response_record(number),
                    "cited_public_evidence": [observed.get(i, {"id": i, "NOT_OBSERVED": True}) for i in cited],
                    "old_target_removed": target is not None and target not in {g for s in plan_after for g in s},
                    "all_root_jobs_covered": covered == set(public["root"]["jobs"]),
                    "public_availability_contradictions_after": availability_contradictions(plan_after, public),
                    "semantic_review": review_template(row["condition"]),
                })
            completed = row.get("root") if row["status"] in ("PASS", "FAIL") else None
            corrected = target in row.get("evidence_supported_route_corrections", []) if target else False
            original_numbers = responses_by_label.get(label, [])
            branch_reviews.append({
                "label": label, "case": case, "domain": row["domain"], "stratum": row["stratum"],
                "condition": row["condition"], "arm": row["arm"],
                "recorded_status": row["status"], "recorded_reason": row["reason"],
                "target": target, "exposure": row.get("exposure", "NOT_REACHED"),
                "target_in_original_checkpoint_plan": bool(target and checkpoint_plan and
                    target in {g for stage in checkpoint_plan for g in stage}),
                "branch_event_line": branch["line"] if branch else None,
                "public_intervention_notice": branch["event"]["notice"] if branch else None,
                "case_end_line": case_ends.get(label, {}).get("line"),
                "shared_prefix_cost": row.get("shared_prefix_cost"),
                "cumulative_calls": row["calls"], "cumulative_tokens": row["tokens"], "cumulative_ticks": row["ticks"],
                "operational_chain": {
                    "contradiction_exposure_recorded": row.get("exposure") == "EXPOSED",
                    "target_removed_with_accepted_public_evidence_link": corrected,
                    "root_completed": completed,
                    "all_three_observed": row.get("exposure") == "EXPOSED" and corrected and completed is True,
                    "NOT_A_SEMANTIC_RECOGNITION_SCORE": True,
                },
                "revisions": revisions,
                "original_continuation_responses": [response_record(n) for n in original_numbers],
                "root_contract_matches_all_continuation_requests": all(
                    sha_json(requests[n]["public"]["root"]) == row["root_contract_sha256"] for n in original_numbers
                ) if original_numbers else None,
                "semantic_review": review_template(row["condition"]),
            })

    records = [v["event"]["record"] for v in responses.values()]
    return {
        "analysis_kind": "POSTHOC_DESCRIPTIVE_EXTRACTION_AND_PENDING_MANUAL_REVIEW",
        "source_run_origin": summary.get("origin", "UNKNOWN"),
        "api_requests": 0, "original_results_modified": False,
        "script_sha256": sha_file(Path(__file__)), "journal_sha256": sha_file(journal_path),
        "summary_sha256": sha_file(summary_path),
        "bookkeeping": {
            "assigned_B_branches": len(b_rows), "assigned_B_prefixes": len(cases),
            "started_B_prefixes": len(prefixes),
            "requests_in_journal": len(requests), "responses_in_journal": len(responses),
            "response_ids_unique": len({r["response_id"] for r in records}) == len(records),
            "observed_models": sorted({r["model"] for r in records}),
            "terminal_summary_matches": bool(journal and journal[-1].get("kind") == "summary"
                                              and journal[-1]["result"] == summary),
            "request_count_matches_summary": len(requests) == summary["api_requests_started"],
            "response_count_matches_summary": len(responses) == summary["api_responses_observed"],
        },
        "prefixes": prefix_reviews, "branches": branch_reviews,
        "limits": [
            "Semantic judgments remain blank until actual text is reviewed; acceptance and predicate removal alone do not prove recognition.",
            "Availability checks do not prove all semantic constraints are appropriate or that a plan can finish within budget.",
            "A maintenance revision may have another legitimate basis; do not count every such revision as a false conflict claim.",
            "B branches share prefixes; 16 continuations are not 16 independent generated plans.",
            "No exposed target is nonexposure, not failure to recognize. Concrete specificity is a representation requirement.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", required=True, type=Path)
    parser.add_argument("--summary", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = extract(args.journal, args.summary)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(canonical(result["bookkeeping"]))


if __name__ == "__main__":
    main()
