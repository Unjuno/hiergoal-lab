"""Export readable tables from original replication evidence without new inference."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import median


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fields})


def export(evidence, destination):
    destination.mkdir(parents=True, exist_ok=True)
    summary = json.loads((evidence / "summary.json").read_text(encoding="utf-8"))
    rows = summary["rows"]
    trial_fields = ["case", "replication_index", "domain", "condition", "sampling_group", "arm", "status",
                    "reason", "root", "calls", "tokens", "ticks", "shared_plan_calls", "shared_plan_tokens",
                    "incomplete_model_responses", "unknown_usage_requests", "format_errors",
                    "physical_rejections", "scope_rejections", "redundant_actions", "stage_reopenings", "revisions"]
    trials = []
    for row in rows:
        shared = row.get("shared_plan_cost") or {}
        trials.append({**row, "shared_plan_calls": shared.get("calls", 0),
                       "shared_plan_tokens": shared.get("tokens", 0)})
    write_csv(destination / "trials.csv", trial_fields, trials)
    contrasts = []
    for key, comparison in summary["analysis"]["primary"]["comparisons"].items():
        interval = comparison["risk_difference_interval"] or {}
        contrasts.append({"comparison": key, **comparison, "interval_lower": interval.get("lower"),
                          "interval_upper": interval.get("upper")})
    write_csv(destination / "primary_contrasts.csv",
              ["comparison", "assigned_expected_pairs", "observed_complete_pairs", "wins", "losses", "ties",
               "unresolved_pairs", "risk_difference", "interval_lower", "interval_upper", "one_sided_exact_p",
               "decision", "true_difference_at_least_15pp_supported"], contrasts)
    resources, conditions = [], []
    for domain in ("allocation", "artifact"):
        for arm in ("F", "full_off", "scoped_off"):
            selected = [row for row in rows if row["domain"] == domain and row["arm"] == arm]
            item = {"domain": domain, "arm": arm, "assigned": len(selected)}
            for status in ("PASS", "FAIL", "UNCERTAIN", "NOT_RUN"):
                item[status] = sum(row["status"] == status for row in selected)
            for field in ("calls", "tokens", "ticks"):
                values = [row[field] for row in selected]
                item.update({field + "_median": median(values) if values else None,
                             field + "_min": min(values) if values else None,
                             field + "_max": max(values) if values else None,
                             field + "_sum": sum(values)})
            resources.append(item)
            for condition in ("stable", "change"):
                subset = [row for row in selected if row["condition"] == condition]
                conditions.append({"domain": domain, "arm": arm, "condition": condition, "assigned": len(subset),
                                   **{status: sum(row["status"] == status for row in subset)
                                      for status in ("PASS", "FAIL", "UNCERTAIN", "NOT_RUN")}})
    write_csv(destination / "resources.csv", list(resources[0]), resources)
    write_csv(destination / "condition_outcomes.csv", list(conditions[0]), conditions)
    requests = []
    for folder in sorted((evidence / "cases").iterdir()):
        journal = folder / "journal.jsonl"
        if not journal.is_file():
            continue
        own = {}
        for line in journal.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event["kind"] == "request":
                item = {"global_number": event["global_number"], "case": folder.name,
                        "case_request_number": event["number"], "label": event["label"],
                        "role": event["role"], "requested_model": event["body"]["model"],
                        "request_recorded_at_utc": event.get("recorded_at_utc"),
                        "status": "UNOBSERVED", "usage_known": False}
                own[event["number"]] = item
                requests.append(item)
            elif event["kind"] in ("response", "error"):
                item = own[event["number"]]
                record = event.get("record", event.get("evidence", {}))
                for key in ("response_id", "model", "input_tokens", "output_tokens", "elapsed_seconds"):
                    item[key] = record.get(key)
                item["status"] = record.get("status", "API_ERROR")
                item["usage_known"] = event["kind"] == "response" or bool(record.get("usage_known"))
    requests.sort(key=lambda row: row["global_number"])
    write_csv(destination / "model_requests.csv",
              ["global_number", "case", "case_request_number", "label", "role", "requested_model", "model",
               "status", "response_id", "input_tokens", "output_tokens", "usage_known", "elapsed_seconds",
               "request_recorded_at_utc"], requests)
    return {"assigned_trajectories": len(trials), "physical_requests": len(requests),
            "derived_files": ["trials.csv", "primary_contrasts.csv", "resources.csv", "condition_outcomes.csv", "model_requests.csv"],
            "additional_model_requests": 0, "outcomes_changed": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.output_dir.resolve().is_relative_to(args.evidence_dir.resolve()):
        parser.error("Derived tables must be stored outside the original evidence directory")
    print(json.dumps(export(args.evidence_dir, args.output_dir), sort_keys=True))
