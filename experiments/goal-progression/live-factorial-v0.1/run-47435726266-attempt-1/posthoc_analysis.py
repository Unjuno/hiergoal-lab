"""Descriptive accounting of a completed frozen factorial run; no API calls."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median


def span(values):
    return {"median": median(values), "min": min(values), "max": max(values)} if values else None


def analyze(folder):
    summary = json.loads((folder / "summary.json").read_text())
    events = [json.loads(line) for line in (folder / "journal.jsonl").read_text().splitlines()]
    manifest = json.loads((folder / "manifest.json").read_text())
    responses = [e for e in events if e["kind"] == "response"]
    requests = [e for e in events if e["kind"] == "request"]
    plans = [e for e in events if e["kind"] == "shared_plan"]
    first_actions = {}
    for event in requests:
        if event["role"] == "act":
            first_actions.setdefault(event["label"], event["body"])
    actual_display_checks = []
    by_case_arm = {(r["case"], r["arm"]): r for r in summary["rows"]}
    for case in manifest["cases"]:
        for gate in ("off", "on"):
            left = first_actions.get(by_case_arm[case["id"], "full_"+gate]["label"])
            right = first_actions.get(by_case_arm[case["id"], "scoped_"+gate]["label"])
            if left is None or right is None:
                actual_display_checks.append({"case": case["id"], "gate": gate, "check": "UNAVAILABLE"})
                continue
            lp = json.loads(left["input"].split("Task JSON:\n", 1)[1])
            rp = json.loads(right["input"].split("Task JSON:\n", 1)[1])
            suggestions = [lp.pop("suggested_actions"), rp.pop("suggested_actions")]
            remaining = {k: v for k, v in left.items() if k != "input"} == {k: v for k, v in right.items() if k != "input"}
            assert lp == rp and remaining
            actual_display_checks.append({"case": case["id"], "gate": gate, "check": "PASS",
                "only_suggested_actions_may_differ": True,
                "suggestions_differ": suggestions[0] != suggestions[1],
                "full_count": len(suggestions[0]), "scoped_count": len(suggestions[1])})
    arms = {}
    for arm in manifest["arms"]:
        rows = [r for r in summary["rows"] if r["arm"] == arm]
        arms[arm] = {"assigned": len(rows), "outcomes": dict(Counter(r["status"] for r in rows)),
                     "all_assigned_resources": {key: {**span([r[key] for r in rows]), "total": sum(r[key] for r in rows)}
                        for key in ("calls", "tokens", "ticks", "scope_rejections", "physical_rejections", "format_errors")}}
    row_keys = ("case", "domain", "condition", "arm", "status", "reason", "calls", "tokens", "ticks",
                "scope_rejections", "physical_rejections", "format_errors", "stage_transitions",
                "stage_reopenings", "redundant_actions", "root", "initial_plan", "final_plan")
    standard = (sum(e["record"]["input_tokens"] for e in responses) * .10 +
                sum(e["record"]["output_tokens"] for e in responses) * .50) / 1_000_000
    result = {
        "analysis_kind": "POSTHOC_DESCRIPTIVE_NO_NEW_MODEL_REQUESTS",
        "api_requests_during_analysis": 0,
        "assigned_rows": len(summary["rows"]),
        "outcomes": dict(Counter(r["status"] for r in summary["rows"])),
        "physical_requests": len(requests), "completed_response_records": len(responses),
        "input_tokens": sum(e["record"]["input_tokens"] for e in responses),
        "output_tokens": sum(e["record"]["output_tokens"] for e in responses),
        "logical_requests_sum": sum(r["calls"] for r in summary["rows"]),
        "logical_tokens_sum": sum(r["tokens"] for r in summary["rows"]),
        "shared_plans": [{"label": e["label"], "plan": e["plan"], "status": e["row"]["status"],
                           "reason": e["row"]["reason"], "calls": e["row"]["calls"], "tokens": e["row"]["tokens"]}
                          for e in plans],
        "actual_first_display_checks": actual_display_checks,
        "arms": arms,
        "rows": [{k: r.get(k) for k in row_keys} for r in summary["rows"]],
        "paired": summary["paired"], "pair_summary": summary["pair_summary"],
        "response_elapsed_seconds": span([e["record"]["elapsed_seconds"] for e in responses
                                          if "elapsed_seconds" in e["record"]]),
        "elapsed_definition": "Recorded wall time per HTTP request; includes network and service time, not model compute alone.",
        "execution_conditions": json.loads((folder / "execution.json").read_text()),
        "estimated_standard_uncached_usd": standard,
        "rate_source": manifest["protocol"]["price_reference"], "actual_billing_observed": False,
        "method": "Report every preassigned row and paired block, not independent-response inference. No efficacy p-value or posthoc superiority cutoff.",
        "raw_sha256": {name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
                       for name in ("manifest.json", "journal.jsonl", "summary.json", "execution.json", "audit.json")},
    }
    result["observed_tokens"] = result["input_tokens"] + result["output_tokens"]
    assert result["physical_requests"] == summary["api_requests_started"]
    assert result["observed_tokens"] == summary["observed_tokens"]
    assert result["logical_requests_sum"] == result["physical_requests"] + 3 * sum(e["row"]["calls"] for e in plans)
    assert result["logical_tokens_sum"] == result["observed_tokens"] + 3 * sum(e["row"]["tokens"] for e in plans)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = analyze(args.evidence)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("outcomes", "physical_requests", "observed_tokens", "logical_requests_sum", "logical_tokens_sum", "estimated_standard_uncached_usd")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
